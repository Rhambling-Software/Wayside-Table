"""Discord webhook allowlist tests (SSRF).

Stored webhook URLs are POSTed server-side from the Celery worker, so a
non-Discord URL anywhere is an SSRF primitive against the internal network.
"""

import logging
from unittest.mock import MagicMock, patch

import pytest
from httpx import AsyncClient

from app.models.campaign import Campaign
from app.notifications.discord import discord_backend
from app.services.url_policy_service import (
    is_discord_webhook_url,
    validate_discord_webhook_url,
)
from app.tasks.reminder_tasks import send_vote_notification

REJECTED_URLS = [
    "http://169.254.169.254/latest/meta-data/",
    "https://localhost:6379/api/webhooks/x",
    "https://evil.example/api/webhooks/x",
    # Suffix-match trap: startswith/endswith checks accept this, urlsplit does not.
    "https://discord.com.evil.example/api/webhooks/x",
    "http://discord.com/api/webhooks/1/tok",  # plaintext scheme
    "https://discord.com/oauth2/authorize",  # allowed host, wrong path
    "https://user:pass@discord.com/api/webhooks/1/tok",  # embedded credentials
    "https://discord.com:6379/api/webhooks/1/tok",  # non-https port
]

ACCEPTED_URLS = [
    "https://discord.com/api/webhooks/123456789012345678/aBcDeFgHiJkLmNoP",
    "https://canary.discord.com/api/webhooks/123456789012345678/aBcDeFgHiJkLmNoP",
    "https://ptb.discord.com/api/webhooks/1/tok",
    "https://discordapp.com/api/webhooks/1/tok",
]


# ── Validator unit tests ───────────────────────────────────────────────────────


@pytest.mark.parametrize("url", REJECTED_URLS)
def test_validator_rejects_non_discord_webhooks(url):
    with pytest.raises(ValueError):
        validate_discord_webhook_url(url)
    assert is_discord_webhook_url(url) is False


@pytest.mark.parametrize("url", ACCEPTED_URLS)
def test_validator_accepts_discord_webhooks(url):
    assert validate_discord_webhook_url(url) == url
    assert is_discord_webhook_url(url) is True


def test_validator_treats_empty_as_unset():
    assert validate_discord_webhook_url(None) is None
    assert validate_discord_webhook_url("") is None
    assert validate_discord_webhook_url("   ") is None
    assert is_discord_webhook_url("") is False


# ── Campaign create / update ───────────────────────────────────────────────────


@pytest.mark.parametrize("url", REJECTED_URLS)
async def test_campaign_create_rejects_non_discord_webhook(gm_client: AsyncClient, url):
    resp = await gm_client.post(
        "/api/campaigns",
        json={"name": "SSRF Campaign", "discord_webhook_url": url},
    )
    assert resp.status_code == 422


async def test_campaign_create_accepts_discord_webhook(gm_client: AsyncClient):
    resp = await gm_client.post(
        "/api/campaigns",
        json={"name": "Good Campaign", "discord_webhook_url": ACCEPTED_URLS[0]},
    )
    assert resp.status_code == 201
    assert resp.json()["discord_webhook_url"] == ACCEPTED_URLS[0]


@pytest.mark.parametrize("url", REJECTED_URLS)
async def test_campaign_update_rejects_non_discord_webhook(
    gm_client: AsyncClient, campaign: Campaign, url
):
    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"discord_webhook_url": url},
    )
    assert resp.status_code == 422


async def test_campaign_update_accepts_alternate_discord_host(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"discord_webhook_url": ACCEPTED_URLS[1]},
    )
    assert resp.status_code == 200
    assert resp.json()["discord_webhook_url"] == ACCEPTED_URLS[1]


# ── Admin fallback webhook ─────────────────────────────────────────────────────


@pytest.mark.parametrize("url", REJECTED_URLS)
async def test_admin_notification_settings_reject_non_discord_webhook(
    admin_client: AsyncClient, url
):
    resp = await admin_client.put(
        "/api/admin/settings/notifications",
        json={"discord_webhook_url": url},
    )
    assert resp.status_code == 422


async def test_admin_notification_settings_accept_discord_webhook(
    admin_client: AsyncClient,
):
    resp = await admin_client.put(
        "/api/admin/settings/notifications",
        json={"discord_webhook_url": ACCEPTED_URLS[0]},
    )
    assert resp.status_code == 200
    assert resp.json()["discord_webhook_url"] == ACCEPTED_URLS[0]


async def test_admin_notification_settings_allow_clearing_webhook(
    admin_client: AsyncClient,
):
    resp = await admin_client.put(
        "/api/admin/settings/notifications",
        json={"discord_webhook_url": ""},
    )
    assert resp.status_code == 200


# ── Send-time revalidation (legacy rows written before validation existed) ─────


def test_discord_backend_skips_legacy_non_discord_webhook(caplog):
    from datetime import datetime, timezone

    with caplog.at_level(logging.WARNING), patch("httpx.post") as mock_post:
        discord_backend.send_reminder(
            campaign_name="Legacy Campaign",
            session_title="Session",
            confirmed_time=datetime.now(timezone.utc),
            hours_until=24,
            webhook_url="http://169.254.169.254/latest/meta-data/",
        )

    mock_post.assert_not_called()
    assert "Legacy Campaign" in caplog.text
    assert "169.254.169.254" in caplog.text


def test_discord_backend_posts_to_valid_webhook():
    from datetime import datetime, timezone

    response = MagicMock()
    response.raise_for_status = MagicMock()
    with patch("httpx.post", return_value=response) as mock_post:
        discord_backend.send_reminder(
            campaign_name="Good Campaign",
            session_title="Session",
            confirmed_time=datetime.now(timezone.utc),
            hours_until=24,
            webhook_url=ACCEPTED_URLS[0],
        )

    mock_post.assert_called_once()
    assert mock_post.call_args.args[0] == ACCEPTED_URLS[0]


def test_vote_notification_skips_legacy_non_discord_webhook(caplog):
    with caplog.at_level(logging.WARNING), patch("httpx.post") as mock_post:
        send_vote_notification.run(
            campaign_name="Legacy Campaign",
            session_title="Session",
            webhook_url="https://discord.com.evil.example/api/webhooks/x",
            mode="each_vote",
            voter_name="Player",
            campaign_id="campaign-123",
        )

    mock_post.assert_not_called()
    assert "Legacy Campaign" in caplog.text
    assert "discord.com.evil.example" in caplog.text
