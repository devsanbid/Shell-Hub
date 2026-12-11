# Shell Hub

Switch between Hyprland shells and dotfiles on Fedora or Arch Linux / Omarchy
without logging out, change their options and keybinds from one settings
window, and install them all with one installer.

<!-- Showcase video. To make it play here: edit this file on GitHub, drag
~/Videos/shell-hub-showcase-v3-github.mp4 onto this spot, and GitHub inserts
a https://github.com/user-attachments/assets/... line. Then delete the poster
line below. -->
https://github.com/user-attachments/assets/98152024-b4b3-4528-baaf-95bf3c7f8180

Shell Hub covers about 60 shells, dotfiles and tools made by other people,
credited in full [below](#credits). Shell Hub doesn't copy their projects.
Each recipe downloads the author's own repository at a fixed commit, and
Shell Hub's patches are applied on your PC. Anime content (wallpapers,
characters, booru and waifu features) is taken out of every shell.

> **Status:** work in progress. Fedora 45 and Arch Linux / Omarchy with
> Hyprland 0.57 (Lua config). Many shells have been switched to live, but
> expect rough edges.

## Install

You need Fedora or Arch Linux / Omarchy. On an existing desktop the installer
opens a window; on a fresh Arch install (or over SSH) it runs in the terminal,
so you can install Hyprland and the shells from a TTY with no desktop yet.

```bash
git clone https://github.com/Snowblind019/Shell-Hub.git
cd Shell-Hub
./install.sh               # GUI installer (asks for your password once)
./install.sh --cli         # terminal installer: choose recipes, see every command
./install.sh --dry-run     # show every command instead of running it
./install.sh --uninstall   # remove the profiles and packages it added
```

The terminal installer is handy over SSH, in a VM, or on a fresh Arch install
from a TTY. It lists the shells, add-ons and apps, then prints the whole plan
(packages, AUR builds, every command) before asking to run it. Root steps go
through one `sudo` prompt; user steps (AUR, staging) stream their output.

```bash
./install.sh --cli                       # ask which recipes
./install.sh --cli caelestia             # one shell, no menu
./install.sh --cli --all -y              # every shell, no questions
./install.sh --cli caelestia --dry-run    # print the plan, run nothing
```

On Arch, recipes' Fedora package names are translated to Arch and AUR names
(`data/arch_packages.toml`): repo packages are installed with `pacman`, and AUR
packages are built with `yay` or `paru` as your user. COPRs do not exist on
Arch, so that step is skipped. When neither helper is installed, `install.sh`
builds `yay-bin` from the AUR first (it also installs `base-devel` and `git`,
which the builds need), so a fresh Arch needs no manual preparation.

Shell Hub doesn't ship wallpapers. Each shell takes its picture from your
wallpaper folder (`~/Pictures/Wallpapers` by default, changeable in the
settings center). For a starter set, see
[Snowblind019/Wallpapers](https://github.com/Snowblind019/Wallpapers).

`install.sh` installs only what the installer itself needs (Python, git,
patch; on a desktop also Python GObject, GTK 4, libadwaita and lua; on Arch
base-devel and, if missing, yay-bin). You choose everything else: which
shells, add-ons and extra apps to install, and your graphics card. Then it
installs their dependencies from Fedora (dnf/COPR) or Arch (pacman/AUR) or the
author's source. When it finishes, use **Switch to** on the Done page (or
`shell-hub switch <id>`) to start the shell you installed.

## Features

- **Live switching.** `shell-hub switch <id>` stops the old shell, links the
  new config, reloads Hyprland and starts the new shell. Daemons only one
  shell can run at a time (notifications, polkit, idle, wallpaper, clipboard)
  are handed over. A profile whose config fails `Hyprland --verify-config` is
  refused, and so is any switch while the screen is locked.
- **One settings center** (Super+I, or Ctrl+Alt+I in shells that use Super+I
  themselves). You can browse by section (wallpapers, keybinds, bar…) or by
  shell, turn features off, rebind keys, and open a shell's own settings.
- **Global layer.** Global settings and keybinds apply over every shell. Rows
  a global setting replaces show in red on that shell's pages. The global
  layer covers Hyprland settings and keybinds, window opacity and blur,
  keyboard languages (add and remove them, pick the switch key), an accent
  color, and wallpapers: each shell gets its own picture, and a timed
  changer can pick at random or in order.
- **Niri features in any shell.** Per-monitor workspaces numbered from 1
  (Super+scroll up and down, Super+Shift+scroll sideways, empty ones close
  up), a Super+Tab overview with live windows you can drag between
  workspaces and monitors, scrolling columns, and a few more touches. You
  turn each one on from the settings center's Niri page.
- **Graphics card.** The installer asks for AMD, NVIDIA or Intel. Shells
  that set another vendor's environment variables get those lines turned
  off.
- **Optional extras.** These are the [Hyprimate](https://github.com/JustinBacher/hyprimate)
  animations plugin (built on your PC from the author's source) and
  [skwd-wall](https://github.com/liixini/skwd-wall) as a wallpaper engine.

## How it works

- **Recipes and patches.** Each project has a recipe, `recipes/<id>.toml`,
  and small patches in `recipes/patches/<id>/`. When you install or stage a
  shell, its files are fetched from the author's repository at a pinned
  commit and patched on your machine.
- **Profiles.** Each shell's config is staged into
  `~/.config/shell-hub/profiles/<id>/` and symlinked into `~/.config` when you
  switch to it. Files it displaces are kept in `~/.config/shell-hub/base` and
  put back when you switch away.
- **Hyprland 0.57 reads only `hyprland.lua`.** Shells that ship
  `hyprland.conf` are converted by `shellhub/conf2lua.py` when staged. Old
  `hyprctl dispatch`/`keyword` calls in their scripts are rewritten too.
- **Common layer.** Your monitors, keyboard and cursor
  (`~/.config/shell-hub/common/common_options.lua`) apply on top of every
  profile. The global layer (`common/global.lua`) and the Niri features
  (`common/niri.lua`, `common/niri-overview/`) load after it.

## Commands

```bash
shell-hub list                  # profiles, add-ons and apps
shell-hub switch <id>           # switch the running desktop (--dry to preview)
shell-hub status                # active profile, its processes, daemon owners
shell-hub settings              # settings center
shell-hub settings-key          # bind Super+I (or Ctrl+Alt+I) to the settings center
shell-hub addon enable <id>     # attach an add-on to its parent shell
shell-hub stage <id>|--all      # (re)build a profile; keeps your own edits
shell-hub deps <id>             # packages a recipe needs
shell-hub gpu amd|nvidia|intel|detect
shell-hub wallpaper status      # each shell's picture, the folder, the changer
shell-hub wallpaper next        # the changer's next picture, now
```

## Layout

| Path | What |
|---|---|
| `install.sh` | bootstrap: installs the GUI's own needs, then opens the installer |
| `bin/shell-hub`, `shellhub/` | the switcher, stager, settings center, installer and conf2lua |
| `recipes/` | one recipe per project, with its `patches/` and `data/` |
| `common/` | the common layer every profile loads, the global layer, the Niri features and their overview |
| `profiles/kooldots-niri/` | the hand-built KoolDots + Niri-style + Noctalia profile |
| `data/` | settings center tables: graphics cards, extras, plugins, wallpapers, look |
| `tools/` | dependency script, survey and generator scripts |
| `docs/recipe-brief.md` | rules for writing a recipe |
| `tests/` | `python3 -m unittest discover -s tests` |

## Credits

Shell Hub is built on the work of these people. Thank you to every author.
If you're one of them and want something credited differently, changed or
removed, please [open an issue](https://github.com/Snowblind019/Shell-Hub/issues).

The table is generated from the recipes by `tools/gen_credits.py`. "Used as"
says how Shell Hub uses the project. "Changes" lists what Shell Hub's patches
change on your PC. None of these projects is copied into this repository.

<!-- credits:begin -->
| Project | Author / copyright | License | Used as | Changes in shell-hub |
|---|---|---|---|---|
| [AppImage launcher](https://github.com/0xbad4/hyprimgl-appimage-launcher) | 0xbad4 | MIT | add-on | none |
| [hyprtodo](https://github.com/0xbad4/hyprtodo) | 0xbad4 | MIT | add-on | none |
| [shiori-shell](https://github.com/7azu/shiori-shell) | 7azu | GPL-3.0 | switchable shell | anime removed, Fedora/0.57 fixes |
| [ano-shell](https://github.com/Abdoul273/ano-shell) | Abdoul273 | GPL-3.0 | switchable shell | anime removed, Fedora/0.57 fixes, config converted to Lua |
| [almenscorner dots](https://github.com/almenscorner/dots) | almenscorner | GPL-3.0 | switchable shell | anime removed, Fedora/0.57 fixes, dead upload host replaced |
| [zenith-shell](https://github.com/amansxcalibur/zenith-shell) | amansxcalibur | AGPL-3.0 | switchable shell | self-updater off, Fedora/0.57 fixes |
| [impasto](https://github.com/andreumassanet/impasto) | andreumassanet | GPL-3.0 | switchable shell | Fedora/0.57 fixes |
| [Akari](https://github.com/anfsity/Akari) | anfsity | Apache-2.0 | installer extra | none |
| [Caelestia desktop HUD](https://github.com/atheon006/caelestia-desktop-hud) | atheon006 | GPL-3.0 | add-on | anime removed |
| [Ambxst](https://github.com/Axenide/Ambxst) | Adriano Tisera (Axenide) | AGPL-3.0 | switchable shell | self-updater off, prebuilt files left out, Fedora/0.57 fixes, dead upload host replaced |
| [Ax-Shell](https://github.com/Axenide/Ax-Shell) | Adriano Tisera (Axenide) | AGPL-3.0 | switchable shell | anime removed, self-updater off, Fedora/0.57 fixes |
| [ArchEclipse](https://github.com/AymanLyesri/ArchEclipse) | AymanLyesri | GPL-3.0 | switchable shell | anime removed, self-updater off, Fedora/0.57 fixes |
| [Tide island](https://github.com/Bimbok/Tide-island-extended) | Bimbok | GPL-3.0 | add-on | none |
| [Caelestia](https://github.com/caelestia-dots/shell) | caelestia-dots | GPL-3.0 | switchable shell | none |
| [lyne-dots](https://github.com/caioax/lyne-dots) | caioax | GPL-3.0 | switchable shell | Fedora/0.57 fixes |
| [sylla](https://github.com/caioax/sylla) | caioax | GPL-3.0 | installer extra | none |
| [cykler-caelestia](https://github.com/cykler01/cykler-caelestia) | cykler01 | GPL-3.0 | switchable shell | self-updater off, Fedora/0.57 fixes, dead upload host replaced |
| [Yuki](https://github.com/DeadZone-0/Yuki) | DeadZone-0 | **none stated** | installer extra | none |
| [dhrruvsharma shell](https://github.com/dhrruvsharma/shell) | dhrruvsharma | GPL-3.0 | switchable shell | anime removed, self-updater off, Fedora/0.57 fixes |
| [pocket-dots](https://github.com/diegoMalagrida/pocket-dots) | diegoMalagrida | GPL-3.0 | switchable shell | anime removed, Fedora/0.57 fixes |
| [MiDnight](https://github.com/dim-ghub/midnight-shell) | dim-ghub | GPL-3.0 | switchable shell | anime removed, Fedora/0.57 fixes |
| [omarchy-lens](https://github.com/dumpsteredition/omarchy-lens) | Dumpster Edition | MIT | add-on | none |
| [dux-shell](https://github.com/duxlabs-dev/dux-shell) | Avenge Media LLC | MIT | switchable shell | none |
| [illogical-impulse (end-4)](https://github.com/end-4/dots-hyprland) | end-4 | GPL-3.0 | switchable shell | anime removed, Fedora/0.57 fixes, dead upload host replaced |
| [Panacea](https://github.com/EnsixD/Panacea) | EnsixD | MIT | switchable shell | self-updater off, Fedora/0.57 fixes |
| [screepy](https://github.com/erencanucarr/screepy) | Eren Can Ucar | MIT | installer extra | none |
| [fufexan dotfiles](https://github.com/fufexan/dotfiles) | Mihai Fufezan | MIT | reference only (nothing shipped) | none |
| [tapes](https://github.com/futurekismo-oss/tapes) | FutureKismo | GPL-3.0 | reference only (nothing shipped) | none |
| [maximal-shell](https://github.com/GGcoder11mf/maximal-shell) | GGcoder11mf | **none stated** | switchable shell | Fedora/0.57 fixes |
| [ancient-shell](https://github.com/hmayer/ancient-shell) | Henrique Mayer | MIT | switchable shell | Fedora/0.57 fixes |
| [HyDE](https://github.com/HyDE-Project/HyDE) | HyDE-Project | GPL-3.0 | switchable shell | anime removed, Fedora/0.57 fixes |
| [HyDE theme: Catppuccin Mocha](https://github.com/HyDE-Project/hyde-themes) | HyDE-Project | **none stated** | shared component | anime removed |
| [awesome-hyprland](https://github.com/hyprland-community/awesome-hyprland) | hyprland-community | CC-BY | reference only (nothing shipped) | none |
| [hyprdesk](https://github.com/jacquesh82/hyprdesk) | jacquesh82 | GPL-3.0 | switchable shell | none |
| [CaelestiaColours](https://github.com/Jerzy805/CaelestiaColours) | Jerzy805 | GPL-3.0 | add-on | none |
| [Hyprimate](https://github.com/JustinBacher/hyprimate) | Justin Bacher | Apache-2.0 | Hyprland plugin (optional, built on your PC from the author's source) | none: nothing of it is in this repo |
| [LierB dotfiles](https://github.com/LierB/dotfiles) | LierB | **none stated** | switchable rice | Fedora/0.57 fixes, config converted to Lua |
| [skwd-wall](https://github.com/liixini/skwd-wall) | liixini | MIT | wallpaper app (optional, installed from its COPR) | online sources and picture rewriting switched off in its settings |
| [tapes-deck](https://github.com/LilaccFlowerr/tapes-deck) | LilaccFlowerr | GPL-3.0 | reference only (nothing shipped) | none |
| [KoolDots Fedora installer](https://github.com/LinuxBeginnings/Fedora-Hyprland) | LinuxBeginnings | GPL-3.0 | reference only (nothing shipped) | none |
| [KoolDots](https://github.com/LinuxBeginnings/Hyprland-Dots) | LinuxBeginnings | GPL-3.0 | switchable shell | self-updater off, prebuilt files left out, Fedora/0.57 fixes |
| [linuxmobile dots](https://github.com/linuxmobile/hyprland-dots) | linuxmobile | **none stated** | switchable rice | Fedora/0.57 fixes, config converted to Lua |
| [LocalSend](https://github.com/localsend/localsend) | Tien Do Nam | Apache-2.0 | installer extra | none |
| [Anserin](https://github.com/lukpednoi/Anserin) | lukpednoi | AGPL-3.0 | switchable shell | anime removed, self-updater off, Fedora/0.57 fixes |
| [Matt-FTW dotfiles](https://github.com/Matt-FTW/dotfiles) | Matt-FTW | GPL-3.0 | switchable rice | anime removed, Fedora/0.57 fixes |
| [Pentad](https://github.com/maxxxbond/pentad) | maxxxbond | GPL-3.0 | switchable shell | Fedora/0.57 fixes |
| [ML4W dotfiles](https://github.com/mylinuxforwork/dotfiles) | mylinuxforwork | GPL-3.0 | switchable shell | Fedora/0.57 fixes |
| [InfinityX](https://github.com/Necta14/Project-InfinityX-Desktop) | Necta14 | GPL-3.0 | switchable shell | anime removed, Fedora/0.57 fixes, dead upload host replaced |
| [Luciole](https://github.com/noctalia-dev/luciole) | Luciole Authors | MIT | installer extra | none |
| [Noctalia](https://github.com/noctalia-dev/noctalia) | Noctalia Authors | MIT | switchable shell | none |
| [noctalia-greeter](https://github.com/noctalia-dev/noctalia-greeter) | Noctalia Greeter Authors | MIT | add-on | none |
| [Noctalia plugins](https://github.com/noctalia-dev/noctalia-plugins) | noctalia-dev | per plugin | add-on | anime removed, dead upload host replaced |
| [Noctalia v4 (QML)](https://github.com/noctalia-dev/noctalia-shell) | noctalia-dev | MIT | shared component | anime removed, Fedora/0.57 fixes |
| [Umbriel](https://github.com/noctalia-dev/umbriel) | Umbriel Authors | MIT | reference only (nothing shipped) | none |
| [Omarchy](https://github.com/omacom/omarchy) | David Heinemeier Hansson | MIT | switchable shell | Fedora/0.57 fixes |
| [Syncshell](https://github.com/omarchy-QOL/syncshell) | IlyaZar | MIT | add-on | none |
| [end4-pC](https://github.com/pctrade/end4-pC) | pctrade | GPL-3.0 | switchable shell | anime removed, Fedora/0.57 fixes, dead upload host replaced |
| [R7rainz dotfiles](https://github.com/R7rainz/dotfiles) | Ronak Kamboj | MIT | switchable rice | anime removed, Fedora/0.57 fixes, config converted to Lua |
| [colorshell](https://github.com/retrozinndev/colorshell) | João Dias (retrozinndev) | BSD | switchable shell | self-updater off, Fedora/0.57 fixes |
| [Ryoku](https://github.com/ryoku-dev/ryoku) | ryoku-dev | GPL-3.0 | switchable shell | anime removed, self-updater off, Fedora/0.57 fixes |
| [gdots](https://github.com/semi710/gdots) | semi710 | **none stated** | switchable rice | anime removed, Fedora/0.57 fixes, config converted to Lua |
| [DarkShadowShell](https://github.com/shadowww-dev/DarkShadowShell) | shadowww-dev | MIT | switchable shell | anime removed, self-updater off, Fedora/0.57 fixes |
| [x-shell](https://github.com/shinkuan/x-shell) | shinkuan | MIT | switchable shell | Fedora/0.57 fixes |
| [HyprFM](https://github.com/soyeb-jim285/hyprfm) | Jim | MIT | installer extra | none |
| [HyprlandLUA](https://github.com/victorsosaMx/HyprlandLUA) | victorsosaMx | **none stated** | reference only (nothing shipped) | none |
| [Niri](https://github.com/YaLTeR/niri) | YaLTeR | GPL-3.0 | reference only (nothing shipped) | none |
<!-- credits:end -->

Also used, without a row of their own: [Hyprland](https://github.com/hyprwm/Hyprland)
(vaxerski, BSD-3-Clause), [Quickshell](https://quickshell.org), and the Fedora
and COPR packagers whose packages the installer pulls in.

## Licenses

Shell Hub's own code is under the **GNU General Public License v3.0 or
later** (`GPL-3.0-or-later`, full text in [LICENSE](LICENSE)). That covers
`bin/`, `shellhub/`, `tools/`, `tests/`, `data/`, `common/`, `recipes/*.toml`,
and the files written for the kooldots-niri profile (`niri_options.lua`,
`niri_workspaces.lua`).

Every other project keeps its own license. This repository holds a few small
pieces of other people's work, each under its author's license. They're
listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md):

- **Patches** in `recipes/patches/<id>/` contain lines from the project they
  change, so each patch is under that project's license (see the credits
  table).
- **KoolDots files** in `profiles/kooldots-niri/` (GPL-3.0-or-later,
  LinuxBeginnings) keep their original headers.
- **Default settings** in `recipes/data/` are copied from the shells they
  belong to (GPL-3.0 or MIT, as in the credits table).
- **`recipes/hypr/generic/hyprland.lua`** is based on Hyprland's example
  config (BSD-3-Clause, vaxerski).
- **Wayland protocol files** in `tools/vpointer/` keep their own MIT-style
  notices.

Some projects have **no license**: maximal-shell, LierB/dotfiles,
linuxmobile/hyprland-dots, gdots, Yuki, the HyDE themes repository and
HyprlandLUA. Their files are never copied here. The installer downloads them
from the author. The small patches Shell Hub applies to maximal-shell,
LierB, linuxmobile and gdots are included and credited. If you're one of
these authors and want your project or its patches taken out, open an issue
and it'll be done. noctalia-plugins has no repository-wide license; each
plugin has its own. Aylur's dotfiles (CC BY-NC) aren't used.

Hyprland, Niri, Noctalia, Omarchy and the other names here belong to their
owners. Shell Hub isn't affiliated with or endorsed by any of them.
