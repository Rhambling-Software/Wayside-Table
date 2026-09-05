# Quest Board — convenience targets for common operations

<<<<<<< HEAD
.PHONY: help up down logs migrate migrate-safe backup-now set-admin check-versions conformance conformance-live
=======
.PHONY: help up down logs migrate migrate-safe backup-now set-admin check-versions \
        synthetic-session
>>>>>>> 6e39afa (docs: what the synthetic session harness proves, and what it does not (#433))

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
<<<<<<< HEAD
	@echo "  make conformance             Run the provider conformance suite (fakes)"
	@echo "  make conformance-live        Run it against the QB_CONFORMANCE_* providers"
=======
	@echo "  make synthetic-session       Run the transcription harness (#433, no GPU)"
>>>>>>> 6e39afa (docs: what the synthetic session harness proves, and what it does not (#433))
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

<<<<<<< HEAD
# Provider conformance (#359). The default run is what CI runs: deterministic
# fakes, no network, no database.
conformance:
	docker compose exec backend pytest tests/conformance -q -rs

# The same suite against a real endpoint. Reads QB_CONFORMANCE_ASR_URL,
# QB_CONFORMANCE_LLM_URL, QB_CONFORMANCE_LLM_MODEL, QB_CONFORMANCE_LLM_PROVIDER
# and QB_CONFORMANCE_API_KEY; anything unset *skips* rather than fails, and the
# skip names the variable. Never run this from CI — the suite refuses --live
# when CI is set.
conformance-live:
	docker compose exec \
		-e QB_CONFORMANCE_ASR_URL \
		-e QB_CONFORMANCE_LLM_URL \
		-e QB_CONFORMANCE_LLM_MODEL \
		-e QB_CONFORMANCE_LLM_PROVIDER \
		-e QB_CONFORMANCE_API_KEY \
		backend pytest tests/conformance --live -q -rs
=======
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
>>>>>>> 6e39afa (docs: what the synthetic session harness proves, and what it does not (#433))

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
