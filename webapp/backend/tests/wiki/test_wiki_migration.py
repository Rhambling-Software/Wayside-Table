"""``8a1b2c3d4e5f``: page audiences, and the notes moved into the text
(lane 8 PR 1, #734).

The data step has to be right on real data, so it is run here against real
rows — pages and versions with GM notes, private notes owned through a
character, through a player alone, and by nobody, and bodies whose own
``:::`` lines must stay text — and then read back through the renderer as
each person at the table.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.models.audience import AUDIENCE_KINDS
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryOwner,
    LoreEntryOwnerRole,
    LoreType,
)
from app.models.lore_entry_version import LoreEntryVersion
from app.services import wiki_audience, wiki_text
from app.services.audience_service import load_roster

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MIGRATION = (
    BACKEND_ROOT / "alembic" / "versions" / "8a1b2c3d4e5f_wiki_text_and_audiences.py"
)


def _module():
    spec = util.spec_from_file_location("m8a1b2c3d4e5f", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """Where this revision sits. The "one head" pin follows the newest
    migration (see test_notifications): it lived here while this was the tip,
    having moved here from ``test_discussion_notifications_migration`` when
    this landed on ``7f2d0c1a3b4e`` (lane 7 PR 2), and moved on to
    ``test_outbound_notifications_migration`` when lane 10's ``10a1b2c3d4e5``
    (#736) was re-chained on top of this at merge.
    """
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("10a1b2c3d4e5").down_revision == "8a1b2c3d4e5f"
    assert scripts.get_revision("8a1b2c3d4e5f").down_revision == "7f2d0c1a3b4e"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source
    assert "\nfrom app" not in source and "\nimport app" not in source


def test_the_audience_kinds_are_the_models():
    assert _module().AUDIENCE_KINDS == AUDIENCE_KINDS


@pytest.mark.parametrize(
    "gm, body, private",
    [
        ("Forged three pages.", "Keeps the ledger.", None),
        (None, "Keeps the ledger.", "Ossian's mother signed page forty."),
        ("a\n:::\nb", "x\n  :::gm\n\\:::for\nlast", "\n\nPrivate\n:::\n"),
        ("", "", "only private"),
        ("only gm", "   ", None),
        (None, "Line one\r\nLine two", None),
    ],
)
def test_the_frozen_text_rules_are_the_renderers(gm, body, private):
    """The migration can't import app code, so it carries its own copy of
    the compose rule. Held here to wiki_text's, and read back through the
    renderer: the boxes come back out, and no old line became a block."""
    module = _module()
    header = ":::for Ossian Vale"
    composed = module.compose(gm, body, private, header)
    assert composed == wiki_text.compose_legacy(
        gm, module.escape_body(body), private, header
    )
    split = wiki_text.split_legacy(composed)
    if (gm or "").strip():
        assert split.gm_notes == wiki_text.normalise(gm).strip("\n")
    if (private or "").strip():
        assert split.private_notes == wiki_text.normalise(private).strip("\n")
        assert split.private_header == header
    # Only the two blocks it wrote are blocks: the table reads the old body.
    table = wiki_text.render_for(composed, wiki_text.TABLE_VIEWER)
    assert table == module.escape_body(body).strip() or not table.strip()


def test_the_frozen_header_rule_is_the_live_one():
    """The header the migration writes for private notes is the one the old
    page's box writes for a new one (``wiki_audience.private_header_for``)."""
    from tests.wiki.text_world import C, NAMES, ROSTER, U

    module = _module()
    names = {uid: NAMES[k] for k, uid in U.items()}
    all_characters = [name for name in C]
    ossian = C["Ossian Vale"][0]
    cases = [
        # (owners, linked characters)
        ([U["priya"]], {ossian}),
        ([U["priya"]], set()),
        ([U["priya"], U["marcus"]], {ossian}),
        ([], {ossian}),
        ([U["tomas"]], {C["Bastian Crowe"][0], C["Old Bastian"][0]}),
    ]
    for owners, linked in cases:
        live = wiki_audience.private_header_for(uuid.uuid4(), owners, linked, ROSTER)
        frozen = module.private_header(
            owner_ids=owners,
            owner_characters=[
                (ROSTER.characters[c].name, ROSTER.characters[c].user_id)
                for c in linked
                if ROSTER.characters[c].user_id in owners
            ],
            character_names=all_characters,
            member_names=names,
        )
        assert live == frozen, (owners, linked)
    assert (
        module.private_header(
            owner_ids=[U["priya"]],
            owner_characters=[("Wren", U["priya"])],
            character_names=["Wren", "wren"],
            member_names={U["priya"]: "Priya", U["ines"]: "priya"},
        )
        == ":::gm"
    ), "a name two share never names anyone"


# ── The data step, on real rows ─────────────────────────────────────────────


async def _seed(db, world):
    """Pages as they were before lane 8: notes beside the body."""
    w = world
    ossian = w.characters["Ossian Vale"]
    page = LoreEntry(
        campaign_id=w.campaign.id,
        entry_type=LoreType.player_character,
        title="Ossian Vale",
        body="A cartographer from Kettlebridge.\n:::gm\nthis line was always text",
    )
    loner = LoreEntry(
        campaign_id=w.campaign.id,
        entry_type=LoreType.player_character,
        title="Ines's notebook",
        body="Kept in a tin.",
    )
    orphan = LoreEntry(
        campaign_id=w.campaign.id,
        entry_type=LoreType.player_character,
        title="Nobody's page",
        body="Unowned.",
    )
    plain = LoreEntry(
        campaign_id=w.campaign.id,
        entry_type=LoreType.settlement,
        title="Kettlebridge",
        body="A river town.",
    )
    db.add_all([page, loner, orphan, plain])
    await db.flush()
    ossian.lore_entry_id = page.id
    db.add_all(
        [
            LoreEntryOwner(
                lore_entry_id=page.id,
                user_id=w.id("priya"),
                owner_role=LoreEntryOwnerRole.primary,
            ),
            LoreEntryOwner(
                lore_entry_id=page.id,
                user_id=w.id("marcus"),
                owner_role=LoreEntryOwnerRole.secondary,
            ),
            LoreEntryOwner(
                lore_entry_id=loner.id,
                user_id=w.id("ines"),
                owner_role=LoreEntryOwnerRole.primary,
            ),
            LoreEntryVersion(
                lore_entry_id=page.id,
                entry_type="player_character",
                title="Ossian Vale",
                body="An older body.",
                gm_notes="ZQXoldgmZQX",
                player_private_notes="ZQXoldprivateZQX",
            ),
        ]
    )
    await db.flush()
    # The notes, written the way the old code wrote them: to the columns.
    for entry, gm, private in (
        (page, "ZQXgmZQX Quill forged it.", "ZQXprivateZQX Mother signed it."),
        (loner, None, "ZQXinesZQX The tin has a false bottom."),
        (orphan, "ZQXorphangmZQX", "ZQXorphanprivateZQX"),
        (plain, "ZQXplaingmZQX", None),
    ):
        await db.execute(
            text(
                "UPDATE lore_entries SET gm_notes = :gm, player_private_notes = :p "
                "WHERE id = :id"
            ),
            {"gm": gm, "p": private, "id": entry.id},
        )
    return page, loner, orphan, plain


async def _run(db, step: str, fn=None):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    conn = await db.connection()
    # The rows these tests add are checked now: a migration has a transaction
    # of its own, with no checks waiting from before it (#1672).
    await db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))

    def apply(sync_conn):
        if fn is not None:
            return fn(module, sync_conn)
        context = MigrationContext.configure(sync_conn)
        with Operations.context(context):
            return getattr(module, step)()

    return await conn.run_sync(apply)


async def _bodies(db) -> dict:
    rows = await db.execute(text("SELECT title, body FROM lore_entries"))
    return {row.title: row.body for row in rows}


async def test_the_notes_move_into_the_text_for_the_people_who_read_them(db, world):
    page, loner, orphan, plain = await _seed(db, world)
    counts = await _run(
        db, "", fn=lambda module, conn: module.move_notes_into_the_text(conn)
    )
    assert counts["gm_blocks"] == 4  # three pages and one version
    assert counts["private_blocks"] == 4
    assert counts["private_as_gm"] == 1  # the orphan's
    assert counts["escaped_bodies"] == 1

    bodies = await _bodies(db)
    assert bodies["Ossian Vale"] == (
        ":::gm\nZQXgmZQX Quill forged it.\n:::\n\n"
        "A cartographer from Kettlebridge.\n\\:::gm\nthis line was always text\n\n"
        ":::for Ossian Vale\nZQXprivateZQX Mother signed it.\n:::"
    )
    # Ines owns hers but plays no character linked to it: named herself.
    assert bodies["Ines's notebook"].endswith(
        ":::for @Ines\nZQXinesZQX The tin has a false bottom.\n:::"
    )
    # Nobody owns it: only the GMs could read the old box, and still only they.
    assert bodies["Nobody's page"].endswith(":::gm\nZQXorphanprivateZQX\n:::")
    assert bodies["Kettlebridge"] == ":::gm\nZQXplaingmZQX\n:::\n\nA river town."

    version = (
        await db.execute(
            text("SELECT body FROM lore_entry_versions WHERE lore_entry_id = :id"),
            {"id": page.id},
        )
    ).scalar_one()
    assert version == (
        ":::gm\nZQXoldgmZQX\n:::\n\nAn older body.\n\n"
        ":::for Ossian Vale\nZQXoldprivateZQX\n:::"
    )

    # Read back as each person: exactly who read each box before.
    roster = await load_roster(db, world.campaign.id)
    readers = {
        "ZQXgmZQX": {"dana", "joss"},
        "ZQXprivateZQX": {"dana", "joss", "priya"},  # not Marcus, a secondary
        "ZQXinesZQX": {"dana", "joss", "ines"},
        "ZQXorphanprivateZQX": {"dana", "joss"},
        "ZQXplaingmZQX": {"dana", "joss"},
        "ZQXoldprivateZQX": {"dana", "joss", "priya"},
    }
    texts = dict(bodies)
    texts["version"] = version
    for marker, allowed in readers.items():
        for who in ("dana", "joss", "priya", "marcus", "tomas", "ines", "ade"):
            viewer = roster.viewer(world.id(who))
            seen = any(
                marker in wiki_text.render_for(body, viewer, roster)
                for body in texts.values()
            )
            assert seen == (who in allowed), (marker, who)
    # The line that was text is still text, to everyone.
    ade = roster.viewer(world.id("ade"))
    assert "this line was always text" in wiki_text.render_for(
        bodies["Ossian Vale"], ade, roster
    )


async def test_up_down_and_up_again(db, world):
    page, loner, orphan, plain = await _seed(db, world)
    await _run(db, "", fn=lambda module, conn: module.move_notes_into_the_text(conn))
    # After the upgrade: a GM-only page, and a block in the middle of a text.
    await db.execute(
        text("UPDATE lore_entries SET audience_kind = 'gm' WHERE id = :id"),
        {"id": plain.id},
    )
    await db.execute(
        text("UPDATE lore_entries SET body = :b WHERE id = :id"),
        {
            "id": orphan.id,
            "b": "Unowned.\n\n:::party\nZQXpartyZQX\n:::\n\nMore.",
        },
    )

    await _run(db, "downgrade")
    columns = {
        row.column_name
        for row in await db.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'lore_entries'"
            )
        )
    }
    assert "audience_kind" not in columns
    rows = {
        row.title: row
        for row in await db.execute(
            text("SELECT title, body, gm_notes, player_private_notes FROM lore_entries")
        )
    }
    ossian = rows["Ossian Vale"]
    assert ossian.gm_notes == "ZQXgmZQX Quill forged it."
    assert ossian.player_private_notes == "ZQXprivateZQX Mother signed it."
    assert ossian.body == (
        "A cartographer from Kettlebridge.\n:::gm\nthis line was always text"
    )
    # Nothing narrower than the table is left in a public body.
    assert "ZQXpartyZQX" not in rows["Nobody's page"].body
    assert "ZQXpartyZQX" in rows["Nobody's page"].gm_notes
    assert rows["Kettlebridge"].body == ""
    assert "A river town." in rows["Kettlebridge"].gm_notes

    await _run(db, "upgrade")
    bodies = await _bodies(db)
    assert bodies["Ossian Vale"].startswith(":::gm\nZQXgmZQX Quill forged it.\n:::")
    assert bodies["Ossian Vale"].endswith(
        ":::for Ossian Vale\nZQXprivateZQX Mother signed it.\n:::"
    )
    assert "\\:::gm\nthis line was always text" in bodies["Ossian Vale"]
