---
name: qb-ci-log
description: >-
  Fetch and extract the real failure from a red Wayside Table Forgejo Actions
  run via the global ci-log skill, cheaply on Haiku. Use whenever CI fails on a
  PR or branch, before theorising about the cause. Accepts a PR number, a run
  URL, or a branch name.
argument-hint: "<PR number | run URL | branch>"
context: fork
agent: ci-triage
---

Requested: `$ARGUMENTS` (empty means the newest run on the current branch).

Follow the `ci-log` skill. The repo is `Repo.forge` in this project's
`## Project profile` (CLAUDE.md).
