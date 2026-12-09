"""Generate the pywayland bindings for vpointer.py and vkeyboard.py into gen/
(git-ignored) on first use, from the protocol files beside this module (copies
of Hyprland's protocols/*.xml)."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROTOCOLS = ["wlr-virtual-pointer-unstable-v1.xml", "virtual-keyboard-unstable-v1.xml"]
PACKAGES = ["wlr_virtual_pointer_unstable_v1", "virtual_keyboard_unstable_v1"]


def ensure():
    gen = os.path.join(HERE, "gen")
    if all(os.path.isdir(os.path.join(gen, p)) for p in PACKAGES) and os.path.exists(os.path.join(gen, "__init__.py")):
        return
    subprocess.run([sys.executable, "-m", "pywayland.scanner", "-i", "/usr/share/wayland/wayland.xml",
                    *[os.path.join(HERE, p) for p in PROTOCOLS], "-o", gen], check=True, capture_output=True)
    open(os.path.join(gen, "__init__.py"), "w").close()
