"""What is in the bin stays out of a campaign's export, and out of an import
(#990).

A GM bins a wiki page: a player now gets a 404 for it. The export wrote the
page anyway, the import has no way to set ``deleted_at``, and so the page came
back **live** in the new campaign, for the audience it last had. These tests
bin one row of every soft-deletable kind the export walks, hang off the binned
page everything that can hang off a page, and then look three ways:

* the **file**, every member of the zip read as text: no binned row, none of
  its words, and no key left pointing at where it was;
* the **new campaign**, walked as a player and as a GM through the ordinary
  read routes: nothing of it anywhere, and no ghost in the bin;
* a **hand-made file** whose rows say they were deleted: none comes in live.

The last test is the guard: it lists every table with a soft-delete column and
fails when a new one turns up without a line saying what the export does with
it. ``app/services/archive_bin.py`` has the rule in words.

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

from sqlalchemy import select

from app.database import Base
from app.models.campaign import CampaignMember, MemberRole
from app.models.campaign_arc import CampaignArc
from app.models.discussion import DiscussionPost, DiscussionThread
from app.models.loot import GoldLedgerEntry, LootEntry, XpAward, XpAwardScope
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryAlias,
    LoreEntryOwner,
    LoreEntryOwnerRole,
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
from app.routers import campaigns as campaigns_router
from app.services import (
    discussion_archive,
    image_service,
    prep_shelf_archive,
    safety_service,
)

# ── The binned page, and everything that says something about it ─────────────

TITLE = "The burnt chart"
BODY = "The reef passage is inked in vermilion."
GM_BLOCK = "Hesper Lune sold the true chart to the Survey Office."
SUMMARY = "Half a chart of the Saltmaw reef."
ALIAS = "Cinderchart"
NAME_TARGET = "the vermilion chart"
FACT = "Drawn by Hesper Lune"
TIMELINE = "Pulled out of the assay-house fire"
LABEL_OUT = "was copied from"
LABEL_IN = "is the fair copy of"
PICTURE = b"\x89PNG-the-binned-picture"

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

#: Nothing here may be in any file of the archive, or in anything the new
#: campaign says to anybody.
FORBIDDEN = (
    TITLE,
    BODY,
    GM_BLOCK,
    SUMMARY,
    ALIAS,
    NAME_TARGET,
    FACT,
    TIMELINE,
    LABEL_OUT,
    LABEL_IN,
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
    response = await api(
        "dana",
        "POST",
        "/api/campaigns/import",
        files={"file": ("export.zip", content, "application/zip")},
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


async def _seed(api, world, db) -> dict:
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
        body=f"{BODY}\n\n:::gm\n{GM_BLOCK}\n:::\n",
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
    # Its picture.
    picture_dir = image_service._media_dir(w.campaign.id, page.id)
    picture_dir.mkdir(parents=True, exist_ok=True)
    (picture_dir / "picture.png").write_bytes(PICTURE)
    await db.flush()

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
    return {"page": page, "talk": talk, "filed": filed}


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
        "lore": {e["key"] for e in data["lore_entries"]},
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
        for entry in data["lore_entries"]:
            found += [
                f"lore[{entry['key']}].{key} = {k!r}"
                for k in entry[key]
                if k not in known["session"]
            ]
    return found


# ── The file ─────────────────────────────────────────────────────────────────


async def test_nothing_in_the_bin_is_in_any_file_of_the_archive(
    api, world, db, media_root
):
    seeded = await _seed(api, world, db)
    _, archive, data = await _export(api, world)

    for name, text in _everything(archive).items():
        for words in FORBIDDEN:
            assert words not in text, f"{words!r} is in {name}"
        assert PICTURE not in archive.read(name), name
        assert "burnt" not in name.lower() and not name.startswith("media/"), name
    # No id of the page's either: the file names rows by its own keys.
    raw = archive.read("data.json").decode()
    assert str(seeded["page"].id) not in raw
    assert _dangling(data) == []

    # The page is not counted, listed, or written up.
    titles = {e["title"] for e in data["lore_entries"]}
    assert titles == {
        "The Tidewatch Ledger",
        "Where Sister Quill has been",
        "The Survey Office's debt",
    }
    assert f"{len(titles)} wiki entry/entries" in archive.read("README.md").decode()
    assert len([n for n in archive.namelist() if n.startswith("wiki/")]) == len(titles)
    assert data["lore_relationships"] == []
    assert data["wiki"]["name_targets"] == []
    for member in data["members"]:
        assert member["character_lore_entry_key"] is None
        assert all(c["lore_entry_key"] is None for c in member["characters"])

    # A live page that pointed at it keeps its own words and loses the pointer.
    ledger = next(e for e in data["lore_entries"] if e["title"].endswith("Ledger"))
    assert [(f["value"], f["related_entry_key"]) for f in ledger["sidebar_fields"]] == [
        (LIVE_FACT, None)
    ]
    assert [e["related_entry_key"] for e in ledger["timeline_events"]] == [None]

    # Its card (on both shelves), its pin, its prep item and its reveal: gone.
    shelf, prep = data["shelf"], data["prep"]
    assert [c["card_kind"] for c in shelf["cards"]] == ["note"]
    assert shelf["pins"] == []
    assert shelf["reveals"] == []
    assert prep["items"] == []
    # The card that was filed in the deleted scene goes unfiled.
    assert shelf["scenes"] == []
    assert shelf["cards"][0]["scene_key"] is None
    # The plan keeps the GM's words, and neither link.
    [sheet] = prep["sheets"]
    assert sheet["plan"]["scenes"] == [
        {"text": "The chart room", "shelf_card_key": None}
    ]
    assert sheet["plan"]["npcs"][0]["name"] == "The cartographer"
    assert sheet["plan"]["npcs"][0]["lore_key"] is None

    assert data["story_arcs"]["arcs"] == []
    assert [r["text"] for r in data["table_rules"]] == ["Harm to children"]
    assert [entry["name"] for entry in data["loot_entries"]] == [
        "A coil of tarred rope"
    ]
    assert data["xp_awards"] == [] and data["gold_entries"] == []


async def test_what_is_ended_but_not_binned_still_travels(api, world, db, media_root):
    """The other half of the rule: nothing is left out for standing near the
    bin. The thread on the binned page is still the table's thread in the old
    campaign, about nothing; so it is in the file, about nothing."""
    await _seed(api, world, db)
    _, _, data = await _export(api, world)

    assert {s["title"]: s["status"] for s in data["sessions"]}[
        "The flooded crossing"
    ] == "cancelled"
    [talk] = data["discussions"]
    assert talk["title"] == TALK
    assert talk["about"] == {"session_key": None, "lore_key": None}
    assert talk["audience"]["kind"] == "table"
    assert [p["body"] for p in talk["posts"]] == ["Anyone?", TALK_ANSWER, HIDDEN]
    assert talk["answer_post"] == 1
    # The answer travels; that it was made canon in the binned page does not.
    assert talk["posts"][1]["canon_lore_key"] is None
    assert talk["posts"][2]["hidden"] is True


async def test_a_card_reveal_of_a_binned_page_travels_as_the_table_saw_it(
    api, world, db, media_root
):
    """A card's reveal is the session's, and the whole table's: the text the
    GM chose to show. Binning the page does not take it back in the old
    campaign (only "Take it back" does), so it is not left out of the file.
    It comes back with no card and no page behind it."""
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

    content, archive, data = await _export(api, w)
    assert data["shelf"]["cards"] == []
    [reveal] = data["shelf"]["reveals"]
    assert reveal["card_key"] is None and reveal["lore_key"] is None
    assert reveal["player_text"] == "A scrap of chart, held up."
    assert BODY not in archive.read("data.json").decode()

    new_id = await _import(api, content)
    await _join(db, w, new_id, "priya")
    played = next(
        s for s in await _rows(db, Session, new_id) if s.title == w.played.title
    )
    after = await _ok(await api("priya", "GET", f"/api/sessions/{played.id}/revealed"))
    assert [(r["title"], r["player_text"]) for r in after] == [
        (r["title"], r["player_text"]) for r in before
    ]
    assert TITLE not in {e.title for e in await _rows(db, LoreEntry, new_id)}


# ── The new campaign ─────────────────────────────────────────────────────────


async def test_an_import_brings_nothing_out_of_the_bin(api, world, db, media_root):
    seeded = await _seed(api, world, db)
    content, _, _ = await _export(api, world)
    new_id = await _import(api, content)
    await _join(db, world, new_id, "priya")
    base = f"/api/campaigns/{new_id}"

    # ── The rows ──────────────────────────────────────────────────────────
    pages = await _rows(db, LoreEntry, new_id)
    assert {e.title for e in pages} == {
        "The Tidewatch Ledger",
        "Where Sister Quill has been",
        "The Survey Office's debt",
    }
    assert all(e.deleted_at is None for e in pages)
    assert await _rows(db, LoreRelationship, new_id) == []
    assert await _rows(db, LoreNameTarget, new_id) == []
    assert await _rows(db, CampaignArc, new_id) == []
    assert await _rows(db, Scene, new_id) == []
    assert await _rows(db, ShelfPin, new_id) == []
    assert await _rows(db, PrepItem, new_id) == []
    assert [r.text for r in await _rows(db, SafetyEntry, new_id)] == [
        "Harm to children"
    ]
    assert [x.name for x in await _rows(db, LootEntry, new_id)] == [
        "A coil of tarred rope"
    ]
    assert await _rows(db, XpAward, new_id) == []
    assert await _rows(db, GoldLedgerEntry, new_id) == []
    sessions = await _rows(db, Session, new_id)
    session_ids = [s.id for s in sessions]
    page_ids = [e.id for e in pages]
    assert (
        await db.scalars(
            select(LoreEntryAlias).where(LoreEntryAlias.lore_entry_id.in_(page_ids))
        )
    ).all() == []
    assert (
        await db.scalars(
            select(ShelfReveal).where(
                ShelfReveal.session_id.in_(session_ids)
                | ShelfReveal.lore_entry_id.in_(page_ids)
            )
        )
    ).all() == []
    cards = (
        await db.scalars(select(ShelfCard).where(ShelfCard.session_id.in_(session_ids)))
    ).all()
    assert [(c.card_kind, c.lore_entry_id, c.scene_id) for c in cards] == [
        ("note", None, None)
    ]
    threads = await _rows(db, DiscussionThread, new_id)
    assert [(t.title, t.lore_entry_id, t.deleted_at) for t in threads] == [
        (TALK, None, None)
    ]
    posts = (
        await db.scalars(
            select(DiscussionPost)
            .where(DiscussionPost.thread_id == threads[0].id)
            .order_by(DiscussionPost.created_at)
        )
    ).all()
    assert [(p.body, p.canon_lore_entry_id) for p in posts] == [
        ("Anyone?", None),
        (TALK_ANSWER, None),
        (HIDDEN, None),
    ]
    assert threads[0].answer_post_id == posts[1].id
    assert posts[2].hidden_at is not None

    # ── The routes, as a player and as a GM ───────────────────────────────
    def urls(gm: bool) -> list[str]:
        out = [
            f"{base}/lore",
            f"{base}/lore/quests",
            f"{base}/lore/by-name/{TITLE}",
            f"{base}/lore/by-name/{ALIAS}",
            f"{base}/lore/by-name/{NAME_TARGET}",
            f"{base}/wiki/recent",
            f"{base}/timeline",
            f"{base}/search?q=burnt+chart",
            f"{base}/search?q=vermilion",
            f"{base}/handouts",
            f"{base}/loot",
            f"{base}/xp",
            f"{base}/gold",
            f"{base}/milestones",
            f"{base}/npcs",
            f"{base}/members",
            f"/api/campaigns/{new_id}/discussions",
            f"/api/campaigns/{new_id}/safety",
            f"/api/discussions/{threads[0].id}",
            *(f"{base}/lore/{e.id}" for e in pages),
            *(f"/api/sessions/{s.id}" for s in sessions),
            *(f"/api/sessions/{s.id}/revealed" for s in sessions),
        ]
        if gm:
            out += [
                f"{base}/lore-trash",
                f"{base}/lore/name-targets",
                f"{base}/lore/proposals",
                f"{base}/wiki/health",
                f"{base}/planning/arcs",
                f"{base}/scenes",
                f"{base}/prep/later",
                *(f"/api/sessions/{s.id}/shelf" for s in sessions),
                *(f"/api/sessions/{s.id}/prep" for s in sessions),
            ]
        return out

    for who in ("priya", "dana"):
        answered = 0
        for url in urls(gm=who == "dana"):
            response = await api(who, "GET", url)
            assert response.status_code < 500, (who, url, response.text)
            answered += response.status_code == 200
            for words in FORBIDDEN:
                assert words not in response.text, (who, url, words)
        # The walk means something only if the routes answered.
        assert answered >= 15, (who, answered)

    # No ghost: the new campaign's bin is empty, and so are the GMs' rooms.
    assert await _ok(await api("dana", "GET", f"{base}/lore-trash")) == []
    assert await _ok(await api("dana", "GET", f"{base}/planning/arcs")) == []
    assert await _ok(await api("dana", "GET", f"{base}/scenes")) == []
    upcoming = next(s for s in sessions if s.title == world.upcoming.title)
    assert (
        await _ok(await api("dana", "GET", f"/api/sessions/{upcoming.id}/shelf")) == []
    )
    sheet = await _ok(await api("dana", "GET", f"/api/sessions/{upcoming.id}/prep"))
    assert sheet["items"] == [] and sheet["carried"] == []
    assert sheet["plan"]["npcs"][0]["lore_entry_id"] is None
    assert sheet["plan"]["scenes"][0]["shelf_card_id"] is None

    # The thread is the table's, as it was, and about nothing, as it read.
    talk = await _ok(await api("priya", "GET", f"/api/discussions/{threads[0].id}"))
    assert talk["about"] is None
    assert [p["body"] for p in talk["posts"]] == ["Anyone?", TALK_ANSWER, None]
    assert all(p["canon"] is None for p in talk["posts"])
    # And the old campaign still has its page, in its bin.
    old = await db.get(LoreEntry, seeded["page"].id)
    assert old.deleted_at is not None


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


async def test_a_row_a_file_marks_deleted_is_not_imported_live(api, world, db):
    new_id = await _import(api, _zip(_marked()))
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


#: Every table with a soft-delete column, and what a campaign's export does
#: about it. A new one fails the test below until it has a line here — and
#: the line has to be true: see the three checks.
LEDGER: dict[str, Filtered | Travels | NotExported] = {
    "lore_entries": Filtered(
        campaigns_router.export_campaign, "LoreEntry.deleted_at.is_(None)"
    ),
    "loot_entries": Filtered(
        campaigns_router.export_campaign, "LootEntry.deleted_at.is_(None)"
    ),
    "xp_awards": Filtered(
        campaigns_router.export_campaign, "XpAward.deleted_at.is_(None)"
    ),
    "gold_ledger_entries": Filtered(
        campaigns_router.export_campaign, "GoldLedgerEntry.deleted_at.is_(None)"
    ),
    "safety_entries": Filtered(
        safety_service.list_entries, "SafetyEntry.removed_at.is_(None)"
    ),
    "discussion_threads": Filtered(
        discussion_archive.export_threads, "DiscussionThread.deleted_at.is_(None)"
    ),
    "campaign_arcs": Filtered(
        prep_shelf_archive.export_sections, "CampaignArc.deleted_at.is_(None)"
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
        campaigns_router.export_campaign,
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
    campaigns_router.export_campaign,
    discussion_archive.export_threads,
    prep_shelf_archive.export_sections,
    prep_shelf_archive._reveals_out,
    prep_shelf_archive._plan_out,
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
        "exported. See app/services/archive_bin.py."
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
        elif table != "campaigns":
            # Not exported, so the export must not have started reading it.
            assert f"{model}" not in exported, (
                f"the export now reads {model}, which can be soft-deleted: "
                "filter the deleted rows and move its line in the ledger"
            )
