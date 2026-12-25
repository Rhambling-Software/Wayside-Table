---
name: qb-deploy-dev
description: >-
  Deploy a Wayside Table release or prerelease tag to the dev host (docker-test)
  from the published images (git checkout of the tag, compose pull and up), then
  verify version and health, via the global dev-server skill. Run it when the
  owner asks for a dev deploy, by command or in words. Never prod.
argument-hint: "[version to deploy, e.g. 4.5.0-rc1; default the newest prerelease or release tag]"
---

Follow the `dev-server` skill, section "update the dev stack", with this
project's `### Deploy` (CLAUDE.md, `## Project profile`). The model is `image`.

Wayside Table specifics the global skill does not cover:

1. `$ARGUMENTS` is the version to deploy (without the `v`). Empty means the
   newest prerelease or release tag (`git fetch --tags`, then
   `git tag --sort=-v:refname | head`). Say which tag you chose before deploying.
2. The deploy, in the dev path, is
   `git fetch --tags && git checkout v<version>`, then
   `docker compose pull && docker compose up -d`. The tag's checkout carries both
   compose files, and the host's `.env` names `docker-compose.images.yml` in
   `COMPOSE_FILE`, so the global skill's compose-file copy step is replaced by
   the checkout. Never build from source on this host.
3. Verify with the profile's version probe, or
   `curl -s http://localhost:18081/api/meta`, which must report the version you
   deployed.
4. This never touches prod. Prod deploys follow the "dev release first, then
   ask" rule and are not part of this skill.
5. The dev bot has no Discord token, so bot behaviour cannot be verified here.
6. If the change seeds demo data, run the dev seed as its issue describes, after
   the stack is up.
