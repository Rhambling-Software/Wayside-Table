"""The campaign-wide Planning page's server (lane 6 PR 3, #732, PREP-4).

* **``GET /campaigns/{id}/planning``** is the page in one read: the sessions
  ahead and what their sheets hold, everything pinned and what it rides, the
  scene library, the arcs, the open quests and For later.
* **Unpin from Planning** (P8(a)) stops a pin at the last session played or
  being played: the upcoming sheets and shelves drop it, the played ones keep
  it, and the answer names the session for the undo banner.
* **"Prep · Session n"**: the campaign list names the session a GM would prep
  next, by the same rule as the top of Sessions ahead.
* **This week's** prep line counts the beats and says whether the plan is
  drafted.

Every name here is invented for this file.
"""

import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_arc import ArcStatus, CampaignArc
from app.models.lore_entry import LoreEntry, LoreType
from app.models.plot_thread import QuestStatus
from app.models.prep_item import PrepItem
from app.models.prep_sheet import PrepSheet
from app.models.quest import QuestDetails
from app.models.scene import Scene
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.shelf_card import ShelfCard
from app.models.shelf_pin import ShelfPin
from app.models.user import User

NOW = datetime.now(timezone.utc)


# ── Helpers ──────────────────────────────────────────────────────────────────


def _planning(campaign: Campaign) -> str:
    return f"/api/campaigns/{campaign.id}/planning"


def _pin_url(campaign: Campaign, pin_id) -> str:
    return f"/api/campaigns/{campaign.id}/pins/{pin_id}"


async def _read(client: AsyncClient, campaign: Campaign) -> dict:
    resp = await client.get(_planning(campaign))
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _session(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    title: str,
    *,
    status: SessionStatus = SessionStatus.confirmed,
    days: int | None = 7,
    mode: SchedulingMode = SchedulingMode.direct,
    beat_notes: str | None = None,
) -> Session:
    session = Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=mode,
        status=status,
        confirmed_time=NOW + timedelta(days=days) if days is not None else None,
        created_by=gm_user.id,
        beat_notes=beat_notes,
    )
    db.add(session)
    await db.flush()
    return session


async def _four(db: AsyncSession, campaign: Campaign, gm_user: User):
    """Two evenings played, one confirmed ahead, one proposed after it."""
    return (
        await _session(
            db,
            campaign,
            gm_user,
            "The salt stair",
            status=SessionStatus.completed,
            days=-14,
        ),
        await _session(
            db,
            campaign,
            gm_user,
            "Brine and lantern",
            status=SessionStatus.completed,
            days=-7,
        ),
        await _session(db, campaign, gm_user, "The weir-keeper", days=7),
        await _session(
            db, campaign, gm_user, "Low water", status=SessionStatus.proposed, days=14
        ),
    )


async def _lore(db: AsyncSession, campaign: Campaign, gm_user: User, title: str):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title=title,
        body="Keeps the eel-weir and counts every boat that passes it.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    return entry


async def _shelf(client: AsyncClient, session: Session) -> list[dict]:
    resp = await client.get(f"/api/sessions/{session.id}/shelf")
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _table_pin(
    client: AsyncClient, db: AsyncSession, campaign, gm_user, session, title
) -> tuple[LoreEntry, str]:
    """A wiki card put on *session*'s shelf and pinned there, at the table."""
    entry = await _lore(db, campaign, gm_user, title)
    card = await client.post(
        f"/api/sessions/{session.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    assert card.status_code == 201, card.text
    pinned = await client.post(
        f"/api/sessions/{session.id}/shelf/{card.json()['id']}/pin"
    )
    assert pinned.status_code == 200, pinned.text
    pin = await db.scalar(select(ShelfPin).where(ShelfPin.lore_entry_id == entry.id))
    return entry, str(pin.id)


def _has(cards: list[dict], entry: LoreEntry) -> bool:
    return any(c["lore_entry_id"] == str(entry.id) for c in cards)


# ── The read ─────────────────────────────────────────────────────────────────


async def test_an_empty_campaign_reads_as_the_empty_page(
    gm_client: AsyncClient, campaign: Campaign
):
    body = await _read(gm_client, campaign)

    assert body["campaign"] == {"id": str(campaign.id), "name": campaign.name}
    for part in (
        "sessions_ahead",
        "pins",
        "ended_pins",
        "scenes",
        "arcs",
        "quests",
        "later",
    ):
        assert body[part] == [], part


async def test_sessions_ahead_are_the_ones_to_come_soonest_first(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Being played first, then by date, then the undated; nothing played or
    called off."""
    await _session(
        db, campaign, gm_user, "Gone by", status=SessionStatus.completed, days=-3
    )
    await _session(
        db, campaign, gm_user, "Called off", status=SessionStatus.cancelled, days=2
    )
    undated = await _session(
        db,
        campaign,
        gm_user,
        "When the tide allows",
        status=SessionStatus.proposed,
        days=None,
        mode=SchedulingMode.vote,
    )
    later = await _session(db, campaign, gm_user, "The weir-keeper", days=14)
    sooner = await _session(
        db,
        campaign,
        gm_user,
        "Brine and lantern",
        status=SessionStatus.proposed,
        days=5,
    )
    live = await _session(
        db, campaign, gm_user, "Tonight", status=SessionStatus.in_progress, days=0
    )

    ahead = (await _read(gm_client, campaign))["sessions_ahead"]

    assert [s["id"] for s in ahead] == [
        str(live.id),
        str(sooner.id),
        str(later.id),
        str(undated.id),
    ]
    assert ahead[1]["number"] == sooner.number
    assert ahead[1]["title"] == "Brine and lantern"
    assert ahead[1]["status"] == "proposed"
    assert ahead[3]["confirmed_time"] is None
    assert ahead[3]["scheduling_mode"] == "vote"


async def test_a_session_ahead_says_what_its_sheet_holds(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """ "3 beats · the plan drafted · 5 cards on the shelf", or "Nothing yet".
    A pin riding the shelf is counted before anyone has opened it, and the
    read puts nothing on a shelf."""
    played = await _session(
        db, campaign, gm_user, "The salt stair", status=SessionStatus.completed, days=-7
    )
    busy = await _session(
        db,
        campaign,
        gm_user,
        "The weir-keeper",
        days=7,
        beat_notes="Open at the weir\n\n  \nThe eel-count is wrong\nOswin lies",
    )
    empty = await _session(db, campaign, gm_user, "Low water", days=14)
    db.add(
        PrepSheet(
            campaign_id=campaign.id,
            session_id=busy.id,
            plan={"strong_start": "The weir gate is open at dawn."},
        )
    )
    db.add(
        PrepItem(
            campaign_id=campaign.id,
            session_id=busy.id,
            section="generated",
            kind="note",
            snapshot={"kind": "note", "title": "Tolls"},
        )
    )
    db.add(
        PrepItem(
            campaign_id=campaign.id,
            session_id=busy.id,
            section="generated",
            kind="note",
            snapshot={"kind": "note", "title": "Removed"},
            removed_at=NOW,
        )
    )
    db.add(
        ShelfCard(
            session_id=busy.id,
            card_kind="note",
            snapshot={"kind": "note", "title": "The toll-board"},
            position={},
        )
    )
    db.add(
        ShelfCard(
            session_id=busy.id,
            card_kind="note",
            snapshot={"kind": "note", "title": "Taken off"},
            position={},
            removed_at=NOW,
        )
    )
    await db.flush()
    # Pinned at the table two weeks ago; nobody has opened either shelf since.
    await _table_pin(gm_client, db, campaign, gm_user, played, "Oswin Tarr")
    cards_before = await db.scalar(select(func.count()).select_from(ShelfCard))

    ahead = (await _read(gm_client, campaign))["sessions_ahead"]

    by_id = {s["id"]: s for s in ahead}
    assert {
        k: by_id[str(busy.id)][k]
        for k in ("beats", "plan_drafted", "has_sheet", "items", "shelf_cards")
    } == {
        "beats": 3,
        "plan_drafted": True,
        "has_sheet": True,
        "items": 1,
        "shelf_cards": 2,
    }
    assert {
        k: by_id[str(empty.id)][k]
        for k in ("beats", "plan_drafted", "has_sheet", "items", "shelf_cards")
    } == {
        "beats": 0,
        "plan_drafted": False,
        "has_sheet": False,
        "items": 0,
        "shelf_cards": 1,
    }
    assert await db.scalar(select(func.count()).select_from(ShelfCard)) == cards_before


async def test_pins_say_what_they_ride(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """ "On the sheets" for a pin made on a sheet; "on the sheets and the
    shelf" once it reached one (P3). An ended pin is listed apart, with its
    span: "Ended: …, carried Sessions 8–11"."""
    s1, s2, s3, _ = await _four(db, campaign, gm_user)
    weir, table_pin = await _table_pin(
        gm_client, db, campaign, gm_user, s1, "The weir-keeper"
    )
    sheet_only = ShelfPin(
        campaign_id=campaign.id,
        card_kind="note",
        snapshot={"kind": "note", "title": "The eel-count"},
        start_session_id=s3.id,
        shelf_start_session_id=None,
    )
    ended = ShelfPin(
        campaign_id=campaign.id,
        card_kind="note",
        snapshot={"kind": "note", "title": "Captain Hesk"},
        start_session_id=s1.id,
        shelf_start_session_id=s1.id,
        end_session_id=s2.id,
    )
    db.add_all([sheet_only, ended])
    await db.flush()
    weir.title = "Veyra Moss, weir-keeper"
    await db.flush()

    body = await _read(gm_client, campaign)

    pins = {p["pin_id"]: p for p in body["pins"]}
    assert list(pins) == [table_pin, str(sheet_only.id)]
    table = body["pins"][0]
    assert table["title"] == "Veyra Moss, weir-keeper"  # a wiki pin reads live
    assert table["card_kind"] == "lore"
    assert table["start"]["number"] == s1.number
    assert table["end"] is None
    assert table["pinned"] is True
    assert table["on_shelf"] is True
    sheet = pins[str(sheet_only.id)]
    assert sheet["title"] == "The eel-count"
    assert sheet["on_shelf"] is False
    assert sheet["shelf_start"] is None

    (gone,) = body["ended_pins"]
    assert gone["pin_id"] == str(ended.id)
    assert gone["title"] == "Captain Hesk"
    assert gone["pinned"] is False
    assert (gone["start"]["number"], gone["end"]["number"]) == (s1.number, s2.number)


async def test_scenes_say_where_their_cards_are_and_what_they_were_made_for(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """ "Sessions 13–14 · 3 cards", "Made for Session 14 · empty"."""
    s1, s2, s3, _ = await _four(db, campaign, gm_user)
    weir = Scene(campaign_id=campaign.id, name="The eel-weir", sort=0)
    gone = Scene(campaign_id=campaign.id, name="The old ferry", sort=2, deleted_at=NOW)
    db.add_all([weir, gone])
    await db.flush()
    for session, removed in ((s2, None), (s3, None), (s3, None), (s1, NOW)):
        db.add(
            ShelfCard(
                session_id=session.id,
                card_kind="note",
                snapshot={"kind": "note", "title": "A card"},
                position={},
                scene_id=weir.id,
                removed_at=removed,
            )
        )
    await db.flush()
    made = await gm_client.post(
        f"/api/campaigns/{campaign.id}/scenes",
        json={"name": "The toll-house", "session_id": str(s3.id)},
    )
    assert made.status_code == 201, made.text
    assert made.json()["made_for_session_id"] == str(s3.id)

    scenes = (await _read(gm_client, campaign))["scenes"]

    assert [s["name"] for s in scenes] == ["The eel-weir", "The toll-house"]
    first, second = scenes
    assert [ref["number"] for ref in first["sessions"]] == [s2.number, s3.number]
    assert first["total_cards"] == 3
    assert first["made_for"] is None
    assert second["sessions"] == []
    assert second["total_cards"] == 0
    assert second["made_for"]["session_id"] == str(s3.id)
    assert second["made_for"]["number"] == s3.number


async def test_a_scene_cannot_be_made_for_another_campaigns_session(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    other = Campaign(name="Hollowmere", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    elsewhere = await _session(db, other, gm_user, "Elsewhere")

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/scenes",
        json={"name": "The toll-house", "session_id": str(elsewhere.id)},
    )
    assert resp.status_code == 404


async def test_the_arcs_and_the_open_quests(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    db.add_all(
        [
            CampaignArc(
                campaign_id=campaign.id,
                title="The counted boats",
                status=ArcStatus.active,
                sort_order=2,
            ),
            CampaignArc(
                campaign_id=campaign.id,
                title="The half-drowned bell",
                status=ArcStatus.planned,
                sort_order=1,
            ),
            CampaignArc(
                campaign_id=campaign.id,
                title="A deleted arc",
                sort_order=0,
                deleted_at=NOW,
            ),
        ]
    )
    await db.flush()

    quests = [
        LoreEntry(
            campaign_id=campaign.id,
            entry_type=LoreType.quest,
            title="Find who moved the weir-stones",
            body="",
            audience_kind="gm",
        ),
        LoreEntry(
            campaign_id=campaign.id,
            entry_type=LoreType.quest,
            title="A rumour of a second weir",
            body="",
            audience_kind="gm",
        ),
        LoreEntry(
            campaign_id=campaign.id,
            entry_type=LoreType.quest,
            title="Deliver the toll-book",
            body="",
            audience_kind="gm",
        ),
    ]
    db.add_all(quests)
    await db.flush()
    db.add_all(
        [
            QuestDetails(lore_entry_id=quests[0].id, status=QuestStatus.active),
            QuestDetails(lore_entry_id=quests[1].id, status=QuestStatus.rumored),
            QuestDetails(lore_entry_id=quests[2].id, status=QuestStatus.completed),
        ]
    )
    await db.flush()

    body = await _read(gm_client, campaign)

    assert [a["title"] for a in body["arcs"]] == [
        "The half-drowned bell",
        "The counted boats",
    ]
    assert body["arcs"][0]["status"] == "planned"
    assert sorted(q["title"] for q in body["quests"]) == [
        "A rumour of a second weir",
        "Find who moved the weir-stones",
    ]


async def test_for_later_is_on_the_page(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    kept = await gm_client.post(
        f"/api/campaigns/{campaign.id}/prep/later",
        json={"kind": "note", "title": "Weir tolls", "text": "A copper a hull."},
    )
    assert kept.status_code == 201

    (item,) = (await _read(gm_client, campaign))["later"]
    assert item["id"] == kept.json()["id"]
    assert item["session_id"] is None


async def test_nothing_on_the_page_talks_about_foundry(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """P2(a): no pairing, no map, no "Foundry connected" until v5.0.0."""
    await _four(db, campaign, gm_user)
    db.add(Scene(campaign_id=campaign.id, name="The eel-weir", sort=0))
    await db.flush()

    body = await _read(gm_client, campaign)

    def keys(value):
        if isinstance(value, dict):
            for key, inner in value.items():
                yield key
                yield from keys(inner)
        elif isinstance(value, list):
            for inner in value:
                yield from keys(inner)

    assert not [k for k in keys(body) if "foundry" in k.lower() or "map" in k.lower()]


async def test_planning_is_not_a_players(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    assert (await player_client.get(_planning(campaign_with_player))).status_code == 403


async def test_planning_is_every_gms(
    db: AsyncSession, campaign: Campaign, player_client: AsyncClient, player_user
):
    """P7: every GM of the campaign, not only whoever made it."""
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.gm
        )
    )
    await db.flush()
    assert (await player_client.get(_planning(campaign))).status_code == 200


# ── Unpin from Planning (P8) ─────────────────────────────────────────────────


async def test_unpin_stops_at_the_last_session_played(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """P8(a): the played sessions keep it; every upcoming sheet and shelf
    drops it; the answer names where it stopped, for the undo banner."""
    s1, s2, s3, s4 = await _four(db, campaign, gm_user)
    weir, pin_id = await _table_pin(gm_client, db, campaign, gm_user, s1, "Veyra Moss")
    for session in (s1, s2, s3, s4):
        assert _has(await _shelf(gm_client, session), weir)

    resp = await gm_client.post(f"{_pin_url(campaign, pin_id)}/unpin")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["stopped_at"]["session_id"] == str(s2.id)
    assert body["stopped_at"]["number"] == s2.number
    assert body["pin"]["pinned"] is False
    assert body["pin"]["end"]["session_id"] == str(s2.id)
    assert _has(await _shelf(gm_client, s1), weir)
    assert _has(await _shelf(gm_client, s2), weir)
    assert not _has(await _shelf(gm_client, s3), weir)
    assert not _has(await _shelf(gm_client, s4), weir)
    sheet3 = (await gm_client.get(f"/api/sessions/{s3.id}/prep")).json()
    assert sheet3["carried"] == []
    sheet2 = (await gm_client.get(f"/api/sessions/{s2.id}/prep")).json()
    assert [c["pin_id"] for c in sheet2["carried"]] == [pin_id]

    planning = await _read(gm_client, campaign)
    assert planning["pins"] == []
    assert [p["pin_id"] for p in planning["ended_pins"]] == [pin_id]


async def test_a_session_being_played_counts_as_played(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    s1, s2, s3, s4 = await _four(db, campaign, gm_user)
    s3.status = SessionStatus.in_progress
    await db.flush()
    weir, pin_id = await _table_pin(gm_client, db, campaign, gm_user, s1, "Veyra Moss")
    for session in (s3, s4):
        await _shelf(gm_client, session)

    body = (await gm_client.post(f"{_pin_url(campaign, pin_id)}/unpin")).json()

    assert body["stopped_at"]["session_id"] == str(s3.id)
    assert _has(await _shelf(gm_client, s3), weir)
    assert not _has(await _shelf(gm_client, s4), weir)


async def test_a_pin_made_ahead_of_play_stops_at_its_own_sheet(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Pinned on the next session's sheet and put on its shelf: there is no
    played session after it to stop at, so it stops where it was pinned, as
    unpinning on that sheet would. What the GM put on that shelf stays."""
    s1, s2, s3, s4 = await _four(db, campaign, gm_user)
    entry = await _lore(db, campaign, gm_user, "Oswin Tarr")
    item = await gm_client.post(
        f"/api/sessions/{s3.id}/prep/items",
        json={"kind": "lore", "lore_entry_id": str(entry.id)},
    )
    item_id = item.json()["id"]
    assert (await gm_client.post(f"/api/prep-items/{item_id}/pin")).status_code == 200
    assert (
        await gm_client.post(f"/api/prep-items/{item_id}/shelf", json={})
    ).status_code == 200
    assert _has(await _shelf(gm_client, s4), entry)
    pin_id = str((await db.get(PrepItem, uuid.UUID(item_id))).pin_id)

    body = (await gm_client.post(f"{_pin_url(campaign, pin_id)}/unpin")).json()

    assert body["stopped_at"]["session_id"] == str(s3.id)
    assert _has(await _shelf(gm_client, s3), entry)
    assert not _has(await _shelf(gm_client, s4), entry)
    sheet4 = (await gm_client.get(f"/api/sessions/{s4.id}/prep")).json()
    assert sheet4["carried"] == []


async def test_with_nothing_played_it_stops_where_it_was_pinned(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    first = await _session(db, campaign, gm_user, "The weir-keeper", days=7)
    second = await _session(db, campaign, gm_user, "Low water", days=14)
    weir, pin_id = await _table_pin(
        gm_client, db, campaign, gm_user, first, "Veyra Moss"
    )
    await _shelf(gm_client, second)

    body = (await gm_client.post(f"{_pin_url(campaign, pin_id)}/unpin")).json()

    assert body["stopped_at"]["session_id"] == str(first.id)
    assert not _has(await _shelf(gm_client, second), weir)


async def test_unpinning_twice_changes_nothing_and_undo_pins_again(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    s1, s2, s3, s4 = await _four(db, campaign, gm_user)
    weir, pin_id = await _table_pin(gm_client, db, campaign, gm_user, s1, "Veyra Moss")
    first = (await gm_client.post(f"{_pin_url(campaign, pin_id)}/unpin")).json()

    # Played on since: a second Unpin does not move where it stopped.
    s3.status = SessionStatus.completed
    await db.flush()
    again = (await gm_client.post(f"{_pin_url(campaign, pin_id)}/unpin")).json()
    assert again["stopped_at"] == first["stopped_at"]

    undo = await gm_client.post(f"{_pin_url(campaign, pin_id)}/pin-again")
    assert undo.status_code == 200, undo.text
    assert undo.json()["pinned"] is True
    assert undo.json()["end"] is None
    assert _has(await _shelf(gm_client, s4), weir)
    assert [p["pin_id"] for p in (await _read(gm_client, campaign))["pins"]] == [pin_id]


async def test_another_campaigns_pin_is_not_found(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    other = Campaign(name="Hollowmere", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    db.add(CampaignMember(campaign_id=other.id, user_id=gm_user.id, role=MemberRole.gm))
    elsewhere = await _session(db, other, gm_user, "Elsewhere")
    _, pin_id = await _table_pin(gm_client, db, other, gm_user, elsewhere, "Hesk")

    for action in ("unpin", "pin-again"):
        resp = await gm_client.post(f"{_pin_url(campaign, pin_id)}/{action}")
        assert resp.status_code == 404
    assert (
        await gm_client.post(f"{_pin_url(campaign, uuid.uuid4())}/unpin")
    ).status_code == 404


async def test_unpinning_from_planning_is_the_gms(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.post(
        f"{_pin_url(campaign_with_player, uuid.uuid4())}/unpin"
    )
    assert resp.status_code == 403


# ── "Prep · Session n" on the campaign list ──────────────────────────────────


async def _prep_session(client: AsyncClient, campaign: Campaign):
    resp = await client.get("/api/campaigns")
    assert resp.status_code == 200
    (row,) = [c for c in resp.json() if c["id"] == str(campaign.id)]
    return row["prep_session"]


async def test_the_campaign_list_names_the_session_to_prep(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    assert await _prep_session(gm_client, campaign) is None

    await _session(
        db, campaign, gm_user, "Gone by", status=SessionStatus.completed, days=-2
    )
    await _session(
        db, campaign, gm_user, "Called off", status=SessionStatus.cancelled, days=1
    )
    await _session(
        db,
        campaign,
        gm_user,
        "Undated",
        status=SessionStatus.proposed,
        days=None,
        mode=SchedulingMode.vote,
    )
    assert (await _prep_session(gm_client, campaign))["title"] == "Undated"

    await _session(db, campaign, gm_user, "Later", days=14)
    soonest = await _session(
        db, campaign, gm_user, "Soonest", status=SessionStatus.proposed, days=4
    )
    assert await _prep_session(gm_client, campaign) == {
        "id": str(soonest.id),
        "number": soonest.number,
        "title": "Soonest",
    }

    live = await _session(
        db, campaign, gm_user, "Tonight", status=SessionStatus.in_progress, days=0
    )
    assert (await _prep_session(gm_client, campaign))["id"] == str(live.id)
    # The top of Sessions ahead, always.
    ahead = (await _read(gm_client, campaign))["sessions_ahead"]
    assert ahead[0]["id"] == str(live.id)


async def test_a_player_is_not_given_a_session_to_prep(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    await _session(db, campaign_with_player, gm_user, "The weir-keeper")
    assert await _prep_session(player_client, campaign_with_player) is None


async def test_an_archived_campaign_has_no_session_to_prep(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _session(db, campaign, gm_user, "The weir-keeper")
    campaign.is_archived = True
    await db.flush()
    assert await _prep_session(gm_client, campaign) is None


# ── This week's prep line ────────────────────────────────────────────────────


async def test_this_weeks_prep_line_counts_the_beats_and_the_plan(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    session = await _session(
        db,
        campaign,
        gm_user,
        "The weir-keeper",
        days=3,
        beat_notes="Open at the weir\nThe eel-count is wrong\n",
    )
    db.add(
        PrepSheet(
            campaign_id=campaign.id,
            session_id=session.id,
            plan={"strong_start": "Dawn at the weir gate."},
        )
    )
    await db.flush()

    prep = (await gm_client.get(f"/api/campaigns/{campaign.id}/this-week")).json()[
        "gm"
    ]["prep"]

    assert prep["beats"] == 2
    assert prep["plan_drafted"] is True
    assert prep["has_sheet"] is True
    assert prep["has_beat_notes"] is True
