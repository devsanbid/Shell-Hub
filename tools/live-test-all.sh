#!/usr/bin/env bash
# Live-test several profiles in a row with tools/live-test.sh.
#
#   tools/live-test-all.sh <id>...      (WAIT=seconds per shell, default 12)
#
# Logs every switch to build/live/switches.log, stops early if
# build/live/STOP exists, and always ends on the back profile (kooldots-niri).
set -uo pipefail
here="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
back="${BACK:-kooldots-niri}"
wait_s="${WAIT:-12}"
log="$here/build/live/switches.log"
mkdir -p "$here/build/live"
active() { python3 -c 'import json,os; print(json.load(open(os.path.expanduser("~/.config/shell-hub/state.json"))).get("active",""))'; }
finish() {
  if [ "$(active)" != "$back" ]; then
    echo "$(date '+%F %T') not on $back at the end: switching back" >> "$log"
    "$here/bin/shell-hub" switch "$back" >> "$log" 2>&1
  fi
  echo "$(date '+%F %T') batch end, active: $(active)" >> "$log"
}
trap finish EXIT
echo "$(date '+%F %T') batch start: $*" >> "$log"
for id in "$@"; do
  if [ -e "$here/build/live/STOP" ]; then
    echo "$(date '+%F %T') STOP file found, stopping before $id" >> "$log"
    break
  fi
  echo "$(date '+%F %T') switch kooldots-niri -> $id" >> "$log"
  "$here/tools/live-test.sh" "$id" "$wait_s" "$back" > /dev/null 2>&1
  echo "$(date '+%F %T') back from $id, active: $(active)" >> "$log"
done
