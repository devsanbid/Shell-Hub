#!/usr/bin/env python3
"""Write the credits table in README.md from the recipes and upstream LICENSE files.

    python3 tools/gen_credits.py          # rewrite the table between the markers
    python3 tools/gen_credits.py --check  # exit 1 if README.md is out of date

One row per upstream repo a recipe points at: who made it, its license, how
shell-hub uses it, and what the recipe changes (anime removal, self-updater
switched off, Fedora fixes). Hyprland plugins (data/plugins.toml) and
wallpaper apps (data/wallpaper_engines.toml) get a row each too.
Copyright holders come from the repo's LICENSE file when it names one (not the
FSF boilerplate of the GPL text); otherwise the GitHub owner is credited.
"""
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
BEGIN, END = "<!-- credits:begin -->", "<!-- credits:end -->"
USE = {
    "shell": "switchable shell",
    "rice": "switchable rice",
    "profile": "profile",
    "addon": "add-on",
    "app": "installer extra",
    "component": "shared component",
    "reference": "reference only (nothing shipped)",
}
NO_LICENSE = {"NONE", "", None}


def holder(repo: str) -> str:
    owner = repo.split("/")[0]
    clone = ROOT / "upstream" / repo.replace("/", "__")
    for name in ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING"):
        f = clone / name
        if not f.exists():
            continue
        for line in f.read_text(errors="replace").splitlines():
            # "Copyright (c) 2025-present Jim", "Copyright 2022-2026 Tien Do Nam",
            # "Copyright (c) David Heinemeier Hansson". A year or (c)/© must follow
            # "Copyright", which skips the GPL/Apache text's own uses of the word.
            m = re.match(r"\s*copyright\s+(?:(?:\(c\)|©)\s*)?"
                         r"(\d{4}(?:\s*[-–,]\s*(?:\d{4}|present))*,?\s+)?(.+)", line, re.I)
            if not m or "Free Software Foundation" in line:
                continue
            if not m.group(1) and not re.match(r"\s*copyright\s+(?:\(c\)|©)", line, re.I):
                continue
            who = re.sub(r"\s*<.*?>", "", m.group(2)).strip().rstrip(".")
            if who and not any(t in who.lower() for t in ("{", "[", "name of", "yyyy")):
                return who  # skip license templates ("{year} {name of author}")
        break
    return owner


def changes(r: dict) -> str:
    out = []
    anime = r.get("anime") or {}
    patches = anime.get("patches") or []
    # no-updater.patch only switches off a self-updater (it would undo the other patches): not anime
    updater = [p for p in patches if p.endswith("/no-updater.patch")]
    if anime.get("delete") or len(patches) > len(updater):
        out.append("anime removed")
    if updater:
        out.append("self-updater off")
    if r.get("delete"):                 # prebuilt binaries / upstream installers left out
        out.append("prebuilt files left out")
    top = r.get("patches") or []
    # *litterbox.patch only swaps the dead uguu.se upload host for litterbox.catbox.moe
    host = [p for p in top if p.endswith("litterbox.patch")]
    if len(top) > len(host):
        out.append("Fedora/0.57 fixes")
    if host:
        out.append("dead upload host replaced")
    if (r.get("hypr") or {}).get("format") == "conf":
        out.append("config converted to Lua")
    return ", ".join(out) or "none"


def rows() -> list[str]:
    seen = {}
    for f in sorted((ROOT / "recipes").glob("*.toml")):
        r = tomllib.loads(f.read_text())
        repo = r.get("upstream")
        if not repo or repo in seen:
            continue
        seen[repo] = r
    lines = ["| Project | Author / copyright | License | Used as | Changes in shell-hub |",
             "|---|---|---|---|---|"]
    body = []
    for repo, r in seen.items():
        lic = r.get("license")
        lic_txt = "**none stated**" if lic in NO_LICENSE else lic
        if repo == "noctalia-dev/noctalia-plugins":
            lic_txt = "per plugin"
        body.append((repo.lower(), f"| [{r.get('name') or repo}](https://github.com/{repo}) | {holder(repo)} "
                                   f"| {lic_txt} | {USE.get(r.get('group'), r.get('group'))} | {changes(r)} |"))
    plugins = tomllib.loads((ROOT / "data" / "plugins.toml").read_text()).get("plugin", [])
    for pl in plugins:
        repo = pl["repo"].removeprefix("https://github.com/")
        body.append((repo.lower(), f"| [{pl['title']}]({pl['repo']}) | {pl.get('by', repo.split('/')[0])} "
                                   f"| {pl.get('license', '**none stated**')} | Hyprland plugin (optional, built on "
                                   f"your PC from the author's source) | none: nothing of it is in this repo |"))
    apps = tomllib.loads((ROOT / "data" / "wallpaper_engines.toml").read_text())
    for a in apps.values():
        repo = a["repo"].removeprefix("https://github.com/")
        body.append((repo.lower(), f"| [{a['title']}]({a['repo']}) | {a.get('by', repo.split('/')[0])} "
                                   f"| {a.get('license', '**none stated**')} | wallpaper app (optional, "
                                   f"installed from its COPR) | online sources and picture rewriting "
                                   f"switched off in its settings |"))
    return lines + [line for _k, line in sorted(body)]


def main() -> int:
    text = README.read_text()
    if BEGIN not in text or END not in text:
        print(f"README.md has no {BEGIN} … {END} markers", file=sys.stderr)
        return 2
    head, rest = text.split(BEGIN, 1)
    _, tail = rest.split(END, 1)
    new = head + BEGIN + "\n" + "\n".join(rows()) + "\n" + END + tail
    if "--check" in sys.argv:
        return 0 if new == text else 1
    README.write_text(new)
    return 0


if __name__ == "__main__":
    sys.exit(main())
