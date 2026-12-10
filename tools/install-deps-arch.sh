#!/usr/bin/env bash
# shell-hub: one-time dependency install for every recipe on Arch Linux.
#
# Run it as yourself in a terminal, from the shell-hub checkout:
#   bash tools/install-deps-arch.sh 2>&1 | tee ~/.cache/shell-hub-deps.log
#
# Recipes name Fedora packages. On Arch those names are translated through
# data/arch_packages.toml: repo packages go in with pacman, AUR packages are
# built with yay or paru (as you, never as root). The install command comes
# from `shell-hub deps --all --fmt script`, so this script and the GUI can
# never drift apart.
#
# Without yay or paru the AUR packages are left out (the script lists them as
# comments); install a helper first if you want them.
set -uo pipefail
if [ "$(id -u)" -eq 0 ]; then
  echo "Run this as your own user, not with sudo: it calls sudo itself." >&2
  exit 1
fi
here="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
script="$(mktemp "${TMPDIR:-/tmp}/shellhub-deps-arch.XXXXXX.sh")"
trap 'rm -f "$script"' EXIT

"$here/bin/shell-hub" deps --all --fmt script > "$script" || {
  echo "shell-hub deps: could not build the plan" >&2
  exit 1
}
echo "shell-hub will run:"
sed 's/^/  /' "$script"
echo
bash "$script"
rc=$?
"$here/bin/shell-hub" setup
echo "shell-hub deps: done (exit $rc)" | tee ~/.cache/shell-hub-deps.done
