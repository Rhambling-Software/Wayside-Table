"""A session's prep sheet (lane 6, #732, D38–D41).

Mounted under ``/api``. The sheet lives under its session
(``/sessions/{id}/prep``, P1), and is the GMs': every GM of the campaign may
read and write it, not only whoever wrote it first (P7, "GMs only"), through
``get_session_for_gm`` (404 if the session is missing, 403 if the caller is
not one of its campaign's GMs). Two GMs' saves meet through the sheet's
version, like two windows.

A save made on an older version is a 409 carrying the sheet as it now is
(``PrepConflictResponse``), so the page can offer "Keep mine" or "Use the
other window's".
"""

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, get_session_for_gm
from app.database import get_db
from app.models.session import Session
from app.models.user import User
from app.schemas.prep import PrepConflictResponse, PrepSheetOut, PrepSheetUpdate
from app.services import prep_service, session_service

router = APIRouter(tags=["prep"])


@router.get("/sessions/{session_id}/prep", response_model=PrepSheetOut)
async def get_prep_sheet(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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
