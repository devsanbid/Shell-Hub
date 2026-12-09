-- ==================================================
--  KoolDots + Niri: this profile's own keybinds
-- ==================================================
-- The Niri features (per-monitor workspaces, the Super+Tab overview,
-- scrolling columns, the wheel guard, window dragging) are shell-hub's, for
-- every shell: ~/.config/shell-hub/common/niri.lua, switched on and set on
-- the settings center's Niri page, applied by the global layer after this
-- profile's config. This file binds the keys only this profile has
-- (niri_options.lua beside it: Noctalia, the KoolDots keys it moves, the
-- window-size steps) with the same engine.
-- Loaded from user_keybinds.lua:
--   dofile(".../niri_workspaces.lua").setup({ bind = bind, unbind = unbind, exec_cmd = exec_cmd })

local M = {}

local here = ((debug.getinfo(1, "S") or {}).source or ""):match("^@(.*)/[^/]+$")
  or ((os.getenv("HOME") or "") .. "/.config/hypr/UserConfigs")

local function config_home()
  local x = os.getenv("XDG_CONFIG_HOME")
  if x and x:sub(1, 1) == "/" then
    return x
  end
  return (os.getenv("HOME") or "") .. "/.config"
end

function M.setup(helper)
  local ok, engine = pcall(dofile, config_home() .. "/shell-hub/common/niri.lua")
  if not ok or type(engine) ~= "table" or not engine.setup_profile then
    print("[WARN] niri_workspaces: shell-hub's niri.lua not loaded (run shell-hub setup): " .. tostring(engine))
    return
  end
  -- The global layer runs this same copy (one set of event handlers, one
  -- window history for Super+grave).
  SHELLHUB_NIRI_PENDING = engine
  local lok, popts = pcall(dofile, here .. "/niri_options.lua")
  if not lok or type(popts) ~= "table" then
    print("[WARN] niri_workspaces: could not load niri_options.lua: " .. tostring(popts))
    return
  end
  local sok, err = pcall(engine.setup_profile, helper, popts)
  if not sok then
    print("[WARN] niri_workspaces: " .. tostring(err))
  end
end

return M
