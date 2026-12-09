#!/usr/bin/env python3
"""Survey cloned upstream repos: license, toolkit, target distro, anime content."""
import os, re, sys, json, subprocess
from pathlib import Path

ROOT = Path(sys.argv[1])
SKIP_DIRS = {".git", "node_modules", "target", "build", ".dart_tool"}
TEXT_EXT = {".sh", ".qml", ".js", ".ts", ".tsx", ".jsx", ".py", ".conf", ".lua", ".json", ".jsonc",
            ".toml", ".yaml", ".yml", ".nix", ".md", ".rs", ".go", ".c", ".cpp", ".h", ".hpp", ".kdl",
            ".scss", ".css", ".yuck", ".fish", ".zsh", ".txt", ".ini", ".rasi", ".dart", ".vala", ".blp"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".avif", ".mp4", ".webm"}
ANIME_RE = re.compile(r"waifu|booru|konachan|yande\.re|nekos?\.(?:best|life|moe)|anime|hentai|zerochan|pixiv|rule34|nsfw", re.I)

def license_id(repo: Path) -> str:
    cands = [p for p in repo.iterdir() if re.match(r"(?i)^(licen[cs]e|copying|unlicense)", p.name) and p.is_file()]
    found = []
    for p in cands:
        t = p.read_text(errors="ignore")[:6000]
        if "GNU AFFERO" in t: found.append("AGPL-3.0")
        elif "GNU LESSER" in t: found.append("LGPL")
        elif "GNU GENERAL PUBLIC LICENSE" in t:
            found.append("GPL-3.0" if "Version 3" in t else "GPL-2.0" if "Version 2" in t else "GPL-?")
        elif "Permission is hereby granted, free of charge" in t: found.append("MIT")
        elif "Apache License" in t: found.append("Apache-2.0")
        elif "Mozilla Public License" in t: found.append("MPL-2.0")
        elif re.search(r"Creative Commons|CC BY", t):
            found.append("CC-" + ("NC" if re.search(r"NonCommercial|BY-NC", t) else "BY") + ("-SA" if "ShareAlike" in t else ""))
        elif "Redistribution and use in source and binary forms" in t: found.append("BSD")
        elif "unlicense" in t.lower() or "This is free and unencumbered" in t: found.append("Unlicense")
        elif "DO WHAT THE FUCK" in t.upper(): found.append("WTFPL")
        elif "Permission to use, copy, modify, and/or distribute" in t: found.append("ISC/0BSD")
        else: found.append("OTHER:" + p.name)
    return "+".join(sorted(set(found))) or "NONE"

def walk(repo: Path):
    for dp, dns, fns in os.walk(repo):
        dns[:] = [d for d in dns if d not in SKIP_DIRS]
        for f in fns:
            yield Path(dp) / f

out = []
for repo in sorted(ROOT.iterdir(), key=lambda p: p.name.lower()):
    if not (repo / ".git").exists():
        continue
    tech, distro = set(), set()
    imgs = 0; img_bytes = 0; anime_hits = {}; hypr = set()
    qml = 0
    for p in walk(repo):
        if not p.exists():
            continue  # dangling symlink
        name = p.name; ext = p.suffix.lower(); rel = p.relative_to(repo).as_posix()
        if ext in IMG_EXT:
            imgs += 1
            try: img_bytes += p.stat().st_size
            except OSError: pass
            if ANIME_RE.search(rel): anime_hits[rel] = "path"
            continue
        if name == "hyprland.conf": hypr.add("conf")
        if name in ("hyprland.lua",): hypr.add("lua")
        if name == "flake.nix": tech.add("nix")
        if name == "Cargo.toml": tech.add("rust")
        if name == "pubspec.yaml": tech.add("flutter")
        if name == "go.mod": tech.add("go")
        if name == "CMakeLists.txt" or name == "meson.build": tech.add("c/c++")
        if name.endswith(".yuck"): tech.add("eww")
        if ext == ".qml": qml += 1
        if ext not in TEXT_EXT or p.stat().st_size > 400_000:
            continue
        try: t = p.read_text(errors="ignore")
        except OSError: continue
        if "import Quickshell" in t: tech.add("quickshell")
        if re.search(r"from ['\"](astal|ags)|\bimport .* from \"(astal|ags)|gi://Astal|\"ags\"", t): tech.add("ags/astal")
        if re.search(r"^\s*(from|import) fabric", t, re.M): tech.add("fabric(py)")
        if "hyprpanel" in t.lower() and ext in (".sh", ".json", ".conf", ".nix"): tech.add("hyprpanel")
        if name in ("config.jsonc", "config") and "waybar" in rel.lower(): tech.add("waybar")
        if re.search(r"\bpacman -S|\byay -S|\bparu -S|/etc/pacman|\bmakepkg\b|PKGBUILD", t): distro.add("arch")
        if re.search(r"\bdnf (-y )?install|\bdnf copr|rpm-ostree", t): distro.add("fedora")
        if re.search(r"\bapt(-get)? install", t): distro.add("debian")
        if re.search(r"\bzypper\b", t): distro.add("suse")
        if name == "flake.nix" or ext == ".nix": distro.add("nix")
        for m in ANIME_RE.finditer(t):
            word = m.group(0).lower()
            anime_hits.setdefault(rel, word)
            break
    size = subprocess.run(["du", "-sm", "--exclude=.git", str(repo)], capture_output=True, text=True).stdout.split()[0]
    sub = (repo / ".gitmodules").exists()
    lfs = (repo / ".gitattributes").exists() and "filter=lfs" in (repo / ".gitattributes").read_text(errors="ignore")
    out.append({
        "repo": repo.name.replace("__", "/"), "license": license_id(repo), "mb": int(size),
        "tech": sorted(tech), "qml": qml, "distro": sorted(distro), "hypr": sorted(hypr),
        "imgs": imgs, "img_mb": round(img_bytes / 1e6), "submodules": sub, "lfs": lfs,
        "anime_files": len(anime_hits), "anime_sample": sorted(anime_hits)[:6],
    })
json.dump(out, open(sys.argv[2], "w"), indent=1)
