-- ==================================================
--  KoolDots (2026)
--  Project URL: https://github.com/LinuxBeginnings
--  License: GNU GPLv3
--  SPDX-License-Identifier: GPL-3.0-or-later
-- ==================================================
-- User defaults overrides template.
-- This file is sourced by lua/user_defaults.lua.

KOOLDOTS_DEFAULTS = KOOLDOTS_DEFAULTS or {}

-- Examples:
-- KOOLDOTS_DEFAULTS.edit = "nvim"
-- KOOLDOTS_DEFAULTS.visual = "nvim"
-- KOOLDOTS_DEFAULTS.term = "kitty"
-- KOOLDOTS_DEFAULTS.files = "thunar"
-- KOOLDOTS_DEFAULTS.search_engine = "https://duckduckgo.com/?q={}"

-- Niri-style profile: Noctalia does the bar, notifications, wallpaper and
-- colors, idle and lock, and night light, so these KoolDots startup entries
-- are skipped (lua/startup.lua checks this list). Each item is plain text
-- matched anywhere in the startup command.
KOOLDOTS_DEFAULTS.startup_skip = {
  "/WallpaperDaemon.sh",       -- awww wallpaper daemon
  "/WaybarStartup.sh",         -- waybar
  "swaync",                    -- notifications
  "/HypridleStartup.sh",       -- idle and lock
  "/Hyprsunset.sh",            -- night light
  "/RainbowBordersStartup.sh", -- animated borders over the focus ring color
  "-c overview",                -- KoolDots overview; Super+Tab opens niri-overview instead
}
