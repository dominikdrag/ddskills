// Runs ticket-workflow.js against mocked agents to check its control flow. Usage: node scripts/workflow_logic_test.mjs
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const src = readFileSync(join(here, 'ticket-workflow.js'), 'utf8').replace(/^export const meta/m, 'const meta')
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const body = new AsyncFunction('agent', 'parallel', 'phase', 'log', 'args', src)

const SHA = '0123456789abcdef0123456789abcdef01234567'
const base = { ticket: 'T-1', run: '/run', worktree: '/wt', base: SHA, effort: 'medium' }
const CHECKS = [{ command: 'verify test', exit_code: 0, executed_tests: 10, log: 'l' }]
const ACC = [{ criterion: 'c', met: true, proof: 'Test c' }]
const clean = { status: 'clean', snapshot_before: 's0', snapshot_after: 's0', ledger: [], fixes: [], open: [], checks: [] }
const gatePass = { status: 'pass', checks: CHECKS, executed_tests: 10, baseline_tests: 9, failures: [], fixes: [], production_changes: [] }
const ok = {
  implement: { status: 'done', changed_paths: ['a'], checks: [], acceptance: [], questions: [] },
  verify: { status: 'pass', checks: CHECKS, acceptance: ACC, failures: [], montage: ['m.png'], device_only: [] },
  'copy-check': { findings: [] },
  'review-r1': clean, 'review-r2': clean, 'review-r3': clean, 'review-r4': clean,
  gate: gatePass,
  'gate-2': gatePass,
  'verify-fix': { status: 'pass', checks: CHECKS, acceptance: ACC, failures: [] },
  'gate-fix': gatePass,
}

async function run(name, overrides, argOverrides = {}) {
  const calls = []
  const counts = {}
  const agent = async (prompt, opts) => {
    const stage = opts.label.replace(/^T-1 /, '')
    calls.push({ stage, model: opts.model, effort: opts.effort, prompt })
    counts[stage] = (counts[stage] || 0) + 1
    const v = stage in overrides ? overrides[stage] : ok[stage]
    if (v instanceof Error) throw v
    return typeof v === 'function' ? v(counts[stage]) : v
  }
  const parallel = async (thunks) => Promise.all(thunks.map((t) => t().catch(() => null)))
  let result
  try {
    result = await body(agent, parallel, () => {}, () => {}, { ...base, ...argOverrides })
  } catch (e) {
    result = { thrown: String(e.message || e) }
  }
  return { name, result, calls }
}

const fixed = (sev) => ({ ...clean, status: 'fixed', fixes: [{ id: 'F', severity: sev, summary: 's' }] })
const open = (sev, needsUser = false) => ({ ...clean, status: 'open', open: [{ id: 'O', severity: sev, title: 't', ours: 'a', theirs: 'b', needs_user: needsUser }] })
const failingGate = { status: 'fail', checks: CHECKS, executed_tests: 10, baseline_tests: 9, failures: ['t'], fixes: [], production_changes: [] }
const short = { ...gatePass, executed_tests: 5, baseline_tests: 9 }
const stages = (c) => c.map((x) => x.stage).join(',')
const Q = { question: 'which layout?', recommendation: 'the list', blocking: true }
const NEVER = { pause: 'never' }

const cases = [
  [await run('happy path', {}), (r, c) => r.status === 'ready' && stages(c) === 'implement,verify,review-r1,gate' && c.every((x) => x.model === 'opus') && c[0].effort === 'medium' && c[2].effort === 'high' && c[3].effort === 'medium'],
  [await run('verify fix', { verify: { status: 'fail', checks: CHECKS, acceptance: ACC, failures: ['x'] }, 'verify-fix': ok.verify }), (r) => r.status === 'ready'],
  [await run('verify pass with a failed check', { verify: { ...ok.verify, checks: [{ command: 'lint', exit_code: 1, log: 'l' }] } }), (r, c) => c.some((x) => x.stage === 'verify-fix')],
  [await run('verify-fix drops the criteria', { verify: { ...ok.verify, acceptance: [{ criterion: 'c', met: false, proof: '' }] }, 'verify-fix': { ...ok.verify, acceptance: [] } }), (r) => r.status === 'failed'],
  [await run('gate pass with a failed check', { gate: { ...gatePass, checks: [{ command: 'lint', exit_code: 1, log: 'l' }] } }), (r, c) => c.some((x) => x.stage === 'gate-fix')],
  [await run('gate itself changed production code (formatter)', { gate: { ...gatePass, production_changes: ['Src/A.swift'] } }), (r, c) => r.status === 'ready' && stages(c).endsWith('gate,review-r2,gate-2')],
  [await run('gate-fix paths without ids after the last round', { 'review-r1': fixed('P2'), 'review-r2': fixed('P2'), 'review-r3': fixed('P3'), gate: failingGate, 'gate-fix': { ...gatePass, production_changes: ['Src/A.swift'] } }), (r) => r.status === 'needs-user' && r.unreviewed_fixes[0].id === 'G1'],
  [await run('verify still failing', { verify: { status: 'fail', checks: CHECKS, acceptance: ACC, failures: ['x'] }, 'verify-fix': { status: 'fail', checks: CHECKS, acceptance: ACC, failures: ['x'] } }), (r) => r.status === 'failed' && r.resume.stage === 'verify-fix'],
  [await run('three rounds, P2 open', { 'review-r1': fixed('P1'), 'review-r2': open('P2'), 'review-r3': open('P2') }), (r) => r.status === 'needs-user' && r.resume.stage === 'user-fix' && r.open.length === 1],
  [await run('last-round P3 fix only', { 'review-r1': fixed('P2'), 'review-r2': fixed('P2'), 'review-r3': fixed('P3') }), (r) => r.status === 'ready' && r.unreviewed_fixes.length === 1],
  [await run('last-round P1 fix', { 'review-r1': fixed('P2'), 'review-r2': fixed('P2'), 'review-r3': fixed('P1') }), (r) => r.status === 'needs-user' && r.unreviewed_fixes.length === 1],
  [await run('P3 open after three rounds', { 'review-r1': open('P3'), 'review-r2': open('P3'), 'review-r3': open('P3') }), (r) => r.status === 'ready' && r.open_p3.length === 1],
  [await run('user item open', { 'review-r1': open('P3', true), 'review-r2': open('P3', true), 'review-r3': open('P3', true) }), (r) => r.status === 'needs-user'],
  [await run('clean in round 2', { 'review-r1': fixed('P1') }), (r, c) => r.status === 'ready' && !c.some((x) => x.stage === 'review-r3')],
  [await run('round 2 prompt reads earlier rounds', { 'review-r1': fixed('P1') }), (r, c) => /r1\.json to r1\.json/.test(c.find((x) => x.stage === 'review-r2').prompt)],
  [await run('review round blocked', { 'review-r1': { ...open('P1'), status: 'blocked', questions: [{ question: 'q', recommendation: 'r', blocking: true }] } }), (r) => r.status === 'blocked' && r.resume.stage === 'review' && r.resume.round === 1 && r.questions.length === 1],
  [await run('blocking question at implement', { implement: { ...ok.implement, questions: [{ question: 'q', recommendation: 'r', blocking: true }] } }), (r) => r.status === 'blocked' && r.stage === 'implement'],
  [await run('blocking question at gate', { gate: { ...gatePass, questions: [{ question: 'q', recommendation: 'r', blocking: true }] } }), (r) => r.status === 'blocked' && r.resume.stage === 'gate'],
  [await run('non-blocking questions collected', { 'review-r1': { ...clean, questions: [{ question: 'q', recommendation: 'r', blocking: false }] } }), (r) => r.status === 'ready' && r.questions.length === 1],
  [await run('dead agent twice', { implement: null }), (r, c) => r.status === 'infra' && r.resume.stage === 'implement' && c.length === 2],
  [await run('dead agent once', { implement: (n) => (n === 1 ? null : ok.implement) }), (r) => r.status === 'ready'],
  [await run('agent throws (token budget spent)', { verify: new Error('budget exhausted') }), (r) => r.status === 'infra' && r.resume.stage === 'verify'],
  [await run('agent throws outside parallel', { 'review-r1': new Error('budget exhausted') }), (r) => r.status === 'infra' && r.resume.stage === 'review' && /budget/.test(r.error)],
  [await run('gate fails twice', { gate: failingGate, 'gate-fix': failingGate }), (r) => r.status === 'failed' && r.resume.stage === 'gate-fix'],
  [await run('gate pass with zero tests', { gate: { ...gatePass, executed_tests: 0 } }), (r, c) => c.some((x) => x.stage === 'gate-fix')],
  [await run('low count alone skips gate-fix', { gate: short }), (r, c) => r.status === 'low-count' && stages(c).endsWith('review-r1,gate') && r.gate.executed_tests === 5 && r.gate.baseline_tests === 9 && r.resume.stage === 'gate'],
  [await run('tests removed on purpose lower the bar', { gate: { ...short, removed_tests: { count: 4, files: ['T.swift'], why: 'revert' } } }), (r, c) => r.status === 'ready' && r.gate.removed_tests.count === 4 && !c.some((x) => x.stage === 'gate-fix')],
  [await run('too few removed tests do not', { gate: { ...short, removed_tests: { count: 3, files: ['T.swift'], why: 'revert' } } }), (r) => r.status === 'low-count'],
  [await run('removed tests without files do not count', { gate: { ...short, removed_tests: { count: 4, files: [], why: '' } } }), (r) => r.status === 'low-count'],
  [await run('a failed check with a low count still goes to gate-fix', { gate: { ...failingGate, executed_tests: 5 } }), (r, c) => r.status === 'ready' && c.some((x) => x.stage === 'gate-fix')],
  [await run('low count after gate-fix keeps its production changes for review', { gate: failingGate, 'gate-fix': { ...short, fixes: ['G1: f'], production_changes: ['Src/A.swift'] } }), (r) => r.status === 'low-count' && r.resume.stage === 'gate-fix' && r.resume.roundsDone === 1 && r.production_changes.length === 1],
  [await run('low count in a gate that changed code resumes at gate-fix', { gate: { ...short, production_changes: ['Src/A.swift'] } }), (r) => r.status === 'low-count' && r.resume.stage === 'gate-fix'],
  [await run('low count in gate-2', { gate: { ...gatePass, production_changes: ['Src/A.swift'] }, 'gate-2': short }), (r) => r.status === 'low-count' && r.stage === 'gate-2' && r.resume.stage === 'gate'],
  [await run('gate compares in full unless project.md names a filter', {}), (r, c) => /full snapshot compare \(a filtered one only if project\.md names a filter/.test(c.find((x) => x.stage === 'gate').prompt) && /git diff <baseline\.sha>/.test(c.find((x) => x.stage === 'gate').prompt)],
  [await run('fullSnapshots compares in full', {}, { fullSnapshots: true }), (r, c) => !/filtered one/.test(c.find((x) => x.stage === 'gate').prompt)],
  [await run('focused iteration and one build cache; renders wait for a quiet machine', {}), (r, c) =>
    c.every((x) => /wait_quiet\.sh/.test(x.prompt) && x.prompt.includes('same checkout-local build cache')) &&
    ['implement', 'verify'].every((s) => {
      const { prompt } = c.find((x) => x.stage === s)
      return prompt.includes('category or scenario filter') && prompt.includes('Never repeat the full comparison')
    })],
  [await run('gate fixed, tests only', { gate: failingGate, 'gate-fix': { ...gatePass, fixes: ['f'] } }), (r, c) => r.status === 'ready' && !c.some((x) => x.stage === 'review-r2')],
  [await run('gate fix changed production code', { gate: failingGate, 'gate-fix': { ...gatePass, fixes: ['f'], production_changes: ['Src/A.swift'] } }), (r, c) => r.status === 'ready' && stages(c).endsWith('gate,gate-fix,review-r2,gate-2')],
  [await run('gate fix after the last round', { 'review-r1': fixed('P2'), 'review-r2': fixed('P2'), 'review-r3': fixed('P3'), gate: failingGate, 'gate-fix': { ...gatePass, fixes: ['f'], production_changes: ['Src/A.swift'] } }), (r) => r.status === 'needs-user' && r.stage === 'gate-fix'],
  [await run('resume user-fix', { 'user-fix': { status: 'done', fixes: [{ summary: 's' }], checks: [] } }, { resume: { stage: 'user-fix' } }), (r, c) => r.status === 'ready' && stages(c) === 'user-fix,gate'],
  [await run('resume user-fix, gate fix changes code', { 'user-fix': { status: 'done', fixes: [], checks: [] }, gate: failingGate, 'gate-fix': { ...gatePass, fixes: ['f'], production_changes: ['x'] } }, { resume: { stage: 'user-fix' } }), (r) => r.status === 'needs-user'],
  [await run('gate-fix after user-fix treats the user-decided tree as reviewed', { 'user-fix': { status: 'done', fixes: [], snapshot_after: 's1', checks: [] }, gate: failingGate }, { resume: { stage: 'user-fix' } }), (r, c) => /snapshot_after of \/run\/T-1\/user-fix\.json/.test(c.find((x) => x.stage === 'gate-fix').prompt) && /snapshot_after/.test(c[0].prompt)],
  [await run('lint uses scoped checks in every gate; negative controls stay out of checks',
    { gate: failingGate, 'gate-fix': { ...gatePass, fixes: ['f'], production_changes: ['Src/A.swift'] } }), (r, c) =>
    c.every((x) => /negative controls/.test(x.prompt)) && ['gate', 'gate-fix', 'gate-2'].every((stage) => {
      const { prompt } = c.find((x) => x.stage === stage)
      return prompt.includes(`tools/dev/lint-compare --base ${SHA} --evidence "/run/T-1/logs/${stage}-lint"`) &&
        prompt.includes('skip exporting') && prompt.includes('cleanup on exit') && !prompt.includes('git archive')
    })],
  [await run('resume review round 2', {},{ resume: { stage: 'review', round: 2 } }), (r, c) => c[0].stage === 'review-r2' && r.status === 'ready'],
  [await run('resume gate-fix', {}, { resume: { stage: 'gate-fix' } }), (r, c) => stages(c) === 'gate-fix'],
  [await run('resume verify-fix', {}, { resume: { stage: 'verify-fix' } }), (r, c) => stages(c) === 'verify-fix,review-r1,gate'],
  [await run('copy check runs beside verify', {}, { copyCheck: true }), (r, c) => r.status === 'ready' && c.some((x) => x.stage === 'copy-check') && !r.notes.length],
  [await run('copy check missing', { 'copy-check': null }, { copyCheck: true }), (r) => r.status === 'ready' && r.notes.length === 1],
  [await run('budget', { 'review-r1': fixed('P2'), 'review-r2': fixed('P2'), 'review-r3': fixed('P3') }, { maxAgents: 4 }), (r) => r.status === 'budget' && r.resume.stage === 'review' && r.resume.round === 3],
  [await run('verify pass with unmet criterion', { verify: { ...ok.verify, acceptance: [{ criterion: 'c', met: false, proof: '' }] } }), (r, c) => c.some((x) => x.stage === 'verify-fix') && r.status === 'ready'],
  [await run('gate fix, then ordinary rounds', { gate: failingGate, 'gate-fix': { ...gatePass, fixes: ['G1'], production_changes: ['x'] }, 'review-r2': fixed('P1') }), (r, c) => r.status === 'ready' && stages(c).endsWith('gate-fix,review-r2,review-r3,gate-2')],
  [await run('gate fix review leaves P3 open in round 2', { gate: failingGate, 'gate-fix': { ...gatePass, fixes: ['G1'], production_changes: ['x'] }, 'review-r2': open('P3') }), (r, c) => stages(c).includes('review-r3')],
  [await run('round count carried in resume', { gate: { ...gatePass, questions: [{ question: 'q', recommendation: 'r', blocking: true }] } }), (r) => r.status === 'blocked' && r.resume.stage === 'gate' && r.resume.roundsDone === 1],
  [await run('resume gate with roundsDone 1 allows review of a gate fix', { gate: failingGate, 'gate-fix': { ...gatePass, fixes: ['G1'], production_changes: ['x'] } }, { resume: { stage: 'gate', roundsDone: 1 } }), (r, c) => r.status === 'ready' && stages(c) === 'gate,gate-fix,review-r2,gate-2'],
  [await run('ready result carries roundsDone', {}), (r) => r.roundsDone === 1],
  [await run('bad resume round', {}, { resume: { stage: 'review', round: 4 } }), (r) => /resume.round/.test(r.thrown || '')],
  [await run('missing args', {}, { base: '' }), (r) => /args.base/.test(r.thrown || '')],
  // base must be a full commit id
  [await run('zero-padded short base rejected', {}, { base: '0000000000000000000000000abc1234' }), (r, c) => /full commit id/.test(r.thrown || '') && c.length === 0],
  [await run('short base rejected', {}, { base: 'abc1234' }), (r) => /full commit id/.test(r.thrown || '')],
  [await run('bad pause rejected', {}, { pause: 'sometimes' }), (r) => /args.pause/.test(r.thrown || '')],
  // pause: never
  [await run('never: implement question is decided on a second ask', { implement: (n) => (n === 1 ? { ...ok.implement, status: 'blocked', questions: [Q] } : ok.implement) }, NEVER),
    (r, c) => r.status === 'ready' && c.filter((x) => x.stage === 'implement').length === 2 && /Decide it now/.test(c[1].prompt)],
  [await run('never: agent that will not decide does not pause the ticket', { implement: { ...ok.implement, status: 'blocked', questions: [Q] } }, NEVER),
    (r) => r.status === 'ready' && r.questions.length === 1 && r.questions[0].undecided && !r.questions[0].blocking && r.notes.some((n) => /would not decide/.test(n))],
  [await run('never: verify that will not decide passes its question on and goes to verify-fix', { verify: { ...ok.verify, status: 'blocked', questions: [Q] } }, NEVER),
    (r, c) => r.status === 'ready' && stages(c).startsWith('implement,verify,verify,verify-fix') && r.questions.length === 1 && r.questions[0].undecided],
  [await run('never: verify-fix that will not decide still reports its question', { verify: { ...ok.verify, status: 'fail', failures: ['x'] }, 'verify-fix': { ...ok.verify, status: 'blocked', questions: [Q] } }, NEVER),
    (r) => r.status === 'failed' && r.stage === 'verify-fix' && r.questions.length === 1 && r.questions[0].undecided],
  [await run('never: gate-fix that will not decide still reports its question', { gate: failingGate, 'gate-fix': { ...gatePass, status: 'blocked', questions: [Q] } }, NEVER),
    (r) => r.status === 'failed' && r.stage === 'gate-fix' && r.questions.length === 1 && r.questions[0].undecided],
  [await run('never: hard-stop wording leaves local caches and the simulator out', {}, NEVER),
    (r, c) => c.every((x) => /external service or shared system/.test(x.prompt) && /local build caches and the run's simulator don't count/.test(x.prompt))],
  [await run('never: a hard stop still pauses', { implement: { ...ok.implement, status: 'blocked', questions: [{ ...Q, hard_stop: true }] } }, NEVER),
    (r, c) => r.status === 'blocked' && r.stage === 'implement' && c.length === 1],
  [await run('never: gate question decided', { gate: (n) => (n === 1 ? { ...gatePass, questions: [Q] } : gatePass) }, NEVER), (r) => r.status === 'ready'],
  [await run('never: P2 open after three rounds is decided, not asked', { 'review-r1': open('P2'), 'review-r2': open('P2'), 'review-r3': open('P2') }, NEVER),
    (r) => r.status === 'ready' && r.open_decided.length === 1 && !r.open],
  [await run('never: user item settled without pausing', { 'review-r1': open('P3', true), 'review-r2': open('P3', true), 'review-r3': open('P3', true) }, NEVER),
    (r) => r.status === 'ready' && r.open_decided.length === 1],
  [await run('never: last-round P1 fix gets one extra round', { 'review-r1': fixed('P2'), 'review-r2': fixed('P2'), 'review-r3': fixed('P1') }, NEVER),
    (r, c) => r.status === 'ready' && stages(c).endsWith('review-r3,review-r4,gate') && /extra review round 4/.test(c.find((x) => x.stage === 'review-r4').prompt)],
  [await run('never: extra round fixes again, no more rounds', { 'review-r1': fixed('P2'), 'review-r2': fixed('P2'), 'review-r3': fixed('P1'), 'review-r4': fixed('P1') }, NEVER),
    (r, c) => r.status === 'ready' && !c.some((x) => x.stage === 'review-r5') && r.unreviewed_fixes.every((f) => f.unreviewed)],
  [await run('never: no budget for the extra round', { 'review-r1': fixed('P2'), 'review-r2': fixed('P2'), 'review-r3': fixed('P1') }, { ...NEVER, maxAgents: 6 }),
    (r, c) => r.status === 'ready' && !c.some((x) => x.stage === 'review-r4') && r.unreviewed_fixes[0].unreviewed],
  [await run('never: gate fix after the last round is re-reviewed in the extra round', { 'review-r1': fixed('P2'), 'review-r2': fixed('P2'), 'review-r3': fixed('P3'), gate: failingGate, 'gate-fix': { ...gatePass, fixes: ['G1: f'], production_changes: ['Src/A.swift'] } }, NEVER),
    (r, c) => r.status === 'ready' && stages(c).endsWith('gate,gate-fix,review-r4,gate-2')],
  [await run('never: gate fix with no round left goes to the user unreviewed', { 'review-r1': fixed('P2'), 'review-r2': fixed('P2'), 'review-r3': fixed('P3'), gate: failingGate, 'gate-fix': { ...gatePass, fixes: ['G1: f'], production_changes: ['Src/A.swift'] } }, { ...NEVER, maxAgents: 8 }),
    (r) => r.status === 'ready' && r.unreviewed_fixes.some((f) => f.id === 'G1' && f.unreviewed) && r.production_changes.length === 1],
  [await run('never: resume into the extra round', {}, { ...NEVER, resume: { stage: 'review', round: 4 } }), (r, c) => c[0].stage === 'review-r4' && r.status === 'ready'],
  [await run('never: prompts carry decide-and-log, ask prompts do not', {}, NEVER), (r, c) => c.every((x) => /decision-log\.md/.test(x.prompt) && !/Stop-and-ask:/.test(x.prompt))],
  [await run('ask: prompts keep stop-and-ask', {}), (r, c) => c.every((x) => /Stop-and-ask:/.test(x.prompt) && !/decision-log\.md/.test(x.prompt))],
  // scope guard, review depth, simulator by label
  [await run('follow-ups and change maps reach the result', { 'review-r1': { ...clean, follow_ups: [{ title: 'old bug', rule: 'R', why: 'not asked' }], change_maps: ['/run/T-1/change-map-r1.md'] } }),
    (r) => r.follow_ups.length === 1 && r.change_maps.length === 1],
  [await run('review effort and rounds by ticket class', { 'review-r1': fixed('P2'), 'review-r2': open('P2') }, { maxRounds: 2, reviewEffort: 'medium' }),
    (r, c) => r.status === 'needs-user' && c.find((x) => x.stage === 'review-r1').effort === 'medium' && /REVIEW_EFFORT=medium/.test(c.find((x) => x.stage === 'review-r1').prompt)],
  [await run('simulator by label in every stage', {}, { simLabel: 'run-sim', udid: 'FIXED-UDID' }),
    (r, c) => c.every((x) => /sim_claim\.sh --label run-sim/.test(x.prompt) && !/FIXED-UDID/.test(x.prompt))],
]

let failed = 0
for (const [{ name, result, calls }, check] of cases) {
  let pass = false
  try { pass = check(result, calls) } catch { pass = false }
  if (!pass) failed++
  console.log(`${pass ? 'PASS' : 'FAIL'} ${name}${pass ? '' : ` -> ${JSON.stringify(result)} calls=${stages(calls)}`}`)
}
if (failed) {
  console.log(`${failed} case(s) failed`)
  process.exit(1)
}
console.log('all workflow logic cases passed')
