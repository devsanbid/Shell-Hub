"""The running Hyprland's keybinds (`hyprctl binds -j`), read-only. Every
shell's binds show up this way, even one with no data file the settings
center can edit. The registry hides a live bind when an editable feature
(a lua_table bind) already shows the same combo. `hyprctl binds` only reads;
nothing here changes the session.
"""
from __future__ import annotations

import json
import subprocess

from ..registry import Feature

MODS = ((64, "SUPER"), (4, "CTRL"), (8, "ALT"), (1, "SHIFT"), (2, "CAPS"),
        (16, "MOD2"), (32, "MOD3"), (128, "MOD5"))


def mods_of(mask: int) -> str:
    return " ".join(name for bit, name in MODS if mask & bit)


def key_of(b: dict) -> str:
    k = b.get("key") or ""
    if not k and b.get("keycode"):
        k = f"code:{b['keycode']}"
    return k


def binds() -> list[dict]:
    res = subprocess.run(["hyprctl", "binds", "-j"], capture_output=True, text=True, timeout=5)
    if res.returncode != 0:
        raise RuntimeError("hyprctl binds failed (is Hyprland running?)")
    return json.loads(res.stdout or "[]")


def features_from(data: list[dict], repo: str) -> list[Feature]:
    feats = []
    for i, b in enumerate(data):
        mods, key = mods_of(int(b.get("modmask", 0))), key_of(b)
        desc = b.get("description") or ""
        disp = b.get("dispatcher", "").removeprefix("HL.Dispatcher(").removesuffix(")")
        arg = b.get("arg", "")
        if b.get("dispatcher", "").startswith("HL.Dispatcher(") and str(arg).isdigit():
            arg = ""  # a Lua function reference, meaningless to show
        flags = [n for n in ("locked", "repeat", "release", "mouse") if b.get(n)]
        sub = f"{disp} {arg}".strip() + (f"  [{', '.join(flags)}]" if flags else "")
        feats.append(Feature(
            id=f"{repo}/hypr_binds/{i}:{mods}+{key}", title=desc or sub or f"{mods} {key}",
            subtitle=sub if desc else "", section="Keybinds", repo=repo, kind="keybind",
            value={"mods": mods, "key": key, **({"submap": b["submap"]} if b.get("submap") else {})},
            adapter="hypr_binds", key=f"{mods}+{key}",
            group="Live in Hyprland" + (f" (submap {b['submap']})" if b.get("submap") else ""),
            readonly=True, reason="read from the running Hyprland; set in the profile's own config",
            source="hyprctl binds -j"))
    return feats


def read(recipe, spec: dict) -> list[Feature]:
    return features_from(binds(), spec.get("repo") or (recipe.id if recipe else "hyprland"))


def write(feature, value, force: bool = False) -> str:
    raise ValueError("live Hyprland binds are read-only")
