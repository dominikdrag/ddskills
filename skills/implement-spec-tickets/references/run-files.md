# Run files

Everything the run needs to survive a compaction, a reboot or a new session lives under `RUN`. The main loop writes the top-level files;
workflow agents write only inside their ticket folder.

```
RUN/
  project.md               repository commands and rules for agents (main loop, once)
  decisions.md             run-wide answers, stop-and-ask list, review settings, user overrides (main loop, append as answers arrive)
  reviewer.env             REVIEW_MODEL=…, REVIEW_EFFORT=…, REVIEW_CWD=<worktree> (main loop, once)
  state.json               source of truth for progress (main loop, after every launch and commit)
  for-user.md              non-blocking questions and notes queued for the next progress message (main loop)
  decision-log.md          every decision agents and the main loop made without the user (pause: never; append only, never edited)
  review-negotiation.md    copied from the skill (setup), never from an earlier run
  bin/                     copied from the skill's scripts/ (setup), never from an earlier run; a frozen copy
  .watchdog.pid            the live watchdog's pid (watchdog.sh; resume.sh stops a stale one)
  baseline/                baseline evidence
  <ticket>/
    ticket.md              the ticket as agents see it (main loop, before launch)
    answers.md             answers and diagnoses that settle only this ticket (main loop; every stage reads it)
    implement.json  verify.json  verify-fix.json  copy.json  user-fix.json
    gate.json  gate-fix.json  gate-2.json     one result per stage, never overwritten by a later stage (agents)
    rounds/rN.json         negotiator result per review round (agents)
    change-map-<rule>.md   one page per rule that two or more open items touch (negotiator)
    reviewer/              thread_id, rN.prompt.md, rN.json, rN.events.jsonl, rN-reply.prompt.md, rN-reply.json (agents)
    logs/                  bg.sh logs and exit files (agents)
    commit-msg.txt         (main loop)
    paths.nul              the ticket's paths since base, from commit_ticket.sh paths (main loop)
  closing/                 gate.json, sweep.json, review.json, reviewer/, logs/ (closing workflow)
```

## state.json

```json
{
  "spec": "ABC-10",
  "branch": "…",
  "target": "main",
  "worktree": "/Users/me/Dev/…",
  "pause": "ask | never",
  "claim": { "label": "abc-10-run", "model": "iPhone 17", "os": "27.0", "services": "" },
  "udid": "…",
  "baseline": { "tests": 1875, "sha": "<commit>", "suite_minutes": 14, "snapshots": 388, "compare_minutes": 6 },
  "order": ["ABC-11", "ABC-12"],
  "human_only": { "ABC-20": "pending | done (confirmed by the user)" },
  "tickets": {
    "ABC-11": {
      "effort": "high", "ui": false, "copyCheck": false, "fullSnapshots": false, "maxRounds": 3, "reviewEffort": "high",
      "status": "pending | running | blocked | needs-user | failed | committed | skipped",
      "base": "<sha>", "sha": "<commit>", "run_id": "wf_…", "resume": null, "roundsDone": 2,
      "accepted": 3, "rejected": 1, "open": [], "questions": []
    }
  }
}
```

Change `state.json` only through `bin/state.py`: it accepts exactly the keys above (top-level keys as `run`, nested ones with dots such as
`baseline.tests`) and writes atomically. A new key belongs here first, then in `state.py`'s key table; the self-test checks they match.

- `worktree` and `branch` pin the checkout across tickets. `state.py check-worktree <path>` checks the root and branch
  before launch, recovery, review and commit. Detached checkouts use `HEAD` and must contain `baseline.sha` when set.
  After verifying a move, rebind both fields together and update `reviewer.env` and `project.md`.
- `pause`: the run profile. `ask` pauses a ticket for product, design and review questions; `never` has agents decide them and log each
  decision in `decision-log.md`. Push, merge, external writes, changes that lose stored data or change privacy, and paid calls wait for the
  user in both.
- `baseline.tests` and `baseline.sha`: the last accepted executed-test count and the commit it was measured on. The gate counts tests removed
  on purpose from that commit, so a revert or merge between two tickets does not fail the next one. Set both together.
- `claim`: the simulator claim as made at setup (`services` is empty for slim, `stock`, or simslim categories to keep). `sim_claim.sh`
  re-claims from it; `udid` is only the last UDID seen, never something to copy into `project.md` or a script.
- `maxRounds` and `reviewEffort`: the review depth from the run profile (screen-only tickets 2 and `medium`; data, logic and server
  tickets 3 and `high`).
- `state.py launch <ticket>` prints the Workflow args from these keys, with `base` as the full commit id of `HEAD` in `worktree`. It
  clears the previous launch's `run_id`; set the new one as soon as the Workflow starts, so `resume.sh` can name the launch that died.

## decision-log.md

One section per decision, appended by whoever decided (a workflow agent or the main loop):

```md
## ABC-11 review-r2: empty state keeps the add button
- Context: the reviewer wanted the button hidden when the list is empty; the spec is silent.
- Choice: keep it visible.
- Alternatives: hide it (why not: users then have no way in from the empty state).
- Files: Sources/List/ListView.swift
- Reversible: yes, one view change.
```

The hand-back shows the whole log. Agents append with `cat >>` in this format and never read the log to learn it. A stage that needs its
ticket's earlier decisions lists them with `grep -n '^## <ticket> ' RUN/decision-log.md` and reads only those sections. Nobody edits an
entry in place: a changed decision gets a new section naming the one it replaces.

Gate results (`gate.json`, `gate-fix.json`, `gate-2.json`) carry `snapshot_after`, the tree the gate passed on; `user-fix.json` carries
the tree after the user's decided fixes, which later gate fixes count as reviewed. `implement.json` carries `snapshot_tree`, the tree
of implement's last snapshot render; verify skips its own render when the tree is still the same.

## answers.md and decisions.md

An answer or diagnosis that settles only one ticket's own items goes to `RUN/<ticket>/answers.md`: review answers by item id, a
failed stage's diagnosis, a settled `low-count` or other change to the test baseline. Every stage of that ticket reads it, and user-fix applies it. An answer
that also binds other tickets (an accepted risk, "do not change X", a follow-up, a scope or order rule, a setting) goes to `decisions.md`
as one line that names the ticket and points to its `answers.md`. Every stage of every ticket reads `decisions.md`, so keeping
one-ticket answers out of it keeps each stage's context small.

## ticket.md

Written before each launch. It holds:

- the tracker title and body, with the acceptance criteria as a numbered list;
- the boards, specs and documents to follow, by absolute path;
- **Review context**: the documents the reviewer should read (domain glossary, the decision records involved, the feature document);
- notes: the answers from `decisions.md` that apply, and the stop-and-ask areas this ticket touches. This ticket's own answers live in
  `answers.md` next to it.

## Why files, not prompts

Workflow prompts are frozen in `ticket-workflow.js` and carry only paths. Rules that change mid-run (answers, overrides, settings) live in
`decisions.md` and `<ticket>/answers.md`, so an answer reaches the next stage without editing a prompt.

`RUN/bin` is frozen the same way: it is the skill's `scripts/` as it was at setup. A skill update reaches only runs set up after it; a
running run keeps its copy unless the main loop deliberately updates it (section "Run state" in SKILL.md).
