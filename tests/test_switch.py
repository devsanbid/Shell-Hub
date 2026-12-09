"""Switcher path-swapping in a fake home (no Hyprland, no processes)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class SwitchTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        home = Path(self.td.name)
        self.home = home
        os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
        from shellhub import paths
        self.p = mock.patch.multiple(
            paths, HOME=home, CONFIG=home / ".config", ROOT=home / ".config/shell-hub",
            STORE=home / ".config/shell-hub/profiles", BASE=home / ".config/shell-hub/base",
            STATE=home / ".config/shell-hub/state.json", SETTINGS=home / ".config/shell-hub/settings.toml",
            LOG=home / ".config/shell-hub/switch.log", LOGS=home / ".config/shell-hub/logs",
            RECIPES=home / "recipes")
        self.p.start()
        (home / "recipes").mkdir()
        for rid, owned in (("a", "hypr"), ("b", "hypr")):
            (home / "recipes" / f"{rid}.toml").write_text(
                f'id="{rid}"\ngroup="shell"\n[hypr]\nformat="lua"\n[[files]]\nfrom="x"\nto="quickshell/{rid}"\n')
            for o in (owned, f"quickshell/{rid}"):
                d = home / ".config/shell-hub/profiles" / rid / "config" / o
                d.mkdir(parents=True)
                (d / "marker").write_text(rid)
        # the user's original hand-made hypr dir
        (home / ".config/hypr").mkdir(parents=True)
        (home / ".config/hypr/mine").write_text("orig")
        self.sw = __import__("shellhub.switch", fromlist=["x"])
        mock.patch.object(self.sw, "ensure_daemons", return_value={}).start()
        mock.patch.object(self.sw, "pkill", return_value=False).start()

    def tearDown(self):
        mock.patch.stopall()
        self.td.cleanup()

    def test_switch_and_back(self):
        c = self.home / ".config"
        self.sw.switch("a")
        self.assertTrue((c / "hypr").is_symlink())
        self.assertEqual((c / "hypr/marker").read_text(), "a")
        self.assertEqual((c / "shell-hub/base/hypr/mine").read_text(), "orig")
        self.assertEqual((c / "quickshell/a/marker").read_text(), "a")
        self.sw.switch("b")
        self.assertEqual((c / "hypr/marker").read_text(), "b")
        self.assertFalse((c / "quickshell/a").exists())
        self.assertEqual((c / "quickshell/b/marker").read_text(), "b")
        self.assertEqual(self.sw.read_state()["active"], "b")

    def test_refuses_while_the_session_is_locked(self):
        # stopping the old profile would kill its lock screen and strand the session
        self.sw.switch("a")
        with mock.patch.object(self.sw, "session_locked", return_value=True):
            with self.assertRaises(SystemExit):
                self.sw.switch("b")
            self.sw.switch("b", dry=True)          # a dry run changes nothing: allowed
        self.assertEqual(self.sw.read_state()["active"], "a")
        self.assertEqual((self.home / ".config/hypr/marker").read_text(), "a")

    def test_session_locked_reads_hyprctl(self):
        import subprocess
        def run(out):
            return mock.patch.object(self.sw.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, out, ""))
        self.assertFalse(self.sw.session_locked())  # no Hyprland: never locked
        with mock.patch.dict(os.environ, {"HYPRLAND_INSTANCE_SIGNATURE": "x"}):
            with run('{"locked": true}'):
                self.assertTrue(self.sw.session_locked())
            with run('{"locked": false}'):
                self.assertFalse(self.sw.session_locked())
            with run("garbage"):
                self.assertFalse(self.sw.session_locked())
            with mock.patch.object(self.sw.subprocess, "run", side_effect=OSError):
                self.assertFalse(self.sw.session_locked())

    def test_start_output_goes_to_the_profile_log(self):
        import subprocess
        f = self.home / "out.log"
        cmd = self.sw.with_log("echo started; echo oops >&2", f)
        subprocess.run(["sh", "-c", cmd], check=True)
        self.assertEqual(f.read_text(), "started\noops\n")
        self.assertEqual(self.sw.with_log("qs -c x", None), "qs -c x")
        # an odd path is quoted
        self.assertIn("'/tmp/a b/x.log'", self.sw.with_log("true", Path("/tmp/a b/x.log")))

    def test_switch_writes_a_fresh_log(self):
        from shellhub import paths
        self.sw.switch("a")
        f = paths.LOGS / "a.log"
        self.assertTrue(f.read_text().startswith("# shell-hub: output of a's start commands"))
        self.assertTrue(str(f).startswith(str(self.home)))

    def test_files_a_shell_writes_outside_its_folders_go_away_on_return(self):
        from shellhub import runtime
        mock.patch.object(runtime, "load_list", return_value={
            "paths": ["kitty/dark-theme.auto.conf", "gtk-3.0/settings.ini"], "dconf": [], "max_mb": 64}).start()
        cfg = self.home / ".config"
        (cfg / "gtk-3.0").mkdir(parents=True)
        (cfg / "gtk-3.0/settings.ini").write_text("mine")
        self.sw.switch("a")
        self.sw.switch("b")
        # b's shell themes other apps
        (cfg / "kitty").mkdir()
        (cfg / "kitty/dark-theme.auto.conf").write_text("b colors")
        (cfg / "gtk-3.0/settings.ini").write_text("b theme")
        self.sw.switch("a")
        self.assertFalse((cfg / "kitty/dark-theme.auto.conf").exists())
        self.assertEqual((cfg / "gtk-3.0/settings.ini").read_text(), "mine")
        self.sw.switch("b")
        self.assertEqual((cfg / "kitty/dark-theme.auto.conf").read_text(), "b colors")

    def test_folders_made_for_links_are_removed_when_empty(self):
        cfg = self.home / ".config"
        self.assertFalse((cfg / "quickshell").exists())
        self.sw.switch("a")
        self.assertTrue((cfg / "quickshell/a").is_symlink())
        from shellhub.switch import read_state
        self.assertIn(str(cfg / "quickshell"), read_state()["made_dirs"])
        # something else puts a file there: the folder stays
        (cfg / "quickshell/user.conf").write_text("x")
        self.sw.switch("b")
        (cfg / "quickshell/user.conf").unlink()
        self.sw.switch("a")
        self.sw.switch("b")
        self.assertTrue((cfg / "quickshell/b").is_symlink())
        self.assertEqual(self.sw.remove_made_dirs([str(cfg / "quickshell")]), [str(cfg / "quickshell")])

    def test_dry_changes_nothing(self):
        self.sw.switch("a", dry=True)
        self.assertFalse((self.home / ".config/hypr").is_symlink())

    # --- regressions ---------------------------------------------------------

    def recipe(self, rid, body, staged=("hypr",)):
        (self.home / "recipes" / f"{rid}.toml").write_text(f'id="{rid}"\n{body}')
        for o in staged:
            d = self.home / ".config/shell-hub/profiles" / rid / "config" / o
            d.mkdir(parents=True, exist_ok=True)

    def snapshot(self):
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*")
                      if "switch.log" not in str(p) and ".lock" not in p.name
                      and not str(p.relative_to(self.home)).startswith("recipes"))

    def test_bad_owned_paths_are_refused_before_anything_changes(self):
        # recipe data must never make the switcher move ~, ~/.config, shell-hub's
        # own folder or anything outside them to base
        self.sw.switch("a")
        self.recipe("bad", 'group="shell"\n')                 # staged, so only the path is wrong
        before = self.snapshot()
        stop = mock.patch.object(self.sw, "stop").start()
        for to in ("../../x", "~/", "~/.config", "~/.local/share", "/etc/x", "shell-hub/x",
                   "", ".", "a/../../b", "~/../x"):
            self.recipe("bad", f'group="shell"\n[hypr]\nformat="lua"\n[[files]]\nfrom="x"\nto="{to}"\n')
            with self.subTest(to=to), self.assertRaises(SystemExit):
                self.sw.switch("bad", force=True)
        stop.assert_not_called()
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.sw.read_state()["active"], "a")

    def test_broken_new_recipe_fails_before_the_old_shell_stops(self):
        self.sw.switch("a")
        self.recipe("c", 'group="shell"\nrequires=["gone"]\n[hypr]\nformat="lua"\n')
        stop = mock.patch.object(self.sw, "stop").start()
        with self.assertRaises(SystemExit):
            self.sw.switch("c", force=True)
        stop.assert_not_called()
        self.assertEqual(self.sw.read_state()["active"], "a")
        self.assertEqual((self.home / ".config/hypr/marker").read_text(), "a")

    def test_unreadable_active_recipe_does_not_block_switching_away(self):
        self.sw.switch("a")
        (self.home / "recipes/a.toml").unlink()           # renamed upstream, say
        self.sw.switch("b")
        c = self.home / ".config"
        self.assertEqual((c / "hypr/marker").read_text(), "b")
        self.assertFalse((c / "quickshell/a").exists())   # a's links still removed

    def test_add_ons_and_apps_are_not_switch_targets(self):
        self.recipe("hud", 'group="addon"\n')
        with self.assertRaises(SystemExit):
            self.sw.switch("hud")
        self.assertFalse((self.home / ".config/hypr").is_symlink())

    def test_runtime_files_not_restored_when_saving_failed(self):
        from shellhub import runtime
        self.sw.switch("a")
        mock.patch.object(runtime, "save", side_effect=OSError("disk full")).start()
        restore = mock.patch.object(runtime, "restore").start()
        self.sw.switch("b")
        restore.assert_not_called()          # would overwrite files that weren't saved
        self.assertEqual(self.sw.read_state()["active"], "b")

    def test_relative_user_link_is_not_ours_whatever_the_cwd(self):
        from shellhub import paths
        c = self.home / ".config"
        (c / "hypr/mine").unlink()
        (c / "hypr").rmdir()
        os.symlink("x/config/hypr", c / "hypr")            # relative, the user's own
        old = os.getcwd()
        try:
            os.chdir(paths.STORE)                          # cwd/x/config/hypr is in the store
            self.assertFalse(self.sw._is_ours(c / "hypr"))
        finally:
            os.chdir(old)
        os.symlink(paths.STORE / "a/config/quickshell/a", c / "qa")
        self.assertTrue(self.sw._is_ours(c / "qa"))

    def test_second_switch_while_one_runs_is_refused(self):
        with self.sw.exclusive("test"):
            with self.assertRaises(SystemExit):
                self.sw.switch("a")
        self.assertFalse((self.home / ".config/hypr").is_symlink())
        self.sw.switch("a")                                # lock released

    def test_parked_originals_never_collide(self):
        from shellhub import paths
        c = self.home / ".config"
        (paths.BASE / "hypr").mkdir(parents=True)          # base already has one
        with mock.patch.object(self.sw.time, "time", return_value=1000):
            self.sw.link_profile("a", ["hypr"], False)     # parks ~/.config/hypr
            (c / "hypr").unlink()
            (c / "hypr").mkdir()
            (c / "hypr/second").write_text("2")
            self.sw.link_profile("a", ["hypr"], False)     # same second: another name
        self.assertEqual((paths.BASE / "hypr.1000/mine").read_text(), "orig")
        self.assertEqual((paths.BASE / "hypr.1000.1/second").read_text(), "2")

    def test_adopt_keeps_a_relative_link_pointing_where_it_did(self):
        from shellhub import paths
        c = self.home / ".config"
        dots = self.home / "dotfiles/hypr"
        dots.mkdir(parents=True)
        (dots / "hyprland.lua").write_text("-- mine")
        (c / "hypr/mine").unlink()
        (c / "hypr").rmdir()
        os.symlink("../dotfiles/hypr", c / "hypr")         # GNU stow style
        self.recipe("mine", 'group="profile"\nadopt=["hypr"]\n[hypr]\nformat="lua"\n', staged=())
        self.sw.adopt("mine")
        self.assertTrue(self.sw._is_ours(c / "hypr"))
        self.assertEqual((c / "hypr/hyprland.lua").read_text(), "-- mine")
        self.assertEqual(os.readlink(paths.STORE / "mine/config/hypr"), str(dots))

    def test_adopt_refuses_before_moving_anything(self):
        from shellhub import paths
        c = self.home / ".config"
        (c / "waybar").mkdir()
        self.recipe("mine", 'group="profile"\nadopt=["waybar", "hypr"]\n[hypr]\nformat="lua"\n', staged=())
        (paths.STORE / "mine/config/hypr").mkdir(parents=True)   # already there
        with self.assertRaises(SystemExit):
            self.sw.adopt("mine")
        self.assertFalse((c / "waybar").is_symlink())             # untouched
        self.assertFalse((c / "hypr").is_symlink())


class FallbackConfigTest(unittest.TestCase):
    """A broken daemons.toml or settings.toml must not stop a switch half-way."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        home = Path(self.td.name)
        from shellhub import paths, switch
        self.sw = switch
        mock.patch.multiple(paths, ROOT=home, STATE=home / "state.json", SETTINGS=home / "settings.toml",
                            LOG=home / "log", PROJECT=home / "proj").start()
        self.home = home

    def tearDown(self):
        mock.patch.stopall()
        self.td.cleanup()

    def test_broken_files_and_entries_are_skipped(self):
        (self.home / "daemons.toml").write_text(
            '[notifications]\nstart = "dunst"\n'           # no match: ignored
            '[idle]\nstart = "x"\nmatch = "("\n'            # bad regex: ignored
            '[wallpaper]\nstart = "swww-daemon"\nmatch = "^swww-daemon$"\n')
        fb = self.sw.fallbacks()
        self.assertEqual(fb["notifications"], self.sw.DEFAULT_FALLBACKS["notifications"])
        self.assertEqual(fb["idle"], self.sw.DEFAULT_FALLBACKS["idle"])
        self.assertEqual(fb["wallpaper"]["start"], "swww-daemon")
        (self.home / "daemons.toml").write_text("[[[ not toml")
        self.assertEqual(self.sw.fallbacks(), self.sw.DEFAULT_FALLBACKS)

    def test_ensure_daemons_survives_bad_settings_and_records_its_fallbacks(self):
        (self.home / "settings.toml").write_text("[daemons\ndisabled = [")
        with mock.patch.object(self.sw, "running", return_value=False), \
             mock.patch.object(self.sw, "hypr_exec", return_value=True), \
             mock.patch.object(self.sw, "DAEMONS", ("polkit",)):
            started = self.sw.ensure_daemons(None)
        self.assertEqual(started, {"polkit": "/usr/libexec/hyprpolkitagent"})
        # recorded even when the caller (the settings center) doesn't write state
        self.assertEqual(self.sw.read_state()["fallbacks"], started)

    def test_hyprctl_missing_or_hung_is_a_failed_exec_not_a_crash(self):
        import subprocess
        with mock.patch.dict(os.environ, {"HYPRLAND_INSTANCE_SIGNATURE": "x"}):
            with mock.patch.object(self.sw.subprocess, "run", side_effect=FileNotFoundError):
                self.assertFalse(self.sw.hypr_exec("true"))
                self.assertEqual(self.sw.hypr_reload(), "hyprctl reload failed")
            with mock.patch.object(self.sw.subprocess, "run",
                                   side_effect=subprocess.TimeoutExpired("hyprctl", 10)):
                self.assertFalse(self.sw.hypr_exec("true"))


class WorkspaceSchemeTest(unittest.TestCase):
    """Windows left on a grid profile's ids (111, 211 …) get 1, 2, 3 … in a
    flat profile; a grid profile renumbers nothing itself (its module does)."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        home = Path(self.td.name)
        from shellhub import paths, switch
        from shellhub.recipe import Recipe
        self.sw, self.Recipe = switch, Recipe
        mock.patch.multiple(paths, ROOT=home, STATE=home / "state.json", LOG=home / "log").start()
        self.sent = []
        wss = ('[{"id": 211, "monitor": "DP-2", "windows": 1}, {"id": 111, "monitor": "DP-1", "windows": 2},'
               ' {"id": 2, "monitor": "DP-1", "windows": 1}, {"name": "special:scratchpad", "monitor": "DP-1"},'
               ' {"id": 121, "monitor": "DP-1", "windows": 1}]')
        mons = '[{"name": "DP-2", "x": 2560}, {"name": "DP-1", "x": 0}]'
        import subprocess

        def hyprctl(*args):
            if args == ("-j", "workspaces"):
                return subprocess.CompletedProcess(args, 0, wss, "")
            if args == ("-j", "monitors"):
                return subprocess.CompletedProcess(args, 0, mons, "")
            self.sent.append(args[1])
            return subprocess.CompletedProcess(args, 0, "ok", "")
        mock.patch.object(switch, "_hyprctl", side_effect=hyprctl).start()
        mock.patch.object(switch, "hypr_running", return_value=True).start()

    def tearDown(self):
        mock.patch.stopall()
        self.td.cleanup()

    def recipe(self, scheme=None):
        data = {"id": "x", "group": "shell"}
        if scheme:
            data["workspaces"] = {"scheme": scheme}
        return self.Recipe("x", data, Path(self.td.name) / "x.toml")

    def test_flat_profile_gets_low_numbers_left_monitor_first(self):
        from shellhub import niri
        with mock.patch.object(niri, "on", return_value=False):
            done = self.sw.flat_workspaces(self.recipe())
        self.assertEqual(done, [(111, 1), (121, 3), (211, 4)])      # 2 is taken
        self.assertIn("hl.dsp.workspace.change_id({ workspace = 111, id = 1 })", self.sent)
        self.assertIn('hl.dsp.workspace.rename({ workspace = 1, name = "1" })', self.sent)

    def test_niri_workspaces_leave_the_grid_to_the_engine(self):
        from shellhub import niri
        with mock.patch.object(niri, "on", side_effect=lambda f: f == "workspaces"):
            self.assertEqual(self.sw.flat_workspaces(self.recipe()), [])
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
