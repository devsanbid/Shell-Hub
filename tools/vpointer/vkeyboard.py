#!/usr/bin/env python3
"""Press keys through a virtual keyboard that uses the session's own keymap.

    tools/vpointer/vkeyboard.py SUPER+w            one combo
    tools/vpointer/vkeyboard.py Escape 'SUPER SHIFT+Tab'   several, in order

Mods: SUPER, SHIFT, CTRL, ALT. Keys: letters, digits, F1-F12 and the names in
KEYS below. Unlike wtype, which uploads a small keymap of its own (its first
key lands on keycode 9, Escape on a real keyboard, so Hyprland's binds saw
Super+w as Super+Escape), this copies the seat's keymap from wl_keyboard and
sends real evdev codes, so binds fire as they do for the physical keyboard.
"""
import mmap
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _gen  # noqa: E402

_gen.ensure()

from pywayland.client import Display  # noqa: E402
from gen.wayland import WlSeat  # noqa: E402
from gen.virtual_keyboard_unstable_v1 import ZwpVirtualKeyboardManagerV1  # noqa: E402

# evdev codes (linux/input-event-codes.h) and xkb modifier masks.
MODS = {"SUPER": (125, 64), "SHIFT": (42, 1), "CTRL": (29, 4), "ALT": (56, 8)}
KEYS = {"escape": 1, "tab": 15, "return": 28, "enter": 28, "space": 57, "backspace": 14, "delete": 111,
        "left": 105, "right": 106, "up": 103, "down": 108, "home": 102, "end": 107,
        "minus": 12, "equal": 13, "comma": 51, "period": 52, "grave": 41,
        "semicolon": 39, "apostrophe": 40, "slash": 53}
for i, row in enumerate(["qwertyuiop", "asdfghjkl", "zxcvbnm"]):
    for j, ch in enumerate(row):
        KEYS[ch] = (16, 30, 44)[i] + j
for i, ch in enumerate("1234567890"):
    KEYS[ch] = 2 + i
for i in range(1, 11):
    KEYS[f"f{i}"] = 58 + i
KEYS["f11"], KEYS["f12"] = 87, 88


class Keyboard:
    def __init__(self):
        self.display = Display()
        self.display.connect()
        reg = self.display.get_registry()
        found = {}
        reg.dispatcher["global"] = lambda r, name, iface, ver: found.__setitem__(iface, (name, ver))
        self.display.roundtrip()
        seat = reg.bind(found["wl_seat"][0], WlSeat, min(found["wl_seat"][1], 7))
        mgr = reg.bind(found["zwp_virtual_keyboard_manager_v1"][0], ZwpVirtualKeyboardManagerV1, 1)
        # The seat's keymap, as every client gets it.
        km = {}
        kb = seat.get_keyboard()

        def on_keymap(_kb, fmt, fd, size):
            with mmap.mmap(fd, size, prot=mmap.PROT_READ) as m:
                km["data"] = bytes(m[:size])
            km["fmt"] = fmt
            os.close(fd)

        kb.dispatcher["keymap"] = on_keymap
        self.display.roundtrip()
        self.display.roundtrip()
        if "data" not in km:
            raise SystemExit("no keymap from the seat")
        self.vk = mgr.create_virtual_keyboard(seat)
        fd = os.memfd_create("vkeyboard-keymap")
        os.write(fd, km["data"])
        os.lseek(fd, 0, os.SEEK_SET)
        self.vk.keymap(km["fmt"], fd, len(km["data"]))
        os.close(fd)
        kb.release()
        self.display.roundtrip()

    def _key(self, code, down):
        self.vk.key(int(time.monotonic() * 1000) & 0xFFFFFFFF, code, 1 if down else 0)
        self.display.flush()

    def combo(self, spec):
        mods_part, _, key = spec.rpartition("+")
        mods = [m.upper() for m in mods_part.replace("+", " ").split()]
        code = KEYS.get(key.lower())
        if code is None or any(m not in MODS for m in mods):
            raise SystemExit(f"unknown key or modifier in {spec!r}")
        mask = 0
        for m in mods:
            self._key(MODS[m][0], True)
            mask |= MODS[m][1]
        self.vk.modifiers(mask, 0, 0, 0)
        time.sleep(0.03)
        self._key(code, True)
        time.sleep(0.05)
        self._key(code, False)
        time.sleep(0.03)
        for m in reversed(mods):
            self._key(MODS[m][0], False)
        self.vk.modifiers(0, 0, 0, 0)
        self.display.flush()
        time.sleep(0.05)

    def close(self):
        self.display.roundtrip()
        self.vk.destroy()
        self.display.flush()
        self.display.disconnect()


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    k = Keyboard()
    try:
        for spec in argv:
            k.combo(spec)
    finally:
        k.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
