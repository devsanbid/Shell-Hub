"""Each shell's own picture, the global wallpaper changer and the global
accent color.

How each shell shows a picture and takes an accent is data:
data/shell_wallpapers.toml (the shell's own command for it). The values are
the global layer's (global.lua): the folder, the changer (off, random, in
order, every N minutes), the accent, and each shell's picture
(`shell_wallpapers`, a file name in the folder; assign() gives every shell
a different one).

    apply(rid)   after a switch: the shell's picture, then the accent
    change()     the changer's step: the active shell's next picture
    daemon()     the changer (one at a time; exits when it's turned off)

An app of data/wallpaper_engines.toml can draw the wallpaper in every shell
instead (global.lua wallpaper.engine): use_engine() switches, start_engine()
runs it (at each Hyprland start too). Meanwhile apply() only sends the
accent and the changer waits.

Commands run through sh with the shell's [run].env; a shell that has just
started may not answer yet, so apply() retries for `wait` seconds.
"""
from __future__ import annotations

import fcntl
import json
import os
import random
import shlex
import subprocess
import sys
import time
import tomllib
from pathlib import Path

from . import distro
from . import global_layer as G, paths

DATA = paths.PROJECT / "data" / "shell_wallpapers.toml"
ENGINES = paths.PROJECT / "data" / "wallpaper_engines.toml"
SHELLS = "shells"                                # wallpaper.engine: each shell draws its own
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")
MIN_WIDTH = 1920
STATE = paths.ROOT / "wallpaper_state.json"     # what was applied last, per shell
SHELLHUB = str(paths.PROJECT / "bin" / "shell-hub")
LOGFILE = paths.LOGS / "wallpaper.log"


def log(msg: str) -> None:
    """To logs/wallpaper.log (the changer runs detached, with no output)."""
    try:
        LOGFILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOGFILE, "a") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass


# --- data ---------------------------------------------------------------------

def specs() -> dict[str, dict]:
    with open(DATA, "rb") as fh:
        return tomllib.load(fh)


def spec(rid: str) -> dict:
    return specs().get(rid, {})


# --- an app that draws the wallpaper in every shell ------------------------------------

def engines() -> dict[str, dict]:
    with open(ENGINES, "rb") as fh:
        return tomllib.load(fh)


def engine(g: dict | None = None) -> str:
    """The app drawing the wallpaper in every shell, or "" (each shell its own)."""
    g = g if g is not None else G.load()
    eid = (g.get("wallpaper") or {}).get("engine") or SHELLS
    return eid if eid != SHELLS and eid in engines() else ""


def engine_missing(eid: str) -> list[str]:
    import shutil
    return [c for c in engines()[eid].get("needs", []) if not shutil.which(c)]


def engine_config(eid: str) -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or ""
    base = Path(base) if base.startswith("/") else paths.HOME / ".config"
    return base / engines()[eid]["config"]


def _dotted(data: dict, key: str):
    node = data
    for k in key.split("."):
        if not isinstance(node, dict) or k not in node:
            return None
        node = node[k]
    return node


def engine_prepare(eid: str, g: dict | None = None) -> list[str]:
    """Its settings: [always] each time, [first] where unset. Returns the keys set."""
    e = engines()[eid]
    cfg = engine_config(eid)
    try:
        data = json.loads(cfg.read_text()) if cfg.exists() else {}
    except ValueError:
        data = None                         # not JSON: the app's own problem, left alone
    if not isinstance(data, dict):
        log(f"{eid}: {cfg} isn't a JSON object; its settings were not checked")
        return []
    pairs = {k: v for k, v in (e.get("always") or {}).items() if _dotted(data, k) != v}
    base = str(folder(g))
    for k, v in (e.get("first") or {}).items():
        if _dotted(data, k) is not None:
            continue
        if isinstance(v, str) and "{folder}" in v:
            v = v.replace("{folder}", base)
            if not Path(v).is_dir():
                continue
        pairs[k] = v
    if pairs:
        mode = cfg.stat().st_mode & 0o777 if cfg.exists() else 0o600
        json_set(str(cfg), [x for k, v in pairs.items() for x in (k, json.dumps(v))])
        os.chmod(cfg, mode)
        log(f"{eid}: set {', '.join(sorted(pairs))} in {cfg}")
    return sorted(pairs)


def install_hint(eid: str) -> str:
    """How to install an engine: the Fedora command, or the Arch one."""
    e = engines()[eid]
    key = "install_arch" if distro.current() == distro.ARCH else "install"
    return e.get(key) or e.get("install", "")


def start_engine(eid: str | None = None) -> list[str]:
    """Start the app in use (its settings checked first). Returns problems."""
    eid = eid or engine()
    if not eid:
        return []
    miss = engine_missing(eid)
    if miss:
        log(f"{eid}: not installed ({', '.join(miss)} missing)")
        return [f"{engines()[eid]['title']} isn't installed: {install_hint(eid)}"]
    engine_prepare(eid)
    r = subprocess.run(["sh", "-c", engines()[eid]["start"]], capture_output=True, text=True, timeout=60)
    log(f"{eid}: started" if r.returncode == 0 else f"{eid}: start FAILED {r.stderr.strip()}")
    return [] if r.returncode == 0 else [f"{eid}: {r.stderr.strip() or 'start failed'}"]


def stop_engine(eid: str) -> None:
    if eid in engines() and engines()[eid].get("stop"):
        r = subprocess.run(["sh", "-c", engines()[eid]["stop"]], capture_output=True, text=True, timeout=60)
        log(f"{eid}: stopped" if r.returncode == 0 else f"{eid}: stop FAILED {r.stderr.strip()}")


def use_engine(eid: str) -> list[str]:
    """Let `eid` draw the wallpaper in every shell, or "shells" (each shell
    its own again: its picture is shown and the changer goes on if it's on)."""
    if eid != SHELLS and eid not in engines():
        raise KeyError(eid)
    if eid != SHELLS and engine_missing(eid):
        return [f"{engines()[eid]['title']} isn't installed: {install_hint(eid)}"]
    old = engine()
    G.set_value("wallpaper.engine", eid)
    if old and old != eid:
        stop_engine(old)
    if eid != SHELLS:
        return start_engine(eid)
    problems = apply(wait=5, accent=False) if old else []
    if G.load()["wallpaper"].get("change") in ("random", "order"):
        start_daemon()
    return problems


def open_picker() -> list[str]:
    eid = engine()
    if not eid or not engines()[eid].get("picker"):
        return ["no wallpaper app is in use"]
    subprocess.Popen(["sh", "-c", engines()[eid]["picker"]], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return []


def folder(g: dict | None = None) -> Path:
    g = g or G.load()
    return Path(os.path.expanduser(str(g["wallpaper"].get("folder") or "~/Pictures/Wallpapers")))


def pictures(g: dict | None = None) -> list[Path]:
    """The folder's pictures (top level, not hidden), sorted by name."""
    d = folder(g)
    try:
        items = [p for p in d.iterdir() if p.suffix.lower() in IMAGE_EXT and not p.name.startswith(".")
                 and p.is_file()]
    except OSError:
        return []
    return sorted(items, key=lambda p: p.name.casefold())


SKIP_WORDS = ("anime",)     # never picked by itself (the shells' own anime art was removed too)


def _image():
    import warnings
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None           # only headers and small drafts are read
    warnings.simplefilter("ignore", Image.DecompressionBombWarning)
    return Image


def _wide(p: Path) -> bool:
    """A landscape picture at least MIN_WIDTH wide (reads the header only)."""
    if any(w in p.name.lower() for w in SKIP_WORDS):
        return False
    try:
        with _image().open(p) as im:
            w, h = im.size
        return w >= MIN_WIDTH and w > h
    except Exception:
        return False


def _lively(p: Path) -> bool:
    """Not a nearly flat picture (a small logo on gray, say)."""
    try:
        from PIL import ImageStat
        with _image().open(p) as im:
            im.draft("L", (128, 72))
            return ImageStat.Stat(im.convert("L").resize((64, 36))).stddev[0] >= 28
    except Exception:
        return False


def assign(rids: list[str], g: dict | None = None, *, save: bool = True) -> dict[str, str]:
    """Give each shell in `rids` that can show a picture one of its own,
    different from every other shell's: shells that already have a picture
    in the folder keep it. New ones are spread evenly over the folder's
    wide pictures (sorted by name, so a series doesn't land on neighbors)."""
    g = g or G.load()
    names = [p.name for p in pictures(g)]
    have = set(names)
    # a name in the folder, or a full path to a picture elsewhere (picked by hand)
    cur = {k: v for k, v in g["shell_wallpapers"].items()
           if v in have or (os.path.isabs(v) and os.path.isfile(v))}
    data = specs()
    need = [r for r in rids if data.get(r, {}).get("set") and r not in cur]
    if not need or not names:
        return cur
    used = set(cur.values())
    pool = [p.name for p in pictures(g) if p.name not in used and _wide(p)] or \
        [n for n in names if n not in used] or names
    step = len(pool) / len(need)
    taken: set = set()
    for i, r in enumerate(need):
        at = min(len(pool) - 1, int((i + 0.5) * step))
        # the first lively one from here on (wrapping), not given out yet
        order = pool[at:] + pool[:at]
        pick = next((n for n in order if n not in taken and _lively(folder(g) / n)), None) or \
            next((n for n in order if n not in taken), order[0])
        cur[r] = pick
        taken.add(pick)
    if save:
        g["shell_wallpapers"] = {**g["shell_wallpapers"], **cur}
        G.save(g)
    return cur


def picture_for(rid: str, g: dict | None = None) -> Path | None:
    g = g or G.load()
    name = g["shell_wallpapers"].get(rid)
    if not name or not (folder(g) / name).is_file():     # (a full path stays one)
        name = assign([rid], g).get(rid)
    return folder(g) / name if name else None


# --- running a shell's command ------------------------------------------------------

def _env(rid: str) -> dict:
    env = dict(os.environ)
    try:
        from .recipe import load
        for k, v in (load(rid).data.get("run", {}).get("env", {}) or {}).items():
            env[k] = os.path.expandvars(str(v).replace("$HOME", str(paths.HOME)))
    except (OSError, ValueError):
        pass
    return env


HELPERS = Path(__file__).resolve().parent / "wallpaper_helpers"    # for shells with no command of their own


def render(cmd: str, **vals) -> str:
    out = cmd.replace("{shellhub}", shlex.quote(SHELLHUB)).replace("{helpers}", shlex.quote(str(HELPERS)))
    for k, v in vals.items():
        out = out.replace("{" + k + "}", shlex.quote(str(v)))
    return out


def run(rid: str, cmd: str, timeout: float = 120) -> tuple[bool, str]:
    try:
        res = subprocess.run(["sh", "-c", cmd], env=_env(rid), capture_output=True, text=True,
                             timeout=timeout, stdin=subprocess.DEVNULL, start_new_session=True)
    except subprocess.TimeoutExpired:
        return False, f"took over {timeout:.0f} s"
    except OSError as e:
        return False, str(e)
    return res.returncode == 0, (res.stdout + res.stderr).strip()[-600:]


def run_retry(rid: str, cmd: str, wait: float) -> tuple[bool, str]:
    """Run until it succeeds, for up to `wait` seconds (a shell that has just
    started may not answer its IPC yet). Gives up once another shell is
    active: its picture must never land on the next shell."""
    end = time.monotonic() + wait
    out = ""
    while True:
        if wait and active() != rid:
            return False, f"{rid} is no longer the active shell" + (f" (its last answer: {out})" if out else "")
        ok, out = run(rid, cmd)
        if ok or time.monotonic() >= end:
            return ok, out
        time.sleep(2)


def settle(rid: str, s: dict, pic: Path, tries: int = 4, pause: float = 3) -> tuple[bool, str]:
    """The data's `check`: is the picture really showing a moment later? A
    daemon that has just started can bring back the last picture from its
    cache over the one just set (awww); then it's set again."""
    for _ in range(tries):
        time.sleep(pause)
        if active() != rid:
            return False, f"{rid} is no longer the active shell"
        if run(rid, render(s["check"], path=pic), timeout=15)[0]:
            return True, ""
        ok, out = run(rid, render(s["set"], path=pic))
        log(f"{rid}: something else showed at start: picture set again: {'ok' if ok else 'FAILED ' + out}")
    if run(rid, render(s["check"], path=pic), timeout=15)[0]:
        return True, ""
    return False, "still not showing after setting it again"


def _state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}


def _save_state(st: dict) -> None:
    from .adapters import atomic_write
    atomic_write(STATE, json.dumps(st, indent=1))


NOCTALIA_STATE = paths.HOME / ".local/state/noctalia/settings.toml"


def current_pictures(rid: str | None = None) -> dict[str, str]:
    """The picture a shell shows now, for the Niri overview's backdrop:
    monitor name -> path ("" = every monitor). Read only: shell-hub's
    picture for the shell, or for a shell whose own wallpapers shell-hub
    doesn't set (`shows` in the data file), the place they're kept."""
    rid = rid or active()
    if not rid:
        return {}
    s = spec(rid)
    g = G.load()
    if s.get("set") and g["wallpaper"].get("per_shell") is not False:
        name = g["shell_wallpapers"].get(rid)
        p = folder(g) / name if name else None             # (a full path stays one)
        return {"": str(p)} if p and p.is_file() else {}
    if s.get("shows") == "noctalia":
        try:
            w = tomllib.loads(NOCTALIA_STATE.read_text()).get("wallpaper") or {}
        except (OSError, ValueError):
            return {}
        out = {mon: v["path"] for mon, v in (w.get("monitors") or {}).items()
               if isinstance(v, dict) and isinstance(v.get("path"), str) and v["path"]}
        last = w.get("last")
        if isinstance(last, dict) and isinstance(last.get("path"), str) and last["path"]:
            out.setdefault("", last["path"])
        return out
    return {}


def active() -> str | None:
    try:
        return json.loads(paths.STATE.read_text()).get("active")
    except (OSError, ValueError):
        return None


def apply(rid: str | None = None, *, wait: float = 0, accent: bool = True) -> list[str]:
    """Show the shell's own picture its own way, then build its colors from
    the accent (or put them back on the wallpaper's when the accent was
    turned off). Returns what didn't work."""
    rid = rid or active()
    if not rid:
        return ["no active shell"]
    s = spec(rid)
    if not s.get("set"):
        return [f"{rid}: {s.get('none') or 'no way to set its picture yet'}"]
    g = G.load()
    problems = []
    drawn_by = engine(g)                    # an app draws it in every shell: only the accent
    pic = None if drawn_by else picture_for(rid, g)
    if drawn_by:
        if not (g.get("accent") or _state().get(rid, {}).get("accent")):
            return []
        ok, out = True, ""
        log(f"{rid}: picture left to {drawn_by}")
    elif pic is None:
        return [f"{rid}: no pictures in {folder(g)}"]
    else:
        ok, out = run_retry(rid, render(s["set"], path=pic), wait)
        if ok and wait and s.get("check"):
            ok, out = settle(rid, s, pic)
        log(f"{rid}: picture {pic.name}: {'ok' if ok else 'FAILED ' + out}")
        if not ok:
            problems.append(f"{rid}: picture: {out}")
    st = _state()
    last = st.get(rid, {})
    hexc = g.get("accent") or ""
    if accent and ok:
        if hexc and s.get("accent"):
            aok, aout = run_retry(rid, render(s["accent"], hex=hexc), min(wait, 20))
            log(f"{rid}: accent {hexc}: {'ok' if aok else 'FAILED ' + aout}")
            if not aok:
                problems.append(f"{rid}: accent: {aout}")
        elif not hexc and last.get("accent") and s.get("accent_off"):
            aok, aout = run_retry(rid, render(s["accent_off"]), min(wait, 20))
            log(f"{rid}: accent off: {'ok' if aok else 'FAILED ' + aout}")
    st[rid] = {"picture": pic.name if ok and pic else last.get("picture", ""), "accent": hexc if s.get("accent") else "",
               "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    _save_state(st)
    return problems


# --- the changer ----------------------------------------------------------------

def next_name(current: str, names: list[str], mode: str, taken: set[str] = frozenset()) -> str:
    """The changer's next picture: the one after `current` by name ("order",
    wrapping around), or any other one ("random"). Pictures other shells
    show are skipped when there's another choice."""
    if not names:
        return current
    free = [n for n in names if n not in taken or n == current] or names
    if mode == "order":
        later = [n for n in free if n.casefold() > current.casefold()]
        return (later or free)[0]
    others = [n for n in free if n != current] or free
    return random.choice(others)


def change(rid: str | None = None) -> list[str]:
    """The active shell's next picture (saved as its own), shown now."""
    rid = rid or active()
    if not rid or not spec(rid).get("set"):
        return [f"{rid}: shell-hub doesn't set its picture"]
    g = G.load()
    if engine(g):
        return [f"{engines()[engine(g)]['title']} draws the wallpaper; the changer waits"]
    names = [p.name for p in pictures(g) if _wide(p)]     # as assign(): landscape, no skipped names
    cur = g["shell_wallpapers"].get(rid, "")
    taken = {v for k, v in g["shell_wallpapers"].items() if k != rid}
    mode = g["wallpaper"].get("change") if g["wallpaper"].get("change") in ("random", "order") else "random"
    new = next_name(cur, names, mode, taken)
    G.set_value(f"shell_wallpapers.{rid}", new)
    return apply(rid, wait=10)


def _lock_path() -> Path:
    run_dir = os.environ.get("XDG_RUNTIME_DIR") or str(paths.ROOT)
    return Path(run_dir) / "shell-hub-wallpaper.lock"


def daemon(tick: float = 15) -> int:
    """Change the active shell's picture every `every_min` minutes while the
    changer is on (global.lua wallpaper.change). One runs at a time; exits
    when the changer is turned off. Settings are read again every tick."""
    fh = open(_lock_path(), "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0                            # one is running already
    last = time.monotonic()
    log("changer started")
    while True:
        time.sleep(tick)
        try:
            g = G.load()
        except Exception as e:
            log(f"changer: can't read the global layer: {e}")
            continue
        w = g["wallpaper"]
        if w.get("change") not in ("random", "order"):
            log("changer turned off: stopping")
            return 0
        if engine(g):
            log(f"changer: {engine(g)} draws the wallpaper: stopping (it starts again with the shells)")
            return 0
        every = max(1, int(w.get("every_min") or 30)) * 60
        if time.monotonic() - last < every:
            continue
        last = time.monotonic()
        for p in change():
            log(f"changer: {p}")


def start_daemon() -> None:
    """Start the changer in the background if it's on (it checks itself)."""
    subprocess.Popen([sys.executable, "-P", SHELLHUB, "wallpaper", "daemon"], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     env=os.environ.copy())


def stored_name(path: str, g: dict | None = None) -> str:
    """How a picked picture is kept: its name inside the folder, else its path."""
    p = Path(path)
    return p.name if p.parent == folder(g) else str(p)


# --- json-set: a shell's JSON setting, for the accent commands ---------------------

def json_set(file: str, pairs: list[str]) -> None:
    """Set dotted keys in a JSON file (created if missing; a link into the
    profile store is followed, not replaced). A value that reads as JSON
    (true, 12, "x") is taken as that, anything else as a string."""
    from .adapters import atomic_write
    if len(pairs) % 2:
        raise ValueError("json-set takes KEY VALUE pairs")
    p = Path(os.path.expanduser(file))
    try:
        data = json.loads(p.read_text()) if p.exists() else {}
    except ValueError as e:
        raise ValueError(f"{p} isn't JSON: {e}") from None
    if not isinstance(data, dict):
        raise ValueError(f"{p} isn't a JSON object")
    for key, raw in zip(pairs[::2], pairs[1::2]):
        try:
            val = json.loads(raw)
        except ValueError:
            val = raw
        node = data
        parts = key.split(".")
        for k in parts[:-1]:
            if not isinstance(node.get(k), dict):
                node[k] = {}
            node = node[k]
        node[parts[-1]] = val
    p.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(p, json.dumps(data, indent=2) + "\n")
