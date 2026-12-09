#!/usr/bin/env bash
# shell-hub's Niri overview (the Quickshell config niri-overview beside this
# script): open, close or toggle it, starting it first when it isn't running.
# Usage: niri-overview.sh [toggle|open|close|start]
#   start   only start it (hidden), so the first Super+Tab opens at once
# SHELLHUB (shell-hub's command, for the wallpaper behind the workspaces)
# is passed on to the overview.
set -u
here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
cfg="$here/niri-overview"
action="${1:-toggle}"
running() { qs ipc -p "$cfg" call overview ping >/dev/null 2>&1; }
call() { qs ipc -p "$cfg" call overview "$action" >/dev/null 2>&1; }

if [ "$action" = start ]; then
  running && exit 0
else
  call && exit 0
  # Not running: there is nothing to close (Escape in the overview's submap
  # calls this), so don't start it just for that.
  [ "$action" = close ] && exit 0
fi

qs --log-rules "qt.qpa.wayland.textinput.warning=false" -p "$cfg" >/dev/null 2>&1 &
disown
[ "$action" = start ] && exit 0
for _ in 1 2 3 4 5 6 7 8 9 10; do
  sleep 0.2
  call && exit 0
done
notify-send "Overview" "niri-overview did not start: run qs -p $cfg to see why" 2>/dev/null || true
exit 1
