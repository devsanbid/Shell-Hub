#!/usr/bin/env python3
"""Decide which images in the upstream clones are needed by the code.

Everything that is not needed (wallpapers, screenshots, README art, preview
videos, unreferenced pictures) is listed for moving out of the clones, so the
project ships no pictures except the icons and UI pieces the shells load.

Usage:
  sort_images.py UPSTREAM_DIR MANIFEST.tsv            # dry run, writes manifest
  sort_images.py UPSTREAM_DIR MANIFEST.tsv --apply DEST  # also moves the files

The manifest has one row per image: decision, reason, repo, path, bytes, size.
Moved files keep their repo-relative path under DEST/<owner__repo>/.
"""
import os
import re
import shutil
import sys
from pathlib import Path

try:
    from PIL import Image
except ImportError:  # dimensions are a hint only; the rules still work without them
    Image = None

RASTER = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".avif", ".tif", ".tiff", ".jxl", ".heic"}
VECTOR = {".svg", ".ico", ".xpm"}
VIDEO = {".mp4", ".webm", ".mkv", ".mov", ".avi"}
ALL = RASTER | VECTOR | VIDEO

# Text files whose contents count as "the code uses this file". Docs are left out
# on purpose: an image only a README points at is not needed to run anything.
CODE_EXT = {".qml", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".py", ".sh", ".bash", ".zsh", ".fish", ".lua",
            ".conf", ".json", ".jsonc", ".toml", ".yaml", ".yml", ".nix", ".css", ".scss", ".sass", ".less",
            ".rasi", ".rs", ".go", ".c", ".cc", ".cpp", ".h", ".hpp", ".kdl", ".ini", ".desktop", ".xml",
            ".qrc", ".cmake", ".dart", ".vala", ".blp", ".ui", ".yuck", ".frag", ".vert", ".glsl", ".in",
            ".service", ".theme", ".colors", ".svg"}
CODE_NAMES = {"CMakeLists.txt", "meson.build", "Makefile", "PKGBUILD", "install", "config"}
SKIP_DIRS = {".git", "node_modules", "target", "build", ".dart_tool", "__pycache__"}

WALL_DIR = re.compile(r"(?i)(^|/)(wall(paper)?s?|walls?|backgrounds?|bgs?|pictures|lockscreen[-_]?bg|wallpaper[-_ ]?\w*)(/|$)")
WALL_NAME = re.compile(r"(?i)wallpaper|^wall[_-]|[_-]wall\.|background|^bg[_-]")
# Pictures that code does load but that are not needed to run anything: theme and
# plugin preview screenshots, photos, characters and decorative art. Found by
# looking at contact sheets of every kept image over 30 KB on 2026-12-07.
# Matches the file name without extension, case-insensitive, rasters only.
FORCE_MOVE = re.compile(r"(?i)^(preview.*|screenshot.*|kurukuru.*|mark|portrait|sample(-mask)?|hawk|david|aurelius|"
                        r"laocoon|hero|dunes|fm-thumbs|right-panel|overview|bar-(continuite|convexe|graphite|island)|"
                        r"cradle|disc)$")
DOC_DIR = re.compile(r"(?i)(^|/)(screenshots?|screens|previews?|showcase|docs?|readme|demo|gallery|\.github|"
                     r"preview[-_]?\w*|screencaps?|thumbnails?|examples?)(/|$)")


def walk(root: Path):
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in SKIP_DIRS]
        for f in fns:
            yield Path(dp) / f


def dims(p: Path):
    if Image is None or p.suffix.lower() not in RASTER:
        return None
    try:
        with Image.open(p) as im:
            return im.size
    except Exception:
        return None


def code_text(repo: Path) -> str:
    parts = []
    for p in walk(repo):
        if p.is_symlink() or not p.is_file():
            continue
        if p.suffix.lower() in CODE_EXT or p.name in CODE_NAMES:
            if "docs" in p.relative_to(repo).parts[:1]:
                continue
            try:
                if p.stat().st_size <= 2_000_000:
                    parts.append(p.read_text(errors="ignore"))
            except OSError:
                pass
    return "\n".join(parts)


def decide(rel: str, p: Path, text: str):
    ext = p.suffix.lower()
    size = p.stat().st_size
    d = dims(p)
    name = p.name
    parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
    # An SVG references itself in CODE_EXT, so do not let it count its own name.
    referenced = text.count(name) > (1 if ext == ".svg" and name in p.read_text(errors="ignore") else 0)
    dir_referenced = bool(parent) and parent.split("/")[-1] not in {"assets", "images", "img", "icons"} and (parent in text)
    big = size > 300_000 or (d is not None and d[0] >= 1280 and d[1] >= 700)

    if ext in VIDEO:
        return "move", "video", d
    if ext in RASTER and size > 5_000 and FORCE_MOVE.match(p.stem):
        return "move", "picture (reviewed)", d
    if WALL_DIR.search(parent) or WALL_NAME.search(name) or (ext in RASTER and big):
        return "move", "wallpaper-sized" if big else "wallpaper-path", d
    if referenced:
        return "keep", "used by code", d
    if DOC_DIR.search(parent):
        return "move", "docs/screenshot", d
    if dir_referenced and size <= 200_000:
        return "keep", "folder used by code", d
    if ext in VECTOR or size <= 64_000:
        return "keep", "small asset (likely icon)", d
    return "move", "unreferenced", d


def main():
    root, manifest = Path(sys.argv[1]), Path(sys.argv[2])
    dest = Path(sys.argv[sys.argv.index("--apply") + 1]) if "--apply" in sys.argv else None
    rows = []
    for repo in sorted(r for r in root.iterdir() if (r / ".git").exists()):
        text = code_text(repo)
        for p in walk(repo):
            if p.is_symlink() or not p.is_file() or p.suffix.lower() not in ALL:
                continue
            rel = p.relative_to(repo).as_posix()
            decision, reason, d = decide(rel, p, text)
            size = p.stat().st_size
            rows.append((decision, reason, repo.name, rel, size, f"{d[0]}x{d[1]}" if d else ""))
            if dest and decision == "move":
                target = dest / repo.name / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(p), str(target))
    with manifest.open("w") as f:
        f.write("decision\treason\trepo\tpath\tbytes\tsize\n")
        for r in rows:
            f.write("\t".join(map(str, r)) + "\n")
    from collections import Counter
    c = Counter((r[0], r[1]) for r in rows)
    for (dec, why), n in sorted(c.items()):
        mb = sum(r[4] for r in rows if r[0] == dec and r[1] == why) / 1e6
        print(f"{dec:5} {why:28} {n:5}  {mb:8.1f} MB")
    print("total", len(rows), "moved" if dest else "(dry run)")


if __name__ == "__main__":
    main()
