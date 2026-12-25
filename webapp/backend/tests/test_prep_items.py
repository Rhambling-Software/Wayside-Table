"""What a GM puts into a prep sheet, and the pins it shares with the shelf
(lane 6 PR 1b, #732, D39, P3, P10, P11).

* **Insert** keeps a tool's run, a wiki article or a rule in the sheet for
  good. Each lands in its section: a run under Generated, a rule under Rules &
  bestiary, a wiki article under Wiki (P10). Remove takes it off with an undo.
* **For later** is an item with no session (IS-352), made only by "Keep for
  later" (P11), and moved onto a sheet from Planning.
* **Pin** (D39) is one pin shared by the item and its shelf card. It rides
  every later sheet at once, but the shelves only from where the item reached
  one (P3): pinning an item already on this shelf, or Add to shelf on a pinned
  item or a carried block.

Every name here is invented for this file.
"""

import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.generation_result import GenerationResult
from app.models.lore_entry import LoreEntry, LoreType
from app.models.prep_item import PrepItem
from app.models.scene import Scene
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.shelf_pin import ShelfPin
from app.models.user import User
from tests.test_reference_search import make_entry, make_pack

# ── Helpers ──────────────────────────────────────────────────────────────────


def _items(session: Session) -> str:
    return f"/api/sessions/{session.id}/prep/items"


def _later(campaign: Campaign) -> str:
    return f"/api/campaigns/{campaign.id}/prep/later"


def _item(item_id: str) -> str:
    return f"/api/prep-items/{item_id}"


def _pin(session: Session, pin_id: str) -> str:
    return f"/api/sessions/{session.id}/prep/pins/{pin_id}"


async def _sheet(client: AsyncClient, session: Session) -> dict:
    resp = await client.get(f"/api/sessions/{session.id}/prep")
    assert resp.status_code == 200
    return resp.json()


async def _shelf(client: AsyncClient, session: Session) -> list[dict]:
    resp = await client.get(f"/api/sessions/{session.id}/shelf")
    assert resp.status_code == 200
    return resp.json()


async def _sessions(db: AsyncSession, campaign: Campaign, gm_user: User):
    sessions = [
        Session(
            campaign_id=campaign.id,
            title=title,
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.confirmed,
            confirmed_time=datetime.now(timezone.utc) + timedelta(days=7 * i),
            created_by=gm_user.id,
        )
        for i, title in enumerate(
            ("The coast road", "Sallow Reach", "Kettlebridge", "The sea-wall gate"),
            start=1,
        )
    ]
    db.add_all(sessions)
    await db.flush()
    return sessions


async def _run(
    db: AsyncSession,
    campaign: Campaign,
    *,
    status: str = "ready",
    session: Session | None = None,
) -> GenerationResult:
    run = GenerationResult(
        campaign_id=campaign.id,
        tool_id="description",
        params={"subject": "the assay yard at dusk"},
        output={"read_aloud": "Lamps sway over the assay yard; the scales creak."},
        status=status,
        session_id=session.id if session else None,
    )
    db.add(run)
    await db.flush()
    return run


async def _pike(db: AsyncSession, campaign: Campaign, gm_user: User) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Pike",
        body="A heron-necked ferryman who never gives his first name.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    return entry


async def _insert_pike(client, db, campaign, gm_user, session) -> dict:
    entry = await _pike(db, campaign, gm_user)
    resp = await client.post(
        _items(session), json={"kind": "lore", "lore_entry_id": str(entry.id)}
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


# ── Insert, and where it lands ───────────────────────────────────────────────


async def test_inserting_a_run_keeps_it_under_generated(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    (session, *_) = await _sessions(db, campaign, gm_user)
    run = await _run(db, campaign, session=session)

    resp = await gm_client.post(
        _items(session),
        json={"kind": "generation", "generation_result_id": str(run.id)},
    )

    assert resp.status_code == 201
    item = resp.json()
    assert item["section"] == "generated"
    assert item["session_id"] == str(session.id)
    assert item["generation_result_id"] == str(run.id)
    assert item["snapshot"]["tool_id"] == "description"
    assert item["pin"] is None
    assert item["on_shelf"] is False
    assert [i["id"] for i in (await _sheet(gm_client, session))["items"]] == [
        item["id"]
    ]


async def test_newest_is_at_the_bottom(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    (session, *_) = await _sessions(db, campaign, gm_user)
    first = await _run(db, campaign)
    second = await _run(db, campaign)
    for run in (first, second):
        await gm_client.post(
            _items(session),
            json={"kind": "generation", "generation_result_id": str(run.id)},
        )
    items = (await _sheet(gm_client, session))["items"]
    assert [i["generation_result_id"] for i in items] == [str(first.id), str(second.id)]


async def test_a_run_still_writing_or_from_another_campaign_is_refused(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    (session, *_) = await _sessions(db, campaign, gm_user)
    pending = await _run(db, campaign, status="pending")
    other = Campaign(name="Hollow & Ash", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    foreign = await _run(db, other)

    for run in (pending, foreign):
        resp = await gm_client.post(
            _items(session),
            json={"kind": "generation", "generation_result_id": str(run.id)},
        )
        assert resp.status_code == 422


async def test_a_wiki_article_lands_in_the_wiki_section_and_reads_live(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """P10(a): its own section, after Rules & bestiary."""
    (session, *_) = await _sessions(db, campaign, gm_user)
    item = await _insert_pike(gm_client, db, campaign, gm_user, session)
    assert item["section"] == "wiki"

    entry = await db.get(LoreEntry, uuid.UUID(item["lore_entry_id"]))
    entry.title = "Pike the Ferryman"
    await db.flush()
    (row,) = (await _sheet(gm_client, session))["items"]
    assert row["snapshot"]["title"] == "Pike the Ferryman"


async def test_a_rule_lands_under_rules(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    (session, *_) = await _sessions(db, campaign, gm_user)
    pack = await make_pack(db, key="tidewater-rules")
    rule = await make_entry(
        db,
        pack,
        slug="slack-water",
        name="Slack Water",
        kind="rule",
        summary="Between the tides, boats cross without a roll.",
        body_md="When the tide turns, a crossing takes no check.",
    )
    resp = await gm_client.post(
        _items(session), json={"kind": "rule", "reference_entry_id": str(rule.id)}
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["section"] == "rules"
    assert body["snapshot"]["title"] == "Slack Water"


async def test_a_note_is_written_by_the_gm(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    (session, *_) = await _sessions(db, campaign, gm_user)
    resp = await gm_client.post(
        _items(session),
        json={"kind": "note", "title": "Tolls", "text": "Two coppers a head."},
    )
    assert resp.status_code == 201
    assert resp.json()["section"] == "generated"
    assert resp.json()["snapshot"] == {
        "kind": "note",
        "title": "Tolls",
        "summary": "Two coppers a head.",
    }


async def test_inserting_the_same_article_twice_keeps_one(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    (session, *_) = await _sessions(db, campaign, gm_user)
    first = await _insert_pike(gm_client, db, campaign, gm_user, session)
    again = await gm_client.post(
        _items(session), json={"kind": "lore", "lore_entry_id": first["lore_entry_id"]}
    )
    assert again.json()["id"] == first["id"]
    assert len((await _sheet(gm_client, session))["items"]) == 1


async def test_a_source_is_required(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    (session, *_) = await _sessions(db, campaign, gm_user)
    assert (
        await gm_client.post(_items(session), json={"kind": "lore"})
    ).status_code == 422
    assert (
        await gm_client.post(_items(session), json={"kind": "handout"})
    ).status_code == 422


# ── Remove, with an undo ─────────────────────────────────────────────────────


async def test_remove_and_undo(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    (session, *_) = await _sessions(db, campaign, gm_user)
    item = await _insert_pike(gm_client, db, campaign, gm_user, session)

    removed = await gm_client.delete(_item(item["id"]))
    assert removed.status_code == 200
    assert removed.json()["removed_at"] is not None
    assert (await _sheet(gm_client, session))["items"] == []

    restored = await gm_client.post(f"{_item(item['id'])}/restore")
    assert restored.status_code == 200
    assert restored.json()["removed_at"] is None
    assert len((await _sheet(gm_client, session))["items"]) == 1


async def test_inserting_a_removed_article_again_puts_it_back(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    (session, *_) = await _sessions(db, campaign, gm_user)
    item = await _insert_pike(gm_client, db, campaign, gm_user, session)
    await gm_client.delete(_item(item["id"]))
    again = await gm_client.post(
        _items(session), json={"kind": "lore", "lore_entry_id": item["lore_entry_id"]}
    )
    assert again.json()["id"] == item["id"]
    assert again.json()["removed_at"] is None


async def test_removing_a_pinned_item_leaves_the_pin_carrying_it(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    first, second, *_ = await _sessions(db, campaign, gm_user)
    item = await _insert_pike(gm_client, db, campaign, gm_user, first)
    await gm_client.post(f"{_item(item['id'])}/pin")

    await gm_client.delete(_item(item["id"]))

    (carried,) = (await _sheet(gm_client, second))["carried"]
    assert carried["lore_entry_id"] == item["lore_entry_id"]
    assert carried["pinned"] is True


# ── For later (IS-352, P11) ──────────────────────────────────────────────────


async def test_keep_for_later_and_move_onto_a_sheet(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    (session, *_) = await _sessions(db, campaign, gm_user)
    run = await _run(db, campaign)

    kept = await gm_client.post(
        _later(campaign),
        json={"kind": "generation", "generation_result_id": str(run.id)},
    )
    assert kept.status_code == 201
    item = kept.json()
    assert item["session_id"] is None
    listed = await gm_client.get(_later(campaign))
    assert [i["id"] for i in listed.json()] == [item["id"]]

    moved = await gm_client.patch(
        _item(item["id"]), json={"session_id": str(session.id)}
    )
    assert moved.status_code == 200
    assert moved.json()["session_id"] == str(session.id)
    assert (await gm_client.get(_later(campaign))).json() == []
    assert [i["id"] for i in (await _sheet(gm_client, session))["items"]] == [
        item["id"]
    ]


async def test_a_moved_item_goes_below_what_the_sheet_has(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    (session, *_) = await _sessions(db, campaign, gm_user)

    async def insert(url: str) -> str:
        run = await _run(db, campaign)
        response = await gm_client.post(
            url, json={"kind": "generation", "generation_result_id": str(run.id)}
        )
        assert response.status_code == 201, response.text
        return response.json()["id"]

    # Kept first, so neither its age nor its old place puts it last.
    kept = await insert(_later(campaign))
    first = await insert(_items(session))
    second = await insert(_items(session))

    moved = await gm_client.patch(_item(kept), json={"session_id": str(session.id)})

    assert moved.status_code == 200
    items = (await _sheet(gm_client, session))["items"]
    assert [i["id"] for i in items] == [first, second, kept]


async def test_only_something_kept_for_later_moves(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    first, second, *_ = await _sessions(db, campaign, gm_user)
    item = await _insert_pike(gm_client, db, campaign, gm_user, first)
    resp = await gm_client.patch(_item(item["id"]), json={"session_id": str(second.id)})
    assert resp.status_code == 422


async def test_moving_onto_another_campaigns_session_is_refused(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    run = await _run(db, campaign)
    kept = (
        await gm_client.post(
            _later(campaign),
            json={"kind": "generation", "generation_result_id": str(run.id)},
        )
    ).json()
    other = Campaign(name="Hollow & Ash", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    (elsewhere, *_) = await _sessions(db, other, gm_user)
    resp = await gm_client.patch(
        _item(kept["id"]), json={"session_id": str(elsewhere.id)}
    )
    assert resp.status_code == 404


async def test_something_kept_for_later_cannot_be_pinned_or_shelved(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    run = await _run(db, campaign)
    kept = (
        await gm_client.post(
            _later(campaign),
            json={"kind": "generation", "generation_result_id": str(run.id)},
        )
    ).json()
    assert (await gm_client.post(f"{_item(kept['id'])}/pin")).status_code == 422
    assert (
        await gm_client.post(f"{_item(kept['id'])}/shelf", json={})
    ).status_code == 422


# ── Pin (D39, P3) ────────────────────────────────────────────────────────────


async def test_a_pinned_item_rides_the_sheets_but_no_shelf(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    first, second, third, _ = await _sessions(db, campaign, gm_user)
    item = await _insert_pike(gm_client, db, campaign, gm_user, first)

    pinned = await gm_client.post(f"{_item(item['id'])}/pin")

    assert pinned.status_code == 200
    pin = pinned.json()["pin"]
    assert pin["pinned"] is True
    assert pin["start"]["session_id"] == str(first.id)
    assert pin["shelf_start"] is None
    for later in (second, third):
        (carried,) = (await _sheet(gm_client, later))["carried"]
        assert carried["pin_id"] == pin["pin_id"]
        assert carried["on_shelf"] is False
        assert await _shelf(gm_client, later) == []
    # Pinning twice changes nothing.
    again = await gm_client.post(f"{_item(item['id'])}/pin")
    assert again.json()["pin"]["pin_id"] == pin["pin_id"]


async def test_pinning_an_item_already_on_this_shelf_carries_it_to_later_shelves(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    first, second, *_ = await _sessions(db, campaign, gm_user)
    item = await _insert_pike(gm_client, db, campaign, gm_user, first)
    await gm_client.post(
        f"/api/sessions/{first.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": item["lore_entry_id"]},
    )

    pinned = (await gm_client.post(f"{_item(item['id'])}/pin")).json()

    assert pinned["pin"]["shelf_start"]["session_id"] == str(first.id)
    assert pinned["on_shelf"] is True
    (card,) = await _shelf(gm_client, second)
    assert card["pin_origin_session_id"] == str(first.id)


async def test_add_to_shelf_on_a_pinned_item_files_it_and_carries_it(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    first, second, *_ = await _sessions(db, campaign, gm_user)
    scene = Scene(campaign_id=campaign.id, name="Sallow Reach ferry")
    db.add(scene)
    await db.flush()
    item = await _insert_pike(gm_client, db, campaign, gm_user, first)
    await gm_client.post(f"{_item(item['id'])}/pin")

    shelved = await gm_client.post(
        f"{_item(item['id'])}/shelf", json={"scene_id": str(scene.id)}
    )

    assert shelved.status_code == 200, shelved.text
    body = shelved.json()
    assert body["on_shelf"] is True
    assert body["pin"]["shelf_start"]["session_id"] == str(first.id)
    (here,) = await _shelf(gm_client, first)
    assert here["id"] == body["shelf_card_id"]
    assert here["scene_id"] == str(scene.id)
    (later,) = await _shelf(gm_client, second)
    # The carried card arrives in the pin's scene.
    assert later["scene_id"] == str(scene.id)


async def test_add_to_shelf_on_an_unpinned_item_is_one_card_here(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    first, second, *_ = await _sessions(db, campaign, gm_user)
    run = await _run(db, campaign, session=first)
    item = (
        await gm_client.post(
            _items(first),
            json={"kind": "generation", "generation_result_id": str(run.id)},
        )
    ).json()

    shelved = (await gm_client.post(f"{_item(item['id'])}/shelf", json={})).json()

    assert shelved["on_shelf"] is True
    assert shelved["pin"] is None
    (card,) = await _shelf(gm_client, first)
    assert card["generation_result_id"] == str(run.id)
    assert await _shelf(gm_client, second) == []
    # Again is the same card.
    again = (await gm_client.post(f"{_item(item['id'])}/shelf", json={})).json()
    assert again["shelf_card_id"] == shelved["shelf_card_id"]
    assert len(await _shelf(gm_client, first)) == 1


async def test_a_scene_of_another_campaign_is_refused(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    (first, *_) = await _sessions(db, campaign, gm_user)
    item = await _insert_pike(gm_client, db, campaign, gm_user, first)
    resp = await gm_client.post(
        f"{_item(item['id'])}/shelf", json={"scene_id": str(uuid.uuid4())}
    )
    assert resp.status_code == 422


async def test_add_to_shelf_on_a_carried_block_starts_the_shelves_there(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """Pinned on the first sheet, put on the shelf from the third: the second
    shelf never changes; the third and fourth carry it."""
    first, second, third, fourth = await _sessions(db, campaign, gm_user)
    item = await _insert_pike(gm_client, db, campaign, gm_user, first)
    pin_id = (await gm_client.post(f"{_item(item['id'])}/pin")).json()["pin"]["pin_id"]

    resp = await gm_client.post(f"{_pin(third, pin_id)}/shelf", json={})

    assert resp.status_code == 200, resp.text
    (carried,) = resp.json()["carried"]
    assert carried["on_shelf"] is True
    assert carried["shelf_start"]["session_id"] == str(third.id)
    assert await _shelf(gm_client, first) == []
    assert await _shelf(gm_client, second) == []
    assert len(await _shelf(gm_client, third)) == 1
    assert len(await _shelf(gm_client, fourth)) == 1


async def test_a_pin_not_riding_this_sheet_is_not_found_here(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    first, second, *_ = await _sessions(db, campaign, gm_user)
    item = await _insert_pike(gm_client, db, campaign, gm_user, second)
    pin_id = (await gm_client.post(f"{_item(item['id'])}/pin")).json()["pin"]["pin_id"]
    # The first session is before the pin's start.
    assert (
        await gm_client.post(f"{_pin(first, pin_id)}/shelf", json={})
    ).status_code == 404
    assert (await gm_client.post(f"{_pin(first, pin_id)}/unpin")).status_code == 404
    assert (
        await gm_client.post(f"/api/sessions/{first.id}/prep/pins/{uuid.uuid4()}/unpin")
    ).status_code == 404


# ── Unpin, and Pin again ─────────────────────────────────────────────────────


async def test_unpinning_a_carried_block_stops_it_after_this_sheet(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """ "Unpinned Pike · He stays on Sessions 1 to 2 and will not be carried to
    Session 3. [Undo]", and the block offers Pin again."""
    first, second, third, _ = await _sessions(db, campaign, gm_user)
    item = await _insert_pike(gm_client, db, campaign, gm_user, first)
    pin_id = (await gm_client.post(f"{_item(item['id'])}/pin")).json()["pin"]["pin_id"]

    unpinned = await gm_client.post(f"{_pin(second, pin_id)}/unpin")

    assert unpinned.status_code == 200
    (here,) = unpinned.json()["carried"]
    assert here["pinned"] is False
    assert here["end"]["session_id"] == str(second.id)
    assert (await _sheet(gm_client, third))["carried"] == []

    again = await gm_client.post(f"{_pin(second, pin_id)}/pin-again")
    assert again.status_code == 200
    assert again.json()["carried"][0]["pinned"] is True
    (back,) = (await _sheet(gm_client, third))["carried"]
    # The same pin: D39's one pin.
    assert back["pin_id"] == pin_id


async def test_unpinning_drops_the_later_shelves_cards(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    first, second, third, _ = await _sessions(db, campaign, gm_user)
    item = await _insert_pike(gm_client, db, campaign, gm_user, first)
    await gm_client.post(f"{_item(item['id'])}/pin")
    await gm_client.post(f"{_item(item['id'])}/shelf", json={})
    assert len(await _shelf(gm_client, third)) == 1

    unpinned = await gm_client.post(f"{_item(item['id'])}/unpin")

    assert unpinned.status_code == 200
    assert unpinned.json()["pin"]["pinned"] is False
    assert len(await _shelf(gm_client, first)) == 1
    assert await _shelf(gm_client, second) == []
    assert await _shelf(gm_client, third) == []

    # Pin again on the item reopens the same pin.
    again = (await gm_client.post(f"{_item(item['id'])}/pin")).json()
    assert again["pin"]["pinned"] is True
    assert len(await _shelf(gm_client, third)) == 1
    pins = await db.scalars(select(ShelfPin).where(ShelfPin.campaign_id == campaign.id))
    assert len(pins.all()) == 1


# ── Who may ──────────────────────────────────────────────────────────────────


async def test_items_are_the_gms(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    (session, *_) = await _sessions(db, campaign_with_player, gm_user)
    entry = await _pike(db, campaign_with_player, gm_user)
    item = PrepItem(
        campaign_id=campaign_with_player.id,
        session_id=session.id,
        section="wiki",
        kind="lore",
        lore_entry_id=entry.id,
        snapshot={"kind": "lore", "title": "Pike"},
    )
    db.add(item)
    await db.flush()

    assert (
        await player_client.post(
            _items(session), json={"kind": "lore", "lore_entry_id": str(entry.id)}
        )
    ).status_code == 403
    assert (await player_client.delete(_item(str(item.id)))).status_code == 403
    assert (await player_client.post(f"{_item(str(item.id))}/pin")).status_code == 403
    assert (await player_client.get(_later(campaign_with_player))).status_code == 403


async def test_a_missing_item_is_a_404(gm_client: AsyncClient):
    missing = _item(str(uuid.uuid4()))
    assert (await gm_client.delete(missing)).status_code == 404
    assert (await gm_client.post(f"{missing}/pin")).status_code == 404


async def test_items_do_not_move_the_sheets_version(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """Autosave's version is for what the GM types; putting things in the
    sheet is not a conflict with another window's typing."""
    (session, *_) = await _sessions(db, campaign, gm_user)
    await gm_client.patch(
        f"/api/sessions/{session.id}/prep",
        json={"want": "A chase.", "expected_version": 0},
    )
    item = await _insert_pike(gm_client, db, campaign, gm_user, session)
    await gm_client.post(f"{_item(item['id'])}/pin")
    assert (await _sheet(gm_client, session))["version"] == 1


async def test_a_deleted_page_is_no_longer_read_for_its_prep_line(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """#1600: the line keeps what was saved with it, not the binned page."""
    session = (await _sessions(db, campaign, gm_user))[0]
    saved = await _insert_pike(gm_client, db, campaign, gm_user, session)
    page = await db.get(LoreEntry, uuid.UUID(saved["lore_entry_id"]))
    page.title, page.deleted_at = "Pike the Drowned", datetime.now(timezone.utc)
    await db.flush()

    (item,) = (await _sheet(gm_client, session))["items"]

    assert item["snapshot"] == saved["snapshot"]
