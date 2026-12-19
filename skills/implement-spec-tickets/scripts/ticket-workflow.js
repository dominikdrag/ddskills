export const meta = {
  name: 'implement-ticket',
  description: 'One ticket: implement, verify, negotiated cross-model review rounds, gate',
  phases: [
    { title: 'Implement', detail: 'build the ticket end to end' },
    { title: 'Verify', detail: 'checks, acceptance rows, copy check' },
    { title: 'Review', detail: 'reviewer rounds negotiated by a Claude agent' },
    { title: 'Gate', detail: 'full suite, snapshots, string and lint checks' },
  ],
}

// Launched once per ticket by the main loop of the implement-spec-tickets skill:
//   Workflow({ scriptPath: '<RUN>/bin/ticket-workflow.js', args })
// args (paths absolute):
//   ticket        tracker id, also the folder name under RUN
//   run           RUN folder (project.md, decisions.md, state.json, bin/, review-negotiation.md)
//   worktree      checkout the agents edit; clean except for this ticket's work
//   base          full commit id the ticket starts from (HEAD at launch; 40 or 64 hex characters, never short)
//   effort        'medium' | 'high' for the implement stage
//   model         Claude model alias for every agent (default 'opus')
//   maxRounds     review rounds before the user decides (default 3; the run profile gives screen-only tickets 2)
//   reviewEffort  'medium' | 'high': negotiator effort and the reviewer's REVIEW_EFFORT (default: high, reviewer.env)
//   pause         'ask' (default): product, design and review questions pause the ticket for the user;
//                 'never': agents decide them, log each to RUN/decision-log.md and go on; only hard stops pause
//                 (push, merge, external writes, lost stored data, privacy changes, paid calls)
//   simLabel      the run's simulator claim label: every stage re-claims by label (RUN/bin/sim_claim.sh) and uses
//                 the UDID it prints; udid (a fixed UDID) is still read when simLabel is absent
//   maxAgents     agent budget for this launch (default 10)
//   ui            true when the ticket changes screens (montage, device-only list)
//   copyCheck     true when the ticket adds or changes user-facing text
//   fullSnapshots true when this ticket's gate runs the full snapshot compare even if project.md names a filtered one
//                 (without it the gate compares in full too, unless project.md names a filter)
//   resume        null, or the `resume` object a previous launch returned:
//                 { stage: 'implement'|'verify'|'verify-fix'|'review'|'user-fix'|'gate'|'gate-fix', round, roundsDone }
//                 roundsDone (review rounds already completed) defaults to maxRounds when resuming past the review
// Returns a compact object; full results live in RUN/<ticket>/*.json.
//   status: 'ready' | 'blocked' | 'needs-user' | 'low-count' | 'failed' | 'infra' | 'budget'
//   'low-count': every gate check passed, but fewer tests ran than the baseline less the tests removed on purpose; the
//   main loop settles it from the result's gate numbers. No fix stage runs: it cannot fix a count.
//   With pause 'never' it returns 'blocked' only for a hard stop and never 'needs-user'; items the negotiator settled
//   come back in open_decided, last-round fixes no reviewer saw in unreviewed_fixes. follow_ups lists additions the
//   scope guard kept out of this ticket; change_maps the change-map files written for related open items.

const A = args || {}
for (const k of ['ticket', 'run', 'worktree', 'base', 'effort']) {
  if (!A[k]) throw new Error(`args.${k} is required`)
}
const RUN = A.run
const WT = A.worktree
const T = `${A.run}/${A.ticket}`
const BIN = `${A.run}/bin`
const MODEL = A.model || 'opus'
const MAX_ROUNDS = A.maxRounds === undefined ? 3 : A.maxRounds
const MAX_AGENTS = A.maxAgents === undefined ? 10 : A.maxAgents
const RESUME = A.resume || null
const ORDER = ['implement', 'verify', 'verify-fix', 'review', 'user-fix', 'gate', 'gate-fix']
const START = RESUME ? ORDER.indexOf(RESUME.stage) : 0
if (!Number.isInteger(MAX_ROUNDS) || MAX_ROUNDS < 1) throw new Error('args.maxRounds must be a positive integer')
if (!Number.isInteger(MAX_AGENTS) || MAX_AGENTS < 1) throw new Error('args.maxAgents must be a positive integer')
if (START < 0) throw new Error(`unknown resume stage ${RESUME && RESUME.stage}`)
const PAUSE = A.pause === undefined ? 'ask' : A.pause
if (!['ask', 'never'].includes(PAUSE)) throw new Error("args.pause must be 'ask' or 'never'")
const NEVER = PAUSE === 'never'
// pause 'never' allows one bounded extra round to re-review last-round P0/P1 fixes
const LAST_ROUND = MAX_ROUNDS + (NEVER ? 1 : 0)
if (RESUME && RESUME.stage === 'review' && !(Number.isInteger(RESUME.round) && RESUME.round >= 1 && RESUME.round <= LAST_ROUND)) {
  throw new Error(`resume.round must be an integer from 1 to ${LAST_ROUND}`)
}
if (!/^(?:[0-9a-f]{40}|[0-9a-f]{64})$/.test(String(A.base))) {
  throw new Error(`args.base must be a full commit id (40 hex characters), got ${JSON.stringify(A.base)}: use \`git rev-parse HEAD\` or RUN/bin/state.py launch`)
}
if (A.reviewEffort !== undefined && !['medium', 'high'].includes(A.reviewEffort)) throw new Error("args.reviewEffort must be 'medium' or 'high'")
const REVIEW_EFFORT = A.reviewEffort || 'high'

const at = (name) => START <= ORDER.indexOf(name)

// ---------- schemas ----------
const STR = { type: 'string' }
const STRS = { type: 'array', items: STR }
const SEV = { type: 'string', enum: ['P0', 'P1', 'P2', 'P3'] }
const arr = (items) => ({ type: 'array', items })
const CHECK = {
  type: 'object',
  properties: { command: STR, exit_code: { type: 'integer' }, executed_tests: { type: 'integer' }, log: STR },
  required: ['command', 'exit_code', 'log'],
}
const ACCEPT = { type: 'object', properties: { criterion: STR, met: { type: 'boolean' }, proof: STR }, required: ['criterion', 'met', 'proof'] }
const QUESTION = {
  type: 'object',
  properties: { question: STR, recommendation: STR, blocking: { type: 'boolean' }, hard_stop: { type: 'boolean' } },
  required: ['question', 'recommendation', 'blocking'],
}
const FOLLOWUP = {
  type: 'object',
  properties: { id: STR, title: STR, rule: STR, why: STR },
  required: ['title', 'rule', 'why'],
}
const FINDING = {
  type: 'object',
  properties: { id: STR, severity: SEV, file: STR, line: { type: 'integer' }, title: STR, failure: STR, fix: STR },
  required: ['id', 'severity', 'file', 'title', 'failure', 'fix'],
}
const IMPL = {
  type: 'object',
  properties: {
    status: { type: 'string', enum: ['done', 'blocked'] }, changed_paths: STRS, checks: arr(CHECK),
    acceptance: arr(ACCEPT), questions: arr(QUESTION), follow_ups: arr(FOLLOWUP), snapshot_tree: STR, notes: STR,
  },
  required: ['status', 'changed_paths', 'checks', 'acceptance', 'questions'],
}
const VERIFY = {
  type: 'object',
  properties: {
    status: { type: 'string', enum: ['pass', 'fail', 'blocked'] }, checks: arr(CHECK), acceptance: arr(ACCEPT),
    failures: STRS, montage: STRS, device_only: STRS, questions: arr(QUESTION), notes: STR,
  },
  required: ['status', 'checks', 'acceptance', 'failures'],
}
const COPY = { type: 'object', properties: { findings: arr(FINDING) }, required: ['findings'] }
const ROUND = {
  type: 'object',
  properties: {
    status: { type: 'string', enum: ['clean', 'fixed', 'open', 'blocked'] },
    thread_id: STR,
    snapshot_before: STR,
    snapshot_after: STR,
    ledger: arr({
      type: 'object',
      properties: {
        id: STR, severity: SEV, title: STR, round_raised: { type: 'integer' },
        decision: { type: 'string', enum: ['accept', 'reject', 'partial', 'user', 'follow-up', 'decided'] },
        reviewer: STR,
        result: { type: 'string', enum: ['agreed-fix', 'agreed-drop', 'open', 'follow-up', 'decided-fix', 'decided-drop'] },
      },
      required: ['id', 'severity', 'title', 'decision', 'result'],
    }),
    fixes: arr({ type: 'object', properties: { id: STR, severity: SEV, summary: STR, test: STR }, required: ['id', 'severity', 'summary'] }),
    open: arr({
      type: 'object',
      properties: { id: STR, severity: SEV, title: STR, ours: STR, theirs: STR, needs_user: { type: 'boolean' } },
      required: ['id', 'severity', 'title', 'ours', 'theirs', 'needs_user'],
    }),
    checks: arr(CHECK),
    questions: arr(QUESTION),
    follow_ups: arr(FOLLOWUP),
    change_maps: STRS,
    notes: STR,
  },
  required: ['status', 'snapshot_before', 'snapshot_after', 'ledger', 'fixes', 'open', 'checks'],
}
const USERFIX = {
  type: 'object',
  properties: {
    status: { type: 'string', enum: ['done', 'blocked'] },
    fixes: arr({ type: 'object', properties: { summary: STR, test: STR }, required: ['summary'] }),
    snapshot_after: STR, checks: arr(CHECK), questions: arr(QUESTION), follow_ups: arr(FOLLOWUP), notes: STR,
  },
  required: ['status', 'fixes', 'snapshot_after', 'checks'],
}
const GATE = {
  type: 'object',
  properties: {
    status: { type: 'string', enum: ['pass', 'fail', 'blocked'] }, checks: arr(CHECK),
    executed_tests: { type: 'integer' }, baseline_tests: { type: 'integer' }, flakes: STRS, failures: STRS,
    removed_tests: { type: 'object', properties: { count: { type: 'integer' }, files: STRS, why: STR }, required: ['count', 'files', 'why'] },
    fixes: STRS, production_changes: STRS, snapshot_after: STR, questions: arr(QUESTION), notes: STR,
  },
  required: ['status', 'checks', 'executed_tests', 'baseline_tests', 'failures', 'production_changes', 'fixes', 'snapshot_after'],
}

// ---------- prompts (frozen: changeable rules live in RUN files, not here) ----------
const ASK = `Stop-and-ask: when the work needs a product, privacy, data-format or notification decision that decisions.md and ticket.md leave open, or touches an area decisions.md lists under stop-and-ask, return status "blocked" with the question (blocking: true) and your recommended answer; the main session asks the user. In a review round, follow review-negotiation.md instead: such a finding becomes an open item for the user and the round continues.`

const DECIDE = `Decide, don't stop (run profile pause: never): never stop for a product, design, UX, copy or review question, including areas decisions.md lists under stop-and-ask. Decide it yourself: the best user experience first, then maintainability, then performance; when the options are close, keep stored data and scheduled behaviour unchanged. Append each decision to ${RUN}/decision-log.md as its own section, "## ${A.ticket} <stage>: <short title>", with the lines Context, Choice, Alternatives (each with why not), Files, and Reversible (yes or no, and how), then go on. Append with \`cat >>\` in this format; never read decision-log.md to learn its format. To see this ticket's earlier decisions, list them with \`grep -n '^## ${A.ticket} ' ${RUN}/decision-log.md\` and read only those sections; do not read other tickets' entries. Never edit an existing entry: a changed decision gets a new section naming the one it replaces. Only a hard stop pauses the ticket: a step that would push, merge or write to an external service or shared system (tracker, remote, store, backend; local build caches and the run's simulator don't count), lose stored user data, change what data leaves the device or who can see it, or make a paid call. For a hard stop return status "blocked" with the question (blocking: true, hard_stop: true) and your recommendation. In a review round, follow the pause: never rules in review-negotiation.md.`

const SIM = A.simLabel
  ? `Simulator: before the first simulator command of this stage, run \`${BIN}/sim_claim.sh --label ${A.simLabel}\` (it re-claims the run's simulator by label, with the run's model and OS, and refreshes its expiry) and use the UDID it prints. Never use a UDID from project.md, an earlier stage or memory.\n`
  : A.udid ? `Simulator: ${A.udid}.\n` : ''

const common = (stage, file) => `You run one stage of a multi-ticket implementation run inside a Claude Code workflow. Ticket ${A.ticket}; stage: ${stage}.

Read first:
- ${RUN}/project.md: this repository's commands, simulator, build cache, montage method and architecture rules.
- ${RUN}/decisions.md: settled answers, the stop-and-ask list and the review settings for this run; it wins over older text anywhere else.
- ${T}/ticket.md: the ticket, its acceptance criteria, boards, review context and notes.
- ${T}/answers.md, when it exists: the user's answers and the main session's diagnoses for this ticket only.
Use the run's checkout \`${WT}\` and the same checkout-local build cache from project.md for every stage. Confirm the checkout with \`${BIN}/state.py check-worktree "$PWD"\` at its root before starting. On a mismatch stop and report it. Keep the current branch and worktree.

Ownership: the main session owns commits, the git index and the issue tracker. This replaces any rule in CLAUDE.md or AGENTS.md about committing your own work: in this stage you change working-tree files only, use read-only git commands (status, diff, log, show, ls-files, rev-parse), and leave the index empty. Before you return, confirm that \`git rev-parse HEAD\` is still ${A.base} and \`git diff --cached\` is empty; report it in notes if not.

Long commands (builds, test runs, snapshot runs, reviewer calls) run in the background, each in its own Bash call: start with \`${BIN}/bg.sh ${T}/logs/<name> -- <command> [args]\`, then wait with \`${BIN}/wait.sh ${T}/logs/<name> 540\` in a Bash call with timeout 600000. wait.sh returns within 5 seconds of the job ending, so never put \`sleep\` before it or in the same call as bg.sh, and never loop wait.sh inside one call. On RUNNING, call it again. DIED means the job ended without an exit code: read its log and start it again. If bg.sh says the job is still running, wait on it instead of starting another.

Heavy checks: only the gate and gate-fix stages run the full test suite. Every other stage runs the focused test schemes project.md names for the modules it changed. When it changed a signature that other modules call, it also runs the project's build-only command for the full suite (it compiles every test target without running tests), if project.md names one. Never run a snapshot render while another build, test run or render is running. Right before each render run the stop-app step project.md names, then \`${BIN}/wait_quiet.sh\` once, in a Bash call with timeout 600000: it waits up to 9 minutes while other work keeps the machine busy. On BUSY render anyway and give the load in notes. Renders under load or with the app still running fail with false drift. When a render drifts on screens this ticket does not touch, render at most once more. A snapshot project.md lists as a known flake needs no second render when this ticket does not touch its screen: name it under flakes (or in notes), and when nothing else drifted, record the render as a check named "snapshots, known flakes aside" with exit_code 0, its log, and the command's real exit code in notes.

${NEVER ? DECIDE : ASK}

Scope: build what the acceptance criteria in ticket.md ask, nothing more. Behaviour they don't ask for, including a fix for an older bug you came across, is not done in this ticket: list it under follow_ups with the rule it would change and why; the main session files it as its own ticket.
${SIM}

Evidence: each check you rely on records its exact command, exit code, executed-test count and raw log path. A run with zero executed tests proves nothing. List under checks only commands that must pass (exit 0); record negative controls (a command you expect to fail, such as proving a test catches a bug) in notes, never under checks.

Before you return, write your result object as JSON to ${file}.`

const lint = (stage) => `For base lint comparison, use \`tools/dev/lint-compare --base ${A.base} --evidence "${T}/logs/${stage}-lint"\` when provided. Keep every other required project check. Without the helper, determine the lint scope from project.md including untracked files. When no inputs changed for a changed-files check, log the empty scope and skip exporting. Otherwise run the same checks against the matching files from ${A.base}, preserving paths and including their configuration and baselines. Extract only those inputs into a private temporary directory with cleanup on exit. Never export the whole repository or initialize Git for lint. Count new or grown diagnostics including warnings even on exit 0. Record both logs. Fail on tooling errors or incomplete coverage.`

const COUNT = `Test count: report baseline.tests from ${RUN}/state.json as baseline_tests. When fewer tests ran, find the tests removed since the baseline was measured: \`git diff <baseline.sha>\` with baseline.sha from the same file, or ${A.base} when it is missing. That range also covers a revert or a merge that landed between two tickets. Report under removed_tests how many test cases it removes on purpose (a parameterized test counts once per argument), their files, and why (the commit or criterion that removed them); never count tests that still exist but did not run. Do not list a low count under failures and do not return "fail" for it alone: the workflow compares the numbers itself.`

const SNAP = `Snapshots: the gate owns the full comparison. During iteration, use a project.md category or scenario filter only when a focused check is needed. Retain generated images only for explicit visual review. Never repeat the full comparison before the gate: when your change alters what a screen draws, first add every snapshot scenario the ticket needs, then record the affected snapshots once with the project's record command (project.md) and open every changed image against the boards ticket.md names. When your change draws nothing differently, skip recording.`

const DIFF = `the change since ${A.base}: \`git diff ${A.base}\` plus the untracked files from \`git ls-files --others --exclude-standard\``

const implPrompt = () => `${common('implement', `${T}/implement.json`)}

Build the ticket end to end at every layer it needs, following project.md's architecture rules and the boards and documents ticket.md names. The working tree may already hold work from an earlier attempt of this stage; continue from it.
- Before changing a function, initializer or dependency-client signature, find every call site and update them all in the same pass.
- Test each new behaviour once, at the seam that observes it.
- Give every new user-facing string all the languages the project ships, and update the feature document when behaviour changes.
- Run the focused checks project.md names for what you touched until they pass.
- ${SNAP} Make your last record the last step that changes files (format and lint first). Right after it, take \`${BIN}/snapshot.sh\` and report its id as snapshot_tree, but only when that render passed with no drift outside the folders you recorded. Leave snapshot_tree out when you ran no render, the render failed, or you edited files after it; verify then renders once.
Return "done" with the changed paths, your checks, one acceptance row per criterion in ticket.md (met only with proof) and any questions. Mark a question blocking only when the ticket cannot be finished without its answer.`

const verifyPrompt = () => `${common('verify', `${T}/verify.json`)}

Check the implement stage's work with fresh eyes: its claims count only with proof. Read ${T}/implement.json and ${DIFF}.
1. Regenerate the project when files were added or removed (project.md says how).
2. Run the focused test schemes for the changed code. Snapshots: when ${T}/implement.json has a snapshot_tree and \`${BIN}/snapshot.sh\` prints that same id now, run no render: open the changed snapshot images in the diff against the boards instead. Otherwise ${SNAP} Apply it to the ticket's whole change, rendering at most once.
3. Run the string-catalog, localization, format and lint checks project.md lists.
4. Fill one acceptance row per criterion in ticket.md with proof (test name, snapshot path or file:line); met is false unless proven.${A.ui ? `
5. Make a montage of the changed screens as project.md describes and list its path under montage. List behaviour only a real device can prove under device_only.` : ''}
Return "pass" only when every check passed and every criterion is met; otherwise "fail" with each failure named.`

const verifyFixPrompt = () => `${common('verify-fix', `${T}/verify-fix.json`)}

Read the latest verification result: ${T}/verify-fix.json if an earlier attempt left one, otherwise ${T}/verify.json. Fix the root cause of every failed check and unmet criterion, re-run those checks, and re-fill every acceptance row with proof. Carry over the passing checks, montage and device_only from verify.json so ${T}/verify-fix.json is a complete record. ${SNAP} Return "pass" only when every check passes and every criterion is met.`

const copyPrompt = () => `${common('copy-check', `${T}/copy.json`)}

Read-only review of the user-facing text in ${DIFF}: string catalogs and any text in code, in every language the project ships. Report real errors only: grammar or case errors, terms that contradict the project's glossary or term tables, untranslated, truncated or overlong text, broken placeholders. Each finding: id (C1, C2…), severity P1 to P3, file, line, title, the failure and a fix. Change no file other than ${T}/copy.json.`

const roundPrompt = (n) => `${common(n > MAX_ROUNDS ? `extra review round ${n} (pause: never: one bounded re-review of last-round P0/P1 fixes; nothing after it)` : `review round ${n} of ${MAX_ROUNDS}`, `${T}/rounds/r${n}.json`)}

You are the negotiator for review round ${n}.${A.reviewEffort ? ` Run every reviewer call with REVIEW_EFFORT=${A.reviewEffort} in its environment (\`REVIEW_EFFORT=${A.reviewEffort} ${BIN}/bg.sh …\`).` : ''} Follow ${RUN}/review-negotiation.md exactly: take the opening snapshot, prompt the reviewer through \`${BIN}/reviewer.sh\` (${n === 1 ? 'round 1 opens a new thread' : "this round continues the ticket's thread"}), judge every finding against the code, reply once where you disagree, settle each item with the agreement table, apply the agreed fixes, take the closing snapshot and report.
Inputs: base ${A.base}; reviewer files in ${T}/reviewer/; ${n === 1 ? `the latest verification result (${T}/verify-fix.json if it exists, otherwise ${T}/verify.json)${A.copyCheck ? ` and the copy findings in ${T}/copy.json` : ''}` : `every earlier round in ${T}/rounds/ (r1.json to r${n - 1}.json): their ledgers, open items and snapshot_before`}.`

const userFixPrompt = () => `${common('user-fix', `${T}/user-fix.json`)}

The review limit was reached and the user has answered. Read the last round in ${T}/rounds/, ${T}/gate-fix.json when it exists (its G-numbered fixes), and ${T}/answers.md, which answers each open item and unreviewed fix by its id. Apply exactly what the user decided, each fix with a test where behaviour changes, and run the affected checks. ${SNAP} An answer that adds behaviour the acceptance criteria don't ask for goes under follow_ups instead (unless the answer says to do it in this ticket). Then take a snapshot with \`${BIN}/snapshot.sh\` and report its id as snapshot_after: the user decided these fixes, so the gate counts that tree as reviewed. Return "done" with the fixes, the snapshot and the checks.`

const gatePrompt = (name) => `${common(name, `${T}/${name}.json`)}

Take a snapshot with \`${BIN}/snapshot.sh\` first. Run the full gate project.md configures on the current tree: the full test suite, the full snapshot compare${A.fullSnapshots ? '' : ' (a filtered one only if project.md names a filter for the gate)'} and the string-catalog and localization checks when the project has them, format and lint in check-only mode. Re-run a failing test once on its own to tell a flake from a real failure; list each check once, with its final result, and name flakes under flakes. ${lint(name)} ${COUNT} Take a second snapshot at the end and report its id as snapshot_after; if the tree changed, list the changed non-test files under production_changes. Return "pass" only when every gate check passed with proof; otherwise "fail" with each failure named.`

const gateFixPrompt = () => `${common('gate-fix', `${T}/gate-fix.json`)}

Read ${T}/gate.json (and ${T}/gate-fix.json if an earlier attempt left one). Fix the root cause of each real failure (a flake that passed alone is not one) and list each fix under fixes as "G1: <summary> (<paths>)", numbering on from any earlier attempt. When you re-record snapshots, open each changed image against the boards ticket.md names and list each one in notes. Under production_changes, list every non-test source file that differs between the last reviewed tree and a fresh \`${BIN}/snapshot.sh\` taken after your fixes (\`git diff --name-only <reviewed id> <fresh id>\`), which includes changes by earlier gate-fix attempts; an empty list when there are none. The last reviewed tree is the snapshot_after of ${T}/user-fix.json when it exists (the user decided those fixes; never send them back to review), otherwise the snapshot_after of the newest file in ${T}/rounds/. Then run the whole gate again as project.md configures it (check-only format and lint, each check listed once with its final result). ${lint('gate-fix')} ${COUNT} Report a snapshot taken after the gate as snapshot_after. Return "pass" only when the whole gate passed.`

// ---------- stage runner ----------
let agentsUsed = 0
async function stage(name, prompt, opts) {
  for (let attempt = 1; attempt <= 2; attempt++) {
    if (agentsUsed >= MAX_AGENTS) throw { kind: 'budget', stage: name }
    agentsUsed++
    let r
    try {
      r = await agent(prompt, { label: `${A.ticket} ${name}`, phase: opts.phase, schema: opts.schema, model: MODEL, effort: opts.effort })
    } catch (e) {
      throw { kind: 'infra', stage: name, error: String((e && e.message) || e) }
    }
    if (r) return r
    log(`${A.ticket} ${name}: no result (attempt ${attempt})`)
  }
  throw { kind: 'infra', stage: name, error: 'agent returned no result twice' }
}

const stageResume = (name) => {
  const m = /^review-r(\d+)$/.exec(name)
  if (m) return { stage: 'review', round: Number(m[1]) }
  if (name === 'copy-check') return { stage: 'verify' }
  if (name === 'gate-2') return { stage: 'gate' }
  return { stage: name }
}

const SERIOUS = ['P0', 'P1']
const asked = (r) => !!r && (r.status === 'blocked' || ((r.questions || []).some((q) => q.blocking)))
const hardStop = (r) => !!r && (r.questions || []).some((q) => q.blocking && q.hard_stop)
// pause 'never': only a hard stop pauses the ticket
const blocking = (r) => (NEVER ? hardStop(r) : asked(r))
const nonBlocking = (r) => ((r && r.questions) || []).filter((q) => !q.blocking || (NEVER && !q.hard_stop))
  .map((q) => (q.blocking ? { ...q, blocking: false, undecided: true } : q))

const DECIDE_NOW = `This stage stopped on a question that is not a hard stop, in a pause: never run. Decide it now as the "Decide, don't stop" rule above says, log the decision in ${RUN}/decision-log.md, finish the stage and return its full result; block only for a hard stop.`
// The status a stage that would not decide falls back to, so the checks after it judge the work.
const FALLBACK = { implement: 'done', verify: 'fail', 'verify-fix': 'fail', review: 'open', 'user-fix': 'done', gate: 'fail' }

// stage(), plus pause 'never': a stage that stops on a question that is not a hard stop runs once more with the order
// to decide; if it still stops, its questions go to the main loop (out.questions) as undecided and the stage counts
// as not passed.
async function decidedStage(name, prompt, opts) {
  const r = await stage(name, prompt, opts)
  if (!NEVER || !asked(r) || hardStop(r)) return r
  log(`${A.ticket} ${name}: stopped on a question in a pause: never run; asking it to decide`)
  const again = await stage(name, `${prompt}\n\n${DECIDE_NOW}`, opts)
  if (!asked(again) || hardStop(again)) return again
  out.notes.push(`${name}: the agent would not decide; its questions are passed on as undecided`)
  // hand the questions (marked undecided) to the main loop here, for every stage; the caller then sees none, so
  // nothing is listed twice
  out.questions.push(...nonBlocking(again))
  const kind = opts.kind || name
  const status = again.status === 'blocked' && FALLBACK[kind] ? FALLBACK[kind] : again.status
  return { ...again, status, questions: [] }
}

const collect = (r) => {
  out.follow_ups.push(...((r && r.follow_ups) || []))
  out.change_maps.push(...((r && r.change_maps) || []))
}
const verified = (v) => v.status === 'pass' && !(v.failures || []).length && (v.acceptance || []).length > 0 &&
  v.acceptance.every((a) => a.met && String(a.proof || '').trim()) && (v.checks || []).every((c) => c.exit_code === 0)
const checksPassed = (g) => g.status === 'pass' && g.executed_tests > 0 && !(g.failures || []).length &&
  (g.checks || []).length > 0 && g.checks.every((c) => c.exit_code === 0)
// tests removed on purpose lower the bar, but only when the gate names their files
const removedTests = (g) => (g.removed_tests && (g.removed_tests.files || []).length ? Math.max(0, g.removed_tests.count) : 0)
const enoughTests = (g) => !g.baseline_tests || g.executed_tests + removedTests(g) >= g.baseline_tests
const gatePassed = (g) => checksPassed(g) && enoughTests(g)
const lowCount = (g) => checksPassed(g) && !enoughTests(g)
const gateNumbers = (g) => ({ executed_tests: g.executed_tests, baseline_tests: g.baseline_tests, removed_tests: g.removed_tests, flakes: g.flakes || [] })

// review rounds already completed before this launch
let lastRound = 0
if (RESUME && RESUME.stage === 'review') lastRound = RESUME.round - 1
else if (START > ORDER.indexOf('review')) {
  const done = RESUME && RESUME.roundsDone !== undefined ? RESUME.roundsDone : A.roundsDone
  lastRound = done === undefined ? MAX_ROUNDS : done
}

const out = { ticket: A.ticket, status: 'ready', pause: PAUSE, files: T, questions: [], notes: [], rounds: [], follow_ups: [], change_maps: [] }
const resumeAt = (name) => ({ ...stageResume(name), roundsDone: lastRound })
const stop = (status, stageName, r, reason, extra = {}) => ({
  ...out, status, stage: stageName, reason, questions: [...out.questions, ...((r && r.questions) || [])],
  failures: (r && r.failures) || [], resume: resumeAt(stageName), ...extra,
})
// A low count with production changes resumes at gate-fix, which compares with the last reviewed tree, so the review
// of those changes is not lost; without them nothing is left to run.
const lowCountAt = (stageName, g) => stop('low-count', stageName, g, 'every check passed, but fewer tests ran than the baseline less the removed ones', {
  gate: gateNumbers(g), production_changes: g.production_changes || [],
  ...(stageName !== 'gate-2' && (g.production_changes || []).length ? { resume: resumeAt('gate-fix') } : {}),
})
const blockedAt = (stageName, r) => stop('blocked', stageName, r, 'needs a decision')

async function reviewRound(n) {
  const r = await decidedStage(`review-r${n}`, roundPrompt(n), { phase: 'Review', schema: ROUND, effort: REVIEW_EFFORT, kind: 'review' })
  out.rounds.push({ round: n, status: r.status, fixes: (r.fixes || []).length, open: (r.open || []).length })
  lastRound = n
  out.questions.push(...nonBlocking(r))
  collect(r)
  return r
}

// room for one more review round and the gate after it
const roomForExtraRound = () => agentsUsed + 2 <= MAX_AGENTS

// pause 'never', after the last round: the negotiator's position stands on every open item; the main loop lists
// them and the unreviewed fixes in for-user.md (marked unreviewed) without pausing.
function settleWithoutPausing(r) {
  const open = r.open || []
  out.open_p3 = open.filter((o) => o.severity === 'P3' && !o.needs_user)
  out.open_decided = open.filter((o) => !(o.severity === 'P3' && !o.needs_user))
  out.unreviewed_fixes = (r.fixes || []).map((f) => ({ ...f, unreviewed: true }))
}

// Runs rounds from..MAX_ROUNDS (with pause 'never', one extra round for last-round P0/P1 fixes while the agent
// budget lasts). Returns a stop object when the ticket must pause, otherwise null.
async function reviewLoop(from) {
  for (let n = from; n <= LAST_ROUND; n++) {
    const r = await reviewRound(n)
    if (NEVER ? hardStop(r) : r.status === 'blocked') return blockedAt(`review-r${n}`, r)
    if (r.status === 'clean') return null
    if (n < MAX_ROUNDS) continue
    const open = r.open || []
    const unreviewed = r.fixes || []
    const seriousFixes = unreviewed.filter((f) => SERIOUS.includes(f.severity))
    if (NEVER) {
      if (n === MAX_ROUNDS && seriousFixes.length && roomForExtraRound()) {
        out.notes.push(`extra review round ${n + 1} for last-round P0/P1 fixes`)
        continue
      }
      settleWithoutPausing(r)
      return null
    }
    const forUser = open.filter((o) => o.needs_user || o.severity !== 'P3')
    if (forUser.length || seriousFixes.length) {
      return stop('needs-user', `review-r${n}`, r,
        forUser.length ? 'items still open after the last review round' : 'a P0/P1 fix from the last round was never re-reviewed',
        { open, unreviewed_fixes: unreviewed, resume: { stage: 'user-fix', roundsDone: n } })
    }
    out.open_p3 = open
    out.unreviewed_fixes = unreviewed
    return null
  }
  return null
}

async function main() {
  // Implement
  if (at('implement')) {
    phase('Implement')
    const impl = await decidedStage('implement', implPrompt(), { phase: 'Implement', schema: IMPL, effort: A.effort })
    if (blocking(impl)) return blockedAt('implement', impl)
    out.questions.push(...nonBlocking(impl))
    collect(impl)
  }

  // Verify (with the copy check beside it)
  if (at('verify-fix')) {
    phase('Verify')
    let v = null
    if (at('verify')) {
      const [first, copy] = await parallel([
        () => decidedStage('verify', verifyPrompt(), { phase: 'Verify', schema: VERIFY, effort: 'high' }),
        () => (A.copyCheck ? stage('copy-check', copyPrompt(), { phase: 'Verify', schema: COPY, effort: 'medium' }) : Promise.resolve({ findings: [] })),
      ])
      if (!first) return stop('infra', 'verify', null, 'verify agent did not return')
      if (!copy) out.notes.push('copy check did not return; review ran without it')
      v = first
      if (blocking(v)) return blockedAt('verify', v)
    }
    if (!v || !verified(v)) {
      v = await decidedStage('verify-fix', verifyFixPrompt(), { phase: 'Verify', schema: VERIFY, effort: 'high' })
      if (blocking(v)) return blockedAt('verify-fix', v)
      if (!verified(v)) return stop('failed', 'verify-fix', v, 'checks or acceptance criteria still fail after one fix')
    }
    out.questions.push(...nonBlocking(v))
  }

  // Review rounds
  if (at('review')) {
    phase('Review')
    const paused = await reviewLoop(lastRound + 1)
    if (paused) return paused
  }

  // User decisions after the review limit
  if (RESUME && RESUME.stage === 'user-fix') {
    phase('Review')
    const u = await decidedStage('user-fix', userFixPrompt(), { phase: 'Review', schema: USERFIX, effort: 'high' })
    if (blocking(u)) return blockedAt('user-fix', u)
    out.user_fixes = (u.fixes || []).length
    out.questions.push(...nonBlocking(u))
    collect(u)
  }

  // Gate
  phase('Gate')
  let g = null
  if (at('gate')) {
    g = await decidedStage('gate', gatePrompt('gate'), { phase: 'Gate', schema: GATE, effort: 'medium' })
    if (blocking(g)) return blockedAt('gate', g)
    if (lowCount(g)) return lowCountAt('gate', g)
  }
  let gateStage = 'gate'
  if (!g || !gatePassed(g)) {
    g = await decidedStage('gate-fix', gateFixPrompt(), { phase: 'Gate', schema: GATE, effort: 'high', kind: 'gate' })
    gateStage = 'gate-fix'
    if (blocking(g)) return blockedAt('gate-fix', g)
    if (lowCount(g)) return lowCountAt('gate-fix', g)
    if (!gatePassed(g)) return stop('failed', 'gate-fix', g, 'gate still fails after one fix')
  }
  {
    const prod = g.production_changes || []
    if (prod.length) {
      // production code changed since the last review: the ordinary review loop while rounds remain, then the gate again
      const fixes = (g.fixes || []).length ? g.fixes : prod.map((p, i) => `G${i + 1}: changed ${p}`)
      const gateFixes = fixes.map((f) => ({ id: (/^(G\d+)/.exec(f) || [])[1] || '', summary: f }))
      if (NEVER && (lastRound >= LAST_ROUND || (lastRound >= MAX_ROUNDS && !roomForExtraRound()))) {
        // no round left: the gated tree stands; the fixes reach the user marked unreviewed
        out.unreviewed_fixes = [...(out.unreviewed_fixes || []), ...gateFixes.map((f) => ({ ...f, unreviewed: true }))]
        out.production_changes = prod
      } else if (!NEVER && lastRound >= MAX_ROUNDS) {
        return stop('needs-user', gateStage, g, 'production code changed during the gate, after the last review round',
          { unreviewed_fixes: gateFixes, production_changes: prod, resume: { stage: 'user-fix', roundsDone: lastRound } })
      } else {
        phase('Review')
        const paused = await reviewLoop(lastRound + 1)
        if (paused) return paused
        phase('Gate')
        g = await decidedStage('gate-2', gatePrompt('gate-2'), { phase: 'Gate', schema: GATE, effort: 'medium', kind: 'gate' })
        if (blocking(g)) return blockedAt('gate-2', g)
        if (lowCount(g)) return lowCountAt('gate-2', g)
        if (!gatePassed(g)) return stop('failed', 'gate-2', g, 'gate fails after the review of the gate fix')
      }
    }
  }
  out.gate = gateNumbers(g)
  out.questions.push(...nonBlocking(g))
  out.agents = agentsUsed
  out.roundsDone = lastRound
  return out
}

let result
try {
  result = await main()
} catch (e) {
  if (e && (e.kind === 'infra' || e.kind === 'budget')) {
    result = { ...out, status: e.kind, stage: e.stage, error: e.error, agents: agentsUsed, resume: resumeAt(e.stage) }
  } else {
    throw e
  }
}
return result
