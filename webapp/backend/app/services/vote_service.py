"""Vote submission, update, and retrieval."""

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.timeslot import TimeSlot
from app.models.vote import Availability, Vote

logger = logging.getLogger(__name__)


def _enqueue_vote_notification(**kwargs) -> None:
    """Queue the vote-update notification, and never fail the vote over it.

    The broker is set to fail fast (``celery_app``: a two-second socket
    timeout, two quick retries) on the promise that every enqueue on a request
    path is non-fatal. This one was not: a broker slow to answer for three
    seconds turned a player's vote into a 500 and rolled it back, and the grid
    showed their earlier answer (the J2 journey met it on a loaded host, #732).
    The vote is the thing asked for; the Discord tally is a courtesy.
    """
    from app.tasks.reminder_tasks import send_vote_notification

    try:
        send_vote_notification.delay(**kwargs)
    except Exception as exc:
        logger.warning(
            "Vote notification not queued for session %s (%s); the vote stands",
            kwargs.get("session_id"),
            type(exc).__name__,
        )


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
    """Create or update a user's vote for a time slot. Commits.

    **Commits here, before the route answers.** ``get_db`` commits when the
    request's dependencies close, and FastAPI closes them *after* the response
    has been sent — so a voter's next press could reach the server before this
    one was committed, find no vote, insert one, and meet this one's row in
    the unique index: a 500, and the grid put the earlier answer back (J2 met
    it, #732). Committing first means "saved" is only said once it is, and the
    vote-update notification queued after it reads a vote that exists.
    """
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
    await db.commit()
    await db.refresh(vote)
    return vote


async def delete_vote(
    db: AsyncSession,
    slot: TimeSlot,
    user_id: uuid.UUID,
) -> None:
    """Remove a user's vote for a time slot if it exists. Commits, before the
    route answers, for the reason :func:`upsert_vote` gives."""
    result = await db.execute(
        select(Vote).where(
            Vote.time_slot_id == slot.id,
            Vote.user_id == user_id,
        )
    )
    vote = result.scalar_one_or_none()
    if vote:
        await db.delete(vote)
        await db.commit()


async def notify_vote_cast(
    db: AsyncSession,
    session,
    *,
    voter_name: str | None,
) -> None:
    """Fire the campaign's vote-update notification for one cast vote (#371).

    Lives here, and not inline in a router, because there were two ways to cast
    a vote and only one of them told anybody. A vote cast in the web app fired a
    "🗳️ Vote Update" embed into Discord; the identical vote cast by reacting to
    the poll in Discord fired nothing, so the channel's own tally silently went
    stale and the people watching it were the ones being misled. Both routes
    call this now, so the two cannot drift again.

    Best-effort by construction: it enqueues Celery work and returns. A campaign
    with notifications off, or with neither a webhook nor a guild, is a no-op.
    """
    from app.config import settings
    from app.models.campaign import Campaign, CampaignMember
    from app.models.timeslot import TimeSlot

    campaign = await db.get(Campaign, session.campaign_id)
    if campaign is None or not campaign.vote_notification_mode:
        return

    webhook_url = (
        campaign.discord_webhook_url or settings.default_discord_webhook_url or None
    )
    if not webhook_url and not campaign.guild_id:
        return

    mode = campaign.vote_notification_mode
    bot_kwargs = dict(
        session_id=str(session.id),
        campaign_id=str(campaign.id),
        guild_id=campaign.guild_id or "",
        notification_channel_id=campaign.notification_channel_id or "",
        bot_url=settings.questboard_bot_url,
        bot_key=settings.bot_api_key,
    )

    if mode == "each_vote":
        _enqueue_vote_notification(
            campaign_name=campaign.name,
            session_title=session.title or "Untitled Session",
            webhook_url=webhook_url,
            mode="each_vote",
            voter_name=voter_name,
            **bot_kwargs,
        )
        return

    if mode == "all_voted":
        voter_count = await db.scalar(
            select(func.count(Vote.user_id.distinct()))
            .join(TimeSlot, Vote.time_slot_id == TimeSlot.id)
            .where(TimeSlot.session_id == session.id)
        )
        member_count = await db.scalar(
            select(func.count()).where(
                CampaignMember.campaign_id == session.campaign_id
            )
        )
        if voter_count and member_count and voter_count >= member_count:
            _enqueue_vote_notification(
                campaign_name=campaign.name,
                session_title=session.title or "Untitled Session",
                webhook_url=webhook_url,
                mode="all_voted",
                **bot_kwargs,
            )
