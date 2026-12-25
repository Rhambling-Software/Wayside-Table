"""Vote endpoints — submit, update, delete, and list votes for a session."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, get_session_for_member
from app.database import get_db
from app.limiter import limiter
from app.pagination import Pagination, pagination
from app.models.session import Session, SchedulingMode, SessionStatus
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.schemas.vote import VoteResponse, VoteSubmit
from app.services import vote_service

router = APIRouter()


# ── List all votes for a session ───────────────────────────────────────────────


@router.get("/sessions/{session_id}/votes", response_model=list[VoteResponse])
async def list_votes(
    response: Response,
    page: Pagination = Depends(pagination),
    session: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Return votes cast across all time slots of the session (paginated)."""
    total = await vote_service.count_session_votes(db, session.id)
    response.headers["X-Total-Count"] = str(total)
    return await vote_service.get_session_votes(
        db, session.id, limit=page.limit, offset=page.offset
    )


# ── Submit / update a vote ─────────────────────────────────────────────────────


@router.put(
    "/sessions/{session_id}/timeslots/{slot_id}/vote",
    response_model=VoteResponse,
)
@limiter.limit("60/minute")
async def submit_vote(
    request: Request,
    slot_id: uuid.UUID,
    body: VoteSubmit,
    session: Session = Depends(get_session_for_member),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Create or update the current user's vote for a specific time slot."""
    if session.scheduling_mode != SchedulingMode.vote:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Voting is only for vote-mode sessions.",
        )
    if session.status != SessionStatus.proposed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You can't vote on a session that isn't proposed.",
        )
    slot = await db.scalar(
        select(TimeSlot).where(
            TimeSlot.id == slot_id,
            TimeSlot.session_id == session.id,
        )
    )
    if slot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that time. Check the link and try again.",
        )
    vote = await vote_service.upsert_vote(db, slot, current_user.id, body.availability)
    # Committed before the notification is queued: the bot reads the tally
    # back from the API when it gets one (#851).
    await db.commit()

    # The same notification the Discord reaction path fires (#371). It used to
    # live inline here and nowhere else, which is why a vote cast in Discord
    # updated nothing while the identical vote cast here did.
    await vote_service.notify_vote_cast(
        db, session, voter_name=current_user.effective_display_name
    )

    return vote


# ── Remove a vote ──────────────────────────────────────────────────────────────


@router.delete(
    "/sessions/{session_id}/timeslots/{slot_id}/vote",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_vote(
    slot_id: uuid.UUID,
    session: Session = Depends(get_session_for_member),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Remove the current user's vote for a specific time slot."""
    slot = await db.scalar(
        select(TimeSlot).where(
            TimeSlot.id == slot_id,
            TimeSlot.session_id == session.id,
        )
    )
    if slot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that time. Check the link and try again.",
        )
    await vote_service.delete_vote(db, slot, current_user.id)
