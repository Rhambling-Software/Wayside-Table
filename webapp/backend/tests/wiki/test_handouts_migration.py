"""``8a7b8c9d0e1f``: handouts, private files, and rules' "Make it ours" (lane
8 PR 5, #734, §3.8, §3.10).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. This holds the up/down/up round trip to **real rows**, per the
wave 5 spec — not only an empty table — because a handout reveal made
outside play (no session) cannot survive a downgrade back to
``session_id NOT NULL``, and that has to be watched on data, not on schema
alone.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.models.lore_entry import LoreEntry, LoreType
from app.models.notification import Notification
from app.models.shelf_reveal import ShelfReveal

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "8a7b8c9d0e1f_handouts_reveals.py"


def _module():
    spec = util.spec_from_file_location("m8a7b8c9d0e1f", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """The "one head" pin follows the newest migration (see
    test_notifications). It moved here from
    ``tests/wiki/test_quest_migration`` when this landed on lane 8 PR 4's
    ``8f6a7b8c9d0e``, stayed here when lane 8 was re-chained onto lane 10's
    ``10b2c3d4e5f6`` at merge, and moved on to ``tests/wiki/test_maps_migration``
    when lane 8 PR 6's ``8b8c9d0e1f2a`` (the map) landed on top of it."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("8a7b8c9d0e1f").down_revision == "8f6a7b8c9d0e"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.create_table(" not in source
    assert "op.add_column(" not in source
    assert "sa.Enum(" not in source
    assert "\nfrom app" not in source and "\nimport app" not in source


def _values(sql: str) -> tuple[str, ...]:
    return tuple(part.strip().strip("'") for part in sql.split(","))


def _load(name: str):
    path = next((BACKEND_ROOT / "alembic" / "versions").glob(f"{name}_*.py"))
    spec = util.spec_from_file_location(f"m{name}", path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_checks_are_the_union_and_the_models_lists():
    """Both CHECKs this migration rewrites are the lists in force, so they
    are the model's; and each downgrade narrows back to exactly what the
    previous widen on the chain wrote — ``10b2c3d4e5f6`` for the kinds (lane
    10 PR 4b, which lane 8 was re-chained onto at merge), ``7f2d0c1a3b4e`` for
    the subject types."""
    from app.models.notification import NOTIFICATION_KINDS, SUBJECT_TYPES

    module = _module()
    # Widened again since (``c1007a1b2c3d``, ``level_waiting``, #1007):
    # ``tests/sheets/test_level_waiting_migration`` holds that union to the
    # model, and this list is the model's without it.
    assert _values(module.KINDS_SQL) == tuple(
        k
        for k in NOTIFICATION_KINDS
        if k
        not in (
            "level_waiting",
            "campaign_invitation",
            "voices_to_name",
            "backup_failed",
            "erasure_finished",
            "erasure_incomplete",
            "vote_undecided",
            "admin_processing_again",
            "admin_new_summary",
            "admin_stopped_processing",
            "admin_wiki_suggestions",
            "ai_turned_on",  # ``a1857b2c3d4e`` (#1857)
            "ai_turned_off",
            "server_filling_up",  # ``a1152b2c3d4e`` (#1152)
            "added_to_campaign",  # ``a1151b2c3d4e`` (#1151)
        )
    )
    assert _values(module.KINDS_SQL_BEFORE) == _values(_load("10b2c3d4e5f6").KINDS_SQL)
    # Widened again since (``a125c0b1e5e1``, ``campaign_invite``, #125).
    assert _values(module.SUBJECT_TYPES_SQL) == tuple(
        s
        for s in SUBJECT_TYPES
        if s not in ("campaign_invite", "backup_log", "server_load")
    )
    assert _values(module.SUBJECT_TYPES_SQL_BEFORE) == _values(
        _load("7f2d0c1a3b4e").SUBJECT_TYPES_SQL
    )


def test_it_leaves_lane_10s_shelf_reveals_columns_to_lane_10():
    """``discord_message_id``/``discord_channel_id`` are ``10b2c3d4e5f6``'s,
    which runs before this one: a downgrade through here must not drop
    them, or ``10b2c3d4e5f6`` would find them gone."""
    source = MIGRATION.read_text(encoding="utf-8")
    assert "discord_message_id" not in source.split('"""', 2)[2]
    assert "discord_channel_id" not in source.split('"""', 2)[2]


def test_shelf_reveals_columns_are_add_column_if_not_exists():
    """Lane 10's #883 touches ``shelf_reveals`` on another chain (module
    docstring); every column this migration adds there must tolerate it
    already existing, whichever order the two chains end up linearised in."""
    source = MIGRATION.read_text(encoding="utf-8")
    for column in (
        "lore_entry_id",
        "piece_label",
        "audience_kind",
        "audience_user_id",
        "audience_party_id",
    ):
        assert f"ADD COLUMN IF NOT EXISTS {column}" in source
        assert f"DROP COLUMN IF EXISTS {column}" in source


async def _run(db, fn):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    conn = await db.connection()
    # The rows these tests add are checked now: a migration has a transaction
    # of its own, with no checks waiting from before it (#1672).
    await db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))

    def apply(sync_conn):
        context = MigrationContext.configure(sync_conn)
        with Operations.context(context):
            return fn(module, sync_conn)

    return await conn.run_sync(apply)


async def _tables(db) -> set[str]:
    rows = await db.execute(
        text(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
            "AND tablename IN ('lore_attachments', 'shelf_reveal_audience_people')"
        )
    )
    return {r[0] for r in rows.all()}


async def test_up_down_and_up_again(db):
    assert await _tables(db) == {"lore_attachments", "shelf_reveal_audience_people"}

    await _run(db, lambda module, conn: module.downgrade())
    assert await _tables(db) == set()

    await _run(db, lambda module, conn: module.upgrade())
    assert await _tables(db) == {"lore_attachments", "shelf_reveal_audience_people"}


async def _indexes(db, tables: tuple[str, ...]) -> dict[str, str]:
    rows = await db.execute(
        text(
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE schemaname = current_schema() AND tablename = ANY(:t)"
        ),
        {"t": list(tables)},
    )
    return dict(rows.all())


async def test_the_migrations_indexes_are_the_models(db):
    """The suite's schema is ``create_all``'s — the model's. Take this
    migration down and up inside the test's transaction and every index on
    the two tables it builds indexes on must come back exactly as the model
    defines it, partial ``WHERE`` included: an index the model has and the
    migration lacks is one production never gets."""
    tables = ("shelf_reveals", "shelf_reveal_audience_people")
    from app.database import Base

    declared = {
        index.name for table in tables for index in Base.metadata.tables[table].indexes
    }
    model = await _indexes(db, tables)
    assert declared <= set(model), declared - set(model)

    await _run(db, lambda module, conn: module.downgrade())
    await _run(db, lambda module, conn: module.upgrade())

    assert await _indexes(db, tables) == model


async def test_up_down_up_with_seeded_rows(db, world):
    """Real rows, not an empty table (the spec's own requirement): a
    ``lore_attachments`` row, a handout reveal on a session, a handout reveal
    made **outside play** (``session_id IS NULL``), and a shelf card's
    reveal. The downgrade deletes both handout reveals — the older schema
    would list either one's title for the whole table — and keeps the card's.
    """
    w = world

    handout = LoreEntry(
        campaign_id=w.campaign.id,
        entry_type=LoreType.document,
        title="A torn letter",
        body="",
        audience_kind="gm",
    )
    db.add(handout)
    await db.flush()

    attachment_id = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO lore_attachments "
            "(id, lore_entry_id, kind, path, bytes, pages, created_at) "
            "VALUES (:id, :entry, 'pdf', :path, 1024, 1, now())"
        ),
        {
            "id": attachment_id,
            "entry": handout.id,
            "path": f"campaigns/{w.campaign.id}/files/{uuid.uuid4()}.pdf",
        },
    )

    in_play = ShelfReveal(
        session_id=w.played.id,
        lore_entry_id=handout.id,
        title=handout.title,
        player_text="",
        targets=[],
        audience_kind="table",
        revealed_by=w.id("dana"),
    )
    between_sessions = ShelfReveal(
        session_id=None,
        lore_entry_id=handout.id,
        title=handout.title,
        player_text="",
        targets=[],
        audience_kind="mine",
        audience_user_id=w.id("priya"),
        revealed_by=w.id("dana"),
    )
    # A shelf card's reveal (no page): the table's, and nothing to do with
    # this migration — it must come through both ways untouched.
    card_reveal = ShelfReveal(
        session_id=w.played.id,
        title="The ferryman's ledger",
        player_text="A page of names, one crossed out.",
        targets=["players"],
        revealed_by=w.id("dana"),
    )
    db.add_all([in_play, between_sessions, card_reveal])
    await db.flush()
    in_play_id, between_id = in_play.id, between_sessions.id
    card_reveal_id = card_reveal.id

    bell_row = Notification(
        user_id=w.id("priya"),
        campaign_id=w.campaign.id,
        kind="handout_shown",
        subject_type="lore_entry",
        subject_id=handout.id,
    )
    db.add(bell_row)
    await db.flush()
    bell_id = bell_row.id

    # ── down ─────────────────────────────────────────────────────────────
    await _run(db, lambda module, conn: module.downgrade())

    # The bell row is gone: the narrower CHECK cannot hold it.
    still_there = (
        await db.execute(
            text("SELECT count(*) FROM notifications WHERE id = :i"), {"i": bell_id}
        )
    ).scalar_one()
    assert still_there == 0

    # Every handout reveal is gone — the in-play one too, since the older
    # schema would list its title for the whole table (no audience column),
    # and the between-sessions one could not satisfy session_id NOT NULL.
    # The shelf card's reveal stays.
    remaining = {
        r[0]
        for r in (
            await db.execute(
                text("SELECT id FROM shelf_reveals WHERE id IN (:a, :b, :c)"),
                {"a": in_play_id, "b": between_id, "c": card_reveal_id},
            )
        ).all()
    }
    assert remaining == {card_reveal_id}
    handout_titles = (
        await db.execute(
            text("SELECT count(*) FROM shelf_reveals WHERE title = :t"),
            {"t": handout.title},
        )
    ).scalar_one()
    assert handout_titles == 0

    columns = {
        r[0]
        for r in (
            await db.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'shelf_reveals'"
                )
            )
        ).all()
    }
    assert "lore_entry_id" not in columns
    assert "audience_kind" not in columns

    tables = (
        await db.execute(
            text(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                "AND tablename = 'lore_attachments'"
            )
        )
    ).all()
    assert tables == []

    # ── up again ─────────────────────────────────────────────────────────
    await _run(db, lambda module, conn: module.upgrade())

    columns = {
        r[0]
        for r in (
            await db.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'shelf_reveals'"
                )
            )
        ).all()
    }
    assert {
        "lore_entry_id",
        "piece_label",
        "audience_kind",
        "audience_user_id",
        "audience_party_id",
    } <= columns

    # The card's reveal is untouched by the round trip, and reads as the
    # table's (the column's default is what every card reveal meant).
    row = (
        await db.execute(
            text(
                "SELECT audience_kind, lore_entry_id, player_text "
                "FROM shelf_reveals WHERE id = :i"
            ),
            {"i": card_reveal_id},
        )
    ).one()
    assert row.audience_kind == "table"
    assert row.lore_entry_id is None
    assert row.player_text == "A page of names, one crossed out."

    # A fresh row proves the CHECK and the nullable session_id both came back.
    fresh = ShelfReveal(
        session_id=None,
        lore_entry_id=handout.id,
        title=handout.title,
        player_text="",
        targets=[],
        audience_kind="party",
        revealed_by=w.id("dana"),
    )
    db.add(fresh)
    await db.flush()
    assert fresh.session_id is None


async def test_the_audience_kind_check_refuses_an_unknown_kind(db, world):
    import pytest
    from sqlalchemy.exc import IntegrityError

    w = world
    handout = LoreEntry(
        campaign_id=w.campaign.id,
        entry_type=LoreType.document,
        title="Another handout",
        body="",
        audience_kind="gm",
    )
    db.add(handout)
    await db.flush()

    with pytest.raises(IntegrityError):
        await db.execute(
            text(
                "INSERT INTO shelf_reveals (id, session_id, lore_entry_id, title, "
                "player_text, targets, audience_kind) "
                "VALUES (gen_random_uuid(), NULL, :e, 'x', '', '[]'::jsonb, 'nonsense')"
            ),
            {"e": handout.id},
        )
    await db.rollback()
