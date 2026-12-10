"""shell-hub installer: a libadwaita wizard.

    Welcome -> Shells -> Add-ons & apps -> Review -> Install -> Done
    --uninstall:  Remove -> Install(progress) -> Done
    --dry-run:    every command is shown in the log instead of run

All decisions about *what* to run live in shellhub.installer_plan (pure,
tested); running is shellhub.gui.runner. This file is only the UI.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango  # noqa: E402

from .. import distro  # noqa: E402
from .. import installer_plan as ip  # noqa: E402
from .. import paths, recipe  # noqa: E402
from . import runner as runner_mod  # noqa: E402

APP_ID = "dev.shellhub.Installer"
GROUP_TITLES = {"shell": ("Desktop shells", "Complete shells: bar, launcher, notifications and more"),
                "rice": ("Rices", "Themed Hyprland setups built on a shell or plain Hyprland"),
                "profile": ("Profiles", "Ready-made combinations")}
CSS = """
.badge { border-radius: 99px; padding: 1px 8px; border: 1px solid currentColor; font-size: smaller; font-weight: 600; }
.thumb { border-radius: 6px; }
.log { font-family: monospace; font-size: smaller; }
"""
STATUS_STYLE = {"draft": "warning", "staged": "accent", "tested": "success"}


# ------------------------------------------------------------ small helpers

def row(title: str, subtitle: str = "", cls=Adw.ActionRow, lines: int = 2) -> Adw.ActionRow:
    r = cls()
    r.set_use_markup(False)
    r.set_title(title)
    if subtitle:
        r.set_subtitle(subtitle)
    if hasattr(r, "set_subtitle_lines"):
        r.set_subtitle_lines(lines)
    return r


def badge(text: str, style: str = "dim-label") -> Gtk.Label:
    lab = Gtk.Label(label=text, valign=Gtk.Align.CENTER)
    lab.add_css_class("badge")
    lab.add_css_class(style)
    return lab


def thumb(rid: str) -> Gtk.Widget:
    """A 96x54 screenshot (cropped to fill) or a placeholder icon."""
    w, h = 96, 54
    shot = ip.screenshot(rid)
    pb = None
    if shot:
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file(str(shot))
        except GLib.Error:
            pb = None
    if pb:
        area = Gtk.DrawingArea(content_width=w, content_height=h)
        cache = {}

        def draw(widget, cr, aw, ah):
            sf = widget.get_scale_factor()
            key = (aw, ah, sf)
            if key not in cache:
                s = max(aw * sf / pb.get_width(), ah * sf / pb.get_height())
                cache.clear()
                cache[key] = pb.scale_simple(max(1, round(pb.get_width() * s)),
                                             max(1, round(pb.get_height() * s)),
                                             GdkPixbuf.InterpType.BILINEAR)
            img = cache[key]
            cr.scale(1 / sf, 1 / sf)
            Gdk.cairo_set_source_pixbuf(cr, img, (aw * sf - img.get_width()) / 2,
                                        (ah * sf - img.get_height()) / 2)
            cr.paint()
        area.set_draw_func(draw)
        child = area
    else:
        child = Gtk.Image.new_from_icon_name("image-x-generic-symbolic")
        child.set_pixel_size(22)
        child.add_css_class("dim-label")
    frame = Gtk.Frame(child=child, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
    frame.set_size_request(w, h)
    frame.set_overflow(Gtk.Overflow.HIDDEN)
    frame.add_css_class("thumb")
    frame.set_margin_top(6)
    frame.set_margin_bottom(6)
    return frame


def page(title: str, content: Gtk.Widget, *, bottom: Gtk.Widget | None = None,
         subtitle: str = "", header_end: Gtk.Widget | None = None,
         title_widget: Gtk.Widget | None = None) -> Adw.NavigationPage:
    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()
    hb.set_title_widget(title_widget or Adw.WindowTitle(title=title, subtitle=subtitle))
    if header_end:
        hb.pack_end(header_end)
    tv.add_top_bar(hb)
    tv.set_content(content)
    if bottom:
        tv.add_bottom_bar(bottom)
    return Adw.NavigationPage.new(tv, title)


def bottom_bar(*widgets: Gtk.Widget, start: Gtk.Widget | None = None) -> Gtk.Widget:
    box = Gtk.Box(spacing=12, margin_top=10, margin_bottom=10, margin_start=16, margin_end=16)
    if start:
        box.append(start)
    spacer = Gtk.Box(hexpand=True)
    box.append(spacer)
    for w in widgets:
        box.append(w)
    return box


def button(label: str, style: str | None = "suggested-action", cb=None) -> Gtk.Button:
    b = Gtk.Button(label=label)
    b.add_css_class("pill")
    if style:
        b.add_css_class(style)
    if cb:
        b.connect("clicked", lambda *_: cb())
    return b


def copy_text(widget: Gtk.Widget, text: str):
    widget.get_clipboard().set_content(Gdk.ContentProvider.new_for_value(text))


def text_view(text: str = "") -> tuple[Gtk.ScrolledWindow, Gtk.TextView]:
    tv = Gtk.TextView(editable=False, cursor_visible=False, monospace=True,
                      wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=8, bottom_margin=8,
                      left_margin=10, right_margin=10)
    tv.add_css_class("log")
    tv.get_buffer().set_text(text)
    sw = Gtk.ScrolledWindow(child=tv, vexpand=True)
    return sw, tv


def shell_hub_cmd(*args: str) -> list[str]:
    return [str(paths.PROJECT / "bin" / "shell-hub"), *args]


# ------------------------------------------------------------ window

class InstallerWindow(Adw.ApplicationWindow):
    def __init__(self, app, *, dry_run: bool, uninstall: bool):
        super().__init__(application=app, title="Shell Hub installer")
        self.set_default_size(860, 720)
        self.dry = dry_run
        self.toasts = Adw.ToastOverlay()
        self.nav = Adw.NavigationView()
        self.toasts.set_child(self.nav)
        self.set_content(self.toasts)
        self.selected: set[str] = set()
        self.extras_on: set[str] = set()
        self.checks: dict[str, list[Gtk.CheckButton]] = {}
        self.plan: ip.Plan | None = None
        self.script: Path | None = None
        self.cancel_file: Path | None = None
        self.runner: runner_mod.Runner | None = None
        self._have: set[str] | None = None
        # closing mid-run would end this process: the user steps' output pipe
        # and the root script's stdout close under them (a dnf transaction
        # killed half-way, a record never written)
        self.connect("close-request", self._on_close_request)
        if uninstall:
            self.nav.add(self._uninstall_page())
        else:
            self.recipes = {r.id: r for r in recipe.all_recipes()}
            self.cat = ip.catalog(list(self.recipes.values()))
            self.extras = ip.extras_for(ip.load_extras())
            self.policy = ip.load_policy()
            self.extras_on = {e["id"] for e in self.extras if e.get("default")}
            from .. import gpu
            self.gpus = gpu.vendors()                       # data/gpu_env.toml
            self.gpus_found = gpu.detect(table=self.gpus)
            chosen = gpu.chosen()
            # a saved choice no longer in the table would make `shell-hub gpu` fail
            self.gpu = ((chosen if chosen in self.gpus else None) or gpu.suggested(self.gpus_found)
                        or next(iter(self.gpus), ""))
            self.nav.add(self._welcome_page())

    def toast(self, msg: str):
        self.toasts.add_toast(Adw.Toast.new(msg))

    def _on_close_request(self, _win) -> bool:
        if self.runner and self.runner.running():
            self.toast("Still running: wait until it finishes (Cancel stops it after the current step)")
            return True                 # keep the window
        return False

    @property
    def sub(self) -> str:
        return "Dry run: nothing is changed" if self.dry else ""

    # ---------------------------------------------------- welcome
    def _welcome_page(self):
        sp = Adw.StatusPage(icon_name="preferences-desktop-appearance-symbolic",
                            title="Welcome to Shell Hub")
        sp.set_description("Install as many Hyprland desktop shells as you like and switch "
                           "between them without logging out.")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        grp = Adw.PreferencesGroup()
        for icon, t, s in [
            ("view-grid-symbolic", "Pick shells, add-ons and apps",
             "Each one is fetched from its author at a pinned version, with the "
             "fixes for your distribution applied."),
            ("security-high-symbolic", "Nothing of yours is deleted",
             "When a shell takes over a folder in ~/.config, what was there moves to "
             "~/.config/shell-hub/base and comes back when you switch away."),
            ("dialog-password-symbolic", "One password prompt",
             "Repositories and packages are installed by one script you can read first."),
            ("edit-undo-symbolic", "Easy to undo",
             "Run the installer with --uninstall to remove shells and the packages it added."),
        ]:
            r = row(t, s, lines=3)
            r.add_prefix(Gtk.Image.new_from_icon_name(icon))
            grp.add(r)
        box.append(grp)
        if self.dry:
            b = badge("Dry run: commands are shown, not run", "accent")
            b.set_halign(Gtk.Align.CENTER)
            box.append(b)
        start = button("Get Started", cb=lambda: self.nav.push(self._shells_page()))
        start.set_halign(Gtk.Align.CENTER)
        box.append(start)
        clamp = Adw.Clamp(child=box, maximum_size=560)
        sp.set_child(clamp)
        return page("Welcome", Gtk.ScrolledWindow(child=sp), subtitle=self.sub)

    # ---------------------------------------------------- shells
    def _check(self, rid: str) -> Gtk.CheckButton:
        cb = Gtk.CheckButton(valign=Gtk.Align.CENTER, active=rid in self.selected)
        cb.connect("toggled", self._on_check, rid)
        self.checks.setdefault(rid, []).append(cb)
        return cb

    def _on_check(self, cb, rid):
        if cb.get_active():
            self.selected.add(rid)
        else:
            self.selected.discard(rid)
        for other in self.checks.get(rid, []):
            if other is not cb and other.get_active() != cb.get_active():
                other.set_active(cb.get_active())
        self._update_count()

    def _update_count(self):
        if hasattr(self, "count_label"):
            n = len([r for r in self.selected if self.recipes[r].group in ip.SWITCHABLE])
            self.count_label.set_label(f"{n} selected" if n else "Nothing selected")
            self.next_shells.set_sensitive(True)

    def _suffixes(self, r) -> list[Gtk.Widget]:
        out = []
        if ip.in_store(r.id):
            out.append(badge("installed", "dim-label"))
        st = ip.status(r)
        out.append(badge(st, STATUS_STYLE[st]))
        return out

    def _recipe_subtitle(self, r) -> str:
        bits = [r.data.get("description", "")]
        meta = " · ".join(x for x in (r.data.get("toolkit", ""), r.data.get("license", "") or "no license",
                                     r.data.get("upstream", "")) if x)
        return "\n".join(b for b in bits + [meta] if b)

    def _shells_page(self):
        self.checks.clear()
        self.filter_rows: list[tuple] = []   # (recipe, row, parent_entry_or_None, group_widget)
        pp = Adw.PreferencesPage()
        sw = self.cat["switchable"]
        if not sw:
            st = Adw.StatusPage(icon_name="system-search-symbolic", title="No recipes yet",
                                description=f"No shell recipes were found in {paths.RECIPES}.")
            content = st
        else:
            self.groups = []
            for g, entries in sw.items():
                t, d = GROUP_TITLES.get(g, (g.title(), ""))
                grp = Adw.PreferencesGroup(title=t, description=d)
                self.groups.append(grp)
                for e in entries:
                    r = e.recipe
                    if e.children:
                        er = row(r.name, self._recipe_subtitle(r), cls=Adw.ExpanderRow)
                        er.add_prefix(self._check(r.id))
                        er.add_prefix(thumb(r.id))
                        for s in self._suffixes(r):
                            er.add_suffix(s)
                        er.add_suffix(badge(f"{len(e.children)} fork{'s' if len(e.children) > 1 else ''}"))
                        self.filter_rows.append((r, er, None, grp))
                        for c in e.children:
                            cr = row(c.recipe.name, self._recipe_subtitle(c.recipe))
                            ck = self._check(c.id)
                            cr.add_prefix(thumb(c.id))   # ActionRow prefixes stack right-to-left
                            cr.add_prefix(ck)
                            cr.set_activatable_widget(ck)
                            for s in self._suffixes(c.recipe):
                                cr.add_suffix(s)
                            er.add_row(cr)
                            self.filter_rows.append((c.recipe, cr, er, grp))
                        grp.add(er)
                    else:
                        ar = row(r.name, self._recipe_subtitle(r))
                        ck = self._check(r.id)
                        ar.add_prefix(thumb(r.id))
                        ar.add_prefix(ck)
                        ar.set_activatable_widget(ck)
                        for s in self._suffixes(r):
                            ar.add_suffix(s)
                        self.filter_rows.append((r, ar, None, grp))
                        grp.add(ar)
                pp.add(grp)
            self.empty = Adw.StatusPage(icon_name="system-search-symbolic", title="No matches",
                                        visible=False, vexpand=True)
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            pp.set_vexpand(True)
            content.append(pp)
            content.append(self.empty)
        search = Gtk.SearchEntry(placeholder_text="Search shells", hexpand=True, max_width_chars=30)
        search.connect("search-changed", lambda e: self._filter(e.get_text()))
        sel = Gtk.Button(label="Select All")
        sel.add_css_class("flat")
        sel.connect("clicked", self._select_all)
        self.count_label = Gtk.Label(label="")
        self.count_label.add_css_class("dim-label")
        self.next_shells = button("Next", cb=lambda: self.nav.push(self._extras_page()))
        self._update_count()
        clamp_title = Adw.Clamp(child=search, maximum_size=360)
        return page("Choose Shells", content, title_widget=clamp_title, header_end=sel,
                    bottom=bottom_bar(self.next_shells, start=self.count_label))

    def _visible_rows(self):
        return [(r, w) for r, w, parent, _ in self.filter_rows
                if w.get_visible() and (parent is None or parent.get_visible())]

    def _select_all(self, btn):
        vis = self._visible_rows()
        target = not all(r.id in self.selected for r, _ in vis)
        for r, _ in vis:
            for cb in self.checks.get(r.id, []):
                cb.set_active(target)
        btn.set_label("Select None" if target else "Select All")

    def _filter(self, q: str):
        top_match = {}
        for r, w, parent, _ in self.filter_rows:
            if parent is None:
                top_match[w] = ip.matches(r, q)
        child_any = {}
        for r, w, parent, _ in self.filter_rows:
            if parent is not None:
                m = top_match.get(parent, False) or ip.matches(r, q)
                w.set_visible(m)
                if ip.matches(r, q):
                    child_any[parent] = True
        for r, w, parent, _ in self.filter_rows:
            if parent is None:
                vis = top_match[w] or child_any.get(w, False)
                w.set_visible(vis)
                if isinstance(w, Adw.ExpanderRow) and q.strip():
                    w.set_expanded(child_any.get(w, False) and not top_match[w])
        anyvis = False
        for grp in self.groups:
            v = any(w.get_visible() for _, w, p, g in self.filter_rows if g is grp and p is None)
            grp.set_visible(v)
            anyvis |= v
        self.empty.set_visible(not anyvis)

    # ---------------------------------------------------- extras
    def _extras_page(self):
        pp = Adw.PreferencesPage()
        found = ", ".join(self.gpus[v].get("label", v) for v in self.gpus_found) or "nothing"
        gg = Adw.PreferencesGroup(
            title="Graphics card",
            description=f"Some shells set environment variables for one vendor's cards (NVIDIA's on an AMD "
                        f"machine break video decoding). The ones for the cards you don't pick are turned "
                        f"off in every profile. Detected: {found}.")
        first = None
        for vid, v in self.gpus.items():
            gr = row(v.get("label", vid))
            ck = Gtk.CheckButton(active=(vid == self.gpu))
            if first is None:
                first = ck
            else:
                ck.set_group(first)
            ck.connect("toggled", self._on_gpu, vid)
            gr.add_prefix(ck)
            gr.set_activatable_widget(ck)
            if vid in self.gpus_found:
                gr.add_suffix(badge("detected", "accent"))
            gg.add(gr)
        pp.add(gg)
        base = Adw.PreferencesGroup(title="Base", description="Shared pieces most shells need")
        for e in self.extras:
            sr = row(e.get("title", e["id"]), e.get("subtitle", ""), cls=Adw.SwitchRow)
            sr.set_active(e["id"] in self.extras_on)
            sr.connect("notify::active", self._on_extra, e["id"])
            base.add(sr)
        pp.add(base)
        self.addon_hints = []
        for parent, items in sorted(self.cat["addons"].items()):
            pr = self.recipes.get(parent)
            grp = Adw.PreferencesGroup(title=f"Add-ons for {pr.name if pr else parent or 'any shell'}")
            for r in items:
                ar = row(r.name, self._recipe_subtitle(r))
                ck = self._check(r.id)
                ar.add_prefix(ck)
                ar.set_activatable_widget(ck)
                if parent and parent in self.recipes and parent not in self.selected:
                    ar.add_suffix(badge(f"needs {pr.name}", "warning"))
                for s in self._suffixes(r):
                    ar.add_suffix(s)
                grp.add(ar)
            pp.add(grp)
        if self.cat["apps"]:
            grp = Adw.PreferencesGroup(title="Apps", description="Stand-alone apps that work with any shell")
            for r in self.cat["apps"]:
                ar = row(r.name, self._recipe_subtitle(r))
                ck = self._check(r.id)
                ar.add_prefix(ck)
                ar.set_activatable_widget(ck)
                for s in self._suffixes(r):
                    ar.add_suffix(s)
                grp.add(ar)
            pp.add(grp)
        nxt = button("Review", cb=lambda: self.nav.push(self._review_page()))
        return page("Add-ons and Apps", pp, subtitle=self.sub, bottom=bottom_bar(nxt))

    def _on_gpu(self, ck, vid):
        if ck.get_active():
            self.gpu = vid

    def _on_extra(self, sr, _p, eid):
        (self.extras_on.add if sr.get_active() else self.extras_on.discard)(eid)

    # ---------------------------------------------------- review
    def _build_plan(self):
        # read-only looks at the system, once per window
        if self._have is None:
            try:
                from .. import deps
                self._have = deps.installed()
            except Exception:
                self._have = set()
            self._flatpaks = ip.installed_flatpaks()
            self._coprs = ip.copr_states()
            self._qs_repo = ip.installed_from_repo(ip.QS) if ip.QS in self._have else ""
        recs = [self.recipes[i] for i in sorted(self.selected) if i in self.recipes]
        extras = [e for e in self.extras if e["id"] in self.extras_on]
        self.plan = ip.build_plan(recs, extras, have=self._have,
                                  copr_enabled={r for r, on in self._coprs.items() if on},
                                  copr_present=set(self._coprs), have_flatpaks=self._flatpaks,
                                  have_profiles={p for p, *_ in ip.store_profiles()},
                                  policy=self.policy, qs_from_repo=self._qs_repo, gpu=self.gpu)
        if self.script and not self.runner:     # the previous Review's script, never run
            runner_mod.remove_workdir(self.script.parent)
        self.script, self.cancel_file = (runner_mod.write_root_script(self.plan)
                                         if self.plan.privileged else (None, None))

    def _review_page(self):
        self._build_plan()
        p, d = self.plan, self.plan.deps
        pp = Adw.PreferencesPage()
        system = distro.label(p.distro)
        on_arch = p.distro == distro.ARCH
        has_coprs = bool(p.coprs or p.ignored_coprs)

        summ = Adw.PreferencesGroup(title="Summary")
        rows = [("Profiles to set up", len(p.profiles))]
        if has_coprs:
            rows.append(("New COPR repositories", len(p.coprs)))
        rows.append((f"{system} packages to install", len(p.packages)))
        if on_arch and p.aur:
            rows.append(("AUR packages to build", len(p.aur)))
        rows += [("Flatpaks", len(p.flatpaks)),
                 ("Built into ~/.local", len([s for s in p.steps if s.kind == "local" and s.argv]))]
        for t, n in rows:
            r = row(t)
            r.add_suffix(Gtk.Label(label=str(n), css_classes=["dim-label"]))
            summ.add(r)
        pp.add(summ)

        if has_coprs:
            g = Adw.PreferencesGroup(title="COPR repositories",
                                     description="Community repos. A new one is limited to the packages "
                                                 "Shell Hub takes from it; ones you already have are not touched.")
            for s in p.steps:
                if s.kind == "copr":
                    r = row(s.id.split(":", 1)[1], s.detail, lines=3)
                    r.add_suffix(badge("new", "accent"))
                    g.add(r)
            for repo, why in p.ignored_coprs:
                r = row(repo, why, lines=3)
                r.add_suffix(badge("left out", "dim-label"))
                g.add(r)
            pp.add(g)
        gs = next((s for s in p.steps if s.kind == "gpu"), None)
        if gs:
            g = Adw.PreferencesGroup(title="Graphics card")
            g.add(row(gs.title, gs.detail, lines=3))
            pp.add(g)
        qs = next((s for s in p.steps if s.kind == "quickshell"), None)
        if qs:
            g = Adw.PreferencesGroup(title="Quickshell")
            g.add(row(qs.title, qs.detail, lines=4))
            pp.add(g)
        if p.packages:
            if on_arch:
                desc = ("Packages you already have are left out. pacman installs the ones in the Arch "
                        "repos; an AUR package is built with yay or paru, or listed at the end if you "
                        "have neither.")
                cmd = "pacman -S --needed"
            else:
                desc = ("Packages you already have are left out. dnf skips ones it can't find or that "
                        "conflict with yours; they are listed at the end.")
                cmd = "dnf install --skip-unavailable --skip-broken"
            g = Adw.PreferencesGroup(title=f"{system} packages", description=desc)
            er = row(f"{len(p.packages)} packages", cmd, cls=Adw.ExpanderRow)
            lab = Gtk.Label(label=" ".join(p.packages), wrap=True, xalign=0, selectable=True,
                            margin_top=10, margin_bottom=10, margin_start=12, margin_end=12)
            lab.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            lab.add_css_class("log")
            er.add_row(lab)
            g.add(er)
            if p.left_out:
                lo = row(f"{len(p.left_out)} left out on purpose", ", ".join(p.left_out), cls=Adw.ExpanderRow)
                for name, why in p.left_out.items():
                    lo.add_row(row(name, why))
                g.add(lo)
            pp.add(g)
        if p.flatpaks:
            g = Adw.PreferencesGroup(title="Flatpaks", description="Installed for your user from Flathub")
            for f in p.flatpaks:
                g.add(row(f))
            pp.add(g)
        manual = [s for s in p.steps if s.kind == "manual"]
        if manual:
            g = Adw.PreferencesGroup(title="Not automatic", description="Install these by hand if you want them")
            for s in manual:
                r = row(s.title, s.detail, lines=3)
                r.add_suffix(badge("manual", "warning"))
                g.add(r)
            pp.add(g)
        locals_ = [s for s in p.steps if s.kind == "local"]
        if locals_:
            g = Adw.PreferencesGroup(title="Built into ~/.local")
            for s in locals_:
                r = row(s.title, s.command if s.argv else s.detail, lines=3)
                if s.argv is None:
                    r.add_suffix(badge("manual", "warning"))
                g.add(r)
            pp.add(g)
        if p.profiles:
            g = Adw.PreferencesGroup(title="Profiles", description="Fetched and staged into ~/.config/shell-hub/profiles")
            for rid in p.profiles:
                r = self.recipes[rid]
                g.add(row(r.name, r.data.get("upstream", "")))
            pp.add(g)

        g = Adw.PreferencesGroup(title="Commands")
        if self.script:
            vr = Adw.ButtonRow(title="View the Script That Runs as Root", start_icon_name="document-open-symbolic")
            vr.connect("activated", lambda *_: self._show_script())
            g.add(vr)
        cr = Adw.ButtonRow(title="Copy All Commands", start_icon_name="edit-copy-symbolic")
        cr.connect("activated", lambda *_: (copy_text(self, ip.commands_text(self.plan)),
                                            self.toast("Commands copied")))
        g.add(cr)
        pp.add(g)

        label = "Install (Dry Run)" if self.dry else "Install"
        nothing = not p.steps
        inst = button(label, cb=self._start_install)
        inst.set_sensitive(not nothing)
        note = Gtk.Label(label="Nothing to do" if nothing else
                         ("You will be asked for your password once" if self.script else ""),
                         css_classes=["dim-label"])
        return page("Review", pp, subtitle=self.sub, bottom=bottom_bar(inst, start=note))

    def _show_script(self):
        dlg = Adw.Dialog(title="Root script", content_width=720, content_height=560)
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        tv.add_top_bar(hb)
        sw, _ = text_view(self.script.read_text())
        tv.set_content(sw)
        path = Gtk.Label(label=str(self.script), selectable=True, ellipsize=Pango.EllipsizeMode.START,
                         margin_top=8, margin_bottom=8, margin_start=12, margin_end=12,
                         css_classes=["dim-label", "caption"])
        tv.add_bottom_bar(path)
        dlg.set_child(tv)
        dlg.present(self)

    # ---------------------------------------------------- progress
    def _start_install(self):
        self.nav.push(self._progress_page("Installing", self.plan, record=self._record_install))

    def _record_install(self, done, before, after):
        _write_record(ip.merge_record(_read_record(), self.plan, before, after, done))

    def _progress_page(self, title, plan, *, record=None):
        self.rows: dict[str, tuple[Adw.ActionRow, Gtk.Stack]] = {}
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=18,
                      margin_bottom=18, margin_start=12, margin_end=12)
        self.progress = Gtk.ProgressBar(show_text=True, text="Starting")
        box.append(self.progress)
        sections = [("As root (one password prompt)", [s for s in plan.steps if s.privileged]),
                    ("As you", [s for s in plan.steps if not s.privileged])]
        for t, steps in sections:
            if not steps:
                continue
            grp = Adw.PreferencesGroup(title=t)
            lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
            for s in steps:
                r = row(s.title, s.detail, lines=1)
                st = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
                for name, icon, cls in [("pending", "content-loading-symbolic", "dim-label"),
                                        ("ok", "object-select-symbolic", "success"),
                                        ("fail", "dialog-error-symbolic", "error"),
                                        ("skip", "action-unavailable-symbolic", "dim-label"),
                                        ("manual", "dialog-information-symbolic", "warning")]:
                    im = Gtk.Image.new_from_icon_name(icon)
                    im.add_css_class(cls)
                    st.add_named(im, name)
                st.add_named(Adw.Spinner(), "start")
                st.set_visible_child_name("pending")
                r.add_suffix(st)
                lb.append(r)
                self.rows[s.id] = (r, st)
            grp.add(lb)
            box.append(grp)
        logw, self.log_view = text_view()
        logw.set_size_request(-1, 220)
        exp = Gtk.Expander(label="Show log", child=logw)
        box.append(exp)
        sc = Gtk.ScrolledWindow(child=Adw.Clamp(child=box, maximum_size=720), vexpand=True)
        self.cancel_btn = button("Cancel", "destructive-action", cb=self._cancel)
        self.continue_btn = button("Continue", cb=self._to_done)
        self.continue_btn.set_visible(False)
        pg = page(title, sc, subtitle=self.sub, bottom=bottom_bar(self.cancel_btn, self.continue_btn))
        pg.set_can_pop(False)
        self.total = len(plan.steps)
        self.finished = 0
        self.runner = runner_mod.Runner(plan, lambda ev: GLib.idle_add(self._on_event, ev),
                                        dry_run=self.dry, script=self.script,
                                        cancel_file=self.cancel_file, record=record)
        GLib.idle_add(lambda: (self.runner.start(), False)[1])
        return pg

    def _on_event(self, ev):
        kind = ev[0]
        if kind == "log":
            buf = self.log_view.get_buffer()
            buf.insert(buf.get_end_iter(), ev[1])
            self.log_view.scroll_to_mark(buf.get_insert(), 0, False, 0, 0)
            buf.place_cursor(buf.get_end_iter())
        elif kind == "state":
            _, sid, state = ev
            if sid in self.rows:
                r, st = self.rows[sid]
                st.set_visible_child_name(state if state in ("start", "ok", "fail", "skip", "manual") else "pending")
                if state == "start":
                    self.progress.set_text(r.get_title())
            if state != "start":
                self.finished += 1
                self.progress.set_fraction(min(1.0, self.finished / max(1, self.total)))
        elif kind == "done":
            self.summary = ev[1]
            self.progress.set_fraction(1.0)
            self.progress.set_text("Canceled" if self.summary["canceled"] else "Finished")
            self.cancel_btn.set_visible(False)
            self.continue_btn.set_visible(True)
        return False

    def _cancel(self):
        if self.runner:
            self.runner.cancel()
            self.cancel_btn.set_sensitive(False)
            self.progress.set_text("Canceling after the current step")

    # ---------------------------------------------------- done
    def _to_done(self):
        self.nav.push(self._done_page())

    def _done_page(self):
        s = self.summary
        failed, ok = s["failed"], s["ok"]
        # A "manual" step (argv is None) is an instruction, never a failure:
        # the installer leaves source builds and third-party tools to you.
        manual = [st for st in s["skipped"] if st.argv is None]
        skipped = [st for st in s["skipped"] if st.argv is not None]
        if s["canceled"]:
            icon, title = "process-stop-symbolic", "Canceled"
        elif failed:
            icon, title = "dialog-warning-symbolic", f"Finished with {len(failed)} problem{'s' if len(failed) > 1 else ''}"
        else:
            icon, title = "emblem-ok-symbolic", "All Done"
        missing = s.get("missing", [])
        if missing and not failed and not s["canceled"]:
            icon, title = "dialog-warning-symbolic", "Finished, some packages were skipped"
        desc = f"{len(ok)} steps done, {len(failed)} failed"
        if skipped:
            desc += f", {len(skipped)} skipped"
        desc += "."
        if manual:
            desc += (f" {len(manual)} optional source builds were left to you "
                     "(not needed for switching; listed below).")
        if missing:
            desc += f" {len(missing)} packages were not installed."
        if s.get("dry_run"):
            desc += " This was a dry run: nothing was changed, so nothing was installed or switched."
        sp = Adw.StatusPage(icon_name=icon, title=title, description=desc)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        if failed or skipped or missing:
            g = Adw.PreferencesGroup(title="Needs a look", description="The log on the previous page has the details.")
            for st in failed:
                r = row(st.title, st.command, lines=2)
                r.add_suffix(badge("failed", "error"))
                g.add(r)
            for st in skipped:
                r = row(st.title, st.detail or "skipped", lines=2)
                r.add_suffix(badge("skipped", "warning"))
                g.add(r)
            if missing:
                tool = "pacman" if (self.plan and self.plan.distro == distro.ARCH) else "dnf"
                r = row(f"{len(missing)} packages not installed",
                        f"{tool} skipped them: not available, or in conflict with packages you have. "
                        + " ".join(missing), lines=4)
                r.add_suffix(badge(f"skipped by {tool}", "warning"))
                g.add(r)
            box.append(g)
        if manual:
            g = Adw.PreferencesGroup(
                title="Optional manual builds",
                description="Source builds and third-party tools the installer leaves to you. "
                            "They are not needed to switch between shells; the log on the "
                            "previous page has the exact commands.")
            er = row(f"{len(manual)} manual builds", "source builds and third-party tools",
                     cls=Adw.ExpanderRow)
            for st in manual:
                er.add_row(row(st.title, st.detail or st.command, lines=3))
            g.add(er)
            box.append(g)
        if not getattr(self, "uninstalling", False):
            g = Adw.PreferencesGroup(title="Next")
            staged = sorted(p for p in ({p for p in (self.plan.profiles if self.plan else [])} |
                                        {p for p, *_ in ip.store_profiles()})
                            if p in self.recipes and self.recipes[p].switchable)
            if staged:
                self.switch_model = Gtk.StringList.new(staged)
                cr = Adw.ComboRow(title="Switch to", model=self.switch_model)
                sb = Gtk.Button(label="Switch Now", valign=Gtk.Align.CENTER, css_classes=["suggested-action"])
                sb.connect("clicked", lambda *_: self._run_cmd(
                    shell_hub_cmd("switch", self.switch_model.get_string(cr.get_selected()))))
                cr.add_suffix(sb)
                g.add(cr)
            sr = Adw.ButtonRow(title="Open the Settings Center", start_icon_name="preferences-system-symbolic")
            sr.connect("activated", lambda *_: self._run_cmd(shell_hub_cmd("settings")))
            g.add(sr)
            box.append(g)
        close = button("Close", None, cb=self.close)
        close.set_halign(Gtk.Align.CENTER)
        box.append(close)
        sp.set_child(Adw.Clamp(child=box, maximum_size=600))
        pg = page("Done", Gtk.ScrolledWindow(child=sp), subtitle=self.sub)
        pg.set_can_pop(False)
        return pg

    def _run_cmd(self, argv):
        if self.dry:
            self.toast("Dry run: " + " ".join(argv[1:] if argv else argv).replace(str(paths.PROJECT), "…"))
            print("[dry-run]", " ".join(argv))
            return
        try:
            subprocess.Popen(argv, start_new_session=True, env=ip.env_with_project())
            self.toast("Started")
        except OSError as e:
            self.toast(f"Could not start: {e}")

    # ---------------------------------------------------- uninstall
    def _uninstall_page(self):
        """Offers only what installed.json says the installer added: staged
        profiles, packages, the quickshell swap, COPRs and Flatpaks."""
        self.uninstalling = True
        self.record = _read_record()
        self.policy = ip.load_policy()
        from .. import switch as sw
        st = sw.read_state()
        self.active = st.get("active")
        # add-ons enabled for any profile stay (the profile links them in when active)
        self.busy = {a for ids in st.get("addons", {}).values() for a in ids}
        self.rm_profiles: set[str] = set()
        self.rm_switch: dict[str, Adw.SwitchRow] = {}
        pp = Adw.PreferencesPage()
        g = Adw.PreferencesGroup(title="Profiles",
                                 description="Staged by the installer into ~/.config/shell-hub/profiles. "
                                             "Profiles you staged or adopted yourself are not listed, and your "
                                             "own files in ~/.config/shell-hub/base are never touched.")
        profs = ip.store_profiles(active=self.active, only=set(self.record.get("profiles", [])), busy=self.busy)
        if not profs:
            g.add(row("No profiles recorded"))
        for pid, ok, note in profs:
            r = row(pid, note)
            ck = Gtk.CheckButton(valign=Gtk.Align.CENTER, sensitive=ok)
            ck.connect("toggled", lambda c, p=pid: (self.rm_profiles.add if c.get_active() else self.rm_profiles.discard)(p))
            r.add_prefix(ck)
            if ok:
                r.set_activatable_widget(ck)
            else:
                r.add_suffix(badge("in use", "accent"))
            g.add(r)
        pp.add(g)
        g = Adw.PreferencesGroup(title="Added by the installer",
                                 description="Recorded in ~/.config/shell-hub/installed.json when they were "
                                             "installed. Packages you had before are never in this list, core "
                                             "packages (Hyprland, Quickshell, Noctalia ...) are kept, and "
                                             + ("pacman stops without removing anything if another package "
                                                "still needs one of them."
                                                if distro.current() == distro.ARCH else
                                                "dnf stops without removing anything if another package "
                                                "still needs one of them."))
        pk = self.record.get("packages", [])
        d_now = distro.current()
        kept = ip.kept_packages(pk, self.policy.keep, d_now)
        removable = [p for p in pk if p not in kept]
        swaps = self.record.get("swaps", [])
        items = [("packages", f"Remove {distro.label(d_now)} packages", removable,
                  f" (kept: {' '.join(kept)})" if kept else ""),
                 ("swaps", "Swap quickshell-git back",
                  [f"{s.get('to', '?')} -> {s.get('from', '?')}" for s in swaps if isinstance(s, dict)], "")]
        if d_now != distro.ARCH:
            items.append(("coprs", "Remove COPR repositories", self.record.get("coprs", []), ""))
        items.append(("flatpaks", "Remove Flatpaks", self.record.get("flatpaks", []), ""))
        for key, title, items_, extra in items:
            sr = row(f"{title} ({len(items_)})", (" ".join(items_) or "none recorded") + extra,
                     cls=Adw.SwitchRow, lines=3)
            sr.set_sensitive(bool(items_))
            self.rm_switch[key] = sr
            g.add(sr)
        if self.record.get("local"):
            g.add(row("Built into ~/.local", "Remove by hand: " + ", ".join(self.record["local"]), lines=3))
        pp.add(g)
        btn = button("Remove…", "destructive-action", cb=self._confirm_uninstall)
        return page("Uninstall", pp, subtitle=self.sub, bottom=bottom_bar(btn))

    def _confirm_uninstall(self):
        on = {k: sr.get_active() for k, sr in self.rm_switch.items()}
        pk = self.record.get("packages", []) if on.get("packages") else []
        sw_ = self.record.get("swaps", []) if on.get("swaps") else []
        cp = self.record.get("coprs", []) if on.get("coprs") else []
        fp = self.record.get("flatpaks", []) if on.get("flatpaks") else []
        installed = None
        if pk or sw_:
            from .. import deps
            installed = deps.installed()
        if getattr(self, "workdir", None) and not self.runner:   # an earlier "Remove…" not confirmed
            runner_mod.remove_workdir(self.workdir)
        self.workdir = runner_mod.make_workdir()
        try:
            self.plan = ip.uninstall_plan(sorted(self.rm_profiles), pk, cp, fp, swaps=sw_, active=self.active,
                                          busy=self.busy, installed=installed,
                                          ours=set(self.record.get("packages", [])) |
                                          set(self.record.get("dependencies", [])),
                                          keep=self.policy.keep, copr_enabled=ip.enabled_coprs(),
                                          workdir=self.workdir)
        except ValueError as e:
            self.toast(str(e))
            return
        if not self.plan.steps:
            self.toast("Nothing selected")
            return
        dlg = Adw.AlertDialog(heading="Remove these?",
                              body="\n".join(s.title for s in self.plan.steps))
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("remove", "Remove")
        dlg.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.connect("response", self._on_confirm)
        dlg.present(self)

    def _on_confirm(self, _dlg, resp):
        if resp != "remove":
            return
        self.script, self.cancel_file = (runner_mod.write_root_script(self.plan, self.workdir)
                                         if self.plan.privileged else (None, None))
        self.nav.push(self._progress_page("Removing", self.plan, record=self._record_uninstall))

    def _record_uninstall(self, done, _before, _after):
        _write_record(ip.forget(_read_record() or self.record, self.plan, done))


def _read_record() -> dict:
    try:
        rec = json.loads(ip.installed_record_path().read_text())
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
        return {}
    return rec if isinstance(rec, dict) else {}


def _write_record(rec: dict) -> None:
    f = ip.installed_record_path()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, indent=2))
    tmp.replace(f)


# ------------------------------------------------------------ app

class InstallerApp(Adw.Application):
    def __init__(self, *, dry_run: bool, uninstall: bool):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.opts = dict(dry_run=dry_run, uninstall=uninstall)
        self.win = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        sm = Adw.StyleManager.get_default()
        if not sm.get_system_supports_color_schemes():
            # No settings portal (bare Hyprland): follow the GNOME key directly.
            try:
                gs = Gio.Settings.new("org.gnome.desktop.interface")
                if gs.get_string("color-scheme") == "prefer-dark":
                    sm.set_color_scheme(Adw.ColorScheme.PREFER_DARK)
            except Exception:
                pass
        prov = Gtk.CssProvider()
        prov.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def do_activate(self):
        if not self.win:
            self.win = InstallerWindow(self, **self.opts)
        self.win.present()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="shell-hub install")
    ap.add_argument("--dry-run", action="store_true", help="show every command instead of running it")
    ap.add_argument("--uninstall", action="store_true", help="remove profiles and packages it added")
    ap.add_argument("--recipes", help=argparse.SUPPRESS)   # dev/testing: another recipes dir
    a = ap.parse_args(argv)
    return run(dry_run=a.dry_run, uninstall=a.uninstall, recipes=a.recipes)


def run(*, dry_run=False, uninstall=False, recipes=None) -> int:
    if recipes:
        paths.RECIPES = Path(recipes).resolve()
    app = InstallerApp(dry_run=dry_run, uninstall=uninstall)
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
