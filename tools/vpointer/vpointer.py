#!/usr/bin/env python3
"""Drive the real pointer from a script (wlr-virtual-pointer, no root needed).

    tools/vpointer/vpointer.py move X Y        absolute, global layout pixels
    tools/vpointer/vpointer.py click X Y [left|right|middle]
    tools/vpointer/vpointer.py drag X1 Y1 X2 Y2 [steps=25] [ms=12]
    tools/vpointer/vpointer.py script 'move 100 100; down; move 300 300; up; sleep 200'

For live tests of things /dev/uinput would need root for (overview drags,
clicks on bars). Needs python3-pywayland; the bindings are generated into
gen/ on first use (_gen.py). Keys: vkeyboard.py beside this script.

Keep a whole drag in one call: when a call ends with the button still down
and a later call releases it, the drop is lost (seen with the overview).
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _gen  # noqa: E402

_gen.ensure()

from pywayland.client import Display  # noqa: E402
from gen.wayland import WlSeat  # noqa: E402
from gen.wlr_virtual_pointer_unstable_v1 import ZwlrVirtualPointerManagerV1  # noqa: E402

BUTTONS = {"left": 0x110, "right": 0x111, "middle": 0x112, "back": 0x113, "forward": 0x114}  # back/forward: BTN_SIDE/BTN_EXTRA


def layout_extent():
    mons = json.loads(subprocess.run(["hyprctl", "monitors", "-j"], capture_output=True, text=True).stdout)
    x0 = min(m["x"] for m in mons)
    y0 = min(m["y"] for m in mons)
    x1 = max(m["x"] + int(m["width"] / m["scale"]) for m in mons)
    y1 = max(m["y"] + int(m["height"] / m["scale"]) for m in mons)
    return x0, y0, x1 - x0, y1 - y0


class Pointer:
    def __init__(self):
        self.display = Display()
        self.display.connect()
        reg = self.display.get_registry()
        self.globals = {}

        def on_global(registry, name, interface, version):
            self.globals[interface] = (name, version)

        reg.dispatcher["global"] = on_global
        self.display.roundtrip()
        seat_name, seat_ver = self.globals["wl_seat"]
        mgr_name, mgr_ver = self.globals["zwlr_virtual_pointer_manager_v1"]
        self.seat = reg.bind(seat_name, WlSeat, min(seat_ver, 7))
        self.mgr = reg.bind(mgr_name, ZwlrVirtualPointerManagerV1, min(mgr_ver, 2))
        self.ptr = self.mgr.create_virtual_pointer(self.seat)
        self.x0, self.y0, self.w, self.h = layout_extent()
        self.display.roundtrip()

    def _t(self):
        return int(time.monotonic() * 1000) & 0xFFFFFFFF

    def move(self, x, y):
        self.ptr.motion_absolute(self._t(), int(x) - self.x0, int(y) - self.y0, self.w, self.h)
        self.ptr.frame()
        self.display.flush()

    def button(self, name, down):
        self.ptr.button(self._t(), BUTTONS[name], 1 if down else 0)
        self.ptr.frame()
        self.display.flush()

    def close(self):
        self.display.roundtrip()
        self.ptr.destroy()
        self.display.flush()
        self.display.disconnect()


def run(cmds):
    p = Pointer()
    pos = None
    try:
        for c in cmds:
            a = c.split()
            if not a:
                continue
            op = a[0]
            if op == "move":
                pos = (float(a[1]), float(a[2]))
                p.move(*pos)
            elif op in ("down", "up"):
                p.button(a[1] if len(a) > 1 else "left", op == "down")
            elif op == "sleep":
                p.display.flush()
                time.sleep(float(a[1]) / 1000)
            elif op == "click":
                p.move(float(a[1]), float(a[2]))
                time.sleep(0.05)
                b = a[3] if len(a) > 3 else "left"
                p.button(b, True)
                time.sleep(0.06)
                p.button(b, False)
            elif op == "glide":  # glide X Y [steps] [ms]: smooth move from the last position
                x2, y2 = float(a[1]), float(a[2])
                steps = int(a[3]) if len(a) > 3 else 25
                ms = float(a[4]) if len(a) > 4 else 12
                x1, y1 = pos if pos else (x2, y2)
                for i in range(1, steps + 1):
                    p.move(x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps)
                    time.sleep(ms / 1000)
                pos = (x2, y2)
            else:
                raise SystemExit(f"unknown op {op!r}")
            time.sleep(0.01)
    finally:
        p.close()


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    op = argv[0]
    if op == "script":
        run(argv[1].split(";"))
    elif op == "drag":
        x1, y1, x2, y2 = argv[1:5]
        steps = argv[5] if len(argv) > 5 else "25"
        ms = argv[6] if len(argv) > 6 else "12"
        run([f"move {x1} {y1}", "sleep 80", "down left", "sleep 120", f"glide {x2} {y2} {steps} {ms}",
             "sleep 150", "up left"])
    else:
        run([" ".join(argv)])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
