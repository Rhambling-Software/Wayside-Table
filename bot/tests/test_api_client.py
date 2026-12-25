"""Tests for QuestBoardClient — HTTP calls, response parsing, 404 handling."""

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from questboard_bot.api_client import (
    ASK_TIMEOUT,
    BotMeta,
    BotSettingsResponse,
    LinkStatusResponse,
    NextSessionResponse,
    PlatformLinkResponse,
    QuestBoardApiError,
    QuestBoardClient,
    RecordingStarted,
    SessionSummaryResponse,
    SessionTimeslotsResponse,
    UpcomingSession,
    LinkedUser,
)


# ── Helpers ───────────────────────────────────────────────────────────────────


def _mock_resp(status_code: int, json_data=None):
    """Return a mock httpx response."""
    resp = MagicMock()
    resp.status_code = status_code
    resp.json = MagicMock(return_value=json_data or {})
    resp.raise_for_status = MagicMock()
    return resp


@pytest.fixture
def http():
    """Mock httpx.AsyncClient attached to the QuestBoardClient."""
    return AsyncMock()


@pytest.fixture
def client(http):
    c = QuestBoardClient("https://questboard.example.com", "test-key")
    c._http = http
    return c


SESSION_UUID = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
CAMPAIGN_UUID = uuid.UUID("11111111-2222-3333-4444-555555555555")
SLOT_UUID = uuid.UUID("aaaaaaaa-0000-0000-0000-000000000001")
NOW = datetime(2026, 4, 1, 19, 0, tzinfo=timezone.utc).isoformat()


# ── get_upcoming_sessions ─────────────────────────────────────────────────────


async def test_get_upcoming_sessions_empty(client, http):
    http.get.return_value = _mock_resp(200, [])
    result = await client.get_upcoming_sessions()
    http.get.assert_called_once_with("/api/bot/sessions/upcoming")
    assert result == []


async def test_get_upcoming_sessions_parses_items(client, http):
    http.get.return_value = _mock_resp(200, [
        {
            "session_id": str(SESSION_UUID),
            "campaign_id": str(CAMPAIGN_UUID),
            "campaign_name": "My Campaign",
            "title": "Session 1",
            "confirmed_time": NOW,
            "webhook_url": None,
        }
    ])
    result = await client.get_upcoming_sessions()
    assert len(result) == 1
    assert isinstance(result[0], UpcomingSession)
    assert result[0].session_id == SESSION_UUID
    assert result[0].campaign_name == "My Campaign"


# ── get_linked_users ──────────────────────────────────────────────────────────


async def test_get_linked_users(client, http):
    http.get.return_value = _mock_resp(200, [
        {
            "user_id": str(SESSION_UUID),
            "display_name": "Player One",
            "discord_user_id": "discord-111",
        }
    ])
    result = await client.get_linked_users(CAMPAIGN_UUID)
    http.get.assert_called_once_with(
        f"/api/bot/campaigns/{CAMPAIGN_UUID}/linked-users"
    )
    assert len(result) == 1
    assert isinstance(result[0], LinkedUser)
    assert result[0].discord_user_id == "discord-111"


# ── put_vote ──────────────────────────────────────────────────────────────────


async def test_put_vote(client, http):
    http.put.return_value = _mock_resp(200, {"ok": True})
    result = await client.put_vote(SESSION_UUID, SLOT_UUID, "discord-123", "yes")
    http.put.assert_called_once_with(
        f"/api/bot/sessions/{SESSION_UUID}/timeslots/{SLOT_UUID}/vote",
        json={"discord_user_id": "discord-123", "availability": "yes"},
    )
    assert result == {"ok": True}


# ── put_attendance ────────────────────────────────────────────────────────────


async def test_put_attendance(client, http):
    http.put.return_value = _mock_resp(200, {"attended": True})
    result = await client.put_attendance(SESSION_UUID, "discord-123", True)
    http.put.assert_called_once_with(
        f"/api/bot/sessions/{SESSION_UUID}/attendance/discord-123",
        json={"attended": True},
    )
    assert result == {"attended": True}


async def test_put_attendance_with_rsvp_maybe(client, http):
    """EX-023, D50: ❔ carries ``rsvp`` and never touches ``attended``."""
    http.put.return_value = _mock_resp(200, {"detail": "Attendance recorded"})
    await client.put_attendance(SESSION_UUID, "discord-123", rsvp="maybe")
    http.put.assert_called_once_with(
        f"/api/bot/sessions/{SESSION_UUID}/attendance/discord-123",
        json={"rsvp": "maybe"},
    )


async def test_withdraw_attendance(client, http):
    http.delete.return_value = _mock_resp(200, {"withdrawn": False})
    result = await client.withdraw_attendance(SESSION_UUID, "discord-123", "no")
    http.delete.assert_called_once_with(
        f"/api/bot/sessions/{SESSION_UUID}/attendance/discord-123",
        params={"answer": "no"},
    )
    assert result == {"withdrawn": False}


# ── post_reveal_message (O10) ─────────────────────────────────────────────────


async def test_post_reveal_message(client, http):
    http.post.return_value = _mock_resp(200, {"detail": "ok"})
    await client.post_reveal_message("reveal-1", "456", 999)
    http.post.assert_called_once_with(
        "/api/bot/reveals/reveal-1/message",
        json={"channel_id": "456", "message_id": "999"},
    )


# ── get_platform_link ─────────────────────────────────────────────────────────


async def test_get_platform_link_found(client, http):
    user_id = uuid.uuid4()
    http.get.return_value = _mock_resp(200, {
        "user_id": str(user_id),
        "display_name": "Test Player",
    })
    result = await client.get_platform_link("discord", "discord-456")
    assert isinstance(result, PlatformLinkResponse)
    assert result.user_id == user_id
    assert result.display_name == "Test Player"


async def test_get_platform_link_not_found_returns_none(client, http):
    http.get.return_value = _mock_resp(404)
    result = await client.get_platform_link("discord", "discord-999")
    assert result is None


# ── get_link_status ───────────────────────────────────────────────────────────


async def test_get_link_status_not_linked(client, http):
    http.get.return_value = _mock_resp(200, {"linked": False, "user_id": None})
    result = await client.get_link_status("some-token")
    assert isinstance(result, LinkStatusResponse)
    assert result.linked is False


async def test_get_link_status_linked(client, http):
    user_id = uuid.uuid4()
    http.get.return_value = _mock_resp(200, {"linked": True, "user_id": str(user_id)})
    result = await client.get_link_status("some-token")
    assert result.linked is True
    assert result.user_id == user_id


# ── get_next_session ──────────────────────────────────────────────────────────


async def test_get_next_session_found(client, http):
    http.get.return_value = _mock_resp(200, {
        "session_id": str(SESSION_UUID),
        "campaign_id": str(CAMPAIGN_UUID),
        "campaign_name": "Test Campaign",
        "game_system": "D&D 5e",
        "title": "Next Session",
        "confirmed_time": NOW,
    })
    result = await client.get_next_session("guild-123")
    http.get.assert_called_once_with(
        "/api/bot/guilds/guild-123/next-session", params={}
    )
    assert isinstance(result, NextSessionResponse)
    assert result.title == "Next Session"


async def test_get_next_session_not_found_returns_none(client, http):
    http.get.return_value = _mock_resp(404)
    result = await client.get_next_session("guild-999")
    assert result is None


# ── get_session_summary ───────────────────────────────────────────────────────


async def test_get_session_summary(client, http):
    http.get.return_value = _mock_resp(200, {
        "session_id": str(SESSION_UUID),
        "campaign_name": "Test Campaign",
        "title": "Epic Session",
        "confirmed_time": NOW,
        "summary": "The party won.",
        "session_notes": "GM notes.",
    })
    result = await client.get_session_summary(SESSION_UUID)
    assert isinstance(result, SessionSummaryResponse)
    assert result.summary == "The party won."


# ── delete_platform_link ──────────────────────────────────────────────────────


async def test_delete_platform_link_success(client, http):
    http.delete.return_value = _mock_resp(200)
    result = await client.delete_platform_link("discord-123")
    assert result is True


async def test_delete_platform_link_not_found_returns_false(client, http):
    http.delete.return_value = _mock_resp(404)
    result = await client.delete_platform_link("discord-999")
    assert result is False


# ── post_linking_token ────────────────────────────────────────────────────────


async def test_post_linking_token(client, http):
    http.post.return_value = _mock_resp(200, {"ok": True})
    result = await client.post_linking_token("tok-abc", "discord-123", "sam")
    http.post.assert_called_once_with(
        "/api/bot/linking-tokens",
        json={
            "token": "tok-abc",
            "discord_user_id": "discord-123",
            "discord_name": "sam",
        },
    )
    assert result == {"ok": True}


# ── post_audio_tracks ─────────────────────────────────────────────────────────


async def test_post_audio_tracks(client, http):
    http.post.return_value = _mock_resp(200, {"queued": True})
    session_dir = f"/audio/{SESSION_UUID}"
    result = await client.post_audio_tracks(
        SESSION_UUID, session_dir, "guild-1", "chan-1", 120
    )
    http.post.assert_called_once_with(
        f"/api/bot/sessions/{SESSION_UUID}/audio",
        json={
            "session_dir": session_dir,
            "guild_id": "guild-1",
            "channel_id": "chan-1",
            "duration_seconds": 120,
            # Additive (#114): defaults to an empty list when omitted.
            "uncaptured_member_ids": [],
        },
    )
    assert result == {"queued": True}


async def test_post_audio_tracks_with_uncaptured_members(client, http):
    """Silent-but-present members (#114) are forwarded to the backend."""
    http.post.return_value = _mock_resp(200, {"queued": True})
    session_dir = f"/audio/{SESSION_UUID}"
    await client.post_audio_tracks(
        SESSION_UUID, session_dir, "guild-1", "chan-1", 120,
        uncaptured_member_ids=["999", "1000"],
    )
    http.post.assert_called_once_with(
        f"/api/bot/sessions/{SESSION_UUID}/audio",
        json={
            "session_dir": session_dir,
            "guild_id": "guild-1",
            "channel_id": "chan-1",
            "duration_seconds": 120,
            "uncaptured_member_ids": ["999", "1000"],
        },
    )


async def test_post_audio_tracks_sends_t0_utc_when_known(client, http):
    """The recording's t0 on the wall clock (#1382) is additive: sent only when known."""
    http.post.return_value = _mock_resp(200, {"queued": True})
    session_dir = f"/audio/{SESSION_UUID}"
    await client.post_audio_tracks(
        SESSION_UUID, session_dir, "guild-1", "chan-1", 120, t0_utc=1_760_000_000.25
    )
    body = http.post.call_args.kwargs["json"]
    assert body["t0_utc"] == 1_760_000_000.25
    http.post.reset_mock()
    await client.post_audio_tracks(SESSION_UUID, session_dir, "guild-1", "chan-1", 120)
    assert "t0_utc" not in http.post.call_args.kwargs["json"]


# ── get_session_timeslots ─────────────────────────────────────────────────────


async def test_get_session_timeslots(client, http):
    http.get.return_value = _mock_resp(200, {
        "session_id": str(SESSION_UUID),
        "campaign_name": "Test Campaign",
        "game_system": "D&D 5e",
        "title": None,
        "description": None,
        "reminder_offsets_minutes": [60],
        "slots": [],
    })
    result = await client.get_session_timeslots(SESSION_UUID)
    http.get.assert_called_once_with(f"/api/bot/sessions/{SESSION_UUID}/timeslots")
    assert isinstance(result, SessionTimeslotsResponse)


# ── ask_question ──────────────────────────────────────────────────────────────


async def test_ask_question(client, http):
    http.post.return_value = _mock_resp(200, {"answer": "Yes.", "sessions_searched": 3})
    result = await client.ask_question("guild-1", "What happened last session?")
    http.post.assert_called_once_with(
        "/api/bot/guilds/guild-1/sessions/ask",
        json={"question": "What happened last session?"},
        timeout=ASK_TIMEOUT,
    )
    # Longer than the other calls: the answer waits for a language model.
    assert ASK_TIMEOUT.read > 300
    assert result["answer"] == "Yes."
    assert result["sessions_searched"] == 3


# ── get_bot_settings ──────────────────────────────────────────────────────────


async def test_get_bot_settings(client, http):
    http.get.return_value = _mock_resp(200, {
        "whisper_endpoint_url": "http://whisper:9000",
        "whisper_api_key": None,
        "llm_endpoint_url": None,
        "llm_api_key": None,
        "llm_model": "llama3",
    })
    result = await client.get_bot_settings()
    assert isinstance(result, BotSettingsResponse)
    assert result.whisper_endpoint_url == "http://whisper:9000"
    assert result.llm_model == "llama3"


# ── get_meta ──────────────────────────────────────────────────────────────────


async def test_get_meta(client, http):
    http.get.return_value = _mock_resp(
        200, {"app_version": "3.4.0", "bot_contract_version": 1}
    )
    result = await client.get_meta()
    http.get.assert_called_once_with("/api/bot/meta")
    assert isinstance(result, BotMeta)
    assert result.app_version == "3.4.0"
    assert result.bot_contract_version == 1


async def test_get_meta_raises_on_error(client, http):
    import httpx

    resp = _mock_resp(404)
    resp.raise_for_status = MagicMock(
        side_effect=httpx.HTTPStatusError(
            "404",
            request=httpx.Request("GET", "http://x/api/bot/meta"),
            response=httpx.Response(404),
        )
    )
    http.get.return_value = resp
    with pytest.raises(httpx.HTTPStatusError):
        await client.get_meta()


# ── close / context manager ───────────────────────────────────────────────────


async def test_close(client):
    client._http = AsyncMock()
    await client.close()
    client._http.aclose.assert_called_once()


async def test_context_manager():
    c = QuestBoardClient("https://questboard.example.com", "key")
    c._http = AsyncMock()
    async with c as entered:
        assert entered is c
    c._http.aclose.assert_called_once()


# ── post_recording_started (#731) ─────────────────────────────────────────────


async def test_post_recording_started_parses_the_session(client, http):
    http.post.return_value = _mock_resp(200, {
        "session_id": str(SESSION_UUID),
        "status": "in_progress",
        "started_at": NOW,
    })
    result = await client.post_recording_started(SESSION_UUID, "guild-1")
    http.post.assert_called_once_with(
        f"/api/bot/sessions/{SESSION_UUID}/recording-started",
        json={"guild_id": "guild-1"},
        params=None,
    )
    assert isinstance(result, RecordingStarted)
    assert result.status == "in_progress"


async def test_post_recording_started_dry_run_sends_the_query_param(client, http):
    """#843: a check-only call, made before the voice join, never flips."""
    http.post.return_value = _mock_resp(200, {
        "session_id": str(SESSION_UUID),
        "status": "confirmed",
        "started_at": None,
    })
    result = await client.post_recording_started(SESSION_UUID, "guild-1", dry_run=True)
    http.post.assert_called_once_with(
        f"/api/bot/sessions/{SESSION_UUID}/recording-started",
        json={"guild_id": "guild-1"},
        params={"dry_run": "true"},
    )
    assert result.status == "confirmed"


async def test_post_recording_started_is_none_on_an_older_backend(client, http):
    """FastAPI's bare "Not Found" is a route the backend does not have yet."""
    http.post.return_value = _mock_resp(404, {"detail": "Not Found"})
    assert await client.post_recording_started(SESSION_UUID, "guild-1") is None


async def test_post_recording_started_raises_for_a_session_it_does_not_know(client, http):
    http.post.return_value = _mock_resp(404, {"detail": "Wayside Table can't find that session. Check the link and try again."})
    with pytest.raises(QuestBoardApiError) as caught:
        await client.post_recording_started(SESSION_UUID, "guild-1")
    assert caught.value.status_code == 404


async def test_post_recording_started_raises_the_d10_refusal(client, http):
    http.post.return_value = _mock_resp(409, {
        "detail": "Recording is only for a session that is confirmed or being played."
    })
    with pytest.raises(QuestBoardApiError) as caught:
        await client.post_recording_started(SESSION_UUID, "guild-1")
    assert caught.value.status_code == 409
    assert caught.value.detail.startswith("Recording is only for")


# ── get_file (lane 8 PR 5, #734, §3.8, D61) ─────────────────────────────────

FILE_UUID = uuid.UUID("aaaaaaaa-0000-0000-0000-0000000000ff")


def _file_resp(status_code: int, content: bytes = b"", filename: str | None = None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.content = content
    resp.headers = (
        {"content-disposition": f'attachment; filename="{filename}"'}
        if filename
        else {}
    )
    resp.raise_for_status = MagicMock()
    return resp


async def test_get_file_returns_bytes_and_filename(client, http):
    http.get.return_value = _file_resp(200, b"%PDF-1.4 ...", filename="letter.pdf")
    result = await client.get_file(FILE_UUID)
    http.get.assert_called_once_with(f"/api/bot/files/{FILE_UUID}")
    assert result == (b"%PDF-1.4 ...", "letter.pdf")


@pytest.mark.parametrize(
    ("header", "name"),
    [
        ("attachment; filename*=utf-8''L%C3%A4rm%20%26%20Rauch.pdf", "Lärm & Rauch.pdf"),
        ("attachment; filename=\"x.pdf\"; filename*=UTF-8''%E5%9C%B0.png", "地.png"),
        ("attachment; filename=plain.pdf; size=3", "plain.pdf"),
        ("attachment; filename=\"a; b.pdf\"", "a; b.pdf"),
        ("attachment; filename=\"x.pdf\"; filename*=nonsense''%FF.pdf", "x.pdf"),
        ("attachment", "handout"),
    ],
)
async def test_get_file_reads_the_name_however_it_is_sent(client, http, header, name):
    http.get.return_value = _file_resp(200, b"x")
    http.get.return_value.headers = {"content-disposition": header}
    assert await client.get_file(FILE_UUID) == (b"x", name)


async def test_get_file_without_a_content_disposition_falls_back(client, http):
    http.get.return_value = _file_resp(200, b"hello")
    result = await client.get_file(FILE_UUID)
    assert result == (b"hello", "handout")


async def test_get_file_returns_none_on_404(client, http):
    """A revoked or deleted handout, or a bad id — not a transient failure."""
    http.get.return_value = _file_resp(404)
    assert await client.get_file(FILE_UUID) is None


async def test_get_file_raises_on_a_server_error(client, http):
    http.get.return_value = _mock_resp(500, {"detail": "boom"})
    with pytest.raises(QuestBoardApiError):
        await client.get_file(FILE_UUID)
