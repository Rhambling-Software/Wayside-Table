"""A session's prep sheet (lane 6, #732, D38–D41).

Mounted under ``/api``. Everything here is the campaign's GMs', every one of
them, not only whoever wrote the sheet first (P7, "GMs only"):

* ``/sessions/{id}/prep…`` — the sheet lives under its session (P1), through
  ``get_session_for_gm`` (404 if the session is missing, 403 for anyone who is
  not one of its campaign's GMs);
* ``/campaigns/{id}/prep/later`` — For later (IS-352, P11), through
  ``require_gm``;
* ``/prep-items/{id}…`` — one item, sheet or For later, through the GM check
  of the item's campaign.

A save made on an older version is a 409 carrying the sheet as it now is
(``PrepConflictResponse``), so the page can offer "Keep mine" or "Use the
other window's". A request the sheet can't do as asked is a 422 saying why;
the plan with no model, or no queue, is a 503.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, get_session_for_gm, require_gm
from app.auth.limits import AI
from app.database import get_db
from app.models.prep_item import PrepItem
from app.models.session import Session
from app.models.user import User
from app.schemas.prep import (
    PlanShelfBody,
    PlanUseBody,
    PrepConflictResponse,
    PrepItemCreate,
    PrepItemMove,
    PrepItemOut,
    PrepSheetOut,
    PrepSheetUpdate,
    ShelveBody,
)
from app.services import prep_service, session_service

router = APIRouter(tags=["prep"])


def _refused(exc: prep_service.Refused) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
    )


def _not_here(what: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Wayside Table can't find that {what}. Check the link and try again.",
    )


# ── The sheet ────────────────────────────────────────────────────────────────


@router.get("/sessions/{session_id}/prep", response_model=PrepSheetOut)
async def get_prep_sheet(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The session's prep sheet. ``version`` 0 means nobody has saved it yet."""
    return await prep_service.sheet_view(db, session)


@router.patch(
    "/sessions/{session_id}/prep",
    response_model=PrepSheetOut,
    responses={status.HTTP_409_CONFLICT: {"model": PrepConflictResponse}},
)
async def update_prep_sheet(
    payload: PrepSheetUpdate,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
    user: User = Depends(get_current_user),
):
    """Autosave (D40): the fields sent, on the version the page loaded."""
    session_id = session.id
    try:
        await prep_service.update_sheet(db, session, payload, user.id)
    except prep_service.SheetChanged as exc:
        # A lost race rolled the request back; read the session afresh.
        session = await session_service.get_session(db, session_id)
        current = PrepSheetOut(**await prep_service.sheet_view(db, session))
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=PrepConflictResponse(detail=exc.detail, current=current).model_dump(
                mode="json"
            ),
        )
    return await prep_service.sheet_view(db, session)


# ── Insert into sheet, and Keep for later ────────────────────────────────────


@router.post(
    "/sessions/{session_id}/prep/items",
    response_model=PrepItemOut,
    status_code=status.HTTP_201_CREATED,
)
async def insert_prep_item(
    payload: PrepItemCreate,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
    user: User = Depends(get_current_user),
):
    """Insert into sheet: kept for good, in the kind's section (P10)."""
    try:
        item = await prep_service.insert_item(
            db, session.campaign_id, session.id, payload, user.id
        )
    except prep_service.Refused as exc:
        raise _refused(exc)
    return await prep_service.item_view(db, item)


@router.post(
    "/campaigns/{campaign_id}/prep/later",
    response_model=PrepItemOut,
    status_code=status.HTTP_201_CREATED,
)
async def keep_for_later(
    campaign_id: uuid.UUID,
    payload: PrepItemCreate,
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Keep for later (P11): kept for no session yet, on Planning."""
    try:
        item = await prep_service.insert_item(db, campaign_id, None, payload, user.id)
    except prep_service.Refused as exc:
        raise _refused(exc)
    return await prep_service.item_view(db, item)


@router.get("/campaigns/{campaign_id}/prep/later", response_model=list[PrepItemOut])
async def list_for_later(
    campaign_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """What is kept For later, oldest first."""
    return await prep_service.item_views(
        db, await prep_service.later_items(db, campaign_id)
    )


# ── One item ─────────────────────────────────────────────────────────────────


async def get_item_for_gm(
    item_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> PrepItem:
    """The item, if the caller is a GM of its campaign (404, then 403)."""
    item = await db.get(PrepItem, item_id)
    if item is None:
        raise _not_here("item")
    await require_gm(item.campaign_id, user, db)
    return item


def _live(item: PrepItem) -> PrepItem:
    if item.removed_at is not None:
        raise _not_here("item")
    return item


@router.delete("/prep-items/{item_id}", response_model=PrepItemOut)
async def remove_prep_item(
    item: PrepItem = Depends(get_item_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Remove, with an undo. A pinned item leaves this sheet only."""
    await prep_service.remove_item(db, item)
    return await prep_service.item_view(db, item)


@router.post("/prep-items/{item_id}/restore", response_model=PrepItemOut)
async def restore_prep_item(
    item: PrepItem = Depends(get_item_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Remove's undo."""
    await prep_service.restore_item(db, item)
    return await prep_service.item_view(db, item)


@router.patch("/prep-items/{item_id}", response_model=PrepItemOut)
async def move_prep_item(
    payload: PrepItemMove,
    item: PrepItem = Depends(get_item_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Move to a session's sheet, from For later."""
    target = await db.scalar(select(Session).where(Session.id == payload.session_id))
    if target is None or target.campaign_id != item.campaign_id:
        raise _not_here("session")
    try:
        await prep_service.move_item(db, _live(item), target)
    except prep_service.Refused as exc:
        raise _refused(exc)
    return await prep_service.item_view(db, item)


@router.post("/prep-items/{item_id}/pin", response_model=PrepItemOut)
async def pin_prep_item(
    item: PrepItem = Depends(get_item_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
    user: User = Depends(get_current_user),
):
    """Pin (or Pin again): it rides every later sheet; the shelves from where
    it reached one (P3)."""
    try:
        await prep_service.pin_item(db, _live(item), user.id)
    except prep_service.Refused as exc:
        raise _refused(exc)
    except prep_service.NotHere:
        raise _not_here("session")
    return await prep_service.item_view(db, item)


@router.post("/prep-items/{item_id}/unpin", response_model=PrepItemOut)
async def unpin_prep_item(
    item: PrepItem = Depends(get_item_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Unpin at the item's own sheet."""
    try:
        await prep_service.unpin_item(db, _live(item))
    except prep_service.Refused as exc:
        raise _refused(exc)
    except prep_service.NotHere:
        raise _not_here("session")
    return await prep_service.item_view(db, item)


@router.post("/prep-items/{item_id}/shelf", response_model=PrepItemOut)
async def shelve_prep_item(
    payload: ShelveBody,
    item: PrepItem = Depends(get_item_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
    user: User = Depends(get_current_user),
):
    """Add to shelf, in a scene: a pinned item's pin rides the shelves from
    here (P3)."""
    try:
        await prep_service.shelve_item(db, _live(item), payload.scene_id, user.id)
    except prep_service.Refused as exc:
        raise _refused(exc)
    except prep_service.NotHere:
        raise _not_here("session")
    return await prep_service.item_view(db, item)


# ── A carried pin, on a later sheet ──────────────────────────────────────────


@router.post(
    "/sessions/{session_id}/prep/pins/{pin_id}/unpin", response_model=PrepSheetOut
)
async def unpin_on_sheet(
    pin_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Unpin here: it stays on this sheet and the ones before it."""
    try:
        await prep_service.unpin_on_sheet(db, session, pin_id)
    except prep_service.NotHere:
        raise _not_here("pin")
    return await prep_service.sheet_view(db, session)


@router.post(
    "/sessions/{session_id}/prep/pins/{pin_id}/pin-again", response_model=PrepSheetOut
)
async def pin_again_on_sheet(
    pin_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Pin again, and Unpin's undo: the same pin, open-ended."""
    try:
        await prep_service.pin_again_on_sheet(db, session, pin_id)
    except prep_service.NotHere:
        raise _not_here("pin")
    return await prep_service.sheet_view(db, session)


@router.post(
    "/sessions/{session_id}/prep/pins/{pin_id}/shelf", response_model=PrepSheetOut
)
async def shelve_on_sheet(
    pin_id: uuid.UUID,
    payload: ShelveBody,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
    user: User = Depends(get_current_user),
):
    """Add to shelf on a carried block: the pin rides the shelves from here."""
    try:
        await prep_service.shelve_on_sheet(
            db, session, pin_id, payload.scene_id, user.id
        )
    except prep_service.NotHere:
        raise _not_here("pin")
    except prep_service.Refused as exc:
        raise _refused(exc)
    return await prep_service.sheet_view(db, session)


# ── The plan (D38) ───────────────────────────────────────────────────────────


@router.post(
    "/sessions/{session_id}/prep/plan",
    response_model=PrepSheetOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[AI],
)
async def draft_plan(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
    user: User = Depends(get_current_user),
):
    """Draft the plan (Redraft, Try again). The worker writes it into the
    sheet; poll the sheet (or the run) until ``plan_run.status`` is done."""
    try:
        await prep_service.draft_plan(db, session, user.id)
    except prep_service.PlanUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        )
    return await prep_service.sheet_view(db, session)


@router.post("/sessions/{session_id}/prep/plan/use", response_model=PrepSheetOut)
async def use_draft(
    payload: PlanUseBody,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Use this draft: an earlier finished draft of this sheet's plan."""
    try:
        await prep_service.use_draft(db, session, payload.result_id)
    except prep_service.Refused as exc:
        raise _refused(exc)
    return await prep_service.sheet_view(db, session)


@router.post("/sessions/{session_id}/prep/plan/shelf", response_model=PrepSheetOut)
async def plan_part_to_shelf(
    payload: PlanShelfBody,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
    user: User = Depends(get_current_user),
):
    """One scene, secret or NPC of the plan onto the shelf (IS-330)."""
    try:
        await prep_service.plan_part_to_shelf(
            db, session, payload.part, payload.index, payload.scene_id, user.id
        )
    except prep_service.Refused as exc:
        raise _refused(exc)
    return await prep_service.sheet_view(db, session)
