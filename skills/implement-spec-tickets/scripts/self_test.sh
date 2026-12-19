#!/bin/bash
# Offline checks for this skill's helpers. Needs bash, git, node and python3; makes no reviewer calls.
# Usage: scripts/self_test.sh
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/implement-spec-tickets-test.XXXXXX")
trap 'rm -rf "$work"' EXIT
fail() { echo "FAIL $*"; exit 1; }

for s in "$here"/*.sh; do bash -n "$s" || fail "shell syntax: $s"; done
echo "PASS shell syntax"

python3 -c 'import json,sys; [json.load(open(p)) for p in sys.argv[1:]]' "$here"/schemas/*.json || fail "schema JSON"
echo "PASS schemas parse"

# The Workflow runtime runs the script body inside an async function; check it the same way.
{ echo "const agent=async()=>({}),parallel=async(t)=>Promise.all(t.map(f=>f())),phase=()=>{},log=()=>{},args={};"
  echo "async function __body(){"; sed 's/^export const meta/const meta/' "$here/ticket-workflow.js"; echo "}"; } > "$work/wf.mjs"
node --check "$work/wf.mjs" || fail "ticket-workflow.js syntax"
{ echo "const agent=async()=>({}),parallel=async(t)=>Promise.all(t.map(f=>f())),phase=()=>{},log=()=>{},args={};"
  echo "async function __body(){"; sed 's/^export const meta/const meta/' "$here/closing-workflow.js"; echo "}"; } > "$work/cl.mjs"
node --check "$work/cl.mjs" || fail "closing-workflow.js syntax"
echo "PASS workflow script syntax"

node "$here/workflow_logic_test.mjs" >"$work/logic.log" 2>&1 || { cat "$work/logic.log"; fail "workflow control flow"; }
echo "PASS workflow control flow ($(grep -c ^PASS "$work/logic.log") cases)"

"$here/bg.sh" "$work/job" -- /bin/sh -c 'echo hello; exit 7' >/dev/null
"$here/wait.sh" "$work/job" 30 | grep -q 'DONE exit=7' || fail "bg.sh/wait.sh exit code"
grep -q hello "$work/job.log" || fail "bg.sh log"
"$here/bg.sh" "$work/slow" -- sleep 30 >/dev/null
"$here/bg.sh" "$work/slow" -- sleep 30 >/dev/null 2>&1 && fail "bg.sh started a second job on a live prefix"
rc=0; "$here/wait.sh" "$work/slow" 5 >/dev/null || rc=$?; [ $rc -eq 3 ] || fail "wait.sh RUNNING code ($rc)"
kill -9 -"$(cat "$work/slow.pid")"; sleep 1
rc=0; "$here/wait.sh" "$work/slow" 5 >/dev/null || rc=$?; [ $rc -eq 4 ] || fail "wait.sh DIED code ($rc)"
echo "PASS bg.sh and wait.sh (exit code, live-prefix guard, RUNNING, DIED)"

WAIT_QUIET_LOAD=100000 "$here/wait_quiet.sh" 5 | grep -q '^QUIET .*waited=0s' || fail "wait_quiet.sh on a quiet machine"
rc=0; out=$(WAIT_QUIET_LOAD=-1 WAIT_QUIET_TICK=1 "$here/wait_quiet.sh" 1) || rc=$?
[ $rc -eq 3 ] && [ "${out#BUSY}" != "$out" ] || fail "wait_quiet.sh on a busy machine ($rc: $out)"
echo "PASS wait_quiet.sh (quiet at once, busy gives up)"

repo="$work/repo"; mkdir -p "$repo"; cd "$repo"
git init -q . && echo a > a.txt && git add a.txt && git -c user.name=t -c user.email=t@example.invalid commit -q --no-verify -m "chore: fixture"
t1=$("$here/snapshot.sh"); echo b > b.txt; t2=$("$here/snapshot.sh")
[ "$(git diff --name-only "$t1" "$t2")" = "b.txt" ] || fail "snapshot.sh misses untracked files"
[ -z "$(git diff --cached --name-only)" ] || fail "snapshot.sh touched the index"
echo "PASS snapshot.sh"

# Stand in for Codex. The smoke fixture must disappear even when the first call fails.
mkdir "$work/fake-bin" "$work/smoke-tmp" "$work/legacy"
original_head=$(git rev-parse HEAD)
cat > "$work/fake-bin/codex" <<'SH'
#!/bin/bash
set -eu
repo=$PWD
while [ $# -gt 0 ]; do
  case "$1" in
    -C) repo=$2; shift ;;
    -o) output=$2; shift ;;
  esac
  shift
done
test -d "$repo/.git"
test -f "$repo/a.txt"
printf '%s\n' "$repo" >> "$SMOKE_PATHS"
[ "${SMOKE_FAIL:-0}" = 0 ] || exit 7
printf '{"type":"thread.started","thread_id":"fixture"}\n'
printf '{"type":"item.completed","item":{"type":"agent_message","text":"read-only"}}\n'
printf '{"argument":"PELICAN"}\n' > "$output"
SH
chmod +x "$work/fake-bin/codex"
smoke() {
  PATH="$work/fake-bin:$PATH" REVIEW_MODEL=fixture TMPDIR="$work/smoke-tmp" SMOKE_PATHS="$work/smoke-paths" \
    "$here/reviewer.sh" smoke "$@"
}
smoke > "$work/smoke.log" || fail "reviewer smoke: $(cat "$work/smoke.log")"
[ "$(grep -c ^PASS "$work/smoke.log")" = 3 ] || fail "smoke missed a reviewer check"
compgen -G "$work/smoke-tmp/reviewer-smoke.*" >/dev/null && fail "smoke leaked a fixture"
smoke "$work/legacy" >/dev/null || fail "legacy smoke"
[ -z "$(ls -A "$work/legacy")" ] || fail "smoke left files in the caller's folder"
touch "$work/legacy/keep"
rc=0; smoke "$work/legacy" >/dev/null 2>&1 || rc=$?
[ $rc -eq 2 ] && [ -f "$work/legacy/keep" ] || fail "smoke accepted a non-empty legacy folder"
rc=0; SMOKE_FAIL=1 smoke "$work/new" >/dev/null 2>&1 || rc=$?
[ $rc -eq 1 ] && [ "$(wc -l < "$work/smoke-paths")" -eq 7 ] || fail "smoke missed the failed reviewer"
while IFS= read -r fixture; do
  [ ! -e "$fixture" ] || fail "smoke leaked $fixture"
done < "$work/smoke-paths"
[ ! -e "$work/new" ] && [ "$(git rev-parse HEAD)" = "$original_head" ] || fail "smoke changed caller"
echo "PASS reviewer smoke (private Git fixture removed on success and failure, caller folders preserved)"

# state.py: its keys match the run-files.md example; typed values; unknown keys and tickets refused; atomic write
python3 -I - "$here/state.py" "$here/../references/run-files.md" <<'PY' || fail "state.py keys differ from run-files.md"
import importlib.util, json, re, sys
spec = importlib.util.spec_from_file_location("state", sys.argv[1]); state = importlib.util.module_from_spec(spec); spec.loader.exec_module(state)
doc = json.loads(re.search(r"## state.json\s+```json\n(.*?)```", open(sys.argv[2]).read(), re.S).group(1).replace("…", ""))
ticket = next(iter(doc["tickets"].values()))
run_keys = {k for k in state.RUN_KEYS if "." not in k}
assert set(ticket) == set(state.TICKET_KEYS), (set(ticket) ^ set(state.TICKET_KEYS))
assert set(doc) - {"tickets"} == run_keys, (set(doc) - {"tickets"}) ^ run_keys
assert {f"baseline.{k}" for k in doc["baseline"]} <= set(state.RUN_KEYS)
assert {f"claim.{k}" for k in doc["claim"]} == {k for k in state.RUN_KEYS if k.startswith("claim.")}
PY
st="$work/state.json"; printf '{"order":["T-1"],"baseline":{"tests":5},"tickets":{"T-1":{"status":"running"}}}\n' > "$st"
"$here/state.py" --state "$st" set T-1 sha=0123456 status=committed roundsDone=2 || fail "state.py set"
[ "$("$here/state.py" --state "$st" get T-1 sha)" = 0123456 ] || fail "state.py keeps a sha as a string"
rc=0; "$here/state.py" --state "$st" set T-1 commit=abc 2>/dev/null || rc=$?; [ $rc -eq 1 ] || fail "state.py accepted an unknown key ($rc)"
rc=0; "$here/state.py" --state "$st" set T-1 status=done 2>/dev/null || rc=$?; [ $rc -eq 2 ] || fail "state.py accepted a bad status ($rc)"
rc=0; "$here/state.py" --state "$st" set T-9 status=pending 2>/dev/null || rc=$?; [ $rc -eq 1 ] || fail "state.py created a ticket without --add ($rc)"
"$here/state.py" --state "$st" set run baseline.tests=7 && [ "$("$here/state.py" --state "$st" get run baseline.tests)" = 7 ] || fail "state.py nested key"
[ "$(ls -A "$work" | grep -c '^\.state\.')" -eq 0 ] || fail "state.py left a temporary file"
echo "PASS state.py (keys match run-files.md, typed values, refusals)"

# state.py launch: Workflow args with the full HEAD commit id, the ticket's flags, pause and simLabel
lw="$work/launch-wt"; mkdir -p "$lw"
git -C "$lw" init -q . && echo x > "$lw/x.txt" && git -C "$lw" add x.txt && git -C "$lw" -c user.name=t -c user.email=t@example.invalid commit -q --no-verify -m "chore: fixture"
head=$(git -C "$lw" rev-parse HEAD)
lst="$work/launch-state.json"
printf '{"worktree":"%s","pause":"never","claim":{"label":"run-sim","model":"iPhone 17","os":"27.0"},"order":["T-1"],"tickets":{"T-1":{"effort":"high","ui":true,"maxRounds":2,"reviewEffort":"medium","status":"pending"}}}\n' "$lw" > "$lst"
"$here/state.py" --state "$lst" launch T-1 --dry-run > "$work/args.json" 2>/dev/null || fail "state.py launch --dry-run"
python3 - "$work/args.json" "$head" "$work" <<'PY' || fail "state.py launch args: $(cat "$work/args.json")"
import json, os, sys
a = json.load(open(sys.argv[1]))
assert a["base"] == sys.argv[2] and len(a["base"]) == 40, a["base"]
assert a["effort"] == "high" and a["ui"] is True and a["copyCheck"] is False and a["maxRounds"] == 2 and a["reviewEffort"] == "medium"
assert a["pause"] == "never" and a["simLabel"] == "run-sim" and a["resume"] is None and os.path.normpath(a["run"]) == os.path.normpath(sys.argv[3]), a
PY
[ "$("$here/state.py" --state "$lst" get T-1 status)" = pending ] || fail "state.py launch --dry-run wrote state"
touch "$lw/unrelated.txt"
rc=0; "$here/state.py" --state "$lst" launch T-1 >/dev/null 2>&1 || rc=$?
[ $rc -eq 2 ] || fail "launch accepted unrelated untracked work"
rm "$lw/unrelated.txt"
git -C "$lw" rev-parse HEAD > "$lw/.git/MERGE_HEAD"
rc=0; "$here/state.py" --state "$lst" launch T-1 >/dev/null 2>&1 || rc=$?
[ $rc -eq 2 ] || fail "launch accepted an unfinished merge"
rm "$lw/.git/MERGE_HEAD"
"$here/state.py" --state "$lst" launch T-1 >/dev/null 2>&1 || fail "state.py launch"
[ "$("$here/state.py" --state "$lst" get T-1 base)" = "$head" ] && [ "$("$here/state.py" --state "$lst" get T-1 status)" = running ] || fail "state.py launch did not record base and status"
branch=$(git -C "$lw" branch --show-current)
[ "$("$here/state.py" --state "$lst" get run branch)" = "$branch" ] || fail "launch did not pin the branch"
git -C "$lw" checkout -qb other-branch
rc=0; "$here/state.py" --state "$lst" launch T-1 >/dev/null 2>&1 || rc=$?
[ $rc -eq 2 ] || fail "launch accepted another branch with the same commit"
git -C "$lw" checkout -q --detach
rc=0; "$here/state.py" --state "$lst" check-worktree "$lw" >/dev/null 2>&1 || rc=$?
[ $rc -eq 2 ] || fail "attached worktree silently detached"
"$here/state.py" --state "$lst" set run branch=HEAD baseline.sha="$head"
"$here/state.py" --state "$lst" launch T-1 --dry-run >/dev/null 2>&1 || fail "explicit detached run"
"$here/state.py" --state "$lst" set run branch="$branch"
git -C "$lw" checkout -q "$branch"
git -C "$lw" -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty --no-verify -m "chore: moved"
"$here/state.py" --state "$lst" set T-1 run_id=wf_first
rc=0; "$here/state.py" --state "$lst" launch T-1 --resume stored >/dev/null 2>&1 || rc=$?
[ $rc -eq 1 ] && [ "$("$here/state.py" --state "$lst" get T-1 run_id)" = wf_first ] || fail "launch lost an interrupted ticket on a changed tip"
"$here/state.py" --state "$lst" set T-1 resume='{"stage":"gate","roundsDone":2}'
rc=0; "$here/state.py" --state "$lst" launch T-1 --resume stored >/dev/null 2>&1 || rc=$?; [ $rc -eq 1 ] || fail "state.py launch resumed on a base that is not HEAD ($rc)"
git -C "$lw" reset -q --hard "$head"
"$here/state.py" --state "$lst" set T-1 base="${head:0:12}"
"$here/state.py" --state "$lst" launch T-1 --resume stored --dry-run 2>/dev/null | python3 -c 'import json,sys; a=json.load(sys.stdin); sys.exit(0 if a["resume"]["stage"] == "gate" and len(a["base"]) == 40 else 1)' || fail "state.py launch --resume stored"
rc=0; "$here/state.py" --state "$lst" launch T-1 --resume 'not json' >/dev/null 2>&1 || rc=$?; [ $rc -eq 2 ] || fail "state.py launch accepted a bad resume ($rc)"
"$here/state.py" --state "$lst" set T-1 base="$head" run_id=wf_old
"$here/state.py" --state "$lst" launch T-1 >/dev/null 2>&1 || fail "state.py launch after a run_id"
rc=0; "$here/state.py" --state "$lst" get T-1 run_id >/dev/null 2>&1 || rc=$?; [ $rc -eq 1 ] || fail "state.py launch kept the previous launch's run_id"
echo "PASS state.py launch (full base sha, flags, pause, simLabel, dry run, resume on its own base only, run_id cleared)"

# sim_claim.sh: re-claims by the recorded label, model and OS; never takes a UDID
mkdir -p "$work/simrun/bin"; cp "$here/state.py" "$here/sim_claim.sh" "$work/simrun/bin/"; cp "$lst" "$work/simrun/state.json"
cmdline=$(SIMULATORS_PY=/fake/simulators.py "$work/simrun/bin/sim_claim.sh" --print-command)
for want in "/fake/simulators.py claim" "--label run-sim" 'iPhone\ 17' "--os 27.0" "--worktree $lw"; do
  case "$cmdline" in *"$want"*) ;; *) fail "sim_claim.sh command lacks '$want': $cmdline" ;; esac
done
echo "PASS sim_claim.sh (label, model, OS and worktree from state.json)"

# wf_results.py: reads a Workflow journal and an output file
wf="$work/wf_fixture"; mkdir -p "$wf"
cat > "$wf/journal.jsonl" <<'JSON'
{"type":"launched"}
{"type":"started","key":"k1","agentId":"a1","label":"T-1 implement","phase":"Implement"}
{"type":"result","key":"k1","agentId":"a1","result":{"status":"done","changed_paths":["a","b"],"notes":"ok"}}
{"type":"started","key":"k2","agentId":"a2","label":"T-1 review-r1","phase":"Review"}
{"type":"failed","key":"k2","agentId":"a2"}
not json
JSON
out=$("$here/wf_results.py" "$wf" 2>/dev/null) || fail "wf_results.py on a folder"
echo "$out" | grep -qF 'T-1 implement [Implement] done: status=done changed_paths[2]' || fail "wf_results.py line: $out"
echo "$out" | grep -qF 'T-1 review-r1 [Review] failed' || fail "wf_results.py failed stage: $out"
[ "$("$here/wf_results.py" "$wf/journal.jsonl" --phase implement --key status 2>/dev/null | tail -1)" = 'T-1 implement [Implement] done: "done"' ] || fail "wf_results.py --phase --key"
"$here/wf_results.py" "$wf" --json 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if len(d) == 2 and d[0]["result"]["status"] == "done" else 1)' || fail "wf_results.py --json"
printf '{"summary":"s","agentCount":3,"logs":[],"result":{"status":"ready","ticket":"T-1"}}\n' > "$work/wf.output"
[ "$("$here/wf_results.py" "$work/wf.output" --key status)" = '"ready"' ] || fail "wf_results.py output file"
rc=0; "$here/wf_results.py" wf_does-not-exist-000 >/dev/null 2>&1 || rc=$?; [ $rc -eq 1 ] || fail "wf_results.py unknown run id ($rc)"
echo "PASS wf_results.py (journal, folder, phase and key filters, output file)"

# commit_ticket.sh: refuses a tree that moved after the gate, commits the gated tree and records it
run="$repo/claude-tmp/run"; mkdir -p "$run/T-1"; cp -R "$here" "$run/bin"
printf 'claude-tmp/\n' > .gitignore; git add .gitignore; git -c user.name=t -c user.email=t@example.invalid commit -q --no-verify -m "chore: ignore run"
printf '{"order":["T-1"],"baseline":{"tests":5},"tickets":{"T-1":{"base":"%s","status":"running"}}}\n' "$(git rev-parse HEAD)" > "$run/state.json"
echo a2 > a.txt; echo c > 'c d.txt'
printf '{"snapshot_after":"%s","executed_tests":9}\n' "$("$here/snapshot.sh")" > "$run/T-1/gate.json"
printf 'feat: fixture ticket\n\nWhy and what.\n' > "$run/T-1/commit-msg.txt"
git reset -q
"$run/bin/commit_ticket.sh" T-1 paths >/dev/null 2>&1 || fail "commit_ticket.sh paths"
echo later >> a.txt
rc=0; "$run/bin/commit_ticket.sh" T-1 commit >/dev/null 2>&1 || rc=$?; [ $rc -eq 3 ] || fail "commit_ticket.sh committed a tree that moved after the gate ($rc)"
[ -z "$(git diff --cached --name-only)" ] || fail "commit_ticket.sh left the index staged after a refusal"
echo a2 > a.txt
mkdir -p "$work/hooks"
printf '#!/bin/sh\n[ "$(head -1 "$1" | wc -c)" -le 73 ] || { echo "subject over 72 characters"; exit 1; }\necho rewritten >> "$1"\n' > "$work/hooks/commit-msg"
chmod +x "$work/hooks/commit-msg"
git config core.hooksPath "$work/hooks"
cp "$run/T-1/commit-msg.txt" "$work/good-msg.txt"
printf 'feat: %s\n\nWhy and what.\n' "$(printf '%080d' 0)" > "$run/T-1/commit-msg.txt"
rc=0; "$run/bin/commit_ticket.sh" T-1 commit >"$work/msg.log" 2>&1 || rc=$?; [ $rc -eq 3 ] || fail "commit_ticket.sh committed a message the commit-msg hook rejects ($rc)"
grep -q 'subject over 72' "$work/msg.log" || fail "commit_ticket.sh hid the hook's message: $(cat "$work/msg.log")"
[ -z "$(git diff --cached --name-only)" ] || fail "commit_ticket.sh staged before the message check"
cp "$work/good-msg.txt" "$run/T-1/commit-msg.txt"
printf '#!/bin/sh\nexit 1\n' > "$work/hooks/pre-commit"; chmod +x "$work/hooks/pre-commit"
rc=0; GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.invalid GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.invalid \
  "$run/bin/commit_ticket.sh" T-1 commit >/dev/null 2>&1 || rc=$?; [ $rc -eq 5 ] || fail "commit_ticket.sh hook rejection exit ($rc)"
[ -z "$(git diff --cached --name-only)" ] || fail "commit_ticket.sh left the index staged after a rejected commit"
cmp -s "$work/good-msg.txt" "$run/T-1/commit-msg.txt" || fail "the message check changed commit-msg.txt"
git config --unset core.hooksPath
GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.invalid GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.invalid \
  "$run/bin/commit_ticket.sh" T-1 commit >/dev/null || fail "commit_ticket.sh commit"
[ "$("$run/bin/state.py" get T-1 sha)" = "$(git rev-parse HEAD)" ] && [ "$("$run/bin/state.py" get run baseline.tests)" = 9 ] \
  && [ "$("$run/bin/state.py" get run baseline.sha)" = "$(git rev-parse HEAD)" ] || fail "commit_ticket.sh did not record sha and baseline"
[ -z "$(git status --porcelain)" ] || fail "commit_ticket.sh left changes behind"
echo "PASS commit_ticket.sh (moved tree refused, commit-msg checked first, rejected commit unstaged, gated tree committed and recorded)"

# resume.sh: a running ticket whose closing commit is on the branch is recorded; the next one gets its launch args
run_head=$(git rev-parse HEAD)
"$run/bin/state.py" set T-1 status=running
"$run/bin/state.py" set T-2 --add effort=medium status=running base="$run_head" resume='{"stage":"review","round":2,"roundsDone":1}'
git -c user.name=t -c user.email=t@example.invalid commit -q --amend --no-verify -m "feat: fixture ticket" -m "Closes T-1."
run_head=$(git rev-parse HEAD); "$run/bin/state.py" set T-2 base="$run_head"
"$run/bin/state.py" set T-3 --add effort=medium status=running base="$run_head" run_id=wf_dead
cp "$run/T-1/gate.json" "$work/gate.json"
printf '{"snapshot_after":"%s","executed_tests":9}\n' "$(git rev-parse "HEAD~1^{tree}")" > "$run/T-1/gate.json"
"$run/bin/resume.sh" "$run" "$repo" --dry-run > "$work/resume-mismatch.log" 2>&1 || fail "resume.sh --dry-run (tree mismatch): $(cat "$work/resume-mismatch.log")"
grep -q "WARNING: T-1: commit $run_head names the ticket, but its tree" "$work/resume-mismatch.log" && grep -q 'not recorded' "$work/resume-mismatch.log" \
  && ! grep -q 'T-1: closing commit' "$work/resume-mismatch.log" || fail "resume.sh recorded a commit whose tree is not the gated one: $(cat "$work/resume-mismatch.log")"
cp "$work/gate.json" "$run/T-1/gate.json"
echo wip > wip.txt
"$run/bin/resume.sh" "$run" "$repo" --dry-run > "$work/resume-dry.log" 2>&1 || fail "resume.sh --dry-run: $(cat "$work/resume-dry.log")"
grep -q "T-1: closing commit $run_head" "$work/resume-dry.log" || fail "resume.sh missed the closing commit: $(cat "$work/resume-dry.log")"
[ "$("$run/bin/state.py" get T-1 status)" = running ] && [ "$("$run/bin/state.py" get run worktree 2>/dev/null || echo unset)" = unset ] || fail "resume.sh --dry-run wrote state"
"$run/bin/resume.sh" "$run" "$repo" > "$work/resume.log" 2>&1 || fail "resume.sh: $(cat "$work/resume.log")"
[ "$("$run/bin/state.py" get T-1 status)" = committed ] && [ "$("$run/bin/state.py" get T-1 sha)" = "$run_head" ] \
  && [ "$("$run/bin/state.py" get run baseline.sha)" = "$run_head" ] || fail "resume.sh did not record T-1"
grep -q '"stage": "review"' "$work/resume.log" && grep -q "\"base\": \"$run_head\"" "$work/resume.log" || fail "resume.sh launch args for T-2: $(cat "$work/resume.log")"
grep -q 'watchdog.sh 25' "$work/resume.log" && grep -q 'keep-awake' "$work/resume.log" || fail "resume.sh reminders"
grep -q 'uncommitted changes and T-3 has no recorded resume' "$work/resume.log" && grep -q 'wf_results.py wf_dead' "$work/resume.log" \
  && ! grep -q 'T-2 has no recorded resume' "$work/resume.log" || fail "resume.sh partial-work warning: $(cat "$work/resume.log")"
rm -f wip.txt
rc=0; "$run/bin/resume.sh" "$run" "$work" >/dev/null 2>&1 || rc=$?; [ $rc -eq 2 ] || fail "resume.sh accepted another worktree ($rc)"
echo "PASS resume.sh (closing commit recorded, tree mismatch warned, dry run writes nothing, launch args, partial-work warning, reminders, worktree check)"

cp "$run/state.json" "$work/before-mismatch.json"
original_branch=$(git branch --show-current)
git checkout -qb wrong-branch
rc=0; "$run/bin/resume.sh" "$run" "$repo" >/dev/null 2>&1 || rc=$?
[ $rc -eq 2 ] || fail "resume accepted a changed branch"
cmp -s "$work/before-mismatch.json" "$run/state.json" || fail "resume changed state on mismatch"
rc=0; "$run/bin/commit_ticket.sh" T-2 paths >/dev/null 2>&1 || rc=$?
[ $rc -eq 3 ] && [ ! -e "$run/T-2/paths.nul" ] || fail "commit helper used the wrong checkout"
git checkout -q "$original_branch"
git -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty --no-verify -m "chore: unrelated commit"
rc=0; "$run/bin/resume.sh" "$run" "$repo" >/dev/null 2>&1 || rc=$?
[ $rc -eq 2 ] && cmp -s "$work/before-mismatch.json" "$run/state.json" || fail "resume moved a ticket to an unrelated commit"
printf '{"tickets":{"T-3":{"status":"running","base":"%s"}}}\n' "$run_head" > "$run/state.json"
cp "$run/state.json" "$work/unbound.json"
rc=0; "$run/bin/resume.sh" "$run" "$repo" >/dev/null 2>&1 || rc=$?
[ $rc -eq 2 ] && cmp -s "$work/unbound.json" "$run/state.json" || fail "resume bound a legacy run to the wrong checkout"
echo "PASS run branch guard (resume and commit reject a switch)"

# montage.py: no ImageMagick; long side capped at 7800 px
if command -v sips >/dev/null 2>&1 || python3 -c 'import PIL' 2>/dev/null; then
  python3 -I - "$here" "$work/shots" <<'PY'
import os, sys
sys.path.insert(0, sys.argv[1]); import montage
os.makedirs(sys.argv[2])
for i in range(40):
    montage.write_png(f"{sys.argv[2]}/s{i:02}.png", 120, [bytes([i * 6, 100, 200]) * 120] * 260)
PY
  "$here/montage.py" "$work/m.png" "$work"/shots/*.png --columns 4 --width 600 >/dev/null || fail "montage.py"
  python3 -c 'import struct,sys; w,h=struct.unpack(">II",open(sys.argv[1],"rb").read()[16:24]); sys.exit(0 if max(w,h)<=7800 and min(w,h)>0 else 1)' "$work/m.png" || fail "montage.py long side"
  echo "PASS montage.py (long side at most 7800 px)"
else
  echo "SKIP montage.py (needs macOS sips or Pillow)"
fi

# watchdog.sh: holds STALLED while the probe fails, then reports the outage
probe="$work/probe"
WATCHDOG_TICK=1 WATCHDOG_PROBE_URL="file://$probe" "$here/watchdog.sh" 1 "$work/shots" > "$work/wd.log" &
wd=$!; sleep 4
grep -q STALLED "$work/wd.log" && fail "watchdog.sh reported STALLED while offline"
touch "$probe"; wait $wd
grep -q 'STALLED: .*network was down [0-9]* min' "$work/wd.log" || fail "watchdog.sh outage report: $(cat "$work/wd.log")"
# a new watchdog on the same run stops the earlier one at once, which says so
mkdir -p "$work/wdrun"
WATCHDOG_TICK=30 "$here/watchdog.sh" 5 "$work/wdrun" > "$work/wd1.log" &
wd1=$!; sleep 1
WATCHDOG_TICK=30 "$here/watchdog.sh" 5 "$work/wdrun" > "$work/wd2.log" &
wd2=$!
for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$wd1" 2>/dev/null || break; sleep 0.5; done
kill -0 "$wd1" 2>/dev/null && { kill "$wd1" "$wd2"; fail "watchdog.sh did not stop the earlier watchdog within 5 s"; }
grep -q 'stopped by SIGTERM' "$work/wd1.log" || { kill "$wd2"; fail "watchdog.sh replacement message: $(cat "$work/wd1.log")"; }
[ "$(cat "$work/wdrun/.watchdog.pid")" = "$wd2" ] || { kill "$wd2"; fail "watchdog.sh pid file"; }
kill "$wd2"; wait "$wd2" 2>/dev/null || true
echo "PASS watchdog.sh (waits for the API, reports the outage, a newer one replaces it at once)"
echo "all offline checks passed; run 'reviewer.sh smoke' to check the reviewer model"
