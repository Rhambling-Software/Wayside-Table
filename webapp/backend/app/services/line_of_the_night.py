"""The line of the night: the one highlight marked as the best of a session (#1191).

Two ways to choose it, set per campaign (``Campaign.line_of_the_night_mode``):

* ``gm``: the GM marks one approved highlight, moves it, or clears it.
* ``vote``: voting opens when the GM approves the summary and closes three
  days later (the GM can close it early). Every member votes once, GMs
  included, and may change the vote while it is open. Counts stay hidden until
  it closes. The most votes wins; a tie, or no votes at all, leaves the choice
  to the GM.

The choice itself is stored once, in ``Session.best_highlight_id``, so "one per
session" holds by construction and every surface that shows it reads that one
column. A closed vote's winner is written there by the sweep
(``close_line_of_the_night_votes``) or by the GM closing early; until the sweep
has run, :func:`effective_best_id` works the same winner out without writing, so
a GET (which never writes) shows the right answer straight away.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import Session
from app.models.session_highlight import LineOfTheNightVote, SessionHighlight

#: How long voting stays open after the GM approves the summary.
VOTE_WINDOW = timedelta(days=3)

# The states a session's line of the night can be in.
STATE_GM = "gm"  # the GM picks
STATE_WAITING = "waiting"  # the table votes, but the summary is not approved yet
STATE_OPEN = "open"  # voting is open
STATE_CLOSED = "closed"  # voting is over


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def closes_at(session: Session) -> datetime | None:
    """When voting ends on the clock: three days after the approval."""
    if session.content_approved_at is None:
        return None
    return _utc(session.content_approved_at) + VOTE_WINDOW


def state_of(campaign: Campaign, session: Session, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    if campaign.line_of_the_night_mode != "vote":
        return STATE_GM
    if session.content_approved_at is None:
        return STATE_WAITING
    if session.line_vote_closed_at is not None:
        if _utc(session.line_vote_closed_at) <= _utc(session.content_approved_at):
            # Closed at the moment of approval or before: the campaign was
            # switched to voting after this summary was approved, so the vote
            # never opened and the GM's pick stands.
            return STATE_GM
        return STATE_CLOSED
    end = closes_at(session)
    if end is not None and now >= end:
        return STATE_CLOSED
    return STATE_OPEN


async def tally(db: AsyncSession, session_id: uuid.UUID) -> dict[uuid.UUID, int]:
    """Votes per highlight, for the highlights that still exist and are approved."""
    rows = await db.execute(
        select(LineOfTheNightVote.highlight_id, func.count())
        .join(SessionHighlight, SessionHighlight.id == LineOfTheNightVote.highlight_id)
        .where(
            LineOfTheNightVote.session_id == session_id,
            SessionHighlight.approved.is_(True),
        )
        .group_by(LineOfTheNightVote.highlight_id)
    )
    return {hid: int(n) for hid, n in rows.all()}


def winner_of(counts: dict[uuid.UUID, int]) -> uuid.UUID | None:
    """The highlight with strictly the most votes; None for a tie or no votes."""
    if not counts:
        return None
    top = max(counts.values())
    leaders = [h for h, n in counts.items() if n == top]
    return leaders[0] if len(leaders) == 1 else None


async def effective_best_id(
    db: AsyncSession,
    campaign: Campaign,
    session: Session,
    now: datetime | None = None,
) -> uuid.UUID | None:
    """The line of the night as it stands, whoever may see it, without writing.

    The stored pick, or, once a vote has closed with nothing stored yet, the
    winner worked out from the votes.
    """
    if session.best_highlight_id is not None:
        return session.best_highlight_id
    if state_of(campaign, session, now) == STATE_CLOSED:
        return winner_of(await tally(db, session.id))
    return None


def hidden_while_voting(
    campaign: Campaign, session: Session, now: datetime | None = None
) -> bool:
    """True while a vote is yet to close: no winner is shown to anyone."""
    return state_of(campaign, session, now) in (STATE_WAITING, STATE_OPEN)


async def close_unopened_votes(db: AsyncSession, campaign_id: uuid.UUID) -> None:
    """Keep already-approved sessions out of a vote the campaign has just switched to.

    A session's mode is the one in force when its summary was approved. Stamping
    ``line_vote_closed_at`` with the approval time marks the vote as never
    opened (see :func:`state_of`), so the GM's pick stays and no vote shows.
    Votes already cast are never touched. Does not commit.
    """
    await db.execute(
        update(Session)
        .where(
            Session.campaign_id == campaign_id,
            Session.content_approved_at.is_not(None),
            Session.line_vote_closed_at.is_(None),
        )
        .values(line_vote_closed_at=Session.content_approved_at)
    )


async def finalise(
    db: AsyncSession,
    session: Session,
    *,
    closed_at: datetime,
) -> None:
    """Close the vote and write the winner. Idempotent.

    Stamps ``line_vote_closed_at`` if it is not set, and stores the winner when
    there is one and nothing is stored. A tie or no votes stores nothing: the
    GM picks. Does not commit.
    """
    if session.line_vote_closed_at is None:
        session.line_vote_closed_at = closed_at
    if session.best_highlight_id is None:
        winner = winner_of(await tally(db, session.id))
        if winner is not None:
            session.best_highlight_id = winner
