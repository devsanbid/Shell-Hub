#!/usr/bin/env python3
"""Screenshots of the settings center without showing it on screen.

    tools/gui_shot.py <out-dir> [page ...]

Pages: home shells extras keys about topic:<Section> search:<text>
view:<profile> (switches whose settings are shown, for the pages after it)
hover:<profile> (the shell card's hover preview), dialog:<profile> (the
shell's details dialog, closed again after the shot), keydialog (the
change-keybind dialog for the first keybind shown), global (the Global
page), optdialog[:<n>] (its "Add a setting" list, group n picked),
shellbinds[:<n>] (its "Show shell keybinds" list, n ticked), binddialog[:<n>] (its keybind
dialog: a new one, or global keybind n), scroll:<px> (the page shown
last, scrolled down).

SHELLHUB_SHOT_COMMON=<dir> reads the common and global layers from <dir>
instead of ~/.config/shell-hub/common (to show a global layer without
changing yours); SHELLHUB_SHOT_DESC=<file> gives Hyprland's option list
(`hyprctl descriptions -j`), since no Hyprland runs inside the shot.

The window runs in a headless Mutter (a virtual 1300x900 monitor, on a
private D-Bus session started for the run), so nothing shows on your screen,
and each page is drawn by GTK itself into <out-dir>/<n>-<page>.png.
(A hidden Hyprland workspace doesn't work: Hyprland sends no frame
callbacks there, so GTK never lays out the pages added after the first
frame. GTK's Broadway backend stalls the same way without a browser.)
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

APP = "dev.shellhub.Shot"
W, H = 1220, 820


SOCKET = "wayland-shellhub-shot"


def main() -> int:
    out = Path(sys.argv[1]).resolve()
    pages = sys.argv[2:] or ["home"]
    out.mkdir(parents=True, exist_ok=True)
    if os.environ.get("SHELLHUB_SHOT_INNER"):
        return run(out, pages)
    # mutter and this script again inside it, on a private D-Bus session
    inner = " ".join(subprocess.list2cmdline([x]) for x in [sys.executable, __file__, str(out), *pages])
    script = (f"mutter --headless --virtual-monitor 1300x900 --wayland-display={SOCKET} --no-x11 "
              f">/dev/null 2>&1 & m=$!; "
              f"for i in $(seq 50); do [ -S \"$XDG_RUNTIME_DIR/{SOCKET}\" ] && break; sleep 0.1; done; "
              f"WAYLAND_DISPLAY={SOCKET} SHELLHUB_SHOT_INNER=1 GDK_BACKEND=wayland {inner}; rc=$?; "
              f"kill $m; wait $m 2>/dev/null; exit $rc")
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE")}
    return subprocess.run(["dbus-run-session", "--", "bash", "-c", script], env=env).returncode


def run(out: Path, pages: list[str]) -> int:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gsk", "4.0")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk, GLib, Gsk, Gtk
    from shellhub.gui import settings as S
    if os.environ.get("SHELLHUB_SHOT_COMMON"):
        from shellhub import paths
        paths.COMMON = Path(os.environ["SHELLHUB_SHOT_COMMON"])
    if os.environ.get("SHELLHUB_SHOT_DESC"):
        import json
        from shellhub.adapters import global_settings
        global_settings._DESC = {d["name"]: d for d in json.loads(Path(os.environ["SHELLHUB_SHOT_DESC"]).read_text())}

    app = S.SettingsApp(APP)
    state = {"i": 0, "win": None, "wait": 0}

    def snap(name: str) -> None:
        win = state["win"]
        c = win      # the whole window, dialogs included
        w, h = c.get_width(), c.get_height()
        p = Gtk.WidgetPaintable.new(c)
        s = Gtk.Snapshot()
        p.snapshot(s, w, h)
        node = s.to_node()
        if node is None:
            print(f"{name}: nothing drawn ({w}x{h}, mapped={c.get_mapped()}, win={win.get_mapped()})", flush=True)
            return
        tex = win.get_renderer().render_texture(node, None)
        dest = out / f"{state['i']:02d}-{name.replace(':', '_').replace('/', '_').replace(' ', '_')}.png"
        tex.save_to_png(str(dest))
        print(dest, w, h, flush=True)

    def step():
        if state.get("dialog"):
            state.pop("dialog").close()
        win = state["win"] = state["win"] or app.get_active_window()
        if (win is None or not win.feats) and state["wait"] < 120:      # still loading
            state["wait"] += 1
            return True
        if state["i"] >= len(pages):
            app.quit()
            return False
        page = pages[state["i"]]
        kind, _, arg = page.partition(":")
        if kind == "view":
            win.set_viewing(arg)
        elif kind == "topic":
            win.go(("topic", arg))
        elif kind == "search":
            win.search.set_text(arg)
        elif kind == "dialog":
            state["dialog"] = S.ShellDialog(win, win.recipes[arg])
            state["dialog"].present(win)
        elif kind == "keydialog":
            f = next(f for f in win.view_feats() if f.kind == "keybind" and not f.readonly)
            state["dialog"] = S.KeybindDialog(win, f, lambda *_: None)
            state["dialog"].present(win)
        elif kind == "scroll":
            # scroll the page shown last down by <px> (no new page)
            sc = win.stack.get_visible_child()
            if isinstance(sc, Gtk.ScrolledWindow):
                sc.get_vadjustment().set_value(float(arg))
        elif kind == "optdialog":
            state["dialog"] = S.HyprOptionDialog(win)
            if arg:                                     # optdialog:<n>: the n-th group picked
                state["dialog"].nav.select_row(state["dialog"].nav.get_row_at_index(int(arg)))
            state["dialog"].present(win)
        elif kind == "shellbinds":
            # shellbinds[:<n>]: the "Show shell keybinds" list, the first n copyable ones ticked
            d = state["dialog"] = S.ShellBindsDialog(win)
            row, n = d.lb.get_first_child(), int(arg or 0)
            while row is not None and n > 0:
                if getattr(row, "check", None) is not None:
                    row.check.set_active(True)
                    n -= 1
                row = row.get_next_sibling()
            d.present(win)
        elif kind == "binddialog":
            state["dialog"] = S.GlobalBindDialog(win, int(arg) if arg else None)
            state["dialog"].present(win)
        elif kind == "hover":
            # the card's tooltip content, drawn on its own
            r = win.recipes[arg]
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.append(S.shot(r.id, S.shell_name(r), 640, 360))
            box.append(S.label(r.data.get("tagline", ""), "dim"))
            win._show_widget(box)
        else:
            if win.search.get_text():
                win.search.set_text("")
            win.go((kind, None))
        GLib.timeout_add(900, lambda: (snap(page), state.__setitem__("i", state["i"] + 1),
                                       GLib.timeout_add(100, step))[0] and False)
        return False

    def activated(*_):
        w = app.get_active_window()
        if w:
            w.set_default_size(W, H)
        GLib.timeout_add(500, step)
    GLib.timeout_add_seconds(150, lambda: app.quit() or False)    # never hang
    app.connect("activate", activated)
    app.run([])
    return 0


if __name__ == "__main__":
    sys.exit(main())
