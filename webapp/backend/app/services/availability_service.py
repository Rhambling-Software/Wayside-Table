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
        if (
            window.weekday == weekday
            and window.start_time <= local_time <= window.end_time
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


async def evaluate_session_at_risk(
    db: AsyncSession,
    session: Session,
) -> tuple[bool, int, int | None]:
    """Assess a confirmed session against its campaign's quorum.

    ``likely_attendance`` = total campaign members − members who are either
    absent over the session's time OR cast an explicit ``no`` vote on the
    confirmed time slot (the union — a member counted once even if both apply).
    Weekly-window mismatches are deliberately NOT counted here; they are a softer
    signal used only by the availability grid.

    Returns ``(at_risk, likely_attendance, quorum)``. When the campaign has no
    quorum set, ``at_risk`` is always False.
    """
    campaign = await db.get(Campaign, session.campaign_id)
    quorum = campaign.quorum_min_players if campaign else None

    members = await _load_members(db, session.campaign_id)
    total = len(members)
    member_ids = {user.id for _, user in members}

    not_attending: set[uuid.UUID] = set()

    if session.confirmed_time is not None and member_ids:
        confirmed = _to_utc(session.confirmed_time)

        # ── Absences ──────────────────────────────────────────────────────────
        absences_by_user = await _load_absences(db, list(member_ids))
        for _, user in members:
            local_date = confirmed.astimezone(_zone(user.timezone)).date()
            if _is_absent(absences_by_user.get(user.id, []), local_date):
                not_attending.add(user.id)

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
                if user_id in member_ids:
                    not_attending.add(user_id)

    likely_attendance = total - len(not_attending)
    at_risk = quorum is not None and likely_attendance < quorum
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
