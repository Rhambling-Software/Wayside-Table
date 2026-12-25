"""The campaign-wide Planning page (lane 6, #732, PREP-4).

Mounted under ``/api``. Every route is the campaign's GMs', every one of them
(``require_gm``, P7):

* ``GET /campaigns/{id}/planning`` — the page in one read (``PlanningOut``);
* ``POST /campaigns/{id}/pins/{pin_id}/unpin`` — Unpin from Planning, which
  stops the pin at the last session played (P8(a)) and says where;
* ``POST /campaigns/{id}/pins/{pin_id}/pin-again`` — its Undo.

The arcs' reorder and restore sit with the other arc routes, in
``app.routers.campaigns``; For later's are in ``app.routers.prep``.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_gm
from app.database import get_db
from app.models.campaign import Campaign
from app.models.user import User
from app.schemas.planning import PinStoppedOut, PlanningOut, PlanningPinOut
from app.services import planning_service, shelf_service

router = APIRouter(tags=["planning"])


def _pin_not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Wayside Table can't find that pin. Check the link and try again.",
    )


@router.get("/campaigns/{campaign_id}/planning", response_model=PlanningOut)
async def get_planning(
    campaign_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Planning: the sessions ahead and their sheets, everything pinned, the
    scenes, the arcs, the open quests and For later. Reading it writes
    nothing."""
    campaign = await db.scalar(select(Campaign).where(Campaign.id == campaign_id))
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that campaign. Check the link and try again.",
        )
    return await planning_service.planning_view(db, campaign)


@router.post(
    "/campaigns/{campaign_id}/pins/{pin_id}/unpin", response_model=PinStoppedOut
)
async def unpin_from_planning(
    campaign_id: uuid.UUID,
    pin_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Unpin (P8(a)): it stops at the last session played or being played.
    ``stopped_at`` is that session, for the undo banner. A pin that has
    already ended keeps its end."""
    try:
        pin, stopped_at = await planning_service.stop_pin(db, campaign_id, pin_id)
    except planning_service.NotHere:
        raise _pin_not_found()
    return {
        "stopped_at": shelf_service._session_ref(stopped_at),
        "pin": await planning_service.pin_view(db, pin),
    }


@router.post(
    "/campaigns/{campaign_id}/pins/{pin_id}/pin-again", response_model=PlanningPinOut
)
async def pin_again_from_planning(
    campaign_id: uuid.UUID,
    pin_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Unpin's Undo: the same pin, carried forward again."""
    try:
        pin = await planning_service.pin_again(db, campaign_id, pin_id)
    except planning_service.NotHere:
        raise _pin_not_found()
    return await planning_service.pin_view(db, pin)
