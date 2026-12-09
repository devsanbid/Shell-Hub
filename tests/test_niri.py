"""shell-hub's Niri features: the engine (common/niri.lua) against a fake
Hyprland (tests/niri_mock.lua), and the switches as Python reads them."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT = Path(__file__).resolve().parent.parent


class EngineTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("lua"), "no lua")
    def test_mock_hyprland(self):
        res = subprocess.run(
            ["lua", str(PROJECT / "tests/niri_mock.lua"), str(PROJECT / "common"),
             str(PROJECT / "profiles/kooldots-niri/hypr/UserConfigs")],
            capture_output=True, text=True, timeout=60)
        fails = [l for l in res.stdout.splitlines() if l.startswith("FAIL")]
        self.assertEqual(res.returncode, 0, "\n".join(fails) or res.stdout[-2000:] + res.stderr[-2000:])

    @unittest.skipUnless(shutil.which("luac"), "no luac")
    def test_lua_compiles(self):
        for f in ("common/niri.lua", "common/niri_options.lua", "common/global_apply.lua",
                  "profiles/kooldots-niri/hypr/UserConfigs/niri_workspaces.lua",
                  "profiles/kooldots-niri/hypr/UserConfigs/niri_options.lua"):
            res = subprocess.run(["luac", "-p", str(PROJECT / f)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f + ": " + res.stderr)


class FeaturesTest(unittest.TestCase):
    def setUp(self):
        from shellhub import niri, paths
        self.niri = niri
        self.td = tempfile.TemporaryDirectory()
        self.common = Path(self.td.name)
        mock.patch.object(paths, "COMMON", self.common).start()

    def tearDown(self):
        mock.patch.stopall()
        self.td.cleanup()

    def write(self, text):
        (self.common / "niri.lua").write_text("return {}\n")
        (self.common / "niri_options.lua").write_text(text)

    def test_all_off_without_the_engine(self):
        self.assertEqual(self.niri.features(), dict.fromkeys(self.niri.FEATURES, False))

    def test_shipped_defaults(self):
        shutil.copy(PROJECT / "common/niri_options.lua", self.common / "niri_options.lua")
        (self.common / "niri.lua").write_text("return {}\n")
        self.assertEqual(self.niri.features(),
                         {"workspaces": True, "overview": True, "columns": False, "touches": True})

    def test_missing_switch_has_its_default_and_overview_needs_workspaces(self):
        self.write("return { features = { workspaces = false, columns = true } }\n")
        f = self.niri.features()
        self.assertEqual(f, {"workspaces": False, "overview": False, "columns": True, "touches": True})

    def test_unreadable_file_gives_the_defaults(self):
        self.write("return { features = { \n")
        self.assertEqual(self.niri.features(), self.niri.DEFAULTS | {"overview": True})



class MarkingTest(unittest.TestCase):
    """A shell's own keybind on a Niri key shows in red; a global bind wins."""

    def setUp(self):
        from shellhub import niri, paths
        self.td = tempfile.TemporaryDirectory()
        common = Path(self.td.name)
        (common / "niri.lua").write_text("return {}\n")
        (common / "niri_options.lua").write_text(
            'return { features = { workspaces = true, columns = false },\n'
            '  unbind_with_workspaces = { { "SUPER", "code:19" } },\n'
            '  binds = {\n'
            '    { mods = "SUPER", key = "code:10", action = "workspace_row", arg = 1, desc = "Row 1" },\n'
            '    { mods = "SUPER SHIFT", key = "code:10", action = "move_window_to_row", arg = 1, desc = "To row 1" },\n'
            '    { mods = "SUPER", key = "minus", action = "layout", feature = "columns", desc = "Narrower column" },\n'
            '  } }\n')
        mock.patch.object(paths, "COMMON", common).start()

    def tearDown(self):
        mock.patch.stopall()
        self.td.cleanup()

    def feat(self, mods, key, repo="x"):
        from shellhub.registry import Feature
        return Feature(id=f"{repo}/{mods}{key}", title="t", section="Keybinds", repo=repo, kind="keybind",
                       value={"mods": mods, "key": key}, adapter="lua_table")

    def test_combos_cover_digits_and_shifted_symbols(self):
        from shellhub import registry
        c = registry.niri_combos()
        self.assertIn(registry.combo("SUPER", "1"), c)
        self.assertIn(registry.combo("SUPER SHIFT", "exclam"), c)
        self.assertIn(registry.combo("SUPER", "0"), c)                 # the 10th workspace key, off
        self.assertNotIn(registry.combo("SUPER", "minus"), c)          # columns is off

    def test_shell_binds_marked_and_global_wins(self):
        from shellhub import registry
        fs = [self.feat("SUPER", "1"), self.feat("SUPER SHIFT", "code:10"), self.feat("SUPER", "minus"),
              self.feat("SUPER", "0")]
        g = {"hyprland": {}, "binds": [{"mods": "SUPER", "key": "0", "action": "exec", "arg": "foot", "desc": "Terminal"}]}
        registry.mark_global(fs, g, {}, registry.niri_combos())
        self.assertIn("Niri keybind “Row 1”", fs[0].overridden)
        self.assertIn("“To row 1”", fs[1].overridden)
        self.assertEqual(fs[2].overridden, "")
        self.assertIn("global keybind “Terminal”", fs[3].overridden)


class OwnSettingsTest(unittest.TestCase):
    def test_every_shell_listed_and_well_formed(self):
        from shellhub import own_settings
        from shellhub.recipe import all_recipes
        ids = {r.id for r in all_recipes() if r.switchable}
        t = own_settings.table()
        self.assertFalse(set(t) - ids, "entries for shells that don't exist")
        self.assertEqual(ids - set(t), {"linuxmobile"})            # nothing that works there
        for rid, v in t.items():
            for e in v["open"]:
                self.assertTrue(e["label"] and e["cmd"].strip(), rid)
                self.assertIsInstance(e["running"], bool, rid)

    def test_running_ones_only_for_the_active_shell(self):
        from shellhub import own_settings
        self.assertEqual([e["label"] for e in own_settings.entries("end-4", "noctalia")], ["Settings app"])
        self.assertEqual(len(own_settings.entries("end-4", "end-4")), 3)
        self.assertEqual(own_settings.entries("noctalia", "end-4"), [])


if __name__ == "__main__":
    unittest.main()
