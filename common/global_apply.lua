-- shell-hub global layer logic: Hyprland settings and keybinds every shell
-- gets, over its own. Values: global.lua beside this file (the settings
-- center's Global page writes it). Run last in every profile's config:
-- by common.lua, or by stage.py's GLOBAL_HOOK in profiles that leave the
-- common layer out. A shell's own bind on a global bind's keys is replaced.
local dir = ((debug.getinfo(1, "S") or {}).source or ""):match("^@(.*)/[^/]+$")
if not dir then
  local x = os.getenv("XDG_CONFIG_HOME")
  if not x or x:sub(1, 1) ~= "/" then
    x = (os.getenv("HOME") or "") .. "/.config"
  end
  dir = x .. "/shell-hub/common"
end
local ok, g = pcall(dofile, dir .. "/global.lua")
if not ok or type(g) ~= "table" then g = {} end   -- the Niri features still apply

local function settings()
  for section, values in pairs(type(g.hyprland) == "table" and g.hyprland or {}) do
    local sok, err = pcall(hl.config, { [section] = values })
    if not sok then print("shell-hub global: hyprland." .. tostring(section) .. ": " .. tostring(err)) end
  end
end

-- Hyprland plugins shell-hub built (global.lua `plugins`; `shell-hub plugin
-- build <id>` writes ~/.local/share/shell-hub/plugins/<id>/build.lua). Each
-- one that is on is declared with hl.plugin.load, so it loads in every shell,
-- and a reload that no longer declares it unloads it. Hyprland loads it
-- after reading the config and then reads the config again, so the plugin's
-- own options are set on that second pass: only once its `probe` option
-- exists (setting unknown options would show config errors).
local data_home = os.getenv("XDG_DATA_HOME")
if not data_home or data_home:sub(1, 1) ~= "/" then
  data_home = (os.getenv("HOME") or "") .. "/.local/share"
end
local PLUGIN_BUILDS = data_home .. "/shell-hub/plugins"

local function plugin_build(id)
  local path = PLUGIN_BUILDS .. "/" .. id .. "/build.lua"
  local fh = io.open(path, "r")
  if not fh then return nil end
  fh:close()
  local sok, st = pcall(dofile, path)
  if not sok or type(st) ~= "table" or type(st.so) ~= "string" then return nil end
  local so = io.open(st.so, "r")
  if not so then return nil end
  so:close()
  return st
end

local plugins_waiting = {}      -- on, but not built for this Hyprland: said once at start
-- settings_only: again at hyprland.start (the plugin list is only read at the
-- end of a config load, so it isn't declared twice)
local function plugins(settings_only)
  local version = type(hl.version) == "function" and hl.version() or ""
  for id, p in pairs(type(g.plugins) == "table" and g.plugins or {}) do
    if type(id) == "string" and type(p) == "table" and p.on == true then
      local st = plugin_build(id)
      if not st then
        plugins_waiting[id] = "not built yet"
      elseif st.hyprland and version ~= "" and st.hyprland ~= version then
        plugins_waiting[id] = "built for Hyprland " .. tostring(st.hyprland) .. ", this is " .. version
      else
        local lok, err = true, nil
        if not settings_only then lok, err = pcall(hl.plugin.load, st.so) end
        if not lok then
          print("shell-hub global: plugin " .. id .. ": " .. tostring(err))
        else
          for section, values in pairs(type(st.while_on) == "table" and st.while_on or {}) do
            pcall(hl.config, { [section] = values })
          end
          local ready = false
          if type(st.probe) == "string" and st.probe ~= "" then
            ready = hl.get_config("plugin." .. id .. "." .. st.probe) ~= nil
          end
          if ready and type(p.settings) == "table" and next(p.settings) then
            local sok, serr = pcall(hl.config, { plugin = { [id] = p.settings } })
            if not sok then print("shell-hub global: plugin " .. id .. ": " .. tostring(serr)) end
          end
        end
      end
    end
  end
end

local function plugins_notice()
  for id, why in pairs(plugins_waiting) do
    hl.exec_cmd("notify-send -a shell-hub 'shell-hub: " .. id .. " is off' '" .. why ..
      ". Build it again in the settings center (Global page) or with: shell-hub plugin build " .. id .. "'")
  end
end

-- blur behind the shells' see-through bars, panels and menus: one layer rule
-- for every namespace but the skipped ones (global.lua `layers`)
local function layers()
  local l = type(g.layers) == "table" and g.layers or {}
  if l.blur ~= true and l.blur_popups ~= true then return end
  local skip = {}
  for _, n in ipairs(type(l.skip) == "table" and l.skip or {}) do skip[#skip + 1] = tostring(n) end
  local rule = { match = { namespace = #skip > 0 and ("negative:^(" .. table.concat(skip, "|") .. ")$") or ".*" } }
  if l.blur == true then
    rule.blur = true
    rule.ignore_alpha = tonumber(l.ignore_alpha) or 0.3
  end
  if l.blur_popups == true then rule.blur_popups = true end
  local lok, err = pcall(hl.layer_rule, rule)
  if not lok then print("shell-hub global: layers: " .. tostring(err)) end
end

local function combo(b)
  local parts = {}
  for m in tostring(b.mods or ""):gmatch("[^%s+_]+") do parts[#parts + 1] = m:upper() end
  parts[#parts + 1] = tostring(b.key)
  return table.concat(parts, " + ")
end

local function action(b)
  if b.action == "exec" and b.arg then
    return hl.dsp.exec_cmd(b.arg)
  elseif b.action == "dispatch" and b.arg then
    local f = load("return " .. b.arg, "global bind", "t")
    local dok, d = pcall(f or error)
    if dok then return d end
  end
end

-- hl.bind options: the description, plus the bind's own (repeating, locked,
-- mouse … copied with a shell's bind)
local function bind_opts(b)
  local o = { description = b.desc or b.arg }
  for k, v in pairs(type(b.opts) == "table" and b.opts or {}) do
    if type(k) == "string" and k ~= "description" then o[k] = v end
  end
  return o
end

local function binds()
  local cleared = {}     -- a combo's shell binds go once: global binds may share it
  for _, b in ipairs(type(g.binds) == "table" and g.binds or {}) do
    if type(b) == "table" and b.key and not b.disabled then
      local a = action(b)
      if a then
        local c = combo(b)
        if not cleared[c] then
          pcall(hl.unbind, c)
          cleared[c] = true
        end
        pcall(hl.bind, c, a, bind_opts(b))
      else
        print("shell-hub global: keybind " .. combo(b) .. ": no action")
      end
    end
  end
end

-- shell-hub's Niri features (niri.lua beside this file, the Niri page),
-- before the global keybinds so those win on the same keys. Keys as KoolDots
-- writes them: "SUPER SHIFT", "code:10" (the 1 key) …
local NUMBER = { ["code:10"] = "1", ["code:11"] = "2", ["code:12"] = "3", ["code:13"] = "4", ["code:14"] = "5",
  ["code:15"] = "6", ["code:16"] = "7", ["code:17"] = "8", ["code:18"] = "9", ["code:19"] = "0" }
local SHIFTED = { ["code:10"] = "exclam", ["code:11"] = "at", ["code:12"] = "numbersign", ["code:13"] = "dollar",
  ["code:14"] = "percent", ["code:15"] = "asciicircum", ["code:16"] = "ampersand", ["code:17"] = "asterisk",
  ["code:18"] = "parenleft", ["code:19"] = "parenright" }

-- the key names a combo is bound under: a number key as its digit, and with
-- Shift also as the shifted symbol (like KoolDots' helper)
local function key_names(mods, key)
  if NUMBER[key] then
    if tostring(mods):upper():match("SHIFT") then
      return { SHIFTED[key], NUMBER[key] }
    end
    return { NUMBER[key] }
  end
  return { key }
end

local function chord(mods, key)
  return combo({ mods = mods, key = key })
end

local niri_helper = {
  bind = function(mods, key, fn, opts)
    for _, k in ipairs(key_names(mods, key)) do
      if opts then hl.bind(chord(mods, k), fn, opts) else hl.bind(chord(mods, k), fn) end
    end
  end,
  -- a shell may have bound the number key as code:NN, its digit or its symbol
  unbind = function(mods, key)
    local names = key_names(mods, key)
    if NUMBER[key] then names[#names + 1] = key end
    for _, k in ipairs(names) do pcall(hl.unbind, chord(mods, k)) end
  end,
  exec_cmd = function(cmd) return hl.dsp.exec_cmd(cmd) end,
}

local niri_engine
local function niri()
  -- kooldots-niri loads the same file for its own keybinds first: one copy
  local engine = rawget(_G, "SHELLHUB_NIRI_PENDING")
  SHELLHUB_NIRI_PENDING = nil
  if type(engine) ~= "table" then
    local fh = io.open(dir .. "/niri.lua", "r")
    if not fh then return end
    fh:close()
    local nok, e = pcall(dofile, dir .. "/niri.lua")
    if not nok or type(e) ~= "table" then
      print("shell-hub global: niri.lua: " .. tostring(e))
      return
    end
    engine = e
  end
  niri_engine = engine
  local sok, err = pcall(engine.setup, niri_helper)
  if not sok then print("shell-hub global: niri: " .. tostring(err)) end
end

local function niri_again()
  if niri_engine then
    local sok, err = pcall(niri_engine.rebind)
    if not sok then print("shell-hub global: niri: " .. tostring(err)) end
    -- start the overview now, so the first Super+Tab opens it at once
    if niri_engine.feature("overview") and niri_engine.feature("workspaces") then
      hl.exec_cmd(niri_engine.overview_cmd("start"))
    end
  end
end

-- the global wallpaper changer, when it's on (`shell-hub wallpaper daemon`;
-- shell-hub's own command is common_options.lua `shell_hub`), or the app that
-- draws the wallpaper in every shell (wallpaper.engine; the changer waits)
local function changer()
  local w = type(g.wallpaper) == "table" and g.wallpaper or {}
  local app = type(w.engine) == "string" and w.engine ~= "" and w.engine ~= "shells"
  if not app and w.change ~= "random" and w.change ~= "order" then return end
  local cok, co = pcall(dofile, dir .. "/common_options.lua")
  if cok and type(co) == "table" and co.shell_hub then
    hl.exec_cmd(co.shell_hub .. (app and " wallpaper start-engine" or " wallpaper daemon"))
  end
end

settings()
plugins()
layers()
niri()
binds()
-- again once the session has started: some shells set options or bind keys
-- from their own hyprland.start handlers, after the config was read
hl.on("hyprland.start", function()
  settings()
  plugins(true)
  niri_again()
  binds()
  changer()
  plugins_notice()
end)
