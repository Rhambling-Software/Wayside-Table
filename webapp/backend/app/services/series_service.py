"""Recurring session series business logic (#98).

This module owns two things:

1. **Pure recurrence math** — ``iter_series_occurrences`` (cadence expansion with
   the count/until end conditions applied) and ``compute_occurrence_times``
   (DST-stable wall-clock → UTC conversion). These are imported by the
   ``materialize_session_series`` Celery task; keeping them pure and free of DB
   access makes them straightforward to unit-test.
2. **Series CRUD** — create/list/update/deactivate plus per-session detach. DB
   access stays here so routers remain thin.
"""

import calendar
import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import Session, SessionStatus
from app.models.session_series import SeriesCadence, SessionSeries
from app.models.user import User
from app.schemas.series import (
    SeriesCreate,
    SeriesEditScope,
    SeriesSessionItem,
    SeriesUpdate,
)


# ── Pure recurrence math ─────────────────────────────────────────────────────


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date | None:
    """Return the date of the Nth (1-based) ``weekday`` in ``year``/``month``.

    ``weekday`` is 0=Monday..6=Sunday (Python's ``date.weekday()``). Returns None
    if the month has no Nth occurrence (e.g. a 5th Tuesday in a short month).
    """
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    day = 1 + offset + (n - 1) * 7
    if day > calendar.monthrange(year, month)[1]:
        return None
    return date(year, month, day)


def _raw_occurrences(series: SessionSeries):
    """Yield every cadence occurrence date, in chronological order, from
    ``series.start_date`` onwards (ignoring the count/until end conditions).

    Infinite for open-ended cadences; callers bound it with ``through_date``.
    """
    start = series.start_date
    weekday = series.weekday
    # First date on/after start_date that falls on `weekday`.
    first = start + timedelta(days=(weekday - start.weekday()) % 7)

    if series.cadence in (SeriesCadence.weekly, SeriesCadence.biweekly):
        step = 7 if series.cadence == SeriesCadence.weekly else 14
        current = first
        while True:
            yield current
            current += timedelta(days=step)
        return

    # monthly_by_weekday: N is derived from the first on/after-start occurrence
    # of `weekday` (e.g. a start on the 2nd Tuesday pins every month's 2nd
    # Tuesday). Months without an Nth occurrence are skipped.
    n = (first.day - 1) // 7 + 1
    year, month = start.year, start.month
    # Defensive bound so a logic error can never spin forever (~50 years).
    for _ in range(600):
        occ = _nth_weekday_of_month(year, month, weekday, n)
        if occ is not None and occ >= start:
            yield occ
        month += 1
        if month > 12:
            year, month = year + 1, 1


def iter_series_occurrences(series: SessionSeries, through_date: date):
    """Yield ``(ordinal, occurrence_date)`` for a series up to ``through_date``.

    ``ordinal`` is the 0-based index of the occurrence counting from
    ``start_date`` — used to honour the ``count`` end condition. Both the
    ``count`` and ``until_date`` end conditions are applied here so this is the
    single source of truth for "which dates does this series produce".
    """
    ordinal = 0
    for occ in _raw_occurrences(series):
        if occ > through_date:
            break
        if series.until_date is not None and occ > series.until_date:
            break
        if series.count is not None and ordinal >= series.count:
            break
        yield ordinal, occ
        ordinal += 1


def compute_occurrence_times(
    occ_date: date,
    time_of_day: time,
    tz_name: str | None,
    duration_minutes: int,
) -> tuple[datetime, datetime]:
    """Convert an occurrence's wall-clock time to a UTC (confirmed, end) pair.

    DST-stable: the naive wall-clock ``time_of_day`` is attached to the campaign
    zone, so 19:00 campaign-time stays 19:00 across a DST transition while the
    underlying UTC instant shifts by the offset change.
    """
    zone = ZoneInfo(tz_name) if tz_name else ZoneInfo("UTC")
    local_dt = datetime.combine(occ_date, time_of_day).replace(tzinfo=zone)
    confirmed = local_dt.astimezone(timezone.utc)
    end = confirmed + timedelta(minutes=duration_minutes)
    return confirmed, end


def _same_instant(a: datetime | None, b: datetime) -> bool:
    """True if two aware datetimes denote the same instant (to the second)."""
    if a is None:
        return False
    return abs((a - b).total_seconds()) < 1


# ── Series CRUD ──────────────────────────────────────────────────────────────


async def create_series(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    creator: User,
    data: SeriesCreate,
) -> SessionSeries:
    """Create a recurrence rule. Materialization is done by the Beat task."""
    series = SessionSeries(
        campaign_id=campaign_id,
        cadence=data.cadence,
        weekday=data.weekday,
        time_of_day=data.time_of_day,
        start_date=data.start_date,
        until_date=data.until_date,
        count=data.count,
        default_duration_minutes=data.default_duration_minutes,
        title_template=data.title_template,
        created_by=creator.id,
    )
    db.add(series)
    await db.flush()
    await db.commit()
    await db.refresh(series)
    return series


async def list_series(db: AsyncSession, campaign_id: uuid.UUID) -> list[SessionSeries]:
    """Return all series for a campaign, oldest first."""
    result = await db.execute(
        select(SessionSeries)
        .where(SessionSeries.campaign_id == campaign_id)
        .order_by(SessionSeries.created_at)
    )
    return list(result.scalars().all())


async def get_series(db: AsyncSession, series_id: uuid.UUID) -> SessionSeries | None:
    """Return a series by primary key, or None."""
    return await db.get(SessionSeries, series_id)


async def list_series_sessions(
    db: AsyncSession, series: SessionSeries
) -> list[SeriesSessionItem]:
    """The occurrences this series has produced, newest first (``IS-368``).

    Each one says whether it was *individually rescheduled* — its
    ``confirmed_time`` no longer matches what the rule computes for its
    occurrence date. That is the same comparison ``update_series`` makes before
    it moves anything under ``scope=future_all``, against the same helper, so
    the list cannot say an occurrence will be moved and then not move it. The
    one difference is the rule it compares against: ``update_series`` uses the
    time the rule had *before* the edit, because it is deciding whether the
    occurrence still matched the old rule; a read has no edit to be before, so
    it compares against the rule as it stands.
    """
    campaign = await db.get(Campaign, series.campaign_id)
    tz_name = campaign.timezone if campaign else None

    sessions = (
        (
            await db.execute(
                select(Session)
                .where(Session.series_id == series.id)
                .order_by(
                    Session.confirmed_time.desc().nulls_last(),
                    Session.created_at.desc(),
                )
            )
        )
        .scalars()
        .all()
    )

    items: list[SeriesSessionItem] = []
    for session in sessions:
        rescheduled = False
        if session.series_occurrence_date is not None:
            expected, _ = compute_occurrence_times(
                session.series_occurrence_date,
                series.time_of_day,
                tz_name,
                series.default_duration_minutes,
            )
            rescheduled = not _same_instant(session.confirmed_time, expected)
        items.append(
            SeriesSessionItem(
                id=session.id,
                number=session.number,
                title=session.title,
                status=session.status.value,
                confirmed_time=session.confirmed_time,
                end_time=session.end_time,
                series_occurrence_date=session.series_occurrence_date,
                rescheduled=rescheduled,
            )
        )
    return items


async def update_series(
    db: AsyncSession,
    series: SessionSeries,
    data: SeriesUpdate,
    scope: SeriesEditScope,
) -> SessionSeries:
    """Apply an edit to a series definition.

    ``future_unmaterialized`` (default) only changes the rule — future
    materializations pick it up. ``future_all`` additionally recomputes future
    materialized occurrences that are still *unmodified* (their confirmed_time
    still matches the series-computed time for their occurrence date). Occurrences
    that were individually rescheduled are left untouched.
    """
    campaign = await db.get(Campaign, series.campaign_id)
    tz_name = campaign.timezone if campaign else None
    old_time = series.time_of_day
    old_duration = series.default_duration_minutes

    fields = data.model_dump(exclude_unset=True, exclude={"scope"})
    # Keep the end condition mutually exclusive: setting one clears the other.
    if fields.get("count") is not None:
        series.until_date = None
    if fields.get("until_date") is not None:
        series.count = None
    for key, value in fields.items():
        setattr(series, key, value)
    await db.flush()

    if scope == SeriesEditScope.future_all:
        now = datetime.now(timezone.utc)
        future = (
            (
                await db.execute(
                    select(Session).where(
                        Session.series_id == series.id,
                        Session.confirmed_time > now,
                        Session.status.notin_(
                            [SessionStatus.cancelled, SessionStatus.completed]
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
        for s in future:
            if s.series_occurrence_date is None:
                continue
            old_expected, _ = compute_occurrence_times(
                s.series_occurrence_date, old_time, tz_name, old_duration
            )
            if not _same_instant(s.confirmed_time, old_expected):
                continue  # individually rescheduled — leave it alone
            new_conf, new_end = compute_occurrence_times(
                s.series_occurrence_date,
                series.time_of_day,
                tz_name,
                series.default_duration_minutes,
            )
            s.confirmed_time = new_conf
            s.end_time = new_end
            if "title_template" in fields:
                s.title = series.title_template

    await db.commit()
    await db.refresh(series)
    return series


async def deactivate_series(
    db: AsyncSession, series: SessionSeries, cancel_future: bool
) -> None:
    """Stop materialization for a series.

    ``cancel_future`` also cancels future materialized occurrences (those whose
    confirmed_time is still in the future). Past sessions are never touched.
    """
    series.active = False
    await db.flush()

    if cancel_future:
        now = datetime.now(timezone.utc)
        future = (
            (
                await db.execute(
                    select(Session).where(
                        Session.series_id == series.id,
                        Session.confirmed_time > now,
                        Session.status.notin_(
                            [SessionStatus.cancelled, SessionStatus.completed]
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
        from app.services import shelf_service

        for s in future:
            s.status = SessionStatus.cancelled
            await shelf_service.prune_shelf_on_cancel(db, s)

    await db.commit()


async def detach_session_from_series(db: AsyncSession, session: Session) -> Session:
    """Remove a session's link to its series without deleting the session."""
    session.series_id = None
    session.series_occurrence_date = None
    await db.commit()
    await db.refresh(session)
    return session
