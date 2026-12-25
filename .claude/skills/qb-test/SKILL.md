---
name: qb-test
description: >-
  Run Wayside Table's test suites (backend pytest, synthetic harness, ruff lint
  and format, frontend eslint and vitest, frontend prod build, bot tests, and
  changelog/version checks) via the global run-tests skill, using the recipes in
  this project's profile. Use before pushing, when asked to run or verify
  tests, or to reproduce a red CI job. Takes an optional suite:
  backend|synthetic|lint|frontend|build|bot|checks|all, plus optional
  pytest/vitest selectors.
argument-hint: "[backend|synthetic|lint|frontend|build|bot|checks|all] [test selector]"
context: fork
agent: test-runner
---

Requested: `$ARGUMENTS` (empty means all).

Follow the `run-tests` skill with this project's `### Test recipes`
(CLAUDE.md, `## Project profile`).
