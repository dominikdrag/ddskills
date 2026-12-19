#!/bin/bash
# The main loop's per-ticket commit, run from the worktree after the gate passed.
# Usage:
#   commit_ticket.sh <ticket> paths    list the ticket's paths since its base; writes RUN/<ticket>/paths.nul. Read the list.
#   commit_ticket.sh <ticket> commit   stage exactly those paths, check the staged tree against the gated tree,
#                                      commit with RUN/<ticket>/commit-msg.txt, check HEAD's tree, record sha,
#                                      status=committed, baseline.tests (the gate's executed count) and baseline.sha
#                                      (the commit it was measured on) in state.json.
# The base comes from state.json; the gated tree is snapshot_after in the newest of gate-2.json, gate-fix.json, gate.json.
# Before staging, commit runs the repository's commit-msg hook (git hook run, which honours core.hooksPath) on a copy
# of the message and refuses when it rejects it (a subject over 72 characters, say): fix commit-msg.txt, run again.
# Exit codes: 0 ok, 2 usage, 3 refused before committing (index left empty), 4 committed but HEAD's tree differs
# from the staged tree (a hook rewrote files: check, then record by hand), 5 git commit failed, e.g. a hook rejected
# it (index emptied again: fix the cause and run commit again), other: git's own.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
run=$(cd "$here/.." && pwd)
state="$here/state.py"
[ $# -eq 2 ] || { sed -n '2,15p' "$0"; exit 2; }
ticket=$1; mode=$2; t="$run/$ticket"
git rev-parse --show-toplevel >/dev/null 2>&1 || { echo "run this from the worktree" >&2; exit 2; }
cd "$(git rev-parse --show-toplevel)"
"$state" check-worktree "$PWD" >/dev/null || exit 3
base=$("$state" get "$ticket" base) || exit 3
refuse() { echo "REFUSED: $*" >&2; exit 3; }
[ "$(git rev-parse HEAD)" = "$(git rev-parse --verify "$base^{commit}")" ] || refuse "HEAD moved since this ticket started"
# The commit-msg hook on a copy of the message (a hook may rewrite the file it gets).
msg_check() {
  local copy rc=0 out="" hooks
  copy=$(mktemp "${TMPDIR:-/tmp}/commit-msg.XXXXXX")
  cp "$1" "$copy"
  if git hook -h >/dev/null 2>&1 || [ $? -eq 129 ]; then
    out=$(git hook run --ignore-missing commit-msg -- "$copy" 2>&1) || rc=$?
  else
    hooks=$(git rev-parse --git-path hooks)
    if [ -x "$hooks/commit-msg" ]; then out=$("$hooks/commit-msg" "$copy" 2>&1) || rc=$?; fi
  fi
  rm -f "$copy"
  [ $rc -eq 0 ] || { printf '%s\n' "$out" >&2; refuse "the commit-msg hook rejects $1 (exit $rc); fix the message, then run commit again"; }
}
[ -z "$(git diff --cached --name-only)" ] || refuse "the index is not empty; leave it as you found it and look first"

case "$mode" in
  paths)
    mkdir -p "$t"
    { git diff --name-only -z "$base"; git ls-files --others --exclude-standard -z; } > "$t/paths.nul"
    [ -s "$t/paths.nul" ] || refuse "no changes since $base"
    tr '\0' '\n' < "$t/paths.nul"
    echo "-- $(tr -cd '\0' < "$t/paths.nul" | wc -c | tr -d ' ') paths since $base; every one must belong to $ticket, then run: commit_ticket.sh $ticket commit" >&2
    ;;
  commit)
    [ -s "$t/paths.nul" ] || refuse "no $t/paths.nul; run 'commit_ticket.sh $ticket paths' and read the list first"
    [ -s "$t/commit-msg.txt" ] || refuse "no $t/commit-msg.txt"
    msg_check "$t/commit-msg.txt"
    gate=$(ls -t "$t/gate-2.json" "$t/gate-fix.json" "$t/gate.json" 2>/dev/null | head -1 || true)
    [ -n "$gate" ] || refuse "no gate result in $t"
    gated=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("snapshot_after") or "")' "$gate")
    tests=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("executed_tests") or "")' "$gate")
    [ -n "$gated" ] || refuse "$gate has no snapshot_after; compare 'git write-tree' with a fresh snapshot.sh by hand"
    git --literal-pathspecs add --pathspec-from-file="$t/paths.nul" --pathspec-file-nul
    staged=$(git write-tree)
    if [ "$staged" != "$gated" ]; then
      git diff --stat "$gated" "$staged" >&2 || true
      git reset -q
      refuse "the staged tree $staged is not the gated tree $gated ($gate); the tree moved after the gate or the path list is wrong"
    fi
    git diff --cached --stat
    if ! git commit -q -F "$t/commit-msg.txt"; then
      git reset -q
      echo "NOT COMMITTED: git commit failed (a hook rejected it?); the index is empty again. Fix the cause, then run: commit_ticket.sh $ticket commit" >&2
      exit 5
    fi
    sha=$(git rev-parse HEAD)
    if [ "$(git rev-parse 'HEAD^{tree}')" != "$staged" ]; then
      git diff --stat "$staged" 'HEAD^{tree}' >&2 || true
      echo "COMMITTED $sha, but HEAD's tree differs from the staged tree (hook rewrite?). Re-run the affected checks unless it is formatting only; state.json not updated." >&2
      exit 4
    fi
    [ -z "$(git status --porcelain)" ] || { echo "note: the worktree is not clean after the commit (hook rewrites?):" >&2; git status --short >&2; }
    "$state" set "$ticket" sha="$sha" status=committed
    [ -n "$tests" ] && "$state" set run baseline.tests="$tests" baseline.sha="$sha"
    echo "committed $ticket $sha${tests:+ (baseline.tests=$tests)}"
    ;;
  *) sed -n '2,15p' "$0"; exit 2 ;;
esac
