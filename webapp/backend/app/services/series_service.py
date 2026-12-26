"""Recurring session series business logic (#98).

This module owns two things:

1. **Pure recurrence math** — ``iter_series_occurrences`` (cadence expansion with
   the count/until end conditions applied) and ``compute_occurrence_times``
   (DST-stable wall-clock → UTC conversion). These are imported by the
   ``materialize_session_series`` Celery task; keeping them pure and free of DB
   access makes them straightforward to unit-test.
2. **Series CRUD** — create/list/update/deactivate plus per-session detach. DB
   access stays here so routers remain thin.
3. **Moving a series session** (#804) — ``plan_series_move``, the walk that
   moves the sessions after a moved one where they would collide, and
   ``materialize_floor``, which keeps the hourly run from refilling the dates
   the walk vacated.
"""

import calendar
import logging
from dataclasses import dataclass, field
import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_series import SeriesCadence, SessionSeries, SessionSeriesSkip
from app.models.user import User
from app.schemas.series import (
    LAST_BEFORE_FIRST,
    SeriesCreate,
    SeriesEditScope,
    SeriesSessionItem,
    SeriesUpdate,
)
from app.services import session_deletion
from app.services.session_numbering import allocate_session_number

logger = logging.getLogger(__name__)

#: How far ahead a series' sessions are made: today and this many days on.
WINDOW_DAYS = 28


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


# ── The pattern's days, and where a session sits on them (#804) ──────────────
#
# Moving a series session walks the sessions after it (``plan_series_move``),
# and the materialiser declines to fill in behind a session the walk placed
# (``materialize_floor``). Both measure in the campaign's **wall clock**, not
# in UTC: "every other Monday at 7 PM" is a wall-clock rule, and a DST change
# between two sessions must not make exactly half an interval read as an hour
# short of it.

#: Half of each cadence's interval. A monthly-by-weekday series has no fixed
#: interval (four or five weeks), so half of it is taken as two weeks: a
#: session a fortnight after the one before is far enough apart for a monthly
#: game, and one sooner is not.
_HALF_INTERVAL = {
    SeriesCadence.weekly: timedelta(days=3, hours=12),
    SeriesCadence.biweekly: timedelta(days=7),
    SeriesCadence.monthly_by_weekday: timedelta(days=14),
}


def half_interval(series: SessionSeries) -> timedelta:
    """How far after the session before it a session must sit (#804)."""
    return _HALF_INTERVAL[SeriesCadence(series.cadence)]


def _first_regular_day(series: SessionSeries) -> date:
    start = series.start_date
    return start + timedelta(days=(series.weekday - start.weekday()) % 7)


def is_regular_day(series: SessionSeries, day: date) -> bool:
    """Whether *day* is one of the pattern's days.

    The pattern alone — ``count`` and ``until_date`` are not applied. A session
    the walk moves already exists; the end condition says how many sessions the
    series makes, not where an existing one may stand, and a series near its
    end must still be able to push its last session one slot on rather than
    leave it on top of the one before.
    """
    first = _first_regular_day(series)
    if day < first or day.weekday() != series.weekday:
        return False
    cadence = SeriesCadence(series.cadence)
    if cadence == SeriesCadence.weekly:
        return True
    if cadence == SeriesCadence.biweekly:
        return (day - first).days % 14 == 0
    n = (first.day - 1) // 7 + 1
    return (day.day - 1) // 7 + 1 == n


def _regular_days_from(series: SessionSeries, day: date):
    """Yield the pattern's days on or after *day*, in order (end conditions
    ignored, as in ``is_regular_day``)."""
    first = _first_regular_day(series)
    day = max(day, first)
    cadence = SeriesCadence(series.cadence)
    if cadence in (SeriesCadence.weekly, SeriesCadence.biweekly):
        step = 7 if cadence == SeriesCadence.weekly else 14
        current = first + timedelta(days=-(-(day - first).days // step) * step)
        while True:
            yield current
            current += timedelta(days=step)
    n = (first.day - 1) // 7 + 1
    year, month = day.year, day.month
    for _ in range(600):  # the same ~50-year bound as ``_raw_occurrences``
        occ = _nth_weekday_of_month(year, month, series.weekday, n)
        if occ is not None and occ >= day:
            yield occ
        month += 1
        if month > 12:
            year, month = year + 1, 1


def _zone(tz_name: str | None) -> ZoneInfo:
    return ZoneInfo(tz_name) if tz_name else ZoneInfo("UTC")


def _wall(moment: datetime, tz_name: str | None) -> datetime:
    """An aware instant as the campaign's naive wall-clock time."""
    return moment.astimezone(_zone(tz_name)).replace(tzinfo=None)


def local_day(moment: datetime, tz_name: str | None) -> date:
    """The calendar day an instant falls on in the campaign's zone."""
    return _wall(moment, tz_name).date()


def _slot_wall(series: SessionSeries, day: date) -> datetime:
    return datetime.combine(day, series.time_of_day)


def first_regular_slot_after(series: SessionSeries, earliest: datetime) -> date:
    """The first pattern day whose slot is at or after *earliest* (wall clock)."""
    for day in _regular_days_from(series, earliest.date()):
        if _slot_wall(series, day) >= earliest:
            return day
    raise ValueError("The series has no regular day after that")  # pragma: no cover


def is_hand_moved(session: Session, series: SessionSeries, tz_name: str | None) -> bool:
    """Whether a series session no longer sits on its own occurrence slot.

    The same comparison ``list_series_sessions`` shows as "rescheduled", and
    ``update_series`` makes before it moves anything: the session's time against
    what the rule computes for its occurrence date. One with no occurrence date
    has no slot to sit on, which is the same thing.
    """
    if session.series_occurrence_date is None:
        return True
    expected, _ = compute_occurrence_times(
        session.series_occurrence_date,
        series.time_of_day,
        tz_name,
        series.default_duration_minutes,
    )
    return not _same_instant(session.confirmed_time, expected)


def _placed_at(
    session: Session, series: SessionSeries, tz_name: str | None
) -> datetime | None:
    """Where a series session stands, in wall-clock time.

    Its confirmed time when it has one. A series session put back to a vote has
    none, and stands on its occurrence slot until the vote picks a time.
    """
    if session.confirmed_time is not None:
        return _wall(session.confirmed_time, tz_name)
    if session.series_occurrence_date is not None:
        return _slot_wall(series, session.series_occurrence_date)
    return None


def materialize_floor(
    series: SessionSeries,
    tz_name: str | None,
    latest_time: datetime | None,
    latest_occurrence: date | None,
) -> datetime | None:
    """The earliest wall-clock slot the materialiser may still fill (#804).

    The materialiser used to insert every pattern date in its window that no
    session held. Once a move walks a series forward, the dates it vacated are
    held by nobody, and the hourly run would put a new session straight back
    on them — before the sessions the GM just moved past them.

    So a series is only ever extended **past its latest placed session**, by
    the walk's own rule: a new occurrence must sit at least half an interval
    after the latest session the series has, wherever that session stands. That
    leaves every vacated date alone without recording any of them, and it
    needs no schema: the series' sessions already say where the series has got
    to. *latest_time* is the latest ``confirmed_time`` among them and
    *latest_occurrence* the latest occurrence date, since a session put back to
    a vote has no time but still holds its slot.

    None when the series has no sessions yet, which puts no floor on it.
    """
    placed = []
    if latest_time is not None:
        placed.append(_wall(latest_time, tz_name))
    if latest_occurrence is not None:
        placed.append(_slot_wall(series, latest_occurrence))
    if not placed:
        return None
    return max(placed) + half_interval(series)


@dataclass
class RippleMove:
    """One later session the walk moves, and the slot it takes (#804)."""

    session: Session
    from_time: datetime | None
    to_time: datetime
    to_end: datetime | None
    target_day: date
    new_occurrence_date: date | None = None


@dataclass
class RippleStop:
    """The session the walk stopped at without moving, and why."""

    session: Session
    reason: str  # moved_by_hand | cancelled | played | voting | pencilled


@dataclass
class MovePlan:
    """Everything one move does, worked out before any of it is done.

    The preview endpoint returns this and the move applies it, so the two are
    the same function's answer and cannot disagree (#804).
    """

    session: Session
    from_time: datetime | None
    to_time: datetime
    new_occurrence_date: date | None
    moves: list[RippleMove] = field(default_factory=list)
    stop: RippleStop | None = None
    # The series' other sessions that stand on the day this one lands on and
    # stay there (D299): the clash the move form names before saving.
    same_day: list[Session] = field(default_factory=list)


async def plan_series_move(
    db: AsyncSession,
    session: Session,
    from_time: datetime | None,
    to_time: datetime,
) -> MovePlan:
    """Work out what moving *session* from *from_time* to *to_time* does (#804).

    A session outside a series moves alone. A series session moved **later**
    walks the series' later sessions in date order:

    - One that sits on a pattern day at least half an interval after the session
      before it is already fine, and ends the walk.
    - Otherwise it moves to the first pattern day that is, at the series' time,
      keeping its own length.
    - The walk **stops without moving it** at a session somebody deliberately
      placed: one moved by hand (off its occurrence slot), cancelled, played or
      being played, or out to a vote. The plan names it, so the GM is told.

    A move **earlier** never moves anything after it.

    Detached sessions are not the series' any more (detaching clears
    ``series_id``), so the walk never sees them and never moves them.

    Occurrence dates follow the sessions: each moved session takes its new
    day's date, so it still reads as sitting on its slot. Where that date is
    already held by a session that is not moving, it keeps the date it had, or
    has none if that has been taken too; ``(series_id, series_occurrence_date)``
    is unique and a clash would fail the whole move. The session moved directly
    takes its new date only when that is a pattern day; otherwise it keeps its
    old one, which is what marks it as moved by hand.
    """
    plan = MovePlan(
        session=session,
        from_time=from_time,
        to_time=to_time,
        new_occurrence_date=session.series_occurrence_date,
    )
    if session.series_id is None:
        return plan
    series = await db.get(SessionSeries, session.series_id)
    if series is None:
        return plan
    campaign = await db.get(Campaign, session.campaign_id)
    tz_name = campaign.timezone if campaign else None

    siblings = list(
        (
            await db.execute(
                select(Session).where(
                    Session.series_id == series.id, Session.id != session.id
                )
            )
        )
        .scalars()
        .all()
    )

    if from_time is not None and to_time > from_time:
        old_wall = _wall(from_time, tz_name)
        later = sorted(
            (
                (placed, s)
                for s in siblings
                if (placed := _placed_at(s, series, tz_name)) is not None
                and placed > old_wall
            ),
            key=lambda pair: (pair[0], pair[1].created_at),
        )
        half = half_interval(series)
        before = _wall(to_time, tz_name)
        for placed, s in later:
            if is_regular_day(series, placed.date()) and placed >= before + half:
                break  # already far enough on: the walk ends here
            reason = None
            if s.status == SessionStatus.cancelled:
                reason = "cancelled"
            elif s.status in (SessionStatus.completed, SessionStatus.in_progress):
                reason = "played"
            elif s.status == SessionStatus.proposed:
                reason = (
                    "voting"
                    if s.scheduling_mode == SchedulingMode.vote
                    else "pencilled"
                )
            elif is_hand_moved(s, series, tz_name):
                reason = "moved_by_hand"
            if reason is not None:
                plan.stop = RippleStop(session=s, reason=reason)
                break
            day = first_regular_slot_after(series, before + half)
            new_start, default_end = compute_occurrence_times(
                day, series.time_of_day, tz_name, series.default_duration_minutes
            )
            if s.end_time is not None and s.confirmed_time is not None:
                new_end = new_start + (s.end_time - s.confirmed_time)
            else:
                new_end = default_end
            plan.moves.append(
                RippleMove(
                    session=s,
                    from_time=s.confirmed_time,
                    to_time=new_start,
                    to_end=new_end,
                    target_day=day,
                )
            )
            before = _slot_wall(series, day)

    # Occurrence dates, once every move is known. A date is free when no
    # session that stays where it is holds it and no earlier move has taken it.
    moving = {session.id} | {m.session.id for m in plan.moves}
    taken = {
        s.series_occurrence_date
        for s in siblings
        if s.id not in moving and s.series_occurrence_date is not None
    }

    def _take(wanted: date | None, had: date | None) -> date | None:
        for candidate in (wanted, had):
            if candidate is not None and candidate not in taken:
                taken.add(candidate)
                return candidate
        return None

    new_day = _wall(to_time, tz_name).date()
    # A session of this series already on the day it lands on, and not leaving
    # it. A cancelled one does not hold a day, as in the materialiser. When the
    # series has no session there but would make one, nothing is reported: the
    # session landing there becomes that occurrence and the materialiser makes
    # no second beside it.
    plan.same_day = sorted(
        (
            s
            for s in siblings
            if s.id not in moving
            and s.status != SessionStatus.cancelled
            and s.confirmed_time is not None
            and local_day(s.confirmed_time, tz_name) == new_day
        ),
        key=lambda s: s.confirmed_time,
    )
    plan.new_occurrence_date = _take(
        new_day if is_regular_day(series, new_day) else None,
        session.series_occurrence_date,
    )
    for move in plan.moves:
        move.new_occurrence_date = _take(
            move.target_day, move.session.series_occurrence_date
        )
    return plan


# ── Making the sessions ──────────────────────────────────────────────────────


async def how_far(
    db: AsyncSession, series_ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[datetime | None, date | None]]:
    """Each series' latest session time and latest occurrence date (#804).

    A new occurrence must sit at least half an interval past that, so a date a
    move vacated, behind sessions the walk pushed on, is never filled in again.
    See ``materialize_floor``. A series with no sessions is left out.
    """
    return {
        row.series_id: (row.latest_time, row.latest_occurrence)
        for row in await db.execute(
            select(
                Session.series_id,
                func.max(Session.confirmed_time).label("latest_time"),
                func.max(Session.series_occurrence_date).label("latest_occurrence"),
            )
            .where(Session.series_id.in_(series_ids))
            .group_by(Session.series_id)
        )
    }


async def make_missing_sessions(
    db: AsyncSession,
    series: SessionSeries,
    campaign: Campaign,
    reached: tuple[datetime | None, date | None],
    now: datetime,
) -> int:
    """Create the sessions one series is missing; return how many were made.

    *reached* is how far the series has got: its latest session's time and its
    latest occurrence date.
    """
    # sessions.created_by is NOT NULL, but series.created_by is SET NULL
    # when the creator deletes their account. Rather than let the group's
    # recurring game silently stop, fall back to a current GM of the
    # campaign; only skip if the campaign somehow has no GM at all.
    creator_id = series.created_by
    if creator_id is None:
        creator_id = (
            await db.execute(
                select(CampaignMember.user_id)
                .where(
                    CampaignMember.campaign_id == series.campaign_id,
                    CampaignMember.role == MemberRole.gm,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if creator_id is None:
            logger.warning(
                "materialize_session_series: skipping series=%s "
                "(creator deleted and campaign has no GM)",
                series.id,
            )
            return 0
    tz_name = campaign.timezone
    # Today where the campaign plays. By the server's UTC date an evening game
    # in New York lost that evening's session once midnight had passed in
    # London (#1637).
    today = local_day(now, tz_name)
    window_end = today + timedelta(days=WINDOW_DAYS)
    # Rolling window: never materialize before today or the series start.
    window_start = max(series.start_date, today)
    floor = materialize_floor(series, tz_name, *reached)
    # What this series has already made in the window. Asked first
    # because an occurrence now takes a number from the campaign's
    # counter (#760), and letting ON CONFLICT discover the duplicate
    # would burn one per existing occurrence on every hourly run.
    existing = set(
        (
            await db.execute(
                select(Session.series_occurrence_date).where(
                    Session.series_id == series.id,
                    Session.series_occurrence_date >= window_start,
                )
            )
        ).scalars()
    )

    # Dates the series must not fill: ones a GM deleted outright
    # (D298), and days one of its own sessions already stands on
    # because it was moved there (D299). The session standing there
    # *is* that day's occurrence, whatever occurrence date it holds; a
    # second one beside it is the duplicate #1156 was filed over. A
    # cancelled session does not hold its day.
    skipped_dates = set(
        (
            await db.execute(
                select(SessionSeriesSkip.occurrence_date).where(
                    SessionSeriesSkip.series_id == series.id
                )
            )
        ).scalars()
    )
    standing_days = {
        local_day(when, tz_name)
        for when in (
            await db.execute(
                select(Session.confirmed_time).where(
                    Session.series_id == series.id,
                    Session.confirmed_time.is_not(None),
                    Session.status != SessionStatus.cancelled,
                )
            )
        ).scalars()
    }

    inserted = 0
    for _ordinal, occ_date in iter_series_occurrences(series, window_end):
        if occ_date < window_start or occ_date in existing:
            continue
        if occ_date in skipped_dates or occ_date in standing_days:
            continue
        if floor is not None and datetime.combine(occ_date, series.time_of_day) < floor:
            continue
        confirmed, end = compute_occurrence_times(
            occ_date,
            series.time_of_day,
            tz_name,
            series.default_duration_minutes,
        )
        # A Core INSERT, so the ORM's numbering hook never sees it: the
        # number is claimed here. ON CONFLICT DO NOTHING still guards a
        # concurrent run that inserts the same occurrence between the
        # check above and this statement; that race throws away the
        # number just claimed, which D86 allows — the sequence may have
        # gaps, it may never repeat or move.
        number = await allocate_session_number(db, series.campaign_id)
        stmt = (
            pg_insert(Session)
            .values(
                campaign_id=series.campaign_id,
                number=number,
                series_id=series.id,
                series_occurrence_date=occ_date,
                status=SessionStatus.confirmed,
                scheduling_mode=SchedulingMode.direct,
                confirmed_time=confirmed,
                end_time=end,
                title=series.title_template,
                created_by=creator_id,
            )
            .on_conflict_do_nothing(
                index_elements=["series_id", "series_occurrence_date"],
                index_where=text("series_id IS NOT NULL"),
            )
        )
        result = await db.execute(stmt)
        inserted += result.rowcount or 0
    return inserted


async def make_sessions_now(db: AsyncSession, series: SessionSeries) -> None:
    """Make a series' upcoming sessions as it is saved.

    The hourly run would make them too, but until then a GM who had just
    started a series, or lengthened one, saw no sessions and no reason. The
    series is already saved: if this fails it is logged, and the hourly run
    tries again.
    """
    series_id = series.id
    try:
        campaign = await db.get(Campaign, series.campaign_id)
        if (
            not series.active
            or campaign is None
            or campaign.is_archived
            or campaign.deleted_at is not None
        ):
            return
        async with db.begin_nested():
            reached = await how_far(db, [series_id])
            await make_missing_sessions(
                db,
                series,
                campaign,
                reached.get(series_id, (None, None)),
                datetime.now(timezone.utc),
            )
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("The sessions of series=%s could not be made", series_id)


# ── Series CRUD ──────────────────────────────────────────────────────────────


async def create_series(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    creator: User,
    data: SeriesCreate,
) -> SessionSeries:
    """Create a recurrence rule. ``make_sessions_now`` then makes its sessions."""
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
    *,
    actor_id: uuid.UUID | None = None,
) -> SessionSeries:
    """Apply an edit to a series definition.

    ``future_unmaterialized`` (default) only changes the rule — future
    materializations pick it up. ``future_all`` additionally recomputes future
    materialized occurrences that are still *unmodified* (their confirmed_time
    still matches the series-computed time for their occurrence date). Occurrences
    that were individually rescheduled are left untouched.

    An occurrence that changes time is moved the way one session is (D99):
    everyone's answer is cleared and everyone but ``actor_id`` is told. One
    whose new time has already gone by (tonight's, moved earlier) stays where
    it is.
    """
    campaign = await db.get(Campaign, series.campaign_id)
    tz_name = campaign.timezone if campaign else None
    old_time = series.time_of_day
    old_duration = series.default_duration_minutes
    old_title = series.title_template

    fields = data.model_dump(exclude_unset=True, exclude={"scope"})
    # Checked against the stored half when only one of the two dates is sent.
    starts = fields.get("start_date", series.start_date)
    ends = fields.get("until_date", series.until_date)
    if fields.get("count") is None and ends is not None and ends < starts:
        raise ValueError(LAST_BEFORE_FIRST)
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
        moves: list[tuple[Session, datetime, datetime | None]] = []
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
            # A title a GM gave this one evening is theirs, not the series' (#1637).
            if "title_template" in fields and s.title == old_title:
                s.title = series.title_template
            if _same_instant(s.confirmed_time, new_conf):
                s.end_time = new_end
            elif new_conf > now:
                moves.append((s, new_conf, new_end))
        if moves:
            from app.services import session_service

            await session_service.retime_series_sessions(
                db, moves, campaign, actor_id=actor_id
            )

    await db.commit()
    await db.refresh(series)
    return series


async def deactivate_series(
    db: AsyncSession,
    series: SessionSeries,
    cancel_future: bool,
    *,
    by: User | None = None,
) -> None:
    """Stop materialization for a series.

    ``cancel_future`` also cancels future materialized occurrences (those whose
    confirmed_time is still in the future), each the way a GM cancels one by
    hand: everyone is told, and it comes off their calendars (#1635). ``by`` is
    who did it. Past sessions are never touched.
    """
    series.active = False
    # Its own commit: each cancellation below commits, and the series has to
    # have stopped before the first of them, or the materialiser could make
    # another session in between.
    await db.commit()

    if cancel_future:
        now = datetime.now(timezone.utc)
        future = (
            (
                await db.execute(
                    select(Session)
                    .where(
                        Session.series_id == series.id,
                        Session.confirmed_time > now,
                        Session.status.notin_(
                            [SessionStatus.cancelled, SessionStatus.completed]
                        ),
                    )
                    .order_by(Session.confirmed_time)
                )
            )
            .scalars()
            .all()
        )
        from app.services import session_service

        for s in future:
            try:
                await session_service.cancel_session(db, s, by=by)
            except ValueError:
                pass  # Canceled or completed by someone else at this moment.


async def detach_session_from_series(db: AsyncSession, session: Session) -> Session:
    """Remove a session's link to its series without deleting the session."""
    if session.series_id is not None and session.series_occurrence_date is not None:
        # The series would find its date empty on the next hourly run and make
        # the same evening again beside this one (#1637).
        await session_deletion.remember_skip(
            db, session.series_id, session.series_occurrence_date
        )
    session.series_id = None
    session.series_occurrence_date = None
    await db.commit()
    await db.refresh(session)
    return session
