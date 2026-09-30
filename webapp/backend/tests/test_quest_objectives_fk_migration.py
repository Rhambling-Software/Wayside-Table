"""``a9430d1e2f3b``: a quest objective's quest foreign key is deferred (#943).

A raw ``DELETE FROM campaigns`` reaches an objective that has a
``done_session_id`` by two routes at once: CASCADE through the quest page, and
SET NULL through the session. Postgres can run the SET NULL's update after the
quest is gone, and an immediate foreign key then fails it. The suite builds its
schema with ``create_all``, so the first test exercises the model's constraint;
the last two run the migration's real ``upgrade()`` / ``downgrade()``.
"""

from __future__ import annotations

from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.plot_thread import QuestStatus
from app.models.quest import QuestDetails, QuestObjective
from app.models.session import SchedulingMode, Session, SessionStatus

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = (
    BACKEND_ROOT
    / "alembic"
    / "versions"
    / "a9430d1e2f3b_quest_objectives_fk_deferred.py"
)
FK = "quest_objectives_lore_entry_id_fkey"


def _module():
    spec = util.spec_from_file_location("ma9430d1e2f3b", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """The "one head" pin moved to ``tests/sheets/test_sheets_migration`` with
    ``11a1b2c3d4e5`` (lane 11 PR 3: character sheets)."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("11a1b2c3d4e5").down_revision == "a9430d1e2f3b"
    assert scripts.get_revision("a9430d1e2f3b").down_revision == "10e5f6a7b8c9"


async def test_a_raw_campaign_delete_works_with_a_done_objective(db, gm_user):
    campaign = Campaign(name="Raw delete", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(campaign)
    await db.flush()
    session = Session(
        campaign_id=campaign.id,
        title="The coast road",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
    )
    quest = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.quest,
        title="Who cut the bridge chain",
        body="",
        audience_kind="gm",
    )
    db.add_all([session, quest])
    await db.flush()
    db.add(QuestDetails(lore_entry_id=quest.id, status=QuestStatus.active))
    await db.flush()
    db.add(
        QuestObjective(
            lore_entry_id=quest.id,
            position=0,
            text="Find the chain",
            done_session_id=session.id,
        )
    )
    await db.flush()

    await db.execute(text("DELETE FROM campaigns WHERE id = :id"), {"id": campaign.id})
    # A deferred constraint is only checked at commit; check it now.
    await db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))

    left = await db.scalar(text("SELECT count(*) FROM quest_objectives"))
    assert left == 0


async def _run(conn, fn) -> None:
    def apply(sync_conn):
        with Operations.context(MigrationContext.configure(sync_conn)):
            fn()

    await conn.run_sync(apply)


async def _timing(conn) -> tuple[bool, bool]:
    row = (
        await conn.execute(
            text(
                "SELECT condeferrable, condeferred FROM pg_constraint "
                "WHERE conname = :n AND conrelid = 'qs_scratch.quest_objectives'::regclass"
            ),
            {"n": FK},
        )
    ).one()
    return row[0], row[1]


async def test_upgrade_defers_the_constraint_and_downgrade_restores_it(engine):
    module = _module()
    async with engine.connect() as conn:
        await conn.execute(text("CREATE SCHEMA qs_scratch"))
        try:
            await conn.execute(text("SET LOCAL search_path TO qs_scratch"))
            await conn.execute(
                text("CREATE TABLE quest_details (lore_entry_id UUID PRIMARY KEY)")
            )
            await conn.execute(
                text(
                    "CREATE TABLE quest_objectives (id UUID PRIMARY KEY, "
                    "lore_entry_id UUID NOT NULL REFERENCES quest_details "
                    "(lore_entry_id) ON DELETE CASCADE)"
                )
            )
            assert await _timing(conn) == (False, False)

            await _run(conn, module.upgrade)
            assert await _timing(conn) == (True, True)

            await _run(conn, module.downgrade)
            assert await _timing(conn) == (False, False)

            await _run(conn, module.upgrade)
            assert await _timing(conn) == (True, True)
        finally:
            await conn.rollback()
