"""shellhub.spelling and tools/us_spelling.py: American spelling, names kept."""
import importlib.util
import unittest
from pathlib import Path

from shellhub.spelling import american

_spec = importlib.util.spec_from_file_location(
    "us_spelling", Path(__file__).resolve().parent.parent / "tools" / "us_spelling.py")
us = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(us)


class AmericanTest(unittest.TestCase):
    def test_words_and_case(self):
        self.assertEqual(american("Favourite Apps"), "Favorite Apps")
        self.assertEqual(american("Background › Visualiser"), "Background › Visualizer")
        self.assertEqual(american("COLOUR, grey, Cancelled"), "COLOR, gray, Canceled")
        self.assertEqual(american("Prioritise and organised"), "Prioritize and organized")

    def test_leaves_other_words(self):
        for t in ("Greystar", "colorshell", "analyses of the data", "behavioural"):
            self.assertEqual(american(t), t)

    def test_shown_text_keeps_names(self):
        t = "Schemes in ~/.config/caelestia-colours, key background.visualiser, bind_behaviour."
        self.assertEqual(american(t), t)
        self.assertEqual(american("the colour."), "the color.")

    def test_names_mode_converts_joined_words(self):
        self.assertEqual(american("settings-centre review", names=True), "settings-center review")


class ToolTest(unittest.TestCase):
    def test_code_keeps_protected_names(self):
        src = ('patches = ["ambxst/border-colour-quotes.patch"]  # border colours\n'
               'id = "caelestia-colours"  # CaelestiaColours colour editor\n'
               'local b = niri.bind_behaviour or {}\n')
        out = us.convert_code(src)
        self.assertIn("border-colour-quotes.patch", out)
        self.assertIn("# border colors", out)
        self.assertIn('"caelestia-colours"', out)
        self.assertIn("CaelestiaColours color editor", out)
        self.assertIn("niri.bind_behavior", out)

    def test_markdown_keeps_code_links_and_quotes(self):
        src = ('---\ntags: [colour]\n---\n'
               'The settings centre, `bind_behaviour`, [[upstream#Licence summary]], '
               '"my colour", https://x.org/colour\n')
        out = us.convert_md(src)
        self.assertTrue(out.startswith("---\ntags: [colour]\n---\n"))
        self.assertIn("The settings center", out)
        for kept in ("`bind_behaviour`", "[[upstream#Licence summary]]", '"my colour"', "https://x.org/colour"):
            self.assertIn(kept, out)


if __name__ == "__main__":
    unittest.main()
