"""Tests for the aiohttp HTTP server and bot startup helpers in main.py."""

import time
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from aiohttp.test_utils import TestClient, TestServer

from questboard_bot.cogs.recording import PerUserPCMSink
from questboard_bot.main import _build_web_app, _discord_bot_enabled


# ── Fixtures ──────────────────────────────────────────────────────────────────


BOT_API_KEY = "test-bot-key-abcdef1234567890"


@pytest.fixture
def mock_bot():
    b = MagicMock()
    b.settings = MagicMock()
    b.settings.bot_api_key = BOT_API_KEY
    b.dispatch = MagicMock()
    return b


@pytest.fixture
async def client(mock_bot):
    app = await _build_web_app(mock_bot)
    async with TestClient(TestServer(app)) as c:
        yield c


# ── GET /health ───────────────────────────────────────────────────────────────


async def test_health_returns_ok(client):
    resp = await client.get("/health")
    assert resp.status == 200
    data = await resp.json()
    assert data == {"status": "ok"}


async def test_app_has_explicit_client_max_size(mock_bot):
    app = await _build_web_app(mock_bot)
    assert app._client_max_size == 1024**2


def test_discord_bot_enabled_accepts_real_token():
    assert _discord_bot_enabled("real-token-value") is True


def test_discord_bot_enabled_rejects_blank_and_placeholder_tokens():
    assert _discord_bot_enabled("") is False
    assert _discord_bot_enabled("   ") is False
    assert _discord_bot_enabled("your-bot-token-here") is False


# ── POST /notify — authentication ─────────────────────────────────────────────


async def test_notify_no_key_returns_401(client):
    resp = await client.post("/notify", json={"event_type": "test"})
    assert resp.status == 401


async def test_notify_empty_key_returns_401(client):
    resp = await client.post(
        "/notify",
        json={"event_type": "test"},
        headers={"X-Bot-Key": ""},
    )
    assert resp.status == 401


async def test_notify_wrong_key_returns_401(client):
    resp = await client.post(
        "/notify",
        json={"event_type": "test"},
        headers={"X-Bot-Key": "definitely-wrong-key"},
    )
    assert resp.status == 401


async def test_notify_missing_key_when_bot_key_empty(mock_bot):
    """If bot_api_key is empty/falsy, all requests are rejected."""
    mock_bot.settings.bot_api_key = ""
    app = await _build_web_app(mock_bot)
    async with TestClient(TestServer(app)) as c:
        resp = await c.post(
            "/notify",
            json={"event_type": "test"},
            headers={"X-Bot-Key": ""},
        )
    assert resp.status == 401


# ── POST /notify — valid key dispatches event ─────────────────────────────────


async def test_notify_valid_key_returns_ok(client, mock_bot):
    payload = {"event_type": "test", "channel_id": "123456789", "session_id": "s1"}
    resp = await client.post(
        "/notify",
        json=payload,
        headers={"X-Bot-Key": BOT_API_KEY},
    )
    assert resp.status == 200
    data = await resp.json()
    assert data["detail"] == "ok"


async def test_notify_valid_key_dispatches_bot_notify_event(client, mock_bot):
    payload = {
        "event_type": "session_confirmed",
        "session_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "channel_id": "999888777",
        "guild_id": "111222333",
        "extra": {"title": "Test Session"},
    }
    await client.post(
        "/notify",
        json=payload,
        headers={"X-Bot-Key": BOT_API_KEY},
    )
    mock_bot.dispatch.assert_called_once_with("bot_notify", payload)


# ── POST /notify — invalid JSON ───────────────────────────────────────────────


async def test_notify_invalid_json_returns_400(client):
    resp = await client.post(
        "/notify",
        data="not json at all",
        headers={
            "X-Bot-Key": BOT_API_KEY,
            "Content-Type": "application/json",
        },
    )
    assert resp.status == 400


# ── GET /record/status ────────────────────────────────────────────────────────

async def test_record_status_includes_uncaptured_voice_members(client, mock_bot):
    guild_id = 123456

    captured_member = SimpleNamespace(id=111, display_name="Aster", bot=False)
    quiet_member = SimpleNamespace(id=222, display_name="Bryn", bot=False)
    bot_member = SimpleNamespace(id=333, display_name="Quest Board", bot=True)
    channel = SimpleNamespace(members=[captured_member, quiet_member, bot_member])
    rec = SimpleNamespace(
        session_id=uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"),
        session_title="The Door Opens",
        started_at=time.monotonic() - 10,
        voice_client=SimpleNamespace(channel=channel),
        # Track position (silence included) and decoded speech are reported
        # separately: since tracks are gap-filled against the session clock,
        # position tracks elapsed time for everyone and is the capture tripwire,
        # while speech still answers "is this person's mic reaching us?".
        sink=SimpleNamespace(
            BYTES_PER_SECOND=PerUserPCMSink.BYTES_PER_SECOND,
            bytes_written=lambda: {111: 64_000},         # 2 s of track
            speech_bytes_written=lambda: {111: 32_000},  # 1 s of actual speech
        ),
    )
    mock_bot.get_cog.return_value = SimpleNamespace(_active={guild_id: rec})

    resp = await client.get(
        f"/record/status?guild_id={guild_id}",
        headers={"X-Bot-Key": BOT_API_KEY},
    )

    assert resp.status == 200
    data = await resp.json()
    assert data["active"] is True
    assert data["speakers"] == [
        {
            "user_id": "111",
            "display_name": "Aster",
            "seconds_captured": 1,
            "track_seconds": 2,
            # Still in the voice channel (#731): "4 of 5 here" counts them.
            "in_channel": True,
        }
    ]
    assert data["uncaptured_members"] == [
        {"user_id": "222", "display_name": "Bryn"}
    ]


# ── POST /test-channel — the GM's per-field channel test (#369) ───────────────
#
# The button this serves used to publish a Redis event and report success on the
# publish, which is the same lie as the silent black hole in #369: publishing
# always works, and a wrong channel ID fails well after it. This path resolves
# the channel and posts before answering, so "sent" means sent.


async def test_test_channel_requires_the_bot_key(client):
    resp = await client.post("/test-channel", json={"channel_id": "1"})
    assert resp.status == 401


async def test_test_channel_requires_a_channel_id(client):
    resp = await client.post(
        "/test-channel", json={}, headers={"X-Bot-Key": BOT_API_KEY}
    )
    assert resp.status == 400


async def test_test_channel_reports_a_successful_post(client, mock_bot):
    from unittest.mock import AsyncMock

    cog = MagicMock()
    cog._resolve_channel = AsyncMock(return_value=("#chan", None))
    cog._handle_test = AsyncMock()
    mock_bot.get_cog.return_value = cog

    resp = await client.post(
        "/test-channel",
        json={"channel_id": "999888777666555444"},
        headers={"X-Bot-Key": BOT_API_KEY},
    )

    assert resp.status == 200
    assert (await resp.json())["ok"] is True
    cog._handle_test.assert_awaited_once()


async def test_test_channel_reports_why_it_failed(client, mock_bot):
    from unittest.mock import AsyncMock

    from questboard_bot.cogs.notifications import ChannelFailure

    cog = MagicMock()
    cog._resolve_channel = AsyncMock(
        return_value=(None, ChannelFailure("forbidden", "No View Channel permission."))
    )
    cog._handle_test = AsyncMock()
    mock_bot.get_cog.return_value = cog

    resp = await client.post(
        "/test-channel",
        json={"channel_id": "999888777666555444"},
        headers={"X-Bot-Key": BOT_API_KEY},
    )

    body = await resp.json()
    assert body["ok"] is False
    assert body["reason"] == "forbidden"
    assert "View Channel" in body["message"]
    cog._handle_test.assert_not_awaited()


async def test_test_channel_reports_a_channel_it_cannot_post_in(client, mock_bot):
    """Resolution succeeding is not the same as the message arriving."""
    from unittest.mock import AsyncMock

    import discord

    cog = MagicMock()
    cog._resolve_channel = AsyncMock(return_value=("#chan", None))
    cog._handle_test = AsyncMock(
        side_effect=discord.Forbidden(MagicMock(), "Missing Permissions")
    )
    mock_bot.get_cog.return_value = cog

    resp = await client.post(
        "/test-channel",
        json={"channel_id": "999888777666555444"},
        headers={"X-Bot-Key": BOT_API_KEY},
    )

    body = await resp.json()
    assert body["ok"] is False
    assert body["reason"] == "cannot_send"


# ── POST /record/start — a campaign with no channel (#839) ────────────────────
# A newer backend leaves channel_id out when the campaign has none; an older
# one sends "0". Both mean "no channel": the recording is announced in the
# voice channel's chat instead, which only start_from_api can know.


def _recording_cog(mock_bot, result=None, error=None):
    from unittest.mock import AsyncMock

    cog = MagicMock()
    cog.start_from_api = AsyncMock(
        return_value=result or {"voice_channel": "The Lantern Room", "announced_in": "voice_chat"},
        side_effect=error,
    )
    mock_bot.get_cog.return_value = cog
    return cog


@pytest.mark.parametrize(
    "body_extra",
    [{}, {"channel_id": None}, {"channel_id": ""}, {"channel_id": "0"}],
    ids=["omitted", "null", "empty", "zero"],
)
async def test_record_start_without_a_channel_passes_none(client, mock_bot, body_extra):
    cog = _recording_cog(mock_bot)
    session_id = str(uuid.uuid4())

    resp = await client.post(
        "/record/start",
        json={"session_id": session_id, "guild_id": "777666555444333222", **body_extra},
        headers={"X-Bot-Key": BOT_API_KEY},
    )

    assert resp.status == 200
    body = await resp.json()
    assert body["started"] is True
    assert body["announced_in"] == "voice_chat"
    cog.start_from_api.assert_awaited_once_with(
        uuid.UUID(session_id), 777666555444333222, None
    )


async def test_record_start_passes_a_real_channel_through(client, mock_bot):
    cog = _recording_cog(mock_bot, {"voice_channel": "Tavern", "announced_in": "channel"})
    session_id = str(uuid.uuid4())

    resp = await client.post(
        "/record/start",
        json={
            "session_id": session_id,
            "guild_id": "777666555444333222",
            "channel_id": "999888777666555444",
        },
        headers={"X-Bot-Key": BOT_API_KEY},
    )

    assert resp.status == 200
    cog.start_from_api.assert_awaited_once_with(
        uuid.UUID(session_id), 777666555444333222, 999888777666555444
    )


async def test_record_start_relays_an_unannounced_refusal_as_409(client, mock_bot):
    refusal = "I couldn't announce the recording, so I haven't started it."
    _recording_cog(mock_bot, error=RuntimeError(refusal))

    resp = await client.post(
        "/record/start",
        json={"session_id": str(uuid.uuid4()), "guild_id": "777666555444333222"},
        headers={"X-Bot-Key": BOT_API_KEY},
    )

    assert resp.status == 409
    assert (await resp.json()) == {"detail": refusal}
