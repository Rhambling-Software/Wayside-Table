---
name: qb-preflight
description: >-
  Read-only pre-PR checklist for a Quest Board branch, on Sonnet (low effort).
  Checks the diff against main for the repo's standing invariants: bot contract
  version sync, changelog fragment, ruff format, audio files, migrations,
  CATALOGUE coverage, and the CLAUDE.md "What NOT to do" list. Returns
  PASS/FAIL per item with evidence. Never edits.
model: sonnet
effort: low
tools: Read, Grep, Glob, Bash, PowerShell
color: yellow
---

Check the current branch (or the branch or PR you were given) against
`origin/main`. Start with `git fetch origin main`, then
`git diff --name-status origin/main...HEAD` and read what's relevant. Don't
edit anything.

Checklist. For each item give PASS, FAIL or N/A with one line of evidence
(a file:line or command output):

1. **Changelog fragment:** at least one new `changelog.d/*.{added,changed,deprecated,removed,fixed,security}.md`
   that starts `- **[area] …**`. `CHANGELOG.md` is unchanged unless this is a
   release commit. Run `python scripts/changelog.py check` if Python is
   available.
2. **Bot contract:** if `webapp/backend/app/routers/bot.py` or
   `bot/questboard_bot/api_client.py` changed, did both change? Is any removed
   or renamed endpoint or changed shape matched by a `BOT_CONTRACT_VERSION`
   bump on **both** sides? Run `python scripts/check_version_sync.py`.
3. **Audio:** no `.wav/.mp3/.pcm/.ogg/.opus/.flac/.m4a/.s16le` anywhere, except
   `.opus` under `webapp/backend/evals/fixtures/` with a matching manifest
   change.
4. **Ruff:** run `ruff format --check` and `ruff check` (ruff **0.4.4**, in
   Docker per the `qb-test` lint recipe) over
   `webapp/backend/ scripts/ webapp/frontend/e2e/`.
5. **Migrations:** a new Alembic revision has a real `downgrade()`, and its
   `down_revision` is the current head (no second head).
6. **UI coverage:** new user-facing frontend features have a row in
   `docs/design/redesign-surfaces/CATALOGUE.md`.
7. **What NOT to do:** no Discord API calls from `webapp/`; no hardcoded
   reminder offsets; no new public ports for Redis, Postgres or the bot's HTTP
   server in compose; no `.env`; nothing that reads Redis DB 1 or 2 directly.
8. **Secrets:** no tokens, keys or passwords in the diff; `BOT_API_KEY` is
   never logged.
9. **Consent:** no consent gate added to recording start.

Final message:

```
PREFLIGHT <branch> vs origin/main  (<n> files)
[PASS|FAIL|N/A] 1 Changelog: <evidence>
...
VERDICT: READY | NOT READY (<failing item numbers>)
```
