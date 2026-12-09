#!/usr/bin/env python3
"""Real pointer input against the settings center, off screen.

    tools/gui_input_test.py

Runs the settings center in a headless Mutter on a private D-Bus session
(like tools/gui_shot.py, so nothing shows on your screen and your pointer
isn't touched) and drives it through Mutter's RemoteDesktop D-Bus API:
the mouse's back/forward side buttons through the page history, a click
inside and outside the shell dialog, back closing a dialog and leaving a
search. Prints one line per check; exit 1 if any failed.
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOCKET = "wayland-shellhub-input"
BTN_LEFT, BTN_SIDE, BTN_EXTRA = 0x110, 0x113, 0x114

if not os.environ.get("INNER"):
    script = (f"mutter --headless --virtual-monitor 1300x900 --wayland-display={SOCKET} --no-x11 >/dev/null 2>&1 & m=$!; "
              f"for i in $(seq 50); do [ -S \"$XDG_RUNTIME_DIR/{SOCKET}\" ] && break; sleep 0.1; done; "
              f"WAYLAND_DISPLAY={SOCKET} INNER=1 GDK_BACKEND=wayland {sys.executable} {__file__}; rc=$?; "
              f"kill $m; wait $m 2>/dev/null; exit $rc")
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE")}
    sys.exit(subprocess.run(["dbus-run-session", "--", "bash", "-c", script], env=env).returncode)

sys.path.insert(0, HERE)
import gi  # noqa: E402
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gio, GLib, Gtk  # noqa: E402
from shellhub.gui import settings as S  # noqa: E402

app = S.SettingsApp("dev.shellhub.InputTest")

bus = Gio.bus_get_sync(Gio.BusType.SESSION)
st = {"pos": None, "win": None, "sess": None, "results": [], "fail": 0}


def rd(method, args=None, path=None, iface="org.gnome.Mutter.RemoteDesktop.Session", rtype=None):
    return bus.call_sync("org.gnome.Mutter.RemoteDesktop", path or st["sess"], iface, method, args,
                         GLib.VariantType(rtype) if rtype else None, 0, -1, None)


def check(name, ok, extra=""):
    st["results"].append(f"{'ok  ' if ok else 'FAIL'} {name} {extra}")
    st["fail"] += 0 if ok else 1


def steps():
    win = st["win"]
    yield 200
    # pointer into the window: corner first, then walk to the target by feedback
    rd("NotifyPointerMotionRelative", GLib.Variant("(dd)", (-5000.0, -5000.0)))
    yield 150

    def to(tx, ty):
        for _ in range(12):
            rd("NotifyPointerMotionRelative", GLib.Variant("(dd)", (
                (tx - st["pos"][0]) if st["pos"] else 400.0, (ty - st["pos"][1]) if st["pos"] else 300.0)))
            yield 120
            if st["pos"] and abs(st["pos"][0] - tx) < 1.5 and abs(st["pos"][1] - ty) < 1.5:
                return

    def press(btn):
        rd("NotifyPointerButton", GLib.Variant("(ib)", (btn, True)))
        yield 60
        rd("NotifyPointerButton", GLib.Variant("(ib)", (btn, False)))
        yield 300

    yield from to(700, 400)
    check("pointer in window", st["pos"] is not None, str(st["pos"]))
    for k in (("shells", None), ("keys", None), ("about", None)):
        win.go(k)
        yield 250
    hist = [e[0][0] for e in win._history]
    check("history", hist[-4:] == ["home", "shells", "keys", "about"], str(hist))
    yield from press(BTN_SIDE)
    check("back -> keys", win.page_key == ("keys", None), str(win.page_key))
    yield from press(BTN_SIDE)
    check("back -> shells", win.page_key == ("shells", None), str(win.page_key))
    yield from press(BTN_EXTRA)
    check("forward -> keys", win.page_key == ("keys", None), str(win.page_key))
    yield from press(BTN_SIDE)
    win.go(("extras", None))          # new page after going back drops the forward entries
    yield 250
    yield from press(BTN_EXTRA)
    check("forward after a new page does nothing", win.page_key == ("extras", None), str(win.page_key))

    # shell dialog: inside click keeps it, outside click closes it
    rid = "darkshadow" if "darkshadow" in win.recipes else next(iter(win.recipes))
    d = S.ShellDialog(win, win.recipes[rid])
    d.present(win)
    # while a dialog is open only the dialog gets pointer events: track there
    dm = Gtk.EventControllerMotion()
    dm.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    dm.connect("motion", lambda _c, x, y: st.__setitem__("pos", (x, y)))
    d.add_controller(dm)
    yield 900
    panel = d.get_child().get_parent()
    while panel is not None and panel.get_css_name() != "sheet":
        panel = panel.get_parent()
    ok, r = panel.compute_bounds(win)
    check("panel is the sheet", panel.get_css_name() == "sheet",
          f"{panel.get_css_name()} {r.origin.x:.0f},{r.origin.y:.0f} {r.size.width:.0f}x{r.size.height:.0f} in {win.get_width()}x{win.get_height()}")
    yield from to(r.origin.x + r.size.width / 2, r.origin.y + 60)
    yield from press(BTN_LEFT)
    check("click inside keeps it open", win.get_visible_dialog() is d)
    yield from to(max(5, r.origin.x / 2), r.origin.y + r.size.height / 2)
    yield from press(BTN_LEFT)
    yield 500
    check("click outside closes it", win.get_visible_dialog() is None)
    check("page unchanged", win.page_key == ("extras", None), str(win.page_key))
    yield from press(BTN_LEFT)          # dialog gone: this click reaches the page (a sidebar row)
    check("click after close", win.get_visible_dialog() is None)

    # back button with the dialog open closes the dialog, stays on the page
    before = win.page_key
    d2 = S.ShellDialog(win, win.recipes[rid])
    d2.present(win)
    yield 900
    yield from press(BTN_SIDE)
    yield 400
    check("back closes the dialog", win.get_visible_dialog() is None)
    check("back with dialog keeps page", win.page_key == before, f"{win.page_key} (was {before})")
    # search: back clears it
    win.search.set_text("color")
    yield 400
    yield from press(BTN_SIDE)
    check("back clears search", win.search.get_text() == "" and win.page_key == before, f"{win.page_key!r} {win.search.get_text()!r}")
    yield from press(BTN_SIDE)
    check("then back goes to the previous page", win.page_key != before, f"{before} -> {win.page_key}")


def run_steps(gen):
    try:
        delay = next(gen)
    except StopIteration:
        print("\n".join(st["results"]))
        print(f"{st['fail']} failed")
        app.quit()
        return False
    except Exception:
        import traceback
        traceback.print_exc()
        st["fail"] += 1
        print("\n".join(st["results"]))
        app.quit()
        return False
    GLib.timeout_add(delay, run_steps, gen)
    return False


def wait_loaded():
    win = app.get_active_window()
    if win is None or not win.feats:
        return True
    st["win"] = win
    mc = Gtk.EventControllerMotion()
    mc.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    mc.connect("motion", lambda _c, x, y: st.__setitem__("pos", (x, y)))
    win.add_controller(mc)
    st["sess"] = rd("CreateSession", None, "/org/gnome/Mutter/RemoteDesktop", "org.gnome.Mutter.RemoteDesktop", "(o)")[0]
    rd("Start")
    GLib.timeout_add(300, run_steps, steps())
    return False


def activated(*_):
    w = app.get_active_window()
    if w:
        w.set_default_size(1220, 820)
    GLib.timeout_add(200, wait_loaded)


GLib.timeout_add_seconds(120, lambda: (print("TIMEOUT"), app.quit()) and False)
app.connect("activate", activated)
app.run([])
sys.exit(1 if st["fail"] else 0)
