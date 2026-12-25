---
name: qb-preflight
description: >-
  Pre-PR invariant check for a Wayside Table branch against main via the global
  preflight skill: changelog fragment, bot contract version sync, ruff,
  stray audio, migration heads, CATALOGUE coverage, and the CLAUDE.md "What NOT
  to do" list. Use before opening or merging a PR. Read-only.
argument-hint: "[branch or PR number; default current branch]"
context: fork
agent: preflight
---

Requested: `$ARGUMENTS` (empty means the current branch).

Follow the `preflight` skill with this project's `### Preflight`, `### Release`
and `### Repo` (CLAUDE.md, `## Project profile`).
