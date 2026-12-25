"""Vote submission, update, and retrieval."""

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import and_, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.enqueue import enqueue
from app.models.session import Session
from app.models.timeslot import TimeSlot
from app.models.vote import Availability, Vote
from app.services.session_label import display_title

logger = logging.getLogger(__name__)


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


async def get_user_votes_for_session(
    db: AsyncSession, session_id: uuid.UUID, user_id: uuid.UUID
) -> dict[str, str]:
    """This voter's answer for every time slot of a session, by slot id.

    The bot's vote reply carries this back (EX-024) so an acknowledgement can
    name every time that currently works for the voter, not only the one
    reaction that just changed — an earlier "yes" elsewhere still counts.
    """
    rows = await db.execute(
        select(Vote.time_slot_id, Vote.availability)
        .join(TimeSlot, Vote.time_slot_id == TimeSlot.id)
        .where(TimeSlot.session_id == session_id, Vote.user_id == user_id)
    )
    return {str(slot_id): availability.value for slot_id, availability in rows.all()}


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


async def _enqueue_vote_notification(task, **kwargs) -> None:
    """Queue the vote-update notification, and never fail the vote over it.

    The broker is set to fail fast (``celery_app``: two-second socket
    timeouts, two quick retries) on the promise that every request-path
    enqueue is non-fatal. This one was not: a broker slow for a few seconds
    turned a player's vote into a 500 and rolled it back, and the grid put
    their earlier answer back (lane 6's J2 met it on a loaded host, #732,
    #851). The vote is the thing asked for; the Discord tally is a courtesy.
    """
    try:
        await enqueue(task, **kwargs)
    except Exception as exc:
        logger.warning(
            "Vote notification not queued for session %s (%s: %s); the vote stands",
            kwargs.get("session_id"),
            type(exc).__name__,
            exc,
        )


async def _first_time_all_voted(db: AsyncSession, session_id: uuid.UUID) -> bool:
    """Whether this vote's "everyone has voted" is still to be sent, and mark it
    sent. One ``UPDATE``, so two last votes at once send it once. Commits."""
    marked = await db.scalar(
        update(Session)
        .where(Session.id == session_id, Session.all_voted_notified_at.is_(None))
        # Not an edit of the session.
        .values(
            all_voted_notified_at=datetime.now(timezone.utc),
            updated_at=Session.updated_at,
        )
        .returning(Session.id)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    return marked is not None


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

    Best-effort: it enqueues Celery work and returns, and a notification that
    cannot be queued is logged rather than raised, so it never costs the vote
    (#851). A campaign with notifications off, or with neither a webhook nor a
    guild, is a no-op.

    Callers commit the vote *before* calling this. The bot answers a
    ``vote_update`` by reading the tally back from the API, so a notification
    queued ahead of the commit could be answered with a tally that does not
    have this vote in it yet.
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

    from app.tasks.announcement_tasks import send_vote_notification

    mode = campaign.vote_notification_mode
    bot_kwargs = dict(
        session_id=str(session.id),
        campaign_id=str(campaign.id),
        guild_id=campaign.guild_id or "",
        notification_channel_id=campaign.notification_channel_id or "",
        bot_url=settings.questboard_bot_url,
        bot_key=settings.bot_api_key,
    )
    # "Votes so far · Session 14" (lane 10, EX-037). Only on the bot's path:
    # the webhook fallback takes no extras.
    if campaign.guild_id:
        from app.services.bot_post_facts import session_facts

        bot_kwargs["post_extra"] = session_facts(session, campaign)

    if mode == "each_vote":
        await _enqueue_vote_notification(
            send_vote_notification,
            campaign_name=campaign.name,
            session_title=display_title(session),
            webhook_url=webhook_url,
            mode="each_vote",
            voter_name=voter_name,
            **bot_kwargs,
        )
        return

    if mode == "all_voted":
        # People still in the campaign only: a former member's old vote stood
        # in for a player who hadn't voted yet (#1643).
        voter_count = await db.scalar(
            select(func.count(Vote.user_id.distinct()))
            .join(TimeSlot, Vote.time_slot_id == TimeSlot.id)
            .join(
                CampaignMember,
                and_(
                    CampaignMember.user_id == Vote.user_id,
                    CampaignMember.campaign_id == session.campaign_id,
                ),
            )
            .where(TimeSlot.session_id == session.id)
        )
        member_count = await db.scalar(
            select(func.count()).where(
                CampaignMember.campaign_id == session.campaign_id
            )
        )
        if (
            voter_count
            and member_count
            and voter_count >= member_count
            and await _first_time_all_voted(db, session.id)
        ):
            await _enqueue_vote_notification(
                send_vote_notification,
                campaign_name=campaign.name,
                session_title=display_title(session),
                webhook_url=webhook_url,
                mode="all_voted",
                **bot_kwargs,
            )
