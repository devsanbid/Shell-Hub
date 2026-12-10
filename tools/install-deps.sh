#!/usr/bin/env bash
# shell-hub: one-time dependency install for every recipe.
# Run it as yourself in a terminal, from the shell-hub checkout (sudo asks
# for the password):
#   bash tools/install-deps.sh 2>&1 | tee ~/.cache/shell-hub-deps.log
#
# 1. Enables 9 COPRs, each limited (includepkgs) to the packages shell-hub
#    needs, so a later `dnf upgrade` can't swap other packages (cava, lazygit,
#    cliphist, an old quickshell-git ...) for those COPRs' builds. A COPR you
#    already had before (enabled or not, not limited by this script) is left
#    exactly as it is; one this script limited earlier gets its limits again.
# 2. Swaps quickshell for quickshell-git from the errornointernet COPR you
#    already use. Caelestia's package requires it and end-4's Fedora installer
#    uses it. Both ship /usr/bin/qs, so they can't sit side by side (decided
#    2026-12-07). Undo: sudo dnf swap quickshell-git quickshell
# 3. Installs about 200 packages (about 650 with dependencies, ~4 GiB; it
#    brings in parts of KDE Plasma that end-4's settings buttons open).
# 4. As you, no sudo: `shell-hub setup` masks D-Bus activation of swaync/dunst/
#    mako (so they can't grab notifications during a switch) and turns off the
#    login autostart of KDE Connect and Xwayland Video Bridge.
#
# Generated from build/deps/*.json and checked with a dnf dry run (2026-12-07).
# Left out on purpose: display managers (sddm, greetd), power daemons that
# fight tuned-ppd, the Hyprland/Quickshell COPRs that would replace yours,
# python3-fabric (a different Fabric), dms (wrong fork), KDE/wlr portals.
# dnf skips these by itself (they conflict with what you have): nodejs (you
# have nodejs26-bin), ffmpeg (you have ffmpeg-free), waypaper (built for
# Python 3.14), the newest hyprland-devel (needs a Hyprland update first).
# libcava-devel is left out: its /usr/lib64/libcava.so clashes with the one in
# astal-libs (the AGS shells need that), and rpm refused the whole install on
# 2026-12-07. Only the Caelestia forks' plugin build needs the headers;
# tools/libcava-devel-local.sh unpacks them into ~/.local for that build.
# gnome-keyring is left out: Fedora's secret service is oo7, and gnome-keyring
# took D-Bus activation of org.freedesktop.secrets and started an empty second
# keyring with a "create keyring" prompt (2026-12-07). `shell-hub setup` sends
# secrets to oo7-daemon instead.
set -uo pipefail
if [ "$(id -u)" -eq 0 ]; then
  echo "Run this as your own user, not with sudo: it calls sudo itself." >&2
  exit 1
fi
here="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"

# Arch Linux / Omarchy: the Fedora block below does not apply (there is no dnf
# or COPR). Translate the names and install with pacman/yay instead.
if [ -r /etc/os-release ]; then
  . /etc/os-release
fi
case "${ID:-}" in
  arch|omarchy) exec bash "$here/tools/install-deps-arch.sh" "$@" ;;
esac
case " ${ID_LIKE:-} " in
  *" arch "*) exec bash "$here/tools/install-deps-arch.sh" "$@" ;;
esac

# copr -> includepkgs
declare -A COPRS=(
  [celestelove/caelestia]="caelestia-cli,caelestia-shell,python3-materialyoucolor,dart,dart-sass,cascadia-code-nerd-fonts,qtengine,material-symbols-fonts,rubik-fonts"
  [celestelove/libcava]="libcava*,sndio"
  [celestelove/app2unit]="app2unit"
  [brycensranch/gpu-screen-recorder-git]="gpu-screen-recorder*"
  [ririko66z/dots-hyprland]="bibata-cursor-theme*,breeze-plus-icon-theme,google-material-symbols-vf-*,google-rubik-vf-fonts,google-sans-flex-vf-fonts,google-readex-pro-*,microtex*,florian-karsten-space-grotesk-fonts,songrec,gabarito-fonts,google-roboto-flex-fonts,jetbrains-mono-nerd-fonts"
  [deltacopy/darkly]="darkly*"
  [leloubil/wl-clip-persist]="wl-clip-persist"
  [lemmy/favorites]="luciole-git"
  [scottames/vicinae]="vicinae,glaze*,cmark-gfm*"
)
# `dnf copr enable` also adds the COPR's runtime-dependency repos
# ([coprdep:...] sections, gpgcheck=0) to the same file, unlimited. Limit each
# one like its own COPR and check its signatures with that COPR's key, or turn
# it off when it isn't on the list above (or isn't hosted on COPR at all).
copr_url=https://download.copr.fedorainfracloud.org/results/
copr_file() { printf '/etc/yum.repos.d/_copr:copr.fedorainfracloud.org:%s.repo' "${1/\//:}"; }
limit_coprdeps() {
  local file dep url dp lim
  file=$(copr_file "$1")
  [ -f "$file" ] || return 0
  for dep in $(sed -n 's/^\[\(coprdep:[^]]*\)\]$/\1/p' "$file"); do
    url=$(awk -v s="[$dep]" '$0 == s {f = 1; next} /^\[/ {f = 0} f && /^baseurl=/ {print substr($0, 9); exit}' "$file")
    dp=
    case $url in
      "$copr_url"*) dp=$(printf '%s\n' "${url#"$copr_url"}" | sed -n 's#^\([^/][^/]*\)/\([^/][^/]*\)/.*#\1/\2#p') ;;
    esac
    lim=
    if [ -n "$dp" ] && [ -n "${COPRS[$dp]:-}" ]; then
      lim=${COPRS[$dp]}
    elif [ "$dp" = errornointernet/quickshell ]; then
      lim="quickshell,quickshell-git,cpptrace*"
    fi
    if [ -n "$lim" ]; then
      sudo dnf config-manager setopt "$dep.includepkgs=$lim" "$dep.gpgcheck=1" "$dep.gpgkey=$copr_url$dp/pubkey.gpg"
    else
      sudo dnf config-manager setopt "$dep.enabled=0"
      echo "turned off $dep (${dp:-$url}): not on this script's COPR list"
    fi
  done
}
# includepkgs set by `dnf config-manager setopt` (an earlier run of this script)
limited_here() {
  grep -qsxF "[copr:copr.fedorainfracloud.org:${1/\//:}]" /etc/dnf/repos.override.d/99-config_manager.repo
}
for c in "${!COPRS[@]}"; do
  if [ -e "$(copr_file "$c")" ] && ! limited_here "$c"; then
    echo "COPR $c was already set up on this system: left as it is"
    continue
  fi
  sudo dnf copr enable -y "$c" || continue
  if ! sudo dnf config-manager setopt "copr:copr.fedorainfracloud.org:${c/\//:}.includepkgs=${COPRS[$c]}"; then
    echo "could not limit COPR $c: removing it again" >&2
    sudo dnf copr remove -y "$c"
    continue
  fi
  limit_coprdeps "$c"
done
sudo dnf makecache

# Quickshell: stable -> git (one small transaction of its own)
if rpm -q quickshell >/dev/null 2>&1 && ! rpm -q quickshell-git >/dev/null 2>&1; then
  sudo dnf swap -y --from-repo=copr:copr.fedorainfracloud.org:errornointernet:quickshell quickshell quickshell-git
fi
caelestia=()
if rpm -q quickshell-git >/dev/null 2>&1; then
  caelestia=(caelestia-shell)
else
  echo "quickshell-git is not installed, so caelestia-shell is left out (it requires it)." >&2
fi

sudo dnf install -y --skip-unavailable --skip-broken --exclude=quickshell-git \
  lua NetworkManager-tui acpi adw-gtk3-theme astal-gtk4 astal-io astal-libs aubio aubio-devel bluedevil breakpad breeze-cursor-theme breeze-gtk breeze-icon-theme-fedora cargo cascadia-code-nf-fonts chafa clang cli11-devel dolphin dunst easyeffects eza ffmpeg ffmpegthumbs fftw fftw-devel figlet file-roller fuse-sshfs gammastep gh gnome-desktop4-devel google-noto-sans-fonts google-noto-sans-mono-fonts google-noto-serif-fonts google-roboto-fonts google-roboto-mono-fonts google-rubik-fonts graphene-devel grimblast gtk-murrine-engine gtk-session-lock gtk4-devel gtk4-layer-shell-devel gum gvfs-nfs htop hyprland-contrib hyprland-devel hyprland-plugins hyprshot hyprshutdown hyprsysteminfo ibm-plex-mono-fonts ibm-plex-sans-fonts inotify-tools jemalloc-devel json-devel just kde-cli-tools kde-connect kdeconnectd kdialog kf6-kcmutils kf6-kdeclarative kf6-kservice kf6-syntax-highlighting lazygit libadwaita-devel libdbusmenu-devel libdbusmenu-gtk3-devel libdrm-devel liberation-fonts-all libinput-devel libjxl-devel libqalculate-devel librsvg2-devel librsvg2-tools libsndfile-devel libsoup3-devel libunwind-devel libwebp-devel libwebp-tools lm_sensors-devel luarocks lxpolkit mako mate-polkit material-icons-fonts material-symbols-fonts matugen mesa-libEGL-devel mesa-libgbm-devel mpc mpd mpv-libs mpvpaper nodejs openssl-devel papirus-icon-theme parallel pavucontrol-qt perl-Image-ExifTool pipewire-devel plasma-breeze plasma-integration plasma-nm plasma-systemmonitor plasma-systemsettings polkit-kde protobuf protobuf-compiler protobuf-devel python3-build python3-devel python3-flask python3-fonttools python3-ijson python3-installer python3-loguru python3-pulsectl python3-pyopengl python3-pywayland python3-rich python3-scipy python3-secretstorage python3-setproctitle python3-virtualenv python3-watchdog python3-webrtcvad python3-wheel qalculate qmltermwidget qpdf qrencode qt5-qtimageformats qt5-qtquickcontrols qt6-qtbase-devel qt6-qtbase-private-devel qt6-qtdeclarative-devel qt6-qtmultimedia-devel qt6-qtshadertools-devel qt6-qtsvg-devel qt6-qtvirtualkeyboard qt6-qtwayland-devel rofimoji rsms-inter-fonts ruff rust satty spirv-tools-devel sqlite starship stb_image_resize2-devel stow swaybg syncthing taglib-devel tesseract tlomt-league-gothic-fonts tomlplusplus-devel translate-shell tree-sitter-cli twitter-twemoji-fonts udiskie unicode-emoji vala wayland-protocols-devel waypaper wf-recorder wlroots-devel wlsunset wtype xclip xdg-terminal-exec xsettingsd ydotool yq zbar zsh-autosuggestions zsh-syntax-highlighting \
  "${caelestia[@]}" caelestia-cli python3-materialyoucolor dart-sass cascadia-code-nerd-fonts qtengine \
  libcava app2unit gpu-screen-recorder \
  bibata-cursor-theme breeze-plus-icon-theme google-material-symbols-vf-outlined-fonts google-material-symbols-vf-rounded-fonts \
  google-rubik-vf-fonts google-sans-flex-vf-fonts jetbrains-mono-nerd-fonts microtex google-readex-pro-fonts \
  florian-karsten-space-grotesk-fonts songrec darkly wl-clip-persist luciole-git vicinae
rc=$?
# Flathub is set up system-wide on Fedora (not per user), so install there.
sudo flatpak install -y --system --noninteractive flathub org.localsend.localsend_app || true
"$here/bin/shell-hub" setup
echo "shell-hub deps: done (dnf exit $rc)" | tee ~/.cache/shell-hub-deps.done
