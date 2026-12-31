"""A campaign's switch for AI features (#1857).

While it is off, nothing from the campaign goes to any AI: the two functions
that pick a campaign's model find none (``settings_service.ai_is_off``), and
``ai_use`` says why. This module is what turns it on and off.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import ai_gate
from app.models.campaign import Campaign
from app.models.notification import NotificationKind
from app.models.room_recording import RoomRecordingPart
from app.models.session import AudioProcessingStatus, Session

logger = logging.getLogger(__name__)

#: How long a microphone recording that has gone quiet still counts as running
#: (#1726): long enough for a lost connection to come back.
MIC_STILL_FED = timedelta(minutes=30)

STOPPED = "Processing stopped because AI features were turned off."


def fed_microphones(now: datetime):
    """The parts of room recordings that a microphone is still sending."""
    return (
        RoomRecordingPart.kind == "mic",
        RoomRecordingPart.closed_at.is_(None),
        RoomRecordingPart.created_at
        + func.make_interval(
            0, 0, 0, 0, 0, 0, func.coalesce(RoomRecordingPart.seconds_received, 0.0)
        )
        > now - MIC_STILL_FED,
    )


async def being_recorded(db: AsyncSession, campaign: Campaign) -> Session | None:
    """The campaign's session that is being recorded now, in the room or in
    Discord."""
    from app.services.bot_pubsub import get_cached_recording_status

    in_the_room = await db.scalar(
        select(Session)
        .join(RoomRecordingPart, RoomRecordingPart.session_id == Session.id)
        .where(
            Session.campaign_id == campaign.id,
            *fed_microphones(datetime.now(timezone.utc)),
        )
        .limit(1)
    )
    if in_the_room is not None or not campaign.guild_id:
        return in_the_room
    try:
        status = await get_cached_recording_status(campaign.guild_id) or {}
        session_id = uuid.UUID(status["session_id"]) if status.get("active") else None
    except Exception as exc:  # noqa: BLE001 - a test has no session, and Redis can be down
        logger.info("No recording status: %s", type(exc).__name__)
        return None
    session = await db.get(Session, session_id) if session_id else None
    # The server's one bot can be recording another campaign.
    return session if session and session.campaign_id == campaign.id else None


async def being_recorded_for(db: AsyncSession, owner_id: uuid.UUID) -> set[uuid.UUID]:
    """The sessions being recorded now in all of this owner's campaigns."""
    from app.services.bot_pubsub import cached_recording_sessions

    owned = Campaign.owner_id == owner_id
    found = set(
        await db.scalars(
            select(Session.id)
            .join(Campaign, Campaign.id == Session.campaign_id)
            .join(RoomRecordingPart, RoomRecordingPart.session_id == Session.id)
            .where(owned, *fed_microphones(datetime.now(timezone.utc)))
        )
    )
    guilds = set(
        await db.scalars(
            select(Campaign.guild_id).where(owned, Campaign.guild_id.is_not(None))
        )
    )
    try:
        in_discord = await cached_recording_sessions(guilds)
    except Exception as exc:  # noqa: BLE001 - Redis can be down
        logger.info("No recording statuses: %s", type(exc).__name__)
        return found
    if in_discord:
        # A server's one bot can be recording someone else's campaign.
        found |= set(
            await db.scalars(
                select(Session.id)
                .join(Campaign, Campaign.id == Session.campaign_id)
                .where(owned, Session.id.in_(in_discord))
            )
        )
    return found


async def turn(
    db: AsyncSession, campaign: Campaign, on: bool, *, actor_id: uuid.UUID
) -> None:
    """Turn AI features on or off, and tell the members. Commits. The caller has
    checked that nothing is being recorded."""
    from app.services import audit_service, notification_service, provider_slots

    # In one statement, so that two people pressing at once tell everyone once.
    changed = await db.scalar(
        update(Campaign)
        .where(Campaign.id == campaign.id, Campaign.ai_enabled.is_not(on))
        .values(ai_enabled=on)
        .returning(Campaign.id)
        .execution_options(synchronize_session=False)
    )
    if changed is None:
        await db.commit()  # it was so already
        return
    stopped = [] if on else await _stop_work(db, campaign.id)
    await notification_service.notify_campaign(
        db,
        kind=NotificationKind.ai_turned_on if on else NotificationKind.ai_turned_off,
        campaign_id=campaign.id,
        subject_type="membership",
        subject_id=actor_id,
        actor_id=actor_id,
    )
    await audit_service.log_event(
        db,
        event="campaign.ai.on" if on else "campaign.ai.off",
        description=f"AI features turned {'on' if on else 'off'}: {campaign.name}",
        actor_id=actor_id,
        target_type="campaign",
        target_id=str(campaign.id),
        campaign_id=campaign.id,
    )
    await db.commit()
    await ai_gate.mark(campaign.id, on)
    for session_id in stopped:
        try:
            await provider_slots.clear_session_wait(str(session_id))
        except Exception as exc:  # noqa: BLE001 - it expires by itself
            logger.warning("Could not clear a wait: %s", type(exc).__name__)


async def _stop_work(db: AsyncSession, campaign_id: uuid.UUID) -> list[uuid.UUID]:
    """Cancel what is waiting. Every job asks before it starts, one at work can
    send nothing more (``ai_gate``), and a recording's run saves nothing more
    (``recording_runs.check``).
    The recording stays, so a GM can process it once AI is on again."""
    stopped = await db.scalars(
        update(Session)
        .where(
            Session.campaign_id == campaign_id,
            Session.audio_processing_status == AudioProcessingStatus.processing,
        )
        .values(
            audio_processing_status=AudioProcessingStatus.failed,
            audio_processing_error=STOPPED,
            audio_processing_waiting=False,
        )
        .returning(Session.id)
        .execution_options(synchronize_session=False)
    )
    ids = list(stopped)
    from app.services.suggestion_run import LORE_GENERATION_IN_PROGRESS

    await db.execute(
        update(Session)
        .where(
            Session.campaign_id == campaign_id,
            Session.lore_generation_status.in_(LORE_GENERATION_IN_PROGRESS),
        )
        .values(lore_generation_status=None, lore_generation_error=None)
        .execution_options(synchronize_session=False)
    )
    return ids
