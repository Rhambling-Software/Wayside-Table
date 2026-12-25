"""Standing availability, absences, and session-at-risk evaluation.

Timezone correctness is the core of this module (the same discipline as the #95
reminder work). A user's weekly availability windows and absences are expressed
in the USER's own timezone (``User.timezone``). To decide whether a user is free
at a session's absolute UTC instant we convert that instant into the user's zone
and compare against the local weekday/time (weekly windows) or the local date
(absences). The candidate/session time itself is always an absolute instant, so
the campaign timezone never enters this calculation — only the user's does.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember
from app.models.session import Session
from app.models.session_attendance import RsvpStatus, SessionAttendance
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.models.user_availability import UserAbsence, UserWeeklyAvailability
from app.models.vote import Availability, Vote

# ── Verdict constants ──────────────────────────────────────────────────────────
AVAILABLE = "available"  # inside a declared weekly window
ABSENT = "absent"  # dated absence overlaps the session's local date
UNAVAILABLE = "unavailable"  # has weekly windows, but none cover this instant
UNKNOWN = "unknown"  # no weekly availability declared → no constraint


@dataclass
class MemberVerdicts:
    """Per-member availability verdicts, aligned with the requested times list."""

    user_id: uuid.UUID
    display_name: str
    verdicts: list[str]


def _zone(tz_name: str | None) -> ZoneInfo:
    """Return the user's ZoneInfo, falling back to UTC for missing/invalid names."""
    try:
        return ZoneInfo(tz_name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _to_utc(dt: datetime) -> datetime:
    """Normalise a datetime to an aware UTC instant (naive is assumed UTC)."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _is_absent(absences: list[UserAbsence], local_date: date) -> bool:
    return any(a.start_date <= local_date <= a.end_date for a in absences)


def _weekly_verdict(windows: list[UserWeeklyAvailability], local_dt: datetime) -> str:
    """Classify a local datetime against a user's weekly windows.

    No windows at all → UNKNOWN (the user has expressed no constraint). Otherwise
    AVAILABLE if the local weekday/time falls inside a window, else UNAVAILABLE.
    """
    if not windows:
        return UNKNOWN
    weekday = local_dt.weekday()  # 0=Mon .. 6=Sun
    local_time = local_dt.time()
    for window in windows:
        if window.start_time < window.end_time:
            if (
                window.weekday == weekday
                and window.start_time <= local_time <= window.end_time
            ):
                return AVAILABLE
        # It runs past midnight, into the next day (#1643).
        elif (window.weekday == weekday and local_time >= window.start_time) or (
            (window.weekday + 1) % 7 == weekday and local_time <= window.end_time
        ):
            return AVAILABLE
    return UNAVAILABLE


def verdict_for_user(
    tz_name: str | None,
    windows: list[UserWeeklyAvailability],
    absences: list[UserAbsence],
    instant_utc: datetime,
) -> str:
    """Return one verdict for a user at a single absolute UTC instant."""
    local = instant_utc.astimezone(_zone(tz_name))
    if _is_absent(absences, local.date()):
        return ABSENT
    return _weekly_verdict(windows, local)


async def _load_members(
    db: AsyncSession, campaign_id: uuid.UUID
) -> list[tuple[CampaignMember, User]]:
    rows = (
        await db.execute(
            select(CampaignMember, User)
            .join(User, CampaignMember.user_id == User.id)
            .where(CampaignMember.campaign_id == campaign_id)
            .order_by(CampaignMember.joined_at, CampaignMember.user_id)
        )
    ).all()
    return [(row.CampaignMember, row.User) for row in rows]


async def _load_windows(
    db: AsyncSession, user_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[UserWeeklyAvailability]]:
    out: dict[uuid.UUID, list[UserWeeklyAvailability]] = {}
    if not user_ids:
        return out
    rows = (
        (
            await db.execute(
                select(UserWeeklyAvailability).where(
                    UserWeeklyAvailability.user_id.in_(user_ids)
                )
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        out.setdefault(row.user_id, []).append(row)
    return out


async def _load_absences(
    db: AsyncSession, user_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[UserAbsence]]:
    out: dict[uuid.UUID, list[UserAbsence]] = {}
    if not user_ids:
        return out
    rows = (
        (await db.execute(select(UserAbsence).where(UserAbsence.user_id.in_(user_ids))))
        .scalars()
        .all()
    )
    for row in rows:
        out.setdefault(row.user_id, []).append(row)
    return out


async def availability_for_times(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    times: list[datetime],
) -> list[MemberVerdicts]:
    """Per-member availability verdicts for a list of candidate times.

    Each returned ``MemberVerdicts.verdicts`` list is aligned positionally with
    *times*. Used by the session-create form and the voting grid.
    """
    instants = [_to_utc(t) for t in times]
    members = await _load_members(db, campaign_id)
    user_ids = [user.id for _, user in members]
    windows_by_user = await _load_windows(db, user_ids)
    absences_by_user = await _load_absences(db, user_ids)

    result: list[MemberVerdicts] = []
    for _, user in members:
        windows = windows_by_user.get(user.id, [])
        absences = absences_by_user.get(user.id, [])
        result.append(
            MemberVerdicts(
                user_id=user.id,
                display_name=user.effective_display_name,
                verdicts=[
                    verdict_for_user(user.timezone, windows, absences, inst)
                    for inst in instants
                ],
            )
        )
    return result


#: What a "maybe" RSVP costs the attendance figure (#525).
#:
#: Half a person, because a maybe is real information and neither of the other
#: readings survives a GM looking at the same screen: counting it as a yes makes
#: a session where everyone answered "maybe" look perfectly healthy, and
#: counting it as a no cries wolf on the tables where "maybe" is simply the
#: polite answer.
_MAYBE_WEIGHT = 0.5


async def evaluate_session_at_risk(
    db: AsyncSession,
    session: Session,
) -> tuple[bool, int, int | None]:
    """Assess a confirmed session against its campaign's quorum.

    Each member contributes 1, ``_MAYBE_WEIGHT`` or 0 to ``likely_attendance``:

    * **0** if they are absent over the session's time. An absence is a recorded
      fact about the calendar rather than an opinion about the evening, so it is
      not overridden by anything below.
    * otherwise, their **most recent answer** decides it (#525). An RSVP on the
      session (``session_attendance.rsvp_status``) wins when there is one —
      ``no`` scores 0, ``maybe`` scores a half, ``yes`` scores 1 — because it is
      about *this evening* and is typically given days before it, where a slot
      vote was cast weeks earlier while the date was still being chosen.
    * with no RSVP, the slot vote stands as before: an explicit ``no`` on the
      confirmed time slot scores 0, anything else scores 1.

    That "most recent answer wins" rule is slightly wider than the letter of
    #525, which asks only that ``no`` and ``maybe`` be counted. It is the same
    sentence's intent — the warning should reflect what people said most
    recently — and without it a member who voted ``no`` weeks ago and has since
    RSVP'd ``yes`` would be counted absent forever, which is the confusing half
    of the old behaviour rather than a safe part of it.

    Weekly-window mismatches are deliberately NOT counted here; they are a
    softer signal used only by the availability grid.

    Returns ``(at_risk, likely_attendance, quorum)``. ``at_risk`` is judged on
    the exact fractional figure; ``likely_attendance`` is that figure **rounded
    down**, because it is rendered to players in a Discord message and in a log
    line, where "4.5 people" is not a thing anybody is expecting to read.
    Rounding down rather than up keeps the number a GM sees from ever
    overstating the figure the warning was decided on.

    When the campaign has no quorum set, ``at_risk`` is always False.
    """
    campaign = await db.get(Campaign, session.campaign_id)
    quorum = campaign.quorum_min_players if campaign else None

    members = await _load_members(db, session.campaign_id)
    total = len(members)
    member_ids = {user.id for _, user in members}

    # user_id → how much of a person this member is *missing* from the count.
    # 1.0 is "not coming", 0.5 a maybe, and an absent member is set once and
    # never revised downward by an answer they gave about a different question.
    weight_missing: dict[uuid.UUID, float] = {}
    absent: set[uuid.UUID] = set()

    if session.confirmed_time is not None and member_ids:
        confirmed = _to_utc(session.confirmed_time)

        # ── Absences ──────────────────────────────────────────────────────────
        absences_by_user = await _load_absences(db, list(member_ids))
        for _, user in members:
            local_date = confirmed.astimezone(_zone(user.timezone)).date()
            if _is_absent(absences_by_user.get(user.id, []), local_date):
                absent.add(user.id)
                weight_missing[user.id] = 1.0

        # ── RSVPs on this session, which outrank a slot vote (#525) ───────────
        rsvps = (
            await db.execute(
                select(SessionAttendance.user_id, SessionAttendance.rsvp_status).where(
                    SessionAttendance.session_id == session.id,
                    SessionAttendance.rsvp_status.is_not(None),
                )
            )
        ).all()
        answered: set[uuid.UUID] = set()
        for user_id, status in rsvps:
            if user_id not in member_ids or user_id in absent:
                continue
            answered.add(user_id)
            if status == RsvpStatus.no:
                weight_missing[user_id] = 1.0
            elif status == RsvpStatus.maybe:
                weight_missing[user_id] = _MAYBE_WEIGHT
            # `yes` contributes nothing missing, and having answered at all is
            # what stops the slot-vote pass below from overriding it.

        # ── Explicit "no" votes on the confirmed slot ─────────────────────────
        # The confirmed time slot is the one whose proposed_time equals the
        # session's confirmed_time (set from that slot at confirmation time).
        slot_ids = (
            (
                await db.execute(
                    select(TimeSlot.id).where(
                        TimeSlot.session_id == session.id,
                        TimeSlot.proposed_time == confirmed,
                    )
                )
            )
            .scalars()
            .all()
        )
        if slot_ids:
            no_voters = (
                (
                    await db.execute(
                        select(Vote.user_id).where(
                            Vote.time_slot_id.in_(slot_ids),
                            Vote.availability == Availability.no,
                        )
                    )
                )
                .scalars()
                .all()
            )
            for user_id in no_voters:
                # Skipped for anyone who has since RSVP'd: the vote chose a
                # date, the RSVP answers this evening, and the later answer is
                # the one the warning should reflect.
                if user_id in member_ids and user_id not in answered:
                    weight_missing[user_id] = 1.0

    likely_exact = float(total) - sum(weight_missing.values())
    likely_attendance = int(likely_exact)  # floor; see the docstring
    at_risk = quorum is not None and likely_exact < quorum
    return at_risk, likely_attendance, quorum


# ── CRUD helpers for the caller's own availability/absences ─────────────────────


async def get_weekly_availability(
    db: AsyncSession, user_id: uuid.UUID
) -> list[UserWeeklyAvailability]:
    return list(
        (
            await db.execute(
                select(UserWeeklyAvailability)
                .where(UserWeeklyAvailability.user_id == user_id)
                .order_by(
                    UserWeeklyAvailability.weekday,
                    UserWeeklyAvailability.start_time,
                )
            )
        )
        .scalars()
        .all()
    )


async def replace_weekly_availability(
    db: AsyncSession,
    user_id: uuid.UUID,
    windows: list[tuple[int, time, time]],
) -> list[UserWeeklyAvailability]:
    """Replace the user's entire weekly availability set with *windows*.

    Each tuple is ``(weekday, start_time, end_time)``. Full-set replacement keeps
    the write idempotent and matches the PUT semantics of the endpoint.
    """
    existing = await get_weekly_availability(db, user_id)
    for row in existing:
        await db.delete(row)
    await db.flush()

    created: list[UserWeeklyAvailability] = []
    for weekday, start_time, end_time in windows:
        row = UserWeeklyAvailability(
            user_id=user_id,
            weekday=weekday,
            start_time=start_time,
            end_time=end_time,
        )
        db.add(row)
        created.append(row)
    await db.commit()
    return await get_weekly_availability(db, user_id)


async def list_absences(db: AsyncSession, user_id: uuid.UUID) -> list[UserAbsence]:
    return list(
        (
            await db.execute(
                select(UserAbsence)
                .where(UserAbsence.user_id == user_id)
                .order_by(UserAbsence.start_date)
            )
        )
        .scalars()
        .all()
    )


async def create_absence(
    db: AsyncSession,
    user_id: uuid.UUID,
    start_date: date,
    end_date: date,
    note: str | None,
) -> UserAbsence:
    row = UserAbsence(
        user_id=user_id,
        start_date=start_date,
        end_date=end_date,
        note=note,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def delete_absence(
    db: AsyncSession, user_id: uuid.UUID, absence_id: uuid.UUID
) -> bool:
    """Delete one of the caller's absences. Returns False if it does not exist."""
    row = await db.get(UserAbsence, absence_id)
    if row is None or row.user_id != user_id:
        return False
    await db.delete(row)
    await db.commit()
    return True
