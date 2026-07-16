"""Tests for list-endpoint pagination (limit/offset + X-Total-Count).

Covers the two behaviours mandated by the pagination convention:
  * stable, non-overlapping pages with a correct ``X-Total-Count`` header;
  * ``limit`` above the max is clamped to 500 (not rejected), while negative or
    non-integer ``limit``/``offset`` values are rejected with 422.
"""

from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.pagination import MAX_LIMIT, Pagination, pagination


async def _make_sessions(
    db: AsyncSession, campaign: Campaign, gm_user: User, count: int
) -> list[Session]:
    """Insert *count* sessions with strictly increasing created_at timestamps."""
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    sessions = []
    for i in range(count):
        s = Session(
            campaign_id=campaign.id,
            title=f"Session {i}",
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.confirmed,
            created_by=gm_user.id,
            created_at=base + timedelta(minutes=i),
        )
        db.add(s)
        sessions.append(s)
    await db.flush()
    return sessions


# ── Unit: the shared dependency ────────────────────────────────────────────────


def test_pagination_dependency_clamps_limit():
    # Above-max limit is clamped down to MAX_LIMIT rather than rejected.
    assert pagination(limit=MAX_LIMIT + 500, offset=0).limit == MAX_LIMIT
    # In-range values pass through untouched.
    assert pagination(limit=50, offset=10) == Pagination(limit=50, offset=10)
    assert pagination(limit=MAX_LIMIT, offset=0).limit == MAX_LIMIT


# ── Sessions: service-backed pagination ────────────────────────────────────────


async def test_sessions_two_pages_no_overlap(
    gm_client: AsyncClient, campaign: Campaign, gm_user: User, db: AsyncSession
):
    await _make_sessions(db, campaign, gm_user, 5)

    page1 = await gm_client.get(
        f"/api/campaigns/{campaign.id}/sessions?limit=2&offset=0"
    )
    page2 = await gm_client.get(
        f"/api/campaigns/{campaign.id}/sessions?limit=2&offset=2"
    )
    assert page1.status_code == 200
    assert page2.status_code == 200

    # X-Total-Count reflects the full set on every page.
    assert page1.headers["X-Total-Count"] == "5"
    assert page2.headers["X-Total-Count"] == "5"

    ids1 = [s["id"] for s in page1.json()]
    ids2 = [s["id"] for s in page2.json()]
    assert len(ids1) == 2
    assert len(ids2) == 2
    # No overlap between adjacent pages.
    assert set(ids1).isdisjoint(ids2)

    # Newest-first ordering: title "Session 4" (latest created_at) comes first.
    assert page1.json()[0]["title"] == "Session 4"
    assert page1.json()[1]["title"] == "Session 3"
    assert page2.json()[0]["title"] == "Session 2"


async def test_sessions_limit_over_max_is_clamped_not_rejected(
    gm_client: AsyncClient, campaign: Campaign, gm_user: User, db: AsyncSession
):
    await _make_sessions(db, campaign, gm_user, 3)

    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/sessions?limit={MAX_LIMIT + 1000}"
    )
    # Above-max limit is accepted (clamped), never a 422.
    assert resp.status_code == 200
    assert resp.headers["X-Total-Count"] == "3"
    assert len(resp.json()) == 3


async def test_sessions_default_limit_matches_legacy_under_cap(
    gm_client: AsyncClient, campaign: Campaign, gm_user: User, db: AsyncSession
):
    await _make_sessions(db, campaign, gm_user, 4)

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/sessions")
    assert resp.status_code == 200
    assert resp.headers["X-Total-Count"] == "4"
    assert len(resp.json()) == 4


async def test_sessions_invalid_pagination_returns_422(
    gm_client: AsyncClient, campaign: Campaign
):
    for query in ("limit=-1", "limit=0", "offset=-5", "limit=abc", "offset=xyz"):
        resp = await gm_client.get(f"/api/campaigns/{campaign.id}/sessions?{query}")
        assert resp.status_code == 422, query


# ── Bot upcoming: inline-query pagination ──────────────────────────────────────


async def test_bot_upcoming_two_pages_no_overlap(
    bot_client: AsyncClient, campaign: Campaign, gm_user: User, db: AsyncSession
):
    now = datetime.now(timezone.utc)
    for i in range(5):
        db.add(
            Session(
                campaign_id=campaign.id,
                title=f"Upcoming {i}",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.confirmed,
                created_by=gm_user.id,
                confirmed_time=now + timedelta(days=1, minutes=i),
            )
        )
    await db.flush()

    page1 = await bot_client.get("/api/bot/sessions/upcoming?limit=2&offset=0")
    page2 = await bot_client.get("/api/bot/sessions/upcoming?limit=2&offset=2")
    assert page1.status_code == 200
    assert page2.status_code == 200
    assert page1.headers["X-Total-Count"] == "5"
    assert page2.headers["X-Total-Count"] == "5"

    ids1 = [s["session_id"] for s in page1.json()]
    ids2 = [s["session_id"] for s in page2.json()]
    assert len(ids1) == 2
    assert len(ids2) == 2
    assert set(ids1).isdisjoint(ids2)
    # confirmed_time ascending: "Upcoming 0" is earliest.
    assert page1.json()[0]["title"] == "Upcoming 0"
