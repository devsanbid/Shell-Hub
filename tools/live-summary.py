#!/usr/bin/env python3
"""One line per live test from build/live/<id>.txt (written by tools/live-test.sh).

    python3 tools/live-summary.py [id ...]       default: every report

Columns: switch result, layer namespaces seen per monitor, config errors,
error lines in the shell's own output (~/.config/shell-hub/logs/<id>.log),
whether the back profile came back with every process running, leftover
processes, windows left open, files changed outside the store, dconf keys
changed.
"""
import re
import sys
from pathlib import Path

LIVE = Path(__file__).resolve().parent.parent / "build" / "live"


def sections(text: str) -> dict[str, list[str]]:
    out, cur = {}, None
    for line in text.splitlines():
        if line.startswith("## "):
            cur = line[3:].strip()
            out[cur] = []
        elif cur is not None and line.strip():
            out[cur].append(line)
    return out


def summary(path: Path) -> dict:
    s = sections(path.read_text(errors="replace"))
    sw = s.get("switch", [])
    rc = next((ln.split("=", 1)[1] for ln in sw if ln.startswith("rc=")), "?")
    refused = any("refus" in ln.lower() or "verify" in ln.lower() and "fail" in ln.lower() for ln in sw)
    layers = s.get("layers (namespace per monitor)", [])
    ns = set()
    for ln in layers:
        ns.update(re.findall(r"'([^']+)'", ln))
    back = s.get("back: status", [])
    back_ok = bool(back) and not any(ln.strip().startswith("-") for ln in back[1:])
    key = next((k for k in s if k.startswith("files changed")), None)
    return {
        "id": path.stem,
        "rc": rc + (" REFUSED" if refused else ""),
        "layers": len(ns),
        "errors": len(next((v for k, v in s.items() if k.startswith("shell output: errors")), [])),
        "cfgerr": len(s.get("configerrors", [])),
        "back": "LOCKED" if any(k.startswith("LOCKED") for k in s) else "ok" if back_ok else "CHECK",
        "leftovers": len(s.get("leftovers: processes started during the test that are still running", []))
                     + len(s.get("leftovers: the tested profile's processes still running", [])),
        "windows": len(s.get("windows opened during the test and still open", [])),
        "files": len(s.get(key, [])) if key else 0,
        "dconf": len(s.get("dconf keys changed (put back)", [])),
        "notback": len(next((v for k, v in s.items() if k.startswith("listed runtime files not back")), [])),
    }


def main(argv: list[str]) -> int:
    paths = [LIVE / f"{a}.txt" for a in argv] if argv else sorted(LIVE.glob("*.txt"))
    cols = ["id", "rc", "layers", "cfgerr", "errors", "back", "leftovers", "windows", "files", "dconf", "notback"]
    rows = [summary(p) for p in paths if p.exists()]
    width = {c: max(len(c), *(len(str(r[c])) for r in rows)) if rows else len(c) for c in cols}
    print("  ".join(c.ljust(width[c]) for c in cols))
    for r in rows:
        print("  ".join(str(r[c]).ljust(width[c]) for c in cols))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
