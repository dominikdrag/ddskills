#!/bin/bash
# Re-claim the run's simulator by label and print the claim (udid, destination, expiry).
# Usage: sim_claim.sh [--label <label>] [--print-command]
# Reads run.claim (label, model, os, services) and run.worktree through state.py; never takes a UDID.
# The claim script reuses the claim of the same owner, worktree and label, boots it if needed and refreshes its
# 12-hour expiry; after a session restart (new owner) it creates a fresh simulator, so always use the UDID printed here.
# Passing the recorded model and OS keeps the runtime: a re-claim without --os would pick the newest runtime.
# services: empty (slim), "stock", or simslim categories to keep (e.g. "health").
# The claim script: $SIMULATORS_PY, else manage-apple-simulators under ~/.agents/skills or ~/.claude/skills.
# --print-command prints the claim command instead of running it.
# Exit codes: 0 ok, 2 usage or no claim recorded, other: the claim script's own.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
label=""; print=0
while [ $# -gt 0 ]; do
  case "$1" in
    --label) [ $# -ge 2 ] || { sed -n '2,12p' "$0"; exit 2; }; label=$2; shift 2 ;;
    --print-command) print=1; shift ;;
    *) sed -n '2,12p' "$0"; exit 2 ;;
  esac
done
claim=$("$here/state.py" get run claim 2>/dev/null) || { echo "no run.claim in state.json; claim at setup and record it (SKILL.md, Set up)" >&2; exit 2; }
field() { python3 -c 'import json,sys; v=json.loads(sys.argv[1]).get(sys.argv[2]); print("" if v is None else v)' "$claim" "$1"; }
[ -n "$label" ] || label=$(field label)
[ -n "$label" ] || { echo "run.claim has no label" >&2; exit 2; }
model=$(field model); os=$(field os); services=$(field services)
worktree=$("$here/state.py" get run worktree 2>/dev/null || git rev-parse --show-toplevel)
script=${SIMULATORS_PY:-}
if [ -z "$script" ]; then
  for candidate in "$HOME/.agents/skills/manage-apple-simulators/scripts/simulators.py" \
                   "$HOME/.claude/skills/manage-apple-simulators/scripts/simulators.py"; do
    [ -f "$candidate" ] && { script=$candidate; break; }
  done
fi
[ -n "$script" ] || { echo "manage-apple-simulators not found; set SIMULATORS_PY" >&2; exit 2; }
cmd=(python3 "$script" claim --worktree "$worktree" --label "$label")
[ -n "$model" ] && cmd+=(--model "$model")
[ -n "$os" ] && cmd+=(--os "$os")
case "$services" in
  "") ;;
  stock) cmd+=(--stock) ;;
  *) cmd+=(--keep-services "$services") ;;
esac
if [ "$print" = 1 ]; then printf '%q ' "${cmd[@]}"; echo; exit 0; fi
exec "${cmd[@]}"
