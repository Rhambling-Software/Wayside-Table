"""Public (unauthenticated) API routes for Quest Board.

These endpoints require no session cookie.  Currently covers:
  - Public analytics via share token
"""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.limiter import limiter
from app.models.campaign import Campaign
from app.services import analytics_service

router = APIRouter()


# ── Reuse the analytics response shape ─────────────────────────────────────────


class PublicMemberAnalytics(BaseModel):
    user_id: str
    display_name: str
    role: str
    sessions_eligible: int
    sessions_attended: int
    attendance_rate: float | None
    vote_sessions_eligible: int
    vote_sessions_participated: int
    vote_participation_rate: float | None


class PublicAnalyticsResponse(BaseModel):
    campaign_name: str
    total_sessions: int
    proposed_sessions: int
    confirmed_sessions: int
    completed_sessions: int
    cancelled_sessions: int
    average_gap_days: float | None
    sessions_last_30_days: int
    members: list[PublicMemberAnalytics]


@router.get("/analytics/{share_token}", response_model=PublicAnalyticsResponse)
@limiter.limit("30/minute")
async def get_public_analytics(
    request: Request,
    share_token: str,
    db: AsyncSession = Depends(get_db),
) -> PublicAnalyticsResponse:
    """Return analytics for a campaign identified by its public share token.

    No authentication required.  Returns 404 (not 403) if the token is invalid
    or has been revoked, so as not to leak which tokens exist.
    """
    result = await db.execute(
        select(Campaign).where(
            Campaign.analytics_share_token == share_token,
            # Unauthenticated, so the dependency gate in app/auth/dependencies
            # never runs for this route — a trashed campaign has to be excluded
            # here or its analytics stay world-readable through an old link for
            # the whole grace period (#405).
            Campaign.deleted_at.is_(None),
        )
    )
    campaign = result.scalar_one_or_none()
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Analytics link not found"
        )

    data = await analytics_service.get_campaign_analytics(db, campaign.id)
    return PublicAnalyticsResponse(
        campaign_name=campaign.name,
        total_sessions=data.total_sessions,
        proposed_sessions=data.proposed_sessions,
        confirmed_sessions=data.confirmed_sessions,
        completed_sessions=data.completed_sessions,
        cancelled_sessions=data.cancelled_sessions,
        average_gap_days=data.average_gap_days,
        sessions_last_30_days=data.sessions_last_30_days,
        members=[
            PublicMemberAnalytics(
                user_id=str(m.user_id),
                display_name=m.display_name,
                role=m.role,
                sessions_eligible=m.sessions_eligible,
                sessions_attended=m.sessions_attended,
                attendance_rate=m.attendance_rate,
                vote_sessions_eligible=m.vote_sessions_eligible,
                vote_sessions_participated=m.vote_sessions_participated,
                vote_participation_rate=m.vote_participation_rate,
            )
            for m in data.members
        ],
    )
