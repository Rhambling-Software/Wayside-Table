"""Vote submission, update, and retrieval."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.timeslot import TimeSlot
from app.models.vote import Availability, Vote


async def get_session_votes(
    db: AsyncSession,
    session_id: uuid.UUID,
    limit: int | None = None,
    offset: int = 0,
) -> list[Vote]:
    """Return votes across every time slot of a session.

    When *limit* is given the query is paginated; ``Vote.id`` is a stable
    tiebreaker so pages never overlap or shuffle.
    """
    query = (
        select(Vote)
        .join(TimeSlot, Vote.time_slot_id == TimeSlot.id)
        .where(TimeSlot.session_id == session_id)
        .order_by(Vote.updated_at, Vote.id)
    )
    if limit is not None:
        query = query.limit(limit).offset(offset)
    result = await db.execute(query)
    return list(result.scalars())


async def count_session_votes(db: AsyncSession, session_id: uuid.UUID) -> int:
    """Return the total number of votes cast across a session's time slots."""
    return int(
        await db.scalar(
            select(func.count())
            .select_from(Vote)
            .join(TimeSlot, Vote.time_slot_id == TimeSlot.id)
            .where(TimeSlot.session_id == session_id)
        )
        or 0
    )


async def upsert_vote(
    db: AsyncSession,
    slot: TimeSlot,
    user_id: uuid.UUID,
    availability: Availability,
) -> Vote:
    """Create or update a user's vote for a time slot."""
    result = await db.execute(
        select(Vote).where(
            Vote.time_slot_id == slot.id,
            Vote.user_id == user_id,
        )
    )
    vote = result.scalar_one_or_none()
    if vote:
        vote.availability = availability
        vote.updated_at = datetime.now(timezone.utc)
    else:
        vote = Vote(
            time_slot_id=slot.id,
            user_id=user_id,
            availability=availability,
        )
        db.add(vote)
    await db.flush()
    await db.refresh(vote)
    return vote


async def delete_vote(
    db: AsyncSession,
    slot: TimeSlot,
    user_id: uuid.UUID,
) -> None:
    """Remove a user's vote for a time slot if it exists."""
    result = await db.execute(
        select(Vote).where(
            Vote.time_slot_id == slot.id,
            Vote.user_id == user_id,
        )
    )
    vote = result.scalar_one_or_none()
    if vote:
        await db.delete(vote)
        await db.flush()
