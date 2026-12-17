"""``b689a1b2c3d4``: a scene and its Foundry map (#689, D383).

The harness builds its schema with ``create_all``, so this runs the migration's
real ``upgrade()`` and ``downgrade()`` in a scratch schema: upgrade, downgrade,
upgrade again.
"""

import uuid
from datetime import datetime, timezone
from importlib import util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "b689a1b2c3d4_scene_foundry_map.py"


def _module():
    spec = util.spec_from_file_location("b689a1b2c3d4", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_revises_the_pronoun_mix_and_follows_the_house_style():
    module = _module()
    assert module.down_revision == "b1376a1b2c3d"
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.create_table(" not in source and "sa.Enum(" not in source


async def test_upgrade_downgrade_upgrade(engine):
    module = _module()
    schema = f"mig_sm_{uuid.uuid4().hex[:8]}"

    def run(sync_conn, step):
        with Operations.context(MigrationContext.configure(sync_conn)):
            getattr(module, step)()

    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(
                text(
                    "CREATE TABLE scenes (id UUID PRIMARY KEY, campaign_id UUID NOT NULL,"
                    " name TEXT NOT NULL, deleted_at TIMESTAMPTZ)"
                )
            )
            await conn.execute(
                text("CREATE TABLE foundry_worlds (id UUID PRIMARY KEY)")
            )
            await conn.execute(
                text(
                    "CREATE TABLE foundry_commands (id UUID PRIMARY KEY, kind TEXT NOT NULL,"
                    " source_type TEXT NOT NULL,"
                    " CONSTRAINT ck_foundry_commands_kind CHECK (kind IN ("
                    "'create_actor', 'update_actor', 'create_journal', 'update_journal',"
                    " 'create_character', 'update_character', 'set_play')),"
                    " CONSTRAINT ck_foundry_commands_source_type CHECK (source_type IN ("
                    "'generation_result', 'lore_entry', 'reference_entry', 'character_sheet')))"
                )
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

            async def refused(sql, **params):
                sp = await conn.begin_nested()
                with pytest.raises(IntegrityError):
                    await conn.execute(text(sql), params)
                await sp.rollback()

            await conn.run_sync(run, "upgrade")
            assert {"foundry_scene_id", "foundry_scene_name"} <= await columns("scenes")
            assert {"scenes", "active_scene"} <= await columns("foundry_worlds")

            camp = uuid.uuid4()
            insert = (
                "INSERT INTO scenes (id, campaign_id, name, foundry_scene_id, deleted_at)"
                " VALUES (:i, :c, 'n', :m, :d)"
            )
            await conn.execute(
                text(insert), {"i": uuid.uuid4(), "c": camp, "m": "Map1", "d": None}
            )
            # One map, one live scene of the campaign.
            await refused(insert, i=uuid.uuid4(), c=camp, m="Map1", d=None)
            # A deleted scene, an unpaired one and another campaign's are fine.
            await conn.execute(
                text(insert),
                {
                    "i": uuid.uuid4(),
                    "c": camp,
                    "m": "Map1",
                    "d": datetime(2026, 12, 1, tzinfo=timezone.utc),
                },
            )
            await conn.execute(
                text(insert), {"i": uuid.uuid4(), "c": camp, "m": None, "d": None}
            )
            await conn.execute(
                text(insert),
                {"i": uuid.uuid4(), "c": uuid.uuid4(), "m": "Map1", "d": None},
            )

            cmd = "INSERT INTO foundry_commands VALUES (:i, :k, :s)"
            await conn.execute(
                text(cmd), {"i": uuid.uuid4(), "k": "view_scene", "s": "scene"}
            )
            await conn.execute(
                text(cmd), {"i": uuid.uuid4(), "k": "set_play", "s": "character_sheet"}
            )
            await refused(cmd, i=uuid.uuid4(), k="nope", s="scene")
            await refused(cmd, i=uuid.uuid4(), k="view_scene", s="nope")

            await conn.run_sync(run, "downgrade")
            assert not {"foundry_scene_id", "foundry_scene_name"} & await columns(
                "scenes"
            )
            assert not {"scenes", "active_scene"} & await columns("foundry_worlds")
            # The rows the narrow CHECKs could not hold are gone; the rest stay.
            kinds = set(
                (
                    await conn.execute(text("SELECT kind FROM foundry_commands"))
                ).scalars()
            )
            assert kinds == {"set_play"}
            await refused(cmd, i=uuid.uuid4(), k="view_scene", s="scene")

            await conn.run_sync(run, "upgrade")
            assert {"foundry_scene_id"} <= await columns("scenes")
        finally:
            await transaction.rollback()
