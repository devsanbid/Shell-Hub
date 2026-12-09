"""shellhub.wallpaper: each shell's own picture, the changer, json-set, and
the data file every switchable shell is listed in."""
import json
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from shellhub import global_layer as G, paths, wallpaper as W

HAVE_LUA = shutil.which("lua") is not None


def picture(path: Path, size=(1920, 1080), flat=False):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", size, (60, 60, 60))
    if not flat:
        d = ImageDraw.Draw(im)
        w = size[0] // 4                    # big blocks: still there in a thumbnail
        d.rectangle([w, 0, 2 * w, size[1]], fill=(250, 250, 250))
    im.save(path)


@unittest.skipUnless(HAVE_LUA, "no lua")
class AssignTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        root = Path(self.td.name)
        self.pics = root / "pics"
        self.pics.mkdir()
        for n in ("a.jpg", "b.png", "c.jpg", "d.jpg", "e.jpg", "f.jpg"):
            picture(self.pics / n)
        picture(self.pics / "anime-girl.jpg")
        picture(self.pics / "flat.jpg", flat=True)
        picture(self.pics / "small.jpg", size=(800, 600))
        (self.pics / "notes.md").write_text("x")
        (root / "common").mkdir()
        self.p = [mock.patch.object(paths, "COMMON", root / "common"),
                  mock.patch.object(W, "specs", return_value={
                      "s1": {"set": "x"}, "s2": {"set": "x"}, "s3": {"set": "x"}, "s4": {"set": "x"},
                      "none": {"none": "can't"}})]
        for x in self.p:
            x.start()
        G.set_value("wallpaper.folder", str(self.pics))

    def tearDown(self):
        for x in self.p:
            x.stop()
        self.td.cleanup()

    def test_distinct_and_skips(self):
        got = W.assign(["s1", "s2", "s3", "s4", "none"])
        self.assertEqual(set(got), {"s1", "s2", "s3", "s4"})
        self.assertEqual(len(set(got.values())), 4)
        for name in got.values():
            self.assertNotIn(name, ("anime-girl.jpg", "flat.jpg", "small.jpg", "notes.md"))
        self.assertEqual(G.load()["shell_wallpapers"], got)

    def test_keeps_what_is_set(self):
        G.set_value("shell_wallpapers.s1", "flat.jpg")          # chosen by hand: kept
        G.set_value("shell_wallpapers.s2", "gone.jpg")          # not there any more: replaced
        got = W.assign(["s1", "s2"])
        self.assertEqual(got["s1"], "flat.jpg")
        self.assertNotIn(got["s2"], ("gone.jpg", "flat.jpg"))

    def test_a_full_path_elsewhere_is_kept(self):
        other = Path(self.td.name) / "elsewhere.jpg"
        picture(other)
        self.assertEqual(W.stored_name(str(other)), str(other))
        self.assertEqual(W.stored_name(str(self.pics / "a.jpg")), "a.jpg")
        G.set_value("shell_wallpapers.s1", str(other))
        self.assertEqual(W.picture_for("s1"), other)

    def test_change_steps_in_order(self):
        G.set_value("wallpaper.change", "order")
        G.set_value("shell_wallpapers.s1", "a.jpg")
        G.set_value("shell_wallpapers.s2", "b.png")
        with mock.patch.object(W, "active", return_value="s1"), \
                mock.patch.object(W, "apply", return_value=[]) as ap:
            W.change()
        self.assertEqual(G.load()["shell_wallpapers"]["s1"], "c.jpg")   # b.png is s2's
        ap.assert_called_once()


class NextTest(unittest.TestCase):
    NAMES = ["a.jpg", "B.jpg", "c.jpg"]

    def test_order_wraps_and_skips_taken(self):
        self.assertEqual(W.next_name("a.jpg", self.NAMES, "order"), "B.jpg")
        self.assertEqual(W.next_name("c.jpg", self.NAMES, "order"), "a.jpg")
        self.assertEqual(W.next_name("a.jpg", self.NAMES, "order", {"B.jpg"}), "c.jpg")

    def test_random_is_another(self):
        for _ in range(20):
            self.assertNotEqual(W.next_name("a.jpg", self.NAMES, "random"), "a.jpg")


class RunTest(unittest.TestCase):
    def test_render_quotes(self):
        out = W.render("set {path} && x {hex} {shellhub}", path="/p/a b's.jpg", hex="#112233")
        self.assertIn("'/p/a b'\"'\"'s.jpg'", out)
        self.assertIn("'#112233'", out)
        self.assertIn(W.SHELLHUB, out)

    def test_json_set(self):
        with tempfile.TemporaryDirectory() as td:
            real = Path(td) / "store.json"
            real.write_text('{"keep": 1, "theme": {"policy": "wallpaper"}}')
            link = Path(td) / "settings.json"
            link.symlink_to(real)
            W.json_set(str(link), ["theme.policy", "fixed", "theme.customColors", "#ff0000",
                                   "accentFromWallpaper", "false", "n", "3", "empty", ""])
            self.assertTrue(link.is_symlink())                      # followed, not replaced
            self.assertEqual(json.loads(real.read_text()), {
                "keep": 1, "theme": {"policy": "fixed", "customColors": "#ff0000"},
                "accentFromWallpaper": False, "n": 3, "empty": ""})
            with self.assertRaises(ValueError):
                W.json_set(str(link), ["odd"])


class SettleTest(unittest.TestCase):
    """A picture a shell's daemon replaced at start (its cache) is set again."""

    def test_set_again_until_it_shows(self):
        answers = iter([(False, ""), (True, "set"), (True, "")])     # check no, set, check yes
        calls = []

        def fake_run(rid, cmd, timeout=120):
            calls.append(cmd)
            return next(answers)
        s = {"set": "show {path}", "check": "showing {path}"}
        with mock.patch.object(W, "run", side_effect=fake_run), mock.patch.object(W, "active", return_value="x"), \
                mock.patch.object(W, "log"):
            ok, _ = W.settle("x", s, Path("/p/a.jpg"), pause=0)
        self.assertTrue(ok)
        self.assertEqual(calls, ["showing /p/a.jpg", "show /p/a.jpg", "showing /p/a.jpg"])

    def test_stops_when_another_shell_is_active(self):
        with mock.patch.object(W, "run") as r, mock.patch.object(W, "active", return_value="other"):
            ok, out = W.settle("x", {"set": "a", "check": "b"}, Path("/p/a.jpg"), pause=0)
        self.assertFalse(ok)
        r.assert_not_called()


class DataTest(unittest.TestCase):
    """data/shell_wallpapers.toml lists every switchable shell, each with a
    way to set its picture or the reason there's none."""

    def test_every_shell_listed(self):
        from shellhub.recipe import all_recipes
        data = tomllib.loads(W.DATA.read_text())
        shells = {r.id for r in all_recipes() if r.switchable}
        self.assertEqual(shells - set(data), set())
        for rid, s in data.items():
            self.assertTrue(s.get("set") or s.get("none"), rid)
            self.assertTrue(s.get("accent") or s.get("no_accent"), rid)
            for k in s:
                self.assertIn(k, ("set", "check", "accent", "accent_off", "none", "no_accent", "shows",
                                  "replaces_picture", "replaces_accent", "replaces_changer"), f"{rid}: {k}")
            if "check" in s:
                self.assertIn("{path}", s["check"], rid)
            if "{path}" not in s.get("set", "{path}"):
                self.fail(f"{rid}: set never uses {{path}}")

    def test_helpers_exist(self):
        import os
        import re
        data = tomllib.loads(W.DATA.read_text())
        for rid, s in data.items():
            for cmd in (s.get("set", ""), s.get("check", ""), s.get("accent", "")):
                for name in re.findall(r"\{helpers\}/([\w.-]+)", cmd):
                    f = W.HELPERS / name
                    self.assertTrue(f.is_file() and os.access(f, os.X_OK), f"{rid}: {f}")
        self.assertIn(str(W.HELPERS), W.render("{helpers}/x {path}", path="/p"))


if __name__ == "__main__":
    unittest.main()
