"""Tests for the durable bot-event stream transport (app.services.bot_pubsub).

These cover the publish-shape guarantees that the bot's idempotency and
at-least-once delivery rely on: every event is XADDed to the stream and carries
a stable ``event_id``. A real cross-restart delivery test needs a live Redis and
is documented as a manual procedure in the PR notes.
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch

from app.config import settings
from app.services.bot_pubsub import (
    BOT_EVENTS_MAXLEN,
    BOT_EVENTS_STREAM,
    campaign_url_for,
    publish_bot_event,
    publish_bot_event_async,
    session_url_extra,
    session_url_for,
    stamp_event_id,
)
from app.tasks.reminder_tasks import send_session_cancelled, send_session_completed


def test_stamp_event_id_generates_and_preserves():
    payload = {"event_type": "session_completed"}
    event_id = stamp_event_id(payload)
    assert event_id
    assert payload["event_id"] == event_id
    # A second call must preserve the id already stamped (so the HTTP fast path
    # and the stream copy share one id).
    assert stamp_event_id(payload) == event_id


def test_publish_bot_event_xadds_to_stream_with_event_id():
    # Clients are now created off a shared connection pool (see #96), so patch the
    # Redis constructor rather than the removed per-call from_url().
    client = MagicMock()
    with patch("redis.Redis", return_value=client) as mock_redis:
        payload = {"event_type": "session_completed", "session_id": "s1"}
        publish_bot_event(payload)

    mock_redis.assert_called_once()
    client.xadd.assert_called_once()
    args, kwargs = client.xadd.call_args
    assert args[0] == BOT_EVENTS_STREAM
    data = json.loads(args[1]["data"])
    assert data["event_type"] == "session_completed"
    assert data["event_id"] == payload["event_id"]
    assert kwargs["maxlen"] == BOT_EVENTS_MAXLEN
    assert kwargs["approximate"] is True


async def test_publish_bot_event_async_xadds_to_stream_with_event_id():
    # Async publishes now use a pool-backed client (no `async with from_url`).
    client = AsyncMock()
    with patch("redis.asyncio.Redis", return_value=client):
        payload = {"event_type": "session_summary_approved"}
        await publish_bot_event_async(payload)

    client.xadd.assert_awaited_once()
    args, kwargs = client.xadd.call_args
    assert args[0] == BOT_EVENTS_STREAM
    data = json.loads(args[1]["data"])
    assert data["event_type"] == "session_summary_approved"
    assert data["event_id"] == payload["event_id"]


def test_send_session_completed_publishes_to_stream():
    """A previously pub/sub-only event type now XADDs to the stream."""
    client = MagicMock()
    with patch("redis.Redis", return_value=client):
        send_session_completed.run(
            session_id="s1",
            campaign_id="c1",
            campaign_name="Campaign",
            session_title="Finale",
            guild_id="g1",
            notification_channel_id="ch1",
        )
    client.xadd.assert_called_once()
    data = json.loads(client.xadd.call_args.args[1]["data"])
    assert data["event_type"] == "session_completed"
    assert data["event_id"]


def test_send_session_cancelled_publishes_to_stream():
    """A previously pub/sub-only event type now XADDs to the stream."""
    client = MagicMock()
    with patch("redis.Redis", return_value=client):
        send_session_cancelled.run(
            session_id="s1",
            campaign_id="c1",
            campaign_name="Campaign",
            session_title="Scrapped",
            guild_id="g1",
            notification_channel_id="ch1",
        )
    client.xadd.assert_called_once()
    data = json.loads(client.xadd.call_args.args[1]["data"])
    assert data["event_type"] == "session_cancelled"
    assert data["event_id"]


# ── Deep links (#391) ─────────────────────────────────────────────────────────


def test_session_and_campaign_urls_are_built_from_app_url():
    with patch.object(settings, "app_url", "https://qb.example.com/"):
        assert session_url_for("s1") == "https://qb.example.com/sessions/s1"
        assert campaign_url_for("c1") == "https://qb.example.com/campaigns/c1"


def test_url_helpers_return_none_when_app_url_is_unset():
    """Never invent a URL: an embed can only carry an absolute one."""
    with patch.object(settings, "app_url", ""):
        assert session_url_for("s1") is None
        assert campaign_url_for("c1") is None
        assert session_url_extra("s1") == {}


def test_session_url_extra_omits_the_field_without_an_id():
    with patch.object(settings, "app_url", "https://qb.example.com"):
        assert session_url_extra("") == {}
        assert session_url_extra("s1") == {
            "session_url": "https://qb.example.com/sessions/s1"
        }


def test_an_enqueued_notification_carries_the_deep_link():
    """The helper is not enough on its own — the payload has to actually have it."""
    client = MagicMock()
    with patch.object(settings, "app_url", "https://qb.example.com"), patch(
        "redis.Redis", return_value=client
    ):
        send_session_completed.run(
            session_id="s1",
            campaign_id="c1",
            campaign_name="Campaign",
            session_title="Finale",
            guild_id="g1",
            notification_channel_id="ch1",
        )

    data = json.loads(client.xadd.call_args.args[1]["data"])
    assert data["extra"]["session_url"] == "https://qb.example.com/sessions/s1"


def test_an_enqueued_notification_omits_the_link_when_app_url_is_unset():
    client = MagicMock()
    with patch.object(settings, "app_url", ""), patch(
        "redis.Redis", return_value=client
    ):
        send_session_completed.run(
            session_id="s1",
            campaign_id="c1",
            campaign_name="Campaign",
            session_title="Finale",
            guild_id="g1",
            notification_channel_id="ch1",
        )

    data = json.loads(client.xadd.call_args.args[1]["data"])
    assert "session_url" not in data["extra"]
