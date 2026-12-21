#!/bin/zsh
# Install (or remove) the 7am morning run on a Mac.
#
#   zsh brain/tools/setup_morning.sh            # schedule it (07:00, or the time it has)
#   zsh brain/tools/setup_morning.sh --at 07:30 # schedule it at another time
#   zsh brain/tools/setup_morning.sh --off      # unschedule it
#
# Make it yours moves the time from the page with --at (autoruns.py), and
# only once mornings are installed: installing stays this deliberate step.
#
# The Windows side has had a one-command installer since the beginning
# (setup_morning.ps1); this is its Mac counterpart, so neither platform
# needs a human to hand-write a launchd agent.
#
# Safe to re-run: it rewrites the agent and reloads it.

set -u
# A pattern that matches nothing is empty, not an error: without this, zsh
# stopped the script at the old-label loop below on every Mac that never had
# an old label (a fresh install), and mornings were never scheduled while
# the script still exited 0. Found 26 Oct 2026.
setopt null_glob
# Where the brain is, derived from this script's own location rather than
# assumed to be ~/life-brain — the folder is often kept in Documents, and a
# hardcoded path fails silently at 1am with nobody watching.
BRAIN_DIR="${0:A:h:h:h}"
cd "$BRAIN_DIR" || exit 1
LABEL="com.lifebrain.morning"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
# The time: --at HH:MM, else whatever the installed agent already says (a
# re-run must not quietly move a 07:30 morning back to 07:00), else 07:00.
AT_H=7; AT_M=0
if [ "${1:-}" = "--at" ]; then
  case "${2:-}" in
    [0-9]:[0-5][0-9]|[01][0-9]:[0-5][0-9]|2[0-3]:[0-5][0-9]) ;;
    *) echo "--at wants a time like 07:30" >&2; exit 2 ;;
  esac
  AT_H=$((10#${2%%:*})); AT_M=$((10#${2##*:}))
else
  # Read before the old labels below are retired: theirs is the time too.
  for HAVE in "$PLIST" "$HOME/Library/LaunchAgents"/com.*.lifebrain-today.plist; do
    [ -f "$HAVE" ] || continue
    H=$(/usr/libexec/PlistBuddy -c "Print :StartCalendarInterval:Hour" "$HAVE" 2>/dev/null)
    M=$(/usr/libexec/PlistBuddy -c "Print :StartCalendarInterval:Minute" "$HAVE" 2>/dev/null)
    [ -n "$H" ] && AT_H=$H; [ -n "$M" ] && AT_M=$M
    break
  done
fi

# Earlier installs used per-person labels ending in lifebrain-today. Retire
# any of them whenever this script runs, or --off leaves the real 7am agent
# running and a re-install schedules the morning twice.
for OLD_PLIST in "$HOME/Library/LaunchAgents"/com.*.lifebrain-today.plist; do
  [ -f "$OLD_PLIST" ] || continue
  launchctl unload "$OLD_PLIST" 2>/dev/null
  rm -f "$OLD_PLIST"
  echo "(retired the old $(basename "$OLD_PLIST" .plist) agent)"
done

if [ "${1:-}" = "--off" ]; then
  launchctl unload "$PLIST" 2>/dev/null
  rm -f "$PLIST"
  echo "Mornings are manual again. Nothing else changed."
  exit 0
fi


# launchd runs this at 07:00 local time. If the Mac is asleep then, it runs
# on the next wake — which usually means when the lid opens. Local time also
# means it follows you across cities.
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<PLISTEOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>/bin/zsh</string>
        <string>$BRAIN_DIR/brain/tools/morning.sh</string>
    </array>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key>
        <integer>$AT_H</integer>
        <key>Minute</key>
        <integer>$AT_M</integer>
    </dict>
    <key>StandardOutPath</key>
    <string>$BRAIN_DIR/brain/.morning-launchd.log</string>
    <key>StandardErrorPath</key>
    <string>$BRAIN_DIR/brain/.morning-launchd.log</string>
</dict>
</plist>
PLISTEOF

launchctl unload "$PLIST" 2>/dev/null
launchctl load "$PLIST" 2>/dev/null

printf -v AT_TXT "%02d:%02d" $AT_H $AT_M
echo "Mornings are on. At $AT_TXT the brain syncs your folders, rebuilds the"
echo "page, and notifies you only if something is genuinely overdue."
echo ""
if python3 -P -c "
import json,sys
try: sys.exit(0 if json.load(open('brain/config.json')).get('ai') in ('low','careful','pro') else 1)
except Exception: sys.exit(1)" 2>/dev/null; then
  echo "You are in careful mode, so the 7am run does only the free parts"
  echo "(sync, rebuild, notify) and spends nothing."
else
  echo "You are in full mode, so the 7am run also writes your daily plan."
fi
