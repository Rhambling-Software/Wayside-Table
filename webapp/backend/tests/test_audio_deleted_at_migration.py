"""``a9b0c1d2e3f5``: when a session's recording was deleted for good (SESS-3, #730).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()`` and ``downgrade()`` in a scratch
schema against a seeded row, as ``test_cancel_reason_migration`` does: an old
deletion gets NULL (its date was never recorded, and nothing is invented), and
a downgrade gives back exactly the table that was there.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = (
    BACKEND_ROOT / "alembic" / "versions" / "a9b0c1d2e3f5_session_audio_deleted_at.py"
)


def _module():
    spec = util.spec_from_file_location("a9b0c1d2e3f5", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits.

    The "one head" pin follows the newest migration (see test_notifications):
    it moved here from ``test_notes_migration`` when this landed on top of
    ``e9a0b1c2d3f4`` (D97), and on to ``test_started_at_quick_note_migration``
    when ``d4e6f8a0b2c3`` (D116, #731) landed on top of this.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("d4e6f8a0b2c3").down_revision == "a9b0c1d2e3f5"
    assert scripts.get_revision("a9b0c1d2e3f5").down_revision == "e9a0b1c2d3f4"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


async def _in_scratch(engine, steps, check) -> None:
    """A pre-#730 ``sessions`` in a scratch schema, one deleted recording
    seeded, *steps* applied, then *check* run on the connection.

    One transaction, always rolled back, so the shared test schema (already
    post-#730, from ``create_all``) is never touched.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig730_{uuid.uuid4().hex[:8]}"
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
                    " title TEXT)"
                )
            )
            await conn.execute(
                text(
                    "INSERT INTO sessions VALUES (:id, 'approved', 'The Drowned Halls')"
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


async def test_upgrade_adds_an_empty_column(engine):
    async def check(conn):
        assert "audio_deleted_at" in await _columns(conn)
        row = (await conn.execute(text("SELECT * FROM sessions"))).mappings().one()
        # An old deletion says nothing it did not record.
        assert row["audio_deleted_at"] is None
        assert row["audio_processing_status"] == "approved"

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_upgrade_then_downgrade_gives_back_the_table(engine):
    async def check(conn):
        assert "audio_deleted_at" not in await _columns(conn)
        row = (await conn.execute(text("SELECT * FROM sessions"))).mappings().one()
        assert row["title"] == "The Drowned Halls"

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.downgrade()], check)


async def test_upgrade_is_safe_to_run_twice(engine):
    async def check(conn):
        assert "audio_deleted_at" in await _columns(conn)

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.upgrade()], check)
