---
name: qb-deploy-dev
description: >-
  Deploy the current main of Quest Board to the dev host (docker-test,
  10.1.1.14) by git pull plus a compose rebuild, then verify version and
  health. Manual only.
disable-model-invocation: true
argument-hint: "[services to rebuild; default all]"
---

Deploy Quest Board to **dev**. This never touches prod (`docker-host`,
10.1.1.7). Prod deploys follow the "dev release first, then ask" rule and are
not part of this skill.

Dev facts:

- SSH alias `ai-dev-server` (user `claude`).
- Repo at `/home/claude/projects/Quest-Board`.
- Build-from-source compose, so the running `APP_VERSION` is whatever is
  checked out.
- The dev bot has no Discord token, so bot behaviour can't be verified here.
- Dev has real users and nothing outbound.

Steps (stop at the first failure and report it):

1. Confirm the commit to deploy: `git fetch origin main` locally, then note
   `git rev-parse --short origin/main`.
2. Pull on the host:
   `ssh -o BatchMode=yes ai-dev-server "cd ~/projects/Quest-Board && git pull --ff-only"`.
   A non-fast-forward means someone changed the host checkout. Stop and
   report it; don't reset.
3. Build and start:
   `ssh -o BatchMode=yes ai-dev-server "cd ~/projects/Quest-Board && docker compose up -d --build $ARGUMENTS"`.
   Run it in the background; it can take several minutes.
4. Verify:
   - `docker compose ps`: every service running or healthy.
   - `docker compose exec -T backend python -c "import app.version as v; print(v.APP_VERSION)"`
     matches the checked-out commit's `webapp/backend/app/version.py`.
   - `curl -s http://localhost:8000/ready` on the host returns ready.
   - `docker compose logs backend --since=3m | grep -iE "error|traceback"`:
     check nothing is new.
5. If the change seeds demo data, run the dev seed as its issue describes.

Report the deployed sha, the version, the service states and anything odd in
the logs.
