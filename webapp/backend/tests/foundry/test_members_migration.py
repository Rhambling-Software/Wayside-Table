"""``b6003a1b2c3d``: Foundry member sync, ``foundry_actors`` and two columns (#7, #8).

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

from app.models.foundry import FoundryActor

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "b6003a1b2c3d_foundry_members.py"


def _module():
    spec = util.spec_from_file_location("b6003a1b2c3d", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_revises_the_push_migration_and_follows_the_house_style():
    module = _module()
    assert module.down_revision == "a5002b3c4d5e"
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.create_table(" not in source and "sa.Enum(" not in source
    assert "DROP TABLE IF EXISTS foundry_actors" in source


async def test_upgrade_downgrade_upgrade(engine):
    module = _module()
    schema = f"mig_fm_{uuid.uuid4().hex[:8]}"

    def run(sync_conn, step):
        with Operations.context(MigrationContext.configure(sync_conn)):
            getattr(module, step)()

    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(text("CREATE TABLE campaigns (id UUID PRIMARY KEY)"))
            await conn.execute(
                text("CREATE TABLE foundry_worlds (id UUID PRIMARY KEY)")
            )
            await conn.execute(
                text("CREATE TABLE campaign_characters (id UUID PRIMARY KEY)")
            )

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
            # owner_ids came with d9006a1b2c3d (#1427).
            assert await columns("foundry_actors") == set(
                FoundryActor.__table__.c.keys()
            ) - {"owner_ids"}
            assert {"foundry_document_id", "foundry_link_source"} <= await columns(
                "campaign_characters"
            )

            campaign, world, char = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
            await conn.execute(
                text("INSERT INTO campaigns VALUES (:i)"), {"i": campaign}
            )
            await conn.execute(
                text("INSERT INTO foundry_worlds VALUES (:i)"), {"i": world}
            )
            await conn.execute(
                text("INSERT INTO campaign_characters VALUES (:i)"), {"i": char}
            )
            insert = text(
                "INSERT INTO foundry_actors (id, campaign_id, world_id, document_id,"
                " name, synced_at) VALUES (:i, :c, :w, 'A1', 'n', now())"
            )
            await conn.execute(insert, {"i": uuid.uuid4(), "c": campaign, "w": world})
            row = (
                await conn.execute(text('SELECT owners, "values" FROM foundry_actors'))
            ).one()
            assert row.owners == [] and row[1] == {}
            sp = await conn.begin_nested()
            with pytest.raises(IntegrityError):  # unique (world_id, document_id)
                await conn.execute(
                    insert, {"i": uuid.uuid4(), "c": campaign, "w": world}
                )
            await sp.rollback()
            sp = await conn.begin_nested()
            with pytest.raises(IntegrityError):  # CHECK on the link source
                await conn.execute(
                    text("UPDATE campaign_characters SET foundry_link_source = 'x'")
                )
            await sp.rollback()
            await conn.execute(
                text("UPDATE campaign_characters SET foundry_link_source = 'gm'")
            )

            await conn.run_sync(run, "downgrade")
            assert await columns("foundry_actors") == set()
            assert not {"foundry_document_id", "foundry_link_source"} & await columns(
                "campaign_characters"
            )

            await conn.run_sync(run, "upgrade")
            assert "foundry_actors" and await columns("foundry_actors")
        finally:
            await transaction.rollback()
