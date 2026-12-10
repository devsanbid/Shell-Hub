"""Hyprland plugins shell-hub builds on this PC and loads in every shell.

What each plugin is, where its source comes from and the settings center's
rows are data (data/plugins.toml). This module builds a plugin, says whether
the build still fits the running Hyprland, and keeps its on/off switch and
options in the global layer (global.lua `plugins`, written by global_layer).
common/global_apply.lua loads every plugin that is on with `hl.plugin.load`,
so it works in whatever shell is active; a config reload that no longer
declares it unloads it.

Where things go (none of it is in the repo or shipped):

    ~/.cache/shell-hub/src/<id>                 the author's source (git)
    ~/.local/share/shell-hub/toolchains/<dir>   build tools from [[plugin.download]]
    ~/.local/share/shell-hub/plugins/<id>/      the build: <id>-<commit>-<hyprland>.so,
                                                its data files, and build.lua (the stamp
                                                global_apply.lua reads)
    ~/.config/shell-hub/logs/plugin-<id>.log    the last build's output

A new build gets a new file name, so a reload makes Hyprland swap the
loaded plugin for the new one; the file it has open is never written over.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import time
import tomllib
import urllib.request
from pathlib import Path

from . import arch, distro, global_layer, paths

DATA = paths.PROJECT / "data" / "plugins.toml"
SHARE = paths._xdg("XDG_DATA_HOME", paths.HOME / ".local" / "share") / "shell-hub"
BUILDS = SHARE / "plugins"
TOOLCHAINS = SHARE / "toolchains"
KINDS = ("switch", "choice")


class BuildError(RuntimeError):
    pass


# --- data ---------------------------------------------------------------------

def specs() -> list[dict]:
    try:
        with open(DATA, "rb") as fh:
            data = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return []
    out = []
    for p in data.get("plugin", []):
        if not isinstance(p, dict) or not p.get("id") or not p.get("repo"):
            continue
        p = dict(p)
        p["item"] = [it for it in p.get("item", []) if isinstance(it, dict) and it.get("option")
                     and it.get("kind") in KINDS]
        out.append(p)
    return out


def spec(pid: str) -> dict:
    for p in specs():
        if p["id"] == pid:
            return p
    raise KeyError(f"no plugin called {pid!r} (data/plugins.toml)")


def item(pid: str, option: str) -> dict:
    for it in spec(pid)["item"]:
        if it["option"] == option:
            return it
    raise KeyError(f"{pid} has no row for {option!r}")


# --- paths ----------------------------------------------------------------------

def build_dir(pid: str) -> Path:
    return BUILDS / pid


def stamp_path(pid: str) -> Path:
    return build_dir(pid) / "build.lua"


def source_dir(pid: str) -> Path:
    return paths.CACHE / pid


def log_path(pid: str) -> Path:
    return paths.LOGS / f"plugin-{pid}.log"


# --- state ----------------------------------------------------------------------

def stamp(pid: str) -> dict:
    """What the last build wrote: so, hyprland, hyprland_commit, commit, built …
    ({} when it was never built or its file is gone)."""
    p = stamp_path(pid)
    if not p.exists():
        return {}
    from .adapters import lua_table
    try:
        got = lua_table.dump(p)
    except Exception:
        return {}
    if not isinstance(got, dict) or not got.get("so") or not Path(got["so"]).exists():
        return {}
    return got


def hyprland_now() -> dict:
    """{"version", "commit"} of the running Hyprland, else of the installed one."""
    try:
        res = subprocess.run(["hyprctl", "version", "-j"], capture_output=True, text=True, timeout=5)
        d = json.loads(res.stdout) if res.returncode == 0 else {}
        if d.get("version"):
            return {"version": d["version"], "commit": d.get("commit", "")}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    try:
        res = subprocess.run(["Hyprland", "--version"], capture_output=True, text=True, timeout=5)
        out = res.stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    import re
    v = re.search(r"Tag: v?([0-9][0-9.]*)", out) or re.search(r"Hyprland ([0-9][0-9.]*)", out)
    c = re.search(r"at commit ([0-9a-f]{7,40})", out)
    return {"version": v.group(1) if v else "", "commit": c.group(1) if c else ""}


def status(pid: str, now: dict | None = None) -> dict:
    """built: there is a build; fits: it was made for the Hyprland you have
    (same commit, or the same version when a commit is unknown); on: the
    global layer loads it; loaded: Hyprland has it now."""
    st = stamp(pid)
    now = hyprland_now() if now is None else now
    fits = False
    if st:
        if st.get("hyprland_commit") and now.get("commit"):
            fits = st["hyprland_commit"] == now["commit"]
        else:
            fits = bool(now.get("version")) and st.get("hyprland") == now.get("version")
    return {"built": bool(st), "fits": fits, "stamp": st, "now": now, "on": is_on(pid),
            "loaded": loaded(pid)}


def loaded(pid: str) -> bool:
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return False
    try:
        res = subprocess.run(["hyprctl", "plugin", "list", "-j"], capture_output=True, text=True, timeout=5)
        got = json.loads(res.stdout) if res.returncode == 0 else []
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False
    return any(isinstance(p, dict) and p.get("name") == pid for p in got)


def _want_packages(pid: str) -> list[str]:
    p = spec(pid)
    want = list(p.get("dnf", []))
    for c in p.get("copr", []):
        want += list(c.get("packages", []))
    return want


def missing_packages(pid: str) -> list[str]:
    """Build dependencies that aren't installed (system packages)."""
    want = _want_packages(pid)
    if not want:
        return []
    d = distro.current()
    if d == distro.ARCH:
        translated, _skipped, _renamed = arch.load().translate(want)
        return [w for w in translated
                if subprocess.run(["pacman", "-Q", "--", w], capture_output=True).returncode != 0]
    if d != distro.FEDORA or not shutil.which("rpm"):
        return []
    return [w for w in want
            if subprocess.run(["rpm", "-q", "--whatprovides", w], capture_output=True).returncode != 0]


def install_command(pid: str, missing: list[str] | None = None) -> str:
    """The one command that installs what a build still needs."""
    p = spec(pid)
    missing = missing_packages(pid) if missing is None else missing
    if not missing:
        return ""
    if distro.current() == distro.ARCH:
        m = arch.load()
        repo = [w for w in missing if not m.is_aur(w)]
        aur = [w for w in missing if m.is_aur(w)]
        cmds = []
        if repo:
            cmds.append("sudo pacman -S --needed --noconfirm " + " ".join(repo))
        if aur:
            helper = distro.aur_helper()
            cmds.append((helper or "yay") + " -S --needed --noconfirm " + " ".join(aur))
        return " && ".join(cmds)
    cmds = []
    for c in p.get("copr", []):
        if set(c.get("packages", [])) & set(missing):
            cmds.append(f"sudo dnf copr enable -y {c['repo']}")
    cmds.append("sudo dnf install " + " ".join(missing))
    return " && ".join(cmds)


# --- on/off and options (global.lua) ----------------------------------------------

def is_on(pid: str, g: dict | None = None) -> bool:
    g = g or global_layer.load()
    return (g["plugins"].get(pid) or {}).get("on") is True


def value(pid: str, option: str, g: dict | None = None):
    """The option's value for every shell: global.lua's, else the plugin's default."""
    g = g or global_layer.load()
    node = (g["plugins"].get(pid) or {}).get("settings") or {}
    for part in option.split("."):
        if not isinstance(node, dict) or part not in node:
            return item(pid, option).get("default")
        node = node[part]
    return node


def set_on(pid: str, on: bool) -> str:
    """Turn it on or off in every shell and reload Hyprland (which loads or
    unloads it). Returns "" or a note."""
    spec(pid)
    global_layer.set_plugin(pid, on=on)
    return global_layer.apply_live()


def set_option(pid: str, option: str, v) -> str:
    """Save one option and show it at once when the plugin is loaded."""
    it = item(pid, option)
    if it["kind"] == "switch":
        v = bool(v)
    elif it["kind"] == "choice" and v not in [c[1] for c in it.get("choices", [])]:
        raise ValueError(f"{option}: {v!r} is not one of its choices")
    global_layer.set_plugin_option(pid, option, v)
    return preview(pid, option, v)


def preview(pid: str, option: str, v) -> str:
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") or not loaded(pid):
        return ""
    table = v
    for part in reversed(["plugin", pid, *option.split(".")]):
        table = {part: table}
    lua = "hl.config(" + global_layer._inline(table) + ")"
    try:
        res = subprocess.run(["hyprctl", "eval", lua], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"hyprctl eval failed: {e}"
    out = (res.stdout + res.stderr).strip()
    return "" if res.returncode == 0 and not out.startswith("error") else (out or "hyprctl eval failed")


# --- building ---------------------------------------------------------------------

def _run(argv: list[str], log, cwd: Path | None = None, env: dict | None = None) -> None:
    log(f"$ {' '.join(argv)}\n")
    with subprocess.Popen(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, bufsize=1) as proc:
        for line in proc.stdout:
            log(line)
    if proc.returncode != 0:
        raise BuildError(f"{argv[0]} {argv[1] if len(argv) > 1 else ''} failed (exit {proc.returncode})")


def fetch_source(p: dict, log, commit: str | None = None) -> Path:
    src = source_dir(p["id"])
    commit = commit or p["commit"]
    if not (src / ".git").exists():
        src.parent.mkdir(parents=True, exist_ok=True)
        _run(["git", "clone", "--filter=blob:none", "--no-checkout", p["repo"], str(src)], log)
    have = subprocess.run(["git", "-C", str(src), "cat-file", "-e", f"{commit}^{{commit}}"],
                          capture_output=True).returncode == 0
    if not have:
        _run(["git", "-C", str(src), "fetch", "--filter=blob:none", "origin", commit], log)
    _run(["git", "-C", str(src), "checkout", "--force", "--detach", commit], log)
    return src


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_download(d: dict, log) -> Path:
    """A build tool from [[plugin.download]], checked against its sha256 and
    unpacked into TOOLCHAINS (kept for the next build)."""
    dest = TOOLCHAINS / d["dir"]
    if dest.is_dir():
        return dest
    TOOLCHAINS.mkdir(parents=True, exist_ok=True)
    part = TOOLCHAINS / (d["dir"] + ".download")
    log(f"Downloading {d.get('title', d['name'])}: {d['url']}\n")
    with urllib.request.urlopen(d["url"], timeout=60) as resp, open(part, "wb") as out:
        shutil.copyfileobj(resp, out, 1 << 20)
    got = _sha256(part)
    if got != d["sha256"].lower():
        part.unlink(missing_ok=True)
        raise BuildError(f"{d['url']}: sha256 {got} is not the expected {d['sha256']}: not used")
    log(f"sha256 OK ({got})\n")
    tmp = TOOLCHAINS / (d["dir"] + ".unpacking")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    try:
        with tarfile.open(part) as tf:
            tf.extractall(tmp, filter="data")       # no absolute paths, links out or devices
        if not (tmp / d["dir"]).is_dir():
            raise BuildError(f"{d['url']} did not unpack to {d['dir']}")
        (tmp / d["dir"]).rename(dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        part.unlink(missing_ok=True)
    return dest


def _fill(text: str, values: dict) -> str:
    for k, v in values.items():
        text = text.replace("{" + k + "}", str(v))
    return text


def build(pid: str, log=None, commit: str | None = None) -> dict:
    """Fetch, build and install plugin `pid` for the Hyprland on this PC.
    Returns the new stamp. Raises BuildError (the log says more)."""
    p = spec(pid)
    paths.LOGS.mkdir(parents=True, exist_ok=True)
    logfile = open(log_path(pid), "w")

    def out(s: str):
        logfile.write(s)
        logfile.flush()
        if log:
            log(s)
    try:
        out(f"shell-hub plugin build {pid} ({time.strftime('%Y-%m-%d %H:%M')})\n")
        missing = missing_packages(pid)
        if missing:
            raise BuildError("missing build dependencies: " + " ".join(missing) +
                             f"\nInstall them with: {install_command(pid, missing)}")
        now = hyprland_now()
        if not now.get("version"):
            raise BuildError("can't tell which Hyprland is installed (hyprctl and Hyprland --version failed)")
        out(f"Hyprland {now['version']} ({now.get('commit', '')[:12]})\n")
        src = fetch_source(p, out, commit)
        rev = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True,
                             text=True).stdout.strip()
        tools = {d["name"]: fetch_download(d, out) for d in p.get("download", [])}
        env = dict(os.environ)
        for d in p.get("download", []):
            if d.get("env"):
                env[d["env"]] = str(tools[d["name"]])
        prefix = build_dir(pid)
        bld = src / "build"
        values = {"build": bld, "prefix": prefix, **tools}
        _run(["cmake", "-S", str(src), "-B", str(bld), *[_fill(a, values) for a in p.get("configure", [])]],
             out, env=env)
        _run(["cmake", "--build", str(bld), "--target", p.get("target", pid)], out, env=env)
        _run(["cmake", "--install", str(bld)], out, env=env)
        built = bld / p.get("output", f"{pid}.so")
        if not built.exists():
            raise BuildError(f"the build made no {built.name}")
        # a new name for each source and Hyprland build, so a reload swaps them
        so = prefix / f"{pid}-{rev[:12]}-{(now.get('commit') or now['version'])[:12]}.so"
        tmp = so.with_suffix(".so.part")
        shutil.copy2(built, tmp)
        os.replace(tmp, so)
        old = stamp(pid).get("so")
        st = {"so": str(so), "hyprland": now["version"], "hyprland_commit": now.get("commit", ""),
              "commit": rev, "built": time.strftime("%Y-%m-%d %H:%M"), "probe": p.get("probe", ""),
              "while_on": p.get("while_on", {})}
        write_stamp(pid, st)
        # keep the one Hyprland may still have open; older builds go
        for f in prefix.glob(f"{pid}-*.so"):
            if str(f) not in (str(so), old):
                f.unlink(missing_ok=True)
        out(f"Built {so}\n")
        return st
    except BuildError as e:
        out(f"\nFAILED: {e}\n")
        raise
    except Exception as e:
        out(f"\nFAILED: {e}\n")
        raise BuildError(str(e)) from e
    finally:
        logfile.close()


def write_stamp(pid: str, st: dict) -> None:
    from .adapters import atomic_write
    lines = [f"-- shell-hub plugin build of {pid}: written by `shell-hub plugin build {pid}`,",
             "-- read by common/global_apply.lua (loads `so` while the plugin is on and",
             "-- Hyprland is the version it was built for).",
             "return {"]
    for k, v in st.items():
        lines.append(f"  {global_layer._key(k)} = {global_layer._inline(v)},")
    lines += ["}", ""]
    build_dir(pid).mkdir(parents=True, exist_ok=True)
    atomic_write(stamp_path(pid), "\n".join(lines))


def remove(pid: str) -> str:
    """Turn it off and delete its build (the source cache and build tools stay)."""
    spec(pid)
    note = ""
    if is_on(pid):
        note = set_on(pid, False)
    shutil.rmtree(build_dir(pid), ignore_errors=True)
    return note
