#!/usr/bin/env python3
"""List KoolDots binds (configs/system_keybinds.lua) that a profile's options table replaces or removes.
Usage (from ~/.config/hypr): keybind_collisions.py path/to/niri_options.lua"""
import re, sys
def norm(m, k):
    order = ["SUPER", "CTRL", "SHIFT", "ALT"]
    ms = sorted(set(m.upper().split()), key=lambda x: order.index(x) if x in order else 9)
    return " ".join(ms) + "+" + k.lower()
def binds(path):
    src = "\n".join(l for l in open(path).read().splitlines() if not l.strip().startswith("--"))
    out = {}
    for mm in re.finditer(r'bind\(\s*"([^"]*)",\s*"([^"]*)",(.{0,400}?)\n\)?', src, re.S):
        d = re.search(r'description = "([^"]*)"', src[mm.start():mm.start() + 600])
        out.setdefault(norm(mm.group(1), mm.group(2)), []).append(d.group(1) if d else "?")
    return out
sysb = binds("configs/system_keybinds.lua")
opt = open(sys.argv[1]).read()
for mm in re.finditer(r'mods = "([^"]*)", key = "([^"]*)".*?desc = "([^"]*)"', opt):
    k = norm(mm.group(1), mm.group(2))
    if k in sysb: print(f"{k:32} {sysb[k]}  ->  {mm.group(3)}")
for mm in re.finditer(r'\{ "([^"]*)", "([^"]*)" \}', opt):
    k = norm(mm.group(1), mm.group(2)); print(f"{k:32} {sysb.get(k)}  ->  (removed)")
