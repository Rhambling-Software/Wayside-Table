"""Table rules & safety (CAMP-18, #121, lane 7).

Mounted under ``/api``. Everyone in a campaign reads its lines and veils; only
a GM changes them or works the queue. Anyone in the campaign — a GM included —
can send something to the queue, and **nothing of who sent it is kept**:

* the row has no user column (``app.models.safety``);
* :func:`send_to_the_gms` drops the user before anything else runs: it clears
  the log context's ``user_id``, and the service it calls is never given them;
* the ``safety_waiting`` notification is written with no ``actor_id``, to every
  GM (``safety_service.tell_the_gms``);
* its path is kept out of uvicorn's and slowapi's logs
  (``app.logging_config.UNLOGGED_PATHS``) and out of nginx's
  (``webapp/frontend/nginx.conf``);
* the response says only that it was sent — not even the row's id.

``test_safety_anonymity`` proves each of these.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_campaign_member, require_gm
from app.database import get_db
from app.limiter import limiter
from app.logging_config import user_id_ctx
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.safety import SAFETY_CONCERN
from app.models.user import User
from app.schemas.safety import (
    SafetyEntryCreate,
    SafetyEntryOut,
    SafetyEntryUpdate,
    SafetyOut,
    SafetySubmissionAccept,
    SafetySubmissionCreate,
    SafetySubmissionSent,
    SafetyWaitingCount,
)
from app.services import safety_service

router = APIRouter(tags=["safety"])

#: Generous enough for a table on one Wi-Fi network (they share an address),
#: tight enough that nobody floods the GMs' queue.
SUBMISSION_RATE = "30/hour"


async def _is_gm(db: AsyncSession, campaign_id: uuid.UUID, user: User) -> bool:
    role = await db.scalar(
        select(CampaignMember.role).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user.id,
        )
    )
    return role == MemberRole.gm


async def _entry_or_404(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    *,
    include_removed: bool = False,
):
    entry = await safety_service.get_entry(
        db, campaign_id, entry_id, include_removed=include_removed
    )
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that line or veil. Check the link and try again.",
        )
    return entry


async def _submission_or_404(
    db: AsyncSession, campaign_id: uuid.UUID, submission_id: uuid.UUID
):
    submission = await safety_service.get_submission(db, campaign_id, submission_id)
    if submission is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That's no longer waiting.",
        )
    return submission


# ── Reading ──────────────────────────────────────────────────────────────────


@router.get("/campaigns/{campaign_id}/safety", response_model=SafetyOut)
async def get_safety(
    campaign_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The lines and veils, for everyone in the campaign; the waiting queue as
    well for a GM (``null`` for a player)."""
    entries = [
        SafetyEntryOut.model_validate(e)
        for e in await safety_service.list_entries(db, campaign_id)
    ]
    gm = await _is_gm(db, campaign_id, user)
    return SafetyOut(
        lines=[e for e in entries if e.kind == "line"],
        veils=[e for e in entries if e.kind == "veil"],
        can_edit=gm,
        waiting=await safety_service.waiting(db, campaign_id) if gm else None,
    )


@router.get(
    "/campaigns/{campaign_id}/safety/waiting", response_model=SafetyWaitingCount
)
async def get_waiting_count(
    campaign_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """How many submissions are waiting, and nothing else: Table mode's quiet
    count on the GM's screen (T4(a)). A GM's only."""
    return SafetyWaitingCount(
        waiting=await safety_service.waiting_count(db, campaign_id)
    )


# ── The lists (a GM's) ───────────────────────────────────────────────────────


@router.post(
    "/campaigns/{campaign_id}/safety/entries",
    response_model=SafetyEntryOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_entry(
    campaign_id: uuid.UUID,
    payload: SafetyEntryCreate,
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Add a line or a veil, at the end of its list."""
    entry = await safety_service.add_entry(
        db,
        campaign_id,
        kind=payload.kind,
        text=payload.text,
        created_by=user.id,
        sort=payload.sort,
    )
    await db.commit()
    return entry


@router.patch(
    "/campaigns/{campaign_id}/safety/entries/{entry_id}",
    response_model=SafetyEntryOut,
)
async def update_entry(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    payload: SafetyEntryUpdate,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Reword an entry, move it to the other list, or reorder it. A removed
    entry is a 404: restore it first."""
    entry = await _entry_or_404(db, campaign_id, entry_id)
    entry = await safety_service.update_entry(
        db, entry, kind=payload.kind, text=payload.text, sort=payload.sort
    )
    await db.commit()
    return entry


@router.delete(
    "/campaigns/{campaign_id}/safety/entries/{entry_id}",
    response_model=SafetyEntryOut,
)
async def remove_entry(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Remove a line or veil. Returns it, with ``removed_at``, for the undo."""
    entry = await _entry_or_404(db, campaign_id, entry_id, include_removed=True)
    entry = await safety_service.remove_entry(db, entry)
    await db.commit()
    return entry


@router.post(
    "/campaigns/{campaign_id}/safety/entries/{entry_id}/restore",
    response_model=SafetyEntryOut,
)
async def restore_entry(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Undo a Remove: the entry comes back where it was in its list."""
    entry = await _entry_or_404(db, campaign_id, entry_id, include_removed=True)
    entry = await safety_service.restore_entry(db, entry)
    await db.commit()
    return entry


# ── The queue ────────────────────────────────────────────────────────────────


async def _anonymous_member(
    campaign_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
) -> None:
    """A member of the campaign, whose identity goes no further than this.

    Membership is checked, and then the person is dropped: the log context's
    ``user_id`` is cleared, so no log record written while the submission is
    handled can carry it, and the endpoint receives ``None`` rather than a
    user, so it has no one to pass on.
    """
    del user
    user_id_ctx.set("-")
    return None


@router.post(
    "/campaigns/{campaign_id}/safety/submissions",
    response_model=SafetySubmissionSent,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit(SUBMISSION_RATE)
async def send_to_the_gms(
    request: Request,
    campaign_id: uuid.UUID,
    payload: SafetySubmissionCreate,
    _anonymous: None = Depends(_anonymous_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Suggest a line or veil, say you're not sure about something, or flag a
    concern — anonymously. Any member, a GM included.

    ``session_id`` is only for a concern, and must be one of the campaign's
    sessions. The row is dated with a day, and the GMs' bell is told with no
    actor. The response is ``{"sent": true}`` and nothing else.
    """
    if payload.session_id is not None:
        if payload.kind != SAFETY_CONCERN:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Only a concern can be about a session.",
            )
        if not await safety_service.session_in_campaign(
            db, campaign_id, payload.session_id
        ):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Wayside Table can't find that session. Check the link and try again.",
            )
    campaign = await db.get(Campaign, campaign_id)
    await safety_service.submit(
        db,
        campaign,
        kind=payload.kind,
        text=payload.text,
        session_id=payload.session_id,
    )
    await db.commit()
    return SafetySubmissionSent()


@router.post(
    "/campaigns/{campaign_id}/safety/submissions/{submission_id}/accept",
    response_model=SafetyEntryOut,
    status_code=status.HTTP_201_CREATED,
)
async def accept_submission(
    campaign_id: uuid.UUID,
    submission_id: uuid.UUID,
    payload: SafetySubmissionAccept,
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Add a waiting submission as a line or a veil, in the GM's words, and
    take it off the queue — one transaction. Returns the new entry, which
    carries nothing of where it came from."""
    submission = await _submission_or_404(db, campaign_id, submission_id)
    try:
        entry = await safety_service.accept_submission(
            db, submission, kind=payload.kind, text=payload.text, accepted_by=user.id
        )
    except safety_service.EntryTooLong as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    await db.commit()
    return entry


@router.delete(
    "/campaigns/{campaign_id}/safety/submissions/{submission_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def dismiss_submission(
    campaign_id: uuid.UUID,
    submission_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Dismiss a waiting submission. It is deleted, with no undo: nothing of
    it is kept to undo from."""
    submission = await _submission_or_404(db, campaign_id, submission_id)
    await safety_service.dismiss_submission(db, submission)
    await db.commit()
