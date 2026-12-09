"""shellhub.gpu: the graphics card choice and the vendor variables it turns off."""
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from shellhub import gpu, paths

TABLE = {
    "amd": {"label": "AMD", "pci": "0x1002", "vars": {"LIBVA_DRIVER_NAME": "radeonsi"}},
    "nvidia": {"label": "NVIDIA", "pci": "0x10de",
               "vars": {"LIBVA_DRIVER_NAME": "nvidia", "GBM_BACKEND": "nvidia-drm", "NVD_BACKEND": "*"}},
}
CONF = '''hl.env("GDK_BACKEND", "wayland,x11,*")
-- NVIDIA specific
hl.env("LIBVA_DRIVER_NAME", "nvidia")
hl.env("NVD_BACKEND", "direct") -- VA-API
if nvidia then
    hl.env("GBM_BACKEND", "nvidia-drm")
end
hl.env("LIBVA_DRIVER_NAME", "radeonsi")'''


class ApplyTextTest(unittest.TestCase):
    def test_amd_turns_nvidia_lines_off_and_back(self):
        new, off, on = gpu.apply_text(CONF, "amd", TABLE)
        self.assertEqual((off, on), (2, 0))
        lines = new.split("\n")
        self.assertEqual(lines[2], gpu.MARK + 'hl.env("LIBVA_DRIVER_NAME", "nvidia")')
        self.assertEqual(lines[3], gpu.MARK + 'hl.env("NVD_BACKEND", "direct") -- VA-API')
        self.assertEqual(lines[5], '    hl.env("GBM_BACKEND", "nvidia-drm")')   # inside its own check: left
        self.assertEqual(lines[7], 'hl.env("LIBVA_DRIVER_NAME", "radeonsi")')
        self.assertEqual(gpu.apply_text(new, "amd", TABLE)[1:], (0, 0))       # idempotent
        # NVIDIA chosen later: the marked lines come back, AMD's go off
        back, off, on = gpu.apply_text(new, "nvidia", TABLE)
        self.assertEqual((off, on), (1, 2))
        self.assertIn('\nhl.env("LIBVA_DRIVER_NAME", "nvidia")\n', back)
        self.assertIn(gpu.MARK + 'hl.env("LIBVA_DRIVER_NAME", "radeonsi")', back)
        # no choice: everything back as it was
        self.assertEqual(gpu.apply_text(back, None, TABLE), (CONF, 0, 1))

    def test_other_lines_untouched(self):
        t = 'hl.env("QT_QPA_PLATFORM", "wayland")\nlocal x = 1 hl.env("LIBVA_DRIVER_NAME", "nvidia")\n'
        self.assertEqual(gpu.apply_text(t, "amd", TABLE), (t, 0, 0))


class DetectTest(unittest.TestCase):
    def test_cards_and_suggestion(self):
        with tempfile.TemporaryDirectory() as td:
            drm = Path(td)
            for card, vendor in (("card0", "0x1002"), ("card1", "0x10de"), ("card2", "0x8086")):
                (drm / card / "device").mkdir(parents=True)
                (drm / card / "device" / "vendor").write_text(vendor + "\n")
            (drm / "card0-DP-1").mkdir()                  # a connector, skipped
            self.assertEqual(gpu.detect(drm, TABLE), ["amd", "nvidia"])
        self.assertEqual(gpu.suggested(["amd", "nvidia"]), "amd")   # hybrid: the other card
        self.assertEqual(gpu.suggested(["nvidia"]), "nvidia")
        self.assertIsNone(gpu.suggested([]))

    def test_shipped_table_parses(self):
        t = gpu.vendors()
        self.assertIn("amd", t)
        self.assertIn("nvidia", t)
        for v in t.values():
            self.assertTrue(v["label"] and v["pci"].startswith("0x") and v["vars"])


class ChoiceTest(unittest.TestCase):
    def test_set_choice_keeps_the_rest(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "settings.toml"
            self.assertIsNone(gpu.chosen(f))
            f.write_text('[daemons]\ndisabled = ["clipboard"]\n')
            gpu.set_choice("amd", f)
            self.assertEqual(gpu.chosen(f), "amd")
            gpu.set_choice("nvidia", f)
            d = tomllib.loads(f.read_text())
            self.assertEqual(d, {"daemons": {"disabled": ["clipboard"]}, "system": {"gpu": "nvidia"}})
            with self.assertRaises(ValueError):
                gpu.set_choice("voodoo", f)

    def test_apply_store_skips_symlinks_and_temp_dirs(self):
        with tempfile.TemporaryDirectory() as td:
            store = Path(td) / "profiles"
            (store / "a" / "config" / "hypr").mkdir(parents=True)
            (store / ".b.new").mkdir()
            f = store / "a" / "config" / "hypr" / "env.lua"
            f.write_text(CONF)
            outside = Path(td) / "outside.lua"
            outside.write_text(CONF)
            (store / "a" / "config" / "hypr" / "link.lua").symlink_to(outside)
            with mock.patch.object(gpu, "vendors", return_value=TABLE):
                got = gpu.apply_store("amd", store=store)
            self.assertEqual([(p.name, o, n) for p, o, n in got], [("env.lua", 2, 0)])
            self.assertEqual(outside.read_text(), CONF)



class StageHookTest(unittest.TestCase):
    def test_stage_applies_the_saved_choice(self):
        from shellhub import stage
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "config" / "hypr").mkdir(parents=True)
            (root / "config" / "hypr" / "env.lua").write_text(CONF)
            log = []
            with mock.patch.object(gpu, "vendors", return_value=TABLE), \
                    mock.patch.object(gpu, "chosen", return_value=None):
                stage._apply_gpu(root, log)
            self.assertEqual(log, [])                       # nothing chosen: left as upstream ships it
            with mock.patch.object(gpu, "vendors", return_value=TABLE), \
                    mock.patch.object(gpu, "chosen", return_value="amd"):
                stage._apply_gpu(root, log)
            self.assertEqual(log, ["gpu (amd): 2 line(s) for other graphics cards turned off in config/hypr/env.lua"])

if __name__ == "__main__":
    unittest.main()
