"""Tests for reminder task delivery safeguards."""

from unittest.mock import MagicMock, patch

from app.tasks.celery_app import celery_app
from app.tasks.reminder_tasks import send_session_proposed, send_session_reminder


def test_celery_redis_visibility_timeout_covers_long_eta_reminders():
    assert celery_app.conf.broker_transport_options["visibility_timeout"] == 8 * 24 * 3600
    assert celery_app.conf.result_backend_transport_options["visibility_timeout"] == 8 * 24 * 3600


@patch("app.tasks.reminder_tasks._claim_reminder_delivery", return_value=False)
@patch("app.tasks.reminder_tasks.discord_backend.send_reminder")
@patch("app.tasks.reminder_tasks.email_backend.send_reminder")
def test_send_session_reminder_skips_duplicate_delivery(
    mock_email_send,
    mock_discord_send,
    mock_claim,
):
    send_session_reminder.run(
        session_id="session-123",
        campaign_name="Campaign",
        session_title="Session",
        confirmed_time_iso="2026-04-07T01:00:00+00:00",
        hours_until=24,
        webhook_url="https://discord.com/api/webhooks/test/reminder",
        guild_id="",
        notification_channel_id="",
        campaign_id="campaign-123",
        bot_url="",
        bot_key="",
    )

    mock_claim.assert_called_once_with(
        "session-123",
        "2026-04-07T01:00:00+00:00",
        24,
    )
    mock_discord_send.assert_not_called()
    mock_email_send.assert_not_called()


@patch("app.tasks.reminder_tasks.publish_bot_event")
@patch("httpx.post")
def test_send_session_proposed_posts_directly_to_bot_when_configured(
    mock_post,
    mock_publish,
):
    response = MagicMock()
    response.raise_for_status = MagicMock()
    mock_post.return_value = response

    send_session_proposed.run(
        session_id="session-123",
        campaign_id="campaign-123",
        campaign_name="Campaign",
        session_title="Vote Night",
        guild_id="guild-123",
        notification_channel_id="channel-123",
        slot_ids=["slot-a", "slot-b"],
        bot_url="http://bot:8080",
        bot_key="secret",
    )

    mock_post.assert_called_once()
    assert mock_post.call_args.args[0] == "http://bot:8080/notify"
    assert mock_post.call_args.kwargs["headers"] == {"X-Bot-Key": "secret"}
    payload = mock_post.call_args.kwargs["json"]
    assert payload["event_type"] == "session_proposed"
    assert payload["extra"]["slot_ids"] == ["slot-a", "slot-b"]
    mock_publish.assert_not_called()


@patch("app.tasks.reminder_tasks.publish_bot_event")
@patch("httpx.post", side_effect=RuntimeError("bot unavailable"))
def test_send_session_proposed_falls_back_to_redis_when_http_fails(
    mock_post,
    mock_publish,
):
    send_session_proposed.run(
        session_id="session-123",
        campaign_id="campaign-123",
        campaign_name="Campaign",
        session_title="Vote Night",
        guild_id="guild-123",
        notification_channel_id="channel-123",
        slot_ids=["slot-a"],
        bot_url="http://bot:8080",
        bot_key="secret",
    )

    mock_post.assert_called_once()
    mock_publish.assert_called_once()
    assert mock_publish.call_args.args[0]["event_type"] == "session_proposed"
