# Quest Board Operations

This guide covers production deployment, updates, backups, migrations, and routine admin operations.

---

## Prerequisites

- Docker 24+
- Docker Compose v2
- A configured OIDC provider
- A public domain and reverse proxy for TLS termination
- A Discord application and bot token if you want bot features

See [INTEGRATIONS.md](INTEGRATIONS.md) for OIDC and Discord setup.

---

## Initial Production Deployment

### 1. Clone and configure

```bash
git clone https://git.rhoving.com/rbrooks/Quest-Board.git quest-board
cd quest-board
cp .env.example .env
```

Update `.env` with real secrets and public URLs.

Important values:

| Variable | Purpose |
|---|---|
| `APP_URL` | Public frontend URL |
| `QUESTBOARD_PUBLIC_URL` | Public URL used in Discord account-linking flows |
| `OIDC_REDIRECT_URI` | Must match `{APP_URL}/auth/callback` |
| `SECRET_KEY` | App/session secret |
| `POSTGRES_PASSWORD` | Application DB password |
| `POSTGRES_MIGRATE_PASSWORD` | Migration DB password |
| `BOT_API_KEY` | Shared secret between webapp and bot |
| `DISCORD_BOT_TOKEN` | Discord bot token when bot features are enabled |

### 2. Start containers

```bash
docker compose up -d
```

Or:

```bash
make up
```

### 3. Run guarded migrations

```bash
make migrate-safe
```

This runs:

1. `python -m app.cli db_preflight`
2. `python -m app.cli backup_now`
3. `alembic upgrade head`

### 4. Configure reverse proxy

TLS termination happens externally. Point your reverse proxy at the frontend HTTP port exposed by the Quest Board stack.

### 5. Finish admin setup

After first sign-in:

- configure `Admin -> Bot Settings`
- configure any campaign Discord settings you need
- optionally grant another admin with `make set-admin EMAIL=user@example.com`

---

## Updating Production

Use this sequence:

```bash
git pull
docker compose up -d --build
make migrate-safe
```

Notes:

- `make migrate-safe` is preferred over calling Alembic directly
- active user sessions usually survive container restarts because they live in Redis
- if there are no new migrations, the Alembic step exits cleanly

---

## Backups and Migration Safety

### Manual backup

```bash
make backup-now
```

### Direct CLI equivalents

```bash
docker compose exec backend python -m app.cli db_preflight
docker compose exec backend python -m app.cli backup_now
docker compose exec backend alembic upgrade head
```

### Safety rules

- use `make migrate-safe` before production migrations
- do not remove or recreate the production Postgres volume during routine deploys
- if `db_preflight` reports a stamped-but-empty database, stop and investigate before continuing

---

## Common Make Targets

```bash
make help
```

Useful targets:

- `make up` - start services detached
- `make down` - stop services
- `make logs` - tail all logs
- `make migrate` - run Alembic directly
- `make migrate-safe` - preflight, backup, migrate
- `make backup-now` - write a manual `pg_dump` snapshot
- `make set-admin EMAIL=user@example.com` - grant admin to a user

---

## Troubleshooting

### Bot is online but notifications do not appear

- confirm `Admin -> Bot Settings -> Bot URL` points to `http://bot:8080`
- confirm the campaign has a guild ID and notification channel ID
- confirm `BOT_API_KEY` matches between `.env` and admin settings
- check `docker compose logs bot`

### Reactions are not recorded as votes

- the user must complete Discord account linking first
- if mappings disappear after restarts, confirm Redis is configured correctly for your deployment

### Recording start fails because the GM is not in voice

- the GM who runs `/record start` must already be connected to the target voice channel

### Whisper or transcript processing is slow or empty

- inspect service logs
- confirm the transcription backend is reachable
- reduce model size if local hardware is constrained

### Bot commands cannot reach Quest Board

- check backend logs
- confirm internal service URLs are correct
- confirm reverse proxy configuration is not interfering with auth or API routes

---

## Related Docs

- [README.md](../README.md)
- [DEVELOPMENT.md](DEVELOPMENT.md)
- [INTEGRATIONS.md](INTEGRATIONS.md)
- [API.md](API.md)
