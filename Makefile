# Wayside Table — convenience targets for common operations

.PHONY: help up down logs migrate migrate-safe pg-upgrade backup-now restore set-admin check-versions changelog changelog-check conformance conformance-live synthetic-session journeys journeys-up journeys-down

help:
	@echo ""
	@echo "Wayside Table — common make targets"
	@echo ""
	@echo "  make up                      Start all services (detached)"
	@echo "  make down                    Stop all services"
	@echo "  make logs                    Tail logs for all services"
	@echo "  make migrate                 Run Alembic migrations"
	@echo "  make backup-now              Write an immediate pg_dump snapshot"
	@echo "  make restore FILE=…          Put the database back to a backup (asks first)"
	@echo "  make migrate-safe            Fetch the new release, then preflight, back up, migrate from it"
	@echo "  make pg-upgrade              Move the database from PostgreSQL 16 to 18 (dump and restore, once)"
	@echo "  make set-admin EMAIL=x@x.x   Grant admin status to a user by email"
	@echo "  make check-versions          Verify bot/backend version constants agree"
	@echo "  make changelog               Gather changelog.d/ fragments into CHANGELOG.md"
	@echo "  make changelog-check         Validate changelog.d/ fragment files"
	@echo "  make conformance             Run the provider conformance suite (fakes)"
	@echo "  make conformance-live        Run it against the QB_CONFORMANCE_* providers"
	@echo "  make synthetic-session       Run the transcription harness (#433, no GPU)"
	@echo "  make journeys                Run the end-to-end journeys (#726, all 3 projects)"
	@echo "  make journeys-up             Bring the e2e stack up and seed it, and leave it up"
	@echo "  make journeys-down           Tear the e2e stack down"
	@echo ""

up:
	docker compose up -d

down:
	docker compose down

logs:
	docker compose logs -f

migrate:
	docker compose exec backend sh -c "alembic upgrade head && python -m app.addons.migrate"

check-versions:
	python3 scripts/check_version_sync.py

changelog:
	python3 scripts/changelog.py assemble

changelog-check:
	python3 scripts/changelog.py check

# Provider conformance (#359). The default run is what CI runs: deterministic
# fakes, no network, no database.
conformance:
	docker compose exec backend pytest tests/conformance -q -rs

# The same suite against a real endpoint. Reads QB_CONFORMANCE_ASR_URL,
# QB_CONFORMANCE_ASR_PROVIDER, QB_CONFORMANCE_ASR_MODEL, QB_CONFORMANCE_LLM_URL,
# QB_CONFORMANCE_LLM_MODEL, QB_CONFORMANCE_LLM_PROVIDER and
# QB_CONFORMANCE_API_KEY; anything unset *skips* rather than fails, and the skip
# names the variable. An unset _PROVIDER on either side is sniffed from the URL.
# Never run this from CI — the suite refuses --live when CI is set.
conformance-live:
	docker compose exec \
		-e QB_CONFORMANCE_ASR_URL \
		-e QB_CONFORMANCE_ASR_PROVIDER \
		-e QB_CONFORMANCE_ASR_MODEL \
		-e QB_CONFORMANCE_LLM_URL \
		-e QB_CONFORMANCE_LLM_MODEL \
		-e QB_CONFORMANCE_LLM_PROVIDER \
		-e QB_CONFORMANCE_API_KEY \
		backend pytest tests/conformance --live -q -rs

# The synthetic-session transcription harness (#433). Everything here runs
# without a GPU and without an LLM: it decodes the committed Opus clips,
# assembles both variants of the session, compares every track hash and both
# golden transcripts, and watches each guard fire. The live legs (the real
# Whisper server, a real model) are `python -m evals.synthetic_session asr-leg`
# and `python -m evals --provider live`, run by hand — see
# webapp/backend/evals/synthetic_session/README.md.
#
# QB_SYNTHETIC_REQUIRE_AUDIO turns the audio tests' ffmpeg skip into a failure,
# for the same reason CI sets it: a run of this target that silently skipped its
# whole subject would be worse than not running it.
synthetic-session:
	docker compose -f docker-compose.yml -f docker-compose.dev.yml exec \
	  -e QB_SYNTHETIC_REQUIRE_AUDIO=1 backend sh -c '\
	    python -m evals.synthetic_session verify && \
	    pytest -q tests/test_synthetic_session_manifest.py \
	              tests/test_synthetic_session_scorers.py \
	              tests/test_synthetic_session_assembly.py \
	              tests/test_synthetic_session_guards.py && \
	    python -m evals --fixtures evals/fixtures/synthetic_session/eval \
	              --provider stub'

# The end-to-end journeys suite (#726). One command, and the same one CI runs:
# the stack from scratch with the e2e overlay, the seed through the product's
# own API, then Playwright in its own container on the same network — desktop,
# an emulated phone and keyboard-only, with an axe scan on every page.
#
# Nothing is bind-mounted: the fakes, the seed and the specs are baked into
# images, because the CI runner's Docker daemon cannot see the checkout. For a
# local edit loop that skips the rebuild, `QB_E2E_DEV=1 make journeys` adds
# docker-compose.e2e.dev.yml, which mounts them again.
#
# Pass Playwright arguments through ARGS:
#   make journeys ARGS="--project=phone"
#   make journeys ARGS="--grep J0"
#
# See webapp/frontend/e2e/README.md.
journeys:
	sh scripts/journeys.sh $(ARGS)

# The same stack, seeded, left running — for building a journey with a real
# browser on http://localhost:8099 and Mailpit on http://localhost:8096.
journeys-up:
	docker compose -p questboard-e2e --env-file .env.e2e \
		-f docker-compose.yml -f docker-compose.e2e.yml up -d --build
	docker compose -p questboard-e2e --env-file .env.e2e \
		-f docker-compose.yml -f docker-compose.e2e.yml run --rm seed

journeys-down:
	docker compose -p questboard-e2e --env-file .env.e2e \
		-f docker-compose.yml -f docker-compose.e2e.yml down -v --remove-orphans

backup-now:
	docker compose exec backend python -m app.cli backup_now

# Restores into a new database beside the live one, checks it, then swaps the
# two (#1671). See scripts/restore.sh and docs/OPERATIONS.md.
restore:
	FILE="$(FILE)" sh scripts/restore.sh

# Fetches the new release's image, then runs preflight, backup and migrations
# from it in throwaway containers (#1045). See scripts/migrate-safe.sh.
migrate-safe:
	sh scripts/migrate-safe.sh

# One-time move of the database from PostgreSQL 16 to 18 (#1245): dump the old
# cluster, restore into the new postgres18_data volume, verify row counts. Run
# it from the new release's checkout before `docker compose up -d`; the
# pg-upgrade-guard service stops the stack until it has been. See
# scripts/pg-upgrade.sh and docs/OPERATIONS.md, "Upgrading PostgreSQL 16 to 18".
pg-upgrade:
	sh scripts/pg-upgrade.sh

set-admin:
ifndef EMAIL
	$(error EMAIL is required: make set-admin EMAIL=user@example.com)
endif
	docker compose exec backend python -m app.cli set_admin --email "$(EMAIL)"
