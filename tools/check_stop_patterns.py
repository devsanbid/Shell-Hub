#!/usr/bin/env python3
"""Check every recipe's [run].stop patterns against the processes its
[run].start commands create (simulated argv, no processes are started).

    PYTHONPATH=. python3 tools/check_stop_patterns.py [id ...] [--all]

For each start command it prints the argv the long-running process will have
(after Hyprland's `sh -c`, env prefixes, `exec`, `a || b`) and the stop
pattern that matches it, or LEAK when none does. A start command that is a
one-shot (it exits by itself, like `hyprctl setcursor`) is listed in the
recipe's [run].oneshot and skipped; so is one in [run].shared (a session
service every shell may use, deliberately left running, like gnome-keyring).
A launcher whose real process can't be guessed from the command (hyde-shell
dispatching to a script) is described in [run.spawns]: start command -> the
command line(s) of what it leaves running. A wrapper script ending in
`exec prog "$@"` is followed automatically (staged copy).
Patterns that match none of the simulated
processes are listed as UNUSED; that is fine when they target a process the
shell spawns itself (e.g. `caelestia shell -d` runs `qs -c caelestia`).
Rules for patterns: shellhub/procs.py.
"""
from __future__ import annotations

import os
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from shellhub import paths, procs, recipe  # noqa: E402

HOME = os.path.expanduser("~")


def _expand(cmd: str) -> str:
    return cmd.replace("$HOME", HOME).replace("${HOME}", HOME).replace("~/", HOME + "/")


OPS = {"||", "&&", ";", "|", "&"}


def _tokens(cmd: str) -> list[str] | None:
    lx = shlex.shlex(cmd, posix=True, punctuation_chars=";&|")
    lx.whitespace_split = True
    try:
        return list(lx)
    except ValueError:
        return None


def simulate(cmd: str) -> list[str] | None:
    """The argv of the process a start command leaves running (best guess),
    or None if it's an inline shell wrapper that stays around."""
    toks = _tokens(_expand(cmd).strip())
    if not toks:
        return None
    # `a || b`, `a && b`, `a; b` at the top level: bash runs the last one
    # as the long-lived process (exec'd for a simple command)
    seg: list[str] = []
    for t in toks:
        if t in OPS:
            seg = []
        else:
            seg.append(t)
    argv = seg or toks
    while argv and (argv[0] in ("env", "exec", "nohup", "setsid")
                    or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", argv[0])):
        argv = argv[1:]
    if not argv:
        return None
    if os.path.basename(argv[0]) in ("sh", "bash") and len(argv) >= 3 and argv[1] == "-c":
        return simulate(argv[2]) if re.search(r"(^|[;&|]\s*)exec\s", argv[2]) else None
    # scripts run through their shebang interpreter
    if argv[0].endswith(".sh") or "/scripts/" in argv[0]:
        return ["bash"] + argv
    if argv[0].endswith(".py"):
        return ["python3"] + argv
    return argv


def _staged(rid: str, path: str) -> Path | None:
    """The staged copy of a script the profile runs from ~/.config or ~/."""
    for owned_root, sub in ((paths.CONFIG, "config"), (paths.HOME, "home")):
        try:
            rel = Path(path).relative_to(owned_root)
        except ValueError:
            continue
        f = paths.STORE / rid / sub / rel
        if f.is_file():
            return f
    return None


def follow_exec(rid: str, argv: list[str]) -> list[str]:
    """A wrapper script whose last command is `exec prog ... "$@"` becomes
    that program (shiori's quickshell.sh -> qs -c shiori ...)."""
    if argv[0] != "bash" or len(argv) < 2:
        return argv
    f = _staged(rid, argv[1])
    if not f:
        return argv
    lines = [l.strip() for l in f.read_text(errors="replace").splitlines()
             if l.strip() and not l.strip().startswith("#")]
    if not lines or not lines[-1].startswith("exec "):
        return argv
    last = lines[-1][5:].replace('"$@"', " ".join(shlex.quote(a) for a in argv[2:]))
    return simulate(last) or argv


def check(r: recipe.Recipe) -> list[str]:
    out = []
    stop = r.stop
    oneshot = set(r.get("run", "oneshot", default=[]) or []) | set(r.get("run", "shared", default=[]) or [])
    used = set()
    for cmd in r.get("run", "start", default=[]) or []:
        if cmd in oneshot:
            continue
        spawns = r.get("run", "spawns", default={}) or {}
        if cmd in spawns:
            sp = spawns[cmd]
            argvs = [simulate(c) for c in ([sp] if isinstance(sp, str) else sp)]
        else:
            argvs = [simulate(cmd)]
        for argv in argvs:
            out.append(_check_one(r, cmd, argv, stop, used))
    for p in stop:
        if p not in used:
            out.append(f"  UNUSED {p}")
    return out


def _check_one(r, cmd, argv, stop, used) -> str:
    if argv is None:
        return f"  WRAPPER {cmd}"
    argv = follow_exec(r.id, argv)
    hit = [p for p in stop if procs.matches(p, argv)]
    if not hit and argv[0] == "bash":
        # a wrapper script that execs the rest of its arguments
        # (`qs-nothp qs -c x`); only scripts, never `wl-paste --watch cmd`
        for i in range(2, len(argv)):
            hit = [p for p in stop if procs.matches(p, argv[i:])]
            if hit:
                break
    used.update(hit)
    shown = " ".join(argv)
    if len(shown) > 110:
        shown = shown[:107] + "..."
    return f"  {'ok   ' if hit else 'LEAK '} {shown}" + (f"   <- {hit[0]}" if hit else "")


def main(argv: list[str]) -> int:
    ids = [a for a in argv if not a.startswith("-")]
    rs = [recipe.load(i) for i in ids] if ids else [x for x in recipe.all_recipes() if x.stop or x.start]
    bad = 0
    for r in rs:
        lines = check(r)
        bad += sum(1 for l in lines if "LEAK" in l or "WRAPPER" in l)
        print(f"{r.id}")
        print("\n".join(lines))
    print(f"\n{bad} leak/wrapper lines")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
