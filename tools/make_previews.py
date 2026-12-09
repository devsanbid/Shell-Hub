#!/usr/bin/env python3
"""Preview pictures of each shell for the settings center (shown on hover and
on the shell cards): ~/.config/shell-hub/previews/<id>.jpg.

    tools/make_previews.py                 from build/live/<id>-<monitor>.png
                                           (the live tests' small screenshots):
                                           per shell the monitor that showed it
    tools/make_previews.py capture <id> [monitor]
                                           a fresh screenshot of one monitor
                                           (default: the focused one) right now

They are pictures of your own screen, so they stay on this machine (never in
the repo). A preview that already exists is only replaced by `capture` or
with --force.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from shellhub import paths  # noqa: E402

LIVE = HERE / "build" / "live"
WIDTH = 1280
# Shells whose screen must not be kept as a preview. pocket and shiori drew
# an anime wallpaper in the first 2026-12-07 tests (Hyprland's bundled
# /usr/share/hypr/wall2.png, left in ~/.cache/wal/wal by colorshell); their
# no-hypr-wallpaper patches fixed that, so the set is empty again.
SKIP: set[str] = set()


def out_dir() -> Path:
    d = paths.ROOT / "previews"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save(img, rid: str) -> Path:
    from PIL import Image
    img = img.convert("RGB")
    if img.width > WIDTH:
        img = img.resize((WIDTH, round(img.height * WIDTH / img.width)), Image.LANCZOS)
    dest = out_dir() / f"{rid}.jpg"
    tmp = dest.with_suffix(".tmp.jpg")
    img.save(tmp, "JPEG", quality=86, optimize=True)
    tmp.replace(dest)
    return dest


MONITORS = ("HDMI-A-1", "DP-1", "DP-2", "DP-3", "eDP-1")


def small(p: Path):
    from PIL import Image
    return Image.open(p).convert("L").resize((96, 54))


def desktop_monitor(by_id: dict[str, dict[str, Path]]) -> str | None:
    """The monitor that showed the shells themselves during the live tests.
    The other monitors held the same windows (a terminal, a browser) for
    every shell, so their screenshots look alike from shell to shell; the
    desktop's differ the most."""
    from PIL import ImageChops, ImageStat
    spread = {}
    for mon in MONITORS:
        shots = [mons[mon] for mons in by_id.values() if mon in mons]
        if len(shots) < 3:
            continue
        imgs = [small(p) for p in shots[:24]]
        diffs = [ImageStat.Stat(ImageChops.difference(a, b)).mean[0]
                 for i, a in enumerate(imgs) for b in imgs[i + 1:]]
        spread[mon] = sum(diffs) / len(diffs)
    return max(spread, key=spread.get) if spread else None


def from_live(force: bool) -> None:
    from PIL import Image, ImageStat
    by_id: dict[str, dict[str, Path]] = {}
    for p in sorted(LIVE.glob("*.png")):
        # monitor names have dashes too (HDMI-A-1): match on the known ones
        for mon in MONITORS:
            if p.stem.endswith("-" + mon):
                by_id.setdefault(p.stem[: -len(mon) - 1], {})[mon] = p
                break
    desk = desktop_monitor(by_id)
    print(f"the shells were on {desk}")
    made = 0
    for rid, mons in sorted(by_id.items()):
        if rid in SKIP:
            print(f"skip {rid} (listed in SKIP)")
            continue
        dest = out_dir() / f"{rid}.jpg"
        if dest.exists() and not force:
            continue
        best = mons.get(desk) or next(iter(mons.values()))
        if ImageStat.Stat(small(best)).mean[0] < 3:     # black: locked or blank
            print(f"skip {rid}: {best.name} is black (capture it again)")
            dest.unlink(missing_ok=True)
            continue
        save(Image.open(best), rid)
        made += 1
        print(f"{rid}: {best.name}")
    print(f"{made} previews in {out_dir()}")


def focused_monitor() -> str | None:
    try:
        out = subprocess.run(["hyprctl", "-j", "monitors"], capture_output=True, text=True, timeout=5).stdout
        return next((m["name"] for m in json.loads(out) if m.get("focused")), None)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def capture(rid: str, mon: str | None) -> int:
    from PIL import Image
    if rid in SKIP:
        print(f"skip {rid} (listed in SKIP)")
        return 0
    mon = mon or focused_monitor()
    if not mon:
        print("no monitor to capture", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as td:
        shot = Path(td) / "shot.png"
        r = subprocess.run(["grim", "-s", "0.5", "-o", mon, str(shot)], capture_output=True, text=True)
        if r.returncode != 0 or not shot.exists():
            print(f"grim failed: {r.stderr.strip()}", file=sys.stderr)
            return 1
        print(save(Image.open(shot), rid))
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["capture"]:
        if len(argv) < 2:
            print(__doc__)
            return 2
        return capture(argv[1], argv[2] if len(argv) > 2 else None)
    from_live(force="--force" in argv)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
