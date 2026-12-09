"""Settings adapters and the registry, on temp copies only (never the real
files under ~/.config). Run:

    PYTHONPATH=$PWD python3 tests/test_adapters.py      (from the checkout)

HOME, XDG_CONFIG_HOME and XDG_CACHE_HOME point at a temp dir before shellhub
is imported, and the paths module is patched to it for the whole module as
well, so nothing here can touch the real ~/.config, ~/.local or ~/.cache.
"""
import atexit
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

_FAKE = Path(tempfile.mkdtemp(prefix="shellhub-test-home-"))
atexit.register(shutil.rmtree, _FAKE, True)
if "shellhub.paths" not in sys.modules:
    os.environ.update(HOME=str(_FAKE), XDG_CONFIG_HOME=str(_FAKE / ".config"),
                      XDG_CACHE_HOME=str(_FAKE / ".cache"), XDG_STATE_HOME=str(_FAKE / ".local/state"))

from shellhub import paths, registry  # noqa: E402
from shellhub.adapters import daemons, hypr_binds, json_file, lua_table, luaparse, noctalia  # noqa: E402

PROJECT = Path(__file__).resolve().parent.parent
NIRI = PROJECT / "profiles/kooldots-niri/hypr/UserConfigs/niri_options.lua"
NIRI_GLOBAL = PROJECT / "common/niri_options.lua"
COMMON = PROJECT / "common/common_options.lua"
HAVE_LUA = shutil.which("lua") is not None
_patch = None


def setUpModule():
    global _patch
    _patch = mock.patch.multiple(
        paths, HOME=_FAKE, CONFIG=_FAKE / ".config", ROOT=_FAKE / ".config/shell-hub",
        STORE=_FAKE / ".config/shell-hub/profiles", BASE=_FAKE / ".config/shell-hub/base",
        STATE=_FAKE / ".config/shell-hub/state.json", SETTINGS=_FAKE / ".config/shell-hub/settings.toml",
        COMMON=_FAKE / ".config/shell-hub/common", LOG=_FAKE / ".config/shell-hub/switch.log",
        LOGS=_FAKE / ".config/shell-hub/logs",
        CACHE=_FAKE / ".cache/shell-hub/src")
    _patch.start()


def tearDownModule():
    _patch.stop()


def luac_ok(path) -> bool:
    """The file compiles (luac -p, or lua's loadfile)."""
    if shutil.which("luac"):
        return subprocess.run(["luac", "-p", str(path)], capture_output=True).returncode == 0
    return subprocess.run(["lua", "-e", f"assert(loadfile({json.dumps(str(path))}))"],
                          capture_output=True).returncode == 0


SAMPLE = """-- header comment
return {
  -- How many rows.
  -- Second help line.
  rows = 9,
  ratio = 1.0,     -- trailing help
  name = "a-b",
  on = true,
  colour = "rgba(7fc8ffff)",
  nested = {
    deep = { enabled = false, size = 3 },
    list = { 0, 5 },
  },
  items = {
    { output = "DP-1", mode = "2560x1440@144", scale = "1" },
  },
  binds = {
    { mods = "SUPER", key = "D", action = "exec", arg = "x --y", group = "apps", desc = "Launcher" },
    { mods = "SUPER SHIFT", key = "code:10", action = "move", arg = 1, group = "workspaces", desc = "Move to 1" },
  },
}
"""

# Things a line-based rewrite gets wrong: strings holding quotes, brackets,
# `--` and `=`, long strings and comments, several keys on one line, a
# closing and opening brace on one line, negative numbers, semicolons,
# trailing commas, a key written twice.
TRICKY = r"""--[[ a block comment
fake = 1,
]]
return {
  a = 1, b = -2, c = 'it''s',
  s = "say \"hi\" -- not a comment = 3 { } [[x]]",
  t = 'single \'q\' \\ back',
  long = [==[keep ]] this]==],
  neg = -0.5;
  hex = 0x1F,
  expr = "a" .. "b",
  pairs = {
    { 1, 2 }, { 3, 4 },
  },
  multi = {
    x = 1,
  }, multi2 = { y = 2 },
  nested = { inner = { deep = "v" }, list = { "p", "q" } },
  dup = 1,
  dup = 2,
  ["quoted key"] = "qk",
}
""".replace("c = 'it''s',", "c = 'it\\'s',")


class Tmp(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.dir = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def lua(self, text=SAMPLE, name="opts.lua"):
        p = self.dir / name
        p.write_text(text)
        return p

    def no_temp_left(self):
        left = [p.name for p in self.dir.rglob("*shellhub-tmp*")]
        self.assertEqual(left, [])


class ParserTest(unittest.TestCase):
    def test_spans(self):
        doc = luaparse.parse(TRICKY)
        t = TRICKY

        def src(*path):
            n = doc.node_at(path)
            return t[n.start:n.end]
        self.assertEqual(src("b"), "-2")
        self.assertEqual(src("s"), r'"say \"hi\" -- not a comment = 3 { } [[x]]"')
        self.assertEqual(src("long"), "[==[keep ]] this]==]")
        self.assertEqual(src("neg"), "-0.5")
        self.assertIsInstance(doc.node_at(("expr",)), luaparse.Expr)
        self.assertEqual(src("pairs", 2, 1), "3")
        self.assertEqual(src("multi2", "y"), "2")
        self.assertEqual(src("nested", "inner", "deep"), '"v"')
        self.assertEqual(src("dup"), "2")                      # the last one wins, as in Lua
        self.assertEqual(src("quoted key"), '"qk"')
        self.assertIsNone(doc.node_at(("fake",)))              # inside the block comment
        self.assertEqual(luaparse.string_value(r'"a\"b\\c\n\65\x41\u{48}"'), 'a"b\\c\nAAH')

    def test_rejects(self):
        for bad in ('return { a = "x }', "return { a = 1 b = 2 }", "local t = {} return t",
                    "return { a = 1 } x"):
            with self.assertRaises(luaparse.LuaSyntaxError, msg=bad):
                luaparse.parse(bad)


@unittest.skipUnless(HAVE_LUA, "lua not installed")
class LuaTableTest(Tmp):
    def feats(self, p, **spec):
        return {f.key: f for f in lua_table.read(None, {"path": str(p), "repo": "t", **spec})}

    def test_read_kinds_and_help(self):
        fs = self.feats(self.lua())
        self.assertEqual(fs["rows"].kind, "number")
        self.assertEqual(fs["rows"].value, 9)
        self.assertEqual(fs["rows"].subtitle, "How many rows. Second help line.")
        self.assertEqual(fs["ratio"].value, 1.0)
        self.assertIsInstance(fs["ratio"].value, float)
        self.assertIn("trailing help", fs["ratio"].subtitle)
        self.assertEqual(fs["on"].kind, "toggle")
        self.assertEqual(fs["colour"].kind, "color")
        self.assertEqual(fs["nested.deep.enabled"].kind, "toggle")
        self.assertEqual((fs["nested.list"].kind, fs["nested.list"].value), ("list", [0, 5]))
        self.assertFalse(fs["nested.list"].readonly)
        self.assertEqual(fs["items[1].mode"].value, "2560x1440@144")
        b = fs["binds[1]"]
        self.assertEqual((b.kind, b.title, b.section), ("keybind", "Launcher", "Keybinds"))
        self.assertEqual(b.value, {"mods": "SUPER", "key": "D"})
        self.assertFalse(b.can_disable)

    def test_write_scalar_keeps_comments(self):
        p = self.lua()
        fs = self.feats(p)
        lua_table.write(fs["rows"], 5)
        lua_table.write(fs["ratio"], 0.75)
        lua_table.write(fs["name"], 'say "hi"')
        lua_table.write(fs["on"], False)
        lua_table.write(fs["nested.deep.size"], 7)
        lua_table.write(fs["items[1].scale"], "1.5")
        text = p.read_text()
        self.assertIn("  rows = 5,\n", text)
        self.assertIn("  ratio = 0.75,     -- trailing help\n", text)
        self.assertIn("-- Second help line.", text)
        self.assertIn('deep = { enabled = false, size = 7 },', text)
        self.assertIn('scale = "1.5"', text)
        data = lua_table.dump(p)
        self.assertEqual(data["name"], 'say "hi"')
        self.assertIs(data["on"], False)
        # nothing else moved
        self.assertEqual(len(text.splitlines()), len(SAMPLE.splitlines()))
        self.no_temp_left()

    def test_tricky_file(self):
        p = self.lua(TRICKY)
        before = lua_table.dump(p)
        fs = self.feats(p)
        self.assertTrue(fs["expr"].readonly)
        self.assertTrue(fs["long"].readonly)
        self.assertNotIn("fake", fs)
        self.assertEqual(fs["dup"].value, 2)
        self.assertEqual(sum(1 for f in fs.values() if f.key == "dup"), 1)
        self.assertEqual(fs["nested.list"].value, ["p", "q"])
        writes = {"a": 10, "b": -7, "c": "it's [[ ]] -- \"x\" \\ end", "s": "plain",
                  "t": "x'y", "neg": -1.25, "hex": 31, "multi.x": 5, "multi2.y": -3,
                  "nested.inner.deep": "w = 1, z", "quoted key": "QK", "dup": 3}
        for k, v in writes.items():
            lua_table.write(fs[k], v)
        lua_table.write(fs["nested.list"], ["p", "r", "s'"])
        after = lua_table.dump(p)
        want = json.loads(json.dumps(before))
        want.update(a=10, b=-7, c=writes["c"], s="plain", t="x'y", neg=-1.25, hex=31, dup=3)
        want["multi"]["x"], want["multi2"]["y"] = 5, -3
        want["nested"]["inner"]["deep"] = "w = 1, z"
        want["nested"]["list"] = ["p", "r", "s'"]
        want["quoted key"] = "QK"
        self.assertTrue(lua_table.same(after, want), (after, want))
        text = p.read_text()
        self.assertTrue(text.startswith("--[[ a block comment\nfake = 1,\n]]\n"))
        self.assertIn("long = [==[keep ]] this]==],", text)
        self.assertIn('expr = "a" .. "b",', text)
        self.assertIn("  }, multi2 = { y = -3 },", text)
        self.assertTrue(luac_ok(p))

    def test_write_types(self):
        p = self.lua()
        fs = self.feats(p)
        lua_table.write(fs["rows"], -3)
        lua_table.write(fs["on"], "true")              # text from an entry
        lua_table.write(fs["ratio"], 2)                # stays a float in the file
        lua_table.write(fs["name"], "tab\there")       # escaped, not a raw control char
        d = lua_table.dump(p)
        self.assertEqual((d["rows"], d["on"], d["ratio"], d["name"]), (-3, True, 2, "tab\there"))
        self.assertIn("ratio = 2.0,", p.read_text())
        self.assertIn(r'"tab\009here"', p.read_text())
        with self.assertRaises(ValueError):
            lua_table.write(fs["rows"], "many")

    def test_write_keybind(self):
        p = self.lua()
        fs = self.feats(p)
        lua_table.write(fs["binds[1]"], {"mods": "SUPER ALT", "key": "K"})
        d = lua_table.dump(p)["binds"][0]
        self.assertEqual((d["mods"], d["key"], d["arg"]), ("SUPER ALT", "K", "x --y"))
        with self.assertRaises(ValueError):  # no off switch configured
            lua_table.write(fs["binds[2]"], {"mods": "SUPER", "key": "X", "disabled": True})

    def test_bind_collision_in_file(self):
        p = self.lua()
        fs = self.feats(p, bind_disable="disabled")
        before = p.read_text()
        with self.assertRaises(ValueError) as cm:        # Super+Shift+1 is taken
            lua_table.write(fs["binds[1]"], {"mods": "SHIFT SUPER", "key": "code:10"})
        self.assertIn("Move to 1", str(cm.exception))
        self.assertEqual(p.read_text(), before)
        # turned off, its combo is free; force overrides the check
        lua_table.write(fs["binds[2]"], {"mods": "SUPER SHIFT", "key": "code:10", "disabled": True})
        fs = self.feats(p, bind_disable="disabled")
        lua_table.write(fs["binds[1]"], {"mods": "SUPER SHIFT", "key": "code:10"})
        fs = self.feats(p, bind_disable="disabled")
        with self.assertRaises(ValueError):              # turning it back on would collide
            lua_table.write(fs["binds[2]"], {"mods": "SUPER SHIFT", "key": "code:10"})
        lua_table.write(fs["binds[2]"], {"mods": "SUPER SHIFT", "key": "code:10"}, force=True)

    def test_disable_keybind_when_supported(self):
        p = self.lua()
        fs = self.feats(p, bind_disable="disabled")
        self.assertTrue(fs["binds[2]"].can_disable)
        lua_table.write(fs["binds[2]"], {"mods": "SUPER SHIFT", "key": "code:10", "disabled": True})
        self.assertIs(lua_table.dump(p)["binds"][1]["disabled"], True)
        self.assertIn('{ disabled = true, mods = "SUPER SHIFT"', p.read_text())
        fs = self.feats(p, bind_disable="disabled")
        self.assertTrue(fs["binds[2]"].value.get("disabled"))
        lua_table.write(fs["binds[2]"], {"mods": "SUPER SHIFT", "key": "code:10"})
        self.assertNotIn("disabled", lua_table.dump(p)["binds"][1])
        self.assertEqual(p.read_text(), SAMPLE)           # back to the original text

    def test_multiline_bind(self):
        text = SAMPLE.replace(
            '    { mods = "SUPER", key = "D", action = "exec", arg = "x --y", group = "apps", desc = "Launcher" },',
            '    {\n      mods = "SUPER", key = "D", -- the launcher\n      action = "exec", arg = "x --y",\n'
            '      group = "apps", desc = "Launcher", disabled = false\n    },')
        p = self.lua(text)
        fs = self.feats(p, bind_disable="disabled")
        self.assertNotIn("binds[1].mods", fs)             # one row for the whole bind
        lua_table.write(fs["binds[1]"], {"mods": "SUPER", "key": "D", "disabled": True})
        fs = self.feats(p, bind_disable="disabled")
        lua_table.write(fs["binds[1]"], {"mods": "SUPER CTRL", "key": "D"})
        d = lua_table.dump(p)["binds"][0]
        self.assertEqual((d["mods"], d.get("disabled")), ("SUPER CTRL", None))
        self.assertIn("-- the launcher", p.read_text())

    def test_stale_model_refused(self):
        p = self.lua()
        fs = self.feats(p)
        p.write_text(SAMPLE.replace("rows = 9", "rows = 4"))           # changed by hand meanwhile
        with self.assertRaises(ValueError):
            lua_table.write(fs["rows"], 5)
        # a bind inserted above: binds[1] is now a different entry
        p.write_text(SAMPLE.replace("  binds = {\n", '  binds = {\n    { mods = "SUPER", key = "Q", '
                                    'action = "exec", arg = "kitty", desc = "Terminal" },\n'))
        with self.assertRaises(ValueError):
            lua_table.write(fs["binds[1]"], {"mods": "SUPER", "key": "J"})
        self.assertEqual(lua_table.dump(p)["binds"][0]["key"], "Q")

    def test_list_edit_inline(self):
        p = self.lua()
        fs = self.feats(p)
        lua_table.write(fs["nested.list"], [0, 5, 10])
        self.assertIn("    list = { 0, 5, 10 },\n", p.read_text())
        fs = self.feats(p)
        lua_table.write(fs["nested.list"], [5, 2.5])
        self.assertIn("    list = { 5, 2.5 },\n", p.read_text())
        fs = self.feats(p)
        lua_table.write(fs["nested.list"], [])
        self.assertEqual(lua_table.dump(p)["nested"]["list"], [])
        fs = self.feats(p)
        self.assertEqual(fs["nested.list"].value, [])
        lua_table.write(fs["nested.list"], ["a b", True])
        self.assertEqual(lua_table.dump(p)["nested"]["list"], ["a b", True])
        with self.assertRaises(ValueError):
            lua_table.write(self.feats(p)["nested.list"], [{"x": 1}])
        self.assertTrue(luac_ok(p))

    def test_list_edit_multiline_keeps_comments(self):
        text = SAMPLE.replace("  rows = 9,\n", "  rows = 9,\n  order = {\n    -- first ones\n"
                              "    'A', -- left\n    'B', -- middle\n    'C' -- right, no comma\n"
                              "    -- closing note\n  },\n")
        p = self.lua(text)
        fs = self.feats(p)
        self.assertEqual(fs["order"].value, ["A", "B", "C"])
        lua_table.write(fs["order"], ["A", "B2", "C", "D"])          # edit one, add one
        t = p.read_text()
        self.assertIn("    -- first ones\n    'A', -- left\n    'B2', -- middle\n"
                      "    'C', -- right, no comma\n    'D',\n    -- closing note\n  },\n", t)
        fs = self.feats(p)
        lua_table.write(fs["order"], ["C", "D"])                     # remove two
        t = p.read_text()
        self.assertIn("  order = {\n    'C', -- right, no comma\n    'D',\n    -- closing note\n  },\n", t)
        self.assertEqual(lua_table.dump(p)["order"], ["C", "D"])
        fs = self.feats(p)
        lua_table.write(fs["order"], ["X", "C", "D"])                # insert at the front
        self.assertEqual(lua_table.dump(p)["order"], ["X", "C", "D"])
        self.assertTrue(luac_ok(p))
        # a stale list is refused
        p.write_text(p.read_text().replace("'X'", "'Y'"))
        with self.assertRaises(ValueError):
            lua_table.write(fs["order"], ["X"])

    def test_refuses_non_scalar(self):
        p = self.lua()
        fs = self.feats(p)
        before = p.read_text()
        with self.assertRaises(ValueError):
            lua_table.write(fs["nested.list"], "1, 2")
        with self.assertRaises(ValueError):
            lua_table.write(fs["name"], "two\nlines")
        self.assertEqual(p.read_text(), before)

    def test_refuses_multiline_value(self):
        text = SAMPLE.replace('  name = "a-b",', '  name = "a" ..\n    "b",')
        p = self.lua(text)
        fs = self.feats(p)
        self.assertTrue(fs["name"].readonly)  # shown, not editable
        f = registry.Feature(id="x", title="name", section="Other", repo="t", kind="value",
                             value="ab", adapter="lua_table", key="name",
                             locator={"file": str(p), "path": ["name"]})
        with self.assertRaises(ValueError):
            lua_table.write(f, "zz")
        self.assertEqual(p.read_text(), text)

    def test_refuses_code(self):
        p = self.lua('return { home = os.getenv("HOME") }\n')
        with self.assertRaises(ValueError):
            lua_table.read(None, {"path": str(p)})

    def test_atomic_keeps_link_and_mode(self):
        real = self.lua(name="real.lua")
        os.chmod(real, 0o600)
        (self.dir / "linkdir").mkdir()
        link = self.dir / "linkdir" / "opts.lua"
        link.symlink_to(real)
        fs = self.feats(link)
        lua_table.write(fs["rows"], 2)
        self.assertTrue(link.is_symlink())
        self.assertEqual(stat.S_IMODE(real.stat().st_mode), 0o600)
        self.assertEqual(lua_table.dump(real)["rows"], 2)
        self.no_temp_left()

    def test_failed_check_leaves_file(self):
        p = self.lua()
        fs = self.feats(p)
        real_dump = lua_table.dump
        with mock.patch.object(lua_table, "dump", side_effect=[real_dump(p), {"rows": 1}]):
            with self.assertRaises(ValueError):
                lua_table.write(fs["rows"], 5)
        self.assertEqual(p.read_text(), SAMPLE)
        self.no_temp_left()

    def round_trip(self, src: Path, **spec):
        """Every editable value of a copy of a real file: writing it back
        unchanged is a no-op, writing a new value changes only that value,
        and writing the old one back restores the file byte for byte."""
        p = self.dir / src.name
        shutil.copy(src, p)
        original = p.read_bytes()
        fs = self.feats(p, **spec)
        n = 0
        for f in list(fs.values()):
            if f.readonly:
                continue
            old = f.value
            self.assertIn("unchanged", lua_table.write(f, old), f.key)
            if f.kind == "keybind":
                if old.get("disabled"):
                    continue
                new = {"mods": "SUPER CTRL ALT SHIFT", "key": "F24"}
            elif f.kind == "list":
                new = old + ([old[0]] if old else ["x"])
            elif isinstance(old, bool):
                new = not old
            elif isinstance(old, (int, float)):
                new = old + 1
            else:
                new = str(old) + " [\"x\"] -- y"
            before = lua_table.dump(p)
            lua_table.write(f, new)
            after = lua_table.dump(p)
            f.value = lua_table.coerce(f, new)
            self.assertTrue(luac_ok(p), f.key)
            changed = [k for k in set(before) | set(after) if not lua_table.same(before.get(k), after.get(k))]
            self.assertLessEqual(len(changed), 1, f.key)
            lua_table.write(f, old)
            f.value = old
            self.assertEqual(p.read_bytes(), original, f.key)
            n += 1
        return n

    def test_round_trip_real_niri_options(self):
        if not NIRI.exists():
            self.skipTest("no niri_options.lua in profiles/")
        n = self.round_trip(NIRI, binds="binds", bind_disable="disabled")
        self.assertGreater(n, 70)

    def test_round_trip_global_niri_options(self):
        n = self.round_trip(NIRI_GLOBAL, binds="binds", bind_disable="disabled")
        self.assertGreater(n, 100)

    def test_round_trip_real_common_options(self):
        self.assertGreater(self.round_trip(COMMON), 15)

    def test_real_niri_options_copy(self):
        if not NIRI.exists():
            self.skipTest("no niri_options.lua in profiles/")
        p = self.dir / "niri_options.lua"
        shutil.copy(NIRI, p)
        fs = self.feats(p, binds="binds", bind_disable="disabled")
        binds = [f for f in fs.values() if f.kind == "keybind"]
        self.assertGreater(len(binds), 50)
        self.assertTrue(all(b.can_disable for b in binds))
        self.assertIn("look.shadow.color", fs)
        self.assertEqual(fs["look.shadow.offset"].value, [0, 5])
        before = lua_table.dump(p)
        lua_table.write(fs["look.gaps_in"], 6)
        lua_table.write(binds[0], {"mods": "SUPER CTRL ALT SHIFT", "key": "F12"})
        lua_table.write(binds[1], dict(binds[1].value, disabled=True))
        after = lua_table.dump(p)
        self.assertEqual(after["look"]["gaps_in"], 6)
        self.assertEqual(after["binds"][0]["key"], "F12")
        before["look"]["gaps_in"] = 6
        before["binds"][0].update(mods="SUPER CTRL ALT SHIFT", key="F12")
        before["binds"][1]["disabled"] = True
        self.assertEqual(before, after)
        self.assertTrue(luac_ok(p))

    def test_global_niri_options_copy(self):
        p = self.dir / "niri_options.lua"
        shutil.copy(NIRI_GLOBAL, p)
        fs = self.feats(p, binds="binds", bind_disable="disabled")
        binds = [f for f in fs.values() if f.kind == "keybind"]
        self.assertGreater(len(binds), 60)
        self.assertIn("workspaces.rows", fs)
        self.assertEqual(fs["features.columns"].kind, "toggle")
        self.assertEqual(fs["workspaces.monitor_order"].kind, "list")
        before = lua_table.dump(p)
        lua_table.write(fs["features.columns"], True)
        lua_table.write(fs["workspaces.monitor_order"], ["DP-2", "DP-1"])
        lua_table.write(binds[1], dict(binds[1].value, disabled=True))
        after = lua_table.dump(p)
        before["features"]["columns"] = True
        before["workspaces"]["monitor_order"] = ["DP-2", "DP-1"]
        before["binds"][1]["disabled"] = True
        self.assertEqual(before, after)
        self.assertTrue(luac_ok(p))

    def test_common_options_copy(self):
        p = self.dir / "common_options.lua"
        shutil.copy(COMMON, p)
        fs = self.feats(p)
        self.assertEqual(fs["cursor.size"].value, 24)
        lua_table.write(fs["monitors[1].scale"], "1.25")
        self.assertEqual(lua_table.dump(p)["monitors"][0]["scale"], "1.25")


class JsonFileTest(Tmp):
    def test_read_write(self):
        p = self.dir / "shell.json"
        p.write_text(json.dumps({"bar": {"workspaces": {"shown": 5}, "persistent": True},
                                 "paths": {"wallpaperDir": "~/Pictures"}, "tags": ["a"],
                                 "rules": [{"x": 1}]}, indent=2) + "\n")
        fs = {f.key: f for f in json_file.read(None, {"path": str(p), "repo": "caelestia"})}
        self.assertEqual(fs["bar.workspaces.shown"].kind, "number")
        self.assertEqual(fs["bar.workspaces.shown"].section, "Bar")
        self.assertEqual(fs["paths.wallpaperDir"].title, "Wallpaper Dir")
        self.assertEqual(fs["paths.wallpaperDir"].section, "Wallpapers")
        self.assertEqual((fs["tags"].kind, fs["tags"].value, fs["tags"].readonly), ("list", ["a"], False))
        self.assertTrue(fs["rules"].readonly)
        json_file.write(fs["bar.workspaces.shown"], 7.0)
        json_file.write(fs["bar.persistent"], False)
        json_file.write(fs["tags"], ["a", "b", 3])
        d = json.loads(p.read_text())
        self.assertEqual(d["bar"]["workspaces"]["shown"], 7)
        self.assertIs(d["bar"]["persistent"], False)
        self.assertEqual(d["tags"], ["a", "b", 3])
        self.assertTrue(p.read_text().startswith('{\n  "bar"'))
        self.no_temp_left()

    def test_stale_list_refused(self):
        p = self.dir / "c.json"
        p.write_text('{"l": [1, 2]}')
        f = json_file.read(None, {"path": str(p)})[0]
        p.write_text('{"l": [1, 2, 3]}')
        with self.assertRaises(ValueError):
            json_file.write(f, [1])
        self.assertEqual(p.read_text(), '{"l": [1, 2, 3]}')

    def test_one_line_file_stays_one_line(self):
        p = self.dir / "c.json"
        p.write_text('{"a":1,"b":"x"}')
        f = {f.key: f for f in json_file.read(None, {"path": str(p)})}["a"]
        json_file.write(f, 2)
        self.assertEqual(p.read_text(), '{"a":2,"b":"x"}')

    def test_defaults_fill_missing(self):
        p = self.dir / "config.json"
        p.write_text('{"a": {"x": 1}}')
        dp = self.dir / "defaults.json"
        dp.write_text('{"a": {"x": 0, "y": true, "z": ["q"]}}')
        fs = {f.key: f for f in json_file.read(None, {"path": str(p), "defaults": str(dp)})}
        self.assertEqual(fs["a.x"].value, 1)
        self.assertTrue(fs["a.y"].value)
        json_file.write(fs["a.y"], False)
        json_file.write(fs["a.z"], ["q", "r"])
        self.assertEqual(json.loads(p.read_text()), {"a": {"x": 1, "y": False, "z": ["q", "r"]}})

    def test_defaults_are_project_relative(self):
        rel = "recipes/data/caelestia-shell.defaults.json"
        if not (PROJECT / rel).exists():
            self.skipTest("no caelestia defaults")
        cwd = os.getcwd()
        os.chdir(self.dir)                                  # not the project dir
        try:
            fs = json_file.read(None, {"path": str(self.dir / "shell.json"), "defaults": rel})
        finally:
            os.chdir(cwd)
        self.assertGreater(len(fs), 20)
        self.assertEqual(json_file.defaults_path(rel), PROJECT / rel)
        # an install has no upstream/ dev clones: fall back to the clone cache
        cached = paths.CACHE / "nobody__repo/defaults.json"
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_text('{"k": 1}')
        self.assertEqual(json_file.defaults_path("upstream/nobody__repo/defaults.json"), cached)

    def test_never_fakes_a_staged_profile(self):
        f = registry.Feature(id="x", title="x", section="Other", repo="p", kind="number", value=1,
                             adapter="json_file", key="x",
                             locator={"file": str(paths.STORE / "ghost/config/ghost/c.json"), "path": ["x"]})
        with self.assertRaises(ValueError):
            json_file.write(f, 2)
        self.assertFalse((paths.STORE / "ghost").exists())

    def test_round_trip_real_defaults(self):
        n = 0
        for src in sorted((PROJECT / "recipes/data").glob("*.json")):
            p = self.dir / src.name
            shutil.copy(src, p)
            data = json.loads(p.read_text())
            for f in json_file.read(None, {"path": str(p)}):
                if f.readonly:
                    continue
                old = f.value
                self.assertIn("unchanged", json_file.write(f, old), (src.name, f.key))
                new = (old + ["x"]) if f.kind == "list" else (not old) if isinstance(old, bool) else \
                    (old + 1) if isinstance(old, (int, float)) else f"{old}\"\\"
                json_file.write(f, new)
                f.value = json_file.coerce(f, new)
                json_file.write(f, old)
                f.value = old
                n += 1
            self.assertEqual(json.loads(p.read_text()), data, src.name)
            self.assertEqual(p.read_bytes(), src.read_bytes(), src.name)   # formatting kept
        self.assertGreater(n, 100)


EXPORT = """
[bar]
order = [ "default" ]

    [bar.default]
    enabled = true
    thickness = 34
    position = "top"
    background_opacity = 1.0
    center = [ "clock" ]

[[session.actions]]
id = "lock"

[plugin_settings."me/demo"]
label = "hi"
"""


class NoctaliaTest(unittest.TestCase):
    def run_fake(self, cmd, **kw):
        self.calls.append(cmd)
        if cmd[1] == "config":
            return mock.Mock(returncode=0, stdout=EXPORT, stderr="")
        if cmd[2] == "config-get":
            return mock.Mock(returncode=0, stdout=self.get_reply, stderr="")
        return mock.Mock(returncode=0, stdout="ok\n", stderr="")

    def setUp(self):
        self.calls = []
        self.get_reply = '[ "clock" ]\n'
        mock.patch.object(noctalia.subprocess, "run", side_effect=self.run_fake).start()
        mock.patch.object(noctalia, "available", return_value=True).start()

    def tearDown(self):
        mock.patch.stopall()

    def test_read_and_command(self):
        fs = {f.key: f for f in noctalia.read(None, {"repo": "noctalia"})}
        self.assertEqual(self.calls[0], ["noctalia", "config", "export", "full", "--credentials", "omit"])
        self.assertEqual(fs["bar.default.enabled"].kind, "toggle")
        self.assertEqual(fs["bar.default.enabled"].section, "Bar")
        self.assertEqual((fs["bar.order"].kind, fs["bar.order"].value), ("list", ["default"]))
        self.assertTrue(fs["session.actions"].readonly)
        noctalia.write(fs["bar.default.position"], "bottom")
        noctalia.write(fs["bar.default.thickness"], 40.0)
        noctalia.write(fs["bar.default.background_opacity"], 1)
        noctalia.write(fs["plugin_settings.me/demo.label"], 'say "hi" \\ ok')
        noctalia.write(fs["bar.default.center"], ["clock", "media", 3])
        sets = [c for c in self.calls if c[1] == "msg" and c[2] == "config-set"]
        self.assertEqual(sets[0], ["noctalia", "msg", "config-set", "bar.default.position", '"bottom"'])
        self.assertEqual(sets[1][-1], "40")
        self.assertEqual(sets[2][-1], "1.0")
        self.assertEqual(sets[3][3], 'plugin_settings."me/demo".label')
        self.assertEqual(sets[4][3:], ["bar.default.center", '["clock", "media", 3]'])
        # what Noctalia does with it: parse "<path>=<value>" as TOML
        for c in sets:
            tomllib.loads(f"{c[3]}={c[4]}")
        self.assertEqual(tomllib.loads(f"{sets[3][3]}={sets[3][4]}")["plugin_settings"]["me/demo"]["label"],
                         'say "hi" \\ ok')

    def test_stale_list_refused(self):
        fs = {f.key: f for f in noctalia.read(None, {})}
        self.get_reply = '[ "clock", "tray" ]\n'          # changed in Noctalia's own settings
        with self.assertRaises(ValueError):
            noctalia.write(fs["bar.default.center"], [])
        self.assertFalse([c for c in self.calls if c[2:3] == ["config-set"]])

    def test_refusal(self):
        fs = {f.key: f for f in noctalia.read(None, {})}
        mock.patch.object(noctalia.subprocess, "run", return_value=mock.Mock(
            returncode=1, stdout="error: bar.default.enabled: expected a boolean\n", stderr="")).start()
        with self.assertRaises(ValueError):
            noctalia.write(fs["bar.default.enabled"], False)
        mock.patch.object(noctalia.subprocess, "run", return_value=mock.Mock(
            returncode=1, stdout="", stderr="error: noctalia is not running\n")).start()
        with self.assertRaises(ValueError):
            noctalia.write(fs["bar.default.enabled"], False)


class HyprBindsTest(unittest.TestCase):
    def test_features(self):
        data = [{"modmask": 65, "key": "B", "keycode": 0, "description": "browser",
                 "dispatcher": "HL.Dispatcher(exec_cmd)", "arg": "10", "submap": ""},
                {"modmask": 64, "key": "", "keycode": 10, "description": "",
                 "dispatcher": "workspace", "arg": "1", "submap": "", "locked": True}]
        fs = hypr_binds.features_from(data, "p")
        self.assertEqual(fs[0].value, {"mods": "SUPER SHIFT", "key": "B"})
        self.assertEqual(fs[0].subtitle, "exec_cmd")
        self.assertEqual(fs[1].value["key"], "code:10")
        self.assertTrue(all(f.readonly for f in fs))

    def test_only_reads(self):
        with mock.patch.object(hypr_binds.subprocess, "run",
                               return_value=mock.Mock(returncode=0, stdout="[]")) as run:
            hypr_binds.read(None, {})
        self.assertEqual(run.call_args[0][0], ["hyprctl", "binds", "-j"])


class DaemonsTest(Tmp):
    def setUp(self):
        super().setUp()
        self.p = mock.patch.object(paths, "SETTINGS", self.dir / "settings.toml")
        self.p.start()

    def tearDown(self):
        self.p.stop()
        super().tearDown()

    def test_toggle(self):
        fs = {f.locator["daemon"]: f for f in daemons.read(None, {})}
        self.assertTrue(fs["clipboard"].value)
        daemons.write(fs["clipboard"], False)
        daemons.write(fs["idle"], False)
        self.assertEqual(daemons.disabled(), ["clipboard", "idle"])
        daemons.write(fs["clipboard"], True)
        self.assertEqual(daemons.disabled(), ["idle"])
        self.no_temp_left()

    def test_keeps_other_settings(self):
        paths.SETTINGS.write_text('# mine\n[ui]\ntheme = "dark"\n\n[daemons] # fallbacks\ndisabled = []\nother = 1\n'
                                  '\n[[overrides]]\nfile = "x"\n')
        fs = {f.locator["daemon"]: f for f in daemons.read(None, {})}
        daemons.write(fs["polkit"], False)
        text = paths.SETTINGS.read_text()
        self.assertIn('theme = "dark"', text)
        self.assertIn("other = 1", text)
        self.assertIn('disabled = ["polkit"]', text)
        self.assertEqual(tomllib.loads(text)["overrides"], [{"file": "x"}])


@unittest.skipUnless(HAVE_LUA, "lua not installed")
class RegistryTest(Tmp):
    def test_collect_and_features_table(self):
        from shellhub.recipe import Recipe
        p = self.lua()
        r = Recipe("demo", {"id": "demo", "group": "shell", "settings": [
            {"adapter": "lua_table", "file": str(p), "sections": {"rows": "Workspaces"}},
            {"adapter": "lua_table", "file": str(p)},          # duplicate: listed once
            {"adapter": "json_file", "file": str(self.dir / "missing.json")},
        ], "features": [
            {"setting": "rows", "title": "Rows", "min": 1, "max": 9, "help": "rows help"},
            {"id": "booru", "title": "Booru sidebar", "section": "wallpapers", "kind": "toggle", "value": False},
        ]}, p)
        feats, problems = registry.collect([r], live=False)
        by = {f.key: f for f in feats}
        self.assertEqual(by["rows"].section, "Workspaces")
        self.assertEqual((by["rows"].min, by["rows"].max, by["rows"].subtitle), (1, 9, "rows help"))
        self.assertEqual(by["booru"].section, "Wallpapers")
        self.assertTrue(by["booru"].readonly)
        self.assertEqual(sum(1 for f in feats if f.key == "rows"), 1)
        # a file that doesn't exist yet (written on the shell's first run) is
        # not a problem, it is listed apart
        self.assertEqual(problems, [])
        got = registry.load_all([r], live=False)
        self.assertEqual([repo for repo, _ in got.not_yet], ["demo"])
        self.assertIn("missing.json", got.not_yet[0][1])
        self.assertTrue(all(f.section in registry.SECTIONS for f in feats))
        self.assertEqual(registry.write(by["rows"], 4), "Rows: saved to opts.lua")
        self.assertEqual(by["rows"].value, 4)
        self.assertEqual(registry.write(by["nested.list"], [1, 2, 3]), "List: saved to opts.lua")
        with self.assertRaises(PermissionError):
            registry.write(by["booru"], True)

    def test_inactive_profile_reads_its_saved_copy(self):
        # ambxst writes ~/.config/ambxst/config/bar.json; switched away, the
        # switcher keeps it in runtime/<id>/files/ambxst/..., and that copy
        # is the one to read and edit until the next switch puts it back
        import json
        from unittest import mock
        from shellhub import paths
        from shellhub.recipe import Recipe
        home = self.dir / "home"
        root = home / ".config/shell-hub"
        saved = root / "runtime/amb/files/amb/config/bar.json"
        saved.parent.mkdir(parents=True)
        saved.write_text('{"position": "top"}')
        (root / "runtime/amb/manifest.json").write_text(json.dumps({"paths": {"amb": "dir"}}))
        with mock.patch.multiple(paths, HOME=home, CONFIG=home / ".config", ROOT=root, STORE=root / "profiles"):
            r = Recipe("amb", {"id": "amb", "group": "shell"}, self.dir / "amb.toml")
            live = home / ".config/amb/config/bar.json"
            self.assertEqual(registry.resolve_file(r, "~/.config/amb/config/bar.json", "other"), saved)
            # the active profile uses the live file; a path not saved stays live
            self.assertEqual(registry.resolve_file(r, "~/.config/amb/config/bar.json", "amb"), live)
            self.assertEqual(registry.resolve_file(r, "~/.config/amb/config/x.json", "other"),
                             home / ".config/amb/config/x.json")

    def test_features_only_match_own_settings(self):
        from shellhub.recipe import Recipe
        a = self.lua(name="a.lua")
        b = self.lua(name="b.lua")
        ra = Recipe("aa", {"id": "aa", "settings": [{"adapter": "lua_table", "file": str(a)}]}, a)
        rb = Recipe("bb", {"id": "bb", "settings": [{"adapter": "lua_table", "file": str(b)}],
                           "features": [{"setting": "rows", "title": "B rows"}]}, b)
        feats, _ = registry.collect([ra, rb], live=False)
        titles = {(f.repo, f.key): f.title for f in feats}
        self.assertEqual(titles[("aa", "rows")], "Rows")
        self.assertEqual(titles[("bb", "rows")], "B rows")

    def test_sections_and_conflicts(self):
        self.assertEqual(registry.section_of("bar.default.enabled"), "Bar")
        self.assertEqual(registry.section_of("screenshots"), "Screenshots & OCR")
        self.assertEqual(registry.section_of("lock & IDLE"), "Lock & idle")
        self.assertEqual(registry.section_of("zzz"), "Other")
        mk = lambda i, mods, key, ad="lua_table", repo="r", **v: registry.Feature(  # noqa: E731
            id=i, title=i, section="Keybinds", repo=repo, kind="keybind",
            value={"mods": mods, "key": key, **v}, adapter=ad)
        a, b, live_a = mk("a", "SUPER", "D"), mk("b", "SHIFT SUPER", "k"), mk("la", "SUPER", "d", "hypr_binds")
        other = mk("o", "SUPER", "D", repo="other-profile")
        sub = mk("s", "SUPER", "D", submap="resize")
        fs = [a, b, live_a, other, sub]
        self.assertEqual(registry.conflicts(a, {"mods": "super shift", "key": "K"}, fs), [b])
        self.assertEqual(registry.conflicts(a, {"mods": "SUPER", "key": "D"}, fs), [])
        self.assertEqual(registry.conflicts(b, {"mods": "SUPER", "key": "D"}, fs), [a, live_a])
        self.assertEqual(registry.keybind_label({"mods": "SUPER SHIFT", "key": "code:10"}), "Super+Shift+1")
        # dedupe hides a live bind only behind a bind of the same profile
        kept = registry._dedupe_live_binds([other, mk("lo", "SUPER", "Q", "hypr_binds")])
        self.assertEqual(len(kept), 2)

    def test_write_refuses_collision_unless_forced(self):
        p = self.lua()
        fs = {f.key: f for f in lua_table.read(None, {"path": str(p), "repo": "r", "bind_disable": "disabled"})}
        live = registry.Feature(id="l", title="Terminal", section="Keybinds", repo="r", kind="keybind",
                                value={"mods": "SUPER", "key": "Q"}, adapter="hypr_binds", readonly=True)
        feats = list(fs.values()) + [live]
        with self.assertRaises(registry.Conflict) as cm:
            registry.write(fs["binds[1]"], {"mods": "SUPER", "key": "q"}, feats=feats)
        self.assertEqual(cm.exception.clash, [live])
        self.assertEqual(lua_table.dump(p)["binds"][0]["key"], "D")
        registry.write(fs["binds[1]"], {"mods": "SUPER", "key": "Q"}, feats=feats, force=True)
        self.assertEqual(lua_table.dump(p)["binds"][0]["key"], "Q")

    def test_parse_item(self):
        self.assertEqual(registry.parse_item("3", [1, 2]), 3)
        self.assertEqual(registry.parse_item("2.5", [1, 2]), 2.5)
        with self.assertRaises(ValueError):
            registry.parse_item("x", [1, 2])
        self.assertEqual(registry.parse_item("3", ["a"]), "3")
        self.assertIs(registry.parse_item("False", [True]), False)
        self.assertEqual(registry.parse_item("7", []), 7)
        self.assertEqual(registry.parse_item("clock", []), "clock")
        self.assertEqual(registry.list_label(["a", "b"]), "2 items: a, b")


class ResolveTest(Tmp):
    def recipe(self, rid="prof"):
        from shellhub.recipe import Recipe
        return Recipe(rid, {"id": rid, "files": [{"from": "x", "to": "prof"}]}, self.dir / "r.toml")

    def test_inactive_uses_staged_copy(self):
        r = self.recipe()
        with self.assertRaises(FileNotFoundError):            # not staged: never invent a store dir
            registry.resolve_file(r, "~/.config/prof/c.json", None)
        (paths.STORE / "prof/config/prof").mkdir(parents=True)
        try:
            self.assertEqual(registry.resolve_file(r, "~/.config/prof/c.json", None),
                             paths.STORE / "prof/config/prof/c.json")
            self.assertEqual(registry.resolve_file(r, "$HOME/.config/prof/c.json", "other"),
                             paths.STORE / "prof/config/prof/c.json")
            # outside the owned paths: the shared file itself
            self.assertEqual(registry.resolve_file(r, "~/.config/shared.json", None),
                             paths.CONFIG / "shared.json")
            # a staged link that leads out of the profile is not edited while inactive
            (paths.STORE / "prof/config/prof/out.json").symlink_to(self.dir / "elsewhere.json")
            with self.assertRaises(ValueError):
                registry.resolve_file(r, "~/.config/prof/out.json", None)
        finally:
            shutil.rmtree(paths.STORE / "prof")

    def test_active_resolves_the_link_now(self):
        r = self.recipe()
        store = paths.STORE / "prof/config/prof"
        store.mkdir(parents=True)
        paths.CONFIG.mkdir(parents=True, exist_ok=True)
        (paths.CONFIG / "prof").symlink_to(store)
        try:
            self.assertEqual(registry.resolve_file(r, "~/.config/prof/c.json", "prof"), store / "c.json")
        finally:
            (paths.CONFIG / "prof").unlink()
            shutil.rmtree(paths.STORE / "prof")

    def test_config_home(self):
        with mock.patch.object(paths, "CONFIG", self.dir / "xdg"):
            self.assertEqual(registry.expand("~/.config/a/b"), self.dir / "xdg/a/b")
            self.assertEqual(registry.expand("~/.local/x"), paths.HOME / ".local/x")


class ReviewFixesTest(Tmp):
    """Regressions from the 2026-12-07 settings-center review."""

    def test_float_rows_show_every_decimal(self):
        from shellhub.adapters import decimals, number_bounds
        self.assertEqual(number_bounds(0.875)["digits"], 3)          # was 2: shown (and re-read) as 0.88
        self.assertEqual(number_bounds(0.5)["digits"], 2)
        self.assertEqual(number_bounds(0.30000001192092896)["digits"], 2)   # Noctalia's 32-bit floats
        self.assertEqual(number_bounds(1234.5678)["digits"], 4)
        self.assertEqual(decimals(1 / 3), 6)
        self.assertEqual(number_bounds(3)["digits"], 0)
        p = self.dir / "c.json"
        p.write_text('{"opacity": 0.875}\n')
        f = json_file.read(None, {"path": str(p)})[0]
        self.assertEqual(f.digits, 3)

    def test_json_refuses_non_finite_numbers(self):
        p = self.dir / "c.json"
        p.write_text('{"a": 1, "b": 0.5, "l": [1, 2]}\n')
        fs = {f.key: f for f in json_file.read(None, {"path": str(p)})}
        for key, bad in (("a", "inf"), ("b", float("nan")), ("b", "-Infinity"), ("l", [1, float("inf")])):
            with self.assertRaises(ValueError, msg=(key, bad)):
                json_file.write(fs[key], bad)
        self.assertEqual(p.read_text(), '{"a": 1, "b": 0.5, "l": [1, 2]}\n')

    def test_sections_from_camel_case_keys_and_file_names(self):
        from shellhub.registry import section_of
        self.assertEqual(section_of("barColor"), "Bar")
        self.assertEqual(section_of("nightLight.enabled"), "Monitors & input")
        self.assertEqual(section_of("hoverToReveal"), "Other")
        (self.dir / "theme.json").write_text('{"srBarBg": {"opacity": 1}, "roundness": 8}\n')
        (self.dir / "config.json").write_text('{"barColor": "#fff", "roundness": 8}\n')
        theme = {f.key: f.section for f in json_file.read(None, {"path": str(self.dir / "theme.json")})}
        self.assertEqual(theme, {"srBarBg.opacity": "Appearance", "roundness": "Appearance"})
        conf = {f.key: f.section for f in json_file.read(None, {"path": str(self.dir / "config.json")})}
        self.assertEqual(conf, {"barColor": "Bar", "roundness": "Other"})

    def test_lua_missing_is_a_readable_refusal(self):
        with mock.patch.object(lua_table.subprocess, "run", side_effect=FileNotFoundError("lua")):
            with self.assertRaises(ValueError) as cm:
                lua_table.dump(self.lua())
        self.assertIn("dnf install lua", str(cm.exception))

    @unittest.skipUnless(HAVE_LUA, "lua not installed")
    def test_lua_init_is_ignored(self):
        with mock.patch.dict(os.environ, {"LUA_INIT": 'io.write("junk")'}):
            self.assertEqual(lua_table.dump(self.lua())["rows"], 9)


class GuiImportTest(unittest.TestCase):
    def setUp(self):
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
        except (ImportError, ValueError):
            self.skipTest("no GTK 4 / libadwaita")

    def test_number_rows_ignore_display_rounding(self):
        from shellhub.gui import settings
        self.assertTrue(settings.same_number(0.3, 0.30000001192092896, 2))   # GTK re-read "0.30"
        self.assertTrue(settings.same_number(7, 7, 0))
        self.assertFalse(settings.same_number(0.35, 0.3, 2))
        self.assertFalse(settings.same_number(8, 7, 0))
        self.assertFalse(settings.same_number(1, None, 0))

    def test_daemon_toggle_records_what_it_started(self):
        """The settings center's daemon toggle writes state.json "fallbacks",
        like `shell-hub daemons`, so the next switch stops what it started."""
        from shellhub.gui import settings
        state = {"active": "p", "owned": ["hypr"], "fallbacks": {"clipboard": "wl-paste"}}
        written = []
        fake = mock.Mock(read_state=lambda: dict(state),
                         ensure_daemons=lambda r: {"notifications": "swaync"},
                         write_state=written.append)
        with mock.patch.dict(sys.modules, {"shellhub.switch": fake}), \
                mock.patch("shellhub.switch", fake, create=True), \
                mock.patch.object(settings.recipe_mod, "load", return_value=object()):
            self.assertEqual(settings.follow_daemons(), {"notifications": "swaync"})
        self.assertEqual(written, [{"active": "p", "owned": ["hypr"], "fallbacks": {"notifications": "swaync"}}])

    def test_module_imports(self):
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
        except (ImportError, ValueError):
            self.skipTest("no GTK 4 / libadwaita")
        from shellhub.gui import settings
        c = settings.parse_color("rgba(7fc8ffff)")
        self.assertEqual(settings.format_color(c, "rgba(00000000)"), "rgba(7fc8ffff)")
        for name in ("row", "_list_ctl", "_keybind_ctl", "home_page", "shells_page", "topic_page"):
            self.assertTrue(callable(getattr(settings.SettingsWindow, name)), name)
        self.assertEqual(settings.key_name("Page_Down"), "Page Down")
        self.assertEqual(settings.key_name("down"), "Down")
        self.assertEqual(settings.key_name("XF86AudioRaiseVolume"), "Volume up")
        self.assertEqual(settings.key_name("F"), "F")


if __name__ == "__main__":
    unittest.main()
