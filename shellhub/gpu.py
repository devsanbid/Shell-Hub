"""The machine's graphics card and the GPU-specific environment variables in
profiles' Hyprland configs (data/gpu_env.toml).

    vendors()                 -> {id: {"label", "pci", "vars"}}
    detect()                  -> vendor ids found in /sys/class/drm
    suggested()               -> the vendor to preselect in the installer
    chosen() / set_choice(v)  -> [system] gpu in ~/.config/shell-hub/settings.toml
    apply_text(text, gpu)     -> (text, lines turned off, lines turned back on)
    apply_tree(root, gpu)     -> [(file, off, on)] for the .lua files under root
    apply_store(gpu)          -> the same for every profile in the store

A line is turned off by putting MARK in front of it, and back on by taking it
away, so a different choice later restores exactly what was there.
"""
from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path

from . import paths

TABLE = paths.PROJECT / "data" / "gpu_env.toml"
MARK = "-- shell-hub gpu: "
# a whole line `hl.env("NAME", "value")`, optionally with a trailing comment,
# starting at column 0 (indented ones sit inside a profile's own GPU check)
ENV_LINE = re.compile(r'^hl\.env\(\s*"([A-Za-z0-9_]+)"\s*,\s*"([^"]*)"\s*\)\s*;?\s*(--.*)?$')
SYS_DRM = Path("/sys/class/drm")


def vendors(path: Path | None = None) -> dict:
    with open(path or TABLE, "rb") as fh:
        return tomllib.load(fh).get("vendors", {})


def detect(drm: Path | None = None, table: dict | None = None) -> list[str]:
    """Vendor ids whose PCI vendor id a DRM card reports, in card order."""
    table = table if table is not None else vendors()
    by_pci = {v.get("pci", "").lower(): k for k, v in table.items()}
    found: list[str] = []
    for card in sorted((drm or SYS_DRM).glob("card[0-9]*")):
        if "-" in card.name:                      # connectors (card0-DP-1)
            continue
        try:
            pci = (card / "device" / "vendor").read_text().strip().lower()
        except OSError:
            continue
        v = by_pci.get(pci)
        if v and v not in found:
            found.append(v)
    return found


def suggested(found: list[str] | None = None) -> str | None:
    """NVIDIA when it is the only card; otherwise the first other one (a
    laptop's iGPU usually drives the screen), or None if nothing is known."""
    found = detect() if found is None else found
    if not found:
        return None
    others = [v for v in found if v != "nvidia"]
    return others[0] if others else found[0]


def chosen(settings: Path | None = None) -> str | None:
    try:
        with open(settings or paths.SETTINGS, "rb") as fh:
            return tomllib.load(fh).get("system", {}).get("gpu") or None
    except FileNotFoundError:
        return None


def set_choice(gpu: str, settings: Path | None = None) -> None:
    """Write `[system] gpu = "<gpu>"`, leaving the rest of settings.toml as it is."""
    if gpu not in vendors():
        raise ValueError(f"unknown GPU {gpu!r}; choose one of {', '.join(vendors())}")
    from .adapters import atomic_write
    f = settings or paths.SETTINGS
    text = f.read_text() if f.exists() else ""
    lines = text.splitlines()
    line = f'gpu = "{gpu}"'
    start = next((i for i, l in enumerate(lines) if re.fullmatch(r"\s*\[\s*system\s*\]\s*(#.*)?", l)), None)
    if start is None:
        text = text + ("\n" if text and not text.endswith("\n") else "") + ("\n" if text else "") + "[system]\n" + line + "\n"
    else:
        end = next((i for i in range(start + 1, len(lines))
                    if re.match(r"\s*\[\[?\s*[A-Za-z0-9_\"'.-]+\s*\]", lines[i])), len(lines))
        hit = next((i for i in range(start + 1, end) if re.match(r"\s*gpu\s*=", lines[i])), None)
        if hit is not None:
            lines[hit] = line
        else:
            lines.insert(start + 1, line)
        text = "\n".join(lines) + "\n"
    if tomllib.loads(text).get("system", {}).get("gpu") != gpu:     # never save a broken file
        raise ValueError("could not update system.gpu in settings.toml; edit it by hand")
    f.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(f, text)


def _owner(name: str, value: str, table: dict) -> set[str]:
    """The vendors a variable/value pair belongs to."""
    out = set()
    for vid, v in table.items():
        want = (v.get("vars") or {}).get(name)
        if want is not None and (want == "*" or value in str(want).split("|")):
            out.add(vid)
    return out


def apply_text(text: str, gpu: str | None, table: dict | None = None) -> tuple[str, int, int]:
    """Turn off the lines of vendors other than `gpu`, turn back on lines this
    module turned off that now match (all of them when gpu is None)."""
    table = table if table is not None else vendors()
    off = on = 0
    out = []
    for line in text.split("\n"):
        if line.startswith(MARK):
            orig = line[len(MARK):]
            m = ENV_LINE.match(orig)
            owners = _owner(m.group(1), m.group(2), table) if m else set()
            if gpu is None or not owners or gpu in owners:
                out.append(orig)
                on += 1
                continue
        else:
            m = ENV_LINE.match(line)
            if m and gpu is not None:
                owners = _owner(m.group(1), m.group(2), table)
                if owners and gpu not in owners:
                    out.append(MARK + line)
                    off += 1
                    continue
        out.append(line)
    return "\n".join(out), off, on


def apply_tree(root: Path, gpu: str | None, table: dict | None = None, *, dry: bool = False) -> list[tuple[Path, int, int]]:
    """apply_text on every .lua file under root (symlinks not followed, so
    nothing outside the store is touched)."""
    from .adapters import atomic_write
    table = table if table is not None else vendors()
    changed = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for name in filenames:
            if not name.endswith(".lua"):
                continue
            f = Path(dirpath) / name
            if f.is_symlink():
                continue
            try:
                text = f.read_text()
            except (OSError, UnicodeDecodeError):
                continue
            if "hl.env" not in text:
                continue
            new, off, on = apply_text(text, gpu, table)
            if new != text:
                if not dry:
                    atomic_write(f, new)
                changed.append((f, off, on))
    return changed


def apply_store(gpu: str | None, *, store: Path | None = None, dry: bool = False) -> list[tuple[Path, int, int]]:
    store = store or paths.STORE
    table = vendors()
    out = []
    for prof in sorted(p for p in store.iterdir() if p.is_dir() and not p.name.startswith(".")) if store.is_dir() else []:
        out += apply_tree(prof, gpu, table, dry=dry)
    return out
