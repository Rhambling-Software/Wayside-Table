"""Tests for the aiohttp HTTP server and bot startup helpers in main.py."""

import time
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from aiohttp.test_utils import TestClient, TestServer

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
            bytes_written=lambda: {111: 384_000},        # 2 s of track
            speech_bytes_written=lambda: {111: 192_000},  # 1 s of actual speech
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
        }
    ]
    assert data["uncaptured_members"] == [
        {"user_id": "222", "display_name": "Bryn"}
    ]
