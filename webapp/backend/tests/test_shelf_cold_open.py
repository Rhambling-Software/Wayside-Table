"""Tests for the shelf's warm cold-open (#248).

Covers the "previously on" recap (including skipping sessions that have nothing
to say), the open-loop list, the carried-card count, and the member boundary
(#388 — players get the recap, minus the GM-only threads and the shelf count).
"""

from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.plot_thread import PlotThread, QuestStatus
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.schemas.shelf import ShelfCardCreate
from app.services import shelf_service

_NOW = datetime.now(timezone.utc)


def _session(
    campaign: Campaign,
    gm_user: User,
    *,
    days: int,
    title: str,
    summary: str | None = None,
    status: SessionStatus = SessionStatus.completed,
) -> Session:
    return Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=status,
        confirmed_time=_NOW + timedelta(days=days),
        summary=summary,
        created_by=gm_user.id,
    )


async def test_cold_open_is_empty_for_a_first_session(
    gm_client: AsyncClient,
    confirmed_session: Session,
):
    resp = await gm_client.get(f"/api/sessions/{confirmed_session.id}/shelf/cold-open")
    assert resp.status_code == 200
    body = resp.json()
    assert body["previously_on"] is None
    assert body["open_loops"] == []
    assert body["carried_count"] == 0


async def test_previously_on_uses_the_most_recent_summarised_session(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    older = _session(campaign, gm_user, days=-20, title="Session One", summary="Old.")
    newer = _session(campaign, gm_user, days=-7, title="Session Two", summary="Recent.")
    tonight = _session(
        campaign, gm_user, days=1, title="Tonight", status=SessionStatus.confirmed
    )
    db.add_all([older, newer, tonight])
    await db.flush()

    resp = await gm_client.get(f"/api/sessions/{tonight.id}/shelf/cold-open")
    assert resp.status_code == 200
    recap = resp.json()["previously_on"]
    assert recap["title"] == "Session Two"
    assert recap["summary"] == "Recent."
    assert recap["truncated"] is False


async def test_previously_on_skips_cancelled_and_unsummarised_sessions(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """A session with nothing to say is stepped over, not reported as the recap."""
    played = _session(campaign, gm_user, days=-20, title="Played", summary="It went.")
    cancelled = _session(
        campaign,
        gm_user,
        days=-10,
        title="Called off",
        summary="Should be skipped.",
        status=SessionStatus.cancelled,
    )
    silent = _session(campaign, gm_user, days=-5, title="No recap", summary=None)
    tonight = _session(
        campaign, gm_user, days=1, title="Tonight", status=SessionStatus.confirmed
    )
    db.add_all([played, cancelled, silent, tonight])
    await db.flush()

    resp = await gm_client.get(f"/api/sessions/{tonight.id}/shelf/cold-open")
    assert resp.json()["previously_on"]["title"] == "Played"


async def test_previously_on_ignores_later_sessions(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """Only sessions *before* this one can be the recap."""
    tonight = _session(
        campaign, gm_user, days=1, title="Tonight", status=SessionStatus.confirmed
    )
    later = _session(campaign, gm_user, days=30, title="Future", summary="Not yet.")
    db.add_all([tonight, later])
    await db.flush()

    resp = await gm_client.get(f"/api/sessions/{tonight.id}/shelf/cold-open")
    assert resp.json()["previously_on"] is None


async def test_recap_is_truncated_with_a_flag(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    previous = _session(campaign, gm_user, days=-7, title="Long", summary="x" * 3000)
    tonight = _session(
        campaign, gm_user, days=1, title="Tonight", status=SessionStatus.confirmed
    )
    db.add_all([previous, tonight])
    await db.flush()

    recap = (await gm_client.get(f"/api/sessions/{tonight.id}/shelf/cold-open")).json()[
        "previously_on"
    ]
    assert len(recap["summary"]) == 1200
    assert recap["truncated"] is True


async def test_recap_carries_its_last_two_paragraphs_whole(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """The session page leads with where the story stopped (#730) — the end of
    the recap, which is the part a long one's 1,200-character cut loses."""
    summary = "\n\n".join(
        [
            "The road north. " * 40,
            "The flooded halls. " * 40,
            "The ledger.",
            "The wren.",
        ]
    )
    previous = _session(campaign, gm_user, days=-7, title="Long", summary=summary)
    tonight = _session(
        campaign, gm_user, days=1, title="Tonight", status=SessionStatus.confirmed
    )
    db.add_all([previous, tonight])
    await db.flush()

    recap = (await gm_client.get(f"/api/sessions/{tonight.id}/shelf/cold-open")).json()[
        "previously_on"
    ]
    assert recap["truncated"] is True
    assert recap["closing_paragraphs"] == ["The ledger.", "The wren."]


async def test_a_thread_opened_since_the_last_session_is_new_last_time(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    previous = _session(campaign, gm_user, days=-7, title="Last", summary="Recent.")
    tonight = _session(
        campaign, gm_user, days=1, title="Tonight", status=SessionStatus.confirmed
    )
    db.add_all(
        [
            previous,
            tonight,
            PlotThread(
                campaign_id=campaign.id,
                title="The Tidewatch ledger",
                status=QuestStatus.active,
                created_at=_NOW - timedelta(days=30),
            ),
            PlotThread(
                campaign_id=campaign.id,
                title="Where Sister Quill has been",
                status=QuestStatus.active,
                created_at=_NOW - timedelta(days=6),
            ),
        ]
    )
    await db.flush()

    loops = (await gm_client.get(f"/api/sessions/{tonight.id}/shelf/cold-open")).json()[
        "open_loops"
    ]
    new = {loop["title"]: loop["new_last_time"] for loop in loops}
    assert new == {"The Tidewatch ledger": False, "Where Sister Quill has been": True}


async def test_nothing_is_new_before_a_first_session(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
):
    db.add(
        PlotThread(
            campaign_id=campaign.id, title="A rumour", status=QuestStatus.rumored
        )
    )
    await db.flush()

    loops = (
        await gm_client.get(f"/api/sessions/{confirmed_session.id}/shelf/cold-open")
    ).json()["open_loops"]
    assert [loop["new_last_time"] for loop in loops] == [False]


async def test_open_loops_lists_only_unresolved_threads(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    db.add_all(
        [
            PlotThread(
                campaign_id=campaign.id,
                title="Who burned the docks?",
                status=QuestStatus.active,
                player_visible=True,
            ),
            PlotThread(
                campaign_id=campaign.id,
                title="A rumour of dragons",
                status=QuestStatus.rumored,
                player_visible=False,
            ),
            PlotThread(
                campaign_id=campaign.id,
                title="The missing heir",
                status=QuestStatus.completed,
            ),
            PlotThread(
                campaign_id=campaign.id,
                title="Abandoned lead",
                status=QuestStatus.abandoned,
            ),
        ]
    )
    await db.flush()

    body = (
        await gm_client.get(f"/api/sessions/{confirmed_session.id}/shelf/cold-open")
    ).json()
    titles = {loop["title"] for loop in body["open_loops"]}
    assert titles == {"Who burned the docks?", "A rumour of dragons"}


async def test_carried_count_excludes_cards_pinned_tonight(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """A card pinned *here* originated tonight; it hasn't been carried in."""
    first = _session(campaign, gm_user, days=-7, title="First", summary="Done.")
    tonight = _session(
        campaign, gm_user, days=1, title="Tonight", status=SessionStatus.confirmed
    )
    db.add_all([first, tonight])
    await db.flush()

    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Old Maribel",
        body="A retired sailor.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    # Pinned from the earlier session, so it rides forward onto tonight.
    carried = await shelf_service.add_card(
        db, first, ShelfCardCreate(card_kind="lore", lore_entry_id=entry.id), gm_user.id
    )
    await shelf_service.pin_card(db, first, carried.id, gm_user.id)

    # Materialize the pin onto tonight's shelf, then pin something originating here.
    await shelf_service.list_shelf(db, tonight)
    local_entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Tonight's stranger",
        body="New tonight.",
        created_by=gm_user.id,
    )
    db.add(local_entry)
    await db.flush()
    local = await shelf_service.add_card(
        db,
        tonight,
        ShelfCardCreate(card_kind="lore", lore_entry_id=local_entry.id),
        gm_user.id,
    )
    await shelf_service.pin_card(db, tonight, local.id, gm_user.id)

    body = (await gm_client.get(f"/api/sessions/{tonight.id}/shelf/cold-open")).json()
    assert body["carried_count"] == 1


# ── Player-readable cold open (#388) ─────────────────────────────────────────
#
# One authenticated client per test: the client fixtures share
# `app.dependency_overrides`, so standing up two of them in one test would
# silently make both the same user. The GM's side of each of these is already
# covered by the tests above, which run as the GM.


async def test_a_player_gets_the_recap(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """The recap is the party's memory of last time, not a GM secret."""
    previous = _session(
        campaign_with_player,
        gm_user,
        days=-7,
        title="The Cove",
        summary="They burned the ledger.",
    )
    tonight = _session(
        campaign_with_player,
        gm_user,
        days=1,
        title="Tonight",
        status=SessionStatus.confirmed,
    )
    db.add_all([previous, tonight])
    await db.flush()

    body = (
        await player_client.get(f"/api/sessions/{tonight.id}/shelf/cold-open")
    ).json()
    assert body["previously_on"]["title"] == "The Cove"
    assert body["previously_on"]["summary"] == "They burned the ledger."


async def test_a_player_does_not_see_gm_only_threads(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
):
    """`player_visible` is the whole point of the flag — honour it here too.

    The GM's view of the same two threads is
    `test_open_loops_lists_only_unresolved_threads`, which sees both.
    """
    db.add_all(
        [
            PlotThread(
                campaign_id=campaign_with_player.id,
                title="Who burned the docks?",
                status=QuestStatus.active,
                player_visible=True,
            ),
            PlotThread(
                campaign_id=campaign_with_player.id,
                title="The duke is a doppelganger",
                status=QuestStatus.rumored,
                player_visible=False,
            ),
        ]
    )
    await db.flush()

    body = (
        await player_client.get(f"/api/sessions/{confirmed_session.id}/shelf/cold-open")
    ).json()
    assert {loop["title"] for loop in body["open_loops"]} == {"Who burned the docks?"}


async def test_a_player_is_told_nothing_about_the_gms_shelf(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """`carried_count` counts cards on a board players cannot see."""
    first = _session(
        campaign_with_player, gm_user, days=-7, title="First", summary="Done."
    )
    tonight = _session(
        campaign_with_player,
        gm_user,
        days=1,
        title="Tonight",
        status=SessionStatus.confirmed,
    )
    db.add_all([first, tonight])
    await db.flush()

    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.npc,
        title="Carried NPC",
        body="Rides forward.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    card = await shelf_service.add_card(
        db,
        first,
        ShelfCardCreate(card_kind="lore", lore_entry_id=entry.id),
        gm_user.id,
    )
    await shelf_service.pin_card(db, first, card.id, gm_user.id)

    body = (
        await player_client.get(f"/api/sessions/{tonight.id}/shelf/cold-open")
    ).json()
    assert body["carried_count"] == 0


async def test_cold_open_is_closed_to_non_members(
    player_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
):
    """Member-readable, not world-readable — `campaign` has no player member."""
    resp = await player_client.get(
        f"/api/sessions/{confirmed_session.id}/shelf/cold-open"
    )
    assert resp.status_code == 403
