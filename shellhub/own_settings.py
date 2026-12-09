"""Each shell's own settings window, menus and panels
(data/shell_own_settings.toml), for the settings center's "Shell's own
settings" button."""

from __future__ import annotations

import tomllib

from . import paths

DATA = paths.PROJECT / "data" / "shell_own_settings.toml"


def table() -> dict:
    try:
        got = tomllib.loads(DATA.read_text())
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def entries(rid: str | None, active: str | None = None) -> list[dict]:
    """The shell's entries, main one first. Ones that talk to the running
    shell only while it's the active one."""
    if not rid:
        return []
    out = []
    for e in (table().get(rid) or {}).get("open") or []:
        if not (isinstance(e, dict) and isinstance(e.get("label"), str) and isinstance(e.get("cmd"), str)):
            continue
        if e.get("running", True) and rid != active:
            continue
        out.append({"label": e["label"], "cmd": e["cmd"], "running": bool(e.get("running", True))})
    return out


def open_entry(e: dict) -> bool:
    """Run it inside Hyprland, like a keybind (the session's environment)."""
    from .switch import hypr_exec
    return hypr_exec(e["cmd"], logfile=paths.LOGS / "own-settings.log")
