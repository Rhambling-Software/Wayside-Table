"""Table mode's live server (lane 5, PR 3, #731).

Three things, each the server half of something the table draws:

* **D10 and D116 on ``POST /sessions/{id}/record/start``.** A recording starts
  only on a session that is confirmed or being played (D10, now enforced here
  rather than only by the page), and starting it makes a confirmed session
  ``in_progress`` with a ``started_at`` stamp (D116). The poller stamps the
  same when it flips a session at its confirmed time.
* **Recording presence** on ``GET …/record/live`` and the ``…/record/stream``
  SSE: ``here`` ("4 of 5 here", D120) and ``other`` ("Already recording Hollow
  & Ash", SE-033), both from facts the backend has; the bot is not touched.
* **The quick note** (IS-381, D112): ``POST /sessions/{id}/notes/quick``, a
  line added to the GMs' note, stamped by the server with the recording's time.

One signed-in client per test (see conftest).
"""

from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.app_setting import AppSetting
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_note import (
    NOTE_GM,
    NOTE_MINE,
    SOURCE_EDIT,
    SOURCE_QUICK_NOTE,
    SessionNote,
    SessionNoteVersion,
)
from app.models.user import User
from app.services import session_note_service

# ── Helpers ──────────────────────────────────────────────────────────────────


async def _bot_ready(db: AsyncSession, campaign: Campaign) -> None:
    campaign.guild_id = "guild-731"
    campaign.notification_channel_id = "channel-731"
    db.add(AppSetting(key="bot_url", value={"url": "http://bot:8080"}))
    db.add(AppSetting(key="bot_api_key", value={"key": "secret-key"}))
    await db.flush()


def _bot_answers(status_code: int, body: dict) -> MagicMock:
    """An ``httpx.AsyncClient`` stand-in whose ``post`` gets *body* back."""
    response = MagicMock()
    response.status_code = status_code
    response.json.return_value = body
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.post = AsyncMock(return_value=response)
    return client


async def _session(
    db: AsyncSession,
    campaign: Campaign,
    gm: User,
    status: SessionStatus,
    *,
    title: str = "The Salt Stair",
    confirmed_time: datetime | None = None,
    started_at: datetime | None = None,
) -> Session:
    session = Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=status,
        confirmed_time=confirmed_time,
        started_at=started_at,
        created_by=gm.id,
    )
    db.add(session)
    await db.flush()
    return session


async def _due_in(db: AsyncSession, session: Session, *, minutes: float) -> None:
    """Move a session's confirmed start to *minutes* from now: inside the
    default 30-minute recording window (D123) for anything under 30."""
    session.confirmed_time = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    await db.flush()


async def _fresh(db: AsyncSession, session: Session) -> Session:
    """Re-read a session whole. ``session_notes`` is a column_property, so
    never ``db.get`` (lane 4's lesson)."""
    return await db.scalar(
        select(Session)
        .where(Session.id == session.id)
        .execution_options(populate_existing=True)
    )


async def _user(db: AsyncSession, name: str) -> User:
    user = User(
        oidc_sub=f"sub-{name}",
        oidc_issuer="http://test-issuer",
        display_name=name,
        email=f"{name.lower()}@test.example",
    )
    db.add(user)
    await db.flush()
    return user


async def _player(
    db: AsyncSession,
    campaign: Campaign,
    name: str,
    discord_id: str | None,
    *,
    verified: bool = True,
) -> User:
    user = await _user(db, name)
    db.add(
        CampaignMember(campaign_id=campaign.id, user_id=user.id, role=MemberRole.player)
    )
    if discord_id is not None:
        db.add(
            PlatformLink(
                user_id=user.id,
                platform=PlatformType.discord,
                platform_user_id=discord_id,
                verified_at=datetime.now(timezone.utc) if verified else None,
            )
        )
    await db.flush()
    return user


def _recording(session_id, **extra) -> dict:
    return {
        "active": True,
        "session_id": str(session_id),
        "session_title": extra.pop("session_title", "The Salt Stair"),
        "elapsed_seconds": extra.pop("elapsed_seconds", 4360),
        "speakers": extra.pop("speakers", []),
        "uncaptured_members": extra.pop("uncaptured_members", []),
        **extra,
    }


# ── D10: recording only for a confirmed or live session ──────────────────────


async def test_a_proposed_session_cannot_be_recorded(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, vote_session: Session
):
    """The old panel's test recording on a proposed session (SE-045) goes with
    D10, and the bot is never asked."""
    await _bot_ready(db, campaign)
    bot = _bot_answers(200, {"started": True, "voice_channel": "Tavern"})

    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.post(f"/api/sessions/{vote_session.id}/record/start")

    assert resp.status_code == 409
    assert resp.json() == {
        "detail": "Recording is only for a session that is confirmed or being played.",
        "starts_at": None,
        "opens_at": None,
    }
    bot.post.assert_not_called()
    assert (await _fresh(db, vote_session)).status == SessionStatus.proposed


async def test_a_played_or_cancelled_session_cannot_be_recorded(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _bot_ready(db, campaign)
    done = await _session(db, campaign, gm_user, SessionStatus.completed, title="Done")
    off = await _session(db, campaign, gm_user, SessionStatus.cancelled, title="Off")
    bot = _bot_answers(200, {"started": True, "voice_channel": "Tavern"})

    with patch("httpx.AsyncClient", return_value=bot):
        for session in (done, off):
            resp = await gm_client.post(f"/api/sessions/{session.id}/record/start")
            assert resp.status_code == 409, session.title

    bot.post.assert_not_called()


# ── D116: starting the recording starts the session ──────────────────────────


async def test_starting_the_recording_makes_a_confirmed_session_live(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    """A GM who starts at 7:50 for an 8:00 session is live at 7:50, with the
    live bar and "Being played now", not ten minutes later."""
    await _bot_ready(db, campaign)
    await _due_in(db, confirmed_session, minutes=10)
    bot = _bot_answers(200, {"started": True, "voice_channel": "Tavern"})
    before = datetime.now(timezone.utc)

    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/record/start"
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["started"] is True
    assert body["voice_channel"] == "Tavern"
    assert body["session"]["status"] == "in_progress"
    # EX-010: "Dana has started recording in …" — who, for the announcement.
    assert bot.post.await_args.kwargs["json"]["started_by"] == "Test GM"
    fresh = await _fresh(db, confirmed_session)
    assert fresh.status == SessionStatus.in_progress
    assert fresh.started_at is not None and fresh.started_at >= before
    assert datetime.fromisoformat(body["session"]["started_at"]) == fresh.started_at


async def test_starting_on_a_live_session_keeps_its_start(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """A recording restarted after a crash is not a new start of the session."""
    await _bot_ready(db, campaign)
    began = datetime.now(timezone.utc) - timedelta(hours=1)
    live = await _session(
        db,
        campaign,
        gm_user,
        SessionStatus.in_progress,
        confirmed_time=began,
        started_at=began,
    )
    bot = _bot_answers(200, {"started": True, "voice_channel": "Tavern"})

    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.post(f"/api/sessions/{live.id}/record/start")

    assert resp.status_code == 200
    fresh = await _fresh(db, live)
    assert fresh.status == SessionStatus.in_progress
    assert fresh.started_at == began


async def test_start_by_recording_commits_before_a_fresh_read_sees_it(engine):
    """#845: a GET right after ``record/start`` returns 200 must not still
    read "confirmed".

    ``session_service.start_by_recording`` already calls ``await db.commit()``
    itself rather than relying on the ``get_db`` dependency's post-yield
    commit, whose timing relative to the response is not guaranteed for a
    yield-dependency. Two genuinely separate connections here, not the
    per-test ``db`` fixture (whose ``commit`` is aliased to ``flush`` and
    never really lands): a writer calls the service function for real, and a
    completely independent reader checks the row immediately afterwards, with
    nothing in between to force a wait.
    """
    from app.services import session_service

    suffix = uuid.uuid4().hex[:10]
    async with AsyncSession(engine, expire_on_commit=False) as setup:
        gm = User(
            oidc_sub=f"start-commit-gm-{suffix}",
            oidc_issuer="start-commit",
            display_name="Start Commit GM",
        )
        setup.add(gm)
        await setup.flush()
        campaign = Campaign(name=f"Start Commit {suffix}", owner_id=gm.id)
        setup.add(campaign)
        await setup.flush()
        session = Session(
            campaign_id=campaign.id,
            title="Start Commit Session",
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.confirmed,
            confirmed_time=datetime.now(timezone.utc) + timedelta(minutes=5),
            created_by=gm.id,
        )
        setup.add(session)
        await setup.commit()
        campaign_id = campaign.id
        session_id = session.id
        user_id = gm.id

    try:
        writer = AsyncSession(engine, expire_on_commit=False)
        try:
            now_state = await session_service.start_by_recording(writer, session_id)
        finally:
            await writer.close()

        assert now_state is not None
        assert now_state[0] == SessionStatus.in_progress

        async with AsyncSession(engine) as reader:
            status_after = await reader.scalar(
                select(Session.status).where(Session.id == session_id)
            )
        assert status_after == SessionStatus.in_progress
    finally:
        async with AsyncSession(engine) as cleanup:
            await cleanup.execute(delete(Campaign).where(Campaign.id == campaign_id))
            await cleanup.execute(delete(User).where(User.id == user_id))
            await cleanup.commit()


async def test_a_start_the_bot_refused_leaves_the_session_as_it_was(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    await _bot_ready(db, campaign)
    await _due_in(db, confirmed_session, minutes=10)
    bot = _bot_answers(
        409, {"detail": "A recording is already in progress for this server."}
    )

    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/record/start"
        )

    assert resp.status_code == 409
    assert (
        resp.json()["detail"] == "A recording is already in progress for this server."
    )
    fresh = await _fresh(db, confirmed_session)
    assert fresh.status == SessionStatus.confirmed
    assert fresh.started_at is None


async def test_a_bot_that_does_not_answer_leaves_the_session_as_it_was(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    await _bot_ready(db, campaign)
    await _due_in(db, confirmed_session, minutes=10)
    bot = _bot_answers(200, {})
    bot.post = AsyncMock(side_effect=TimeoutError("timed out"))

    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/record/start"
        )

    assert resp.status_code == 503
    assert (await _fresh(db, confirmed_session)).status == SessionStatus.confirmed


# ── The announcement (#839) ──────────────────────────────────────────────────
# The group's consent has one condition: the channel is told when recording
# begins. The bot announces before it records and refuses when it cannot; the
# backend must not pretend a campaign without a channel has one called "0".


async def test_a_campaign_without_a_channel_sends_no_channel(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    await _bot_ready(db, campaign)
    campaign.notification_channel_id = None
    await db.flush()
    await _due_in(db, confirmed_session, minutes=10)
    bot = _bot_answers(
        200, {"started": True, "voice_channel": "Tavern", "announced_in": "voice_chat"}
    )

    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/record/start"
        )

    assert resp.status_code == 200
    assert resp.json()["announced_in"] == "voice_chat"
    sent = bot.post.await_args.kwargs["json"]
    assert sent["chime"] is True
    assert "channel_id" not in sent
    assert "0" not in sent.values()


async def test_a_start_nobody_could_be_told_about_still_starts_and_warns(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    """D171: the owner decided against #839's refusal. A start where neither
    post landed is a 200 that carries the recording on, not a 409 — the
    backend passes ``announced_in: null`` straight through for the recording
    panel to warn on."""
    await _bot_ready(db, campaign)
    await _due_in(db, confirmed_session, minutes=10)
    bot = _bot_answers(
        200,
        {"started": True, "voice_channel": "The Lantern Room", "announced_in": None},
    )

    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/record/start"
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["announced_in"] is None
    fresh = await _fresh(db, confirmed_session)
    assert fresh.status == SessionStatus.in_progress
    assert fresh.started_at is not None


async def test_a_campaigns_channel_is_sent_as_it_is(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    await _bot_ready(db, campaign)
    await _due_in(db, confirmed_session, minutes=10)
    bot = _bot_answers(200, {"started": True, "voice_channel": "Tavern"})

    with patch("httpx.AsyncClient", return_value=bot):
        await gm_client.post(f"/api/sessions/{confirmed_session.id}/record/start")

    assert bot.post.await_args.kwargs["json"]["channel_id"] == "channel-731"


async def test_a_start_nobody_could_be_told_about_is_a_409_in_the_bots_words(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    await _bot_ready(db, campaign)
    await _due_in(db, confirmed_session, minutes=10)
    refusal = (
        "I couldn't announce the recording, so I haven't started it. Let me "
        "post in #the-accord or in The Lantern Room's chat, then try again."
    )
    bot = _bot_answers(409, {"detail": refusal})

    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/record/start"
        )

    assert resp.status_code == 409
    assert resp.json() == {"detail": refusal}
    fresh = await _fresh(db, confirmed_session)
    assert fresh.status == SessionStatus.confirmed
    assert fresh.started_at is None


async def test_an_older_bot_asked_without_a_channel_refuses_in_plain_words(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    """A bot from before #839 cannot read a missing channel and answers 400.
    Refusing is right (it used to record unannounced); its words are not."""
    await _bot_ready(db, campaign)
    campaign.notification_channel_id = None
    await db.flush()
    await _due_in(db, confirmed_session, minutes=10)
    bot = _bot_answers(400, {"detail": "Invalid session_id, guild_id, or channel_id"})

    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/record/start"
        )

    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert "Invalid" not in detail
    assert "Discord channel" in detail
    assert (await _fresh(db, confirmed_session)).status == SessionStatus.confirmed


async def test_the_session_says_when_it_started(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    began = datetime(2026, 9, 25, 19, 50, tzinfo=timezone.utc)
    live = await _session(
        db,
        campaign,
        gm_user,
        SessionStatus.in_progress,
        confirmed_time=began + timedelta(minutes=10),
        started_at=began,
    )

    resp = await gm_client.get(f"/api/sessions/{live.id}")

    assert resp.status_code == 200
    assert datetime.fromisoformat(resp.json()["started_at"]) == began


async def test_the_live_bar_reads_the_start_not_the_confirmed_time(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    began = datetime(2026, 9, 25, 19, 50, tzinfo=timezone.utc)
    await _session(
        db,
        campaign,
        gm_user,
        SessionStatus.in_progress,
        confirmed_time=began + timedelta(minutes=10),
        started_at=began,
    )

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/live")

    assert resp.status_code == 200
    assert datetime.fromisoformat(resp.json()["session"]["started_at"]) == began


async def test_the_live_bar_falls_back_to_the_confirmed_time(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """A session live before the stamp existed still says when it began."""
    due = datetime(2026, 9, 25, 20, 0, tzinfo=timezone.utc)
    await _session(db, campaign, gm_user, SessionStatus.in_progress, confirmed_time=due)

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/live")

    assert datetime.fromisoformat(resp.json()["session"]["started_at"]) == due


async def test_the_poller_stamps_the_confirmed_time_when_it_flips(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    """The poller runs every five minutes; the session was due at its time."""
    from app.tasks.reminder_tasks import _auto_complete_sessions_async

    due = datetime.now(timezone.utc) - timedelta(minutes=3)
    session = await _session(
        db, campaign, gm_user, SessionStatus.confirmed, confirmed_time=due
    )

    await _auto_complete_sessions_async()

    assert session.status == SessionStatus.in_progress
    assert session.started_at == due


async def test_the_poller_completes_eight_hours_after_the_start(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    """The safety fallback counts from when it began. A session started by an
    early recording is not left "being played" until eight hours after a
    confirmed time it never waited for."""
    from app.tasks.reminder_tasks import _auto_complete_sessions_async

    now = datetime.now(timezone.utc)
    session = await _session(
        db,
        campaign,
        gm_user,
        SessionStatus.in_progress,
        confirmed_time=now + timedelta(days=2),
        started_at=now - timedelta(hours=9),
    )

    with patch("app.tasks.reminder_tasks.send_session_completed"):
        await _auto_complete_sessions_async()

    assert session.status == SessionStatus.completed


async def test_the_poller_still_completes_an_unstamped_session_by_its_time(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    from app.tasks.reminder_tasks import _auto_complete_sessions_async

    now = datetime.now(timezone.utc)
    session = await _session(
        db,
        campaign,
        gm_user,
        SessionStatus.in_progress,
        confirmed_time=now - timedelta(hours=9),
    )

    with patch("app.tasks.reminder_tasks.send_session_completed"):
        await _auto_complete_sessions_async()

    assert session.status == SessionStatus.completed


@pytest.mark.parametrize(
    ("kind", "quiet_for", "closed", "held"),
    [
        ("mic", timedelta(minutes=5), False, True),
        ("mic", timedelta(hours=2), False, False),
        ("mic", timedelta(minutes=5), True, False),
        ("file", timedelta(minutes=5), False, False),
    ],
    ids=["still fed", "gone quiet", "stopped", "a file"],
)
async def test_a_session_still_being_recorded_is_not_completed(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    same_task_session,
    kind: str,
    quiet_for: timedelta,
    closed: bool,
    held: bool,
):
    """An evening that runs past eight hours is still being played while its
    microphone recording is fed (#1726). The recorder's stop completes it; a
    recording that went quiet, or a file, does not hold it."""
    from app.models.room_recording import RoomRecordingPart
    from app.tasks.reminder_tasks import _auto_complete_sessions_async

    now = datetime.now(timezone.utc)
    began = now - timedelta(hours=9)
    session = await _session(
        db,
        campaign,
        gm_user,
        SessionStatus.in_progress,
        confirmed_time=began,
        started_at=began,
    )
    db.add(
        RoomRecordingPart(
            session_id=session.id,
            seq=1,
            kind=kind,
            content_type="audio/webm",
            seconds_received=(now - quiet_for - began).total_seconds(),
            created_at=began,
            closed_at=now if closed else None,
        )
    )
    await db.flush()

    with patch("app.tasks.reminder_tasks.send_session_completed"):
        await _auto_complete_sessions_async()

    assert (session.status == SessionStatus.in_progress) is held


async def test_going_back_to_a_vote_forgets_the_start(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import session_service

    now = datetime.now(timezone.utc)
    session = await _session(
        db,
        campaign,
        gm_user,
        SessionStatus.in_progress,
        confirmed_time=now + timedelta(days=1),
        started_at=now,
    )

    with patch("app.tasks.announcement_tasks.send_session_proposed"):
        await session_service.reopen_session_for_voting(
            db, session, [now + timedelta(days=3), now + timedelta(days=4)]
        )

    fresh = await _fresh(db, session)
    assert fresh.status == SessionStatus.proposed
    assert fresh.started_at is None


# ── D123: the recording start window ─────────────────────────────────────────

# 7:00 PM CDT on Thu 1 Oct 2026 is 00:00 UTC on 2 Oct.
SEVEN_PM_CHICAGO = datetime(2026, 10, 2, 0, 0, tzinfo=timezone.utc)


def _window_case(
    *,
    minutes: int = 30,
    status: SessionStatus = SessionStatus.confirmed,
    confirmed_time: datetime | None = SEVEN_PM_CHICAGO,
    zone: str | None = "America/Chicago",
) -> tuple[Session, Campaign]:
    """A session and its campaign, unsaved: the rule is a pure function."""
    campaign = Campaign(
        name="The Amberwake Accord",
        timezone=zone,
        recording_start_window_minutes=minutes,
    )
    session = Session(
        number=14, title="The Salt Stair", status=status, confirmed_time=confirmed_time
    )
    return session, campaign


def test_inside_the_window_a_recording_may_start():
    from app.services.session_service import recording_refusal

    session, campaign = _window_case()

    now = SEVEN_PM_CHICAGO - timedelta(minutes=29)
    assert recording_refusal(session, campaign, now) is None


def test_at_the_windows_edge_a_recording_may_start():
    """From exactly N minutes before, not a second later."""
    from app.services.session_service import recording_refusal

    session, campaign = _window_case()

    assert (
        recording_refusal(session, campaign, SEVEN_PM_CHICAGO - timedelta(minutes=30))
        is None
    )
    assert (
        recording_refusal(
            session, campaign, SEVEN_PM_CHICAGO - timedelta(minutes=30, seconds=1)
        )
        is not None
    )


def test_before_the_window_it_says_when_recording_opens():
    from app.services.session_service import recording_refusal

    session, campaign = _window_case()
    now = SEVEN_PM_CHICAGO - timedelta(hours=2)  # 5:00 PM there, the same day

    refusal = recording_refusal(session, campaign, now)

    assert refusal.detail == (
        "Session 14 starts at 7:00 PM CDT. Recording opens at 6:30 PM CDT."
    )
    assert refusal.body() == {
        "detail": refusal.detail,
        "starts_at": "2026-10-02T00:00:00+00:00",
        "opens_at": "2026-10-01T23:30:00+00:00",
    }


def test_before_the_window_on_another_day_it_names_the_day():
    from app.services.session_service import recording_refusal

    session, campaign = _window_case()
    now = SEVEN_PM_CHICAGO - timedelta(days=3)

    refusal = recording_refusal(session, campaign, now)

    assert refusal.detail == (
        "Session 14 starts at 7:00 PM CDT on Thu 1 Oct. "
        "Recording opens at 6:30 PM CDT on Thu 1 Oct."
    )


def test_a_campaign_with_no_zone_says_utc():
    from app.services.session_service import recording_refusal

    session, campaign = _window_case(zone=None)

    refusal = recording_refusal(
        session, campaign, SEVEN_PM_CHICAGO - timedelta(hours=1)
    )

    # 11:00 PM UTC on Thu 1 Oct now: the start is tomorrow there, the opening
    # is today.
    assert refusal.detail == (
        "Session 14 starts at 12:00 AM UTC on Fri 2 Oct. Recording opens at 11:30 PM UTC."
    )


def test_a_zero_window_opens_at_the_start():
    from app.services.session_service import recording_refusal

    session, campaign = _window_case(minutes=0)

    assert recording_refusal(session, campaign, SEVEN_PM_CHICAGO) is None
    refusal = recording_refusal(
        session, campaign, SEVEN_PM_CHICAGO - timedelta(minutes=1)
    )
    assert refusal.detail == (
        "Session 14 starts at 7:00 PM CDT. Recording opens at 7:00 PM CDT."
    )


def test_a_session_being_played_can_always_record():
    from app.services.session_service import recording_refusal

    session, campaign = _window_case(
        status=SessionStatus.in_progress, confirmed_time=SEVEN_PM_CHICAGO
    )

    assert (
        recording_refusal(session, campaign, SEVEN_PM_CHICAGO - timedelta(days=5))
        is None
    )


def test_a_confirmed_session_with_no_time_cannot_be_in_the_window():
    from app.services.session_service import recording_refusal

    session, campaign = _window_case(confirmed_time=None)

    refusal = recording_refusal(session, campaign, SEVEN_PM_CHICAGO)

    assert refusal.detail == (
        "Session 14 has no start time yet, so recording has not opened. "
        "Set its time first."
    )
    assert refusal.body()["opens_at"] is None


async def test_the_web_start_is_refused_before_the_window(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    """Before the bot is asked, and the session stays as it was."""
    await _bot_ready(db, campaign)
    await _due_in(db, confirmed_session, minutes=31)
    bot = _bot_answers(200, {"started": True, "voice_channel": "Tavern"})

    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/record/start"
        )

    assert resp.status_code == 409
    body = resp.json()
    assert body["detail"].startswith(f"Session {confirmed_session.number} starts at ")
    assert "Recording opens at " in body["detail"]
    assert datetime.fromisoformat(body["opens_at"]) == (
        datetime.fromisoformat(body["starts_at"]) - timedelta(minutes=30)
    )
    bot.post.assert_not_called()
    assert (await _fresh(db, confirmed_session)).status == SessionStatus.confirmed


async def test_the_web_start_follows_the_campaigns_own_window(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    await _bot_ready(db, campaign)
    campaign.recording_start_window_minutes = 90
    await _due_in(db, confirmed_session, minutes=60)
    bot = _bot_answers(200, {"started": True, "voice_channel": "Tavern"})

    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/record/start"
        )

    assert resp.status_code == 200
    assert (await _fresh(db, confirmed_session)).status == SessionStatus.in_progress


async def test_discords_record_start_is_refused_before_the_window(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    """The bot shows ``detail`` to the GM as it is."""
    await _bot_ready(db, campaign)
    await _due_in(db, confirmed_session, minutes=45)

    resp = await bot_client.post(
        f"/api/bot/sessions/{confirmed_session.id}/recording-started",
        json={"guild_id": "guild-731"},
    )

    assert resp.status_code == 409
    assert "Recording opens at " in resp.json()["detail"]
    assert resp.json()["opens_at"] is not None
    fresh = await _fresh(db, confirmed_session)
    assert fresh.status == SessionStatus.confirmed
    assert fresh.started_at is None


# ── D123: the setting ────────────────────────────────────────────────────────


async def test_the_window_defaults_to_thirty_minutes(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}")

    assert resp.status_code == 200
    assert resp.json()["recording_start_window_minutes"] == 30


async def test_a_gm_sets_the_window(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    for minutes in (0, 45, 1440):
        resp = await gm_client.patch(
            f"/api/campaigns/{campaign.id}",
            json={"recording_start_window_minutes": minutes},
        )
        assert resp.status_code == 200, minutes
        assert resp.json()["recording_start_window_minutes"] == minutes


async def test_the_window_is_refused_outside_nought_to_a_day(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    for bad in (-1, 1441, None, "soon"):
        resp = await gm_client.patch(
            f"/api/campaigns/{campaign.id}",
            json={"recording_start_window_minutes": bad},
        )
        assert resp.status_code == 422, bad
    await db.refresh(campaign)
    assert campaign.recording_start_window_minutes == 30


async def test_a_player_cannot_set_the_window(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.patch(
        f"/api/campaigns/{campaign_with_player.id}",
        json={"recording_start_window_minutes": 5},
    )

    assert resp.status_code == 403


async def test_the_database_holds_the_window_to_nought_to_a_day(
    db: AsyncSession, campaign: Campaign
):
    """The CHECK, for any writer that is not the API."""
    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            await db.execute(
                text(
                    "UPDATE campaigns SET recording_start_window_minutes = 1441 "
                    "WHERE id = :id"
                ),
                {"id": campaign.id},
            )


# ── Discord's /record start, through the backend (D10, D116) ─────────────────


def _started_url(session) -> str:
    return f"/api/bot/sessions/{session.id}/recording-started"


async def test_discords_record_start_makes_a_confirmed_session_live(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    await _bot_ready(db, campaign)
    await _due_in(db, confirmed_session, minutes=10)
    before = datetime.now(timezone.utc)

    resp = await bot_client.post(
        _started_url(confirmed_session), json={"guild_id": "guild-731"}
    )

    assert resp.status_code == 200
    body = resp.json()
    fresh = await _fresh(db, confirmed_session)
    assert fresh.status == SessionStatus.in_progress
    assert fresh.started_at >= before
    assert body == {
        "session_id": str(confirmed_session.id),
        "status": "in_progress",
        "started_at": body["started_at"],
    }
    assert datetime.fromisoformat(body["started_at"]) == fresh.started_at


async def test_discords_record_start_dry_run_checks_without_flipping(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    """#843: the bot checks before joining voice, and a check-only call must
    not flip a session live for a join that has not happened yet."""
    await _bot_ready(db, campaign)
    await _due_in(db, confirmed_session, minutes=10)

    resp = await bot_client.post(
        _started_url(confirmed_session),
        params={"dry_run": "true"},
        json={"guild_id": "guild-731"},
    )

    assert resp.status_code == 200
    assert resp.json() == {
        "session_id": str(confirmed_session.id),
        "status": "confirmed",
        "started_at": None,
    }
    fresh = await _fresh(db, confirmed_session)
    assert fresh.status == SessionStatus.confirmed
    assert fresh.started_at is None


async def test_discords_record_start_dry_run_still_refuses_d10(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    vote_session: Session,
):
    """A dry run enforces the same D10/D123 checks, so the bot never joins
    voice for a session it would be refused anyway."""
    await _bot_ready(db, campaign)

    resp = await bot_client.post(
        _started_url(vote_session),
        params={"dry_run": "true"},
        json={"guild_id": "guild-731"},
    )

    assert resp.status_code == 409
    assert resp.json()["detail"] == (
        "Recording is only for a session that is confirmed or being played."
    )
    assert (await _fresh(db, vote_session)).status == SessionStatus.proposed


async def test_discords_record_start_flips_on_the_real_call_after_a_dry_run(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    """The check-only call changes nothing; the real call straight after it
    still flips the session live exactly as it always has (D116)."""
    await _bot_ready(db, campaign)
    await _due_in(db, confirmed_session, minutes=10)

    dry = await bot_client.post(
        _started_url(confirmed_session),
        params={"dry_run": "true"},
        json={"guild_id": "guild-731"},
    )
    assert dry.status_code == 200

    resp = await bot_client.post(
        _started_url(confirmed_session), json={"guild_id": "guild-731"}
    )

    assert resp.status_code == 200
    assert resp.json()["status"] == "in_progress"
    fresh = await _fresh(db, confirmed_session)
    assert fresh.status == SessionStatus.in_progress
    assert fresh.started_at is not None


async def test_discords_record_start_keeps_a_live_sessions_start(
    bot_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _bot_ready(db, campaign)
    began = datetime.now(timezone.utc) - timedelta(minutes=40)
    live = await _session(
        db, campaign, gm_user, SessionStatus.in_progress, started_at=began
    )

    resp = await bot_client.post(_started_url(live), json={"guild_id": "guild-731"})

    assert resp.status_code == 200
    assert (await _fresh(db, live)).started_at == began


async def test_discords_record_start_is_refused_for_a_proposed_session(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    vote_session: Session,
):
    """D10 in the backend's words, which the bot shows as they are."""
    await _bot_ready(db, campaign)

    resp = await bot_client.post(
        _started_url(vote_session), json={"guild_id": "guild-731"}
    )

    assert resp.status_code == 409
    assert resp.json() == {
        "detail": "Recording is only for a session that is confirmed or being played.",
        "starts_at": None,
        "opens_at": None,
    }
    assert (await _fresh(db, vote_session)).status == SessionStatus.proposed


async def test_discords_record_start_cannot_reach_another_servers_session(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    """The same 404 as no session at all, so a guild cannot probe for others'."""
    await _bot_ready(db, campaign)

    resp = await bot_client.post(
        _started_url(confirmed_session), json={"guild_id": "some-other-guild"}
    )

    assert resp.status_code == 404
    assert resp.json() == {
        "detail": "Wayside Table can't find that session. Check the link and try again."
    }
    assert (await _fresh(db, confirmed_session)).status == SessionStatus.confirmed


async def test_a_missing_bot_route_says_not_found_and_nothing_else(
    bot_client: AsyncClient,
):
    """How the bot tells an older backend (no recording-started) from a 404
    about a session: FastAPI's bare "Not Found" for a route it does not have.
    Pinned here so a custom 404 handler cannot quietly change it."""
    resp = await bot_client.post(
        "/api/bot/sessions/7f1d6c52-0000-4000-8000-000000000000/no-such-route",
        json={},
    )

    assert resp.status_code == 404
    assert resp.json() == {"detail": "Not Found"}


async def test_discords_record_start_needs_the_bot_key(
    anon_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    await _bot_ready(db, campaign)

    resp = await anon_client.post(
        _started_url(confirmed_session),
        json={"guild_id": "guild-731"},
        headers={"X-Bot-Key": "not-the-key"},
    )

    assert resp.status_code == 401
    assert (await _fresh(db, confirmed_session)).status == SessionStatus.confirmed


# ── "here" (D120) ────────────────────────────────────────────────────────────


async def _live(gm_client, session, payload) -> dict:
    with patch(
        "app.services.bot_pubsub.get_cached_recording_status",
        new_callable=AsyncMock,
        return_value=payload,
    ):
        resp = await gm_client.get(f"/api/sessions/{session.id}/record/live")
    assert resp.status_code == 200
    return resp.json()


async def test_here_counts_the_players_in_the_voice_channel(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
    gm_user: User,
):
    """Heard or not yet heard, a linked player in the channel is here. The GM
    is not a player, and a player with no linked account cannot be counted
    in, only out."""
    await _bot_ready(db, campaign)
    db.add(
        PlatformLink(
            user_id=gm_user.id,
            platform=PlatformType.discord,
            platform_user_id="d-gm",
            verified_at=datetime.now(timezone.utc),
        )
    )
    await _player(db, campaign, "Wren", "d-wren")
    await _player(db, campaign, "Ilse", "d-ilse")
    await _player(db, campaign, "Corvin", "d-corvin")
    await _player(db, campaign, "Pell", None)
    await _player(db, campaign, "Sabra", "d-sabra", verified=False)

    body = await _live(
        gm_client,
        confirmed_session,
        _recording(
            confirmed_session.id,
            speakers=[
                {"user_id": "d-gm", "display_name": "Dana"},
                {"user_id": "d-wren", "display_name": "Wren"},
            ],
            uncaptured_members=[
                {"user_id": "d-ilse", "display_name": "Ilse"},
                {"user_id": "d-sabra", "display_name": "Sabra"},
                {"user_id": "d-stranger", "display_name": "A guest"},
            ],
        ),
    )

    assert body["here"] == {"players_present": 2, "players_total": 5}
    # The bot's own payload is passed through untouched beside it.
    assert body["elapsed_seconds"] == 4360
    assert "other" not in body


async def test_here_leaves_out_a_speaker_the_bot_says_has_left(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    await _bot_ready(db, campaign)
    await _player(db, campaign, "Wren", "d-wren")
    await _player(db, campaign, "Ilse", "d-ilse")

    body = await _live(
        gm_client,
        confirmed_session,
        _recording(
            confirmed_session.id,
            speakers=[
                {"user_id": "d-wren", "display_name": "Wren", "in_channel": False},
                {"user_id": "d-ilse", "display_name": "Ilse"},
            ],
        ),
    )

    assert body["here"] == {"players_present": 1, "players_total": 2}


async def test_here_counts_a_speaker_an_older_bot_says_nothing_about(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    """A bot from before ``in_channel`` (or one mid-reconnect, which leaves it
    off) is not telling us anyone left: its speakers count as here."""
    await _bot_ready(db, campaign)
    await _player(db, campaign, "Wren", "d-wren")
    await _player(db, campaign, "Ilse", "d-ilse")

    body = await _live(
        gm_client,
        confirmed_session,
        _recording(
            confirmed_session.id,
            speakers=[
                {"user_id": "d-wren", "display_name": "Wren"},
                {"user_id": "d-ilse", "display_name": "Ilse", "in_channel": True},
            ],
        ),
    )

    assert body["here"] == {"players_present": 2, "players_total": 2}


async def test_here_is_absent_when_no_player_has_a_linked_account(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    """Absent, not "0 of 2": with nobody linked there is nothing to count."""
    await _bot_ready(db, campaign)
    await _player(db, campaign, "Wren", None)
    await _player(db, campaign, "Ilse", None)

    body = await _live(
        gm_client,
        confirmed_session,
        _recording(
            confirmed_session.id,
            uncaptured_members=[{"user_id": "d-wren", "display_name": "Wren"}],
        ),
    )

    assert "here" not in body


async def test_here_is_absent_when_not_recording(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    await _bot_ready(db, campaign)
    await _player(db, campaign, "Wren", "d-wren")

    body = await _live(gm_client, confirmed_session, {"active": False})

    assert body == {"active": False}


async def test_here_is_zero_when_linked_players_are_all_away(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    """Recording this session, players linked, none in the channel: that is a
    fact worth saying, and it is "0 of 2"."""
    await _bot_ready(db, campaign)
    await _player(db, campaign, "Wren", "d-wren")
    await _player(db, campaign, "Ilse", "d-ilse")

    body = await _live(gm_client, confirmed_session, _recording(confirmed_session.id))

    assert body["here"] == {"players_present": 0, "players_total": 2}


# ── "other" (SE-033) ─────────────────────────────────────────────────────────


async def _other_campaign(db: AsyncSession) -> tuple[Campaign, Session]:
    tomas = await _user(db, "Tomás")
    hollow = Campaign(name="Hollow & Ash", game_system="D&D 5e", owner_id=tomas.id)
    db.add(hollow)
    await db.flush()
    db.add(CampaignMember(campaign_id=hollow.id, user_id=tomas.id, role=MemberRole.gm))
    other = await _session(
        db, hollow, tomas, SessionStatus.in_progress, title="The Ember Vault"
    )
    return hollow, other


async def test_other_names_the_session_the_bot_is_busy_with(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    await _bot_ready(db, campaign)
    await _player(db, campaign, "Wren", "d-wren")
    _, other = await _other_campaign(db)

    body = await _live(
        gm_client,
        confirmed_session,
        _recording(
            other.id,
            session_title="The Ember Vault",
            uncaptured_members=[{"user_id": "d-wren", "display_name": "Wren"}],
        ),
    )

    assert body["other"] == {
        "number": other.number,
        "title": "The Ember Vault",
        "campaign_name": "Hollow & Ash",
        "owner_name": "Tomás",
    }
    # Its players are not this session's "here", and its id is not given out
    # beyond what the bot's own payload already carried.
    assert "here" not in body


async def test_other_falls_back_to_the_bots_title_for_an_unknown_session(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    await _bot_ready(db, campaign)

    body = await _live(
        gm_client,
        confirmed_session,
        _recording(
            "7f1d6c52-0000-4000-8000-000000000000", session_title="Somewhere else"
        ),
    )

    assert body["other"] == {
        "number": None,
        "title": "Somewhere else",
        "campaign_name": None,
        "owner_name": None,
    }


async def test_the_bots_http_status_is_enriched_too(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    """When Redis has nothing, ``/record/live`` asks the bot; its answer gets
    the same additions."""
    await _bot_ready(db, campaign)
    await _player(db, campaign, "Wren", "d-wren")
    response = MagicMock()
    response.status_code = 200
    response.json.return_value = _recording(
        confirmed_session.id,
        speakers=[{"user_id": "d-wren", "display_name": "Wren"}],
    )
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.get = AsyncMock(return_value=response)

    with patch(
        "app.services.bot_pubsub.get_cached_recording_status",
        new_callable=AsyncMock,
        return_value=None,
    ), patch("httpx.AsyncClient", return_value=client):
        resp = await gm_client.get(f"/api/sessions/{confirmed_session.id}/record/live")

    assert resp.json()["here"] == {"players_present": 1, "players_total": 1}


async def test_the_stream_carries_here_and_other(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    """The SSE adds both, looking the other session up on a connection of its
    own (the stream has let its request's go, #96) — once, not per tick."""
    await _bot_ready(db, campaign)
    await _player(db, campaign, "Wren", "d-wren")
    _, other = await _other_campaign(db)
    ours = _recording(
        confirmed_session.id,
        speakers=[{"user_id": "d-wren", "display_name": "Wren"}],
    )
    theirs = _recording(other.id, session_title="The Ember Vault")

    async def fake_subscribe(guild_id: str):
        assert guild_id == "guild-731"
        yield theirs
        yield theirs
        yield {"active": False}

    lookups = []

    @asynccontextmanager
    async def own_connection():
        lookups.append(1)
        yield db

    # The stream closes the request's session before it starts (#96). Here that
    # session is the test's own, whose close would roll back every row above,
    # so the close is a no-op and the "own connection" is the test's too.
    with patch.object(db, "close", new=AsyncMock()) as closed, patch(
        "app.services.bot_pubsub.get_cached_recording_status",
        new_callable=AsyncMock,
        return_value=ours,
    ), patch(
        "app.services.bot_pubsub.subscribe_recording_status", fake_subscribe
    ), patch("app.database.task_session", own_connection):
        response = await asyncio.wait_for(
            gm_client.get(f"/api/sessions/{confirmed_session.id}/record/stream"),
            timeout=5.0,
        )

    events = [
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    assert events[0]["here"] == {"players_present": 1, "players_total": 1}
    assert events[1]["other"]["campaign_name"] == "Hollow & Ash"
    assert events[2]["other"]["title"] == "The Ember Vault"
    assert events[3] == {"active": False}
    assert len(lookups) == 1
    # And the stream did let its request's connection go.
    closed.assert_awaited()


# ── The quick note (IS-381, D112) ────────────────────────────────────────────


def _stamped(payload: dict | None, age: float = 0.0):
    return patch(
        "app.services.bot_pubsub.get_cached_recording_status_with_age",
        new_callable=AsyncMock,
        return_value=(payload, age if payload is not None else None),
    )


async def test_a_gms_quick_note_goes_to_the_gms_note_stamped(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    await _bot_ready(db, campaign)

    with _stamped(_recording(confirmed_session.id, elapsed_seconds=4358), age=2.0):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/notes/quick",
            json={"text": "Wren wants a word after the ferry scene"},
        )

    assert resp.status_code == 201
    body = resp.json()
    assert body["line"] == "[1:12:40] Wren wants a word after the ferry scene"
    assert body["stamped_at_seconds"] == 4360
    assert body["audience"] == "gm"
    assert body["note"]["content"] == body["line"]
    note = await db.scalar(
        select(SessionNote).where(
            SessionNote.session_id == confirmed_session.id,
            SessionNote.visibility == NOTE_GM,
        )
    )
    assert note.content == body["line"]


async def test_quick_notes_add_lines_to_what_is_there(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
    gm_user: User,
):
    await _bot_ready(db, campaign)
    await session_note_service.save(
        db, confirmed_session, NOTE_GM, "Prep: the ferryman lies.", actor_id=gm_user.id
    )

    with _stamped(_recording(confirmed_session.id, elapsed_seconds=760)):
        await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/notes/quick",
            json={"text": "Ilse took the lantern"},
        )
    with _stamped(None):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/notes/quick",
            json={"text": "  Remember   the toll\nfor next time  "},
        )

    assert resp.json()["line"] == "Remember the toll for next time"
    assert resp.json()["stamped_at_seconds"] is None
    assert resp.json()["note"]["content"] == (
        "Prep: the ferryman lies.\n[0:12:40] Ilse took the lantern\n"
        "Remember the toll for next time"
    )


async def test_a_quick_note_is_not_stamped_by_another_sessions_recording(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    await _bot_ready(db, campaign)

    with _stamped(_recording("7f1d6c52-0000-4000-8000-000000000000")):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/notes/quick",
            json={"text": "The bell rang twice"},
        )

    assert resp.json()["line"] == "The bell rang twice"
    assert resp.json()["stamped_at_seconds"] is None


async def test_a_quick_note_is_kept_when_redis_is_down(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    await _bot_ready(db, campaign)

    with patch(
        "app.services.bot_pubsub.get_cached_recording_status_with_age",
        new_callable=AsyncMock,
        side_effect=ConnectionError("redis is down"),
    ):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/notes/quick",
            json={"text": "The bell rang twice"},
        )

    assert resp.status_code == 201
    assert resp.json()["stamped_at_seconds"] is None


async def test_a_campaign_without_discord_gets_unstamped_notes(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    with _stamped(_recording(confirmed_session.id)) as cached:
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/notes/quick",
            json={"text": "The bell rang twice"},
        )

    assert resp.json()["stamped_at_seconds"] is None
    cached.assert_not_called()


async def test_a_blank_quick_note_is_refused(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/notes/quick", json={"text": " \n  "}
    )

    assert resp.status_code == 422
    assert resp.json()["detail"] == "Write something to note first."


async def test_a_players_quick_note_goes_to_their_own(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    player_user: User,
):
    resp = await player_client.post(
        f"/api/sessions/{confirmed_session.id}/notes/quick",
        json={"text": "Ask about the toll"},
    )

    assert resp.status_code == 201
    assert resp.json()["audience"] == "mine"
    note = await db.scalar(
        select(SessionNote).where(
            SessionNote.session_id == confirmed_session.id,
            SessionNote.visibility == NOTE_MINE,
            SessionNote.user_id == player_user.id,
        )
    )
    assert note.content == "Ask about the toll"


async def test_a_non_member_cannot_add_a_quick_note(
    player_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    resp = await player_client.post(
        f"/api/sessions/{confirmed_session.id}/notes/quick",
        json={"text": "Not my table"},
    )

    assert resp.status_code == 403


# ── The quick note's versions ────────────────────────────────────────────────


async def _gm_versions(db, session) -> list[SessionNoteVersion]:
    note = await db.scalar(
        select(SessionNote).where(
            SessionNote.session_id == session.id, SessionNote.visibility == NOTE_GM
        )
    )
    return list(
        (
            await db.scalars(
                select(SessionNoteVersion)
                .where(SessionNoteVersion.note_id == note.id)
                .order_by(SessionNoteVersion.created_at)
            )
        ).all()
    )


async def test_a_run_of_quick_notes_is_one_version(
    db: AsyncSession, campaign: Campaign, confirmed_session: Session, gm_user: User
):
    for line in ("One", "Two", "Three"):
        await session_note_service.append_quick(
            db, confirmed_session, NOTE_GM, line, actor_id=gm_user.id
        )

    versions = await _gm_versions(db, confirmed_session)
    assert [v.source for v in versions] == [SOURCE_QUICK_NOTE]
    assert versions[0].text == "One\nTwo\nThree"


async def test_an_edit_between_quick_notes_ends_the_run(
    db: AsyncSession, campaign: Campaign, confirmed_session: Session, gm_user: User
):
    """Nothing is ever folded over another save: the version the edit wrote
    must still be there to put back."""
    await session_note_service.append_quick(
        db, confirmed_session, NOTE_GM, "One", actor_id=gm_user.id
    )
    await session_note_service.save(
        db, confirmed_session, NOTE_GM, "One, tidied", actor_id=gm_user.id
    )
    await session_note_service.append_quick(
        db, confirmed_session, NOTE_GM, "Two", actor_id=gm_user.id
    )

    versions = await _gm_versions(db, confirmed_session)
    assert [(v.source, v.text) for v in versions] == [
        (SOURCE_QUICK_NOTE, "One"),
        (SOURCE_EDIT, "One, tidied"),
        (SOURCE_QUICK_NOTE, "One, tidied\nTwo"),
    ]


async def test_another_gms_quick_note_starts_its_own_version(
    db: AsyncSession, campaign: Campaign, confirmed_session: Session, gm_user: User
):
    co_gm = await _user(db, "Maren")
    db.add(
        CampaignMember(campaign_id=campaign.id, user_id=co_gm.id, role=MemberRole.gm)
    )
    await db.flush()

    await session_note_service.append_quick(
        db, confirmed_session, NOTE_GM, "One", actor_id=gm_user.id
    )
    await session_note_service.append_quick(
        db, confirmed_session, NOTE_GM, "Two", actor_id=co_gm.id
    )

    versions = await _gm_versions(db, confirmed_session)
    assert [(v.created_by, v.text) for v in versions] == [
        (gm_user.id, "One"),
        (co_gm.id, "One\nTwo"),
    ]


async def test_a_quick_note_after_a_long_gap_starts_a_new_version(
    db: AsyncSession, campaign: Campaign, confirmed_session: Session, gm_user: User
):
    await session_note_service.append_quick(
        db, confirmed_session, NOTE_GM, "One", actor_id=gm_user.id
    )
    first = (await _gm_versions(db, confirmed_session))[0]
    first.created_at = datetime.now(timezone.utc) - timedelta(minutes=31)
    await db.flush()

    await session_note_service.append_quick(
        db, confirmed_session, NOTE_GM, "Two", actor_id=gm_user.id
    )

    versions = await _gm_versions(db, confirmed_session)
    assert [v.text for v in versions] == ["One", "One\nTwo"]


def test_the_stamp_always_shows_hours():
    assert session_note_service.format_stamp(0) == "0:00:00"
    assert session_note_service.format_stamp(760) == "0:12:40"
    assert session_note_service.format_stamp(6137) == "1:42:17"
    assert session_note_service.format_stamp(-4) == "0:00:00"


async def test_an_unreachable_bot_is_told_without_the_exception(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    await _bot_ready(db, campaign)
    await _due_in(db, confirmed_session, minutes=10)
    bot = _bot_answers(200, {})
    bot.post = AsyncMock(side_effect=OSError("secret-detail"))

    with patch("httpx.AsyncClient", return_value=bot):
        for verb in ("start", "stop"):
            resp = await gm_client.post(
                f"/api/sessions/{confirmed_session.id}/record/{verb}"
            )
            assert resp.status_code == 503, verb
            assert "secret-detail" not in resp.text
