"""shell-hub's Niri features: Niri-style per-monitor workspaces, the Super+Tab
overview, scrolling columns and small touches, for every shell. The logic is
common/niri.lua (run by the global layer, global_apply.lua); the values and
the switches are common/niri_options.lua, which the settings center's Niri
page writes. This module reads the switches for the Python side (the switch's
workspace renumbering, the settings center)."""

from __future__ import annotations

from pathlib import Path

from . import paths

FILE_NAME = "niri_options.lua"
ENGINE = "niri.lua"
FEATURES = ("workspaces", "overview", "columns", "touches")
DEFAULTS = {"workspaces": True, "overview": True, "columns": False, "touches": True}


def path() -> Path:
    return paths.COMMON / FILE_NAME


def installed() -> bool:
    """The engine is in the common layer (`shell-hub setup` puts it there)."""
    return (paths.COMMON / ENGINE).is_file()


def load() -> dict:
    """The whole options table ({} when it can't be read)."""
    from .adapters import lua_table
    try:
        got = lua_table.dump(path()) if path().exists() else {}
    except Exception:       # a hand edit that doesn't parse: the defaults
        got = {}
    return got if isinstance(got, dict) else {}


def features(data: dict | None = None) -> dict[str, bool]:
    """Which features are on. All off while the engine isn't installed (the
    global layer then has nothing to run)."""
    if not installed():
        return {k: False for k in FEATURES}
    f = (data if data is not None else load()).get("features")
    f = f if isinstance(f, dict) else {}
    out = {k: (f[k] is True) if k in f else DEFAULTS[k] for k in FEATURES}
    out["overview"] = out["overview"] and out["workspaces"]     # it shows their grid
    return out


def on(name: str) -> bool:
    return features().get(name, False)


def overview_cmd(what: str = "toggle") -> list[str]:
    return [str(paths.COMMON / "niri-overview.sh"), what]
