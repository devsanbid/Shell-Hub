"""The Global page's Look card: opacity, blur, shape and motion for every shell.

The rows are data (data/global_look.toml). An item with `option` is a
Hyprland setting kept in global.lua's `hyprland` table, like any other global
Hyprland setting: left out, each shell keeps its own value. An item with
`layer` is a field of global.lua's `layers` table (blur behind the shells'
bars, panels and menus, applied by common/global_apply.lua as a layer rule).

A Hyprland setting changes on screen at once through `hyprctl eval`, so a
slider can be dragged without reloading the config; giving a setting back to
the shells, and the layer switches, reload it (layer rules can't be taken
back any other way).
"""
from __future__ import annotations

import os
import re
import subprocess
import tomllib

from . import global_layer, paths
from .adapters import global_settings

DATA = paths.PROJECT / "data" / "global_look.toml"
KINDS = ("switch", "percent", "number", "choice")


def groups() -> list[dict]:
    """[{"title": ..., "item": [item, ...]}, ...] in the file's order."""
    with open(DATA, "rb") as fh:
        data = tomllib.load(fh)
    out = []
    for grp in data.get("group", []):
        items = []
        for it in grp.get("item", []):
            if it.get("kind") not in KINDS or not (it.get("option") or it.get("layer")):
                continue
            if it.get("layer") and it["layer"] not in global_layer.LAYER_FIELDS:
                continue
            items.append(it)
        if items:
            out.append({"title": grp.get("title", ""), "item": items})
    return out


def key(item: dict) -> str:
    """The name `needs` refers to: the option, or the layer field."""
    return item.get("option") or item["layer"]


def options() -> set[str]:
    """The Hyprland settings the Look card shows (other lists leave them out)."""
    return {it["option"] for grp in groups() for it in grp["item"] if it.get("option")}


def _coerce(item: dict, v):
    kind = item["kind"]
    if kind == "switch":
        return v is True or (isinstance(v, (int, float)) and not isinstance(v, bool) and v != 0)
    if isinstance(v, str):                     # gaps: "5 5 5 5" (css-style)
        m = re.match(r"\s*(-?\d+(?:\.\d+)?)", v)
        v = float(m.group(1)) if m else 0
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        v = item.get("min", 0)
    if kind == "percent":
        return round(float(v), 2)
    return int(round(float(v)))


def state(item: dict, g: dict | None = None, desc: dict | None = None) -> tuple[object, bool]:
    """(value now, set for every shell?). A Hyprland setting that isn't set
    globally shows what Hyprland has now, which is the shell's own value."""
    g = g or global_layer.load()
    if item.get("layer"):
        v = g["layers"].get(item["layer"])
        return v is True, v is True
    name = item["option"]
    have = global_layer.hypr_options(g)
    if name in have:
        return _coerce(item, have[name]), True
    d = (desc if desc is not None else global_settings.descriptions()).get(name) or {}
    return _coerce(item, d.get("current", d.get("default"))), False


def stored(item: dict, value):
    """The value as global.lua keeps it."""
    v = _coerce(item, value)
    if item["kind"] == "choice":
        return int(v)
    return v


def _lua_table(parts: list[str], value) -> str:
    out = global_layer._inline(value)
    for p in reversed(parts):
        out = f"{{ {global_layer._key(p)} = {out} }}"
    return out


def preview(item: dict, value) -> str:
    """Show a Hyprland setting on screen now. Returns "" or why not."""
    if not item.get("option"):
        return ""
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "Hyprland isn't running: applies at the next login"
    lua = "hl.config(" + _lua_table(global_layer.option_path(item["option"]), stored(item, value)) + ")"
    try:
        res = subprocess.run(["hyprctl", "eval", lua], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"hyprctl eval failed: {e}"
    out = (res.stdout + res.stderr).strip()
    return "" if res.returncode == 0 and not out.startswith("error") else (out or "hyprctl eval failed")


def set_value(item: dict, value) -> str:
    """Set it for every shell and show it. Returns "" or a note."""
    v = stored(item, value)
    if item.get("layer"):
        global_layer.set_value(f"layers.{item['layer']}", v)
        return global_layer.apply_live()
    global_layer.set_hypr(item["option"], v)
    return preview(item, v)


def reset(item: dict) -> str:
    """Give it back to each shell (a config reload brings the shell's own
    value back). Returns "" or a note."""
    if item.get("layer"):
        return set_value(item, False)
    global_layer.remove_hypr(item["option"])
    note = global_layer.apply_live()
    global_settings._DESC = None        # Hyprland's current values changed
    return note
