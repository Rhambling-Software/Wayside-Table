"""``a798c0d1e2f3``: a failed run's retention clock starts when its audio arrived (#798).

The harness builds its schema with ``create_all``, so these run the migration's
real ``upgrade()`` and ``downgrade()`` against seeded rows in a scratch schema,
as ``test_audio_processed_at_migration`` does. The decision is the backfill:
every row keeps, on upgrade day, the retention anchor it had the day before.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = (
    BACKEND_ROOT / "alembic" / "versions" / "a798c0d1e2f3_session_audio_received_at.py"
)


def _module():
    spec = util.spec_from_file_location("a798c0d1e2f3", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_the_one_head():
    """The "one head" pin follows the newest migration (it moved here from
    ``tests/sheets/test_sheets_reveal.py`` with ``a798c0d1e2f3``)."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert list(scripts.get_heads()) == ["a798c0d1e2f3"]
    assert scripts.get_revision("a798c0d1e2f3").down_revision == "11d4e5f6a7b8"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "sa.Enum(" not in source


FIRST_RUN = datetime(2020, 3, 1, 19, 0, tzinfo=timezone.utc)
FAILED_AT = datetime(2020, 5, 2, 9, 30, tzinfo=timezone.utc)


async def _run(engine, seed_rows, *steps) -> dict:
    """Seed a pre-#798 ``sessions``, apply *steps*, return the rows by id.

    In a scratch schema inside one transaction that is always rolled back.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig798_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(
                text(
                    "CREATE TABLE sessions ("
                    " id UUID PRIMARY KEY,"
                    " audio_file_path TEXT,"
                    " audio_processing_status TEXT,"
                    " audio_processed_at TIMESTAMPTZ,"
                    " transcript_updated_at TIMESTAMPTZ,"
                    " updated_at TIMESTAMPTZ NOT NULL)"
                )
            )
            for row_id, path, status, processed, touched, updated in seed_rows:
                await conn.execute(
                    text("INSERT INTO sessions VALUES (:id, :p, :s, :pa, :tu, :u)"),
                    {
                        "id": row_id,
                        "p": path,
                        "s": status,
                        "pa": processed,
                        "tu": touched,
                        "u": updated,
                    },
                )

            for step in steps:

                def apply(sync_conn, step=step):
                    context = MigrationContext.configure(sync_conn)
                    with Operations.context(context):
                        step(module)

                await conn.run_sync(apply)

            rows = await conn.execute(text("SELECT * FROM sessions"))
            return {r._mapping["id"]: dict(r._mapping) for r in rows.all()}
        finally:
            await transaction.rollback()


def _upgrade(module):
    module.upgrade()


def _downgrade(module):
    module.downgrade()


async def test_upgrade_backfills_only_unprocessed_runs_that_hold_audio(engine):
    processed, failed, uploading, no_audio, failed_reprocess = (
        uuid.uuid4() for _ in range(5)
    )
    seed = [
        # Processed: its anchor is audio_processed_at; left NULL here.
        (processed, "/a/1", "ready", FIRST_RUN, FIRST_RUN, FIRST_RUN),
        # Failed, never processed: today's anchor is updated_at, so that is
        # what it is stamped with.
        (failed, "/a/2", "failed", None, None, FAILED_AT),
        # Mid-upload: no anchor today; the backfill leaves it to the handoff.
        # (It holds audio and has no stamps, so it is stamped like a failed
        # run: harmless, since retention never catches a run in flight and
        # the next handoff keeps the value.)
        (uploading, "/a/3", "processing", None, None, FAILED_AT),
        # No audio on disk: nothing to retain.
        (no_audio, None, "failed", None, None, FAILED_AT),
        # A reprocess that failed after an earlier success: first_processed_at
        # (transcript_updated_at) already anchors it.
        (failed_reprocess, "/a/5", "failed", None, FIRST_RUN, FAILED_AT),
    ]

    rows = await _run(engine, seed, _upgrade)

    assert rows[processed]["audio_received_at"] is None
    assert rows[failed]["audio_received_at"] == FAILED_AT
    assert rows[no_audio]["audio_received_at"] is None
    assert rows[failed_reprocess]["audio_received_at"] is None
    assert rows[uploading]["audio_received_at"] == FAILED_AT
    # Nothing else moved: above all not updated_at.
    for row_id, _p, status, _pa, touched, updated in seed:
        assert rows[row_id]["updated_at"] == updated
        assert rows[row_id]["audio_processing_status"] == status
        assert rows[row_id]["transcript_updated_at"] == touched


async def test_upgrade_then_downgrade_drops_the_column(engine):
    failed = uuid.uuid4()
    rows = await _run(
        engine,
        [(failed, "/a/2", "failed", None, None, FAILED_AT)],
        _upgrade,
        _downgrade,
    )

    assert "audio_received_at" not in rows[failed]
    assert rows[failed]["updated_at"] == FAILED_AT


async def test_up_down_up_is_clean_and_never_moves_a_stamp(engine):
    """``ADD COLUMN IF NOT EXISTS``, and the backfill only fills a NULL."""

    def _write_after_upgrade(module):
        from alembic import op

        op.execute(
            "UPDATE sessions SET updated_at = "
            f"'{(FAILED_AT + timedelta(days=9)).isoformat()}'"
        )

    failed = uuid.uuid4()
    rows = await _run(
        engine,
        [(failed, "/a/2", "failed", None, None, FAILED_AT)],
        _upgrade,
        _write_after_upgrade,
        _upgrade,
    )
    assert rows[failed]["audio_received_at"] == FAILED_AT

    rows = await _run(
        engine,
        [(failed, "/a/2", "failed", None, None, FAILED_AT)],
        _upgrade,
        _downgrade,
        _upgrade,
    )
    assert rows[failed]["audio_received_at"] == FAILED_AT
