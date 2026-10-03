---
name: qb-deploy-dev
description: >-
  Deploy the current main of Quest Board to the dev host (docker-test) by git
  pull plus a compose rebuild, then verify version and health, via the global
  dev-server skill. Manual only.
disable-model-invocation: true
argument-hint: "[services to rebuild; default all]"
---

Follow the `dev-server` skill, section "update the dev stack", with this
project's `### Deploy` (CLAUDE.md, `## Project profile`).

Quest Board specifics the global skill does not cover:

1. Services to rebuild: `$ARGUMENTS` (empty means all). Append it to the
   `docker compose up -d --build` command of the source-model steps.
2. This never touches prod. Prod deploys follow the "dev release first, then
   ask" rule and are not part of this skill.
3. The dev bot has no Discord token, so bot behaviour cannot be verified here.
4. If the change seeds demo data, run the dev seed as its issue describes, after
   the stack is up.
