-- ==================================================
--  KoolDots (2026)
--  Project URL: https://github.com/LinuxBeginnings
--  License: GNU GPLv3
--  SPDX-License-Identifier: GPL-3.0-or-later
-- ==================================================
-- User decorations overrides.
-- Dynamically loads Wallust generated colors from wallust-hyprland.conf.

local home = os.getenv("HOME") or ""
local helper_path = home .. "/.config/hypr/lua/user_decorations_helper.lua"
local ok, helper = pcall(dofile, helper_path)
local wallust = (ok and helper and helper.load_wallust_colors)
  and helper.load_wallust_colors(home .. "/.config/hypr/wallust/wallust-hyprland.conf")
  or {}

local active_col = wallust.color12 or "rgba(8db4ffff)"
local inactive_col = wallust.color10 or "rgba(5f6578ff)"

hl.config({
  general = {
    border_size = 1,
    gaps_in = 4,
    gaps_out = 6,
    col = {
      active_border = active_col,
      inactive_border = inactive_col,
    },
  },
})

hl.config({
  decoration = {
    rounding = 10,
    active_opacity = 1.0,
    inactive_opacity = 1.0,
    fullscreen_opacity = 1.0,
    dim_inactive = false,
    dim_strength = 1.0,
    dim_special = 0.8,
    shadow = {
      enabled = false,
      range = 2,
      render_power = 1,
      color = active_col,
      color_inactive = inactive_col,
    },
    blur = {
      enabled = false,
      size = 6,
      passes = 3,
      new_optimizations = true,
      xray = false,
      ignore_opacity = false,
      special = true,
      popups = true,
    },
  },
})

hl.config({
  group = {
    col = {
      border_active = wallust.color15 or active_col,
    },
    groupbar = {
      col = {
        active = wallust.color0 or "rgba(0f111aff)",
      },
    },
  },
})

-- ==================================================
--  Niri-style profile: gaps, focus ring, corners and shadow
-- ==================================================
-- Values come from niri_options.lua (look). This runs after the wallust colors
-- above, so it wins; removing this block brings them back.
do
  local ok, niri = pcall(dofile, home .. "/.config/hypr/UserConfigs/niri_options.lua")
  local look = ok and type(niri) == "table" and niri.look or nil
  if look then
    local shadow = look.shadow or {}
    hl.config({
      general = {
        gaps_in = look.gaps_in,
        gaps_out = look.gaps_out,
        border_size = look.border_size,
        col = {
          active_border = look.active_border,
          inactive_border = look.inactive_border,
        },
      },
      decoration = {
        rounding = look.rounding,
        shadow = {
          enabled = shadow.enabled,
          range = shadow.range,
          render_power = shadow.render_power,
          offset = shadow.offset,
          color = shadow.color,
          color_inactive = shadow.color,
        },
      },
    })
  end
end
