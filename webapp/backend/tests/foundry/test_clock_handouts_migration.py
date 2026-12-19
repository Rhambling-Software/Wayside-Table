"""``d1382a1b2c3d``: Foundry's clock, handouts and "Previously on..." (#1382).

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

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATION = (
    BACKEND_ROOT / "alembic" / "versions" / "d1382a1b2c3d_foundry_clock_handouts.py"
)


def _module():
    spec = util.spec_from_file_location("d1382a1b2c3d", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_revises_the_scene_map_and_follows_the_house_style():
    module = _module()
    assert module.down_revision == "b689a1b2c3d4"
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.create_table(" not in source and "sa.Enum(" not in source


async def test_upgrade_downgrade_upgrade(engine):
    module = _module()
    schema = f"mig_ck_{uuid.uuid4().hex[:8]}"

    def run(sync_conn, step):
        with Operations.context(MigrationContext.configure(sync_conn)):
            getattr(module, step)()

    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for table in ("sessions", "campaigns"):
                await conn.execute(text(f"CREATE TABLE {table} (id UUID PRIMARY KEY)"))
            await conn.execute(
                text("CREATE TABLE foundry_worlds (id UUID PRIMARY KEY)")
            )
            kinds = (
                "'create_actor', 'update_actor', 'create_journal', 'update_journal',"
                " 'create_character', 'update_character', 'set_play', 'view_scene'"
            )
            await conn.execute(
                text(
                    "CREATE TABLE foundry_commands (id UUID PRIMARY KEY, kind TEXT NOT NULL,"
                    " source_type TEXT NOT NULL,"
                    f" CONSTRAINT ck_foundry_commands_kind CHECK (kind IN ({kinds})),"
                    " CONSTRAINT ck_foundry_commands_source_type CHECK (source_type IN ("
                    "'generation_result', 'lore_entry', 'reference_entry', 'character_sheet', 'scene')))"
                )
            )
            await conn.execute(
                text(
                    "CREATE TABLE foundry_links (id UUID PRIMARY KEY, source_type TEXT NOT NULL,"
                    " CONSTRAINT ck_foundry_links_source_type CHECK (source_type IN ("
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
            assert {"world_time", "date_label", "clock_reported_at"} <= await columns(
                "foundry_worlds"
            )
            assert {
                "session_id",
                "campaign_id",
                "start_world_time",
                "end_world_time",
                "span_dismissed_at",
                "recap_queued_at",
            } == await columns("foundry_session_clock")

            cmd = "INSERT INTO foundry_commands VALUES (:i, :k, :s)"
            await conn.execute(
                text(cmd), {"i": uuid.uuid4(), "k": "show_journal", "s": "shelf_reveal"}
            )
            await conn.execute(
                text(cmd),
                {"i": uuid.uuid4(), "k": "show_journal", "s": "session_recap"},
            )
            await conn.execute(
                text(cmd), {"i": uuid.uuid4(), "k": "set_play", "s": "character_sheet"}
            )
            await refused(cmd, i=uuid.uuid4(), k="nope", s="scene")
            await refused(cmd, i=uuid.uuid4(), k="show_journal", s="nope")
            link = "INSERT INTO foundry_links VALUES (:i, :s)"
            await conn.execute(text(link), {"i": uuid.uuid4(), "s": "shelf_reveal"})
            await conn.execute(text(link), {"i": uuid.uuid4(), "s": "lore_entry"})
            await refused(link, i=uuid.uuid4(), s="nope")

            # One clock row per session, and it goes with the session.
            sid, cid = uuid.uuid4(), uuid.uuid4()
            await conn.execute(text("INSERT INTO sessions VALUES (:i)"), {"i": sid})
            await conn.execute(text("INSERT INTO campaigns VALUES (:i)"), {"i": cid})
            clock = "INSERT INTO foundry_session_clock (session_id, campaign_id) VALUES (:s, :c)"
            await conn.execute(text(clock), {"s": sid, "c": cid})
            await refused(clock, s=sid, c=cid)
            await conn.execute(text("DELETE FROM sessions WHERE id = :i"), {"i": sid})
            assert (
                await conn.execute(text("SELECT count(*) FROM foundry_session_clock"))
            ).scalar() == 0

            await conn.run_sync(run, "downgrade")
            assert not {
                "world_time",
                "date_label",
                "clock_reported_at",
            } & await columns("foundry_worlds")
            assert await columns("foundry_session_clock") == set()
            kinds_left = set(
                (
                    await conn.execute(text("SELECT kind FROM foundry_commands"))
                ).scalars()
            )
            assert kinds_left == {"set_play"}
            links_left = set(
                (
                    await conn.execute(text("SELECT source_type FROM foundry_links"))
                ).scalars()
            )
            assert links_left == {"lore_entry"}
            await refused(cmd, i=uuid.uuid4(), k="show_journal", s="scene")

            await conn.run_sync(run, "upgrade")
            assert "world_time" in await columns("foundry_worlds")
        finally:
            await transaction.rollback()
