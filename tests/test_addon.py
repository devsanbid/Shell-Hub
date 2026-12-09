"""Add-ons in a fake home: overlays go into the profile's staged tree (never
through its symlink into the store), seeds give a system-installed shell a
user copy, disabling leaves no files behind; re-staging drops files an
earlier stage built and keeps the ones the shell wrote."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shellhub import paths


class AddonTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        home = Path(self.td.name)
        self.home = home
        os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
        mock.patch.multiple(
            paths, HOME=home, CONFIG=home / ".config", ROOT=home / ".config/shell-hub",
            STORE=home / ".config/shell-hub/profiles", BASE=home / ".config/shell-hub/base",
            STATE=home / ".config/shell-hub/state.json", SETTINGS=home / ".config/shell-hub/settings.toml",
            LOG=home / ".config/shell-hub/switch.log", LOGS=home / ".config/shell-hub/logs",
            RECIPES=home / "recipes",
            UPSTREAM=home / "upstream").start()
        R = home / "recipes"
        R.mkdir()

        def repo(name, files):
            d = home / "upstream" / name
            for rel, text in files.items():
                (d / rel).parent.mkdir(parents=True, exist_ok=True)
                (d / rel).write_text(text)
            subprocess.run(["git", "init", "-q", str(d)], check=True)

        # a shell that owns quickshell/shell, and its fork that owns nothing
        repo("me__shell", {"qml/shell.qml": "Shell {}", "qml/bg/Background.qml": "Plain {}"})
        (R / "shell.toml").write_text('id="shell"\ngroup="shell"\nupstream="me/shell"\n'
                                      '[[files]]\nfrom="qml"\nto="quickshell/shell"\n')
        (R / "sys.toml").write_text('id="sys"\ngroup="shell"\nupstream="me/shell"\n')
        # the system copy plain `sys` runs from
        self.etc = home / "etc/quickshell/shell"
        (self.etc / "bg").mkdir(parents=True)
        (self.etc / "shell.qml").write_text("System {}")
        (self.etc / "bg/Background.qml").write_text("System bg {}")
        # the add-on: replaces bg/Background.qml, adds its own app
        repo("me__hud", {"bg/Background.qml": "Hud {}", "app/main.qml": "App {}"})
        (R / "hud.toml").write_text(
            'id="hud"\ngroup="addon"\nupstream="me/hud"\n'
            f'[addon]\nattach="all"\nseed={{ "quickshell/shell" = "{self.etc}" }}\n'
            '[[files]]\nfrom="bg"\nto="quickshell/shell/bg"\n'
            '[[files]]\nfrom="app"\nto="quickshell/hud"\n')
        from shellhub import addon, recipe, stage, switch
        self.addon, self.recipe, self.stage, self.sw = addon, recipe, stage, switch
        mock.patch.object(switch, "hypr_reload", return_value="").start()
        mock.patch.object(switch, "hypr_exec", return_value=True).start()
        mock.patch.object(switch, "stop", return_value=[]).start()
        stage.stage(recipe.load("shell"))

    def tearDown(self):
        mock.patch.stopall()
        self.td.cleanup()

    def bg(self, rid):
        return (paths.STORE / rid / "config/quickshell/shell/bg/Background.qml").read_text()

    def test_split(self):
        a = self.recipe.load("hud")
        self.assertEqual(self.addon.split(a, self.recipe.load("shell")),
                         (["quickshell/hud"], ["quickshell/shell/bg"]))
        self.assertEqual(self.addon.split(a, self.recipe.load("sys")),
                         (["quickshell/shell", "quickshell/hud"], []))

    def test_overlay_goes_into_the_profile_tree_and_back_out(self):
        self.sw.write_state({"active": "shell", "owned": ["quickshell/shell"]})
        self.sw.link_profile("shell", ["quickshell/shell"], False)
        self.addon.enable("hud")
        self.assertEqual(self.bg("shell"), "Hud {}")
        live = paths.CONFIG / "quickshell/shell"
        self.assertTrue(live.is_symlink())                       # still the profile's link
        self.assertFalse((live / "bg").is_symlink())             # nothing linked through it
        self.assertTrue((paths.CONFIG / "quickshell/hud").is_symlink())
        self.assertFalse(paths.BASE.exists())                    # nothing moved to base
        self.addon.disable("hud")
        self.assertEqual(self.bg("shell"), "Plain {}")
        self.assertFalse((paths.CONFIG / "quickshell/hud").exists())
        self.assertEqual(self.sw.read_state()["addons"]["shell"], [])

    def test_disabling_what_is_not_enabled_touches_nothing(self):
        self.sw.write_state({"active": "shell", "owned": ["quickshell/shell"]})
        mine = paths.CONFIG / "quickshell/hud"
        mine.mkdir(parents=True)                     # the user's own folder of that name
        with self.assertRaises(SystemExit):
            self.addon.disable("hud")
        self.sw.stop.assert_not_called()
        self.assertTrue(mine.is_dir())

    def test_missing_addon_recipe_is_skipped_by_switch(self):
        self.sw.write_state({"active": "shell", "addons": {"shell": ["gone", "hud"]}})
        self.assertEqual([a for a, _ in self.addon.addon_paths("shell")], ["hud"])

    def test_loader_removed_with_the_last_addon(self):
        hypr = paths.STORE / "shell/config/hypr"
        hypr.mkdir(parents=True)
        (hypr / "hyprland.lua").write_text("-- mine\n")
        self.addon.write_addons_lua("shell", ["hud"])
        self.assertIn("shellhub_addons.lua", (hypr / "hyprland.lua").read_text())
        self.addon.write_addons_lua("shell", [])
        self.assertEqual((hypr / "hyprland.lua").read_text(), "-- mine\n")
        self.assertFalse((hypr / "shellhub_addons.lua").exists())

    def test_seed_gives_a_full_copy(self):
        self.sw.write_state({"active": "sys", "owned": []})
        self.addon.enable("hud")
        live = paths.CONFIG / "quickshell/shell"
        self.assertTrue(live.is_symlink())
        self.assertEqual((live / "shell.qml").read_text(), "System {}")     # from the seed
        self.assertEqual((live / "bg/Background.qml").read_text(), "Hud {}")
        self.assertEqual(self.addon.addon_paths("sys")[0][1], ["quickshell/shell", "quickshell/hud"])
        self.addon.disable("hud")
        self.assertFalse(live.exists() or live.is_symlink())

    def test_restage_drops_built_files_keeps_runtime_ones(self):
        q = paths.STORE / "shell/config/quickshell/shell"
        (q / "colours.json").write_text("{}")                    # written by the shell
        m = json.loads((paths.STORE / "shell/manifest.json").read_text())
        self.assertIn("config/quickshell/shell/shell.qml", m["files"])
        os.remove(self.home / "upstream/me__shell/qml/shell.qml")    # removed upstream
        self.stage.stage(self.recipe.load("shell"))
        self.assertTrue((q / "colours.json").exists())
        self.assertFalse((q / "shell.qml").exists())

    def test_restage_keeps_edits_upstream_did_not_change(self):
        q = paths.STORE / "shell/config/quickshell/shell"
        (q / "shell.qml").write_text("Shell { height: 32 }")       # settings center / by hand
        m = self.stage.stage(self.recipe.load("shell"))
        self.assertEqual((q / "shell.qml").read_text(), "Shell { height: 32 }")
        self.assertTrue(any("kept your edits to 1" in l for l in m["log"]))
        # still an edit against the new baseline next time
        self.stage.stage(self.recipe.load("shell"))
        self.assertEqual((q / "shell.qml").read_text(), "Shell { height: 32 }")

    def test_restage_conflict_keeps_upstream_and_saves_the_edit(self):
        q = paths.STORE / "shell/config/quickshell/shell"
        (q / "shell.qml").write_text("Shell { height: 32 }")
        (self.home / "upstream/me__shell/qml/shell.qml").write_text("Shell2 {}")
        m = self.stage.stage(self.recipe.load("shell"))
        self.assertEqual((q / "shell.qml").read_text(), "Shell2 {}")
        c = paths.STORE / "shell/conflicts/config/quickshell/shell/shell.qml"
        self.assertEqual(c.read_text(), "Shell { height: 32 }")
        self.assertTrue(any(l.startswith("WARNING upstream changed") for l in m["log"]))
        self.stage.stage(self.recipe.load("shell"))
        self.assertTrue(c.exists())                                # survives the next stage

    def test_restage_of_an_old_store_uses_mtimes(self):
        q = paths.STORE / "shell/config/quickshell/shell"
        mf = paths.STORE / "shell/manifest.json"
        m = json.loads(mf.read_text())
        del m["files"]
        m["staged"] = "2026-01-01 00:00:00"
        mf.write_text(json.dumps(m))
        old = 1767225600 - 3 * 86400                              # days before "staged"
        os.utime(q / "shell.qml", (old, old))
        (q / "colours.json").write_text("{}")                     # now: after "staged"
        os.remove(self.home / "upstream/me__shell/qml/shell.qml")
        self.stage.stage(self.recipe.load("shell"))
        self.assertTrue((q / "colours.json").exists())
        self.assertFalse((q / "shell.qml").exists())


if __name__ == "__main__":
    unittest.main()
