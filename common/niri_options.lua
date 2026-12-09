-- ==================================================
--  shell-hub: Niri features for every shell
-- ==================================================
-- The settings center's Niri page writes this file. Each switch in `features`
-- turns a Niri feature on in every shell, over the shell's own keys (its
-- keybinds on the same keys show in red on its Keybinds page). The logic is
-- niri.lua beside this file; the global layer (global_apply.lua) runs it last
-- in every profile. Plain data only: no function calls, no hl.*.

return {
  features = {
    -- Niri-style workspaces: each monitor has its own workspaces, numbered
    -- from 1 on every monitor. Super+scroll moves up and down, Super+Shift+
    -- scroll sideways, empty ones close up, and Super+1..9 go to this
    -- monitor's rows.
    workspaces = true,
    -- Super+Tab: every workspace on every monitor, zoomed out, like Niri's
    -- overview. Needs the workspaces above.
    overview = true,
    -- Hyprland's scrolling layout: windows sit side by side in columns you
    -- scroll through, like Niri itself (instead of the shell's own tiling).
    columns = false,
    -- Super + left button drags a window and the wheel takes it along; the
    -- wheel never scrolls the window under the cursor while Super is held;
    -- an unplugged monitor's workspaces move over and come back.
    touches = true,
  },

  workspaces = {
    -- Each monitor has its own grid of workspaces (Hyprland ids S*100 +
    -- R*10 + C for row R, column C on monitor slot S: 111-199 on the first
    -- monitor, 211-299 on the second …) and never shows another monitor's.
    -- Vertical workspaces, like Niri (Super+scroll, Super+1..9). At most 9.
    rows = 9,
    -- Workspaces beside each row (Super+Shift+scroll). At most 9.
    columns = 9,
    -- Scrolling skips empty workspaces and stops at one empty workspace past
    -- the last one with windows, like Niri. It never wraps around: at the top,
    -- bottom, left or right end it stays where it is. false = visit every
    -- workspace in between too (still stopping one past the last used one).
    skip_empty = true,
    -- Workspace names, which a bar set to show names displays: the row number
    -- in the first column ("2"), row and column elsewhere ("2-3"). Names on
    -- the second monitor end in one invisible mark (U+FEFF), the third in two,
    -- and so on, so Quickshell bars, which find workspaces by name, can tell
    -- one monitor's "1" from another's. Bars draw nothing for the mark.
    name_separator = "-",
    -- One wheel flick moves one workspace. After a switch the wheel does
    -- nothing for scroll_cooldown_ms, and after that until it has been still
    -- for scroll_settle_ms, so a long flick or a free-spinning wheel moves one
    -- workspace, not two. Lower both to scroll through workspaces faster.
    -- (Niri itself only has the cooldown, 150 ms.)
    scroll_cooldown_ms = 250,
    scroll_settle_ms = 150,
    -- Like Niri: when a workspace loses its last window, the rows below it
    -- move up one to close the gap, and in a row the columns right of it
    -- move left. The workspace on screen is never renumbered away from you:
    -- an empty one closes up once you leave it.
    compact_rows = true,
    compact_columns = true,
    -- Closing the last window of the workspace on screen takes you back to
    -- the workspace you were on before it, on the same monitor.
    back_on_empty = true,
    -- Workspaces numbered outside this grid: the 1, 2, 3 … another
    -- shell-hub profile left behind after a switch back to this one, or a
    -- script's `workspace 5`. true = each one (with windows, or on screen)
    -- becomes a new row at the bottom of its monitor's grid, so scrolling
    -- reaches it. false = they keep their numbers and scrolling skips them.
    adopt_foreign = true,
    -- When a monitor is unplugged, Hyprland moves its workspaces to another
    -- monitor. ("move" needs the touches feature.)
    --   "move" = like Niri: they become rows at the bottom of that monitor's
    --            grid, and go back to their own monitor when it is plugged
    --            in again (until the next config reload)
    --   "keep" = they keep their numbers and can't be reached until the
    --            monitor is back
    unplugged = "move",
    -- Monitors left to right. Matched against the monitor description first
    -- (stable when cables move) and the connector name ("DP-1") second. A
    -- monitor not listed here gets the next free slot, ordered by its x
    -- position, and keeps it while it shows its workspaces.
    -- (`hyprctl monitors` shows each description.) Example:
    --   monitor_order = { "Dell Inc. DELL U2720Q 1A2B3C4", "HDMI-A-1" },
    monitor_order = {},
  },

  -- Workspace switch animation. Up/down moves slide vertically and
  -- left/right moves slide sideways. This replaces the shell's own workspace
  -- animation while the workspaces feature is on. Use spring = "<name>" for
  -- a curve made with hl.curve, or bezier = "<name>" instead.
  animation = {
    enabled = true,
    speed = 1,
    spring = "spring_slow",
    vertical = "slidevert",
    horizontal = "slide",
    -- The spring above comes from KoolDots' Spring-curves animation preset.
    -- When the shell doesn't define it, this one (same values) is
    -- used, so a switch never stops with "no such spring".
    fallback_spring = { mass = 1, stiffness = 160, damping = 24 },
  },

  -- The Super+Tab overview (Quickshell config niri-overview beside this file).
  overview = {
    -- Zoom back into the chosen workspace when the overview closes, like
    -- Niri. false = it disappears at once.
    zoom_on_close = false,
    -- Hyprland's fade when the overview layer appears and disappears.
    layer_fade = false,
    -- Behind the workspaces: "wallpaper" = this monitor's wallpaper,
    -- blurred and darkened a little; "plain" = a flat dark color.
    backdrop = "wallpaper",
    backdrop_blur = 0.35,   -- 0 = sharp, 1 = very blurred
    backdrop_dim = 0.25,    -- 0 = as bright as the desktop, 1 = black
    -- Empty workspaces: "wallpaper" = this monitor's wallpaper, like the empty
    -- desktop; "plain" = gray with the workspace's number.
    empty_workspaces = "wallpaper",
    -- While the overview is open Hyprland's own binds are off (submap
    -- "niri-overview"), so Super+drag and Super+scroll reach the overview
    -- instead of moving the real windows behind it. Super+Tab and Escape
    -- still close it.
    submap = true,
    -- Keys that close the window under the cursor while the overview is open,
    -- like Super+W on the desktop (middle click does the same).
    close_window_keys = { { "SUPER", "W" } },
  },

  -- The scrolling layout (features.columns). Widths are fractions of the
  -- monitor. Focus and column moves never wrap around.
  scrolling = {
    column_width = 1.0,
    explicit_column_widths = "0.33333, 0.5, 0.66667",
    focus_fit_method = 1,
    follow_focus = 1,
    fullscreen_on_one_column = false,
    wrap_focus = false,
    wrap_swapcol = false,
  },

  -- Hyprland bind behavior (the binds section of hl.config).
  bind_behavior = {
    -- Hyprland's default 300 hands every wheel event that comes within 300 ms
    -- of a scroll bind to the window under the cursor, so pages scrolled while
    -- Super was held. 0 sends every event to the binds; the cooldown above
    -- does the rate limiting instead.
    scroll_event_delay = 0,
    -- Pressing the key of the workspace you are on jumps to the previous
    -- workspace on any monitor, which pulled workspaces across monitors. Off;
    -- Alt+Tab goes back to the previous workspace on this monitor.
    workspace_back_and_forth = 0,
    allow_workspace_cycles = false,
  },

  -- While Super is held, the wheel never reaches the window under the cursor:
  -- every Super(+Shift/Ctrl/Alt) wheel combo nothing else uses is
  -- swallowed. Combos listed in keep are never swallowed.
  scroll_guard = {
    enabled = true,
    keep = {
      { "SUPER ALT", "mouse_up" },   -- KoolDots: zoom in
      { "SUPER ALT", "mouse_down" }, -- KoolDots: zoom out
    },
  },

  -- Keys the shells use for a 10th workspace: off while the workspaces
  -- feature is on (9 rows per monitor).
  unbind_with_workspaces = {
    { "SUPER", "code:19" },
    { "SUPER SHIFT", "code:19" },
    { "SUPER CTRL", "code:19" },
  },

  -- Keybinds. Each one replaces whatever the shell has on the same keys while
  -- its feature is on.
  --   mods, key   "SUPER SHIFT", "code:10" for 1, "mouse_down" for the wheel …
  --   action      a name niri.lua knows (see ACTIONS there)
  --   arg         its argument
  --   feature     the switch in `features` it belongs to
  --   desc        shown in keybind lists
  --   opts        extra hl.bind options (repeating, locked)
  --   disabled    true = turned off in the settings center
  -- Up/down ("rows") are the vertical workspaces, left/right ("columns") the
  -- workspaces beside them. Scroll down = down, Shift+scroll down = right.
  binds = {
    -- Vertical workspaces, this monitor only -----------------------------------
    { mods = "SUPER", key = "mouse_down", action = "row_step", arg = 1, feature = "workspaces", group = "workspaces", desc = "Workspace below (this monitor)" },
    { mods = "SUPER", key = "mouse_up", action = "row_step", arg = -1, feature = "workspaces", group = "workspaces", desc = "Workspace above (this monitor)" },
    { mods = "SUPER", key = "Page_Down", action = "row_step", arg = 1, feature = "workspaces", group = "workspaces", desc = "Workspace below" },
    { mods = "SUPER", key = "Page_Up", action = "row_step", arg = -1, feature = "workspaces", group = "workspaces", desc = "Workspace above" },
    { mods = "SUPER CTRL ALT", key = "down", action = "row_step", arg = 1, feature = "workspaces", group = "workspaces", desc = "Workspace below" },
    { mods = "SUPER CTRL ALT", key = "up", action = "row_step", arg = -1, feature = "workspaces", group = "workspaces", desc = "Workspace above" },
    { mods = "SUPER", key = "code:10", action = "workspace_row", arg = 1, feature = "workspaces", group = "workspaces", desc = "Workspace row 1 on this monitor" },
    { mods = "SUPER", key = "code:11", action = "workspace_row", arg = 2, feature = "workspaces", group = "workspaces", desc = "Workspace row 2 on this monitor" },
    { mods = "SUPER", key = "code:12", action = "workspace_row", arg = 3, feature = "workspaces", group = "workspaces", desc = "Workspace row 3 on this monitor" },
    { mods = "SUPER", key = "code:13", action = "workspace_row", arg = 4, feature = "workspaces", group = "workspaces", desc = "Workspace row 4 on this monitor" },
    { mods = "SUPER", key = "code:14", action = "workspace_row", arg = 5, feature = "workspaces", group = "workspaces", desc = "Workspace row 5 on this monitor" },
    { mods = "SUPER", key = "code:15", action = "workspace_row", arg = 6, feature = "workspaces", group = "workspaces", desc = "Workspace row 6 on this monitor" },
    { mods = "SUPER", key = "code:16", action = "workspace_row", arg = 7, feature = "workspaces", group = "workspaces", desc = "Workspace row 7 on this monitor" },
    { mods = "SUPER", key = "code:17", action = "workspace_row", arg = 8, feature = "workspaces", group = "workspaces", desc = "Workspace row 8 on this monitor" },
    { mods = "SUPER", key = "code:18", action = "workspace_row", arg = 9, feature = "workspaces", group = "workspaces", desc = "Workspace row 9 on this monitor" },
    { mods = "ALT", key = "Tab", action = "workspace_previous", feature = "workspaces", group = "workspaces", desc = "Previous workspace on this monitor (N7)" },
    -- Workspaces beside each row, this monitor only ----------------------------
    { mods = "SUPER SHIFT", key = "mouse_down", action = "col_step", arg = 1, feature = "workspaces", group = "workspaces", desc = "Workspace to the right (this monitor)" },
    { mods = "SUPER SHIFT", key = "mouse_up", action = "col_step", arg = -1, feature = "workspaces", group = "workspaces", desc = "Workspace to the left (this monitor)" },
    { mods = "SUPER", key = "mouse_right", action = "col_step", arg = 1, feature = "workspaces", group = "workspaces", desc = "Workspace to the right (tilt wheel)" },
    { mods = "SUPER", key = "mouse_left", action = "col_step", arg = -1, feature = "workspaces", group = "workspaces", desc = "Workspace to the left (tilt wheel)" },
    { mods = "SUPER", key = "period", action = "col_step", arg = 1, feature = "workspaces", group = "workspaces", desc = "Workspace to the right" },
    { mods = "SUPER", key = "comma", action = "col_step", arg = -1, feature = "workspaces", group = "workspaces", desc = "Workspace to the left" },
    -- Moving windows between workspaces ----------------------------------------
    { mods = "SUPER CTRL", key = "mouse_down", action = "move_window_row", arg = 1, feature = "workspaces", group = "workspaces", desc = "Move window to the workspace below" },
    { mods = "SUPER CTRL", key = "mouse_up", action = "move_window_row", arg = -1, feature = "workspaces", group = "workspaces", desc = "Move window to the workspace above" },
    { mods = "SUPER ALT", key = "down", action = "move_window_row", arg = 1, feature = "workspaces", group = "workspaces", desc = "Move window to the workspace below" },
    { mods = "SUPER ALT", key = "up", action = "move_window_row", arg = -1, feature = "workspaces", group = "workspaces", desc = "Move window to the workspace above" },
    { mods = "SUPER CTRL ALT", key = "right", action = "move_window_row", arg = 1, feature = "workspaces", group = "workspaces", desc = "Move window to the workspace below" },
    { mods = "SUPER CTRL ALT", key = "left", action = "move_window_row", arg = -1, feature = "workspaces", group = "workspaces", desc = "Move window to the workspace above" },
    { mods = "SUPER SHIFT", key = "bracketright", action = "move_window_row", arg = 1, feature = "workspaces", group = "workspaces", desc = "Move window to the workspace below" },
    { mods = "SUPER SHIFT", key = "bracketleft", action = "move_window_row", arg = -1, feature = "workspaces", group = "workspaces", desc = "Move window to the workspace above" },
    { mods = "SUPER CTRL", key = "bracketright", action = "move_window_row_silent", arg = 1, feature = "workspaces", group = "workspaces", desc = "Send window to the workspace below" },
    { mods = "SUPER CTRL", key = "bracketleft", action = "move_window_row_silent", arg = -1, feature = "workspaces", group = "workspaces", desc = "Send window to the workspace above" },
    { mods = "SUPER CTRL SHIFT", key = "mouse_down", action = "move_window_col", arg = 1, feature = "workspaces", group = "workspaces", desc = "Move window to the workspace on the right" },
    { mods = "SUPER CTRL SHIFT", key = "mouse_up", action = "move_window_col", arg = -1, feature = "workspaces", group = "workspaces", desc = "Move window to the workspace on the left" },
    { mods = "SUPER CTRL", key = "mouse_right", action = "move_window_col", arg = 1, feature = "workspaces", group = "workspaces", desc = "Move window to the workspace on the right" },
    { mods = "SUPER CTRL", key = "mouse_left", action = "move_window_col", arg = -1, feature = "workspaces", group = "workspaces", desc = "Move window to the workspace on the left" },
    { mods = "SUPER", key = "bracketright", action = "move_window_col", arg = 1, feature = "workspaces", group = "workspaces", desc = "Move window to the workspace on the right" },
    { mods = "SUPER", key = "bracketleft", action = "move_window_col", arg = -1, feature = "workspaces", group = "workspaces", desc = "Move window to the workspace on the left" },
    { mods = "SUPER SHIFT", key = "code:10", action = "move_window_to_row", arg = 1, feature = "workspaces", group = "workspaces", desc = "Move window to row 1" },
    { mods = "SUPER SHIFT", key = "code:11", action = "move_window_to_row", arg = 2, feature = "workspaces", group = "workspaces", desc = "Move window to row 2" },
    { mods = "SUPER SHIFT", key = "code:12", action = "move_window_to_row", arg = 3, feature = "workspaces", group = "workspaces", desc = "Move window to row 3" },
    { mods = "SUPER SHIFT", key = "code:13", action = "move_window_to_row", arg = 4, feature = "workspaces", group = "workspaces", desc = "Move window to row 4" },
    { mods = "SUPER SHIFT", key = "code:14", action = "move_window_to_row", arg = 5, feature = "workspaces", group = "workspaces", desc = "Move window to row 5" },
    { mods = "SUPER SHIFT", key = "code:15", action = "move_window_to_row", arg = 6, feature = "workspaces", group = "workspaces", desc = "Move window to row 6" },
    { mods = "SUPER SHIFT", key = "code:16", action = "move_window_to_row", arg = 7, feature = "workspaces", group = "workspaces", desc = "Move window to row 7" },
    { mods = "SUPER SHIFT", key = "code:17", action = "move_window_to_row", arg = 8, feature = "workspaces", group = "workspaces", desc = "Move window to row 8" },
    { mods = "SUPER SHIFT", key = "code:18", action = "move_window_to_row", arg = 9, feature = "workspaces", group = "workspaces", desc = "Move window to row 9" },
    { mods = "SUPER CTRL", key = "code:10", action = "move_window_to_row_silent", arg = 1, feature = "workspaces", group = "workspaces", desc = "Send window to row 1" },
    { mods = "SUPER CTRL", key = "code:11", action = "move_window_to_row_silent", arg = 2, feature = "workspaces", group = "workspaces", desc = "Send window to row 2" },
    { mods = "SUPER CTRL", key = "code:12", action = "move_window_to_row_silent", arg = 3, feature = "workspaces", group = "workspaces", desc = "Send window to row 3" },
    { mods = "SUPER CTRL", key = "code:13", action = "move_window_to_row_silent", arg = 4, feature = "workspaces", group = "workspaces", desc = "Send window to row 4" },
    { mods = "SUPER CTRL", key = "code:14", action = "move_window_to_row_silent", arg = 5, feature = "workspaces", group = "workspaces", desc = "Send window to row 5" },
    { mods = "SUPER CTRL", key = "code:15", action = "move_window_to_row_silent", arg = 6, feature = "workspaces", group = "workspaces", desc = "Send window to row 6" },
    { mods = "SUPER CTRL", key = "code:16", action = "move_window_to_row_silent", arg = 7, feature = "workspaces", group = "workspaces", desc = "Send window to row 7" },
    { mods = "SUPER CTRL", key = "code:17", action = "move_window_to_row_silent", arg = 8, feature = "workspaces", group = "workspaces", desc = "Send window to row 8" },
    { mods = "SUPER CTRL", key = "code:18", action = "move_window_to_row_silent", arg = 9, feature = "workspaces", group = "workspaces", desc = "Send window to row 9" },
    -- Monitors -----------------------------------------------------------------
    { mods = "SUPER ALT", key = "left", action = "focus_monitor", arg = "left", feature = "workspaces", group = "monitors", desc = "Focus monitor to the left (Niri: Super+Ctrl+Left)" },
    { mods = "SUPER ALT", key = "right", action = "focus_monitor", arg = "right", feature = "workspaces", group = "monitors", desc = "Focus monitor to the right (Niri: Super+Ctrl+Right)" },
    { mods = "SUPER CTRL SHIFT", key = "left", action = "move_window_monitor", arg = "left", feature = "workspaces", group = "monitors", desc = "Move window to the monitor on the left" },
    { mods = "SUPER CTRL SHIFT", key = "right", action = "move_window_monitor", arg = "right", feature = "workspaces", group = "monitors", desc = "Move window to the monitor on the right" },
    { mods = "SUPER CTRL SHIFT", key = "up", action = "move_window_monitor", arg = "up", feature = "workspaces", group = "monitors", desc = "Move window to the monitor above" },
    { mods = "SUPER CTRL SHIFT", key = "down", action = "move_window_monitor", arg = "down", feature = "workspaces", group = "monitors", desc = "Move window to the monitor below" },
    { mods = "SUPER SHIFT ALT", key = "left", action = "move_workspace_monitor", arg = "left", feature = "workspaces", group = "monitors", desc = "Move this workspace's windows to the monitor on the left" },
    { mods = "SUPER SHIFT ALT", key = "right", action = "move_workspace_monitor", arg = "right", feature = "workspaces", group = "monitors", desc = "Move this workspace's windows to the monitor on the right" },
    { mods = "SUPER SHIFT ALT", key = "up", action = "move_workspace_monitor", arg = "up", feature = "workspaces", group = "monitors", desc = "Move this workspace's windows to the monitor above" },
    { mods = "SUPER SHIFT ALT", key = "down", action = "move_workspace_monitor", arg = "down", feature = "workspaces", group = "monitors", desc = "Move this workspace's windows to the monitor below" },
    -- Overview (features.overview) ---------------------------------------------
    { mods = "SUPER", key = "Tab", action = "overview", arg = "toggle", feature = "overview", group = "general", desc = "Overview: every monitor's workspaces, zoomed out (Niri)" },
    -- Scrolling columns (features.columns) -------------------------------------
    { mods = "SUPER", key = "minus", action = "layout", arg = "colresize -0.1", feature = "columns", group = "columns", desc = "Narrower column", opts = { repeating = true } },
    { mods = "SUPER", key = "equal", action = "layout", arg = "colresize +0.1", feature = "columns", group = "columns", desc = "Wider column", opts = { repeating = true } },
    { mods = "SUPER", key = "Y", action = "layout", arg = "colresize +conf", feature = "columns", group = "columns", desc = "Next preset column width" },
    { mods = "SUPER SHIFT", key = "Y", action = "layout", arg = "colresize -conf", feature = "columns", group = "columns", desc = "Previous preset column width" },
    -- Small touches (features.touches) -----------------------------------------
    -- Super + left button drags a window. While dragging, Super+scroll and
    -- Super+Shift+scroll take the window along.
    { mods = "SUPER", key = "mouse:272", action = "drag_window", feature = "touches", group = "windows", desc = "Drag window (scroll while dragging to take it to another workspace)" },
  },
}
