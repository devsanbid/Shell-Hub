"""Hyprland plugins shell-hub builds (shellhub.plugins, data/plugins.toml):
their place in global.lua, the stamp a build writes, and the Lua in
common/global_apply.lua that loads them in every shell."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shellhub import global_layer as G, paths, plugins

ROOT = Path(__file__).resolve().parent.parent
HAVE_LUA = shutil.which("lua") is not None


class DataTest(unittest.TestCase):
    def test_every_plugin_is_complete(self):
        specs = plugins.specs()
        self.assertTrue(any(p["id"] == "hyprimate" for p in specs))
        for p in specs:
            for k in ("title", "by", "license", "repo", "commit", "probe"):
                self.assertTrue(p.get(k), f"{p['id']}: no {k}")
            self.assertRegex(p["commit"], r"^[0-9a-f]{40}$", "pinned to a full commit")
            for d in p.get("download", []):
                self.assertRegex(d["sha256"], r"^[0-9a-f]{64}$")
                self.assertTrue(d["url"].startswith("https://"))
                self.assertNotIn("/", d["dir"])
            options = {it["option"] for it in p["item"]}
            for it in p["item"]:
                if it["kind"] == "choice":
                    self.assertIn(it["default"], [c[1] for c in it["choices"]], it["option"])
                else:
                    self.assertIsInstance(it["default"], bool, it["option"])
                if it.get("needs"):
                    self.assertIn(it["needs"].partition("=")[0], options, it["option"])

    def test_no_placeholder_left_unfilled(self):
        for p in plugins.specs():
            names = {"build", "prefix"} | {d["name"] for d in p.get("download", [])}
            for arg in p.get("configure", []):
                for k in __import__("re").findall(r"\{(\w+)\}", arg):
                    self.assertIn(k, names, arg)


@unittest.skipUnless(HAVE_LUA, "no lua")
class GlobalTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.p = mock.patch.object(paths, "COMMON", Path(self.td.name))
        self.p.start()
        self.e = mock.patch.dict(os.environ, {"HYPRLAND_INSTANCE_SIGNATURE": ""})
        self.e.start()

    def tearDown(self):
        self.e.stop()
        self.p.stop()
        self.td.cleanup()

    def test_round_trip_and_defaults(self):
        self.assertEqual(G.load()["plugins"], {})
        self.assertFalse(plugins.is_on("hyprimate"))
        self.assertEqual(plugins.value("hyprimate", "window.style"), "liquid")
        G.set_plugin("hyprimate", True)
        plugins.set_option("hyprimate", "window.style", "cloth")
        plugins.set_option("hyprimate", "workspace.enabled", 1)
        g = G.load()
        self.assertEqual(g["plugins"]["hyprimate"],
                         {"on": True, "settings": {"window": {"style": "cloth"}, "workspace": {"enabled": True}}})
        self.assertTrue(plugins.is_on("hyprimate"))
        self.assertEqual(plugins.value("hyprimate", "window.style", g), "cloth")
        self.assertEqual(plugins.value("hyprimate", "window.open.enabled", g), True)     # the default
        G.set_plugin("hyprimate", False)
        self.assertEqual(G.load()["plugins"]["hyprimate"]["settings"]["window"], {"style": "cloth"})

    def test_bad_values_are_refused(self):
        with self.assertRaises(ValueError):
            plugins.set_option("hyprimate", "window.style", "anime")
        with self.assertRaises(KeyError):
            plugins.set_option("hyprimate", "window.nothing", True)
        with self.assertRaises(KeyError):
            plugins.set_on("nope", True)

    def test_hand_edits_that_are_not_tables_are_dropped(self):
        G.save({**G.DEFAULT, "plugins": {"hyprimate": "yes", "other": {"on": 1, "settings": "x"}}})
        self.assertEqual(G.load()["plugins"], {"hyprimate": {"on": False, "settings": {}},
                                              "other": {"on": False, "settings": {}}})


@unittest.skipUnless(HAVE_LUA, "no lua")
class StampTest(unittest.TestCase):
    def test_status_follows_the_hyprland_build(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(plugins, "BUILDS", Path(td)), \
                mock.patch.object(paths, "COMMON", Path(td) / "common"), \
                mock.patch.dict(os.environ, {"HYPRLAND_INSTANCE_SIGNATURE": ""}):
            self.assertFalse(plugins.status("hyprimate", {"version": "0.57.2", "commit": "abc"})["built"])
            so = Path(td) / "hyprimate" / "hyprimate-x.so"
            so.parent.mkdir()
            so.write_bytes(b"")
            plugins.write_stamp("hyprimate", {"so": str(so), "hyprland": "0.57.2", "hyprland_commit": "abc",
                                              "commit": "f" * 40, "probe": "window.style",
                                              "while_on": {"decoration": {"wobble": {"enabled": False}}}})
            st = plugins.status("hyprimate", {"version": "0.57.2", "commit": "abc"})
            self.assertTrue(st["built"] and st["fits"])
            self.assertEqual(st["stamp"]["while_on"], {"decoration": {"wobble": {"enabled": False}}})
            self.assertFalse(plugins.status("hyprimate", {"version": "0.57.2", "commit": "def"})["fits"])
            self.assertFalse(plugins.status("hyprimate", {"version": "0.58.0", "commit": ""})["fits"])
            so.unlink()                         # the stamp alone isn't a build
            self.assertFalse(plugins.status("hyprimate", {"version": "0.57.2", "commit": "abc"})["built"])


@unittest.skipUnless(HAVE_LUA, "no lua")
class ApplyLuaTest(unittest.TestCase):
    """global_apply.lua's plugins() with a stand-in `hl`: `loaded` says whether
    the plugin's options exist yet (Hyprland's second pass after loading it)."""

    STUB = r'''
calls = {}
local function rec(...) local t = {} for i, v in ipairs({...}) do t[i] = tostring(v) end
  calls[#calls + 1] = table.concat(t, " | ") end
local function flat(t, pre, out)
  for k, v in pairs(t) do
    if type(v) == "table" then flat(v, pre .. k .. ".", out) else out[#out + 1] = pre .. k .. "=" .. tostring(v) end
  end
  return out
end
hl = {
  version = function() return VERSION end,
  plugin = { load = function(p) rec("load", (p:gsub(".*/", ""))) end },
  get_config = function(k) if LOADED and k == "plugin.hyprimate.window.style" then return "liquid" end
    return nil, "unknown config key" end,
  config = function(t) local o = flat(t, "", {}) table.sort(o) rec("config", table.concat(o, ",")) end,
  bind = function() end, unbind = function() end,
  on = function(ev, f) rec("on", ev) end,
  exec_cmd = function(c) rec("exec", c) end,
  layer_rule = function() end,
  dsp = { exec_cmd = function(c) return c end },
}
'''

    def run_with(self, g: dict, version="0.57.2", loaded=False, stamp=True, on_start=False) -> list[str]:
        with tempfile.TemporaryDirectory() as td:
            common, data = Path(td) / "common", Path(td) / "data"
            common.mkdir()
            with mock.patch.object(paths, "COMMON", common):
                G.save(g)
            shutil.copy(ROOT / "common/global_apply.lua", common)
            if stamp:
                d = data / "shell-hub" / "plugins" / "hyprimate"
                d.mkdir(parents=True)
                (d / "hyprimate-x.so").write_bytes(b"")
                with mock.patch.object(plugins, "BUILDS", data / "shell-hub" / "plugins"):
                    plugins.write_stamp("hyprimate", {"so": str(d / "hyprimate-x.so"), "hyprland": "0.57.2",
                                                      "probe": "window.style",
                                                      "while_on": {"decoration": {"wobble": {"enabled": False}}}})
            start = ("hl.on = function(ev, f) if ev == 'hyprland.start' then calls = {} f() end end"
                     if on_start else "")
            lua = (f"VERSION = '{version}' LOADED = {'true' if loaded else 'false'} {start} "
                   f"dofile([[{common}/global_apply.lua]]) for _, c in ipairs(calls) do print(c) end")
            out = subprocess.run(["lua", "-e", self.STUB, "-e", lua], capture_output=True, text=True,
                                 env={**os.environ, "XDG_DATA_HOME": str(data)})
            self.assertEqual(out.returncode, 0, out.stderr)
            return out.stdout.splitlines()

    def on(self, settings=None):
        return G.DEFAULT | {"plugins": {"hyprimate": {"on": True, "settings": settings or {}}}}

    def test_off_loads_nothing(self):
        off = G.DEFAULT | {"plugins": {"hyprimate": {"on": False, "settings": {"window": {"style": "cloth"}}}}}
        self.assertEqual(self.run_with(off), ["on | hyprland.start"])

    def test_first_pass_loads_it_without_its_options(self):
        # its options don't exist yet: setting them would show config errors
        self.assertEqual(self.run_with(self.on({"window": {"style": "cloth"}})), [
            "load | hyprimate-x.so", "config | decoration.wobble.enabled=false", "on | hyprland.start"])

    def test_second_pass_sets_its_options(self):
        self.assertEqual(self.run_with(self.on({"window": {"style": "cloth"}}), loaded=True), [
            "load | hyprimate-x.so", "config | decoration.wobble.enabled=false",
            "config | plugin.hyprimate.window.style=cloth", "on | hyprland.start"])

    def test_another_hyprland_or_no_build_loads_nothing_and_says_so(self):
        out = self.run_with(self.on(), version="0.58.0", on_start=True)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith("exec | notify-send"), out)
        self.assertIn("built for Hyprland 0.57.2, this is 0.58.0", out[0])
        out = self.run_with(self.on(), stamp=False, on_start=True)
        self.assertIn("not built yet", out[0])

    def test_start_sets_options_again_without_declaring_it_twice(self):
        self.assertEqual(self.run_with(self.on({"window": {"style": "paper"}}), loaded=True, on_start=True), [
            "config | decoration.wobble.enabled=false", "config | plugin.hyprimate.window.style=paper"])


if __name__ == "__main__":
    unittest.main()
