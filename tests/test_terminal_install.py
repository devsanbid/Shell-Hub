"""The terminal installer: selection, the plan it hands to the runner, and
the runner's terminal mode (no GTK, nothing runs)."""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SHELLHUB_DISTRO", "fedora")

from shellhub import installer_plan as ip, recipe  # noqa: E402
from shellhub import terminal_install as ti  # noqa: E402
from shellhub.gui import runner as runner_mod  # noqa: E402


class SelectionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recipes = recipe.all_recipes()
        cls.choices = ti._choices(cls.recipes)
        cls.by_id = {r.id: r for r in cls.choices}

    def numbers(self, rid):
        return next(i for i, r in enumerate(self.choices, 1) if r.id == rid)

    def test_numbers_ranges_and_ids(self):
        a, b = self.choices[0].id, self.choices[1].id
        self.assertEqual(ti.parse_selection(f"1, {b}", self.choices), [a, b])
        self.assertEqual(ti.parse_selection(f"1-2", self.choices), [a, b])

    def test_all_is_only_switchable(self):
        picked = ti.parse_selection("all", self.choices)
        self.assertTrue(picked)
        self.assertTrue(all(self.by_id[i].group in ip.SWITCHABLE for i in picked))
        self.assertNotIn("localsend", picked)       # an app

    def test_unknown_id_is_refused(self):
        with self.assertRaises(ValueError):
            ti.parse_selection("not-a-recipe", self.choices)

    def test_empty_selection(self):
        self.assertEqual(ti.parse_selection("  ", self.choices), [])


class StageableTest(unittest.TestCase):
    def test_system_shell_with_a_generic_base_is_staged(self):
        # Caelestia has no files to copy (the package owns them), but its
        # [hypr] base still becomes a profile that can be switched to.
        r = recipe.load("caelestia")
        self.assertTrue(ip.stageable(r))
        plan = ip.build_plan([r], [], have=set(), run_setup=False)
        self.assertIn("caelestia", plan.profiles)
        self.assertIn("stage:caelestia", [s.id for s in plan.steps])


class TerminalRunnerTest(unittest.TestCase):
    def test_terminal_mode_uses_sudo_and_no_askpass(self):
        r = runner_mod.Runner(ip.Plan([], {}, [], [], []), lambda ev: None,
                              dry_run=True, terminal=True)
        self.assertEqual(r.root_cmd, ["sudo", "bash"])
        self.assertNotIn("SUDO_ASKPASS", r.env)

    def test_gui_mode_still_uses_pkexec(self):
        r = runner_mod.Runner(ip.Plan([], {}, [], [], []), lambda ev: None,
                              dry_run=True)
        self.assertEqual(r.root_cmd, ["pkexec", "/usr/bin/bash"])
        self.assertIn("SUDO_ASKPASS", r.env)


if __name__ == "__main__":
    unittest.main()
