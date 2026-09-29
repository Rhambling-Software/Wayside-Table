---
name: qb-preflight
description: >-
  Pre-PR invariant check for a Quest Board branch against main: changelog
  fragment, bot contract version sync, ruff format, stray audio, migration
  heads, CATALOGUE coverage, and the CLAUDE.md "What NOT to do" list. Use
  before opening or merging a PR. Read-only.
argument-hint: "[branch or PR number; default current branch]"
context: fork
agent: qb-preflight
---

Run the preflight checklist for `$ARGUMENTS` (empty means the current branch)
against `origin/main`, and return the checklist block with a verdict.
