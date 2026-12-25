"""A misconfigured Discord channel stops being invisible (#369).

The bug: ``notification_channel_id`` is a snowflake a GM types into a text box.
Get it wrong and the bot resolved nothing, logged a warning nobody reads, the
stream consumer acked the entry as delivered, and every notification that
campaign would ever send vanished — permanently, with no error anywhere.

These cover the two halves of the fix on the backend side: the bot's report of
what happened is stored and readable on the campaign, and the GM's per-field
test button gets a real answer instead of "we queued it".
"""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.app_setting import AppSetting
from app.models.campaign import Campaign
from app.services import settings_service

pytestmark = pytest.mark.asyncio


def _failing_body(**overrides) -> dict:
    body = {
        "state": "failing",
        "reason": "not_found",
        "channel_id": "123456789012345678",
        "event_type": "session_reminder",
        "message": "Discord has no channel with that ID.",
    }
    body.update(overrides)
    return body


# ── The bot's report is stored ────────────────────────────────────────────────


async def test_bot_can_record_a_failing_channel(
    bot_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    resp = await bot_client.post(
        f"/api/bot/campaigns/{campaign.id}/delivery-status", json=_failing_body()
    )

    assert resp.status_code == 200
    assert resp.json()["recorded"] is True

    await db.refresh(campaign)
    status = campaign.discord_delivery_status
    assert status["state"] == "failing"
    assert status["reason"] == "not_found"
    assert status["channel_id"] == "123456789012345678"
    assert status["event_type"] == "session_reminder"
    assert "no channel with that ID" in status["message"]
    # Stamped server-side: the bot is a different machine and its clock could
    # otherwise put the failure in the future.
    assert status["at"]


async def test_a_success_clears_the_failure(
    bot_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """The warning has to be able to go away on its own once the ID is fixed."""
    await bot_client.post(
        f"/api/bot/campaigns/{campaign.id}/delivery-status", json=_failing_body()
    )
    await bot_client.post(
        f"/api/bot/campaigns/{campaign.id}/delivery-status",
        json={
            "state": "ok",
            "channel_id": "123456789012345678",
            "event_type": "session_reminder",
            "message": "Wayside Table posted to this channel successfully.",
        },
    )

    await db.refresh(campaign)
    assert campaign.discord_delivery_status["state"] == "ok"
    # No stale reason left behind to render next to a green state.
    assert campaign.discord_delivery_status["reason"] is None


async def test_an_unrecognised_reason_is_stored_as_unknown(
    bot_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """A newer bot inventing a reason must not cost us the record itself."""
    resp = await bot_client.post(
        f"/api/bot/campaigns/{campaign.id}/delivery-status",
        json=_failing_body(reason="some_future_reason"),
    )

    assert resp.status_code == 200
    await db.refresh(campaign)
    assert campaign.discord_delivery_status["state"] == "failing"
    assert campaign.discord_delivery_status["reason"] == "unknown"


async def test_an_unknown_campaign_is_reported_not_raised(bot_client: AsyncClient):
    """The bot cannot act on a 404 here; failing the call only makes it retry."""
    resp = await bot_client.post(
        f"/api/bot/campaigns/{uuid.uuid4()}/delivery-status", json=_failing_body()
    )

    assert resp.status_code == 200
    assert resp.json()["recorded"] is False


async def test_delivery_status_requires_bot_auth(
    anon_client: AsyncClient, bot_api_key_setting: str, campaign: Campaign
):
    """anon_client does not override require_bot_auth, so the real check runs."""
    missing = await anon_client.post(
        f"/api/bot/campaigns/{campaign.id}/delivery-status", json=_failing_body()
    )
    assert missing.status_code == 422  # missing required header

    wrong = await anon_client.post(
        f"/api/bot/campaigns/{campaign.id}/delivery-status",
        json=_failing_body(),
        headers={"X-Bot-Key": "wrong-key"},
    )
    assert wrong.status_code == 401


async def test_a_bad_state_is_rejected(bot_client: AsyncClient, campaign: Campaign):
    resp = await bot_client.post(
        f"/api/bot/campaigns/{campaign.id}/delivery-status",
        json=_failing_body(state="probably_fine"),
    )
    assert resp.status_code == 422


# ── The web app can see it ────────────────────────────────────────────────────


async def test_the_campaign_response_carries_the_status(
    bot_client: AsyncClient,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    """Recorded by the bot, read by the page that shows the banner."""
    await bot_client.post(
        f"/api/bot/campaigns/{campaign.id}/delivery-status", json=_failing_body()
    )

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}")

    assert resp.status_code == 200
    body = resp.json()
    assert "discord_delivery_status" in body
    assert body["discord_delivery_status"]["state"] == "failing"


async def test_the_status_is_null_before_anything_is_tried(
    gm_client: AsyncClient, campaign: Campaign
):
    """NULL is not "ok" — an untried channel has not demonstrated anything."""
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}")
    assert resp.json()["discord_delivery_status"] is None


# ── The GM's per-field test ───────────────────────────────────────────────────


def _mock_bot(json_body: dict, status_code: int = 200) -> MagicMock:
    response = MagicMock()
    response.status_code = status_code
    response.json = MagicMock(return_value=json_body)
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.post = AsyncMock(return_value=response)
    return client


async def test_channel_test_reports_the_bots_real_answer(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """The old button reported success on *publishing* — the lie in #369."""
    campaign.notification_channel_id = "123456789012345678"
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    bot = _mock_bot({"ok": True})
    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/discord-test",
            json={"target": "channel", "channel_id": "123456789012345678"},
        )

    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    await db.refresh(campaign)
    assert campaign.discord_delivery_status["state"] == "ok"
    # EX-036: "Dana sent this test. Posts for … will arrive in this channel."
    sent = bot.post.await_args.kwargs["json"]
    assert sent["sent_by"] == "Test GM"
    assert sent["campaign_name"] == campaign.name


async def test_a_failing_channel_test_raises_the_banner(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    campaign.notification_channel_id = "123456789012345678"
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    bot = _mock_bot(
        {
            "ok": False,
            "reason": "forbidden",
            "message": "The bot isn't allowed to see that channel.",
        }
    )
    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/discord-test",
            json={"target": "channel", "channel_id": "123456789012345678"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert "isn't allowed to see" in body["error"]

    await db.refresh(campaign)
    assert campaign.discord_delivery_status["state"] == "failing"
    assert campaign.discord_delivery_status["reason"] == "forbidden"


async def test_a_non_numeric_channel_id_never_reaches_the_bot(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """The cheapest failure to diagnose, and the one most likely to be typed."""
    bot = _mock_bot({"ok": True})
    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/discord-test",
            json={"target": "channel", "channel_id": "#general"},
        )

    assert resp.json()["ok"] is False
    bot.post.assert_not_called()
    # Only typed in the form, so it says nothing about the saved channel.
    await db.refresh(campaign)
    assert campaign.discord_delivery_status is None


async def test_a_saved_channel_that_is_no_id_raises_the_banner(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    campaign.notification_channel_id = "#general"
    await db.flush()
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/discord-test", json={"target": "channel"}
    )
    assert resp.json()["ok"] is False
    await db.refresh(campaign)
    assert campaign.discord_delivery_status["reason"] == "invalid_id"


@pytest.mark.parametrize("answer", [{"ok": True}, {"ok": False, "reason": "forbidden"}])
async def test_testing_another_channel_leaves_the_saved_ones_state(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, answer
):
    """A GM tries a channel before saving it (#1633)."""
    before = {"state": "failing", "channel_id": "222222222222222222"}
    campaign.notification_channel_id = "222222222222222222"
    campaign.discord_delivery_status = before
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()
    with patch("httpx.AsyncClient", return_value=_mock_bot(answer)):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/discord-test",
            json={"target": "channel", "channel_id": "333333333333333333"},
        )
    assert resp.json()["ok"] is answer["ok"]
    await db.refresh(campaign)
    assert campaign.discord_delivery_status == before


@pytest.mark.parametrize(
    ("body", "kept"),
    [
        ({"notification_channel_id": "333333333333333333"}, False),
        ({"guild_id": "444444444444444444"}, False),
        ({"notification_channel_id": "222222222222222222"}, True),
        ({"description": "The harbour years."}, True),
    ],
)
async def test_changing_the_channel_forgets_what_the_old_one_did(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, body, kept
):
    campaign.guild_id = "111111111111111111"
    campaign.notification_channel_id = "222222222222222222"
    campaign.discord_delivery_status = {"state": "failing"}
    await db.flush()
    resp = await gm_client.patch(f"/api/campaigns/{campaign.id}", json=body)
    assert resp.status_code == 200
    await db.refresh(campaign)
    assert (campaign.discord_delivery_status is not None) is kept


async def test_an_older_bot_says_so_rather_than_blaming_the_channel(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    with patch("httpx.AsyncClient", return_value=_mock_bot({}, status_code=404)):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/discord-test",
            json={"target": "channel", "channel_id": "123456789012345678"},
        )

    body = resp.json()
    assert body["ok"] is False
    assert "older than this Wayside Table" in body["error"]
    # An unreachable/old bot says nothing about the channel ID, so the stored
    # verdict is left alone rather than blamed on the GM.
    await db.refresh(campaign)
    assert campaign.discord_delivery_status is None


async def test_the_webhook_is_testable_on_its_own(
    gm_client: AsyncClient, campaign: Campaign
):
    """Independently of the channel — they are unrelated routes to Discord."""
    ok = MagicMock()
    ok.status_code = 204
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.post = AsyncMock(return_value=ok)

    with patch("httpx.AsyncClient", return_value=client):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/discord-test",
            json={
                "target": "webhook",
                "webhook_url": "https://discord.com/api/webhooks/1/abc",
            },
        )

    assert resp.json()["ok"] is True


async def test_a_non_discord_webhook_is_refused(
    gm_client: AsyncClient, campaign: Campaign
):
    """This endpoint would otherwise POST to any host a GM names."""
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.post = AsyncMock()

    with patch("httpx.AsyncClient", return_value=client):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/discord-test",
            json={"target": "webhook", "webhook_url": "https://evil.example/hook"},
        )

    assert resp.json()["ok"] is False
    client.post.assert_not_called()


async def test_a_player_cannot_test_discord(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/discord-test",
        json={"target": "channel", "channel_id": "123456789012345678"},
    )
    assert resp.status_code == 403


@pytest.mark.parametrize("target", ["channel", "webhook"])
async def test_an_unreachable_end_is_told_without_the_exception(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, target
):
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()
    bot = _mock_bot({"ok": True})
    bot.post = AsyncMock(side_effect=OSError("secret-detail"))

    with patch("httpx.AsyncClient", return_value=bot):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/discord-test",
            json={
                "target": target,
                "channel_id": "123456789012345678",
                "webhook_url": "https://discord.com/api/webhooks/1/token",
            },
        )

    assert resp.json()["ok"] is False
    assert resp.json()["error"].startswith("Wayside Table couldn't reach")
    assert "secret-detail" not in resp.text
