"""``b2c4d6e8f0a1``: scenes as their own table (#689, D33, D114; lane 5).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These run its real ``upgrade()`` and ``downgrade()`` in a scratch
schema holding the pre-#689 tables, as ``test_audio_deleted_at_migration``
does: the free-text scenes of each campaign become one scene per name ignoring
case and spacing, every card is filed in its scene, a pin follows its card,
and a downgrade writes the filing back as names.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "b2c4d6e8f0a1_scenes.py"


def _module():
    spec = util.spec_from_file_location("b2c4d6e8f0a1", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits.

    The "one head" pin follows the newest migration (see test_notifications):
    it moved here from ``test_audio_deleted_at_migration`` when this landed on
    top of ``a9b0c1d2e3f5`` (SESS-3), and on to ``test_shelf_cards_migration``
    when ``c3d5e7f9a1b2`` (lane 5 PR 2) landed on top of this.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("c3d5e7f9a1b2").down_revision == "b2c4d6e8f0a1"
    assert scripts.get_revision("b2c4d6e8f0a1").down_revision == "a9b0c1d2e3f5"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source


def test_the_migration_and_the_model_agree_on_a_names_key():
    """The index the migration makes and the one ``create_all`` makes must
    compare names the same way, or tests would pass on a rule production
    doesn't have."""
    from app.models.scene import SCENE_NAME_KEY_SQL

    assert _module()._key("name") == SCENE_NAME_KEY_SQL


# The fiction: two campaigns, both with a "docks".
CAMPAIGN = uuid.UUID(int=1)
OTHER = uuid.UUID(int=2)
S1, S2, S_OTHER = uuid.UUID(int=11), uuid.UUID(int=12), uuid.UUID(int=13)
DANA, TOMAS = uuid.UUID(int=21), uuid.UUID(int=22)
PIN = uuid.UUID(int=31)

#: (card, session, scene text, minutes after the first card, created by, pin)
CARDS = [
    (uuid.UUID(int=101), S1, "The docks", 0, DANA, None),
    (uuid.UUID(int=102), S1, "  the   Docks ", 1, TOMAS, None),
    (uuid.UUID(int=103), S2, "The docks", 2, DANA, None),
    (uuid.UUID(int=104), S1, "Kettlebridge", 3, DANA, PIN),
    (uuid.UUID(int=105), S2, "KETTLEBRIDGE", 4, DANA, PIN),
    (uuid.UUID(int=106), S1, "   ", 5, DANA, None),
    (uuid.UUID(int=107), S1, None, 6, DANA, None),
    (uuid.UUID(int=108), S_OTHER, "the docks", 7, TOMAS, None),
]


async def _in_scratch(engine, steps, check) -> None:
    """The pre-#689 tables in a scratch schema, the cards above seeded,
    *steps* applied, then *check* run on the connection.

    One transaction, always rolled back, so the shared test schema (already
    post-#689, from ``create_all``) is never touched.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    schema = f"mig689_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            for ddl in (
                "CREATE TABLE users (id UUID PRIMARY KEY)",
                "CREATE TABLE campaigns (id UUID PRIMARY KEY)",
                "CREATE TABLE sessions (id UUID PRIMARY KEY,"
                " campaign_id UUID NOT NULL REFERENCES campaigns (id))",
                "CREATE TABLE shelf_pins (id UUID PRIMARY KEY,"
                " campaign_id UUID NOT NULL REFERENCES campaigns (id),"
                " start_session_id UUID NOT NULL REFERENCES sessions (id))",
                "CREATE TABLE shelf_cards (id UUID PRIMARY KEY,"
                " session_id UUID NOT NULL REFERENCES sessions (id),"
                " scene TEXT, pin_id UUID REFERENCES shelf_pins (id),"
                " created_by UUID REFERENCES users (id),"
                " created_at TIMESTAMPTZ NOT NULL)",
            ):
                await conn.execute(text(ddl))
            await conn.execute(
                text("INSERT INTO users VALUES (:a), (:b)"), {"a": DANA, "b": TOMAS}
            )
            await conn.execute(
                text("INSERT INTO campaigns VALUES (:a), (:b)"),
                {"a": CAMPAIGN, "b": OTHER},
            )
            await conn.execute(
                text("INSERT INTO sessions VALUES (:s1, :c), (:s2, :c), (:so, :o)"),
                {"s1": S1, "s2": S2, "so": S_OTHER, "c": CAMPAIGN, "o": OTHER},
            )
            await conn.execute(
                text("INSERT INTO shelf_pins VALUES (:p, :c, :s1)"),
                {"p": PIN, "c": CAMPAIGN, "s1": S1},
            )
            for card, session, scene, minutes, by, pin in CARDS:
                await conn.execute(
                    text(
                        "INSERT INTO shelf_cards VALUES (:id, :session, :scene,"
                        " :pin, :by,"
                        " timestamptz '2026-09-01 19:00+00' + make_interval(mins => :m))"
                    ),
                    {
                        "id": card,
                        "session": session,
                        "scene": scene,
                        "pin": pin,
                        "by": by,
                        "m": minutes,
                    },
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


async def _scenes(conn) -> dict[uuid.UUID, dict]:
    rows = await conn.execute(text("SELECT * FROM scenes"))
    return {r["id"]: dict(r) for r in rows.mappings().all()}


async def _filing(conn) -> dict[uuid.UUID, uuid.UUID | None]:
    rows = await conn.execute(text("SELECT id, scene_id FROM shelf_cards"))
    return dict(rows.all())


async def _columns(conn, table: str) -> set[str]:
    rows = await conn.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = :t"
        ),
        {"t": table},
    )
    return {r[0] for r in rows.all()}


async def test_upgrade_merges_each_campaigns_names_and_files_every_card(engine):
    async def check(conn):
        scenes = await _scenes(conn)
        filing = await _filing(conn)
        ours = sorted(
            (s for s in scenes.values() if s["campaign_id"] == CAMPAIGN),
            key=lambda s: s["sort"],
        )
        # One scene per name ignoring case and spacing, in order of first use,
        # spelled the way most cards spelled it, made by the first to use it.
        assert [(s["name"], s["sort"]) for s in ours] == [
            ("The docks", 0),
            ("Kettlebridge", 1),
        ]
        docks, kettle = ours
        assert docks["created_by"] == DANA
        assert docks["deleted_at"] is None

        by_card = {card: filing[card] for card, *_ in CARDS}
        assert by_card[uuid.UUID(int=101)] == docks["id"]
        assert by_card[uuid.UUID(int=102)] == docks["id"]
        assert by_card[uuid.UUID(int=103)] == docks["id"]
        assert by_card[uuid.UUID(int=104)] == kettle["id"]
        assert by_card[uuid.UUID(int=105)] == kettle["id"]
        # Blank and missing stay Unfiled.
        assert by_card[uuid.UUID(int=106)] is None
        assert by_card[uuid.UUID(int=107)] is None

        # The other campaign's "the docks" is its own scene.
        (theirs,) = [s for s in scenes.values() if s["campaign_id"] == OTHER]
        assert theirs["name"] == "the docks"
        assert by_card[uuid.UUID(int=108)] == theirs["id"]

        # The pin is filed where its card on its first session is.
        pin_scene = await conn.scalar(
            text("SELECT scene_id FROM shelf_pins WHERE id = :p"), {"p": PIN}
        )
        assert pin_scene == kettle["id"]

        # The old text is left as it was, frozen.
        kept = await conn.scalar(
            text("SELECT scene FROM shelf_cards WHERE id = :c"),
            {"c": uuid.UUID(int=102)},
        )
        assert kept == "  the   Docks "

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_the_index_holds_a_name_among_live_scenes(engine):
    async def check(conn):
        insert = text(
            "INSERT INTO scenes (id, campaign_id, name, deleted_at)"
            " VALUES (:id, :c, :name, :deleted)"
        )
        # A deleted scene doesn't hold its name...
        await conn.execute(
            insert,
            {"id": uuid.uuid4(), "c": CAMPAIGN, "name": "Ferry", "deleted": None},
        )
        await conn.execute(
            text("UPDATE scenes SET deleted_at = now() WHERE name = 'Ferry'")
        )
        await conn.execute(
            insert,
            {"id": uuid.uuid4(), "c": CAMPAIGN, "name": "ferry", "deleted": None},
        )
        # ...but a live one does, whatever its case and spacing.
        savepoint = await conn.begin_nested()
        with pytest.raises(IntegrityError):
            await conn.execute(
                insert,
                {
                    "id": uuid.uuid4(),
                    "c": CAMPAIGN,
                    "name": " THE  docks",
                    "deleted": None,
                },
            )
        await savepoint.rollback()

    await _in_scratch(engine, [lambda m: m.upgrade()], check)


async def test_upgrade_is_safe_to_run_twice(engine):
    async def check(conn):
        scenes = await _scenes(conn)
        assert sorted(s["name"] for s in scenes.values()) == [
            "Kettlebridge",
            "The docks",
            "the docks",
        ]

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.upgrade()], check)


async def test_downgrade_writes_the_filing_back_as_names(engine):
    async def check(conn):
        assert "scene_id" not in await _columns(conn, "shelf_cards")
        assert "scene_id" not in await _columns(conn, "shelf_pins")
        assert not await _columns(conn, "scenes")
        rows = dict(
            (await conn.execute(text("SELECT id, scene FROM shelf_cards"))).all()
        )
        assert rows[uuid.UUID(int=102)] == "The docks"  # the merged spelling
        assert rows[uuid.UUID(int=105)] == "Kettlebridge"
        assert rows[uuid.UUID(int=106)] is None
        assert rows[uuid.UUID(int=108)] == "the docks"

    await _in_scratch(engine, [lambda m: m.upgrade(), lambda m: m.downgrade()], check)


async def test_downgrade_unfiles_a_card_in_a_deleted_scene(engine):
    """The app shows such a card as Unfiled, so the old model gets no name."""

    def delete_the_docks(module):
        from alembic import op

        op.execute(
            "UPDATE scenes SET deleted_at = now() "
            f"WHERE campaign_id = '{CAMPAIGN}' AND name = 'The docks'"
        )

    async def check(conn):
        rows = dict(
            (await conn.execute(text("SELECT id, scene FROM shelf_cards"))).all()
        )
        assert rows[uuid.UUID(int=101)] is None
        assert rows[uuid.UUID(int=104)] == "Kettlebridge"

    await _in_scratch(
        engine,
        [lambda m: m.upgrade(), delete_the_docks, lambda m: m.downgrade()],
        check,
    )
