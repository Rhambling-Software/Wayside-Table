"""``8e5f6a7b8c9d``/``8f6a7b8c9d0e``: quests as pages (lane 8 PR 4, #734,
§3.7; D196).

The suite builds its schema with ``create_all``, so nothing else runs these
migrations. These hold the data step (every ``plot_threads`` row becomes a
quest page) to real rows, and take the second migration's schema down and up
again inside the test's transaction.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.models.discussion import DiscussionThread
from app.models.plot_thread import PlotThread, QuestStatus

BACKEND_ROOT = Path(__file__).resolve().parents[2]
ENUM_MIGRATION = (
    BACKEND_ROOT / "alembic" / "versions" / "8e5f6a7b8c9d_loretype_quest.py"
)
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "8f6a7b8c9d0e_quests_as_pages.py"


def _module(path: Path, name: str):
    spec = util.spec_from_file_location(name, path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_the_one_head():
    """The "one head" pin follows the newest migration (see
    test_notifications). It moved here from
    ``tests/wiki/test_wiki_events_migration`` when this landed on lane 8 PR
    2b's ``8c3d4e5f6a7b``. A second head is how a deploy ends up with half a
    schema, and Alembic only warns about it."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert list(scripts.get_heads()) == ["8f6a7b8c9d0e"]
    assert scripts.get_revision("8f6a7b8c9d0e").down_revision == "8e5f6a7b8c9d"
    assert scripts.get_revision("8e5f6a7b8c9d").down_revision == "8c3d4e5f6a7b"


def test_the_enum_migration_only_adds_the_value():
    """PostgreSQL forbids using a value the same transaction added — this
    migration does nothing else, so it can never be tempted to."""
    source = ENUM_MIGRATION.read_text(encoding="utf-8")
    assert "ALTER TYPE loretype ADD VALUE IF NOT EXISTS 'quest'" in source
    assert "autocommit_block" in source
    assert "INSERT INTO" not in source
    assert "\nfrom app" not in source and "\nimport app" not in source


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source
    assert "\nfrom app" not in source and "\nimport app" not in source


# ── The data step, on real rows ─────────────────────────────────────────────


async def _run(db, fn):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module(MIGRATION, "m8f6a7b8c9d0e")
    conn = await db.connection()

    def apply(sync_conn):
        context = MigrationContext.configure(sync_conn)
        with Operations.context(context):
            return fn(module, sync_conn)

    return await conn.run_sync(apply)


async def test_the_move_is_one_to_one(db, world):
    w = world
    other_quest_page = w.quest  # already a page (lane 8 PR 3+ world fixture)

    thread = PlotThread(
        campaign_id=w.campaign.id,
        title="Who cut the bridge chain",
        notes="It was the ferryman, paid by the Survey Office.",
        status=QuestStatus.rumored,
        player_visible=True,
        player_summary="Someone cut the bridge chain on purpose.",
        introduced_session_id=w.played.id,
        linked_lore_entry_id=other_quest_page.id,
    )
    db.add(thread)
    await db.flush()

    rumour = DiscussionThread(
        campaign_id=w.campaign.id,
        kind="rumour",
        title="Who cut it?",
        audience_kind="table",
        started_by=w.id("tomas"),
        plot_thread_id=thread.id,
    )
    db.add(rumour)
    await db.flush()

    counts = await _run(db, lambda module, conn: module.migrate_quests(conn))
    assert counts["pages"] == 1
    assert counts["relationships"] == 1
    assert counts["rumours_repointed"] == 1

    made = (
        await db.execute(
            text(
                "SELECT id, title, body, summary, audience_kind FROM lore_entries "
                "WHERE campaign_id = :c AND entry_type = 'quest' "
                "AND title = 'Who cut the bridge chain'"
            ),
            {"c": w.campaign.id},
        )
    ).one()
    assert made.title == "Who cut the bridge chain"
    assert ":::gm" in made.body
    assert "It was the ferryman, paid by the Survey Office." in made.body
    assert made.summary == "Someone cut the bridge chain on purpose."
    # player_visible=True -> table.
    assert made.audience_kind == "table"

    details = (
        await db.execute(
            text(
                "SELECT status, started_session_id, ended_session_id "
                "FROM quest_details WHERE lore_entry_id = :e"
            ),
            {"e": made.id},
        )
    ).one()
    assert details.status == "rumored"
    assert details.started_session_id == w.played.id
    assert details.ended_session_id is None

    relationship = (
        await db.execute(
            text(
                "SELECT to_entry_id, relation_label FROM lore_relationships "
                "WHERE from_entry_id = :e"
            ),
            {"e": made.id},
        )
    ).one()
    assert relationship.to_entry_id == other_quest_page.id
    assert relationship.relation_label == "concerns"

    # The rumour thread is repointed in one statement: lore_entry_id is the
    # new page, plot_thread_id is cleared.
    await db.refresh(rumour)
    assert rumour.lore_entry_id == made.id
    assert rumour.plot_thread_id is None


async def test_a_gm_only_thread_stays_gm_only(db, world):
    w = world
    thread = PlotThread(
        campaign_id=w.campaign.id,
        title="The Survey Office's real ledger",
        status=QuestStatus.active,
        player_visible=False,
    )
    db.add(thread)
    await db.flush()

    await _run(db, lambda module, conn: module.migrate_quests(conn))

    audience = (
        await db.execute(
            text(
                "SELECT audience_kind FROM lore_entries "
                "WHERE campaign_id = :c AND title = :t"
            ),
            {"c": w.campaign.id, "t": "The Survey Office's real ledger"},
        )
    ).scalar_one()
    assert audience == "gm"


async def test_notes_are_escaped_so_they_cannot_open_a_block(db, world):
    w = world
    thread = PlotThread(
        campaign_id=w.campaign.id,
        title="A tricky one",
        notes="Looks like a block:\n:::party\nnot really\n:::",
        status=QuestStatus.active,
        player_visible=False,
    )
    db.add(thread)
    await db.flush()

    await _run(db, lambda module, conn: module.migrate_quests(conn))

    body = (
        await db.execute(
            text(
                "SELECT body FROM lore_entries WHERE campaign_id = :c "
                "AND title = 'A tricky one'"
            ),
            {"c": w.campaign.id},
        )
    ).scalar_one()
    # The escaped inner markers keep the GM block a single block: it never
    # closes early or opens a second one the notes didn't ask for.
    assert body.count(":::gm") == 1
    assert body.rstrip().endswith(":::")
    assert "\\:::party" in body


async def test_up_down_and_up_again(db):
    await _run(db, lambda module, conn: module.downgrade())
    tables = {
        r[0]
        for r in (
            await db.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                    "AND tablename IN ('quest_details', 'quest_objectives', "
                    "'quest_objective_audience_people')"
                )
            )
        ).all()
    }
    assert tables == set()
    await _run(db, lambda module, conn: module.upgrade())
    tables = {
        r[0]
        for r in (
            await db.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                    "AND tablename IN ('quest_details', 'quest_objectives', "
                    "'quest_objective_audience_people')"
                )
            )
        ).all()
    }
    assert tables == {
        "quest_details",
        "quest_objectives",
        "quest_objective_audience_people",
    }


async def test_up_down_up_moves_each_thread_once_and_reverses_cleanly(db, world):
    """The full round trip, on real data: two ``plot_threads`` (one
    ``player_visible`` with notes, one GM-only with a linked lore entry) and a
    rumour about the first. ``upgrade`` after ``downgrade`` after ``upgrade``
    must move each thread exactly once, not double its page, and ``downgrade``
    must put the rumour's audience back where it found it and leave no
    orphaned ``concerns`` relationship.
    """
    w = world

    async def quest_pages() -> dict[str, uuid.UUID]:
        rows = (
            await db.execute(
                text(
                    "SELECT id, title FROM lore_entries "
                    "WHERE campaign_id = :c AND entry_type = 'quest'"
                ),
                {"c": w.campaign.id},
            )
        ).all()
        return {r.title: r.id for r in rows}

    async def concerns_rows():
        return (
            await db.execute(
                text(
                    "SELECT from_entry_id, to_entry_id FROM lore_relationships "
                    "WHERE relation_label = 'concerns' AND campaign_id = :c"
                ),
                {"c": w.campaign.id},
            )
        ).all()

    # The world fixture already has two quest pages of its own (``w.quest``,
    # ``w.secret_quest``) — no ``plot_threads`` row behind either, the same
    # shape a hand-written or "Make it a quest" page has. They are the
    # control for "a page with no legacy thread is deleted by downgrade and
    # never comes back", not part of what this test seeds.
    baseline = await quest_pages()

    visible = PlotThread(
        campaign_id=w.campaign.id,
        title="The missing chainman",
        notes="He drowned checking the old weir.",
        status=QuestStatus.active,
        player_visible=True,
        player_summary="Nobody has seen him in a week.",
    )
    gm_only = PlotThread(
        campaign_id=w.campaign.id,
        title="The Survey Office's true ledger",
        status=QuestStatus.rumored,
        player_visible=False,
        linked_lore_entry_id=w.article.id,
    )
    db.add_all([visible, gm_only])
    await db.flush()
    visible_thread_id, gm_thread_id = visible.id, gm_only.id

    rumour = DiscussionThread(
        campaign_id=w.campaign.id,
        kind="rumour",
        title="Who salted the assay yard?",
        audience_kind="table",
        started_by=w.id("tomas"),
        plot_thread_id=visible_thread_id,
    )
    db.add(rumour)
    await db.flush()

    my_titles = {"The missing chainman", "The Survey Office's true ledger"}

    # ── up #1 ────────────────────────────────────────────────────────────
    await _run(db, lambda module, conn: module.upgrade())
    first_pages = await quest_pages()
    assert set(first_pages) == set(baseline) | my_titles

    await db.refresh(rumour)
    assert rumour.lore_entry_id == first_pages["The missing chainman"]
    assert rumour.plot_thread_id is None

    concerns = await concerns_rows()
    assert len(concerns) == 1
    assert concerns[0].from_entry_id == first_pages["The Survey Office's true ledger"]
    assert concerns[0].to_entry_id == w.article.id

    # ── down: a true reverse ────────────────────────────────────────────
    # Every quest page goes, baseline included: neither it nor mine has
    # anywhere else to be once quest_details doesn't exist.
    await _run(db, lambda module, conn: module.downgrade())
    assert await quest_pages() == {}
    assert await concerns_rows() == []

    await db.refresh(rumour)
    assert rumour.plot_thread_id == visible_thread_id
    assert rumour.lore_entry_id is None

    # ── up #2: moves each thread exactly once, not doubled ──────────────
    await _run(db, lambda module, conn: module.upgrade())
    second_pages = await quest_pages()
    # Only mine come back — the baseline pages had no plot_threads row to be
    # recreated from, so downgrade's deletion of them was for good.
    assert set(second_pages) == my_titles
    assert len(second_pages) == 2  # one page per plot thread, not two each

    await db.refresh(rumour)
    assert rumour.lore_entry_id == second_pages["The missing chainman"]
    assert rumour.plot_thread_id is None
    # A fresh page: downgrade deleted the first one, so this is a new id.
    assert rumour.lore_entry_id != first_pages["The missing chainman"]

    concerns = await concerns_rows()
    assert len(concerns) == 1  # no orphan left over from the first up
    assert concerns[0].from_entry_id == second_pages["The Survey Office's true ledger"]
    assert concerns[0].to_entry_id == w.article.id

    # The plot_threads rows themselves were only ever read.
    still_there = (
        await db.execute(
            text("SELECT count(*) FROM plot_threads WHERE id IN (:v, :g)"),
            {"v": visible_thread_id, "g": gm_thread_id},
        )
    ).scalar_one()
    assert still_there == 2


async def test_quest_details_row_can_be_written(db, world):
    """A smoke test for the columns and the reused ``queststatus`` enum."""
    from app.models.lore_entry import LoreEntry, LoreType
    from app.models.quest import QuestDetails

    w = world
    entry = LoreEntry(
        id=(entry_id := uuid.uuid4()),
        campaign_id=w.campaign.id,
        entry_type=LoreType.quest,
        title="A fresh quest",
        body="",
        audience_kind="table",
    )
    db.add(entry)
    await db.flush()
    db.add(QuestDetails(lore_entry_id=entry_id, status=QuestStatus.active))
    await db.flush()

    status = (
        await db.execute(
            text("SELECT status FROM quest_details WHERE lore_entry_id = :e"),
            {"e": entry_id},
        )
    ).scalar_one()
    assert status == "active"
