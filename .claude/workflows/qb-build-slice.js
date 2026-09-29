export const meta = {
  name: 'qb-build-slice',
  description: 'Implement a planned Quest Board slice with Sonnet implementers, verify with Haiku tests, review on Opus, and run one fix pass',
  whenToUse: 'After the orchestrator has written the plan. args: {issue: number, branch: string, tasks: [{title, kind: "backend"|"frontend", spec}], suites?: [...], maxFixRounds?: number}',
  phases: [
    { title: 'Implement', detail: 'tasks in order on the branch, one Sonnet implementer each', model: 'sonnet' },
    { title: 'Verify', detail: 'Haiku test runners + Sonnet preflight + Opus diff review, in parallel' },
    { title: 'Fix', detail: 'one Sonnet fix pass over everything red, then re-verify', model: 'sonnet' },
  ],
}

const a = args || {}
if (!a.branch || !Array.isArray(a.tasks) || !a.tasks.length) {
  throw new Error('qb-build-slice needs args {issue, branch, tasks: [{title, kind, spec}]}; the orchestrator writes the plan first.')
}
const SUITES = a.suites && a.suites.length ? a.suites : ['lint', 'checks', 'backend', 'bot', 'frontend']
const MAX_FIX = typeof a.maxFixRounds === 'number' ? a.maxFixRounds : 1
const issueRef = a.issue ? ` for issue #${a.issue}` : ''

const REVIEW_SCHEMA = {
  type: 'object',
  properties: {
    findings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          severity: { type: 'string', enum: ['blocker', 'should-fix', 'nit'] },
          file: { type: 'string' },
          line: { type: 'number' },
          problem: { type: 'string' },
          fix: { type: 'string' },
        },
        required: ['severity', 'file', 'problem', 'fix'],
      },
    },
  },
  required: ['findings'],
}

// Implement: sequential on purpose. Tasks share one checkout, and parallel
// writers would race on files like changelog fragments and routers.
phase('Implement')
const built = []
for (const [i, t] of a.tasks.entries()) {
  const type = t.kind === 'frontend' ? 'qb-frontend' : 'qb-implementer'
  const r = await agent(
    `Branch: ${a.branch} (check it out if you're not on it; create it from origin/main if it doesn't exist)${issueRef}.\n` +
    `Task ${i + 1}/${a.tasks.length}: ${t.title}\n\n${t.spec}\n\n` +
    `Commit when done. Run only the tests for what you touched; the whole matrix runs afterwards.`,
    { label: `build:${i + 1} ${t.title}`.slice(0, 60), phase: 'Implement', agentType: type, model: 'sonnet', effort: 'medium' })
  built.push({ task: t.title, report: r || 'AGENT FAILED' })
  if (!r) log(`Task ${i + 1} returned nothing; continuing, and verify will show the damage.`)
}

async function verify(round) {
  const tests = SUITES.map(s => () => agent(
    `Run the "${s}" suite from the qb-test skill on the current checkout. Container/volume suffix "b${round}${s}".`,
    { label: `r${round} test:${s}`, phase: 'Verify', agentType: 'qb-test-runner', model: 'haiku', effort: 'low' }))
  const pre = () => agent('Preflight the current branch against origin/main. Skip item 4 (ruff is covered by the lint suite).',
    { label: `r${round} preflight`, phase: 'Verify', agentType: 'qb-preflight', model: 'sonnet', effort: 'low' })
  const review = () => agent(
    `Review \`git diff origin/main...HEAD\` on branch ${a.branch}${issueRef}. The intended change:\n` +
    a.tasks.map(t => `- ${t.title}: ${t.spec}`).join('\n') +
    `\n\nFind real defects only: correctness, missing or incorrect tests, cross-component contract drift, ` +
    `security/privacy, and violations of CLAUDE.md invariants. Skip style that ruff/eslint already cover. ` +
    `Cite file and line. Return an empty list if it's sound.`,
    { label: `r${round} review`, phase: 'Verify', schema: REVIEW_SCHEMA, effort: 'high' })
  const [rv, pf, ...ts] = await parallel([review, pre, ...tests])
  const testText = ts.map(x => x || 'AGENT FAILED').join('\n')
  const findings = (rv && rv.findings || []).filter(f => f.severity !== 'nit')
  const red = /\bFAIL\b|\bENV\b|AGENT FAILED/.test(testText) || /NOT READY/.test(pf || '') || findings.length > 0
  return { red, testText, preflight: pf || 'AGENT FAILED', findings, nits: (rv && rv.findings || []).filter(f => f.severity === 'nit') }
}

phase('Verify')
let v = await verify(0)
let round = 0
while (v.red && round < MAX_FIX) {
  round++
  phase('Fix')
  log(`Round ${round}: ${v.findings.length} review finding(s); tests/preflight ${/FAIL|ENV|NOT READY/.test(v.testText + v.preflight) ? 'red' : 'green'}.`)
  await agent(
    `Branch ${a.branch}${issueRef}. Fix everything below, commit, and rerun only the affected tests.\n` +
    `If a finding is wrong, don't "fix" it; say why in your report.\n\n` +
    `TEST RESULTS:\n${v.testText}\n\nPREFLIGHT:\n${v.preflight}\n\nREVIEW FINDINGS:\n` +
    v.findings.map(f => `- [${f.severity}] ${f.file}:${f.line || '?'}: ${f.problem} → ${f.fix}`).join('\n'),
    { label: `fix round ${round}`, phase: 'Fix', agentType: 'qb-implementer', model: 'sonnet', effort: 'medium' })
  phase('Verify')
  v = await verify(round)
}

return {
  green: !v.red,
  fixRounds: round,
  built,
  tests: v.testText,
  preflight: v.preflight,
  openFindings: v.findings,
  nits: v.nits,
}
