"""Recurring session series API routes (#98).

Mounted under ``/api``. The collection routes are campaign-scoped and use the
``require_gm`` / ``require_campaign_member`` dependencies (which read the
``campaign_id`` path param). The item routes take only a ``series_id`` and so
resolve the campaign from the series themselves before authorising.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import (
    _reject_if_trashed,
    get_current_user,
    get_session_for_gm,
    require_campaign_member,
    require_gm,
)
from app.database import get_db
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import Session
from app.models.session_series import SessionSeries
from app.models.user import User
from app.schemas.series import (
    SeriesCreate,
    SeriesResponse,
    SeriesSessionItem,
    SeriesUpdate,
)
from app.services import campaign_access, series_service

router = APIRouter()


async def get_series_for_gm(
    series_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionSeries:
    """Return the series if the current user is GM of its campaign, else 403/404."""
    series = await series_service.get_series(db, series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that series. Check the link and try again.",
        )
    await _reject_if_trashed(db, series.campaign_id)
    member = await db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == series.campaign_id,
            CampaignMember.user_id == current_user.id,
            CampaignMember.role == MemberRole.gm,
        )
    )
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a GM of this campaign can do this.",
        )
    await campaign_access.check_id(db, series.campaign_id)
    return series


async def get_series_for_member(
    series_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionSeries:
    """Return the series if the caller is a member of its campaign, else 403/404.

    The same campaign resolution as :func:`get_series_for_gm` without the GM
    filter. Reading which sessions a series produced is a member's (#729,
    ``IS-368``): a player sees those sessions one by one on the Sessions list
    already, and being told they are one series is less than they can work out
    from the list. Everything that *changes* a series stays the GM's.
    """
    series = await series_service.get_series(db, series_id)
    if series is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that series. Check the link and try again.",
        )
    await _reject_if_trashed(db, series.campaign_id)
    member = await db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == series.campaign_id,
            CampaignMember.user_id == current_user.id,
        )
    )
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You aren't a member of this campaign. Ask its GM for an invite link.",
        )
    await campaign_access.check_id(db, series.campaign_id)
    return series


@router.post(
    "/campaigns/{campaign_id}/series",
    response_model=SeriesResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_series(
    campaign_id: uuid.UUID,
    data: SeriesCreate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SeriesResponse:
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None or not campaign.timezone:
        # A series is a wall clock kept in the campaign's zone. Without one it
        # would be scheduled in UTC, which nobody at the table asked for (#1731).
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "This campaign has no time zone, so a series can't be scheduled. "
                "Set one in the campaign's settings, then try again."
            ),
        )
    series = await series_service.create_series(db, campaign_id, current_user, data)
    answer = SeriesResponse.model_validate(series)
    await series_service.make_sessions_now(db, series)
    return answer


@router.get(
    "/campaigns/{campaign_id}/series",
    response_model=list[SeriesResponse],
)
async def list_series(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[SeriesResponse]:
    series = await series_service.list_series(db, campaign_id)
    return [SeriesResponse.model_validate(s) for s in series]


@router.get("/series/{series_id}/sessions", response_model=list[SeriesSessionItem])
async def list_series_sessions(
    series: SessionSeries = Depends(get_series_for_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[SeriesSessionItem]:
    """The sessions this series has made, newest first (``IS-368``).

    The router could say what the rule is and never which evenings came out of
    it, so CAMP-4 — the series managed from the Sessions list — had nothing to
    list. Each occurrence says whether it was individually rescheduled, because
    that is what a GM editing the rule cannot otherwise see: those are the ones
    ``scope=future_all`` will not touch.
    """
    return await series_service.list_series_sessions(db, series)


@router.patch("/series/{series_id}", response_model=SeriesResponse)
async def update_series(
    data: SeriesUpdate,
    series: SessionSeries = Depends(get_series_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SeriesResponse:
    try:
        updated = await series_service.update_series(
            db, series, data, data.scope, actor_id=current_user.id
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    answer = SeriesResponse.model_validate(updated)
    await series_service.make_sessions_now(db, updated)
    return answer


@router.delete("/series/{series_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_series(
    cancel_future: bool = Query(default=False),
    series: SessionSeries = Depends(get_series_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    await series_service.deactivate_series(db, series, cancel_future, by=current_user)


@router.post("/sessions/{session_id}/detach-series", response_model=None)
async def detach_series(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict[str, str]:
    await series_service.detach_session_from_series(db, session)
    return {"detail": "Session detached from series"}
