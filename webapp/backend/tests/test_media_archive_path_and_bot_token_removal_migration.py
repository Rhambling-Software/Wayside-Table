"""``b3d5f7a9c1e4``: the media archive's own path, and the stored Discord bot
token goes (#795, IS-396, D139, A2, lane 9 B2).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()``/``downgrade()`` in a scratch
schema, as ``test_backup_archive_paths_migration`` and
``test_discord_webhook_fallback_removal_migration`` do — one nullable column
on a table only this migration touches, and one data-only delete, both in the
same scratch schema since the migration itself does both.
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
    BACKEND_ROOT
    / "alembic"
    / "versions"
    / "b3d5f7a9c1e4_media_archive_path_and_bot_token_removal.py"
)


def _module():
    spec = util.spec_from_file_location("b3d5f7a9c1e4", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """The "one head" pin follows the newest migration (see test_notifications).

    It moved here from ``test_server_owner_migration`` when this landed on top
    of ``f1a3c5e7b9d2`` (lane 9 A, D68) — re-chained at merge: it was written
    on top of ``c4e6a8b0d2f1`` (lane 9 B1) — and on to lane 6's
    ``test_drop_generation_pinned_migration`` when ``b8c0d2e4f6a7`` was
    re-chained on top of this.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("b8c0d2e4f6a7").down_revision == "b3d5f7a9c1e4"
    assert scripts.get_revision("b3d5f7a9c1e4").down_revision == "f1a3c5e7b9d2"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.drop_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


async def _in_scratch(engine, steps, check) -> None:
    """A scratch schema with ``backup_logs`` and ``app_settings``, seeded,
    *steps* applied, then *check* run on the connection.

    One transaction, always rolled back, so the shared test schema is never
    touched.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig_l9b2_{uuid.uuid4().hex[:8]}"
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
            await conn.execute(
                text(
                    "CREATE TABLE app_settings ("
                    " key TEXT PRIMARY KEY,"
                    " value JSONB,"
                    " updated_at TIMESTAMPTZ NOT NULL DEFAULT now())"
                )
            )
            await conn.execute(
                text(
                    "INSERT INTO app_settings (key, value) VALUES "
                    "('discord_bot_token', "
                    '\'{"token": "encrypted-blob"}\'::jsonb), '
                    "('smtp_config', '{\"host\": \"smtp.example.com\"}'::jsonb)"
                )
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


async def _setting_keys(conn) -> set[str]:
    rows = await conn.execute(text("SELECT key FROM app_settings"))
    return {r[0] for r in rows.all()}


async def test_upgrade_adds_an_empty_media_archive_column(engine):
    async def check(conn):
        assert "media_archive_path" in await _columns(conn)
        row = (await conn.execute(text("SELECT * FROM backup_logs"))).mappings().one()
        # An old row never recorded one; nothing is invented for it.
        assert row["media_archive_path"] is None
        assert row["destination"] == "/app/backups/questboard_20260101T000000Z.dump"

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_upgrade_deletes_only_the_bot_token_row(engine):
    async def check(conn):
        keys = await _setting_keys(conn)
        assert "discord_bot_token" not in keys
        assert "smtp_config" in keys

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_upgrade_is_safe_to_run_twice(engine):
    async def check(conn):
        assert "media_archive_path" in await _columns(conn)
        assert "discord_bot_token" not in await _setting_keys(conn)

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.upgrade()], check)


async def test_downgrade_drops_the_column_and_does_not_restore_the_token(engine):
    """There is nothing to give the token row back — the value itself (a
    Discord bot token) is what's gone, and recreating the key empty would not
    restore it."""

    async def check(conn):
        assert "media_archive_path" not in await _columns(conn)
        assert "discord_bot_token" not in await _setting_keys(conn)
        row = (await conn.execute(text("SELECT * FROM backup_logs"))).mappings().one()
        assert row["destination"] == "/app/backups/questboard_20260101T000000Z.dump"

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.downgrade()], check)
