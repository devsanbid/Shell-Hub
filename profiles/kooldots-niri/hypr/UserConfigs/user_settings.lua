-- ==================================================
--  KoolDots (2026)
--  Project URL: https://github.com/LinuxBeginnings
--  License: GNU GPLv3
--  SPDX-License-Identifier: GPL-3.0-or-later
-- ==================================================
-- User settings overrides template.
-- Add your personal hl.config(...) values here.

hl.config({
  input = {
    kb_layout = "us,ro",
    kb_variant = "",
    kb_model = "pc105",
    kb_options = "",
    kb_rules = "",
    repeat_rate = 50,
    repeat_delay = 300,
    sensitivity = 0,
    numlock_by_default = true,
    left_handed = false,
    follow_mouse = 1,
    float_switch_override_focus = false,
    touchpad = {
      disable_while_typing = true,
      natural_scroll = true,
      clickfinger_behavior = false,
      middle_button_emulation = false,
      tap_to_click = true,
      drag_lock = false,
    },
    touchdevice = {
      enabled = true,
    },
    tablet = {
      transform = 0,
      left_handed = 0,
    },
  },
})

-- Multi-language example:
-- NOTE: If specifying multiple layouts in kb_layout, kb_variant must have matching
-- comma separators (e.g. kb_layout = "fr,de", kb_variant = "azerty," or kb_variant = "").
--
-- hl.config({
--   input = {
--     kb_layout = "fr,de",
--     kb_variant = "azerty,",
--     kb_options = "grp:alt_shift_toggle",
--   },
--   misc = {
--     focus_on_activate = true,
--   },
-- })

-- Example:
-- hl.config({
--   general = {
--     gaps_in = 4,
--     gaps_out = 8,
--     border_size = 1,
--   },
-- })
--

-- Disable cursor being centered when swap workspaces
--
-- hl.config({
-- 	cursor = {
-- 		no_warps = true,
-- 		warp_on_change_workspace = 0,
-- 	},
-- })

-- ==================================================
--  Niri-style profile: layout, keyboard and wake-up options
-- ==================================================
-- Values come from niri_options.lua so a settings panel can change them in one
-- place. Removing this block returns to the KoolDots defaults above. The
-- scrolling layout and the workspace wheel's bind options are shell-hub's
-- Niri features now (settings center, Niri page).
do
  local home = os.getenv("HOME") or ""
  local ok, niri = pcall(dofile, home .. "/.config/hypr/UserConfigs/niri_options.lua")
  if ok and type(niri) == "table" then
    local t = niri.tiling or {}
    local i = niri.input or {}
    local m = niri.misc or {}
    local r = niri.render or {}
    hl.config({
      -- dwindle: new windows split the space and snap into a grid.
      general = { layout = t.layout or "dwindle" },
      input = {
        kb_layout = i.kb_layout,
        kb_variant = i.kb_variant,
        kb_options = i.kb_options,
      },
      misc = {
        key_press_enables_dpms = m.key_press_enables_dpms,
        mouse_move_enables_dpms = m.mouse_move_enables_dpms,
      },
      render = { cm_auto_hdr = r.cm_auto_hdr },
    })
  else
    print("[WARN] user_settings: niri_options.lua not loaded: " .. tostring(niri))
  end
end
