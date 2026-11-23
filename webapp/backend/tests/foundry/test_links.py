"""Wiki links in what Foundry receives (#1415, D365).

A link to a page the same world already holds becomes an ``@UUID`` link; every
other link is its words; a page the reader may not see is always words.
"""

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.foundry.adapters import NpcSource
from app.foundry.adapters.generic import GenericAdapter
from app.foundry.adapters.markup import foundry_links, markdown_to_html
from app.foundry.adapters.pf2e import Pf2eAdapter
from app.models.audience import AUDIENCE_GM, AUDIENCE_PARTY
from app.models.foundry import FoundryLink, FoundryWorld
from app.models.lore_entry import LoreEntryAlias, LoreType
from app.services import wiki_links
from tests.foundry.conftest import make_world
from tests.foundry.test_journals import commands, finish, journal_of, page, push


@pytest_asyncio.fixture
async def ready(db, pf2e_campaign, gm_user):
    await make_world(db, pf2e_campaign, gm_user)
    return pf2e_campaign


K = wiki_links.key
LINKS = {
    K("Odile"): ("Actor", "ACTOR0001"),
    K("Sea Wall"): ("JournalEntry", "JRNL0001"),
}


# ── The converter: every form ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, expected",
    [
        ("[[Odile]]", "@UUID[Actor.ACTOR0001]{Odile}"),
        ("[[Odile|the baker]]", "@UUID[Actor.ACTOR0001]{the baker}"),
        ("[[Odile#History]]", "@UUID[Actor.ACTOR0001]{Odile}"),
        ("[[Odile#History|her]]", "@UUID[Actor.ACTOR0001]{her}"),
        ("[[ odile ]]", "@UUID[Actor.ACTOR0001]{odile}"),
        ("[[Sea Wall]]", "@UUID[JournalEntry.JRNL0001]{Sea Wall}"),
        # Not held by the world: the words.
        ("[[Nobody]]", "Nobody"),
        ("[[Nobody|someone]]", "someone"),
        ("[[Nobody#Part]]", "Nobody"),
        ("[[thread:" + "a" * 32 + "]]", "thread:" + "a" * 32),
        # An embed is a mention, never a link.
        ("![[Odile]]", "Odile"),
        ("![[Odile|shown]]", "shown"),
        # Escaped and in code, it is text.
        (r"\[[Odile]]", r"\[[Odile]]"),
        ("`[[Odile]]`", "`[[Odile]]`"),
    ],
)
def test_each_link_form(text, expected):
    assert foundry_links(text, LINKS) == expected


def test_no_mapping_means_every_link_is_its_words():
    assert foundry_links("a [[Odile|b]] ![[c]] [[d#e]]", None) == "a b c d"
    assert "[[" not in markdown_to_html("see [[Odile]] and ![[Pic.png]]")


def test_the_shown_text_cannot_leave_its_braces_or_inject_markup():
    # The link grammar allows no [ or ] inside a link, so the attack is what
    # can sit between the pipe and the closing brackets.
    nasty = "x}<script>alert(1)</script>{y @UUID(Actor.EVIL){z"
    out = foundry_links(f"[[Odile|{nasty}]]", LINKS)
    inner = out[len("@UUID[Actor.ACTOR0001]{") : -1]
    assert out.startswith("@UUID[Actor.ACTOR0001]{") and out.endswith("}")
    for ch in "{}[]<>":
        assert ch not in inner
    html = markdown_to_html(f"[[Odile|{nasty}]]", LINKS)
    assert "<script" not in html
    assert html.count("{") == 1 and html.count("}") == 1


def test_a_bad_document_id_or_type_is_never_emitted():
    bad = {
        K("A"): ("Actor", "x]{y"),
        K("B"): ("Scene", "OK1"),
        K("C"): ("Actor", ""),
    }
    assert foundry_links("[[A]] [[B]] [[C]]", bad) == "A B C"


def test_the_uuid_text_survives_the_html_cleaner():
    html = markdown_to_html("See [[Odile|Odile & Co]] and **[[Sea Wall]]**.", LINKS)
    assert "@UUID[Actor.ACTOR0001]{Odile &amp; Co}" in html
    assert "@UUID[JournalEntry.JRNL0001]{Sea Wall}" in html


def test_a_markdown_link_is_untouched():
    html = markdown_to_html("[site](https://example.org/a)", LINKS)
    assert '<a href="https://example.org/a"' in html


# ── The adapters pass each field its own reader's links ──────────────────────


def test_pf2e_public_and_private_notes_use_their_own_maps():
    public = {K("Odile"): ("Actor", "PUBLIC01")}
    gm = {K("Odile"): ("Actor", "PUBLIC01"), K("Hidden"): ("Actor", "GMONLY01")}
    doc = Pf2eAdapter().npc_actor(
        NpcSource(
            name="A",
            body_md="[[Odile]] and [[Hidden]]",
            gm_notes_md="[[Odile]] and [[Hidden]]",
            public_links=public,
            gm_links=gm,
        )
    )
    details = doc["system"]["details"]
    assert "@UUID[Actor.PUBLIC01]{Odile}" in details["publicNotes"]
    assert "GMONLY01" not in details["publicNotes"]
    assert "Hidden" in details["publicNotes"]
    assert "@UUID[Actor.GMONLY01]{Hidden}" in details["privateNotes"]


def test_generic_actor_biography_uses_the_maps():
    doc = GenericAdapter().npc_actor(
        NpcSource(
            name="A",
            body_md="[[Odile]]",
            gm_notes_md="[[Hidden]]",
            public_links={K("Odile"): ("Actor", "PUBLIC01")},
            gm_links={K("Hidden"): ("Actor", "GMONLY01")},
        )
    )
    text = str(doc)
    assert "@UUID[Actor.PUBLIC01]{Odile}" in text
    assert "@UUID[Actor.GMONLY01]{Hidden}" in text
    assert "[[" not in text


def test_generic_gm_only_fact_uses_the_gm_links():
    doc = GenericAdapter().npc_actor(
        NpcSource(
            name="A",
            sidebar=[
                {"label": "Home", "value": "[[Odile]]", "visibility": "public"},
                {"label": "Debt", "value": "[[Hidden]]", "visibility": "gm"},
            ],
            public_links={K("Odile"): ("Actor", "PUBLIC01")},
            gm_links={
                K("Odile"): ("Actor", "PUBLIC01"),
                K("Hidden"): ("Actor", "GMONLY01"),
            },
        )
    )
    html = doc["journal"]["html"]
    assert "@UUID[Actor.GMONLY01]{Hidden}" in html
    assert "@UUID[Actor.PUBLIC01]{Odile}" in html
    assert "[[" not in html


# ── The push service: what the world holds, and who may read it ──────────────


async def sent(db, campaign, entry, document_type, document_id):
    world = (
        await db.execute(
            select(FoundryWorld).where(FoundryWorld.campaign_id == campaign.id)
        )
    ).scalar_one()
    db.add(
        FoundryLink(
            campaign_id=campaign.id,
            world_id=world.id,
            source_type="lore_entry",
            source_id=entry.id,
            source_index=0,
            document_type=document_type,
            document_id=document_id,
        )
    )
    await db.flush()


def table_html(cmd):
    return next(
        p["html"]
        for p in cmd.payload["document"]["pages"]
        if p["name"] == "For the table"
    )


async def test_a_sent_page_becomes_a_link_and_the_rest_is_words(db, ready, gm_client):
    odile = await page(db, ready, entry_type=LoreType.npc, title="Odile")
    wall = await page(db, ready, title="Harbour Wall")
    await page(db, ready, title="Unsent Inn")
    await sent(db, ready, odile, "Actor", "ACTOR0001")
    await sent(db, ready, wall, "JournalEntry", "JRNL0001")
    db.add(LoreEntryAlias(lore_entry_id=odile.id, alias="The Baker"))
    await db.flush()
    entry = await page(
        db,
        ready,
        title="Quay",
        body=(
            "Odile: [[Odile]], [[The Baker|shown]], [[The Baker]], "
            "wall [[Harbour Wall#Tide|the wall]], inn [[Unsent Inn]], "
            "![[Harbour Wall]], missing [[Nowhere]]."
        ),
    )
    _cmd, pages = await journal_of(db, ready, gm_client, entry)
    html = pages["For the table"]["html"]
    assert "[[" not in html
    assert "@UUID[Actor.ACTOR0001]{Odile}" in html
    # An alias resolves to its page; the display text is kept.
    assert "@UUID[Actor.ACTOR0001]{shown}" in html
    assert "@UUID[Actor.ACTOR0001]{The Baker}" in html
    assert "@UUID[JournalEntry.JRNL0001]{the wall}" in html
    # Unsent and missing pages, and the embed, are words.
    assert "inn Unsent Inn," in html
    assert "missing Nowhere." in html
    assert html.count("@UUID[JournalEntry.JRNL0001]") == 1
    assert "Harbour Wall, missing" in html


async def test_a_gm_only_page_is_words_in_public_text_and_a_link_in_gm_text(
    db, ready, gm_client
):
    secret = await page(
        db,
        ready,
        entry_type=LoreType.npc,
        title="The Informant",
        audience_kind=AUDIENCE_GM,
    )
    await sent(db, ready, secret, "Actor", "SECRET001")
    entry = await page(
        db,
        ready,
        title="Quay",
        body="Public: [[The Informant]].\n\n:::gm\nGM: [[The Informant]].\n:::\n",
    )
    cmd, pages = await journal_of(db, ready, gm_client, entry)
    table, gm = pages["For the table"]["html"], pages["GM notes"]["html"]
    assert "SECRET001" not in table
    assert "Public: The Informant." in table
    assert "@UUID[Actor.SECRET001]{The Informant}" in gm


async def test_a_gm_only_page_is_words_in_an_actors_public_notes(db, ready, gm_client):
    secret = await page(
        db,
        ready,
        entry_type=LoreType.npc,
        title="The Informant",
        audience_kind=AUDIENCE_GM,
    )
    open_one = await page(db, ready, entry_type=LoreType.npc, title="Odile")
    await sent(db, ready, secret, "Actor", "SECRET001")
    await sent(db, ready, open_one, "Actor", "ACTOR0001")
    npc = await page(
        db,
        ready,
        entry_type=LoreType.npc,
        title="Brann",
        body=(
            "Knows [[Odile]] and [[The Informant]].\n\n"
            ":::gm\nTrusts [[The Informant]].\n:::\n"
        ),
    )
    assert (await push(gm_client, ready, npc.id)).status_code == 202
    details = (await commands(db, ready))[-1].payload["document"]["system"]["details"]
    assert "@UUID[Actor.ACTOR0001]{Odile}" in details["publicNotes"]
    assert "SECRET001" not in details["publicNotes"]
    assert "The Informant" in details["publicNotes"]
    assert "@UUID[Actor.SECRET001]{The Informant}" in details["privateNotes"]


async def test_a_page_never_sent_to_this_world_is_not_a_link(db, ready, gm_client):
    await page(db, ready, entry_type=LoreType.npc, title="Odile")
    entry = await page(db, ready, title="Quay", body="[[Odile]]")
    _cmd, pages = await journal_of(db, ready, gm_client, entry)
    assert "@UUID" not in pages["For the table"]["html"]
    assert "Odile" in pages["For the table"]["html"]


async def test_sending_the_target_later_makes_the_link(db, ready, gm_client):
    odile = await page(db, ready, entry_type=LoreType.npc, title="Odile")
    entry = await page(db, ready, title="Quay", body="[[Odile]]")
    cmd, _pages = await journal_of(db, ready, gm_client, entry)
    assert "@UUID" not in table_html(cmd)
    # The world made the journal; later Odile is sent too.
    await finish(db, cmd, "J1")
    await sent(db, ready, odile, "Actor", "ACTOR0001")
    # No force: the new link alone changes what would be sent.
    r = await push(gm_client, ready, entry.id)
    assert r.status_code == 202 and r.json()["command"]["kind"] == "update_journal"
    assert "@UUID[Actor.ACTOR0001]{Odile}" in table_html(
        (await commands(db, ready))[-1]
    )


async def test_a_page_narrower_than_the_table_is_never_a_link_in_table_text(
    db, ready, gm_client
):
    narrow = await page(
        db,
        ready,
        entry_type=LoreType.npc,
        title="Cell Leader",
        audience_kind=AUDIENCE_PARTY,
    )
    await sent(db, ready, narrow, "Actor", "PARTY0001")
    entry = await page(db, ready, title="Quay", body="[[Cell Leader]]")
    _cmd, pages = await journal_of(db, ready, gm_client, entry)
    assert "PARTY0001" not in pages["For the table"]["html"]
    assert "Cell Leader" in pages["For the table"]["html"]
