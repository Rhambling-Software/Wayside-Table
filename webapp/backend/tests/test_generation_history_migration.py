"""``f6a8b0c2d4e5``: History's soft delete, and P4's move of the pinned runs
(lane 6 PR 2, #732, D39, IS-336, IS-344).

D39 retires History's keep-pin: a run is kept by being in a sheet, and
anything else clears after 30 days. So at the upgrade each pinned run moves
into the prep sheet of the session it was made for, under Generated (P4(a)):
kept, not carried forward, no pin. A pinned run made for no session goes to
For later. Nothing is deleted.

The suite builds its schema with ``create_all``, so these run the real
``upgrade()`` and ``downgrade()`` in a scratch schema, as
``test_prep_sheets_migration`` does.
"""

from __future__ import annotations

import json
import uuid
from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REVISION = "f6a8b0c2d4e5"
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / f"{REVISION}_generation_history.py"


def _module():
    spec = util.spec_from_file_location(REVISION, MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """The "one head" pin follows the newest migration (see test_notifications).

    It moved here from ``test_prep_sheets_migration`` when this landed on top
    of ``b8c0d2e4f6a7`` (lane 6 PR 1a), and on to ``test_planning_migration``
    when ``a7b9c1d3e5f6`` (lane 6 PR 3) was re-chained on top of this.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("a7b9c1d3e5f6").down_revision == REVISION
    assert scripts.get_revision(REVISION).down_revision == "b8c0d2e4f6a7"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


CAMPAIGN = uuid.UUID(int=1)
S1, S2 = uuid.UUID(int=11), uuid.UUID(int=12)
DANA = uuid.UUID(int=21)
#: Pinned, made for Session 1: into its sheet.
FOR_S1 = uuid.UUID(int=101)
#: Pinned, made for no session: For later.
NO_SESSION = uuid.UUID(int=102)
#: Pinned but failed: nothing to keep, and left pinned so nothing is lost.
FAILED = uuid.UUID(int=103)
#: Not pinned: untouched.
LOOSE = uuid.UUID(int=104)
#: Pinned, and already in Session 2's sheet: no second item.
ALREADY = uuid.UUID(int=105)
#: A second pinned run for Session 1, made later: under the first.
LATER_S1 = uuid.UUID(int=106)
EXISTING_ITEM = uuid.UUID(int=201)


async def _in_scratch(engine, steps, check) -> None:
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"migl6p2_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for ddl in (
                "CREATE TABLE campaigns (id UUID PRIMARY KEY)",
                "CREATE TABLE sessions (id UUID PRIMARY KEY)",
                "CREATE TABLE generation_results (id UUID PRIMARY KEY,"
                " campaign_id UUID NOT NULL, tool_id TEXT NOT NULL,"
                " params JSONB NOT NULL DEFAULT '{}'::jsonb, output JSONB,"
                " status TEXT NOT NULL DEFAULT 'pending',"
                " pinned BOOLEAN NOT NULL DEFAULT false,"
                " session_id UUID REFERENCES sessions (id) ON DELETE SET NULL,"
                " created_by UUID,"
                " created_at TIMESTAMPTZ NOT NULL DEFAULT now())",
                "CREATE TABLE prep_items (id UUID PRIMARY KEY,"
                " campaign_id UUID NOT NULL, session_id UUID,"
                " section TEXT NOT NULL, kind TEXT NOT NULL,"
                " generation_result_id UUID REFERENCES generation_results (id)"
                "   ON DELETE SET NULL,"
                " lore_entry_id UUID, reference_entry_id UUID,"
                " snapshot JSONB NOT NULL DEFAULT '{}'::jsonb, pin_id UUID,"
                " sort INTEGER NOT NULL DEFAULT 0, removed_at TIMESTAMPTZ,"
                " created_by UUID,"
                " created_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
                " updated_at TIMESTAMPTZ NOT NULL DEFAULT now())",
            ):
                await conn.execute(text(ddl))
            await conn.execute(
                text("INSERT INTO campaigns VALUES (:c)"), {"c": CAMPAIGN}
            )
            for session in (S1, S2):
                await conn.execute(
                    text("INSERT INTO sessions VALUES (:s)"), {"s": session}
                )
            runs = (
                (
                    FOR_S1,
                    "description",
                    "ready",
                    True,
                    S1,
                    5,
                    {"one_liner": "Lamps sway.", "paragraph": "Scales creak."},
                ),
                (
                    NO_SESSION,
                    "names",
                    "ready",
                    True,
                    None,
                    4,
                    {"options": [{"name": "Blackwake", "description": ""}]},
                ),
                (FAILED, "loot_parcel", "failed", True, S1, 3, None),
                (LOOSE, "rumor", "ready", False, S1, 2, {"rumors": []}),
                (
                    ALREADY,
                    "instant_npc",
                    "ready",
                    True,
                    S2,
                    1,
                    {"name": "Halvard Crane"},
                ),
                (
                    LATER_S1,
                    "random_table",
                    "ready",
                    True,
                    S1,
                    0,
                    {"die_size": 6, "entries": []},
                ),
            )
            for run_id, tool, status, pinned, session, days_ago, output in runs:
                await conn.execute(
                    text(
                        "INSERT INTO generation_results (id, campaign_id, tool_id,"
                        " status, pinned, session_id, created_by, output, created_at)"
                        " VALUES (:id, :c, :tool, :status, :pinned, :s, :by,"
                        " CAST(:output AS JSONB), now() - make_interval(days => :ago))"
                    ),
                    {
                        "id": run_id,
                        "c": CAMPAIGN,
                        "tool": tool,
                        "status": status,
                        "pinned": pinned,
                        "s": session,
                        "by": DANA,
                        "output": json.dumps(output) if output is not None else None,
                        "ago": days_ago,
                    },
                )
            await conn.execute(
                text(
                    "INSERT INTO prep_items (id, campaign_id, session_id, section,"
                    " kind, generation_result_id, sort) VALUES"
                    " (:id, :c, :s, 'generated', 'generation', :run, 0)"
                ),
                {"id": EXISTING_ITEM, "c": CAMPAIGN, "s": S2, "run": ALREADY},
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


async def _items(conn) -> dict:
    rows = await conn.execute(
        text(
            "SELECT generation_result_id, session_id, section, kind, snapshot, sort,"
            " created_by, pin_id FROM prep_items"
        )
    )
    return {r.generation_result_id: r for r in rows.all()}


async def _pinned(conn) -> dict:
    rows = await conn.execute(text("SELECT id, pinned FROM generation_results"))
    return {r.id: r.pinned for r in rows.all()}


async def test_upgrade_adds_the_soft_delete(engine):
    async def check(conn):
        columns = await conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() "
                "AND table_name = 'generation_results'"
            )
        )
        assert "deleted_at" in {r[0] for r in columns.all()}

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_each_pinned_run_moves_into_its_sessions_sheet(engine):
    async def check(conn):
        items = await _items(conn)
        kept = items[FOR_S1]
        assert kept.session_id == S1
        assert (kept.section, kept.kind) == ("generated", "generation")
        assert kept.pin_id is None  # kept, not carried forward
        assert kept.created_by == DANA
        assert kept.snapshot == {
            "kind": "generation",
            "tool_id": "description",
            "title": "Description",
            "output": {"one_liner": "Lamps sway.", "paragraph": "Scales creak."},
        }
        # Oldest first under Generated.
        assert items[LATER_S1].session_id == S1
        assert items[LATER_S1].sort > kept.sort

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_a_pinned_run_for_no_session_goes_for_later(engine):
    async def check(conn):
        item = (await _items(conn))[NO_SESSION]
        assert item.session_id is None
        assert item.snapshot["title"] == "Names"

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_nothing_else_moves_and_nothing_is_deleted(engine):
    async def check(conn):
        items = await _items(conn)
        assert LOOSE not in items
        assert FAILED not in items
        # Already in a sheet: that item stays the only one.
        count = await conn.scalar(
            text("SELECT count(*) FROM prep_items WHERE generation_result_id = :r"),
            {"r": ALREADY},
        )
        assert count == 1
        pinned = await _pinned(conn)
        assert len(pinned) == 6
        # The moved runs are kept by their sheets now, not by the flag;
        # a failed run has nowhere to go, so it keeps its pin.
        assert pinned[FOR_S1] is False
        assert pinned[NO_SESSION] is False
        assert pinned[ALREADY] is False
        assert pinned[FAILED] is True
        assert pinned[LOOSE] is False

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_upgrade_twice_moves_nothing_twice(engine):
    async def check(conn):
        count = await conn.scalar(text("SELECT count(*) FROM prep_items"))
        # The existing item, plus FOR_S1, NO_SESSION and LATER_S1.
        assert count == 4

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.upgrade()], check)


def _soft_delete_loose(module):
    from alembic import op

    op.execute(f"UPDATE generation_results SET deleted_at = now() WHERE id = '{LOOSE}'")


async def test_downgrade_keeps_every_kept_run_by_pinning_it(engine):
    """The old model keeps a run only by its pin. Every run a live item keeps
    is pinned again, so the old sweep can't take it; a soft-deleted run is
    deleted, which is what the old Delete did."""

    async def check(conn):
        pinned = await _pinned(conn)
        assert LOOSE not in pinned
        assert pinned[FOR_S1] is True
        assert pinned[NO_SESSION] is True
        assert pinned[ALREADY] is True
        assert pinned[LATER_S1] is True
        assert pinned[FAILED] is True
        columns = await conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() "
                "AND table_name = 'generation_results'"
            )
        )
        assert "deleted_at" not in {r[0] for r in columns.all()}

    await _in_scratch(
        engine,
        [lambda m: m.upgrade(), _soft_delete_loose, lambda m: m.downgrade()],
        check,
    )
