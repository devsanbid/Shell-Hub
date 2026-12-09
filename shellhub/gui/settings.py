"""shell-hub settings center. GTK 4 + libadwaita, with its own look.

One shell at a time: the sidebar's topics (Look & feel, Bar, ...) show the
options of the shell picked under "Customize" (the active one unless you
pick another), plus what every shell shares. Shells shows every desktop as a
card with a preview (hover for a big one); Extras adds things from other
shells (add-ons) and the services shell-hub fills in.

Rows edit data through the registry's adapters; a change is saved at once
(numbers after a short pause) and a toast says what happened. A rebind onto
a combo another bind of the same profile uses is only saved after "Set
anyway".
"""
from __future__ import annotations

import os
import re
import sys
import threading
from collections import OrderedDict
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from .. import global_layer, global_look, keyboard, niri, own_settings, paths, plugins, profile_binds, recipe as recipe_mod, registry, wallpaper  # noqa: E402
from ..adapters import global_settings  # noqa: E402
from ..registry import Feature  # noqa: E402

APP_ID = "dev.shellhub.Settings"

# Sidebar topics: registry section -> (label, icon, tint). Keybinds and the
# background services have pages of their own (Keybinds, Extras).
TOPICS = OrderedDict([
    ("Appearance", ("Look & feel", "applications-graphics-symbolic", "violet")),
    ("Bar", ("Bar & panels", "view-continuous-symbolic", "blue")),
    ("Workspaces", ("Workspaces", "view-grid-symbolic", "teal")),
    ("Windows & tiling", ("Windows", "view-dual-symbolic", "teal")),
    ("Wallpapers", ("Wallpaper", "preferences-desktop-wallpaper-symbolic", "green")),
    ("Notifications", ("Notifications", "preferences-system-notifications-symbolic", "amber")),
    ("Launcher", ("Launcher", "view-app-grid-symbolic", "blue")),
    ("Lock & idle", ("Lock & power", "system-lock-screen-symbolic", "pink")),
    ("Screenshots & OCR", ("Screenshots", "camera-photo-symbolic", "amber")),
    ("Clipboard", ("Clipboard", "edit-paste-symbolic", "green")),
    ("Media", ("Media & sound", "audio-volume-high-symbolic", "pink")),
    ("Monitors & input", ("Displays & input", "video-display-symbolic", "violet")),
    ("Other", ("More", "view-more-symbolic", "slate")),
])
PSEUDO = {"common": "All shells", "noctalia": "Noctalia", "shell-hub": "Shell Hub", "hyprland": "Hyprland",
          "global": "Global"}
GROUP_LABELS = {"Live in Hyprland": "Other keybinds"}

# The Niri page: its four switches (common/niri_options.lua features) …
NIRI_FEATURES = [
    ("workspaces", "Niri workspaces",
     "Each monitor gets its own workspaces, numbered from 1 on every monitor. Super+scroll moves "
     "up and down, Super+Shift+scroll sideways, Super+1..9 go to this monitor's rows, and empty "
     "workspaces close up."),
    ("overview", "Super+Tab overview",
     "Every workspace on every monitor, zoomed out, with live windows. Click one to go there, "
     "drag windows between them. Needs Niri workspaces."),
    ("columns", "Scrolling columns",
     "Windows sit side by side in columns you scroll through, like Niri, instead of the shell's "
     "own tiling. Super+Minus and Super+Equal resize a column, Super+Y steps through preset widths."),
    ("touches", "Small touches",
     "Super + left button drags a window and the wheel takes it along, Super+wheel never scrolls "
     "the window under the cursor, and an unplugged monitor's workspaces move over and come back."),
]


def niri_bind_card(f: Feature) -> str:
    """Which keybind card of the Niri page a Niri keybind goes on."""
    n = (f.locator or {}).get("niri") or {}
    a = n.get("action", "")
    if f.group != "workspaces":
        return {k: t for k, t, _s in NIRI_FEATURES}.get(f.group, f.group)
    if n.get("group") == "monitors":
        return "Monitors"
    if a in ("row_step", "workspace_row", "workspace_previous"):
        return "Workspaces up and down"
    if a == "col_step":
        return "Workspaces side by side"
    if a.startswith("move_window"):
        return "Moving windows"
    return "Niri workspaces"


# … and the cards of settings each one has: (top-level table, card title, feature)
NIRI_SECTIONS = [
    ("workspaces", "Workspaces", "workspaces"),
    ("bind_behavior", "Wheel and keys", "workspaces"),
    ("animation", "Workspace animation", "workspaces"),
    ("overview", "Overview", "overview"),
    ("scrolling", "Scrolling columns", "columns"),
    ("scroll_guard", "Wheel guard", "touches"),
]
ROWS_SHOWN = 6          # rows a card shows before "Show more"
SEARCH_MAX = 150

CSS = """
:root {
  --accent-bg-color: #7fc8ff;
  --accent-fg-color: #06121c;
  --accent-color: #8fd0ff;
  --window-bg-color: #0e1015;
  --window-fg-color: #e6e9ef;
  --view-bg-color: #0e1015;
  --view-fg-color: #e6e9ef;
  --headerbar-bg-color: transparent;
  --headerbar-shade-color: transparent;
  --popover-bg-color: #1b1f27;
  --popover-fg-color: #e6e9ef;
  --dialog-bg-color: #14171d;
  --dialog-fg-color: #e6e9ef;
  --card-bg-color: #161a21;
  --border-color: rgba(255,255,255,0.08);
}
@define-color accent_bg_color #7fc8ff;
@define-color accent_fg_color #06121c;
@define-color accent_color #8fd0ff;
@define-color window_bg_color #0e1015;
@define-color window_fg_color #e6e9ef;
@define-color view_bg_color #0e1015;
@define-color popover_bg_color #1b1f27;
@define-color dialog_bg_color #14171d;
window.sh { font-family: "Inter", "Adwaita Sans", sans-serif; font-size: 10.5pt; background: #0e1015; color: #e6e9ef; }
.sh-main { background: #0e1015; }
window.sh label, window.sh text { color: inherit; }
window.sh entry { color: #e6e9ef; border: none; box-shadow: none; outline-color: rgba(127,200,255,0.5); }
window.sh entry image { color: #8e97a9; }
window.sh windowcontrols button { color: #a3acbd; background: transparent; }
window.sh windowcontrols button:hover { background: rgba(255,255,255,0.08); }
dialog.sh-dialog { --dialog-bg-color: #14171d; --dialog-fg-color: #e6e9ef; --card-bg-color: #1b1f27; }
dialog.sh-dialog sheet { background-color: #14171d; color: #e6e9ef; border-radius: 18px;
  box-shadow: 0 0 0 1px rgba(255,255,255,0.07), 0 20px 60px rgba(0,0,0,0.55); }
dialog.sh-dialog .sh-shot { border-radius: 12px; }
window.sh .dim { color: #949db0; }
window.sh .faint { color: #687185; }

/* sidebar */
.sh-side { background: #12151b; border-right: 1px solid rgba(255,255,255,0.05); }
.sh-brand { padding: 20px 20px 12px 20px; }
.sh-logo { min-width: 28px; min-height: 28px; border-radius: 9px;
  background: linear-gradient(135deg, #7fc8ff 0%, #b89cff 100%); }
.sh-logo label { color: #06121c; font-weight: 800; font-size: 10pt; }
.sh-brand-name { font-weight: 800; font-size: 12.5pt; }
.sh-nav { background: transparent; }
.sh-nav > row { padding: 0; margin: 1px 12px; border-radius: 10px; background: transparent; }
.sh-nav > row:hover { background: rgba(255,255,255,0.04); }
.sh-nav > row:selected { background: rgba(127,200,255,0.12); }
.sh-nav > row:selected .sh-nav-text, .sh-nav > row:selected .sh-nav-icon { color: #8fd0ff; }
.sh-nav > row.sh-head, .sh-nav > row.sh-head:hover { background: transparent; }
.sh-nav-icon { color: #a3acbd; }
.sh-nav-text { font-weight: 500; }
.sh-head-label { font-size: 8pt; font-weight: 700; letter-spacing: 1px; color: #687185; }
.sh-count { font-size: 8.5pt; color: #687185; }
.sh-picker > button { border-radius: 10px; background: rgba(255,255,255,0.05); padding: 6px 10px; }
.sh-picker > button:hover { background: rgba(255,255,255,0.08); }
.sh-me { border-radius: 14px; background: rgba(255,255,255,0.035); padding: 10px; margin: 8px 12px 14px 12px; }
.sh-me:hover { background: rgba(255,255,255,0.06); }

/* top bar and pages */
.sh-top { padding: 14px 24px 2px 32px; }
.sh-search { border-radius: 999px; background: rgba(255,255,255,0.055); min-height: 36px; padding: 0 8px; }
.sh-page { padding: 10px 32px 48px 32px; }
.sh.narrow .sh-page { padding: 6px 14px 32px 14px; }
.sh.narrow .sh-top { padding: 10px 12px 2px 14px; }
.sh-h1 { font-family: "Inter Display", "Inter", sans-serif; font-size: 22pt; font-weight: 800; }
.sh-h2 { font-size: 13pt; font-weight: 700; }
.sh-h3 { font-size: 11pt; font-weight: 700; }
.sh-eyebrow { font-size: 8pt; font-weight: 800; letter-spacing: 1.2px; color: #8fd0ff; }
.sh-section { margin-top: 18px; }

/* cards and rows */
.sh-card { background: #161a21; border-radius: 16px; border: 1px solid rgba(255,255,255,0.06); }
.sh-card-head { padding: 14px 18px 4px 18px; }
.sh-row { padding: 10px 18px; min-height: 34px; }
/* a value the global layer replaces: the whole row in red */
.sh-row.sh-overridden { background: rgba(255,92,102,0.10); box-shadow: inset 3px 0 0 #ff5c66; }
.sh-row.sh-overridden .sh-row-title, .sh-row.sh-overridden .sh-row-sub { color: #ff8a91; }
.sh-over-note { font-size: 8.5pt; font-weight: 700; color: #ff5c66; }
.sh-row.click:hover { background: rgba(255,255,255,0.03); }
.sh-row-title { font-weight: 500; }
.sh-row-sub { font-size: 9pt; color: #8e97a9; }
.sh-sep { background: rgba(255,255,255,0.05); min-height: 1px; margin: 0 18px; }
button.sh-more { margin: 2px 8px 8px 8px; padding: 6px 10px; color: #8fd0ff; font-weight: 600;
  background: transparent; border-radius: 10px; }
button.sh-more:hover { background: rgba(127,200,255,0.08); }

button.sh-tile { background: #161a21; border-radius: 16px; border: 1px solid rgba(255,255,255,0.06);
  padding: 16px; transition: background 150ms, border-color 150ms; font-weight: normal; }
button.sh-tile:hover { background: #1b2029; border-color: rgba(127,200,255,0.28); }
button.sh-shell { background: #161a21; border-radius: 18px; border: 1px solid rgba(255,255,255,0.06);
  padding: 0; transition: background 150ms, border-color 150ms; font-weight: normal; }
button.sh-shell:hover { background: #1b2029; border-color: rgba(127,200,255,0.32); }
button.sh-shell.active { border-color: rgba(127,200,255,0.65); }
.sh-shot { border-radius: 12px; background: #0b0d11; }
.sh-shot.top { border-radius: 17px 17px 0 0; }
.sh-noshot { background: linear-gradient(135deg, #1d2633 0%, #241d33 100%); }
.sh-noshot label { font-size: 28pt; font-weight: 800; color: rgba(255,255,255,0.25); }
.sh-hero { padding: 18px; }

.sh-icon { border-radius: 11px; min-width: 40px; min-height: 40px; }
.sh-icon.small { border-radius: 9px; min-width: 32px; min-height: 32px; }
.tint-blue { background: rgba(127,200,255,0.14); color: #8fd0ff; }
.tint-violet { background: rgba(184,156,255,0.15); color: #c3adff; }
.tint-teal { background: rgba(94,234,212,0.13); color: #6ee7d5; }
.tint-green { background: rgba(134,239,172,0.13); color: #8ef0b0; }
.tint-amber { background: rgba(252,211,77,0.13); color: #fcd34d; }
.tint-pink { background: rgba(249,168,212,0.14); color: #f9a8d4; }
.tint-slate { background: rgba(148,163,184,0.14); color: #b4bfd0; }

button.sh-chip { border-radius: 999px; padding: 3px 14px; background: rgba(255,255,255,0.05);
  font-weight: 500; min-height: 24px; box-shadow: none; }
button.sh-chip:hover { background: rgba(255,255,255,0.09); }
button.sh-chip:checked { background: rgba(127,200,255,0.16); color: #8fd0ff; }
.sh-badge { border-radius: 999px; padding: 1px 9px; font-size: 8.5pt; font-weight: 600;
  background: rgba(255,255,255,0.07); color: #aab3c4; }
.sh-badge.accent { background: rgba(127,200,255,0.16); color: #8fd0ff; }
.sh-badge.green { background: rgba(134,239,172,0.14); color: #8ef0b0; }
.sh-badge.amber { background: rgba(252,211,77,0.14); color: #fcd34d; }
button.sh-btn { border-radius: 10px; padding: 7px 16px; font-weight: 600; background: rgba(255,255,255,0.07); }
button.sh-btn:hover { background: rgba(255,255,255,0.11); }
button.sh-btn.primary { background: #7fc8ff; color: #06121c; }
button.sh-btn.primary:hover { background: #a1d7ff; }
button.sh-btn.small { padding: 4px 12px; }
button.sh-btn.destructive { color: #ff9b9b; }
button.sh-btn.destructive:hover { background: rgba(255,110,110,0.16); }
button.sh-icon-btn { border-radius: 9px; padding: 4px; background: transparent; color: #a3acbd; min-width: 30px; min-height: 30px; }
button.sh-icon-btn:hover { background: rgba(255,255,255,0.07); }
.sh-banner { background: rgba(127,200,255,0.07); border: 1px solid rgba(127,200,255,0.18);
  border-radius: 14px; padding: 12px 16px; }
.sh-empty { padding: 60px 20px; }
.sh-log { font-family: "Adwaita Mono", monospace; font-size: 9pt; color: #aab3c4; background: transparent; }
.sh-switching { background: #1b2029; border-radius: 14px; border: 1px solid rgba(127,200,255,0.25);
  padding: 10px 16px; margin: 0 24px 18px 24px; }

window.sh entry, window.sh spinbutton { border-radius: 10px; background: rgba(255,255,255,0.055); min-height: 32px; }
window.sh dropdown > button { border-radius: 10px; background: rgba(255,255,255,0.055); }
window.sh switch { background: rgba(255,255,255,0.13); }
window.sh switch:checked { background: #7fc8ff; }
window.sh flowboxchild { padding: 0; background: transparent; }

.keycap { min-width: 16px; padding: 2px 8px; border-radius: 7px; background: rgba(255,255,255,0.07);
  border: 1px solid rgba(255,255,255,0.07); border-bottom: 2px solid rgba(0,0,0,0.35);
  font-weight: 600; font-size: 9pt; color: #d5dae4; }
.keycap.big { font-size: 13pt; padding: 6px 12px; }
.capture { padding: 18px; border-radius: 14px; background: rgba(255,255,255,0.04); }
.capture:focus-visible, .capture:focus { outline: 2px solid #7fc8ff; }
tooltip { background: #1b1f27; color: #e6e9ef; border-radius: 14px; border: 1px solid rgba(255,255,255,0.08); padding: 6px 10px; }
"""


# --- small helpers ------------------------------------------------------------

def label(text: str = "", *classes: str, xalign: float = 0, wrap: bool = False, lines: int = 0,
          ellipsize: bool = False, **kw) -> Gtk.Label:
    lab = Gtk.Label(label=text, xalign=xalign, **kw)
    if wrap:
        lab.set_wrap(True)
        lab.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if lines:
        lab.set_lines(lines)
        lab.set_ellipsize(Pango.EllipsizeMode.END)
    elif ellipsize:
        lab.set_ellipsize(Pango.EllipsizeMode.END)
    for c in classes:
        lab.add_css_class(c)
    return lab


def vbox(spacing=0, *classes, **kw) -> Gtk.Box:
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, **kw)
    for c in classes:
        b.add_css_class(c)
    return b


def hbox(spacing=0, *classes, **kw) -> Gtk.Box:
    b = Gtk.Box(spacing=spacing, **kw)
    for c in classes:
        b.add_css_class(c)
    return b


def button(text: str, *classes: str, cb=None, icon: str | None = None, **kw) -> Gtk.Button:
    if icon and text:
        b = Gtk.Button(**kw)
        box = hbox(6)
        box.append(Gtk.Image(icon_name=icon))
        box.append(Gtk.Label(label=text))
        b.set_child(box)
    elif icon:
        b = Gtk.Button(icon_name=icon, **kw)
    else:
        b = Gtk.Button(label=text, **kw)
    for c in classes:
        b.add_css_class(c)
    if cb:
        b.connect("clicked", lambda *_: cb())
    return b


def icon_tile(icon: str, tint: str, small: bool = False) -> Gtk.Widget:
    img = Gtk.Image(icon_name=icon, pixel_size=16 if small else 18)
    frame = Gtk.CenterBox(halign=Gtk.Align.START, valign=Gtk.Align.CENTER)
    frame.set_center_widget(img)
    frame.set_hexpand(False)
    frame.add_css_class("sh-icon")
    frame.add_css_class(f"tint-{tint}")
    if small:
        frame.add_css_class("small")
    return frame


def badge(text: str, tone: str = "") -> Gtk.Label:
    lab = label(text, "sh-badge", valign=Gtk.Align.CENTER)
    if tone:
        lab.add_css_class(tone)
    return lab


def clear(box: Gtk.Box) -> None:
    child = box.get_first_child()
    while child:
        nxt = child.get_next_sibling()
        box.remove(child)
        child = nxt


KEY_NAMES = {
    "grave": "`", "comma": ",", "period": ".", "minus": "-", "equal": "=", "slash": "/",
    "backslash": "\\", "semicolon": ";", "apostrophe": "'", "bracketleft": "[", "bracketright": "]",
    "return": "Enter", "escape": "Esc", "space": "Space", "tab": "Tab", "print": "Print",
    "page_up": "Page Up", "page_down": "Page Down", "prior": "Page Up", "next": "Page Down",
    "xf86audioraisevolume": "Volume up", "xf86audiolowervolume": "Volume down",
    "xf86audiomute": "Mute", "xf86audiomicmute": "Mic mute", "xf86audioplay": "Play",
    "xf86audiopause": "Pause", "xf86audionext": "Next", "xf86audioprev": "Previous",
    "xf86audiostop": "Stop", "xf86monbrightnessup": "Brightness up",
    "xf86monbrightnessdown": "Brightness down", "xf86calculator": "Calculator",
}


def key_name(part: str) -> str:
    """A key as people say it: "Page Down" for Page_Down, "Down" for down."""
    low = part.lower()
    if low in KEY_NAMES:
        return KEY_NAMES[low]
    if len(part) > 1 and part.islower():
        return part.replace("_", " ").capitalize()
    return part.replace("_", " ")


def keycaps(value, big=False) -> Gtk.Box:
    box = Gtk.Box(spacing=4, valign=Gtk.Align.CENTER)
    text = registry.keybind_label(value)
    if text == "off":
        box.append(badge("Off"))
        return box
    for part in (text.split("+") if text else ["—"]):
        lab = Gtk.Label(label=key_name(part) if part else "+")
        lab.add_css_class("keycap")
        if big:
            lab.add_css_class("big")
        box.append(lab)
    return box


def parse_color(s: str) -> Gdk.RGBA | None:
    s = (s or "").strip()
    c = Gdk.RGBA()
    if s.startswith("rgba(") and "," not in s:   # Hyprland: rgba(rrggbbaa)
        hx = s[5:-1]
        return c if c.parse("#" + hx) else None
    if s.startswith("rgb(") and "," not in s:
        return c if c.parse("#" + s[4:-1]) else None
    if s.startswith("0x") and len(s) == 10:      # 0xAARRGGBB
        return c if c.parse("#" + s[4:] + s[2:4]) else None
    return c if c.parse(s) else None


def format_color(c: Gdk.RGBA, like: str) -> str:
    r, g, b, a = (round(x * 255) for x in (c.red, c.green, c.blue, c.alpha))
    like = (like or "").strip()
    if like.startswith("rgba(") and "," not in like:
        return f"rgba({r:02x}{g:02x}{b:02x}{a:02x})"
    if like.startswith("rgb(") and "," not in like:
        return f"rgb({r:02x}{g:02x}{b:02x})"
    if like.startswith("0x"):
        return f"0x{a:02x}{r:02x}{g:02x}{b:02x}"
    if like.startswith("rgb"):
        return f"rgba({r}, {g}, {b}, {c.alpha:.2f})"
    if len(like) == 9:
        return f"#{r:02x}{g:02x}{b:02x}{a:02x}"
    return f"#{r:02x}{g:02x}{b:02x}"


def repo_title(rid: str, recipes: dict) -> str:
    if rid in PSEUDO:
        return PSEUDO[rid]
    r = recipes.get(rid)
    return r.name if r else rid


def shell_name(r) -> str:
    """Display name: the recipe's name without the "(yours)"-style note."""
    n = r.name if r else ""
    return n.replace(" (yours)", "")


def toolkit_tag(r) -> str:
    t = f"{r.data.get('toolkit', '')} {r.id}".lower()
    for key, tag in (("noctalia", "Noctalia"), ("fabric", "Fabric"), ("ags", "AGS"), ("astal", "AGS"),
                     ("quickshell", "Quickshell"), ("waybar", "Waybar"), ("iced", "Native"),
                     ("rust", "Native")):
        if key in t:
            return tag
    return "Other"


def follow_daemons() -> dict | None:
    """Start or stop the fallback daemons for the active profile after a
    toggle, and record which ones shell-hub runs now (state.json
    "fallbacks"), as `shell-hub daemons` does: the next switch stops only the
    fallbacks recorded there, so one started here and not recorded would keep
    running next to a shell's own daemon, and one stopped here but still
    recorded would have its program killed even when a profile runs it."""
    from .. import switch as sw
    st = sw.read_state()
    rid = st.get("active")
    if not rid:
        return None
    started = sw.ensure_daemons(recipe_mod.load(rid))
    now = sw.read_state()
    if now.get("active") == rid:            # not switched meanwhile
        sw.write_state({**now, "fallbacks": started})
    return started


def same_number(a, b, digits: int) -> bool:
    """A spin button's value and the stored one, equal at the precision the
    row shows. GTK re-reads a spin button's text when it loses focus; a value
    with more decimals than shown then comes back rounded, and that must not
    count as an edit (it would write the rounded value into the file)."""
    try:
        return abs(float(a) - float(b)) < 0.5 * 10 ** -max(0, int(digits or 0)) + 1e-12
    except (TypeError, ValueError):
        return False


# --- previews -----------------------------------------------------------------

def preview_path(rid: str) -> Path | None:
    for ext in ("jpg", "png"):
        p = paths.ROOT / "previews" / f"{rid}.{ext}"
        if p.is_file():
            return p
    return None


_TEXTURES: dict = {}


def preview_texture(rid: str, width: int, height: int) -> Gdk.Texture | None:
    """The shell's preview cropped and scaled to exactly width x height
    (cached). A Gtk.Picture asks for its picture's own size, so the texture
    is made the size it is shown at; a full-size picture per card would also
    hold ~130 MB of textures for the gallery."""
    p = preview_path(rid)
    if not p:
        return None
    key = (str(p), p.stat().st_mtime, width, height)
    if key not in _TEXTURES:
        try:
            src = GdkPixbuf.Pixbuf.new_from_file(str(p))
            sw_, sh_ = src.get_width(), src.get_height()
            scale = max(width / sw_, height / sh_)
            sw2, sh2 = max(width, round(sw_ * scale)), max(height, round(sh_ * scale))
            scaled = src.scale_simple(sw2, sh2, GdkPixbuf.InterpType.BILINEAR)
            x, y = (sw2 - width) // 2, (sh2 - height) // 2
            cropped = scaled.new_subpixbuf(x, y, width, height)
            _TEXTURES[key] = Gdk.Texture.new_for_pixbuf(cropped.copy())
        except GLib.Error:
            _TEXTURES[key] = None
    return _TEXTURES[key]


def shot(rid: str, name: str, width: int, height: int, top_only: bool = False) -> Gtk.Widget:
    """A rounded preview picture of the shell, or a placeholder with its
    initial when there is none yet."""
    frame = Gtk.Box(width_request=width, height_request=height, halign=Gtk.Align.START,
                    valign=Gtk.Align.START, hexpand=False, vexpand=False)
    frame.add_css_class("sh-shot")
    if top_only:
        frame.add_css_class("top")
    frame.set_overflow(Gtk.Overflow.HIDDEN)
    tex = preview_texture(rid, width, height)
    if tex:
        frame.append(Gtk.Picture(paintable=tex, content_fit=Gtk.ContentFit.FILL, can_shrink=False))
    else:
        frame.add_css_class("sh-noshot")
        frame.append(label((name or "?")[:1].upper(), hexpand=True, xalign=0.5))
    return frame


def shot_fill(rid: str, name: str, height: int, top_only: bool = False) -> Gtk.Widget:
    """A preview as wide as its parent and `height` tall (cropped to fit)."""
    frame = Gtk.Box(height_request=height, hexpand=True)
    frame.add_css_class("sh-shot")
    if top_only:
        frame.add_css_class("top")
    frame.set_overflow(Gtk.Overflow.HIDDEN)
    tex = preview_texture(rid, 640, 360)
    if tex:
        frame.append(Gtk.Picture(paintable=tex, content_fit=Gtk.ContentFit.COVER, can_shrink=True,
                                 hexpand=True, vexpand=True))
    else:
        frame.add_css_class("sh-noshot")
        frame.append(label((name or "?")[:1].upper(), hexpand=True, xalign=0.5))
    return frame


def fill_grid(grid: Gtk.Grid, widgets: list, cols: int) -> None:
    """Put `widgets` into `grid`, `cols` per row (again, after a filter)."""
    child = grid.get_first_child()
    while child:
        nxt = child.get_next_sibling()
        grid.remove(child)
        child = nxt
    for i, w in enumerate(widgets):
        grid.attach(w, i % cols, i // cols, 1, 1)


def hover_preview(widget: Gtk.Widget, rid: str, name: str, caption: str = "") -> None:
    """A big preview of the shell in the widget's tooltip."""
    if not preview_path(rid):
        if caption:
            widget.set_tooltip_text(caption)
        return
    widget.set_has_tooltip(True)
    cache = {}

    def query(_w, _x, _y, _kb, tooltip):
        if "w" not in cache:
            box = vbox(8)
            box.append(shot(rid, name, 640, 360))
            if caption:
                box.append(label(caption, "dim", wrap=True, max_width_chars=70))
            cache["w"] = box
        tooltip.set_custom(cache["w"])
        return True
    widget.connect("query-tooltip", query)


# --- dialogs: mouse ---------------------------------------------------------------

def dialog_mouse(dialog: Adw.Dialog, body: Gtk.Widget, outside: bool = False) -> None:
    """The mouse's back button (8) closes the dialog; with outside=True a
    click on the dimmed area around its panel does too, like Esc. While a
    dialog is open the window's own controllers get no clicks, so these sit
    on the dialog, which covers that dimmed area as well."""
    def panel() -> Gtk.Widget:
        w = body
        while w is not None and w is not dialog:
            if w.get_css_name() == "sheet":     # the visible panel
                return w
            w = w.get_parent()
        return body

    def back(g, *_):
        g.set_state(Gtk.EventSequenceState.CLAIMED)
        dialog.close()

    def clicked(g, _n, x, y):
        ok, r = panel().compute_bounds(dialog)
        if ok and not (r.origin.x <= x <= r.origin.x + r.size.width
                       and r.origin.y <= y <= r.origin.y + r.size.height):
            g.set_state(Gtk.EventSequenceState.CLAIMED)
            dialog.close()

    for btn, cb in [(8, back)] + ([(Gdk.BUTTON_PRIMARY, clicked)] if outside else []):
        g = Gtk.GestureClick(button=btn)
        g.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        g.connect("pressed", cb)
        dialog.add_controller(g)


# --- keybind dialog -------------------------------------------------------------

class KeybindDialog(Adw.Dialog):
    MODS = ("SUPER", "CTRL", "ALT", "SHIFT")
    EYEBROW = "CHANGE KEYBIND"

    def __init__(self, win: "SettingsWindow", feature: Feature, on_done):
        super().__init__(title="Change keybind", content_width=480)
        self.add_css_class("sh-dialog")
        self.win, self.feature, self.on_done = win, feature, on_done
        cur = feature.value if isinstance(feature.value, dict) else {}
        self.value = {"mods": registry.norm_mods(cur.get("mods", "")), "key": cur.get("key", "")}

        body = vbox(14, margin_top=22, margin_bottom=20, margin_start=22, margin_end=22)
        body.append(label(self.EYEBROW, "sh-eyebrow"))
        body.append(label(feature.title, "sh-h2", wrap=True))

        # the capture area: focus it and press the combo
        self.capture = Gtk.Button()
        self.capture.add_css_class("capture")
        self.capture.set_focus_on_click(True)
        self.cap_box = vbox(8, halign=Gtk.Align.CENTER)
        self.capture.set_child(self.cap_box)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.capture.add_controller(keys)
        body.append(self.capture)

        mods = hbox(6, halign=Gtk.Align.CENTER)
        self.mod_btns = {}
        for m in self.MODS:
            b = Gtk.ToggleButton(label=m.title() if m != "CTRL" else "Ctrl")
            b.add_css_class("sh-chip")
            b.set_active(m in self.value["mods"].split())
            b.connect("toggled", self._mods_toggled)
            self.mod_btns[m] = b
            mods.append(b)
        body.append(mods)

        self.key_entry = Gtk.Entry(placeholder_text="Key name, e.g. K, Tab, mouse_down, code:10")
        self.key_entry.set_text(self.value["key"])
        self.key_entry.connect("changed", self._key_typed)
        body.append(self.key_entry)

        self.warn = label("", wrap=True)
        self.warn.add_css_class("warning")
        body.append(self.warn)

        body.append(label("Click the box and press the new combination. Hyprland keeps combos it "
                          "already uses, so those may not reach this window: pick the modifiers "
                          "with the buttons and press only the key, or type its name.",
                          "dim", "caption", wrap=True))

        self._clash = []
        self._confirm_on = False
        self._extra(body)
        foot = hbox(8, margin_top=6)
        self._foot_start(foot)
        if feature.can_disable:
            self.off_btn = button("Turn off" if not cur.get("disabled") else "Turn back on", "sh-btn")
            self.off_btn.connect("clicked", self._toggle_off, not cur.get("disabled"))
            foot.append(self.off_btn)
        foot.append(Gtk.Box(hexpand=True))
        foot.append(button("Cancel", "sh-btn", cb=self.close))
        self.set_btn = button("Set", "sh-btn", "primary")
        self.set_btn.connect("clicked", self._apply)
        foot.append(self.set_btn)
        body.append(foot)

        self.set_child(body)
        dialog_mouse(self, body)
        self._refresh()
        GLib.idle_add(lambda: self.capture.grab_focus() and False)

    def _extra(self, body):
        """More fields above the buttons (GlobalBindDialog)."""

    def _foot_start(self, foot):
        """Buttons at the start of the footer (GlobalBindDialog's Remove)."""

    def _global_note(self) -> str:
        """A shell's bind on a global bind's keys is replaced in every shell."""
        if self.feature.repo == "global" or not self.value.get("key"):
            return ""
        c = registry.combo(self.value.get("mods", ""), self.value["key"])
        for f in self.win.feats:
            if f.repo == "global" and f.kind == "keybind" and isinstance(f.value, dict) \
                    and not f.value.get("disabled") \
                    and registry.combo(f.value.get("mods", ""), f.value.get("key", "")) == c:
                return (f"The global keybind “{f.title}” uses these keys, so it replaces this one "
                        f"in every shell (Global page).")
        return ""

    def _refresh(self):
        clear(self.cap_box)
        self.cap_box.append(keycaps(self.value, big=True))
        self.cap_box.append(label("Press keys here", "dim", "caption", xalign=0.5))
        clash = self._clash = registry.conflicts(self.feature, self.value, self.win.feats)
        if not self.value["key"]:
            self.warn.set_visible(False)
            self.set_btn.set_sensitive(False)
            return
        self.set_btn.set_sensitive(True)
        self._show_clash(clash)
        note = self._global_note()
        if note:
            self.warn.set_label((self.warn.get_label() + "\n" if clash else "⚠ ") + note)
            self.warn.set_visible(True)
        # a collision is never saved by accident: the button says so
        self.set_btn.set_label("Set anyway" if clash else "Set")

    def _show_clash(self, clash):
        self.warn.set_visible(bool(clash))
        if clash:
            names = "; ".join(f"“{c.title}” ({repo_title(c.repo, self.win.recipes)})" for c in clash[:3])
            more = f" and {len(clash) - 3} more" if len(clash) > 3 else ""
            self.warn.set_label(f"⚠ Already used by {names}{more}. Both would fire, or one "
                                f"would replace the other.")
        else:
            self.warn.set_label("")

    def _mods_toggled(self, *_):
        self.value["mods"] = " ".join(m for m in self.MODS if self.mod_btns[m].get_active())
        self._refresh()

    def _key_typed(self, entry):
        self.value["key"] = entry.get_text().strip()
        self._refresh()

    def _key(self, ctrl, keyval, keycode, state):
        name = Gdk.keyval_name(keyval) or ""
        if name == "Escape" and not (state & Gdk.ModifierType.MODIFIER_MASK):
            self.close()
            return True
        mods = []
        if state & Gdk.ModifierType.SUPER_MASK or name.startswith("Super"):
            mods.append("SUPER")
        if state & Gdk.ModifierType.CONTROL_MASK or name.startswith("Control"):
            mods.append("CTRL")
        if state & Gdk.ModifierType.ALT_MASK or name.startswith("Alt"):
            mods.append("ALT")
        if state & Gdk.ModifierType.SHIFT_MASK or name.startswith("Shift"):
            mods.append("SHIFT")
        for m, b in self.mod_btns.items():
            b.handler_block_by_func(self._mods_toggled)
            b.set_active(m in mods)
            b.handler_unblock_by_func(self._mods_toggled)
        self.value["mods"] = " ".join(mods)
        if name.split("_")[0] in ("Super", "Control", "Alt", "Shift", "Meta", "ISO", "Hyper"):
            self._refresh()
            return True
        # the key without Shift's effect: "slash", not "question"
        ok, base, *_ = self.get_display().translate_key(keycode, 0, 0)
        base_name = Gdk.keyval_name(Gdk.keyval_to_upper(base) if ok else keyval) or name
        if ok and len(Gdk.keyval_name(base) or "") == 1 and (Gdk.keyval_name(base) or "").isdigit():
            base_name = f"code:{keycode}"   # digits by keycode, like KoolDots
        self.value["key"] = base_name
        self.key_entry.handler_block_by_func(self._key_typed)
        self.key_entry.set_text(base_name)
        self.key_entry.handler_unblock_by_func(self._key_typed)
        self._refresh()
        return True

    def _toggle_off(self, _btn, off: bool):
        v = dict(self.feature.value)
        v["disabled"] = off
        clash = [] if off else registry.conflicts(self.feature, v, self.win.feats)
        if clash and not self._confirm_on:
            # turning it back on would collide: say so and ask for a second click
            self._confirm_on = True
            self._show_clash(clash)
            self.off_btn.set_label("Turn on anyway")
            return
        if self.on_done(v, bool(clash)):
            self.close()

    def _apply(self, *_):
        v = dict(self.value)
        if self.on_done(v, bool(self._clash)):
            self.close()


class GlobalBindDialog(KeybindDialog):
    """Add or change a global keybind: its keys and what it does."""
    EYEBROW = "GLOBAL KEYBIND"

    def __init__(self, win: "SettingsWindow", index: int | None = None):
        self.index = index
        g = global_layer.load()
        self.bind = dict(g["binds"][index]) if index is not None and index < len(g["binds"]) else {}
        feat = next((f for f in win.feats if f.repo == "global" and f.kind == "keybind"
                     and (f.locator or {}).get("index") == index), None) if index is not None else None
        if feat is None:
            feat = Feature(id="global/new", title="A keybind for every shell", section="Keybinds",
                           repo="global", kind="keybind",
                           value={"mods": self.bind.get("mods", "SUPER"), "key": self.bind.get("key", "")})
        super().__init__(win, feat, self._save)
        self.set_title("Global keybind")

    def _extra(self, body):
        body.append(label("WHAT IT DOES", "sh-head-label", margin_top=4))
        names = ["Run a command"] + [a[0] for a in global_layer.ACTIONS] + ["Hyprland action in Lua"]
        self.what = Gtk.DropDown.new_from_strings(names)
        self.cmd = Gtk.Entry(placeholder_text="Command, e.g. kitty or firefox")
        self.lua = Gtk.Entry(placeholder_text="Lua, e.g. hl.dsp.window.close()")
        self.desc = Gtk.Entry(placeholder_text="Name in keybind lists (optional)")
        b = self.bind
        sel = 0
        if b.get("action") == "dispatch":
            exprs = [a[1] for a in global_layer.ACTIONS]
            sel = exprs.index(b.get("arg")) + 1 if b.get("arg") in exprs else len(names) - 1
            if sel == len(names) - 1:
                self.lua.set_text(b.get("arg", ""))
        elif b.get("action") == "exec":
            self.cmd.set_text(b.get("arg", ""))
        self.desc.set_text(b.get("desc", ""))
        self.what.set_selected(sel)
        self.what.connect("notify::selected", lambda *_: self._what_changed())
        for w in (self.what, self.cmd, self.lua, self.desc):
            body.append(w)
        self.users = label("", "dim", "caption", wrap=True)
        body.append(self.users)
        self._what_changed()

    def _foot_start(self, foot):
        if self.index is None:
            return
        rm = button("Remove", "sh-btn", "destructive", icon="user-trash-symbolic",
                    tooltip_text="Each shell uses its own keys again")
        name = self.bind.get("desc") or global_layer.bind_summary(self.bind)

        def remove(*_):
            if self.win._global_do(lambda: global_layer.remove_bind(self.index),
                                   f"{name}: removed from every shell"):
                self.close()
        rm.connect("clicked", remove)
        foot.append(rm)

    def _what_changed(self):
        sel = self.what.get_selected()
        self.cmd.set_visible(sel == 0)
        self.lua.set_visible(sel == len(global_layer.ACTIONS) + 1)

    def _refresh(self):
        super()._refresh()
        if hasattr(self, "users"):
            users = self.win.key_users(self.value.get("mods", ""), self.value.get("key", ""))
            self.users.set_label(self.win.users_text(users) + "." if self.value.get("key") else "")
            self.users.set_tooltip_text("\n".join(f"{repo_title(r, self.win.recipes)}: {t}" for r, t in users))

    def _save(self, v, force=False) -> bool:
        sel = self.what.get_selected()
        if sel == 0:
            action, arg = "exec", self.cmd.get_text().strip()
        elif sel <= len(global_layer.ACTIONS):
            action, arg = "dispatch", global_layer.ACTIONS[sel - 1][1]
        else:
            action, arg = "dispatch", self.lua.get_text().strip()
            err = lua_expr_error(arg) if arg else ""
            if err:
                self.warn.set_label(f"⚠ That Lua doesn't read: {err}")
                self.warn.set_visible(True)
                return False
        if not arg:
            self.warn.set_label("⚠ Say what the keybind does first.")
            self.warn.set_visible(True)
            return False
        b = {"mods": v.get("mods", ""), "key": v.get("key", ""), "action": action, "arg": arg,
             "desc": self.desc.get_text().strip()}
        name = b["desc"] or global_layer.bind_summary(b)
        if self.index is None:
            return self.win._global_do(lambda: global_layer.add_bind(b), f"{name}: set in every shell")
        return self.win._global_do(lambda: global_layer.set_bind(self.index, b), f"{name}: saved for every shell")


class ShellBindsDialog(Adw.Dialog):
    """A shell's own keybinds, to tick and add to the global layer as they are."""

    def __init__(self, win: "SettingsWindow"):
        super().__init__(title="Shell keybinds", content_width=760, content_height=720)
        self.add_css_class("sh-dialog")
        self.win = win
        self.picked: dict[int, dict] = {}
        body = vbox(12, margin_top=22, margin_bottom=20, margin_start=22, margin_end=22)
        body.append(label("ADD FROM A SHELL", "sh-eyebrow"))
        body.append(label("Tick keybinds to give every shell", "sh-h2", wrap=True))
        top = hbox(8)
        self.shells = [r for r in win.shells() if win.shell_binds.get(r.id)]
        names = [shell_name(r) + (" (active)" if r.id == win.active else "") for r in self.shells]
        self.which = Gtk.DropDown.new_from_strings(names or ["No shell keybinds found"])
        ids = [r.id for r in self.shells]
        start = win.viewing if win.viewing in ids else win.active
        if start in ids:
            self.which.set_selected(ids.index(start))
        self.which.connect("notify::selected", lambda *_: self._fill())
        top.append(self.which)
        self.search = Gtk.SearchEntry(placeholder_text="Find: volume, screenshot, terminal, workspace…",
                                      hexpand=True)
        self.search.connect("search-changed", lambda *_: self.lb.invalidate_filter())
        top.append(self.search)
        body.append(top)
        self.lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.lb.add_css_class("sh-card")
        self.lb.set_filter_func(self._keep)
        body.append(Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.lb))
        body.append(label("Each one keeps the shell's keys and does the same thing in every shell. A "
                          "command that talks to this shell's own programs only works while that shell "
                          "runs. Change or remove one later by clicking it on the Global page.",
                          "dim", "caption", wrap=True))
        foot = hbox(8, margin_top=4)
        self.count = label("", "dim", valign=Gtk.Align.CENTER)
        foot.append(self.count)
        foot.append(Gtk.Box(hexpand=True))
        self.all_btn = button("Tick all shown", "sh-btn", cb=self._tick_shown)
        foot.append(self.all_btn)
        foot.append(button("Cancel", "sh-btn", cb=self.close))
        self.add_btn = button("Add", "sh-btn", "primary", cb=self._add)
        foot.append(self.add_btn)
        body.append(foot)
        self.set_child(body)
        dialog_mouse(self, body, outside=True)
        self._fill()
        GLib.idle_add(lambda: self.search.grab_focus() and False)

    def _rid(self) -> str | None:
        i = self.which.get_selected()
        return self.shells[i].id if 0 <= i < len(self.shells) else None

    def _fill(self):
        clear(self.lb)
        self.picked.clear()
        rid = self._rid()
        g = global_layer.load()
        have = {(registry.combo(b.get("mods", ""), b.get("key", "")), b.get("action"), b.get("arg"))
                for b in g["binds"] if isinstance(b, dict)}
        used = {}
        for b in g["binds"]:
            if isinstance(b, dict) and b.get("key") and not b.get("disabled"):
                used.setdefault(registry.combo(b.get("mods", ""), b["key"]),
                                b.get("desc") or global_layer.bind_summary(b))
        seen = set()
        for i, b in enumerate(self.win.shell_binds.get(rid) or []):
            if b.get("submap"):
                continue
            gb = global_layer.from_shell_bind(b)
            c = registry.combo(b.get("mods", ""), b.get("key", ""))
            ident = (c, gb["action"], gb["arg"]) if gb else (c, "lua", i)
            if ident in seen:
                continue                    # the same bind made twice (a config loaded twice)
            seen.add(ident)
            title = b.get("desc") or (global_layer.bind_text(gb) if gb else profile_binds.title(b))
            row = Gtk.ListBoxRow(activatable=False)
            row.hay = f"{title} {b.get('mods', '')} {b.get('key', '')} {gb.get('arg', '') if gb else ''}" \
                .lower().replace("_", " ")
            box = hbox(12, margin_top=8, margin_bottom=8, margin_start=12, margin_end=14)
            check = Gtk.CheckButton(valign=Gtk.Align.CENTER)
            box.append(check)
            text = vbox(2, hexpand=True, valign=Gtk.Align.CENTER)
            text.append(label(title, "sh-row-title", wrap=True, lines=2))
            if gb is None:
                sub = "Runs the shell's own Lua code, so it can't be copied"
            elif (c, gb["action"], gb["arg"]) in have:
                sub = "Already a global keybind"
            else:
                sub = global_layer.bind_text(gb) if b.get("desc") else ""
                if c in used:
                    sub = (sub + " · " if sub else "") + f"these keys also run the global “{used[c]}”"
            if sub:
                text.append(label(sub, "sh-row-sub", wrap=True, lines=2))
            box.append(text)
            box.append(keycaps(b))
            row.set_child(box)
            if gb is None or (c, gb["action"], gb["arg"]) in have:
                check.set_sensitive(False)
                row.add_css_class("dim")
            else:
                check.connect("toggled", self._toggled, i, gb)
                row.check = check
                click = Gtk.GestureClick()
                click.connect("released", lambda *_a, ch=check: ch.set_active(not ch.get_active()))
                text.add_controller(click)
            self.lb.append(row)
        self._count()

    def _keep(self, row) -> bool:
        words = self.search.get_text().lower().replace("_", " ").split()
        return all(w in row.hay for w in words)

    def _toggled(self, check, i, gb):
        if check.get_active():
            self.picked[i] = gb
        else:
            self.picked.pop(i, None)
        self._count()

    def _tick_shown(self):
        row = self.lb.get_first_child()
        while row is not None:
            ch = getattr(row, "check", None)
            if ch is not None and row.get_child_visible() and self._keep(row):
                ch.set_active(True)
            row = row.get_next_sibling()

    def _count(self):
        n = len(self.picked)
        self.count.set_label(f"{n} ticked" if n else "Tick the ones you want")
        self.add_btn.set_label(f"Add {n} keybind{'s' if n != 1 else ''}" if n else "Add")
        self.add_btn.set_sensitive(bool(n))

    def _add(self):
        rid = self._rid()
        binds = [dict(b, group="global") for _i, b in sorted(self.picked.items())]
        n = len(binds)
        r = self.win.recipes.get(rid)
        if self.win._global_do(lambda: global_layer.add_binds(binds),
                               f"{n} keybind{'s' if n != 1 else ''} from {shell_name(r) if r else rid} "
                               f"added for every shell"):
            self.close()


def lua_expr_error(expr: str) -> str:
    """"" when `expr` compiles as a Lua expression, else Lua's message."""
    import subprocess
    try:
        res = subprocess.run(["lua", "-E", "-e", "local f, e = load('return ' .. os.getenv('SH_EXPR'))"
                              " if not f then io.stderr:write(e) os.exit(1) end"],
                             capture_output=True, text=True, timeout=5,
                             env={"SH_EXPR": expr, "PATH": "/usr/bin:/bin"})
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return "" if res.returncode == 0 else res.stderr.strip().replace('[string "return ', "[").strip()


class HyprOptionDialog(Adw.Dialog):
    """Pick a Hyprland setting to set for every shell (starts at its value now):
    groups on the left (All first), the group's settings A to Z on the right."""
    ALL = "All settings"

    def __init__(self, win: "SettingsWindow"):
        super().__init__(title="Add a Hyprland setting", content_width=900, content_height=700)
        self.add_css_class("sh-dialog")
        self.win = win
        body = vbox(12, margin_top=22, margin_bottom=20, margin_start=22, margin_end=22)
        body.append(label("ADD A GLOBAL SETTING", "sh-eyebrow"))
        body.append(label("Every shell will use it", "sh-h2", wrap=True))
        self.search = Gtk.SearchEntry(placeholder_text="Find a setting: gaps, border, rounding, blur, layout…")
        body.append(self.search)
        desc = global_settings.descriptions()
        have = set(global_layer.hypr_options()) | global_look.options() | keyboard.options()  # cards have these
        opts = [(n, d) for n, d in desc.items() if n not in have and not isinstance(d.get("default"), list)]
        opts.sort(key=lambda nd: global_settings.humanize(nd[0]).lower())
        counts: dict[str, int] = {}
        for n, _d in opts:
            g = global_settings.option_group(n)
            counts[g] = counts.get(g, 0) + 1
        self.group = self.ALL

        # the groups
        nav = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        nav.add_css_class("navigation-sidebar")
        rows = [(self.ALL, len(opts))] + sorted(((g, c) for g, c in counts.items()),
                                                 key=lambda gc: global_settings.group_order(gc[0]))
        for g, c in rows:
            row = Gtk.ListBoxRow()
            row.group = g
            box = hbox(8, margin_top=6, margin_bottom=6, margin_start=8, margin_end=8)
            box.append(label(g, "sh-nav-text", hexpand=True, ellipsize=True))
            box.append(label(str(c), "dim", "caption"))
            row.set_child(box)
            nav.append(row)
        nav.select_row(nav.get_row_at_index(0))
        nav.connect("row-activated", self._group_picked)      # clicks only, like the main sidebar
        self.nav = nav

        # the settings
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("sh-card")
        for name, d in opts:
            row = Gtk.ListBoxRow()
            row.opt = name
            row.group = global_settings.option_group(name)
            row.hay = f"{name} {global_settings.humanize(name)} {d.get('description', '')}".lower().replace("_", " ")
            box = vbox(2, margin_top=8, margin_bottom=8, margin_start=14, margin_end=14)
            top = hbox(10)
            top.append(label(global_settings.humanize(name), "sh-row-title", hexpand=True, ellipsize=True))
            top.append(label(global_settings.shown(global_settings.value_from_current(d)), "dim", ellipsize=True,
                             max_width_chars=24))
            box.append(top)
            box.append(label(f"{global_settings.where(name)} · {d.get('description', '')}".strip(" ·"),
                             "sh-row-sub", wrap=True, lines=2))
            row.set_child(box)
            row.set_tooltip_text(name)
            lb.append(row)
        lb.set_filter_func(self._keep)
        lb.connect("row-activated", self._picked)
        self.lb = lb
        self.search.connect("search-changed", self._searched)
        if opts:
            panes = hbox(12, vexpand=True)
            side = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=nav)
            side.set_size_request(220, -1)
            panes.append(side)
            panes.append(Gtk.ScrolledWindow(hexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=lb))
            body.append(panes)
        else:
            body.append(label("Hyprland isn't answering, so its settings can't be listed. Add them "
                              "to ~/.config/shell-hub/common/global.lua by hand.", "dim", wrap=True))
        body.append(label("Click one to add it. It starts at the value Hyprland has now; change it on "
                          "the Global page.", "dim", "caption", wrap=True))
        self.set_child(body)
        dialog_mouse(self, body, outside=True)
        GLib.idle_add(lambda: self.search.grab_focus() and False)

    def _keep(self, row) -> bool:
        if self.group != self.ALL and row.group != self.group:
            return False
        words = self.search.get_text().lower().replace("_", " ").split()
        return all(w in row.hay for w in words)

    def _group_picked(self, _nav, row):
        if row is not None:
            self.group = row.group
            self.lb.invalidate_filter()

    def _searched(self, *_):
        # typing looks through every setting; a group can narrow it again
        if self.search.get_text() and self.group != self.ALL:
            self.group = self.ALL
            self.nav.select_row(self.nav.get_row_at_index(0))
        self.lb.invalidate_filter()

    def _picked(self, _lb, row):
        d = global_settings.descriptions().get(row.opt, {})
        name = row.opt
        if self.win._global_do(lambda: global_layer.set_hypr(name, global_settings.value_from_current(d)),
                               f"{global_settings.humanize(name)}: every shell uses it now"):
            self.close()


# --- list dialog -----------------------------------------------------------------

class ListDialog(Adw.Dialog):
    """Edit a list of plain values: change, remove or add items."""

    def __init__(self, win: "SettingsWindow", f: Feature, on_saved):
        super().__init__(title=f.title, content_width=520, content_height=520)
        self.add_css_class("sh-dialog")
        self.win, self.f, self.on_saved = win, f, on_saved
        outer = vbox(12, margin_top=22, margin_bottom=20, margin_start=22, margin_end=22)
        outer.append(label("LIST", "sh-eyebrow"))
        outer.append(label(f.title, "sh-h2", wrap=True))
        if f.subtitle:
            outer.append(label(f.subtitle, "dim", wrap=True))
        sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.rows = vbox(6)
        sc.set_child(self.rows)
        outer.append(sc)
        add = hbox(8)
        self.add_entry = Gtk.Entry(hexpand=True, placeholder_text="Add an item")
        self.add_entry.connect("activate", lambda *_: self._add())
        add.append(self.add_entry)
        add.append(button("Add", "sh-btn", cb=self._add))
        outer.append(add)
        foot = hbox(8)
        foot.append(Gtk.Box(hexpand=True))
        foot.append(button("Done", "sh-btn", "primary", cb=self.close))
        outer.append(foot)
        self.set_child(outer)
        dialog_mouse(self, outer)
        self._rebuild()

    def _rebuild(self):
        clear(self.rows)
        for i, item in enumerate(self.f.value):
            row = hbox(8)
            e = Gtk.Entry(hexpand=True, text=("true" if item else "false") if isinstance(item, bool) else str(item))
            e.connect("activate", self._edited, i)
            row.append(e)
            rm = button("", "sh-icon-btn", icon="list-remove-symbolic", tooltip_text="Remove")
            rm.connect("clicked", lambda _b, i=i: self._save(self.f.value[:i] + self.f.value[i + 1:]))
            row.append(rm)
            self.rows.append(row)
        if not self.f.value:
            self.rows.append(label("Empty", "dim"))

    def _parsed(self, text):
        try:
            return registry.parse_item(text, self.f.value)
        except ValueError as e:
            self.win.toast(f"Not saved: {e}", 5)
            return None

    def _save(self, new):
        if self.win.apply(self.f, new):
            self.on_saved()
        GLib.idle_add(lambda: self._rebuild() and False)

    def _edited(self, entry, i):
        v = self._parsed(entry.get_text())
        if v is None or i >= len(self.f.value):
            return
        new = list(self.f.value)
        new[i] = v
        self._save(new)

    def _add(self):
        text = self.add_entry.get_text()
        if text == "":
            return
        v = self._parsed(text)
        if v is not None:
            self.add_entry.set_text("")
            self._save(list(self.f.value) + [v])


class LanguageDialog(Adw.Dialog):
    """Pick a keyboard language (and its variant) from the system's list."""

    def __init__(self, win: "SettingsWindow", have: list[str], on_pick):
        super().__init__(title="Add a language", content_width=520, content_height=560)
        self.add_css_class("sh-dialog")
        self.win, self.on_pick = win, on_pick
        layouts, self.variants = keyboard.catalog()
        self.items = sorted(((c, n) for c, n in layouts.items()), key=lambda cn: cn[1].lower())
        self.have = set(have)
        outer = vbox(12, margin_top=22, margin_bottom=20, margin_start=22, margin_end=22)
        outer.append(label("GLOBAL", "sh-eyebrow"))
        outer.append(label("Add a keyboard language", "sh-h2", wrap=True))
        self.search = Gtk.SearchEntry(placeholder_text="Find a language: German, Romanian, de…")
        self.search.connect("search-changed", lambda *_: self._fill())
        outer.append(self.search)
        sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.list.add_css_class("boxed-list")
        self.list.connect("row-selected", lambda *_: self._chosen())
        sc.set_child(self.list)
        outer.append(sc)
        vrow = hbox(8)
        vrow.append(label("Variant", "dim", valign=Gtk.Align.CENTER))
        self.variant = Gtk.DropDown.new_from_strings(["Standard"])
        self.variant.set_hexpand(True)
        self.variant.set_sensitive(False)
        vrow.append(self.variant)
        outer.append(vrow)
        foot = hbox(8)
        foot.append(Gtk.Box(hexpand=True))
        foot.append(button("Cancel", "sh-btn", cb=self.close))
        self.ok = button("Add", "sh-btn", "primary", cb=self._add)
        self.ok.set_sensitive(False)
        foot.append(self.ok)
        outer.append(foot)
        self.set_child(outer)
        dialog_mouse(self, outer)
        self._codes: list[str] = []
        self._vars: list[str] = [""]
        self._fill()
        if not self.items:
            win.toast("No keyboard list found (xkeyboard-config isn't installed)", 5)

    def _fill(self):
        q = self.search.get_text().strip().lower()
        self.list.remove_all()
        self._codes = []
        for code, name in self.items:
            if q and q not in name.lower() and q != code.lower():
                continue
            r = Gtk.ListBoxRow()
            box = hbox(8, margin_top=8, margin_bottom=8, margin_start=12, margin_end=12)
            box.append(label(name, hexpand=True))
            box.append(label(code + ("  ·  added" if code in self.have else ""), "dim", "caption"))
            r.set_child(box)
            self.list.append(r)
            self._codes.append(code)
        self._chosen()

    def _chosen(self):
        r = self.list.get_selected_row()
        code = self._codes[r.get_index()] if r is not None and r.get_index() < len(self._codes) else ""
        self.ok.set_sensitive(bool(code))
        vs = self.variants.get(code, []) if code else []
        self._vars = [""] + [v for v, _n in vs]
        self.variant.set_model(Gtk.StringList.new(["Standard"] + [n for _v, n in vs]))
        self.variant.set_selected(0)
        self.variant.set_sensitive(len(self._vars) > 1)
        self._code = code

    def _add(self, *_):
        if not self._code:
            return
        i = self.variant.get_selected()
        var = self._vars[i] if 0 <= i < len(self._vars) else ""
        self.close()
        self.on_pick(self._code, var)


# --- shell dialog -----------------------------------------------------------------

class ShellDialog(Adw.Dialog):
    def __init__(self, win: "SettingsWindow", r):
        super().__init__(title=shell_name(r), content_width=720)
        self.add_css_class("sh-dialog")
        self.win, self.r = win, r
        body = vbox(14, margin_top=20, margin_bottom=20, margin_start=20, margin_end=20)
        body.append(shot(r.id, shell_name(r), 680, 382))
        head = hbox(10)
        head.append(label(shell_name(r), "sh-h1"))
        if r.id == win.active:
            head.append(badge("Active", "accent"))
        head.append(badge(toolkit_tag(r)))
        body.append(head)
        if r.data.get("tagline"):
            body.append(label(r.data["tagline"], "sh-h3", wrap=True))
        if r.data.get("description"):
            body.append(label(r.data["description"], "dim", wrap=True))
        meta = []
        if r.data.get("upstream"):
            meta.append(f"by {r.data['upstream'].split('/')[0]}")
        if r.parent and r.parent in win.recipes:
            meta.append(f"based on {shell_name(win.recipes[r.parent])}")
        if r.data.get("license"):
            meta.append(r.data["license"])
        if meta:
            body.append(label(" · ".join(meta), "faint"))
        foot = hbox(8, margin_top=6)
        foot.append(Gtk.Box(hexpand=True))
        foot.append(button("Edit its settings", "sh-btn", cb=self._edit))
        staged = (paths.STORE / r.id).is_dir()
        if r.id == win.active:
            pass
        elif not staged:
            foot.append(badge("Not installed yet"))
        else:
            foot.append(button(f"Switch to {shell_name(r)}", "sh-btn", "primary", cb=self._switch))
        body.append(foot)
        self.set_child(body)
        dialog_mouse(self, body, outside=True)

    def _edit(self):
        self.close()
        self.win.set_viewing(self.r.id)
        self.win.go(("topic", self.win.first_topic()))

    def _switch(self):
        self.close()
        self.win.confirm_switch(self.r)


# --- the window -----------------------------------------------------------------

class SettingsWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        # width/height_request is the smallest the window gets: the breakpoints
        # below fold the layout so it still fits when tiled or snapped small
        super().__init__(application=app, title="Shell Hub Settings", default_width=1220, default_height=820,
                         width_request=360, height_request=320)
        self.add_css_class("sh")
        self._level = 0                 # 0 wide, 1 medium, 2 narrow (sidebar folded), 3 very narrow
        self._reload_pending = False    # the Look card changed global.lua; rows read on the next page
        self._plugin_jobs: dict = {}    # plugin id -> last build output line, while it builds
        self._adapters: list = []       # the shown page's layout changes for each level
        self.feats: list[Feature] = []
        self.problems: list[str] = []
        self.not_yet: list = []
        self.recipes: dict = {}
        self.active: str | None = None
        self.viewing: str | None = None
        self.page_key = ("home", None)
        self._history: list = []        # [(page key, shell viewed)] for the mouse back/forward buttons
        self._hist_pos = -1
        self._timers: dict = {}
        self._switching = False
        self._nav_rows: dict = {}
        self._nav_block = False
        self._repos_cache: dict = {}

        self.toasts = Adw.ToastOverlay()
        self.set_content(self.toasts)
        # sidebar beside the pages; on a narrow window it folds away and slides
        # over the page from the button at the top left
        self.split = Adw.OverlaySplitView(min_sidebar_width=252, max_sidebar_width=252)
        self.toasts.set_child(self.split)

        # sidebar
        self.side = vbox(0, "sh-side", width_request=252)
        brand = hbox(10, "sh-brand")
        logo = Gtk.CenterBox(valign=Gtk.Align.CENTER, halign=Gtk.Align.START, width_request=28, height_request=28)
        logo.add_css_class("sh-logo")
        logo.set_center_widget(label("s"))
        logo.set_hexpand(False)
        brand.append(logo)
        brand.append(label("Shell Hub", "sh-brand-name"))
        handle = Gtk.WindowHandle(child=brand)
        self.side.append(handle)
        self.nav = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.nav.add_css_class("sh-nav")
        # a click (or Enter) opens a page; the selection only shows where you are.
        # Not row-selected: that also fires when the list's cursor moves on its
        # own (it stepped through the pages while the window was resized)
        self.nav.connect("row-activated", self._nav_selected)
        sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        sc.set_child(self.nav)
        self.side.append(sc)
        self.me = Gtk.Button(hexpand=True)
        self.me.add_css_class("sh-me")
        self.me.add_css_class("flat")
        self.me.connect("clicked", lambda *_: self.go(("shells", None)))
        # the active shell, and a gear for its own settings window and menus
        self.me_row = hbox(4)
        self.me_row.set_hexpand(False)      # the card fills the row, not the window
        self.me_row.append(self.me)
        self.me_gear = Gtk.Box()
        self.me_row.append(self.me_gear)
        self.side.append(self.me_row)
        self.split.set_sidebar(self.side)

        # main column
        main = vbox(0, "sh-main", hexpand=True)
        top = hbox(12, "sh-top")
        side_btn = Gtk.ToggleButton(icon_name="sidebar-show-symbolic", tooltip_text="Menu", visible=False,
                                    valign=Gtk.Align.CENTER)
        side_btn.add_css_class("sh-icon-btn")
        self.split.bind_property("show-sidebar", side_btn, "active",
                                 GObject.BindingFlags.SYNC_CREATE | GObject.BindingFlags.BIDIRECTIONAL)
        self.split.bind_property("collapsed", side_btn, "visible", GObject.BindingFlags.SYNC_CREATE)
        top.append(side_btn)
        top.append(Gtk.Box(hexpand=True))
        self.search = Gtk.SearchEntry(placeholder_text="Search settings", width_request=340)
        self.search.add_css_class("sh-search")
        self.search.connect("search-changed", self._search_changed)
        self.search.connect("stop-search", lambda *_: self.search.set_text(""))
        top.append(self.search)
        top.append(Gtk.WindowControls(side=Gtk.PackType.END, decoration_layout=":close"))
        main.append(Gtk.WindowHandle(child=top))
        # not homogeneous: a page asks only for its own size, not the widest page's
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE,
                               transition_duration=140, vexpand=True, hhomogeneous=False, vhomogeneous=False)
        main.append(self.stack)
        self.switch_bar = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_UP)
        bar = hbox(12, "sh-switching")
        bar.append(Adw.Spinner(width_request=18, height_request=18))
        self.switch_label = label("", ellipsize=True, hexpand=True)
        bar.append(self.switch_label)
        self.switch_bar.set_child(bar)
        main.append(self.switch_bar)
        self.split.set_content(main)
        self._add_breakpoints()

        key = Gtk.EventControllerKey()
        key.connect("key-pressed", self._win_key)
        self.add_controller(key)
        # the mouse's side buttons: back (8) and forward (9) through the pages
        for btn, step in ((8, -1), (9, 1)):
            side = Gtk.GestureClick(button=btn)
            side.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            side.connect("pressed", self._side_button, step)
            self.add_controller(side)
        # closing ends this process, and a switch runs in one of its threads:
        # stopped half-way it leaves no shell running and links half moved
        self.connect("close-request", self._on_close_request)
        self.load()

    def _on_close_request(self, _win) -> bool:
        if self._switching:
            self.toast("A switch is running: close the window when it is done", 4)
            return True
        return False

    # loading ---------------------------------------------------------------------

    def load(self, then=None):
        spin = Adw.Spinner(width_request=40, height_request=40, halign=Gtk.Align.CENTER,
                           valign=Gtk.Align.CENTER)
        self._show_widget(spin)

        def work():
            try:
                rs = recipe_mod.all_recipes()
                got = registry.load_all(rs)
                feats, problems, not_yet, binds = got.feats, got.problems, got.not_yet, got.shell_binds
            except Exception as e:  # keep the window usable
                rs, feats, problems, not_yet, binds = [], [], [f"loading failed: {e}"], [], {}
            GLib.idle_add(self._loaded, rs, feats, problems, not_yet, then, binds)

        threading.Thread(target=work, daemon=True).start()

    def _loaded(self, rs, feats, problems, not_yet, then, shell_binds=None):
        self.shell_binds = shell_binds or {}
        self.recipes = {r.id: r for r in rs}
        self.feats, self.problems, self.not_yet = feats, problems, not_yet
        self._repos_cache = {}
        self.active = registry.active_profile()
        if not self.viewing or self.viewing not in self.recipes:
            self.viewing = self.active if self.active in self.recipes else None
        self.build_sidebar()
        self.go(then or self.page_key)
        return False

    # which features belong to the shell being viewed ------------------------------

    def repos_of(self, rid: str | None) -> set:
        if rid not in self._repos_cache:
            r = self.recipes.get(rid)
            self._repos_cache[rid] = registry.profile_repos(r) if r else {"common", "shell-hub", "hyprland"}
        return self._repos_cache[rid]

    def view_feats(self, rid: str | None = None) -> list[Feature]:
        repos = self.repos_of(rid or self.viewing)
        return [f for f in self.feats if f.repo in repos]

    def topic_feats(self, section: str, rid: str | None = None) -> list[Feature]:
        return [f for f in self.view_feats(rid) if f.section == section and f.kind != "keybind"]

    def first_topic(self) -> str:
        for s in TOPICS:
            if self.topic_feats(s):
                return s
        return "Appearance"

    def set_viewing(self, rid: str):
        self.viewing = rid
        self.build_sidebar()

    def shells(self) -> list:
        rs = [r for r in self.recipes.values() if r.switchable]
        return sorted(rs, key=lambda r: (r.id != self.active, r.group != "profile", shell_name(r).lower()))

    # sidebar ---------------------------------------------------------------------

    def _nav_row(self, key, text, icon, count=None):
        row = Gtk.ListBoxRow()
        row.key = key
        box = hbox(12, margin_top=8, margin_bottom=8, margin_start=10, margin_end=10)
        img = Gtk.Image(icon_name=icon)
        img.add_css_class("sh-nav-icon")
        box.append(img)
        box.append(label(text, "sh-nav-text", hexpand=True, ellipsize=True))
        if count:
            box.append(label(str(count), "sh-count"))
        row.set_child(box)
        self._nav_rows[key] = row
        return row

    def _nav_head(self, text, extra: Gtk.Widget | None = None):
        row = Gtk.ListBoxRow(selectable=False, activatable=False)
        row.add_css_class("sh-head")
        row.key = None
        box = vbox(8, margin_top=18, margin_bottom=6, margin_start=10, margin_end=10)
        box.append(label(text, "sh-head-label"))
        if extra:
            box.append(extra)
        row.set_child(box)
        return row

    def _shell_picker(self) -> Gtk.Widget:
        shells = self.shells()
        names = [shell_name(r) + ("  · active" if r.id == self.active else "") for r in shells]
        dd = Gtk.DropDown.new_from_strings(names)
        dd.add_css_class("sh-picker")
        dd.set_enable_search(True)
        dd.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
        try:
            dd.set_search_match_mode(Gtk.StringFilterMatchMode.SUBSTRING)
        except AttributeError:
            pass
        dd.set_tooltip_text("Whose settings to show. Changes to another shell apply when you switch to it.")
        ids = [r.id for r in shells]
        if self.viewing in ids:
            dd.set_selected(ids.index(self.viewing))

        def picked(d, _p):
            rid = ids[d.get_selected()] if d.get_selected() < len(ids) else None
            if rid and rid != self.viewing:
                self.viewing = rid
                GLib.idle_add(self._after_pick)
        dd.connect("notify::selected", picked)
        return dd

    def _after_pick(self):
        self.build_sidebar()
        kind, name = self.page_key
        if kind == "topic" and not self.topic_feats(name):
            self.go(("topic", self.first_topic()))
        else:
            self.go(self.page_key)
        return False

    def build_sidebar(self):
        self._nav_block = True
        self._nav_rows = {}
        while (row := self.nav.get_row_at_index(0)) is not None:
            self.nav.remove(row)
        self.nav.append(self._nav_row(("home", None), "Home", "go-home-symbolic"))
        self.nav.append(self._nav_row(("shells", None), "Shells", "view-app-grid-symbolic"))
        self.nav.append(self._nav_row(("extras", None), "Extras", "application-x-addon-symbolic"))
        ng = sum(1 for f in self.feats if f.repo == "global")
        self.nav.append(self._nav_row(("global", None), "Global", "emblem-shared-symbolic", ng or None))
        if niri.installed():
            nn = sum(niri.features().values())
            self.nav.append(self._nav_row(("niri", None), "Niri", "view-grid-symbolic", nn or None))
        kb = sum(1 for f in self.view_feats() if f.kind == "keybind")
        self.nav.append(self._nav_row(("keys", None), "Keybinds", "input-keyboard-symbolic", kb or None))
        self.nav.append(self._nav_head("CUSTOMIZE", self._shell_picker()))
        for s, (text, icon, _tint) in TOPICS.items():
            n = len(self.topic_feats(s))
            if n:
                self.nav.append(self._nav_row(("topic", s), text, icon, n))
        self.nav.append(self._nav_head("SHELL HUB"))
        self.nav.append(self._nav_row(("about", None), "About & logs", "help-about-symbolic"))
        self._nav_block = False
        self._select_nav(self.page_key)
        self._update_me()

    def _update_me(self):
        r = self.recipes.get(self.active)
        box = hbox(10)
        box.append(shot(self.active or "", shell_name(r) if r else "?", 56, 34))
        col = vbox(1, valign=Gtk.Align.CENTER)
        col.append(label("ACTIVE SHELL", "sh-head-label"))
        col.append(label(shell_name(r) if r else "None", "sh-nav-text", ellipsize=True))
        box.append(col)
        self.me.set_child(box)
        self.me.set_tooltip_text("Change shell")
        clear(self.me_gear)
        gear = self._own_settings_button(compact=True)
        if gear is not None:
            self.me_gear.append(gear)

    def _select_nav(self, key):
        row = self._nav_rows.get(key)
        self._nav_block = True
        if row:
            self.nav.select_row(row)
        else:
            self.nav.unselect_all()
        self._nav_block = False

    def _nav_selected(self, _lb, row):
        if self._nav_block or row is None or row.key is None:
            return
        if self.search.get_text():
            self.search.set_text("")
        self.go(row.key, from_nav=True)
        if self.split.get_collapsed():      # folded sidebar: show the page that was picked
            self.split.set_show_sidebar(False)

    def _search_changed(self, entry):
        text = entry.get_text().strip()
        if text:
            self._show_widget(self.search_page(text))
            self._select_nav(None)
        else:
            self.go(self.page_key)

    def _win_key(self, ctrl, keyval, keycode, state):
        if state & Gdk.ModifierType.CONTROL_MASK and keyval in (Gdk.KEY_f, Gdk.KEY_F, Gdk.KEY_k, Gdk.KEY_K):
            self.search.grab_focus()
            return True
        return False

    # navigation ------------------------------------------------------------------

    def _side_button(self, gesture, _n, _x, _y, step):
        # (with a dialog open, the dialog gets the button: dialog_mouse)
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        if step < 0 and self.search.get_text():
            self.search.set_text("")                # back first leaves a search
        else:
            self.history_step(step)

    def history_step(self, step: int) -> bool:
        """Go back (-1) or forward (+1) through the pages seen."""
        pos = self._hist_pos + step
        if not 0 <= pos < len(self._history):
            return False
        self._hist_pos = pos
        key, viewing = self._history[pos]
        if viewing != self.viewing and (viewing is None or viewing in self.recipes):
            self.viewing = viewing
            self.build_sidebar()
        if key[0] == "topic" and not self.topic_feats(key[1]):
            key = ("topic", self.first_topic())
        self.go(key, remember=False)
        return True

    def _remember(self, key):
        entry = (key, self.viewing)
        if 0 <= self._hist_pos < len(self._history) and self._history[self._hist_pos] == entry:
            return
        del self._history[self._hist_pos + 1:]
        self._history.append(entry)
        del self._history[:-100]
        self._hist_pos = len(self._history) - 1

    # fitting the window -------------------------------------------------------------

    def _add_breakpoints(self):
        """Window widths where the layout folds; the last matching one applies."""
        self._bp_levels = {}
        for cond, level in (("max-width: 1080sp", 1), ("max-width: 820sp", 2), ("max-width: 560sp", 3)):
            bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(cond))
            if level >= 2:
                bp.add_setter(self.split, "collapsed", True)
                bp.add_setter(self.search, "width-request", 150)
            self._bp_levels[bp] = level
            self.add_breakpoint(bp)
        self.connect("notify::current-breakpoint", self._breakpoint_changed)

    def _breakpoint_changed(self, *_):
        level = self._bp_levels.get(self.get_current_breakpoint(), 0)
        if level == self._level:
            return
        self._level = level
        if level < 2:
            self.split.set_show_sidebar(True)
        if level >= 3:                      # tighter page margins on a very narrow window
            self.add_css_class("narrow")
        else:
            self.remove_css_class("narrow")
        for fn in list(self._adapters):
            fn(level)

    def adapt(self, fn):
        """Run fn(level) now and whenever the window crosses a breakpoint."""
        self._adapters.append(fn)
        fn(self._level)

    def adapt_box(self, box: Gtk.Box, from_level: int):
        """A row that becomes a column from `from_level` on."""
        def fn(level):
            box.set_orientation(Gtk.Orientation.VERTICAL if level >= from_level else Gtk.Orientation.HORIZONTAL)
        self.adapt(fn)

    def go(self, key, from_nav=False, remember=True):
        kind, name = key
        if self._reload_pending and kind != "global":
            # the Look card saved without reading everything again (a slider
            # would lose its drag): do it now, so shells' rows show what it replaces
            self._reload_pending = False
            self.page_key = key
            self.load(then=key)             # its go() remembers the page
            return
        self.page_key = key
        self._adapters = []
        if remember:
            self._remember(key)
        build = {
            "home": self.home_page, "shells": self.shells_page, "extras": self.extras_page,
            "keys": self.keys_page, "about": self.about_page, "global": self.global_page,
            "niri": self.niri_page,
        }.get(kind)
        if kind == "topic":
            page = self.topic_page(name)
        elif build:
            page = build()
        else:
            page = self.home_page()
        self._show_widget(page)
        if not from_nav:
            self._select_nav(key)

    def _show_widget(self, w: Gtk.Widget):
        old = self.stack.get_visible_child()
        self.stack.add_child(w)
        self.stack.set_visible_child(w)
        if old is not None:
            GLib.timeout_add(400, lambda: (old.get_parent() is self.stack and self.stack.remove(old)) and False)

    def page(self, title: str, subtitle: str = "", right: Gtk.Widget | None = None) -> tuple[Gtk.Widget, Gtk.Box]:
        """A scrolling page with a title; returns (page, body box to fill)."""
        body = vbox(16, "sh-page")
        head = hbox(16)
        col = vbox(4, hexpand=True)
        col.append(label(title, "sh-h1", wrap=True))
        if subtitle:
            col.append(label(subtitle, "dim", wrap=True))
        head.append(col)
        if right:
            right.set_valign(Gtk.Align.END)
            right.set_halign(Gtk.Align.START)
            head.append(right)
            self.adapt_box(head, 2)
        body.append(head)
        clamp = Adw.Clamp(maximum_size=1080, tightening_threshold=900, child=body)
        # AUTOMATIC, not NEVER: a page never makes the window wider than its tile;
        # past the breakpoints' folding it scrolls sideways instead
        sc = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.AUTOMATIC, vexpand=True)
        sc.set_child(clamp)
        return sc, body

    def section_title(self, text: str, sub: str = "") -> Gtk.Widget:
        box = vbox(2, "sh-section")
        box.append(label(text, "sh-h2"))
        if sub:
            box.append(label(sub, "dim", wrap=True))
        return box

    def viewing_banner(self) -> Gtk.Widget | None:
        if not self.viewing or self.viewing == self.active:
            return None
        r = self.recipes.get(self.viewing)
        box = hbox(12, "sh-banner")
        box.append(Gtk.Image(icon_name="dialog-information-symbolic"))
        box.append(label(f"You're editing {shell_name(r)}'s settings. They take effect when you switch to it.",
                         hexpand=True, wrap=True))
        box.append(button("Back to mine", "sh-btn", "small", cb=lambda: self._view_active()))
        if (paths.STORE / self.viewing).is_dir():
            box.append(button("Switch now", "sh-btn", "primary", "small", cb=lambda: self.confirm_switch(r)))
        return box

    def _view_active(self):
        self.viewing = self.active
        self._after_pick()

    # pages -----------------------------------------------------------------------

    def home_page(self) -> Gtk.Widget:
        r = self.recipes.get(self.active)
        sc, body = self.page("Home", "Your desktop at a glance.")
        hero = hbox(22, "sh-card", "sh-hero")
        self.adapt_box(hero, 1)
        pic = Gtk.Button()
        pic.add_css_class("flat")
        hero_shot = shot(self.active or "", shell_name(r) if r else "?", 420, 236)
        pic.set_child(hero_shot)

        def fit_shot(level):          # a smaller picture on a very narrow window
            small = level >= 3
            hero_shot.set_size_request(280 if small else 420, 158 if small else 236)
            if isinstance(inner := hero_shot.get_first_child(), Gtk.Picture):
                inner.set_can_shrink(small)
        self.adapt(fit_shot)
        pic.connect("clicked", lambda *_: r and ShellDialog(self, r).present(self))
        if r:
            hover_preview(pic, r.id, shell_name(r))
        hero.append(pic)
        col = vbox(8, valign=Gtk.Align.CENTER, hexpand=True)
        col.append(label("ACTIVE SHELL", "sh-eyebrow"))
        col.append(label(shell_name(r) if r else "No shell yet", "sh-h1", wrap=True))
        if r and r.data.get("tagline"):
            col.append(label(r.data["tagline"], "dim", wrap=True))
        if r:
            tags = hbox(6, margin_top=2)
            tags.append(badge(toolkit_tag(r)))
            if r.data.get("status") == "tested":
                tags.append(badge("Tested", "green"))
            col.append(tags)
        btns = Adw.WrapBox(child_spacing=8, line_spacing=8, margin_top=10)
        btns.append(button("Customize", "sh-btn", "primary",
                           cb=lambda: (self._view_active(), self.go(("topic", self.first_topic())))))
        btns.append(button("Change shell", "sh-btn", cb=lambda: self.go(("shells", None))))
        own = self._own_settings_button()
        if own is not None:
            btns.append(own)
        col.append(btns)
        hero.append(col)
        body.append(hero)

        body.append(self.section_title(f"Customize {shell_name(r)}" if r else "Customize",
                                       "Everything this shell lets you change, by topic."))
        grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                           max_children_per_line=4, min_children_per_line=2,
                           column_spacing=12, row_spacing=12)
        kb = [f for f in self.view_feats(self.active) if f.kind == "keybind"]
        if kb:
            grid.append(self._topic_tile("Keybinds", "input-keyboard-symbolic", "blue", len(kb),
                                         ("keys", None)))
        for s, (text, icon, tint) in TOPICS.items():
            n = len(self.topic_feats(s, self.active))
            if n:
                grid.append(self._topic_tile(text, icon, tint, n, ("topic", s)))
        grid.append(self._topic_tile("Extras", "application-x-addon-symbolic", "green", None, ("extras", None),
                                     "Add-ons and services"))
        body.append(grid)
        return sc

    def _topic_tile(self, text, icon, tint, count, key, sub=None) -> Gtk.Widget:
        b = Gtk.Button()
        b.add_css_class("sh-tile")
        col = vbox(10)
        col.append(icon_tile(icon, tint))
        inner = vbox(2)
        inner.append(label(text, "sh-h3", ellipsize=True))
        inner.append(label(sub or (f"{count} option{'s' if count != 1 else ''}" if count else ""), "dim", "caption"))
        col.append(inner)
        b.set_child(col)
        b.connect("clicked", lambda *_: (self._view_active(), self.go(key)))
        return b

    def shells_page(self) -> Gtk.Widget:
        chips = Adw.WrapBox(child_spacing=6, line_spacing=6)
        sc, body = self.page("Shells", "Pick a desktop. Your open windows stay where they are when you switch. "
                             "Hover a card for a bigger look.", chips)
        shells = self.shells()
        tags = ["All"] + sorted({toolkit_tag(r) for r in shells}, key=lambda t: (t == "Other", t))
        grid = Gtk.Grid(column_spacing=14, row_spacing=14, column_homogeneous=True)
        cards = [(self._shell_card(r), toolkit_tag(r)) for r in shells]
        shown = {"tag": "All", "cols": 3}

        def refill():
            fill_grid(grid, [c for c, tag in cards if shown["tag"] == "All" or tag == shown["tag"]], shown["cols"])

        def fit(level):
            cols = 3 if level < 2 else 2 if level < 3 else 1
            if cols != shown["cols"] or grid.get_first_child() is None:
                shown["cols"] = cols
                refill()
        self.adapt(fit)
        first = None
        for t in tags:
            c = Gtk.ToggleButton(label=t)
            c.add_css_class("sh-chip")
            if first is None:
                first = c
                c.set_active(True)
            else:
                c.set_group(first)

            def on(btn, t=t):
                if btn.get_active():
                    shown["tag"] = t
                    refill()
            c.connect("toggled", on)
            chips.append(c)
        body.append(grid)
        return sc

    def _shell_card(self, r) -> Gtk.Widget:
        b = Gtk.Button()
        b.add_css_class("sh-shell")
        if r.id == self.active:
            b.add_css_class("active")
        col = vbox(0)
        col.append(shot_fill(r.id, shell_name(r), 176, top_only=True))
        info = vbox(4, margin_top=12, margin_bottom=14, margin_start=16, margin_end=16)
        top = hbox(8)
        top.append(label(shell_name(r), "sh-h3", hexpand=True, ellipsize=True))
        if r.id == self.active:
            top.append(badge("Active", "accent"))
        info.append(top)
        info.append(label(r.data.get("tagline", ""), "dim", lines=1, ellipsize=True))
        meta = hbox(6, margin_top=6)
        meta.append(badge(toolkit_tag(r)))
        if r.parent and r.parent in self.recipes and r.group != "profile":
            meta.append(label(f"based on {shell_name(self.recipes[r.parent])}", "faint", "caption", ellipsize=True))
        if not (paths.STORE / r.id).is_dir():
            meta.append(badge("Not installed", "amber"))
        info.append(meta)
        col.append(info)
        b.set_child(col)
        hover_preview(b, r.id, shell_name(r), r.data.get("tagline", ""))
        b.connect("clicked", lambda *_: ShellDialog(self, r).present(self))
        return b

    def extras_page(self) -> Gtk.Widget:
        pid = self.viewing
        r = self.recipes.get(pid)
        sc, body = self.page("Extras", "Mix things from other shells into "
                             f"{shell_name(r) if r else 'your shell'}. They sit on top of it and "
                             "come back each time you switch to it.")
        if (ban := self.viewing_banner()):
            body.append(ban)
        from .. import addon as addon_mod, switch as sw
        enabled = set(sw.read_state().get("addons", {}).get(pid, []))
        fits, others = [], []
        for a in sorted((a for a in self.recipes.values() if a.group == "addon"), key=lambda a: shell_name(a).lower()):
            if a.data.get("status") not in ("staged", "tested") or a.get("addon", "system", default=False):
                continue
            try:
                ok = bool(pid) and addon_mod.attaches(a, pid)
            except Exception:
                ok = False
            (fits if ok else others).append(a)

        body.append(self.section_title("Add-ons", "Small extras made for one shell family or for all of them."))
        if fits:
            grid = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
            addon_cards = [self._addon_card(a, pid, a.id in enabled) for a in fits]
            self.adapt(lambda level: fill_grid(grid, addon_cards, 2 if level < 1 else 1))
            body.append(grid)
        else:
            body.append(label(f"No add-ons fit {shell_name(r) if r else 'this shell'} yet.", "dim"))
        if others:
            card = vbox(0, "sh-card")
            hdr = hbox(8, "sh-card-head")
            hdr.append(label("For other shells", "sh-h3", hexpand=True))
            card.append(hdr)
            for i, a in enumerate(others):
                if i:
                    card.append(self._sep())
                row = hbox(12, "sh-row")
                row.append(icon_tile("application-x-addon-symbolic", "slate", small=True))
                t = vbox(2, hexpand=True)
                t.append(label(shell_name(a), "sh-row-title"))
                t.append(label(a.data.get("tagline", ""), "sh-row-sub", ellipsize=True))
                row.append(t)
                target = a.get("addon", "attach", default="all")
                names = ", ".join(shell_name(self.recipes[x]) if x in self.recipes else x
                                  for x in ([target] if isinstance(target, str) else target))
                row.append(label(f"for {names}", "faint", "caption"))
                card.append(row)
            body.append(card)

        # services shell-hub fills in
        svc = [f for f in self.feats if f.adapter == "daemons"]
        master = [f for f in self.feats if f.repo == "common" and f.key.endswith("start_fallback_daemons")]
        if svc or master:
            body.append(self.section_title(
                "Filled in by Shell Hub",
                "When a shell has no notifications, password prompts, idle lock, wallpaper or clipboard "
                "history of its own, Shell Hub runs one for it. These apply to every shell."))
            body.append(self.card(None, master + svc, rows_shown=99))
        return sc

    def _addon_card(self, a, pid, on: bool) -> Gtk.Widget:
        card = hbox(14, "sh-card", "sh-hero")
        card.append(icon_tile("application-x-addon-symbolic", "green"))
        t = vbox(3, hexpand=True, valign=Gtk.Align.CENTER)
        t.append(label(shell_name(a), "sh-h3"))
        t.append(label(a.data.get("tagline", ""), "dim", wrap=True))
        attach = a.get("addon", "attach", default="all")
        src = "Works with every shell" if attach == "all" else \
            f"From {shell_name(self.recipes[a.parent])}" if a.parent in self.recipes else ""
        if src:
            t.append(label(src, "faint", "caption"))
        card.append(t)
        holder = hbox(0, valign=Gtk.Align.CENTER)
        sw_ = Gtk.Switch(active=on, valign=Gtk.Align.CENTER)
        holder.append(sw_)
        card.append(holder)
        if (p := preview_path(a.id)):
            hover_preview(card, a.id, shell_name(a), a.data.get("tagline", ""))

        def toggled(s, _p):
            want = s.get_active()
            if want == on or getattr(s, "_busy", False):
                return
            s._busy = True
            spin = Adw.Spinner(width_request=20, height_request=20)
            holder.remove(s)
            holder.append(spin)

            def work():
                from .. import addon as addon_mod
                err = None
                try:
                    (addon_mod.enable if want else addon_mod.disable)(a.id, pid)
                except BaseException as e:  # SystemExit carries the reason
                    err = str(e) or e.__class__.__name__
                GLib.idle_add(done, err)

            def done(err):
                holder.remove(spin)
                holder.append(s)
                s._busy = False
                if err:
                    s.set_active(on)
                    self.toast(f"{shell_name(a)}: {err}", 6)
                else:
                    self.toast(f"{shell_name(a)} {'added' if want else 'removed'}")
                    GLib.idle_add(lambda: self.go(("extras", None)) and False)
                return False
            threading.Thread(target=work, daemon=True).start()
        sw_.connect("notify::active", toggled)
        return card

    # the global layer -------------------------------------------------------------

    def global_page(self) -> Gtk.Widget:
        sc, body = self.page("Global", "Settings and keybinds every shell gets, over its own. Where "
                             "one replaces a shell's value, that shell's row shows in red.")
        gf = [f for f in self.feats if f.repo == "global"]
        look = global_look.options() | keyboard.options()
        hyp = [f for f in gf if f.kind != "keybind" and f.key not in look]     # the Look and Languages cards show those
        body.append(self._look_card())
        for spec in plugins.specs():
            body.append(self._plugin_card(spec))
        binds = [f for f in gf if f.kind == "keybind"]

        def section(title, sub, add_text, on_add, items, build, empty_text, extra=None, group_of=None):
            card = vbox(0, "sh-card")
            head = hbox(8, "sh-card-head")
            col = vbox(2, hexpand=True)
            col.append(label(title, "sh-h3", wrap=True))
            col.append(label(sub, "dim", "caption", wrap=True))
            head.append(col)
            if extra is not None:
                head.append(extra)
                self.adapt_box(head, 2)
            add = button(add_text, "sh-btn", "small", icon="list-add-symbolic", valign=Gtk.Align.CENTER)
            add.connect("clicked", lambda *_: on_add())
            head.append(add)
            card.append(head)
            rows = vbox(0, margin_top=2, margin_bottom=4)
            if not items:
                rows.append(label(empty_text, "dim", margin_start=18, margin_end=18, margin_top=6,
                                  margin_bottom=10, wrap=True))
            heads = group_of is not None and len({group_of(f) for f in items}) > 1
            last = None
            for i, f in enumerate(items):
                if heads and group_of(f) != last:
                    last = group_of(f)
                    rows.append(label(last.upper(), "sh-head-label", margin_start=18, margin_top=14 if i else 6,
                                      margin_bottom=2))
                elif i:
                    rows.append(self._sep())
                rows.append(build(f))
            card.append(rows)
            body.append(card)

        def hgroup(f):
            return global_settings.option_group(f.key)
        hyp.sort(key=lambda f: (global_settings.group_order(hgroup(f)), f.title.lower()))
        section("Hyprland settings", "Gaps, borders, rounding, blur, animations, keyboard and mouse: "
                "applied after the shell's own config, so they win.", "Add a setting",
                lambda: HyprOptionDialog(self).present(self), hyp, self._global_hypr_row,
                "None yet: each shell uses its own values.", group_of=hgroup)
        from_shell = button("Show shell keybinds", "sh-btn", "small", icon="view-list-symbolic",
                            valign=Gtk.Align.CENTER,
                            tooltip_text="Pick keybinds from a shell and give them to every shell")
        from_shell.connect("clicked", lambda *_: ShellBindsDialog(self).present(self))
        section("Keybinds", "A shell's own keybind on the same keys is replaced while the global one "
                "is set. Click one to change what it does or remove it.", "Add a keybind",
                lambda: GlobalBindDialog(self).present(self), binds,
                self._global_bind_row, "None yet: each shell uses its own keys.", extra=from_shell)
        g = global_layer.load()
        body.append(self._languages_card(g))
        body.append(self._wallpaper_card(g))
        body.append(self._accent_card(g))
        pics = self._pictures_card(g)
        pics.set_sensitive(not wallpaper.engine(g))     # an app draws the wallpaper in every shell
        body.append(pics)
        return sc

    # the Languages card: keyboard layouts and the switch key (shellhub/keyboard.py) ------------

    def _languages_card(self, g: dict) -> Gtk.Widget:
        cur = keyboard.current(g)
        langs = list(cur["languages"])
        card = vbox(0, "sh-card")
        head = hbox(8, "sh-card-head")
        col = vbox(2, hexpand=True)
        col.append(label("Keyboard languages", "sh-h3", wrap=True))
        col.append(label("The languages every shell types in, and the key that switches between them. "
                         + ("Set here for every shell." if cur["is_global"] else
                            "Now from the common layer (common_options.lua): a change here wins over it."),
                         "dim", "caption", wrap=True))
        head.append(col)
        if cur["is_global"]:
            back = button("", "sh-icon-btn", icon="edit-undo-symbolic", valign=Gtk.Align.CENTER,
                          tooltip_text="Give the languages back to the common layer")
            back.connect("clicked", lambda *_: self._global_do(keyboard.reset, "Languages from the common layer"))
            head.append(back)
        add = button("Add a language", "sh-btn", "small", icon="list-add-symbolic", valign=Gtk.Align.CENTER)
        head.append(add)
        card.append(head)
        rows = vbox(0, margin_top=2, margin_bottom=4)
        card.append(rows)

        def save(new_langs, switch, msg):
            self._global_do(lambda: keyboard.save(new_langs, switch, cur["other"]), msg)

        add.connect("clicked", lambda *_: LanguageDialog(
            self, [l for l, _v in langs],
            lambda code, var: save(langs + [(code, var)], cur["switch"],
                                   f"Added {keyboard.layout_name(code, var)}")).present(self))
        for i, (code, var) in enumerate(langs):
            if i:
                rows.append(self._sep())
            sub = f"{code}{' · ' + var if var else ''}" + (" · the one each login starts with" if i == 0 else "")
            row, _t = self._plain_row(keyboard.layout_name(code, var), sub)
            if i:
                up = button("", "sh-icon-btn", icon="go-up-symbolic", valign=Gtk.Align.CENTER,
                            tooltip_text="Move up (the first one is used at login)")
                up.connect("clicked", lambda _b, i=i: save(
                    langs[:i - 1] + [langs[i], langs[i - 1]] + langs[i + 1:], cur["switch"], "Languages reordered"))
                row.append(up)
            rm = button("", "sh-icon-btn", icon="list-remove-symbolic", valign=Gtk.Align.CENTER,
                        tooltip_text="Remove" if len(langs) > 1 else "Keep at least one language")
            rm.set_sensitive(len(langs) > 1)
            rm.connect("clicked", lambda _b, i=i, n=keyboard.layout_name(code, var): save(
                langs[:i] + langs[i + 1:], cur["switch"], f"Removed {n}"))
            row.append(rm)
            rows.append(row)

        rows.append(self._sep())
        keys = keyboard.switch_keys()
        opts = [k["option"] for k in keys]
        titles = [k["title"] for k in keys]
        if cur["switch"] and cur["switch"] not in opts:     # set by hand: keep it on the menu
            opts.append(cur["switch"])
            titles.append(cur["switch"].removeprefix("grp:"))
        row, _t = self._plain_row("Switch with", "The key that moves to the next language. "
                                  "Only matters with two or more.")
        dd = Gtk.DropDown.new_from_strings(titles)
        dd.set_selected(opts.index(cur["switch"]) if cur["switch"] in opts else len(opts) - 1)
        dd.set_valign(Gtk.Align.CENTER)
        dd.connect("notify::selected", lambda d, _p: save(
            langs, opts[d.get_selected()], f"Switch with {titles[d.get_selected()]}"))
        row.append(dd)
        rows.append(row)
        return card

    # the Look card: opacity, blur, shape and motion (data/global_look.toml) ------------------

    def _look_card(self) -> Gtk.Widget:
        card = self._card_head("Look", "Opacity, blur, shape and motion for every shell. Each one starts at "
                               "what the shell you're on uses. The arrow gives it back to each shell.")
        rows = vbox(0, margin_top=2, margin_bottom=4)
        g = global_layer.load()
        desc = global_settings.descriptions()
        self._look = {}
        for gi_, grp in enumerate(global_look.groups()):
            rows.append(label(grp["title"].upper(), "sh-head-label", margin_start=18, margin_top=14 if gi_ else 6,
                              margin_bottom=2))
            for i, item in enumerate(grp["item"]):
                if i:
                    rows.append(self._sep())
                rows.append(self._look_row(item, g, desc))
        card.append(rows)
        self._look_needs()
        return card

    def _look_row(self, item: dict, g: dict, desc: dict) -> Gtk.Widget:
        value, is_global = global_look.state(item, g, desc)
        row, text = self._plain_row(item["label"], item.get("sub", ""))
        status = label("", "sh-row-sub")
        text.append(status)
        kind = item["kind"]
        ent = {"item": item, "value": value, "global": is_global, "status": status, "block": False}
        if kind == "switch":
            ctl = Gtk.Switch(active=bool(value), valign=Gtk.Align.CENTER)
            ctl.connect("notify::active", lambda s, _p: self._look_changed(ent, s.get_active()))
        elif kind == "choice":
            names = [str(c[0]) for c in item.get("choices", [])]
            values = [c[1] for c in item.get("choices", [])]
            ctl = Gtk.DropDown.new_from_strings(names)
            ctl.set_valign(Gtk.Align.CENTER)
            if value in values:
                ctl.set_selected(values.index(value))
            ent["values"] = values
            ctl.connect("notify::selected", lambda d, _p: self._look_changed(ent, values[d.get_selected()])
                        if 0 <= d.get_selected() < len(values) else None)
        else:
            lo, hi, step = float(item.get("min", 0)), float(item.get("max", 1)), float(item.get("step", 1))
            ctl = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
            ctl.set_size_request(200, -1)
            ctl.set_valign(Gtk.Align.CENTER)
            ctl.set_draw_value(True)
            ctl.set_value_pos(Gtk.PositionType.RIGHT)
            if kind == "percent":
                ctl.set_digits(2)
                ctl.set_format_value_func(lambda _s, v: f"{round(v * 100)} %")
            else:
                ctl.set_digits(0)
            ctl.set_value(float(value))
            ctl.connect("value-changed", lambda sc: self._look_changed(ent, round(sc.get_value() / step) * step,
                                                                     slide=True))
        ent["control"] = ctl
        row.append(ctl)
        back = button("", "sh-icon-btn", icon="edit-undo-symbolic", valign=Gtk.Align.CENTER,
                      tooltip_text="Give it back to each shell")
        back.connect("clicked", lambda *_: self._look_reset(ent))
        ent["back"] = back
        row.append(back)
        self._look[global_look.key(item)] = ent
        self._look_status(ent)

        def fit(level):                 # the control under the text on a very narrow window
            row.set_orientation(Gtk.Orientation.VERTICAL if level >= 3 else Gtk.Orientation.HORIZONTAL)
            ctl.set_halign(Gtk.Align.START if level >= 3 else Gtk.Align.FILL)
        self.adapt(fit)
        return row

    def _look_status(self, ent: dict):
        item = ent["item"]
        layer = bool(item.get("layer"))
        ent["back"].set_visible(ent["global"] and not layer)
        if layer:
            ent["status"].set_text("")
            ent["status"].set_visible(False)
        else:
            ent["status"].set_visible(True)
            ent["status"].set_text("Every shell" if ent["global"] else "Each shell's own")

    def _look_needs(self):
        """Gray out what depends on a switch that is off (blur, dimming)."""
        for ent in self._look.values():
            need = ent["item"].get("needs")
            other = self._look.get(need) if need else None
            on = other is None or bool(other["value"])
            ent["control"].set_sensitive(on)
            if not on:
                ent["status"].set_visible(True)
                ent["status"].set_text(f"Turn on {other['item']['label']} first")
            else:
                self._look_status(ent)

    def _set_control(self, ent: dict, value):
        """Show `value` without counting it as a change."""
        ent["block"] = True
        try:
            ctl, kind = ent["control"], ent["item"]["kind"]
            if kind == "switch":
                ctl.set_active(bool(value))
            elif kind == "choice":
                if value in ent.get("values", []):
                    ctl.set_selected(ent["values"].index(value))
            else:
                ctl.set_value(float(value))
        finally:
            ent["block"] = False

    def _look_changed(self, ent: dict, value, slide: bool = False):
        if ent["block"]:
            return
        ent["value"] = value
        k = "look:" + global_look.key(ent["item"])
        if k in self._timers:
            GLib.source_remove(self._timers.pop(k))

        def save():
            self._timers.pop(k, None)
            try:
                note = global_look.set_value(ent["item"], ent["value"])
            except Exception as e:
                self.toast(f"Not saved: {e}", 5)
                return False
            ent["global"] = True
            self._reload_pending = True
            self._look_needs()
            if note:
                self.toast(note, 4)
            elif not slide:
                what = "on" if ent["value"] is True else "off" if ent["value"] is False else "set"
                self.toast(f"{ent['item']['label']}: {what} in every shell", 2)
            return False
        # a slider shows its steps while it moves (a few a second) and saves when it rests
        if slide:
            import time
            now = time.monotonic()
            if now - ent.get("shown_at", 0) >= 0.06:
                ent["shown_at"] = now
                global_look.preview(ent["item"], value)
        self._timers[k] = GLib.timeout_add(200 if slide else 1, save)
        self._look_needs()

    def _look_reset(self, ent: dict):
        k = "look:" + global_look.key(ent["item"])
        if k in self._timers:
            GLib.source_remove(self._timers.pop(k))
        try:
            note = global_look.reset(ent["item"])
        except Exception as e:
            self.toast(f"Not saved: {e}", 5)
            return
        ent["global"] = False
        value, _g = global_look.state(ent["item"])
        ent["value"] = value
        self._set_control(ent, value)
        self._reload_pending = True
        self._look_needs()
        self.toast(f"{ent['item']['label']}: back to each shell's own" + (f" ({note})" if note else ""), 3)

    # Hyprland plugins shell-hub builds (data/plugins.toml) -------------------------------------

    def _plugin_card(self, p: dict) -> Gtk.Widget:
        pid = p["id"]
        st = plugins.status(pid)
        card = self._card_head(p.get("card") or p["title"],
                               f"{p.get('sub', '')} {p['title']} is a Hyprland plugin by {p.get('by', '?')} "
                               f"({p.get('license', '?')}), built on this PC from its source.".strip())
        rows = vbox(0, margin_top=2, margin_bottom=4)
        card.append(rows)

        row, text = self._plain_row(p["title"])
        state = label(self._plugin_state(p, st), "sh-row-sub", wrap=True)
        text.append(state)
        missing = [] if st["built"] and st["fits"] else plugins.missing_packages(pid)
        if missing:
            text.append(label("Install what it needs first:", "sh-row-sub", wrap=True))
            text.append(label(plugins.install_command(pid, missing), "sh-row-sub", "monospace", wrap=True,
                              selectable=True))
        building = pid in self._plugin_jobs
        spin = Gtk.Spinner(spinning=building, visible=building, valign=Gtk.Align.CENTER)
        row.append(spin)
        if not st["built"] or not st["fits"] or building:
            b = button("Build again" if st["built"] else "Build", "sh-btn", "small", valign=Gtk.Align.CENTER)
            b.set_sensitive(not building and not missing)
            b.connect("clicked", lambda *_: self._plugin_build(p))
            row.append(b)
        else:
            again = button("", "sh-icon-btn", icon="view-refresh-symbolic", valign=Gtk.Align.CENTER,
                           tooltip_text="Build it again (the same source, for the Hyprland you have)")
            again.connect("clicked", lambda *_: self._plugin_build(p))
            row.append(again)
        sw = Gtk.Switch(active=st["on"], valign=Gtk.Align.CENTER, sensitive=st["built"] or st["on"])
        sw.set_tooltip_text(f"Load {p['title']} in every shell")

        def toggled(s, _p):
            if getattr(s, "_reverting", False):
                return
            try:
                note = plugins.set_on(pid, s.get_active())
            except Exception as e:
                self.toast(f"Not saved: {e}", 5)
                s._reverting = True
                s.set_active(not s.get_active())
                s._reverting = False
                return
            self.toast(f"{p['title']}: {'on' if s.get_active() else 'off'} in every shell" +
                       (f" ({note})" if note else ""), 3)
            self._plugin_needs(pid)
        sw.connect("notify::active", toggled)
        row.append(sw)
        rows.append(row)
        self._plugin_rows = getattr(self, "_plugin_rows", {})
        self._plugin_rows[pid] = {"switch": sw, "state": state, "spinner": spin, "items": {}}

        g = global_layer.load()
        for it in p["item"]:
            rows.append(self._sep())
            rows.append(self._plugin_row(pid, it, g))
        if p.get("note"):
            card.append(label(p["note"], "dim", "caption", wrap=True, margin_start=18, margin_end=18,
                              margin_bottom=12))
        self._plugin_needs(pid)
        return card

    def _plugin_state(self, p: dict, st: dict) -> str:
        pid, b = p["id"], st["stamp"]
        if pid in self._plugin_jobs:
            return "Building… " + (self._plugin_jobs[pid] or "")
        if not st["built"]:
            tools = ", ".join(d.get("title", d["name"]) for d in p.get("download", []))
            return ("Not built yet. Building takes a few minutes; the first time it also downloads its source" +
                    (f" and its build tools ({tools})" if tools else "") + ".")
        if not st["fits"]:
            return (f"Built for Hyprland {b.get('hyprland')}, and you now have {st['now'].get('version', '?')}: "
                    "build it again to use it.")
        text = f"Built {b.get('built', '')} from {str(b.get('commit', ''))[:7]} for Hyprland {b.get('hyprland')}."
        if st["on"] and not st["loaded"] and os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
            text += " On, but Hyprland hasn't loaded it (see hyprctl configerrors)."
        return text

    def _plugin_row(self, pid: str, it: dict, g: dict) -> Gtk.Widget:
        row, _text = self._plain_row(it["label"], it.get("sub", ""))
        value = plugins.value(pid, it["option"], g)
        ent = {"item": it, "value": value, "block": False}
        if it["kind"] == "switch":
            ctl = Gtk.Switch(active=bool(value), valign=Gtk.Align.CENTER)
            ctl.connect("notify::active", lambda s, _p: self._plugin_changed(pid, ent, s.get_active()))
        else:
            values = [c[1] for c in it.get("choices", [])]
            ctl = Gtk.DropDown.new_from_strings([str(c[0]) for c in it.get("choices", [])])
            ctl.set_valign(Gtk.Align.CENTER)
            if value in values:
                ctl.set_selected(values.index(value))
            ctl.connect("notify::selected", lambda d, _p: self._plugin_changed(pid, ent, values[d.get_selected()])
                        if 0 <= d.get_selected() < len(values) else None)
        ent["control"] = ctl
        row.append(ctl)
        self._plugin_rows[pid]["items"][it["option"]] = ent

        def fit(level):                 # the control under the text on a very narrow window
            row.set_orientation(Gtk.Orientation.VERTICAL if level >= 3 else Gtk.Orientation.HORIZONTAL)
            ctl.set_halign(Gtk.Align.START if level >= 3 else Gtk.Align.FILL)
        self.adapt(fit)
        return row

    def _plugin_changed(self, pid: str, ent: dict, value):
        if ent["block"] or value == ent["value"]:
            return
        ent["value"] = value
        try:
            note = plugins.set_option(pid, ent["item"]["option"], value)
        except Exception as e:
            self.toast(f"Not saved: {e}", 5)
            return
        self._plugin_needs(pid)
        shown = next((c[0] for c in ent["item"].get("choices", []) if c[1] == value), None)
        what = shown or ("on" if value is True else "off" if value is False else str(value))
        self.toast(f"{ent['item']['label']}: {what}" + (f" ({note})" if note else ""), 2)

    def _plugin_needs(self, pid: str):
        """Rows work only while the plugin is on, and some only with another
        row's value (needs = "option" or "option=value")."""
        rs = getattr(self, "_plugin_rows", {}).get(pid)
        if not rs:
            return
        on = rs["switch"].get_active()
        for ent in rs["items"].values():
            need = ent["item"].get("needs", "")
            ok = on
            if ok and need:
                opt, _, want = need.partition("=")
                other = rs["items"].get(opt)
                cur = other["value"] if other else plugins.value(pid, opt)
                ok = (str(cur) == want) if want else bool(cur)
            ent["control"].set_sensitive(ok)

    def _plugin_build(self, p: dict):
        pid = p["id"]
        if pid in self._plugin_jobs:
            return
        self._plugin_jobs[pid] = ""
        self.toast(f"Building {p['title']}: this takes a few minutes", 4)
        self._plugin_refresh(pid)
        last = {"t": 0.0}

        def log(line: str):
            import time
            line = line.strip()
            if not line or time.monotonic() - last["t"] < 0.5:
                return
            last["t"] = time.monotonic()
            self._plugin_jobs[pid] = line[-90:]
            GLib.idle_add(self._plugin_refresh, pid)

        def work():
            try:
                plugins.build(pid, log=log)
                note = global_layer.apply_live() if plugins.is_on(pid) else ""
                msg = f"{p['title']} is built" + (" and loaded" if plugins.is_on(pid) and not note else
                                                  ": turn it on with the switch" if not plugins.is_on(pid) else
                                                  f" ({note})")
                ok = True
            except Exception as e:
                msg, ok = f"{p['title']} didn't build: {str(e).splitlines()[0]} (log: {plugins.log_path(pid)})", False

            def done():
                self._plugin_jobs.pop(pid, None)
                self.toast(msg, 4 if ok else 8)
                if self.page_key and self.page_key[0] == "global":
                    self.go(self.page_key, remember=False)
                return False
            GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()

    def _plugin_refresh(self, pid: str):
        rs = getattr(self, "_plugin_rows", {}).get(pid)
        if rs:
            building = pid in self._plugin_jobs
            rs["spinner"].set_visible(building)
            rs["spinner"].set_spinning(building)
            if building:
                rs["state"].set_text("Building… " + (self._plugin_jobs.get(pid) or ""))
        return False

    # the shell's own settings ---------------------------------------------------------------

    def _own_settings_button(self, compact: bool = False) -> Gtk.Widget | None:
        """The active shell's own settings window and menus
        (data/shell_own_settings.toml): a menu, main entry first."""
        r = self.recipes.get(self.active)
        es = own_settings.entries(self.active, self.active)
        if not r or not es:
            return None
        name = shell_name(r)
        mb = Gtk.MenuButton(valign=Gtk.Align.CENTER, tooltip_text=f"{name}'s own settings and menus")
        if compact:
            mb.set_icon_name("emblem-system-symbolic")
            mb.add_css_class("flat")
        else:
            inner = hbox(6)
            inner.append(Gtk.Image(icon_name="emblem-system-symbolic"))
            inner.append(Gtk.Label(label=f"{name}'s own settings"))
            mb.set_child(inner)
            mb.add_css_class("sh-btn")
        pop = Gtk.Popover()
        col = vbox(2, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
        col.append(label(name.upper(), "sh-head-label", margin_start=8, margin_bottom=4))
        for i, e in enumerate(es):
            b = button(e["label"], "flat", halign=Gtk.Align.FILL)
            if not i:
                b.add_css_class("heading")
            if isinstance(b.get_child(), Gtk.Label):
                b.get_child().set_xalign(0)

            def go(_b, e=e):
                pop.popdown()
                ok = own_settings.open_entry(e)
                self.toast(f"Opening {e['label']}" if ok else f"Could not open {e['label']} (see logs/own-settings.log)",
                           2 if ok else 5)
            b.connect("clicked", go)
            col.append(b)
        pop.set_child(col)
        mb.set_popover(pop)
        return mb

    # Niri -----------------------------------------------------------------------------------

    def niri_page(self) -> Gtk.Widget:
        sc, body = self.page("Niri", "Niri's ways of working, in every shell. A switch replaces what the "
                             "shell you're on does with the same keys; its own rows show in red.")
        nf = [f for f in self.feats if f.repo == "niri"]
        on = niri.features()
        by_key = {f.key: f for f in nf}

        card = self._card_head("Features", "Each one works in every shell, over the shell's own keys.")
        rows = vbox(0, margin_top=2, margin_bottom=4)
        for i, (key, title, sub) in enumerate(NIRI_FEATURES):
            if i:
                rows.append(self._sep())
            row, text = self._plain_row(title, sub)
            f = by_key.get(f"features.{key}")
            sw = Gtk.Switch(active=on.get(key, False), valign=Gtk.Align.CENTER)
            if f is None:
                sw.set_sensitive(False)
                row.set_tooltip_text("niri_options.lua has no features table: run shell-hub setup")
            elif key == "overview" and not on.get("workspaces"):
                sw.set_sensitive(False)
                text.append(label("Turn on Niri workspaces first.", "dim", "caption", wrap=True))

            def toggled(s, _p, f=f, key=key):
                if getattr(s, "_reverting", False):
                    return
                if not self._niri_switch(f, key, s.get_active()):
                    s._reverting = True
                    s.set_active(not s.get_active())
                    s._reverting = False
            sw.connect("notify::active", toggled)
            row.append(sw)
            rows.append(row)
        card.append(rows)
        body.append(card)

        for top, title, feature in NIRI_SECTIONS:
            if not on.get(feature):
                continue
            fs = [f for f in nf if f.kind != "keybind" and f.key.split(".")[0] == top]
            if fs:
                body.append(self.card(title, fs))
        cards: "OrderedDict[str, list]" = OrderedDict()
        for f in nf:
            if f.kind == "keybind" and on.get(f.group):
                cards.setdefault(niri_bind_card(f), []).append(f)
        for title, fs in cards.items():
            body.append(self.card(f"Keybinds: {title}", fs))
        if not any(on.values()):
            body.append(label("All off: every shell works its own way.", "dim", margin_start=4))
        return sc

    def _niri_switch(self, f: Feature, key: str, value: bool) -> bool:
        """Turn a Niri feature on or off, make Hyprland take it, and bring
        what's on screen along: workspaces back to 1, 2, 3 … when the Niri
        workspaces go, the overview started or stopped."""
        try:
            registry.write(f, value)
        except Exception as e:
            self.toast(f"Not saved: {e}", 5)
            return False
        note = global_layer.apply_live()
        title = next(t for k, t, _s in NIRI_FEATURES if k == key)
        self.toast(f"{title}: {'on' if value else 'off'} in every shell" + (f" ({note})" if note else ""), 3)
        r = self.recipes.get(self.active)

        def follow():
            import subprocess
            from .. import switch as sw
            on = niri.features()
            try:
                if key == "workspaces" and not value and r is not None:
                    sw.flat_workspaces(r)
                if on.get("overview"):
                    subprocess.run(niri.overview_cmd("start"), timeout=10,
                                   env={**os.environ, "SHELLHUB": wallpaper.SHELLHUB})
                else:
                    subprocess.run(["pkill", "-f", f"qs .*-p {paths.COMMON / 'niri-overview'}$"], timeout=5)
            except Exception as e:
                GLib.idle_add(self.toast, f"niri: {e}", 5)
        threading.Thread(target=follow, daemon=True).start()
        self.load(then=self.page_key)
        return True

    # wallpapers and the accent ----------------------------------------------------------

    def _plain_row(self, title: str, sub: str = "") -> tuple[Gtk.Box, Gtk.Box]:
        row = hbox(16, "sh-row")
        text = vbox(2, hexpand=True, valign=Gtk.Align.CENTER)
        text.append(label(title, "sh-row-title", wrap=True))
        if sub:
            text.append(label(sub, "sh-row-sub", wrap=True, lines=3))
        row.append(text)
        return row, text

    def _card_head(self, title: str, sub: str) -> Gtk.Box:
        card = vbox(0, "sh-card")
        head = hbox(8, "sh-card-head")
        col = vbox(2, hexpand=True)
        col.append(label(title, "sh-h3", wrap=True))
        col.append(label(sub, "dim", "caption", wrap=True))
        head.append(col)
        card.append(head)
        return card

    def _set_global(self, key: str, value, msg: str, apply: bool = False) -> bool:
        """A wallpaper or accent value; with `apply`, shown on the active shell now."""
        try:
            global_layer.set_value(key, value)
        except Exception as e:
            self.toast(f"Not saved: {e}", 5)
            return False
        self.toast(msg, 3)
        if apply:
            self._apply_active()
        if key in ("accent", "wallpaper.per_shell", "wallpaper.change", "wallpaper.engine"):
            self.load(then=self.page_key)       # which rows the global layer replaces changed
        return True

    def _apply_active(self):
        rid = self.active

        def work():
            problems = wallpaper.apply(rid, wait=5)
            GLib.idle_add(lambda: self.toast(problems[0] if problems else "Applied to the shell you're using", 4)
                          and False)
        if rid and wallpaper.spec(rid).get("set"):
            threading.Thread(target=work, daemon=True).start()

    def _engine_rows(self, g: dict, rows: Gtk.Box) -> bool:
        """"Drawn by": each shell, or an app that draws the wallpaper in every
        shell (data/wallpaper_engines.toml). True while an app draws it."""
        apps = wallpaper.engines()
        cur = wallpaper.engine(g)
        keys = [wallpaper.SHELLS, *apps]
        row, _t = self._plain_row("Drawn by", "Each shell draws its own, or one app draws it in every "
                                  "shell (videos too). Each shell's picture and the changer wait meanwhile.")
        dd = Gtk.DropDown.new_from_strings(["Each shell"] + [a["title"] for a in apps.values()])
        dd.set_selected(keys.index(cur) if cur else 0)
        dd.set_valign(Gtk.Align.CENTER)

        def picked(d, _p):
            eid = keys[d.get_selected()]
            if eid == (cur or wallpaper.SHELLS):
                return
            if eid != wallpaper.SHELLS and wallpaper.engine_missing(eid):
                self.toast(f"Install {apps[eid]['title']} first (the command is on the card)", 5)
                d.set_selected(keys.index(cur) if cur else 0)
                return

            def work():
                problems = wallpaper.use_engine(eid)
                msg = problems[0] if problems else (f"{apps[eid]['title']} draws the wallpaper in every shell"
                                                    if eid != wallpaper.SHELLS else "Each shell draws its own again")
                GLib.idle_add(lambda: (self.toast(msg, 5), self.load(then=self.page_key)) and False)
            threading.Thread(target=work, daemon=True).start()
        dd.connect("notify::selected", picked)
        row.append(dd)
        rows.append(row)
        for eid, a in apps.items():
            miss = wallpaper.engine_missing(eid)
            if eid != cur and not miss:
                continue
            rows.append(self._sep())
            row, text = self._plain_row(a["title"], f"{a.get('sub', '')}. By {a.get('by', '?')} "
                                        f"({a.get('license', '?')}); its online sources stay off.")
            if miss:
                text.append(label("Not installed. In a terminal: " + a.get("install", ""), "sh-row-sub",
                                  "monospace", wrap=True, selectable=True))
            elif a.get("picker"):
                b = button("Open picker", "sh-btn", "small", valign=Gtk.Align.CENTER)
                b.connect("clicked", lambda *_: [self.toast(x, 4) for x in wallpaper.open_picker()])
                row.append(b)
            rows.append(row)
        rows.append(self._sep())
        return bool(cur)

    def _wallpaper_card(self, g: dict) -> Gtk.Widget:
        w = g["wallpaper"]
        card = self._card_head("Wallpapers", "Each shell shows its own picture after a switch, and the "
                               "changer can give the shell you're using a new one every so often.")
        rows = vbox(0, margin_top=2, margin_bottom=4)
        card.append(rows)
        app_draws = self._engine_rows(g, rows)
        own = []                                # rows that wait while an app draws

        row, _t = self._plain_row("Folder", str(wallpaper.folder(g)).replace(str(paths.HOME), "~", 1) +
                                  f" · {len(wallpaper.pictures(g))} pictures")
        pick = button("Choose…", "sh-btn", "small", valign=Gtk.Align.CENTER)

        def chosen(dlg, res):
            try:
                f = dlg.select_folder_finish(res)
            except GLib.Error:
                return
            if f and f.get_path():
                home = str(paths.HOME)
                path = f.get_path()
                path = "~" + path[len(home):] if path.startswith(home + "/") else path
                if self._set_global("wallpaper.folder", path, "Wallpaper folder saved"):
                    self.go(self.page_key, remember=False)

        def choose(*_):
            d = Gtk.FileDialog(title="Wallpaper folder", modal=True)
            d.set_initial_folder(Gio.File.new_for_path(str(wallpaper.folder(g))))
            d.select_folder(self, None, chosen)
        pick.connect("clicked", choose)
        row.append(pick)
        rows.append(row)

        rows.append(self._sep())
        row, _t = self._plain_row("Each shell its own picture",
                                  "After a switch, show the shell's picture from the list below. "
                                  "Off: each shell keeps whatever it shows.")
        sw = Gtk.Switch(active=w.get("per_shell", True) is not False, valign=Gtk.Align.CENTER)
        sw.connect("notify::active", lambda s, _p: self._set_global(
            "wallpaper.per_shell", s.get_active(),
            "Each shell gets its own picture" if s.get_active() else "Shells keep their own pictures",
            apply=s.get_active()))
        row.append(sw)
        rows.append(row)
        own.append(row)

        rows.append(self._sep())
        modes = [("off", "Off"), ("random", "Random"), ("order", "In order (by name)")]
        row, _t = self._plain_row("Change the picture",
                                  "Gives the shell you're using a new picture from the folder. Shells' own "
                                  "changers stay off (Noctalia's is yours to set).")
        dd = Gtk.DropDown.new_from_strings([m[1] for m in modes])
        cur = w.get("change") if w.get("change") in dict(modes) else "off"
        dd.set_selected([m[0] for m in modes].index(cur))
        dd.set_valign(Gtk.Align.CENTER)

        def mode_changed(d, _p):
            m = modes[d.get_selected()][0]
            if self._set_global("wallpaper.change", m, "Changer off" if m == "off" else
                                f"New picture every {w.get('every_min', 30)} min"):
                if m != "off":
                    wallpaper.start_daemon()
        dd.connect("notify::selected", mode_changed)
        row.append(dd)
        rows.append(row)
        own.append(row)

        rows.append(self._sep())
        row, _t = self._plain_row("Every", "Minutes between pictures.")
        sb = Gtk.SpinButton.new_with_range(1, 1440, 1)
        sb.set_value(float(w.get("every_min") or 30))
        sb.set_valign(Gtk.Align.CENTER)

        def every_changed(s):
            v = int(s.get_value())

            def later():
                self._timers.pop("every_min", None)
                self._set_global("wallpaper.every_min", v, f"Every {v} min")
                return False
            if "every_min" in self._timers:
                GLib.source_remove(self._timers["every_min"])
            self._timers["every_min"] = GLib.timeout_add(700, later)
        sb.connect("value-changed", every_changed)
        row.append(sb)
        rows.append(row)
        own.append(row)
        for r in own:
            r.set_sensitive(not app_draws)
        return card

    def _accent_card(self, g: dict) -> Gtk.Widget:
        data = wallpaper.specs()
        takes = [rid for rid, s in data.items() if s.get("accent")]
        card = self._card_head("Accent color", "One color every shell builds its colors from. Off: each "
                               "shell takes its colors from its wallpaper, as it does by itself.")
        rows = vbox(0, margin_top=2, margin_bottom=4)
        card.append(rows)
        names = ", ".join(sorted(repo_title(r, self.recipes) for r in takes))
        row, _t = self._plain_row("Use one accent color",
                                  f"{len(takes)} of {len(data)} shells can build their colors from it.")
        row.set_tooltip_text(f"Shells that take it: {names}")
        hexc = g.get("accent") or ""
        cb = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False), valign=Gtk.Align.CENTER)
        c = parse_color(hexc or "#7fc8ff")
        if c:
            cb.set_rgba(c)
        sw = Gtk.Switch(active=bool(hexc), valign=Gtk.Align.CENTER)
        cb.set_sensitive(bool(hexc))

        def current_hex() -> str:
            return format_color(cb.get_rgba(), "#000000")

        def toggled(s, _p):
            cb.set_sensitive(s.get_active())
            v = current_hex() if s.get_active() else ""
            self._set_global("accent", v, f"Accent {v}" if v else "Accent off: colors from each wallpaper",
                             apply=True)

        def picked(b, _p):
            if sw.get_active():
                v = current_hex()
                self._set_global("accent", v, f"Accent {v}", apply=True)
        sw.connect("notify::active", toggled)
        cb.connect("notify::rgba", picked)
        row.append(cb)
        row.append(sw)
        rows.append(row)
        r = self.recipes.get(self.active)
        if r and self.active in data and not data[self.active].get("accent"):
            rows.append(self._sep())
            note, _t = self._plain_row(f"{shell_name(r)} keeps its own colors",
                                       data[self.active].get("no_accent", ""))
            rows.append(note)
        return card

    def _pictures_card(self, g: dict) -> Gtk.Widget:
        data = wallpaper.specs()
        card = self._card_head("Each shell's picture", "Picked so no two shells look alike. Change any of "
                               "them; the shell you're using shows its new one at once.")
        rows = vbox(0, margin_top=2, margin_bottom=4)
        card.append(rows)
        shells = sorted((r for r in self.recipes.values() if r.switchable and r.id in data),
                        key=lambda r: shell_name(r).lower())
        thumbs = []
        for i, r in enumerate(shells):
            if i:
                rows.append(self._sep())
            s = data[r.id]
            name = g["shell_wallpapers"].get(r.id, "")
            row = hbox(14, "sh-row")
            pic = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, width_request=96, height_request=54,
                              can_shrink=True, valign=Gtk.Align.CENTER)
            pic.add_css_class("sh-thumb")
            frame = Gtk.Frame(child=pic, valign=Gtk.Align.CENTER)
            row.append(frame)
            text = vbox(2, hexpand=True, valign=Gtk.Align.CENTER)
            text.append(label(shell_name(r) + ("  · active" if r.id == self.active else ""), "sh-row-title"))
            if s.get("set"):
                text.append(label(os.path.basename(name) or "—", "sh-row-sub", ellipsize=True))
                path = (wallpaper.folder(g) / name) if name else None
                if path and path.is_file():
                    thumbs.append((pic, path))
            else:
                text.append(label(s.get("none", ""), "sh-row-sub", wrap=True, lines=3))
            row.append(text)
            if s.get("set"):
                b = button("Change…", "sh-btn", "small", valign=Gtk.Align.CENTER)
                b.connect("clicked", lambda *_a, rid=r.id: self._pick_picture(rid, g))
                row.append(b)
            rows.append(row)
        self._load_thumbs(thumbs)
        return card

    def _load_thumbs(self, items: list):
        def work():
            tw, th = 192, 108
            for pic, path in items:
                try:
                    # scaled to cover tw x th, then the middle cut out: every thumb the same size
                    _fmt, w, h = GdkPixbuf.Pixbuf.get_file_info(str(path))
                    if not w or not h:
                        continue
                    if w * th > h * tw:
                        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), -1, th, True)
                    else:
                        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), tw, -1, True)
                    x, y = max(0, (pb.get_width() - tw) // 2), max(0, (pb.get_height() - th) // 2)
                    pb = pb.new_subpixbuf(x, y, min(tw, pb.get_width()), min(th, pb.get_height()))
                except (GLib.Error, TypeError):
                    continue
                GLib.idle_add(lambda p=pic, b=pb: p.set_paintable(Gdk.Texture.new_for_pixbuf(b)) and False)
        threading.Thread(target=work, daemon=True).start()

    def _pick_picture(self, rid: str, g: dict):
        flt = Gtk.FileFilter(name="Pictures")
        for ext in wallpaper.IMAGE_EXT:
            flt.add_suffix(ext.lstrip("."))
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(flt)
        d = Gtk.FileDialog(title=f"Picture for {repo_title(rid, self.recipes)}", modal=True, filters=store)
        d.set_initial_folder(Gio.File.new_for_path(str(wallpaper.folder(g))))

        def done(dlg, res):
            try:
                f = dlg.open_finish(res)
            except GLib.Error:
                return
            if not f or not f.get_path():
                return
            name = wallpaper.stored_name(f.get_path(), g)
            if self._set_global(f"shell_wallpapers.{rid}", name, f"{repo_title(rid, self.recipes)}: "
                                f"{os.path.basename(name)}", apply=rid == self.active):
                self.go(self.page_key, remember=False)
        d.open(self, None, done)

    def _remove_btn(self, tip: str, cb) -> Gtk.Widget:
        b = button("", "sh-icon-btn", icon="user-trash-symbolic", tooltip_text=tip, valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: cb())
        return b

    def _global_hypr_row(self, f: Feature) -> Gtk.Widget:
        row = self.row(f)
        name = f.locator["name"]
        title = row.get_first_child().get_first_child()
        title.set_tooltip_text(name)
        row.append(self._remove_btn("Remove: each shell uses its own value again", lambda: self._global_do(
            lambda: global_layer.remove_hypr(name), f"{f.title}: back to each shell's own")))
        return row

    def key_users(self, mods: str, key: str) -> list[tuple[str, str]]:
        """(profile id, what the key does there) for each shell that binds it."""
        c = registry.combo(mods, key)
        out = []
        for rid, bl in sorted(self.shell_binds.items()):
            for b in bl:
                if not b.get("submap") and registry.combo(b.get("mods", ""), b.get("key", "")) == c:
                    out.append((rid, profile_binds.title(b)))
                    break
        return out

    def users_text(self, users: list) -> str:
        if not users:
            return "No shell uses these keys"
        names = [repo_title(rid, self.recipes) for rid, _t in users]
        shown = ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")
        return f"Replaces the shell's own key in {shown}"

    def _global_bind_row(self, f: Feature) -> Gtk.Widget:
        i = f.locator["index"]
        row = hbox(16, "sh-row")
        row.add_css_class("click")
        text = vbox(2, hexpand=True, valign=Gtk.Align.CENTER)
        text.append(label(f.title, "sh-row-title", wrap=True))
        users = self.key_users(f.value.get("mods", ""), f.value.get("key", ""))
        sub = " · ".join(x for x in (f.subtitle if f.subtitle != f.title else "", self.users_text(users)) if x)
        s = label(sub, "sh-row-sub", wrap=True, lines=2)
        if users:
            s.set_tooltip_text("\n".join(f"{repo_title(r, self.recipes)}: {t}" for r, t in users))
        text.append(s)
        row.append(text)
        row.append(keycaps(f.value))

        def edit(*_):
            GlobalBindDialog(self, i).present(self)
        btn = button("", "sh-icon-btn", icon="document-edit-symbolic", tooltip_text="Change",
                     valign=Gtk.Align.CENTER)
        btn.connect("clicked", edit)
        row.append(btn)
        row.append(self._remove_btn("Remove: each shell uses its own keys again", lambda: self._global_do(
            lambda: global_layer.remove_bind(i), f"{f.title}: removed from every shell")))
        click = Gtk.GestureClick()
        click.connect("released", edit)
        row.add_controller(click)
        return row

    def _global_do(self, change, msg: str) -> bool:
        """Change the global layer, make Hyprland take it, read everything again."""
        try:
            change()
        except Exception as e:
            self.toast(f"Not saved: {e}", 5)
            return False
        note = global_layer.apply_live()
        self.toast(msg + (f" ({note})" if note else ""), 3)
        self.load(then=self.page_key)
        return True

    def keys_page(self) -> Gtk.Widget:
        feats = [f for f in self.view_feats() if f.kind == "keybind"]
        r = self.recipes.get(self.viewing)
        filt = Gtk.SearchEntry(placeholder_text="Find a keybind or key", width_request=260)
        sc, body = self.page("Keybinds", f"Click a keybind to change it. {shell_name(r) if r else ''}".strip(), filt)
        if (ban := self.viewing_banner()):
            body.append(ban)
        if not feats:
            body.append(self.empty("input-keyboard-symbolic", "No keybinds here",
                                   "This shell keeps its keys somewhere Shell Hub can't read yet."))
            return sc
        groups: "OrderedDict[str, list]" = OrderedDict()
        own_first = sorted(feats, key=lambda f: (f.group in GROUP_LABELS, ))
        for f in own_first:
            groups.setdefault(GROUP_LABELS.get(f.group, f.group or "Keybinds"), []).append(f)
        chips = hbox(6)
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=12,
                           column_spacing=6, row_spacing=6)
        body.append(flow)
        cards = vbox(16)
        body.append(cards)
        state = {"group": "All", "text": ""}

        def render():
            clear(cards)
            text = state["text"].lower()
            shown = 0
            for g, fs in groups.items():
                if state["group"] not in ("All", g):
                    continue
                sel = [f for f in fs if not text or f.matches(text)]
                if not sel:
                    continue
                shown += len(sel)
                cards.append(self.card(g, sel, rows_shown=99 if (text or state["group"] != "All") else 8))
            if not shown:
                cards.append(label("No keybinds match.", "dim"))
        first = None
        for g in ["All"] + list(groups):
            c = Gtk.ToggleButton(label=g)
            c.add_css_class("sh-chip")
            if first is None:
                first = c
                c.set_active(True)
            else:
                c.set_group(first)

            def on(btn, g=g):
                if btn.get_active():
                    state["group"] = g
                    render()
            c.connect("toggled", on)
            flow.append(c)

        def typed(e):
            state["text"] = e.get_text().strip()
            render()
        filt.connect("search-changed", typed)
        render()
        return sc

    def topic_page(self, section: str) -> Gtk.Widget:
        text, icon, _tint = TOPICS.get(section, (section, "view-more-symbolic", "slate"))
        r = self.recipes.get(self.viewing)
        feats = self.topic_feats(section)
        sc, body = self.page(text, f"{shell_name(r)}" + (" and what every shell shares" if
                                                          any(f.repo == "common" for f in feats) else "") if r else "")
        if (ban := self.viewing_banner()):
            body.append(ban)
        if not feats:
            body.append(self.empty(icon, "Nothing to change here",
                                   "This shell has no options for this topic that Shell Hub can read."))
            return sc
        for g, fs in self.grouped(feats):
            body.append(self.card(g, fs))
        return sc

    def grouped(self, feats: list[Feature]) -> list:
        """Cards for a topic: the shell's own options first, then shared ones."""
        rank = {self.viewing: 0, "noctalia": 1, "common": 2, "shell-hub": 3}
        groups: "OrderedDict[tuple, list]" = OrderedDict()
        for f in sorted(feats, key=lambda f: rank.get(f.repo, 1)):
            g = GROUP_LABELS.get(f.group, f.group) or "Options"
            src = "" if f.repo == self.viewing else repo_title(f.repo, self.recipes)
            groups.setdefault((g, src), []).append(f)
        return [((g, src), fs) for (g, src), fs in groups.items()]

    def search_page(self, text: str) -> Gtk.Widget:
        r = self.recipes.get(self.viewing)
        every = Gtk.CheckButton(label="All shells")
        sc, body = self.page("Search", f"“{text}” in {shell_name(r) if r else 'your shell'}", every)
        results = vbox(16)
        body.append(results)

        def render():
            clear(results)
            pool = self.feats if every.get_active() else self.view_feats()
            hits = [f for f in pool if f.matches(text)]
            if not hits:
                results.append(self.empty("system-search-symbolic", "No matches",
                                          "Try another word, or tick “All shells”."))
                return
            if len(hits) > SEARCH_MAX:
                results.append(label(f"{len(hits)} results, the first {SEARCH_MAX} shown", "dim"))
            by = OrderedDict()
            order = {s: i for i, s in enumerate(list(TOPICS) + ["Keybinds", "Daemons"])}
            for f in sorted(hits[:SEARCH_MAX], key=lambda f: order.get(f.section, 99)):
                topic = "Keybinds" if f.kind == "keybind" else TOPICS.get(f.section, (f.section,))[0]
                src = repo_title(f.repo, self.recipes) if (every.get_active() or f.repo != self.viewing) else ""
                by.setdefault((topic, src), []).append(f)
            for key, fs in by.items():
                results.append(self.card(key, fs, rows_shown=99))
        every.connect("toggled", lambda *_: render())
        render()
        return sc

    def about_page(self) -> Gtk.Widget:
        from .. import switch as sw
        st = sw.read_state()
        reload_btn = button("Read everything again", "sh-btn", icon="view-refresh-symbolic", cb=lambda: self.load())
        sc, body = self.page("About & logs", "What Shell Hub did last, and anything it couldn't read.", reload_btn)
        info = vbox(0, "sh-card")
        r = self.recipes.get(st.get("active"))
        for i, (k, v) in enumerate((("Active shell", shell_name(r) if r else "None"),
                                    ("Switched", st.get("switched", "—")),
                                    ("Options found", f"{len(self.feats)} in {len(self.recipes)} recipes"),
                                    ("Config folder", str(paths.ROOT).replace(str(paths.HOME), "~")))):
            if i:
                info.append(self._sep())
            row = hbox(12, "sh-row")
            row.append(label(k, "sh-row-title", hexpand=True))
            row.append(label(v, "dim", selectable=True))
            info.append(row)
        body.append(info)

        body.append(self.section_title("Switch log", "The last lines of ~/.config/shell-hub/switch.log."))
        self.logview = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                    top_margin=12, bottom_margin=12, left_margin=16, right_margin=16)
        self.logview.add_css_class("sh-log")
        try:
            tail = paths.LOG.read_text().splitlines()[-40:]
        except FileNotFoundError:
            tail = []
        buf = self.logview.get_buffer()
        buf.set_text("\n".join(tail))
        GLib.idle_add(lambda: self.logview.scroll_to_mark(buf.get_insert(), 0, False, 0, 1) and False)
        buf.place_cursor(buf.get_end_iter())
        lsc = Gtk.ScrolledWindow(min_content_height=220, max_content_height=360, propagate_natural_height=True)
        lsc.set_child(self.logview)
        frame = vbox(0, "sh-card")
        frame.set_overflow(Gtk.Overflow.HIDDEN)
        frame.append(lsc)
        body.append(frame)

        if self.problems:
            body.append(self.section_title("Couldn't read", "These settings files are there but couldn't be "
                                           "read, so their options are missing."))
            card = vbox(0, "sh-card")
            for i, p in enumerate(self.problems):
                if i:
                    card.append(self._sep())
                row = hbox(12, "sh-row")
                row.append(Gtk.Image(icon_name="dialog-warning-symbolic"))
                row.append(label(p, wrap=True, hexpand=True, selectable=True))
                card.append(row)
            body.append(card)
        if self.not_yet:
            body.append(self.section_title(
                "Not created yet",
                "These shells write their settings the first time they run. Switch to one once and its "
                "options show up here."))
            card = vbox(0, "sh-card")
            by = OrderedDict()
            for repo, what in self.not_yet:
                by.setdefault(repo, []).append(what)
            for i, (repo, whats) in enumerate(by.items()):
                if i:
                    card.append(self._sep())
                row = hbox(12, "sh-row")
                row.append(label(repo_title(repo, self.recipes), "sh-row-title", width_chars=16))
                row.append(label(", ".join(Path(w.split(" ")[0]).name for w in whats), "dim",
                                 hexpand=True, wrap=True))
                card.append(row)
            body.append(card)
        return sc

    def empty(self, icon, title, sub) -> Gtk.Widget:
        box = vbox(8, "sh-empty", halign=Gtk.Align.CENTER)
        box.append(icon_tile(icon, "slate"))
        box.append(label(title, "sh-h2", xalign=0.5))
        box.append(label(sub, "dim", xalign=0.5, wrap=True, max_width_chars=50))
        return box

    # cards and rows --------------------------------------------------------------

    def _sep(self) -> Gtk.Widget:
        s = Gtk.Box()
        s.add_css_class("sh-sep")
        return s

    def card(self, title, feats: list[Feature], rows_shown: int = ROWS_SHOWN) -> Gtk.Widget:
        """A card of option rows; long ones show the first few and a
        "Show N more" button (the rest are built when asked for)."""
        card = vbox(0, "sh-card")
        src = ""
        if isinstance(title, tuple):
            title, src = title
        if title or src:
            hdr = hbox(8, "sh-card-head")
            hdr.append(label(GLib.markup_escape_text(title or "") and (title or ""), "sh-h3",
                             hexpand=True, wrap=True))
            if src:
                hdr.append(badge(src))
            card.append(hdr)
        rows = vbox(0, margin_top=2 if (title or src) else 4, margin_bottom=4)
        card.append(rows)
        first = feats[:rows_shown]
        rest = feats[rows_shown:]
        for i, f in enumerate(first):
            if i:
                rows.append(self._sep())
            rows.append(self.row(f))
        if rest:
            more = button(f"Show {len(rest)} more", "sh-more", halign=Gtk.Align.START)

            def expand(*_):
                card.remove(more)
                for f in rest:
                    rows.append(self._sep())
                    rows.append(self.row(f))
            more.connect("clicked", expand)
            card.append(more)
        return card

    def row(self, f: Feature) -> Gtk.Widget:
        row = hbox(16, "sh-row")
        text = vbox(2, hexpand=True, valign=Gtk.Align.CENTER)
        title = label(f.title, "sh-row-title", wrap=True)
        if f.kind == "keybind" and isinstance(f.value, dict) and f.value.get("disabled"):
            title.add_css_class("dim")
        text.append(title)
        technical = f.kind == "keybind" and re.match(r"^[a-z0-9_.:]+(\s|$)", f.subtitle or "")
        if f.subtitle and not technical:
            sub = label(f.subtitle, "sh-row-sub", lines=2, wrap=True)
            if len(f.subtitle) > 110:
                sub.set_tooltip_text(f.subtitle)
            text.append(sub)
        if f.overridden:
            row.add_css_class("sh-overridden")
            text.append(label(f"Overridden globally · {f.overridden}", "sh-over-note", wrap=True))
        row.append(text)
        if f.readonly:
            row.set_tooltip_text(f.reason or "read-only")
        elif f.source:
            title.set_tooltip_text(f"{f.key}  ·  {str(f.source).replace(str(paths.HOME), '~')}")
        builder = {"toggle": self._toggle_ctl, "number": self._number_ctl, "choice": self._choice_ctl,
                   "keybind": self._keybind_ctl, "color": self._color_ctl,
                   "list": self._list_ctl}.get(f.kind, self._value_ctl)
        builder(f, row)
        return row

    def _readonly(self, f, row, text=None):
        val = text if text is not None else ("" if f.value is None else str(f.value))
        if val:
            row.append(label(val, "dim", ellipsize=True, max_width_chars=32, valign=Gtk.Align.CENTER))
        row.append(Gtk.Image(icon_name="changes-prevent-symbolic", tooltip_text=f.reason or "read-only",
                             valign=Gtk.Align.CENTER))

    def _toggle_ctl(self, f, row):
        if f.readonly:
            return self._readonly(f, row, "On" if f.value else "Off")
        s = Gtk.Switch(active=bool(f.value), valign=Gtk.Align.CENTER)

        def changed(sw_, _p):
            if getattr(sw_, "_reverting", False):
                return
            if not self.apply(f, sw_.get_active()):
                sw_._reverting = True
                sw_.set_active(bool(f.value))
                sw_._reverting = False
        s.connect("notify::active", changed)
        row.append(s)

    def _number_ctl(self, f, row):
        if f.readonly:
            return self._readonly(f, row)
        lo = f.min if f.min is not None else -1000000
        hi = f.max if f.max is not None else 1000000
        cur = float(f.value or 0)
        # a value outside the declared range is shown as it is, not clamped
        # (a clamped display would be written back on the first nudge)
        lo, hi = min(lo, cur), max(hi, cur)
        step = f.step or (1 if not f.digits else 0.05)
        sb = Gtk.SpinButton.new_with_range(lo, hi, step)
        sb.set_digits(f.digits or 0)
        sb.set_value(cur)
        sb.set_valign(Gtk.Align.CENTER)
        sb.set_width_chars(6)

        def changed(s):
            if getattr(s, "_reverting", False):
                return
            v = s.get_value()
            v = round(v) if not f.digits else round(v, f.digits)

            def later():
                self._timers.pop(f.id, None)
                if not same_number(v, f.value, f.digits) and not self.apply(f, v):
                    s._reverting = True
                    s.set_value(float(f.value))
                    s._reverting = False
                return False
            if f.id in self._timers:
                GLib.source_remove(self._timers[f.id])
            self._timers[f.id] = GLib.timeout_add(700, later)
        sb.connect("value-changed", changed)
        row.append(sb)

    def _choice_ctl(self, f, row):
        choices = [str(c) for c in f.choices]
        if str(f.value) not in choices:
            choices.insert(0, str(f.value))
        if f.readonly:
            return self._readonly(f, row)
        dd = Gtk.DropDown.new_from_strings(choices)
        dd.set_selected(choices.index(str(f.value)))
        dd.set_valign(Gtk.Align.CENTER)

        def changed(d, _p):
            if getattr(d, "_reverting", False):
                return
            v = choices[d.get_selected()]
            if v != str(f.value) and not self.apply(f, v):
                d._reverting = True
                d.set_selected(choices.index(str(f.value)))
                d._reverting = False
        dd.connect("notify::selected", changed)
        row.append(dd)

    def _value_ctl(self, f, row):
        if f.readonly:
            return self._readonly(f, row)
        entry = Gtk.Entry(text=str(f.value if f.value is not None else ""), valign=Gtk.Align.CENTER,
                          width_chars=18, max_width_chars=34)
        ok = button("", "sh-icon-btn", icon="object-select-symbolic", tooltip_text="Save (Enter)",
                    valign=Gtk.Align.CENTER, visible=False)

        def edited(*_):
            ok.set_visible(entry.get_text() != str(f.value))

        def commit(*_):
            if entry.get_text() == str(f.value):
                return
            if not self.apply(f, entry.get_text()):
                entry.set_text(str(f.value))
            ok.set_visible(False)
        entry.connect("changed", edited)
        entry.connect("activate", commit)
        ok.connect("clicked", commit)
        row.append(entry)
        row.append(ok)

    def _color_ctl(self, f, row):
        lab = label(str(f.value), "dim", valign=Gtk.Align.CENTER)
        lab.add_css_class("monospace")
        row.append(lab)
        btn = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=True), valign=Gtk.Align.CENTER)
        c = parse_color(str(f.value))
        if c:
            btn.set_rgba(c)
        btn.set_sensitive(not f.readonly and c is not None)
        row.append(btn)

        def changed(b, _p):
            if getattr(b, "_reverting", False):
                return
            v = format_color(b.get_rgba(), str(f.value))
            if v == f.value:
                return
            if self.apply(f, v):
                lab.set_label(v)
            else:
                b._reverting = True
                b.set_rgba(parse_color(str(f.value)))
                b._reverting = False
        btn.connect("notify::rgba", changed)

    def _list_ctl(self, f, row):
        if f.readonly or not isinstance(f.value, list):
            return self._readonly(f, row) if f.readonly else self._value_ctl(f, row)
        n = len(f.value)
        b = button(f"{n} item{'s' if n != 1 else ''}" if n else "Empty", "sh-btn", "small",
                   valign=Gtk.Align.CENTER, tooltip_text=registry.list_label(f.value))

        def saved():
            k = len(f.value)
            b.set_label(f"{k} item{'s' if k != 1 else ''}" if k else "Empty")
            b.set_tooltip_text(registry.list_label(f.value))
        b.connect("clicked", lambda *_: ListDialog(self, f, saved).present(self))
        row.append(b)

    def _keybind_ctl(self, f, row):
        holder = hbox(0, valign=Gtk.Align.CENTER)
        holder.append(keycaps(f.value))
        row.append(holder)
        if f.readonly:
            row.append(Gtk.Image(icon_name="changes-prevent-symbolic", tooltip_text=f.reason,
                                 valign=Gtk.Align.CENTER))
            return
        btn = button("", "sh-icon-btn", icon="document-edit-symbolic", tooltip_text="Change",
                     valign=Gtk.Align.CENTER)
        row.append(btn)
        row.add_css_class("click")

        def done(v, force=False) -> bool:
            if self.apply(f, v, force=force):
                clear(holder)
                holder.append(keycaps(f.value))
                return True
            return False

        def open_dialog(*_):
            KeybindDialog(self, f, done).present(self)
        btn.connect("clicked", open_dialog)
        click = Gtk.GestureClick()
        click.connect("released", lambda *_: open_dialog())
        row.add_controller(click)

    # applying --------------------------------------------------------------------

    def apply(self, f: Feature, value, force: bool = False) -> bool:
        try:
            msg = registry.write(f, value, feats=self.feats, force=force)
        except Exception as e:
            self.toast(f"Not saved: {e}", 5)
            return False
        if f.adapter == "daemons":
            self._daemons_follow()
        if f.repo == "niri":
            # common/niri_options.lua: nothing watches it, so reload here
            note = global_layer.apply_live()
            msg += f" in every shell ({note})" if note else " in every shell"
        self.toast(msg)
        return True

    def _daemons_follow(self):
        """Start or stop fallbacks right away to match the toggle."""
        if self._switching:
            return          # the switch runs ensure_daemons itself, with the new setting

        def work():
            try:
                follow_daemons()
            except Exception as e:
                GLib.idle_add(self.toast, f"daemons: {e}", 5)
        threading.Thread(target=work, daemon=True).start()

    def toast(self, msg: str, timeout: int = 2):
        t = Adw.Toast(title=GLib.markup_escape_text(msg), timeout=timeout)
        self.toasts.add_toast(t)
        return False

    # switching -------------------------------------------------------------------

    def confirm_switch(self, r):
        if self._switching:
            self.toast("A switch is already running")
            return
        d = Adw.AlertDialog(heading=f"Switch to {shell_name(r)}?",
                            body="The running shell stops, its config is swapped out and Hyprland reloads. "
                                 "Open windows stay open.")
        d.add_response("cancel", "Cancel")
        d.add_response("switch", "Switch")
        d.set_response_appearance("switch", Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response("switch")
        d.connect("response", lambda _d, resp: resp == "switch" and self.run_switch(r))
        d.present(self)

    def run_switch(self, r):
        from .. import switch as sw
        self._switching = True
        self.switch_label.set_label(f"Switching to {shell_name(r)} …")
        self.switch_bar.set_reveal_child(True)
        start = paths.LOG.stat().st_size if paths.LOG.exists() else 0

        def poll():
            try:
                with open(paths.LOG) as fh:
                    fh.seek(start)
                    lines = [ln for ln in fh.read().splitlines() if ln.strip()]
                if lines:
                    self.switch_label.set_label(lines[-1].split("  ", 1)[-1].strip()[:160])
            except FileNotFoundError:
                pass
            return self._switching

        def work():
            err = None
            try:
                sw.switch(r.id)
            except BaseException as e:  # switch raises SystemExit for "not staged"
                err = str(e) or e.__class__.__name__
            GLib.idle_add(done, err)

        def done(err):
            self._switching = False
            self.switch_bar.set_reveal_child(False)
            if err:
                self.toast(f"Switch failed: {err}", 8)
                self.load(("about", None))
            else:
                self.toast(f"Switched to {shell_name(r)}")
                self.viewing = r.id
                self.load(("home", None))
            return False

        GLib.timeout_add(300, poll)
        threading.Thread(target=work, daemon=True).start()


class SettingsApp(Adw.Application):
    def __init__(self, app_id: str = APP_ID):
        super().__init__(application_id=app_id)

    def do_activate(self):
        win = self.get_active_window()
        if not win:
            Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
            prov = Gtk.CssProvider()
            prov.load_from_string(CSS)
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            win = SettingsWindow(self)
        win.present()


def main(argv=None) -> int:
    return SettingsApp().run(argv if argv is not None else sys.argv[:1])


if __name__ == "__main__":
    sys.exit(main())
