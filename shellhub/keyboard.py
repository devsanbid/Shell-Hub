"""Keyboard languages for every shell: the Global page's Languages card.

The languages are Hyprland's input:kb_layout and kb_variant (comma lists, one
entry per language), the key that switches between them is the "grp:" part of
input:kb_options. Once set here they're kept in global.lua's `hyprland.input`
table, so they win over the shell's own and the common layer's values. Before
that, the card shows the common layer's (common_options.lua `input`).

The switch keys and where the system's language list is are data
(data/keyboard.toml).
"""
from __future__ import annotations

import re
import tomllib
from functools import lru_cache
from pathlib import Path

from . import global_layer, paths

DATA = paths.PROJECT / "data" / "keyboard.toml"
KEYS = ("kb_layout", "kb_variant", "kb_options")
_CODE = re.compile(r"^[A-Za-z0-9_()-]+$")
_OPTION = re.compile(r"^[A-Za-z0-9_:()-]+$")


def data() -> dict:
    with open(DATA, "rb") as fh:
        return tomllib.load(fh)


def switch_keys() -> list[dict]:
    """[{"option": "grp:win_space_toggle", "title": "Super+Space"}, ...]."""
    return [k for k in data().get("switch_keys", []) if isinstance(k, dict) and "title" in k]


def parse_rules(text: str) -> tuple[dict[str, str], dict[str, list[tuple[str, str]]]]:
    """An xkb rules .lst file -> ({layout: name}, {layout: [(variant, name), ...]})."""
    layouts: dict[str, str] = {}
    variants: dict[str, list[tuple[str, str]]] = {}
    section = ""
    for line in text.splitlines():
        if line.startswith("!"):
            section = line[1:].strip()
            continue
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            continue
        code, desc = parts
        if section == "layout":
            layouts[code] = desc
        elif section == "variant" and ":" in desc:
            layout, name = desc.split(":", 1)
            variants.setdefault(layout.strip(), []).append((code, name.strip()))
    return layouts, variants


@lru_cache(maxsize=1)
def catalog() -> tuple[dict[str, str], dict[str, list[tuple[str, str]]]]:
    for p in data().get("rules", []):
        try:
            return parse_rules(Path(p).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return {}, {}


def layout_name(layout: str, variant: str = "") -> str:
    layouts, variants = catalog()
    if variant:
        for code, name in variants.get(layout, []):
            if code == variant:
                return name
    return layouts.get(layout, layout)


def _split(s) -> list[str]:
    return [p.strip() for p in str(s or "").split(",")]


def _common_input() -> dict:
    from .adapters import lua_table
    try:
        o = lua_table.dump(paths.COMMON / "common_options.lua")
    except (ValueError, OSError):
        return {}
    i = o.get("input") if isinstance(o, dict) else None
    return i if isinstance(i, dict) else {}


def current(g: dict | None = None, common: dict | None = None) -> dict:
    """{"languages": [(layout, variant), ...], "switch": "grp:..." or "",
    "other": [kb_options that aren't grp:], "is_global": bool}."""
    g = g if g is not None else global_layer.load()
    gi = (g.get("hyprland") or {}).get("input") or {}
    is_global = "kb_layout" in gi
    if is_global:
        src = gi
    else:
        src = common if common is not None else _common_input()
    lay = [x for x in _split(src.get("kb_layout")) if x] or [data().get("default_layout", "us")]
    var = _split(src.get("kb_variant"))
    langs = [(l, var[i] if i < len(var) else "") for i, l in enumerate(lay)]
    opts = [o for o in _split(src.get("kb_options")) if o]
    grp = [o for o in opts if o.startswith("grp:")]
    return {"languages": langs, "switch": grp[0] if grp else "",
            "other": [o for o in opts if not o.startswith("grp:")], "is_global": is_global}


def save(languages: list[tuple[str, str]], switch: str, other: list[str]) -> dict:
    """Write the languages for every shell into global.lua."""
    if not languages:
        raise ValueError("keep at least one language")
    for l, v in languages:
        if not _CODE.match(l) or (v and not _CODE.match(v)):
            raise ValueError(f"not a keyboard layout: {l} {v}".strip())
    opts = ([switch] if switch else []) + [o for o in other if not o.startswith("grp:")]
    for o in opts:
        if not _OPTION.match(o):
            raise ValueError(f"not a keyboard option: {o}")
    g = global_layer.load()
    inp = g["hyprland"].setdefault("input", {})
    if not isinstance(inp, dict):
        inp = g["hyprland"]["input"] = {}
    inp["kb_layout"] = ",".join(l for l, _v in languages)
    inp["kb_variant"] = ",".join(v for _l, v in languages)
    inp["kb_options"] = ",".join(opts)
    global_layer.save(g)
    return g


def reset() -> dict:
    """Give the languages back to the common layer (common_options.lua)."""
    g = global_layer.load()
    inp = g["hyprland"].get("input")
    if isinstance(inp, dict):
        for k in KEYS:
            inp.pop(k, None)
        if not inp:
            g["hyprland"].pop("input", None)
    global_layer.save(g)
    return g


def options() -> set[str]:
    """The Hyprland option names this card shows (left out of the plain list)."""
    return {f"input:{k}" for k in KEYS}
