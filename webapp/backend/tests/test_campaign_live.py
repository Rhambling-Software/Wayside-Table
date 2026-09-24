"""What is live in a campaign (SH-6) — ``GET /api/campaigns/{id}/live``.

Two independent facts in one response, so the tests are in two halves: is a
session being played, and is the bot recording. The second is read from the
status the bot caches in Redis and never by calling the bot, which is what
makes the endpoint cheap enough to poll — so every test here patches the cache
rather than a transport.
"""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User


def _url(campaign: Campaign) -> str:
    return f"/api/campaigns/{campaign.id}/live"


@contextmanager
def _cache(payload, age, *, memo=None, memo_seen_seconds_ago=0.0):
    """Patch both of the things ``/live`` is allowed to read.

    ``payload``/``age`` are the bot's own status key; ``memo`` is the backend's
    longer-lived note of the last active payload, which is only consulted when
    the first is gone entirely.
    """

    async def _fake_live(_guild_id):
        return payload, age

    async def _fake_memo(_guild_id):
        if memo is None:
            return None, None
        return memo, datetime.now(timezone.utc) - timedelta(
            seconds=memo_seen_seconds_ago
        )

    with (
        patch(
            "app.services.bot_pubsub.get_cached_recording_status_with_age", _fake_live
        ),
        patch("app.services.bot_pubsub.get_last_active_recording", _fake_memo),
    ):
        yield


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
    # The session's own number (#760, D86) — the live bar's "Session 14".
    assert body["session"]["number"] == session.number
    assert body["session"]["number"] == 1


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


# ── The memo: a bot that died mid-recording (IS-001) ──────────────────────────


async def test_a_bot_that_went_quiet_mid_recording_reads_as_stale(
    db: AsyncSession, gm_client: AsyncClient, campaign: Campaign
):
    """The case the memo exists for.

    The bot's own key lives fifteen seconds. A bot that dies mid-recording
    stops republishing and the key is gone — which, without the memo, is
    indistinguishable from a clean stop, and the bar would say nothing is being
    recorded over a session nobody is capturing.
    """
    campaign.guild_id = "424242"
    await db.flush()
    with _cache(
        None,
        None,
        memo={"active": True, "elapsed_seconds": 1800},
        memo_seen_seconds_ago=120.0,
    ):
        body = (await gm_client.get(_url(campaign))).json()

    assert body["recording"]["state"] == "stale"
    heard = datetime.fromisoformat(body["recording"]["last_heard_at"])
    started = datetime.fromisoformat(body["recording"]["since"])
    assert 110 <= (datetime.now(timezone.utc) - heard).total_seconds() <= 130
    assert 1790 <= (heard - started).total_seconds() <= 1810


async def test_a_memo_older_than_its_window_is_none_again(
    db: AsyncSession, gm_client: AsyncClient, campaign: Campaign
):
    """It is a memo, not a claim for ever: ten minutes on, we no longer know."""
    campaign.guild_id = "424242"
    await db.flush()
    with _cache(
        None,
        None,
        memo={"active": True, "elapsed_seconds": 1800},
        memo_seen_seconds_ago=601.0,
    ):
        body = (await gm_client.get(_url(campaign))).json()
    assert body["recording"]["state"] == "none"


async def test_a_live_status_wins_over_the_memo(
    db: AsyncSession, gm_client: AsyncClient, campaign: Campaign
):
    campaign.guild_id = "424242"
    await db.flush()
    with _cache(
        {"active": True, "elapsed_seconds": 60},
        2.0,
        memo={"active": True, "elapsed_seconds": 1800},
        memo_seen_seconds_ago=400.0,
    ):
        body = (await gm_client.get(_url(campaign))).json()
    assert body["recording"]["state"] == "recording"


async def test_a_bot_that_said_it_stopped_is_none_whatever_the_memo_says(
    db: AsyncSession, gm_client: AsyncClient, campaign: Campaign
):
    """An explicit "not recording" ends the question — the memo is not consulted.

    In production the memo is deleted the moment that payload is read, so this
    is belt and braces for the moment between the two.
    """
    campaign.guild_id = "424242"
    await db.flush()
    with _cache(
        {"active": False},
        1.0,
        memo={"active": True, "elapsed_seconds": 1800},
        memo_seen_seconds_ago=30.0,
    ):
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
