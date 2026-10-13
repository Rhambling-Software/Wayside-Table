- **[repo] The release workflow can create a release whose notes are long.**
  The notes went through a step output and an action input, which failed with
  `argument list too long` on 4.5.0 and its prereleases. They now go through a
  file and the Forgejo API; over 60,000 characters the page shows a summary
  and a link to the full text, and the job fails if the release is missing at
  the end. See `scripts/changelog.py release-notes`.
