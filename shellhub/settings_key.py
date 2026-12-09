"""The settings center key in every shell.

common_options.lua `settings_keys` lists combos ("SUPER + I"). After every
Hyprland config load (common.lua runs `shell-hub settings-key` on
`hyprland.start` and `config.reloaded`) the first combo the active shell
doesn't bind itself gets a bind that opens the settings center. A shell that
already uses the combo keeps its own action (end-4's Super+I opens its
settings app, omarchy's switches the input language) and gets the next one:
Ctrl+Alt+I.

Hyprland's Lua API can't list binds, so this runs outside the config: it
reads `hyprctl binds -j` and adds the bind with `hyprctl eval`. The bind
lasts until the next config load, which runs this again.
"""
from __future__ import annotations

import fcntl
import json
import os
import subprocess
import time
from pathlib import Path

from . import paths

DESC = "shell-hub settings"
MODS = {"SHIFT": 1, "CAPS": 2, "CTRL": 4, "CONTROL": 4, "ALT": 8, "MOD2": 16, "MOD3": 32,
        "SUPER": 64, "WIN": 64, "LOGO": 64, "MOD4": 64, "META": 64, "MOD5": 128}


def parse(combo: str) -> tuple[int, str]:
    """'SUPER + I' -> (modmask 64, 'I')."""
    parts = [p.strip() for p in combo.replace(",", "+").split("+") if p.strip()]
    if not parts:
        raise ValueError(f"empty key combo: {combo!r}")
    mask = 0
    for m in parts[:-1]:
        if m.upper() not in MODS:
            raise ValueError(f"unknown modifier {m!r} in {combo!r}")
        mask |= MODS[m.upper()]
    return mask, parts[-1]


def taken_by(combo: str, binds: list[dict]) -> dict | None:
    """The bind in the global submap that already uses combo, if any."""
    mask, key = parse(combo)
    for b in binds:
        if b.get("submap", "") != "" or b.get("mouse"):
            continue
        if b.get("modmask") == mask and str(b.get("key", "")).upper() == key.upper():
            return b
    return None


def pick(combos: list[str], binds: list[dict]) -> tuple[str | None, list[tuple[str, dict]]]:
    """(first free combo or None, [(combo, bind) for the taken ones before it])."""
    taken = []
    for c in combos:
        b = taken_by(c, binds)
        if b is None:
            return c, taken
        taken.append((c, b))
    return None, taken


def bind_lua(combo: str, command: str) -> str:
    from .stage import _lua_str
    return (f"hl.bind({_lua_str(combo)}, hl.dsp.exec_cmd({_lua_str(command)}), "
            f"{{ description = {_lua_str(DESC)} }})\n")


def options() -> dict:
    from .adapters import lua_table
    o = lua_table.dump(paths.COMMON / "common_options.lua")
    return o if isinstance(o, dict) else {}


def _binds(wait: float) -> list[dict] | None:
    """hyprctl binds -j, retrying while Hyprland's socket isn't up yet."""
    end = time.monotonic() + wait
    while True:
        try:
            p = subprocess.run(["hyprctl", "-j", "binds"], capture_output=True, text=True, timeout=5)
            if p.returncode == 0:
                v = json.loads(p.stdout)
                if isinstance(v, list):
                    return v
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            pass
        if time.monotonic() >= end:
            return None
        time.sleep(0.25)


def run(dry: bool = False, wait: float = 15.0) -> int:
    o = options()
    if o.get("enabled") is False:
        return 0
    combos = o.get("settings_keys") or []
    if isinstance(combos, str):
        combos = [combos]
    if not combos:
        print("settings_keys is empty in common_options.lua: no settings key")
        return 0
    command = (o.get("shell_hub") or "$HOME/.local/bin/shell-hub") + " settings"
    rt = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    # hyprland.start and config.reloaded both fire at login: one run at a time,
    # and each looks at the binds after taking the lock, so only one binds.
    with open(rt / "shell-hub-settings-key.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        binds = _binds(wait)
        if binds is None:
            print("hyprctl binds failed: Hyprland not reachable")
            return 1
        for b in binds:
            if b.get("description") == DESC and b.get("submap", "") == "":
                print(f"already bound: {DESC}")
                return 0
        combo, taken = pick(combos, binds)
        for c, b in taken:
            what = b.get("description") or f"{b.get('dispatcher', '')} {b.get('arg', '')}".strip()
            print(f"{c} is the shell's own key ({what}): left to the shell")
        if combo is None:
            print("no free settings key in this shell")
            return 0
        if dry:
            print(f"would bind {combo} -> {command}")
            return 0
        f = rt / "shell-hub-settings-key.lua"
        f.write_text(bind_lua(combo, command))
        subprocess.run(["hyprctl", "eval", f"dofile('{f}')"], capture_output=True, text=True, timeout=5)
        if taken_by(combo, _binds(2) or []) is None:
            print(f"binding {combo} failed")
            return 1
        print(f"bound {combo} -> {command}")
        return 0
