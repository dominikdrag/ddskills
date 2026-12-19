#!/bin/bash
# Recover a ticket run after a restart (new session, reboot, lost main loop). Run it from anywhere:
#   RUN/bin/resume.sh <RUN> <WORKTREE> [--dry-run]
# 1. A running ticket whose closing commit (a commit since its base that names the ticket) is already on the branch
#    is recorded as committed, with its sha and the gate's test count; finish its tracker update and progress note.
#    When the commit's tree is not the gate's snapshot_after (a hook changed it, or someone committed by hand), it
#    warns and records nothing: check the difference, then record the ticket with state.py.
# 2. Re-claims the simulator with the run's recorded label, model and OS (sim_claim.sh) and stores the UDID.
# 3. Stops a stale watchdog of this run and prints the command to re-arm it as a tracked background task.
# 4. Prints the Workflow args for the running ticket (state.py launch, with its recorded resume). Warns when the
#    worktree holds uncommitted changes but the ticket has no recorded resume (the dead launch's partial work).
# 5. Reminds you to take keep-awake again.
# --dry-run changes nothing: no state writes, no claim, no watchdog stop.
# Exit codes: 0 ok, 2 usage or a worktree that differs from run.worktree, other: a failed step.
set -euo pipefail
usage() { sed -n '2,16p' "$0"; exit 2; }
[ $# -ge 2 ] || usage
run=$(cd "$1" && pwd); worktree=$(cd "$2" && pwd); shift 2
dry=0
for a in "$@"; do case "$a" in --dry-run) dry=1 ;; *) usage ;; esac; done
bin="$run/bin"; state=(python3 "$bin/state.py" --state "$run/state.json")
[ -f "$run/state.json" ] || { echo "no state.json in $run" >&2; exit 2; }
say() { printf '%s\n' "$*"; }
do_set() { if [ "$dry" = 1 ]; then say "  (dry run) would set: $*"; else "${state[@]}" set "$@"; fi; }

branch=$("${state[@]}" check-worktree "$worktree")
recorded=$("${state[@]}" get run worktree 2>/dev/null || true)

tickets=$("${state[@]}" show | python3 -c '
import json, sys
d = json.load(sys.stdin)
for name in d.get("order", []) or list(d.get("tickets", {})):
    t = d.get("tickets", {}).get(name) or {}
    print(name, t.get("status", "pending"), t.get("base") or "-")')

say "== 1. running tickets against the branch"
running=()
while read -r name status base; do
  [ -n "$name" ] || continue
  case "$status" in
    running) ;;
    blocked|needs-user|failed) say "  $name is paused ($status): its recorded resume is in state.json"; continue ;;
    *) continue ;;
  esac
  sha=""
  if [ "$base" != "-" ]; then
    pattern="(^|[^A-Za-z0-9_-])$(printf '%s' "$name" | sed 's/[][\.*^$+?(){}|/]/\\&/g')([^A-Za-z0-9_-]|$)"
    sha=$(git -C "$worktree" log --format=%H -E --grep="$pattern" "$base..HEAD" 2>/dev/null | head -1 || true)
  fi
  if [ -n "$sha" ]; then
    gate=$(ls -t "$run/$name/gate-2.json" "$run/$name/gate-fix.json" "$run/$name/gate.json" 2>/dev/null | head -1 || true)
    gated=$([ -n "$gate" ] && python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("snapshot_after") or "")' "$gate" || true)
    tree=$(git -C "$worktree" rev-parse "$sha^{tree}")
    if [ "$tree" != "$gated" ]; then
      if [ -n "$gated" ]; then
        say "  WARNING: $name: commit $sha names the ticket, but its tree $tree is not the gate's snapshot_after $gated ($gate):"
        { git -C "$worktree" diff --stat "$gated" "$tree" 2>/dev/null || true; } | sed 's/^/    /'
      else
        say "  WARNING: $name: commit $sha names the ticket, but no gate result with snapshot_after exists to check its tree against"
      fi
      say "  -> not recorded. A formatting-only difference is fine: state.py set $name sha=$sha status=committed resume=null;"
      say "     otherwise re-run the affected checks first. Then finish its tracker update and progress note."
      continue
    fi
    say "  $name: closing commit $sha is on the branch; recording it as committed"
    do_set "$name" sha="$sha" status=committed resume=null
    tests=$([ -n "$gate" ] && python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("executed_tests") or "")' "$gate" || true)
    [ -n "$tests" ] && do_set run baseline.tests="$tests" baseline.sha="$sha"
    say "  -> finish $name's tracker update and progress note before the next ticket"
  else
    if [ "$base" != "-" ] && [ "$(git -C "$worktree" rev-parse --verify "$base^{commit}")" != "$(git -C "$worktree" rev-parse HEAD)" ]; then
      echo "$name: HEAD moved from $base without a closing commit. Check the branch and ticket before resuming." >&2
      exit 2
    fi
    running+=("$name")
  fi
done <<< "$tickets"
if [ -z "$recorded" ] || ! "${state[@]}" get run branch >/dev/null 2>&1; then
  do_set run worktree="$worktree" branch="$branch"
fi
[ ${#running[@]} -gt 0 ] || say "  no ticket still running"

say "== 2. simulator"
if "${state[@]}" get run claim >/dev/null 2>&1; then
  if [ "$dry" = 1 ]; then
    say "  (dry run) would run: $("$bin/sim_claim.sh" --print-command)"
  else
    out=$("$bin/sim_claim.sh")
    printf '%s\n' "$out" | sed 's/^/  /'
    udid=$(printf '%s\n' "$out" | awk '$1 == "udid" { print $2; exit }')
    [ -n "$udid" ] || { echo "the claim printed no udid" >&2; exit 1; }
    do_set run udid="$udid"
  fi
else
  say "  no run.claim recorded: this run uses no simulator"
fi

say "== 3. watchdog"
pidfile="$run/.watchdog.pid"
if [ -s "$pidfile" ]; then
  old=$(cat "$pidfile")
  if ps -p "$old" -o command= 2>/dev/null | grep -q 'watchdog\.sh'; then
    if [ "$dry" = 1 ]; then say "  (dry run) would stop the stale watchdog $old"; else kill "$old" 2>/dev/null || true; say "  stopped the stale watchdog $old"; fi
  fi
fi
say "  start it as a tracked background task: $bin/watchdog.sh 25 $run $worktree"

say "== 4. Workflow args"
if [ ${#running[@]} -eq 0 ]; then
  say "  nothing to relaunch: take the next ticket whose blockers are done (SKILL.md, Run each ticket)"
else
  dirty=$(git -C "$worktree" status --porcelain 2>/dev/null | head -1 || true)
  for name in "${running[@]}"; do
    run_id=$("${state[@]}" get "$name" run_id 2>/dev/null || true)
    stored=$("${state[@]}" get "$name" resume 2>/dev/null || echo null)
    if [ "$stored" = null ] && [ -n "$dirty" ]; then
      say "  WARNING: the worktree has uncommitted changes and $name has no recorded resume: likely the dead launch's partial work."
      say "  The args below start at implement, which continues from that work. If the dead launch got further, find its last"
      say "  finished stage with $bin/wf_results.py ${run_id:-<its run id>} and launch with --resume '{\"stage\":…}' instead;"
      say "  if the changes are not $name's, stop and look first."
    fi
    if [ "$dry" = 1 ] && [ -z "$recorded" ]; then
      say "  (dry run) would print: state.py launch $name --resume stored (run.worktree is not recorded yet)"
      continue
    fi
    flags=(--resume stored)
    [ "$dry" = 1 ] && flags+=(--dry-run)
    "${state[@]}" launch "$name" "${flags[@]}"
    [ -n "$run_id" ] && say "  if launch $run_id died with the tree unchanged, finish it with resumeFromRunId: '$run_id' instead"
  done
fi

say "== 5. keep-awake"
say "  take keep-awake again: the host's keep-awake tool, or caffeinate -i as a tracked background task"
