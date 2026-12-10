#!/usr/bin/env bash
# sudo's askpass helper for the GUI installer: the installer runs yay/paru
# without a terminal, so sudo cannot read a password from one. sudo calls this
# program instead (SUDO_ASKPASS is set by shellhub.installer_plan).
#
# A terminal run of tools/install-deps-arch.sh does not need this: sudo sees
# the terminal and prompts there.
set -euo pipefail
title="Shell Hub needs your password"
if command -v zenity >/dev/null 2>&1; then
  exec zenity --password --title="$title" --timeout=600
fi
if command -v kdialog >/dev/null 2>&1; then
  exec kdialog --password "$title"
fi
echo "shell-hub: install zenity or kdialog so AUR packages can ask for your password" >&2
exit 1
