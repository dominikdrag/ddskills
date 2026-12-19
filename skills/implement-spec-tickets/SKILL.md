---
name: implement-spec-tickets
description: >-
  Implement an approved spec's dependency-ordered tickets in Claude Code: one Workflow per ticket (implement, verify, up to three
  cross-model review rounds negotiated by a Claude agent, gate), commits and tracker updates by the main session, progress notes,
  resumable run state and an optional run that never stops for product questions but logs every decision. Use when a spec with several
  tickets is ready to build, or to resume such a run.
---

# Implement Spec Tickets

Drive a ticket set from its first unblocked ticket to a hand-back, one ticket at a time. You are the **main loop**: the only writer of git
history and the issue tracker, and the only one who talks to the user. Every ticket runs as one Workflow of `scripts/ticket-workflow.js`
with arguments you compute from the run state, so the run is **dynamic**: each launch reflects what the previous ticket left behind. Load
the `workflow-authoring` skill before the first launch. [references/lessons.md](references/lessons.md) gives the evidence behind each rule.

## Run state

`RUN` is a folder that survives reboots, compaction and worktree removal: `~/Dev/Reports/<repo>/<YYYY-MM-DD>-<run-name>/`, never a
session scratchpad, `/tmp` or a folder inside the worktree. Keep logs and reviewed montages in `RUN`. Put disposable renders and traces in
`~/Dev/tmp/<repo>/<run-name>/`; avoid Git fixtures there because they prevent task expiry. Keep build caches in the checkout.
Never cite disposable output from a tracked file. The run layout, `state.json` and `ticket.md` are in
[references/run-files.md](references/run-files.md). `state.json` is the **source of truth**:

- Before any status claim, and after any compaction or restart, re-read it with `decisions.md`, `for-user.md` and the tracker's human-only
  tickets.
- Change it only through `RUN/bin/state.py get|set <ticket|run> key=value…`, which checks keys and types against run-files.md and
  writes atomically; never edit it inline.
- Before proposing a proof, or asking the user to do a manual step, search `decisions.md` and the ticket's `answers.md` for it. A route
  recorded as failed or dropped stays dropped unless the user reopens it.
- After a restart (new session, reboot, a main loop that lost its place), run `RUN/bin/resume.sh RUN <worktree>`, then relaunch with the
  args it prints. It records as committed a running ticket whose closing commit is already on the branch (finish its tracker update and
  progress note rather than launching it again), re-claims the simulator, stops a stale watchdog, prints the Workflow args for the running
  ticket and reminds you to take keep-awake again. Start the watchdog it names as a tracked background task.
  A run set up before these helpers existed lacks `resume.sh`, `sim_claim.sh` and `wf_results.py` in `RUN/bin` and `run.worktree` and
  `run.claim` in `state.json`: copy the skill's current `scripts/` into `RUN/bin` (from the skill, as below), run
  `state.py set run worktree=<path>`, and record `run.claim` (section 3, step 2) when the run uses a simulator, then run `resume.sh`.
- Copy run files (`bin/`, the references) from the skill, never from an earlier run; port an earlier run's fix to the skill first.
- Read Workflow stage results with `RUN/bin/wf_results.py <workflow-run-id>` (`--phase`, `--key`, `--json`), not inline parsers of
  `journal.jsonl`. A Workflow output file is `{summary, agentCount, logs, result}`; the compact result is under `result`.
- Measure a run with `python3 RUN/bin/measure_run.py RUN [ticket…] [--json out]` (time, renders, builds, sleeps and tokens per stage);
  compare tickets before and after a rule change.

## 1. Pin the run

Run `git worktree list --porcelain` first. Reuse the clean checkout already dedicated to this branch when available. Create one
worktree only when isolation requires it. Use this checkout and one checkout-local build cache across tickets, retries and restarts.
Concurrent runs need separate checkouts and caches. Read outside inputs by absolute path or commit them with the user's approval.
After a move, verify the run's branch, tip, local changes and cache path before explicitly rebinding with
`state.py set run worktree=<absolute-path> branch=<branch>`. Update `REVIEW_CWD` and the paths in `project.md` together.

Read the spec and every ticket with its blocker relations, the repository's agent, testing and review-budget rules, and the documents the
spec names. Write:

- `RUN/project.md`: the exact commands for generation, focused tests, the full suite, the build-cache path, format and lint, the absolute
  folder of the design boards, and the montage command (`python3 RUN/bin/montage.py <out.png> <png>…`, unless the project has its own), plus
  the architecture rules agents follow. Write it fresh from the repository's current rules, never copied from an earlier run. When the
  project has them, add a build-only command for the full suite (compiles every test target, runs none), snapshot record and compare,
  category/scenario filters for focused iteration, the option to keep generated images for explicit review, the known flaky snapshots,
  the stop-app step before any render, string and localization checks, and the simulator:
  "run `RUN/bin/sim_claim.sh` and use the UDID it prints; the last one seen is `RUN/bin/state.py get run udid`". Never write a literal
  UDID in `project.md` or a run-local script. For an app, also write these two rules: every build names the claimed simulator as its
  destination, so it reuses the tests' build cache; and a script that drives the app reruns only after a code change it is meant to check,
  runs only the steps added since, and covers each configuration once per code change. Agents read this file, not the repository's rule
  files. Include `tools/dev/lint-compare --base <commit> --evidence <stage-log-folder>` where available. Otherwise identify
  the minimal source, configuration and baseline files for the comparison. Never unpack the whole checkout to lint a few files.
- `RUN/decisions.md`: settled answers, the stop-and-ask list (areas where agents return a question instead of choosing), the review settings
  (round limit, auto-fix scope) and any explicit user override of the repository's review budget.
- `RUN/reviewer.env`: `REVIEW_MODEL`, `REVIEW_EFFORT` and `REVIEW_CWD` (the worktree).
- `RUN/state.json`: ticket order, human-only tickets, `worktree`, `branch` (`HEAD` for detached checkouts), and per ticket:
  - effort: `medium` for a clear, contained ticket; `high` for schema, persistence, concurrency, notifications, privacy or cross-module work;
  - the `ui`, `copyCheck` and `fullSnapshots` flags;
  - `maxRounds` and `reviewEffort` once the run profile is chosen (section 2).

Done when every ticket has an order slot, an effort and its flags, and every open question is listed.

## 2. Ask once, up front

Put every open question to the user in one bundle: up to four per `AskUserQuestion` call, your recommendation first, each answerable without
the transcript. The first is ONE question on the **run profile**, with this profile recommended:

- `pause: never`: tickets never stop for product, design or review questions; agents and the negotiator decide (the best user experience
  first, then maintainability, then performance; when options are close, keep stored data and scheduled behaviour unchanged) and log every
  decision in `RUN/decision-log.md`, which the hand-back shows whole. The alternative is `pause: ask`: such questions pause the ticket.
- review depth by ticket class: screen-only tickets `maxRounds` 2 at `reviewEffort` medium; data, logic and server tickets 3 at high;
- stages before the gate run focused tests, filter any needed diagnostic renders and record changed screens once; the gate runs the full suite and the
  snapshot compare once per ticket;
- closely linked tickets may share one workflow and one commit, logged in `decision-log.md`.

In both modes, push, merge, writes to external systems, changes that lose stored data or change privacy, and paid calls wait for the user.
Record the answer with `state.py set run pause=…` and per-ticket `maxRounds` and `reviewEffort`, and in `decisions.md`. Then cover:

- the reviewer model and effort, unless the user already named them;
- whatever the tickets leave open;
- files the tickets depend on that live outside the worktree;
- the auto-fix scope;
- when tracker tickets count as done;
- how to handle drift on the target branch.

Write the answers to `decisions.md`. Questions that arise mid-run follow the same rule: ask in this session, never through another session.
With `pause: never`, only hard stops (the list above) are asked mid-run; decide everything else as the profile says and log it.

## 3. Set up

1. Copy the skill's `scripts/` to `RUN/bin/` and `references/review-negotiation.md` to `RUN/`, from the skill, never from an earlier run.
   Create `RUN/decision-log.md` with a one-line header. These copies are frozen for the run: a later skill update reaches only runs set up
   after it, unless you deliberately copy it into this run between tickets.
2. Bootstrap the build tooling. When the project tests on a simulator, claim one for the whole run with one label and the pinned model and
   OS, keeping any extra services a ticket needs (such as Health). Record the claim with
   `state.py set run claim='{"label":…,"model":…,"os":…,"services":…}' udid=…`. Every workflow stage then re-claims by that label with
   `RUN/bin/sim_claim.sh`, which refreshes the 12-hour expiry, and uses the UDID it prints.
3. Run a **baseline**: the full suite, plus a snapshot compare when the project has snapshots. Record executed-test counts, the
   commit (`baseline.sha`) and durations in `state.json`. Keep full comparisons for all required gates. Only if a full compare takes
   over ten minutes and the project permits it, name a separate gate filter in `project.md` and set `fullSnapshots` on every few tickets.
   The closing run always compares in full.
4. Keep the computer awake for the run: the host's keep-awake tool, or `caffeinate -i` as a tracked background task.
5. Start `RUN/bin/watchdog.sh 25 RUN <source folders>` as a tracked background task (a new one stops the earlier one). It exits when
   nothing changed for 25 minutes, but only once the API answers again, and then says how long the network was down; when it fires, find
   the stalled stage, then re-arm it. An earlier watchdog that ends with "stopped by SIGTERM" right after a re-arm was replaced: no stall,
   nothing to do.
6. Smoke tests:
   - `RUN/bin/reviewer.sh smoke` creates and removes its own repository. It must print three PASS lines (schema output, thread memory, read-only in
     force). Every review depends on them.
   - A one-agent Workflow dry run whose agent reports its model id must show the model you pass.
7. Comment on the spec issue that the run started, with the branch and base commit.

Done when the baseline counts are in `state.json` and both smoke tests passed.

## 4. Run each ticket

Take the next ticket whose blockers are done in `state.json`: committed (even when the tracker's done step waits for a merge), or, for a
human-only blocker, recorded as completed once the user confirms it. Human-only tickets themselves wait for the user.

1. Write `RUN/<ticket>/ticket.md` and set the ticket In Progress.
2. `RUN/bin/state.py launch <ticket>` prints the Workflow args (with `--resume '<json>'` for a relaunch): `base` is the full commit id of
   `HEAD`, never a short or padded one, plus the ticket's flags, `pause` and `simLabel`. It records `base` and `status: running`. Re-arm the
   watchdog and launch `Workflow({scriptPath: 'RUN/bin/ticket-workflow.js', args})`. The script's header documents `args`. Record the
   Workflow run id at once with `state.py set <ticket> run_id=wf_…` (`launch` clears the previous one); `resume.sh` needs it.
3. Read the compact result and act on its `status`. The evidence for notes and comments always comes from the stage files in
   `RUN/<ticket>/`, never only from the compact result: montage and device-only list from `verify.json` (or `verify-fix.json`), rounds from
   `rounds/`, gate evidence from `gate.json`, `gate-fix.json` and `gate-2.json`, questions from every stage file. A `copyCheck` ticket with
   no `copy.json` gets "copy check did not run" in its progress note.

| status | You do |
| --- | --- |
| `ready` | Commit, update the tracker and `state.json`, append the result's non-blocking questions, `open_p3`, `open_decided` and `unreviewed_fixes` (marked unreviewed) to `for-user.md`, file each `follow_ups` entry as its own ticket after this one, send the progress note, continue. Questions marked `undecided` (an agent would not decide): with `pause: never`, decide them yourself, log them, and fix in a follow-up launch if needed. |
| `blocked` | With `pause: ask`: ask the user now, recommendation first; write the answer as **Answers** below says; relaunch with `resume` set to the returned value. With `pause: never` only a hard stop returns here: ask the user about it the same way. |
| `needs-user` | Only with `pause: ask`: the review limit was reached. Show every `open` item and every `unreviewed_fixes` entry (review fixes by id; gate fixes as `G1`, `G2` from `gate-fix.json`, with `production_changes`), each with both positions and your recommendation, in plain words. When two or more items touch the same rule, send the change map (`change_maps`) instead of asking item by item. An answer that adds behaviour the acceptance criteria don't ask for (a fix for an older bug included) becomes a follow-up ticket, not part of this one, unless the user says so. Write each answer by id as **Answers** below says. Relaunch with the returned `resume`. |
| `failed` | Checks still fail after one fix. Diagnose from the logs in `RUN/<ticket>/logs/`. Write the diagnosis as **Answers** below says, then relaunch with the returned `resume`. With `pause: ask`, ask the user when the fix needs a product decision, or after a second `failed` at the same stage. With `pause: never`, decide and log in `decision-log.md` instead: after a second `failed` at the same stage, write a fresh diagnosis and relaunch once more with a narrower fix, or, when that fails too, save its uncommitted work as a patch under `RUN/<ticket>/`, reset the tree to its base, mark it `skipped` and go on with tickets that don't depend on it (none left: hand back); ask only when the fix needs a hard-stop step. |
| `low-count` | Every gate check passed, but fewer tests ran than the baseline less the tests removed on purpose (`gate` has the numbers). Find the missing tests with `git diff <baseline.sha>` and the gate's log, and write what you found in `RUN/<ticket>/answers.md`. Removed on purpose: correct the baseline with `state.py set run baseline.tests=… baseline.sha=…`; then, with `production_changes` empty, go on as for `ready` without a relaunch, otherwise relaunch with the returned `resume` so those changes get their review. Tests that exist but did not run: a real failure; relaunch with `resume` at stage `gate-fix`. |
| `infra` or `budget` | Relaunch with the returned `resume`. After two `infra` results in a row, find the cause first. |

**Answers**: an answer or diagnosis that settles only this ticket's items goes to `RUN/<ticket>/answers.md`, which every stage of the
ticket reads. That covers review answers, a failed stage's diagnosis and a changed test baseline: never write those in `decisions.md`.
An answer that also binds other tickets (an accepted risk, "do not change X", a follow-up, a scope or order rule, a setting)
goes to `decisions.md` as one line that names the ticket and points to its `answers.md`. Every stage reads `decisions.md`, so one-ticket
answers stay out of it.

Whatever the status, file the result's `follow_ups` (and keep its `change_maps`) now: a paused ticket's relaunch does not return them
again.

The returned `resume` carries the stage, the round and `roundsDone`; pass it back unchanged through `state.py launch <ticket> --resume
'<json>'`. Relaunch as a fresh Workflow. Use `resumeFromRunId` only to finish a launch that died with the tree unchanged. A paused ticket
holds the chain, because later tickets build on it in the same checkout; a ticket with no changes yet may be skipped and taken up later.

Closely linked tickets may share one launch when the profile allows it: launch under the first ticket's id with both tickets' criteria in
its `ticket.md`, close both in one commit, record the second ticket with `state.py set <second> status=committed sha=<sha>`, and log the
grouping in `decision-log.md`.

**Commit**, once per ticket, after the gate, with `RUN/bin/commit_ticket.sh` from the worktree:

1. Write `RUN/<ticket>/commit-msg.txt` in the repository's message format, with a body saying why and what, and the line that closes the
   ticket (it names the ticket id; `resume.sh` finds commits by it).
2. `commit_ticket.sh <ticket> paths` lists the paths changed since `base` (tracked and untracked). Read the list: everything on it must
   belong to this ticket.
3. `commit_ticket.sh <ticket> commit` checks that the index is empty, runs the repository's commit-msg hook on the message (exit 3 with
   the hook's words when it rejects it: fix the message, run again), stages exactly those paths, refuses (index emptied again) when the
   staged tree is not the gate's `snapshot_after`, commits, compares `HEAD^{tree}` with the staged tree, and records `sha`,
   `status: committed` and the gate's test count as `baseline.tests` with the commit as
   `baseline.sha`.
4. Exit 4 means a hook changed the commit: a formatting-only difference is fine (record the ticket with `state.py`); anything else, re-run
   the affected checks first. Exit 5 means `git commit` failed (a hook rejected it) and the script emptied the index again: fix the
   cause and run `commit` again.

Push and merge only on the user's word.

**Tracker comment**: the sha, checks with counts and log paths, and the review summary (rounds; accepted, rejected and open findings with both
positions), plus deviations and questions. Tick the acceptance boxes. Mark the ticket done when `decisions.md` says so.

**Progress note** to the user:

- the ticket, sha and test counts;
- review rounds and the findings settled;
- open P3 items and last-round fixes no reviewer saw;
- with `pause: never`, the decisions this ticket added to `decision-log.md`, one line each;
- follow-up tickets filed from this one;
- non-blocking questions from `for-user.md`;
- for UI tickets, the montage file, sent proactively.

## 5. Hand back

1. With every implementation ticket committed (human-only tickets recorded as done or still waiting) and the worktree clean, launch
   `RUN/bin/closing-workflow.js` with the target branch, the tip as a full commit id, `simLabel` when the run claimed a simulator, and
   `sweep: true` when any ticket changed screens. It runs:
   - the full gate on the tip;
   - the screen sweep (second language, large accessibility text size, 12-hour clock) when asked;
   - a report-only review of the whole branch for defects that cross tickets.

   `mismatch` means the tree moved under the checks: find out why, then run it again. When the run stops with a ticket paused (uncommitted
   edits or an unanswered question), skip the closing workflow and list the checks still pending in the hand-back.
2. Re-read the run files and the target branch, and confirm `HEAD` is still the tip the closing checks covered.
3. Write the hand-back:
   - a per-ticket table: sha, tests, rounds, accepted/rejected/open;
   - open disagreements and the decisions you made, and the whole `decision-log.md`;
   - follow-up tickets filed during the run;
   - the closing results and device-only checks;
   - commits on the branch and drift on the target;
   - one merge question.
4. Diff `RUN/bin` against the skill's `scripts/` (`diff -r <skill>/scripts RUN/bin`) and list every run-local fix in the hand-back for
   porting to the skill.
5. List every run-wide setting the user gave during the run (from `decisions.md`: a profile change, a standing answer, a review override)
   and propose porting each to the skill or the repository's rules, so the next run starts with it.
6. Release the run's resources, whether the run finished or stopped paused:
   - release the simulator claim, if any;
   - stop the keep-awake task and the watchdog;
   - report the checkout, branch, tip and any reason to keep the worktree. Leave retirement of clean, merged, idle worktrees
     to the existing cleanup rules. Keep paused, active, dirty or unmerged checkouts available. Never force-remove a worktree;
   - comment on the spec issue that the run ended.

Done when every ticket that isn't human-only is committed, or paused with a question the user has seen.

## Review rules

Every ticket gets a cross-model review: the reviewer runs through the Codex CLI with the settings in `reviewer.env`, always read-only and
with a time limit. A Claude negotiator judges each finding against the code, accepts, rejects or partly accepts it, replies in the same
reviewer thread until they agree, and applies the agreed fixes. Each later round reviews everything changed since the reviewer last looked.

The limit is the ticket's `maxRounds` (three by default). After the last one, with `pause: ask`:

- open P0 to P2 items, user decisions and unreviewed P0/P1 fixes pause the ticket for the user;
- open P3 items and unreviewed P2/P3 fixes reach the user in the progress note without pausing.

With `pause: never` the negotiator settles user items itself and logs each decision; unreviewed P0/P1 fixes after the last round get one
extra round while the agent budget allows, and otherwise go to `for-user.md` marked unreviewed; nothing pauses except a hard stop.

A gate fix that changes production code gets one more review round while rounds remain, and goes to the user otherwise (with `pause: never`,
marked unreviewed in `for-user.md`). The **scope guard** holds in both modes: a finding or answer that adds behaviour the acceptance criteria
don't ask for, including a fix for an older bug, becomes a follow-up ticket. The negotiator's protocol is
[references/review-negotiation.md](references/review-negotiation.md); the workflow script enforces the limits.
