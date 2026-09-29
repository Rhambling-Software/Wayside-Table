export const meta = {
  name: 'qb-review',
  description: 'Review a Quest Board branch or PR by dimension on Sonnet, then have Opus try to refute each finding',
  whenToUse: 'Before merging a non-trivial PR. args: {target?: "PR number or branch", base?: "origin/main"}',
  phases: [
    { title: 'Find', detail: 'four Sonnet reviewers, one per dimension', model: 'sonnet' },
    { title: 'Verify', detail: 'one skeptical Opus verifier per unique finding' },
  ],
}

const a = args || {}
const target = a.target ? String(a.target) : 'the current branch'
const base = a.base || 'origin/main'
const how = /^\d+$/.test(target)
  ? `PR #${target} in rbrooks/Quest-Board (fetch its diff with mcp__forgejo__get_pull_request_diff, or check out its head branch)`
  : `${target} (\`git fetch origin main\`, then \`git diff ${base}...HEAD\`)`

const FINDINGS = {
  type: 'object',
  properties: {
    findings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          file: { type: 'string' },
          line: { type: 'number' },
          title: { type: 'string' },
          scenario: { type: 'string', description: 'concrete input/state → wrong result' },
          severity: { type: 'string', enum: ['high', 'medium', 'low'] },
        },
        required: ['file', 'title', 'scenario', 'severity'],
      },
    },
  },
  required: ['findings'],
}
const VERDICT = {
  type: 'object',
  properties: {
    real: { type: 'boolean' },
    reason: { type: 'string' },
    fix: { type: 'string' },
  },
  required: ['real', 'reason'],
}

const DIMENSIONS = [
  { key: 'correctness', focus: 'logic errors, async/transaction misuse, off-by-one, null handling, and error paths that return a stack trace instead of {"detail": ...}. Also tests that would pass even if the code were wrong.' },
  { key: 'contract', focus: 'the bot↔backend API contract: routers/bot.py vs api_client.py drift, BOT_CONTRACT_VERSION bumps, notify event shapes, Alembic migration correctness (downgrade, heads, seed data missing under create_all), and Celery task idempotency.' },
  { key: 'security', focus: 'authz on every new route (GM vs player vs public), data leaking to the wrong campaign or user, secrets in logs, X-Bot-Key handling, file upload handling, SSRF on configurable URLs, audio/transcript privacy (nothing reaches Discord before GM approval), and Redis DB 1/2 misuse.' },
  { key: 'frontend', focus: 'React correctness (effects, keys, stale state), WCAG 2.2 AA (names, focus, contrast, target size), D20 (no explanatory callouts on frequent pages), plurals and empty states, and phone layout overflow. Skip this dimension (return []) if the diff has no frontend.' },
]

phase('Find')
const found = await parallel(DIMENSIONS.map(d => () => agent(
  `Review ${how}. Your dimension is ${d.key}: ${d.focus}\n` +
  `Report only defects you can tie to a line in the diff and a concrete failure scenario. No style nits. Return [] if you find nothing.`,
  { label: `find:${d.key}`, phase: 'Find', schema: FINDINGS, model: 'sonnet', effort: 'medium' })))

// Barrier on purpose: dedup across dimensions before paying for Opus verifiers.
const seen = new Map()
for (const r of found.filter(Boolean)) {
  for (const f of r.findings) {
    const k = `${f.file}:${f.line || 0}`
    if (!seen.has(k) || (seen.get(k).severity !== 'high' && f.severity === 'high')) seen.set(k, f)
  }
}
const unique = [...seen.values()]
log(`${unique.length} unique finding(s) to verify`)
if (!unique.length) return { confirmed: [], rejected: [] }

phase('Verify')
const judged = await parallel(unique.map(f => () => agent(
  `A reviewer claims a defect in ${how}:\n${f.file}:${f.line || '?'}: ${f.title}\nScenario: ${f.scenario}\n\n` +
  `Read the actual code and try to REFUTE it. Is the scenario reachable? Is it already handled elsewhere? ` +
  `Set real=true only if you can't refute it. If it's real, give a one-line fix.`,
  { label: `verify:${f.file.split('/').pop()}:${f.line || ''}`, phase: 'Verify', schema: VERDICT, effort: 'high' })
  .then(v => ({ ...f, verdict: v }))))

const done = judged.filter(Boolean)
return {
  confirmed: done.filter(f => f.verdict && f.verdict.real),
  rejected: done.filter(f => f.verdict && !f.verdict.real).map(f => ({ file: f.file, line: f.line, title: f.title, why: f.verdict.reason })),
}
