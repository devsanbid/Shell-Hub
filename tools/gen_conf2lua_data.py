#!/usr/bin/env python3
"""Regenerate shellhub/conf2lua_data.json from a Hyprland source tree.

The converter (shellhub/conf2lua.py) needs to know which config keys,
rule effects, device fields, monitor fields and animation leaves exist in
the Hyprland version it targets, and what type each one has. This script
reads them straight out of the C++ sources so the table never has to be
typed by hand.

Usage: python3 tools/gen_conf2lua_data.py [HYPRLAND_SRC_DIR]
Default source dir: reference/hyprwm__Hyprland (Hyprland v0.57.2).
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "reference" / "hyprwm__Hyprland"
OUT = ROOT / "shellhub" / "conf2lua_data.json"


def read(rel):
    return (SRC / rel).read_text()


def config_values():
    text = read("src/config/values/ConfigValues.cpp")
    out = {}
    # Each value is declared as MS<Type>("name", ...). A declaration may span lines.
    parts = re.split(r"\bMS<", text)[1:]
    for part in parts:
        m = re.match(r'(\w+)>\(\s*"([^"]+)"', part)
        if not m:
            continue
        typ, name = m.group(1), m.group(2)
        entry = {"type": typ}
        # only look at this declaration (stop at the next top-level MS or end of vector)
        decl = part.split("\n        MS")[0]
        mm = re.search(r"\.map\s*=\s*OptionMap\{", decl)
        if mm:
            entry["map"] = dict((k, int(v)) for k, v in re.findall(r'\{"([^"]+)",\s*(-?\d+)\}', decl[mm.end():]))
        rng = re.search(r"\.min\s*=\s*(-?[\d.]+)", decl)
        if rng:
            entry["min"] = float(rng.group(1))
        rng = re.search(r"\.max\s*=\s*(-?[\d.]+)", decl)
        if rng:
            entry["max"] = float(rng.group(1))
        lua_name = name.replace(":", ".").replace("-", "_")
        out[lua_name] = entry
    return out


FACTORY_RE = re.compile(r'\{"(\w+)",\s*\[\]\(\)\s*->\s*ILuaConfigValue\*\s*\{\s*return new CLuaConfig(\w+)\(')


def desc_table(rel, table_name):
    text = read(rel)
    start = text.index(table_name)
    end = text.index("};", start)
    return {n: t for n, t in FACTORY_RE.findall(text[start:end])}


def match_props():
    text = read("src/desktop/rule/Rule.cpp")
    start = text.index("MATCH_PROP_STRINGS")
    end = text.index("RULE_ENGINES", start)
    return sorted(set(re.findall(r'RULE_PROP_\w+,\s*"(\w+)"', text[start:end])))


def animation_leaves():
    text = read("src/config/shared/animation/AnimationTree.cpp")
    return [n for n in re.findall(r'createNode\("(\w+)"', text) if not n.startswith("__")]


def dispatchers():
    text = read("src/config/lua/bindings/LuaBindingsDispatchers.cpp")
    body = text[text.index("void Internal::registerDispatcherBindings"):]
    out, pending = [], []
    for line in body.splitlines():
        m = re.search(r'setDispatcherFn\(L, "(\w+)"', line)
        if m:
            pending.append(m.group(1))
            continue
        m = re.search(r'lua_setfield\(L, -2, "(\w+)"\)', line)
        if m:
            ns = m.group(1)
            out += [d if ns == "dsp" else f"{ns}.{d}" for d in pending]
            pending = []
    return sorted(out)


def main():
    data = {
        "hyprland_version": (SRC / "VERSION").read_text().strip() if (SRC / "VERSION").exists() else "?",
        "config": config_values(),
        "window_rule_effects": desc_table("src/config/lua/bindings/LuaBindingsInternal.hpp", "WINDOW_RULE_EFFECT_DESCS[]"),
        "layer_rule_effects": desc_table("src/config/lua/bindings/LuaBindingsConfigRules.cpp", "LAYER_RULE_EFFECT_DESCS[]"),
        "workspace_rule_fields": desc_table("src/config/lua/bindings/LuaBindingsConfigRules.cpp", "WORKSPACE_RULE_FIELDS[]"),
        "monitor_fields": desc_table("src/config/lua/bindings/LuaBindingsConfigRules.cpp", "MONITOR_FIELDS[]"),
        "device_fields": desc_table("src/config/lua/bindings/LuaBindingsConfigRules.cpp", "DEVICE_FIELDS[]"),
        "match_props": match_props(),
        "animation_leaves": animation_leaves(),
        "dispatchers": dispatchers(),
    }
    OUT.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    print(f"wrote {OUT}: {len(data['config'])} config keys, {len(data['window_rule_effects'])} window effects, "
          f"{len(data['layer_rule_effects'])} layer effects, {len(data['device_fields'])} device fields, "
          f"{len(data['animation_leaves'])} animation leaves, {len(data['dispatchers'])} dispatchers")


if __name__ == "__main__":
    main()
