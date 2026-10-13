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

from app.auth.dependencies import (
    get_current_user,
    get_session_for_gm,
    get_session_for_member,
)
from app.database import get_db
from app.models.campaign import Campaign
from app.models.session import Session
from app.models.user import User
from app.schemas.session import TimeSlotCreate, TimeSlotResponse
from app.services import session_service
from app.services.session_label import display_title

logger = logging.getLogger(__name__)

router = APIRouter()


async def _announce_slate_change(
    db: AsyncSession,
    session: Session,
    *,
    change: str | None = None,
    added_slot_id: uuid.UUID | None = None,
    by: User | None = None,
) -> None:
    """Tell the table the slate moved (#371, #655).

    Since lane 10 the event also says *what* moved — ``change`` ("added" or
    "removed"), the added slot's id and who added it — so the bot can post "A
    time was added · Session 14" beside the rebuilt poll (EX-020). All
    additive: an older bot just rebuilds the poll, as before.

    Two announcements, and only the first of them is about Discord. The in-app
    row goes to the members who have **not** voted yet: somebody who already
    voted is told nothing by "a vote opened", and somebody who has not is being
    told the options they were going to look at have changed. People who have
    voted keep their votes; #371's whole point was not throwing them away.

    Best-effort and never raised: the slot change itself is committed, and a
    Redis hiccup must not turn a successful edit into a 500. A campaign with no
    guild has no poll to update, so that half is skipped rather than published
    into nothing — but the in-app row is written either way, which is the gap
    it exists to close.
    """
    from app.models.notification import NotificationKind
    from app.services import notification_service

    await notification_service.notify_campaign(
        db,
        kind=NotificationKind.vote_opened,
        campaign_id=session.campaign_id,
        subject_type="session",
        subject_id=session.id,
        recipients=await notification_service.members_yet_to_vote(
            db, session.id, session.campaign_id
        ),
    )
    # The slot change is already committed by the service above, so this is a
    # transaction of its own rather than a rider on one.
    await db.commit()

    campaign = await db.get(Campaign, session.campaign_id)
    if campaign is None or not campaign.guild_id:
        return

    from app.services.bot_post_facts import display_name, session_facts
    from app.services.bot_pubsub import publish_bot_event_async, session_url_extra

    what: dict = {}
    if change:
        what["change"] = change
    if added_slot_id is not None:
        what["added_slot_id"] = str(added_slot_id)
    if display_name(by):
        what["added_by" if change == "added" else "changed_by"] = display_name(by)

    try:
        await publish_bot_event_async(
            {
                "event_type": "session_slate_changed",
                "session_id": str(session.id),
                "campaign_id": str(campaign.id),
                "guild_id": campaign.guild_id,
                "channel_id": campaign.notification_channel_id or "",
                "extra": {
                    **session_facts(session, campaign),
                    **what,
                    "title": display_title(session),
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
    db: AsyncSession = Depends(get_db, scope="function"),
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
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> TimeSlotResponse:
    """Add a time slot to a vote-mode session (GM only, max 5 total)."""
    try:
        slot = await session_service.add_timeslot(db, session, data.proposed_time)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    slot_id = slot.id
    await _announce_slate_change(
        db, session, change="added", added_slot_id=slot_id, by=current_user
    )
    return slot


@router.delete(
    "/sessions/{session_id}/timeslots/{slot_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_timeslot(
    session_id: uuid.UUID,
    slot_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Remove a time slot (GM only; session must still be proposed)."""
    try:
        await session_service.remove_timeslot(db, session, slot_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    await _announce_slate_change(db, session, change="removed")
