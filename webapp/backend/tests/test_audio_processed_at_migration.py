"""``e1f2a3b4c5d6``: retention counts from a session's first processing (#791).

The test harness builds its schema with ``create_all``, so nothing else in the
suite runs this migration. CI's ``alembic upgrade head`` proves it applies to
an empty database; these run its real ``upgrade()`` and ``downgrade()`` against
seeded rows, which is where the decision is: every row keeps, on upgrade day,
exactly the retention anchor it had the day before.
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
    BACKEND_ROOT / "alembic" / "versions" / "e1f2a3b4c5d6_session_audio_processed_at.py"
)


def _module():
    spec = util.spec_from_file_location("e1f2a3b4c5d6", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits.

    The "one head" pin follows the newest migration (see test_notifications):
    it lived here until ``f3a4b5c6d7e8`` (#760) landed on top, moved to
    ``test_session_number``, and on to ``test_review_tables_migration`` when
    ``c5d6e7f8a9b1`` (lane 4, D31/D51) landed on top of that, on to
    ``test_cancel_reason_migration`` with ``d7e8f9a0b1c3`` (D101), and on to
    ``test_summary_on_approval`` with ``d6e7f8a9b1c2`` (D96).
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("e1f2a3b4c5d6").down_revision == "d0e1f2a3b4c5"
    assert scripts.get_revision("f3a4b5c6d7e8").down_revision == "e1f2a3b4c5d6"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "sa.Enum(" not in source


FIRST_RUN = datetime(2020, 3, 1, 19, 0, tzinfo=timezone.utc)
ERASED = FIRST_RUN + timedelta(days=40)
FAILED_AT = datetime(2020, 5, 2, 9, 30, tzinfo=timezone.utc)


async def _run(engine, seed_rows, *steps) -> dict:
    """Seed a pre-#791 ``sessions``, apply *steps*, return the rows by id.

    In a scratch schema inside one transaction that is always rolled back, so
    the shared test schema (built by ``create_all``, already post-#791) is
    never touched. The table carries only the columns the migration and the
    retention anchor read.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig791_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(
                text(
                    "CREATE TABLE sessions ("
                    " id UUID PRIMARY KEY,"
                    " audio_processing_status TEXT,"
                    " transcript TEXT,"
                    " transcript_updated_at TIMESTAMPTZ,"
                    " updated_at TIMESTAMPTZ NOT NULL)"
                )
            )
            for row_id, status, transcript, touched, updated in seed_rows:
                await conn.execute(
                    text("INSERT INTO sessions VALUES (:id, :s, :t, :tu, :u)"),
                    {
                        "id": row_id,
                        "s": status,
                        "t": transcript,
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


async def test_upgrade_gives_every_row_the_anchor_it_already_had(engine):
    processed, erased, failed, uploading, failed_reprocess = (
        uuid.uuid4() for _ in range(5)
    )
    seed = [
        # Processed once and left alone.
        (processed, "ready", "words", FIRST_RUN, FIRST_RUN),
        # A member was erased from it before the upgrade: the erase's date is
        # the anchor it has today, so it is the one it keeps. The true first
        # processing was never recorded, and guessing it would delete on the
        # day of the upgrade what the GM had been told was kept.
        (erased, "ready", "words", ERASED, ERASED),
        # Never processed successfully: no stamp, so retention keeps reading
        # updated_at for it, exactly as before.
        (failed, "failed", None, None, FAILED_AT),
        # Still uploading: nothing to anchor, before or after.
        (uploading, "processing", None, None, FAILED_AT),
        # A reprocess that failed after an earlier success: the earlier run's
        # date, as it was.
        (failed_reprocess, "failed", "words", FIRST_RUN, FAILED_AT),
    ]

    rows = await _run(engine, seed, _upgrade)

    assert rows[processed]["audio_processed_at"] == FIRST_RUN
    assert rows[erased]["audio_processed_at"] == ERASED
    assert rows[failed]["audio_processed_at"] is None
    assert rows[uploading]["audio_processed_at"] is None
    assert rows[failed_reprocess]["audio_processed_at"] == FIRST_RUN
    # Nothing else moved — above all not updated_at, a failed run's anchor.
    for row_id, status, transcript, touched, updated in seed:
        assert rows[row_id]["transcript_updated_at"] == touched
        assert rows[row_id]["updated_at"] == updated
        assert rows[row_id]["audio_processing_status"] == status


async def test_upgrade_then_downgrade_gives_back_exactly_what_was_there(engine):
    processed, failed = uuid.uuid4(), uuid.uuid4()
    seed = [
        (processed, "ready", "words", FIRST_RUN, FIRST_RUN),
        (failed, "failed", None, None, FAILED_AT),
    ]

    rows = await _run(engine, seed, _upgrade, _downgrade)

    assert "audio_processed_at" not in rows[processed]
    assert {
        row_id: (r["audio_processing_status"], r["transcript_updated_at"])
        for row_id, r in rows.items()
    } == {processed: ("ready", FIRST_RUN), failed: ("failed", None)}


async def test_upgrade_is_safe_to_run_twice_and_never_moves_a_stamp(engine):
    """``ADD COLUMN IF NOT EXISTS``, and the backfill only fills a NULL."""

    def _erase_after_upgrade(module):
        from alembic import op

        op.execute(
            "UPDATE sessions SET transcript_updated_at = "
            f"'{(ERASED + timedelta(days=9)).isoformat()}'"
        )

    processed = uuid.uuid4()
    rows = await _run(
        engine,
        [(processed, "ready", "words", FIRST_RUN, FIRST_RUN)],
        _upgrade,
        _erase_after_upgrade,
        _upgrade,
    )

    assert rows[processed]["audio_processed_at"] == FIRST_RUN
