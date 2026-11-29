#!/bin/bash
# Stall watchdog for the main loop, run as a tracked background task.
# Usage: watchdog.sh <minutes> <dir> [dir...]
# Exits with "STALLED" once no file under the given folders changed for <minutes> minutes, but only when the API
# answers: while https://api.anthropic.com is unreachable it keeps waiting (a wake-up would die on the same error),
# then says how long the network was down. A file change while it waits counts as progress.
# Testing knobs: WATCHDOG_TICK (seconds per minute, default 60), WATCHDOG_PROBE_URL (default the API).
set -uo pipefail
minutes=$1; shift
[ $# -ge 1 ] || { echo "usage: watchdog.sh <minutes> <dir> [dir...]" >&2; exit 2; }
tick=${WATCHDOG_TICK:-60}
probe=${WATCHDOG_PROBE_URL:-https://api.anthropic.com}
marker=$(mktemp "${TMPDIR:-/tmp}/watchdog.XXXXXX")
trap 'rm -f "$marker"' EXIT
changed() { [ -n "$(find "$@" -type f -newer "$marker" -not -path '*/.git/*' -print -quit 2>/dev/null)" ]; }
online() { curl -s -o /dev/null --max-time 10 "$probe"; }
idle=0
while true; do
  sleep "$tick"
  if changed "$@"; then
    touch "$marker"; idle=0
  else
    idle=$((idle + 1))
  fi
  if [ "$idle" -ge "$minutes" ]; then
    down=0
    until online; do
      sleep "$tick"; down=$((down + 1))
      if changed "$@"; then touch "$marker"; idle=0; break; fi
    done
    [ "$idle" -eq 0 ] && continue
    if [ "$down" -gt 0 ]; then
      echo "STALLED: nothing under $* changed for $minutes minutes (network was down $down min)"
    else
      echo "STALLED: nothing under $* changed for $minutes minutes"
    fi
    exit 0
  fi
done
