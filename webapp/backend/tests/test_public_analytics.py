"""The shared (public, share-token) analytics endpoint (#728, D89).

The drawing reads "Every N days on average · N sessions in the last 12
months" — the endpoint used to report only a 30-day count, which is the
lesser sentence the page was built saying instead. This covers the field the
owner asked for (D89) without touching the 30-day one, which the
authenticated campaign analytics page still renders.
"""

from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User


async def _completed_session(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    *,
    confirmed_in: timedelta,
    title: str = "A session",
) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime.now(timezone.utc) + confirmed_in,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    return s


async def test_it_counts_completed_sessions_over_the_last_12_months(
    anon_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    campaign.analytics_share_token = "share-12mo"
    await _completed_session(db, campaign, gm_user, confirmed_in=timedelta(days=-10))
    await _completed_session(db, campaign, gm_user, confirmed_in=timedelta(days=-200))
    # Outside the 12-month window — must not be counted.
    await _completed_session(db, campaign, gm_user, confirmed_in=timedelta(days=-400))
    await db.flush()

    resp = await anon_client.get("/public/analytics/share-12mo")

    assert resp.status_code == 200
    body = resp.json()
    # The new field sits beside the old one; it does not replace it.
    assert body["sessions_last_12_months"] == 2
    assert body["sessions_last_30_days"] == 1


async def test_a_proposed_or_confirmed_session_does_not_count(
    anon_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    """Only completed sessions count — a session merely on the calendar is not
    one that was played."""
    campaign.analytics_share_token = "share-not-yet-played"
    s = Session(
        campaign_id=campaign.id,
        title="Next week",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=3),
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    resp = await anon_client.get("/public/analytics/share-not-yet-played")

    assert resp.status_code == 200
    assert resp.json()["sessions_last_12_months"] == 0


async def test_a_campaign_with_no_completed_sessions_reports_zero(
    anon_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
):
    campaign.analytics_share_token = "share-empty"
    await db.flush()

    resp = await anon_client.get("/public/analytics/share-empty")

    assert resp.status_code == 200
    assert resp.json()["sessions_last_12_months"] == 0


async def test_making_and_revoking_the_link_is_audited(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    url = f"/api/campaigns/{campaign.id}/analytics/share-token"
    assert (await gm_client.post(url)).status_code == 200
    assert (await gm_client.delete(url)).status_code == 204

    events = await db.scalars(
        select(AuditLog.event)
        .where(AuditLog.campaign_id == campaign.id)
        .order_by(AuditLog.created_at)
    )
    assert events.all() == [
        "campaign.analytics_share.created",
        "campaign.analytics_share.revoked",
    ]
