#!/usr/bin/env bash
# shell-hub bootstrap: makes sure the GUI can start, then opens it.
# It only ever installs shell-hub's own needs (Python GObject, GTK 4,
# libadwaita, git, patch, and lua, which the settings center uses to read Lua
# options files; Fedora installs only lua-libs by default). Everything else is
# chosen and run in the GUI.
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
if [ "${ID:-}" != "fedora" ] && [[ " ${ID_LIKE:-} " != *" fedora "* ]]; then
  echo "shell-hub supports Fedora only (this is ${PRETTY_NAME:-unknown})." >&2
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
for p in python3-gobject gtk4 libadwaita git patch lua; do
  rpm -q "$p" >/dev/null 2>&1 || need+=("$p")
done
if [ ${#need[@]} -gt 0 ]; then
  echo "The installer needs: ${need[*]}"
  if [ "$dry" -eq 1 ]; then
    echo "[dry-run] would run: sudo dnf install -y ${need[*]}"
    echo "[dry-run] the installer window can't open without them; nothing was changed."
    exit 0
  fi
  sudo dnf install -y "${need[@]}"
fi
exec "$here/bin/shell-hub" install "$@"
