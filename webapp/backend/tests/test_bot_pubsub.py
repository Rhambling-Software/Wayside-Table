"""Tests for the durable bot-event stream transport (app.services.bot_pubsub).

These cover the publish-shape guarantees that the bot's idempotency and
at-least-once delivery rely on: every event is XADDed to the stream and carries
a stable ``event_id``. A real cross-restart delivery test needs a live Redis and
is documented as a manual procedure in the PR notes.
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch

from app.services.bot_pubsub import (
    BOT_EVENTS_MAXLEN,
    BOT_EVENTS_STREAM,
    publish_bot_event,
    publish_bot_event_async,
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
    client = MagicMock()
    with patch("redis.from_url", return_value=client) as mock_from_url:
        payload = {"event_type": "session_completed", "session_id": "s1"}
        publish_bot_event(payload)

    mock_from_url.assert_called_once()
    client.xadd.assert_called_once()
    args, kwargs = client.xadd.call_args
    assert args[0] == BOT_EVENTS_STREAM
    data = json.loads(args[1]["data"])
    assert data["event_type"] == "session_completed"
    assert data["event_id"] == payload["event_id"]
    assert kwargs["maxlen"] == BOT_EVENTS_MAXLEN
    assert kwargs["approximate"] is True
    client.close.assert_called_once()


async def test_publish_bot_event_async_xadds_to_stream_with_event_id():
    client = AsyncMock()
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=client)
    cm.__aexit__ = AsyncMock(return_value=False)
    with patch("redis.asyncio.from_url", return_value=cm):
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
    with patch("redis.from_url", return_value=client):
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
    with patch("redis.from_url", return_value=client):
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
