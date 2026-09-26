"""Vote submission, update, and retrieval."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.enqueue import enqueue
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
    """Create or update a user's vote for a time slot.

    One statement rather than read-then-write: two quick votes for the same
    slot and user used to race past a plain SELECT-then-INSERT, and the loser
    hit ``uq_votes_slot_user`` as a real ``IntegrityError`` — a 500 at the
    router (#844). ``INSERT ... ON CONFLICT DO UPDATE`` on that same
    constraint makes the write atomic instead, so the second writer updates
    the row the first just created rather than colliding with it.
    """
    now = datetime.now(timezone.utc)
    stmt = (
        pg_insert(Vote)
        .values(
            time_slot_id=slot.id,
            user_id=user_id,
            availability=availability,
            updated_at=now,
        )
        .on_conflict_do_update(
            constraint="uq_votes_slot_user",
            set_={"availability": availability, "updated_at": now},
        )
        .returning(Vote.id)
    )
    vote_id = (await db.execute(stmt)).scalar_one()
    result = await db.execute(
        select(Vote).where(Vote.id == vote_id).execution_options(populate_existing=True)
    )
    return result.scalar_one()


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

    # No instance-wide fallback (D67): a campaign with no webhook of its own
    # gets no post from this path.
    webhook_url = campaign.discord_webhook_url or None
    if not webhook_url and not campaign.guild_id:
        return

    from app.tasks.reminder_tasks import send_vote_notification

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
        await enqueue(
            send_vote_notification,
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
            await enqueue(
                send_vote_notification,
                campaign_name=campaign.name,
                session_title=session.title or "Untitled Session",
                webhook_url=webhook_url,
                mode="all_voted",
                **bot_kwargs,
            )
