# Brief: turning a draft recipe into a working profile

Project: ~/Projects/shell-hub (live switcher between Hyprland shells on Fedora 45
and Arch Linux / Omarchy, Hyprland 0.57.2, Quickshell 0.3.2; on Fedora from COPR
sdegler/hyprland). Read first:
- shellhub/recipe.py (schema docstring), shellhub/stage.py, shellhub/switch.py
- recipes/kooldots-niri.toml (the user's live, adopted profile)
- recipes/hypr/generic/hyprland.lua (base for shells without their own Hyprland config)
- build/deps/<owner>__<repo>.json (dependency survey: start command, config dirs, daemons)
- upstream/<owner>__<repo>/ (the clone; read-only)

## Rules
1. **Hyprland 0.57.2 reads only hyprland.lua.** `[hypr] format = "conf"` makes
   stage.py run shellhub/conf2lua.py (being written now by another agent; if it
   is missing, still set format = "conf" + from + entry and note it). If the
   shell ships no Hyprland config, use `base = "generic"` and put the shell's
   keybinds in `[[hypr.binds]]` (data, so the settings center can edit them)
   and its autostart in `[run] start`.
2. **Owned paths** (`[[files]] to`) are symlinked into ~/.config on switch.
   Never own a bare shared parent like "quickshell", "systemd", "fish" or
   "gtk-4.0". Quickshell shells go to `quickshell/<id>` and start with
   `qs -c <id>` (or `qs -p ~/.config/quickshell/<id>`); if upstream expects the
   default ~/.config/quickshell/shell.qml or a different name, rename and fix
   references with a patch. Everything else under `~/.config/<name>` the shell
   needs (its own config folder like `caelestia`, `illogical-impulse`) is fine.
   Paths starting with "~/" mean $HOME (e.g. `~/.local/share/<x>`); use rarely.
   Shared app configs (kitty, foot, fish, gtk, qt) are NOT taken: the user keeps
   theirs. Note in `notes` anything the shell then lacks.
3. `[run] start` = what the switcher runs after `hyprctl reload` (login startup
   is in the shell's own hypr config / generated profile lua). `[run] stop` =
   regular expressions that name a PROGRAM and optionally its arguments, and
   match ONLY this shell's processes (never bare `qs`, `quickshell`,
   `python3`). The match must begin inside the program: `qs -c ii`,
   `^noctalia$`, `hypr/scripts/Watcher.sh`, `^qs .*quickshell/x`, but not
   `quickshell/x` on its own (that is an argument of qs). Scripts count as the
   program when run through an interpreter; `bash -c '…'` processes are never
   matched. Full rules: shellhub/procs.py.
   - Every long-running process a start command leaves behind must be matched
     by a stop pattern, including daemons like hypridle, hyprsunset,
     nm-applet, awww-daemon and clipboard watchers, or it keeps running in the
     next shell. Check with `PYTHONPATH=. python3 tools/check_stop_patterns.py <id>`.
   - Start commands that exit by themselves (launchers that daemonize, one-time
     setup like `hyprctl setcursor`) go in `[run] oneshot`; session services
     every shell may use and that must keep running (gnome-keyring, the
     geoclue agent, blueman-applet from XDG autostart) in `[run] shared`.
   - A launcher whose real process can't be guessed from its command goes in
     `[run.spawns]`: `"<start command>" = "<command line of what it leaves running>"`.
   - Don't start hyprpolkitagent: the switcher's polkit fallback is
     hyprpolkitagent (often already running as a systemd unit). Use absolute
     paths for programs started after a `cd` (`exec python3 $HOME/x/main.py`),
     so a pattern can recognize them.
4. `[daemons]`: true for each of notifications, polkit, idle, wallpaper,
   clipboard, osd, lock, bar that the shell runs ITSELF (its hypr config or its
   process). The switcher starts fallbacks (swaync, hyprpolkitagent, hypridle,
   awww-daemon, wl-paste|cliphist) for the false ones and kills them for true
   ones. If the shell's hypr config starts e.g. swaync itself, mark
   notifications = true.
5. **Anime removal** (user: "girls, wallpapers, waifu generators or anything
   weeb"): remove features, not just hide. `[anime] delete` globs and/or
   `patches` (unified diffs in recipes/patches/<id>/..., `patch -p1` from the
   repo root, made with `diff -ruN` against a scratch copy). Booru/Wallhaven
   anime categories, anime AI personas, waifu2x, anime panels. Images were
   already moved out of the clones. Other files that must not be staged
   (prebuilt binaries without source, upstream installers/updaters) go in a
   top-level `delete = [...]` (same glob rules), so they aren't counted as
   anime in the README credits.
6. **Fedora fixes** go in `patches = [...]` (top-level): /usr/lib vs /usr/lib64
   and /usr/libexec paths (polkit agents: /usr/libexec/hyprpolkitagent,
   /usr/libexec/kf6/polkit-kde-authentication-agent-1), pacman/yay calls,
   Arch-only binaries. Hard-coded /home/<someone> paths → $HOME.
7. Upstream installers are never run. Don't write outside ~/Projects/shell-hub
   and ~/.config/shell-hub/profiles/<id> (staging). Never run `shell-hub
   switch`, `hyprctl reload`, `adopt`, or anything that touches the running
   desktop; the main session does live tests. Don't git commit.
8. `[[settings]]`: point the settings center at the shell's config file(s)
   (adapter json_file / lua_table / noctalia; see shellhub/registry.py and
   shellhub/adapters/). Add a few `[[features]]` for notable toggles if useful.
9. License: keep the recipe's `license`; no-license repos (maximal, lierb,
   linuxmobile, gdots, yuki) are local-use only: say so in `description`.
10. Validate: `bin/shell-hub stage <id>` must succeed (it writes only to
    ~/.config/shell-hub/profiles/<id>); check the staged tree has hypr/hyprland.lua
    (unless group addon/app) and that `lua -e 'loadfile(...)'` parses every
    staged .lua; QML: `qmllint` if available is optional. Set status = "staged"
    when it stages cleanly, keep "draft" otherwise, and put open problems in a
    `notes = """..."""` key near the top.
11. Keep `[deps]` as the LAST table in each file (tools/gen_recipes.py
    --deps-only rewrites from `[deps]` to the end). Put new tables above it.
12. Forks (parent = "...") are separate profiles. If a fork is an overlay that
    needs the parent's files (e.g. end4-pC needs end-4), copy both into its own
    profile (two [[files]] blocks from two repos is not supported, so set
    `requires = ["end-4"]` and own only its overlay paths, and note it).

Add-ons (group addon): instead of a profile, describe how they attach:
`[addon] attach = "<parent id>" | "all"`, `files` as usual (staged into the
parent's profile dir by a future `shell-hub addon enable`), `start`/`stop`,
and binds in `[[hypr.binds]]`. Apps (group app): `[app] install = "flatpak:<id>"
| "dnf:<pkg>" | "copr:<owner/proj>:<pkg>" | "local:<method>"` + `run = "<cmd>"`.

Final reply: per recipe one line (status, what's left), plus anything the main
session must change in shellhub/*.py (don't edit shellhub/*.py yourself unless
the change is tiny and obviously needed; say so).
