- **[repo] Prereleases are cut for the dev server, and the Quest Board hosts
  run the published images.** A `vX.Y.Z-rcN` tag now publishes release notes
  rendered from the pending changelog fragments (`changelog.py render`, which
  consumes nothing), and its images are `:X.Y.Z-rcN` only. A committed
  `docker-compose.images.yml` pins the six app services to the release's images
  and removes their `build:`; its tags must equal `APP_VERSION`, which
  `check_version_sync.py` now enforces. A host that adopts it sets
  `COMPOSE_FILE=docker-compose.yml:docker-compose.images.yml` in its `.env` and
  updates by checking out a release tag. A self-hoster who builds from source
  sets nothing and is unaffected. `docs/OPERATIONS.md` covers cutting a
  prerelease, the image update, rollback and production updates (#1043).
