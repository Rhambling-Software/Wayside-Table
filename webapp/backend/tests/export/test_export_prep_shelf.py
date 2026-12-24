"""Prep sheets, story arcs and the shelf in the campaign export, and back in on
import (#830; export schema 15).

A GM who exports a campaign to move it used to lose their prep and their table
setup. These tests move one and look: each thing comes back on the right
session and page, with new ids; a pin rides as it did; a card taken off a shelf
stays off it; a reveal is never wider than it was shown, and one taken back
stays taken back; and a player of the new campaign reads nothing of the GMs'.

The table is the discussions tests' (:mod:`tests.discussions.world`): Dana runs
*The Amberwake Accord*, Priya plays in it. Everything else here is invented for
this file.
"""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models.campaign import CampaignMember, MemberRole
from app.models.campaign_arc import CampaignArc
from app.models.generation_result import GenerationResult
from app.models.lore_entry import LoreEntry, LoreType
from app.models.prep_item import PrepItem
from app.models.prep_sheet import PrepSheet
from app.models.scene import Scene
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.shelf_card import ShelfCard
from app.models.shelf_pin import ShelfPin
from app.models.shelf_reveal import ShelfReveal, ShelfRevealMessage
from tests.test_reference_search import make_entry, make_pack
from tests.import_answer import import_answer

GM_SECRET = "Mercy Adlam is the harbourmaster's sister."
DISCORD_MESSAGE = "771100220033"
DISCORD_CHANNEL = "660011223344"


# ── Helpers ──────────────────────────────────────────────────────────────────


async def _ok(response, code: int = 200) -> dict | list:
    assert response.status_code == code, response.text
    return response.json()


async def _add_card(api, session: Session, **payload) -> dict:
    return await _ok(
        await api("dana", "POST", f"/api/sessions/{session.id}/shelf", json=payload),
        201,
    )


async def _shelf(api, session_id, who: str = "dana") -> list[dict]:
    return await _ok(await api(who, "GET", f"/api/sessions/{session_id}/shelf"))


async def _reveal_card(api, session: Session, card_id: str, text: str) -> dict:
    return await _ok(
        await api(
            "dana",
            "POST",
            f"/api/sessions/{session.id}/shelf/{card_id}/reveal",
            json={"player_text": text, "targets": ["players"]},
        ),
        201,
    )


async def _handout(db, world, title: str) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.document,
        title=title,
        body=f"Read aloud.\n\n:::gm\n{GM_SECRET}\n:::\n",
        audience_kind="gm",
    )
    db.add(entry)
    await db.flush()
    return entry


async def _reveal_page(api, world, entry: LoreEntry, audience: dict) -> str:
    made = await _ok(
        await api(
            "dana",
            "POST",
            f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
            json={"audience": audience},
        ),
        201,
    )
    return made["id"]


async def _seed(api, world, db) -> dict:
    """A campaign with something of everything #830 names. Returns what the
    assertions need to find again."""
    w = world
    now = datetime.now(timezone.utc)
    # In play order: the shelf's pins ride by date.
    w.played.confirmed_time = now - timedelta(days=7)
    w.upcoming.confirmed_time = now + timedelta(days=7)
    later = Session(
        campaign_id=w.campaign.id,
        title="The sea-wall gate",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=now + timedelta(days=14),
        created_by=w.id("dana"),
    )
    db.add(later)
    await db.flush()
    base = f"/api/campaigns/{w.campaign.id}"

    # ── Story arcs ────────────────────────────────────────────────────────
    await _ok(
        await api(
            "dana",
            "POST",
            f"{base}/planning/arcs",
            json={
                "title": "The Tidewright's debt",
                "status": "active",
                "notes": "Ends at the sea-wall.",
            },
        ),
        201,
    )
    dropped = await _ok(
        await api(
            "dana", "POST", f"{base}/planning/arcs", json={"title": "A dropped arc"}
        ),
        201,
    )
    assert (
        await api("dana", "DELETE", f"{base}/planning/arcs/{dropped['id']}")
    ).status_code == 204

    # ── Scenes: one with a card filed in it, one made empty in prep ───────
    road = await _ok(
        await api("dana", "POST", f"{base}/scenes", json={"name": "The coast road"}),
        201,
    )
    await _ok(
        await api(
            "dana",
            "POST",
            f"{base}/scenes",
            json={"name": "Kettlebridge", "session_id": str(w.upcoming.id)},
        ),
        201,
    )

    # ── The played session's shelf ────────────────────────────────────────
    ledger = await _add_card(
        api,
        w.played,
        card_kind="lore",
        lore_entry_id=str(w.article.id),
        scene_id=road["id"],
    )
    note = await _add_card(
        api,
        w.played,
        card_kind="note",
        title="Toll at the bridge",
        text="Two silver a head, or a favour owed.",
    )
    drawn = await _add_card(
        api,
        w.played,
        card_kind="generation",
        generation_tool_id="description",
        generation_output={
            "read_aloud": "Lamps sway over the assay yard.",
            "secret": "The scales are rigged.",
        },
    )
    pack = await make_pack(db, key="amberwake-bestiary")
    drowner = await make_entry(
        db,
        pack,
        slug="tide-drowner",
        name="Tide Drowner",
        summary="A thing of kelp and cold hands.",
        stats={"hp": 22},
    )
    rule = await _add_card(
        api, w.played, card_kind="rule", reference_entry_id=str(drowner.id)
    )
    rule_row = await db.get(ShelfCard, uuid.UUID(rule["id"]))
    rule_row.resources = {
        "hp": {"current": 9, "temp": 0},
        "conditions": {"prone": {"value": True}},
    }
    await _ok(
        await api(
            "dana",
            "PATCH",
            f"/api/sessions/{w.played.id}/shelf/{note['id']}",
            json={"tonight_notes": "They paid in favours."},
        )
    )

    # The ledger is pinned: it rides onto every later shelf. On the upcoming
    # one the GM took it off again, so it must not come back there.
    await _ok(
        await api(
            "dana", "POST", f"/api/sessions/{w.played.id}/shelf/{ledger['id']}/pin"
        )
    )
    carried = next(
        c for c in await _shelf(api, w.upcoming.id) if c["card_kind"] == "lore"
    )
    assert (
        await api(
            "dana", "DELETE", f"/api/sessions/{w.upcoming.id}/shelf/{carried['id']}"
        )
    ).status_code in (200, 204)
    plan_card = await _add_card(
        api, w.upcoming, card_kind="note", title="The ferry", text="Pike is late."
    )

    # ── Reveals ───────────────────────────────────────────────────────────
    shown = await _reveal_card(api, w.played, note["id"], "A toll board, freshly cut.")
    shown_row = await db.get(ShelfReveal, uuid.UUID(shown["id"]))
    # As if the bot had posted it: none of this may leave the server.
    shown_row.targets = ["players", "discord", "screen"]
    shown_row.discord_message_id = DISCORD_MESSAGE
    shown_row.discord_channel_id = DISCORD_CHANNEL
    db.add(
        ShelfRevealMessage(
            reveal_id=shown_row.id,
            channel_id=DISCORD_CHANNEL,
            message_id=DISCORD_MESSAGE,
        )
    )
    taken = await _reveal_card(api, w.played, drawn["id"], "Lamps over the yard.")
    await _ok(
        await api(
            "dana",
            "POST",
            f"/api/sessions/{w.played.id}/revealed/{taken['id']}/revoke",
        )
    )

    letter = await _handout(db, w, "The harbourmaster's letter")
    await _reveal_page(api, w, letter, {"kind": "table"})
    for_priya = await _handout(db, w, "A note pressed into Ossian's hand")
    await _reveal_page(
        api,
        w,
        for_priya,
        {"kind": "chosen", "people": [{"user_id": str(w.id("priya"))}]},
    )
    withdrawn = await _handout(db, w, "The forged manifest")
    withdrawn_reveal = await _reveal_page(api, w, withdrawn, {"kind": "table"})
    await _ok(
        await api("dana", "POST", f"{base}/reveals/{withdrawn_reveal}/revoke"),
    )

    # ── Prep ──────────────────────────────────────────────────────────────
    prep = f"/api/sessions/{w.upcoming.id}/prep"
    await _ok(
        await api(
            "dana",
            "PATCH",
            prep,
            json={
                "expected_version": 0,
                "want": "Get them onto the ferry.",
                "beat_notes": "1. The toll. 2. The ferry. 3. The gate.",
            },
        )
    )
    run = GenerationResult(
        campaign_id=w.campaign.id,
        tool_id="description",
        params={"subject": "the ferry landing"},
        output={"read_aloud": "The landing smells of tar."},
        status="ready",
        session_id=w.upcoming.id,
    )
    db.add(run)
    await db.flush()
    for payload in (
        {"kind": "note", "title": "Remember", "text": "Pike owes Wren a favour."},
        {"kind": "lore", "lore_entry_id": str(w.article.id)},
        {"kind": "rule", "reference_entry_id": str(drowner.id)},
        {"kind": "generation", "generation_result_id": str(run.id)},
    ):
        await _ok(await api("dana", "POST", f"{prep}/items", json=payload), 201)
    removed = await _ok(
        await api(
            "dana",
            "POST",
            f"{prep}/items",
            json={"kind": "note", "title": "Scrapped", "text": "Never mind."},
        ),
        201,
    )
    await _ok(await api("dana", "DELETE", f"/api/prep-items/{removed['id']}"))
    await _ok(
        await api(
            "dana",
            "POST",
            f"{base}/prep/later",
            json={"kind": "note", "title": "Some day", "text": "The drowned bell."},
        ),
        201,
    )
    # A pin made on a sheet rides the later sheets, and no shelf (P3).
    sheet_pin = await _ok(
        await api(
            "dana",
            "POST",
            f"/api/sessions/{w.played.id}/prep/items",
            json={"kind": "note", "title": "Standing order", "text": "Count heads."},
        ),
        201,
    )
    await _ok(await api("dana", "POST", f"/api/prep-items/{sheet_pin['id']}/pin"))

    sheet = await db.scalar(
        select(PrepSheet).where(PrepSheet.session_id == w.upcoming.id)
    )
    sheet.plan = {
        "strong_start": "The ferry bell rings twice.",
        "scenes": [
            {"text": "The ferry", "shelf_card_id": plan_card["id"]},
            {"text": "The gate", "shelf_card_id": None},
        ],
        "secrets": [{"text": "The scales are rigged.", "shelf_card_id": None}],
        "npcs": [
            {
                "name": "The Tidewatch Ledger",
                "note": "Kept by the harbour office.",
                "lore_entry_id": str(w.article.id),
                "shelf_card_id": None,
            }
        ],
        "loose_ends": ["Who paid the toll?"],
    }
    sheet.plan_drafted_at = now
    await db.flush()
    return {"later": later, "pack": pack, "drowner": drowner}


async def _export(api, world) -> tuple[bytes, dict]:
    response = await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/export")
    assert response.status_code == 200, response.text
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    return response.content, json.loads(archive.read("data.json"))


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


async def _sessions(db, campaign_id) -> dict[str, Session]:
    rows = await db.scalars(select(Session).where(Session.campaign_id == campaign_id))
    return {s.title: s for s in rows}


async def _pages(db, campaign_id) -> dict[str, LoreEntry]:
    rows = await db.scalars(
        select(LoreEntry).where(LoreEntry.campaign_id == campaign_id)
    )
    return {e.title: e for e in rows}


async def _reveals(db, campaign_id) -> dict[str, ShelfReveal]:
    """The campaign's reveals by what each showed: a card's by its text, a
    page's by its title."""
    sessions = [s.id for s in (await _sessions(db, campaign_id)).values()]
    pages = [e.id for e in (await _pages(db, campaign_id)).values()]
    rows = await db.scalars(
        select(ShelfReveal).where(
            ShelfReveal.session_id.in_(sessions) | ShelfReveal.lore_entry_id.in_(pages)
        )
    )
    return {r.player_text or r.title: r for r in rows}


async def _join(db, world, campaign_id, who: str) -> None:
    db.add(
        CampaignMember(
            campaign_id=campaign_id, user_id=world.id(who), role=MemberRole.player
        )
    )
    await db.flush()


# ── What the file says ───────────────────────────────────────────────────────


async def test_the_export_carries_prep_arcs_and_the_shelf_marked_as_the_gms(
    api, world, db
):
    await _seed(api, world, db)
    content, data = await _export(api, world)

    assert data["schema_version"] == "21"
    for section in ("story_arcs", "prep", "shelf"):
        assert data[section]["audience"] == {"kind": "gm"}, section

    assert [a["title"] for a in data["story_arcs"]["arcs"]] == ["The Tidewright's debt"]
    assert data["story_arcs"]["arcs"][0]["status"] == "active"

    shelf = data["shelf"]
    assert {s["name"] for s in shelf["scenes"]} == {"The coast road", "Kettlebridge"}
    made_for = {s["name"]: s["made_for_session_key"] for s in shelf["scenes"]}
    assert made_for["The coast road"] is None
    assert made_for["Kettlebridge"] is not None
    assert sorted(c["card_kind"] for c in shelf["cards"]) == [
        "generation",
        "lore",
        "lore",
        "note",
        "note",
        "rule",
    ]
    # The card the GM took off the upcoming shelf goes as taken off.
    off = [c for c in shelf["cards"] if c["removed_at"]]
    assert [c["card_kind"] for c in off] == ["lore"]
    assert off[0]["pin_key"] is not None
    assert off[0]["off_with_pin"] is False
    rule = next(c for c in shelf["cards"] if c["card_kind"] == "rule")
    assert rule["resources"]["hp"]["current"] == 9
    assert len(shelf["pins"]) == 2
    assert sorted(p["shelf_start_session_key"] is None for p in shelf["pins"]) == [
        False,
        True,
    ]

    reveals = {r["player_text"] or r["title"]: r for r in shelf["reveals"]}
    assert reveals["A toll board, freshly cut."]["taken_back"] is False
    assert reveals["Lamps over the yard."]["taken_back"] is True
    assert reveals["The forged manifest"]["taken_back"] is True
    assert reveals["The harbourmaster's letter"]["audience"]["kind"] == "table"
    chosen = reveals["A note pressed into Ossian's hand"]["audience"]
    assert chosen["kind"] == "chosen" and len(chosen["member_keys"]) == 1

    prep = data["prep"]
    [sheet] = prep["sheets"]
    assert sheet["want"] == "Get them onto the ferry."
    assert sheet["beat_notes"] == "1. The toll. 2. The ferry. 3. The gate."
    assert sheet["plan"]["scenes"][0]["shelf_card_key"] is not None
    assert sheet["plan"]["npcs"][0]["lore_key"] is not None
    assert sorted(i["kind"] for i in prep["items"]) == [
        "generation",
        "lore",
        "note",
        "note",
        "note",
        "rule",
    ]
    assert [i["snapshot"].get("title") for i in prep["items"]].count("Scrapped") == 0
    assert sum(i["session_key"] is None for i in prep["items"]) == 1

    # No id of this server's, and nothing of Discord's, is in the file.
    text = zipfile.ZipFile(io.BytesIO(content)).read("data.json").decode()
    assert DISCORD_MESSAGE not in text and DISCORD_CHANNEL not in text
    for row in (
        *(await db.scalars(select(ShelfCard.id))).all(),
        *(await db.scalars(select(ShelfPin.id))).all(),
        *(await db.scalars(select(GenerationResult.id))).all(),
    ):
        assert str(row) not in text


# ── The round trip ───────────────────────────────────────────────────────────


async def test_an_import_puts_the_shelf_back_on_its_sessions(api, world, db):
    seeded = await _seed(api, world, db)
    content, _ = await _export(api, world)
    new_id = await _import(api, content)
    sessions = await _sessions(db, new_id)
    pages = await _pages(db, new_id)
    played = sessions["The Tidewright's Bargain"]
    upcoming = sessions["Kettlebridge at dusk"]
    later = sessions["The sea-wall gate"]
    ledger_page = pages["The Tidewatch Ledger"]
    assert ledger_page.id != world.article.id

    scenes = await _ok(await api("dana", "GET", f"/api/campaigns/{new_id}/scenes"))
    by_name = {s["name"]: s for s in scenes}
    assert set(by_name) == {"The coast road", "Kettlebridge"}
    assert by_name["Kettlebridge"]["made_for_session_id"] == str(upcoming.id)

    cards = {c["card_kind"]: c for c in await _shelf(api, played.id)}
    assert set(cards) == {"lore", "note", "generation", "rule"}
    # A wiki card is its new page's, filed where it was, and still pinned.
    assert cards["lore"]["lore_entry_id"] == str(ledger_page.id)
    assert cards["lore"]["scene"] == "The coast road"
    assert cards["lore"]["pinned"] is True
    assert cards["lore"]["pin_origin_session_id"] == str(played.id)
    assert cards["note"]["snapshot"]["title"] == "Toll at the bridge"
    assert cards["note"]["tonight_notes"] == "They paid in favours."
    assert cards["note"]["scene_id"] is None
    assert cards["note"]["revealed"] is True
    assert cards["note"]["player_text"] == "A toll board, freshly cut."
    # A run has no live link here: it reads from what it kept.
    assert cards["generation"]["generation_result_id"] is None
    assert cards["generation"]["snapshot"]["output"]["read_aloud"].startswith("Lamps")
    assert cards["generation"]["revealed"] is False
    # A rule is its pack's record again, since this server has the pack
    # (#1070, schema 19; ``test_export_rule_links`` has the rest of it).
    assert cards["rule"]["reference_entry_id"] == str(seeded["drowner"].id)
    assert cards["rule"]["snapshot"]["title"] == "Tide Drowner"
    assert cards["rule"]["resources"] == {
        "hp": {"current": 9, "temp": 0},
        "conditions": {"prone": {"value": True}},
    }

    # The pin rides as before: not back onto the shelf the GM took it off…
    on_upcoming = await _shelf(api, upcoming.id)
    assert [c["card_kind"] for c in on_upcoming] == ["note"]
    # …and onto the shelf after it, which nobody had opened.
    on_later = await _shelf(api, later.id)
    assert [c["lore_entry_id"] for c in on_later] == [str(ledger_page.id)]
    assert on_later[0]["pinned"] is True
    assert on_later[0]["scene"] == "The coast road"
    # Reading it again adds nothing.
    assert len(await _shelf(api, later.id)) == 1


async def test_a_pin_still_takes_up_the_card_of_its_source(api, world, db):
    """A pinned rule rides onto a shelf that already has that rule, put there
    by hand, and nobody has opened the shelf since. The next read would make
    that card the pin's. A rule has no record to be matched by after an
    import, so the file says it: one card there, not two."""
    seeded = await _seed(api, world, db)
    rule = next(
        c for c in await _shelf(api, world.played.id) if c["card_kind"] == "rule"
    )
    await _ok(
        await api(
            "dana", "POST", f"/api/sessions/{world.played.id}/shelf/{rule['id']}/pin"
        )
    )
    by_hand = await _add_card(
        api,
        seeded["later"],
        card_kind="rule",
        reference_entry_id=rule["reference_entry_id"],
    )
    assert (await db.get(ShelfCard, uuid.UUID(by_hand["id"]))).pin_id is None

    content, data = await _export(api, world)
    gate = next(s["key"] for s in data["sessions"] if s["title"] == "The sea-wall gate")
    [in_file] = [
        c
        for c in data["shelf"]["cards"]
        if c["card_kind"] == "rule" and c["session_key"] == gate
    ]
    assert in_file["pin_key"] is not None
    # Writing the file changed nothing here.
    assert (await db.get(ShelfCard, uuid.UUID(by_hand["id"]))).pin_id is None

    new_id = await _import(api, content)
    later = (await _sessions(db, new_id))["The sea-wall gate"]
    kinds = sorted(c["card_kind"] for c in await _shelf(api, later.id))
    assert kinds == ["lore", "rule"]
    assert all(c["pinned"] for c in await _shelf(api, later.id))


async def test_an_import_puts_prep_and_arcs_back(api, world, db):
    seeded = await _seed(api, world, db)
    content, _ = await _export(api, world)
    new_id = await _import(api, content)
    sessions = await _sessions(db, new_id)
    pages = await _pages(db, new_id)
    upcoming = sessions["Kettlebridge at dusk"]

    arcs = await _ok(await api("dana", "GET", f"/api/campaigns/{new_id}/planning/arcs"))
    assert [(a["title"], a["status"], a["notes"]) for a in arcs] == [
        ("The Tidewright's debt", "active", "Ends at the sea-wall.")
    ]

    sheet = await _ok(await api("dana", "GET", f"/api/sessions/{upcoming.id}/prep"))
    assert sheet["want"] == "Get them onto the ferry."
    assert sheet["beat_notes"] == "1. The toll. 2. The ferry. 3. The gate."
    assert sheet["version"] >= 1
    assert sheet["plan_run"] is None
    plan = sheet["plan"]
    assert plan["strong_start"] == "The ferry bell rings twice."
    assert plan["loose_ends"] == ["Who paid the toll?"]
    [ferry_card] = await _shelf(api, upcoming.id)
    assert plan["scenes"][0]["shelf_card_id"] == ferry_card["id"]
    assert plan["scenes"][0]["on_shelf"] is True
    assert plan["scenes"][1]["shelf_card_id"] is None
    assert plan["npcs"][0]["lore_entry_id"] == str(pages["The Tidewatch Ledger"].id)

    items = {i["kind"]: i for i in sheet["items"]}
    assert set(items) == {"note", "lore", "rule", "generation"}
    assert [i["section"] for i in sheet["items"]] == [
        "generated",
        "generated",
        "rules",
        "wiki",
    ]
    assert items["note"]["snapshot"]["title"] == "Remember"
    assert items["lore"]["lore_entry_id"] == str(pages["The Tidewatch Ledger"].id)
    assert items["rule"]["reference_entry_id"] == str(seeded["drowner"].id)
    assert items["rule"]["snapshot"]["title"] == "Tide Drowner"
    assert items["generation"]["generation_result_id"] is None
    assert items["generation"]["snapshot"]["output"] == {
        "read_aloud": "The landing smells of tar."
    }
    # Both pins ride onto this sheet: the table's, and the one made on a sheet.
    carried = {c["snapshot"].get("title"): c for c in sheet["carried"]}
    assert set(carried) == {"The Tidewatch Ledger", "Standing order"}
    assert carried["Standing order"]["shelf_start"] is None
    assert carried["Standing order"]["on_shelf"] is False
    assert carried["The Tidewatch Ledger"]["shelf_start"] is not None

    later = await _ok(await api("dana", "GET", f"/api/campaigns/{new_id}/prep/later"))
    assert [i["snapshot"]["title"] for i in later] == ["Some day"]
    # Nothing came with the runs: History starts empty.
    assert (
        await db.scalars(
            select(GenerationResult).where(GenerationResult.campaign_id == new_id)
        )
    ).all() == []


async def test_an_import_never_shows_more_than_was_shown(api, world, db):
    await _seed(api, world, db)
    content, _ = await _export(api, world)
    new_id = await _import(api, content)
    reveals = await _reveals(db, new_id)

    assert reveals["A toll board, freshly cut."].revoked_at is None
    assert reveals["A toll board, freshly cut."].audience_kind == "table"
    assert reveals["The harbourmaster's letter"].revoked_at is None
    assert reveals["The harbourmaster's letter"].audience_kind == "table"
    # Taken back before the export: taken back after the import.
    assert reveals["Lamps over the yard."].revoked_at is not None
    assert reveals["The forged manifest"].revoked_at is not None
    # Shown to Priya alone: nobody it names is here, so it is the GMs'.
    assert reveals["A note pressed into Ossian's hand"].audience_kind == "gm"
    # Nothing of Discord's came with them.
    for reveal in reveals.values():
        assert reveal.discord_message_id is None
        assert reveal.discord_channel_id is None
        assert "discord" not in reveal.targets
    # The shared screen is this app's own, so a card shown there still is.
    assert reveals["A toll board, freshly cut."].targets == ["players", "screen"]
    assert (
        await db.scalars(
            select(ShelfRevealMessage).where(
                ShelfRevealMessage.reveal_id.in_([r.id for r in reveals.values()])
            )
        )
    ).all() == []


async def test_a_player_of_the_new_campaign_reads_only_what_was_shown(api, world, db):
    await _seed(api, world, db)
    content, _ = await _export(api, world)
    new_id = await _import(api, content)
    await _join(db, world, new_id, "priya")
    sessions = await _sessions(db, new_id)
    pages = await _pages(db, new_id)
    played = sessions["The Tidewright's Bargain"]
    upcoming = sessions["Kettlebridge at dusk"]

    # The GMs' rooms stay shut.
    for url in (
        f"/api/sessions/{played.id}/shelf",
        f"/api/sessions/{upcoming.id}/prep",
        f"/api/campaigns/{new_id}/prep/later",
        f"/api/campaigns/{new_id}/planning/arcs",
        f"/api/campaigns/{new_id}/scenes",
    ):
        assert (await api("priya", "GET", url)).status_code == 403, url
    session = await _ok(await api("priya", "GET", f"/api/sessions/{upcoming.id}"))
    assert not session.get("beat_notes")

    # What the table was shown, she is shown; what was taken back, she is not.
    shown = await _ok(await api("priya", "GET", f"/api/sessions/{played.id}/revealed"))
    assert [r["player_text"] for r in shown] == ["A toll board, freshly cut."]
    everything = json.dumps(shown)
    assert "Lamps over the yard." not in everything
    assert "favours" not in everything and "rigged" not in everything

    async def page(title: str):
        return await api(
            "priya", "GET", f"/api/campaigns/{new_id}/lore/{pages[title].id}"
        )

    letter = await page("The harbourmaster's letter")
    assert letter.status_code == 200
    assert GM_SECRET not in letter.text
    # Taken back, and shown to her alone on another server: neither is hers.
    assert (await page("The forged manifest")).status_code == 403
    assert (await page("A note pressed into Ossian's hand")).status_code == 403
    handouts = await _ok(await api("priya", "GET", f"/api/campaigns/{new_id}/handouts"))
    listed = {h["lore_entry_id"] for group in handouts for h in group["handouts"]}
    assert listed == {str(pages["The harbourmaster's letter"].id)}


async def test_importing_twice_makes_two_campaigns_that_share_nothing(api, world, db):
    seeded = await _seed(api, world, db)
    content, _ = await _export(api, world)
    first = await _import(api, content)
    second = await _import(api, content)

    async def ids(campaign_id) -> dict[str, set]:
        sessions = [s.id for s in (await _sessions(db, campaign_id)).values()]
        return {
            "cards": set(
                (
                    await db.scalars(
                        select(ShelfCard.id).where(ShelfCard.session_id.in_(sessions))
                    )
                ).all()
            ),
            "pins": set(
                (
                    await db.scalars(
                        select(ShelfPin.id).where(ShelfPin.campaign_id == campaign_id)
                    )
                ).all()
            ),
            "scenes": set(
                (
                    await db.scalars(
                        select(Scene.id).where(Scene.campaign_id == campaign_id)
                    )
                ).all()
            ),
            "items": set(
                (
                    await db.scalars(
                        select(PrepItem.id).where(PrepItem.campaign_id == campaign_id)
                    )
                ).all()
            ),
            "sheets": set(
                (
                    await db.scalars(
                        select(PrepSheet.id).where(PrepSheet.campaign_id == campaign_id)
                    )
                ).all()
            ),
            "arcs": set(
                (
                    await db.scalars(
                        select(CampaignArc.id).where(
                            CampaignArc.campaign_id == campaign_id
                        )
                    )
                ).all()
            ),
            "reveals": {r.id for r in (await _reveals(db, campaign_id)).values()},
        }

    original, one, two = (
        await ids(world.campaign.id),
        await ids(first),
        await ids(second),
    )
    for table in one:
        assert one[table], table
        assert len(one[table]) == len(two[table]), table
        assert not one[table] & two[table], table
        assert not one[table] & original[table], table
    # The source keeps a removed item, a deleted arc and nothing else extra.
    assert len(original["cards"]) == len(one["cards"])
    assert len(original["reveals"]) == len(one["reveals"])
    # No card, pin or item of an import points outside its own campaign.
    for campaign_id in (first, second):
        own_sessions = {s.id for s in (await _sessions(db, campaign_id)).values()}
        own_pages = {e.id for e in (await _pages(db, campaign_id)).values()}
        own = await ids(campaign_id)
        for card in (
            await db.scalars(select(ShelfCard).where(ShelfCard.id.in_(own["cards"])))
        ).all():
            assert card.session_id in own_sessions
            assert card.lore_entry_id is None or card.lore_entry_id in own_pages
            assert card.pin_id is None or card.pin_id in own["pins"]
            assert card.scene_id is None or card.scene_id in own["scenes"]
            assert card.generation_result_id is None
            # A rules pack is the server's, not a campaign's: the one thing
            # two imports of a file may both point at (#1070).
            assert card.reference_entry_id in (None, seeded["drowner"].id)


# ── Older files, and files somebody edited ───────────────────────────────────


def _bare(version: str, **extra) -> dict:
    return {
        "schema_version": version,
        "campaign": {"name": "The Tuesday Tide, moved"},
        "sessions": [
            {"key": "0", "title": "The first night", "status": "completed"},
            {"key": "1", "title": "The second night", "status": "confirmed"},
        ],
        "lore_entries": [
            {
                "key": "0",
                "entry_type": "document",
                "title": "The sealed writ",
                "body": "Not for the table.",
                "audience": {"kind": "gm"},
            }
        ],
        **extra,
    }


async def test_a_file_from_the_version_before_still_imports(api, world, db):
    new_id = await _import(api, _zip(_bare("14")))

    sessions = await _sessions(db, new_id)
    assert set(sessions) == {"The first night", "The second night"}
    for session in sessions.values():
        assert await _shelf(api, session.id) == []
        sheet = await _ok(await api("dana", "GET", f"/api/sessions/{session.id}/prep"))
        assert sheet["version"] == 0 and sheet["items"] == []
    assert (
        await _ok(await api("dana", "GET", f"/api/campaigns/{new_id}/planning/arcs"))
        == []
    )
    assert await _ok(await api("dana", "GET", f"/api/campaigns/{new_id}/scenes")) == []


async def test_empty_and_broken_sections_are_skipped_not_fatal(api, world, db):
    for sections in (
        {"story_arcs": {}, "prep": {}, "shelf": {}},
        {"story_arcs": None, "prep": None, "shelf": None},
        {"story_arcs": [], "prep": "prep", "shelf": 7},
        {
            "story_arcs": {"arcs": [None, {"title": ""}, {"title": 3}, "arc"]},
            "prep": {
                "sheets": [{"session_key": "9"}, {"session_key": "0", "plan": "x"}],
                "items": [
                    {"kind": "spell", "section": "generated"},
                    {"kind": "note", "section": "wiki", "session_key": "9"},
                ],
            },
            "shelf": {
                "scenes": [{"key": "0"}, {"key": "1", "name": "   "}],
                "pins": [{"key": "0", "card_kind": "note"}],
                "cards": [
                    {"key": "0", "session_key": "9", "card_kind": "note"},
                    {"key": "1", "session_key": "0", "card_kind": "spell"},
                ],
                "reveals": [{"kind": "postcard"}, {"session_key": "9"}, None],
            },
        },
    ):
        new_id = await _import(api, _zip(_bare("15", **sections)))
        sessions = await _sessions(db, new_id)
        for session in sessions.values():
            assert await _shelf(api, session.id) == []
        assert await _reveals(db, new_id) == {}
        assert (
            await db.scalars(select(PrepItem).where(PrepItem.campaign_id == new_id))
        ).all() == []


async def test_an_edited_file_cannot_widen_a_reveal(api, world, db):
    """``data.json`` is text somebody can edit. Whatever it says, a reveal
    comes back no wider than its own markings, and never without its page."""
    shelf = {
        "scenes": [
            {"key": "0", "name": "The quay"},
            # The same name, to the index: its card is filed in the first.
            {"key": "1", "name": "  the   QUAY "},
        ],
        "cards": [
            {
                "key": "0",
                "session_key": "0",
                "card_kind": "note",
                "snapshot": {"kind": "note", "title": "One"},
                "scene_key": "1",
                # Still on the shelf, so no pin took it off (#1597).
                "off_with_pin": True,
            },
            # Two cards of one page on one shelf: the index allows one.
            {"key": "1", "session_key": "0", "card_kind": "lore", "lore_key": "0"},
            {"key": "2", "session_key": "0", "card_kind": "lore", "lore_key": "0"},
            # Off the shelf, whatever the stamp says.
            {
                "key": "3",
                "session_key": "0",
                "card_kind": "note",
                "snapshot": {"kind": "note", "title": "Gone"},
                "removed_at": "yes",
                "off_with_pin": True,
            },
        ],
        "reveals": [
            # A page's reveal whose page the file does not carry.
            {
                "session_key": "0",
                "lore_key": "41",
                "audience": {"kind": "table"},
                "title": "No such page",
                "player_text": "orphan",
            },
            # A card's reveal marked for the GMs: a card's is the table's.
            {
                "session_key": "0",
                "card_key": "0",
                "audience": {"kind": "gm"},
                "title": "One",
                "player_text": "narrow",
            },
            # An audience this version does not know.
            {
                "session_key": "0",
                "lore_key": "0",
                "audience": {"kind": "everyone"},
                "title": "The sealed writ",
                "player_text": "",
            },
            # Taken back, with a stamp that is not a time.
            {
                "session_key": "0",
                "card_key": "0",
                "audience": {"kind": "table"},
                "title": "One",
                "player_text": "withdrawn",
                "taken_back_at": "last week",
                "targets": ["discord", "players"],
            },
            # A stat block's showing with no page.
            {
                "session_key": "0",
                "kind": "stat_block",
                "audience": {"kind": "party"},
                "title": "A block",
                "player_text": "block",
            },
        ],
    }
    new_id = await _import(api, _zip(_bare("15", shelf=shelf)))
    await _join(db, world, new_id, "priya")
    sessions = await _sessions(db, new_id)
    pages = await _pages(db, new_id)
    first = sessions["The first night"]

    scenes = await _ok(await api("dana", "GET", f"/api/campaigns/{new_id}/scenes"))
    assert [s["name"] for s in scenes] == ["The quay"]
    cards = await _shelf(api, first.id)
    assert sorted(c["card_kind"] for c in cards) == ["lore", "note"]
    assert next(c for c in cards if c["card_kind"] == "note")["scene"] == "The quay"
    notes = await db.scalars(
        select(ShelfCard).where(
            ShelfCard.session_id == first.id, ShelfCard.card_kind == "note"
        )
    )
    assert {c.snapshot["title"]: c.off_with_pin for c in notes} == {
        "One": False,
        "Gone": True,
    }

    reveals = await _reveals(db, new_id)
    assert set(reveals) == {"The sealed writ", "withdrawn"}
    assert reveals["The sealed writ"].audience_kind == "gm"
    assert reveals["withdrawn"].revoked_at is not None
    assert reveals["withdrawn"].targets == ["players"]

    assert (
        await _ok(await api("priya", "GET", f"/api/sessions/{first.id}/revealed")) == []
    )
    writ = await api(
        "priya", "GET", f"/api/campaigns/{new_id}/lore/{pages['The sealed writ'].id}"
    )
    assert writ.status_code == 403
