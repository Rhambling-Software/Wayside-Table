"""``a2c4e6f8b0d1``: the audio archive's own path on the backup row (#795).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()`` and ``downgrade()`` in a scratch
schema, as ``test_audio_deleted_at_migration`` does: one nullable column, no
backfill, on a table only this migration touches.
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
    BACKEND_ROOT / "alembic" / "versions" / "a2c4e6f8b0d1_backup_archive_paths.py"
)


def _module():
    spec = util.spec_from_file_location("a2c4e6f8b0d1", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """The "one head" pin follows the newest migration (see test_notifications).

    It moved here from ``test_drop_scene_text_migration`` when this landed on
    top of ``e5f7a9b1c3d4`` (#795), and on to
    ``test_discord_webhook_fallback_removal_migration`` when ``c4e6a8b0d2f1``
    (lane 9 B1, D67) landed on top of this.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("c4e6a8b0d2f1").down_revision == "a2c4e6f8b0d1"
    assert scripts.get_revision("a2c4e6f8b0d1").down_revision == "e5f7a9b1c3d4"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


async def _in_scratch(engine, steps, check) -> None:
    """A ``backup_logs`` in a scratch schema, one row seeded, *steps* applied,
    then *check* run on the connection.

    One transaction, always rolled back, so the shared test schema (already
    post-#795, from ``create_all``) is never touched.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig795_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(
                text(
                    "CREATE TABLE backup_logs ("
                    " id UUID PRIMARY KEY,"
                    " destination TEXT,"
                    " remote_destination TEXT)"
                )
            )
            await conn.execute(
                text(
                    "INSERT INTO backup_logs VALUES "
                    "(:id, '/app/backups/questboard_20260101T000000Z.dump', NULL)"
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
            "WHERE table_schema = current_schema() AND table_name = 'backup_logs'"
        )
    )
    return {r[0] for r in rows.all()}


async def test_upgrade_adds_an_empty_column(engine):
    async def check(conn):
        assert "audio_archive_path" in await _columns(conn)
        row = (await conn.execute(text("SELECT * FROM backup_logs"))).mappings().one()
        # An old row never recorded one; nothing is invented for it.
        assert row["audio_archive_path"] is None
        assert row["destination"] == "/app/backups/questboard_20260101T000000Z.dump"

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_upgrade_then_downgrade_gives_back_the_table(engine):
    async def check(conn):
        assert "audio_archive_path" not in await _columns(conn)
        row = (await conn.execute(text("SELECT * FROM backup_logs"))).mappings().one()
        assert row["destination"] == "/app/backups/questboard_20260101T000000Z.dump"

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.downgrade()], check)


async def test_upgrade_is_safe_to_run_twice(engine):
    async def check(conn):
        assert "audio_archive_path" in await _columns(conn)

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.upgrade()], check)
