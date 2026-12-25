"""Deleting a session nothing has happened on (D298), the series' same-day rule
(D299) and untitled sessions reading "Session N" (D300). #1156."""

from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.notification import Notification
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import RsvpStatus, SessionAttendance
from app.models.session_note import NOTE_MINE, SessionNote
from app.models.session_reminder_sent import SessionReminderSent
from app.models.session_series import SeriesCadence, SessionSeries, SessionSeriesSkip
from app.models.shelf_card import ShelfCard
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.models.vote import Availability, Vote
from app.schemas.series import SeriesCreate
from app.services import series_service, session_deletion, session_service
from app.services.session_label import display_title, session_name
from app.tasks.reminder_tasks import _materialize_session_series_async

ZONE = "America/Chicago"
EIGHT_PM = time(20, 0)


# ── Helpers ───────────────────────────────────────────────────────────────────


def _wall(day: date, at: time = EIGHT_PM) -> datetime:
    return (
        datetime.combine(day, at)
        .replace(tzinfo=ZoneInfo(ZONE))
        .astimezone(timezone.utc)
    )


def _in_days(n: int) -> date:
    return datetime.now(timezone.utc).date() + timedelta(days=n)


@pytest_asyncio.fixture
async def table(
    db: AsyncSession, campaign_with_player: Campaign, gm_user: User, player_user: User
) -> Campaign:
    campaign_with_player.timezone = ZONE
    await db.flush()
    return campaign_with_player


@pytest.fixture
def quiet():
    """Every hand-off a cancellation would make, captured so a test can assert
    that a deletion made none of them."""
    with (
        patch("app.tasks.announcement_tasks.send_session_cancelled") as cancelled,
        patch("app.tasks.announcement_tasks.send_session_confirmed") as confirmed,
        patch("app.tasks.announcement_tasks.send_session_proposed") as proposed,
        patch("app.services.bot_pubsub.publish_bot_event_async") as bot_event,
    ):
        yield cancelled, confirmed, proposed, bot_event


async def _session(
    db: AsyncSession,
    campaign: Campaign,
    gm: User,
    *,
    days: int = 20,
    title: str | None = None,
    series: SessionSeries | None = None,
    occurrence: date | None = None,
    at: time = EIGHT_PM,
    status: SessionStatus = SessionStatus.confirmed,
) -> Session:
    when = _wall(_in_days(days), at)
    s = Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=status,
        confirmed_time=when,
        end_time=when + timedelta(hours=3),
        created_by=gm.id,
        series_id=series.id if series else None,
        series_occurrence_date=occurrence,
    )
    db.add(s)
    await db.flush()
    db.add(TimeSlot(session_id=s.id, proposed_time=when))
    await db.flush()
    return s


async def _series(db: AsyncSession, campaign: Campaign, gm: User, start: date):
    return await series_service.create_series(
        db,
        campaign.id,
        gm,
        SeriesCreate(
            cadence=SeriesCadence.biweekly,
            weekday=start.weekday(),
            time_of_day=EIGHT_PM,
            start_date=start,
            default_duration_minutes=180,
            title_template=None,
        ),
    )


async def _notification_count(db: AsyncSession) -> int:
    return await db.scalar(select(func.count()).select_from(Notification))


@asynccontextmanager
async def _task_db(db: AsyncSession):
    yield db


async def _materialize(db: AsyncSession) -> None:
    with patch("app.database.task_session", lambda: _task_db(db)):
        await _materialize_session_series_async()


# ── What "empty" means: one test per reason it is not ────────────────────────


async def test_a_fresh_session_is_empty(db, table, gm_user):
    s = await _session(db, table, gm_user)
    assert await session_deletion.not_empty_reason(db, s) is None


async def _add_attendance(db, s, gm, player):
    db.add(
        SessionAttendance(
            session_id=s.id, user_id=player.id, rsvp_status=RsvpStatus.yes
        )
    )


async def _add_vote(db, s, gm, player):
    slot = (
        await db.execute(select(TimeSlot).where(TimeSlot.session_id == s.id))
    ).scalar_one()
    db.add(Vote(time_slot_id=slot.id, user_id=player.id, availability=Availability.yes))


async def _add_note(db, s, gm, player):
    db.add(
        SessionNote(session_id=s.id, user_id=gm.id, content="x", visibility=NOTE_MINE)
    )


async def _add_shelf_card(db, s, gm, player):
    db.add(ShelfCard(session_id=s.id, card_kind="note", snapshot={}, position={}))


async def _add_reminder_sent(db, s, gm, player):
    db.add(SessionReminderSent(session_id=s.id, offset_minutes=60))


async def _add_notification(db, s, gm, player):
    db.add(
        Notification(
            user_id=player.id,
            campaign_id=s.campaign_id,
            kind="session_confirmed",
            subject_type="session",
            subject_id=s.id,
        )
    )


@pytest.mark.parametrize(
    "add,reason",
    [
        (_add_attendance, "session_attendance"),
        (_add_vote, "votes"),
        (_add_note, "session_notes"),
        (_add_shelf_card, "shelf_cards"),
        (_add_reminder_sent, "session_reminders_sent"),
        (_add_notification, "notifications"),
    ],
)
async def test_something_filed_to_a_session_makes_it_not_empty(
    db, table, gm_user, player_user, add, reason
):
    s = await _session(db, table, gm_user)
    await add(db, s, gm_user, player_user)
    await db.flush()
    assert await session_deletion.not_empty_reason(db, s) == reason


@pytest.mark.parametrize(
    "change,reason",
    [
        ({"status": SessionStatus.completed}, "status"),
        ({"status": SessionStatus.in_progress}, "status"),
        ({"status": SessionStatus.cancelled}, "status"),
        ({"started_at": datetime.now(timezone.utc)}, "started_at"),
        (
            {"uncancelled_at": datetime.now(timezone.utc)},
            "uncancelled_at",
        ),
        ({"transcript": "Hello"}, "transcript"),
        ({"summary": "A recap."}, "summary"),
        ({"audio_file_path": "/audio/x"}, "audio_file_path"),
        ({"recorded_seconds": 90}, "recorded_seconds"),
        ({"description": "Bring dice"}, "description"),
        ({"beat_notes": "A strong start"}, "beat_notes"),
        ({"recording_url": "https://x"}, "recording_url"),
    ],
)
async def test_what_the_row_itself_holds_makes_it_not_empty(
    db, table, gm_user, change, reason
):
    s = await _session(db, table, gm_user)
    for key, value in change.items():
        setattr(s, key, value)
    await db.flush()
    assert await session_deletion.not_empty_reason(db, s) == reason


async def test_a_blank_description_does_not_count(db, table, gm_user):
    s = await _session(db, table, gm_user)
    s.description = "   "
    await db.flush()
    assert await session_deletion.can_delete(db, s)


# ── The route ─────────────────────────────────────────────────────────────────


async def test_delete_happy_path_tells_nobody(
    db, table, gm_user, gm_client: AsyncClient, quiet
):
    cancelled, confirmed, proposed, bot_event = quiet
    s = await _session(db, table, gm_user)
    before = await _notification_count(db)

    r = await gm_client.post(f"/api/sessions/{s.id}/delete")

    assert r.status_code == 204, r.text
    assert await db.get(Session, s.id) is None
    assert (await gm_client.get(f"/api/sessions/{s.id}")).status_code == 404
    assert await _notification_count(db) == before
    for mock in (cancelled, confirmed, proposed, bot_event):
        mock.assert_not_called()
        mock.delay.assert_not_called()


async def test_can_delete_is_on_the_gm_read_and_follows_the_same_answer(
    db, table, gm_user, player_user, gm_client
):
    s = await _session(db, table, gm_user)
    got = (await gm_client.get(f"/api/sessions/{s.id}")).json()
    assert got["can_delete"] is True
    await _add_note(db, s, gm_user, player_user)
    await db.flush()
    assert (await gm_client.get(f"/api/sessions/{s.id}")).json()["can_delete"] is False


async def test_a_player_is_never_offered_delete(db, table, gm_user, player_client):
    s = await _session(db, table, gm_user)
    got = (await player_client.get(f"/api/sessions/{s.id}")).json()
    assert got["can_delete"] is False


async def test_a_session_that_is_not_empty_is_refused_in_one_sentence(
    db, table, gm_user, player_user, gm_client
):
    s = await _session(db, table, gm_user)
    await _add_attendance(db, s, gm_user, player_user)
    await db.flush()
    r = await gm_client.post(f"/api/sessions/{s.id}/delete")
    assert r.status_code == 409
    assert r.json() == {"detail": session_deletion.NOT_EMPTY}
    assert await db.get(Session, s.id) is not None


async def test_a_player_cannot_delete(db, table, gm_user, player_client):
    s = await _session(db, table, gm_user)
    r = await player_client.post(f"/api/sessions/{s.id}/delete")
    assert r.status_code in (403, 404)
    assert await db.get(Session, s.id) is not None


async def test_delete_is_audited(db, table, gm_user, gm_client):
    from app.models.audit_log import AuditLog

    s = await _session(db, table, gm_user)
    await gm_client.post(f"/api/sessions/{s.id}/delete")
    row = await db.scalar(
        select(AuditLog).where(
            AuditLog.event == "session.deleted", AuditLog.target_id == str(s.id)
        )
    )
    assert row is not None and row.actor_id == gm_user.id


async def test_delete_on_the_old_route_still_cancels(db, table, gm_user, gm_client):
    s = await _session(db, table, gm_user)
    with patch("app.services.session_service.enqueue") as enq:
        r = await gm_client.delete(f"/api/sessions/{s.id}")
    assert r.status_code == 204
    await db.refresh(s)
    assert s.status == SessionStatus.cancelled
    enq.assert_called_once()


async def test_the_number_is_not_given_again(db, table, gm_user, gm_client):
    first = await _session(db, table, gm_user, days=20)
    gone = await _session(db, table, gm_user, days=21)
    await gm_client.post(f"/api/sessions/{gone.id}/delete")
    later = await _session(db, table, gm_user, days=22)
    assert later.number > gone.number > first.number
    numbers = set(
        (
            await db.execute(
                select(Session.number).where(Session.campaign_id == table.id)
            )
        ).scalars()
    )
    assert gone.number not in numbers


# ── A series does not make a deleted occurrence again ────────────────────────


async def test_a_deleted_occurrence_is_not_made_again_and_the_rest_stay(
    db, table, gm_user, gm_client
):
    start = _in_days(2)
    series = await _series(db, table, gm_user, start)
    await _materialize(db)
    made = (
        (
            await db.execute(
                select(Session)
                .where(Session.series_id == series.id)
                .order_by(Session.series_occurrence_date)
            )
        )
        .scalars()
        .all()
    )
    assert len(made) >= 2
    first, rest = made[0], made[1:]
    kept = {s.id: (s.series_occurrence_date, s.number) for s in rest}

    r = await gm_client.post(f"/api/sessions/{first.id}/delete")
    assert r.status_code == 204, r.text
    assert await db.get(SessionSeriesSkip, (series.id, first.series_occurrence_date))

    await _materialize(db)
    await _materialize(db)

    now = (
        (await db.execute(select(Session).where(Session.series_id == series.id)))
        .scalars()
        .all()
    )
    dates = {s.series_occurrence_date for s in now}
    assert first.series_occurrence_date not in dates
    assert {s.id: (s.series_occurrence_date, s.number) for s in now} == kept


async def test_deleting_the_latest_occurrence_does_not_bring_it_back(
    db, table, gm_user, gm_client
):
    series = await _series(db, table, gm_user, _in_days(1))
    await _materialize(db)
    last = (
        (
            await db.execute(
                select(Session)
                .where(Session.series_id == series.id)
                .order_by(Session.series_occurrence_date.desc())
            )
        )
        .scalars()
        .first()
    )
    gone = last.series_occurrence_date
    await gm_client.post(f"/api/sessions/{last.id}/delete")
    await _materialize(db)
    assert gone not in set(
        (
            await db.execute(
                select(Session.series_occurrence_date).where(
                    Session.series_id == series.id
                )
            )
        ).scalars()
    )


async def test_the_series_ending_and_detaching_are_unaffected(
    db, table, gm_user, gm_client
):
    series = await _series(db, table, gm_user, _in_days(1))
    await _materialize(db)
    sessions = (
        (await db.execute(select(Session).where(Session.series_id == series.id)))
        .scalars()
        .all()
    )
    first, second = sorted(sessions, key=lambda s: s.series_occurrence_date)[:2]
    await gm_client.post(f"/api/sessions/{first.id}/delete")
    # A skipped date still counts towards `count`.
    series.count = 2
    await db.flush()
    await _materialize(db)
    assert (
        await db.scalar(
            select(func.count())
            .select_from(Session)
            .where(Session.series_id == series.id)
        )
    ) == 1
    # Taking the other out of the series remembers its date too, so the series
    # doesn't make that evening a second time (#1637).
    evening = second.series_occurrence_date
    await series_service.detach_session_from_series(db, second)
    assert second.series_id is None
    skips = await db.scalar(select(func.count()).select_from(SessionSeriesSkip))
    assert skips == 2
    series.count = None
    await db.flush()
    await _materialize(db)
    made = (
        await db.execute(
            select(Session.series_occurrence_date).where(Session.series_id == series.id)
        )
    ).scalars()
    assert evening not in set(made)


# ── D299: the series' own day ────────────────────────────────────────────────


async def test_the_series_makes_no_second_session_on_a_day_one_of_its_own_stands(
    db, table, gm_user
):
    start = _in_days(2)
    series = await _series(db, table, gm_user, start)
    # A session of the series moved onto the second pattern day, 18:00, and
    # holding some other date: the series must see that day as taken.
    second_day = start + timedelta(days=14)
    moved = await _session(
        db,
        table,
        gm_user,
        days=(second_day - _in_days(0)).days,
        at=time(18, 0),
        series=series,
        occurrence=start,
    )
    await _materialize(db)
    rows = (
        (await db.execute(select(Session).where(Session.series_id == series.id)))
        .scalars()
        .all()
    )
    assert second_day not in {
        s.series_occurrence_date for s in rows if s.id != moved.id
    }
    on_that_day = [
        s
        for s in rows
        if series_service.local_day(s.confirmed_time, ZONE) == second_day
    ]
    assert [s.id for s in on_that_day] == [moved.id]
    # The materialiser's floor (#804) already keeps it off any day behind a
    # placed session; the same-day rule says it out loud and survives a change
    # to the floor. Either way: one session on that day, never two.


async def test_the_move_plan_names_the_series_session_already_on_the_day(
    db, table, gm_user, gm_client
):
    start = _in_days(2)
    series = await _series(db, table, gm_user, start)
    mover = await _session(db, table, gm_user, days=2, series=series, occurrence=start)
    other_day = start + timedelta(days=14)
    other = await _session(
        db,
        table,
        gm_user,
        days=(other_day - _in_days(0)).days,
        series=series,
        occurrence=other_day,
    )
    # Earlier moves never ripple, so the other stays and is reported.
    plan = await session_service.plan_move(db, other, _wall(start, time(18, 0)))
    assert [s.id for s in plan.same_day] == [mover.id]
    preview = session_service.ripple_preview(plan)
    assert [i.session_id for i in preview.same_day] == [mover.id]
    assert preview.same_day[0].number == mover.number

    r = await gm_client.get(
        f"/api/sessions/{other.id}/reschedule-preview",
        params={"to": _wall(start, time(18, 0)).isoformat()},
    )
    assert r.status_code == 200
    assert [i["session_id"] for i in r.json()["same_day"]] == [str(mover.id)]


async def test_a_move_onto_a_free_day_reports_no_clash(db, table, gm_user):
    start = _in_days(2)
    series = await _series(db, table, gm_user, start)
    s = await _session(db, table, gm_user, days=2, series=series, occurrence=start)
    plan = await session_service.plan_move(db, s, _wall(start + timedelta(days=3)))
    assert plan.same_day == []


# ── D300: an untitled session is never blank ─────────────────────────────────


def test_the_label_helper():
    class S:
        def __init__(self, number, title):
            self.number, self.title = number, title

    assert display_title(S(16, None)) == "Session 16"
    assert display_title(S(16, "  ")) == "Session 16"
    assert display_title(S(16, "The Salt Marshal")) == "The Salt Marshal"
    assert session_name(S(16, "x")) == "Session 16"
    assert display_title(S(None, None)) == "This session"


async def test_the_calendar_feed_names_an_untitled_session(db, table, gm_user):
    from app.services import calendar_service

    s = await _session(db, table, gm_user, title=None)
    ics = calendar_service.build_single_session_ics(s, table.name)
    assert f"Session {s.number}" in ics
    assert "Game Session" not in ics


async def test_the_bot_is_sent_session_n_for_an_untitled_session(db, table, gm_user):
    from app.tasks import announcement_tasks

    assert announcement_tasks._named_by_number({"number": 16}) == "Session 16"
    s = await _session(db, table, gm_user, title=None)
    assert display_title(s) == f"Session {s.number}"


async def test_a_cancellation_is_queued_with_session_n_for_an_untitled_session(
    db, table, gm_user
):
    s = await _session(db, table, gm_user, title=None)
    with patch("app.services.session_service.enqueue") as enq:
        await session_service.cancel_session(db, s, by=gm_user)
    args = enq.call_args.args
    assert f"Session {s.number}" in args
    assert "Untitled session" not in args


async def test_search_names_an_untitled_session(db, table, gm_user):
    from app.routers import search

    s = await _session(db, table, gm_user, title=None)
    s.summary = "The party reached the ferry."
    await db.flush()
    items = await search._sessions(db, table.id, "ferry")
    assert [i.title for i in items] == [f"Session {s.number}"]
