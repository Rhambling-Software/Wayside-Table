"""Tests for the per-user subscribable iCal calendar feed (issue #107 Phase A).

Note on client fixtures: the ``/calendar/feed/{token}.ics`` endpoint has no
``get_current_user`` dependency at all, so any client fixture works for it —
tests that also need an authenticated ``POST/DELETE /api/me/calendar-feed``
call use a single ``gm_client`` throughout to avoid the documented
``anon_client`` quirk of popping the ``get_current_user`` override for the
whole test (see conftest.py). A dedicated test below uses ``anon_client``
alone (with the token seeded directly in the DB) to prove the feed endpoint
truly requires no session cookie.
"""

import re
import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User


def _fmt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _feed_path(feed_url: str) -> str:
    """Strip the scheme+host off a feed_url so it can be used with a test client."""
    return re.sub(r"^https?://[^/]+", "", feed_url)


# ── Generate / read / revoke token ────────────────────────────────────────────────


async def test_generate_feed_returns_token_and_url(gm_client: AsyncClient):
    resp = await gm_client.post("/api/me/calendar-feed")
    assert resp.status_code == 200
    body = resp.json()
    assert body["token"]
    assert body["feed_url"].endswith(f"/calendar/feed/{body['token']}.ics")


async def test_get_feed_before_generation_returns_nulls(gm_client: AsyncClient):
    resp = await gm_client.get("/api/me/calendar-feed")
    assert resp.status_code == 200
    assert resp.json() == {"token": None, "feed_url": None}


async def test_revoke_removes_feed(gm_client: AsyncClient):
    gen_resp = await gm_client.post("/api/me/calendar-feed")
    feed_path = _feed_path(gen_resp.json()["feed_url"])

    revoke_resp = await gm_client.delete("/api/me/calendar-feed")
    assert revoke_resp.status_code == 204

    resp = await gm_client.get(feed_path)
    assert resp.status_code == 404

    state_resp = await gm_client.get("/api/me/calendar-feed")
    assert state_resp.json() == {"token": None, "feed_url": None}


async def test_regenerate_invalidates_old_url(gm_client: AsyncClient):
    first_resp = await gm_client.post("/api/me/calendar-feed")
    old_feed_path = _feed_path(first_resp.json()["feed_url"])

    old_check = await gm_client.get(old_feed_path)
    assert old_check.status_code == 200

    second_resp = await gm_client.post("/api/me/calendar-feed")
    new_feed_path = _feed_path(second_resp.json()["feed_url"])
    assert new_feed_path != old_feed_path

    old_after_rotate = await gm_client.get(old_feed_path)
    assert old_after_rotate.status_code == 404

    new_check = await gm_client.get(new_feed_path)
    assert new_check.status_code == 200


# ── Feed contents ──────────────────────────────────────────────────────────────────


async def test_feed_lists_confirmed_sessions(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    confirmed_time = datetime.now(timezone.utc) + timedelta(days=5)
    session = Session(
        campaign_id=campaign.id,
        title="Dungeon Delve",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=confirmed_time,
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()

    gen_resp = await gm_client.post("/api/me/calendar-feed")
    feed_path = _feed_path(gen_resp.json()["feed_url"])

    resp = await gm_client.get(feed_path)
    assert resp.status_code == 200
    assert "text/calendar" in resp.headers["content-type"]
    body = resp.text
    assert "BEGIN:VCALENDAR" in body
    assert f"UID:{session.id}@questboard" in body
    assert f"DTSTART:{_fmt(confirmed_time)}" in body
    assert "STATUS:CONFIRMED" in body
    assert "Dungeon Delve" in body
    assert campaign.name in body


async def test_unknown_token_404s(anon_client: AsyncClient):
    resp = await anon_client.get(f"/calendar/feed/{uuid.uuid4()}.ics")
    assert resp.status_code == 404
    assert "detail" in resp.json()


async def test_feed_requires_no_session_cookie(
    anon_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    """The feed endpoint must work with zero auth state — no cookie, no override."""
    import secrets

    gm_user.calendar_feed_token = secrets.token_urlsafe(24)
    await db.flush()

    session = Session(
        campaign_id=campaign.id,
        title="Unauthenticated Fetch",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=1),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()

    resp = await anon_client.get(f"/calendar/feed/{gm_user.calendar_feed_token}.ics")
    assert resp.status_code == 200
    assert "BEGIN:VCALENDAR" in resp.text
    assert f"UID:{session.id}@questboard" in resp.text


# ── Reschedule bumps SEQUENCE / LAST-MODIFIED ─────────────────────────────────────


async def test_reschedule_bumps_sequence_and_last_modified(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    original_time = datetime.now(timezone.utc) + timedelta(days=2)
    session = Session(
        campaign_id=campaign.id,
        title="Reschedule Me",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=original_time,
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()

    gen_resp = await gm_client.post("/api/me/calendar-feed")
    feed_path = _feed_path(gen_resp.json()["feed_url"])

    first_resp = await gm_client.get(feed_path)
    assert first_resp.status_code == 200
    first_seq_match = re.search(r"SEQUENCE:(\d+)", first_resp.text)
    assert first_seq_match
    first_sequence = int(first_seq_match.group(1))

    # Reschedule: change confirmed_time, and bump updated_at explicitly to a
    # point well after the original value so the test isn't flaky if both
    # writes land within the same wall-clock second.
    new_time = original_time + timedelta(hours=3)
    new_updated_at = datetime.now(timezone.utc) + timedelta(hours=1)
    session.confirmed_time = new_time
    session.updated_at = new_updated_at
    await db.flush()

    second_resp = await gm_client.get(feed_path)
    assert second_resp.status_code == 200
    second_seq_match = re.search(r"SEQUENCE:(\d+)", second_resp.text)
    assert second_seq_match
    second_sequence = int(second_seq_match.group(1))

    assert second_sequence > first_sequence
    assert f"DTSTART:{_fmt(new_time)}" in second_resp.text
    assert f"LAST-MODIFIED:{_fmt(new_updated_at)}" in second_resp.text


# ── Cancelled sessions ─────────────────────────────────────────────────────────────


async def test_cancelled_session_appears_with_cancelled_status(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    session = Session(
        campaign_id=campaign.id,
        title="Cancelled Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.cancelled,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=1),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()

    gen_resp = await gm_client.post("/api/me/calendar-feed")
    feed_path = _feed_path(gen_resp.json()["feed_url"])

    resp = await gm_client.get(feed_path)
    assert resp.status_code == 200
    body = resp.text
    assert f"UID:{session.id}@questboard" in body
    assert "STATUS:CANCELLED" in body
