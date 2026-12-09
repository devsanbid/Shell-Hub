"""shellhub.settings_key: the settings center key, left to shells that use it."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shellhub import settings_key as sk

DARKSHADOW = [
    {"modmask": 64, "key": "C", "submap": "", "mouse": False, "dispatcher": "HL.Dispatcher(close)", "arg": "10"},
    {"modmask": 64, "key": "I", "submap": "resize", "mouse": False, "dispatcher": "x", "arg": ""},
    {"modmask": 72, "key": "I", "submap": "", "mouse": False, "dispatcher": "x", "arg": ""},
]
END4 = DARKSHADOW + [{"modmask": 64, "key": "i", "submap": "", "mouse": False,
                      "description": "App: Settings app", "dispatcher": "HL.Dispatcher(exec_cmd)", "arg": "7"}]


class ParseTest(unittest.TestCase):
    def test_combos(self):
        self.assertEqual(sk.parse("SUPER + I"), (64, "I"))
        self.assertEqual(sk.parse("SUPER ALT+i".replace(" ", " + ")), (72, "i"))
        self.assertEqual(sk.parse("I"), (0, "I"))

    def test_bad_modifier(self):
        with self.assertRaises(ValueError):
            sk.parse("HYPER + I")


class PickTest(unittest.TestCase):
    def test_free_in_shell_without_super_i(self):
        # Super+I in another submap and Super+Alt+I don't count
        self.assertEqual(sk.pick(["SUPER + I"], DARKSHADOW), ("SUPER + I", []))

    def test_shell_keeps_its_own_key(self):
        combo, taken = sk.pick(["SUPER + I"], END4)
        self.assertIsNone(combo)
        self.assertEqual(taken[0][1]["description"], "App: Settings app")

    def test_next_combo_when_taken(self):
        # Super+Alt+I is taken in END4 too: nothing free
        combo, taken = sk.pick(["SUPER + I", "SUPER + ALT + I"], END4)
        self.assertIsNone(combo)
        self.assertEqual(len(taken), 2)
        self.assertEqual(sk.pick(["SUPER + I", "SUPER + SHIFT + I"], END4)[0], "SUPER + SHIFT + I")


class BindLuaTest(unittest.TestCase):
    def test_quotes_any_command(self):
        lua = sk.bind_lua("SUPER + I", "$HOME/x/shell-hub settings")
        self.assertIn('hl.bind([==[SUPER + I]==], hl.dsp.exec_cmd([==[$HOME/x/shell-hub settings]==])', lua)
        self.assertIn("description = [==[shell-hub settings]==]", lua)


class RunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": self.tmp.name})
        p.start()
        self.addCleanup(p.stop)
        self.calls = []

    def _run(self, binds_seq, opts, dry=False):
        seq = list(binds_seq)

        def fake(cmd, **kw):
            self.calls.append(cmd)
            if cmd[:3] == ["hyprctl", "-j", "binds"]:
                return mock.Mock(returncode=0, stdout=json.dumps(seq.pop(0) if len(seq) > 1 else seq[0]))
            return mock.Mock(returncode=0, stdout="ok")

        with mock.patch.object(sk, "options", return_value=opts), \
                mock.patch.object(sk.subprocess, "run", side_effect=fake):
            return sk.run(dry=dry, wait=0)

    def test_binds_when_free(self):
        bound = DARKSHADOW + [{"modmask": 64, "key": "I", "submap": "", "description": sk.DESC}]
        rc = self._run([DARKSHADOW, bound], {"settings_keys": ["SUPER + I"], "shell_hub": "$HOME/sh"})
        self.assertEqual(rc, 0)
        evals = [c for c in self.calls if c[:2] == ["hyprctl", "eval"]]
        self.assertEqual(len(evals), 1)
        lua = (Path(self.tmp.name) / "shell-hub-settings-key.lua").read_text()
        self.assertIn("$HOME/sh settings", lua)

    def test_leaves_shells_key_alone(self):
        rc = self._run([END4], {"settings_keys": ["SUPER + I"], "shell_hub": "$HOME/sh"})
        self.assertEqual(rc, 0)
        self.assertFalse([c for c in self.calls if c[:2] == ["hyprctl", "eval"]])

    def test_already_bound_runs_once(self):
        bound = DARKSHADOW + [{"modmask": 64, "key": "I", "submap": "", "description": sk.DESC}]
        self._run([bound], {"settings_keys": ["SUPER + I"], "shell_hub": "$HOME/sh"})
        self.assertFalse([c for c in self.calls if c[:2] == ["hyprctl", "eval"]])

    def test_dry_and_off(self):
        self._run([DARKSHADOW], {"settings_keys": ["SUPER + I"]}, dry=True)
        self._run([DARKSHADOW], {"settings_keys": []})
        self._run([DARKSHADOW], {"enabled": False, "settings_keys": ["SUPER + I"]})
        self.assertFalse([c for c in self.calls if c[:2] == ["hyprctl", "eval"]])

    def test_hyprland_unreachable(self):
        with mock.patch.object(sk, "options", return_value={"settings_keys": ["SUPER + I"]}), \
                mock.patch.object(sk.subprocess, "run", return_value=mock.Mock(returncode=1, stdout="")):
            self.assertEqual(sk.run(wait=0), 1)


if __name__ == "__main__":
    unittest.main()
