-- shell-hub common layer: values every profile gets after its own config, so
-- your monitors, keyboard and cursor stay the same whichever shell is active.
-- Plain data only; the settings center edits this file. Installed copy:
-- ~/.config/shell-hub/common/common_options.lua.
return {
  enabled = true,
  monitors = {
    { output = "desc:Acer Technologies EDA270U P 14380D7CA3W01", mode = "2560x1440@144", position = "0x0",    scale = "1" },
    { output = "desc:Acer Technologies EDA270U P 14380D7CD3W01", mode = "2560x1440@144", position = "2560x0", scale = "1" },
    { output = "desc:Acer Technologies EDA270U P 1443074363W01", mode = "2560x1440@144", position = "5120x0", scale = "1" },
    { output = "desc:sisel muhendislik EK1080T4KV2 0x00005445", disabled = true },
  },
  -- Keyboard languages: add and remove them on the settings center's Global
  -- page (Keyboard languages), which wins over these.
  input = {
    kb_layout = "us",
    kb_variant = "",
    kb_options = "grp:win_space_toggle",
    numlock_by_default = true,
  },
  cursor = { theme = "Layan-cursors", size = 24 },
  -- Hyprland's own wallpaper/logo (anime art) stay off on every profile.
  misc = { force_default_wallpaper = 0, disable_hyprland_logo = true },
  -- Never switch a monitor to HDR when a fullscreen app asks: the Acers report
  -- HDR but run 8-bit, so the switch blacked the screen out (2026-12-07).
  render = { cm_auto_hdr = 0 },
  -- Fallback daemons (notifications, polkit, idle, wallpaper, clipboard) for
  -- shells that don't run their own: started at login by `shell-hub daemons`.
  -- Programs shells install to ~/.local/bin (hyde-shell, dms, wal ...): the
  -- login gives Hyprland only /usr/local/bin:/usr/bin, so binds and execs
  -- would not find them. Added in front of PATH when missing.
  path_prepend = { "$HOME/.local/bin" },
  start_fallback_daemons = true,
  -- Keys that open the shell-hub settings center. The first one the shell
  -- doesn't use itself is bound: Super+I, or Ctrl+Alt+I in the shells whose
  -- own Super+I does something else (end-4, omarchy ...).
  settings_keys = { "SUPER + I", "CTRL + ALT + I" },
  -- The link `shell-hub setup` makes, wherever the project was cloned.
  shell_hub = "$HOME/.local/bin/shell-hub",
}
