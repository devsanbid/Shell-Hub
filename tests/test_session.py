"""shell-hub setup: menu entries in a fake home (no systemctl, no real HOME)."""
import importlib
import os
import tempfile
import unittest
from pathlib import Path


class MenuEntries(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.env = {k: os.environ.get(k) for k in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME")}
        os.environ["HOME"] = str(self.home)
        os.environ.pop("XDG_CONFIG_HOME", None)
        os.environ.pop("XDG_DATA_HOME", None)
        from shellhub import paths, session
        importlib.reload(paths)
        self.session = importlib.reload(session)
        self.apps = self.home / ".local/share/applications"

    def tearDown(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        from shellhub import paths
        importlib.reload(paths)             # later tests must not see the deleted fake home
        importlib.reload(self.session)
        self.tmp.cleanup()

    def test_empty_or_relative_xdg_dirs_are_ignored(self):
        from shellhub import paths
        for v in ("", "relative/cfg"):
            os.environ["XDG_CONFIG_HOME"] = v
            os.environ["XDG_CACHE_HOME"] = v
            importlib.reload(paths)
            self.assertEqual(paths.CONFIG, self.home / ".config")
            self.assertEqual(paths.CACHE, self.home / ".cache/shell-hub/src")
        os.environ["XDG_CONFIG_HOME"] = str(self.home / "cfg")
        importlib.reload(paths)
        self.assertEqual(paths.ROOT, self.home / "cfg/shell-hub")
        os.environ.pop("XDG_CONFIG_HOME")
        os.environ.pop("XDG_CACHE_HOME")
        os.environ["HOME"] = ""
        importlib.reload(paths)
        self.assertTrue(paths.HOME.is_absolute())

    def test_exec_path_with_spaces_is_quoted(self):
        import shlex
        import shutil
        from unittest import mock
        s = self.session
        proj = self.home / "My Projects" / "shell-hub"
        shutil.copytree(s.paths.PROJECT / "data", proj / "data")
        with mock.patch.object(s.paths, "PROJECT", proj):
            s.install_menu_entries()
        text = (self.apps / "dev.shellhub.Settings.desktop").read_text()
        line = next(l for l in text.splitlines() if l.startswith("Exec="))
        self.assertEqual(shlex.split(line[5:]), [str(proj / "bin" / "shell-hub"), "settings"])
        self.assertEqual(s.exec_arg('/a"b$c'), '"/a\\\\"b\\\\$c"')
        self.assertEqual(s.exec_arg("/x/50%"), "/x/50%%")

    def test_install_rewrites_exec_and_undo_removes(self):
        s = self.session
        out = s.install_menu_entries()
        self.assertEqual(len(out), 2)
        text = (self.apps / "dev.shellhub.Settings.desktop").read_text()
        self.assertTrue(text.startswith(s.MENU_MARK))
        exe = str(s.paths.PROJECT / "bin" / "shell-hub")
        self.assertIn(f"Exec={exe} settings", text)
        inst = (self.apps / "dev.shellhub.Installer.desktop").read_text()
        self.assertIn(f"Exec={exe} install --uninstall", inst)
        self.assertEqual(s.install_menu_entries(), [])  # second run: nothing to do
        s.undo()
        self.assertFalse((self.apps / "dev.shellhub.Settings.desktop").exists())

    def test_undo_leaves_units_the_user_masked_before_setup(self):
        from unittest import mock
        s = self.session
        units = self.home / ".config/systemd/user"
        units.mkdir(parents=True)
        os.symlink("/dev/null", units / "dunst.service")       # the user's own mask
        with mock.patch.object(s, "_systemctl", return_value=False), \
             mock.patch.object(s, "_oo7_installed", return_value=False):
            s.apply()
            self.assertTrue(s._masked("swaync.service"))
            s.undo()
        self.assertFalse(s._masked("swaync.service"))          # shell-hub's: undone
        self.assertTrue(s._masked("dunst.service"))            # the user's: kept

    def test_setup_from_before_the_record_is_still_undone(self):
        from unittest import mock
        s = self.session
        units = self.home / ".config/systemd/user"
        units.mkdir(parents=True)
        os.symlink("/dev/null", units / "swaync.service")      # masked by an older setup
        s.install_menu_entries()                               # ... which left its menu entries
        with mock.patch.object(s, "_systemctl", return_value=False), \
             mock.patch.object(s, "_oo7_installed", return_value=False):
            s.apply()
            s.undo()
        self.assertFalse(s._masked("swaync.service"))

    def test_foreign_entry_left_alone(self):
        self.apps.mkdir(parents=True)
        mine = self.apps / "dev.shellhub.Settings.desktop"
        mine.write_text("[Desktop Entry]\nName=mine\n")
        out = self.session.install_menu_entries()
        self.assertTrue(any("left" in l for l in out))
        self.assertEqual(mine.read_text(), "[Desktop Entry]\nName=mine\n")
        self.session.undo()
        self.assertTrue(mine.exists())


if __name__ == "__main__":
    unittest.main()
