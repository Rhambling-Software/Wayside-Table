"""The in-world calendar (#126, design C1 to C6, C14).

Mounted under ``/api``. Every member of a campaign reads its calendar; only a
GM writes it. A change that would leave a stored date on something the new
calendar no longer has is refused with a 409 that lists what uses it (C6).
"""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, require_campaign_member, require_gm
from app.database import get_db
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.user import User
from app.schemas.world_calendar_api import (
    CalendarCheck,
    CalendarCheckResult,
    CalendarFile,
    CalendarOut,
    CalendarPreset,
    CalendarSave,
)
from app.models.world_calendar import SOURCE_COPIED, SOURCE_FILE, WorldCalendar
from app.services import world_calendar_service as svc

router = APIRouter(tags=["calendar"])


def _blocked(exc: svc.CalendarBlocked) -> JSONResponse:
    """409 in the API's error shape, plus the list of what uses the entry."""
    n = len(exc.result["invalid"])
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "detail": (
                "This change would leave "
                + ("a date" if n == 1 else f"{n} dates")
                + " on something the calendar no longer has. Move or clear "
                "them first."
            ),
            "blocked_by": json.loads(
                CalendarCheckResult(**exc.result).model_dump_json()
            )["invalid"],
        },
    )


async def _out(db: AsyncSession, cal: WorldCalendar) -> CalendarOut:
    return CalendarOut(
        id=cal.id,
        campaign_id=cal.campaign_id,
        name=cal.name,
        definition=cal.definition,
        revision=cal.revision,
        source=cal.source,
        updated_at=cal.updated_at,
        today=await svc.today(db, cal.campaign_id),
    )


@router.get("/calendar-presets", response_model=list[CalendarPreset])
async def list_presets(_: User = Depends(get_current_user)) -> list[dict]:
    """The calendars Wayside Table ships (Q183 a): generic shapes, no setting's names."""
    return svc.presets()


@router.get("/campaigns/{campaign_id}/calendar", response_model=CalendarOut | None)
async def get_calendar(
    campaign_id: uuid.UUID,
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CalendarOut | None:
    """The campaign's calendar, or ``null`` when it has none (any member)."""
    cal = await svc.get_calendar(db, campaign_id)
    return await _out(db, cal) if cal else None


async def _save(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    definition: dict,
    *,
    source: str,
    user: User,
    expected_revision: int | None = None,
):
    try:
        cal = await svc.save_calendar(
            db,
            campaign_id,
            definition,
            source=source,
            user_id=user.id,
            expected_revision=expected_revision,
        )
    except svc.CalendarBlocked as exc:
        return _blocked(exc)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    await db.commit()
    await db.refresh(cal)
    return await _out(db, cal)


@router.put("/campaigns/{campaign_id}/calendar", response_model=CalendarOut)
async def put_calendar(
    campaign_id: uuid.UUID,
    data: CalendarSave,
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Create or replace the campaign's calendar (GM only).

    Stored dates follow their entries to their new positions and every sort
    number is recomputed in the same save. A change that would strand a date
    is refused (409, ``blocked_by`` lists what uses it).
    """
    return await _save(
        db,
        campaign_id,
        svc.validate_definition(data.definition),
        source=data.source,
        user=user,
        expected_revision=data.expected_revision,
    )


@router.post(
    "/campaigns/{campaign_id}/calendar/check", response_model=CalendarCheckResult
)
async def check_calendar(
    campaign_id: uuid.UUID,
    data: CalendarCheck,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """What saving this definition would do, without saving (GM only): the
    dates it would refuse, and how many it would move in the sort order."""
    return await svc.check_change(
        db, campaign_id, svc.validate_definition(data.definition)
    )


@router.delete(
    "/campaigns/{campaign_id}/calendar", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_calendar(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Remove the calendar, only once no date uses it (GM only)."""
    if not await svc.delete_calendar(db, campaign_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Sessions or wiki events still have dates in this calendar. "
                "Clear them before removing it."
            ),
        )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/campaigns/{campaign_id}/calendar/copy-from/{other_id}", response_model=CalendarOut
)
async def copy_calendar(
    campaign_id: uuid.UUID,
    other_id: uuid.UUID,
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Copy another campaign's calendar into this one (GM of both)."""
    if other_id == campaign_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That's this campaign's own calendar.",
        )
    other = await db.get(Campaign, other_id)
    gms_it = (
        other is not None
        and other.deleted_at is None
        and await db.scalar(
            select(CampaignMember.user_id).where(
                CampaignMember.campaign_id == other_id,
                CampaignMember.user_id == user.id,
                CampaignMember.role == MemberRole.gm,
            )
        )
        is not None
    )
    if not gms_it:
        # One answer for "no such campaign" and "not yours", so ids are not probed.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that campaign. Check the link and try again.",
        )
    source = await svc.get_definition(db, other_id)
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That campaign has no calendar to copy.",
        )
    return await _save(
        db,
        campaign_id,
        svc.validate_definition(source),
        source=SOURCE_COPIED,
        user=user,
    )


@router.get("/campaigns/{campaign_id}/calendar/file")
async def download_calendar_file(
    campaign_id: uuid.UUID,
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """The calendar as a JSON file to keep or share (any member)."""
    cal = await svc.get_calendar(db, campaign_id)
    if cal is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This campaign has no calendar yet.",
        )
    return Response(
        content=json.dumps(svc.file_document(cal), indent=2, ensure_ascii=False),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="calendar.json"'},
    )


@router.put("/campaigns/{campaign_id}/calendar/file", response_model=CalendarOut)
async def load_calendar_file(
    campaign_id: uuid.UUID,
    data: CalendarFile,
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Load a calendar file, under the same checks as a save (GM only).

    The file is the one ``GET .../calendar/file`` gives. To see what it would
    do first, post its ``definition`` to ``.../calendar/check``.
    """
    from app.schemas.world_calendar_api import FILE_FORMAT, FILE_VERSION

    if data.format != FILE_FORMAT or data.version != FILE_VERSION:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="That isn't a Wayside Table calendar file. Choose a calendar file exported from Wayside Table.",
        )
    try:
        definition = svc.validate_definition(data.definition)
    except (ValidationError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    return await _save(db, campaign_id, definition, source=SOURCE_FILE, user=user)
