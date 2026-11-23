"""``c7004a1b2c3d``: ``foundry_events`` and ``sessions.recording_t0`` (#1382).

The harness builds its schema with ``create_all``, so this runs the migration's
real ``upgrade()`` and ``downgrade()`` in a scratch schema: upgrade, downgrade,
upgrade again.
"""

import uuid
from importlib import util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models.foundry import FoundryEvent

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATION = (
    BACKEND_ROOT / "alembic" / "versions" / "c7004a1b2c3d_foundry_play_record.py"
)


def _module():
    spec = util.spec_from_file_location("c7004a1b2c3d", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_revises_the_journals_migration_and_follows_the_house_style():
    module = _module()
    assert module.down_revision == "c6004a1b2c3d"
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.create_table(" not in source and "sa.Enum(" not in source
    assert "DROP TABLE IF EXISTS foundry_events" in source
    assert "DROP COLUMN IF EXISTS recording_t0" in source


def test_the_kinds_match_the_model():
    from app.models.foundry import PLAY_KINDS

    assert _module().KINDS == PLAY_KINDS


async def test_upgrade_downgrade_upgrade(engine):
    module = _module()
    schema = f"mig_pr_{uuid.uuid4().hex[:8]}"

    def run(sync_conn, step):
        with Operations.context(MigrationContext.configure(sync_conn)):
            getattr(module, step)()

    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for table in ("campaigns", "sessions", "foundry_worlds"):
                await conn.execute(text(f"CREATE TABLE {table} (id UUID PRIMARY KEY)"))

            async def columns(table):
                return set(
                    (
                        await conn.execute(
                            text(
                                "SELECT column_name FROM information_schema.columns"
                                " WHERE table_schema = :s AND table_name = :t"
                            ),
                            {"s": schema, "t": table},
                        )
                    ).scalars()
                )

            await conn.run_sync(run, "upgrade")
            # The public-form columns came with c8005a1b2c3d (D366).
            assert await columns("foundry_events") == set(
                FoundryEvent.__table__.c.keys()
            ) - {
                "public_summary",
                "public_actor_name",
                "public_data",
                # d9006a1b2c3d (#1427)
                "author_user_id",
                "author_member_id",
                "party_member_ids",
            }
            assert "recording_t0" in await columns("sessions")

            campaign, session = uuid.uuid4(), uuid.uuid4()
            await conn.execute(
                text("INSERT INTO campaigns VALUES (:i)"), {"i": campaign}
            )
            await conn.execute(text("INSERT INTO sessions VALUES (:i)"), {"i": session})
            insert = text(
                "INSERT INTO foundry_events (id, campaign_id, session_id, source_id,"
                " at, kind, audience, summary)"
                " VALUES (:i, :c, :s, :src, now(), :k, :a, 'x')"
            )

            def args(**over):
                return {
                    "i": uuid.uuid4(),
                    "c": campaign,
                    "s": session,
                    "src": "chat:1",
                    "k": "roll",
                    "a": "public",
                    **over,
                }

            await conn.execute(insert, args())
            row = (
                await conn.execute(text("SELECT data, world_id FROM foundry_events"))
            ).one()
            assert row.data == {} and row.world_id is None
            for over in ({}, {"k": "travel"}, {"a": "everyone", "src": "chat:2"}):
                sp = await conn.begin_nested()
                with pytest.raises(IntegrityError):  # unique source, kind, audience
                    await conn.execute(insert, args(**over))
                await sp.rollback()

            await conn.execute(text("DELETE FROM sessions"))
            assert (
                await conn.execute(text("SELECT count(*) FROM foundry_events"))
            ).scalar() == 0

            await conn.run_sync(run, "downgrade")
            assert await columns("foundry_events") == set()
            assert "recording_t0" not in await columns("sessions")

            await conn.run_sync(run, "upgrade")
            assert await columns("foundry_events")
            assert "recording_t0" in await columns("sessions")
        finally:
            await transaction.rollback()
