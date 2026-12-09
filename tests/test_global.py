"""The global layer: global.lua data (shellhub.global_layer), the Lua that
applies it (common/global_apply.lua), the settings-center rows
(adapters/global_settings), red "overridden" marks (registry.mark_global)
and a profile's own binds (shellhub.profile_binds.parse)."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shellhub import global_layer as G, paths, profile_binds, registry, stage
from shellhub.adapters import global_settings as GS
from shellhub.registry import Feature

ROOT = Path(__file__).resolve().parent.parent
HAVE_LUA = shutil.which("lua") is not None


@unittest.skipUnless(HAVE_LUA, "no lua")
class LayerTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.dir = Path(self.td.name)
        self.p = mock.patch.object(paths, "COMMON", self.dir)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.td.cleanup()

    def test_defaults_without_a_file(self):
        g = G.load()
        self.assertEqual(g["hyprland"], {})
        self.assertEqual(g["binds"], [])
        self.assertEqual(g["wallpaper"]["change"], "off")

    def test_round_trip(self):
        g = G.load()
        g["hyprland"] = {"general": {"gaps_in": 3, "col": {"active_border": "rgba(ff0000ff)"}},
                         "decoration": {"blur": {"enabled": False}}}
        g["binds"] = [{"mods": "SUPER", "key": "I", "action": "exec", "arg": 'notify-send "hi \\ there"',
                       "desc": "Say hi"}]
        g["accent"] = "#7fc8ff"
        g["wallpaper"] = {"folder": "~/Pictures/Wallpapers", "per_shell": False, "change": "random",
                          "every_min": 15, "engine": "skwd-wall"}
        g["shell_wallpapers"] = {"end-4": "a b.jpg", "kooldots-niri": "c.png"}
        G.save(g)
        back = G.load()
        for k in ("hyprland", "binds", "accent", "wallpaper", "shell_wallpapers"):
            self.assertEqual(back[k], g[k], k)

    def test_set_and_remove_options(self):
        G.set_hypr("general:col.active_border", "rgba(112233ff)")
        G.set_hypr("decoration:blur:enabled", False)
        G.set_hypr("general:gaps_in", 4)
        self.assertEqual(G.hypr_options(), {"general:col.active_border": "rgba(112233ff)",
                                            "decoration:blur:enabled": False, "general:gaps_in": 4})
        G.remove_hypr("decoration:blur:enabled")
        self.assertNotIn("decoration", G.load()["hyprland"])     # emptied tables go too
        G.remove_hypr("general:col.active_border")
        self.assertEqual(G.load()["hyprland"], {"general": {"gaps_in": 4}})

    def test_a_gradient_is_one_value(self):
        g = G.load()
        g["hyprland"] = {"general": {"col": {"active_border": {"colors": ["rgba(ff0000ff)"], "angle": 45}}}}
        G.save(g)
        self.assertEqual(list(G.hypr_options()), ["general:col.active_border"])

    def test_binds(self):
        G.add_bind({"mods": "SUPER", "key": "I", "action": "exec", "arg": "kitty"})
        G.add_bind({"mods": "SUPER SHIFT", "key": "X", "action": "dispatch", "arg": "hl.dsp.window.close()"})
        G.set_bind(0, {"key": "T", "desc": "Terminal"})
        g = G.load()
        self.assertEqual(g["binds"][0], {"mods": "SUPER", "key": "T", "action": "exec", "arg": "kitty",
                                         "desc": "Terminal", "group": "global"})
        self.assertEqual(G.bind_summary(g["binds"][1]), "Close window")
        G.remove_bind(0)
        self.assertEqual([b["key"] for b in G.load()["binds"]], ["X"])

    def test_other_values(self):
        G.set_value("accent", "#123456")
        G.set_value("wallpaper.change", "order")
        G.set_value("shell_wallpapers.end-4", "x.jpg")
        G.set_value("shell_wallpapers.end-4", "")
        g = G.load()
        self.assertEqual((g["accent"], g["wallpaper"]["change"], g["shell_wallpapers"]), ("#123456", "order", {}))
        with self.assertRaises(KeyError):
            G.set_value("nope", 1)

    def test_layers(self):
        """Off by default; switches and the skip list round-trip; unknown fields go."""
        self.assertEqual((G.load()["layers"]["blur"], G.load()["layers"]["blur_popups"]), (False, False))
        G.set_value("layers.blur", True)
        G.set_value("layers.skip", ["selection", ".*wallpaper.*"])
        g = G.load()
        self.assertEqual((g["layers"]["blur"], g["layers"]["skip"], g["layers"]["ignore_alpha"]),
                         (True, ["selection", ".*wallpaper.*"], 0.3))
        with self.assertRaises(KeyError):
            G.set_value("layers.nope", 1)


@unittest.skipUnless(HAVE_LUA, "no lua")
class ApplyLuaTest(unittest.TestCase):
    """global_apply.lua with a stand-in `hl` that records the calls."""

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
  config = function(t) local o = flat(t, "", {}) table.sort(o) rec("config", table.concat(o, ",")) end,
  bind = function(c, a, o) rec("bind", c, a, o.description) end,
  unbind = function(c) rec("unbind", c) end,
  on = function(ev, f) rec("on", ev) end,
  layer_rule = function(r) rec("layer_rule", r.match.namespace, tostring(r.blur), tostring(r.ignore_alpha),
    tostring(r.blur_popups)) end,
  dsp = { exec_cmd = function(c) return "exec:" .. c end,
          window = { close = function() return "close" end } },
}
'''

    def run_with(self, g: dict) -> list[str]:
        with tempfile.TemporaryDirectory() as td, mock.patch.object(paths, "COMMON", Path(td)):
            G.save(g)
            shutil.copy(ROOT / "common/global_apply.lua", td)
            out = subprocess.run(["lua", "-e", self.STUB + "", "-e",
                                  f"dofile([[{td}/global_apply.lua]]) for _, c in ipairs(calls) do print(c) end"],
                                 capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            return out.stdout.splitlines()

    def test_settings_and_binds(self):
        g = G.DEFAULT | {"hyprland": {"general": {"gaps_in": 3}},
                         "binds": [{"mods": "SUPER", "key": "I", "action": "exec", "arg": "kitty", "desc": "Term"},
                                   {"mods": "SUPER SHIFT", "key": "X", "action": "dispatch",
                                    "arg": "hl.dsp.window.close()"},
                                   {"mods": "SUPER", "key": "O", "action": "exec", "arg": "x", "disabled": True}]}
        calls = self.run_with(g)
        self.assertEqual(calls, [
            "config | general.gaps_in=3",
            "unbind | SUPER + I", "bind | SUPER + I | exec:kitty | Term",
            "unbind | SUPER + SHIFT + X", "bind | SUPER + SHIFT + X | close | hl.dsp.window.close()",
            "on | hyprland.start",
        ])

    def test_bind_options_and_shared_keys(self):
        """A copied bind keeps its options; two global binds on one combo both stay."""
        g = G.DEFAULT | {"binds": [
            {"mods": "", "key": "XF86AudioRaiseVolume", "action": "exec", "arg": "up",
             "opts": {"repeating": True, "locked": True}},
            {"mods": "", "key": "XF86AudioRaiseVolume", "action": "exec", "arg": "beep"}]}
        stub = self.STUB.replace('bind = function(c, a, o) rec("bind", c, a, o.description) end',
                                 'bind = function(c, a, o) rec("bind", c, a, o.description, o.repeating, o.locked) end')
        with tempfile.TemporaryDirectory() as td, mock.patch.object(paths, "COMMON", Path(td)):
            G.save(g)
            self.assertEqual(G.load()["binds"][0]["opts"], {"repeating": True, "locked": True})
            shutil.copy(ROOT / "common/global_apply.lua", td)
            out = subprocess.run(["lua", "-e", stub, "-e",
                                  f"dofile([[{td}/global_apply.lua]]) for _, c in ipairs(calls) do print(c) end"],
                                 capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.splitlines(), [
            "unbind | XF86AudioRaiseVolume",
            "bind | XF86AudioRaiseVolume | exec:up | up | true | true",
            "bind | XF86AudioRaiseVolume | exec:beep | beep",            # (the stub stops at a nil)
            "on | hyprland.start",
        ])

    def test_layer_blur_rule(self):
        g = G.DEFAULT | {"layers": {**G.DEFAULT["layers"], "blur": True, "skip": ["selection", "swww.*"]}}
        self.assertEqual(self.run_with(g), [
            "layer_rule | negative:^(selection|swww.*)$ | true | 0.3 | nil", "on | hyprland.start"])
        g = G.DEFAULT | {"layers": {**G.DEFAULT["layers"], "blur_popups": True, "skip": []}}
        self.assertEqual(self.run_with(g), ["layer_rule | .* | nil | nil | true", "on | hyprland.start"])

    def test_empty_layer_does_nothing_but_listen(self):
        self.assertEqual(self.run_with(G.DEFAULT), ["on | hyprland.start"])

    def test_every_listed_action_is_lua(self):
        for name, expr in G.ACTIONS:
            out = subprocess.run(["lua", "-e", f"assert(load([[return {expr}]]))"], capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, f"{name}: {out.stderr}")

    def test_global_hook_finds_the_file(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            d = home / ".config/shell-hub/common"
            d.mkdir(parents=True)
            (d / "global_apply.lua").write_text("io.write('global')\n")
            out = subprocess.run(["lua", "-e", stage.GLOBAL_HOOK], capture_output=True, text=True,
                                 env={"HOME": str(home), "XDG_CONFIG_HOME": ""})
            self.assertEqual(out.stdout, "global", out.stderr)


class RowsTest(unittest.TestCase):
    """global_settings: each option's control comes from Hyprland's list."""

    def test_kinds(self):
        f = GS.hypr_feature("input:follow_mouse", 2, {"default": 1, "map": [{"separate": 3}, {"detached": 2},
                                                                             {"follow": 1}, {"disabled": 0}]})
        self.assertEqual((f.kind, f.value, f.choices), ("choice", "detached",
                                                        ["disabled", "follow", "detached", "separate"]))
        self.assertEqual(GS.hypr_feature("decoration:blur:enabled", False, {"default": True}).kind, "toggle")
        n = GS.hypr_feature("decoration:active_opacity", 1, {"default": 1, "min": 0, "max": 1})
        self.assertEqual((n.kind, n.digits, n.value), ("number", 2, 1.0))
        self.assertEqual(GS.hypr_feature("general:col.active_border", "rgba(ff0000ff)", {}).kind, "color")
        grad = GS.hypr_feature("general:col.active_border", {"colors": ["rgba(ff0000ff)"], "angle": 45}, {})
        self.assertTrue(grad.readonly)
        self.assertEqual(GS.hypr_feature("general:layout", "master", {"default": "dwindle"}).kind, "value")

    def test_start_value_and_names(self):
        self.assertEqual(GS.value_from_current({"name": "general:col.active_border", "current": "ff7fc8ff 0deg"}),
                         "rgba(ff7fc8ff)")
        self.assertEqual(GS.humanize("decoration:blur:enabled"), "Blur: enabled")
        self.assertEqual(GS.humanize("general:col.inactive_border"), "Inactive border")

    def test_a_choice_is_written_as_its_number(self):
        f = GS.hypr_feature("input:follow_mouse", 1, {"map": [{"follow": 1}, {"detached": 2}]})
        with mock.patch.object(G, "set_hypr") as sh, mock.patch.object(G, "apply_live", return_value=""):
            GS.write(f, "detached")
        sh.assert_called_once_with("input:follow_mouse", 2)


class MarkTest(unittest.TestCase):
    G = {"hyprland": {"input": {"kb_layout": "us"}, "general": {"gaps_in": 3}},
         "binds": [{"mods": "SUPER", "key": "I", "action": "exec", "arg": "kitty", "desc": "Term"}]}

    def feats(self):
        return [
            Feature(id="a", title="Kb layout", section="Monitors & input", repo="common", kind="value",
                    value="us,ro", adapter="lua_table", key="input.kb_layout"),
            # a shell's JSON naming a Hyprland option for its own use: not replaced
            Feature(id="b", title="Gaps", section="Other", repo="caelestia", kind="number", value=0,
                    adapter="json_file", key="utilities.gameMode.options.general:gaps_in"),
            Feature(id="c", title="Settings", section="Keybinds", repo="kooldots-niri", kind="keybind",
                    value={"mods": "SUPER", "key": "i"}, adapter="lua_table", key="binds.3"),
            Feature(id="d", title="Term", section="Keybinds", repo="kooldots-niri", kind="keybind",
                    value={"mods": "SUPER", "key": "I"}, adapter="hypr_binds", key="SUPER+I"),
            Feature(id="e", title="Submap I", section="Keybinds", repo="kooldots-niri", kind="keybind",
                    value={"mods": "SUPER", "key": "I", "submap": "resize"}, adapter="lua_table", key="binds.4"),
        ]

    def test_marks(self):
        fs = registry.mark_global(self.feats(), self.G)
        by = {f.id: f for f in fs}
        self.assertIn("us", by["a"].overridden)
        self.assertEqual(by["b"].overridden, "")
        self.assertIn("“Term”", by["c"].overridden)
        self.assertEqual((by["d"].overridden, by["d"].group), ("", "Global keybinds"))  # the global bind itself
        self.assertEqual(by["e"].overridden, "")

    def test_rows_for_replaced_binds_nothing_shows(self):
        shell = {"end-4": [{"mods": "SUPER", "key": "I", "submap": "", "desc": "App: Settings app", "action": ""},
                           {"mods": "SUPER", "key": "I", "submap": "", "desc": "App: Settings app", "action": ""},
                           {"mods": "SUPER", "key": "J", "submap": "", "desc": "other", "action": ""}],
                 "kooldots-niri": [{"mods": "SUPER", "key": "I", "submap": "", "desc": "Settings", "action": ""}]}
        fs = registry.mark_global(self.feats(), self.G, shell)
        added = [f for f in fs if f.adapter == "profile_binds"]
        # end-4's one replaced key once; kooldots-niri's already has an editable row
        self.assertEqual([(f.repo, f.title) for f in added], [("end-4", "App: Settings app")])
        self.assertTrue(added[0].readonly and added[0].overridden)


class ProfileBindsTest(unittest.TestCase):
    def test_parse_follows_unbinds(self):
        text = "\n".join([
            "B\t\tSUPER + Q\tClose\tHL.Dispatcher(close)",
            "B\t\tSUPER + I\t\texec kitty",
            "B\tresize\tSUPER + I\tGrow\tHL.Dispatcher(resize)",
            "U\t\tSUPER + I",
            "B\t\tSUPER SHIFT, x\tX\tlua",
        ])
        got = profile_binds.parse(text)
        self.assertEqual([(b["submap"], b["mods"], b["key"]) for b in got],
                         [("", "SUPER", "Q"), ("resize", "SUPER", "I"), ("", "SUPER SHIFT", "x")])

    def test_parse_reads_the_action_and_options(self):
        got = profile_binds.parse("B\t\tSUPER + V\t\tHL.Dispatcher(float)\thl.dsp.window.float({ action = \"toggle\" })"
                                  '\t{"locked":true,"repeating":true}')
        self.assertEqual(got[0]["expr"], 'hl.dsp.window.float({ action = "toggle" })')
        self.assertEqual(got[0]["opts"], {"locked": True, "repeating": True})
        self.assertNotIn("expr", profile_binds.parse("B\t\tSUPER + X\t\tlua\t\t")[0])

    @unittest.skipUnless(shutil.which("lua"), "no lua")
    def test_recorder_writes_the_lua_of_each_action(self):
        stub = r'''
hl = { bind = function() end, unbind = function() end, define_submap = function(n, f) f() end,
       dsp = { exec_cmd = function(c) return {} end, focus = function(t) return {} end,
               window = { close = function() return {} end } } }
'''
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "binds.txt"
            rec = profile_binds.RECORDER % {"out": '"' + str(out) + '"'}
            use = r'''
hl.bind("SUPER + Q", hl.dsp.focus({ workspace = 3, direction = "l" }), { description = "Go", repeating = true })
hl.bind("SUPER + C", hl.dsp.window.close())
hl.bind("SUPER + T", hl.dsp.exec_cmd("kitty --title 'a \"b\"'"))
hl.bind("SUPER + W", function() end)
'''
            res = subprocess.run(["lua", "-e", stub + rec + use], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            got = profile_binds.parse(out.read_text())
        self.assertEqual(got[0]["expr"], 'hl.dsp.focus({ direction = "l", workspace = 3 })')
        self.assertEqual(got[0]["opts"], {"repeating": True})
        self.assertEqual(got[1]["expr"], "hl.dsp.window.close()")
        self.assertEqual(got[2]["action"], "exec kitty --title 'a \"b\"'")
        self.assertEqual(got[3]["action"], "lua")
        self.assertNotIn("expr", got[3])
        # what the settings center adds to the global layer
        self.assertEqual(G.from_shell_bind(got[0]), {"action": "dispatch", "arg": got[0]["expr"], "mods": "SUPER",
                                                     "key": "Q", "desc": "Go", "opts": {"repeating": True}})
        self.assertEqual(G.from_shell_bind(got[2])["arg"], "kitty --title 'a \"b\"'")
        self.assertIsNone(G.from_shell_bind(got[3]))
        self.assertEqual(G.bind_text(G.from_shell_bind(got[1])), "Close window")
        self.assertEqual(G.bind_text(G.from_shell_bind(got[0])), 'focus({ direction = "l", workspace = 3 })')

    def test_titles(self):
        self.assertEqual(profile_binds.title({"desc": "", "action": "exec kitty  --single"}), "Run kitty --single")
        self.assertEqual(profile_binds.title({"desc": "", "action": "HL.Dispatcher(toggle_floating)"}),
                         "toggle floating")
        self.assertTrue(profile_binds.title({"desc": "", "action": "exec " + "x" * 200}).endswith("…"))


class LookTest(unittest.TestCase):
    """The Global page's Look card: data/global_look.toml and shellhub.global_look."""

    def test_data(self):
        from shellhub import global_look as L
        items = [it for grp in L.groups() for it in grp["item"]]
        raw = sum(len(g.get("item", [])) for g in __import__("tomllib").loads(L.DATA.read_text())["group"])
        self.assertEqual(len(items), raw, "an item has a bad kind, no option/layer or an unknown layer field")
        keys = {L.key(it) for it in items}
        self.assertEqual(len(keys), len(items), "two items for one setting")
        for it in items:
            if it.get("needs"):
                self.assertIn(it["needs"], keys, it)
            if it["kind"] in ("percent", "number"):
                self.assertLess(it["min"], it["max"], it)
            if it["kind"] == "percent":
                self.assertTrue(0 <= it["min"] and it["max"] <= 1, it)
            if it["kind"] == "choice":
                self.assertTrue(it["choices"] and all(isinstance(v, int) for _n, v in it["choices"]), it)

    def test_values_and_lua(self):
        from shellhub import global_look as L
        pct = {"option": "decoration:active_opacity", "kind": "percent", "min": 0.3, "max": 1}
        num = {"option": "general:gaps_in", "kind": "number", "min": 0, "max": 30}
        sw = {"option": "animations:enabled", "kind": "switch"}
        self.assertEqual(L.stored(pct, 0.8500000001), 0.85)
        self.assertEqual(L.stored(num, "5 5 5 5"), 5)          # Hyprland's css-style gaps
        self.assertIs(L.stored(sw, 1), True)
        self.assertEqual(L._lua_table(["decoration", "blur", "size"], 8), "{ decoration = { blur = { size = 8 } } }")

    def test_set_and_reset_keep_to_global_lua(self):
        from shellhub import global_look as L
        with tempfile.TemporaryDirectory() as td, mock.patch.object(paths, "COMMON", Path(td)), \
                mock.patch.dict("os.environ", {"HYPRLAND_INSTANCE_SIGNATURE": ""}), \
                mock.patch.object(GS, "descriptions", return_value={
                    "decoration:rounding": {"name": "decoration:rounding", "current": 10, "default": 0}}):
            item = {"option": "decoration:rounding", "kind": "number", "min": 0, "max": 30}
            self.assertEqual(L.state(item), (10, False))
            L.set_value(item, 7)
            self.assertEqual(L.state(item), (7, True))
            self.assertEqual(G.load()["hyprland"], {"decoration": {"rounding": 7}})
            L.reset(item)
            self.assertEqual(G.load()["hyprland"], {})
            layer = {"layer": "blur", "kind": "switch"}
            L.set_value(layer, True)
            self.assertEqual(L.state(layer), (True, True))


class OptionGroupTest(unittest.TestCase):
    def test_longest_prefix_wins(self):
        from shellhub.adapters import global_settings as gs
        self.assertEqual(gs.option_group("decoration:blur:size"), "Blur")
        self.assertEqual(gs.option_group("decoration:rounding"), "Rounding & opacity")
        self.assertEqual(gs.option_group("input:touchpad:natural_scroll"), "Touchpad")
        self.assertEqual(gs.option_group("input:kb_layout"), "Keyboard & mouse")
        self.assertEqual(gs.option_group("general.gaps_in"), "Windows & gaps")
        self.assertEqual(gs.option_group("nothing:here"), gs.OTHER_GROUP)
        self.assertLess(gs.group_order("Windows & gaps"), gs.group_order("Debug"))


if __name__ == "__main__":
    unittest.main()
