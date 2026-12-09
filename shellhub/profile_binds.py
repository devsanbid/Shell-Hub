"""A profile's own keybinds, read from its staged Hyprland config without
starting anything.

`Hyprland --verify-config` runs the config (switch.verify_profile, which
stubs program starts) with hl.bind, hl.unbind and hl.define_submap
recorded. Binds made by shell-hub's common and global layers (global
binds, the settings key) are left out, so the list is what the shell binds itself,
including the binds the global layer replaces. Takes ~0.1 s a profile;
cached in the profile's store dir (binds.json) until a config file changes.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from . import paths
from .registry import combo as combo_key, norm_mods

# bump when the recorder writes more: cached binds.json files are read again
RECORDER_VERSION = 3
RECORDER = r'''
local _out = io.open(%(out)s, "w")
local _sub = ""
local _cmds = setmetatable({}, { __mode = "k" })
local _ex = hl.dsp.exec_cmd
hl.dsp.exec_cmd = function(c, ...)
  local d = _ex(c, ...)
  pcall(function() _cmds[d] = c end)
  return d
end
-- shell-hub's own binds (the common and global layers, the Niri features)
-- aren't the shell's. niri.lua also binds a profile's own keys for it
-- (kooldots-niri), so only the global layer's flag and files count.
local function _common()
  if rawget(_G, "SHELLHUB_GLOBAL_BINDING") then return true end
  for lvl = 3, 10 do
    local i = debug.getinfo(lvl, "S")
    if not i then break end
    local src = i.source or ""
    if src:find("/shell%%-hub/common/common%%.lua$") or src:find("/shell%%-hub/common/global_apply%%.lua$") then
      return true
    end
  end
  return false
end
local function _esc(s) return (tostring(s or ""):gsub("[\t\r\n]", " ")) end
-- Each hl.dsp call as the Lua that made it ("hl.dsp.focus({ workspace = 3 })"),
-- so the settings center can copy a shell's bind to the global layer.
-- Arguments that aren't plain data (functions, userdata) leave it out.
local _exprs = setmetatable({}, { __mode = "k" })
local function _ser(v, depth)
  depth = depth or 0
  local t = type(v)
  if t == "nil" or t == "boolean" then return tostring(v) end
  if t == "number" then return (v == v and v ~= math.huge and v ~= -math.huge) and tostring(v) or nil end
  if t == "string" then return string.format("%%q", v):gsub("\\\n", "\\n") end
  if t ~= "table" or depth > 6 then return nil end
  local parts, n = {}, #v
  for i = 1, n do
    local s = _ser(v[i], depth + 1)
    if not s then return nil end
    parts[#parts + 1] = s
  end
  local keys = {}
  for k in pairs(v) do
    if not (math.type(k) == "integer" and k >= 1 and k <= n) then keys[#keys + 1] = k end
  end
  table.sort(keys, function(x, y) return tostring(x) < tostring(y) end)
  for _, k in ipairs(keys) do
    local s = _ser(v[k], depth + 1)
    local ks = type(k) == "string" and k:match("^[%%a_][%%w_]*$") and k or (_ser(k, depth + 1) and "[" .. _ser(k, depth + 1) .. "]")
    if not s or not ks then return nil end
    parts[#parts + 1] = ks .. " = " .. s
  end
  return #parts == 0 and "{}" or "{ " .. table.concat(parts, ", ") .. " }"
end
local function _wrap(tbl, path, seen)
  if type(tbl) ~= "table" or seen[tbl] then return end
  seen[tbl] = true
  local names = {}
  for k in pairs(tbl) do if type(k) == "string" then names[#names + 1] = k end end
  for _, k in ipairs(names) do
    local f = tbl[k]
    if type(f) == "function" then
      local p = path .. "." .. k
      tbl[k] = function(...)
        local d = f(...)
        local args = {}
        for i = 1, select("#", ...) do
          local s = _ser((select(i, ...)))
          if not s then return d end
          args[i] = s
        end
        pcall(function() _exprs[d] = p .. "(" .. table.concat(args, ", ") .. ")" end)
        return d
      end
    elseif type(f) == "table" then
      _wrap(f, path .. "." .. k, seen)
    end
  end
end
pcall(_wrap, hl.dsp, "hl.dsp", {})
-- a bind's options other than its description (repeating, locked, mouse …), as JSON
local function _opts(o)
  if type(o) ~= "table" then return "" end
  local parts = {}
  for k, v in pairs(o) do
    if type(k) == "string" and k ~= "description" and k ~= "desc" then
      local t = type(v)
      if t == "boolean" or (t == "number" and v == v and v ~= math.huge and v ~= -math.huge) then
        parts[#parts + 1] = string.format("%%q", k) .. ":" .. tostring(v)
      elseif t == "string" then
        parts[#parts + 1] = string.format("%%q", k) .. ":\"" .. v:gsub("[%%c\"\\]", function(ch)
          return string.format("\\u%%04x", ch:byte()) end) .. "\""
      end
    end
  end
  table.sort(parts)
  return #parts > 0 and "{" .. table.concat(parts, ",") .. "}" or ""
end
local _b, _u, _ds = hl.bind, hl.unbind, hl.define_submap
hl.bind = function(c, a, o, ...)
  if not _common() then
    local desc = type(o) == "table" and o.description or ""
    local ok, cmd = pcall(function() return _cmds[a] end)
    local act = (ok and cmd) and ("exec " .. cmd) or (type(a) == "function" and "lua" or tostring(a))
    local eok, ex = pcall(function() return _exprs[a] end)
    _out:write(table.concat({ "B", _sub, _esc(c), _esc(desc), _esc(act), _esc(eok and ex or ""), _esc(_opts(o)) }, "\t"), "\n")
    _out:flush()
  end
  return _b(c, a, o, ...)
end
hl.unbind = function(c, ...)
  if not _common() then
    _out:write(table.concat({ "U", _sub, _esc(c) }, "\t"), "\n")
    _out:flush()
  end
  return _u(c, ...)
end
if _ds then
  hl.define_submap = function(n, ...)
    local args = { ... }
    for i, a in ipairs(args) do
      if type(a) == "function" then
        local f = a
        args[i] = function(...) local p = _sub; _sub = n; local r = f(...); _sub = p; return r end
      end
    end
    return _ds(n, table.unpack(args))
  end
end
'''


def parse_combo(c: str) -> tuple[str, str]:
    """'SUPER + SHIFT + q' / 'SUPER SHIFT, Q' -> ('SUPER SHIFT', 'q')."""
    parts = [p.strip() for p in c.replace(",", "+").split("+") if p.strip()]
    if not parts:
        return "", ""
    if len(parts) == 1 and " " in parts[0]:          # 'SUPER Q'
        parts = parts[0].split()
    return norm_mods(" ".join(parts[:-1])), parts[-1]


def parse(text: str) -> list[dict]:
    """Recorder lines -> the binds left after the unbinds, in order."""
    out: list[dict] = []
    for ln in text.splitlines():
        f = ln.split("\t")
        if len(f) < 3:
            continue
        mods, key = parse_combo(f[2])
        if not key:
            continue
        ident = (f[1], combo_key(mods, key))
        if f[0] == "U":
            out = [b for b in out if (b["submap"], combo_key(b["mods"], b["key"])) != ident]
        elif f[0] == "B":
            b = {"mods": mods, "key": key, "submap": f[1],
                 "desc": f[3] if len(f) > 3 else "", "action": f[4] if len(f) > 4 else ""}
            if len(f) > 5 and f[5]:
                b["expr"] = f[5]
            if len(f) > 6 and f[6]:
                try:
                    o = json.loads(f[6])
                    if isinstance(o, dict) and o:
                        b["opts"] = o
                except ValueError:
                    pass
            out.append(b)
    return out


def _hypr_dir(rid: str) -> Path:
    from .switch import store_path
    return store_path(rid, "hypr")


def _stamp(rid: str) -> str:
    """Changes when any file of the profile's Hyprland config (or the
    common layer's options it loads) changes."""
    h = _hypr_dir(rid)
    newest, count = 0.0, 0
    if h.exists():
        for root, _dirs, files in os.walk(h.resolve()):
            for n in files:
                if n.endswith(".lua"):
                    try:
                        newest = max(newest, os.stat(os.path.join(root, n)).st_mtime)
                        count += 1
                    except OSError:
                        pass
    return f"{RECORDER_VERSION}:{newest:.3f}:{count}"


def _cache(rid: str) -> Path:
    return paths.STORE / rid / "binds.json"


def binds(rid: str, refresh: bool = False) -> list[dict]:
    """The profile's own binds: [{mods, key, submap, desc, action}].
    [] for a profile with no staged Hyprland config."""
    if not (_hypr_dir(rid) / "hyprland.lua").exists():
        return []
    stamp = _stamp(rid)
    cache = _cache(rid)
    if not refresh and cache.exists():
        try:
            data = json.loads(cache.read_text())
            if data.get("stamp") == stamp:
                return data["binds"]
        except (OSError, ValueError, KeyError):
            pass
    from .stage import _lua_str
    from .switch import verify_profile
    fd, out = tempfile.mkstemp(prefix=f"shellhub-binds-{rid}-")
    os.close(fd)
    try:
        v = verify_profile(rid, prelude=RECORDER % {"out": _lua_str(out)})
        got = parse(Path(out).read_text())
    finally:
        os.unlink(out)
    if not got and not v.get("ok"):
        raise RuntimeError(f"{rid}: Hyprland could not read the config: {'; '.join(v.get('errors', [])[:2])}")
    try:
        cache.write_text(json.dumps({"stamp": stamp, "binds": got}))
    except OSError:
        pass                                    # read-only store: just don't cache
    return got


def title(b: dict) -> str:
    """What a bind does, for a row title (a long command is cut short)."""
    if b.get("desc"):
        return b["desc"]
    a = b.get("action", "")
    if a.startswith("exec "):
        cmd = " ".join(a[5:].split())
        return "Run " + (cmd if len(cmd) <= 80 else cmd[:79] + "…")
    if a.startswith("HL.Dispatcher(") and a.endswith(")"):
        return a[len("HL.Dispatcher("):-1].replace("_", " ")
    return "Lua function" if a == "lua" else a
