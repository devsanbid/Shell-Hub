"""Keyboard languages (shellhub.keyboard): the xkb list, where the current
languages come from, and writing them into the global layer."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shellhub import global_layer as G, keyboard as K, paths

HAVE_LUA = shutil.which("lua") is not None

LST = """! model
  pc105           Generic 105-key PC
! layout
  us              English (US)
  ro              Romanian
  de              German
! variant
  intl            us: English (US, intl., with dead keys)
  std             ro: Romanian (standard)
! option
  grp:win_space_toggle Win+Space
"""


class RulesTest(unittest.TestCase):
    def test_parse(self):
        layouts, variants = K.parse_rules(LST)
        self.assertEqual(layouts, {"us": "English (US)", "ro": "Romanian", "de": "German"})
        self.assertEqual(variants["ro"], [("std", "Romanian (standard)")])
        self.assertNotIn("pc105", layouts)

    def test_switch_keys_are_data(self):
        opts = [k["option"] for k in K.switch_keys()]
        self.assertIn("grp:win_space_toggle", opts)
        self.assertIn("", opts)            # "None" is a choice


@unittest.skipUnless(HAVE_LUA, "no lua")
class LayerTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.p = mock.patch.object(paths, "COMMON", Path(self.td.name))
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.td.cleanup()

    def test_from_common_layer_first(self):
        c = {"kb_layout": "us,ro", "kb_variant": ",std", "kb_options": "grp:win_space_toggle,ctrl:nocaps"}
        cur = K.current(G.load(), common=c)
        self.assertFalse(cur["is_global"])
        self.assertEqual(cur["languages"], [("us", ""), ("ro", "std")])
        self.assertEqual(cur["switch"], "grp:win_space_toggle")
        self.assertEqual(cur["other"], ["ctrl:nocaps"])

    def test_default_when_nothing_set(self):
        self.assertEqual(K.current(G.load(), common={})["languages"], [("us", "")])

    def test_save_keeps_other_options_and_reset(self):
        K.save([("us", ""), ("de", "nodeadkeys")], "grp:alt_shift_toggle", ["compose:ralt"])
        g = G.load()
        self.assertEqual(g["hyprland"]["input"],
                         {"kb_layout": "us,de", "kb_variant": ",nodeadkeys",
                          "kb_options": "grp:alt_shift_toggle,compose:ralt"})
        cur = K.current(g, common={"kb_layout": "fr"})
        self.assertTrue(cur["is_global"])
        self.assertEqual(cur["languages"], [("us", ""), ("de", "nodeadkeys")])
        G.set_hypr("input:sensitivity", 0.5)
        K.reset()
        self.assertEqual(G.load()["hyprland"]["input"], {"sensitivity": 0.5})

    def test_save_refuses_bad_values(self):
        with self.assertRaises(ValueError):
            K.save([], "", [])
        with self.assertRaises(ValueError):
            K.save([("us\"; os.exit()", "")], "", [])
        with self.assertRaises(ValueError):
            K.save([("us", "")], "grp:x,y", [])

    def test_card_options_left_out_of_plain_list(self):
        self.assertEqual(K.options(), {"input:kb_layout", "input:kb_variant", "input:kb_options"})


if __name__ == "__main__":
    unittest.main()
