"""An app that draws the wallpaper in every shell (shellhub.wallpaper engine
functions, data/wallpaper_engines.toml): its data, the settings it gets, the
switch between it and the shells' own pictures, and the Lua that starts it."""
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from shellhub import global_layer as G, installer_plan as ip, paths, wallpaper as W

ROOT = Path(__file__).resolve().parent.parent
HAVE_LUA = shutil.which("lua") is not None


class DataTest(unittest.TestCase):
    def test_fields(self):
        for eid, e in W.engines().items():
            for k in ("title", "by", "license", "repo", "needs", "install", "start", "stop", "config"):
                self.assertTrue(e.get(k), f"{eid}: {k}")
            self.assertNotIn("/home/", json.dumps(e))             # nothing personal in the repo
            self.assertFalse(Path(e["config"]).is_absolute())

    def test_skwd_wall_stays_offline_and_leaves_pictures_alone(self):
        always = W.engines()["skwd-wall"]["always"]
        for k in ("features.wallhaven", "features.steam", "wallhaven.defaults.anime",
                  "performance.autoOptimizeImages", "effects.autoRecolor"):
            self.assertIs(always[k], False, k)

    def test_installer_extra_and_copr_limit(self):
        extras = {e["id"]: e for e in ip.load_extras()}
        pol = tomllib.loads((ROOT / "data/installer_extras.toml").read_text())
        allowed = {c["repo"]: c["includepkgs"] for c in pol["copr"]}
        for eid in W.engines():
            e = extras[eid]
            self.assertFalse(e["default"])
            for c in e.get("copr", []):
                self.assertEqual(sorted(c["packages"]), sorted(allowed[c["repo"]]))


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        root = Path(self.td.name)
        self.pics = root / "pics"
        (self.pics / "Live").mkdir(parents=True)
        (root / "common").mkdir()
        self.cfg_home = root / "cfg"
        self.p = [mock.patch.object(paths, "COMMON", root / "common"),
                  mock.patch.object(paths, "ROOT", root),
                  mock.patch.object(W, "LOGFILE", root / "wallpaper.log"),
                  mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.cfg_home)})]
        for x in self.p:
            x.start()
        G.set_value("wallpaper.folder", str(self.pics))

    def tearDown(self):
        for x in self.p:
            x.stop()
        self.td.cleanup()

    def cfg(self) -> Path:
        return self.cfg_home / "skwd-wall-v2" / "config.json"

    def test_engine_value(self):
        self.assertEqual(W.engine(), "")
        G.set_value("wallpaper.engine", "skwd-wall")
        self.assertEqual(W.engine(), "skwd-wall")
        self.assertIn('engine = "skwd-wall"', (paths.COMMON / "global.lua").read_text())
        G.set_value("wallpaper.engine", "nothing-like-it")
        self.assertEqual(W.engine(), "")

    def test_prepare_sets_always_and_first_once(self):
        self.cfg().parent.mkdir(parents=True)
        self.cfg().write_text(json.dumps({"features": {"wallhaven": True}, "paths": {"wallpaper": "/mine"},
                                          "selector": {"livePreview": True}}))
        os.chmod(self.cfg(), 0o600)
        W.engine_prepare("skwd-wall")
        data = json.loads(self.cfg().read_text())
        self.assertIs(data["features"]["wallhaven"], False)          # always: turned off again
        self.assertIs(data["wallhaven"]["defaults"]["anime"], False)
        self.assertEqual(data["paths"]["wallpaper"], "/mine")        # first: the user's kept
        self.assertEqual(data["paths"]["videoWallpaper"], str(self.pics / "Live"))
        self.assertIs(data["selector"]["livePreview"], True)         # anything else untouched
        self.assertEqual(self.cfg().stat().st_mode & 0o777, 0o600)
        self.assertEqual(W.engine_prepare("skwd-wall"), [])          # nothing left to set

    def test_prepare_new_file_skips_missing_folders(self):
        (self.pics / "Live").rmdir()
        W.engine_prepare("skwd-wall")
        data = json.loads(self.cfg().read_text())
        self.assertEqual(data["paths"]["wallpaper"], str(self.pics))
        self.assertNotIn("videoWallpaper", data["paths"])
        self.assertEqual(self.cfg().stat().st_mode & 0o777, 0o600)

    def test_prepare_leaves_a_broken_file_alone(self):
        self.cfg().parent.mkdir(parents=True)
        self.cfg().write_text("{not json")
        self.assertEqual(W.engine_prepare("skwd-wall"), [])
        self.assertEqual(self.cfg().read_text(), "{not json")

    def test_use_needs_it_installed(self):
        with mock.patch.object(W, "engine_missing", return_value=["skwd-walld"]):
            problems = W.use_engine("skwd-wall")
        self.assertIn("dnf", problems[0])
        self.assertEqual(W.engine(), "")

    def test_use_and_back(self):
        ran = []
        real_run = subprocess.run

        def fake_run(argv, **kw):              # only the app's start/stop (sh -c); Lua reads still run
            if argv[0] != "sh":
                return real_run(argv, **kw)
            ran.append(argv[-1])
            return subprocess.CompletedProcess(argv, 0, "", "")
        with mock.patch.object(W, "engine_missing", return_value=[]), \
                mock.patch.object(W.subprocess, "run", fake_run), \
                mock.patch.object(W, "apply", return_value=[]) as apply, \
                mock.patch.object(W, "start_daemon") as daemon:
            self.assertEqual(W.use_engine("skwd-wall"), [])
            self.assertEqual(ran, ["systemctl --user start skwd-walld.service"])
            self.assertTrue(self.cfg().exists())
            G.set_value("wallpaper.change", "random")
            self.assertEqual(W.use_engine("shells"), [])
        self.assertEqual(ran[-1], "systemctl --user stop skwd-walld.service")
        apply.assert_called_once()                                   # the shell's own picture again
        daemon.assert_called_once()                                  # and its changer
        self.assertEqual(W.engine(), "")

    def test_apply_sends_only_the_accent_and_change_waits(self):
        G.set_value("wallpaper.engine", "skwd-wall")
        G.set_value("accent", "#112233")
        cmds = []
        with mock.patch.object(W, "specs", return_value={"s1": {"set": "SET {path}", "accent": "ACC {hex}"}}), \
                mock.patch.object(W, "run_retry", lambda rid, cmd, wait: (cmds.append(cmd), (True, ""))[1]), \
                mock.patch.object(paths, "STATE", Path(self.td.name) / "state.json"):
            self.assertEqual(W.apply("s1"), [])
            self.assertIn("waits", W.change("s1")[0])
        self.assertEqual(cmds, ["ACC '#112233'"])


@unittest.skipUnless(HAVE_LUA, "no lua")
class StartLuaTest(unittest.TestCase):
    """global_apply.lua at Hyprland's start: the app in use, else the changer."""
    STUB = r'''
calls = {}
hl = {
  version = function() return "0.57.2" end, plugin = { load = function() end },
  get_config = function() return nil, "unknown" end, config = function() end,
  bind = function() end, unbind = function() end, layer_rule = function() end,
  on = function(ev, f) if ev == "hyprland.start" then f() end end,
  exec_cmd = function(c) calls[#calls + 1] = c end,
  dsp = { exec_cmd = function(c) return c end },
}
'''

    def run_with(self, wallpaper: dict) -> list[str]:
        with tempfile.TemporaryDirectory() as td:
            common = Path(td)
            with mock.patch.object(paths, "COMMON", common):
                G.save(G.DEFAULT | {"wallpaper": G.DEFAULT["wallpaper"] | wallpaper})
            shutil.copy(ROOT / "common/global_apply.lua", common)
            (common / "common_options.lua").write_text('return { shell_hub = "SH" }\n')
            out = subprocess.run(["lua", "-e", self.STUB, "-e",
                                  f"dofile([[{common}/global_apply.lua]]) for _, c in ipairs(calls) do print(c) end"],
                                 capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            return [c for c in out.stdout.splitlines() if c.startswith("SH ")]

    def test_shells_and_no_changer(self):
        self.assertEqual(self.run_with({}), [])

    def test_changer(self):
        self.assertEqual(self.run_with({"change": "random"}), ["SH wallpaper daemon"])

    def test_app_in_use_and_the_changer_waits(self):
        self.assertEqual(self.run_with({"change": "random", "engine": "skwd-wall"}), ["SH wallpaper start-engine"])


if __name__ == "__main__":
    unittest.main()
