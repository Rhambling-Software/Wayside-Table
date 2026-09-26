"""``a7b9c1d3e5f6``: an arc's soft delete, and the session a scene was made for
(lane 6 PR 3, #732, PREP-4).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()`` and ``downgrade()`` in a scratch
schema holding the tables it touches, as ``test_prep_sheets_migration`` does.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REVISION = "a7b9c1d3e5f6"
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / f"{REVISION}_planning.py"


def _module():
    spec = util.spec_from_file_location(REVISION, MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """The "one head" pin follows the newest migration (see test_notifications).

    It moved here from ``test_generation_history_migration`` when this landed
    on top of ``f6a8b0c2d4e5`` (lane 6 PR 2; re-chained at merge, it was
    written on top of ``b8c0d2e4f6a7``), and on to
    ``test_drop_generation_pinned_migration`` when ``d6f8b0c2e4a7`` (P12)
    landed on top of this.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("d6f8b0c2e4a7").down_revision == REVISION
    assert scripts.get_revision(REVISION).down_revision == "f6a8b0c2d4e5"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


CAMPAIGN = uuid.UUID(int=1)
S1 = uuid.UUID(int=11)
LIVE_ARC, DELETED_ARC = uuid.UUID(int=21), uuid.UUID(int=22)
SCENE = uuid.UUID(int=31)


async def _in_scratch(engine, steps, check) -> None:
    """The tables this migration touches, before it, in a scratch schema: one
    campaign, one session, two arcs and a scene. *steps* applied, then *check*
    run on the connection. Always rolled back."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"migl6p3_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for ddl in (
                "CREATE TABLE campaigns (id UUID PRIMARY KEY)",
                "CREATE TABLE sessions (id UUID PRIMARY KEY)",
                "CREATE TABLE campaign_arcs (id UUID PRIMARY KEY,"
                " campaign_id UUID NOT NULL REFERENCES campaigns (id),"
                " title TEXT NOT NULL)",
                "CREATE TABLE scenes (id UUID PRIMARY KEY,"
                " campaign_id UUID NOT NULL REFERENCES campaigns (id),"
                " name TEXT NOT NULL)",
            ):
                await conn.execute(text(ddl))
            await conn.execute(
                text("INSERT INTO campaigns VALUES (:c)"), {"c": CAMPAIGN}
            )
            await conn.execute(text("INSERT INTO sessions VALUES (:s)"), {"s": S1})
            for arc_id, title in (
                (LIVE_ARC, "The counted boats"),
                (DELETED_ARC, "The half-drowned bell"),
            ):
                await conn.execute(
                    text("INSERT INTO campaign_arcs VALUES (:a, :c, :t)"),
                    {"a": arc_id, "c": CAMPAIGN, "t": title},
                )
            await conn.execute(
                text("INSERT INTO scenes VALUES (:s, :c, 'The eel-weir')"),
                {"s": SCENE, "c": CAMPAIGN},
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


def _new_code_writes(module):
    """What lane 6's code writes once the columns exist."""
    from alembic import op

    op.execute(
        f"UPDATE campaign_arcs SET deleted_at = now() WHERE id = '{DELETED_ARC}'"
    )
    op.execute(f"UPDATE scenes SET session_id = '{S1}' WHERE id = '{SCENE}'")


async def _columns(conn, table: str) -> set[str]:
    rows = await conn.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = :t"
        ),
        {"t": table},
    )
    return {r[0] for r in rows.all()}


async def test_upgrade_adds_the_columns_empty(engine):
    async def check(conn):
        assert "deleted_at" in await _columns(conn, "campaign_arcs")
        assert "session_id" in await _columns(conn, "scenes")
        assert (
            await conn.scalar(
                text("SELECT count(*) FROM campaign_arcs WHERE deleted_at IS NULL")
            )
            == 2
        )
        assert await conn.scalar(text("SELECT session_id FROM scenes")) is None

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_deleting_the_session_leaves_the_scene(engine):
    async def check(conn):
        await conn.execute(text("DELETE FROM sessions WHERE id = :s"), {"s": S1})
        row = (await conn.execute(text("SELECT id, session_id FROM scenes"))).one()
        assert (row.id, row.session_id) == (SCENE, None)

    await _in_scratch(engine, [lambda m: m.upgrade(), _new_code_writes], check)


async def test_downgrade_deletes_a_deleted_arc_for_good(engine):
    """The old page has no Undo, so an arc deleted since the upgrade must not
    come back on the way down."""

    async def check(conn):
        assert "deleted_at" not in await _columns(conn, "campaign_arcs")
        assert "session_id" not in await _columns(conn, "scenes")
        rows = await conn.execute(text("SELECT id FROM campaign_arcs"))
        assert {r.id for r in rows.all()} == {LIVE_ARC}
        assert await conn.scalar(text("SELECT count(*) FROM scenes")) == 1

    await _in_scratch(
        engine,
        [lambda m: m.upgrade(), _new_code_writes, lambda m: m.downgrade()],
        check,
    )


async def test_up_down_up_and_twice_are_clean(engine):
    async def check(conn):
        assert "deleted_at" in await _columns(conn, "campaign_arcs")
        assert "session_id" in await _columns(conn, "scenes")

    await _in_scratch(
        engine,
        [
            lambda m: m.upgrade(),
            lambda m: m.upgrade(),
            lambda m: m.downgrade(),
            lambda m: m.downgrade(),
            lambda m: m.upgrade(),
        ],
        check,
    )
