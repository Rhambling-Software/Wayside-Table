export const meta = {
  name: 'qb-review',
  description: 'Review a Wayside Table branch or PR by dimension on Sonnet, then have verifiers try to refute each finding (wrapper over the global review-branch workflow, plus the contract and frontend dimensions)',
  whenToUse: 'Before merging a non-trivial PR. args: {target?: "PR number or branch", base?: "origin/main", maxFindings?: number}',
  phases: [],
}

const a = args || {}
return await workflow('review-branch', {
  ...a,
  dimensions: [
    { key: 'contract', focus: 'the bot↔backend API contract: routers/bot.py vs api_client.py drift, BOT_CONTRACT_VERSION bumps, notify event shapes, Alembic migration correctness (downgrade, heads, seed data missing under create_all), and Celery task idempotency.' },
    { key: 'frontend', focus: 'React correctness (effects, keys, stale state), WCAG 2.2 AA (names, focus, contrast, target size), D20 (no explanatory callouts on frequent pages), plurals and empty states, and phone layout overflow. Skip this dimension (return []) if the diff has no frontend.' },
    // A caller's own dimensions are added, not replaced.
    ...(Array.isArray(a.dimensions) ? a.dimensions : []),
  ],
})
