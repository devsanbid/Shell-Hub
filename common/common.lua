-- shell-hub common layer logic. Loaded at the end of every staged profile's
-- hyprland.lua (see shellhub/stage.py COMMON_HOOK). Values: common_options.lua.
-- The options sit beside this file. (Rebuilding the path from
-- XDG_CONFIG_HOME broke when it was set but empty or relative, which the
-- hook in stage.py already steps around, and errored with HOME unset.)
local dir = ((debug.getinfo(1, "S") or {}).source or ""):match("^@(.*)/[^/]+$")
if not dir then
  local x = os.getenv("XDG_CONFIG_HOME")
  if not x or x:sub(1, 1) ~= "/" then
    x = (os.getenv("HOME") or "") .. "/.config"
  end
  dir = x .. "/shell-hub/common"
end
-- The global layer (global_apply.lua: the settings center's Global page)
-- runs last, and even with the common layer turned off.
local function global_layer()
  local f = dir .. "/global_apply.lua"
  local fh = io.open(f, "r")
  if fh then
    fh:close()
    local gok, err = pcall(dofile, f)
    if not gok then print("shell-hub global: " .. tostring(err)) end
  end
end
local ok, o = pcall(dofile, dir .. "/common_options.lua")
if not ok or type(o) ~= "table" or o.enabled == false then
  global_layer()
  return
end

for _, m in ipairs(o.monitors or {}) do
  hl.monitor(m)
end
if o.input then
  hl.config({ input = o.input })
end
-- Hyprland's built-in wallpapers and logo are anime art: never show them,
-- whatever the profile sets (override in common_options.lua `misc`).
do
  local misc = { force_default_wallpaper = 0, disable_hyprland_logo = true }
  for k, v in pairs(o.misc or {}) do misc[k] = v end
  hl.config({ misc = misc })
end
if o.render then
  hl.config({ render = o.render })
end
if o.cursor and o.cursor.theme then
  local size = tostring(o.cursor.size or 24)
  hl.env("XCURSOR_THEME", o.cursor.theme)
  hl.env("XCURSOR_SIZE", size)
  hl.env("HYPRCURSOR_THEME", o.cursor.theme)
  hl.env("HYPRCURSOR_SIZE", size)
end
if o.path_prepend then
  local home = os.getenv("HOME") or ""
  local path = os.getenv("PATH") or "/usr/local/bin:/usr/bin"
  for i = #o.path_prepend, 1, -1 do
    local d = (o.path_prepend[i]:gsub("^%$HOME", home):gsub("^~", home))
    if not (":" .. path .. ":"):find(":" .. d .. ":", 1, true) then
      path = d .. ":" .. path
    end
  end
  hl.env("PATH", path)
end
if o.start_fallback_daemons and o.shell_hub then
  hl.on("hyprland.start", function()
    hl.exec_cmd(o.shell_hub .. " daemons")
  end)
end
-- The settings center key (`settings_keys`): bound after each config load
-- by `shell-hub settings-key`, unless the shell uses that key itself.
-- Hyprland's Lua can't list binds, so the check runs outside the config.
if o.settings_keys and o.shell_hub then
  local function settings_key()
    hl.exec_cmd(o.shell_hub .. " settings-key")
  end
  hl.on("hyprland.start", settings_key)
  hl.on("config.reloaded", settings_key)
end

global_layer()
