export const meta = {
  name: 'qb-verify',
  description: 'Run the Quest Board CI matrix locally in parallel on Haiku, plus a preflight check, and summarise',
  whenToUse: 'Before pushing or opening a PR, or to reproduce CI locally. args: {suites?: ["lint","checks","backend","bot","frontend","build"], selector?: string, preflight?: boolean}',
  phases: [
    { title: 'Run', detail: 'one Haiku test-runner per suite, plus a Sonnet preflight', model: 'haiku' },
  ],
}

const a = args || {}
const SUITES = a.suites && a.suites.length ? a.suites : ['lint', 'checks', 'backend', 'bot', 'frontend']
const selector = a.selector || ''
const doPreflight = a.preflight !== false

phase('Run')
log(`Suites: ${SUITES.join(', ')}${selector ? ` (selector: ${selector})` : ''}${doPreflight ? ' + preflight' : ''}`)

const runs = SUITES.map(s => () =>
  agent(
    `Run the "${s}" suite from the qb-test skill${selector ? ` with selector: ${selector}` : ''}. ` +
    `Use container/volume suffix "v${s}". Report in your standard SUITE block format.`,
    { label: `test:${s}`, phase: 'Run', agentType: 'qb-test-runner', model: 'haiku', effort: 'low' },
  ))

if (doPreflight) {
  runs.push(() =>
    agent('Run the preflight checklist for the current branch against origin/main. Skip item 4 (ruff): the lint suite covers it in parallel.',
      { label: 'preflight', phase: 'Run', agentType: 'qb-preflight', model: 'sonnet', effort: 'low' }))
}

const results = await parallel(runs)
const text = results.map(r => r || 'AGENT FAILED (no result)').join('\n\n')
const red = /\bFAIL\b|\bENV\b|NOT READY|AGENT FAILED/.test(text)
log(red ? 'Something is red; see the report.' : 'All green.')
return { green: !red, report: text }
