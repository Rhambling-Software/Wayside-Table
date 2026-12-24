"""Which reminders are sent, and what a poll does after an outage (#1638)."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_reminder_sent import SessionReminderSent
from app.models.user import User
from app.notifications.discord import _time_left
from app.services import poll_heartbeat
from app.tasks.reminder_tasks import (
    DEFAULT_REMINDER_OFFSETS_MINUTES,
    _poll_session_reminders_async,
)

NOW = datetime(2026, 11, 9, 12, 0, tzinfo=timezone.utc)
REMINDERS = poll_heartbeat.SESSION_REMINDERS


async def _ran(ago: timedelta, now: datetime | None = None) -> None:
    await poll_heartbeat.finished(REMINDERS, (now or datetime.now(timezone.utc)) - ago)


async def _session(
    db: AsyncSession, campaign: Campaign, gm: User, starts_in: timedelta
) -> Session:
    session = Session(
        campaign_id=campaign.id,
        title="The Council",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + starts_in,
        created_by=gm.id,
    )
    db.add(session)
    await db.flush()
    return session


async def _poll() -> list[float]:
    """Run the poll once; the ``hours_until`` of each reminder it sent."""
    backend = MagicMock()
    with patch("app.tasks.reminder_tasks._BACKENDS", [backend]):
        await _poll_session_reminders_async()
    return [call.kwargs["hours_until"] for call in backend.send_reminder.mock_calls]


async def _claimed(db: AsyncSession, session: Session) -> list[int]:
    return sorted(
        await db.scalars(
            select(SessionReminderSent.offset_minutes).where(
                SessionReminderSent.session_id == session.id
            )
        )
    )


@pytest.fixture
def hooked(campaign: Campaign, same_task_session) -> Campaign:
    """A campaign whose reminders go to a webhook."""
    campaign.discord_webhook_url = "https://discord.com/api/webhooks/1/tok"
    return campaign


# ── How far back ─────────────────────────────────────────────────────────────


async def test_the_first_poll_looks_back_five_minutes():
    assert await poll_heartbeat.look_back_to(REMINDERS, NOW) == NOW - timedelta(
        minutes=5
    )


@pytest.mark.parametrize(
    ("away", "back"),
    [
        (timedelta(minutes=1), timedelta(minutes=5)),
        (timedelta(minutes=30), timedelta(minutes=30)),
        (timedelta(days=2), timedelta(hours=1)),
    ],
)
async def test_a_poll_looks_back_to_the_one_before_it(away, back):
    await _ran(away, NOW)
    assert await poll_heartbeat.look_back_to(REMINDERS, NOW) == NOW - back


async def test_each_poll_has_its_own_record():
    await _ran(timedelta(minutes=30), NOW)
    assert await poll_heartbeat.look_back_to(
        poll_heartbeat.RSVP_NUDGES, NOW
    ) == NOW - timedelta(minutes=5)


async def test_without_redis_a_poll_looks_back_five_minutes(monkeypatch):
    def down():
        raise ConnectionError("redis is away")

    monkeypatch.setattr(poll_heartbeat, "redis_pool", SimpleNamespace(client=down))
    await poll_heartbeat.finished(REMINDERS, NOW)
    assert await poll_heartbeat.look_back_to(REMINDERS, NOW) == NOW - timedelta(
        minutes=5
    )


# ── What is sent ─────────────────────────────────────────────────────────────


async def test_a_gm_who_removed_every_reminder_gets_none(
    db: AsyncSession, hooked: Campaign, gm_user: User
):
    hooked.reminder_offsets_minutes = []
    session = await _session(db, hooked, gm_user, timedelta(minutes=60, seconds=-10))
    assert await _poll() == []
    assert await _claimed(db, session) == []


@pytest.mark.parametrize("offset", DEFAULT_REMINDER_OFFSETS_MINUTES)
async def test_a_campaign_that_never_chose_has_the_usual_three(
    db: AsyncSession, hooked: Campaign, gm_user: User, offset: int
):
    hooked.reminder_offsets_minutes = None
    await _session(db, hooked, gm_user, timedelta(minutes=offset, seconds=-10))
    assert await _poll() == [offset / 60]


async def test_a_reminder_missed_in_an_outage_is_sent_with_the_time_really_left(
    db: AsyncSession, hooked: Campaign, gm_user: User
):
    hooked.reminder_offsets_minutes = [60]
    session = await _session(db, hooked, gm_user, timedelta(minutes=40))
    # Twenty minutes late: a poll that ran on time leaves it alone.
    await _ran(timedelta(minutes=1))
    assert await _poll() == []

    await _ran(timedelta(minutes=30))
    assert await _poll() == [pytest.approx(40 / 60)]
    assert await _claimed(db, session) == [60]
    # The poll recorded itself, and the reminder is claimed.
    assert await _poll() == []


async def test_only_the_nearest_of_several_missed_reminders_is_sent(
    db: AsyncSession, hooked: Campaign, gm_user: User
):
    hooked.reminder_offsets_minutes = [90, 60]
    session = await _session(db, hooked, gm_user, timedelta(minutes=50))
    await _ran(timedelta(minutes=55))
    assert await _poll() == [pytest.approx(50 / 60)]
    assert await _claimed(db, session) == [60, 90]


async def test_a_session_that_has_started_gets_no_late_reminder(
    db: AsyncSession, hooked: Campaign, gm_user: User
):
    hooked.reminder_offsets_minutes = [15]
    await _session(db, hooked, gm_user, timedelta(minutes=-2))
    await _ran(timedelta(minutes=40))
    assert await _poll() == []


@pytest.mark.parametrize(
    ("minutes", "label"),
    [
        (1, "1 minute"),
        (30, "30 minutes"),
        (60, "1 hour"),
        (90, "90 minutes"),
        (24 * 60, "24 hours"),
        (72 * 60, "3 days"),
        (7 * 24 * 60, "1 week"),
    ],
)
def test_the_time_left_reads_as_a_person_would_say_it(minutes, label):
    assert _time_left(minutes / 60) == label
