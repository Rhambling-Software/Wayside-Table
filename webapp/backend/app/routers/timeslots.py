"""Time slot API routes, all scoped under /api/sessions/{session_id}/timeslots.

Adding or removing a single slot on an open vote is now something a GM does
(#371) — before, the only way to change a live slate was "Reopen for voting",
which replaced it wholesale and threw away every vote already cast. That makes
the Discord side of the same poll a live concern: its message lists the old
options and its reaction→slot mapping is positional, so a slate edit that did
not reach Discord would leave 🇧 pointing at whatever now sits second. Both
endpoints therefore publish ``session_slate_changed``, and the bot rebuilds the
poll message, its reactions and its mapping from the current slate.
"""

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_session_for_gm, get_session_for_member
from app.database import get_db
from app.models.campaign import Campaign
from app.models.session import Session
from app.schemas.session import TimeSlotCreate, TimeSlotResponse
from app.services import session_service

logger = logging.getLogger(__name__)

router = APIRouter()


async def _announce_slate_change(db: AsyncSession, session: Session) -> None:
    """Tell the bot the slate moved, so the Discord poll can catch up (#371).

    Best-effort and never raised: the slot change itself is committed, and a
    Redis hiccup must not turn a successful edit into a 500. A campaign with no
    guild has no poll to update, so it is skipped rather than published into
    nothing.
    """
    campaign = await db.get(Campaign, session.campaign_id)
    if campaign is None or not campaign.guild_id:
        return

    from app.services.bot_pubsub import publish_bot_event_async, session_url_extra

    try:
        await publish_bot_event_async(
            {
                "event_type": "session_slate_changed",
                "session_id": str(session.id),
                "campaign_id": str(campaign.id),
                "guild_id": campaign.guild_id,
                "channel_id": campaign.notification_channel_id or "",
                "extra": {
                    "title": session.title or "Untitled Session",
                    "campaign_name": campaign.name,
                    **session_url_extra(session.id),
                },
            }
        )
    except Exception as exc:
        logger.warning(
            "Could not announce a slate change for session %s: %s", session.id, exc
        )


@router.get(
    "/sessions/{session_id}/timeslots",
    response_model=list[TimeSlotResponse],
)
async def list_timeslots(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db),
) -> list[TimeSlotResponse]:
    """List time slots for a session (members only)."""
    full = await session_service.get_session_with_slots(db, session_id)
    return full.time_slots if full else []  # type: ignore[return-value]


@router.post(
    "/sessions/{session_id}/timeslots",
    response_model=TimeSlotResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_timeslot(
    session_id: uuid.UUID,
    data: TimeSlotCreate,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db),
) -> TimeSlotResponse:
    """Add a time slot to a vote-mode session (GM only, max 5 total)."""
    try:
        slot = await session_service.add_timeslot(db, session, data.proposed_time)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    await _announce_slate_change(db, session)
    return slot


@router.delete(
    "/sessions/{session_id}/timeslots/{slot_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_timeslot(
    session_id: uuid.UUID,
    slot_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Remove a time slot (GM only; session must still be proposed)."""
    try:
        await session_service.remove_timeslot(db, session, slot_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    await _announce_slate_change(db, session)
