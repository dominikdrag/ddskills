# Lessons behind the rules

Taken from eight earlier multi-ticket runs on two iOS apps (Claude Code workflows, single-session runs and Codex-reviewed runs). Each row is a
rule in this skill and the evidence for it.

| Rule | Why |
| --- | --- |
| A separate verify stage, then a cross-model review | Implementers marked criteria met that a checker then failed: a page that overflowed its footer, archived items counted as missed, a Delete button that did nothing. |
| A Claude negotiator judges findings and replies once | The reviewer conceded or revised within one exchange every time it was challenged. Process-only findings were mostly noise; "real defects with file:line and a concrete failure" produced crisp ones. |
| Fixes are re-reviewed in the next round | Fixes introduced regressions that only a review of the corrective diff found. |
| At most three rounds (two for screen-only tickets), then the user decides, or with `pause: never` the negotiator decides and logs | Unbounded loops ran for hours; real disagreements needed a product call anyway. Waiting for that call stalled two overnight runs for 7 and 8.5 hours, after the owner had twice asked for tickets never to stop. |
| One ticket per workflow launch, chosen by the main loop | An outer chain workflow hid stalls, died with its session and could not resume cleanly. |
| Implementers run one at a time in one checkout | Parallel workers in one checkout swept each other's files into commits. |
| The main loop alone commits and updates the tracker | An agent's `git rm --cached` blocked a commit; a message to a running workflow agent produced a duplicate writer. |
| A dead agent is retried once, never treated as a failed check | A null result counted as a failure spawned fixers for work that had not run. |
| Only stop-and-ask decisions block a stage | A rule that stopped on any question halted a run after a successful commit. |
| `pause: never` is a state key, decisions go to `decision-log.md`, and the hand-back shows the log | The decide-don't-stop rule lived in one agent's memory and in run-local script patches, so the next run stopped again; the owner asked to see every decision made for them. |
| Push, merge, external writes, data loss, privacy changes and paid calls wait for the user in every mode | These are the steps that cannot be taken back or that cost money. |
| A finding or answer that adds behaviour becomes a follow-up ticket; related items go out as one change map | Review findings and answers widened one ticket to 46 fixes and 71 uncommitted files before the owner stopped it to rethink the reactive decisions. |
| Run files are copied from the skill, never from an earlier run | A run copied `bin/` from the previous run's folder and carried its local patches forward unreviewed. |
| `resume.sh` recovers a restart | Restarts were recovered by hand four times: finding the old simulator, editing `state.json` and `project.md`, re-arming the watchdog. |
| `state.py launch` prints the args with the full base commit id; the workflow rejects anything shorter | A zero-padded short commit id was launched as the base twice. |
| Stages re-claim the simulator by label, with the recorded model and OS | Claims expired mid-run (12 hours) and the run's simulator was deleted three times; a re-claim without the OS got a different runtime. |
| `commit_ticket.sh` runs the commit-msg hook before staging | The hook rejected subjects over 72 characters three times, after staging. |
| `wf_results.py` reads Workflow results | About fourteen inline parsers of `journal.jsonl` were written in one run, and two of them failed. |
| Questions go to the user in this session, bundled, recommendation first | Questions sent to another session waited about twelve hours; one bundle got approval in one reply. |
| Prompts are frozen; answers live in run files (`decisions.md`, `<ticket>/answers.md`) | Editing a prompt re-ran finished stages on resume, because prompts are the resume cache key. |
| One-ticket answers go to `<ticket>/answers.md`; `decisions.md` keeps run-wide ones | In a later run no ticket had an `answers.md`, because the main loop kept writing to `decisions.md`. Every stage reads `decisions.md`; about a fifth of one run's 11.7k-character file was other tickets' review answers, carried in every later stage's context. |
| `RUN/bin` is a frozen copy; a skill update reaches only runs set up after it | A run set up before label re-claiming had no `sim_claim.sh` and an older `state.py`, so a skill fix never reached it and its literal UDID broke a stage when the simulator was deleted. |
| Long commands run through `bg.sh`/`wait.sh`; a watchdog guards the main loop | Waiting on an untracked process, and permission prompts on ad-hoc shell, stalled runs for about four hours each. |
| `wait.sh` gets a long wait and a matching Bash timeout, never a `sleep` before it | An implement stage put `sleep 95` before `wait.sh` seven times; a job that ended 8 seconds in still cost 98 seconds. `wait.sh` returns within 5 seconds of the job ending, and its 100-second default fits the 120-second Bash timeout. |
| Re-claim one labelled simulator per ticket | Free-form claims left nine simulators booted and overloaded the machine. |
| Full suite and snapshot compare once, in the gate; earlier stages run focused tests and render snapshots only to record | Full checks after every fix cost 3.6 to 5.3 hours per ticket. Later, one ticket rendered the full snapshot set four times (compare, record, compare, verify's compare; about 6 minutes each). The second compare followed the record with no edits, and verify's compare very likely ran on the same tree. In the same run, three implement stages ran the full suite (3 to 5.5 minutes each) that the gate ran again. The run had patched "never the full suite" into its own `bin/`; the patch never reached the skill. |
| Stop the app before a snapshot render, and never render beside another heavy job | Renders under load (load average about 44) or with the app still running drew loading placeholders and failed with false drift at least three times, each costing another 6-minute render. |
| `wait_quiet.sh` before a render, one re-render at most, scenarios before the first record | After the app was stopped, load from other sessions still drew loading placeholders: one gate compared three times (19 minutes). One ticket recorded seven times and another three, because scenarios were added after the first record. |
| A low test count alone is `low-count`, not a failed gate; the baseline carries its commit | A revert between two tickets removed 15 tests. The next gate passed every check, yet the stale count sent it to a fix stage that reran the whole gate (12 minutes) and still ended `failed`. |
| Zero executed tests, or a snapshot record exit code, prove nothing | "0 passed, 0 failed" hid a compile error; snapshot record mode always exits nonzero. |
| Grep every call site before a signature change | Changing a dependency signature broke call sites one verify cycle at a time. |
| Strings in every shipped language in the same change | Commit hooks reject partial string catalogs. |
| Montage and device-only list for UI tickets, sent with each progress note | Layout and taste problems surfaced only on the owner's phone, days later. |
| Progress note after every ticket | Owners asked "how is it going" three or four times per run. |
| `state.json` re-read before any status claim | A post-compaction summary claimed nothing was waiting while a human-only ticket had open items. |
| Keep the computer awake for the run | A sleeping Mac stopped a run for about eight hours. |
| The watchdog reports only when the API is reachable | Network outages left runs idle for about 34 hours in all; each wake-up died on the same API error until the owner clicked "Try again". |
| `state.json` changes go through `state.py`; commits through `commit_ticket.sh` | Dozens of inline edits per run slipped on the schema (`commit` for `sha`, tickets as a list), and the same stage, tree-compare and commit block was typed for every ticket. |
| Checks list only commands that must pass; lint is compared with the base | A deliberate negative control listed as a check, and a lint error already in the base, each failed a ticket that was fine. |
| Fixes the user decided are not reviewed again | The gate sent a user-approved fix back to review after the round limit, pausing the ticket a second time. |
| Search `decisions.md` before proposing a proof or a manual step | A route the run had recorded as dropped (simulator sign-in) was proposed again two days later. |
| Run-local script fixes are diffed and listed at hand-back | Two fixes made in a run's `bin/` never reached the skill, and the next run hit the same failures. |
| Never read `decision-log.md` to learn its format; read only this ticket's sections; never edit an entry | About twenty agents in one run read the 145k log's tail for its format (3 to 7k characters each) though the prompt gave it, and one implement stage read 41k of other tickets' entries. Two agents rewrote earlier entries in place, which can silently change what the hand-back shows. |
| `montage.py` needs no ImageMagick and caps the long side at 7800 px | `magick` was prescribed but not installed; workers wrote their own montage scripts, and a 17836 px montage had to be resized and re-sent. |
| Reviewer calls pass the model and a read-only sandbox explicitly | The local Codex config defaulted to another model with full disk access; `codex exec resume` has no `-s` flag, so the sandbox goes through `-c sandbox_mode=read-only`. |
