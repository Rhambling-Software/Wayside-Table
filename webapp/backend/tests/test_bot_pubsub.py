"""Tests for the durable bot-event stream transport (app.services.bot_pubsub).

These cover the publish-shape guarantees that the bot's idempotency and
at-least-once delivery rely on: every event is XADDed to the stream and carries
a stable ``event_id``. A real cross-restart delivery test needs a live Redis and
is documented as a manual procedure in the PR notes.
"""

import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from app.config import settings
from app.services.bot_pubsub import (
    BOT_EVENTS_MAXLEN,
    BOT_EVENTS_STREAM,
    RECORDING_LAST_ACTIVE_TTL_SECONDS,
    RECORDING_STATUS_TTL_SECONDS,
    campaign_url_for,
    get_cached_recording_status,
    get_last_active_recording,
    publish_bot_event,
    publish_bot_event_async,
    recording_last_active_key,
    recording_status_key,
    remember_recording_status,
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


# ── The backend's memo of the last active recording (SH-6, IS-001) ────────────
#
# The bot's status key lives fifteen seconds. Everything here is about the
# sixteenth second, when a bot that died and a bot that stopped cleanly look
# exactly alike unless the backend wrote something down.


class _FakeRedis:
    """Just the three commands the memo uses, in process."""

    def __init__(self, values: dict | None = None) -> None:
        self.values: dict[str, str] = dict(values or {})
        self.ttls: dict[str, int] = {}
        self.deleted: list[str] = []

    async def set(self, key, value, ex=None):
        self.values[key] = value
        if ex is not None:
            self.ttls[key] = ex

    async def get(self, key):
        return self.values.get(key)

    async def delete(self, key):
        self.deleted.append(key)
        self.values.pop(key, None)


async def test_an_active_payload_is_remembered_with_a_longer_ttl():
    fake = _FakeRedis()
    with patch("app.redis_pool.client", return_value=fake):
        await remember_recording_status("g1", {"active": True, "elapsed_seconds": 12})

    key = recording_last_active_key("g1")
    memo = json.loads(fake.values[key])
    assert memo["payload"]["elapsed_seconds"] == 12
    assert memo["seen_at"]
    assert fake.ttls[key] == RECORDING_LAST_ACTIVE_TTL_SECONDS
    # The whole point: it outlives the key it is a memo of.
    assert RECORDING_LAST_ACTIVE_TTL_SECONDS > RECORDING_STATUS_TTL_SECONDS


async def test_an_inactive_payload_forgets_the_memo():
    """A bot that says it stopped has stopped. Keeping the memo would make a
    clean stop read as a recording that went quiet."""
    fake = _FakeRedis({recording_last_active_key("g1"): "{}"})
    with patch("app.redis_pool.client", return_value=fake):
        await remember_recording_status("g1", {"active": False})

    assert fake.deleted == [recording_last_active_key("g1")]


async def test_no_payload_at_all_leaves_the_memo_alone():
    """Absence is not evidence of a stop — it is the case the memo is for."""
    fake = _FakeRedis({recording_last_active_key("g1"): "{}"})
    with patch("app.redis_pool.client", return_value=fake):
        await remember_recording_status("g1", None)

    assert fake.deleted == []
    assert fake.values[recording_last_active_key("g1")] == "{}"


async def test_the_memo_reads_back_as_a_payload_and_a_time():
    seen = datetime(2026, 9, 21, 20, 30, tzinfo=timezone.utc)
    fake = _FakeRedis(
        {
            recording_last_active_key("g1"): json.dumps(
                {
                    "payload": {"active": True, "elapsed_seconds": 90},
                    "seen_at": seen.isoformat(),
                }
            )
        }
    )
    with patch("app.redis_pool.client", return_value=fake):
        payload, seen_at = await get_last_active_recording("g1")

    assert payload == {"active": True, "elapsed_seconds": 90}
    assert seen_at == seen


async def test_a_malformed_memo_is_ignored_rather_than_believed():
    fake = _FakeRedis({recording_last_active_key("g1"): "not json"})
    with patch("app.redis_pool.client", return_value=fake):
        assert await get_last_active_recording("g1") == (None, None)


async def test_reading_the_status_key_refreshes_the_memo():
    """The read paths are the only places the backend sees a payload, so they
    are where the memo has to be written."""
    fake = _FakeRedis(
        {recording_status_key("g1"): json.dumps({"active": True, "elapsed_seconds": 5})}
    )
    with patch("app.redis_pool.client", return_value=fake):
        payload = await get_cached_recording_status("g1")

    assert payload["elapsed_seconds"] == 5
    assert recording_last_active_key("g1") in fake.values
