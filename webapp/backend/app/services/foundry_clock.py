"""Foundry's clock, read only (#1382, D387, D388).

Quest Board **never writes Foundry's clock.** The holder's module reports the
world's time (``game.time.worldTime``, seconds, in every world) and the date as
the world's own display writes it (pf2e's World Clock, or core's calendar when a
system or module configured one; null when neither can be read, never a guessed
date). This module:

* stores the report on the world (``foundry_worlds.world_time`` /
  ``.date_label``);
* keeps the world time when a session went in progress and when it completed
  (``foundry_session_clock``), from which the post-session review is offered the
  span Foundry's clock moved (D388);
* says which date a session page shows beside Quest Board's own (D387).

Nothing in here logs a date or a label: only counts.
"""

from __future__ import annotations

import logging
import math
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.foundry.text import clean_text
from app.models.foundry import FoundrySessionClock, FoundryWorld
from app.models.session import Session, SessionStatus

logger = logging.getLogger(__name__)

LABEL_MAX = 120
#: A clock that moved less than an hour is combat (6 s a round), not a span.
MIN_SPAN_SECONDS = 3600
HOUR = 3600
DAY = 86400
#: A world time far outside any calendar is a bad frame, not a date.
TIME_MAX = 10**13


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ── What the module reports ─────────────────────────────────────────────────


def validate_clock(data: Any) -> tuple[int, str | None] | None:
    """``(world_time, date_label)`` from a ``clock`` event, or None when the
    frame is not that shape. A label that is not text is None; a label is
    cleaned and cut. The time must be a whole number of seconds."""
    if not isinstance(data, dict):
        return None
    raw = data.get("world_time")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    if isinstance(raw, float) and not math.isfinite(raw):
        return None
    if abs(raw) > TIME_MAX:
        return None
    world_time = int(raw)
    label = data.get("date_label")
    cleaned = (
        clean_text(label).strip()[:LABEL_MAX] if isinstance(label, str) else ""
    ) or None
    return world_time, cleaned


async def _world(db: AsyncSession, campaign_id: uuid.UUID) -> FoundryWorld | None:
    return (
        await db.execute(
            select(FoundryWorld).where(FoundryWorld.campaign_id == campaign_id)
        )
    ).scalar_one_or_none()


async def _row(
    db: AsyncSession, session_id: uuid.UUID, campaign_id: uuid.UUID
) -> FoundrySessionClock:
    """The session's clock row, made if it is not there. Safe against two
    callers making it at once."""
    await db.execute(
        pg_insert(FoundrySessionClock)
        .values(session_id=session_id, campaign_id=campaign_id)
        .on_conflict_do_nothing(index_elements=[FoundrySessionClock.session_id])
    )
    return (
        await db.execute(
            select(FoundrySessionClock)
            .where(FoundrySessionClock.session_id == session_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def playing_session(db: AsyncSession, campaign_id: uuid.UUID) -> Session | None:
    from app.services import foundry_play

    return await foundry_play.playing_session(db, campaign_id)


async def store_report(
    db: AsyncSession,
    world: FoundryWorld,
    world_time: int,
    label: str | None,
    now: datetime,
) -> None:
    """Keep what the holder just reported. A session being played that has no
    start yet takes this as its start (the world was opened after it began).
    The caller commits."""
    world.world_time = world_time
    world.date_label = label
    world.clock_reported_at = now
    playing = await playing_session(db, world.campaign_id)
    if playing is not None:
        row = await _row(db, playing.id, world.campaign_id)
        if row.start_world_time is None:
            row.start_world_time = world_time


async def on_play_changed(db: AsyncSession, campaign_id: uuid.UUID) -> None:
    """A session of the campaign started or stopped being played. Records the
    world time the last report left: as the start of the session in progress,
    and as the end of one that has just stopped. Commits. Callers wrap it: it
    must never fail the session's own change."""
    world = await _world(db, campaign_id)
    if world is None or world.world_time is None:
        return
    playing = await playing_session(db, campaign_id)
    if playing is not None:
        row = await _row(db, playing.id, campaign_id)
        if row.start_world_time is None:
            row.start_world_time = world.world_time
    # A session that has a start, no end, and is no longer being played.
    ended = (
        (
            await db.execute(
                select(FoundrySessionClock)
                .join(Session, Session.id == FoundrySessionClock.session_id)
                .where(
                    FoundrySessionClock.campaign_id == campaign_id,
                    FoundrySessionClock.start_world_time.is_not(None),
                    FoundrySessionClock.end_world_time.is_(None),
                    Session.status != SessionStatus.in_progress,
                )
            )
        )
        .scalars()
        .all()
    )
    for row in ended:
        row.end_world_time = world.world_time
    await db.commit()


# ── The date beside Quest Board's own (D387) ────────────────────────────────


async def latest_played(db: AsyncSession, campaign_id: uuid.UUID) -> Session | None:
    """The session being played, else the one played most recently."""
    playing = await playing_session(db, campaign_id)
    if playing is not None:
        return playing
    return (
        (
            await db.execute(
                select(Session)
                .where(
                    Session.campaign_id == campaign_id,
                    Session.status == SessionStatus.completed,
                )
                .order_by(
                    func.coalesce(Session.started_at, Session.confirmed_time)
                    .desc()
                    .nulls_last(),
                    Session.id,
                )
                .limit(1)
            )
        )
        .scalars()
        .first()
    )


async def date_label_for(db: AsyncSession, session: Session) -> str | None:
    """The campaign's latest Foundry date, for the one session it belongs on:
    the session being played, or the last one played. None everywhere else, with
    no world paired, and when the world has no date to read."""
    world = await _world(db, session.campaign_id)
    if world is None or not world.date_label:
        return None
    latest = await latest_played(db, session.campaign_id)
    if latest is None or latest.id != session.id:
        return None
    return world.date_label


# ── The span the review offers (D388) ───────────────────────────────────────


def round_span(seconds: int) -> tuple[int, str] | None:
    """Foundry's movement as the review says it: whole hours under a day, else
    whole days. None under an hour (combat adds 6 s a round). 23.6 hours is a
    day, not "24 hours"."""
    if seconds < MIN_SPAN_SECONDS:
        return None
    if seconds < DAY:
        hours = (seconds + HOUR // 2) // HOUR
        if hours >= 24:
            return 1, "days"
        return int(hours), "hours"
    return int((seconds + DAY // 2) // DAY), "days"


def _seconds(amount: int | None, unit: str | None) -> int | None:
    if not amount or unit not in ("hours", "days"):
        return None
    return amount * (HOUR if unit == "hours" else DAY)


async def span_offer(db: AsyncSession, session: Session) -> dict | None:
    """What Foundry's clock did during this finished session, when it is worth
    offering: ``{"amount", "unit"}``. None with no world, no start or end, under
    an hour of movement, a clock that went backwards, a span the session
    already says, or a "Keep" on it."""
    if session.status != SessionStatus.completed:
        return None
    if await _world(db, session.campaign_id) is None:
        return None
    row = (
        await db.execute(
            select(FoundrySessionClock).where(
                FoundrySessionClock.session_id == session.id
            )
        )
    ).scalar_one_or_none()
    if (
        row is None
        or row.start_world_time is None
        or row.end_world_time is None
        or row.span_dismissed_at is not None
    ):
        return None
    span = round_span(row.end_world_time - row.start_world_time)
    if span is None:
        return None
    amount, unit = span
    if session.world_start and _seconds(
        session.world_span_amount, session.world_span_unit
    ) == _seconds(amount, unit):
        return None
    return {"amount": amount, "unit": unit}


async def dismiss_span(db: AsyncSession, session: Session) -> None:
    """The GM's "Keep": the offer is not made again for this session. Commits."""
    row = await _row(db, session.id, session.campaign_id)
    if row.span_dismissed_at is None:
        row.span_dismissed_at = _utcnow()
    await db.commit()


async def fill_session_response(
    db: AsyncSession, response: Any, session: Session, *, is_gm: bool
) -> None:
    """The Foundry fields of a ``SessionResponse``: the date for every member,
    the span offer for a GM only."""
    response.foundry_date = await date_label_for(db, session)
    if is_gm:
        response.foundry_span = await span_offer(db, session)


async def mark_recap_queued(
    db: AsyncSession, session_id: uuid.UUID, campaign_id: uuid.UUID, now: datetime
) -> bool:
    """Claim "Previously on..." for this session: True for the one caller that
    sets the stamp, False for every later one (a reconnect, a second worker).
    The caller commits."""
    await _row(db, session_id, campaign_id)
    claimed = await db.execute(
        update(FoundrySessionClock)
        .where(
            FoundrySessionClock.session_id == session_id,
            FoundrySessionClock.recap_queued_at.is_(None),
        )
        .values(recap_queued_at=now)
        .returning(FoundrySessionClock.session_id)
        .execution_options(synchronize_session=False)
    )
    return claimed.first() is not None
