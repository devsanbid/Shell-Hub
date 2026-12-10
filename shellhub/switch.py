"""Live switching between staged profiles.

switch(new):
  0. read everything the switch needs (recipes, add-ons, owned paths, start
     commands) first, so a broken recipe fails before anything has changed
  1. stop the old profile's processes (its run.stop patterns)
  2. swap the owned paths: old symlinks out (restoring anything from BASE),
     new symlinks in (moving real files that were in the way to BASE)
  3. hyprctl reload (Hyprland re-reads ~/.config/hypr/hyprland.lua)
  4. hand over single-owner daemons: stop fallbacks the new profile runs
     itself, start fallbacks for the ones it lacks
  5. start the new profile's processes through Hyprland

One switch (or add-on change) runs at a time: a second one is refused.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shlex
import shutil
import subprocess
import time
import tomllib
from pathlib import Path

from . import distro, paths, runtime
from .recipe import DAEMONS, Recipe, check_owned, load
from .stage import store_path, target

DEFAULT_FALLBACKS = {
    # daemon: {start: command, match: program pattern (procs.py)}. Overridden by
    # common/daemons.toml (shipped default) and ~/.config/shell-hub/daemons.toml.
    "notifications": {"start": "swaync", "match": "(^|/)swaync$"},
    "polkit": {"start": "/usr/libexec/hyprpolkitagent", "match": "hyprpolkitagent"},
    "idle": {"start": "hypridle", "match": "(^|/)hypridle"},
    "wallpaper": {"start": "awww-daemon", "match": "awww-daemon"},
    "clipboard": {"start": "wl-paste --watch cliphist store", "match": "wl-paste --watch cliphist"},
}
HYPRCTL_TIMEOUT = 10        # seconds; a hung compositor must not hang the switch


def log(msg: str) -> None:
    paths.ROOT.mkdir(parents=True, exist_ok=True)
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line)
    with open(paths.LOG, "a") as fh:
        fh.write(line + "\n")


def read_state() -> dict:
    try:
        st = json.loads(paths.STATE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        st = None
    return st if isinstance(st, dict) else {"active": None, "owned": [], "fallbacks": {}}


def write_state(st: dict) -> None:
    paths.ROOT.mkdir(parents=True, exist_ok=True)
    tmp = paths.STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=2))
    tmp.replace(paths.STATE)


@contextlib.contextmanager
def exclusive(what: str):
    """Hold shell-hub's lock for a change to the links and state (a switch,
    an adopt, an add-on change). Two at once (a keybind and the settings
    center) would stop, move and link over each other."""
    paths.ROOT.mkdir(parents=True, exist_ok=True)
    with open(paths.ROOT / ".lock", "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit(f"{what}: another switch or add-on change is running; "
                             "try again when it has finished") from None
        yield


def fallbacks() -> dict:
    """The fallback daemons: built-in defaults, then common/daemons.toml, then
    the user's ~/.config/shell-hub/daemons.toml. An entry needs both `start`
    and a valid `match`; a broken file or entry is reported and skipped (it
    must not stop a switch half-way)."""
    from .procs import compiled
    out = {k: dict(v) for k, v in DEFAULT_FALLBACKS.items()}
    for f in (paths.PROJECT / "common" / "daemons.toml", paths.ROOT / "daemons.toml"):
        try:
            with open(f, "rb") as fh:
                data = tomllib.load(fh)
        except FileNotFoundError:
            continue
        except (OSError, tomllib.TOMLDecodeError) as e:
            log(f"  WARNING {f} can't be read ({e}); its fallback daemons are ignored")
            continue
        for k, v in data.items():
            ok = (isinstance(v, dict) and isinstance(v.get("start"), str) and v["start"].strip()
                  and isinstance(v.get("match"), str) and compiled(v["match"]) is not None)
            if not ok:
                log(f"  WARNING {f}: [{k}] needs `start` and a valid `match`; ignored")
                continue
            out[k] = v
    # The polkit agent's path differs: Fedora's hyprpolkitagent installs
    # /usr/libexec/hyprpolkitagent, Arch's /usr/lib/hyprpolkitagent/hyprpolkitagent.
    pol = out.get("polkit") or {}
    if (distro.current() == distro.ARCH
            and pol.get("start") == "/usr/libexec/hyprpolkitagent"):
        pol = dict(pol)
        pol["start"] = "/usr/lib/hyprpolkitagent/hyprpolkitagent"
        out["polkit"] = pol
    return out


def disabled_fallbacks() -> set[str]:
    """[daemons] disabled in settings.toml (the settings center's toggles)."""
    try:
        with open(paths.SETTINGS, "rb") as fh:
            got = tomllib.load(fh).get("daemons", {}).get("disabled", [])
    except FileNotFoundError:
        return set()
    except (OSError, tomllib.TOMLDecodeError) as e:
        log(f"  WARNING {paths.SETTINGS} can't be read ({e}); no fallback daemon is turned off")
        return set()
    return {d for d in got if isinstance(d, str)} if isinstance(got, list) else set()


# --- Hyprland ---------------------------------------------------------------

def hypr_running() -> bool:
    return bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"))


def session_locked() -> bool:
    """Whether Hyprland's session is locked (`hyprctl -j locked`). A switch
    stops the old profile's processes; if one of them is the lock screen,
    Hyprland stays locked with no lock client ("lockscreen app died") and only
    a TTY login gets the session back."""
    if not hypr_running():
        return False
    try:
        r = subprocess.run(["hyprctl", "-j", "locked"], capture_output=True, text=True, timeout=5)
        return bool(json.loads(r.stdout).get("locked"))
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return False


def lua_long_string(s: str) -> str:
    """A Lua long-bracket string literal that can hold any text."""
    n = 2
    while f"]{'=' * n}]" in s:
        n += 1
    return f"[{'=' * n}[{s}]{'=' * n}]"


def with_log(cmd: str, logfile: Path | None) -> str:
    """`cmd` with its output appended to `logfile`. Hyprland runs exec_cmd
    through `sh -c`; the shell sets up the redirect, then execs a simple
    command in place, so the process keeps its own name (stop patterns match
    program names) and no wrapper shell stays behind."""
    if logfile is None:
        return cmd
    return f"exec >>{shlex.quote(str(logfile))} 2>&1; {cmd}"


def start_log(rid: str, dry: bool = False) -> Path | None:
    """A fresh paths.LOGS/<rid>.log for this switch's start commands."""
    if dry:
        return None
    try:
        paths.LOGS.mkdir(parents=True, exist_ok=True)
        f = paths.LOGS / f"{rid}.log"
        f.write_text(f"# shell-hub: output of {rid}'s start commands, "
                     f"switch at {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        return f
    except OSError as e:
        log(f"  no start log for {rid}: {e}")
        return None


def _hyprctl(*args: str) -> subprocess.CompletedProcess | None:
    """hyprctl with a timeout; None when it is missing or hangs."""
    try:
        return subprocess.run(["hyprctl", *args], capture_output=True, text=True,
                              timeout=HYPRCTL_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        log(f"  hyprctl {args[0] if args else ''}: {e}")
        return None


def hypr_exec(cmd: str, dry: bool = False, logfile: Path | None = None) -> bool:
    """Start a command as a child of Hyprland, so it outlives this CLI.
    With `logfile`, its output goes there (else Hyprland drops it)."""
    run_cmd = with_log(cmd, logfile)
    if dry or not hypr_running():
        log(f"  {'(dry) ' if dry else '(no hyprland) '}exec {cmd}")
        if not dry:
            subprocess.Popen(["sh", "-c", run_cmd], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    res = _hyprctl("dispatch", f"hl.dsp.exec_cmd({lua_long_string(run_cmd)})")
    out = (res.stdout + res.stderr).strip() if res else "no answer from hyprctl"
    if res is None or res.returncode != 0 or out != "ok":
        log(f"  FAILED exec {cmd}: {out[:300]}")
        return False
    log(f"  exec {cmd}")
    return True


def hypr_reload(dry: bool = False) -> str:
    if dry or not hypr_running():
        return "(skipped)"
    if _hyprctl("reload") is None:
        return "hyprctl reload failed"
    time.sleep(0.5)
    res = _hyprctl("configerrors")
    return res.stdout.strip() if res else ""


GRID_MIN_ID = 100     # ids a "grid" profile (kooldots-niri: 111 …) uses


def flat_workspaces(new: Recipe, dry: bool = False) -> list[tuple[int, int]]:
    """With shell-hub's Niri workspaces on (the Niri page, shellhub/niri.py)
    every shell gets a grid per monitor (ids S*100 + R*10 + C, named from 1
    on each monitor), and the engine takes other numbers into it itself.
    With them off, shells number their workspaces 1, 2, 3 …, and windows
    still on 111, 121, 211 … are out of reach of the shell's Super+1..9 and
    its bar's workspace list. Those get the lowest free numbers instead,
    monitor by monitor from the left, in their old order. Hyprland keeps the
    workspace (windows, what is on screen) through change_id. Returns
    [(old, new)]."""
    from . import niri
    if niri.on("workspaces") or not hypr_running():
        return []
    ws_res, mon_res = _hyprctl("-j", "workspaces"), _hyprctl("-j", "monitors")
    try:
        wss = json.loads(ws_res.stdout) if ws_res else []
        mons = json.loads(mon_res.stdout) if mon_res else []
    except ValueError:
        return []
    x_of = {m.get("name"): m.get("x", 0) for m in mons if isinstance(m, dict)}
    normal = [w for w in wss if isinstance(w, dict) and isinstance(w.get("id"), int) and w["id"] > 0]
    taken = {w["id"] for w in normal}
    big = sorted((w for w in normal if w["id"] >= GRID_MIN_ID),
                 key=lambda w: (x_of.get(w.get("monitor"), 1 << 30), w["id"]))
    done = []
    for w in big:
        new_id = next(i for i in range(1, GRID_MIN_ID + len(big) + 1) if i not in taken)
        if new_id >= GRID_MIN_ID:
            break
        if dry:
            log(f"  (dry) workspace {w['id']} -> {new_id}")
            taken.add(new_id)
            continue
        res = _hyprctl("dispatch", f"hl.dsp.workspace.change_id({{ workspace = {int(w['id'])}, id = {new_id} }})")
        out = (res.stdout + res.stderr).strip() if res else "no answer from hyprctl"
        if res is None or res.returncode != 0 or out != "ok":
            log(f"  workspace {w['id']}: could not renumber to {new_id}: {out[:200]}")
            continue
        # the grid named it after its row ("1" on 211): name it by its number
        _hyprctl("dispatch", f'hl.dsp.workspace.rename({{ workspace = {new_id}, name = "{new_id}" }})')
        taken.discard(w["id"])
        taken.add(new_id)
        done.append((w["id"], new_id))
    if done:
        log("  workspaces: " + ", ".join(f"{a} -> {b}" for a, b in done)
            + f" ({new.id} numbers them 1, 2, 3 …)")
    return done


def stop(patterns: list[str], dry: bool = False) -> bool:
    """Stop the processes the patterns name and wait until they are gone
    (rules in shellhub/procs.py)."""
    from . import procs
    return bool(procs.stop(list(patterns), dry, log=log))


def pkill(pattern: str, dry: bool = False) -> bool:
    return stop([pattern], dry)


def running(pattern: str) -> bool:
    from . import procs
    return procs.running(pattern)


# --- path swapping ----------------------------------------------------------

def link_target(p: Path) -> Path:
    """Where the symlink p points, as an absolute path (a relative target is
    relative to the link's folder, not to the current directory)."""
    return Path(os.path.normpath(os.path.join(p.parent, os.readlink(p))))


def _is_ours(p: Path) -> bool:
    if not p.is_symlink():
        return False
    try:
        t = link_target(p)
        store = Path(os.path.normpath(paths.STORE))
        return t.is_relative_to(store) or t.resolve().is_relative_to(store.resolve())
    except (OSError, RuntimeError):
        return False


def _free_name(b: Path) -> Path:
    """b, or b.<time>[.<n>] when b is taken."""
    if not (b.exists() or b.is_symlink()):
        return b
    stamp = int(time.time())
    cand, n = b.with_name(f"{b.name}.{stamp}"), 1
    while cand.exists() or cand.is_symlink():
        cand, n = b.with_name(f"{b.name}.{stamp}.{n}"), n + 1
    return cand


def unlink_profile(owned: list[str], dry: bool, keep: tuple = ()) -> None:
    """Remove our symlinks; put BASE originals back unless the next profile
    takes the same path anyway (`keep`)."""
    for o in owned:
        t = target(o)
        if _is_ours(t):
            log(f"  {'(dry) ' if dry else ''}unlink {t}")
            if not dry:
                t.unlink()
        b = paths.BASE / o.removeprefix("~/")
        if o in keep:
            continue
        if b.exists() or b.is_symlink():
            if not dry and (t.exists() or t.is_symlink()):
                log(f"  {t} exists (not a shell-hub link): its original stays in {b}")
                continue
            log(f"  {'(dry) ' if dry else ''}restore {t} from base")
            if not dry:
                t.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(b), str(t))


def link_profile(rid: str, owned: list[str], dry: bool) -> list[str]:
    """Link the profile's owned paths in. Returns the folders it had to
    create for them (removed again once empty, see remove_made_dirs)."""
    made: list[str] = []
    for o in owned:
        t = target(o)
        s = store_path(rid, o)
        if not (s.exists() or s.is_symlink()):
            log(f"  WARNING {rid}: nothing staged for {o}")
            continue
        if _is_ours(t):
            if not dry:
                t.unlink()
        elif t.exists() or t.is_symlink():
            b = paths.BASE / o.removeprefix("~/")
            if not dry and (b.exists() or b.is_symlink()):
                # base already has an original; keep it, park this one
                b = _free_name(b)
                log(f"  base already holds an original of {o}: this one is kept as {b}")
            log(f"  {'(dry) ' if dry else ''}move {t} to base")
            if not dry:
                b.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(t), str(b))
        log(f"  {'(dry) ' if dry else ''}link {t} -> {s}")
        if not dry:
            missing = [d for d in t.parents if not d.exists()]
            t.parent.mkdir(parents=True, exist_ok=True)
            made += [str(d) for d in missing if str(d) not in made]
            t.symlink_to(s)
    return made


def remove_made_dirs(made: list[str], dry: bool = False) -> list[str]:
    """Remove the folders link_profile created once they are empty (deepest
    first). Returns the ones still in use, to keep tracking."""
    left = []
    for d in sorted(set(made), key=lambda x: x.count("/"), reverse=True):
        p = Path(d)
        if not p.is_dir() or p.is_symlink():
            continue
        if any(p.iterdir()):
            left.append(d)
            continue
        log(f"  {'(dry) ' if dry else ''}rmdir {p} (made for a link)")
        if not dry:
            p.rmdir()
    return left


# --- daemons ----------------------------------------------------------------

def ensure_daemons(r: Recipe | None, dry: bool = False) -> dict:
    """Start fallbacks for the daemons the profile lacks, stop the others.
    Records which fallbacks are shell-hub's in state.json (unless dry), so
    every caller (switch, `shell-hub daemons`, the settings center's
    toggles) keeps the bookkeeping right."""
    fb = fallbacks()
    prev = read_state().get("fallbacks", {}) or {}
    started = {}
    disabled = disabled_fallbacks()
    for d in DAEMONS:
        if d not in fb:
            continue
        spec = fb[d]
        provided = r is not None and r.provides(d)
        if provided or d in disabled:
            # stop only a fallback shell-hub started; the profile's own copy of
            # the same program (e.g. a supervised wl-paste) must stay
            if d in prev:
                pkill(spec["match"], dry)
        elif not running(spec["match"]):
            hypr_exec(spec["start"], dry)
            started[d] = spec["start"]
        elif d in prev:
            started[d] = prev[d]    # still ours from an earlier switch
        # else: running but started by someone else (a systemd unit, the
        # session): not ours to stop later, so not recorded
    if not dry:
        write_state({**read_state(), "fallbacks": started})
    return started


# --- the switch -------------------------------------------------------------

def verify_profile(rid: str, prelude: str = "") -> dict:
    """Hyprland --verify-config on the profile's staged hypr dir (isolated run)."""
    from .conf2lua import verify
    h = store_path(rid, "hypr")
    if not (h / "hyprland.lua").exists():
        return {"ok": True, "errors": [], "skipped": "no hypr/hyprland.lua"}
    r = load(rid)
    links = [(".config/shell-hub/common", paths.COMMON)]
    for o in r.owned_paths():
        if o == "hypr":
            continue
        rel = o[2:] if o.startswith("~/") else ".config/" + o
        sp = store_path(rid, o)
        if sp.exists():
            links.append((rel, sp.resolve()))
    # start from the environment Hyprland was started with: variables an
    # earlier profile set (omarchy's OMARCHY_PATH) point at its live links
    from .runtime import _hyprland_env
    base = _hyprland_env() if paths.HOME.resolve() == Path.home().resolve() else None
    v = verify(h.resolve(), links=links, base_env=base, prelude=prelude)
    # plugin settings are unknown until the plugin is loaded (verify stubs
    # plugin loading), and log/socket lines aren't config errors
    noise = ("unknown config key 'plugin.", "DEBUG", "INFO", "Socket")
    real = [e for e in v.get("errors", []) if not any(n in e for n in noise)]
    v["warnings"] = [e for e in v.get("errors", []) if e not in real]
    v["errors"] = real
    v["ok"] = v["ok"] or not real
    return v


def _valid_owned(owned, what: str) -> list[str]:
    out = []
    for o in owned or []:
        try:
            out.append(check_owned(o))
        except ValueError as e:
            log(f"  WARNING {what}: {e}; left alone")
    return out


def switch(rid: str, *, dry: bool = False, force: bool = False) -> None:
    new = load(rid)
    if not new.switchable and not new.data.get("adopt"):
        raise SystemExit(f"{rid} is not a profile you can switch to (its group is {new.group!r})")
    if not (paths.STORE / rid).is_dir():
        raise SystemExit(f"{rid} is not staged; run `shell-hub stage {rid}` first")
    if not force and not new.data.get("adopt"):
        v = verify_profile(rid)
        if not v.get("ok"):
            log(f"refusing to switch to {rid}: its Hyprland config fails --verify-config:")
            for e in v.get("errors", [])[:20]:
                log(f"  {e}")
            raise SystemExit(f"{rid}: config does not verify (use --force to switch anyway)")
    if not dry and session_locked():
        log(f"refusing to switch to {rid}: the session is locked")
        raise SystemExit("the session is locked: unlock it first (switching would stop the lock screen "
                         "and leave Hyprland locked with no way to unlock)")
    if dry:
        _switch(new, dry=True)
        return
    with exclusive(f"switch to {rid}"):
        _switch(new, dry=False)


def _switch(new: Recipe, *, dry: bool) -> None:
    rid = new.id
    st = read_state()
    old_id = st.get("active")
    old = None
    if old_id:
        try:
            old = load(old_id)
        except (OSError, ValueError) as e:      # removed, renamed or broken recipe
            log(f"  WARNING the active profile {old_id}'s recipe can't be read ({e}): "
                f"its processes are not stopped, its links are still removed")

    # 0. everything that can fail on a broken recipe, before anything changes
    from .addon import addon_paths
    try:
        addons = addon_paths(rid)
        owned = new.owned_paths()
        for _, aown in addons:
            owned = owned + [o for o in aown if o not in owned]
        starts = [(rid, new.start)] + [(aid, load(aid).start) for aid, _ in addons]
        if "owned" in st:
            prev_owned = _valid_owned(st["owned"], "state.json owned")
        else:
            prev_owned = old.owned_paths() if old else []
    except (OSError, ValueError) as e:
        raise SystemExit(f"{rid}: {e}") from None
    pats = list(old.stop) if old else []
    for aid in st.get("addons", {}).get(old_id, []) if old else []:
        try:
            pats += load(aid).stop
        except (OSError, ValueError) as e:
            log(f"  WARNING add-on {aid}: {e}; its processes are not stopped")

    log(f"switch {old_id} -> {rid}{' (dry run)' if dry else ''}")
    if old:
        stop(pats, dry)    # waits until they're gone (SIGKILL after 3 s)
    saved = True
    if not dry and (old_id or runtime.has_copy(rid)):
        # its processes are gone: keep its copy of the files shells rewrite
        # outside their folders (data/runtime_files.toml). With no profile
        # active they are kept as ".unmanaged" before rid's copy replaces them.
        try:
            runtime.save(old_id or ".unmanaged", log)
        except OSError as e:
            saved = False
            log(f"  runtime: could not save {old_id or 'the current'} files: {e}")
    if old_id and not dry:
        # and undo what it pushed into the session's environment
        runtime.restore_session_env(log)
    if prev_owned:
        unlink_profile(prev_owned, dry, keep=tuple(owned))
    made_left = remove_made_dirs(st.get("made_dirs", []), dry)
    if not dry:
        # if anything below fails, the next switch still knows every path
        # that may hold one of our links
        write_state({**read_state(), "active": rid, "incomplete": True,
                     "owned": prev_owned + [o for o in owned if o not in prev_owned]})

    made = made_left + link_profile(rid, new.owned_paths(), dry)
    for aid, aown in addons:
        made += link_profile(aid, aown, dry)
    if dry:
        log(f"  (dry) runtime: save {old_id or '-'}'s files, restore {rid}'s")
    else:
        if saved:
            try:
                runtime.restore(rid, log)
            except OSError as e:
                log(f"  runtime: could not restore {rid}'s files: {e}")
        else:
            # restoring would overwrite (or remove) files that weren't saved
            log(f"  runtime: {rid}'s saved files NOT restored, so nothing unsaved is overwritten")
        if hypr_running():
            # undo the old config's hl.env values before the new one loads
            runtime.restore_hypr_env(log)
    errs = hypr_reload(dry)
    if errs and errs != "(skipped)":
        log(f"  configerrors: {errs[:2000]}")
    flat_workspaces(new, dry)
    started = ensure_daemons(new, dry)
    for sid, cmds in starts:
        out = start_log(sid, dry)
        for cmd in cmds:
            hypr_exec(cmd, dry, out)
    if not dry:
        st = {**read_state(), "active": rid, "owned": owned, "fallbacks": started,
              "made_dirs": sorted(set(made)), "switched": time.strftime("%Y-%m-%d %H:%M:%S")}
        st.pop("incomplete", None)
        write_state(st)
        after_switch(rid)
    log(f"switch done: {rid}")


def after_switch(rid: str) -> None:
    """The shell's own picture and the global accent (shellhub/wallpaper.py,
    once the shell answers), and the global wallpaper changer if it's on.
    Both run as children of Hyprland, so the switch doesn't wait for them."""
    try:
        from . import global_layer, wallpaper
        if not wallpaper.spec(rid):
            return                          # a profile the wallpaper data doesn't know
        w = global_layer.load()["wallpaper"]
    except Exception as e:                  # never fail a switch over a picture
        log(f"  wallpaper: {e}")
        return
    cmd = shlex.quote(wallpaper.SHELLHUB)
    if wallpaper.spec(rid).get("set") and w.get("per_shell", True):
        # (only the accent while an app draws the wallpaper in every shell)
        hypr_exec(f"{cmd} wallpaper apply {shlex.quote(rid)} --wait 60", logfile=wallpaper.LOGFILE)
    if w.get("change") in ("random", "order") and w.get("engine", wallpaper.SHELLS) == wallpaper.SHELLS:
        hypr_exec(f"{cmd} wallpaper daemon", logfile=wallpaper.LOGFILE)


def adopt(rid: str, dry: bool = False) -> None:
    """Turn the paths an adopted recipe lists (the user's current, hand-made
    setup) into a stored profile: move them into the store and symlink back.
    Nothing changes for the running desktop. Every path is checked before
    any is moved, so a refusal leaves everything as it was."""
    r = load(rid)
    owned = [check_owned(o) for o in r.data.get("adopt", [])]
    if not owned:
        raise SystemExit(f"{rid} has no `adopt` list")
    plan = []
    for o in owned:
        t = target(o)
        s = store_path(rid, o)
        if _is_ours(t):
            log(f"  {o} already adopted")
            continue
        if not (t.exists() or t.is_symlink()):
            log(f"  WARNING {o} does not exist")
            continue
        if s.exists() or s.is_symlink():
            raise SystemExit(f"{s} already exists; refusing to overwrite (nothing was moved)")
        plan.append((t, s))
    if dry:
        for t, s in plan:
            log(f"  (dry) adopt {t} -> {s}")
        return
    with exclusive(f"adopt {rid}"):
        for t, s in plan:
            log(f"  adopt {t} -> {s}")
            s.parent.mkdir(parents=True, exist_ok=True)
            if t.is_symlink():
                # the user's own link (a dotfiles manager's): keep where it
                # points; moved as is, a relative link would point elsewhere
                s.symlink_to(link_target(t))
                t.unlink()
            else:
                shutil.move(str(t), str(s))
            t.symlink_to(s)
        (paths.STORE / rid).mkdir(parents=True, exist_ok=True)
        (paths.STORE / rid / "manifest.json").write_text(json.dumps(
            {"id": rid, "adopted": time.strftime("%Y-%m-%d %H:%M:%S"), "owned": owned}, indent=2))
        st = read_state()
        if not st.get("active"):
            write_state({**st, "active": rid, "owned": r.owned_paths(), "fallbacks": {},
                         "switched": time.strftime("%Y-%m-%d %H:%M:%S")})
