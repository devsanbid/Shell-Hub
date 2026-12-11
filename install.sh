#!/usr/bin/env bash
# shell-hub bootstrap: makes sure the installer can start, then opens it.
# It only ever installs shell-hub's own needs (Python, git, patch, and on a
# desktop Python GObject, GTK 4, libadwaita, lua; on Arch also base-devel,
# which the AUR builds need, and yay-bin when there is no AUR helper yet).
# Everything else is chosen and run by the installer.
#
# Works on Fedora and on Arch Linux (Omarchy, CachyOS, EndeavourOS ...) and on
# a fresh Arch install from a TTY: with no graphical session it runs the
# terminal installer (`--cli`) instead of trying to open a window. Recipes name
# Fedora packages; on Arch they are translated to Arch/AUR names by
# data/arch_packages.toml and installed with pacman/yay.
#
#   ./install.sh               open the installer (terminal installer on a TTY)
#   ./install.sh --dry-run     show every command instead of running it
#   ./install.sh --uninstall   remove profiles / packages it added
set -euo pipefail
here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"

if [ "$(id -u)" -eq 0 ]; then
  echo "Run this as your normal user; it asks for your password when it needs it." >&2
  exit 1
fi
. /etc/os-release 2>/dev/null || true
distro=""
case "${ID:-}" in
  fedora) distro=fedora ;;
  arch|omarchy) distro=arch ;;
esac
if [ -z "$distro" ]; then
  case " ${ID_LIKE:-} " in
    *" fedora "*) distro=fedora ;;
    *" arch "*) distro=arch ;;
  esac
fi
if [ -z "$distro" ]; then
  echo "shell-hub supports Fedora and Arch Linux / Omarchy (this is ${PRETTY_NAME:-unknown})." >&2
  exit 1
fi

cli=0 undo=0 dry=0
for a in "$@"; do
  case "$a" in
    --cli|--terminal) cli=1 ;;
    --uninstall) undo=1 ;;
    --dry-run) dry=1 ;;
  esac
done
# A desktop window needs a session; a TTY gets the terminal installer instead,
# so a fresh Arch can be installed over SSH or from the console.
if [ -z "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ] && [ "$cli" -eq 0 ]; then
  echo "No graphical session found: using the terminal installer (--cli)."
  cli=1
  set -- --cli "$@"
fi
if ! command -v sudo >/dev/null 2>&1; then
  echo "shell-hub needs sudo: install it first (pacman -S sudo or dnf install sudo)." >&2
  exit 1
fi

need=()
if [ "$distro" = fedora ]; then
  if [ "$cli" -eq 1 ]; then
    pkgs=(python3 git patch)
  else
    pkgs=(python3-gobject gtk4 libadwaita git patch lua)
  fi
  for p in "${pkgs[@]}"; do
    rpm -q "$p" >/dev/null 2>&1 || need+=("$p")
  done
  install=(sudo dnf install -y)
else
  if [ "$cli" -eq 1 ]; then
    pkgs=(python git patch)
  else
    pkgs=(python-gobject gtk4 libadwaita git patch lua)
  fi
  # AUR packages are built as you: without the compilers/fakeroot the build
  # of even a -bin package fails on a fresh Arch.
  [ "$undo" -eq 0 ] && pkgs+=(base-devel)
  for p in "${pkgs[@]}"; do
    pacman -Q "$p" >/dev/null 2>&1 || need+=("$p")
  done
  install=(sudo pacman -S --needed --noconfirm)
fi
if [ ${#need[@]} -gt 0 ]; then
  echo "The installer needs: ${need[*]}"
  if [ "$dry" -eq 1 ]; then
    echo "[dry-run] would run: ${install[*]} ${need[*]}"
    echo "[dry-run] the installer can't run without them; nothing was changed."
    exit 0
  fi
  "${install[@]}" "${need[@]}"
fi

# Arch: the AUR half (quickshell-git, caelestia-shell, fonts ...) needs a
# helper. On Omarchy one is already there; on a fresh Arch build yay-bin from
# the AUR, so the whole install is still one password and no manual steps.
if [ "$distro" = arch ] && [ "$undo" -eq 0 ] && [ "$dry" -eq 0 ] \
   && ! command -v yay >/dev/null 2>&1 && ! command -v paru >/dev/null 2>&1; then
  echo "No AUR helper found: building yay-bin so the AUR packages can be installed."
  tmp="$(mktemp -d)"
  if ! git clone --depth=1 https://aur.archlinux.org/yay-bin.git "$tmp/yay-bin"; then
    rm -rf "$tmp"
    echo "Could not fetch yay-bin; install yay or paru and run this again." >&2
    exit 1
  fi
  if ! (cd "$tmp/yay-bin" && makepkg -si --noconfirm); then
    rm -rf "$tmp"
    echo "Could not build yay-bin; install yay or paru and run this again." >&2
    exit 1
  fi
  rm -rf "$tmp"
fi

exec "$here/bin/shell-hub" install "$@"
