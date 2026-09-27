"""``8c3d4e5f6a7b``: wiki events, personal notes, the NPC tracker fold, and
the "decided in" footnote (lane 8 PR 2b, #734; D1, D219).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These hold its data step (the NPC fold, the decided-in backfill)
to real rows, and take the schema down and up again inside the test's
transaction.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.models.discussion import DiscussionPost, DiscussionThread
from app.models.lore_entry import LoreEntry, LoreType
from app.models.npc import NPC, NPCAppearance

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "8c3d4e5f6a7b_wiki_events_notes_merge.py"


def _module():
    spec = util.spec_from_file_location("m8c3d4e5f6a7b", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_the_one_head():
    """The "one head" pin follows the newest migration (see
    test_notifications). It moved here from
    ``tests/wiki/test_parties_migration`` when this landed on lane 8 PR 3's
    ``8d4e5f6a7b8c``. A second head is how a deploy ends up with half a
    schema, and Alembic only warns about it."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert list(scripts.get_heads()) == ["8c3d4e5f6a7b"]
    assert scripts.get_revision("8c3d4e5f6a7b").down_revision == "8d4e5f6a7b8c"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source
    assert "\nfrom app" not in source and "\nimport app" not in source


def test_the_migration_and_the_model_agree_on_the_event_kinds():
    from app.models.wiki_event import WIKI_EVENT_KINDS

    assert _module().WIKI_EVENT_KINDS == WIKI_EVENT_KINDS


# ── The data step, on real rows ─────────────────────────────────────────────


async def _run(db, fn):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    conn = await db.connection()

    def apply(sync_conn):
        context = MigrationContext.configure(sync_conn)
        with Operations.context(context):
            return fn(module, sync_conn)

    return await conn.run_sync(apply)


async def test_the_npc_fold_makes_a_page_for_every_untracked_npc(db, world):
    w = world
    # Odile Marsh already has a People page (made by the world fixture's
    # article — reuse LoreEntry directly so the match is exact).
    existing_page = LoreEntry(
        campaign_id=w.campaign.id,
        entry_type=LoreType.npc,
        title="Mercy Adlam",
        body="Already a page.",
    )
    db.add(existing_page)
    tracked_with_page = NPC(campaign_id=w.campaign.id, name="Mercy Adlam")
    tracked_without_page = NPC(
        campaign_id=w.campaign.id,
        name="Odile Marsh",
        pronouns="she/her",
        description="Runs the survey office.",
    )
    db.add_all([tracked_with_page, tracked_without_page])
    await db.flush()
    db.add(
        NPCAppearance(npc_id=tracked_without_page.id, session_id=w.played.id)
    )
    await db.flush()

    counts = await _run(db, lambda module, conn: module.fold_npcs(conn))
    assert counts["pages"] == 1
    assert counts["appearances"] == 1

    made = (
        await db.execute(
            text(
                "SELECT id, pronouns, body, entry_type FROM lore_entries "
                "WHERE campaign_id = :c AND title = 'Odile Marsh'"
            ),
            {"c": w.campaign.id},
        )
    ).one()
    assert made.pronouns == "she/her"
    assert made.body == "Runs the survey office."
    assert made.entry_type == "npc"
    appeared = (
        await db.execute(
            text(
                "SELECT session_id FROM lore_session_appearances "
                "WHERE lore_entry_id = :e"
            ),
            {"e": made.id},
        )
    ).scalar_one()
    assert appeared == w.played.id

    # Mercy Adlam already had a page: the fold makes no second one.
    mercy_pages = (
        await db.execute(
            text(
                "SELECT count(*) FROM lore_entries WHERE campaign_id = :c "
                "AND title = 'Mercy Adlam'"
            ),
            {"c": w.campaign.id},
        )
    ).scalar_one()
    assert mercy_pages == 1

    # Idempotent: a second run makes nothing more (Odile now has a page).
    again = await _run(db, lambda module, conn: module.fold_npcs(conn))
    assert again["pages"] == 0


async def test_the_decided_in_backfill_is_idempotent(db, world):
    w = world
    entry = LoreEntry(
        campaign_id=w.campaign.id,
        entry_type=LoreType.concept,
        title="The Amberwake Accord (the treaty)",
        body="What the harbour offices agreed.",
    )
    db.add(entry)
    thread = DiscussionThread(
        campaign_id=w.campaign.id,
        kind="question",
        title="What does the Accord actually say?",
        audience_kind="table",
        started_by=w.id("dana"),
    )
    db.add(thread)
    await db.flush()
    post = DiscussionPost(
        thread_id=thread.id,
        author_id=w.id("priya"),
        body="It binds every signatory port to the tidewatch.",
        canon_lore_entry_id=entry.id,
        canon_at=datetime.now(timezone.utc),
        canon_by=w.id("dana"),
    )
    db.add(post)
    await db.flush()

    count = await _run(db, lambda module, conn: module.backfill_decided_in(conn))
    assert count == 1
    body = (
        await db.execute(
            text("SELECT body FROM lore_entries WHERE id = :i"), {"i": entry.id}
        )
    ).scalar_one()
    assert f"[^decided-in-{post.id}]: post:{post.id}" in body
    assert "What the harbour offices agreed." in body  # nothing lost

    # Idempotent: a second run adds nothing more.
    again = await _run(db, lambda module, conn: module.backfill_decided_in(conn))
    assert again == 0
    body_again = (
        await db.execute(
            text("SELECT body FROM lore_entries WHERE id = :i"), {"i": entry.id}
        )
    ).scalar_one()
    assert body_again == body


async def test_up_down_and_up_again(db):
    await _run(db, lambda module, conn: module.downgrade())
    tables = {
        r[0]
        for r in (
            await db.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                    "AND tablename IN ('wiki_events', 'lore_personal_notes')"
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
                    "AND tablename IN ('wiki_events', 'lore_personal_notes')"
                )
            )
        ).all()
    }
    assert tables == {"wiki_events", "lore_personal_notes"}


async def test_wiki_event_row_can_be_written(db, world):
    """A smoke test for the columns and the kind CHECK."""
    w = world
    db.add(
        LoreEntry(
            id=(entry_id := uuid.uuid4()),
            campaign_id=w.campaign.id,
            entry_type=LoreType.concept,
            title="A fresh page",
            body="",
        )
    )
    await db.flush()
    await db.execute(
        text(
            "INSERT INTO wiki_events (id, campaign_id, kind, lore_entry_id, "
            "actor_id, created_at) VALUES (gen_random_uuid(), :c, 'created', "
            ":e, :a, now())"
        ),
        {"c": w.campaign.id, "e": entry_id, "a": w.id("dana")},
    )
    kind = (
        await db.execute(
            text("SELECT kind FROM wiki_events WHERE lore_entry_id = :e"),
            {"e": entry_id},
        )
    ).scalar_one()
    assert kind == "created"
