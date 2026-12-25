# Wayside Table — unified multi-stage Dockerfile
#
# Targets:
#   backend-dev    FastAPI dev server (hot-reload, dev deps)
#   backend-prod   FastAPI production (pre-copied source, 2 workers)
#   frontend-dev   Vite dev server
#   frontend-prod  nginx serving pre-built React SPA
#   bot-dev        Discord bot (dev deps, source bind-mounted)
#   bot-prod       Discord bot (production, source copied in)
#
# Build context must be the repository root for all targets.
# docker-compose sets `context: .` and selects the target per service.

# ── Backend / Worker / Beat (Python 3.12) ─────────────────────────────────────
# Pinned to 3.12-slim to match the interpreter CI actually tests (all
# .forgejo/workflows run 3.12). Keep image and CI on the same version so a
# version-specific behaviour change can't ship untested (#87). Renovate is
# configured to hold the python image on the 3.12 line — bump it deliberately,
# not via automerge.

FROM python:3.12-slim AS backend-base

RUN groupadd -r appuser && useradd -r -g appuser appuser

# The pg_dump major version MUST match the `db` service's PostgreSQL major
# version in docker-compose.yml (#429).
#
# pg_dump writes an archive format that only an equal-or-newer pg_restore can
# read. Debian's `postgresql-client` metapackage tracks the distro (trixie ships
# 17), while the db service was pinned to postgres:16-alpine — so the default
# produced dumps that the server's own pg_restore refused outright with
# "unsupported version (1.16) in file header". The backup job exited zero,
# backup_logs recorded success, and the files were unrestorable by anything on
# the host that made them.
#
# Hence the explicit major and the PGDG repo, which is the only source carrying
# 18 for this base image. Move this and the compose `db` image together.
ARG PG_MAJOR=18

# ffmpeg is used by the audio worker for VAD silence trimming (silencedetect +
# per-span cutting) before transcription. libmagic1 is for upload sniffing.
# rclone ships backups off the host that made them (#414) — one binary covers
# S3, B2, SFTP and the rest, so a self-hoster with a NAS and a hosted instance
# on object storage use the same mechanism, and the credentials stay in
# rclone's own config rather than becoming another secret in our database.
#
# The PGDG apt signing key is committed at docker/keys/pgdg.asc rather than
# fetched at build time (#1346): a build no longer depends on postgresql.org
# being reachable, and the key cannot change underneath us. apt verifies the
# repo's signatures against it as before (`signed-by=`); apt reads an
# ASCII-armoured key directly, so gnupg is no longer needed to dearmor it.
#   PGDG key ACCC4CF8, "PostgreSQL Debian Repository"
#   fingerprint: B97B 0AFC AA1A 47F0 44F2  44A0 7FCC 7D46 ACCC 4CF8
#   sha256:      0144068502a1eddd2a0280ede10ef607d1ec592ce819940991203941564e8e76
# tests/test_pgdg_key_in_repo.py checks both against the file.
COPY docker/keys/pgdg.asc /usr/share/keyrings/pgdg.asc
# `apt-get upgrade` takes the distribution's security fixes at build time, so an
# image never ships a base package the fleet scanner (#132) finds already fixed
# upstream; the python base image only refreshes now and then.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends \
        libmagic1 ffmpeg rclone curl ca-certificates \
    && . /etc/os-release \
    && echo "deb [signed-by=/usr/share/keyrings/pgdg.asc] https://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" \
        > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends "postgresql-client-${PG_MAJOR}" \
    && rm -rf /var/lib/apt/lists/* \
    && pg_dump --version

WORKDIR /app

COPY webapp/backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

RUN mkdir -p /app/backups && chown -R appuser:appuser /app/backups

# The `media` volume mounts here. An empty named volume takes the owner of the
# path in the image of the first container to mount it; without this directory
# in the image, Docker creates the mount point as root and every upload 500s
# with PermissionError on a fresh install (existing volumes are unaffected).
RUN mkdir -p /app/media && chown appuser:appuser /app/media

EXPOSE 8000


FROM backend-base AS backend-dev

COPY webapp/backend/requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt

# In development, source is bind-mounted — no COPY needed.
USER appuser

# --ws-max-size caps a WebSocket frame at the transport (64 KiB, the Foundry socket's limit); the 10 s first-message timeout bounds idle unauthenticated sockets.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--ws-max-size", "65536", "--reload"]


FROM backend-base AS backend-prod

COPY webapp/backend/ .

RUN chown -R appuser:appuser /app

USER appuser

# --ws-max-size caps a WebSocket frame at the transport (64 KiB, the Foundry socket's limit); the 10 s first-message timeout bounds idle unauthenticated sockets.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--ws-max-size", "65536", "--workers", "2"]


# ── Frontend (Node 24 → Nginx) ────────────────────────────────────────────────
#
# Node 24 is the current LTS line; Node 22 is in maintenance. Node 24 also ships
# npm 11, the npm that wrote package-lock.json — node 22's npm 10 drops the
# lockfile's `libc` entries on every regen, which is why lock diffs used to come
# out noisier than the change deserved. Keep this in step with `node-version` in
# the CI workflows — building on one major and testing on another is how a
# runtime-only break reaches production green. See #284.

FROM node:24-alpine AS frontend-dev

WORKDIR /app

# `@playwright/test` is a devDependency (the journeys harness, #726) and its
# postinstall downloads ~400 MB of browsers. Neither frontend stage runs a
# browser: the suite runs in mcr.microsoft.com/playwright, which ships them.
# Without this, every frontend image build — and every `npm ci` in CI — pays for
# three browsers nothing in the image can launch.
ENV PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1

COPY webapp/frontend/package*.json ./
RUN npm ci

# In development, source is bind-mounted.
# node_modules lives inside the container as an anonymous volume
# so the host copy doesn't shadow it.

EXPOSE 5173

CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]


FROM node:24-alpine AS frontend-builder

WORKDIR /app

# See frontend-dev above: the browsers belong to the Playwright image, not here.
ENV PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1

COPY webapp/frontend/package*.json ./
RUN npm ci

COPY webapp/frontend/ .

RUN npm run build


FROM nginx:1.31-alpine AS frontend-prod

# The base's security fixes at build time (#132: libxml2 was fixed upstream and
# not yet in the nginx image).
RUN apk upgrade --no-cache \
    && rm /etc/nginx/conf.d/default.conf

COPY webapp/frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY webapp/frontend/nginx-security-headers.conf /etc/nginx/security-headers.conf
COPY --from=frontend-builder /app/dist /usr/share/nginx/html

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]


# ── Bot (Python 3.12 + FFmpeg) ────────────────────────────────────────────────
# Pinned to 3.12-slim to match CI (#87). 3.13+ also removed the stdlib
# `audioop` module that discord.py voice relies on, so staying on 3.12 keeps
# the recording path on tested ground. Renovate holds this on the 3.12 line.

FROM python:3.12-slim AS bot-base

RUN groupadd -r botuser && useradd -r -g botuser botuser

# FFmpeg required for audio mixing (WAV → MP3). git required for pip git+ deps.
# `apt-get upgrade` takes the base's security fixes at build time (#132).
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends ffmpeg git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY bot/requirements.txt bot/requirements-git.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir --no-deps -r requirements-git.txt

RUN mkdir -p /tmp/questboard-audio && chown botuser /tmp/questboard-audio


FROM bot-base AS bot-dev

COPY bot/requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt

# In development, source is bind-mounted — no COPY needed.
USER botuser

CMD ["python", "-m", "questboard_bot.main"]


FROM bot-base AS bot-prod

COPY bot/questboard_bot/ ./questboard_bot/

RUN chown -R botuser:botuser /app

USER botuser

CMD ["python", "-m", "questboard_bot.main"]


# ── End-to-end journeys harness (#726) ────────────────────────────────────────
#
# Three stages that exist so the e2e stack can run with **no host bind mount at
# all**. That is not tidiness, it is the only way the stack runs in CI: the
# Forgejo runner executes the job inside a container using the *host's* Docker
# daemon, so a `./webapp/...` path in a compose file names something that does
# not exist on the host — and Docker helpfully creates an empty directory there
# rather than failing. The first CI run of the `journeys` job died on exactly
# that: postgres exited 126 because `/docker-entrypoint-initdb.d/init.sh` was an
# empty *directory* where its entrypoint expected a script.
#
# The `synthetic-session` job already bakes its checkout into an image for the
# same reason. These stages do it for the harness, so the effective compose
# config contains no `type: bind` at all and there is nothing left to behave
# differently on a different runner.
#
# `docker-compose.e2e.dev.yml` puts the bind mounts back for a local edit loop;
# CI never loads it. See webapp/frontend/e2e/README.md.


# The database, with its init script baked in rather than mounted.
#
# postgres:18-alpine is a THIRD place this repository pins the PostgreSQL major
# — the others are the `db` service in docker-compose.yml and ARG PG_MAJOR
# above. All three must move together, and
# `tests/test_backup_client_version.py::test_the_image_and_the_compose_db_agree`
# is what enforces it: a backend writing dumps its own server cannot restore is
# #429, and a mismatch here would put that back in the one stack meant to catch
# such things.
FROM postgres:18-alpine AS e2e-db

# `--chmod` so the mode does not depend on how the build context was checked
# out. The entrypoint executes an executable `*.sh` and sources a
# non-executable one; either works, but "it depends on your umask" is not a
# property a test stack should have.
COPY --chmod=0755 webapp/postgres/init.sh /docker-entrypoint-initdb.d/init.sh


# The fakes and the seed: the backend image, which already carries fastapi,
# uvicorn, authlib, httpx and redis, plus the e2e tree at /e2e.
#
# COPY runs as root even after backend-prod's `USER appuser`, and leaves the
# files world-readable, which is all these need — nothing writes to /e2e.
FROM backend-prod AS e2e-fakes

COPY webapp/frontend/e2e/ /e2e/

# The seed plays the bot for J5's recording: it writes WAVs into the shared
# `audio_temp` volume, which the backend and worker mount at this path too. An
# empty named volume takes the owner of the path in the image of the container
# mounting it, which is why the bot's image creates the directory (`bot-base`
# above). The backend's image has no such path, so in a stack with no bot the
# volume is root's and the seed, as appuser, could not write to it. Same uid as
# the backend's appuser: both come from `backend-base`.
USER root
RUN mkdir -p /tmp/questboard-audio && chown appuser:appuser /tmp/questboard-audio
USER appuser


# The suite. Browsers come from the base image, so `npm ci` must not fetch its
# own; the tag here and `@playwright/test` in package.json are one decision and
# move together (webapp/frontend/e2e/README.md says so as well).
FROM mcr.microsoft.com/playwright:v1.65.1-noble AS e2e-playwright

ENV PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1

WORKDIR /app

COPY webapp/frontend/package.json webapp/frontend/package-lock.json ./

# The stamp is what `e2e/run-suite.sh` reads to decide whether it needs to
# install anything. Writing it here means the baked image starts the suite
# immediately, while a bind-mounted dev run — where node_modules is an empty
# volume and the stamp is therefore absent — still installs once and caches it.
RUN npm_config_cache=/tmp/.npm npm ci --no-audit --no-fund \
    && sha256sum package-lock.json | cut -d' ' -f1 > node_modules/.qb-e2e-lockfile \
    && rm -rf /tmp/.npm

COPY webapp/frontend/e2e/ ./e2e/
