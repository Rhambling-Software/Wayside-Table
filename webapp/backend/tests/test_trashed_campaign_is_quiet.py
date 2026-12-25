"""A campaign in the trash neither sends anything nor answers anyone (#1592)."""

import asyncio
import uuid
from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import func, select

from app.config import settings
from app.models.campaign import Campaign
from app.models.campaign_ownership_offer import CampaignOwnershipOffer
from app.models.lore_entry import LoreAttachment, LoreEntry, LoreType
from app.models.notification import Notification
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.session_attendance import SessionAttendance
from app.models.session_series import SeriesCadence, SessionSeries
from app.models.timeslot import TimeSlot
from app.models.vote import Availability, Vote
from app.services import email_tokens, ownership_service
from app.tasks import announcement_tasks
from app.tasks.announcement_tasks import send_session_confirmed
from app.tasks.reminder_tasks import _auto_close_voting_async

GUILD = "g1"
DISCORD_ID = "discord-uid-12345"


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _trash(db, campaign: Campaign) -> None:
    campaign.deleted_at = _now()
    await db.flush()


# ── A vote that comes due ─────────────────────────────────────────────────────


@pytest.mark.parametrize("state", ["live", "archived", "in the trash"])
async def test_a_vote_is_closed_only_in_a_campaign_that_is_live(
    db, campaign_with_player, gm_user, vote_session, same_task_session, state
):
    campaign_with_player.guild_id = GUILD
    vote_session.vote_closes_at = _now()
    slot = await db.scalar(
        select(TimeSlot).where(TimeSlot.session_id == vote_session.id).limit(1)
    )
    db.add(
        Vote(time_slot_id=slot.id, user_id=gm_user.id, availability=Availability.yes)
    )
    if state == "archived":
        campaign_with_player.is_archived = True
    if state == "in the trash":
        campaign_with_player.deleted_at = _now()
    await db.flush()

    with patch("app.tasks.announcement_tasks.send_session_confirmed") as announce:
        await _auto_close_voting_async(vote_session.id)

    told = await db.scalar(select(func.count()).select_from(Notification))
    if state == "live":
        assert vote_session.status == SessionStatus.confirmed
        assert announce.delay.called
        assert told
    else:
        assert vote_session.status == SessionStatus.proposed
        assert not announce.delay.called
        assert told == 0


@pytest.mark.parametrize(
    "state, announced", [("live", 1), ("archived", 1), ("in the trash", 0)]
)
async def test_a_confirmation_already_queued_is_dropped_in_the_trash(
    db, campaign, confirmed_session, same_task_session, monkeypatch, state, announced
):
    if state == "archived":
        campaign.is_archived = True
    if state == "in the trash":
        campaign.deleted_at = _now()
    await db.flush()
    publish = MagicMock()
    monkeypatch.setattr(announcement_tasks, "publish_bot_event", publish)
    # The real check, on this test's own connection: the task would open a loop.
    row = await db.get(Campaign, campaign.id)
    session_db = MagicMock()
    session_db.__aenter__ = AsyncMock(
        return_value=MagicMock(get=AsyncMock(return_value=row))
    )
    session_db.__aexit__ = AsyncMock(return_value=None)

    with (
        patch("app.database.task_session", lambda: session_db),
        patch.object(announcement_tasks, "_send_calendar_invites", create=True),
    ):
        await asyncio.to_thread(
            send_session_confirmed.run,
            session_id="not-a-session",
            campaign_name=campaign.name,
            session_title="Session",
            confirmed_time_iso=_now().isoformat(),
            webhook_url="",
            guild_id=GUILD,
            notification_channel_id="ch1",
            campaign_id=str(campaign.id),
        )

    assert publish.call_count == announced


# ── The bot ───────────────────────────────────────────────────────────────────


@pytest.fixture
async def on_discord(db, campaign_with_player, discord_link) -> Campaign:
    campaign_with_player.guild_id = GUILD
    await db.flush()
    return campaign_with_player


@pytest.fixture
async def played(db, on_discord, gm_user) -> Session:
    session = Session(
        campaign_id=on_discord.id,
        title="Played",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=_now() - timedelta(days=1),
        created_by=gm_user.id,
        summary="What happened.",
        content_approved_at=_now(),
    )
    db.add(session)
    await db.flush()
    return session


async def test_the_bot_lists_nothing_from_the_trash(
    db, bot_client, on_discord, played, confirmed_session
):
    lists = {
        "history": f"/api/bot/guilds/{GUILD}/sessions/history",
        "upcoming": "/api/bot/sessions/upcoming",
        "linked users": f"/api/bot/campaigns/{on_discord.id}/linked-users",
    }

    async def counts():
        found = {}
        for name, url in lists.items():
            resp = await bot_client.get(url)
            assert resp.status_code == 200, resp.text
            found[name] = len(resp.json())
        return found

    assert await counts() == {"history": 1, "upcoming": 1, "linked users": 1}
    await _trash(db, on_discord)
    assert await counts() == {"history": 0, "upcoming": 0, "linked users": 0}

    resp = await bot_client.get("/api/bot/sessions/upcoming")
    assert resp.headers["X-Total-Count"] == "0"


BOT_DOORS = {
    "vote": (
        "PUT",
        "/sessions/{vote}/timeslots/{slot}/vote",
        {"discord_user_id": DISCORD_ID, "availability": "yes"},
    ),
    "timeslots": ("GET", "/sessions/{vote}/timeslots", None),
    "attended": (
        "PUT",
        "/sessions/{confirmed}/attendance/" + DISCORD_ID,
        {"rsvp": "yes"},
    ),
    "summary": ("GET", "/sessions/{played}/summary", None),
    "notes": (
        "POST",
        "/sessions/{played}/notes",
        {"discord_user_id": DISCORD_ID, "note": "A note."},
    ),
    "recording started": (
        "POST",
        "/sessions/{confirmed}/recording-started",
        {"guild_id": GUILD},
    ),
    "lore proposals": (
        "POST",
        "/sessions/{played}/lore-proposals",
        [{"entry_type": "npc", "title": "Mirela", "body": "A ferrier."}],
    ),
}


@pytest.mark.parametrize("door", BOT_DOORS)
async def test_the_bot_cannot_reach_a_session_in_the_trash(
    db, bot_client, on_discord, played, confirmed_session, vote_session, door
):
    # Recording opens half an hour before the start.
    confirmed_session.confirmed_time = _now()
    await db.flush()
    slot = await db.scalar(
        select(TimeSlot.id).where(TimeSlot.session_id == vote_session.id).limit(1)
    )
    method, path, body = BOT_DOORS[door]
    url = "/api/bot" + path.format(
        vote=vote_session.id,
        confirmed=confirmed_session.id,
        played=played.id,
        slot=slot,
    )

    async def ask():
        with patch("app.tasks.announcement_tasks.send_vote_notification"):
            return await bot_client.request(method, url, json=body)

    # The same request, so the 404 below is the trash and not a bad request.
    live = await ask()
    assert live.status_code < 300, live.text

    await _trash(db, on_discord)
    assert (await ask()).status_code == 404


async def test_a_reaction_taken_off_in_the_trash_leaves_the_answer(
    db, bot_client, on_discord, player_user, confirmed_session
):
    """Quiet rather than a 404: the bot takes reactions off by itself."""
    url = f"/api/bot/sessions/{confirmed_session.id}/attendance/{DISCORD_ID}"
    given = await bot_client.put(url, json={"rsvp": "yes"})
    assert given.status_code == 200, given.text
    await _trash(db, on_discord)

    resp = await bot_client.delete(url, params={"answer": "yes"})
    assert resp.json() == {"withdrawn": False}

    on_discord.deleted_at = None
    await db.flush()
    resp = await bot_client.delete(url, params={"answer": "yes"})
    assert resp.json() == {"withdrawn": True}


async def test_the_bot_cannot_fetch_a_file_from_the_trash(
    db, bot_client, on_discord, media_root
):
    page = LoreEntry(
        campaign_id=on_discord.id, title="A map", body="", entry_type=LoreType.artifact
    )
    db.add(page)
    await db.flush()
    name = f"campaigns/{on_discord.id}/files/{uuid.uuid4()}.pdf"
    path = media_root / "private" / name
    path.parent.mkdir(parents=True)
    path.write_bytes(b"%PDF-1.4")
    file = LoreAttachment(
        lore_entry_id=page.id,
        kind="pdf",
        path=name,
        bytes=8,
    )
    db.add(file)
    await db.flush()

    assert (await bot_client.get(f"/api/bot/files/{file.id}")).status_code == 200
    await _trash(db, on_discord)
    assert (await bot_client.get(f"/api/bot/files/{file.id}")).status_code == 404


async def test_a_recording_is_taken_even_when_its_campaign_was_deleted_meanwhile(
    db, bot_client, on_discord, confirmed_session
):
    """Refused, it would sit on disk where neither retention nor the GM who
    restores the campaign could find it."""
    await _trash(db, on_discord)

    with patch("app.tasks.recording_tasks.process_audio") as task:
        resp = await bot_client.post(
            f"/api/bot/sessions/{confirmed_session.id}/audio",
            json={
                "session_dir": f"{settings.audio_temp_dir}/{confirmed_session.id}",
                "guild_id": GUILD,
                "channel_id": "c1",
                "duration_seconds": 60,
            },
        )

    assert resp.status_code == 202, resp.text
    assert task.delay.called
    assert confirmed_session.audio_processing_status == AudioProcessingStatus.processing


# ── Series ────────────────────────────────────────────────────────────────────


async def test_a_series_in_the_trash_can_be_neither_read_nor_ended(
    db, gm_client, campaign, confirmed_session
):
    series = SessionSeries(
        campaign_id=campaign.id,
        cadence=SeriesCadence.weekly,
        weekday=0,
        time_of_day=time(19, 0),
        start_date=date(2026, 1, 5),
        default_duration_minutes=180,
    )
    db.add(series)
    await db.flush()
    confirmed_session.series_id = series.id
    await db.flush()
    url = f"/api/series/{series.id}"
    assert (await gm_client.get(f"{url}/sessions")).status_code == 200

    await _trash(db, campaign)

    assert (await gm_client.get(f"{url}/sessions")).status_code == 404
    edit = await gm_client.patch(
        url, json={"scope": "future", "default_duration_minutes": 60}
    )
    assert edit.status_code == 404
    end = await gm_client.delete(url, params={"cancel_future": "true"})
    assert end.status_code == 404
    assert series.active
    assert confirmed_session.status == SessionStatus.confirmed


# ── The calendar and the links in an email ────────────────────────────────────


async def test_the_calendar_feed_drops_a_campaign_in_the_trash(
    db, anon_client, campaign, gm_user, confirmed_session
):
    gm_user.calendar_feed_token = "a-feed-token"
    await db.flush()
    url = "/calendar/feed/a-feed-token.ics"
    assert str(confirmed_session.id) in (await anon_client.get(url)).text

    await _trash(db, campaign)

    resp = await anon_client.get(url)
    assert resp.status_code == 200
    assert str(confirmed_session.id) not in resp.text


async def test_an_emailed_answer_link_stops_working_in_the_trash(
    db, anon_client, campaign_with_player, player_user, confirmed_session
):
    token = email_tokens.make_answer_token(player_user.id, confirmed_session.id)
    url = "/api/email/answer"
    assert (await anon_client.get(url, params={"t": token})).status_code == 200

    await _trash(db, campaign_with_player)

    assert (await anon_client.get(url, params={"t": token})).status_code >= 400
    resp = await anon_client.post(url, json={"t": token, "rsvp": "yes"})
    assert resp.status_code >= 400
    answers = select(func.count()).select_from(SessionAttendance)
    assert await db.scalar(answers) == 0


# ── An offer of ownership ─────────────────────────────────────────────────────


async def test_an_offer_waits_for_the_restore_to_run_out(
    db, campaign_with_player, gm_user, player_user
):
    offer = CampaignOwnershipOffer(
        campaign_id=campaign_with_player.id,
        from_user_id=gm_user.id,
        to_user_id=player_user.id,
        created_at=_now() - timedelta(days=8),
        expires_at=_now() - timedelta(days=1),
    )
    db.add(offer)
    await _trash(db, campaign_with_player)

    await ownership_service.expire_due_offers(db)
    assert offer.resolved_at is None
    assert await db.scalar(select(func.count()).select_from(Notification)) == 0

    campaign_with_player.deleted_at = None
    await db.flush()
    await ownership_service.expire_due_offers(db)
    assert offer.resolved_at is not None
