- **[repo] The Claude Code setup is now a thin layer over a shared, user-level set (#1037).**
  Quest Board's test recipes, preflight checks, release rules, deploy facts and UI
  settings moved into a `## Project profile` section of `CLAUDE.md`. `/qb-test`,
  `/qb-ci-log`, `/qb-preflight`, `/qb-deploy-dev` and `/qb-render` keep their names
  but delegate to the global skills and agents, and `/qb-verify`, `/qb-review` and
  `/qb-build-slice` delegate to the global workflows. The `qb-test-runner`,
  `qb-ci-triage`, `qb-preflight` and `qb-render-check` agents are gone, replaced by
  the global `test-runner`, `ci-triage`, `preflight` and `render-check`. The pull
  request template now asks for a `changelog.d/` fragment instead of an edit to
  `CHANGELOG.md`.
