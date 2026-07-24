"""Session Reference Shelf endpoints (#239) — per-session, GM-only.

Mounted under ``/api``; every route is scoped to a session and guarded by
``get_session_for_gm`` (404 if the session is missing, 403 if the caller is not
the campaign's GM).
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, get_session_for_gm
from app.database import get_db
from app.models.session import Session
from app.models.user import User
from app.schemas.shelf import (
    ShelfCardCreate,
    ShelfCardOut,
    ShelfCardUpdate,
    ShelfPromoteOut,
)
from app.services import shelf_service

router = APIRouter(tags=["shelf"])


@router.get("/sessions/{session_id}/shelf", response_model=list[ShelfCardOut])
async def list_shelf(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db),
):
    # Materializes any active carry-forward pins onto this session (#254).
    return await shelf_service.list_shelf(db, session)


@router.post(
    "/sessions/{session_id}/shelf",
    response_model=ShelfCardOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_shelf_card(
    payload: ShelfCardCreate,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        card = await shelf_service.add_card(db, session, payload, user.id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    return await shelf_service.card_view(db, card)


@router.patch("/sessions/{session_id}/shelf/{card_id}", response_model=ShelfCardOut)
async def update_shelf_card(
    card_id: uuid.UUID,
    payload: ShelfCardUpdate,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db),
):
    card = await shelf_service.update_card(db, session.id, card_id, payload)
    if card is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Shelf card not found"
        )
    return await shelf_service.card_view(db, card)


@router.post("/sessions/{session_id}/shelf/{card_id}/pin", response_model=ShelfCardOut)
async def pin_shelf_card(
    card_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Carry this card forward from this session onto every later session."""
    card = await shelf_service.pin_card(db, session, card_id, user.id)
    if card is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Shelf card not found"
        )
    return await shelf_service.card_view(db, card)


@router.post(
    "/sessions/{session_id}/shelf/{card_id}/unpin", response_model=ShelfCardOut
)
async def unpin_shelf_card(
    card_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db),
):
    """End carry-forward at this session; later sessions lose the card."""
    card = await shelf_service.unpin_card(db, session, card_id)
    if card is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Shelf card not found"
        )
    return await shelf_service.card_view(db, card)


@router.post(
    "/sessions/{session_id}/shelf/copy-from/{source_id}",
    response_model=list[ShelfCardOut],
)
async def copy_shelf_from(
    source_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Copy another session's cards onto this shelf (same campaign, one-off)."""
    try:
        return await shelf_service.copy_cards_from(db, session, source_id, user.id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )


@router.post(
    "/sessions/{session_id}/shelf/{card_id}/promote",
    response_model=ShelfPromoteOut,
)
async def promote_shelf_card(
    card_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Promote a card to a wiki entry via an AI-cleaned draft (#247)."""
    try:
        result = await shelf_service.promote_card(db, session, card_id, user.id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Shelf card not found"
        )
    return result


@router.delete(
    "/sessions/{session_id}/shelf/{card_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_shelf_card(
    card_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db),
):
    if not await shelf_service.delete_card(db, session.id, card_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Shelf card not found"
        )
