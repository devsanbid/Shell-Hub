"""Noctalia: read with `noctalia config export full --credentials omit`
(TOML, built-in defaults included, secrets left out), write with
`noctalia msg config-set <path> <toml value>`, which is Noctalia's own way to
change a setting: the running shell validates the value, saves it to its
overrides (~/.local/state/noctalia/settings.toml, never edited here) and
reloads. It answers "ok" or "error: ..." (exit code 1). Lists of plain values
are sent as a TOML array, which replaces the whole list; before that,
`noctalia msg config-get` must still show the list the settings center read.

Help text comes from Noctalia's translation file when it is installed
(/usr/share/noctalia/assets/translations/en.json, settings.schema.*).

[[settings]] keys this adapter reads:

    adapter = "noctalia"
    repo = "noctalia"                          # pseudo-repo it is listed under
    skip = ["plugin_settings", "hooks"]        # top-level tables not to list
    sections = { bar = "Bar" }                 # extra top-level -> section mapping
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tomllib
from functools import lru_cache
from pathlib import Path

from . import check_list, humanize, kind_of, number_bounds, same, scalar_list
from ..registry import Feature, section_of

TRANSLATIONS = Path("/usr/share/noctalia/assets/translations/en.json")

SECTIONS = {
    "accessibility": "Appearance", "audio": "Media", "backdrop": "Wallpapers",
    "bar": "Bar", "battery": "Monitors & input", "bluetooth": "Monitors & input",
    "brightness": "Monitors & input", "calendar": "Bar", "control_center": "Bar",
    "desktop_widgets": "Bar", "dock": "Bar", "hooks": "Other", "hot_corners": "Workspaces",
    "idle": "Lock & idle", "keybinds": "Keybinds", "location": "Other",
    "lockscreen": "Lock & idle", "lockscreen_widgets": "Lock & idle",
    "nightlight": "Monitors & input", "notification": "Notifications", "osd": "Notifications",
    "plugin_settings": "Other", "plugins": "Other", "shell": "Appearance",
    "storage": "Other", "system": "Other", "theme": "Appearance", "wallpaper": "Wallpapers",
    "weather": "Other", "widget": "Bar",
}

_BARE = re.compile(r"^[A-Za-z0-9_-]+$")


def available() -> bool:
    return shutil.which("noctalia") is not None


def export() -> dict:
    res = subprocess.run(["noctalia", "config", "export", "full", "--credentials", "omit"],
                         capture_output=True, text=True, timeout=10)
    if res.returncode != 0:
        raise RuntimeError(f"noctalia config export failed: {res.stderr.strip()[:300]}")
    return tomllib.loads(res.stdout)


@lru_cache(maxsize=1)
def _schema() -> dict:
    try:
        return json.loads(TRANSLATIONS.read_text())["settings"]["schema"]
    except Exception:
        return {}


def _help(path: tuple) -> tuple[str, str]:
    """(label, description) from Noctalia's translations, best effort."""
    sch = _schema()
    top = path[0].replace("_", "-")
    leaf = str(path[-1]).replace("_", "-")
    cands = [leaf, re.sub(r"-(ms|px|s)$", "", leaf)]
    for t in (top, "shared", "shell", "appearance", "panels", "services", "system", "desktop"):
        tbl = sch.get(t, {})
        for c in cands:
            e = tbl.get(c)
            if isinstance(e, dict):
                return e.get("label", ""), e.get("description", "")
    return "", ""


def _flatten(d: dict, prefix=()):
    for k, v in d.items():
        p = prefix + (k,)
        if isinstance(v, dict):
            yield from _flatten(v, p)
        else:
            yield p, v


def key_path(path) -> str:
    """A config-set path: segments with dots or slashes get TOML quotes."""
    return ".".join(s if _BARE.match(str(s)) else json.dumps(str(s)) for s in path)


def toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            raise ValueError("not a finite number")
        return repr(v)
    if isinstance(v, list):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    s = json.dumps(str(v), ensure_ascii=False)  # a TOML basic string
    return s.replace("\x7f", "\\u007f")      # DEL must be escaped in TOML


def read(recipe, spec: dict) -> list[Feature]:
    if not available():
        raise FileNotFoundError("noctalia is not installed")
    data = export()
    repo = spec.get("repo") or "noctalia"
    skip = set(spec.get("skip", []) or [])
    extra = spec.get("sections", {}) or {}
    feats = []
    for p, v in _flatten(data):
        if p[0] in skip:
            continue
        kind = kind_of(v)
        label, desc = _help(p)
        dotted = ".".join(map(str, p))
        editable_list = kind == "list" and scalar_list(v)
        f = Feature(
            id=f"{repo}/noctalia/{dotted}", title=label or humanize(p[-1]),
            subtitle=desc, section=section_of(extra.get(p[0]) or SECTIONS.get(p[0], p[0])),
            repo=repo, kind=kind,
            value=list(v) if editable_list else (v if kind != "list" else _show(v)), default=v,
            adapter="noctalia", key=dotted, locator={"path": list(p), "raw": v, "list": editable_list},
            group=" › ".join(humanize(x) for x in p[:-1]) or "General",
            source="noctalia config export full")
        if kind == "list" and not editable_list:
            f.readonly, f.reason = True, "a list of tables: change it in Noctalia's settings"
        if kind == "number":
            for k, b in number_bounds(v).items():
                setattr(f, k, b)
        feats.append(f)
    return feats


def _show(v) -> str:
    if isinstance(v, list) and all(not isinstance(x, (list, dict)) for x in v):
        return ", ".join(map(str, v))
    return f"{len(v)} entries" if isinstance(v, list) else str(v)


def coerce(feature: Feature, value):
    old = feature.locator.get("raw")
    if feature.locator.get("list"):
        return check_list(value)
    if isinstance(old, bool):
        if isinstance(value, str):
            if value.strip().lower() not in ("true", "false"):
                raise ValueError(f"{feature.title}: true or false")
            return value.strip().lower() == "true"
        return bool(value)
    if isinstance(old, int) and not isinstance(old, bool):
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, str):
            v = value.strip()
            return int(v) if re.fullmatch(r"-?\d+", v) else float(v)
        return value
    if isinstance(old, float) and not isinstance(value, bool):
        return float(value)
    if isinstance(old, str):
        return str(value)
    return value


def command(feature: Feature, value) -> list[str]:
    return ["noctalia", "msg", "config-set", key_path(feature.locator["path"]),
            toml_value(coerce(feature, value))]


def current(feature: Feature):
    """The value the running Noctalia has now (`noctalia msg config-get`),
    or None when it can't tell."""
    res = subprocess.run(["noctalia", "msg", "config-get", key_path(feature.locator["path"])],
                         capture_output=True, text=True, timeout=10)
    if res.returncode != 0:
        return None
    try:
        return tomllib.loads("v = " + res.stdout.strip())["v"]
    except (tomllib.TOMLDecodeError, ValueError):
        return None


def write(feature: Feature, value) -> str:
    cmd = command(feature, value)
    if feature.locator.get("list"):
        now = current(feature)
        if now is not None and not same(now, feature.value):
            raise ValueError(f"{feature.title}: the list changed in Noctalia since it was read; reload")
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    out = (res.stdout + res.stderr).strip()
    if res.returncode != 0 or out.lower().startswith("error"):
        raise ValueError(f"noctalia refused {feature.key}: {out[:300] or res.returncode}")
    feature.locator["raw"] = coerce(feature, value)
    return f"{feature.title}: set in Noctalia"
