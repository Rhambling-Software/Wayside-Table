"""Session Reference Shelf endpoints (#239).

Mounted under ``/api``; every route is scoped to a session. The shelf itself is
GM-only, guarded by ``get_session_for_gm`` (404 if the session is missing, 403
if the caller is not the campaign's GM).

Two routes are exceptions, both open to any campaign member via
``get_session_for_member``: ``GET /sessions/{id}/revealed`` (#245) — the
players' surface, showing only what the GM has explicitly revealed — and
``GET /sessions/{id}/shelf/cold-open`` (#388), the "previously on" recap, which
returns a narrowed payload to a non-GM.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import (
    get_current_user,
    get_session_for_gm,
    get_session_for_member,
)
from app.database import get_db
from app.models.campaign import CampaignMember, MemberRole
from app.models.session import Session
from app.models.user import User
from app.schemas.shelf import (
    ColdOpenOut,
    ShelfCardConflict,
    ShelfCardCreate,
    ShelfCardOut,
    ShelfCardUpdate,
    ShelfPromoteBlocked,
    ShelfPromoteOut,
    ShelfRevealCreate,
    ShelfRevealOut,
)
from app.schemas.sheets import ResourcesIn
from app.services import shelf_service
from app.services.audience_service import load_roster

router = APIRouter(tags=["shelf"])


@router.get("/sessions/{session_id}/shelf", response_model=list[ShelfCardOut])
async def list_shelf(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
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
    db: AsyncSession = Depends(get_db, scope="function"),
    user: User = Depends(get_current_user),
):
    try:
        card = await shelf_service.add_card(db, session, payload, user.id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    return await shelf_service.card_view(db, card)


@router.patch(
    "/sessions/{session_id}/shelf/{card_id}",
    response_model=ShelfCardOut,
    responses={status.HTTP_409_CONFLICT: {"model": ShelfCardConflict}},
)
async def update_shelf_card(
    card_id: uuid.UUID,
    payload: ShelfCardUpdate,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
    user: User = Depends(get_current_user),
):
    try:
        card = await shelf_service.update_card(db, session, card_id, payload, user.id)
    except shelf_service.NotesChanged as exc:
        now = ShelfCardOut.model_validate(await shelf_service.card_view(db, exc.card))
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=ShelfCardConflict(detail=str(exc), card=now).model_dump(
                mode="json"
            ),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    if card is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that shelf card. Check the link and try again.",
        )
    return await shelf_service.card_view(db, card)


@router.post("/sessions/{session_id}/shelf/{card_id}/pin", response_model=ShelfCardOut)
async def pin_shelf_card(
    card_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
    user: User = Depends(get_current_user),
):
    """Carry this card forward from this session onto every later session."""
    card = await shelf_service.pin_card(db, session, card_id, user.id)
    if card is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that shelf card. Check the link and try again.",
        )
    return await shelf_service.card_view(db, card)


@router.post(
    "/sessions/{session_id}/shelf/{card_id}/unpin", response_model=ShelfCardOut
)
async def unpin_shelf_card(
    card_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """End carry-forward at this session; later sessions lose the card."""
    card = await shelf_service.unpin_card(db, session, card_id)
    if card is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that shelf card. Check the link and try again.",
        )
    return await shelf_service.card_view(db, card)


@router.post(
    "/sessions/{session_id}/shelf/copy-from/{source_id}",
    response_model=list[ShelfCardOut],
)
async def copy_shelf_from(
    source_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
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
    responses={
        status.HTTP_422_UNPROCESSABLE_ENTITY: {"model": ShelfPromoteBlocked},
    },
)
async def promote_shelf_card(
    card_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
    user: User = Depends(get_current_user),
):
    """Promote a card to a wiki entry via an AI-cleaned draft (#247)."""
    try:
        result = await shelf_service.promote_card(db, session, card_id, user.id)
    except shelf_service.PromoteBlocked as exc:
        # The entry the refusal is about rides along (lane 5), so the sweep
        # can say "Open it" rather than only "no".
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=ShelfPromoteBlocked(
                detail=str(exc), entry_id=exc.entry_id
            ).model_dump(mode="json"),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that shelf card. Check the link and try again.",
        )
    return result


@router.get("/sessions/{session_id}/shelf/cold-open", response_model=ColdOpenOut)
async def shelf_cold_open(
    session: Session = Depends(get_session_for_member),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Recap, open loops, and carried-card count for starting this session warm.

    Member-readable (#388): "previously on" is as much the players' as the
    GM's, and it was reachable only from the GM's shelf. What a non-GM gets is
    a narrowing of the same query — see ``shelf_service.cold_open`` — not a
    second endpoint, so the two can never drift apart.
    """
    role = await db.scalar(
        select(CampaignMember.role).where(
            CampaignMember.campaign_id == session.campaign_id,
            CampaignMember.user_id == user.id,
        )
    )
    return await shelf_service.cold_open(
        db, session, gm_view=role == MemberRole.gm, user_id=user.id
    )


# ── Reveal to table (#245) ───────────────────────────────────────────────────
#
# Revealing is GM-only, but *reading* the reveals is open to every campaign
# member — that endpoint is the players' surface, so it uses
# `get_session_for_member` rather than `get_session_for_gm`.


@router.post(
    "/sessions/{session_id}/shelf/{card_id}/reveal",
    response_model=ShelfRevealOut,
    status_code=status.HTTP_201_CREATED,
)
async def reveal_shelf_card(
    card_id: uuid.UUID,
    payload: ShelfRevealCreate,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
    user: User = Depends(get_current_user),
):
    """Show a card's player-safe layer to the table on the given surfaces."""
    from app.services.table_screen_service import ScreenError

    try:
        reveal = await shelf_service.reveal_card(db, session, card_id, payload, user.id)
    except ScreenError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    except shelf_service.RevealNotSent as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    if reveal is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that shelf card. Check the link and try again.",
        )
    return reveal


@router.post("/sessions/{session_id}/shelf/{card_id}/resources")
async def change_card_resources(
    card_id: uuid.UUID,
    payload: ResourcesIn,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """A rules card's own hit points and conditions (D207; lane 11 route
    #19): the ops of a sheet's hot half (``hp``, ``conditions.<slug>``)."""
    try:
        out = await shelf_service.apply_card_resources(
            db, session, card_id, [op.model_dump() for op in payload.ops]
        )
    except shelf_service.CardResourcesError as exc:
        content: dict = {"detail": exc.detail}
        if exc.errors:
            content["errors"] = exc.errors
        return JSONResponse(status_code=422, content=content)
    if out is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that shelf card. Check the link and try again.",
        )
    return out


@router.get("/sessions/{session_id}/revealed", response_model=list[ShelfRevealOut])
async def list_session_reveals(
    session: Session = Depends(get_session_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
    user: User = Depends(get_current_user),
):
    """What the GM has shown this session, newest first. Members only; a
    handout shown to some of the table is listed only for them (and the
    GMs)."""
    roster = await load_roster(db, session.campaign_id)
    return await shelf_service.list_reveals(
        db, session.id, viewer=roster.viewer(user.id)
    )


@router.post(
    "/sessions/{session_id}/revealed/{reveal_id}/revoke",
    response_model=ShelfRevealOut,
)
async def revoke_session_reveal(
    reveal_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
    user: User = Depends(get_current_user),
):
    """Take a reveal back down; the row stays as history of it having been shown.

    O10: the bot deletes its own Discord post too, and the campaign's other
    GMs are told.
    """
    reveal = await shelf_service.revoke_reveal(
        db, session, reveal_id, revoked_by=user.id
    )
    if reveal is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that reveal. Check the link and try again.",
        )
    return reveal


@router.delete(
    "/sessions/{session_id}/shelf/{card_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_shelf_card(
    card_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Take a card off the shelf (D12); ``…/restore`` is the undo.

    The card is kept, and a carried card stays off this shelf: its pin no
    longer puts it back on the next read. Removing it again is a no-op.
    """
    if not await shelf_service.delete_card(db, session.id, card_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that shelf card. Check the link and try again.",
        )


@router.post(
    "/sessions/{session_id}/shelf/{card_id}/restore", response_model=ShelfCardOut
)
async def restore_shelf_card(
    card_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Undo taking a card off the shelf: it is back as it was, with its place,
    notes, scene, player text and pin. A card on the shelf is returned as is."""
    card = await shelf_service.restore_card(db, session.id, card_id)
    if card is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that shelf card. Check the link and try again.",
        )
    return await shelf_service.card_view(db, card)
