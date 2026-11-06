"""``a1257b0c1d2e``: ``name_offers`` (#1257)."""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "a1257b0c1d2e_name_offers.py"


def _module():
    spec = util.spec_from_file_location("a1257b0c1d2e", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_follows_fact_suggestions():
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)
    assert scripts.get_revision("a1257b0c1d2e").down_revision == "f1280a0b1c2d"
    # The single-head pin lives in tests/export/test_import_jobs_migration.py.
    assert len(scripts.get_heads()) == 1


def test_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.create_table(" not in source and "sa.Enum(" not in source
    assert "CREATE TYPE" not in source
    assert "DROP TABLE IF EXISTS name_offers" in source
    assert "\nfrom app" not in source and "\nimport app" not in source


def test_the_model_matches_the_table():
    from app.models.name_offer import NameOffer

    assert [c.name for c in NameOffer.__table__.primary_key.columns] == [
        "campaign_id",
        "name_key",
    ]


async def test_up_down_up(engine):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig1257_{uuid.uuid4().hex[:8]}"
    campaign = uuid.uuid4()

    async def has_table(conn):
        return bool(
            await conn.scalar(
                text(
                    "SELECT count(*) FROM information_schema.tables"
                    " WHERE table_schema = :s AND table_name = 'name_offers'"
                ),
                {"s": schema},
            )
        )

    async def run(conn, step):
        def apply(sync_conn):
            context = MigrationContext.configure(sync_conn)
            with Operations.context(context):
                getattr(module, step)()

        await conn.run_sync(apply)

    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(text("CREATE TABLE campaigns (id UUID PRIMARY KEY)"))
            await conn.execute(
                text("INSERT INTO campaigns VALUES (:i)"), {"i": campaign}
            )

            await run(conn, "upgrade")
            assert await has_table(conn)
            insert = text(
                "INSERT INTO name_offers (campaign_id, name_key) VALUES (:c, :k)"
            )
            await conn.execute(insert, {"c": campaign, "k": "ald broadwell"})
            nested = await conn.begin_nested()
            with pytest.raises(IntegrityError):
                await conn.execute(insert, {"c": campaign, "k": "ald broadwell"})
            await nested.rollback()
            # The campaign going takes its memory with it.
            await conn.execute(text("DELETE FROM campaigns"))
            assert await conn.scalar(text("SELECT count(*) FROM name_offers")) == 0

            await run(conn, "downgrade")
            assert not await has_table(conn)
            await run(conn, "upgrade")
            assert await has_table(conn)
        finally:
            await transaction.rollback()
