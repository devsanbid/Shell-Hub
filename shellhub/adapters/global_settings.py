"""The global layer (~/.config/shell-hub/common/global.lua) as features:
the Hyprland settings and keybinds every shell gets over its own (the
settings center's Global page). Each Hyprland setting's kind, limits and
choices come from the running Hyprland (`hyprctl descriptions -j`); without
one they are guessed from the value. Writes go through shellhub.global_layer
and reload Hyprland so they apply at once.
"""
from __future__ import annotations

import json
import re
import subprocess

from .. import global_layer as G
from ..registry import Feature

REPO = "global"
_DESC: dict | None = None


def descriptions() -> dict[str, dict]:
    """{option name: hyprctl's description entry}; {} without Hyprland."""
    global _DESC
    if _DESC is None:
        try:
            res = subprocess.run(["hyprctl", "descriptions", "-j"], capture_output=True, text=True, timeout=5)
            got = json.loads(res.stdout) if res.returncode == 0 else []
        except (OSError, ValueError, subprocess.TimeoutExpired):
            got = []
        _DESC = {d["name"]: d for d in got if isinstance(d, dict) and d.get("name")}
    return _DESC


def humanize(name: str) -> str:
    """"general:gaps_in" -> "Gaps in"; one level deeper keeps its parent:
    "decoration:blur:enabled" -> "Blur: enabled"."""
    parts = name.split(":")
    last = parts[-1].removeprefix("col.").replace("_", " ").strip()
    t = last[:1].upper() + last[1:]
    if len(parts) >= 3:
        parent = parts[-2].replace("_", " ")
        t = f"{parent[:1].upper()}{parent[1:]}: {last}"
    return t


def shown(v) -> str:
    if isinstance(v, bool):
        return "On" if v else "Off"
    return str(v)


def where(name: str) -> str:
    """"decoration:blur:enabled" -> "Decoration › Blur"."""
    parts = re.split(r"[:.]", name)[:-1]
    return " › ".join(p.replace("_", " ").capitalize() for p in parts)


# Groups for picking a Hyprland setting (settings center, Global page): label
# and the option-name prefixes it takes. The longest matching prefix wins, so
# "decoration:blur:" goes to Blur, the rest of "decoration:" to Rounding & opacity.
OPTION_GROUPS = (
    ("Windows & gaps", ("general:", "layout:")),
    ("Rounding & opacity", ("decoration:",)),
    ("Blur", ("decoration:blur:", "decoration:motion_blur:")),
    ("Shadows & glow", ("decoration:shadow:", "decoration:glow:")),
    ("Wobbly windows", ("decoration:wobble:",)),
    ("Animations", ("animations:",)),
    ("Keyboard & mouse", ("input:",)),
    ("Touchpad", ("input:touchpad:",)),
    ("Touch & tablet", ("input:tablet:", "input:tablettool:", "input:touchdevice:", "input:virtualkeyboard:")),
    ("Gestures", ("gestures:",)),
    ("Window groups (tabs)", ("group:",)),
    ("Dwindle layout", ("dwindle:",)),
    ("Master layout", ("master:",)),
    ("Scrolling layout", ("scrolling:",)),
    ("Cursor", ("cursor:",)),
    ("Keybind behavior", ("binds:",)),
    ("Misc", ("misc:",)),
    ("Rendering & system", ("render:", "opengl:", "experimental:", "xwayland:", "ecosystem:", "quirks:",
                            "layers:", "input-capture:")),
    ("Debug", ("debug:",)),
)
OTHER_GROUP = "Other"


def option_group(name: str) -> str:
    """The OPTION_GROUPS label of a Hyprland option ("decoration:blur:size" -> "Blur")."""
    n = name.replace(".", ":") + ":"
    best, best_len = OTHER_GROUP, 0
    for group, prefixes in OPTION_GROUPS:
        for pre in prefixes:
            if n.startswith(pre) and len(pre) > best_len:
                best, best_len = group, len(pre)
    return best


def group_order(group: str) -> int:
    for i, (g, _p) in enumerate(OPTION_GROUPS):
        if g == group:
            return i
    return len(OPTION_GROUPS)


def choices_of(d: dict) -> list[tuple[str, int]]:
    """A choice option's (label, value) pairs, in value order."""
    out = []
    for m in d.get("map") or []:
        if isinstance(m, dict):
            out += [(str(k), v) for k, v in m.items()]
    return sorted(out, key=lambda kv: kv[1])


def value_from_current(d: dict):
    """The value to start a new override at: what Hyprland has now."""
    cur = d.get("current", d.get("default"))
    if ".col." in d["name"].replace(":", ".") and isinstance(cur, str):
        m = re.fullmatch(r"([0-9a-fA-F]{8})(?:\s+0deg)?", cur.strip())
        if m:
            return f"rgba({m.group(1).lower()})"
    return cur


def hypr_feature(name: str, value, d: dict | None) -> Feature:
    d = d or {}
    f = Feature(id=f"{REPO}/global_settings/hypr:{name}", title=humanize(name),
                subtitle=(d.get("description") or "").strip().rstrip(".").capitalize(),
                section="Global", repo=REPO, kind="value", value=value, default=d.get("default"),
                adapter="global_settings", locator={"what": "hypr", "name": name}, key=name,
                group=where(name), source="global.lua")
    if isinstance(value, dict):
        f.readonly, f.reason = True, "a gradient: edit it in global.lua"
        f.value = " ".join(str(c) for c in value.get("colors", [])) + (f" {value['angle']}deg" if "angle" in value else "")
        return f
    pairs = choices_of(d)
    if pairs and isinstance(value, int) and not isinstance(value, bool):
        f.kind = "choice"
        f.choices = [p[0] for p in pairs]
        f.value = next((p[0] for p in pairs if p[1] == value), str(value))
        f.locator["map"] = dict(pairs)
    elif isinstance(value, bool) or isinstance(d.get("default"), bool) and isinstance(value, int):
        f.kind, f.value = "toggle", bool(value)
    elif ".col." in name.replace(":", ".") or name.split(":")[-1].startswith("col."):
        f.kind = "color" if isinstance(value, str) and re.fullmatch(r"rgba?\([0-9a-fA-F]{6,8}\)|0x[0-9a-fA-F]{8}", value) \
            else "value"
    elif isinstance(value, (int, float)):
        f.kind = "number"
        if d.get("min") is not None:
            f.min = float(d["min"])
        if d.get("max") is not None:
            f.max = float(d["max"])
        if isinstance(value, float) or isinstance(d.get("default"), float) or \
                (f.max is not None and f.min is not None and f.max - f.min <= 2):
            f.digits, f.step = 2, 0.05
            f.value = float(value)
    return f


def bind_feature(i: int, b: dict) -> Feature:
    v = {"mods": b.get("mods", ""), "key": b.get("key", "")}
    if b.get("disabled"):
        v["disabled"] = True
    return Feature(id=f"{REPO}/global_settings/bind:{i}", title=b.get("desc") or G.bind_summary(b),
                   subtitle=G.bind_summary(b), section="Keybinds", repo=REPO, kind="keybind", value=v,
                   adapter="global_settings", locator={"what": "bind", "index": i}, key=f"binds.{i}",
                   group="Global keybinds", source="global.lua")


def read(recipe, spec: dict) -> list[Feature]:
    if not G.path().exists():
        return []
    g = G.load()
    desc = descriptions()
    feats = [hypr_feature(n, v, desc.get(n)) for n, v in sorted(G.hypr_options(g).items())]
    feats += [bind_feature(i, b) for i, b in enumerate(g["binds"]) if isinstance(b, dict)]
    return feats


def write(feature: Feature, value, force: bool = False) -> str:
    loc = feature.locator or {}
    if loc.get("what") == "hypr":
        stored = value
        if feature.kind == "choice":        # the row shows the label, the file gets the number
            stored = (loc.get("map") or {}).get(str(value), value)
        G.set_hypr(loc["name"], stored)
        note = G.apply_live()
        msg = f"{feature.title}: {value} in every shell"
    elif loc.get("what") == "bind":
        G.set_bind(loc["index"], {"mods": value.get("mods", ""), "key": value.get("key", ""),
                                  "disabled": bool(value.get("disabled"))})
        note = G.apply_live()
        msg = f"{feature.title}: saved for every shell"
    else:
        raise ValueError(f"not a global setting: {feature.key}")
    return msg + (f" ({note})" if note else "")
