"""``d7e8f9a0b1c3``: why a session was cancelled, and how long it ran (D101, Q-14).

The test harness builds its schema with ``create_all``, so nothing else in the
suite runs this migration. CI's ``alembic upgrade head`` proves it applies to
an empty database; these run its real ``upgrade()`` and ``downgrade()`` in a
scratch schema against seeded rows, as ``test_audio_processed_at_migration``
does: existing rows get NULLs (nothing is invented about old cancellations),
the foreign key lets go of a deleted account, and a downgrade gives back
exactly the table that was there.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = (
    BACKEND_ROOT
    / "alembic"
    / "versions"
    / "d7e8f9a0b1c3_session_cancel_reason_and_recorded_seconds.py"
)
NEW_COLUMNS = {
    "cancel_reason",
    "cancelled_at",
    "cancelled_by_id",
    "uncancelled_at",
    "recorded_seconds",
}


def _module():
    spec = util.spec_from_file_location("d7e8f9a0b1c3", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_the_one_head():
    """The "one head" pin follows the newest migration (see test_notifications).

    It moved here from ``test_review_tables_migration`` when this landed on top
    of ``c5d6e7f8a9b1`` (lane 4, D31/D51). A second head is how a deploy ends up
    with half a schema, and Alembic reports it as a warning rather than an
    error.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert list(scripts.get_heads()) == ["d7e8f9a0b1c3"]
    assert scripts.get_revision("d7e8f9a0b1c3").down_revision == "c5d6e7f8a9b1"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "sa.Enum(" not in source


async def _in_scratch(engine, steps, check) -> None:
    """Build a pre-D101 ``users`` + ``sessions`` in a scratch schema, seed one
    cancelled session, apply *steps*, then run *check* on the connection.

    One transaction, always rolled back, so the shared test schema (already
    post-D101, from ``create_all``) is never touched.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"migd101_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(text("CREATE TABLE users (id UUID PRIMARY KEY)"))
            await conn.execute(
                text(
                    "CREATE TABLE sessions ("
                    " id UUID PRIMARY KEY,"
                    " status TEXT NOT NULL,"
                    " title TEXT)"
                )
            )
            await conn.execute(
                text(
                    "INSERT INTO sessions VALUES (:id, 'cancelled', 'A Civil Matter')"
                ),
                {"id": uuid.uuid4()},
            )
            for step in steps:

                def apply(sync_conn, step=step):
                    context = MigrationContext.configure(sync_conn)
                    with Operations.context(context):
                        step(module)

                await conn.run_sync(apply)
            await check(conn)
        finally:
            await transaction.rollback()


async def _columns(conn) -> set[str]:
    rows = await conn.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'sessions'"
        )
    )
    return {r[0] for r in rows.all()}


async def test_upgrade_adds_five_empty_columns(engine):
    async def check(conn):
        assert NEW_COLUMNS <= await _columns(conn)
        row = (await conn.execute(text("SELECT * FROM sessions"))).mappings().one()
        # An old cancellation says nothing it did not record.
        assert all(row[c] is None for c in NEW_COLUMNS)

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_a_deleted_canceller_leaves_the_cancellation_standing(engine):
    async def check(conn):
        dana = uuid.uuid4()
        await conn.execute(text("INSERT INTO users VALUES (:id)"), {"id": dana})
        await conn.execute(
            text(
                "UPDATE sessions SET cancelled_by_id = :u, cancelled_at = now(), "
                "cancel_reason = 'The ferry is not running'"
            ),
            {"u": dana},
        )
        await conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": dana})
        row = (await conn.execute(text("SELECT * FROM sessions"))).mappings().one()
        assert row["cancelled_by_id"] is None
        assert row["cancel_reason"] == "The ferry is not running"

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_the_canceller_must_be_a_real_account(engine):
    async def check(conn):
        with pytest.raises(DBAPIError):
            await conn.execute(
                text("UPDATE sessions SET cancelled_by_id = :u"), {"u": uuid.uuid4()}
            )

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_upgrade_then_downgrade_gives_back_the_table(engine):
    async def check(conn):
        assert not (NEW_COLUMNS & await _columns(conn))
        row = (await conn.execute(text("SELECT * FROM sessions"))).mappings().one()
        assert row["title"] == "A Civil Matter"

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.downgrade()], check)


async def test_upgrade_is_safe_to_run_twice(engine):
    async def check(conn):
        assert NEW_COLUMNS <= await _columns(conn)

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.upgrade()], check)
