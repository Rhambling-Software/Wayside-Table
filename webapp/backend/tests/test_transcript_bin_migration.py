"""``b680d1e2f3a4``: a transcript's bin, and its warning's sent-marker (#680).

The harness builds its schema with ``create_all``, so these run the migration's
real ``upgrade()`` and ``downgrade()`` against seeded rows in a scratch schema,
as ``test_audio_received_at_migration`` does. There is no backfill to decide:
nothing is in a transcript bin before this revision, so the thing to prove is
that the upgrade leaves every existing row out of it and every existing
transcript as it was.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = (
    BACKEND_ROOT / "alembic" / "versions" / "b680d1e2f3a4_session_transcript_bin.py"
)

COLUMNS = ("transcript_trashed_at", "transcript_deletion_warned_at")


def _module():
    spec = util.spec_from_file_location("b680d1e2f3a4", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_sits_where_it_was_written():
    """Its place in the chain. The "one head" pin follows the newest
    migration: it came here from ``tests/test_audio_received_at_migration.py``
    with ``b680d1e2f3a4``, and moved on to
    ``tests/sheets/test_level_waiting_migration.py`` with ``c1007a1b2c3d``
    (#1007)."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("b680d1e2f3a4").down_revision == "a798c0d1e2f3"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "sa.Enum(" not in source


def test_the_model_has_the_columns_the_migration_adds():
    """``create_all`` builds the test schema from the model, so a column the
    migration adds and the model lacks (or the reverse) would go unseen."""
    from app.models.session import Session

    for column in COLUMNS:
        col = Session.__table__.c[column]
        assert col.nullable is True
        assert col.type.timezone is True
        assert col.server_default is None


PROCESSED = datetime(2020, 3, 1, 19, 0, tzinfo=timezone.utc)


async def _run(engine, seed_rows, *steps) -> dict:
    """Seed a pre-#680 ``sessions``, apply *steps*, return the rows by id.

    In a scratch schema inside one transaction that is always rolled back.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig680_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(
                text(
                    "CREATE TABLE sessions ("
                    " id UUID PRIMARY KEY,"
                    " transcript TEXT,"
                    " audio_processed_at TIMESTAMPTZ,"
                    " updated_at TIMESTAMPTZ NOT NULL)"
                )
            )
            for row_id, transcript, processed in seed_rows:
                await conn.execute(
                    text("INSERT INTO sessions VALUES (:id, :t, :pa, :u)"),
                    {"id": row_id, "t": transcript, "pa": processed, "u": PROCESSED},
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


async def test_upgrade_puts_nothing_in_the_bin(engine):
    with_words, without = uuid.uuid4(), uuid.uuid4()
    seed = [
        (with_words, "[00:00:01] Dana: Welcome back.", PROCESSED),
        (without, None, None),
    ]

    rows = await _run(engine, seed, _upgrade)

    for row_id, transcript, processed in seed:
        for column in COLUMNS:
            assert rows[row_id][column] is None
        # Nothing else moved: above all not the words or their clock.
        assert rows[row_id]["transcript"] == transcript
        assert rows[row_id]["audio_processed_at"] == processed
        assert rows[row_id]["updated_at"] == PROCESSED


async def test_upgrade_then_downgrade_drops_both_columns_and_keeps_the_words(engine):
    """A transcript that was in the bin is simply a transcript again."""

    def _bin_it(module):
        from alembic import op

        op.execute(
            "UPDATE sessions SET transcript_trashed_at = "
            f"'{PROCESSED.isoformat()}', transcript_deletion_warned_at = "
            f"'{PROCESSED.isoformat()}'"
        )

    row_id = uuid.uuid4()
    rows = await _run(
        engine,
        [(row_id, "[00:00:01] Dana: Welcome back.", PROCESSED)],
        _upgrade,
        _bin_it,
        _downgrade,
    )

    for column in COLUMNS:
        assert column not in rows[row_id]
    assert rows[row_id]["transcript"] == "[00:00:01] Dana: Welcome back."


async def test_up_down_up_is_clean(engine):
    """``ADD COLUMN IF NOT EXISTS`` and ``DROP COLUMN IF EXISTS``: re-runnable."""
    row_id = uuid.uuid4()
    seed = [(row_id, "[00:00:01] Dana: Welcome back.", PROCESSED)]

    rows = await _run(engine, seed, _upgrade, _upgrade)
    assert rows[row_id]["transcript_trashed_at"] is None

    rows = await _run(engine, seed, _upgrade, _downgrade, _downgrade, _upgrade)
    for column in COLUMNS:
        assert rows[row_id][column] is None
    assert rows[row_id]["transcript"] == "[00:00:01] Dana: Welcome back."
