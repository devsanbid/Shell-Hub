"""Per-profile copies of the files shells rewrite outside their own folders.

Many shells theme other apps at runtime (matugen/wallust templates into
~/.config/gtk-3.0, kitty, btop ...) or keep state in folders they don't ship.
Those paths aren't store links, so without this they would keep the last
shell's version after a switch. data/runtime_files.toml lists them; the
switcher calls save(old) after stopping the old profile and restore(new)
after linking the new one.

    RUNTIME/<id>/manifest.json   {"paths": {path: kind}, "dconf": {dir: file}}
    RUNTIME/<id>/files/<path>    saved copies ("~/x" paths under files/~/x)
    RUNTIME/<id>/dconf/<n>.ini   `dconf dump` of each listed dir

kind: "file", "dir", "link" (saved), "absent" (removed on restore), "large"
(over max_mb: left alone), "glob" (a pattern: each match is saved as its own
entry; on restore, matches the profile didn't have are removed).
"""
from __future__ import annotations

import glob as _glob
import hashlib
import json
import os
import shutil
import subprocess
import tomllib
from pathlib import Path

from . import paths

LIST = paths.PROJECT / "data" / "runtime_files.toml"


def runtime_dir() -> Path:
    return paths.ROOT / "runtime"


def load_list() -> dict:
    try:
        with open(LIST, "rb") as fh:
            d = tomllib.load(fh)
    except OSError:
        return {"paths": [], "dconf": [], "max_mb": 64,
                "session_env": {"vars": [], "restart_units": []}}
    se = d.get("session_env", {})
    return {"paths": list(d.get("paths", [])), "dconf": list(d.get("dconf", [])),
            "max_mb": float(d.get("max_mb", 64)),
            "session_env": {"vars": list(se.get("vars", [])),
                            "restart_units": list(se.get("restart_units", []))}}


def target(p: str) -> Path:
    return paths.HOME / p[2:] if p.startswith("~/") else paths.CONFIG / p


def is_glob(p: str) -> bool:
    return any(c in p for c in "*?[")


def expand(p: str) -> list[str]:
    """The listed path, or for a glob pattern (hash-named theme folders) the
    paths it matches now, written the same way ("~/..." or relative)."""
    if not is_glob(p):
        return [p]
    base = paths.HOME if p.startswith("~/") else paths.CONFIG
    pre = "~/" if p.startswith("~/") else ""
    return sorted(pre + str(Path(m).relative_to(base)) for m in _glob.glob(str(target(p))))


def _into_store(link: Path) -> bool:
    try:
        # a relative target is relative to the link's folder, not the cwd
        t = Path(os.path.normpath(os.path.join(link.parent, os.readlink(link))))
        store = Path(os.path.normpath(paths.STORE))
        return t.is_relative_to(store) or t.resolve().is_relative_to(store.resolve())
    except (OSError, RuntimeError):
        return False


def inside_store(t: Path) -> bool:
    """True if t or one of its parents is a link into the store (that
    profile's own files: never saved, restored or removed here)."""
    stop = {paths.HOME, paths.CONFIG, Path("/")}
    p = t
    while p not in stop and p != p.parent:
        if p.is_symlink() and _into_store(p):
            return True
        p = p.parent
    return False


def _size(t: Path) -> int:
    if t.is_symlink() or t.is_file():
        return t.lstat().st_size
    total = 0
    for root, _dirs, files in os.walk(t):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def _only_regular(src: str, names: list[str]) -> list[str]:
    """copytree ignore: sockets, FIFOs and devices a shell leaves in its state
    folder can't be copied (a FIFO would even block the copy)."""
    import stat
    out = []
    for n in names:
        try:
            m = os.lstat(os.path.join(src, n)).st_mode
        except OSError:
            continue
        if not (stat.S_ISREG(m) or stat.S_ISDIR(m) or stat.S_ISLNK(m)):
            out.append(n)
    return out


def has_copy(rid: str) -> bool:
    """Whether profile `rid` has a saved copy restore() would put back."""
    return (runtime_dir() / rid / "manifest.json").is_file()


def _remove(t: Path) -> None:
    if t.is_symlink() or t.is_file():
        t.unlink()
    elif t.is_dir():
        shutil.rmtree(t)


def _dconf(args: list[str], stdin: str | None = None) -> str | None:
    """Run dconf; None when it isn't there or fails. dconf is per user, not
    per home folder, so it is never run when shell-hub works on another home
    (tests, a fake home)."""
    if paths.HOME.resolve() != Path.home().resolve():
        return None
    try:
        r = subprocess.run(["dconf", *args], input=stdin, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def save(rid: str, log=print) -> int:
    """Save the listed paths' current state as profile `rid`'s copy. Raises
    OSError when something can't be copied: the switcher then must not
    restore the next profile's copy over files that weren't saved."""
    cfg = load_list()
    base = runtime_dir() / rid
    tmp = runtime_dir() / f".{rid}.tmp"
    if tmp.exists():
        shutil.rmtree(tmp)
    (tmp / "files").mkdir(parents=True)
    kinds: dict[str, str] = {}
    entries = []
    for p in cfg["paths"]:
        if is_glob(p):
            kinds[p] = "glob"
        entries += expand(p)
    for p in entries:
        t = target(p)
        if inside_store(t):
            continue
        dst = tmp / "files" / p
        if t.is_symlink():
            kinds[p] = "link"
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(os.readlink(t), dst)
        elif not t.exists():
            kinds[p] = "absent"
        elif _size(t) > cfg["max_mb"] * 1024 * 1024:
            kinds[p] = "large"
            log(f"  runtime: {p} is over {cfg['max_mb']:g} MB, left alone")
        elif t.is_dir():
            kinds[p] = "dir"
            shutil.copytree(t, dst, symlinks=True, ignore=_only_regular)
        elif t.is_file():
            kinds[p] = "file"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(t, dst, follow_symlinks=False)
        else:
            kinds[p] = "large"              # a socket or FIFO: left alone
            log(f"  runtime: {p} is not a file or folder, left alone")
    dconf = {}
    for i, d in enumerate(cfg["dconf"]):
        out = _dconf(["dump", d])
        if out is not None:
            f = tmp / "dconf" / f"{i}.ini"
            f.parent.mkdir(exist_ok=True)
            f.write_text(out)
            dconf[d] = f.name
    (tmp / "manifest.json").write_text(json.dumps({"paths": kinds, "dconf": dconf}, indent=1))
    if base.exists():
        shutil.rmtree(base)
    tmp.rename(base)
    saved = sum(1 for k in kinds.values() if k not in ("absent", "large", "glob"))
    log(f"  runtime: saved {saved} of {len(cfg['paths'])} listed paths for {rid}")
    return saved


def restore(rid: str, log=print) -> tuple[int, int]:
    """Put profile `rid`'s saved copy back. Returns (restored, removed).
    Without a saved copy (first visit) nothing changes."""
    base = runtime_dir() / rid
    try:
        man = json.loads((base / "manifest.json").read_text())
    except (OSError, ValueError):
        log(f"  runtime: no saved files for {rid} (first visit), nothing restored")
        return (0, 0)
    restored = removed = 0
    saved_paths = man.get("paths", {})
    for p, kind in saved_paths.items():
        if kind == "glob":
            # matches this profile didn't have when it was left
            for rel in expand(p):
                t = target(rel)
                if rel not in saved_paths and not inside_store(t):
                    try:
                        _remove(t)
                        removed += 1
                    except OSError as e:
                        log(f"  runtime: could not remove {rel}: {e}")
            continue
        t = target(p)
        if kind == "large" or inside_store(t):
            continue
        src = base / "files" / p
        try:
            if kind == "absent":
                if t.exists() or t.is_symlink():
                    _remove(t)
                    removed += 1
                continue
            if not (src.exists() or src.is_symlink()):
                continue
            if t.exists() or t.is_symlink():
                _remove(t)
            t.parent.mkdir(parents=True, exist_ok=True)
            if kind == "link":
                os.symlink(os.readlink(src), t)
            elif kind == "dir":
                shutil.copytree(src, t, symlinks=True)
            else:
                shutil.copy2(src, t, follow_symlinks=False)
            restored += 1
        except OSError as e:
            log(f"  runtime: could not restore {p}: {e}")
    for d, name in man.get("dconf", {}).items():
        f = base / "dconf" / name
        if f.exists():
            _dconf(["reset", "-f", d])
            _dconf(["load", d], f.read_text())
    log(f"  runtime: restored {restored} paths for {rid}, removed {removed} it never had")
    return (restored, removed)


def _run(args: list[str]) -> str | None:
    """stdout of a command, None when it isn't there or fails."""
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def _hyprland_env() -> dict[str, str] | None:
    """The environment this session's Hyprland was started with (its
    /proc/<pid>/environ: what the login gave it, before any shell ran)."""
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    out = _run(["hyprctl", "instances", "-j"]) if sig else None
    try:
        pid = next(i["pid"] for i in json.loads(out or "[]") if i.get("instance") == sig)
        raw = Path(f"/proc/{pid}/environ").read_bytes()
    except (StopIteration, ValueError, KeyError, TypeError, OSError):
        return None
    return dict(kv.split("=", 1) for kv in raw.decode(errors="replace").split("\0") if "=" in kv)


def restore_session_env(log=print) -> list[str]:
    """Put the listed variables in systemd's and D-Bus's activation
    environment back to Hyprland's own values, and try-restart the listed
    units if any changed. Some shells rewrite them for the whole session
    (hyprdesk: XDG_CURRENT_DESKTOP=hyprdesk:Hyprland, then restarts the
    portal), which outlives the profile. Called once the old profile's
    processes are gone. Returns the variables put back."""
    if paths.HOME.resolve() != Path.home().resolve():
        return []                       # a fake home (tests): not this session
    se = load_list()["session_env"]
    base = _hyprland_env()
    shown = _run(["systemctl", "--user", "show-environment"])
    if not se["vars"] or base is None or shown is None:
        return []
    now = dict(ln.split("=", 1) for ln in shown.splitlines() if "=" in ln)
    fixed = []
    for var in se["vars"]:
        if var not in base or now.get(var) == base[var]:
            continue
        pair = f"{var}={base[var]}"
        if _run(["systemctl", "--user", "set-environment", pair]) is None:
            log(f"  session env: could not set {pair} in systemd")
            continue
        _run(["dbus-update-activation-environment", pair])
        log(f"  session env: {var} back to {base[var]!r} (was {now.get(var)!r})")
        fixed.append(var)
    if fixed:
        for unit in se["restart_units"]:
            _run(["systemctl", "--user", "try-restart", unit])
            log(f"  session env: try-restart {unit}")
    return fixed


def _lua_str(s: str) -> str:
    n = 1
    while f"]{'=' * n}]" in s:
        n += 1
    return f"[{'=' * n}[{s}]{'=' * n}]"


def _hypr_eval(lua: str) -> bool:
    return (_run(["hyprctl", "eval", lua]) or "").strip() == "ok"


def _hypr_live_env(names: list[str]) -> dict[str, str] | None:
    """Hyprland's current values of `names` (its Lua writes them to a file:
    `hyprctl eval` answers only "ok")."""
    out = runtime_dir() / ".hyprenv"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    lua = (f"local f = io.open({_lua_str(str(out))}, 'w') "
           f"for _, k in ipairs({{{', '.join(_lua_str(n) for n in names)}}}) do "
           "local v = os.getenv(k) if v then f:write(k, '\\0', v, '\\0') end end f:close()")
    if not _hypr_eval(lua):
        return None
    try:
        parts = out.read_bytes().decode(errors="replace").split("\0")
    except OSError:
        return None
    return dict(zip(parts[0::2], parts[1::2]))


def restore_hypr_env(log=print) -> list[str]:
    """Put the variables Hyprland was started with back to those values.
    Profiles' configs set variables with hl.env, Hyprland keeps them after a
    switch, and apps started from binds inherit them (a PATH that grew with
    every profile, another shell's SSH_AUTH_SOCK). Called before the next
    profile's config loads, which then sets its own. Variables a profile
    added can't be unset from Hyprland's Lua; they stay until the next login."""
    if paths.HOME.resolve() != Path.home().resolve():
        return []                       # a fake home (tests): not this session
    try:
        with open(LIST, "rb") as fh:
            cfg = tomllib.load(fh).get("hyprland_env", {})
    except OSError:
        cfg = {}
    if not cfg.get("restore", True):
        return []
    base = _hyprland_env()
    if not base:
        return []
    names = sorted(k for k in base if k not in set(cfg.get("skip", [])))
    live = _hypr_live_env(names)
    if live is None:
        log("  hyprland env: could not read it, left as it is")
        return []
    changed = [k for k in names if live.get(k) != base[k]]
    if changed and _hypr_eval(" ".join(f"hl.env({_lua_str(k)}, {_lua_str(base[k])})" for k in changed)):
        log(f"  hyprland env: {', '.join(changed)} back to how Hyprland started")
        return changed
    return []


def fingerprint() -> dict[str, str]:
    """Kind + size + mtime of every listed path (for tools/live-test.sh)."""
    out = {}
    entries = []
    for p in load_list()["paths"]:
        if is_glob(p):
            out[p] = "glob:" + ",".join(expand(p))
        entries += expand(p)
    for p in entries:
        t = target(p)
        if t.is_symlink():
            out[p] = "link:" + os.readlink(t)
        elif not t.exists():
            out[p] = "absent"
        elif t.is_dir():
            items = []
            for root, _d, files in os.walk(t):
                for f in sorted(files):
                    fp = os.path.join(root, f)
                    try:
                        st = os.lstat(fp)
                        items.append(f"{os.path.relpath(fp, t)}:{st.st_size}:{int(st.st_mtime)}")
                    except OSError:
                        pass
            out[p] = "dir:" + hashlib.sha1("\n".join(sorted(items)).encode()).hexdigest()[:16]
        else:
            st = t.lstat()
            out[p] = f"file:{st.st_size}:{int(st.st_mtime)}"
    return out


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["fingerprint"]:
        print(json.dumps(fingerprint(), indent=1, sort_keys=True))
