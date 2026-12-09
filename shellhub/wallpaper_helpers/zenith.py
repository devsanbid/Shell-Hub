#!/usr/bin/env python3
"""shell-hub: show a picture in Zenith the way its own picker does
(modules/wallpaper.py, on_wallpaper_selected): swaybg at once, then its
history (shown again at the next start), its colors from the picture in the
scheme it has saved, the preview and the lock-screen picture. Zenith has no
command for it, so the steps run inside it over Fabric's D-Bus Execute.

    zenith.py PICTURE
"""
import json
import sys

from gi.repository import Gio, GLib

STEPS = '''
from functools import partial
from modules.wallpaper import WallpaperService, save_wallpaper_history, generate_wallpaper_preview
from modules.theme.switcher import SCHEMES, DEFAULT_SCHEME
from services.theme import ThemeService
from utils.lock import generate_lockscreen_image
s, t = WallpaperService(), ThemeService()
k = str(t.theme_config.get("scheme") or "")
k = k if k.startswith("scheme-") else "scheme-" + k
k = k if k in SCHEMES else DEFAULT_SCHEME
def preview(p=p, s=s, g=generate_wallpaper_preview):   # (exec scope: no closures)
    s.set_wallpaper_path(p, g(p))
s.apply_wallpaper(p)
s.queue_pick(partial(save_wallpaper_history, p), partial(t.generate_theme, p, k), preview,
             partial(generate_lockscreen_image, p))
'''


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__.strip().splitlines()[-1].strip(), file=sys.stderr)
        return 2
    code = f"p = {json.dumps(argv[0])}\n{STEPS}"
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync("org.Fabric.fabric.zenith", "/org/Fabric/fabric", "org.Fabric.fabric", "Execute",
                            GLib.Variant("(s)", (code,)), GLib.VariantType("(s)"),
                            Gio.DBusCallFlags.NONE, 30000, None)
    except GLib.Error as e:                 # not running (yet)
        print(e.message, file=sys.stderr)
        return 1
    err = res.unpack()[0]
    if err:
        print(f"zenith: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
