"""Tests for reminder task delivery safeguards."""

from unittest.mock import patch

from app.tasks.celery_app import celery_app
from app.tasks.reminder_tasks import send_session_reminder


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
