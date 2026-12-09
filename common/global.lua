-- shell-hub global layer: applied over every shell, whatever the shell sets.
-- Written by the settings center (Global page); plain data, safe to edit.
return {
  -- Hyprland settings every shell gets (hl.config tables).
  hyprland = {
  },
  -- Keybinds every shell gets. A shell's own bind on the same keys is
  -- replaced (shown in red on that shell's Keybinds page).
  -- action = "exec" (arg: a command) or "dispatch" (arg: a Lua hl.dsp expression).
  binds = {
  },
  -- Accent color ("#rrggbb"): shells build their colors from it.
  -- "" = each shell takes its colors from its wallpaper as usual.
  accent = "",
  -- Wallpapers for every shell. change: "off", "random" or "order".
  wallpaper = {
    folder = "~/Pictures/Wallpapers",
    change = "off",
    every_min = 30,
  },
  -- Each shell's own picture (a file in the wallpaper folder).
  shell_wallpapers = {
  },
}
