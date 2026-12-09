"""Per-profile copies of files shells rewrite outside their folders (shellhub/runtime.py)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shellhub import paths, runtime


class RuntimeTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        h = Path(self.td.name)
        self.h, self.cfg = h, h / ".config"
        mock.patch.multiple(paths, HOME=h, CONFIG=h / ".config", ROOT=h / ".config/shell-hub",
                            STORE=h / ".config/shell-hub/profiles").start()
        mock.patch.object(runtime, "load_list", return_value={
            "paths": ["kitty/dark.conf", "gtk-3.0", "owned/theme.css", "~/.local/share/x", "big"],
            "dconf": ["/org/test/"], "max_mb": 0.001}).start()
        self.dconf = []
        mock.patch.object(runtime, "_dconf", side_effect=lambda a, i=None: self.dconf.append(a) or "[/]\nk=1\n").start()

    def tearDown(self):
        mock.patch.stopall()
        self.td.cleanup()

    def w(self, rel, text):
        p = self.cfg / rel if not rel.startswith("~/") else self.h / rel[2:]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def test_switching_back_restores_and_removes(self):
        # profile A (yours): gtk settings, no kitty auto theme
        self.w("gtk-3.0/settings.ini", "A")
        self.w("big", "x" * 5000)            # over max_mb: never touched
        runtime.save("A", log=lambda *_: None)
        # profile B's shell rewrites things while it is active
        self.w("gtk-3.0/settings.ini", "B")
        self.w("gtk-3.0/gtk.css", "B css")
        self.w("kitty/dark.conf", "B kitty")
        self.w("~/.local/share/x", "B x")
        self.w("big", "y" * 5000)
        runtime.save("B", log=lambda *_: None)
        self.assertEqual(runtime.restore("A", log=lambda *_: None), (1, 2))
        self.assertEqual((self.cfg / "gtk-3.0/settings.ini").read_text(), "A")
        self.assertFalse((self.cfg / "gtk-3.0/gtk.css").exists())
        self.assertFalse((self.cfg / "kitty/dark.conf").exists())
        self.assertFalse((self.h / ".local/share/x").exists())
        self.assertEqual((self.cfg / "big").read_text(), "y" * 5000)
        # and B gets its own back
        runtime.restore("B", log=lambda *_: None)
        self.assertEqual((self.cfg / "kitty/dark.conf").read_text(), "B kitty")
        self.assertEqual((self.cfg / "gtk-3.0/gtk.css").read_text(), "B css")
        self.assertIn(["reset", "-f", "/org/test/"], self.dconf)

    def test_first_visit_changes_nothing(self):
        self.w("kitty/dark.conf", "mine")
        self.assertEqual(runtime.restore("new", log=lambda *_: None), (0, 0))
        self.assertEqual((self.cfg / "kitty/dark.conf").read_text(), "mine")

    def test_paths_inside_store_links_are_left_alone(self):
        store = paths.STORE / "B" / "config" / "owned"
        store.mkdir(parents=True)
        (store / "theme.css").write_text("store file")
        os.symlink(store, self.cfg / "owned")
        runtime.save("A", log=lambda *_: None)          # A: owned/theme.css is inside a store link
        (store / "theme.css").write_text("changed by B")
        runtime.restore("A", log=lambda *_: None)
        self.assertEqual((store / "theme.css").read_text(), "changed by B")

    def test_links_are_saved_as_links(self):
        (self.cfg / "kitty").mkdir(parents=True)
        os.symlink("/somewhere/theme.conf", self.cfg / "kitty/dark.conf")
        runtime.save("A", log=lambda *_: None)
        (self.cfg / "kitty/dark.conf").unlink()
        self.w("kitty/dark.conf", "other")
        runtime.restore("A", log=lambda *_: None)
        self.assertEqual(os.readlink(self.cfg / "kitty/dark.conf"), "/somewhere/theme.conf")

    def test_sockets_and_fifos_in_a_saved_folder_are_skipped(self):
        import socket
        d = self.cfg / "gtk-3.0"
        d.mkdir(parents=True)
        (d / "settings.ini").write_text("A")
        os.mkfifo(d / "pipe")                     # would block a plain copy
        sock = socket.socket(socket.AF_UNIX)
        sock.bind(str(d / "sock"))
        try:
            runtime.save("A", log=lambda *_: None)
        finally:
            sock.close()
        saved = runtime.runtime_dir() / "A/files/gtk-3.0"
        self.assertEqual((saved / "settings.ini").read_text(), "A")
        self.assertFalse((saved / "pipe").exists())

    def test_store_link_check_ignores_the_cwd(self):
        store = paths.STORE / "B" / "config" / "owned"
        store.mkdir(parents=True)
        os.symlink("x/owned", self.cfg / "owned")    # relative, not into the store
        old = os.getcwd()
        try:
            (paths.STORE / "B" / "config" / "x").mkdir()
            os.chdir(paths.STORE / "B" / "config")
            self.assertFalse(runtime.inside_store(self.cfg / "owned" / "theme.css"))
        finally:
            os.chdir(old)

    def test_dconf_never_runs_on_a_fake_home(self):
        mock.patch.stopall()
        mock.patch.multiple(paths, HOME=self.h).start()
        with mock.patch("subprocess.run") as run:
            self.assertIsNone(runtime._dconf(["dump", "/"]))
            run.assert_not_called()


class SessionEnvTest(unittest.TestCase):
    """restore_session_env: variables a shell pushed into systemd/D-Bus go
    back to Hyprland's own value when its profile is left."""

    def setUp(self):
        mock.patch.object(runtime, "load_list", return_value={
            "paths": [], "dconf": [], "max_mb": 64,
            "session_env": {"vars": ["XDG_CURRENT_DESKTOP", "FOO"],
                            "restart_units": ["xdg-desktop-portal.service"]}}).start()
        mock.patch.object(runtime, "_hyprland_env",
                          return_value={"XDG_CURRENT_DESKTOP": "Hyprland", "FOO": "1"}).start()
        self.calls = []
        self.sysenv = "XDG_CURRENT_DESKTOP=hyprdesk:Hyprland\nFOO=1\n"

        def run(args):
            self.calls.append(args)
            return self.sysenv if args[-1] == "show-environment" else ""
        mock.patch.object(runtime, "_run", side_effect=run).start()

    def tearDown(self):
        mock.patch.stopall()

    def test_puts_back_changed_vars_and_restarts_units(self):
        fixed = runtime.restore_session_env(log=lambda *_: None)
        self.assertEqual(fixed, ["XDG_CURRENT_DESKTOP"])
        self.assertIn(["systemctl", "--user", "set-environment", "XDG_CURRENT_DESKTOP=Hyprland"], self.calls)
        self.assertIn(["dbus-update-activation-environment", "XDG_CURRENT_DESKTOP=Hyprland"], self.calls)
        self.assertIn(["systemctl", "--user", "try-restart", "xdg-desktop-portal.service"], self.calls)
        self.assertFalse(any("FOO=1" in a[-1] for a in self.calls[1:]))   # unchanged: left alone

    def test_nothing_changed_nothing_restarted(self):
        self.sysenv = "XDG_CURRENT_DESKTOP=Hyprland\nFOO=1\n"
        self.assertEqual(runtime.restore_session_env(log=lambda *_: None), [])
        self.assertEqual(self.calls, [["systemctl", "--user", "show-environment"]])

    def test_fake_home_is_left_alone(self):
        with mock.patch.object(paths, "HOME", Path("/nonexistent-home")):
            self.assertEqual(runtime.restore_session_env(log=lambda *_: None), [])
        self.assertEqual(self.calls, [])


class HyprEnvTest(unittest.TestCase):
    """restore_hypr_env: variables Hyprland started with go back to those
    values before the next profile's config loads."""

    def setUp(self):
        mock.patch.object(paths, "HOME", Path.home()).start()
        mock.patch.object(runtime, "_hyprland_env", return_value={
            "PATH": "/usr/local/bin:/usr/bin", "SSH_AUTH_SOCK": "/run/user/1000/gcr/ssh",
            "LANG": "en_US.UTF-8"}).start()
        mock.patch.object(runtime, "_hypr_live_env", return_value={
            "PATH": "/x-shell/bin:/usr/local/bin:/usr/bin", "SSH_AUTH_SOCK": "/run/user/1000/ssh-agent.socket",
            "LANG": "en_US.UTF-8"}).start()
        self.evals = []
        mock.patch.object(runtime, "_hypr_eval", side_effect=lambda lua: self.evals.append(lua) or True).start()

    def tearDown(self):
        mock.patch.stopall()

    def test_changed_vars_go_back(self):
        self.assertEqual(runtime.restore_hypr_env(log=lambda *_: None), ["PATH", "SSH_AUTH_SOCK"])
        self.assertEqual(len(self.evals), 1)
        self.assertIn("hl.env([=[PATH]=], [=[/usr/local/bin:/usr/bin]=])", self.evals[0])
        self.assertIn("[=[/run/user/1000/gcr/ssh]=]", self.evals[0])
        self.assertNotIn("LANG", self.evals[0])

    def test_unchanged_nothing_sent(self):
        runtime._hypr_live_env.return_value = runtime._hyprland_env.return_value
        self.assertEqual(runtime.restore_hypr_env(log=lambda *_: None), [])
        self.assertEqual(self.evals, [])

    def test_unreadable_left_alone(self):
        runtime._hypr_live_env.return_value = None
        self.assertEqual(runtime.restore_hypr_env(log=lambda *_: None), [])
        self.assertEqual(self.evals, [])

    def test_lua_strings_survive_brackets(self):
        s = "a]]b]=]c"
        self.assertTrue(runtime._lua_str(s).startswith("[==[") and s in runtime._lua_str(s))


class GlobTest(unittest.TestCase):
    """Glob entries: hash-named folders (pocket's pywal-gtk-<hash>) follow the
    profile that made them."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        h = Path(self.td.name)
        self.h = h
        mock.patch.multiple(paths, HOME=h, CONFIG=h / ".config", ROOT=h / ".config/shell-hub",
                            STORE=h / ".config/shell-hub/profiles").start()
        mock.patch.object(runtime, "load_list", return_value={
            "paths": ["~/.local/share/themes/pywal-gtk-*"], "dconf": [], "max_mb": 64,
            "session_env": {"vars": [], "restart_units": []}}).start()
        mock.patch.object(runtime, "_dconf", return_value=None).start()
        self.themes = h / ".local/share/themes"
        self.themes.mkdir(parents=True)
        (self.themes / "Adwaita-mine").mkdir()          # not matched: never touched

    def tearDown(self):
        mock.patch.stopall()
        self.td.cleanup()

    def theme(self, name):
        d = self.themes / name / "gtk-3.0"
        d.mkdir(parents=True)
        (d / "gtk.css").write_text(name)

    def test_follows_its_profile(self):
        q = lambda *_: None
        runtime.save("A", log=q)                        # A: no pywal theme
        runtime.restore("pocket", log=q)                # first visit
        self.theme("pywal-gtk-aaa")
        runtime.save("pocket", log=q)
        runtime.restore("A", log=q)                     # back to A: removed
        self.assertFalse((self.themes / "pywal-gtk-aaa").exists())
        self.assertTrue((self.themes / "Adwaita-mine").exists())
        runtime.save("A", log=q)
        runtime.restore("pocket", log=q)                # pocket again: back
        self.assertEqual((self.themes / "pywal-gtk-aaa/gtk-3.0/gtk.css").read_text(), "pywal-gtk-aaa")
        self.theme("pywal-gtk-bbb")                     # a new palette while in pocket
        self.assertIn("~/.local/share/themes/pywal-gtk-bbb", runtime.fingerprint())
        self.assertEqual(runtime.fingerprint()["~/.local/share/themes/pywal-gtk-*"],
                         "glob:~/.local/share/themes/pywal-gtk-aaa,~/.local/share/themes/pywal-gtk-bbb")


if __name__ == "__main__":
    unittest.main()
