"""The two polls that claim an "already told" marker, on a real session (#1115).

``poll_session_reminders`` and ``poll_session_at_risk`` each insert a marker
row and take a unique-constraint failure to mean "already told". They used to
answer that failure with ``await db.rollback()``, which expires every row the
session has loaded; the log line straight after read ``session.id``, an
expired column, outside ``await``, and SQLAlchemy raised ``MissingGreenlet``.
"Already told" is what every poll after the first finds, so the poll died on
the first such session and never reached the ones after it.

**Why these tests do not use the ``db`` fixture.** The polls' other tests run
them on the test's own session (``same_task_session``), where every row was
added inside the one transaction that never commits. A rollback there does not
expire those rows: it expunges them, with their values still loaded, so
``session.id`` reads fine and the crash cannot happen. The tests here commit
their rows for real and let the poll open its own ``task_session()``, exactly
as the worker does, so the rows the poll loads are persistent and a rollback
expires them. They clean up after themselves by deleting what they made.
"""

import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import delete, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.notification import Notification
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_at_risk_notified import SessionAtRiskNotified
from app.models.session_reminder_sent import SessionReminderSent
from app.models.user import User
from app.models.user_availability import UserAbsence


class _Committed:
    """Rows that are really in the database, and their removal."""

    def __init__(self, factory: async_sessionmaker) -> None:
        self._factory = factory
        self.user_ids: list[uuid.UUID] = []
        self.campaign_ids: list[uuid.UUID] = []

    async def user(self, name: str) -> uuid.UUID:
        async with self._factory() as db:
            user = User(
                oidc_sub=f"{name}-{uuid.uuid4()}",
                oidc_issuer="http://test-issuer",
                display_name=name,
                timezone="UTC",
            )
            db.add(user)
            await db.commit()
            self.user_ids.append(user.id)
            return user.id

    async def campaign(self, gm_id: uuid.UUID, **fields) -> uuid.UUID:
        async with self._factory() as db:
            campaign = Campaign(
                name="Poll Claims", game_system="D&D 5e", owner_id=gm_id, **fields
            )
            db.add(campaign)
            await db.flush()
            db.add(
                CampaignMember(
                    campaign_id=campaign.id, user_id=gm_id, role=MemberRole.gm
                )
            )
            await db.commit()
            self.campaign_ids.append(campaign.id)
            return campaign.id

    async def player(self, campaign_id: uuid.UUID, name: str) -> uuid.UUID:
        user_id = await self.user(name)
        async with self._factory() as db:
            db.add(
                CampaignMember(
                    campaign_id=campaign_id, user_id=user_id, role=MemberRole.player
                )
            )
            await db.commit()
        return user_id

    async def absence(self, user_id: uuid.UUID, start: date, end: date) -> None:
        async with self._factory() as db:
            db.add(UserAbsence(user_id=user_id, start_date=start, end_date=end))
            await db.commit()

    async def session(
        self, campaign_id: uuid.UUID, gm_id: uuid.UUID, title: str, when: datetime
    ) -> uuid.UUID:
        async with self._factory() as db:
            session = Session(
                campaign_id=campaign_id,
                title=title,
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.confirmed,
                confirmed_time=when,
                created_by=gm_id,
            )
            db.add(session)
            await db.commit()
            return session.id

    async def scalars(self, statement) -> list:
        async with self._factory() as db:
            return list((await db.execute(statement)).scalars().all())

    async def remove(self) -> None:
        async with self._factory() as db:
            # Nothing takes these with it, and other tests count every one.
            await db.execute(
                delete(AuditLog).where(AuditLog.campaign_id.in_(self.campaign_ids))
            )
            # The campaign first: it takes its sessions, their markers and the
            # notifications with it, and its owner cannot go while it stands.
            if self.campaign_ids:
                await db.execute(
                    delete(Campaign).where(Campaign.id.in_(self.campaign_ids))
                )
            if self.user_ids:
                await db.execute(delete(User).where(User.id.in_(self.user_ids)))
            await db.commit()


@pytest_asyncio.fixture
async def committed(engine):
    """Rows committed for real, as ``task_session()`` needs to see them."""
    rows = _Committed(
        async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    )
    try:
        yield rows
    finally:
        await rows.remove()


def _no_outbound():
    """The bell rows are written; nothing is handed to a broker."""
    return patch(
        "app.services.notification_service._queue_deliveries", lambda _ids: None
    )


# ── poll_session_at_risk ─────────────────────────────────────────────────────


async def _at_risk_campaign(committed: _Committed) -> tuple[uuid.UUID, uuid.UUID]:
    """Quorum 3, a GM and two players, one of them away all week: likely 2."""
    gm_id = await committed.user("GM")
    campaign_id = await committed.campaign(
        gm_id,
        guild_id="777666555444333222",
        notification_channel_id="999888777666555444",
        quorum_min_players=3,
    )
    away = await committed.player(campaign_id, "Away")
    await committed.player(campaign_id, "Here")
    today = datetime.now(timezone.utc).date()
    await committed.absence(away, today, today + timedelta(days=7))
    return gm_id, campaign_id


async def _poll_at_risk() -> list[str]:
    """Run the poll as the worker does; the session ids it warned about."""
    from app.tasks.reminder_tasks import _poll_session_at_risk_async

    with (
        _no_outbound(),
        patch("app.tasks.reminder_tasks.publish_bot_event") as publish,
    ):
        await _poll_session_at_risk_async()
    return [call.args[0]["session_id"] for call in publish.call_args_list]


async def _at_risk_bell_rows(committed: _Committed, session_id: uuid.UUID) -> list:
    return await committed.scalars(
        select(Notification).where(
            Notification.subject_id == session_id,
            Notification.kind == "session_at_risk",
        )
    )


async def _at_risk_markers(committed: _Committed, session_id: uuid.UUID) -> list:
    return await committed.scalars(
        select(SessionAtRiskNotified).where(
            SessionAtRiskNotified.session_id == session_id
        )
    )


async def test_at_risk_poll_passes_a_session_already_warned_about(
    committed: _Committed,
):
    """A session already warned about is passed over, and the next one is told."""
    gm_id, campaign_id = await _at_risk_campaign(committed)
    now = datetime.now(timezone.utc)
    first = await committed.session(
        campaign_id, gm_id, "First", now + timedelta(days=2)
    )

    assert await _poll_at_risk() == [str(first)]
    assert len(await _at_risk_markers(committed, first)) == 1

    second = await committed.session(
        campaign_id, gm_id, "Second", now + timedelta(days=3)
    )

    # ``first`` has its marker. This is the poll that raised MissingGreenlet.
    assert await _poll_at_risk() == [str(second)]
    assert len(await _at_risk_markers(committed, first)) == 1
    assert len(await _at_risk_markers(committed, second)) == 1
    # One row in the GM's bell for each: the first was not told twice.
    assert len(await _at_risk_bell_rows(committed, first)) == 1
    assert len(await _at_risk_bell_rows(committed, second)) == 1

    # And again, with both already warned about: nothing new, nothing raised.
    assert await _poll_at_risk() == []
    assert len(await _at_risk_bell_rows(committed, first)) == 1
    assert len(await _at_risk_bell_rows(committed, second)) == 1


async def test_at_risk_poll_goes_on_after_a_warning_that_fails(
    committed: _Committed,
):
    """One session's failed warning leaves no marker and does not end the poll."""
    from app.tasks.reminder_tasks import _poll_session_at_risk_async

    gm_id, campaign_id = await _at_risk_campaign(committed)
    now = datetime.now(timezone.utc)
    sessions = [
        await committed.session(campaign_id, gm_id, "One", now + timedelta(days=2)),
        await committed.session(campaign_id, gm_id, "Two", now + timedelta(days=3)),
    ]

    publish = MagicMock(side_effect=[RuntimeError("no broker"), None])
    with _no_outbound(), patch("app.tasks.reminder_tasks.publish_bot_event", publish):
        await _poll_session_at_risk_async()

    # Both were tried, whichever came first, and only the one that went out
    # is marked: the other is tried again by the next poll.
    assert publish.call_count == 2
    marked = [s for s in sessions if await _at_risk_markers(committed, s)]
    assert len(marked) == 1
    (unmarked,) = [s for s in sessions if s not in marked]
    assert await _at_risk_bell_rows(committed, unmarked) == []

    assert await _poll_at_risk() == [str(unmarked)]
    assert len(await _at_risk_markers(committed, unmarked)) == 1


# ── poll_session_reminders ───────────────────────────────────────────────────


async def _reminder_campaign(
    committed: _Committed, offsets: list[int]
) -> tuple[uuid.UUID, uuid.UUID]:
    gm_id = await committed.user("GM")
    campaign_id = await committed.campaign(
        gm_id,
        discord_webhook_url="https://discord.com/api/webhooks/1/tok",
        reminder_offsets_minutes=offsets,
    )
    return gm_id, campaign_id


async def _poll_reminders(backend: MagicMock) -> None:
    from app.tasks.reminder_tasks import _poll_session_reminders_async

    with _no_outbound(), patch("app.tasks.reminder_tasks._BACKENDS", [backend]):
        await _poll_session_reminders_async()


def _reminded(backend: MagicMock) -> list[str]:
    return [call.kwargs["session_title"] for call in backend.send_reminder.mock_calls]


async def _reminder_markers(committed: _Committed, session_id: uuid.UUID) -> list[int]:
    rows = await committed.scalars(
        select(SessionReminderSent).where(SessionReminderSent.session_id == session_id)
    )
    return sorted(row.offset_minutes for row in rows)


async def test_reminder_poll_passes_a_reminder_already_sent(committed: _Committed):
    """A reminder already sent is passed over, and the next session gets its own."""
    gm_id, campaign_id = await _reminder_campaign(committed, [60])
    due = datetime.now(timezone.utc) + timedelta(minutes=60, seconds=-10)
    backend = MagicMock()

    first = await committed.session(campaign_id, gm_id, "First", due)
    await _poll_reminders(backend)
    assert _reminded(backend) == ["First"]
    assert await _reminder_markers(committed, first) == [60]

    second = await committed.session(campaign_id, gm_id, "Second", due)

    # ``(first, 60)`` is already sent. This is the poll that raised.
    await _poll_reminders(backend)
    assert _reminded(backend) == ["First", "Second"]
    assert await _reminder_markers(committed, first) == [60]
    assert await _reminder_markers(committed, second) == [60]

    # And again, inside the same window: nothing new, nothing raised.
    await _poll_reminders(backend)
    assert _reminded(backend) == ["First", "Second"]


async def test_reminder_poll_goes_on_after_a_reminder_that_fails(
    committed: _Committed,
):
    """A reminder that could not be sent is left unclaimed for the next poll,
    and another session's reminder still goes."""
    # Two offsets two minutes apart, so both fall due in one poll's window.
    gm_id, campaign_id = await _reminder_campaign(committed, [60, 58])
    due = datetime.now(timezone.utc) + timedelta(minutes=58, seconds=-10)
    failing = await committed.session(campaign_id, gm_id, "Webhook Down", due)
    other = await committed.session(campaign_id, gm_id, "Goes Out", due)

    down = True

    def send(**kwargs):
        if down and kwargs["session_title"] == "Webhook Down":
            raise RuntimeError("webhook down")

    backend = MagicMock()
    backend.send_reminder.side_effect = send

    # Each session is told once, though two of its reminders are due (#1639).
    await _poll_reminders(backend)
    assert sorted(_reminded(backend)) == ["Goes Out", "Webhook Down"]
    assert await _reminder_markers(committed, failing) == []
    assert await _reminder_markers(committed, other) == [58, 60]

    down = False
    await _poll_reminders(backend)
    assert _reminded(backend)[2:] == ["Webhook Down"]
    assert await _reminder_markers(committed, failing) == [58, 60]

    await _poll_reminders(backend)
    assert len(_reminded(backend)) == 3


@pytest.mark.parametrize("bad", [["x"], [10**12]])
async def test_one_campaign_whose_reminders_cannot_be_read_stops_nobody_elses(
    committed: _Committed, bad
):
    """Offsets no form would accept, as an older import could store them
    (#1654). The poll reads the sessions in no fixed order, so there is a good
    campaign on each side of the bad one."""
    due = datetime.now(timezone.utc) + timedelta(minutes=60, seconds=-10)
    for title, offsets in (("Before", [60]), ("Bad", bad), ("After", [60])):
        gm_id, campaign_id = await _reminder_campaign(committed, offsets)
        await committed.session(campaign_id, gm_id, title, due)
    backend = MagicMock()

    await _poll_reminders(backend)

    assert sorted(_reminded(backend)) == ["After", "Before"]


async def test_a_reminder_poll_that_loses_the_database_fails(committed: _Committed):
    """It must not count as a finished poll, or what came due meanwhile would
    be passed over by the next one (#1638)."""
    gm_id, campaign_id = await _reminder_campaign(committed, [60])
    due = datetime.now(timezone.utc) + timedelta(minutes=60, seconds=-10)
    await committed.session(campaign_id, gm_id, "Waiting", due)
    finished = AsyncMock()

    with (
        patch(
            "app.tasks.reminder_tasks._send_due_reminder",
            AsyncMock(side_effect=OperationalError("select", {}, Exception("gone"))),
        ),
        patch("app.services.poll_heartbeat.finished", finished),
        pytest.raises(OperationalError),
    ):
        await _poll_reminders(MagicMock())

    finished.assert_not_awaited()


# ── auto_complete_sessions ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "hours_ago, becomes",
    [(1, SessionStatus.in_progress), (48, SessionStatus.completed)],
)
async def test_what_auto_complete_changes_is_saved(
    committed: _Committed, hours_ago: int, becomes: SessionStatus
):
    """#1642: the start and the finish are each committed, not just flushed."""
    from app.tasks.reminder_tasks import _auto_complete_sessions_async

    gm_id = await committed.user("GM")
    campaign_id = await committed.campaign(gm_id)
    when = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
    session_id = await committed.session(campaign_id, gm_id, "Played", when)

    with _no_outbound():
        await _auto_complete_sessions_async()

    assert await committed.scalars(
        select(Session.status).where(Session.id == session_id)
    ) == [becomes]
