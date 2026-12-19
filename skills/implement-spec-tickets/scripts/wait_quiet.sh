#!/bin/bash
# Wait until the machine is quiet enough for a snapshot render. Usage: wait_quiet.sh [seconds, default 540]
#   QUIET  the 1-minute load average is at or below the limit; returns 0 (at once when it already is)
#   BUSY   still above the limit after <seconds>; returns 3: render anyway and note the load
# The limit is the number of cores; override it with WAIT_QUIET_LOAD. WAIT_QUIET_TICK is the poll interval (default 10 s).
set -uo pipefail
secs=${1:-540}; tick=${WAIT_QUIET_TICK:-10}; waited=0
while :; do
  line=$(python3 -I -c 'import os,sys
limit = float(sys.argv[1] or os.cpu_count() or 1)
load = os.getloadavg()[0]
print("QUIET" if load <= limit else "BUSY", f"load={load:.1f} limit={limit:g}")' "${WAIT_QUIET_LOAD:-}") || { echo "cannot read the load average" >&2; exit 2; }
  case "$line" in QUIET*) echo "$line waited=${waited}s"; exit 0 ;; esac
  [ "$waited" -lt "$secs" ] || { echo "$line waited=${waited}s"; exit 3; }
  sleep "$tick"; waited=$((waited + tick))
done
