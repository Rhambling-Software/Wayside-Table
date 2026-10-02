export const meta = {
  name: 'qb-build-slice',
  description: 'Implement a planned Quest Board slice with Sonnet implementers (qb-implementer, qb-frontend), verify with the project test suites, preflight and review, and run one fix pass (wrapper over the global build-slice workflow)',
  whenToUse: 'After the orchestrator has written the plan, on the branch it has already checked out. args: {issue: number, branch: string, tasks: [{title, kind: "backend"|"frontend", spec}], suites?: [...], maxFixRounds?: number}. Without suites it verifies the profile's default suites (lint, checks, backend, bot, frontend).',
  phases: [],
}

const a = args || {}
if (!a.branch || !Array.isArray(a.tasks) || !a.tasks.length) {
  throw new Error('qb-build-slice needs args {issue, branch, tasks: [{title, kind, spec}]}; the orchestrator writes the plan first.')
}
if (typeof a.maxFixRounds === 'number' && a.maxFixRounds !== 1) {
  log(`maxFixRounds=${a.maxFixRounds} ignored: the global build-slice workflow always runs one fix round.`)
}

// The global workflow tells implementers they are already on the branch the
// orchestrator prepared and must not switch, so the branch and the issue go
// into the task spec as context, not as a checkout instruction.
const issueRef = a.issue ? ` for issue #${a.issue}` : ''
const context = `Branch: ${a.branch}${issueRef}. The orchestrator has prepared the checkout: stay on it.\n\n`

return await workflow('build-slice', {
  implementer: 'qb-implementer',
  // No suites given: the global workflow runs the profile's "default suites".
  ...(Array.isArray(a.suites) && a.suites.length ? { suites: a.suites } : {}),
  dimensions: [
    { key: 'contract', focus: 'the bot↔backend API contract: routers/bot.py vs api_client.py drift, BOT_CONTRACT_VERSION bumps, notify event shapes, Alembic migration correctness (downgrade, heads, seed data missing under create_all), and Celery task idempotency.' },
    { key: 'frontend', focus: 'React correctness (effects, keys, stale state), WCAG 2.2 AA (names, focus, contrast, target size), D20 (no explanatory callouts on frequent pages), plurals and empty states, and phone layout overflow. Skip this dimension (return []) if the diff has no frontend.' },
  ],
  tasks: a.tasks.map(t => ({
    title: t.title,
    spec: context + t.spec,
    ...(t.kind === 'frontend' ? { agentType: 'qb-frontend' } : {}),
  })),
})
