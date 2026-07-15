# Quest Board — unified multi-stage Dockerfile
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

# ── Backend / Worker / Beat (Python 3.14) ─────────────────────────────────────
# Base image version (3.14 vs. root CLAUDE.md's historical 3.12 claim) is an
# open, undecided question tracked in #87 (v3.4.0 milestone). Do not change
# this base image outside that issue.

FROM python:3.14-slim AS backend-base

RUN groupadd -r appuser && useradd -r -g appuser appuser
RUN apt-get update \
    && apt-get install -y --no-install-recommends libmagic1 postgresql-client \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY webapp/backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

RUN mkdir -p /app/backups && chown -R appuser:appuser /app/backups

EXPOSE 8000


FROM backend-base AS backend-dev

COPY webapp/backend/requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt

# In development, source is bind-mounted — no COPY needed.
USER appuser

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]


FROM backend-base AS backend-prod

COPY webapp/backend/ .

RUN chown -R appuser:appuser /app

USER appuser

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]


# ── Frontend (Node 20 → Nginx) ────────────────────────────────────────────────

FROM node:20-alpine AS frontend-dev

WORKDIR /app

COPY webapp/frontend/package*.json ./
RUN npm ci

# In development, source is bind-mounted.
# node_modules lives inside the container as an anonymous volume
# so the host copy doesn't shadow it.

EXPOSE 5173

CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]


FROM node:20-alpine AS frontend-builder

WORKDIR /app

COPY webapp/frontend/package*.json ./
RUN npm ci

COPY webapp/frontend/ .

RUN npm run build


FROM nginx:1.31-alpine AS frontend-prod

RUN rm /etc/nginx/conf.d/default.conf

COPY webapp/frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=frontend-builder /app/dist /usr/share/nginx/html

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]


# ── Bot (Python 3.14 + FFmpeg) ────────────────────────────────────────────────
# Base image version is an open, undecided question tracked in #87
# (v3.4.0 milestone). Do not change this base image outside that issue.

FROM python:3.14-slim AS bot-base

RUN groupadd -r botuser && useradd -r -g botuser botuser

# FFmpeg required for audio mixing (WAV → MP3). git required for pip git+ deps.
RUN apt-get update \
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
