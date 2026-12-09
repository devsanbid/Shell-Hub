# Third-party notices

Shell Hub's own code is under GPL-3.0-or-later (see [LICENSE](LICENSE)). The
files below hold other people's work, or are based on it. They stay under
their authors' licenses, and those authors keep their copyright.

The shells themselves aren't in this repository. The installer downloads
them from their authors' repositories, and their LICENSE files stay in the
copies on your PC. The full list of projects, authors and licenses is in the
[README's credits](README.md#credits).

## KoolDots (`profiles/kooldots-niri/`)

- Source: <https://github.com/LinuxBeginnings/Hyprland-Dots>
- Copyright: LinuxBeginnings and KoolDots contributors
- License: GNU GPL v3.0 or later (same text as [LICENSE](LICENSE))

Every file in this folder comes from KoolDots or is changed from it, apart
from `hypr/UserConfigs/niri_options.lua` and `niri_workspaces.lua`, which
are Shell Hub's own. Files that had a KoolDots header keep it.
`originals/` holds the KoolDots versions before Shell Hub's changes.

## Patches (`recipes/patches/<id>/`)

Each patch has lines from the project it changes, and it's under that
project's license. The project, its author and its license are in the
README's credits table, with each recipe's `upstream` and `license` fields.
maximal-shell, LierB/dotfiles, linuxmobile/hyprland-dots and gdots state no
license. Their patches are here with credit to each author, and they'll be
taken out if an author asks.

## Default settings (`recipes/data/`)

These files hold the default settings the settings center shows for each
shell, copied from that shell's repository:

| File | Project | License |
|---|---|---|
| `almenscorner.defaults.json` | [almenscorner/dots](https://github.com/almenscorner/dots) | GPL-3.0 |
| `caelestia-shell.defaults.json` | [caelestia-dots/shell](https://github.com/caelestia-dots/shell) | GPL-3.0 |
| `end4-pc.defaults.json` | [pctrade/end4-pC](https://github.com/pctrade/end4-pC) | GPL-3.0 |
| `illogical-impulse.defaults.json` | [end-4/dots-hyprland](https://github.com/end-4/dots-hyprland) | GPL-3.0 |
| `infinityx.defaults.json` | [Necta14/Project-InfinityX-Desktop](https://github.com/Necta14/Project-InfinityX-Desktop) | GPL-3.0 |
| `panacea.defaults.json` | [EnsixD/Panacea](https://github.com/EnsixD/Panacea) | MIT (one key, Shell Hub's own default) |

## Hyprland example config (`recipes/hypr/generic/hyprland.lua`)

- Source: <https://github.com/hyprwm/Hyprland> (example config of 0.57.2)
- License: BSD 3-Clause

```
BSD 3-Clause License

Copyright (c) 2022-2026, vaxerski
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its
   contributors may be used to endorse or promote products derived from
   this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

## Wayland protocols (`tools/vpointer/*.xml`)

- `wlr-virtual-pointer-unstable-v1.xml`: Copyright © 2019 Josef Gajdusek
- `virtual-keyboard-unstable-v1.xml`: Copyright © 2008-2011 Kristian
  Høgsberg, © 2010-2013 Intel Corporation, © 2012-2013 Collabora, Ltd.,
  © 2018 Purism SPC

Both are under the MIT-style license printed inside each file, which must
stay with them.

## noctalia-plugins registry entry

`recipes/patches/noctalia-plugins/no-kaomoji-listing.patch` removes one entry
from the registry list in [noctalia-plugins](https://github.com/noctalia-dev/noctalia-plugins).
The registry has no license of its own. The lines removed describe the
kaomoji-provider plugin, which is MIT licensed.
