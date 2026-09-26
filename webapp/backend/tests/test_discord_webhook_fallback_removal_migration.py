"""``c4e6a8b0d2f1``: the stored instance-wide Discord webhook fallback goes (D67, lane 9 B1).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. This runs its real ``upgrade()`` in a scratch schema holding just
``app_settings``, as ``test_backup_log_migration`` does.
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
    / "c4e6a8b0d2f1_drop_stored_discord_webhook_fallback.py"
)


def _module():
    spec = util.spec_from_file_location("c4e6a8b0d2f1", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits.

    The "one head" pin follows the newest migration (see test_notifications).
    It lived here while this was the tip — having moved here from
    ``test_backup_archive_paths_migration`` when this landed on top of
    ``a2c4e6f8b0d1`` (re-chained at merge: it was written on top of
    ``e5f7a9b1c3d4``) — and moved on to ``test_server_owner_migration`` when
    ``f1a3c5e7b9d2`` (lane 9 A, D68) landed on top of this.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("f1a3c5e7b9d2").down_revision == "c4e6a8b0d2f1"
    assert scripts.get_revision("c4e6a8b0d2f1").down_revision == "a2c4e6f8b0d1"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.drop_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


async def _in_scratch(engine, steps, check) -> None:
    """A scratch ``app_settings`` seeded with the fallback row and one other
    key, *steps* applied, then *check* run on the connection.

    One transaction, always rolled back, so the shared test schema is never
    touched.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig_l9b1_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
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
                    "('default_discord_webhook', "
                    '\'{"url": "https://discord.com/api/webhooks/1/tok"}\'::jsonb), '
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


async def _keys(conn) -> set[str]:
    rows = await conn.execute(text("SELECT key FROM app_settings"))
    return {r[0] for r in rows.all()}


async def test_upgrade_deletes_only_the_fallback_row(engine):
    async def check(conn):
        keys = await _keys(conn)
        assert "default_discord_webhook" not in keys
        assert "smtp_config" in keys

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_upgrade_is_safe_to_run_twice(engine):
    async def check(conn):
        assert "default_discord_webhook" not in await _keys(conn)

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.upgrade()], check)


async def test_downgrade_does_not_restore_the_row(engine):
    """There is nothing to give back — the value itself (a webhook URL) is
    what's gone, and recreating the key empty would not restore it."""

    async def check(conn):
        assert "default_discord_webhook" not in await _keys(conn)

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.downgrade()], check)
