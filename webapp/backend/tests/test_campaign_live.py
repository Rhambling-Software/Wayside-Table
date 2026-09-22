"""What is live in a campaign (SH-6) — ``GET /api/campaigns/{id}/live``.

Two independent facts in one response, so the tests are in two halves: is a
session being played, and is the bot recording. The second is read from the
status the bot caches in Redis and never by calling the bot, which is what
makes the endpoint cheap enough to poll — so every test here patches the cache
rather than a transport.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User


def _url(campaign: Campaign) -> str:
    return f"/api/campaigns/{campaign.id}/live"


def _cache(payload, age):
    """Patch the cached bot status this endpoint is allowed to read."""

    async def _fake(_guild_id):
        return payload, age

    return patch("app.services.bot_pubsub.get_cached_recording_status_with_age", _fake)


async def _in_progress(db: AsyncSession, campaign: Campaign, gm: User) -> Session:
    session = Session(
        campaign_id=campaign.id,
        title="Tonight",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.in_progress,
        confirmed_time=datetime.now(timezone.utc) - timedelta(hours=1),
        created_by=gm.id,
    )
    db.add(session)
    await db.flush()
    return session


# ── Who may ask ───────────────────────────────────────────────────────────────


async def test_live_needs_a_signed_in_person(
    anon_client: AsyncClient, campaign: Campaign
):
    assert (await anon_client.get(_url(campaign))).status_code == 401


async def test_somebody_outside_the_campaign_is_refused(
    admin_client: AsyncClient, campaign: Campaign
):
    assert (await admin_client.get(_url(campaign))).status_code == 403


# ── The session half ──────────────────────────────────────────────────────────


async def test_nothing_is_live_when_nothing_is_being_played(
    gm_client: AsyncClient, campaign: Campaign, confirmed_session: Session
):
    body = (await gm_client.get(_url(campaign))).json()
    assert body["session"] is None
    assert body["recording"]["state"] == "none"


async def test_a_session_in_progress_is_the_live_one(
    db: AsyncSession, gm_client: AsyncClient, campaign: Campaign, gm_user: User
):
    session = await _in_progress(db, campaign, gm_user)
    body = (await gm_client.get(_url(campaign))).json()
    assert body["session"]["id"] == str(session.id)
    assert body["session"]["title"] == "Tonight"
    assert body["session"]["status"] == "in_progress"
    assert body["session"]["started_at"] is not None
    # No per-campaign session numbering exists, so this is honestly null rather
    # than an invented ordinal.
    assert body["session"]["number"] is None


async def test_another_campaigns_live_session_is_not_this_ones(
    db: AsyncSession,
    gm_client: AsyncClient,
    campaign: Campaign,
    gm_user: User,
    player_user: User,
):
    other = Campaign(name="Elsewhere", owner_id=player_user.id)
    db.add(other)
    await db.flush()
    await _in_progress(db, other, gm_user)
    assert (await gm_client.get(_url(campaign))).json()["session"] is None


# ── The recording half ────────────────────────────────────────────────────────


async def test_a_campaign_with_no_guild_never_asks_the_cache(
    gm_client: AsyncClient, campaign: Campaign
):
    with _cache({"active": True, "elapsed_seconds": 10}, 1.0):
        body = (await gm_client.get(_url(campaign))).json()
    assert body["recording"] == {
        "state": "none",
        "since": None,
        "last_heard_at": None,
    }


async def test_a_fresh_status_is_recording(
    db: AsyncSession, gm_client: AsyncClient, campaign: Campaign
):
    campaign.guild_id = "424242"
    await db.flush()
    with _cache({"active": True, "elapsed_seconds": 900}, 3.0):
        body = (await gm_client.get(_url(campaign))).json()

    assert body["recording"]["state"] == "recording"
    started = datetime.fromisoformat(body["recording"]["since"])
    heard = datetime.fromisoformat(body["recording"]["last_heard_at"])
    assert 890 <= (heard - started).total_seconds() <= 910
    assert (datetime.now(timezone.utc) - heard).total_seconds() < 30


async def test_a_status_older_than_ninety_seconds_is_stale(
    db: AsyncSession, gm_client: AsyncClient, campaign: Campaign
):
    campaign.guild_id = "424242"
    await db.flush()
    with _cache({"active": True, "elapsed_seconds": 900}, 91.0):
        body = (await gm_client.get(_url(campaign))).json()
    assert body["recording"]["state"] == "stale"
    assert body["recording"]["last_heard_at"] is not None


async def test_a_status_that_says_it_is_not_recording_is_none(
    db: AsyncSession, gm_client: AsyncClient, campaign: Campaign
):
    campaign.guild_id = "424242"
    await db.flush()
    with _cache({"active": False}, 1.0):
        body = (await gm_client.get(_url(campaign))).json()
    assert body["recording"]["state"] == "none"


async def test_an_empty_cache_is_none(
    db: AsyncSession, gm_client: AsyncClient, campaign: Campaign
):
    campaign.guild_id = "424242"
    await db.flush()
    with _cache(None, None):
        body = (await gm_client.get(_url(campaign))).json()
    assert body["recording"]["state"] == "none"


async def test_redis_being_unreachable_is_not_an_error(
    db: AsyncSession, gm_client: AsyncClient, campaign: Campaign
):
    """ "We do not know" and "it is not recording" look the same to a reader, and
    the live bar must not be the thing that takes the page down."""
    campaign.guild_id = "424242"
    await db.flush()

    async def _boom(_guild_id):
        raise RuntimeError("no redis here")

    with patch("app.services.bot_pubsub.get_cached_recording_status_with_age", _boom):
        response = await gm_client.get(_url(campaign))
    assert response.status_code == 200
    assert response.json()["recording"]["state"] == "none"


async def test_a_player_sees_the_same_live_answer_as_the_gm(
    db: AsyncSession,
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
):
    """Recording is not GM-only: the whole table is being recorded, and the live
    bar is how a player knows."""
    campaign_with_player.guild_id = "424242"
    await _in_progress(db, campaign_with_player, gm_user)
    with _cache({"active": True, "elapsed_seconds": 60}, 2.0):
        body = (await player_client.get(_url(campaign_with_player))).json()
    assert body["session"] is not None
    assert body["recording"]["state"] == "recording"
