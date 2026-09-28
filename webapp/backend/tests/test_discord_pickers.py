"""Settings → Discord's server, channel and voice-channel pickers (D226).

The security property under test: this exposes which Discord servers a
person belongs to, and it must only ever be *that person's own*, through
*their own verified link* — never a Discord id taken from the client, and
never leaked to a player or a GM of some other campaign.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.app_setting import AppSetting
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.platform_link import PlatformLink, PlatformType
from app.models.user import User
from app.services import settings_service

pytestmark = pytest.mark.asyncio


def _mock_bot_get(json_body: dict, status_code: int = 200) -> MagicMock:
    response = MagicMock()
    response.status_code = status_code
    response.json = MagicMock(return_value=json_body)
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.get = AsyncMock(return_value=response)
    return client


async def _link_discord(
    db: AsyncSession, user: User, discord_id: str, *, verified: bool = True
):
    from datetime import datetime, timezone

    link = PlatformLink(
        user_id=user.id,
        platform=PlatformType.discord,
        platform_user_id=discord_id,
        verified_at=datetime.now(timezone.utc) if verified else None,
    )
    db.add(link)
    await db.flush()
    return link


async def _seed_bot_url(db: AsyncSession):
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()


# ── GET /{campaign_id}/discord-guilds ───────────────────────────────────────────


async def test_an_unlinked_gm_gets_linked_false_and_no_bot_call(
    gm_client: AsyncClient, campaign: Campaign
):
    bot = _mock_bot_get({"guilds": []})
    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.get(f"/api/campaigns/{campaign.id}/discord-guilds")

    assert resp.status_code == 200
    assert resp.json() == {"linked": False, "guilds": []}
    bot.get.assert_not_called()


async def test_a_linked_gm_gets_the_bots_answer_for_their_own_discord_id(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    await _link_discord(db, gm_user, "111222333444555666")
    await _seed_bot_url(db)

    bot = _mock_bot_get(
        {"guilds": [{"id": "1", "name": "Amberwake & Friends", "member_count": 6}]}
    )
    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.get(f"/api/campaigns/{campaign.id}/discord-guilds")

    assert resp.status_code == 200
    body = resp.json()
    assert body["linked"] is True
    assert body["guilds"] == [
        {"id": "1", "name": "Amberwake & Friends", "member_count": 6}
    ]

    # The GM's own verified Discord id — never anything from the request body,
    # since this endpoint takes no body at all.
    sent = bot.get.await_args.kwargs["params"]
    assert sent["user_id"] == "111222333444555666"


async def test_an_unverified_link_is_treated_as_unlinked(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """A link that exists but was never confirmed by the bot is not enough —
    same rule as DM delivery (`verified_discord_link`)."""
    await _link_discord(db, gm_user, "111222333444555666", verified=False)

    bot = _mock_bot_get({"guilds": []})
    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.get(f"/api/campaigns/{campaign.id}/discord-guilds")

    assert resp.json() == {"linked": False, "guilds": []}
    bot.get.assert_not_called()


async def test_a_player_cannot_list_discord_guilds(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/discord-guilds"
    )
    assert resp.status_code == 403


async def test_a_gm_of_another_campaign_cannot_list_discord_guilds(
    db: AsyncSession, campaign: Campaign, gm_client: AsyncClient, player_user: User
):
    """Authenticated, and a GM — just not of this campaign."""
    other = Campaign(name="Someone else's game", owner_id=player_user.id)
    db.add(other)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=other.id, user_id=player_user.id, role=MemberRole.gm)
    )
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{other.id}/discord-guilds")

    assert resp.status_code == 403


async def test_no_bot_configured_is_a_502_not_an_empty_list(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """An empty list would look exactly like "no servers", which is a lie —
    the bot was never even asked."""
    await _link_discord(db, gm_user, "111222333444555666")

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/discord-guilds")

    assert resp.status_code == 502


# ── GET /{campaign_id}/discord-guilds/{guild_id}/channels ──────────────────────


async def test_an_unlinked_gm_gets_linked_false_for_channels_too(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/discord-guilds/1/channels"
    )

    assert resp.status_code == 200
    assert resp.json() == {"linked": False, "text_channels": [], "voice_channels": []}


async def test_a_linked_gm_gets_channels_for_a_shared_guild(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    await _link_discord(db, gm_user, "111222333444555666")
    await _seed_bot_url(db)

    bot = _mock_bot_get(
        {
            "text_channels": [{"id": "10", "name": "the-accord"}],
            "voice_channels": [{"id": "20", "name": "The Accord (voice)"}],
        }
    )
    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.get(
            f"/api/campaigns/{campaign.id}/discord-guilds/1/channels"
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["linked"] is True
    assert body["text_channels"] == [{"id": "10", "name": "the-accord"}]
    assert body["voice_channels"] == [{"id": "20", "name": "The Accord (voice)"}]

    sent = bot.get.await_args.kwargs["params"]
    assert sent["user_id"] == "111222333444555666"
    assert sent["guild_id"] == "1"


async def test_a_guild_the_bot_says_isnt_this_users_is_refused(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """The bot is the source of truth for guild membership. If it 404s a
    guild for this GM's own Discord id, that refusal passes straight through
    — this is exactly how a typed-in or guessed guild_id gets refused."""
    await _link_discord(db, gm_user, "111222333444555666")
    await _seed_bot_url(db)

    bot = _mock_bot_get({"detail": "Guild not found"}, status_code=404)
    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.get(
            f"/api/campaigns/{campaign.id}/discord-guilds/999999999999999999/channels"
        )

    assert resp.status_code == 404


async def test_a_player_cannot_list_discord_channels(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/discord-guilds/1/channels"
    )
    assert resp.status_code == 403


async def test_a_gm_of_another_campaign_cannot_list_discord_channels(
    db: AsyncSession, campaign: Campaign, gm_client: AsyncClient, player_user: User
):
    other = Campaign(name="Someone else's game", owner_id=player_user.id)
    db.add(other)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=other.id, user_id=player_user.id, role=MemberRole.gm)
    )
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{other.id}/discord-guilds/1/channels")

    assert resp.status_code == 403


async def test_an_older_bot_with_no_picker_route_is_a_502(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    await _link_discord(db, gm_user, "111222333444555666")
    await _seed_bot_url(db)

    with patch("httpx.AsyncClient", return_value=_mock_bot_get({}, status_code=404)):
        resp = await gm_client.get(f"/api/campaigns/{campaign.id}/discord-guilds")

    assert resp.status_code == 502
