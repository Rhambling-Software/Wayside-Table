"""Tests for the shelf's warm cold-open (#248).

Covers the "previously on" recap (including skipping sessions that have nothing
to say), the open-loop list, the carried-card count, and the GM-only boundary.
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


async def test_cold_open_is_gm_only(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    confirmed_session: Session,
):
    resp = await player_client.get(
        f"/api/sessions/{confirmed_session.id}/shelf/cold-open"
    )
    assert resp.status_code == 403
