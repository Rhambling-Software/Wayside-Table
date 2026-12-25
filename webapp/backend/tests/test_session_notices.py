"""Everyone who was told a session was on hears when that changes (#1635).

Stopping a series, moving one, putting a canceled session back and sending a
confirmed one back to a vote each used to change the session and tell nobody,
which left people with a calendar entry for a night that wasn't happening.
"""

import uuid
from datetime import datetime, time, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import select

from app.models.notification import Notification, NotificationKind
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import RsvpStatus, SessionAttendance
from app.models.session_series import SeriesCadence
from app.models.timeslot import TimeSlot
from app.models.vote import Availability, Vote
from app.schemas.series import SeriesCreate, SeriesEditScope, SeriesUpdate
from app.services import attendance_service, series_service, session_service

CANCELLED = "app.tasks.reminder_tasks.send_session_cancelled"
CONFIRMED = "app.tasks.reminder_tasks.send_session_confirmed"
PROPOSED = "app.tasks.reminder_tasks.send_session_proposed"
WITHDRAW = "app.tasks.reminder_tasks.withdraw_calendar_invites"


def _now() -> datetime:
    return datetime.now(timezone.utc)


@pytest.fixture
def queued():
    """Every task ``session_service`` queues, as ``(name, args, kwargs)``."""
    calls: list[tuple[str, tuple, dict]] = []

    async def record(task, *args, **kwargs):
        calls.append((task.name, args, kwargs))

    with (
        patch("app.services.session_service.enqueue", new=record),
        patch(
            "app.services.session_service.off_loop",
            new=AsyncMock(return_value=MagicMock(id="close-task")),
        ),
    ):
        yield calls


def _names(queued) -> list[str]:
    return [name for name, _, _ in queued]


async def _session(db, campaign, gm, status=SessionStatus.confirmed, **kw) -> Session:
    kw.setdefault("scheduling_mode", SchedulingMode.direct)
    session = Session(
        campaign_id=campaign.id, title="S", status=status, created_by=gm.id, **kw
    )
    db.add(session)
    await db.flush()
    return session


async def _kinds(db, user) -> list[NotificationKind]:
    rows = await db.execute(
        select(Notification.kind).where(Notification.user_id == user.id)
    )
    return list(rows.scalars().all())


async def _series_sessions(db, campaign, gm):
    from app.tasks.reminder_tasks import _materialize_session_series_async

    start = _now().date() + timedelta(days=7)
    series = await series_service.create_series(
        db,
        campaign.id,
        gm,
        SeriesCreate(
            cadence=SeriesCadence.weekly,
            weekday=start.weekday(),
            time_of_day=time(23, 0),
            start_date=start,
            default_duration_minutes=180,
            title_template="Weekly",
        ),
    )
    await _materialize_session_series_async()
    rows = await db.execute(
        select(Session)
        .where(Session.series_id == series.id)
        .order_by(Session.confirmed_time)
    )
    sessions = list(rows.scalars().all())
    assert len(sessions) > 1
    return series, sessions


# ── Stopping a series ────────────────────────────────────────────────────────


async def test_stopping_a_series_cancels_each_session_properly(
    db,
    gm_client,
    campaign_with_player,
    gm_user,
    player_user,
    same_task_session,
    queued,
):
    series, sessions = await _series_sessions(db, campaign_with_player, gm_user)
    queued.clear()

    r = await gm_client.delete(f"/api/series/{series.id}?cancel_future=true")

    assert r.status_code == 204
    for session in sessions:
        await db.refresh(session)
        assert session.status == SessionStatus.cancelled
        assert session.cancelled_at is not None
    assert _names(queued).count(CANCELLED) == len(sessions)
    told = await _kinds(db, player_user)
    assert told.count(NotificationKind.session_cancelled) == len(sessions)


async def test_stopping_a_series_without_canceling_tells_nobody(
    db, campaign_with_player, gm_user, same_task_session, queued
):
    series, sessions = await _series_sessions(db, campaign_with_player, gm_user)
    queued.clear()

    await series_service.deactivate_series(db, series, cancel_future=False)

    assert queued == []
    await db.refresh(sessions[0])
    assert sessions[0].status == SessionStatus.confirmed


# ── Moving a series ──────────────────────────────────────────────────────────


async def test_retiming_a_series_asks_everyone_again(
    db,
    gm_client,
    campaign_with_player,
    gm_user,
    player_user,
    same_task_session,
    queued,
):
    series, sessions = await _series_sessions(db, campaign_with_player, gm_user)
    await attendance_service.upsert_rsvp(
        db, sessions[0].id, player_user.id, RsvpStatus.yes
    )
    before = (await _kinds(db, player_user)).count(NotificationKind.session_confirmed)
    gm_before = await _kinds(db, gm_user)
    queued.clear()

    r = await gm_client.patch(
        f"/api/series/{series.id}",
        json={"time_of_day": "15:00", "scope": "future_all"},
    )

    assert r.status_code == 200, r.text
    await db.refresh(sessions[0])
    assert sessions[0].confirmed_time.hour == 15
    answer = await db.scalar(
        select(SessionAttendance)
        .where(SessionAttendance.session_id == sessions[0].id)
        .execution_options(populate_existing=True)
    )
    assert answer is None or answer.rsvp_status is None
    assert _names(queued).count(CONFIRMED) == len(sessions)
    after = (await _kinds(db, player_user)).count(NotificationKind.session_confirmed)
    assert after - before == len(sessions)
    assert await _kinds(db, gm_user) == gm_before


async def test_a_new_length_keeps_the_answers_and_tells_nobody(
    db, campaign_with_player, gm_user, player_user, same_task_session, queued
):
    series, sessions = await _series_sessions(db, campaign_with_player, gm_user)
    await attendance_service.upsert_rsvp(
        db, sessions[0].id, player_user.id, RsvpStatus.yes
    )
    queued.clear()

    await series_service.update_series(
        db,
        series,
        SeriesUpdate(default_duration_minutes=60),
        SeriesEditScope.future_all,
    )

    await db.refresh(sessions[0])
    assert sessions[0].end_time - sessions[0].confirmed_time == timedelta(hours=1)
    answer = await db.scalar(
        select(SessionAttendance).where(SessionAttendance.session_id == sessions[0].id)
    )
    assert answer.rsvp_status == RsvpStatus.yes
    assert CONFIRMED not in _names(queued)


# ── Putting a canceled session back ──────────────────────────────────────────


async def test_putting_back_a_confirmed_session_tells_everyone(
    db, gm_client, campaign_with_player, gm_user, player_user, queued
):
    session = await _session(
        db, campaign_with_player, gm_user, confirmed_time=_now() + timedelta(days=3)
    )
    await gm_client.delete(f"/api/sessions/{session.id}")
    canceled_as = session.updated_at
    gm_before = await _kinds(db, gm_user)
    queued.clear()

    r = await gm_client.post(f"/api/sessions/{session.id}/uncancel")

    assert r.status_code == 200, r.text
    assert CONFIRMED in _names(queued)
    assert NotificationKind.session_confirmed in await _kinds(db, player_user)
    assert await _kinds(db, gm_user) == gm_before
    # The invite's SEQUENCE comes from here. A calendar ignores one that isn't
    # later than the cancellation it is undoing.
    assert session.updated_at > canceled_as


async def test_putting_back_a_session_already_gone_tells_nobody(
    db, campaign_with_player, gm_user, player_user, queued
):
    session = await _session(
        db,
        campaign_with_player,
        gm_user,
        SessionStatus.cancelled,
        confirmed_time=_now() - timedelta(days=1),
    )

    await session_service.uncancel_session(db, session)

    assert session.status == SessionStatus.confirmed
    assert queued == []
    assert await _kinds(db, player_user) == []


async def _canceled_vote(db, campaign, gm, *, starts: timedelta):
    session = await _session(
        db,
        campaign,
        gm,
        SessionStatus.cancelled,
        scheduling_mode=SchedulingMode.vote,
    )
    slots = [
        TimeSlot(
            session_id=session.id, proposed_time=_now() + starts + timedelta(days=n)
        )
        for n in range(2)
    ]
    db.add_all(slots)
    await db.flush()
    return session, slots


async def test_putting_back_a_vote_reopens_it_with_its_votes(
    db, campaign_with_player, gm_user, player_user, queued
):
    campaign_with_player.guild_id = "1"
    campaign_with_player.vote_auto_close_hours = 48
    session, slots = await _canceled_vote(
        db, campaign_with_player, gm_user, starts=timedelta(days=5)
    )
    db.add(
        Vote(
            time_slot_id=slots[0].id,
            user_id=player_user.id,
            availability=Availability.yes,
        )
    )
    await db.flush()

    await session_service.uncancel_session(db, session, actor_id=gm_user.id)

    assert session.status == SessionStatus.proposed
    assert session.vote_closes_at
    assert PROPOSED in _names(queued)
    assert await _kinds(db, player_user) == [NotificationKind.vote_opened]
    assert await _kinds(db, gm_user) == []
    kept = await db.scalar(select(Vote.id).where(Vote.time_slot_id == slots[0].id))
    assert kept is not None


async def test_putting_back_a_vote_whose_times_have_gone_tells_nobody(
    db, campaign_with_player, gm_user, player_user, queued
):
    session, _ = await _canceled_vote(
        db, campaign_with_player, gm_user, starts=-timedelta(days=5)
    )

    await session_service.uncancel_session(db, session)

    assert queued == []
    assert await _kinds(db, player_user) == []


# ── Back to a vote ───────────────────────────────────────────────────────────


async def test_back_to_a_vote_withdraws_the_old_time(
    db, campaign_with_player, gm_user, queued
):
    was = _now() + timedelta(days=3)
    session = await _session(
        db,
        campaign_with_player,
        gm_user,
        confirmed_time=was,
        end_time=was + timedelta(hours=2),
    )

    await session_service.reopen_session_for_voting(
        db, session, [_now() + timedelta(days=9), _now() + timedelta(days=10)]
    )

    (args,) = [args for name, args, _ in queued if name == WITHDRAW]
    assert args[0] == str(session.id)
    assert datetime.fromisoformat(args[1]) == was
    assert datetime.fromisoformat(args[2]) == was + timedelta(hours=2)
    # The session isn't canceled, so nothing says that it is.
    assert CANCELLED not in _names(queued)


async def test_reopening_a_vote_that_had_no_time_withdraws_nothing(
    db, vote_session, queued
):
    await session_service.reopen_session_for_voting(
        db, vote_session, [_now() + timedelta(days=9), _now() + timedelta(days=10)]
    )

    assert WITHDRAW not in _names(queued)


# ── A campaign on its own webhook ────────────────────────────────────────────


async def test_cancel_passes_the_campaigns_webhook(
    db, campaign_with_player, gm_user, queued
):
    campaign_with_player.discord_webhook_url = "https://discord.example/hook"
    session = await _session(
        db, campaign_with_player, gm_user, confirmed_time=_now() + timedelta(days=3)
    )

    await session_service.cancel_session(db, session, by=gm_user)

    (kwargs,) = [kwargs for name, _, kwargs in queued if name == CANCELLED]
    assert kwargs["webhook_url"] == "https://discord.example/hook"


def _run_cancelled(guild_id: str, **kwargs):
    from app.tasks import announcement_tasks

    with (
        patch(
            "app.tasks.announcement_tasks.publish_bot_event", return_value=True
        ) as bot,
        patch("app.tasks.announcement_tasks._send_calendar_invites"),
        patch("app.notifications.discord.DiscordNotificationBackend._post") as post,
    ):
        announcement_tasks.send_session_cancelled(
            str(uuid.uuid4()),
            str(uuid.uuid4()),
            "Amberwake",
            "The Ford",
            guild_id,
            "",
            "",
            "",
            **kwargs,
        )
    return bot, post


def test_a_campaign_without_the_bot_gets_the_cancellation_on_its_webhook():
    bot, post = _run_cancelled(
        "",
        reason="Snowed in",
        webhook_url="https://discord.example/hook",
        post_extra={"confirmed_time": "2027-01-09T19:00:00+00:00"},
    )

    bot.assert_not_called()
    url, payload = post.call_args.args
    assert url == "https://discord.example/hook"
    embed = payload["embeds"][0]
    assert "The Ford" in embed["title"]
    assert "Snowed in" in [f["value"] for f in embed["fields"]]


def test_a_campaign_with_the_bot_is_not_told_twice():
    bot, post = _run_cancelled("1", webhook_url="https://discord.example/hook")

    bot.assert_called_once()
    post.assert_not_called()
