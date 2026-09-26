# changelog.d/

`CHANGELOG.md`'s `## [Unreleased]` section is assembled from the fragment
files in this directory rather than edited directly — direct edits clash
between PRs that merge close together, since every PR was fighting over the
same few lines at the top of the same list.

## Adding an entry (every PR)

Add one file here: `changelog.d/<slug>.<section>.md`.

- **`<slug>`** — anything unique. Prefer the issue number first, e.g.
  `851-changelog-fragments`.
- **`<section>`** — one of `added`, `changed`, `deprecated`, `removed`,
  `fixed`, `security`, matching `CHANGELOG.md`'s own `**Added**`,
  `**Changed**`, `**Fixed**` and so on headings.
- **Content** — the bullet exactly as it should appear in `CHANGELOG.md`:
  markdown starting `- **[webapp] …**` (or `[bot]`, `[docs]`, `[repo]`, and
  so on), with any continuation lines indented two spaces, as in the file
  today. One file may hold more than one bullet.

Example, `changelog.d/851-changelog-fragments.changed.md`:

```markdown
- **[repo] Changelog entries are now fragments in `changelog.d/`, gathered
  into `CHANGELOG.md` at release (#851).** Direct edits to `[Unreleased]`
  used to clash between PRs merged close together; see
  `changelog.d/README.md`.
```

Run `make changelog-check` (or `python scripts/changelog.py check`) to
validate your fragment's filename and content before opening a PR. CI runs
the same check.

## At release time

Run `make changelog` (or `python scripts/changelog.py assemble`). It moves
every fragment's bullets into `CHANGELOG.md` under `## [Unreleased]` — each
into its own section, creating the heading if it doesn't exist yet, appended
after whatever bullets are already there — then deletes the fragments.
Commit the result, then write the `## [X.Y.Z] — YYYY-MM-DD` version header
above it as usual. See `docs/OPERATIONS.md` → "Cutting a Release".

Add `--dry-run` to print the resulting `CHANGELOG.md` without writing or
deleting anything.
