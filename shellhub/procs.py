"""Finding and stopping a profile's processes.

A stop pattern (recipe [run].stop, daemons.toml `match`) is a regular
expression that names a PROGRAM, optionally followed by its arguments:

    qs -c ii                     the program qs with arguments "-c ii"
    ^noctalia$                   exactly the program noctalia (any directory)
    hypr/scripts/MonitorWatcher.sh   a script, however it was started
    ^qs .*quickshell/qs-hyprview     qs with that path somewhere in its arguments

It is searched in the process's program line: the program followed by its
arguments, where the program is argv[0], or the script when argv[0] is an
interpreter running a script file (`bash /path/x.sh` -> "/path/x.sh",
`python3 -u main.py --x` -> "main.py --x"). The match must START inside
the program, so a pattern can't hit a process that merely mentions it in
its arguments (`grep "qs -c ii"`, `kitty -e qs -c ii`, an editor). Processes
running inline code (`bash -c '…'`, `python3 -c …`, `node -e …`) are never
matched: their text says nothing about what they are. Only the user's own
processes are considered, never shell-hub itself or the processes that
started it.

`^name` is shorthand for `^(\\S*/)?name`: the program name with or without
a directory.

Stopping a matched process also stops what it started (supervisor scripts'
children hold lock files), except a started process that has a window
open, and what runs under it: an app or terminal opened from the bar or
launcher is the user's, not the shell's.
"""
from __future__ import annotations

import functools
import json
import os
import re
import signal
import sys
import time
from dataclasses import dataclass, field

SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "mksh", "fish", "busybox"}
INTERP_RE = re.compile(r"^(?:python[\d.]*|node|nodejs|lua[\d.]*|luajit|perl|ruby|gjs)$")


@dataclass
class Proc:
    pid: int
    ppid: int
    argv: list[str]
    start: str = ""                     # /proc/<pid>/stat field 22, to spot pid reuse
    children: list[int] = field(default_factory=list)


def _inline_flag(interp: str, arg: str) -> bool:
    if arg in ("--command", "--eval", "--print"):
        return True
    if not arg.startswith("-") or arg.startswith("--"):
        return False
    flags = arg[1:]
    if interp in SHELLS or interp.startswith("python") or interp == "gjs":
        return "c" in flags
    return "e" in flags or "E" in flags or (interp in ("node", "nodejs") and "p" in flags)


def program_line(argv: list[str]) -> tuple[str, int] | None:
    """(line, end of the program part) or None for inline-code processes."""
    if not argv:
        return None
    a0 = os.path.basename(argv[0])
    if a0 in SHELLS or INTERP_RE.match(a0):
        i = 1
        while i < len(argv):
            x = argv[i]
            if x == "--":
                i += 1
                break
            if x.startswith("-") and x != "-":
                if _inline_flag(a0, x):
                    return None
                if x == "-m" and a0.startswith("python") and i + 1 < len(argv):
                    i += 1          # `python3 -m pkg.mod`: the module is the program
                    break
                i += 1
                continue
            break
        if i < len(argv):
            argv = argv[i:]
    line = " ".join(argv)
    return line, len(argv[0])


def expand(pattern: str) -> str:
    if pattern.startswith("^") and not pattern.startswith("^("):
        return r"^(\S*/)?" + pattern[1:]
    return pattern


@functools.lru_cache(maxsize=512)
def compiled(pattern: str) -> re.Pattern | None:
    """The pattern compiled, or None (with a warning) when it isn't a valid
    regular expression: a typo in one recipe or daemons.toml must not stop
    a switch half-way."""
    try:
        return re.compile(expand(pattern))
    except (re.error, TypeError) as e:
        print(f"shell-hub: ignoring bad stop pattern {pattern!r}: {e}", file=sys.stderr)
        return None


def matches(pattern: str, argv: list[str]) -> bool:
    rx = compiled(pattern)
    pl = program_line(argv)
    if rx is None or pl is None:
        return False
    line, end = pl
    m = rx.search(line)
    return bool(m) and m.start() < end


def _read(pid: int) -> Proc | None:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            raw = fh.read()
        with open(f"/proc/{pid}/stat") as fh:
            stat = fh.read()
    except OSError:
        return None
    argv = [a.decode(errors="replace") for a in raw.split(b"\0") if a]
    rest = stat.rsplit(")", 1)[1].split()
    return Proc(pid, int(rest[1]), argv, rest[19] if len(rest) > 19 else "")


def table() -> dict[int, Proc]:
    """The user's processes (kernel threads and zombies have no argv)."""
    uid = os.getuid()
    out: dict[int, Proc] = {}
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            if os.stat(f"/proc/{d}").st_uid != uid:
                continue
        except OSError:
            continue
        p = _read(int(d))
        if p and p.argv:
            out[p.pid] = p
    for p in out.values():
        if p.ppid in out:
            out[p.ppid].children.append(p.pid)
    return out


def ancestors(pid: int | None = None) -> set[int]:
    """This process and everything above it."""
    pid = pid or os.getpid()
    out = set()
    while pid > 1 and pid not in out:
        out.add(pid)
        p = _read(pid)
        if not p:
            break
        pid = p.ppid
    return out


def find(patterns: list[str], procs: dict[int, Proc] | None = None,
         exclude: set[int] | None = None) -> dict[str, list[int]]:
    """pattern -> matching pids."""
    procs = table() if procs is None else procs
    exclude = ancestors() if exclude is None else exclude
    out = {}
    for pat in patterns:
        hits = [p.pid for p in procs.values() if p.pid not in exclude and matches(pat, p.argv)]
        if hits:
            out[pat] = hits
    return out


def running(pattern: str) -> bool:
    return bool(find([pattern]))


def with_descendants(pids: list[int], procs: dict[int, Proc], exclude: set[int],
                     spare: set[int] | frozenset = frozenset()) -> list[int]:
    """The pids and everything they started, children first. A descendant in
    `spare` (it has a window: an app opened from the shell) is left out with
    everything under it; the pids themselves never are."""
    out: list[int] = []
    seen: set[int] = set()

    def walk(pid: int, root: bool) -> None:
        if pid in seen or pid in exclude or (not root and pid in spare):
            return
        seen.add(pid)
        for c in procs.get(pid, Proc(pid, 0, [])).children:
            walk(c, False)
        out.append(pid)

    for p in pids:
        walk(p, True)
    return out


def window_pids() -> set[int]:
    """Pids of the processes that have a window open in Hyprland (empty when
    there is no Hyprland or hyprctl can't say)."""
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return set()
    import subprocess
    try:
        r = subprocess.run(["hyprctl", "-j", "clients"], capture_output=True, text=True, timeout=5)
        return {c["pid"] for c in json.loads(r.stdout)
                if isinstance(c, dict) and isinstance(c.get("pid"), int) and c["pid"] > 1}
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        return set()


def service_unit(pid: int) -> str | None:
    """The systemd user service a process is the main process of, when that
    service is an app unit of its own (`systemd-run --user --unit=X`, a unit
    a shell installs). Killing such a process is not enough: with Restart=
    systemd starts it again a second later (HyDE's waybar). None for scopes,
    the session's own services (the compositor) and helpers inside a unit."""
    try:
        with open(f"/proc/{pid}/cgroup") as fh:
            path = fh.read().strip().splitlines()[-1].split("::", 1)[-1]
    except (OSError, IndexError):
        return None
    parts = path.split("/")
    unit = parts[-1]
    if "app.slice" not in parts or not unit.endswith(".service"):
        return None
    import subprocess
    try:
        r = subprocess.run(["systemctl", "--user", "show", "-p", "MainPID", "--value", unit],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return unit if r.stdout.strip() == str(pid) else None


def stop_units(units: list[str], dry: bool = False, log=print) -> None:
    for u in units:
        log(f"  {'(dry) ' if dry else ''}stop unit {u} (systemd would restart its process)")
    if units and not dry:
        import subprocess
        try:
            subprocess.run(["systemctl", "--user", "stop", *units], capture_output=True, timeout=15)
        except (OSError, subprocess.TimeoutExpired) as e:
            log(f"  could not stop {', '.join(units)}: {e}")


def _alive(p: Proc) -> bool:
    now = _read(p.pid)
    return bool(now) and now.start == p.start and bool(now.argv)


def stop(patterns: list[str], dry: bool = False, timeout: float = 3.0,
         log=print) -> list[int]:
    """SIGTERM every process the patterns match, plus their descendants
    (supervisor scripts leave children holding lock files otherwise); wait
    until they are gone, SIGKILL what is left after `timeout`. Waiting
    matters: the next shell can't take D-Bus names, lock files or layer
    namespaces the old one still holds."""
    procs = table()
    exclude = ancestors()
    hits = find(patterns, procs, exclude)
    if not hits:
        return []
    for pat, pids in hits.items():
        log(f"  {'(dry) ' if dry else ''}stop /{pat}/: " + ", ".join(
            f"{pid} {os.path.basename(procs[pid].argv[0])}" for pid in pids))
    matched = [p for ps in hits.values() for p in ps]
    windows = window_pids()
    victims = with_descendants(matched, procs, exclude, windows)
    kept = [p for p in with_descendants(matched, procs, exclude) if p not in victims]
    if kept:
        log(f"  {'(dry) ' if dry else ''}left running (a window is open): " + ", ".join(
            f"{pid} {os.path.basename(procs[pid].argv[0])}" for pid in kept if pid in windows))
    units = sorted({u for p in matched if (u := service_unit(p))})
    stop_units(units, dry, log)
    if dry:
        return victims
    for pid in victims:
        if pid in procs and not _alive(procs[pid]):
            continue                    # gone, and the pid may be someone else's now
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.monotonic() + timeout
    left = [procs[p] for p in victims if p in procs]
    while left and time.monotonic() < deadline:
        time.sleep(0.05)
        left = [p for p in left if _alive(p)]
    for p in left:
        log(f"  {p.pid} {os.path.basename(p.argv[0])} ignored SIGTERM for {timeout:.0f} s: SIGKILL")
        try:
            os.kill(p.pid, signal.SIGKILL)
        except OSError:
            pass
    return victims
