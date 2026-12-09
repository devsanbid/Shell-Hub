-- ==================================================
--  KoolDots (2026)
--  Project URL: https://github.com/LinuxBeginnings
--  License: GNU GPLv3
--  SPDX-License-Identifier: GPL-3.0-or-later
-- ==================================================
-- User environment overrides template.
-- Keep this file for personal env additions that should survive updates.

-- Examples:
-- hl.env("QT_QPA_PLATFORMTHEME", "qt6ct")
-- hl.env("GDK_SCALE", "1")
-- hl.env("QT_SCALE_FACTOR", "1")
hl.env("WEATHER_UNITS", "metric")

-- Niri-style profile: cursor theme from niri_options.lua (Layan-cursors 24).
do
  local home = os.getenv("HOME") or ""
  local ok, niri = pcall(dofile, home .. "/.config/hypr/UserConfigs/niri_options.lua")
  local cursor = ok and type(niri) == "table" and niri.cursor or nil
  if cursor and cursor.theme then
    local size = tostring(cursor.size or 24)
    hl.env("XCURSOR_THEME", cursor.theme)
    hl.env("XCURSOR_SIZE", size)
    hl.env("HYPRCURSOR_THEME", cursor.theme)
    hl.env("HYPRCURSOR_SIZE", size)
  end
end
