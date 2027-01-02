# Wayside Table

Wayside Table, formerly Quest Board, is a self-hosted hub for tabletop RPG groups. It brings scheduling, Discord coordination, session recording and summaries, the campaign wiki and character sheets into one place, instead of spreading them across calendars, chat logs and wikis.

The main copy is at [git.rhoving.com](https://git.rhoving.com/rbrooks/Wayside-Table). The same code and final releases are on [GitHub](https://github.com/Rhambling-Software/Wayside-Table), which is the place to [report a problem or suggest an idea](CONTRIBUTING.md).

## Read this first

- [Production operations](docs/OPERATIONS.md)
- [Development guide](docs/DEVELOPMENT.md)
- [OIDC, Discord and Foundry integrations](docs/INTEGRATIONS.md)
- [API reference](docs/API.md)
- [Contributing](CONTRIBUTING.md)
- [Roadmap](https://git.rhoving.com/rbrooks/Wayside-Table/milestones): open work is tracked in Forgejo milestones and issues
- [Completed roadmap work](docs/ROADMAP-COMPLETED.md)

The links above are for whoever runs the deployment. The guides for GMs and
players are in the app, at `/help/gm` and `/help/player`. They're public, so a
link works before the reader has an account. Their source is
[`webapp/frontend/src/help/`](webapp/frontend/src/help/).

## What it does

- Sign-in with a code by email, with an OIDC provider like Authentik, Keycloak or Google, or with either. No passwords. With only a provider, the front page's Sign in goes straight to it in one click.
- Session scheduling in vote, direct and tentative modes, with a voting grid for each session. A GM can confirm any proposed time, not only the top vote.
- Reminders for each campaign, with configurable offsets, delivered through the Discord bot or a webhook
- Discord reaction voting, attendance RSVP, account linking, and bot commands such as `/next`, `/recap`, `/note`, `/ask` and `/record`
- Session recording, two ways. The Discord bot records each speaker on their own track. For a table in one room, the browser records from a device microphone, or takes a file, and the GM names the voices before the summary is written. Wayside Table transcribes the audio, a GM reviews and approves it, and an AI writes the summary.
- In-person tables: a TV or tablet at `/screen`, paired by a code and needing no sign-in, shows handouts, the turn order, and the table's lines and veils. The GM runs turns in Table mode, or follows Foundry's combat. Handouts print for a table without devices.
- Session pages with private player notes, notes shared by the GM, calendar export links and attendance tracking, on dashboards that fit a phone
- Campaign journals that combine session history, recaps and public notes into one readable record
- Campaign milestones for major events, with linked sessions and dates
- Campaign analytics for attendance, participation, and session cadence
- A campaign wiki with pages, relationships, sidebar fields, timeline events, aliases, version history and search
- Character pages in the wiki, with owners, private character notes, links to other pages, and public pages that the player can edit
- Approved session recordings turn into wiki suggestions and relationship updates that a GM reviews before anything changes
- A GM Workbench of AI tools that draw on the campaign: read-aloud descriptions, rumor mills, random tables, loot parcels, instant NPCs, session prep sheets and story-arc suggestions. A GM reviews all of it before it reaches the wiki.
- A Session Reference Shelf for live play: a board of generated content and pinned wiki pages that keeps the positions you drop them in, with cards you can read at a glance, a "now playing" spotlight, Ctrl-K search, named scenes to switch between, and a note on each card for tonight
- Reveal to the table, which shows a card's player-safe side to your players in Wayside Table, on the shared screen or as a Discord embed. The rest of the card stays GM-only.
- An end-of-session sweep for tonight's improvised content. A GM promotes each card to the wiki with an AI draft, carries it to the next session, or discards it. The next session opens with a recap, the open threads and the cards carried over.
- Character sheets for Pathfinder 2e, D&D 5e and Honey Heist, laid out like the official paper sheets, with level-up and the campaign's optional rules
- Foundry VTT: pair a world, then send NPCs, creatures, wiki pages and characters to it, keep linked sheets in step both ways, record what happens at play, and carry Foundry's combat into Turns
- A rules library and content packs: import content you hold (Foundry, 5etools, Open5e, Dungeon Master's Vault or Wayside Table's own format) or fetch an SRD starter pack
- A name generator and Fill it in, which makes up people, places and companies for the GM

## Production quick start

### 1. Clone and configure

```bash
git clone https://git.rhoving.com/rbrooks/Wayside-Table.git wayside-table
cd wayside-table
cp .env.example .env
```

Update `.env` for your real deployment values. At minimum:

- set `APP_URL` and `QUESTBOARD_PUBLIC_URL` to your public URL
- to use an identity provider, set `OIDC_REDIRECT_URI` to `https://your-domain/auth/callback`
- set strong values for `SECRET_KEY`, `POSTGRES_PASSWORD`, `POSTGRES_MIGRATE_PASSWORD`, and `BOT_API_KEY`
- set your OIDC provider settings, or leave all four blank to sign people in with emailed codes
- add `DISCORD_BOT_TOKEN` if you want bot features enabled

The full environment reference lives in `.env.example`.

### 2. Start the stack

```bash
docker compose up -d
```

Or:

```bash
make up
```

### 3. Migrate the database

A one-shot `migrate` service applies `alembic upgrade head` when the stack starts, before `backend`, `worker` and `beat` come up. There's no manual step on a first install.

For a risky migration, run the guarded path before `docker compose up -d`:

```bash
make migrate-safe
```

It:

- runs a schema sanity preflight
- writes an immediate `pg_dump` snapshot under `/app/backups`
- applies `alembic upgrade head`

### 4. Put it behind a reverse proxy

Wayside Table expects external TLS termination. Point your reverse proxy at the frontend HTTP port exposed by the stack.

### 5. Finish app configuration

- sign in (with emailed codes only, the first code is in the backend's log: see [Signing in](docs/INTEGRATIONS.md#signing-in))
- set the bot's address and key under Admin → Discord, and the transcription and AI models under Admin → AI models
- set each campaign's Discord server and channel in its Settings, if you use the bot

See [docs/OPERATIONS.md](docs/OPERATIONS.md) and [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) for the detailed production setup steps.

## Privacy and data retention

Wayside Table records voice sessions, so you decide how long it keeps the raw
audio and the transcripts. An administrator sets the policy for the whole
instance under Admin → Recording & retention. A campaign can override it in its
Settings → Recording, up to the instance cap. A campaign that leaves a field
unset uses the instance default.

- **Audio:** `trash_after_approval` (the default), `retain_days` or
  `retain_indefinitely`.
  - `trash_after_approval` keeps the audio until a GM approves the session's
    summary, then moves it to the trash.
  - `retain_days` keeps the audio for N days after it's first processed, whether
    or not a GM approves the session, then moves it to the trash.
  - Either way, the audio stays in the trash for a grace period before it's
    deleted for good.
- **Transcripts:** `retain_indefinitely` (the default) or `retain_months`, which
  clears the transcript text N months after processing. Summaries and wiki pages
  are always kept.

The recommended setup is transcript-only: keep the searchable transcript and
summary, and delete the raw audio after approval. A daily retention task
enforces the policy.

> **Note:** once the audio is deleted, a session can't be transcribed again. If
> you may want to reprocess audio, for example after tuning Whisper, use
> `retain_days` with a window that suits you.

## Updating production

Production runs the published images. Check out the release tag, pull its
images and start them:

```bash
git fetch --tags
git checkout vX.Y.Z
docker compose pull
docker compose up -d
```

Never build from source on a production host (`docker compose up -d --build`).
See [docs/OPERATIONS.md](docs/OPERATIONS.md) for the full steps.

Migrations run automatically. A one-shot `migrate` service applies
`alembic upgrade head` before `backend`, `worker` and `beat` start, so they
never serve against an old schema. There's no manual migrate step.

The automatic path does **not** take a backup first. Before an upgrade, snapshot
the database while the current stack is still running:

```bash
make backup-now
git fetch --tags
git checkout vX.Y.Z
docker compose pull
docker compose up -d
```

For a risky migration, run `make migrate-safe` in place of the `pull` and `up`
pair. It also runs the preflight and takes its own backup.

## Useful make targets

```bash
make help
```

Common operations:

- `make up`
- `make down`
- `make logs`
- `make migrate`
- `make migrate-safe`
- `make backup-now`
- `make set-admin EMAIL=user@example.com`

## Container images

Each tagged release publishes versioned `backend`, `frontend` and `bot` images
to the Forgejo container registry (`git.rhoving.com/rbrooks/wayside-table-*`). You
can pin a deployment to exactly what was tested, and roll back by changing the
tag instead of rebuilding from source. See
[docs/OPERATIONS.md → Running from Published Images](docs/OPERATIONS.md#running-from-published-images).

## Notes

- Review the code before you run it in production. AI coding assistance helped develop this project, and the code may contain mistakes.
- Development instructions are in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).
- Integration setup is in [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md).
- To report a security problem in private, see [SECURITY.md](SECURITY.md).
