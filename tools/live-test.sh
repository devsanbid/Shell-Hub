#!/usr/bin/env bash
# shell-hub live test: switch to a profile, look at it, switch back.
#
#   tools/live-test.sh <id> [wait-seconds] [back-profile]
#
# Writes build/live/<id>.txt (switch log, status, configerrors, layer
# namespaces, the shell's own output from ~/.config/shell-hub/logs/<id>.log)
# and build/live/<id>.log, build/live/<id>-<mon>.png
# (small screenshot per monitor), then switches back to the back profile
# (default kooldots-niri) and checks that it is healthy again. It also lists
# files changed outside the shell-hub store, windows the shell left open, and
# GNOME settings (dconf) it changed; those are put back after the test.
set -uo pipefail
id="${1:?usage: live-test.sh <id> [wait] [back]}"
wait_s="${2:-10}"
back="${3:-kooldots-niri}"
# The id names files under build/live (written, then removed with rm -f), so
# it must be a plain recipe id, never a path.
case "$id" in
  "" | .* | */* | *[!A-Za-z0-9._-]*) echo "live-test.sh: bad profile id: $id" >&2; exit 2 ;;
esac
here="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
sh="$here/bin/shell-hub"
out="$here/build/live"
mkdir -p "$out"
rep="$out/$id.txt"

since="$(date '+%Y-%m-%d %H:%M:%S')"; t0=$(date +%s)
marker="$out/.t0-$id"; touch "$marker"
dconf dump / > "$out/.dconf-before-$id.ini" 2>/dev/null
PYTHONPATH="$here" python3 -m shellhub.runtime fingerprint > "$out/.fp-before-$id.json" 2>/dev/null
clients_before="$(hyprctl clients -j 2>/dev/null | python3 -c 'import json,sys; print(" ".join(c["address"] for c in json.load(sys.stdin)))')"
{
  echo "# live test $id at $since (wait ${wait_s}s)"
  echo "## switch"
  "$sh" switch "$id" 2>&1
  echo "rc=$?"
} > "$rep"
sleep "$wait_s"
{
  echo "## status"
  "$sh" status 2>&1 | sed -n '/processes/,$p'
  echo "## configerrors"
  hyprctl configerrors 2>&1
  echo "## layers (namespace per monitor)"
  hyprctl layers -j 2>/dev/null | python3 -c '
import json, sys
for mon, d in json.load(sys.stdin).items():
    ns = sorted({l["namespace"] for lv in d["levels"].values() for l in lv})
    print(mon, ns)' 2>&1
  echo "## clients"
  hyprctl clients -j 2>/dev/null | python3 -c '
import json, sys
print(sorted({c["class"] for c in json.load(sys.stdin)}))' 2>&1
  # Hyprland drops the output of what it starts; the switcher sends the
  # profile's start commands to ~/.config/shell-hub/logs/<id>.log.
  slog="$HOME/.config/shell-hub/logs/$id.log"
  cp "$slog" "$out/$id.log" 2>/dev/null
  echo "## shell output: errors and warnings ($out/$id.log, $(wc -l < "$slog" 2>/dev/null || echo 0) lines)"
  grep -aiE 'error|fail|not found|no such|traceback|cannot|could not|missing|unknown|invalid|denied|exception|segfault|abort|warn' "$slog" 2>/dev/null \
    | grep -avE 'pixman|_pixman_log_error|Set a breakpoint' | awk '!seen[$0]++' | head -60
  echo "## shell output: last lines"
  tail -n 15 "$slog" 2>/dev/null | cut -c1-300
} >> "$rep"
# The settings center's preview of this shell (~/.config/shell-hub/previews,
# never in the repo): an empty workspace on the first monitor for a moment,
# so the picture shows the shell and not the windows that are open.
# PREVIEW=0 skips it, PREVIEW_MON=<name> picks the monitor. SHOT_SCALE (default
# 0.3) is the scale of the per-monitor screenshots.
if [ "${PREVIEW:-1}" = 1 ]; then
  pmon="${PREVIEW_MON:-$(hyprctl monitors -j | python3 -c 'import json,sys; print(min(json.load(sys.stdin), key=lambda m: m["id"])["name"])')}"
  pws="$(hyprctl monitors -j | python3 -c 'import json,sys; print(next(m["activeWorkspace"]["id"] for m in json.load(sys.stdin) if m["name"] == sys.argv[1]))' "$pmon")"
  case "$pmon" in *[!A-Za-z0-9-]*|"") pmon="" ;; esac
  case "$pws" in *[!0-9-]*|"") pws="" ;; esac
  if [ -n "$pmon" ] && [ -n "$pws" ]; then
    {
      echo "## preview ($pmon)"
      hyprctl dispatch "hl.dsp.focus({ monitor = \"$pmon\" })"
      hyprctl dispatch 'hl.dsp.focus({ workspace = "emptym" })'
      sleep 2
      # a shell can move the screen at start (ArchEclipse's welcome tour
      # jumps to workspace 1): go back to an empty one before the picture
      for _ in 1 2 3; do
        busy="$(python3 -c '
import json, subprocess, sys
def j(what): return json.loads(subprocess.run(["hyprctl", what, "-j"], capture_output=True, text=True).stdout)
ws = next(m["activeWorkspace"]["id"] for m in j("monitors") if m["name"] == sys.argv[1])
print(sum(1 for c in j("clients") if c["workspace"]["id"] == ws))' "$pmon" 2>&1)"
        [ "$busy" = 0 ] && break
        echo "preview: $busy window(s) on the screen, going to an empty workspace again"
        hyprctl dispatch 'hl.dsp.focus({ workspace = "emptym" })'
        sleep 2
      done
      python3 "$here/tools/make_previews.py" capture "$id" "$pmon"
      hyprctl dispatch "hl.dsp.focus({ workspace = $pws })"
    } >> "$rep" 2>&1
    sleep 1
  fi
fi
for mon in $(hyprctl monitors -j | python3 -c 'import json,sys; print(" ".join(m["name"] for m in json.load(sys.stdin)))'); do
  grim -s "${SHOT_SCALE:-0.3}" -o "$mon" "$out/$id-$mon.png" 2>/dev/null
done

# A shell that locks the screen (at start, or a bind) can't be switched away
# from: stopping its lock client leaves Hyprland locked with no way to unlock
# but a TTY login, so the switcher refuses while locked. Wait for an unlock
# (LOCK_WAIT seconds); if it stays locked, stop the batch and leave it be.
locked() { hyprctl -j locked 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin).get("locked", False))' 2>/dev/null; }
if [ "$(locked)" = "True" ]; then
  lock_wait="${LOCK_WAIT:-600}"
  echo "## LOCKED: the session was locked during the test (waited up to ${lock_wait}s for an unlock)" >> "$rep"
  end=$(( $(date +%s) + lock_wait ))
  while [ "$(locked)" = "True" ] && [ "$(date +%s)" -lt "$end" ]; do sleep 2; done
  if [ "$(locked)" = "True" ]; then
    echo "still locked: not switching back, batch stopped (build/live/STOP)" >> "$rep"
    touch "$out/STOP"
    rm -f "$marker" "$out/.dconf-before-$id.ini" "$out/.fp-before-$id.json"
    exit 3
  fi
  echo "unlocked at $(date '+%T')" >> "$rep"
fi

# back home
t1=$(date +%s)
{
  echo "## switch back to $back"
  "$sh" switch "$back" 2>&1 | tail -3
} >> "$rep"
sleep 5
{
  echo "## back: configerrors"
  hyprctl configerrors 2>&1
  echo "## back: status"
  "$sh" status 2>&1 | sed -n '/processes/,/^$/p'
  echo "## leftovers: processes started during the test that are still running"
  now=$(date +%s)
  a=$(( now - t0 )); b=$(( now - t1 ))
  # Only processes whose closest ancestor older than the test is Hyprland, the
  # systemd user manager or init: what the shell (or a bind) started. Children
  # of programs that were already running (a browser's tabs, a build in a
  # terminal) are not the shell's.
  ps -u "$(id -u)" -o etimes=,pid=,ppid=,comm=,args= | python3 -c '
import sys
a, b = int(sys.argv[1]), int(sys.argv[2])
procs = {}
for line in sys.stdin:
    f = line.split(None, 4)
    if len(f) < 4:
        continue
    procs[int(f[1])] = (int(f[0]), int(f[2]), f[3], f[4].rstrip("\n") if len(f) > 4 else "")
SESSION = {"Hyprland", "systemd", "init"}
def root_ok(pid):
    seen = set()
    while pid in procs and pid not in seen:
        seen.add(pid)
        et, ppid, comm, _ = procs[pid]
        if et > a:                     # existed before the test
            return comm in SESSION
        pid = ppid
    return pid in (0, 1)               # parent not ours (init, or another user)
skip = ("journalctl", "grim", "ps -u", "hyprctl", "sleep", "live-test", "python3 -c", "claude", "awk")
for pid, (et, ppid, comm, args) in sorted(procs.items(), key=lambda x: -x[1][0]):
    if b < et <= a and root_ok(ppid) and not any(x in args for x in skip):
        print(f"{et:7d} {pid:7d} {args[:200]}")
' "$a" "$b" | head -30
  # Restarted after the switch back (a systemd unit with Restart=) slips past
  # the check above: anything still matching the tested profile's own stop
  # patterns is left over, whenever it started. Patterns the back profile
  # shares and its fallback daemons are its own, not leftovers.
  echo "## leftovers: the tested profile's processes still running"
  PYTHONPATH="$here" python3 - "$id" "$back" <<'PY'
import sys
from shellhub import procs, switch
from shellhub.recipe import load
t, b = load(sys.argv[1]), load(sys.argv[2])
fb = switch.fallbacks()
fbpats = [fb[d]["match"] for d in switch.read_state().get("fallbacks", {}) if d in fb]
tab = procs.table()
# the back profile's own processes and its fallbacks (and what they started)
mine = [p for ps in procs.find(list(b.stop) + fbpats, tab).values() for p in ps]
theirs = set(procs.with_descendants(mine, tab, set()))
for pat, pids in procs.find(list(t.stop), tab).items():
    for pid in pids:
        if pid not in theirs:
            print(f"{pid:7d} /{pat}/ {' '.join(tab[pid].argv)[:160]}")
PY
} >> "$rep"
{
  echo "## windows opened during the test and still open"
  hyprctl clients -j 2>/dev/null | python3 -c '
import json, sys
before = set(sys.argv[1].split())
for c in json.load(sys.stdin):
    if c["address"] not in before:
        print(c["address"], c["pid"], c["class"], repr(c["title"][:60]), c["workspace"].get("name"))' "$clients_before"
  echo "## files changed outside the store (~/.config, ~/.local/share, ~/.local/bin)"
  find "$HOME/.config" "$HOME/.local/share" "$HOME/.local/bin" -newer "$marker" -type f \
      -not -path "$HOME/.config/shell-hub/*" -not -path "$HOME/.config/mozilla/*" -not -path "$HOME/.config/Electron/*" \
      -not -path "$HOME/.config/obsidian/*" -not -path "$HOME/.local/share/Trash/*" -not -path "*/.git/*" \
      -not -path "$HOME/.local/share/zed/*" -not -path "$HOME/.local/share/flatpak/*" -not -name 'recently-used.xbel*' \
      2>/dev/null | head -60
  echo "## listed runtime files not back to how they were (data/runtime_files.toml)"
  PYTHONPATH="$here" python3 -m shellhub.runtime fingerprint > "$out/.fp-after-$id.json" 2>/dev/null
  python3 - "$out/.fp-before-$id.json" "$out/.fp-after-$id.json" <<'PY'
import json, sys
a, b = (json.load(open(f)) for f in sys.argv[1:3])
for k in sorted(set(a) | set(b)):
    if a.get(k) != b.get(k):
        print(f"{k}: {a.get(k)} -> {b.get(k)}")
PY
  echo "## dconf keys changed (put back)"
  dconf dump / > "$out/.dconf-after-$id.ini" 2>/dev/null
  python3 - "$out/.dconf-before-$id.ini" "$out/.dconf-after-$id.ini" <<'PY'
import configparser, subprocess, sys
def load(f):
    c = configparser.ConfigParser(interpolation=None, strict=False)
    c.optionxform = str
    c.read(f)
    return {(s, k): v for s in c.sections() for k, v in c[s].items()}
a, b = load(sys.argv[1]), load(sys.argv[2])
for key in sorted(set(a) | set(b)):
    if a.get(key) != b.get(key):
        path = "/" + key[0].strip("/") + "/" + key[1]
        print(f"{path}: {b.get(key)} (was {a.get(key)})")
        if key in a:
            subprocess.run(["dconf", "write", path, a[key]])
        else:
            subprocess.run(["dconf", "reset", path])
PY
} >> "$rep"
rm -f "$marker" "$out/.dconf-before-$id.ini" "$out/.dconf-after-$id.ini" "$out/.fp-before-$id.json" "$out/.fp-after-$id.json"
echo "$rep"
