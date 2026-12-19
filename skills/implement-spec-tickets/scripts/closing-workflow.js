export const meta = {
  name: 'close-ticket-run',
  description: 'Closing checks for a ticket run: full gate and screen sweep on the branch tip, plus a report-only cross-ticket review',
  phases: [
    { title: 'Gate', detail: 'full suite and full snapshot compare on the tip, then the screen sweep' },
    { title: 'Review', detail: 'report-only review of the whole branch' },
  ],
}

// Launched once by the main loop of the implement-spec-tickets skill, after the last ticket is committed and the worktree is clean:
//   Workflow({ scriptPath: '<RUN>/bin/closing-workflow.js', args })
// args: run, worktree, target (branch the run merges into), tip (full HEAD commit id the checks must cover),
//       model (default 'opus'), sweep (true when the run changed screens; default false),
//       simLabel (the run's simulator claim label: stages re-claim by label with RUN/bin/sim_claim.sh)
// Writes RUN/closing/{gate,sweep,review}.json. Returns { status: 'ready' | 'failed' | 'mismatch' | 'infra', gate, sweep, review }.

const A = args || {}
for (const k of ['run', 'worktree', 'target', 'tip']) {
  if (!A[k]) throw new Error(`args.${k} is required`)
}
if (!/^(?:[0-9a-f]{40}|[0-9a-f]{64})$/.test(String(A.tip))) {
  throw new Error(`args.tip must be a full commit id (40 hex characters), got ${JSON.stringify(A.tip)}: use \`git rev-parse HEAD\``)
}
const RUN = A.run
const C = `${A.run}/closing`
const BIN = `${A.run}/bin`
const MODEL = A.model || 'opus'

const STR = { type: 'string' }
const STRS = { type: 'array', items: STR }
const CHECK = {
  type: 'object',
  properties: { command: STR, exit_code: { type: 'integer' }, executed_tests: { type: 'integer' }, log: STR },
  required: ['command', 'exit_code', 'log'],
}
const GATE = {
  type: 'object',
  properties: {
    status: { type: 'string', enum: ['pass', 'fail', 'mismatch'] }, checks: { type: 'array', items: CHECK },
    executed_tests: { type: 'integer' }, baseline_tests: { type: 'integer' }, failures: STRS, notes: STR,
    removed_tests: { type: 'object', properties: { count: { type: 'integer' }, files: STRS, why: STR }, required: ['count', 'files', 'why'] },
  },
  required: ['status', 'checks', 'executed_tests', 'baseline_tests', 'failures'],
}
const SWEEP = {
  type: 'object',
  properties: { status: { type: 'string', enum: ['pass', 'issues', 'mismatch'] }, montage: STRS, issues: STRS, notes: STR },
  required: ['status', 'montage', 'issues'],
}
const REPORT = {
  type: 'object',
  properties: {
    status: { type: 'string', enum: ['clean', 'report', 'mismatch'] },
    agreed: { type: 'array', items: { type: 'object', properties: { id: STR, severity: STR, title: STR, file: STR, fix: STR }, required: ['id', 'severity', 'title'] } },
    open: { type: 'array', items: { type: 'object', properties: { id: STR, severity: STR, title: STR, ours: STR, theirs: STR }, required: ['id', 'severity', 'title', 'ours', 'theirs'] } },
    thread_id: STR, notes: STR,
  },
  required: ['status', 'agreed', 'open'],
}

const common = (stage, file) => `You run the closing ${stage} of a multi-ticket implementation run inside a Claude Code workflow.
Read ${RUN}/project.md (commands and rules) and ${RUN}/decisions.md (settled answers) first. Reuse the same checkout-local build cache from project.md. Work in ${A.worktree}, whose HEAD must be ${A.tip} with a clean working tree: confirm the checkout, branch, tip and status with \`${BIN}/state.py check-worktree "$PWD"\`, \`git rev-parse HEAD\` and \`git status --porcelain\` when you start and again before you return. On any mismatch return status "mismatch" and name it in notes.
This stage changes no tracked file and writes no git state; the main session owns commits.${A.simLabel ? ` Before the first simulator command, run \`${BIN}/sim_claim.sh --label ${A.simLabel}\` and use the UDID it prints; never a UDID from project.md or memory.` : ''} Long commands run in the background, each in its own Bash call: start with \`${BIN}/bg.sh ${C}/logs/<name> -- <command>\`, then wait with \`${BIN}/wait.sh ${C}/logs/<name> 540\` in a Bash call with timeout 600000. wait.sh returns within 5 seconds of the job ending, so never put \`sleep\` before it or in the same call as bg.sh, and never loop wait.sh inside one call. On RUNNING, call it again; DIED means read the log and start the job again. Never run a snapshot render while another build, test run or render is running. Right before each render run the stop-app step project.md names, then \`${BIN}/wait_quiet.sh\` once, in a Bash call with timeout 600000; on BUSY render anyway and give the load in notes. When a compare drifts, compare at most once more; when only snapshots project.md lists as known flakes drifted, on screens the run did not change, record the check with exit_code 0 and give the real exit code and the flakes in notes.
Write your result object as JSON to ${file} before you return.`

const gatePrompt = () => `${common('gate', `${C}/gate.json`)}

Run the full gate project.md configures on the tip: the full test suite, the full snapshot compare and the string-catalog and localization checks when the project has them, format and lint in check-only mode; list each check once, with its final result. Report baseline.tests from ${RUN}/state.json as baseline_tests. When fewer tests ran, report under removed_tests how many test cases \`git diff <baseline.sha> ${A.tip}\` (baseline.sha from the same file) removes on purpose, their files and why. Re-run a failing test once on its own to tell a flake from a real failure. Return "pass" only when every check passed with proof and the executed count plus the removed tests is at least the baseline.`

const sweepPrompt = () => `${common('screen sweep', `${C}/sweep.json`)}

Render the screens the run added or changed (the tickets in ${RUN}/state.json marked ui) in a second shipped language, at a large accessibility text size, and on the 12-hour clock, as project.md describes. Make one montage per condition, list the paths under montage, and list every clipped, overlapping, untranslated or misformatted element under issues with the screen and condition.`

const reviewPrompt = () => `${common('cross-ticket review', `${C}/review.json`)}

Follow ${RUN}/review-negotiation.md in its report-only form: the scope is \`git diff $(git merge-base ${A.target} ${A.tip}) ${A.tip}\`, the folder for reviewer files is ${C}/reviewer, and you look for defects that cross tickets (one ticket's change breaking another's behaviour, inconsistent data handling, missing migrations or strings). Judge and settle findings as usual, reply once where you disagree, and apply no fixes. Return "clean" when nothing was agreed or left open, otherwise "report" with the agreed findings and the open items with both positions.`

async function run(name, prompt, schema, effort, ph) {
  for (let attempt = 1; attempt <= 2; attempt++) {
    let r
    try {
      r = await agent(prompt, { label: `closing ${name}`, phase: ph, schema, model: MODEL, effort })
    } catch (e) {
      return { infra: String((e && e.message) || e) }
    }
    if (r) return r
    log(`closing ${name}: no result (attempt ${attempt})`)
  }
  return { infra: 'agent returned no result twice' }
}

phase('Gate')
const [checks, review] = await parallel([
  async () => {
    const gate = await run('gate', gatePrompt(), GATE, 'medium', 'Gate')
    if (gate.infra || gate.status !== 'pass' || !A.sweep) return { gate, sweep: null }
    const sweep = await run('sweep', sweepPrompt(), SWEEP, 'medium', 'Gate')
    return { gate, sweep }
  },
  () => run('review', reviewPrompt(), REPORT, 'high', 'Review'),
])

const gate = checks && checks.gate
const sweep = checks && checks.sweep
const infra = !gate || !!gate.infra || !!(sweep && sweep.infra) || !review || !!review.infra
const removed = gate && gate.removed_tests && (gate.removed_tests.files || []).length ? Math.max(0, gate.removed_tests.count) : 0
const gateOk = gate && !gate.infra && gate.status === 'pass' && gate.executed_tests > 0 && !(gate.failures || []).length &&
  (gate.checks || []).length > 0 && gate.checks.every((c) => c.exit_code === 0) &&
  (!gate.baseline_tests || gate.executed_tests + removed >= gate.baseline_tests)
const mismatch = [gate, sweep, review].some((x) => x && x.status === 'mismatch')
return {
  status: infra ? 'infra' : mismatch ? 'mismatch' : gateOk ? 'ready' : 'failed',
  gate: gate && { status: gate.status, executed_tests: gate.executed_tests, baseline_tests: gate.baseline_tests, removed_tests: gate.removed_tests, failures: gate.failures, infra: gate.infra },
  sweep: sweep && { status: sweep.status, montage: sweep.montage, issues: sweep.issues, infra: sweep.infra },
  review: review && { status: review.status, agreed: review.agreed, open: review.open, infra: review.infra },
  files: C,
}
