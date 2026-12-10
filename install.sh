#!/usr/bin/env bash
# shell-hub bootstrap: makes sure the GUI can start, then opens it.
# It only ever installs shell-hub's own needs (Python GObject, GTK 4,
# libadwaita, git, patch, and lua, which the settings center uses to read Lua
# options files; Fedora installs only lua-libs by default). Everything else is
# chosen and run in the GUI.
#
# Works on Fedora and on Arch Linux (Omarchy, CachyOS, EndeavourOS ...). Recipes
# name Fedora packages; on Arch they are translated to Arch/AUR names by
# data/arch_packages.toml and installed with pacman/yay.
#
#   ./install.sh               open the installer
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
# before asking for a password: the GUI can't open without a session
if [ -z "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ]; then
  echo "No graphical session found: run this from your desktop." >&2
  exit 1
fi
dry=0
for a in "$@"; do [ "$a" = "--dry-run" ] && dry=1; done

need=()
if [ "$distro" = fedora ]; then
  for p in python3-gobject gtk4 libadwaita git patch lua; do
    rpm -q "$p" >/dev/null 2>&1 || need+=("$p")
  done
  install=(sudo dnf install -y)
else
  for p in python-gobject gtk4 libadwaita git patch lua; do
    pacman -Q "$p" >/dev/null 2>&1 || need+=("$p")
  done
  install=(sudo pacman -S --needed --noconfirm)
fi
if [ ${#need[@]} -gt 0 ]; then
  echo "The installer needs: ${need[*]}"
  if [ "$dry" -eq 1 ]; then
    echo "[dry-run] would run: ${install[*]} ${need[*]}"
    echo "[dry-run] the installer window can't open without them; nothing was changed."
    exit 0
  fi
  "${install[@]}" "${need[@]}"
fi
exec "$here/bin/shell-hub" install "$@"
