- **[repo] A shared Claude Code setup for tiered delegation (#935).** Specialist
  agents in `.claude/agents/`: `qb-implementer` and `qb-frontend` (Sonnet,
  medium effort), `qb-preflight` and `qb-render-check` (Sonnet, low), and
  `qb-test-runner` and `qb-ci-triage` (Haiku, low). Skills: `/qb-test`,
  `/qb-ci-log`, `/qb-render`, `/qb-preflight` and `/qb-deploy-dev`. Workflows:
  `/qb-verify`, `/qb-build-slice` and `/qb-review`. The local CI recipes now
  build test images from the Dockerfile's `backend-dev` and `bot-dev` targets,
  so they can no longer go stale.
