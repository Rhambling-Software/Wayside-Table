export const meta = {
  name: 'qb-verify',
  description: 'Run the Wayside Table test suites in parallel on Haiku, plus a preflight check, and summarise (wrapper over the global verify workflow)',
  whenToUse: 'Before pushing or opening a PR, or to reproduce CI locally. args: {suites?: ["lint","checks","backend","bot","frontend","build","synthetic"], selector?: string, preflight?: boolean}. Without suites it runs the profile default suites (lint, checks, backend, bot, frontend).',
  phases: [],
}

return await workflow('verify', args || {})
