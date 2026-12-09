#!/usr/bin/env python3
"""Put shell-hub's own text in American spelling (word list: shellhub/spelling.py).

    tools/us_spelling.py               show what would change in shell-hub's files
    tools/us_spelling.py --write       change them
    tools/us_spelling.py [--write] FILE...   only these files

Markdown: front matter, code, [[links]], URLs and "quoted text" are left
alone. Never touched: upstream code and data (patches, recipes/data,
upstream/, manifests, survey.json text, the KoolDots originals), the GPL
text, and the names in PROTECT that other programs or files read.
"""
from __future__ import annotations

import argparse
import difflib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from shellhub.spelling import american  # noqa: E402

SKIP = re.compile(r"^(upstream|reference|build)/|^recipes/(patches|data)/|^survey\.json$|^manifests/"
                  r"|^LICENSE$|^repos\.txt$|^tools/vpointer/.*\.xml$|^profiles/kooldots-niri/originals/"
                  r"|^tools/us_spelling\.py$|^shellhub/spelling\.py$|^tests/test_spelling\.py$")
# Names other programs or files read, in the spelling their owners use.
PROTECT = [
    "caelestia-colours", "CaelestiaColours", "caelestia_colours", "colours.json",
    "border-colour-quotes.patch", "Colours/Tokens", "depth_analyse",
    '"colours"',                      # registry: topic word for upstream keys
    'colour = "rgba', '["colour"]',   # tests: an upstream-style key named colour
    "(s.colours,s.mode)",             # data/shell_wallpapers.toml: Caelestia's Python API
]
# shell-hub's own names, renamed with the text
RENAME = {
    "bind_behaviour": "bind_behavior", "normalise_section": "normalize_section",
    "NO_LICENCE": "NO_LICENSE", "keeps_inactive_colours": "keeps_inactive_colors",
    "def licence(": "def license_id(", "licence(repo)": "license_id(repo)",
}
MD_KEEP = re.compile(r"```.*?```|`[^`\n]*`|\[\[[^\]\n]*\]\]|https?://\S+|\"[^\"\n]*\"|“[^”\n]*”", re.S)


def convert_code(text: str) -> str:
    keep = {}

    def hold(m):
        keep[f"\x00{len(keep)}\x00"] = m.group()
        return f"\x00{len(keep) - 1}\x00"
    text = re.sub("|".join(map(re.escape, sorted(PROTECT, key=len, reverse=True))), hold, text)
    for a, b in RENAME.items():
        text = text.replace(a, b)
    text = american(text, names=True)
    for k, v in keep.items():
        text = text.replace(k, v)
    return text


def convert_md(text: str) -> str:
    head = ""
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            head, text = text[: end + 5], text[end + 5:]
    out, last = [], 0
    for m in MD_KEEP.finditer(text):
        out.append(american(text[last:m.start()], names=True))
        out.append(m.group())
        last = m.end()
    out.append(american(text[last:], names=True))
    return head + "".join(out)


def own_files() -> list[Path]:
    ls = subprocess.run(["git", "-C", str(ROOT), "ls-files", "--cached", "--others", "--exclude-standard"],
                        capture_output=True, text=True, check=True).stdout.split("\n")
    return [ROOT / f for f in ls if f and not SKIP.search(f) and (ROOT / f).is_file()]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--write", action="store_true")
    ap.add_argument("files", nargs="*", type=Path)
    a = ap.parse_args(argv)
    changed = 0
    for f in a.files or own_files():
        try:
            old = f.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        new = convert_md(old) if f.suffix == ".md" else convert_code(old)
        if new == old:
            continue
        changed += 1
        if a.write:
            f.write_text(new)
            print(f"changed {f}")
        else:
            sys.stdout.writelines(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                                       str(f), str(f), n=0))
    print(f"{changed} file(s) {'changed' if a.write else 'would change'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
