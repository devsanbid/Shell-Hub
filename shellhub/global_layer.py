"""The global layer: settings every shell gets, over its own.

Kept in ~/.config/shell-hub/common/global.lua (plain data; common.lua loads
it at the end of every profile's Hyprland config, so it wins):

    hyprland          Hyprland options as hl.config tables
    binds             keybinds; a shell's own bind on the same keys is replaced
    accent            "#rrggbb": shells build their colors from it ("" = off)
    wallpaper         folder, change ("off" | "random" | "order"), every_min,
                      engine ("shells", or an app of data/wallpaper_engines.toml
                      that draws it in every shell)
    shell_wallpapers  each shell's own picture (a file name in the folder)
    layers            blur behind the shells' bars, panels and menus (layer rules)
    plugins           Hyprland plugins shell-hub built (data/plugins.toml): on, settings

The settings center (Global page) edits it through this module, which
writes the whole file again in one fixed layout; hand edits survive as long
as they are plain data (comments in the file are not kept).
"""
from __future__ import annotations

import re
from pathlib import Path

from . import paths

FILE_NAME = "global.lua"
CHANGE = ("off", "random", "order")
DEFAULT = {
    "hyprland": {},
    "binds": [],
    "accent": "",
    "wallpaper": {"folder": "~/Pictures/Wallpapers", "per_shell": True, "change": "off", "every_min": 30,
                  "engine": "shells"},
    "shell_wallpapers": {},
    # Blur behind the shells' see-through layer surfaces (bars, panels,
    # launchers, notifications): one Hyprland layer rule for every namespace
    # but `skip` (regex parts: screen pickers, wallpapers, overviews with
    # their own blurred backdrop). ignore_alpha: no blur where the surface is
    # more see-through than this (shadows, soft edges).
    "layers": {"blur": False, "blur_popups": False, "ignore_alpha": 0.3,
               "skip": ["selection", "hyprpicker", "wayfreeze", "slurp", ".*wallpaper.*", ".*background.*",
                        "hyprpaper", "swww.*", "mpvpaper", "quickshell:niri-overview", "quickshell:expose"]},
    # Hyprland plugins shell-hub builds (shellhub/plugins.py): <id> = { on, settings },
    # settings = the plugin's own options (hl.config tables under plugin.<id>)
    "plugins": {},
}
LAYER_FIELDS = ("blur", "blur_popups", "ignore_alpha", "skip")
# opts: hl.bind options other than the description (repeating, locked, mouse …)
BIND_FIELDS = ("mods", "key", "action", "arg", "desc", "group", "disabled", "opts")
# What a global keybind can do besides running a command: Hyprland actions
# in the form the shells' own configs use (Hyprland 0.57 hl.dsp).
ACTIONS = (
    ("Close window", "hl.dsp.window.close()"),
    ("Kill window", "hl.dsp.window.kill()"),
    ("Toggle floating", 'hl.dsp.window.float({ action = "toggle" })'),
    ("Toggle fullscreen", 'hl.dsp.window.fullscreen({ mode = "fullscreen", action = "toggle" })'),
    ("Toggle maximize", 'hl.dsp.window.fullscreen({ mode = "maximized", action = "toggle" })'),
    ("Pin window", "hl.dsp.window.pin()"),
    ("Center window", "hl.dsp.window.center()"),
    ("Pseudo-tile window", "hl.dsp.window.pseudo()"),
    ("Toggle split", 'hl.dsp.layout("togglesplit")'),
    ("Toggle group", "hl.dsp.group.toggle()"),
    ("Cycle to the next window", "hl.dsp.window.cycle_next()"),
    ("Focus left", 'hl.dsp.focus({ direction = "left" })'),
    ("Focus right", 'hl.dsp.focus({ direction = "right" })'),
    ("Focus up", 'hl.dsp.focus({ direction = "up" })'),
    ("Focus down", 'hl.dsp.focus({ direction = "down" })'),
    ("Next workspace", 'hl.dsp.focus({ workspace = "e+1" })'),
    ("Previous workspace", 'hl.dsp.focus({ workspace = "e-1" })'),
    ("Toggle the special workspace", 'hl.dsp.workspace.toggle_special("magic")'),
    ("Move window to the special workspace", 'hl.dsp.window.move({ workspace = "special:magic" })'),
    ("Exit Hyprland", "hl.dsp.exit()"),
)
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_LUA_KEYWORDS = {"and", "break", "do", "else", "elseif", "end", "false", "for", "function", "goto", "if",
                 "in", "local", "nil", "not", "or", "repeat", "return", "then", "true", "until", "while"}


def path() -> Path:
    return paths.COMMON / FILE_NAME


def load() -> dict:
    """The global layer, with defaults for anything missing."""
    from .adapters import lua_table
    data: dict = {}
    if path().exists():
        got = lua_table.dump(path())
        data = got if isinstance(got, dict) else {}
    out = {k: (v.copy() if isinstance(v, (dict, list)) else v) for k, v in DEFAULT.items()}
    for k, v in data.items():
        out[k] = v
    if isinstance(out.get("wallpaper"), dict):
        out["wallpaper"] = {**DEFAULT["wallpaper"], **out["wallpaper"]}
    else:
        out["wallpaper"] = dict(DEFAULT["wallpaper"])
    lay = out.get("layers") if isinstance(out.get("layers"), dict) else {}
    out["layers"] = {**DEFAULT["layers"], **{k: v for k, v in lay.items() if k in LAYER_FIELDS}}
    out["layers"]["skip"] = list(out["layers"]["skip"] if isinstance(out["layers"]["skip"], list)
                                 else DEFAULT["layers"]["skip"])
    for k in ("hyprland", "shell_wallpapers"):
        if not isinstance(out.get(k), dict):
            out[k] = {}
    if not isinstance(out.get("binds"), list):
        out["binds"] = []
    plugins = {}
    for pid, v in (out.get("plugins") if isinstance(out.get("plugins"), dict) else {}).items():
        v = v if isinstance(v, dict) else {}
        plugins[str(pid)] = {"on": v.get("on") is True,
                             "settings": v["settings"] if isinstance(v.get("settings"), dict) else {}}
    out["plugins"] = plugins
    return out


# --- writing -----------------------------------------------------------------

def _str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def _key(k) -> str:
    k = str(k)
    return k if _IDENT.match(k) and k not in _LUA_KEYWORDS else f"[{_str(k)}]"


def _scalar(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    return _str(str(v))


def _inline(v) -> str:
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{_key(k)} = {_inline(x)}" for k, x in v.items()) + " }" if v else "{}"
    if isinstance(v, list):
        return "{ " + ", ".join(_inline(x) for x in v) + " }" if v else "{}"
    return _scalar(v)


def _block(v: dict, ind: str) -> list[str]:
    """A nested table one key per line (hyprland options), inline lists."""
    out = []
    for k, x in v.items():
        if isinstance(x, dict) and x:
            out.append(f"{ind}{_key(k)} = {{")
            out += _block(x, ind + "  ")
            out.append(f"{ind}}},")
        else:
            out.append(f"{ind}{_key(k)} = {_inline(x)},")
    return out


def render(g: dict) -> str:
    w = {**DEFAULT["wallpaper"], **(g.get("wallpaper") or {})}
    lay = {**DEFAULT["layers"], **(g.get("layers") or {})}
    lines = [
        "-- shell-hub global layer: applied over every shell, whatever the shell sets.",
        "-- Written by the settings center (Global page); plain data, safe to edit.",
        "return {",
        "  -- Hyprland settings every shell gets (hl.config tables).",
        "  hyprland = {",
        *_block(g.get("hyprland") or {}, "    "),
        "  },",
        "  -- Keybinds every shell gets. A shell's own bind on the same keys is",
        "  -- replaced (shown in red on that shell's Keybinds page).",
        "  -- action = \"exec\" (arg: a command) or \"dispatch\" (arg: a Lua hl.dsp expression).",
        "  binds = {",
    ]
    for b in g.get("binds") or []:
        entry = {k: b[k] for k in BIND_FIELDS if k in b and b[k] not in (None, "") and b[k] is not False}
        lines.append(f"    {_inline(entry)},")
    lines += [
        "  },",
        "  -- Accent color (\"#rrggbb\"): shells build their colors from it.",
        "  -- \"\" = each shell takes its colors from its wallpaper as usual.",
        f"  accent = {_str(str(g.get('accent') or ''))},",
        "  -- Wallpapers for every shell. per_shell: show each shell its own picture",
        "  -- (shell_wallpapers) after a switch. change: \"off\", \"random\" or \"order\".",
        "  -- engine: \"shells\" (each shell draws its own) or an app that draws it in",
        "  -- every shell (data/wallpaper_engines.toml); the two above wait meanwhile.",
        "  wallpaper = {",
        f"    folder = {_str(str(w['folder']))},",
        f"    per_shell = {'false' if w.get('per_shell') is False else 'true'},",
        f"    change = {_str(w['change'] if w['change'] in CHANGE else 'off')},",
        f"    every_min = {int(w.get('every_min') or 30)},",
        f"    engine = {_str(str(w.get('engine') or 'shells'))},",
        "  },",
        "  -- Each shell's own picture (a file in the wallpaper folder).",
        "  shell_wallpapers = {",
        *(f"    {_key(k)} = {_str(str(v))}," for k, v in sorted((g.get("shell_wallpapers") or {}).items())),
        "  },",
        "  -- Blur behind the shells' see-through bars, panels, launchers and menus",
        "  -- (needs decoration.blur.enabled). How see-through they are is each shell's",
        "  -- own. skip: namespaces left out (regex parts); ignore_alpha: no blur where",
        "  -- a surface is more see-through than this.",
        "  layers = {",
        f"    blur = {'true' if lay.get('blur') is True else 'false'},",
        f"    blur_popups = {'true' if lay.get('blur_popups') is True else 'false'},",
        f"    ignore_alpha = {_scalar(float(lay.get('ignore_alpha', 0.3)))},",
        f"    skip = {_inline([str(x) for x in lay.get('skip') or []])},",
        "  },",
        "  -- Hyprland plugins shell-hub built (`shell-hub plugin build <id>`), loaded",
        "  -- in every shell while on. settings: the plugin's own options.",
        "  plugins = {",
    ]
    for pid, v in sorted((g.get("plugins") or {}).items()):
        v = v if isinstance(v, dict) else {}
        lines.append(f"    {_key(pid)} = {{")
        lines.append(f"      on = {'true' if v.get('on') is True else 'false'},")
        st = v.get("settings") if isinstance(v.get("settings"), dict) else {}
        if st:
            lines.append("      settings = {")
            lines += _block(st, "        ")
            lines.append("      },")
        else:
            lines.append("      settings = {},")
        lines.append("    },")
    lines += [
        "  },",
        "}",
        "",
    ]
    return "\n".join(lines)


def save(g: dict) -> None:
    from .adapters import atomic_write, lua_table
    text = render(g)
    back = lua_table.dump_text(text)          # must load as the same data
    if not isinstance(back, dict):
        raise ValueError("global layer did not render to a Lua table")
    path().parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path(), text)


# --- edits --------------------------------------------------------------------

def option_path(name: str) -> list[str]:
    """"general:col.active_border" -> ["general", "col", "active_border"]."""
    return [p for p in re.split(r"[:.]", name) if p]


def set_hypr(name: str, value) -> dict:
    g = load()
    node = g["hyprland"]
    parts = option_path(name)
    for p in parts[:-1]:
        if not isinstance(node.get(p), dict):
            node[p] = {}
        node = node[p]
    node[parts[-1]] = value
    save(g)
    return g


def remove_hypr(name: str) -> dict:
    g = load()
    parts = option_path(name)
    chain = [g["hyprland"]]
    for p in parts[:-1]:
        nxt = chain[-1].get(p)
        if not isinstance(nxt, dict):
            return g
        chain.append(nxt)
    chain[-1].pop(parts[-1], None)
    for i in range(len(parts) - 2, -1, -1):        # drop emptied tables
        if not chain[i + 1]:
            chain[i].pop(parts[i], None)
    save(g)
    return g


def hypr_options(g: dict | None = None) -> dict[str, object]:
    """{"general:gaps_in": 4, "decoration:blur:enabled": False, ...}."""
    out = {}

    def walk(node, pre):
        for k, v in node.items():
            if isinstance(v, dict) and not ("colors" in v):     # a gradient table is a value
                walk(v, pre + [k])
            else:
                out[_name(pre + [k])] = v
    walk((g or load())["hyprland"], [])
    return out


def _name(parts: list[str]) -> str:
    """["general", "col", "active_border"] -> "general:col.active_border"
    (Hyprland's own names: the col.* family uses dots)."""
    if len(parts) >= 3 and parts[-2] == "col":
        return ":".join(parts[:-2]) + ":col." + parts[-1]
    return ":".join(parts)


def add_bind(bind: dict) -> dict:
    return add_binds([bind])


def add_binds(binds: list[dict]) -> dict:
    """Several global keybinds at once (one write)."""
    g = load()
    for bind in binds:
        b = {k: bind[k] for k in BIND_FIELDS if k in bind}
        if not isinstance(b.get("opts"), dict) or not b["opts"]:
            b.pop("opts", None)
        b.setdefault("group", "global")
        g["binds"].append(b)
    save(g)
    return g


def set_bind(index: int, bind: dict) -> dict:
    """Replace the fields of global bind `index` that `bind` has."""
    g = load()
    if not 0 <= index < len(g["binds"]):
        raise IndexError(f"no global keybind #{index + 1}")
    b = dict(g["binds"][index])
    for k in BIND_FIELDS:
        if k in bind:
            b[k] = bind[k]
    g["binds"][index] = b
    save(g)
    return g


def bind_summary(b: dict) -> str:
    """What a global bind does, in words."""
    if b.get("action") == "exec":
        return f"Run {b.get('arg', '')}".strip()
    for name, expr in ACTIONS:
        if expr == b.get("arg"):
            return name
    return str(b.get("arg") or "")


def from_shell_bind(b: dict) -> dict | None:
    """A shell's own bind (profile_binds) as a global keybind doing the same,
    or None when it runs the shell's own Lua code (nothing to copy)."""
    act, expr = b.get("action", ""), b.get("expr", "")
    if act.startswith("exec ") and act[5:].strip():
        g = {"action": "exec", "arg": act[5:].strip()}
    elif expr:
        g = {"action": "dispatch", "arg": expr}
    else:
        return None
    g.update(mods=b.get("mods", ""), key=b.get("key", ""), desc=b.get("desc", ""))
    if isinstance(b.get("opts"), dict) and b["opts"]:
        g["opts"] = dict(b["opts"])
    return g


def bind_text(b: dict) -> str:
    """What a global keybind does, short: the command, or the Hyprland action."""
    if b.get("action") == "exec":
        return str(b.get("arg", ""))
    named = bind_summary(b)
    return named if named != b.get("arg") else str(b.get("arg", "")).removeprefix("hl.dsp.")


def apply_live() -> str:
    """Make the running Hyprland take the global layer now: a config
    reload (Hyprland doesn't notice a change to global.lua by itself).
    Returns "" or why it couldn't."""
    import os
    import subprocess
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "Hyprland isn't running: applies at the next login"
    try:
        res = subprocess.run(["hyprctl", "reload"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"hyprctl reload failed: {e}"
    return "" if res.returncode == 0 else f"hyprctl reload failed: {res.stderr.strip() or res.stdout.strip()}"


def _plugin(g: dict, pid: str) -> dict:
    return g["plugins"].setdefault(pid, {"on": False, "settings": {}})


def set_plugin(pid: str, on: bool) -> dict:
    """Load plugin `pid` in every shell (on) or not."""
    g = load()
    _plugin(g, pid)["on"] = bool(on)
    save(g)
    return g


def set_plugin_option(pid: str, option: str, value) -> dict:
    """One of the plugin's own options ("window.style"), for every shell."""
    g = load()
    node = _plugin(g, pid)["settings"]
    parts = [p for p in option.split(".") if p]
    for p in parts[:-1]:
        if not isinstance(node.get(p), dict):
            node[p] = {}
        node = node[p]
    node[parts[-1]] = value
    save(g)
    return g


def remove_bind(index: int) -> dict:
    g = load()
    if 0 <= index < len(g["binds"]):
        g["binds"].pop(index)
        save(g)
    return g


def set_value(key: str, value) -> dict:
    """accent, or wallpaper.<field>, or shell_wallpapers.<id>, or layers.<field>."""
    g = load()
    if key == "accent":
        g["accent"] = value or ""
    elif key.startswith("wallpaper."):
        g["wallpaper"][key.split(".", 1)[1]] = value
    elif key.startswith("layers.") and key.split(".", 1)[1] in LAYER_FIELDS:
        g["layers"][key.split(".", 1)[1]] = value
    elif key.startswith("shell_wallpapers."):
        rid = key.split(".", 1)[1]
        if value:
            g["shell_wallpapers"][rid] = value
        else:
            g["shell_wallpapers"].pop(rid, None)
    else:
        raise KeyError(key)
    save(g)
    return g
