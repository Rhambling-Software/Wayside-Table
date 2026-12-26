"""Tests for recurring session series (#98).

Covers the issue's acceptance criteria: idempotent materialization, per-occurrence
cancel/detach, series edit scopes, DST-stable time conversion, and the count /
until_date end conditions.
"""

import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_series import SeriesCadence, SessionSeries
from app.models.user import User
from app.schemas.series import SeriesCreate, SeriesEditScope, SeriesUpdate
from app.services import series_service
from app.tasks.reminder_tasks import _materialize_session_series_async


# ── Helpers ──────────────────────────────────────────────────────────────────


def _patched_task_session(db: AsyncSession):
    """An async contextmanager that yields the test db in place of task_session."""

    @asynccontextmanager
    async def _same():
        yield db

    return _same


async def _run_materialize(db: AsyncSession) -> None:
    with patch("app.database.task_session", _patched_task_session(db)):
        await _materialize_session_series_async()


async def _make_weekly_series(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    *,
    start_date: date,
    weekday: int,
    until_date: date | None = None,
    count: int | None = None,
    duration: int = 180,
) -> SessionSeries:
    series = await series_service.create_series(
        db,
        campaign.id,
        gm_user,
        SeriesCreate(
            cadence=SeriesCadence.weekly,
            weekday=weekday,
            time_of_day=time(19, 0),
            start_date=start_date,
            until_date=until_date,
            count=count,
            default_duration_minutes=duration,
            title_template="Weekly Game",
        ),
    )
    return series


async def _count_series_sessions(db: AsyncSession, series: SessionSeries) -> int:
    return await db.scalar(
        select(func.count()).select_from(Session).where(Session.series_id == series.id)
    )


# ── Materialization + idempotency ────────────────────────────────────────────


async def test_weekly_materializes_window_once_and_is_idempotent(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    today = datetime.now(timezone.utc).date()
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=today, weekday=today.weekday()
    )

    await _run_materialize(db)
    # Occurrences at today, +7, +14, +21, +28 all fall within the 28-day window.
    first_count = await _count_series_sessions(db, series)
    assert first_count == 5

    # Every materialized session is a confirmed, direct-mode occurrence.
    rows = (
        (await db.execute(select(Session).where(Session.series_id == series.id)))
        .scalars()
        .all()
    )
    assert all(s.status == SessionStatus.confirmed for s in rows)
    assert all(s.scheduling_mode == SchedulingMode.direct for s in rows)
    assert all(s.series_occurrence_date is not None for s in rows)

    # Running the task again must not create duplicates.
    await _run_materialize(db)
    assert await _count_series_sessions(db, series) == first_count


async def test_materialize_falls_back_to_campaign_gm_when_creator_deleted(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    # When the series creator deletes their account, series.created_by is SET
    # NULL. Materialization must keep running (the group's game shouldn't stop),
    # attributing occurrences to a current campaign GM instead of skipping.
    today = date.today()
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=today, weekday=today.weekday()
    )
    series.created_by = None
    await db.commit()

    await _run_materialize(db)

    sessions = (
        (await db.execute(select(Session).where(Session.series_id == series.id)))
        .scalars()
        .all()
    )
    assert len(sessions) > 0
    assert all(s.created_by == gm_user.id for s in sessions)


async def test_count_end_condition_limits_occurrences(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    today = datetime.now(timezone.utc).date()
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=today, weekday=today.weekday(), count=3
    )
    await _run_materialize(db)
    assert await _count_series_sessions(db, series) == 3


async def test_until_date_end_condition_limits_occurrences(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    today = datetime.now(timezone.utc).date()
    # Allow only the first two occurrences (today and +7) by ending at +10 days.
    series = await _make_weekly_series(
        db,
        campaign,
        gm_user,
        start_date=today,
        weekday=today.weekday(),
        until_date=today + timedelta(days=10),
    )
    await _run_materialize(db)
    assert await _count_series_sessions(db, series) == 2


# ── Cancel / detach single occurrence ────────────────────────────────────────


async def test_cancel_one_occurrence_leaves_rest_intact(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    today = datetime.now(timezone.utc).date()
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=today, weekday=today.weekday()
    )
    await _run_materialize(db)

    rows = (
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
    total = len(rows)
    rows[0].status = SessionStatus.cancelled
    await db.flush()

    cancelled = await db.scalar(
        select(func.count())
        .select_from(Session)
        .where(
            Session.series_id == series.id,
            Session.status == SessionStatus.cancelled,
        )
    )
    remaining = await db.scalar(
        select(func.count())
        .select_from(Session)
        .where(
            Session.series_id == series.id,
            Session.status == SessionStatus.confirmed,
        )
    )
    assert cancelled == 1
    assert remaining == total - 1


async def test_detach_removes_link_without_deleting_session(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    today = datetime.now(timezone.utc).date()
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=today, weekday=today.weekday()
    )
    await _run_materialize(db)

    target = (
        (await db.execute(select(Session).where(Session.series_id == series.id)))
        .scalars()
        .first()
    )
    target_id = target.id

    await series_service.detach_session_from_series(db, target)

    refreshed = await db.get(Session, target_id)
    assert refreshed is not None  # not deleted
    assert refreshed.series_id is None
    assert refreshed.series_occurrence_date is None


async def test_a_detached_evening_is_not_made_again(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The next hourly run found the date empty and made a second game (#1637)."""
    start = datetime.now(timezone.utc).date() + timedelta(days=2)
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=start, weekday=start.weekday()
    )
    await _run_materialize(db)
    made = await _count_series_sessions(db, series)
    target = await db.scalar(
        select(Session)
        .where(Session.series_id == series.id)
        .order_by(Session.series_occurrence_date.desc())
        .limit(1)
    )
    evening = target.series_occurrence_date

    await series_service.detach_session_from_series(db, target)
    await _run_materialize(db)

    assert await _count_series_sessions(db, series) == made - 1
    assert (
        await db.scalar(
            select(func.count())
            .select_from(Session)
            .where(
                Session.series_id == series.id,
                Session.series_occurrence_date == evening,
            )
        )
        == 0
    )


async def test_one_series_that_fails_does_not_stop_the_others(
    db: AsyncSession, campaign: Campaign, gm_user: User, monkeypatch
):
    start = datetime.now(timezone.utc).date() + timedelta(days=2)
    broken = await _make_weekly_series(
        db, campaign, gm_user, start_date=start, weekday=start.weekday()
    )
    fine = await _make_weekly_series(
        db,
        campaign,
        gm_user,
        start_date=start + timedelta(days=1),
        weekday=(start + timedelta(days=1)).weekday(),
    )
    broken.default_duration_minutes = 61
    await db.flush()
    broken_id, fine_id = broken.id, fine.id
    real = series_service.compute_occurrence_times

    def compute(occ_date, tod, tz_name, duration):
        if duration == 61:
            raise ValueError("cannot be worked out")
        return real(occ_date, tod, tz_name, duration)

    monkeypatch.setattr(series_service, "compute_occurrence_times", compute)
    await _run_materialize(db)

    made = set(
        await db.scalars(
            select(Session.series_id).where(Session.series_id.in_([broken_id, fine_id]))
        )
    )
    assert made == {fine_id}


async def test_tonights_game_is_made_after_midnight_in_london(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Today is the campaign's day: at 00:30 UTC it is still 20:30 the evening
    before in New York, with a 23:00 game to come (#1637)."""
    campaign.timezone = "America/New_York"
    evening = date(2026, 7, 7)
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=evening, weekday=evening.weekday()
    )
    series.time_of_day = time(23, 0)
    await db.flush()

    now = datetime(2026, 7, 8, 0, 30, tzinfo=timezone.utc)
    await series_service.make_missing_sessions(db, series, campaign, (None, None), now)

    dates = set(
        await db.scalars(
            select(Session.series_occurrence_date).where(Session.series_id == series.id)
        )
    )
    assert evening in dates


# ── As it is saved ───────────────────────────────────────────────────────────


def _new_series(start: date, **extra) -> dict:
    return {
        "cadence": "weekly",
        "weekday": start.weekday(),
        "time_of_day": "19:00:00",
        "start_date": start.isoformat(),
        "default_duration_minutes": 180,
        **extra,
    }


async def test_a_new_series_has_its_sessions_at_once(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    campaign.timezone = "America/Chicago"
    start = datetime.now(timezone.utc).date() + timedelta(days=2)
    made = await gm_client.post(
        f"/api/campaigns/{campaign.id}/series", json=_new_series(start)
    )
    assert made.status_code == 201
    listed = await gm_client.get(f"/api/series/{made.json()['id']}/sessions")
    assert [s["series_occurrence_date"] for s in listed.json()] == [
        (start + timedelta(weeks=w)).isoformat() for w in (3, 2, 1, 0)
    ]

    # The hourly run then has nothing to add.
    before = await db.scalar(select(func.count()).select_from(Session))
    await _run_materialize(db)
    assert await db.scalar(select(func.count()).select_from(Session)) == before


async def test_a_finished_series_goes_on_as_soon_as_its_end_is_removed(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    campaign.timezone = "America/Chicago"
    start = datetime.now(timezone.utc).date() + timedelta(days=2)
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=start, weekday=start.weekday(), count=1
    )
    await _run_materialize(db)
    assert await _count_series_sessions(db, series) == 1

    saved = await gm_client.patch(f"/api/series/{series.id}", json={"count": None})
    assert saved.status_code == 200
    assert saved.json()["count"] is None
    assert await _count_series_sessions(db, series) == 4


@pytest.mark.parametrize("state", ["stopped", "archived", "trashed"])
async def test_saving_a_series_that_is_not_running_makes_nothing(
    db: AsyncSession, campaign: Campaign, gm_user: User, state
):
    start = datetime.now(timezone.utc).date() + timedelta(days=2)
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=start, weekday=start.weekday()
    )
    if state == "stopped":
        series.active = False
    elif state == "archived":
        campaign.is_archived = True
    else:
        campaign.deleted_at = datetime.now(timezone.utc)
    await db.flush()
    await series_service.make_sessions_now(db, series)
    assert await _count_series_sessions(db, series) == 0


async def test_a_series_is_saved_even_if_its_sessions_cannot_be_made(
    gm_client: AsyncClient, campaign: Campaign, monkeypatch, caplog
):
    campaign.timezone = "America/Chicago"

    async def broken(*_args):
        raise ValueError("cannot be worked out")

    monkeypatch.setattr(series_service, "make_missing_sessions", broken)
    start = datetime.now(timezone.utc).date() + timedelta(days=2)
    made = await gm_client.post(
        f"/api/campaigns/{campaign.id}/series", json=_new_series(start)
    )
    assert made.status_code == 201
    assert "could not be made" in caplog.text


# ── Edit scope ───────────────────────────────────────────────────────────────


async def _make_future_occurrence(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    series: SessionSeries,
    occ_date: date,
    tod: time,
    duration: int,
) -> Session:
    confirmed, end = series_service.compute_occurrence_times(
        occ_date, tod, campaign.timezone, duration
    )
    s = Session(
        campaign_id=campaign.id,
        series_id=series.id,
        series_occurrence_date=occ_date,
        status=SessionStatus.confirmed,
        scheduling_mode=SchedulingMode.direct,
        confirmed_time=confirmed,
        end_time=end,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    return s


async def test_future_all_updates_unmodified_but_not_rescheduled(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    today = datetime.now(timezone.utc).date()
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=today, weekday=today.weekday()
    )
    d1 = today + timedelta(days=7)
    d2 = today + timedelta(days=14)
    s1 = await _make_future_occurrence(
        db, campaign, gm_user, series, d1, time(19, 0), 180
    )
    s2 = await _make_future_occurrence(
        db, campaign, gm_user, series, d2, time(19, 0), 180
    )
    # s2 is individually rescheduled two hours later — future_all must skip it.
    rescheduled = s2.confirmed_time + timedelta(hours=2)
    s2.confirmed_time = rescheduled
    await db.flush()

    await series_service.update_series(
        db,
        series,
        SeriesUpdate(time_of_day=time(20, 0), scope=SeriesEditScope.future_all),
        SeriesEditScope.future_all,
    )

    expected1, _ = series_service.compute_occurrence_times(
        d1, time(20, 0), campaign.timezone, 180
    )
    assert s1.confirmed_time == expected1  # unmodified → moved to 20:00
    assert s2.confirmed_time == rescheduled  # rescheduled → untouched


async def test_future_all_keeps_a_title_the_gm_gave_one_evening(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    today = datetime.now(timezone.utc).date()
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=today, weekday=today.weekday()
    )
    usual, named = [
        await _make_future_occurrence(
            db,
            campaign,
            gm_user,
            series,
            today + timedelta(days=days),
            time(19, 0),
            180,
        )
        for days in (7, 14)
    ]
    usual.title, named.title = "Weekly Game", "The Siege of Kettlebridge"
    await db.flush()

    await series_service.update_series(
        db,
        series,
        SeriesUpdate(title_template="Thursday Game", scope=SeriesEditScope.future_all),
        SeriesEditScope.future_all,
    )

    assert usual.title == "Thursday Game"
    assert named.title == "The Siege of Kettlebridge"


async def test_future_unmaterialized_does_not_touch_existing_sessions(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    today = datetime.now(timezone.utc).date()
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=today, weekday=today.weekday()
    )
    d1 = today + timedelta(days=7)
    s1 = await _make_future_occurrence(
        db, campaign, gm_user, series, d1, time(19, 0), 180
    )
    original = s1.confirmed_time

    await series_service.update_series(
        db,
        series,
        SeriesUpdate(
            time_of_day=time(20, 0),
            scope=SeriesEditScope.future_unmaterialized,
        ),
        SeriesEditScope.future_unmaterialized,
    )

    assert s1.confirmed_time == original  # unchanged
    assert series.time_of_day == time(20, 0)  # rule itself did change


# ── Deactivate ───────────────────────────────────────────────────────────────


async def test_deactivate_with_cancel_future_cancels_upcoming(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    today = datetime.now(timezone.utc).date()
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=today, weekday=today.weekday()
    )
    future = await _make_future_occurrence(
        db, campaign, gm_user, series, today + timedelta(days=7), time(19, 0), 180
    )
    # A past occurrence must be left alone.
    past = Session(
        campaign_id=campaign.id,
        series_id=series.id,
        series_occurrence_date=today - timedelta(days=7),
        status=SessionStatus.confirmed,
        scheduling_mode=SchedulingMode.direct,
        confirmed_time=datetime.now(timezone.utc) - timedelta(days=7),
        created_by=gm_user.id,
    )
    db.add(past)
    await db.flush()

    await series_service.deactivate_series(db, series, cancel_future=True)

    assert series.active is False
    assert future.status == SessionStatus.cancelled
    assert past.status == SessionStatus.confirmed


# ── DST boundary ─────────────────────────────────────────────────────────────


async def test_dst_boundary_keeps_wall_clock_shifts_utc():
    """A 19:00 America/Chicago weekly series keeps 19:00 wall-clock across the
    Nov DST change while the underlying UTC instant shifts by one hour."""
    tz = "America/Chicago"
    # US DST ends on 2026-11-01; both dates are Sundays.
    before = date(2026, 10, 25)  # CDT (UTC-5)
    after = date(2026, 11, 8)  # CST (UTC-6)

    c_before, _ = series_service.compute_occurrence_times(before, time(19, 0), tz, 180)
    c_after, _ = series_service.compute_occurrence_times(after, time(19, 0), tz, 180)

    # Wall-clock stays 19:00 on both sides of the transition.
    assert c_before.astimezone(ZoneInfo(tz)).hour == 19
    assert c_after.astimezone(ZoneInfo(tz)).hour == 19

    # UTC instants differ by one hour of offset (0:00 UTC vs 1:00 UTC).
    assert c_before.astimezone(timezone.utc).hour == 0
    assert c_after.astimezone(timezone.utc).hour == 1


async def test_iter_weekly_spans_dst_transition():
    series = SessionSeries(
        campaign_id=None,
        cadence=SeriesCadence.weekly,
        weekday=6,  # Sunday
        time_of_day=time(19, 0),
        start_date=date(2026, 10, 25),
        default_duration_minutes=180,
    )
    dates = [
        d for _, d in series_service.iter_series_occurrences(series, date(2026, 11, 8))
    ]
    assert dates == [date(2026, 10, 25), date(2026, 11, 1), date(2026, 11, 8)]


# ── Monthly-by-weekday expansion ─────────────────────────────────────────────


async def test_monthly_by_weekday_nth_occurrence():
    # Start on the 2nd Tuesday (2026-01-13). Expect the 2nd Tuesday each month.
    series = SessionSeries(
        campaign_id=None,
        cadence=SeriesCadence.monthly_by_weekday,
        weekday=1,  # Tuesday
        time_of_day=time(19, 0),
        start_date=date(2026, 1, 13),
        default_duration_minutes=180,
    )
    dates = [
        d for _, d in series_service.iter_series_occurrences(series, date(2026, 3, 31))
    ]
    assert dates == [date(2026, 1, 13), date(2026, 2, 10), date(2026, 3, 10)]


async def test_monthly_by_weekday_skips_months_without_nth():
    # Start on the 5th Friday (2025-10-31). Nov/Dec 2025 have no 5th Friday.
    series = SessionSeries(
        campaign_id=None,
        cadence=SeriesCadence.monthly_by_weekday,
        weekday=4,  # Friday
        time_of_day=time(19, 0),
        start_date=date(2025, 10, 31),
        default_duration_minutes=180,
    )
    dates = [
        d for _, d in series_service.iter_series_occurrences(series, date(2026, 2, 1))
    ]
    assert dates == [date(2025, 10, 31), date(2026, 1, 30)]


# ── API surface ──────────────────────────────────────────────────────────────


async def test_a_series_needs_the_campaigns_time_zone(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """Without one it was scheduled in UTC, hours from the time that was typed."""
    assert campaign.timezone is None
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/series",
        json={
            "cadence": "weekly",
            "weekday": 2,
            "time_of_day": "19:00:00",
            "start_date": "2026-08-01",
            "default_duration_minutes": 180,
        },
    )
    assert resp.status_code == 422
    assert "no time zone" in resp.json()["detail"]
    assert await series_service.list_series(db, campaign.id) == []


async def test_create_series_endpoint_gm(gm_client: AsyncClient, campaign: Campaign):
    campaign.timezone = "America/Chicago"
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/series",
        json={
            "cadence": "weekly",
            "weekday": 2,
            "time_of_day": "19:00:00",
            "start_date": "2026-08-01",
            "default_duration_minutes": 180,
            "title_template": "Weekly Game",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["cadence"] == "weekly"
    assert data["weekday"] == 2
    assert data["active"] is True


async def test_create_series_rejects_both_end_conditions(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/series",
        json={
            "cadence": "weekly",
            "weekday": 2,
            "time_of_day": "19:00:00",
            "start_date": "2026-08-01",
            "count": 5,
            "until_date": "2026-12-01",
            "default_duration_minutes": 180,
        },
    )
    assert resp.status_code == 422


async def test_create_series_forbidden_for_player(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/series",
        json={
            "cadence": "weekly",
            "weekday": 2,
            "time_of_day": "19:00:00",
            "start_date": "2026-08-01",
            "default_duration_minutes": 180,
        },
    )
    assert resp.status_code == 403


async def test_list_series_endpoint(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    await _make_weekly_series(
        db, campaign, gm_user, start_date=date(2026, 8, 1), weekday=2
    )
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/series")
    assert resp.status_code == 200
    assert len(resp.json()) == 1


# ── A series' sessions (IS-368, #729) ────────────────────────────────────────


async def test_a_series_lists_the_sessions_it_made_newest_first(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    today = datetime.now(timezone.utc).date()
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=today, weekday=today.weekday()
    )
    older = await _make_future_occurrence(
        db, campaign, gm_user, series, today + timedelta(days=7), time(19, 0), 180
    )
    newer = await _make_future_occurrence(
        db, campaign, gm_user, series, today + timedelta(days=14), time(19, 0), 180
    )

    resp = await gm_client.get(f"/api/series/{series.id}/sessions")

    assert resp.status_code == 200
    assert [row["id"] for row in resp.json()] == [str(newer.id), str(older.id)]


async def test_it_says_which_occurrences_were_moved_by_hand(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """The one fact a GM editing the rule cannot work out from the row.

    ``scope=future_all`` deliberately leaves a rescheduled occurrence alone, so
    the list has to say which those are.
    """
    today = datetime.now(timezone.utc).date()
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=today, weekday=today.weekday()
    )
    untouched = await _make_future_occurrence(
        db, campaign, gm_user, series, today + timedelta(days=7), time(19, 0), 180
    )
    moved = await _make_future_occurrence(
        db, campaign, gm_user, series, today + timedelta(days=14), time(19, 0), 180
    )
    moved.confirmed_time = moved.confirmed_time + timedelta(hours=2)
    await db.flush()

    resp = await gm_client.get(f"/api/series/{series.id}/sessions")
    rows = {row["id"]: row for row in resp.json()}

    assert rows[str(untouched.id)]["rescheduled"] is False
    assert rows[str(moved.id)]["rescheduled"] is True
    assert rows[str(untouched.id)]["series_occurrence_date"] == str(
        today + timedelta(days=7)
    )


async def test_a_player_may_read_a_series_sessions(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """They see these sessions on the Sessions list either way."""
    series = await _make_weekly_series(
        db, campaign_with_player, gm_user, start_date=date(2026, 8, 1), weekday=2
    )

    resp = await player_client.get(f"/api/series/{series.id}/sessions")

    assert resp.status_code == 200
    assert resp.json() == []


async def test_a_non_member_may_not_read_a_series_sessions(
    player_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=date(2026, 8, 1), weekday=2
    )

    resp = await player_client.get(f"/api/series/{series.id}/sessions")

    assert resp.status_code == 403


async def test_a_series_that_does_not_exist_is_a_404(gm_client: AsyncClient):
    resp = await gm_client.get(f"/api/series/{uuid.uuid4()}/sessions")

    assert resp.status_code == 404
    assert resp.json() == {
        "detail": "Wayside Table can't find that series. Check the link and try again."
    }


@pytest.mark.parametrize(
    "field",
    ["cadence", "time_of_day", "start_date", "default_duration_minutes", "weekday"],
)
async def test_a_series_cannot_be_emptied(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user, field
):
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=date(2026, 8, 5), weekday=2
    )
    resp = await gm_client.patch(f"/api/series/{series.id}", json={field: None})
    assert resp.status_code == 422
    assert "without this" in resp.text


async def test_a_series_cannot_end_before_it_starts(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user
):
    refusal = "The last date can't be before the first date."
    made = await gm_client.post(
        f"/api/campaigns/{campaign.id}/series",
        json={
            "cadence": "weekly",
            "weekday": 2,
            "time_of_day": "19:00:00",
            "start_date": "2026-08-05",
            "until_date": "2026-08-01",
            "default_duration_minutes": 180,
        },
    )
    assert made.status_code == 422
    assert refusal in made.text

    # Only one of the two sent: checked against the one already saved.
    series = await _make_weekly_series(
        db, campaign, gm_user, start_date=date(2026, 8, 5), weekday=2
    )
    saved = await gm_client.patch(
        f"/api/series/{series.id}", json={"until_date": "2026-08-01"}
    )
    assert saved.status_code == 422
    assert refusal in saved.text
    assert series.until_date is None
