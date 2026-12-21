- **[repo] A cancelled e2e run's stack no longer outlives it on the CI
  runner.** Every service in `docker-compose.e2e.ci.yml` now carries
  `ci.forgejo.parent: ${HOSTNAME}`, the CI job container's ID, so the runners'
  orphan sweep removes the stack within about 10 minutes of a cancel, when the
  `if: always()` teardown never runs (Rhoving/iac-repo#560). It used to hold
  RAM on the runner for up to 6 hours.
