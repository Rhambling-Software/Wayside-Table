"""What a campaign's export and import do with what is in a bin (#990, #1009).

A GM bins a wiki page: a player now gets a 404 for it. The export wrote the
page anyway, the import had no way to set ``deleted_at``, and so the page came
back **live** in the new campaign, for the audience it last had. #990 left
every binned row out of the file. #1009 (the owner's D262) brings the wiki
page back into it, **into the bin**: it travels in ``wiki_bin``, and an import
writes it already binned, with the time it went in.

These tests bin one row of every soft-deletable kind the export walks, hang
off the binned page everything that can hang off a page, and then look:

* at the **file**, every member of the zip read as text: the page is in
  ``data.json``'s ``wiki_bin`` and in nothing a person reads; no other binned
  row is anywhere; and no key points at a row the file does not hold;
* at the **new campaign**, walked as a player and as a GM through the ordinary
  read routes, side by side with the old one: the page is in the bin with its
  original time, a player reads nothing of it in either, and Restore brings
  back the same page in both;
* at **the rows as they are inserted**: the page is never live, not even
  inside the import's transaction, and a failed import leaves no row (nor,
  since #991 part 2, a picture it had already written: see
  ``test_export_files_maps``);
* at a **hand-made file**: a row marked deleted anywhere but ``wiki_bin`` is
  still skipped, and an older file imports as it always did.

The last tests are the guard: they list every table with a soft-delete column
and fail when a new one turns up without a line saying what the export does
with it. ``app/services/archive_bin.py`` has the rule in words.

The table is the discussions tests' (:mod:`tests.discussions.world`): Dana runs
*The Amberwake Accord*, Priya plays in it. Everything else is invented here.
"""

from __future__ import annotations

import inspect
import io
import json
import re
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import event, select

from app.database import Base
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_arc import CampaignArc
from app.models.discussion import DiscussionPost, DiscussionThread
from app.models.loot import GoldLedgerEntry, LootEntry, XpAward, XpAwardScope
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryAlias,
    LoreEntryOwner,
    LoreEntryOwnerRole,
    LoreLink,
    LoreNameTarget,
    LoreRelationship,
    LoreSessionAppearance,
    LoreType,
)
from app.models.milestone import Milestone
from app.models.npc import NPC
from app.models.prep_item import PrepItem
from app.models.prep_sheet import PrepSheet
from app.models.safety import SafetyEntry
from app.models.scene import Scene
from app.models.session import Session
from app.models.shelf_card import ShelfCard
from app.models.shelf_pin import ShelfPin
from app.models.shelf_reveal import ShelfReveal
from app.models.unlinked_lore_entry_owner import UnlinkedLoreEntryOwner
from app.models.unlinked_member import UnlinkedMember
from app.routers import campaigns as campaigns_router
from app.services.archive_zip import Archive
from app.services import (
    archive_bin,
    atlas_archive,
    discussion_archive,
    image_service,
    import_service,
    party_archive,
    prep_shelf_archive,
    quest_archive,
    safety_service,
    sheet_archive,
    wiki_links,
)
from app.tasks.reminder_tasks import _purge_trashed_lore_entries_async
from tests.import_answer import import_answer


#: When a page in a hand-made file's bin was binned: a few days ago, so inside
#: the bin's grace whatever day the suite runs. A fixed date here aged out of
#: the 30-day bin on 30 October 2026, and an overdue page is given a week
#: instead (#1055), so the test that read it back failed that morning.
RECENTLY = (datetime.now(timezone.utc) - timedelta(days=3)).replace(
    hour=10, minute=0, second=0, microsecond=0
)
RECENTLY_ISO = RECENTLY.isoformat()

# ── The binned page, and everything that says something about it ─────────────

TITLE = "The burnt chart"
BODY = "The reef passage is inked in crimson lake."
#: The binned page's own link, to a page that stays.
BODY_LINK = "Entered in [[The Tidewatch Ledger]]."
GM_BLOCK = "Hesper Lune sold the true chart to the Survey Office."
#: A section of its own, under a heading.
SECTION = "Six fathoms off the Saltmaw bar."
SUMMARY = "Half a chart of the Saltmaw reef."
ALIAS = "Cinderchart"
FACT = "Drawn by Hesper Lune"
TIMELINE = "Pulled out of the assay-house fire"
LABEL_OUT = "was copied from"
LABEL_IN = "is the fair copy of"

#: A name a GM pointed at the page (D72), and the live page that links to it
#: by that name. The name is the live page's own word, so it is not among the
#: words nobody may read: while the chart is binned it is a link to nothing.
NAME_TARGET = "the vermilion chart"
LINKER = "A note on the reef"
LINKER_BODY = f"Ask the harbour office about [[{NAME_TARGET}]]."

#: The page the world itself bins (``tests.discussions.world``).
TORN = "A torn page"

#: Each other soft-deletable row the export walks, by what it says.
ARC = "An arc nobody will run"
SCENE = "The scuttled barge"
PREP_ITEM = "A scrapped reminder"
RULE = "Leeches, at length"
LOOT = "A ring of drowned brass"
XP_NOTE = "For the fight that was struck out"
GOLD = "The bribe that never changed hands"
THREAD = "A thread the GM deleted"
THREAD_BODY = "Words nobody should read again."

#: The binned page's words. In the file they are in ``data.json`` and in
#: nothing a person reads; a player of either campaign reads none of them.
PAGE_WORDS = (
    TITLE,
    BODY,
    GM_BLOCK,
    SECTION,
    SUMMARY,
    ALIAS,
    FACT,
    TIMELINE,
    LABEL_OUT,
    LABEL_IN,
)

#: The other bins' words: in no file of the archive at all.
OTHER_BINS = (
    ARC,
    SCENE,
    PREP_ITEM,
    RULE,
    LOOT,
    XP_NOTE,
    GOLD,
    THREAD,
    THREAD_BODY,
)

#: Nothing here may be in anything either campaign says to a player.
FORBIDDEN = (*PAGE_WORDS, *OTHER_BINS)

#: The live pages, which are all ``lore_entries`` holds and all ``wiki/`` has.
LIVE_TITLES = {
    "The Tidewatch Ledger",
    "Where Sister Quill has been",
    "The Survey Office's debt",
    LINKER,
}

#: What stays, though it stood next to the binned page.
TALK = "What does the red ink mean?"
TALK_ANSWER = "It marks the safe water."
HIDDEN = "A post the GM hid."
LIVE_FACT = "A lost companion piece"


# ── Helpers ──────────────────────────────────────────────────────────────────


async def _ok(response, code: int = 200):
    assert response.status_code == code, response.text
    return response.json() if response.content else None


async def _export(api, world) -> tuple[bytes, zipfile.ZipFile, dict]:
    response = await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/export")
    assert response.status_code == 200, response.text
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    return response.content, archive, json.loads(archive.read("data.json"))


async def _import(api, content: bytes) -> uuid.UUID:
    response = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={"file": ("export.zip", content, "application/zip")},
        )
    )
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["id"])


def _zip(data: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data.json", json.dumps(data))
    return buf.getvalue()


async def _join(db, world, campaign_id, who: str) -> None:
    db.add(
        CampaignMember(
            campaign_id=campaign_id, user_id=world.id(who), role=MemberRole.player
        )
    )
    await db.flush()


async def _rows(db, model, campaign_id) -> list:
    return list(
        (await db.scalars(select(model).where(model.campaign_id == campaign_id))).all()
    )


def _everything(archive: zipfile.ZipFile) -> dict[str, str]:
    """Every member of the archive as text, its name included."""
    return {
        name: name + "\n" + archive.read(name).decode("utf-8", errors="replace")
        for name in archive.namelist()
    }


async def _seed(api, world, db, picture: bytes) -> dict:
    """One binned row of every kind the export walks, the page last: it is
    live while everything is hung off it, and binned through the API."""
    w = world
    now = datetime.now(timezone.utc)
    base = f"/api/campaigns/{w.campaign.id}"
    w.played.confirmed_time = now - timedelta(days=7)
    w.upcoming.confirmed_time = now + timedelta(days=7)

    page = LoreEntry(
        campaign_id=w.campaign.id,
        entry_type=LoreType.document,
        title=TITLE,
        body=(
            f"{BODY}\n\n{BODY_LINK}\n\n:::gm\n{GM_BLOCK}\n:::\n\n"
            f"## Soundings\n\n{SECTION}\n"
        ),
        summary=SUMMARY,
        audience_kind="table",
        sidebar_fields=[{"id": str(uuid.uuid4()), "label": "Hand", "value": FACT}],
        timeline_events=[
            {
                "id": str(uuid.uuid4()),
                "title": TIMELINE,
                "session_id": str(w.played.id),
            }
        ],
        stats={"system": "none", "schema_version": 1, "values": {"note": FACT}},
        created_by=w.id("dana"),
    )
    db.add(page)
    await db.flush()

    # ── What hangs off the page ───────────────────────────────────────────
    db.add_all(
        [
            LoreEntryAlias(lore_entry_id=page.id, alias=ALIAS),
            LoreEntryOwner(
                lore_entry_id=page.id,
                user_id=w.id("priya"),
                owner_role=LoreEntryOwnerRole.primary,
            ),
            LoreSessionAppearance(lore_entry_id=page.id, session_id=w.played.id),
            LoreNameTarget(
                campaign_id=w.campaign.id,
                name=NAME_TARGET,
                name_key=NAME_TARGET.lower(),
                lore_entry_id=page.id,
            ),
            LoreRelationship(
                campaign_id=w.campaign.id,
                from_entry_id=page.id,
                to_entry_id=w.article.id,
                relation_label=LABEL_OUT,
                created_by=w.id("dana"),
            ),
            LoreRelationship(
                campaign_id=w.campaign.id,
                from_entry_id=w.article.id,
                to_entry_id=page.id,
                relation_label=LABEL_IN,
                created_by=w.id("dana"),
            ),
        ]
    )
    # A live page that points at it: the pointer goes, the page's words stay.
    w.article.sidebar_fields = [
        {
            "id": str(uuid.uuid4()),
            "label": "See also",
            "value": LIVE_FACT,
            "related_entry_id": str(page.id),
        }
    ]
    w.article.timeline_events = [
        {
            "id": str(uuid.uuid4()),
            "title": "Entered in the ledger",
            "related_entry_id": str(page.id),
        }
    ]
    # Ossian's own page, as far as the roster knows.
    w.characters["Ossian Vale"].lore_entry_id = page.id
    # Its picture, uploaded as a GM uploads one.
    await _ok(
        await api(
            "dana",
            "POST",
            f"{base}/lore/{page.id}/image",
            files={"file": ("chart.png", picture, "image/png")},
        )
    )
    # A live page that links to it, by the name a GM pointed at it; and both
    # pages' links on record, as a save of either would have left them.
    linker = LoreEntry(
        campaign_id=w.campaign.id,
        entry_type=LoreType.document,
        title=LINKER,
        body=LINKER_BODY,
        audience_kind="table",
        created_by=w.id("dana"),
    )
    db.add(linker)
    await db.flush()
    names = await wiki_links.load_names(db, w.campaign.id)
    await wiki_links.index_page(db, page, names)
    await wiki_links.index_page(db, linker, names)
    await db.flush()
    assert await _link_targets(db, linker.id) == [page.id]

    # ── Talk: a thread on the page, an answer made canon in it, a hidden post ──
    talk = await api.start(
        "priya",
        kind="question",
        title=TALK,
        body="Anyone?",
        audience={"kind": "table"},
        about={"kind": "wiki", "id": str(page.id)},
    )
    answer = await api.reply("dana", talk["id"], TALK_ANSWER)
    await _ok(
        await api(
            "priya",
            "POST",
            f"/api/discussions/{talk['id']}/answer",
            json={"post_id": answer["id"]},
        )
    )
    answer_row = await db.get(DiscussionPost, uuid.UUID(answer["id"]))
    answer_row.canon_lore_entry_id = page.id
    answer_row.canon_at = now
    hidden = await api.reply("tomas", talk["id"], HIDDEN)
    await _ok(await api("dana", "POST", f"/api/discussion-posts/{hidden['id']}/hide"))
    gone = await api.start(
        "dana",
        kind="discussion",
        title=THREAD,
        body=THREAD_BODY,
        audience={"kind": "table"},
    )
    await _ok(await api("dana", "DELETE", f"/api/discussions/{gone['id']}"))

    # ── The shelf and the sheet: a card, a pin and an item of the page ────
    card = await _ok(
        await api(
            "dana",
            "POST",
            f"/api/sessions/{w.played.id}/shelf",
            json={"card_kind": "lore", "lore_entry_id": str(page.id)},
        ),
        201,
    )
    await _ok(
        await api("dana", "POST", f"/api/sessions/{w.played.id}/shelf/{card['id']}/pin")
    )
    # Reading the next shelf carries the pin onto it: a second card.
    carried = await _ok(
        await api("dana", "GET", f"/api/sessions/{w.upcoming.id}/shelf")
    )
    assert [c["lore_entry_id"] for c in carried] == [str(page.id)]
    prep = f"/api/sessions/{w.upcoming.id}/prep"
    await _ok(
        await api(
            "dana",
            "PATCH",
            prep,
            json={"expected_version": 0, "want": "Find the other half."},
        )
    )
    await _ok(
        await api(
            "dana",
            "POST",
            f"{prep}/items",
            json={"kind": "lore", "lore_entry_id": str(page.id)},
        ),
        201,
    )
    sheet = await db.scalar(
        select(PrepSheet).where(PrepSheet.session_id == w.upcoming.id)
    )
    sheet.plan = {
        "strong_start": "A gull drops half a map on the deck.",
        "scenes": [{"text": "The chart room", "shelf_card_id": carried[0]["id"]}],
        "secrets": [],
        "npcs": [
            {
                "name": "The cartographer",
                "note": "Knows the reef.",
                "lore_entry_id": str(page.id),
                "shelf_card_id": None,
            }
        ],
        "loose_ends": [],
    }
    sheet.plan_drafted_at = now
    # Shown to the table as a handout, and never taken back.
    await _ok(
        await api(
            "dana",
            "POST",
            f"{base}/lore/{page.id}/reveals",
            json={"audience": {"kind": "table"}},
        ),
        201,
    )

    # ── The other bins ────────────────────────────────────────────────────
    arc = await _ok(
        await api("dana", "POST", f"{base}/planning/arcs", json={"title": ARC}), 201
    )
    assert (
        await api("dana", "DELETE", f"{base}/planning/arcs/{arc['id']}")
    ).status_code == 204
    scene = await _ok(
        await api("dana", "POST", f"{base}/scenes", json={"name": SCENE}), 201
    )
    filed = await _ok(
        await api(
            "dana",
            "POST",
            f"/api/sessions/{w.played.id}/shelf",
            json={
                "card_kind": "note",
                "title": "Tide tables",
                "text": "High water at six bells.",
                "scene_id": scene["id"],
            },
        ),
        201,
    )
    await _ok(await api("dana", "DELETE", f"{base}/scenes/{scene['id']}"))
    item = await _ok(
        await api(
            "dana",
            "POST",
            f"{prep}/items",
            json={"kind": "note", "title": PREP_ITEM, "text": "Never mind."},
        ),
        201,
    )
    await _ok(await api("dana", "DELETE", f"/api/prep-items/{item['id']}"))
    db.add_all(
        [
            SafetyEntry(
                campaign_id=w.campaign.id,
                kind="veil",
                text=RULE,
                sort=0,
                created_by=w.id("dana"),
                removed_at=now,
            ),
            SafetyEntry(
                campaign_id=w.campaign.id,
                kind="line",
                text="Harm to children",
                sort=0,
                created_by=w.id("dana"),
            ),
            LootEntry(
                campaign_id=w.campaign.id,
                name=LOOT,
                created_by_id=w.id("dana"),
                deleted_at=now,
            ),
            LootEntry(
                campaign_id=w.campaign.id,
                name="A coil of tarred rope",
                created_by_id=w.id("dana"),
            ),
            XpAward(
                campaign_id=w.campaign.id,
                amount=50,
                scope=XpAwardScope.party,
                note=XP_NOTE,
                created_by_id=w.id("dana"),
                deleted_at=now,
            ),
            GoldLedgerEntry(
                campaign_id=w.campaign.id,
                amount=Decimal("12"),
                description=GOLD,
                created_by_id=w.id("dana"),
                deleted_at=now,
            ),
        ]
    )
    await db.flush()

    # ── And now the page goes in the bin ──────────────────────────────────
    assert (await api("dana", "DELETE", f"{base}/lore/{page.id}")).status_code == 204
    assert (await api("priya", "GET", f"{base}/lore/{page.id}")).status_code == 404
    await db.refresh(page)
    return {"page": page, "talk": talk, "filed": filed, "linker": linker}


async def _link_targets(db, from_entry_id) -> list:
    """Where the links written in one page's text point today."""
    return list(
        (
            await db.scalars(
                select(LoreLink.to_entry_id)
                .where(LoreLink.from_entry_id == from_entry_id)
                .order_by(LoreLink.position)
            )
        ).all()
    )


def _bin_key(data: dict, title: str = TITLE) -> str:
    """The file's key for the binned page."""
    [page] = [p for p in data["wiki_bin"]["pages"] if p["title"] == title]
    return page["key"]


#: Where a key in ``data.json`` points, by the name it is written under.
_KEYSPACES = {
    "lore_key": "lore",
    "canon_lore_key": "lore",
    "related_entry_key": "lore",
    "entry_key": "lore",
    "from_key": "lore",
    "to_key": "lore",
    "character_lore_entry_key": "lore",
    "lore_entry_key": "lore",
    "session_key": "session",
    "start_session_key": "session",
    "end_session_key": "session",
    "shelf_start_session_key": "session",
    "made_for_session_key": "session",
    "milestone_key": "milestone",
    "member_key": "member",
    "author_member_key": "member",
    "updated_by_member_key": "member",
    "holder_member_key": "member",
    "card_key": "card",
    "shelf_card_key": "card",
    "pin_key": "pin",
    "scene_key": "scene",
}


def _dangling(data: dict) -> list[str]:
    """Every reference in the file that names a row the file does not hold."""
    known = {
        "lore": {e["key"] for e in data["lore_entries"]}
        | {p["key"] for p in data["wiki_bin"]["pages"]},
        "session": {s["key"] for s in data["sessions"]},
        "milestone": {m["key"] for m in data["milestones"]},
        "member": {m["key"] for m in data["members"]},
        "card": {c["key"] for c in data["shelf"]["cards"]},
        "pin": {p["key"] for p in data["shelf"]["pins"]},
        "scene": {s["key"] for s in data["shelf"]["scenes"]},
    }
    found: list[str] = []

    def walk(node, path: str) -> None:
        if isinstance(node, dict):
            for name, value in node.items():
                space = _KEYSPACES.get(name)
                if space and value is not None and value not in known[space]:
                    found.append(f"{path}.{name} = {value!r}")
                walk(value, f"{path}.{name}")
        elif isinstance(node, list):
            for i, value in enumerate(node):
                walk(value, f"{path}[{i}]")

    walk(data, "data")
    for key in ("session_appearances",):
        for entry in [*data["lore_entries"], *data["wiki_bin"]["pages"]]:
            found += [
                f"lore[{entry['key']}].{key} = {k!r}"
                for k in entry[key]
                if k not in known["session"]
            ]
    return found


# ── The file ─────────────────────────────────────────────────────────────────


async def test_a_binned_page_is_in_the_wiki_bin_and_in_nothing_a_person_reads(
    api, world, db, media_root, tiny_png_bytes
):
    seeded = await _seed(api, world, db, tiny_png_bytes)
    _, archive, data = await _export(api, world)
    assert data["schema_version"] == "21"
    key = _bin_key(data)

    # ── What a person reads: none of the page, and none of any other bin ──
    for name, text in _everything(archive).items():
        for words in OTHER_BINS:
            assert words not in text, f"{words!r} is in {name}"
        assert "burnt" not in name.lower(), name
        if name == "data.json":
            continue
        for words in PAGE_WORDS:
            assert words not in text, f"{words!r} is in {name}"
    # Its picture is the only one, and it is named apart from a live page's.
    assert [n for n in archive.namelist() if n.startswith("media/")] == [
        f"media/bin/lore/{key}.png"
    ]
    stored = image_service.get_entry_image_path(world.campaign.id, seeded["page"].id)
    assert archive.read(f"media/bin/lore/{key}.png") == stored.read_bytes()
    # The page is not counted or written up; the README says the bin is there.
    readme = archive.read("README.md").decode()
    assert f"{len(LIVE_TITLES)} wiki entry/entries" in readme
    assert "2 wiki page(s) were in the bin" in readme
    assert len([n for n in archive.namelist() if n.startswith("wiki/")]) == len(
        LIVE_TITLES
    )

    # ── data.json: the page is in the bin's section, and only there ───────
    assert {e["title"] for e in data["lore_entries"]} == LIVE_TITLES
    for live in data["lore_entries"]:
        assert "deleted_at" not in live and "deleted_by_member_key" not in live
    bin_section = data["wiki_bin"]
    assert bin_section["audience"] == {"kind": "gm"}
    assert {p["title"] for p in bin_section["pages"]} == {TITLE, TORN}
    assert not {p["key"] for p in bin_section["pages"]} & {
        e["key"] for e in data["lore_entries"]
    }
    page = next(p for p in bin_section["pages"] if p["title"] == TITLE)
    members = {m["display_name"]: m["key"] for m in data["members"]}
    sessions = {s["title"]: s["key"] for s in data["sessions"]}
    # When it went in the bin, and who put it there.
    assert page["deleted_at"] == seeded["page"].deleted_at.isoformat()
    assert page["deleted_by_member_key"] == members["Dana"]
    # The world's own binned page was binned by nobody on record.
    torn = next(p for p in bin_section["pages"] if p["title"] == TORN)
    assert torn["deleted_at"] and torn["deleted_by_member_key"] is None
    # It is written as any page is.
    assert BODY in page["body"] and GM_BLOCK in page["body"]
    assert page["summary"] == SUMMARY and page["audience"] == {"kind": "table"}
    assert [a["alias"] for a in page["aliases"]] == [ALIAS]
    assert [f["value"] for f in page["sidebar_fields"]] == [FACT]
    assert [(t["title"], t["session_key"]) for t in page["timeline_events"]] == [
        (TIMELINE, sessions[world.played.title])
    ]
    assert page["stats"]["values"] == {"note": FACT}
    assert page["owners"] == [{"member_key": members["Priya"], "owner_role": "primary"}]
    assert page["session_appearances"] == [sessions[world.played.title]]
    assert page["image_asset_path"] == f"media/bin/lore/{key}.png"
    # The file names rows by its own keys, and every key names a row in it.
    assert _dangling(data) == []

    # ── What points at it names it, as it does in the campaign ────────────
    ledger_key = next(
        e["key"] for e in data["lore_entries"] if e["title"].endswith("Ledger")
    )
    assert sorted(
        (r["from_key"], r["relation_label"], r["to_key"])
        for r in data["lore_relationships"]
    ) == sorted([(key, LABEL_OUT, ledger_key), (ledger_key, LABEL_IN, key)])
    assert data["wiki"]["name_targets"] == [{"name": NAME_TARGET, "entry_key": key}]
    priya = next(m for m in data["members"] if m["display_name"] == "Priya")
    assert priya["character_lore_entry_key"] == key
    assert [c["lore_entry_key"] for c in priya["characters"]] == [key]
    ledger = next(e for e in data["lore_entries"] if e["key"] == ledger_key)
    assert [(f["value"], f["related_entry_key"]) for f in ledger["sidebar_fields"]] == [
        (LIVE_FACT, key)
    ]
    assert [e["related_entry_key"] for e in ledger["timeline_events"]] == [key]

    # Its card (on both shelves), its pin, its prep item and its reveal.
    shelf, prep = data["shelf"], data["prep"]
    assert sorted((c["card_kind"], c["lore_key"]) for c in shelf["cards"]) == [
        ("lore", key),
        ("lore", key),
        ("note", None),
    ]
    assert [p["lore_key"] for p in shelf["pins"]] == [key]
    assert [(r["lore_key"], r["audience"]["kind"]) for r in shelf["reveals"]] == [
        (key, "table")
    ]
    assert [(i["kind"], i["lore_key"]) for i in prep["items"]] == [("lore", key)]
    [sheet] = prep["sheets"]
    [scene_part] = sheet["plan"]["scenes"]
    assert scene_part["text"] == "The chart room"
    assert scene_part["shelf_card_key"] in {c["key"] for c in shelf["cards"]}
    assert sheet["plan"]["npcs"][0]["lore_key"] == key

    # ── The other bins: as they were (#990) ───────────────────────────────
    # The card that was filed in the deleted scene goes unfiled.
    assert shelf["scenes"] == []
    assert [c["scene_key"] for c in shelf["cards"] if c["card_kind"] == "note"] == [
        None
    ]
    assert data["story_arcs"]["arcs"] == []
    assert [r["text"] for r in data["table_rules"]] == ["Harm to children"]
    assert [entry["name"] for entry in data["loot_entries"]] == [
        "A coil of tarred rope"
    ]
    assert data["xp_awards"] == [] and data["gold_entries"] == []


async def test_what_stands_beside_the_bin_still_travels(
    api, world, db, media_root, tiny_png_bytes
):
    """Nothing is left out for standing near a bin. The thread on the binned
    page is still the table's thread in the old campaign, where it reads as
    about nothing; it is in the file, naming its page, which is in the bin."""
    await _seed(api, world, db, tiny_png_bytes)
    _, _, data = await _export(api, world)
    key = _bin_key(data)

    assert {s["title"]: s["status"] for s in data["sessions"]}[
        "The flooded crossing"
    ] == "cancelled"
    [talk] = data["discussions"]
    assert talk["title"] == TALK
    assert talk["about"] == {"session_key": None, "lore_key": key}
    assert talk["audience"]["kind"] == "table"
    assert [p["body"] for p in talk["posts"]] == ["Anyone?", TALK_ANSWER, HIDDEN]
    assert talk["answer_post"] == 1
    assert talk["posts"][1]["canon_lore_key"] == key
    assert talk["posts"][2]["hidden"] is True


async def test_a_card_shown_from_a_page_later_binned_stays_shown(
    api, world, db, media_root
):
    """D265: a card shown at the table stays shown until a GM takes it back,
    whatever becomes of its page. Binning the page does not take it back in
    the old campaign, so it is in the file, and it is still shown after the
    move, to the same people, in the same words."""
    w = world
    page = LoreEntry(
        campaign_id=w.campaign.id,
        entry_type=LoreType.document,
        title=TITLE,
        body=BODY,
        audience_kind="gm",
        created_by=w.id("dana"),
    )
    db.add(page)
    await db.flush()
    card = await _ok(
        await api(
            "dana",
            "POST",
            f"/api/sessions/{w.played.id}/shelf",
            json={"card_kind": "lore", "lore_entry_id": str(page.id)},
        ),
        201,
    )
    await _ok(
        await api(
            "dana",
            "POST",
            f"/api/sessions/{w.played.id}/shelf/{card['id']}/reveal",
            json={"player_text": "A scrap of chart, held up.", "targets": ["players"]},
        ),
        201,
    )
    assert (
        await api("dana", "DELETE", f"/api/campaigns/{w.campaign.id}/lore/{page.id}")
    ).status_code == 204
    # Here, with the page in the bin, the table still reads what it was shown.
    before = await _ok(
        await api("priya", "GET", f"/api/sessions/{w.played.id}/revealed")
    )
    assert [r["player_text"] for r in before] == ["A scrap of chart, held up."]

    content, _, data = await _export(api, w)
    key = _bin_key(data)
    [out_card] = data["shelf"]["cards"]
    assert (out_card["card_kind"], out_card["lore_key"]) == ("lore", key)
    [reveal] = data["shelf"]["reveals"]
    assert reveal["card_key"] == out_card["key"] and reveal["lore_key"] is None
    assert reveal["player_text"] == "A scrap of chart, held up."
    assert reveal["taken_back"] is False

    new_id = await _import(api, content)
    await _join(db, w, new_id, "priya")
    played = next(
        s for s in await _rows(db, Session, new_id) if s.title == w.played.title
    )
    after = await _ok(await api("priya", "GET", f"/api/sessions/{played.id}/revealed"))
    assert [(r["title"], r["player_text"]) for r in after] == [
        (r["title"], r["player_text"]) for r in before
    ]
    # And the page itself came back where it was: in the bin, and the GMs'.
    [chart] = [e for e in await _rows(db, LoreEntry, new_id) if e.title == TITLE]
    assert chart.deleted_at is not None and chart.audience_kind == "gm"
    assert (
        await api("priya", "GET", f"/api/campaigns/{new_id}/lore/{chart.id}")
    ).status_code == 404


async def test_a_pages_own_reveal_in_a_session_stays_on_that_session_while_binned(
    api, world, db, media_root
):
    """D265 again, for the page's *own* reveal: a handout shown with a session
    on it is on that session's "Shown at the table"
    (``shelf_service.list_reveals``, which asks the reveal's audience and
    never its page), so binning the page does not take it down there. That is
    so in the old campaign, and with the page travelling it is so in the new
    one: the same player reads the same line. The handouts list drops it in
    both, and the title is the one it was shown with: the table's, never an
    unidentified item's true name."""
    w = world
    true_name, party_name = "The Drowned King's signet", "A ring of green brass"
    old_base = f"/api/campaigns/{w.campaign.id}"
    ring = LoreEntry(
        campaign_id=w.campaign.id,
        entry_type=LoreType.artifact,
        title=true_name,
        player_title=party_name,
        body="It is cold to the touch.",
        audience_kind="gm",
        created_by=w.id("dana"),
    )
    db.add(ring)
    await db.flush()
    await _ok(
        await api(
            "dana",
            "POST",
            f"{old_base}/lore/{ring.id}/reveals",
            json={"audience": {"kind": "table"}, "session_id": str(w.played.id)},
        ),
        201,
    )
    assert (
        await api("dana", "DELETE", f"{old_base}/lore/{ring.id}")
    ).status_code == 204

    def shown(listing: list) -> list:
        return [(r["title"], r["player_text"], r.get("kind")) for r in listing]

    there = await api("priya", "GET", f"/api/sessions/{w.played.id}/revealed")
    assert there.status_code == 200 and true_name not in there.text
    assert [title for title, _, _ in shown(there.json())] == [party_name]
    assert await _ok(await api("priya", "GET", f"{old_base}/handouts")) == []

    content, _, data = await _export(api, w)
    key = _bin_key(data, true_name)
    sessions = {s["title"]: s["key"] for s in data["sessions"]}
    [reveal] = data["shelf"]["reveals"]
    assert (reveal["lore_key"], reveal["session_key"]) == (
        key,
        sessions[w.played.title],
    )
    assert reveal["title"] == party_name and reveal["taken_back"] is False

    new_id = await _import(api, content)
    await _join(db, w, new_id, "priya")
    base = f"/api/campaigns/{new_id}"
    played = next(
        s for s in await _rows(db, Session, new_id) if s.title == w.played.title
    )
    [new_ring] = [e for e in await _rows(db, LoreEntry, new_id) if e.title == true_name]
    assert new_ring.deleted_at is not None

    here = await api("priya", "GET", f"/api/sessions/{played.id}/revealed")
    assert here.status_code == 200 and true_name not in here.text
    assert shown(here.json()) == shown(there.json())
    # It opens nothing, and it is not among her handouts, until a GM restores
    # the page.
    assert await _ok(await api("priya", "GET", f"{base}/handouts")) == []
    assert (await api("priya", "GET", f"{base}/lore/{new_ring.id}")).status_code == 404


# ── The new campaign ─────────────────────────────────────────────────────────


class _Inserts:
    """Every wiki page row as it is INSERTed, and every later change to its
    ``deleted_at``: what "never live" means below the API."""

    def __init__(self) -> None:
        self.inserted: list[tuple[str, object]] = []
        self.restamped: list[str] = []

    def _insert(self, mapper, connection, target) -> None:
        self.inserted.append((target.title, target.deleted_at))

    def _update(self, mapper, connection, target) -> None:
        from sqlalchemy import inspect as sa_inspect

        if sa_inspect(target).attrs.deleted_at.history.has_changes():
            self.restamped.append(target.title)

    def __enter__(self) -> "_Inserts":
        event.listen(LoreEntry, "before_insert", self._insert)
        event.listen(LoreEntry, "before_update", self._update)
        return self

    def __exit__(self, *exc) -> None:
        event.remove(LoreEntry, "before_insert", self._insert)
        event.remove(LoreEntry, "before_update", self._update)


def _player_urls(base: str, campaign_id, pages, sessions, thread_id, binned) -> list:
    """Every route a player can read a page, or of a page, through."""
    return [
        f"{base}/lore",
        f"{base}/lore/quests",
        f"{base}/lore/relationships",
        f"{base}/lore/by-name/{TITLE}",
        f"{base}/lore/by-name/{ALIAS}",
        f"{base}/lore/by-name/{NAME_TARGET}",
        f"{base}/wiki/recent",
        f"{base}/timeline",
        f"{base}/search?q=burnt+chart",
        f"{base}/search?q=crimson",
        f"{base}/search?q=Cinderchart",
        f"{base}/search-all?q=burnt+chart",
        f"{base}/handouts",
        f"{base}/loot",
        f"{base}/xp",
        f"{base}/gold",
        f"{base}/milestones",
        f"{base}/npcs",
        f"{base}/members",
        f"/api/campaigns/{campaign_id}/discussions",
        f"/api/campaigns/{campaign_id}/safety",
        f"/api/discussions/{thread_id}",
        *(f"{base}/lore/{e.id}" for e in pages),
        *(f"{base}/lore/relationships?entry_id={e.id}" for e in pages),
        *(f"/api/sessions/{s.id}" for s in sessions),
        *(f"/api/sessions/{s.id}/revealed" for s in sessions),
        # The binned page itself, by its id, through every door a page has.
        *(
            f"{base}/lore/{binned.id}{door}"
            for door in (
                "",
                "/image",
                "/versions",
                "/owners",
                "/sections/0",
                "/notes",
                "/attachments",
                "/reveals",
                "/quest",
                "/draft",
                "/custody",
            )
        ),
    ]


async def _walk_as_a_player(api, urls: list, binned_id) -> None:
    answered = 0
    for url in urls:
        response = await api("priya", "GET", url)
        assert response.status_code < 500, (url, response.text)
        answered += response.status_code == 200
        if f"/lore/{binned_id}" in url:
            assert response.status_code in (403, 404), (url, response.status_code)
        for words in FORBIDDEN:
            assert words not in response.text, (url, words)
    # The walk means something only if the routes answered.
    assert answered >= 15, answered


def _as_read(article: dict) -> dict:
    """A page as one reader reads it (``GET /lore/{id}``), without what
    differs between any two campaigns: ids, times and who made it."""
    page = article["entry"]
    return {
        "relationships": sorted(
            (r["from_entry_title"], r["relation_label"], r["to_entry_title"])
            for r in article["relationships"]
        ),
        "sessions": sorted(s["title"] for s in article["sessions"]),
        "mentioned_in": [m["title"] for m in article["mentioned_in"]],
        "links": [(link["title"], link["state"]) for link in article["links"]],
        "title": page["title"],
        "entry_type": page["entry_type"],
        "body": page["body"],
        "text": page["text"],
        "summary": page["summary"],
        "audience": (page["audience"] or {}).get("kind"),
        "aliases": sorted(a["alias"] for a in page["aliases"]),
        "facts": [(f["label"], f["value"]) for f in page["sidebar_fields"]],
        "timeline": [t["title"] for t in page["timeline_events"]],
        "stats": page["stats"],
        "has_picture": bool(page["image_url"]),
        "sections": [s.get("title") for s in page["sections"]],
    }


async def test_a_binned_page_comes_back_in_the_bin_and_restore_brings_it_back_whole(
    api, world, db, media_root, tiny_png_bytes
):
    seeded = await _seed(api, world, db, tiny_png_bytes)
    old = seeded["page"]
    old_base = f"/api/campaigns/{world.campaign.id}"
    content, _, _ = await _export(api, world)

    with _Inserts() as rows:
        new_id = await _import(api, content)
    await _join(db, world, new_id, "priya")
    base = f"/api/campaigns/{new_id}"

    # ── Never live: binned in the INSERT, and never stamped afterwards ────
    at_insert = dict(rows.inserted)
    assert set(at_insert) == LIVE_TITLES | {TITLE, TORN}
    assert at_insert[TITLE] == old.deleted_at
    assert at_insert[TORN] == world.trashed_article.deleted_at
    assert all(at_insert[title] is None for title in LIVE_TITLES)
    assert rows.restamped == []

    # ── The rows: the page is in the bin, with the time it went in ────────
    pages = await _rows(db, LoreEntry, new_id)
    live = [e for e in pages if e.deleted_at is None]
    assert {e.title for e in live} == LIVE_TITLES
    assert {e.title for e in pages if e.deleted_at is not None} == {TITLE, TORN}
    chart = next(e for e in pages if e.title == TITLE)
    ledger = next(e for e in pages if e.title.endswith("Ledger"))
    linker = next(e for e in pages if e.title == LINKER)
    assert chart.deleted_at == old.deleted_at
    # Nobody the file names has an account here, so nobody binned it.
    assert chart.deleted_by_id is None
    assert chart.audience_kind == "table" and chart.proposed_by_bot is False
    assert GM_BLOCK in chart.body and chart.summary == SUMMARY

    # What hangs off it came with it.
    assert [
        a.alias
        for a in (
            await db.scalars(
                select(LoreEntryAlias).where(LoreEntryAlias.lore_entry_id == chart.id)
            )
        ).all()
    ] == [ALIAS]
    assert [
        a.session_id
        for a in (
            await db.scalars(
                select(LoreSessionAppearance).where(
                    LoreSessionAppearance.lore_entry_id == chart.id
                )
            )
        ).all()
    ] != []
    assert image_service.get_entry_image_path(new_id, chart.id) is not None
    assert sorted(
        (r.from_entry_id, r.relation_label, r.to_entry_id)
        for r in await _rows(db, LoreRelationship, new_id)
    ) == sorted([(chart.id, LABEL_OUT, ledger.id), (ledger.id, LABEL_IN, chart.id)])
    assert [
        (t.name, t.lore_entry_id) for t in await _rows(db, LoreNameTarget, new_id)
    ] == [(NAME_TARGET, chart.id)]
    stub = next(
        s for s in await _rows(db, UnlinkedMember, new_id) if s.display_name == "Priya"
    )
    # Still Ossian's page, as it is in the old campaign; his name is his own.
    assert stub.character_lore_entry_id == chart.id
    assert stub.character_name == "Ossian Vale"
    assert [
        o.unlinked_member_id
        for o in (
            await db.scalars(
                select(UnlinkedLoreEntryOwner).where(
                    UnlinkedLoreEntryOwner.lore_entry_id == chart.id
                )
            )
        ).all()
    ] == [stub.id]
    # A live page's pointer at it is kept, for when it comes back.
    assert [f["related_entry_id"] for f in ledger.sidebar_fields] == [str(chart.id)]
    assert [e["related_entry_id"] for e in ledger.timeline_events] == [str(chart.id)]

    # Links, as binning leaves them (``lore_service.delete_lore_entry``): a
    # link to its name finds no page, and its own links stay on record.
    assert await _link_targets(db, seeded["linker"].id) == [None]
    assert await _link_targets(db, linker.id) == [None]
    assert await _link_targets(db, old.id) == [world.article.id]
    assert await _link_targets(db, chart.id) == [ledger.id]

    # The shelf, the sheet and what was shown.
    sessions = await _rows(db, Session, new_id)
    session_ids = [s.id for s in sessions]
    cards = (
        await db.scalars(select(ShelfCard).where(ShelfCard.session_id.in_(session_ids)))
    ).all()
    assert sorted((c.card_kind, c.lore_entry_id == chart.id) for c in cards) == [
        ("lore", True),
        ("lore", True),
        ("note", False),
    ]
    assert [p.lore_entry_id for p in await _rows(db, ShelfPin, new_id)] == [chart.id]
    assert [i.lore_entry_id for i in await _rows(db, PrepItem, new_id)] == [chart.id]
    [reveal] = (
        await db.scalars(
            select(ShelfReveal).where(ShelfReveal.lore_entry_id == chart.id)
        )
    ).all()
    assert (reveal.audience_kind, reveal.revoked_at) == ("table", None)
    [thread] = await _rows(db, DiscussionThread, new_id)
    assert (thread.title, thread.lore_entry_id) == (TALK, chart.id)
    posts = (
        await db.scalars(
            select(DiscussionPost)
            .where(DiscussionPost.thread_id == thread.id)
            .order_by(DiscussionPost.created_at)
        )
    ).all()
    assert [(p.body, p.canon_lore_entry_id) for p in posts] == [
        ("Anyone?", None),
        (TALK_ANSWER, chart.id),
        (HIDDEN, None),
    ]

    # The other bins brought nothing (#990).
    assert await _rows(db, CampaignArc, new_id) == []
    assert await _rows(db, Scene, new_id) == []
    assert [r.text for r in await _rows(db, SafetyEntry, new_id)] == [
        "Harm to children"
    ]
    assert [x.name for x in await _rows(db, LootEntry, new_id)] == [
        "A coil of tarred rope"
    ]
    assert await _rows(db, XpAward, new_id) == []
    assert await _rows(db, GoldLedgerEntry, new_id) == []

    # ── A player reads nothing of it, in the new campaign or the old ──────
    old_pages = [
        e
        for e in await _rows(db, LoreEntry, world.campaign.id)
        if e.deleted_at is None and not e.proposed_by_bot
    ]
    old_sessions = await _rows(db, Session, world.campaign.id)
    await _walk_as_a_player(
        api,
        _player_urls(
            old_base,
            world.campaign.id,
            old_pages,
            old_sessions,
            seeded["talk"]["id"],
            old,
        ),
        old.id,
    )
    await _walk_as_a_player(
        api, _player_urls(base, new_id, live, sessions, thread.id, chart), chart.id
    )
    # The thread is the table's, as it was, and about nothing, as it reads
    # there while its page is in the bin.
    for thread_id in (seeded["talk"]["id"], thread.id):
        talk = await _ok(await api("priya", "GET", f"/api/discussions/{thread_id}"))
        assert talk["about"] is None
        assert [p["body"] for p in talk["posts"]] == ["Anyone?", TALK_ANSWER, None]
        assert all(p["canon"] is None for p in talk["posts"])
    # Nothing is shown to her: a reveal of a binned page opens nothing.
    assert await _ok(await api("priya", "GET", f"{base}/handouts")) == []
    assert await _ok(await api("priya", "GET", f"{old_base}/handouts")) == []
    # The bin is a GM's to read.
    assert (await api("priya", "GET", f"{base}/lore-trash")).status_code == 403
    assert (
        await api("priya", "POST", f"{base}/lore/{chart.id}/restore")
    ).status_code == 403

    # ── A GM sees it in the bin, with the days it had left ────────────────
    for url in (
        f"{base}/lore",
        f"{base}/lore-trash",
        f"{base}/lore/name-targets",
        f"{base}/lore/proposals",
        f"{base}/lore/relationships",
        f"{base}/wiki/health",
        f"{base}/wiki/recent",
        f"{base}/timeline",
        f"{base}/unlinked-members",
        f"{base}/planning/arcs",
        f"{base}/scenes",
        f"{base}/prep/later",
        *(f"/api/sessions/{s.id}/shelf" for s in sessions),
        *(f"/api/sessions/{s.id}/prep" for s in sessions),
    ):
        response = await api("dana", "GET", url)
        assert response.status_code == 200, (url, response.text)
    # To a GM too it is not a page until it is restored.
    assert (await api("dana", "GET", f"{base}/lore/{chart.id}")).status_code == 404
    assert TITLE not in (await api("dana", "GET", f"{base}/lore")).text

    def binned(listing: list) -> list:
        return sorted(
            (e["title"], e["entry_type"], e["deleted_at"], e["purge_at"])
            for e in listing
        )

    there = await _ok(await api("dana", "GET", f"{old_base}/lore-trash"))
    here = await _ok(await api("dana", "GET", f"{base}/lore-trash"))
    assert binned(here) == binned(there)
    assert {e["title"] for e in here} == {TITLE, TORN}
    in_bin = next(e for e in here if e["title"] == TITLE)
    assert in_bin["id"] == str(chart.id)
    assert in_bin["deleted_at"] == old.deleted_at.isoformat()

    # ── Restore, in both: the same page comes back ────────────────────────
    await _ok(await api("dana", "POST", f"{base}/lore/{chart.id}/restore"))
    await _ok(await api("dana", "POST", f"{old_base}/lore/{old.id}/restore"))
    for who in ("priya", "dana"):
        was = await _ok(await api(who, "GET", f"{old_base}/lore/{old.id}"))
        now = await _ok(await api(who, "GET", f"{base}/lore/{chart.id}"))
        assert _as_read(now) == _as_read(was), who
        read = _as_read(now)
        assert BODY in read["text"] and SECTION in read["text"]
        assert "Soundings" in read["sections"]
        assert (GM_BLOCK in read["text"]) == (who == "dana")
        assert read["aliases"] == [ALIAS] and read["has_picture"]
        assert read["facts"] == [("Hand", FACT)] and read["timeline"] == [TIMELINE]
        assert read["stats"]["values"] == {"note": FACT}
        # The Ledger's "See also" fact points here by id, and it has no audience
        # of its own, so everyone who reads the Ledger reads it (#1328).
        assert read["mentioned_in"] == [LINKER, "The Tidewatch Ledger"]
        assert read["links"] == [("The Tidewatch Ledger", "page")]
        assert read["sessions"] == [world.played.title]
        assert [label for _, label, _ in read["relationships"]] == sorted(
            [LABEL_IN, LABEL_OUT]
        )
    left = await _ok(await api("dana", "GET", f"{base}/lore-trash"))
    assert {e["title"] for e in left} == {TORN}
    # Its names find it again, and so does the link that was a link to nothing.
    for name in (TITLE, ALIAS, NAME_TARGET):
        found = await _ok(await api("priya", "GET", f"{base}/lore/by-name/{name}"))
        assert [p["id"] for p in found["pages"]] == [str(chart.id)], name
    assert await _link_targets(db, linker.id) == [chart.id]
    assert await _link_targets(db, seeded["linker"].id) == [old.id]
    # Its relationships read again, from either end.
    for page_id in (chart.id, ledger.id):
        rels = await _ok(
            await api("priya", "GET", f"{base}/lore/relationships?entry_id={page_id}")
        )
        assert sorted(r["relation_label"] for r in rels) == sorted(
            [LABEL_OUT, LABEL_IN]
        )
    # The thread is about its page again, and its answer is canon in it.
    for thread_id, page_id in ((seeded["talk"]["id"], old.id), (thread.id, chart.id)):
        talk = await _ok(await api("priya", "GET", f"/api/discussions/{thread_id}"))
        assert talk["about"]["id"] == str(page_id)
        assert talk["posts"][1]["canon"] is not None
    # What was shown is shown again, to the same reader.
    shown_there = await _ok(await api("priya", "GET", f"{old_base}/handouts"))
    shown_here = await _ok(await api("priya", "GET", f"{base}/handouts"))
    assert [[h["lore_entry_id"] for h in g["handouts"]] for g in shown_here] == [
        [str(chart.id)]
    ]
    assert [[h["lore_entry_id"] for h in g["handouts"]] for g in shown_there] == [
        [str(old.id)]
    ]


def _timed_bin_file(*ages_in_days: int) -> dict:
    """A hand-made file whose bin holds one page per age, each binned that
    many days ago. Titles are ``"Page <age>"``."""
    now = datetime.now(timezone.utc)
    file = _bin_file()
    file["lore_entries"][0]["body"] = "For the table."
    file["lore_entries"][0]["sidebar_fields"] = []
    file["lore_relationships"] = []
    file["wiki"] = {"name_targets": []}
    file["wiki_bin"]["pages"] = [
        {
            "key": str(i + 1),
            "entry_type": "document",
            "title": f"Page {age}",
            "body": "Nothing much.",
            "audience": {"kind": "table"},
            "deleted_at": (now - timedelta(days=age)).isoformat(),
        }
        for i, age in enumerate(ages_in_days)
    ]
    return file


async def _imported_bin(api, db, file: dict) -> tuple[uuid.UUID, dict]:
    new_id = await _import(api, _zip(file))
    rows = {e.title: e for e in await _rows(db, LoreEntry, new_id)}
    return new_id, rows


async def test_a_page_past_the_bins_days_gets_a_week_from_the_import(
    api, world, db, same_task_session
):
    """The bin's clock is not started again by a move, with one mercy
    (#1055, D270): a page whose time is already up gets seven days from the
    import; a page with any time left, even one day, keeps its day. The bin's
    list shows the date the purge will use, and the purge keeps to it."""
    day = timedelta(days=1)
    # The bin's default is 30 days: 200 is long overdue, 10 has 20 left, 29 has 1.
    file = _timed_bin_file(200, 10, 29)
    stamps = {
        p["title"]: datetime.fromisoformat(p["deleted_at"])
        for p in file["wiki_bin"]["pages"]
    }
    before = datetime.now(timezone.utc)
    new_id, rows = await _imported_bin(api, db, file)
    after = datetime.now(timezone.utc)
    base = f"/api/campaigns/{new_id}"
    here = {
        e["title"]: e for e in await _ok(await api("dana", "GET", f"{base}/lore-trash"))
    }
    assert set(here) == {"Page 200", "Page 10", "Page 29"}

    def at(title, key):
        return datetime.fromisoformat(here[title][key])

    # The overdue page: a week from the import, on the list and on the row,
    # and its stamp is not in the future.
    assert before + 7 * day <= at("Page 200", "purge_at") <= after + 7 * day
    assert at("Page 200", "deleted_at") <= after
    assert rows["Page 200"].deleted_at == at("Page 200", "deleted_at")
    # The others keep their own day, to the second.
    for title in ("Page 10", "Page 29"):
        assert at(title, "deleted_at") == stamps[title]
        assert rows[title].deleted_at == stamps[title]
    assert at("Page 10", "purge_at") == stamps["Page 10"] + 30 * day
    assert at("Page 29", "purge_at") == stamps["Page 29"] + 30 * day

    # A sweep straight after the import takes nothing.
    assert (await _purge_trashed_lore_entries_async())["purged"] == 0

    # Seven days (and a minute) on, the overdue page is due, and so is the
    # 1-day one, as it always was; the 20-day page is not.
    for row in await _rows(db, LoreEntry, new_id):
        if row.deleted_at is not None:
            row.deleted_at -= 7 * day + timedelta(minutes=1)
    await db.flush()
    assert (await _purge_trashed_lore_entries_async())["purged"] == 2
    left = {
        e["title"] for e in await _ok(await api("dana", "GET", f"{base}/lore-trash"))
    }
    assert left == {"Page 10"}
    for url in (f"{base}/lore", f"{base}/lore/relationships", f"{base}/wiki/health"):
        assert (await api("dana", "GET", url)).status_code == 200, url


async def test_a_page_whose_time_is_up_gets_the_week_and_one_minute_short_does_not(
    api, world, db, same_task_session
):
    """The purge's own boundary: ``deleted_at + days <= now`` is due, so it is
    overdue here; a minute short of it is not."""
    day = timedelta(days=1)
    file = _timed_bin_file(30)
    file["wiki_bin"]["pages"].append(
        {
            **file["wiki_bin"]["pages"][0],
            "key": "9",
            "title": "A minute short",
            "deleted_at": (
                datetime.now(timezone.utc) - 30 * day + timedelta(minutes=1)
            ).isoformat(),
        }
    )
    short = file["wiki_bin"]["pages"][1]["deleted_at"]
    _, rows = await _imported_bin(api, db, file)
    assert rows["Page 30"].deleted_at > datetime.now(timezone.utc) - 30 * day
    assert rows["A minute short"].deleted_at == datetime.fromisoformat(short)


async def test_an_extended_page_exported_again_is_not_extended_twice(
    api, world, db, same_task_session
):
    """Round trip: the extended page's stamp is in the past and is written to
    the next file as it stands. Imported again at once it has about a week
    left and is left alone, and no stamp is ever in the future."""
    first_id, first_rows = await _imported_bin(api, db, _timed_bin_file(200, 10))
    first = first_rows["Page 200"].deleted_at
    assert first <= datetime.now(timezone.utc)

    # Export the new campaign itself, as its GM would, and import that.
    response = await api("dana", "GET", f"/api/campaigns/{first_id}/export")
    assert response.status_code == 200, response.text
    data = json.loads(zipfile.ZipFile(io.BytesIO(response.content)).read("data.json"))
    _, second_rows = await _imported_bin(api, db, data)
    assert second_rows["Page 200"].deleted_at == first
    assert second_rows["Page 10"].deleted_at == first_rows["Page 10"].deleted_at
    now = datetime.now(timezone.utc)
    assert all(e.deleted_at <= now for e in second_rows.values() if e.deleted_at)


# ── A failed import ──────────────────────────────────────────────────────────


def _bin_file(**extra) -> dict:
    """A hand-made schema 16 file: one live page, and pages for the bin."""
    return {
        "schema_version": "16",
        "campaign": {"name": "The Tuesday Tide, moved"},
        "members": [{"key": "0", "display_name": "Wren", "role": "player"}],
        "sessions": [{"key": "0", "title": "The first night", "status": "completed"}],
        "milestones": [],
        "npcs": [],
        "lore_entries": [
            {
                "key": "0",
                "entry_type": "document",
                "title": "The sealed writ",
                "body": f"For the table. See [[{TITLE}]].",
                "audience": {"kind": "table"},
                "sidebar_fields": [
                    {"label": "See", "value": "Another paper", "related_entry_key": "1"}
                ],
            },
        ],
        "wiki_bin": {
            "audience": {"kind": "gm"},
            "pages": [
                {
                    "key": "1",
                    "entry_type": "document",
                    "title": TITLE,
                    "body": BODY,
                    "audience": {"kind": "table"},
                    "deleted_at": RECENTLY_ISO,
                    "aliases": [{"alias": ALIAS}],
                    "session_appearances": ["0"],
                }
            ],
        },
        "lore_relationships": [
            {"from_key": "0", "to_key": "1", "relation_label": LABEL_IN}
        ],
        "wiki": {"name_targets": [{"name": NAME_TARGET, "entry_key": "1"}]},
        **extra,
    }


async def test_a_failed_import_leaves_no_page_live_or_binned(api, world, db):
    """The import is one transaction. This file fails after its pages are
    written (an NPC with no key), so at the moment it fails the binned page's
    row exists: it is in the bin already, and then it is not there at all."""
    content = _zip(_bin_file(npcs=[{"name": "An NPC with no key"}]))
    before = set((await db.scalars(select(Campaign.id))).all())

    # The transaction as it stands when the import gives up.
    with _Inserts() as rows:
        async with db.begin_nested() as attempt:
            with pytest.raises(import_service.ImportError):
                await import_service.import_campaign(
                    Archive.from_bytes(content), world.users["dana"], db
                )
            written = (
                await db.scalars(select(LoreEntry).where(LoreEntry.title == TITLE))
            ).all()
            assert [e.deleted_at is not None for e in written] == [True]
            await attempt.rollback()
    assert dict(rows.inserted)[TITLE] is not None and rows.restamped == []

    # And through the route. ``get_db`` commits when the route returns and
    # rolls back when it raises; a savepoint stands for its transaction here.
    async def _get_db():
        attempt = await db.begin_nested()
        try:
            yield db
            await attempt.commit()
        except Exception:
            await attempt.rollback()
            raise
        finally:
            if attempt.is_active:
                await attempt.rollback()

    from app.database import get_db
    from app.main import app

    app.dependency_overrides[get_db] = _get_db
    response = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={"file": ("export.zip", content, "application/zip")},
        )
    )
    assert response.status_code == 422, response.text
    assert set((await db.scalars(select(Campaign.id))).all()) == before
    for title in (TITLE, "The sealed writ"):
        assert (
            await db.scalars(select(LoreEntry).where(LoreEntry.title == title))
        ).all() == []


# ── A hand-made file for the bin ─────────────────────────────────────────────


async def test_a_page_in_a_files_wiki_bin_is_binned_whatever_its_time_says(
    api, world, db
):
    """Being in ``wiki_bin`` is what bins a page. A time nobody can read, no
    time at all, and a time that has not come yet all mean "now": never live,
    and never longer in the bin than the bin gives."""
    stamp = RECENTLY_ISO
    page = _bin_file()["wiki_bin"]["pages"][0]
    data = _bin_file()
    data["wiki_bin"]["pages"] = [
        page,
        {**page, "key": "2", "title": "No time at all", "deleted_at": None},
        {**page, "key": "3", "title": "Not a time", "deleted_at": "yes"},
        {
            **page,
            "key": "4",
            "title": "Next year",
            "deleted_at": "2099-01-01T00:00:00Z",
        },
        {
            **page,
            "key": "5",
            "title": "No time zone",
            "deleted_at": RECENTLY.replace(tzinfo=None).isoformat(),
        },
        # A key a live page has: the live page keeps it, and this is binned.
        # Its owner is its own, though the live page names the same member.
        {
            **page,
            "key": "0",
            "title": "A claim on a live page's key",
            "owners": [{"member_key": "0", "owner_role": "secondary"}],
        },
        "not a page",
    ]
    # Listed twice on the live page: its owner once, in the first role given.
    data["lore_entries"][0]["owners"] = [
        {"member_key": "0", "owner_role": "primary"},
        {"member_key": "0", "owner_role": "secondary"},
    ]
    # Marked deleted, but not in the bin's section: skipped, as it always was.
    data["lore_entries"].append(
        {
            "key": "9",
            "entry_type": "document",
            "title": "Marked, and in the wrong list",
            "body": BODY,
            "deleted_at": stamp,
        }
    )
    started = datetime.now(timezone.utc)
    new_id = await _import(api, _zip(data))
    await _join(db, world, new_id, "priya")
    base = f"/api/campaigns/{new_id}"

    pages = {e.title: e for e in await _rows(db, LoreEntry, new_id)}
    assert set(pages) == {
        "The sealed writ",
        TITLE,
        "No time at all",
        "Not a time",
        "Next year",
        "No time zone",
        "A claim on a live page's key",
    }
    assert [t for t, e in pages.items() if e.deleted_at is None] == ["The sealed writ"]
    assert pages[TITLE].deleted_at == datetime.fromisoformat(stamp)
    assert pages["No time zone"].deleted_at == datetime.fromisoformat(stamp)
    for title in ("No time at all", "Not a time", "Next year"):
        at = pages[title].deleted_at
        assert started <= at <= datetime.now(timezone.utc), title
    # The live page's pointer and relationship name the page the key meant.
    writ = pages["The sealed writ"]
    assert [f["related_entry_id"] for f in writ.sidebar_fields] == [
        str(pages[TITLE].id)
    ]
    [rel] = await _rows(db, LoreRelationship, new_id)
    assert (rel.from_entry_id, rel.to_entry_id) == (writ.id, pages[TITLE].id)
    # Its link to the binned page's title is a link to nothing.
    assert await _link_targets(db, writ.id) == [None]
    # Each page's owner is the one written on it, whichever page the key names.
    [wren] = await _rows(db, UnlinkedMember, new_id)
    owners = (
        await db.scalars(
            select(UnlinkedLoreEntryOwner).where(
                UnlinkedLoreEntryOwner.unlinked_member_id == wren.id
            )
        )
    ).all()
    assert sorted((o.lore_entry_id, o.owner_role.value) for o in owners) == sorted(
        [
            (writ.id, "primary"),
            (pages["A claim on a live page's key"].id, "secondary"),
        ]
    )

    listed = await _ok(await api("priya", "GET", f"{base}/lore"))
    assert [e["title"] for e in listed] == ["The sealed writ"]
    for url in (
        f"{base}/lore/by-name/{TITLE}",
        f"{base}/lore/by-name/{ALIAS}",
        f"{base}/lore/by-name/{NAME_TARGET}",
        f"{base}/lore/relationships",
        f"{base}/search?q=crimson",
        f"{base}/timeline",
        f"{base}/wiki/recent",
        f"{base}/lore/{writ.id}",
    ):
        response = await api("priya", "GET", url)
        assert response.status_code in (200, 404), (url, response.text)
        for words in (BODY, ALIAS, LABEL_IN, "No time", "Not a time", "Next year"):
            assert words not in response.text, (url, words)
    assert len(await _ok(await api("dana", "GET", f"{base}/lore-trash"))) == 6


async def test_a_binned_unidentified_item_keeps_its_true_name_from_the_players(
    api, world, db, media_root
):
    """An item the party has not named (IS-122) that is in the bin travels
    like any binned page, and its true name reaches nobody new on the way:
    it is unidentified in the bin, it lends its title to no character, and
    it is still unidentified when a GM restores it."""
    true_name, party_name = "The Drowned King's signet", "A ring of green brass"
    ring = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.artifact,
        title=true_name,
        player_title=party_name,
        body="It is cold to the touch.",
        audience_kind="table",
        created_by=world.id("dana"),
    )
    db.add(ring)
    await db.flush()
    # Somebody's character page, in a file that gives the character no name:
    # the import names such a character after its page, when the page is live.
    world.characters["Ossian Vale"].lore_entry_id = ring.id
    await db.flush()
    old_base = f"/api/campaigns/{world.campaign.id}"
    assert (
        await api("dana", "DELETE", f"{old_base}/lore/{ring.id}")
    ).status_code == 204

    content, archive, data = await _export(api, world)
    for name in archive.namelist():
        if name != "data.json":
            assert true_name not in archive.read(name).decode("utf-8", "replace"), name
    page = next(p for p in data["wiki_bin"]["pages"] if p["title"] == true_name)
    assert page["player_title"] == party_name and page["identified_at"] is None
    for member in data["members"]:
        member["character_name"] = None
        member.pop("characters", None)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data.json", json.dumps(data))

    new_id = await _import(api, buf.getvalue())
    await _join(db, world, new_id, "priya")
    base = f"/api/campaigns/{new_id}"
    [new_ring] = [e for e in await _rows(db, LoreEntry, new_id) if e.title == true_name]
    assert new_ring.deleted_at is not None
    assert (new_ring.player_title, new_ring.identified_at) == (party_name, None)
    stub = next(
        s for s in await _rows(db, UnlinkedMember, new_id) if s.display_name == "Priya"
    )
    assert stub.character_lore_entry_id == new_ring.id
    assert stub.character_name is None

    await _ok(await api("dana", "POST", f"{base}/lore/{new_ring.id}/restore"))
    for url in (
        f"{base}/lore",
        f"{base}/lore/{new_ring.id}",
        f"{base}/lore/by-name/{true_name}",
        f"{base}/search?q=signet",
        f"{base}/wiki/recent",
        f"{base}/members",
    ):
        response = await api("priya", "GET", url)
        assert response.status_code in (200, 404), (url, response.text)
        assert true_name not in response.text, url
    read = await _ok(await api("priya", "GET", f"{base}/lore/{new_ring.id}"))
    assert read["entry"]["title"] == party_name and read["entry"]["unidentified"]


def test_the_bins_time_is_never_none_and_never_in_the_future():
    """None is "live", so the reader of a binned page's time never answers
    it, whatever the file says."""
    now = datetime(2026, 10, 1, 12, tzinfo=timezone.utc)
    then = datetime(2026, 9, 30, 10, tzinfo=timezone.utc)
    for written in (
        "2026-09-30T10:00:00+00:00",
        "2026-09-30T10:00:00Z",
        "2026-09-30T10:00:00",
        "2026-09-30T12:00:00+02:00",
    ):
        assert archive_bin.binned_time({"deleted_at": written}, now) == then
    for unreadable in (None, "", "yes", True, 5, {}, "2099-01-01T00:00:00+00:00"):
        assert archive_bin.binned_time({"deleted_at": unreadable}, now) == now
    assert archive_bin.binned_time({}, now) == now
    # A time no bin is old enough for, and one that is not a moment in UTC
    # at all (turning it into one overflows): "now", not an error.
    for absurd in (
        "0001-01-01T00:00:00+14:00",
        "9999-12-31T23:59:59-14:00",
        "0001-01-01T00:00:00",
        "1999-12-31T23:59:59+00:00",
    ):
        assert archive_bin.binned_time({"deleted_at": absurd}, now) == now
    first = archive_bin.EARLIEST_BINNED
    assert archive_bin.binned_time({"deleted_at": first.isoformat()}, now) == first

    assert archive_bin.binned_pages(
        {"wiki_bin": {"pages": [{"key": "1"}, "not a page", None]}}
    ) == [{"key": "1"}]
    for odd in ({}, {"wiki_bin": None}, {"wiki_bin": []}, {"wiki_bin": {"pages": {}}}):
        assert archive_bin.binned_pages(odd) == []
    assert archive_bin.binned_pages(None) == []


async def test_an_older_file_has_no_bin_and_imports_as_it_always_did(api, world, db):
    """Schema 15 said "nothing in the bin is in the file". A file that claims
    15 and carries a ``wiki_bin`` all the same gets no page out of it, live or
    binned."""
    new_id = await _import(api, _zip(_bin_file(schema_version="15")))
    pages = await _rows(db, LoreEntry, new_id)
    assert [(e.title, e.deleted_at) for e in pages] == [("The sealed writ", None)]
    assert [f["related_entry_id"] for f in pages[0].sidebar_fields] == [None]
    assert await _rows(db, LoreRelationship, new_id) == []
    assert await _rows(db, LoreNameTarget, new_id) == []
    assert (
        await _ok(await api("dana", "GET", f"/api/campaigns/{new_id}/lore-trash")) == []
    )


async def test_a_newer_file_is_refused_and_says_what_to_do(api, world, db):
    newest = max(int(v) for v in import_service.SUPPORTED_SCHEMA_VERSIONS)
    assert str(newest) == campaigns_router.EXPORT_SCHEMA_VERSION
    response = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={
                "file": (
                    "export.zip",
                    _zip(_bin_file(schema_version=str(newest + 1))),
                    "application/zip",
                )
            },
        )
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert f"version {newest + 1}" in detail and f"up to version {newest}" in detail
    assert "Update this Quest Board" in detail
    # Anything else that is not a version this one reads: a word, a digit
    # that is not a number ("²" is one to ``str.isdigit``), digits of another
    # script, nothing at all.
    # Asked of the import itself (the route allows five a minute); the route
    # turns its ``ImportError`` into the 422 above, and anything else is a 500.
    for odd in ("one", "²", "١٧", "", "16.5", None, 0):
        with pytest.raises(import_service.ImportError) as refused:
            await import_service.import_campaign(
                Archive.from_bytes(_zip(_bin_file(schema_version=odd))),
                world.users["dana"],
                db,
            )
        assert f"Supported versions: 2 to {newest}" in str(refused.value), odd
    response = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={
                "file": (
                    "export.zip",
                    _zip(_bin_file(schema_version="²")),
                    "application/zip",
                )
            },
        )
    )
    assert response.status_code == 422, response.text
    assert f"Supported versions: 2 to {newest}" in response.json()["detail"]


@pytest.mark.parametrize(
    "lore_entries",
    [
        ["x"],
        [{"key": "0", "entry_type": "document", "title": "A page"}, "x"],
        [None],
        [["key"]],
        {"key": "0", "entry_type": "document", "title": "Not a list"},
        "key",
        5,
    ],
)
async def test_a_page_list_that_is_not_one_is_the_imports_ordinary_refusal(
    api, world, db, lore_entries
):
    """``data.json`` is text anyone can edit: a row that is not an object, or
    a ``lore_entries`` that is not a list, is refused as a row with no key
    is. Never a 500."""
    response = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={
                "file": (
                    "export.zip",
                    _zip(_bin_file(lore_entries=lore_entries)),
                    "application/zip",
                )
            },
        )
    )
    assert response.status_code == 422, response.text
    assert "Missing required field 'key'" in response.json()["detail"]


# ── Pointers between live pages ──────────────────────────────────────────────


def _two_pages(first_key: str, second_key: str) -> dict:
    """A file with two live pages, the first pointing at the second."""
    return {
        "schema_version": "16",
        "campaign": {"name": "The Tuesday Tide, moved"},
        "members": [{"key": "0", "display_name": "Wren", "role": "player"}],
        "sessions": [],
        "milestones": [],
        "npcs": [],
        "lore_entries": [
            {
                "key": first_key,
                "entry_type": "document",
                "title": "The first page",
                "body": "First.",
                "sidebar_fields": [
                    {"label": "See", "value": "Further down", "related_entry_key": "b"}
                ],
                "timeline_events": [{"title": "Filed", "related_entry_key": "b"}],
                "owners": [{"member_key": "0", "owner_role": "primary"}],
            },
            {
                "key": second_key,
                "entry_type": "document",
                "title": "The second page",
                "body": "Second.",
                "sidebar_fields": [
                    {"label": "See", "value": "Further up", "related_entry_key": "a"}
                ],
                "owners": [{"member_key": "0", "owner_role": "secondary"}],
            },
        ],
        "lore_relationships": [
            {"from_key": first_key, "to_key": second_key, "relation_label": "precedes"}
        ],
    }


async def test_a_fact_that_names_a_page_further_down_the_file_keeps_its_pointer(
    api, world, db
):
    """Live to live, and nothing to do with the bin: before #1009 a fact's or
    a timeline row's related page was found only among the pages already
    read, so one further down the file was dropped. Both directions hold."""
    new_id = await _import(api, _zip(_two_pages("a", "b")))
    pages = {e.title: e for e in await _rows(db, LoreEntry, new_id)}
    first, second = pages["The first page"], pages["The second page"]
    assert [f["related_entry_id"] for f in first.sidebar_fields] == [str(second.id)]
    assert [e["related_entry_id"] for e in first.timeline_events] == [str(second.id)]
    assert [f["related_entry_id"] for f in second.sidebar_fields] == [str(first.id)]


async def test_two_live_pages_that_share_a_key_both_come_in(api, world, db):
    """A file made by hand can give two pages one key. Both are written. The
    key names the later one, as it always has, so what names it (a fact, a
    relationship) means the later page; and each page keeps the owner written
    on it, where both used to be put on the later page (one member on both
    was a row twice, and a 500)."""
    new_id = await _import(api, _zip(_two_pages("b", "b")))
    pages = {e.title: e for e in await _rows(db, LoreEntry, new_id)}
    assert set(pages) == {"The first page", "The second page"}
    first, second = pages["The first page"], pages["The second page"]
    assert first.deleted_at is None and second.deleted_at is None
    assert [f["related_entry_id"] for f in first.sidebar_fields] == [str(second.id)]
    # "a" names no page in this file.
    assert [f["related_entry_id"] for f in second.sidebar_fields] == [None]
    [rel] = await _rows(db, LoreRelationship, new_id)
    assert (rel.from_entry_id, rel.to_entry_id) == (second.id, second.id)
    owners = (
        await db.scalars(
            select(UnlinkedLoreEntryOwner).where(
                UnlinkedLoreEntryOwner.lore_entry_id.in_([first.id, second.id])
            )
        )
    ).all()
    assert sorted((o.lore_entry_id, o.owner_role.value) for o in owners) == sorted(
        [(first.id, "primary"), (second.id, "secondary")]
    )
    listed = await _ok(await api("dana", "GET", f"/api/campaigns/{new_id}/lore"))
    assert sorted(e["title"] for e in listed) == ["The first page", "The second page"]


# ── A file that says a row was deleted ───────────────────────────────────────


def _marked(**extra) -> dict:
    """A hand-made file: beside each live row, one that says it was deleted."""
    stamp = "2026-09-30T10:00:00+00:00"
    return {
        "schema_version": "15",
        "campaign": {"name": "The Tuesday Tide, moved"},
        "members": [
            {"key": "0", "display_name": "Wren", "role": "player"},
            {"key": "1", "display_name": "Gone", "role": "player", "deleted": True},
        ],
        "sessions": [
            {"key": "0", "title": "The first night", "status": "completed"},
            {
                "key": "1",
                "title": "A night struck out",
                "status": "completed",
                "deleted_at": stamp,
            },
        ],
        "milestones": [
            {"key": "0", "title": "Landfall"},
            {"key": "1", "title": "A milestone struck out", "deleted_at": stamp},
        ],
        "npcs": [
            {"key": "0", "name": "Pike"},
            {"key": "1", "name": "An NPC struck out", "deleted": True},
        ],
        "lore_entries": [
            {
                "key": "0",
                "entry_type": "document",
                "title": "The sealed writ",
                "body": "For the table.",
                "audience": {"kind": "table"},
                "aliases": [
                    {"alias": "The writ"},
                    {"alias": "An alias struck out", "deleted_at": stamp},
                ],
                "sidebar_fields": [
                    {"label": "See", "value": "Another paper", "related_entry_key": "1"}
                ],
            },
            {
                "key": "1",
                "entry_type": "document",
                "title": TITLE,
                "body": BODY,
                "audience": {"kind": "table"},
                "deleted_at": stamp,
                "aliases": [{"alias": ALIAS}],
                "session_appearances": ["0"],
            },
            {
                "key": "2",
                "entry_type": "document",
                "title": "A page marked another way",
                "body": BODY,
                "audience": {"kind": "table"},
                # Not a time: it still says the page was deleted.
                "deleted_at": "yes",
            },
        ],
        "lore_relationships": [
            {"from_key": "0", "to_key": "1", "relation_label": LABEL_IN},
            {
                "from_key": "0",
                "to_key": "0",
                "relation_label": "A relationship struck out",
                "deleted_at": stamp,
            },
        ],
        "wiki": {"name_targets": [{"name": NAME_TARGET, "entry_key": "1"}]},
        "loot_entries": [
            {"name": "A coil of tarred rope"},
            {"name": LOOT, "deleted_at": stamp},
        ],
        "xp_awards": [{"amount": 50, "note": XP_NOTE, "deleted_at": stamp}],
        "gold_entries": [{"amount": "12", "description": GOLD, "deleted_at": stamp}],
        "table_rules": [
            {"kind": "line", "text": "Harm to children", "sort": 0},
            {"kind": "veil", "text": RULE, "sort": 0, "removed_at": stamp},
        ],
        "discussions": [
            {
                "kind": "discussion",
                "title": THREAD,
                "audience": {"kind": "table"},
                "deleted_at": stamp,
                "posts": [{"author": {"name": "Dana"}, "body": THREAD_BODY}],
            },
            {
                "kind": "question",
                "title": TALK,
                "audience": {"kind": "table"},
                "about": {"lore_key": "1"},
                "answer_post": 2,
                "posts": [
                    {"author": {"name": "Priya"}, "body": "Anyone?"},
                    {
                        "author": {"name": "Tomás"},
                        "body": THREAD_BODY,
                        "deleted_at": stamp,
                    },
                    {
                        "author": {"name": "Dana"},
                        "body": TALK_ANSWER,
                        "canon_lore_key": "1",
                    },
                    # Says when it was hidden, and forgets to say that it is.
                    {
                        "author": {"name": "Tomás"},
                        "body": HIDDEN,
                        "hidden_at": stamp,
                    },
                ],
            },
            {
                "kind": "discussion",
                "title": "A thread whose first post was deleted",
                "audience": {"kind": "table"},
                "posts": [
                    {"author": {"name": "Dana"}, "body": "Gone.", "deleted": True},
                    {"author": {"name": "Priya"}, "body": "A reply to nothing."},
                ],
            },
        ],
        "story_arcs": {
            "arcs": [
                {"title": "The Tidewright's debt"},
                {"title": ARC, "deleted_at": stamp},
            ]
        },
        "prep": {
            "items": [
                {
                    "session_key": "0",
                    "section": "generated",
                    "kind": "note",
                    "snapshot": {"kind": "note", "title": "Remember"},
                },
                {
                    "session_key": "0",
                    "section": "generated",
                    "kind": "note",
                    "snapshot": {"kind": "note", "title": PREP_ITEM},
                    "removed_at": stamp,
                },
            ]
        },
        "shelf": {
            "scenes": [
                {"key": "0", "name": "The coast road"},
                {"key": "1", "name": SCENE, "deleted_at": stamp},
            ],
            "cards": [
                {
                    "key": "0",
                    "session_key": "0",
                    "card_kind": "note",
                    "snapshot": {"kind": "note", "title": "Tide tables"},
                    "scene_key": "1",
                },
                # Taken off its shelf: that is not a deletion, and it comes in.
                {
                    "key": "1",
                    "session_key": "0",
                    "card_kind": "note",
                    "snapshot": {"kind": "note", "title": "Taken off the shelf"},
                    "removed_at": stamp,
                },
                {
                    "key": "2",
                    "session_key": "0",
                    "card_kind": "note",
                    "snapshot": {"kind": "note", "title": "A card struck out"},
                    "deleted_at": stamp,
                },
            ],
            "reveals": [
                # Of the deleted page, to the whole table.
                {"lore_key": "1", "audience": {"kind": "table"}, "title": TITLE},
                {
                    "session_key": "0",
                    "audience": {"kind": "table"},
                    "title": "A reveal struck out",
                    "player_text": "Never shown.",
                    "deleted_at": stamp,
                },
            ],
        },
        **extra,
    }


@pytest.mark.parametrize("schema_version", ["15", "16", "17"])
async def test_a_row_a_file_marks_deleted_is_not_imported_live(
    api, world, db, schema_version
):
    """In an older file, and in one of today's: a mark on a row is not what
    puts a page in the bin (``wiki_bin`` is), so a marked row is skipped."""
    new_id = await _import(api, _zip(_marked(schema_version=schema_version)))
    await _join(db, world, new_id, "priya")
    base = f"/api/campaigns/{new_id}"

    pages = await _rows(db, LoreEntry, new_id)
    assert [(e.title, e.deleted_at) for e in pages] == [("The sealed writ", None)]
    writ = pages[0]
    assert [f["related_entry_id"] for f in writ.sidebar_fields] == [None]
    assert [
        a.alias
        for a in (
            await db.scalars(
                select(LoreEntryAlias).where(LoreEntryAlias.lore_entry_id == writ.id)
            )
        ).all()
    ] == ["The writ"]
    assert await _rows(db, LoreRelationship, new_id) == []
    assert await _rows(db, LoreNameTarget, new_id) == []
    assert [s.title for s in await _rows(db, Session, new_id)] == ["The first night"]
    assert [m.title for m in await _rows(db, Milestone, new_id)] == ["Landfall"]
    assert [n.name for n in await _rows(db, NPC, new_id)] == ["Pike"]
    assert [x.name for x in await _rows(db, LootEntry, new_id)] == [
        "A coil of tarred rope"
    ]
    assert await _rows(db, XpAward, new_id) == []
    assert await _rows(db, GoldLedgerEntry, new_id) == []
    assert [r.text for r in await _rows(db, SafetyEntry, new_id)] == [
        "Harm to children"
    ]
    assert [a.title for a in await _rows(db, CampaignArc, new_id)] == [
        "The Tidewright's debt"
    ]
    assert [s.name for s in await _rows(db, Scene, new_id)] == ["The coast road"]
    assert [i.snapshot["title"] for i in await _rows(db, PrepItem, new_id)] == [
        "Remember"
    ]
    [session] = await _rows(db, Session, new_id)
    cards = (
        await db.scalars(
            select(ShelfCard)
            .where(ShelfCard.session_id == session.id)
            .order_by(ShelfCard.created_at)
        )
    ).all()
    assert sorted(
        (c.snapshot["title"], c.removed_at is not None, c.scene_id) for c in cards
    ) == [("Taken off the shelf", True, None), ("Tide tables", False, None)]
    assert (
        await db.scalars(
            select(ShelfReveal).where(
                (ShelfReveal.session_id == session.id)
                | (ShelfReveal.lore_entry_id == writ.id)
            )
        )
    ).all() == []

    [thread] = await _rows(db, DiscussionThread, new_id)
    assert (thread.title, thread.lore_entry_id) == (TALK, None)
    posts = (
        await db.scalars(
            select(DiscussionPost).where(DiscussionPost.thread_id == thread.id)
        )
    ).all()
    by_body = {p.body: p for p in posts}
    assert set(by_body) == {"Anyone?", TALK_ANSWER, HIDDEN}
    # The answer is still the answer, though a post before it was left out.
    assert thread.answer_post_id == by_body[TALK_ANSWER].id
    assert by_body[TALK_ANSWER].canon_lore_entry_id is None
    assert by_body[HIDDEN].hidden_at is not None

    # A player of the new campaign walks it, and reads none of it.
    for url in (
        f"{base}/lore",
        f"{base}/lore/by-name/{TITLE}",
        f"{base}/lore/by-name/{ALIAS}",
        f"{base}/wiki/recent",
        f"{base}/timeline",
        f"{base}/search?q=burnt+chart",
        f"{base}/handouts",
        f"{base}/loot",
        f"{base}/npcs",
        f"{base}/milestones",
        f"/api/campaigns/{new_id}/discussions",
        f"/api/campaigns/{new_id}/safety",
        f"/api/discussions/{thread.id}",
        f"{base}/lore/{writ.id}",
        f"/api/sessions/{session.id}/revealed",
    ):
        response = await api("priya", "GET", url)
        assert response.status_code < 500, (url, response.text)
        for words in (*FORBIDDEN, "struck out", "marked another way", "Never shown"):
            assert words not in response.text, (url, words)
    read = await _ok(await api("priya", "GET", f"/api/discussions/{thread.id}"))
    assert [p["body"] for p in read["posts"]].count(None) == 1
    assert await _ok(await api("dana", "GET", f"{base}/lore-trash")) == []


# ── The guard ────────────────────────────────────────────────────────────────

#: A column that makes a row "gone, with an undo" (or hidden, or taken back).
SOFT_DELETE_COLUMNS = {
    "deleted_at",
    "removed_at",
    "revoked_at",
    "hidden_at",
    "archived_at",
    "trashed_at",
    "deleted",
    "is_deleted",
    "archived",
    "is_archived",
}


@dataclass(frozen=True)
class Filtered:
    """The export leaves the gone rows out: *predicate* is in *where*'s source."""

    where: object
    predicate: str


@dataclass(frozen=True)
class Travels:
    """The export writes the row with its mark, and the import keeps it."""

    why: str
    mark: str
    where: object


@dataclass(frozen=True)
class NotExported:
    """The export does not read this table at all."""

    why: str


@dataclass(frozen=True)
class IntoTheBin:
    """The export writes the binned rows apart from the live ones, each with
    when it was binned, and the import writes them already binned.

    Five things in the source have to stay true for that: the live list still
    leaves the binned rows out (*live*); the binned ones are selected on
    purpose (*binned*); they are written with their time (*mark*) under their
    own section (*section*); and the import makes the row with the stamp on it
    rather than adding one afterwards (*stamp*, in *importer*'s source)."""

    why: str
    where: object
    live: str
    binned: str
    mark: str
    section: str
    importer: object
    stamp: str


#: Every table with a soft-delete column, and what a campaign's export does
#: about it. A new one fails the test below until it has a line here — and
#: the line has to be true: see the checks.
LEDGER: dict[str, Filtered | Travels | IntoTheBin | NotExported] = {
    "lore_entries": IntoTheBin(
        "The owner's decision (D262, #1009): a wiki page in the bin travels, "
        "and an import puts it straight into the bin, for the GMs only until "
        "one restores it, with the time it was binned so the bin's days do "
        "not start again. It is in data.json's wiki_bin and in nothing a "
        "person reads, and the row is inserted with deleted_at already set.",
        campaigns_router.build_campaign_export,
        live="LoreEntry.deleted_at.is_(None)",
        binned="LoreEntry.deleted_at.is_not(None)",
        mark='"deleted_at": _iso(e.deleted_at)',
        section='data["wiki_bin"]',
        importer=import_service.import_campaign,
        stamp="deleted_at=binned_at",
    ),
    # Maps and atlases have a bin of their own (#1263); what is in it is not
    # exported, nor the markers on it.
    "atlases": Filtered(atlas_archive.export_atlas, "Atlas.deleted_at.is_(None)"),
    "maps": Filtered(atlas_archive.export_atlas, "Map.deleted_at.is_(None)"),
    "loot_entries": Filtered(
        campaigns_router.build_campaign_export, "LootEntry.deleted_at.is_(None)"
    ),
    "xp_awards": Filtered(
        campaigns_router.build_campaign_export, "XpAward.deleted_at.is_(None)"
    ),
    "gold_ledger_entries": Filtered(
        campaigns_router.build_campaign_export, "GoldLedgerEntry.deleted_at.is_(None)"
    ),
    "safety_entries": Filtered(
        safety_service.list_entries, "SafetyEntry.removed_at.is_(None)"
    ),
    "discussion_threads": Filtered(
        discussion_archive.export_threads, "DiscussionThread.deleted_at.is_(None)"
    ),
    # One list for the arcs' section and for the keys a quest names its arc
    # by (#991): both leave a deleted arc out.
    "campaign_arcs": Filtered(
        prep_shelf_archive.live_arcs, "CampaignArc.deleted_at.is_(None)"
    ),
    "scenes": Filtered(
        prep_shelf_archive.export_sections, "Scene.deleted_at.is_(None)"
    ),
    "prep_items": Filtered(
        prep_shelf_archive.export_sections, "PrepItem.removed_at.is_(None)"
    ),
    "discussion_posts": Travels(
        "A hidden post is hidden, not deleted: the GMs still read it and can "
        "un-hide it. It comes back hidden, and a player reads no body.",
        '"hidden_at"',
        discussion_archive.export_threads,
    ),
    "shelf_cards": Travels(
        "removed_at is 'off this shelf': the card still stands for its pin "
        "there, so it comes back taken off (#830).",
        '"removed_at"',
        prep_shelf_archive.export_sections,
    ),
    "shelf_reveals": Travels(
        "revoked_at is 'taken back': it comes back taken back (#830).",
        '"taken_back_at"',
        prep_shelf_archive._reveals_out,
    ),
    "campaigns": NotExported(
        "The campaign is what is exported, not a row in the file: a binned "
        "one is a 404 at require_gm, and archived is not carried."
    ),
    "campaign_invites": NotExported("Invite codes never travel."),
    "generation_results": NotExported("Workbench runs never travel (#830)."),
    "reputation_changes": NotExported("The party's standing is not in the file."),
    "downtime_entries": NotExported("Downtime is not in the file."),
    "foundry_tokens": NotExported(
        "A Foundry pairing belongs to this server, not the campaign's content: "
        "its tokens (revoked or not) never travel, and a copy pairs anew (#5)."
    ),
    "session_fights": NotExported(
        "The fight a session is running at this moment (#1553): it exists only "
        "while it runs, and a copy of the campaign starts none."
    ),
    "table_screens": NotExported(
        "A paired TV or tablet belongs to this server and one evening's table "
        "(#1552): its token hash and code never travel, and a copy pairs anew."
    ),
}


@dataclass(frozen=True)
class FieldLeftOut:
    """A bin for *part* of a row (#680): the row travels, and the export writes
    the binned part through *reader*, which answers nothing while it is in the
    bin. *written* is the line in *where*'s source that does so."""

    where: object
    written: str
    why: str


#: Every column that puts part of a row in a bin — ``<what>_trashed_at`` — and
#: what a campaign's export does with that part. The row-level ledger above
#: cannot say it: the row itself is not deleted and does travel.
FIELD_BINS: dict[tuple[str, str], FieldLeftOut | NotExported] = {
    ("sessions", "transcript_trashed_at"): FieldLeftOut(
        campaigns_router.build_campaign_export,
        '"transcript": readable_transcript(s)',
        "A transcript in the bin is left out of its session, in data.json and "
        "in the session's Markdown file; the session and its summary travel, "
        "and the import has no bin to put a transcript in.",
    ),
    ("sessions", "audio_trashed_at"): NotExported(
        "A recording is never in the file, in its bin or out of it: the "
        "export reads no audio path and no audio state."
    ),
}


def _field_bins() -> set[tuple[str, str]]:
    return {
        (mapper.local_table.name, column)
        for mapper in Base.registry.mappers
        for column in mapper.local_table.columns.keys()
        if column.endswith("_trashed_at")
    }


def test_every_binned_field_says_what_the_export_does_with_it():
    found = _field_bins()
    unlisted = sorted(found - set(FIELD_BINS))
    assert not unlisted, (
        f"{unlisted} bins part of a row and the export's ledger does not say "
        "what a campaign export does with that part. What is in the bin must "
        "not travel (#990, #680): leave it out of the export, or say here why "
        "it is not exported. See app/services/archive_bin.py."
    )
    assert not sorted(set(FIELD_BINS) - found), "the ledger names a column that is gone"

    exported = "\n".join(inspect.getsource(fn) for fn in EXPORT_SOURCES)
    for (table, column), entry in FIELD_BINS.items():
        # The bin's own stamp never travels: a file cannot say "in the bin".
        assert column not in exported, (table, column)
        if isinstance(entry, FieldLeftOut):
            assert entry.written in inspect.getsource(
                entry.where
            ), f"the export no longer writes {table}'s binned part through its reader"
    # And nothing in the export reads a session's transcript past the reader.
    assert re.search(r"\.transcript(?![A-Za-z0-9_])", exported) is None
    assert ".audio_file_path" not in exported
    assert ".audio_processing_status" not in exported


#: Every function a campaign's export is written in.
EXPORT_SOURCES = (
    campaigns_router.build_campaign_export,
    discussion_archive.export_threads,
    prep_shelf_archive.live_arcs,
    prep_shelf_archive.export_sections,
    prep_shelf_archive._reveals_out,
    prep_shelf_archive._plan_out,
    # A page's quest details and its sheet (#991). None of their tables can
    # be soft-deleted: they go where their page goes, into the bin with it.
    quest_archive.export_quests,
    sheet_archive.export_sheets,
    sheet_archive.projection_out,
    sheet_archive.readable,
    sheet_archive._source_ref_out,
    # The parties and their members (#991): a span that has ended travels as
    # ended (``left_at``); no party is ever soft-deleted.
    party_archive.export_parties,
)


def _soft_deletable() -> dict[str, str]:
    """``{table: model class}`` for every mapped table with such a column."""
    return {
        mapper.local_table.name: mapper.class_.__name__
        for mapper in Base.registry.mappers
        if SOFT_DELETE_COLUMNS & set(mapper.local_table.columns.keys())
    }


def test_every_soft_deletable_table_says_what_the_export_does_with_it():
    tables = _soft_deletable()
    unlisted = sorted(set(tables) - set(LEDGER))
    assert not unlisted, (
        f"{unlisted} can be soft-deleted and the export's ledger does not say "
        "what a campaign export does with a deleted row. A row in the bin must "
        "not travel (#990): filter it in the export, or say here why it is not "
        "exported. The wiki page is the one exception, and it took an owner's "
        "decision (#1009). See app/services/archive_bin.py."
    )
    assert not sorted(
        set(LEDGER) - set(tables)
    ), "the ledger names a table that is gone"

    exported = "\n".join(inspect.getsource(fn) for fn in EXPORT_SOURCES)
    for table, entry in LEDGER.items():
        model = tables[table]
        if isinstance(entry, Filtered):
            assert entry.predicate.startswith(f"{model}."), table
            assert entry.predicate in inspect.getsource(
                entry.where
            ), f"the export no longer filters {table} with {entry.predicate}"
        elif isinstance(entry, Travels):
            assert entry.mark in inspect.getsource(entry.where), table
        elif isinstance(entry, IntoTheBin):
            source = inspect.getsource(entry.where)
            for said in (entry.live, entry.binned):
                assert said.startswith(f"{model}."), table
                assert said in source, f"the export no longer has {said}"
            assert entry.mark in source and entry.section in source, table
            reader = inspect.getsource(entry.importer)
            assert entry.stamp in reader, (
                f"the import no longer writes {table} with its bin stamp in "
                "the row's own INSERT"
            )
            # And the section is the only way in: the import still skips a
            # row that is merely marked deleted.
            assert '_live(data, "lore_entries")' in reader
            assert "archive_bin.binned_pages(data)" in reader
        elif table != "campaigns":
            # Not exported, so the export must not have started reading it.
            assert f"{model}" not in exported, (
                f"the export now reads {model}, which can be soft-deleted: "
                "filter the deleted rows and move its line in the ledger"
            )
