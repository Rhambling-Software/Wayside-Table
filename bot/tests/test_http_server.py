"""Tests for the aiohttp HTTP server and bot startup helpers in main.py."""

import io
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


async def test_record_status_includes_uncaptured_voice_members(mock_bot):
    captured = SimpleNamespace(id=100, display_name="Speaking Player", bot=False)
    silent = SimpleNamespace(id=200, display_name="Silent Player", bot=False)
    bot_member = SimpleNamespace(id=300, display_name="Quest Board", bot=True)
    audio = io.BytesIO()
    audio.write(bytes(192_000 * 12))

    rec = SimpleNamespace(
        session_id=uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"),
        session_title="Session One",
        started_at=0,
        sink=SimpleNamespace(audio_data={captured.id: audio}),
        voice_client=SimpleNamespace(
            channel=SimpleNamespace(members=[captured, silent, bot_member])
        ),
    )
    recording_cog = SimpleNamespace(_active={123: rec})
    mock_bot.get_cog.return_value = recording_cog
    mock_bot.get_user.return_value = captured
    mock_bot.user = SimpleNamespace(id=300)

    app = await _build_web_app(mock_bot)
    async with TestClient(TestServer(app)) as c:
        resp = await c.get(
            "/record/status?guild_id=123",
            headers={"X-Bot-Key": BOT_API_KEY},
        )

    assert resp.status == 200
    data = await resp.json()
    assert data["speakers"] == [
        {"display_name": "Speaking Player", "seconds_captured": 12}
    ]
    assert data["uncaptured_members"] == [
        {"display_name": "Silent Player"}
    ]
