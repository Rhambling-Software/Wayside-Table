"""``c8005a1b2c3d``: the public form of a play event (#1415, D366).

Runs the migration's real ``upgrade()`` and ``downgrade()`` in a scratch
schema: upgrade, downgrade, upgrade again.
"""

import uuid
from importlib import util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
VERSIONS = BACKEND_ROOT / "alembic" / "versions"
PUBLIC = VERSIONS / "c8005a1b2c3d_foundry_events_public_form.py"
PLAY = VERSIONS / "c7004a1b2c3d_foundry_play_record.py"


def _load(path, name):
    spec = util.spec_from_file_location(name, path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_revises_the_play_record_and_follows_the_house_style():
    module = _load(PUBLIC, "c8005a1b2c3d")
    assert module.down_revision == "c7004a1b2c3d"
    source = PUBLIC.read_text(encoding="utf-8")
    assert "op.create_table(" not in source and "sa.Enum(" not in source


async def test_upgrade_downgrade_upgrade_and_the_downgrade_hides_names(engine):
    play, public = _load(PLAY, "c7004"), _load(PUBLIC, "c8005")
    schema = f"mig_pp_{uuid.uuid4().hex[:8]}"

    def run(sync_conn, module, step):
        with Operations.context(MigrationContext.configure(sync_conn)):
            getattr(module, step)()

    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for table in ("campaigns", "sessions", "foundry_worlds"):
                await conn.execute(text(f"CREATE TABLE {table} (id UUID PRIMARY KEY)"))
            await conn.run_sync(run, play, "upgrade")

            async def columns():
                return set(
                    (
                        await conn.execute(
                            text(
                                "SELECT column_name FROM information_schema.columns"
                                " WHERE table_schema = :s"
                                " AND table_name = 'foundry_events'"
                            ),
                            {"s": schema},
                        )
                    ).scalars()
                )

            wanted = {"public_summary", "public_actor_name", "public_data"}
            assert not wanted & await columns()
            await conn.run_sync(run, public, "upgrade")
            assert wanted <= await columns()

            campaign, session = uuid.uuid4(), uuid.uuid4()
            await conn.execute(
                text("INSERT INTO campaigns VALUES (:i)"), {"i": campaign}
            )
            await conn.execute(text("INSERT INTO sessions VALUES (:i)"), {"i": session})
            insert = text(
                "INSERT INTO foundry_events (id, campaign_id, session_id, source_id,"
                " at, kind, audience, summary, public_summary)"
                " VALUES (:i, :c, :s, :src, now(), 'roll', 'public', 'x', :p)"
            )
            for src, pub in (("a", "A creature rolled"), ("b", None)):
                await conn.execute(
                    insert,
                    {
                        "i": uuid.uuid4(),
                        "c": campaign,
                        "s": session,
                        "src": src,
                        "p": pub,
                    },
                )

            await conn.run_sync(run, public, "downgrade")
            assert not wanted & await columns()
            rows = dict(
                (
                    await conn.execute(
                        text("SELECT source_id, audience FROM foundry_events")
                    )
                ).all()
            )
            assert rows == {"a": "gm", "b": "public"}

            await conn.run_sync(run, public, "upgrade")
            assert wanted <= await columns()
        finally:
            await transaction.rollback()
