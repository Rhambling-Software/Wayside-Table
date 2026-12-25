"""Unauthenticated calendar feed endpoint (issue #107 Phase A).

Mounted at the application root (no /api or /public prefix) so the URL a
user subscribes to in their calendar client is a clean
``{app_url}/calendar/feed/{token}.ics`` — no session cookie is sent or
required, matching how webcal:// / "Add by URL" subscriptions work.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.limiter import limiter
from app.models.user import User
from app.services import calendar_service

router = APIRouter()


@router.get("/calendar/feed/{token}.ics")
@limiter.limit("30/minute")
async def get_calendar_feed(
    request: Request,
    token: str,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Return the iCal feed for the user identified by their feed token.

    No authentication required. Returns 404 (not 403) for an unknown or
    revoked token, so as not to leak which tokens exist.
    """
    result = await db.execute(select(User).where(User.calendar_feed_token == token))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that calendar feed. Copy the feed link from your Profile again.",
        )

    ics = await calendar_service.build_feed_for_user(db, user.id)
    return Response(
        content=ics,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'inline; filename="wayside-table.ics"'},
    )
