# Quest Board — convenience targets for common operations

.PHONY: help up down logs migrate migrate-safe backup-now set-admin check-versions conformance conformance-live

help:
	@echo ""
	@echo "Quest Board — common make targets"
	@echo ""
	@echo "  make up                      Start all services (detached)"
	@echo "  make down                    Stop all services"
	@echo "  make logs                    Tail logs for all services"
	@echo "  make migrate                 Run Alembic migrations"
	@echo "  make backup-now              Write an immediate pg_dump snapshot"
	@echo "  make migrate-safe            Preflight DB, take backup, then run migrations"
	@echo "  make set-admin EMAIL=x@x.x   Grant admin status to a user by email"
	@echo "  make check-versions          Verify bot/backend version constants agree"
	@echo "  make conformance             Run the provider conformance suite (fakes)"
	@echo "  make conformance-live        Run it against the QB_CONFORMANCE_* providers"
	@echo ""

up:
	docker compose up -d

down:
	docker compose down

logs:
	docker compose logs -f

migrate:
	docker compose exec backend alembic upgrade head

check-versions:
	python3 scripts/check_version_sync.py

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

backup-now:
	docker compose exec backend python -m app.cli backup_now

migrate-safe:
	docker compose exec backend python -m app.cli db_preflight
	docker compose exec backend python -m app.cli backup_now
	docker compose exec backend alembic upgrade head

set-admin:
ifndef EMAIL
	$(error EMAIL is required: make set-admin EMAIL=user@example.com)
endif
	docker compose exec backend python -m app.cli set_admin --email "$(EMAIL)"
