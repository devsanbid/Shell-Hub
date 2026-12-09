#!/usr/bin/env python3
"""Generate draft recipes/<id>.toml from survey.json, build/deps/*.json and the
upstream clones' HEAD commits. Never overwrites a recipe that exists unless
--force; with --deps-only it refreshes only the [deps] table of existing ones.

    python3 tools/gen_recipes.py [--force] [--deps-only]
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEPS = ROOT / "build" / "deps"
AVAIL = set((DEPS / "fedora-available.txt").read_text().split()) if (DEPS / "fedora-available.txt").exists() else set()

# repo -> (id, group, parent, name, description)
META = {
    "LinuxBeginnings/Hyprland-Dots": ("kooldots", "shell", "", "KoolDots", "JaKooLit's Hyprland dots (Lua), waybar, swaync, rofi"),
    "noctalia-dev/noctalia": ("noctalia", "shell", "", "Noctalia", "Native C++ shell for Hyprland, Niri and Sway"),
    "caelestia-dots/shell": ("caelestia", "shell", "", "Caelestia", "Caelestia Quickshell shell"),
    "cykler01/cykler-caelestia": ("cykler-caelestia", "shell", "caelestia", "cykler-caelestia", "Caelestia fork"),
    "dim-ghub/midnight-shell": ("midnight-shell", "shell", "caelestia", "MiDnight", "Caelestia fork (unmaintained)"),
    "end-4/dots-hyprland": ("end-4", "shell", "", "illogical-impulse (end-4)", "end-4's Quickshell desktop"),
    "almenscorner/dots": ("almenscorner", "shell", "end-4", "almenscorner dots", "illogical-impulse fork: floating bar, thermal pill"),
    "pctrade/end4-pC": ("end4-pc", "shell", "end-4", "end4-pC", "illogical-impulse fork"),
    "Necta14/Project-InfinityX-Desktop": ("infinityx", "shell", "end-4", "InfinityX", "illogical-impulse fork, Android-ROM style"),
    "7azu/shiori-shell": ("shiori", "shell", "", "shiori-shell", "Quickshell shell"),
    "Abdoul273/ano-shell": ("ano-shell", "shell", "", "ano-shell", "macOS/iOS style, glass shaders"),
    "amansxcalibur/zenith-shell": ("zenith", "shell", "", "zenith-shell", "Fabric (Python) shell"),
    "andreumassanet/impasto": ("impasto", "shell", "", "impasto", "island + desk widgets"),
    "Axenide/Ambxst": ("ambxst", "shell", "", "Ambxst", "Quickshell shell by Axenide"),
    "Axenide/Ax-Shell": ("ax-shell", "shell", "", "Ax-Shell", "Fabric (Python) shell by Axenide"),
    "AymanLyesri/ArchEclipse": ("archeclipse", "shell", "", "ArchEclipse", "Quickshell shell"),
    "caioax/lyne-dots": ("lyne", "shell", "", "lyne-dots", "Quickshell shell"),
    "dhrruvsharma/shell": ("dhrruvsharma", "shell", "", "dhrruvsharma shell", "themes from wallpaper"),
    "diegoMalagrida/pocket-dots": ("pocket", "shell", "", "pocket-dots", "Quickshell shell"),
    "duxlabs-dev/dux-shell": ("dux", "shell", "", "dux-shell", "Quickshell shell"),
    "EnsixD/Panacea": ("panacea", "shell", "", "Panacea", "no bar, one control surface"),
    "GGcoder11mf/maximal-shell": ("maximal", "shell", "", "maximal-shell", "music-focused (no license: local use only)"),
    "hmayer/ancient-shell": ("ancient", "shell", "", "ancient-shell", "Stargate Ancient-tech style"),
    "HyDE-Project/HyDE": ("hyde", "shell", "", "HyDE", "waybar-based theme framework"),
    "jacquesh82/hyprdesk": ("hyprdesk", "shell", "", "hyprdesk", "HyprPanel-based desktop"),
    "lukpednoi/Anserin": ("anserin", "shell", "", "Anserin", "Quickshell shell"),
    "maxxxbond/pentad": ("pentad", "shell", "", "Pentad", "Quickshell shell"),
    "mylinuxforwork/dotfiles": ("ml4w", "shell", "", "ML4W dotfiles", "ML4W Hyprland dotfiles"),
    "omacom/omarchy": ("omarchy", "shell", "", "Omarchy", "DHH's Arch desktop setup (Hyprland part)"),
    "omarchy-QOL/syncshell": ("syncshell", "shell", "omarchy", "Syncshell", "Syncthing + Quickshell for Omarchy"),
    "retrozinndev/colorshell": ("colorshell", "shell", "", "colorshell", "AGS/Astal shell"),
    "ryoku-dev/ryoku": ("ryoku", "shell", "", "Ryoku", "one shell, 3 compositors"),
    "shadowww-dev/DarkShadowShell": ("darkshadow", "shell", "", "DarkShadowShell", "settings app with sliders"),
    "shinkuan/x-shell": ("x-shell", "shell", "", "x-shell", "Quickshell shell, Hyprland Lua config"),
    "LierB/dotfiles": ("lierb", "rice", "", "LierB dotfiles", "pywal rice (no license: local use only)"),
    "linuxmobile/hyprland-dots": ("linuxmobile", "rice", "", "linuxmobile dots", "waybar rice (no license: local use only)"),
    "Matt-FTW/dotfiles": ("matt-ftw", "rice", "", "Matt-FTW dotfiles", "waybar rice"),
    "R7rainz/dotfiles": ("r7rainz", "rice", "", "R7rainz dotfiles", "rice"),
    "semi710/gdots": ("gdots", "rice", "", "gdots", "waybar rice (no license: local use only)"),
    "0xbad4/hyprimgl-appimage-launcher": ("hyprimgl", "addon", "", "AppImage launcher", "Quickshell AppImage launcher"),
    "0xbad4/hyprtodo": ("hyprtodo", "addon", "", "hyprtodo", "floating to-do list"),
    "atheon006/caelestia-desktop-hud": ("caelestia-hud", "addon", "caelestia", "Caelestia desktop HUD", "desktop widgets for Caelestia"),
    "Bimbok/Tide-island-extended": ("tide-island", "addon", "", "Tide island", "dynamic island + lock screen"),
    "dumpsteredition/omarchy-lens": ("omarchy-lens", "addon", "omarchy", "omarchy-lens", "Omarchy add-on"),
    "Jerzy805/CaelestiaColours": ("caelestia-colours", "addon", "caelestia", "CaelestiaColours", "Qt color editor for Caelestia"),
    "noctalia-dev/noctalia-plugins": ("noctalia-plugins", "addon", "noctalia", "Noctalia plugins", "~130 plugins"),
    "noctalia-dev/noctalia-greeter": ("noctalia-greeter", "addon", "noctalia", "noctalia-greeter", "greetd login screen"),
    "anfsity/Akari": ("akari", "app", "", "Akari", "greetd login screen builder"),
    "caioax/sylla": ("sylla", "app", "", "sylla", "lyrics in the terminal"),
    "DeadZone-0/Yuki": ("yuki", "app", "", "Yuki", "snow overlay (no license: local use only)"),
    "erencanucarr/screepy": ("screepy", "app", "", "screepy", "screenshot tool"),
    "localsend/localsend": ("localsend", "app", "", "LocalSend", "LAN file sharing"),
    "noctalia-dev/luciole": ("luciole", "app", "", "Luciole", "file manager"),
    "soyeb-jim285/hyprfm": ("hyprfm", "app", "", "HyprFM", "Qt file manager"),
    "futurekismo-oss/tapes": ("tapes", "reference", "", "tapes", "dotfile switcher CLI"),
    "LilaccFlowerr/tapes-deck": ("tapes-deck", "reference", "", "tapes-deck", "GUI for tapes"),
    "noctalia-dev/umbriel": ("umbriel", "reference", "", "Umbriel", "separate compositor (left out of the switcher)"),
    "YaLTeR/niri": ("niri", "reference", "", "Niri", "separate compositor (left out of the switcher)"),
    "LinuxBeginnings/Fedora-Hyprland": ("kooldots-installer", "reference", "kooldots", "KoolDots Fedora installer", "reference for the installer"),
    "fufexan/dotfiles": ("fufexan", "reference", "", "fufexan dotfiles", "NixOS config"),
    "hyprland-community/awesome-hyprland": ("awesome-hyprland", "reference", "", "awesome-hyprland", "awesome list"),
    "victorsosaMx/HyprlandLUA": ("hyprland-lua-examples", "reference", "", "HyprlandLUA", "Lua config examples"),
}

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")


def clean_pkgs(items) -> list[str]:
    """Agent-written lists sometimes carry notes; keep real package names only."""
    out = []
    for it in items or []:
        if not isinstance(it, str):
            continue
        tok = it.strip().split()[0] if it.strip() else ""
        if NAME_RE.match(tok) and (not AVAIL or tok in AVAIL):
            out.append(tok)
    return sorted(set(out))


def toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def toml_list(xs) -> str:
    return "[" + ", ".join(toml_str(x) for x in xs) + "]"


def deps_block(dj: dict) -> str:
    f = dj.get("fedora", {}) if dj else {}
    lines = ["[deps]"]
    lines.append(f"dnf = {toml_list(clean_pkgs(f.get('dnf')) + clean_pkgs(f.get('installed_already')))}")
    coprs = []
    for c in f.get("copr", []) or []:
        repo = str(c.get("repo", "")).split()[0]
        if "/" in repo:
            coprs.append(f"{{ repo = {toml_str(repo)}, packages = {toml_list(clean_pkgs(c.get('packages')) or [p.split()[0] for p in c.get('packages', []) if isinstance(p, str) and p.strip()])} }}")
    lines.append("copr = [" + ", ".join(coprs) + "]")
    locs = []
    for l in f.get("local_build", []) or []:
        if isinstance(l, dict):
            locs.append("{ " + ", ".join(f"{k} = {toml_str(str(l.get(k, '')))}" for k in ("name", "method", "url", "notes")) + " }")
    lines.append("local = [\n  " + ",\n  ".join(locs) + "\n]" if locs else "local = []")
    miss = [m.get("name", str(m)) if isinstance(m, dict) else str(m) for m in f.get("missing", []) or []]
    lines.append(f"missing = {toml_list(miss)}")
    return "\n".join(lines) + "\n"


def main():
    force = "--force" in sys.argv
    deps_only = "--deps-only" in sys.argv
    survey = {s["repo"]: s for s in json.loads((ROOT / "survey.json").read_text())}
    out = ROOT / "recipes"
    out.mkdir(exist_ok=True)
    for repo, (rid, group, parent, name, desc) in META.items():
        p = out / f"{rid}.toml"
        dirname = repo.replace("/", "__")
        djp = DEPS / f"{dirname}.json"
        dj = json.loads(djp.read_text()) if djp.exists() else {}
        if p.exists() and deps_only:
            head, *rest = re.split(r"(?m)^\[deps\]\n", p.read_text(), maxsplit=1)
            rest = rest[0] if rest else ""
            # keep anything after [deps] that is another table
            m = re.search(r"(?m)^\[", rest)
            tail = "\n" + rest[m.start():] if m else ""
            p.write_text(head.rstrip() + "\n\n" + deps_block(dj) + tail)
            continue
        if p.exists() and not force:
            continue
        s = survey.get(repo, {})
        clone = ROOT / "upstream" / dirname
        commit = subprocess.run(["git", "-C", str(clone), "rev-parse", "HEAD"], capture_output=True,
                                text=True).stdout.strip() if clone.is_dir() else ""
        hypr = dj.get("hypr_config", "none") if dj else "none"
        if hypr not in ("conf", "lua", "none"):
            hypr = "none"
        d = dj.get("daemons", {}) if dj else {}

        def own(k):
            v = d.get(k)
            if isinstance(v, bool):
                return v
            v = str(v or "").lower()
            return v.startswith("own") or v in ("yes", "true", "shell")

        txt = f"""# Draft generated by tools/gen_recipes.py; fill [[files]], [hypr], [run], [anime] by hand.
id = {toml_str(rid)}
name = {toml_str(name)}
group = {toml_str(group)}
parent = {toml_str(parent)}
upstream = {toml_str(repo)}
commit = {toml_str(commit)}
license = {toml_str(s.get('license', ''))}
toolkit = {toml_str(dj.get('toolkit', ', '.join(s.get('tech', []))) if dj else ', '.join(s.get('tech', [])))}
description = {toml_str(desc)}
status = "draft"
# survey: start_cmd = {toml_str(str(dj.get('start_cmd', ''))[:300]) if dj else '""'}

[hypr]
format = {toml_str(hypr)}
from = ""
entry = "hyprland.{'conf' if hypr == 'conf' else 'lua'}"
common = true

[run]
start = []
stop = []

[daemons]
""" + "\n".join(f"{k} = {'true' if own(k) else 'false'}" for k in ("notifications", "polkit", "idle", "wallpaper", "clipboard", "osd", "lock")) + \
            f"\nbar = {'true' if d.get('bar') else 'false'}\n\n" + deps_block(dj)
        p.write_text(txt)
        print("wrote", p.name)


if __name__ == "__main__":
    main()
