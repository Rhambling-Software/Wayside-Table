"""A pin's shelf start (lane 6 PR 1a, #732, D39, P3).

D39 makes a prep sheet and the shelf share one pin, and P3's answer (a) is
that a pin always rides the later **sheets** but rides the later **shelves**
only from its shelf start: the session where it first reached a shelf. A pin
made at the table starts both at once, exactly as before. A pin made on a
sheet has no shelf start until the GM puts it on a shelf, and it never sprays
cards onto the shelves in between, including shelves already played.

These cover ``reconcile_pins`` (which fills a shelf), the table's pin, and the
two readers that ask where a carried card came from: the cancel prune and the
cold open's carried count.
"""

from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.shelf_card import ShelfCard
from app.models.shelf_pin import ShelfPin
from app.models.user import User
from app.services import shelf_service


def _session(campaign: Campaign, gm_user: User, *, days: int, title: str) -> Session:
    return Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=days),
        created_by=gm_user.id,
    )


async def _four_sessions(db: AsyncSession, campaign: Campaign, gm_user: User):
    sessions = [
        _session(campaign, gm_user, days=7 * i, title=title)
        for i, title in enumerate(
            ("The coast road", "Sallow Reach", "Kettlebridge", "The sea-wall gate"),
            start=1,
        )
    ]
    db.add_all(sessions)
    await db.flush()
    return sessions


async def _wiki_npc(db: AsyncSession, campaign: Campaign, gm_user: User) -> LoreEntry:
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


async def _pin(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    entry: LoreEntry,
    *,
    start: Session,
    shelf_start: Session | None,
    end: Session | None = None,
) -> ShelfPin:
    pin = ShelfPin(
        campaign_id=campaign.id,
        card_kind="lore",
        lore_entry_id=entry.id,
        snapshot={"kind": "lore", "title": entry.title},
        start_session_id=start.id,
        shelf_start_session_id=shelf_start.id if shelf_start else None,
        end_session_id=end.id if end else None,
        created_by=gm_user.id,
    )
    db.add(pin)
    await db.flush()
    return pin


async def _shelf(client: AsyncClient, session: Session) -> list[dict]:
    resp = await client.get(f"/api/sessions/{session.id}/shelf")
    assert resp.status_code == 200
    return resp.json()


async def test_a_pin_made_at_the_table_rides_the_shelves_from_there(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    first, second, *_ = await _four_sessions(db, campaign, gm_user)
    entry = await _wiki_npc(db, campaign, gm_user)
    added = await gm_client.post(
        f"/api/sessions/{first.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    pinned = await gm_client.post(
        f"/api/sessions/{first.id}/shelf/{added.json()['id']}/pin"
    )
    assert pinned.status_code == 200

    pin = await db.scalar(select(ShelfPin).where(ShelfPin.lore_entry_id == entry.id))
    assert pin.start_session_id == first.id
    assert pin.shelf_start_session_id == first.id
    assert [c["lore_entry_id"] for c in await _shelf(gm_client, second)] == [
        str(entry.id)
    ]


async def test_a_sheet_only_pin_never_reaches_a_shelf(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """Pike travels with the party on the sheets, with Add to shelf unpressed:
    no shelf gets him, the pin's own session included."""
    sessions = await _four_sessions(db, campaign, gm_user)
    entry = await _wiki_npc(db, campaign, gm_user)
    await _pin(db, campaign, gm_user, entry, start=sessions[0], shelf_start=None)

    for session in sessions:
        assert await _shelf(gm_client, session) == []
    cards = await db.scalars(
        select(ShelfCard).where(ShelfCard.lore_entry_id == entry.id)
    )
    assert cards.all() == []


async def test_a_pin_rides_the_shelves_only_from_its_shelf_start(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """Pinned on the first sheet, put on the shelf at the third: the first two
    shelves never change, and the third and fourth carry it."""
    first, second, third, fourth = await _four_sessions(db, campaign, gm_user)
    entry = await _wiki_npc(db, campaign, gm_user)
    await _pin(db, campaign, gm_user, entry, start=first, shelf_start=third)

    assert await _shelf(gm_client, first) == []
    assert await _shelf(gm_client, second) == []
    for session in (third, fourth):
        cards = await _shelf(gm_client, session)
        assert [c["lore_entry_id"] for c in cards] == [str(entry.id)]
        assert cards[0]["pinned"] is True
        # The pin's origin is still where it was pinned, on the sheet.
        assert cards[0]["pin_origin_session_id"] == str(first.id)


async def test_an_ended_pin_stops_at_its_end_whatever_its_shelf_start(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    first, second, third, fourth = await _four_sessions(db, campaign, gm_user)
    entry = await _wiki_npc(db, campaign, gm_user)
    await _pin(db, campaign, gm_user, entry, start=first, shelf_start=second, end=third)

    assert await _shelf(gm_client, first) == []
    assert len(await _shelf(gm_client, second)) == 1
    assert len(await _shelf(gm_client, third)) == 1
    assert await _shelf(gm_client, fourth) == []


async def test_cancelling_keeps_a_card_whose_pin_reached_the_shelf_there(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """The shelf start is where the GM put the item on a shelf, so its card
    there is the GM's own work, like a card pinned there: a cancel keeps it."""
    first, second, third, _ = await _four_sessions(db, campaign, gm_user)
    entry = await _wiki_npc(db, campaign, gm_user)
    await _pin(db, campaign, gm_user, entry, start=first, shelf_start=second)
    assert len(await _shelf(gm_client, second)) == 1
    assert len(await _shelf(gm_client, third)) == 1

    await shelf_service.prune_shelf_on_cancel(db, second)
    await shelf_service.prune_shelf_on_cancel(db, third)
    await db.flush()

    kept = await db.scalars(
        select(ShelfCard.session_id).where(ShelfCard.lore_entry_id == entry.id)
    )
    # The third session's card only rode in, so the cancel prunes it.
    assert set(kept.all()) == {second.id}


async def test_the_cold_open_counts_only_what_rode_in(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    first, second, third, _ = await _four_sessions(db, campaign, gm_user)
    entry = await _wiki_npc(db, campaign, gm_user)
    await _pin(db, campaign, gm_user, entry, start=first, shelf_start=second)
    await _shelf(gm_client, second)
    await _shelf(gm_client, third)

    here = await shelf_service.cold_open(db, second)
    later = await shelf_service.cold_open(db, third)
    assert here["carried_count"] == 0
    assert later["carried_count"] == 1
