- **[repo] Changelog entries are now fragments in `changelog.d/`, gathered
  into `CHANGELOG.md` at release (#851).** Every PR used to add its bullet
  directly at the top of `[Unreleased]`'s section lists, which clashed
  between PRs merged close together. Now each PR adds a small file under
  `changelog.d/` instead; `make changelog` (`scripts/changelog.py assemble`)
  gathers them at release time, and `make changelog-check` (also run by CI)
  validates them. See `changelog.d/README.md`.
