"""shell-hub's own fallback daemons (common/daemons.toml): each can be turned
off in ~/.config/shell-hub/settings.toml,

    [daemons]
    disabled = ["clipboard"]

which switch.ensure_daemons reads. A write edits only that one line (or adds
the table), so the rest of settings.toml is left as it is, and saves through
a temp file and an atomic rename.
"""
from __future__ import annotations

import re
import tomllib

from . import atomic_write
from .. import paths
from ..registry import Feature

HELP = {
    "notifications": "Notification daemon for shells that have none of their own.",
    "polkit": "Password prompts for apps that need admin rights.",
    "idle": "Dims, locks and suspends after inactivity.",
    "wallpaper": "Wallpaper daemon for shells that don't draw their own.",
    "clipboard": "Keeps clipboard history (cliphist).",
}


def disabled() -> list[str]:
    try:
        with open(paths.SETTINGS, "rb") as fh:
            return list(tomllib.load(fh).get("daemons", {}).get("disabled", []))
    except FileNotFoundError:
        return []


def read(recipe, spec: dict) -> list[Feature]:
    from ..recipe import DAEMONS
    from ..switch import fallbacks
    fb = fallbacks()
    off = set(disabled())
    feats = []
    for d in DAEMONS:
        if d not in fb:
            continue
        feats.append(Feature(
            id=f"shell-hub/daemons/{d}", title=f"Fallback {d} daemon",
            subtitle=f"{HELP.get(d, '')} Runs `{fb[d]['start']}` when the active profile "
                     f"doesn't provide {d} itself.".strip(),
            section="Daemons", repo="shell-hub", kind="toggle", value=d not in off,
            default=True, adapter="daemons", key=f"daemons.{d}", group="Fallback daemons",
            locator={"daemon": d}, source=str(paths.SETTINGS)))
    return feats


def set_disabled(names: list[str]) -> None:
    line = "disabled = [" + ", ".join(f'"{n}"' for n in names) + "]"
    text = paths.SETTINGS.read_text() if paths.SETTINGS.exists() else ""
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if re.fullmatch(r"\s*\[\s*daemons\s*\]\s*(#.*)?", l)), None)
    if start is None:
        if text and not text.endswith("\n"):
            text += "\n"
        text += ("\n" if text else "") + "[daemons]\n" + line + "\n"
    else:
        end = next((i for i in range(start + 1, len(lines))
                    if re.match(r"\s*\[\[?\s*[A-Za-z0-9_\"'.-]+\s*\]", lines[i])), len(lines))
        hit = next((i for i in range(start + 1, end) if re.match(r"\s*disabled\s*=", lines[i])), None)
        if hit is not None:
            if "]" not in lines[hit]:
                raise ValueError("daemons.disabled spans several lines in settings.toml; edit it by hand")
            lines[hit] = line
        else:
            lines.insert(start + 1, line)
        text = "\n".join(lines) + "\n"
    got = tomllib.loads(text)  # never save a broken file
    if got.get("daemons", {}).get("disabled") != list(names):
        raise ValueError("could not update daemons.disabled in settings.toml; edit it by hand")
    paths.SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(paths.SETTINGS, text)


def write(feature: Feature, value) -> str:
    d = feature.locator["daemon"]
    off = [x for x in disabled() if x != d]
    if not value:
        off.append(d)
    set_disabled(off)
    return f"Fallback {d}: {'on' if value else 'off'}"
