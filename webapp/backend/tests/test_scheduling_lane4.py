"""What scheduling needs for lane 4 (#730): D99, D100, D101, #804 and Q-14.

- **D99** — moving a session re-asks everyone: the answers were about the old
  time. Attendance is kept, the usual notice goes out, and Needs you asks again.
- **#804** — in a series, the sessions after a moved one move with it where
  they would collide, keeping the pattern, and the materialiser does not refill
  the dates they left. The walk stops at a session somebody placed on purpose.
- **D100 / Q-19** — pencilled in becomes a vote, and an open vote can be started
  again, both through ``reopen-for-voting``.
- **D101** — a cancellation says why, and the reason survives putting the
  session back.
- **Q-14** — how long the recording ran, from the bot's upload.

Fixture fiction: The Amberwake Accord, run by Dana Whitlock; Priya Raghunathan
plays Ossian Vale.
"""

from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.campaign import Campaign
from app.models.notification import Notification
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import RsvpStatus, SessionAttendance
from app.models.session_series import SeriesCadence, SessionSeries
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.models.vote import Availability as VoteAvailability, Vote
from app.schemas.series import SeriesCreate
from app.schemas.session import SessionUpdate
from app.services import attention_service, series_service, session_service
from app.tasks.reminder_tasks import _materialize_session_series_async

ZONE = "America/Chicago"
SEVEN_PM = time(19, 0)


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def accord(
    db: AsyncSession, campaign_with_player: Campaign, gm_user: User, player_user: User
) -> Campaign:
    """The Amberwake Accord: Dana runs it, Priya plays in it, in Chicago time."""
    gm_user.display_name = "Dana Whitlock"
    player_user.display_name = "Priya Raghunathan"
    campaign_with_player.name = "The Amberwake Accord"
    campaign_with_player.timezone = ZONE
    await db.flush()
    return campaign_with_player


@pytest.fixture
def quiet_notices():
    """Every Celery hand-off a scheduling change makes, captured, not sent."""
    with (
        patch("app.tasks.reminder_tasks.send_session_confirmed") as confirmed,
        patch("app.tasks.reminder_tasks.send_session_proposed") as proposed,
        patch("app.tasks.reminder_tasks.send_vote_nonresponders_reminder") as nudge,
        patch("app.tasks.reminder_tasks.auto_close_voting") as auto_close,
        patch("app.tasks.reminder_tasks.send_session_cancelled") as cancelled,
    ):
        auto_close.apply_async.return_value = SimpleNamespace(id="auto-close-task")
        nudge.apply_async.return_value = SimpleNamespace(id="nudge-task")
        yield SimpleNamespace(
            confirmed=confirmed,
            proposed=proposed,
            nudge=nudge,
            auto_close=auto_close,
            cancelled=cancelled,
        )


@asynccontextmanager
async def _same(db: AsyncSession):
    """``task_session()`` yielding the test's own session (see conftest)."""
    yield db


def _wall(day: date, at: time = SEVEN_PM) -> datetime:
    """A Chicago wall-clock time, as the aware instant it is."""
    return datetime.combine(day, at).replace(tzinfo=ZoneInfo(ZONE))


def _monday(weeks_ahead: int = 1) -> date:
    today = datetime.now(timezone.utc).date()
    return today + timedelta(days=(0 - today.weekday()) % 7 + 7 * weeks_ahead)


async def _answer(
    db: AsyncSession,
    session: Session,
    user: User,
    status: RsvpStatus | None,
    attended: bool = False,
) -> SessionAttendance:
    row = SessionAttendance(
        session_id=session.id,
        user_id=user.id,
        rsvp_status=status,
        rsvp_at=datetime.now(timezone.utc) if status else None,
        attended=attended,
    )
    db.add(row)
    await db.flush()
    return row


async def _confirmed(
    db: AsyncSession, campaign: Campaign, gm: User, when: datetime, title: str
) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=when,
        end_time=when + timedelta(hours=4),
        created_by=gm.id,
    )
    db.add(s)
    await db.flush()
    db.add(TimeSlot(session_id=s.id, proposed_time=when))
    await db.flush()
    return s


async def _pencilled(
    db: AsyncSession, campaign: Campaign, gm: User, when: datetime
) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title="The Salt Road",
        scheduling_mode=SchedulingMode.tentative,
        status=SessionStatus.proposed,
        created_by=gm.id,
    )
    db.add(s)
    await db.flush()
    db.add(TimeSlot(session_id=s.id, proposed_time=when))
    await db.flush()
    return s


async def _answers(db: AsyncSession, session: Session) -> dict:
    rows = (
        (
            await db.execute(
                select(SessionAttendance).where(
                    SessionAttendance.session_id == session.id
                )
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        await db.refresh(row)
    return {row.user_id: row for row in rows}


# ── D99: moving a session re-asks everyone ────────────────────────────────────


async def test_moving_a_confirmed_session_asks_everyone_again(
    gm_client: AsyncClient,
    db: AsyncSession,
    accord: Campaign,
    gm_user: User,
    player_user: User,
    quiet_notices,
):
    when = _wall(_monday(1))
    s = await _confirmed(db, accord, gm_user, when, "A Civil Matter")
    await _answer(db, s, player_user, RsvpStatus.yes)
    await _answer(db, s, gm_user, RsvpStatus.maybe)

    moved_to = when + timedelta(days=1)
    r = await gm_client.patch(
        f"/api/sessions/{s.id}", json={"reschedule_time": moved_to.isoformat()}
    )

    assert r.status_code == 200, r.text
    body = r.json()
    assert datetime.fromisoformat(body["confirmed_time"]) == moved_to
    # Its length came with it rather than being left behind at the old time.
    assert datetime.fromisoformat(body["end_time"]) == moved_to + timedelta(hours=4)
    answers = await _answers(db, s)
    assert all(a.rsvp_status is None and a.rsvp_at is None for a in answers.values())
    # The usual notice: Discord and calendar via the task, and the in-app row.
    quiet_notices.confirmed.delay.assert_called_once()
    rows = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.subject_id == s.id,
                    Notification.kind == "session_confirmed",
                )
            )
        )
        .scalars()
        .all()
    )
    assert {n.user_id for n in rows} >= {player_user.id}


async def test_a_move_keeps_who_attended(
    db: AsyncSession, accord: Campaign, gm_user: User, player_user: User, quiet_notices
):
    """``attended`` is a record of play, not an answer, so a move keeps it."""
    when = _wall(_monday(1))
    s = await _confirmed(db, accord, gm_user, when, "A Civil Matter")
    await _answer(db, s, player_user, RsvpStatus.no, attended=True)

    await session_service.update_session(
        db, s, SessionUpdate(reschedule_time=when + timedelta(hours=2))
    )

    row = (await _answers(db, s))[player_user.id]
    assert row.rsvp_status is None
    assert row.attended is True


async def test_a_move_to_the_same_time_changes_nothing(
    gm_client: AsyncClient,
    db: AsyncSession,
    accord: Campaign,
    gm_user: User,
    player_user: User,
    quiet_notices,
):
    when = _wall(_monday(1))
    s = await _confirmed(db, accord, gm_user, when, "A Civil Matter")
    await _answer(db, s, player_user, RsvpStatus.yes)

    r = await gm_client.patch(
        f"/api/sessions/{s.id}",
        # The same instant, written in another zone.
        json={"reschedule_time": when.astimezone(timezone.utc).isoformat()},
    )

    assert r.status_code == 200, r.text
    assert r.json()["ripple"] is None
    assert (await _answers(db, s))[player_user.id].rsvp_status == RsvpStatus.yes
    quiet_notices.confirmed.delay.assert_not_called()


async def test_moving_a_pencilled_in_session_clears_its_soft_answers(
    gm_client: AsyncClient,
    db: AsyncSession,
    accord: Campaign,
    gm_user: User,
    player_user: User,
    quiet_notices,
):
    when = _wall(_monday(1))
    s = await _pencilled(db, accord, gm_user, when)
    await _answer(db, s, player_user, RsvpStatus.yes)

    r = await gm_client.patch(
        f"/api/sessions/{s.id}",
        json={"reschedule_time": (when + timedelta(days=2)).isoformat()},
    )

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "proposed"
    assert body["confirmed_time"] is None
    assert [datetime.fromisoformat(t["proposed_time"]) for t in body["time_slots"]] == [
        when + timedelta(days=2)
    ]
    assert (await _answers(db, s))[player_user.id].rsvp_status is None
    # Nothing to announce: it is still only pencilled in.
    quiet_notices.confirmed.delay.assert_not_called()


async def test_changing_a_pencilled_in_time_through_its_slots_clears_too(
    db: AsyncSession, accord: Campaign, gm_user: User, player_user: User
):
    """The older edit path — ``proposed_times`` with one time — is a move too."""
    when = _wall(_monday(1))
    s = await _pencilled(db, accord, gm_user, when)
    await _answer(db, s, player_user, RsvpStatus.maybe)

    await session_service.update_session(
        db, s, SessionUpdate(proposed_times=[when + timedelta(days=1)])
    )

    assert (await _answers(db, s))[player_user.id].rsvp_status is None


async def test_needs_you_asks_again_after_a_move(
    db: AsyncSession, accord: Campaign, gm_user: User, player_user: User, quiet_notices
):
    # Three days out, not next Monday: that is up to 13 days away, and the
    # move below would carry it past the 14-day RSVP horizon on a Tuesday.
    when = _wall(datetime.now(timezone.utc).date() + timedelta(days=3))
    s = await _confirmed(db, accord, gm_user, when, "A Civil Matter")
    await _answer(db, s, player_user, RsvpStatus.yes)

    def asks(items):
        return [i for i in items if i.kind == "rsvp" and i.session_id == s.id]

    assert asks(await attention_service.get_attention_items(db, player_user.id)) == []

    await session_service.update_session(
        db, s, SessionUpdate(reschedule_time=when + timedelta(days=1))
    )

    assert (
        len(asks(await attention_service.get_attention_items(db, player_user.id))) == 1
    )


# ── #804: the series moves with it ────────────────────────────────────────────


async def _biweekly(
    db: AsyncSession, campaign: Campaign, gm: User, start: date
) -> SessionSeries:
    return await series_service.create_series(
        db,
        campaign.id,
        gm,
        SeriesCreate(
            cadence=SeriesCadence.biweekly,
            weekday=0,
            time_of_day=SEVEN_PM,
            start_date=start,
            default_duration_minutes=240,
            title_template=None,
        ),
    )


async def _occurrence(
    db: AsyncSession,
    campaign: Campaign,
    gm: User,
    series: SessionSeries,
    day: date,
    title: str,
) -> Session:
    start, end = series_service.compute_occurrence_times(
        day, SEVEN_PM, campaign.timezone, 240
    )
    s = Session(
        campaign_id=campaign.id,
        series_id=series.id,
        series_occurrence_date=day,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=start,
        end_time=end,
        created_by=gm.id,
    )
    db.add(s)
    await db.flush()
    db.add(TimeSlot(session_id=s.id, proposed_time=start))
    await db.flush()
    return s


@pytest_asyncio.fixture
async def fortnightly(db: AsyncSession, accord: Campaign, gm_user: User):
    """Every other Monday at 7 PM, with three sessions made: the issue's own
    example, "5 Oct, 19 Oct and 2 Nov", shifted to the weeks ahead."""
    m = _monday(1)
    series = await _biweekly(db, accord, gm_user, m)
    first = await _occurrence(db, accord, gm_user, series, m, "The Ferry at Dusk")
    second = await _occurrence(
        db, accord, gm_user, series, m + timedelta(days=14), "A Civil Matter"
    )
    third = await _occurrence(
        db, accord, gm_user, series, m + timedelta(days=28), "The Salt Marshal"
    )
    return SimpleNamespace(m=m, series=series, sessions=[first, second, third])


async def test_a_move_that_needs_no_ripple_moves_nothing_else(
    db: AsyncSession, fortnightly, quiet_notices
):
    """The issue's first example: 5 Oct to Thursday 8 Oct. 19 Oct is eleven days
    later, more than half of fourteen, so it stays."""
    first, second, third = fortnightly.sessions
    before = (second.confirmed_time, third.confirmed_time)

    _, plan = await session_service.update_session_with_plan(
        db,
        first,
        SessionUpdate(reschedule_time=_wall(fortnightly.m + timedelta(days=3))),
    )

    assert plan.moves == [] and plan.stop is None
    assert (second.confirmed_time, third.confirmed_time) == before
    # Off the pattern, so it keeps its own slot's date: that is what marks it as
    # moved by hand for the next walk.
    assert first.series_occurrence_date == fortnightly.m
    quiet_notices.confirmed.delay.assert_called_once()


async def test_a_move_past_the_next_session_ripples_two_on(
    db: AsyncSession, fortnightly, player_user: User, quiet_notices
):
    """The issue's second example: 5 Oct to Thursday 22 Oct moves 19 Oct to
    2 Nov and 2 Nov to 16 Nov. Each keeps its title, is re-asked and is told."""
    m = fortnightly.m
    first, second, third = fortnightly.sessions
    await _answer(db, second, player_user, RsvpStatus.yes)
    await _answer(db, third, player_user, RsvpStatus.maybe, attended=False)

    _, plan = await session_service.update_session_with_plan(
        db, first, SessionUpdate(reschedule_time=_wall(m + timedelta(days=17)))
    )

    assert [(mv.session.id, mv.target_day) for mv in plan.moves] == [
        (second.id, m + timedelta(days=28)),
        (third.id, m + timedelta(days=42)),
    ]
    assert plan.stop is None
    assert second.confirmed_time == _wall(m + timedelta(days=28))
    assert third.confirmed_time == _wall(m + timedelta(days=42))
    assert second.end_time - second.confirmed_time == timedelta(hours=4)
    # They take their new slots' dates, so they still read as on the pattern.
    assert second.series_occurrence_date == m + timedelta(days=28)
    assert third.series_occurrence_date == m + timedelta(days=42)
    assert (second.title, third.title) == ("A Civil Matter", "The Salt Marshal")
    assert (await _answers(db, second))[player_user.id].rsvp_status is None
    assert (await _answers(db, third))[player_user.id].rsvp_status is None
    # One notice for the session moved, one for each it took with it.
    told = {c.args[0] for c in quiet_notices.confirmed.delay.call_args_list}
    assert told == {str(first.id), str(second.id), str(third.id)}


async def test_exactly_half_an_interval_is_far_enough(db: AsyncSession, fortnightly):
    """ "At least half an interval after": seven days exactly, for a fortnightly
    game, needs no ripple; a minute less does."""
    m = fortnightly.m
    first, second, third = fortnightly.sessions

    exactly = await session_service.plan_move(db, first, _wall(m + timedelta(days=7)))
    assert exactly.moves == []

    short = await session_service.plan_move(
        db, first, _wall(m + timedelta(days=7), time(19, 1))
    )
    # The second session is then a minute short of half an interval on, and
    # moves; the one after it moves on in turn.
    assert [mv.session.id for mv in short.moves] == [second.id, third.id]
    assert short.moves[0].target_day == m + timedelta(days=28)


async def test_moving_earlier_never_moves_the_ones_after(
    db: AsyncSession, fortnightly, quiet_notices
):
    m = fortnightly.m
    first, second, third = fortnightly.sessions
    before = (first.confirmed_time, third.confirmed_time)

    _, plan = await session_service.update_session_with_plan(
        db, second, SessionUpdate(reschedule_time=_wall(m + timedelta(days=3)))
    )

    assert plan.moves == [] and plan.stop is None
    assert (first.confirmed_time, third.confirmed_time) == before


@pytest.mark.parametrize(
    "how, reason",
    [
        ("moved_by_hand", "moved_by_hand"),
        ("cancelled", "cancelled"),
        ("completed", "played"),
        ("in_progress", "played"),
    ],
)
async def test_the_walk_stops_at_a_session_placed_on_purpose(
    db: AsyncSession, fortnightly, quiet_notices, how, reason
):
    """It never rearranges what somebody placed; it stops and says where."""
    m = fortnightly.m
    first, second, third = fortnightly.sessions
    if how == "moved_by_hand":
        second.confirmed_time = _wall(m + timedelta(days=15))  # a Tuesday
    else:
        second.status = SessionStatus(how)
    await db.flush()
    second_at, third_at = second.confirmed_time, third.confirmed_time

    _, plan = await session_service.update_session_with_plan(
        db, first, SessionUpdate(reschedule_time=_wall(m + timedelta(days=17)))
    )

    assert plan.moves == []
    assert plan.stop is not None
    assert (plan.stop.session.id, plan.stop.reason) == (second.id, reason)
    assert (second.confirmed_time, third.confirmed_time) == (second_at, third_at)
    preview = session_service.ripple_preview(plan)
    assert preview.stopped_at.reason == reason


async def test_a_detached_session_is_not_the_series_and_is_never_moved(
    db: AsyncSession, fortnightly, quiet_notices
):
    """Detaching clears ``series_id``, so the walk does not see it at all. The
    GM placed it; the walk leaves it where it is."""
    m = fortnightly.m
    first, second, third = fortnightly.sessions
    await series_service.detach_session_from_series(db, second)
    at = second.confirmed_time

    _, plan = await session_service.update_session_with_plan(
        db, first, SessionUpdate(reschedule_time=_wall(m + timedelta(days=17)))
    )

    assert second.confirmed_time == at
    assert second.id not in {mv.session.id for mv in plan.moves}
    # The one after it is far enough on already: 2 Nov is 11 days after 22 Oct.
    assert plan.moves == [] and plan.stop is None
    assert third.confirmed_time == _wall(m + timedelta(days=28))


async def test_the_hourly_run_does_not_refill_a_date_the_walk_vacated(
    db: AsyncSession, accord: Campaign, gm_user: User, quiet_notices
):
    """The materialiser made the first two; moving the first past the second
    walks the second on to a slot the window has not reached. The date it left
    is inside the window and held by nobody — and must stay empty, hour after
    hour."""
    m = _monday(1)
    series = await _biweekly(db, accord, gm_user, m)

    async def materialise():
        with patch("app.database.task_session", lambda: _same(db)):
            await _materialize_session_series_async()

    async def made() -> list[Session]:
        return list(
            (
                await db.execute(
                    select(Session)
                    .where(Session.series_id == series.id)
                    .order_by(Session.confirmed_time)
                )
            )
            .scalars()
            .all()
        )

    await materialise()
    first, second = await made()
    assert (first.series_occurrence_date, second.series_occurrence_date) == (
        m,
        m + timedelta(days=14),
    )

    await session_service.update_session(
        db, first, SessionUpdate(reschedule_time=_wall(m + timedelta(days=17)))
    )
    assert second.series_occurrence_date == m + timedelta(days=28)

    await materialise()
    await materialise()

    sessions = await made()
    assert len(sessions) == 2
    assert m + timedelta(days=14) not in {s.series_occurrence_date for s in sessions}


async def test_the_floor_still_lets_a_series_run_on():
    """The materialiser's floor is the walk's own rule: the next slot a full
    interval after the latest session is well past it."""
    series = SessionSeries(
        cadence=SeriesCadence.biweekly,
        weekday=0,
        time_of_day=SEVEN_PM,
        start_date=date(2026, 10, 5),
        default_duration_minutes=240,
    )
    latest = _wall(date(2026, 10, 19))
    floor = series_service.materialize_floor(series, ZONE, latest, date(2026, 10, 19))
    assert floor == datetime(2026, 10, 26, 19, 0)
    assert datetime.combine(date(2026, 11, 2), SEVEN_PM) >= floor
    assert series_service.materialize_floor(series, ZONE, None, None) is None


async def test_the_preview_says_what_the_move_then_does(
    gm_client: AsyncClient, db: AsyncSession, fortnightly, quiet_notices
):
    """The preview and the move are one function's answer (lane 3 did the same
    for retention): what the form shows before saving is what saving does."""
    m = fortnightly.m
    first, second, third = fortnightly.sessions
    to = _wall(m + timedelta(days=17)).isoformat()

    preview = await gm_client.get(
        f"/api/sessions/{first.id}/reschedule-preview", params={"to": to}
    )
    assert preview.status_code == 200, preview.text
    shown = preview.json()
    # A preview writes nothing.
    assert second.confirmed_time == _wall(m + timedelta(days=14))
    quiet_notices.confirmed.delay.assert_not_called()

    moved = await gm_client.patch(
        f"/api/sessions/{first.id}", json={"reschedule_time": to}
    )
    assert moved.status_code == 200, moved.text
    ripple = moved.json()["ripple"]

    assert ripple["moves"] == shown["moves"]
    assert ripple["stopped_at"] == shown["stopped_at"]
    assert [m_["session_id"] for m_ in shown["moves"]] == [
        str(second.id),
        str(third.id),
    ]
    assert shown["moves"][0]["title"] == "A Civil Matter"
    assert "from" in shown["moves"][0] and "number" in shown["moves"][0]
    for item, s in zip(shown["moves"], (second, third)):
        assert datetime.fromisoformat(item["to"]) == s.confirmed_time


async def test_the_preview_is_the_gms(player_client: AsyncClient, fortnightly):
    first = fortnightly.sessions[0]
    r = await player_client.get(
        f"/api/sessions/{first.id}/reschedule-preview",
        params={"to": _wall(fortnightly.m + timedelta(days=3)).isoformat()},
    )
    assert r.status_code == 403


async def test_the_preview_names_where_the_walk_stopped(
    gm_client: AsyncClient, db: AsyncSession, fortnightly
):
    m = fortnightly.m
    first, second, _third = fortnightly.sessions
    second.status = SessionStatus.cancelled
    await db.flush()

    r = await gm_client.get(
        f"/api/sessions/{first.id}/reschedule-preview",
        params={"to": _wall(m + timedelta(days=17)).isoformat()},
    )

    assert r.status_code == 200
    stopped = r.json()["stopped_at"]
    assert stopped["session_id"] == str(second.id)
    assert stopped["reason"] == "cancelled"
    assert stopped["title"] == "A Civil Matter"


# ── D100 / Q-19: votes ────────────────────────────────────────────────────────


def _times(n: int) -> list[str]:
    start = _wall(_monday(2))
    return [(start + timedelta(days=i)).isoformat() for i in range(n)]


async def test_pencilled_in_becomes_a_vote_and_its_soft_answers_go(
    gm_client: AsyncClient,
    db: AsyncSession,
    accord: Campaign,
    gm_user: User,
    player_user: User,
    quiet_notices,
):
    s = await _pencilled(db, accord, gm_user, _wall(_monday(1)))
    await _answer(db, s, player_user, RsvpStatus.yes, attended=False)

    r = await gm_client.post(
        f"/api/sessions/{s.id}/reopen-for-voting", json={"proposed_times": _times(3)}
    )

    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["status"], body["scheduling_mode"]) == ("proposed", "vote")
    assert len(body["time_slots"]) == 3
    assert (await _answers(db, s))[player_user.id].rsvp_status is None
    opened = await db.scalar(
        select(Notification).where(
            Notification.subject_id == s.id,
            Notification.kind == "vote_opened",
            Notification.user_id == player_user.id,
        )
    )
    assert opened is not None


async def test_starting_a_vote_again_deletes_the_votes_and_asks_again(
    gm_client: AsyncClient,
    db: AsyncSession,
    accord: Campaign,
    gm_user: User,
    player_user: User,
    vote_session: Session,
    quiet_notices,
):
    """ "The four answers you already have are deleted and everyone is asked
    again from scratch" — with the notice, the auto-close and the nudge a new
    vote gets, which the old ``PATCH proposed_times`` route never sent."""
    accord.vote_auto_close_hours = 48
    vote_session.vote_reminder_sent_at = datetime.now(timezone.utc)
    slot = (
        (
            await db.execute(
                select(TimeSlot).where(TimeSlot.session_id == vote_session.id)
            )
        )
        .scalars()
        .first()
    )
    db.add(
        Vote(
            time_slot_id=slot.id,
            user_id=player_user.id,
            availability=VoteAvailability.yes,
        )
    )
    await db.flush()

    r = await gm_client.post(
        f"/api/sessions/{vote_session.id}/reopen-for-voting",
        json={"proposed_times": _times(2)},
    )

    assert r.status_code == 200, r.text
    votes = (
        (
            await db.execute(
                select(Vote)
                .join(TimeSlot, TimeSlot.id == Vote.time_slot_id)
                .where(TimeSlot.session_id == vote_session.id)
            )
        )
        .scalars()
        .all()
    )
    assert votes == []
    assert await db.scalar(
        select(Notification).where(
            Notification.subject_id == vote_session.id,
            Notification.kind == "vote_opened",
        )
    )
    quiet_notices.auto_close.apply_async.assert_called_once()
    quiet_notices.nudge.apply_async.assert_called_once()
    await db.refresh(vote_session)
    assert vote_session.vote_close_task_id == "auto-close-task"
    assert vote_session.vote_reminder_sent_at is None


async def test_adding_a_time_through_patch_keeps_every_answer(
    gm_client: AsyncClient,
    db: AsyncSession,
    accord: Campaign,
    player_user: User,
    vote_session: Session,
):
    slots = (
        (
            await db.execute(
                select(TimeSlot).where(TimeSlot.session_id == vote_session.id)
            )
        )
        .scalars()
        .all()
    )
    db.add(
        Vote(
            time_slot_id=slots[0].id,
            user_id=player_user.id,
            availability=VoteAvailability.maybe,
        )
    )
    await db.flush()
    offered = [s.proposed_time.isoformat() for s in slots]
    another = (slots[0].proposed_time + timedelta(days=3)).isoformat()

    r = await gm_client.patch(
        f"/api/sessions/{vote_session.id}",
        json={"proposed_times": offered + [another]},
    )

    assert r.status_code == 200, r.text
    assert len(r.json()["time_slots"]) == 3
    kept = await db.scalar(select(Vote).where(Vote.time_slot_id == slots[0].id))
    assert kept is not None and kept.availability == VoteAvailability.maybe


@pytest.mark.parametrize(
    "count, words",
    [
        (1, "Offer at least two times. One is not a vote"),
        (6, "A vote can offer at most five times."),
    ],
)
async def test_a_vote_offers_two_to_five_times(
    gm_client: AsyncClient,
    confirmed_session: Session,
    quiet_notices,
    count,
    words,
):
    r = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/reopen-for-voting",
        json={"proposed_times": _times(count)},
    )
    assert r.status_code == 422
    assert r.json()["detail"].startswith(words)


# ── D101: why it was cancelled ────────────────────────────────────────────────


async def test_cancelling_with_a_reason_records_it_and_tells_people(
    gm_client: AsyncClient,
    db: AsyncSession,
    accord: Campaign,
    gm_user: User,
    quiet_notices,
):
    s = await _confirmed(db, accord, gm_user, _wall(_monday(1)), "A Civil Matter")

    r = await gm_client.post(
        f"/api/sessions/{s.id}/cancel",
        json={"reason": "  Three of us are out and I have no voice  "},
    )

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "cancelled"
    assert body["cancel_reason"] == "Three of us are out and I have no voice"
    assert body["cancelled_at"] is not None
    assert body["cancelled_by"] == {"id": str(gm_user.id), "name": "Dana Whitlock"}
    assert body["uncancelled_at"] is None
    kwargs = quiet_notices.cancelled.delay.call_args.kwargs
    assert kwargs["reason"] == "Three of us are out and I have no voice"


async def test_cancelling_without_a_reason(
    gm_client: AsyncClient,
    db: AsyncSession,
    accord: Campaign,
    gm_user: User,
    quiet_notices,
):
    s = await _confirmed(db, accord, gm_user, _wall(_monday(1)), "A Civil Matter")

    r = await gm_client.post(f"/api/sessions/{s.id}/cancel")

    assert r.status_code == 200, r.text
    assert r.json()["cancel_reason"] is None
    assert r.json()["cancelled_by"]["id"] == str(gm_user.id)
    assert quiet_notices.cancelled.delay.call_args.kwargs["reason"] == ""


async def test_a_reason_is_at_most_500_characters(
    gm_client: AsyncClient, confirmed_session: Session, quiet_notices
):
    r = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/cancel", json={"reason": "x" * 501}
    )
    assert r.status_code == 422


async def test_delete_still_cancels_and_records_who(
    gm_client: AsyncClient,
    db: AsyncSession,
    confirmed_session: Session,
    gm_user: User,
    quiet_notices,
):
    r = await gm_client.delete(f"/api/sessions/{confirmed_session.id}")

    assert r.status_code == 204
    await db.refresh(confirmed_session)
    assert confirmed_session.status == SessionStatus.cancelled
    assert confirmed_session.cancelled_by_id == gm_user.id
    assert confirmed_session.cancelled_at is not None
    assert confirmed_session.cancel_reason is None
    quiet_notices.cancelled.delay.assert_called_once()


async def test_putting_it_back_keeps_why_it_was_called_off(
    gm_client: AsyncClient,
    db: AsyncSession,
    accord: Campaign,
    gm_user: User,
    quiet_notices,
):
    s = await _confirmed(db, accord, gm_user, _wall(_monday(1)), "A Civil Matter")
    await gm_client.post(
        f"/api/sessions/{s.id}/cancel", json={"reason": "The ferry is not running"}
    )

    r = await gm_client.post(f"/api/sessions/{s.id}/uncancel")

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "confirmed"
    assert body["cancel_reason"] == "The ferry is not running"
    assert body["cancelled_at"] is not None
    assert body["cancelled_by"]["name"] == "Dana Whitlock"
    assert body["uncancelled_at"] is not None
    # And a player reading the session sees the same history.
    got = await gm_client.get(f"/api/sessions/{s.id}")
    assert got.json()["cancel_reason"] == "The ferry is not running"


async def test_the_bot_event_carries_the_reason():
    """At the notify seam: an additive ``extra.reason``, no contract bump."""
    from app.tasks.reminder_tasks import send_session_cancelled

    with (
        patch("app.tasks.reminder_tasks.publish_bot_event") as publish,
        patch("app.tasks.reminder_tasks._send_calendar_invites") as invites,
    ):
        send_session_cancelled.run(
            session_id="00000000-0000-0000-0000-000000000001",
            campaign_id="00000000-0000-0000-0000-000000000002",
            campaign_name="The Amberwake Accord",
            session_title="A Civil Matter",
            guild_id="guild-1",
            notification_channel_id="chan-1",
            reason="Three of us are out and I have no voice",
        )

    event = publish.call_args.args[0]
    assert event["event_type"] == "session_cancelled"
    assert event["extra"]["reason"] == "Three of us are out and I have no voice"
    # The title the bot shows comes from the session facts, never from the
    # task's display name (#1184), so a task given none sends none.
    assert "title" not in event["extra"]
    assert (
        invites.call_args.kwargs["reason"] == "Three of us are out and I have no voice"
    )


async def test_the_bot_event_says_no_reason_as_null():
    from app.tasks.reminder_tasks import send_session_cancelled

    with (
        patch("app.tasks.reminder_tasks.publish_bot_event") as publish,
        patch("app.tasks.reminder_tasks._send_calendar_invites"),
    ):
        send_session_cancelled.run(
            session_id="00000000-0000-0000-0000-000000000001",
            campaign_id="00000000-0000-0000-0000-000000000002",
            campaign_name="The Amberwake Accord",
            session_title="A Civil Matter",
            guild_id="guild-1",
            notification_channel_id="chan-1",
        )

    assert publish.call_args.args[0]["extra"]["reason"] is None


# ── Q-14: how long it ran ─────────────────────────────────────────────────────


@patch("app.tasks.reminder_tasks.process_audio")
async def test_the_recorded_length_is_kept_from_the_upload(
    process_audio,
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    process_audio.delay = lambda *a, **kw: None
    campaign.guild_id = "g1"
    s = Session(
        campaign_id=campaign.id,
        title="A Civil Matter",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    r = await bot_client.post(
        f"/api/bot/sessions/{s.id}/audio",
        json={
            "session_dir": f"{settings.audio_temp_dir}/{s.id}",
            "guild_id": "g1",
            "channel_id": "c1",
            "duration_seconds": 13320,
        },
    )

    assert r.status_code == 202
    await db.refresh(s)
    assert s.recorded_seconds == 13320
    built = await session_service.build_session_response(
        await session_service.get_session_with_slots(db, s.id)
    )
    assert built.recorded_seconds == 13320


@patch("app.tasks.reminder_tasks.process_audio")
async def test_an_older_bot_that_sends_no_length_leaves_it_alone(
    process_audio,
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    process_audio.delay = lambda *a, **kw: None
    campaign.guild_id = "g1"
    s = Session(
        campaign_id=campaign.id,
        title="A Civil Matter",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        recorded_seconds=600,
    )
    db.add(s)
    await db.flush()

    r = await bot_client.post(
        f"/api/bot/sessions/{s.id}/audio",
        json={
            "session_dir": f"{settings.audio_temp_dir}/{s.id}",
            "guild_id": "g1",
            "channel_id": "c1",
        },
    )

    assert r.status_code == 202
    await db.refresh(s)
    assert s.recorded_seconds == 600
