"""``8b2c3d4e5f6a``: links, references, names, one Save and who may edit
(lane 8 PR 2a, #734).

The suite builds its schema with ``create_all``, so nothing else runs this
migration. These hold its frozen text rules to the app's, run its data step
on real rows, and take it down and up again inside the test's transaction.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from importlib import util
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.models.audience import AUDIENCE_KINDS
from app.models.campaign import WIKI_EDIT_MODES
from app.models.lore_entry import (
    REFERENCE_KINDS,
    LoreEntry,
    LoreEntryAlias,
    LoreRelationship,
    LoreType,
)
from app.services import wiki_links

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MIGRATION = (
    BACKEND_ROOT / "alembic" / "versions" / "8b2c3d4e5f6a_wiki_links_refs_settings.py"
)


def _module():
    spec = util.spec_from_file_location("m8b2c3d4e5f6a", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_this_migration_is_still_in_the_chain():
    """The "one head" pin follows the newest migration (see
    test_notifications). It moved here from ``test_recording_tests_migration``
    when this landed on lane 10 PR 6's ``10c3d4e5f6a7``, and from
    ``test_reveal_discord_message_migration`` when this was re-chained at
    merge onto lane 10 PR 4b's ``10b2c3d4e5f6``, and on to
    ``tests/wiki/test_parties_migration`` when lane 8 PR 3's ``8d4e5f6a7b8c``
    landed on this."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("8b2c3d4e5f6a").down_revision == "10b2c3d4e5f6"


def test_the_migration_follows_the_house_style():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.add_column(" not in source
    assert "op.create_table(" not in source
    assert "sa.Enum(" not in source
    assert "\nfrom app" not in source and "\nimport app" not in source


def test_the_migration_and_the_models_agree_on_their_lists():
    module = _module()
    assert module.AUDIENCE_KINDS == AUDIENCE_KINDS
    assert module.WIKI_EDIT_MODES == WIKI_EDIT_MODES
    assert module.REFERENCE_KINDS == REFERENCE_KINDS


THREAD = uuid.UUID(int=7)
SESSION = uuid.UUID(int=8)

TEXTS = [
    "Plain text, no links.",
    "[[Odile Marsh]] and [[Kettlebridge|the town]] and [[Odile Marsh#Wants]].",
    "![[Blackfen adder]] then `[[not a link]]` then \\[[escaped]] then [[ ]]",
    ":::gm\nOnly [[Mercy Adlam]].\n:::\n\nOpen [[Kettlebridge]].",
    ":::for Ossian Vale, @Priya\nA [[Ring of the Drowned Tide]]\n:::",
    "```\n[[fenced]]\n```\n[[After the fence]]",
    ":::gm\nnever closed [[Deep]]\n",
    ":::\nstray closer [[Stray]]",
    (
        "Text.[^1][^2]\n\n[^1]: https://example.org/survey the survey\n"
        f"[^2]: thread:{THREAD}\n[^3]: session:{SESSION}@1:02:03\n"
        f"[^4]: session:{SESSION}@90\n[^5]: rule:not-a-uuid\n"
        "[^6]: javascript:alert(1)\n[^7]:\n"
    ),
    ":::party\n[^9]: post:00000000-0000-0000-0000-000000000009\n:::",
    "   [[Indented]]\r\n\t:::gm\r\n[[Crlf]]\r\n:::",
]


@pytest.mark.parametrize("body", TEXTS)
def test_the_frozen_parser_is_the_apps(body):
    """The migration can't import app code, so it carries its own parser.
    Held here to ``wiki_links.parse``, link for link and footnote for
    footnote."""
    frozen_links, frozen_refs = _module().parse(body)
    links, refs = wiki_links.parse(body)
    assert frozen_links == [
        (k.title, k.section, k.display, k.embed, k.block, k.position) for k in links
    ]
    assert frozen_refs == [
        (
            r.label,
            r.kind,
            r.url,
            r.target_id,
            r.at_seconds,
            r.note,
            r.block,
            r.position,
        )
        for r in refs
    ]


def test_the_frozen_names_are_the_apps():
    ids = {n: uuid.uuid4() for n in ("a", "b", "c", "d", "e")}
    pages = [
        (ids["a"], "Kettlebridge (town)"),
        (ids["b"], "Kettlebridge (boat)"),
        (ids["c"], "Odile Marsh"),
        (ids["d"], "Wren"),
        (ids["e"], "wren"),
    ]
    aliases = [(ids["c"], "The Surveyor"), (ids["a"], "Kettle")]
    resolve = _module().resolver(pages, aliases)
    names = wiki_links.NameIndex()
    for entry_id, title in pages:
        names.add(entry_id, title, "npc")
    for entry_id, alias in aliases:
        names._other(wiki_links.key(alias), entry_id)
    for name in (
        "Kettlebridge",
        "kettlebridge (TOWN)",
        "Odile  Marsh",
        "the surveyor",
        "Kettle",
        "Wren",
        "Nobody",
    ):
        key = wiki_links.key(name)
        assert resolve(key) == names.resolve(key), name
    assert names.resolve(wiki_links.key("Kettlebridge")) is None  # shared
    assert names.resolve(wiki_links.key("Wren")) is None  # two titles
    assert names.resolve(wiki_links.key("The Surveyor")) == ids["c"]


# ── The data step, on real rows ─────────────────────────────────────────────


async def _run(db, step: str | None = None, fn=None):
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


async def _seed(db, world):
    cid = world.campaign.id

    def page(title, body, **kw):
        entry = LoreEntry(
            campaign_id=cid,
            entry_type=kw.pop("entry_type", LoreType.npc),
            title=title,
            body=body,
            **kw,
        )
        db.add(entry)
        return entry

    odile = page(
        "Odile Marsh",
        "Works for [[The Tidewatch Company]].\n\n:::gm\nReports to [[Mercy Adlam]].\n:::",
    )
    company = page(
        "The Tidewatch Company",
        "Employs [[odile marsh]] and [[The Surveyor|her]]; based in "
        "[[Kettlebridge]]. See [[Nobody Yet]].\n\n[^1]: https://example.org/charter",
        entry_type=LoreType.organization,
    )
    mercy = page("Mercy Adlam", "Nobody links from here.")
    town = page("Kettlebridge (town)", "A river town.", entry_type=LoreType.settlement)
    boat = page("Kettlebridge (boat)", "A barge.", entry_type=LoreType.artifact)
    gone = page(
        "A torn page",
        "[[Odile Marsh]]",
        deleted_at=datetime.now(timezone.utc),
    )
    await db.flush()
    db.add(LoreEntryAlias(lore_entry_id=odile.id, alias="The Surveyor"))
    await db.flush()
    return odile, company, mercy, town, boat, gone


async def _links(db) -> list:
    return (
        await db.execute(
            text(
                "SELECT f.title AS from_title, l.to_title, l.to_entry_id, l.block "
                "FROM lore_links l JOIN lore_entries f ON f.id = l.from_entry_id "
                "ORDER BY f.title, l.position"
            )
        )
    ).all()


async def test_every_live_page_gets_its_links_and_footnotes(db, world):
    odile, company, mercy, town, boat, gone = await _seed(db, world)
    await db.execute(text("DELETE FROM lore_links"))
    await db.execute(text("DELETE FROM lore_references"))
    counts = await _run(db, fn=lambda module, conn: module.index_every_page(conn))
    rows = await _links(db)
    by_from = {}
    for row in rows:
        by_from.setdefault(row.from_title, []).append(row)

    assert "A torn page" not in by_from  # trashed: not read
    assert [(r.to_title, r.to_entry_id, r.block) for r in by_from["Odile Marsh"]] == [
        ("The Tidewatch Company", company.id, None),
        ("Mercy Adlam", mercy.id, ":::gm"),
    ]
    company_links = {
        r.to_title: r.to_entry_id for r in by_from["The Tidewatch Company"]
    }
    assert company_links["odile marsh"] == odile.id  # case is ignored
    assert company_links["The Surveyor"] == odile.id  # an alias
    assert company_links["Kettlebridge"] is None  # two pages share it
    assert company_links["Nobody Yet"] is None  # wanted
    refs = (
        await db.execute(text("SELECT label, kind, url FROM lore_references"))
    ).all()
    assert [tuple(r) for r in refs] == [("1", "url", "https://example.org/charter")]
    assert counts["references"] == 1 and counts["links"] == len(rows)


async def test_up_down_and_up_again(db, world):
    odile, company, mercy, town, boat, gone = await _seed(db, world)
    await _run(db, fn=lambda module, conn: module.index_every_page(conn))
    secret = LoreRelationship(
        campaign_id=world.campaign.id,
        from_entry_id=odile.id,
        to_entry_id=mercy.id,
        relation_label="reports to",
        audience_kind="gm",
    )
    public = LoreRelationship(
        campaign_id=world.campaign.id,
        from_entry_id=odile.id,
        to_entry_id=company.id,
        relation_label="works for",
    )
    db.add_all([secret, public])
    await db.flush()
    await db.execute(
        text(
            "INSERT INTO lore_entry_drafts (id, lore_entry_id, status, mode, "
            "current_title, current_body, suggested_by) VALUES (:i, :e, "
            "'ready', 'suggestion', 'Odile Marsh', 'x', :u)"
        ),
        {"i": uuid.uuid4(), "e": odile.id, "u": world.id("priya")},
    )
    await db.execute(
        text("UPDATE campaigns SET wiki_edit_mode = 'suggest' WHERE id = :c"),
        {"c": world.campaign.id},
    )

    await _run(db, "downgrade")

    tables = {
        row[0]
        for row in await db.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = current_schema()"
            )
        )
    }
    assert (
        not {
            "lore_links",
            "lore_references",
            "lore_name_targets",
            "wiki_templates",
            "reputation_levels",
            "lore_relationship_audience_people",
        }
        & tables
    )
    # A relationship narrower than the table waits for a GM again, rather
    # than being public in a schema that can't hide it.
    rels = dict(
        (
            await db.execute(
                text(
                    "SELECT relation_label, proposed_by_bot FROM lore_relationships "
                    "WHERE from_entry_id = :f"
                ),
                {"f": odile.id},
            )
        ).all()
    )
    assert rels == {"reports to": True, "works for": False}
    drafts = (
        await db.execute(
            text("SELECT count(*) FROM lore_entry_drafts WHERE lore_entry_id = :e"),
            {"e": odile.id},
        )
    ).scalar_one()
    assert drafts == 0

    await _run(db, "upgrade")
    mode = (
        await db.execute(
            text("SELECT wiki_edit_mode FROM campaigns WHERE id = :c"),
            {"c": world.campaign.id},
        )
    ).scalar_one()
    assert mode == "own_pages"
    rows = await _links(db)
    assert ("Odile Marsh", "Mercy Adlam", mercy.id, ":::gm") in [tuple(r) for r in rows]
    version_ids = (
        await db.execute(
            text(
                "SELECT count(DISTINCT version_id) FROM lore_entries WHERE campaign_id = :c"
            ),
            {"c": world.campaign.id},
        )
    ).scalar_one()
    assert version_ids >= 6  # every page has its own
