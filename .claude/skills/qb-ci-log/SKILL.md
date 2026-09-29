---
name: qb-ci-log
description: >-
  Fetch and extract the real failure from a red Quest Board Forgejo Actions
  run, cheaply on Haiku. Use whenever CI fails on a PR or branch, before
  theorising about the cause. Accepts a PR number, a run URL, or a branch name.
argument-hint: "<PR number | run URL | branch>"
context: fork
agent: qb-ci-triage
---

Triage the failing CI for: `$ARGUMENTS` (empty means the newest run on the
current branch; get the branch with `git branch --show-current`).

Follow your agent instructions: find the run, list its jobs, pull the tail of
each failed job's log, and return the verbatim error block for each one.
