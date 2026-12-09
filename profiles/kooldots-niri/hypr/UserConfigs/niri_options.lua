-- ==================================================
--  KoolDots + Niri: this profile's own options and keybinds
-- ==================================================
-- The Niri features themselves (per-monitor workspaces, the Super+Tab
-- overview, scrolling columns, the wheel guard and window dragging) are
-- shell-hub's, for every shell: ~/.config/shell-hub/common/niri_options.lua,
-- the settings center's Niri page. This file holds what only this profile
-- does: its look, input, Noctalia keys and the KoolDots keys it moves.
-- Plain data only: no function calls, no hl.*.
--
-- Loaded by UserConfigs/niri_workspaces.lua (keybinds, from user_keybinds.lua)
-- and user_settings.lua. Saving this file reloads Hyprland
-- (scripts/LuaConfigWatch.sh).

return {

  -- Tiling inside a workspace: Hyprland's dwindle layout, where every new
  -- window splits the space and the windows snap into a grid.
  tiling = {
    layout = "dwindle",
    -- Super+Minus / Super+Equal: window width step, fraction of the monitor.
    width_step = 0.1,
    -- Super+Shift+Minus / Super+Shift+Equal: height step, fraction of the monitor.
    height_step = 0.1,
  },

  -- Applied by user_settings.lua (input, misc), user_decorations.lua (look)
  -- and user_env.lua (cursor).
  look = {
    -- Niri "gaps 10": 10 px between windows and at the screen edges. Hyprland
    -- puts gaps_in on each side of a window, so half of it.
    gaps_in = 5,
    gaps_out = 10,
    -- Niri focus ring: 4 px, blue when focused, gray otherwise.
    border_size = 4,
    active_border = "rgba(7fc8ffff)",
    inactive_border = "rgba(505050ff)",
    -- Niri draws square corners; KoolDots' 10 px rounding kept by choice.
    rounding = 10,
    -- Niri shadow: softness 30, offset 0 5, color #0007.
    shadow = {
      enabled = true,
      range = 30,
      render_power = 3,
      offset = { 0, 5 },
      color = "rgba(00000077)",
    },
  },

  input = {
    kb_layout = "us,ro",
    kb_variant = ",std",
    -- Super+Space switches layout, Right Alt is compose, Caps Lock is Ctrl.
    kb_options = "grp:win_space_toggle,compose:ralt,ctrl:nocaps",
  },

  misc = {
    -- Super+Shift+P turns the monitors off; any key or mouse movement wakes them.
    key_press_enables_dpms = true,
    mouse_move_enables_dpms = true,
  },

  -- Color management. cm_auto_hdr = 0: never switch a monitor to HDR when a
  -- fullscreen app asks for it. The Acers report HDR but run 8-bit, so the
  -- switch blacked the screen out (VSCodium, Zen on Super+Shift+F) and showed
  -- "wide color gamut is enabled but the display is not in 10-bit mode".
  -- 1 = switch to HDR, 2 = HDR using the monitor's EDID values.
  render = {
    cm_auto_hdr = 0,
  },

  cursor = {
    theme = "Layan-cursors",
    size = 24,
  },

  -- KoolDots combos removed with no replacement in this profile.
  remove = {
    { "SUPER SHIFT", "R" },              -- wallpaper effects (awww): Noctalia owns the wallpaper
    { "SUPER", "T" },                    -- wallust theme changer: Noctalia owns colors
    { "SUPER SHIFT", "B" },              -- static rainbow border: replaced by the blue focus ring
    { "SUPER CTRL", "B" },               -- waybar styles: no waybar
    { "SUPER ALT", "B" },                -- waybar layout: no waybar
    { "SUPER ALT", "R" },                -- KoolDots Refresh.sh: kills every qs (overview) and starts swaync beside Noctalia
    { "SUPER", "A" },                    -- KoolDots' desktop overview: the Niri overview is on Super+Tab
  },

  -- Keybinds. Each entry replaces whatever KoolDots had on the same combo.
  -- shell-hub's Niri keys (Niri page) win over these on the same combo.
  --   mods, key   KoolDots helper syntax ("SUPER SHIFT", "code:10" for 1, ...)
  --   action      a name shell-hub's niri.lua knows (see ACTIONS there)
  --   arg         optional argument for the action
  --   desc        shown in the Super+Shift+/ keybind search
  --   group       section for a settings panel
  --   opts        extra hl.bind options (repeating, locked)
  binds = {
    -- Windows inside a workspace (dwindle tiling) --------------------------------
    { mods = "SUPER SHIFT", key = "left", action = "move_window_dir", arg = "left", group = "windows", desc = "Move window left" },
    { mods = "SUPER SHIFT", key = "right", action = "move_window_dir", arg = "right", group = "windows", desc = "Move window right" },
    { mods = "SUPER SHIFT", key = "up", action = "move_window_dir", arg = "up", group = "windows", desc = "Move window up" },
    { mods = "SUPER SHIFT", key = "down", action = "move_window_dir", arg = "down", group = "windows", desc = "Move window down" },
    { mods = "SUPER", key = "minus", action = "window_width", arg = -1, group = "windows", desc = "Narrower window", opts = { repeating = true } },
    { mods = "SUPER", key = "equal", action = "window_width", arg = 1, group = "windows", desc = "Wider window", opts = { repeating = true } },
    { mods = "SUPER SHIFT", key = "minus", action = "window_height", arg = -1, group = "windows", desc = "Shorter window", opts = { repeating = true } },
    { mods = "SUPER SHIFT", key = "equal", action = "window_height", arg = 1, group = "windows", desc = "Taller window", opts = { repeating = true } },
    { mods = "SUPER", key = "grave", action = "recent_window", group = "windows", desc = "Switch to the last window on this monitor (press again to go back; was Super+Tab)" },
    -- Monitors (N6, with Super+Ctrl+arrows kept as KoolDots "move window") ----
    { mods = "SUPER CTRL", key = "left", action = "move_window_dir", arg = "left", group = "monitors", desc = "Move window left" },
    { mods = "SUPER CTRL", key = "right", action = "move_window_dir", arg = "right", group = "monitors", desc = "Move window right" },
    { mods = "SUPER CTRL", key = "up", action = "move_window_dir", arg = "up", group = "monitors", desc = "Move window up" },
    { mods = "SUPER CTRL", key = "down", action = "move_window_dir", arg = "down", group = "monitors", desc = "Move window down" },
    -- Niri has focus-monitor on Super+Ctrl+arrows, which stay "move window" here.

    -- Noctalia (N14) and its replacements for KoolDots pop-ups ---------------
    { mods = "SUPER", key = "D", action = "exec", arg = "noctalia msg panel-toggle launcher", group = "noctalia", desc = "App launcher (Noctalia)" },
    { mods = "CTRL ALT", key = "L", action = "exec", arg = "noctalia msg session lock", group = "noctalia", desc = "Lock screen (Noctalia)" },
    { mods = "CTRL ALT", key = "P", action = "exec", arg = "noctalia msg panel-toggle session", group = "noctalia", desc = "Session menu (Noctalia)" },
    { mods = "SUPER SHIFT", key = "C", action = "exec", arg = "noctalia msg panel-toggle control-center", group = "noctalia", desc = "Control center (Noctalia)" },
    { mods = "CTRL ALT", key = "S", action = "exec", arg = "noctalia msg settings-toggle", group = "noctalia", desc = "Noctalia settings" },
    { mods = "SUPER SHIFT", key = "D", action = "exec", arg = "noctalia msg panel-toggle control-center notifications", group = "noctalia", desc = "Notifications (Noctalia)" },
    { mods = "CTRL ALT", key = "D", action = "exec", arg = "noctalia msg dock-toggle", group = "noctalia", desc = "Toggle dock (Noctalia)" },
    { mods = "SUPER CTRL ALT", key = "B", action = "exec", arg = "noctalia msg bar-toggle", group = "noctalia", desc = "Toggle bar (Noctalia)" },
    { mods = "SUPER", key = "N", action = "exec", arg = "noctalia msg nightlight-force-toggle", group = "noctalia", desc = "Night light (Noctalia)" },
    { mods = "SUPER SHIFT", key = "E", action = "exec", arg = "noctalia msg panel-toggle wallpaper", group = "noctalia", desc = "Wallpaper picker (Noctalia)" },
    { mods = "SUPER SHIFT", key = "W", action = "exec", arg = "noctalia msg wallpaper-random", group = "noctalia", desc = "Random wallpaper (Noctalia)" },
    { mods = "", key = "XF86AudioRaiseVolume", action = "exec", arg = "noctalia msg volume-up", group = "media", desc = "Volume up", opts = { locked = true, repeating = true } },
    { mods = "", key = "XF86AudioLowerVolume", action = "exec", arg = "noctalia msg volume-down", group = "media", desc = "Volume down", opts = { locked = true, repeating = true } },
    { mods = "ALT", key = "XF86AudioRaiseVolume", action = "exec", arg = "noctalia msg volume-up 1", group = "media", desc = "Volume up 1%", opts = { locked = true, repeating = true } },
    { mods = "ALT", key = "XF86AudioLowerVolume", action = "exec", arg = "noctalia msg volume-down 1", group = "media", desc = "Volume down 1%", opts = { locked = true, repeating = true } },
    { mods = "", key = "XF86AudioMute", action = "exec", arg = "noctalia msg volume-mute", group = "media", desc = "Mute", opts = { locked = true } },
    { mods = "", key = "XF86AudioMicMute", action = "exec", arg = "noctalia msg mic-mute", group = "media", desc = "Mute microphone", opts = { locked = true } },
    { mods = "", key = "XF86AudioPlay", action = "exec", arg = "noctalia msg media toggle", group = "media", desc = "Play / pause", opts = { locked = true } },
    { mods = "", key = "XF86AudioPause", action = "exec", arg = "noctalia msg media toggle", group = "media", desc = "Play / pause", opts = { locked = true } },
    { mods = "", key = "XF86AudioNext", action = "exec", arg = "noctalia msg media next", group = "media", desc = "Next track", opts = { locked = true } },
    { mods = "", key = "XF86AudioPrev", action = "exec", arg = "noctalia msg media previous", group = "media", desc = "Previous track", opts = { locked = true } },
    { mods = "", key = "XF86AudioStop", action = "exec", arg = "noctalia msg media stop", group = "media", desc = "Stop", opts = { locked = true } },

    -- Other Niri binds (N15) ---------------------------------------------------
    { mods = "SUPER SHIFT", key = "Tab", action = "group_next", group = "general", desc = "Next tab in group" },
    { mods = "SUPER", key = "S", action = "exec", arg = "noctalia msg screenshot-region", group = "screenshots", desc = "Screenshot (select area)" },
    { mods = "", key = "Print", action = "exec", arg = "noctalia msg screenshot-region", group = "screenshots", desc = "Screenshot (select area)" },
    { mods = "CTRL", key = "Print", action = "exec", arg = "noctalia msg screenshot-fullscreen", group = "screenshots", desc = "Screenshot (whole monitor)" },
    { mods = "ALT", key = "Print", action = "exec", arg = "noctalia msg screenshot-window", group = "screenshots", desc = "Screenshot (window)" },
    { mods = "CTRL ALT", key = "M", action = "exec", arg = "flatpak run com.google.Chrome --app=https://messages.google.com/web/", group = "apps", desc = "Google Messages" },
    { mods = "SUPER ALT", key = "S", action = "exec", arg = "pkill -x orca || exec orca", group = "apps", desc = "Screen reader (Orca) on/off", opts = { locked = true } },
    { mods = "SUPER SHIFT", key = "P", action = "monitors_off", group = "general", desc = "Turn monitors off" },
    { mods = "SUPER", key = "Escape", action = "submap", arg = "Bind KB", group = "general", desc = "Pass all keys to the window (Super+Escape again to stop)" },
    { mods = "SUPER SHIFT", key = "slash", action = "exec", arg = "$HOME/.config/hypr/scripts/KeyBinds.sh", group = "general", desc = "Search keybinds" },
    -- shell-hub's own settings window (every shell's options and keybinds).
    -- Super+I was KoolDots' "add master" (master layout only, already off here).
    { mods = "SUPER", key = "I", action = "exec", arg = "$HOME/.local/bin/shell-hub settings", group = "general", desc = "shell-hub settings" },

    -- KoolDots actions moved off keys the Niri binds took --------------------
    -- (Super+C and Super+F are KoolDots' own again: SSH menu and maximize.)
    { mods = "SUPER CTRL", key = "S", action = "exec", arg = "$HOME/.config/hypr/scripts/RofiSearch.sh", group = "moved", desc = "Web search (was Super+S)" },
    { mods = "SUPER CTRL ALT", key = "S", action = "toggle_scroll_direction", group = "moved", desc = "Scroll direction V/H, scrolling layout only (was Super+Alt+S)" },
    { mods = "SUPER ALT", key = "space", action = "exec", arg = "$HOME/.config/hypr/scripts/Tak0-Per-Window-Switch.sh", group = "moved", desc = "Keyboard layout for this window only (was Super+Space)", opts = { locked = true } },
    { mods = "SUPER ALT", key = "Tab", action = "cycle_window", group = "moved", desc = "Cycle windows (was Alt+Tab)" },
    { mods = "SUPER CTRL", key = "J", action = "layout", arg = "togglesplit", group = "moved", desc = "Toggle split (was Super+Shift+C)" },
    { mods = "SUPER CTRL", key = "Q", action = "exec", arg = "$HOME/.config/hypr/scripts/KillActiveProcess.sh", group = "moved", desc = "Terminate active process (was Super+Alt+W, which also opened Display layouts)" },
    -- Super+Alt+W fired both KoolDots' "terminate process" and your Display
    -- layouts key. Rebinding it here leaves only Display layouts on it.
    { mods = "SUPER ALT", key = "W", action = "exec", arg = "$HOME/.config/hypr/scripts/DisplayProfile.sh -- Work", group = "general", desc = "Display layouts: apply the layout named Work" },
  },

  -- Super+Space switches keyboard layout through xkb (grp:win_space_toggle,
  -- N10), so the KoolDots per-window layout script must not also fire on it.
  unbind_only = {
    { "SUPER", "space" },
  },
}
