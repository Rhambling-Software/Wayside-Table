"""Test the bot (D124, #824, lane 10 PR 6): the bot's half.

A test is recorded exactly as a session is — the same sink, streaming each
speaker straight to disk with absolute placement against one t0, the same WAV
wrapping and ``speakers.json`` at stop — and differs only in where its audio
lives (``{audio_temp}/tests/{test_id}/``), what its status carries (``test_id``
and no ``session_id``), where it is handed over, and that its audio is never
kept. Crash recovery never looks in ``tests/``.
"""

import asyncio
import json
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest
from aiohttp.test_utils import TestClient, TestServer

from questboard_bot.api_client import QuestBoardApiError
from questboard_bot.cogs.recording import (
    HANDOFF_MARKER,
    NO_ONE_TO_TEST,
    TESTS_DIRNAME,
    PerUserPCMSink,
    RecordingCog,
    _RecordingSession,
    clear_abandoned_tests,
    group_raw_tracks,
    recover_interrupted_recordings,
)
from questboard_bot.main import _build_web_app, _cleanup_audio_temp
from questboard_bot.services.recording_status import build_recording_status

TEST_ID = uuid.UUID("12345678-1234-5678-1234-567812345678")
GUILD_ID = 777666555444333222
CAMPAIGN_CHANNEL_ID = 999888777666555444


@pytest.fixture
def cog(bot):
    return RecordingCog(bot)


@pytest.fixture
def voice_client():
    vc = AsyncMock(spec=discord.VoiceClient)
    vc.disconnect = AsyncMock()
    vc.listen = MagicMock()
    vc.stop_listening = MagicMock()
    vc.channel = SimpleNamespace(members=[])
    return vc


def _voice_channel(vc, *, name="The Accord", members=1):
    voice = MagicMock()
    voice.id = 555444333222111000
    voice.name = name
    voice.members = [MagicMock() for _ in range(members)]
    voice.connect = AsyncMock(return_value=vc)
    voice.send = AsyncMock()
    return voice


def _campaign_channel():
    ch = AsyncMock(spec=discord.TextChannel)
    ch.id = CAMPAIGN_CHANNEL_ID
    ch.send = AsyncMock()
    return ch


def _server(bot, voice, campaign_channel=None):
    guild = MagicMock(spec=discord.Guild)
    guild.id = GUILD_ID
    guild.afk_channel = None
    guild.voice_channels = [voice]
    guild.get_channel = MagicMock(
        side_effect=lambda cid: campaign_channel
        if campaign_channel is not None and cid == campaign_channel.id
        else None
    )
    guild.get_member = MagicMock(return_value=None)
    bot.get_guild.return_value = guild
    return guild


async def _start(cog, channel_id=CAMPAIGN_CHANNEL_ID, seconds=30):
    with patch("questboard_bot.cogs.recording.asyncio.get_event_loop") as loop:
        loop.return_value.call_later = MagicMock(return_value=MagicMock())
        result = await cog.start_test_from_api(
            TEST_ID,
            GUILD_ID,
            channel_id,
            seconds=seconds,
            campaign_name="The Amberwake Accord",
            started_by="Dana Whitlock",
        )
    return result, loop.return_value.call_later


def _announcement(target):
    embeds = [c.kwargs.get("embed") for c in target.send.await_args_list]
    return next((e for e in embeds if e is not None), None)


# ── Starting ─────────────────────────────────────────────────────────────────


async def test_a_test_is_announced_as_a_test_then_captured_under_tests(
    cog, bot, voice_client, tmp_path
):
    bot.settings.audio_temp_dir = str(tmp_path)
    voice = _voice_channel(voice_client)
    campaign_channel = _campaign_channel()
    _server(bot, voice, campaign_channel)

    with patch("questboard_bot.cogs.recording.save_active_recording") as saved:
        result, call_later = await _start(cog)

    embed = _announcement(campaign_channel)
    assert embed is not None
    # IS-447, in the one shape: the voice channel as a mention, which Discord
    # draws with its speaker icon and current name.
    assert embed.title == "● Recording a test · The Amberwake Accord"
    assert embed.description == (
        "Dana Whitlock is testing the bot in <#555444333222111000> for 30 seconds. "
        "Nothing from a test reaches the table."
    )
    assert result == {"voice_channel": "The Accord", "announced_in": "channel"}

    rec = cog._active[GUILD_ID]
    assert rec.test_id == TEST_ID and rec.session_id is None
    test_dir = tmp_path / TESTS_DIRNAME / str(TEST_ID)
    assert rec.audio_dir == test_dir and test_dir.is_dir()
    sink = voice_client.listen.call_args.args[0].sink
    assert isinstance(sink, PerUserPCMSink)
    assert sink._out_dir == test_dir
    # It stops itself after its thirty seconds, not the six-hour cap.
    assert call_later.call_args.args[0] == 30
    # Nothing is kept for a restart to explain (#393): a crashed test is the
    # backend sweep's to mark failed.
    saved.assert_not_called()
    assert GUILD_ID not in cog._starting
    cog._stop_status_publisher(GUILD_ID)


async def test_the_announcement_comes_before_the_capture(cog, bot, voice_client, tmp_path):
    order = []
    bot.settings.audio_temp_dir = str(tmp_path)
    voice = _voice_channel(voice_client)
    campaign_channel = _campaign_channel()
    campaign_channel.send.side_effect = lambda *a, **k: order.append("announce")
    voice_client.listen.side_effect = lambda *a, **k: order.append("listen")
    _server(bot, voice, campaign_channel)

    await _start(cog)

    assert order == ["announce", "listen"]
    cog._stop_status_publisher(GUILD_ID)


async def test_with_no_channel_it_is_announced_in_the_voice_chat(
    cog, bot, voice_client, tmp_path
):
    bot.settings.audio_temp_dir = str(tmp_path)
    voice = _voice_channel(voice_client)
    _server(bot, voice)

    result, _ = await _start(cog, channel_id=None)

    assert _announcement(voice) is not None
    assert result["announced_in"] == "voice_chat"
    cog._stop_status_publisher(GUILD_ID)


async def test_it_records_anyway_when_nobody_could_be_told(cog, bot, voice_client, tmp_path):
    """D171: a failed post never blocks the recording; the page warns on None."""
    bot.settings.audio_temp_dir = str(tmp_path)
    voice = _voice_channel(voice_client)
    voice.send.side_effect = discord.Forbidden(MagicMock(), "Missing Permissions")
    campaign_channel = _campaign_channel()
    campaign_channel.send.side_effect = discord.Forbidden(MagicMock(), "Missing Permissions")
    _server(bot, voice, campaign_channel)

    result, _ = await _start(cog)

    voice_client.listen.assert_called_once()
    assert result["announced_in"] is None
    assert cog._active[GUILD_ID].announced_in is None
    cog._stop_status_publisher(GUILD_ID)


async def test_nobody_in_voice_is_refused_in_words(cog, bot, voice_client, tmp_path):
    bot.settings.audio_temp_dir = str(tmp_path)
    voice = _voice_channel(voice_client, members=0)
    _server(bot, voice)

    with pytest.raises(RuntimeError, match=NO_ONE_TO_TEST):
        await _start(cog)

    voice.connect.assert_not_awaited()
    assert GUILD_ID not in cog._starting and GUILD_ID not in cog._active


async def test_a_server_already_recording_is_refused_and_says_whose_test(
    cog, bot, voice_client, tmp_path
):
    bot.settings.audio_temp_dir = str(tmp_path)
    _server(bot, _voice_channel(voice_client))
    cog._active[GUILD_ID] = SimpleNamespace(test_id=None, started_by=None)
    with pytest.raises(RuntimeError, match="A recording is already in progress"):
        await _start(cog)

    cog._active[GUILD_ID] = SimpleNamespace(test_id=uuid.uuid4(), started_by="Priya")
    with pytest.raises(RuntimeError, match="Priya is already testing the bot"):
        await _start(cog)
    # And a session start is refused in the same words while a test runs.
    with pytest.raises(RuntimeError, match="Priya is already testing the bot"):
        await cog.start_from_api(uuid.uuid4(), GUILD_ID, None)


@pytest.mark.parametrize("asked, used", [(1, 5), (30, 30), (9999, 120)])
async def test_the_length_is_bounded(cog, bot, voice_client, tmp_path, asked, used):
    bot.settings.audio_temp_dir = str(tmp_path)
    _server(bot, _voice_channel(voice_client))

    _, call_later = await _start(cog, seconds=asked)

    assert call_later.call_args.args[0] == used
    cog._stop_status_publisher(GUILD_ID)


# ── What it says while it runs ───────────────────────────────────────────────


def test_a_tests_status_carries_test_id_and_no_session_id(bot):
    sink = MagicMock()
    sink.BYTES_PER_SECOND = PerUserPCMSink.BYTES_PER_SECOND
    sink.bytes_written = MagicMock(return_value={1: 64_000})
    sink.speech_bytes_written = MagicMock(return_value={1: 32_000})
    member = SimpleNamespace(id=1, display_name="Dana", bot=False)
    quiet = SimpleNamespace(id=2, display_name="Marcus", bot=False)
    rec = SimpleNamespace(
        started_at=0.0,
        session_id=None,
        session_title="a test of the bot",
        campaign_name="The Amberwake Accord",
        sink=sink,
        voice_client=SimpleNamespace(channel=SimpleNamespace(members=[member, quiet])),
        announced_in="channel",
        test_id=TEST_ID,
        started_by="Dana Whitlock",
        test_seconds=30,
    )

    with patch("questboard_bot.services.recording_status.time.monotonic", return_value=18.0):
        status = build_recording_status(bot, rec)

    assert "session_id" not in status
    assert status["test_id"] == str(TEST_ID)
    assert status["started_by"] == "Dana Whitlock"
    assert status["campaign_name"] == "The Amberwake Accord"
    assert status["seconds"] == 30
    assert status["elapsed_seconds"] == 18
    assert [s["user_id"] for s in status["speakers"]] == ["1"]
    assert status["uncaptured_members"] == [{"user_id": "2", "display_name": "Marcus"}]


# ── Stopping and handing over ────────────────────────────────────────────────


class _FakeDecoder:
    def decode(self, opus_bytes, fec=False):
        return b"\x11\x22" * (960 * 2)


class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def _speak(sink, uid, clock, start, count):
    for i in range(count):
        clock.t = start + 0.02 * i
        sink.write(SimpleNamespace(id=uid), SimpleNamespace(opus=b"\xfc\x01\x02", packet=None))


def _captured_test(bot, tmp_path, channel):
    """A test with Dana speaking from 5 s, Marcus silent: the real sink, on a
    fake clock, writing where a test writes."""
    test_dir = tmp_path / TESTS_DIRNAME / str(TEST_ID)
    test_dir.mkdir(parents=True)
    clock = _Clock()
    sink = PerUserPCMSink(test_dir, TEST_ID, started_at=0.0, clock=clock)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        _speak(sink, 111, clock, 5.0, 100)  # two seconds of speech, 5 s in
        _speak(sink, 222, clock, 6.0, 2)  # a cough: below the speech floor
    rec = _RecordingSession(
        session_id=None,
        session_title="a test of the bot",
        campaign_name="The Amberwake Accord",
        game_system=None,
        guild_id=str(GUILD_ID),
        channel_id=str(channel.id),
        voice_client=MagicMock(),
        sink=sink,
        text_channel=channel,
        audio_dir=test_dir,
        started_at=0.0,
        announced_in="channel",
        test_id=TEST_ID,
        started_by="Dana Whitlock",
        test_seconds=30,
    )
    return rec, test_dir


async def test_stop_wraps_the_tracks_and_hands_them_over_like_a_session(
    cog, bot, channel, tmp_path
):
    bot.api.post_recording_test_audio = AsyncMock(return_value={"detail": "ok"})
    rec, test_dir = _captured_test(bot, tmp_path, channel)

    await cog._process_test(rec, channel, 30, ["333"])

    wav = test_dir / "111.wav"
    assert wav.exists()
    # Absolute placement survives into the WAV: 30 s of 16 kHz mono, with
    # Dana's speech five seconds in, not at the start (#320).
    import wave as _wave

    with _wave.open(str(wav)) as w:
        assert (w.getframerate(), w.getnchannels()) == (16_000, 1)
        assert w.getnframes() == 30 * 16_000
        w.setpos(0)
        assert w.readframes(16_000 * 4) == bytes(16_000 * 4 * 2)
    assert json.loads((test_dir / "speakers.json").read_text()) == {"111": "Unknown speaker 111"}
    assert (test_dir / HANDOFF_MARKER).exists()
    # No raw track left anywhere — not here, and never in the root.
    assert list(test_dir.glob("*_raw*")) == []
    assert group_raw_tracks(tmp_path) == {}

    kwargs = bot.api.post_recording_test_audio.await_args.kwargs
    assert kwargs["test_id"] == TEST_ID
    assert kwargs["path"] == str(test_dir)
    assert kwargs["guild_id"] == str(GUILD_ID)
    assert kwargs["duration_seconds"] == 30
    assert kwargs["stopped_early"] is False
    assert [s["discord_user_id"] for s in kwargs["speakers"]] == ["111"]
    assert kwargs["speakers"][0]["seconds"] == pytest.approx(2.0, abs=0.05)
    assert {s["discord_user_id"] for s in kwargs["silent"]} == {"222", "333"}
    # IS-448: one line, and nothing of what was said.
    finished = channel.send.await_args.kwargs["embed"]
    assert finished.title == "Test finished · The Amberwake Accord"
    assert finished.description == "The results are with Dana Whitlock in Wayside Table."


async def test_a_short_stop_says_it_was_stopped_early(cog, bot, channel, tmp_path):
    bot.api.post_recording_test_audio = AsyncMock(return_value={})
    rec, _ = _captured_test(bot, tmp_path, channel)

    await cog._process_test(rec, channel, 8, [])

    assert bot.api.post_recording_test_audio.await_args.kwargs["stopped_early"] is True


@pytest.mark.parametrize(
    "failure",
    [
        QuestBoardApiError(SimpleNamespace(status_code=404, request=None), "Wayside Table can't find that bot test. Check the link and try again."),
        ConnectionError("backend down"),
    ],
    ids=["closed-by-the-gm", "backend-down"],
)
async def test_a_handoff_that_does_not_land_deletes_the_audio(
    cog, bot, channel, tmp_path, failure
):
    """D150: a test's audio is never kept — not retried, not recovered."""
    bot.api.post_recording_test_audio = AsyncMock(side_effect=failure)
    rec, test_dir = _captured_test(bot, tmp_path, channel)

    await cog._process_test(rec, channel, 30, [])

    assert not test_dir.exists()
    channel.send.assert_awaited()


async def test_a_handoff_the_backend_already_has_is_left_to_it(cog, bot, channel, tmp_path):
    conflict = QuestBoardApiError(SimpleNamespace(status_code=409, request=None), "already")
    bot.api.post_recording_test_audio = AsyncMock(side_effect=conflict)
    rec, test_dir = _captured_test(bot, tmp_path, channel)

    await cog._process_test(rec, channel, 30, [])

    assert (test_dir / "111.wav").exists()


async def test_stopping_a_test_says_nothing_about_transcripts_and_hands_over(
    cog, bot, channel, tmp_path
):
    bot.api.post_recording_test_audio = AsyncMock(return_value={})
    rec, _ = _captured_test(bot, tmp_path, channel)
    rec.voice_client = AsyncMock()
    rec.voice_client.stop_listening = MagicMock()
    rec.voice_client.channel = SimpleNamespace(members=[])
    # Thirty seconds ago on the real clock; the sink keeps its own fake one.
    import time

    rec.started_at = time.monotonic() - 30
    cog._active[GUILD_ID] = rec

    with patch("questboard_bot.cogs.recording.clear_active_recording") as cleared:
        await cog._stop_recording(GUILD_ID, channel)
        await asyncio.sleep(0)
        for task in [t for t in asyncio.all_tasks() if t.get_name().startswith("process-test-")]:
            await task

    cleared.assert_not_called()
    sent = channel.send.await_args_list
    assert not any(c.args for c in sent)  # no plain "Processing transcript" line
    assert sent[-1].kwargs["embed"].title.startswith("Test finished · ")
    bot.api.post_recording_test_audio.assert_awaited_once()
    bot.api.post_audio_tracks.assert_not_called()


async def test_the_backend_can_stop_a_test_but_never_a_session_by_mistake(cog, channel):
    session = SimpleNamespace(test_id=None, text_channel=channel)
    cog._active[GUILD_ID] = session
    with pytest.raises(RuntimeError, match="That test isn't running."):
        await cog.stop_from_api(GUILD_ID, TEST_ID)
    assert cog._active[GUILD_ID] is session

    cog._active[GUILD_ID] = SimpleNamespace(test_id=TEST_ID, text_channel=channel)
    with patch.object(cog, "_stop_recording", AsyncMock()) as stop:
        await cog.stop_from_api(GUILD_ID, TEST_ID)
    stop.assert_awaited_once_with(GUILD_ID, channel)


async def test_record_stop_in_discord_stops_a_test_early(cog, interaction, channel):
    interaction.user.guild_permissions = SimpleNamespace(manage_guild=True)
    rec = SimpleNamespace(test_id=TEST_ID, started_by="Dana Whitlock", text_channel=channel)
    cog._active[interaction.guild.id] = rec

    with patch.object(cog, "_stop_recording", AsyncMock()) as stop:
        await cog.record_stop(interaction)

    stop.assert_awaited_once_with(interaction.guild.id, channel)
    message = interaction.followup.send.await_args.args[0]
    assert message == (
        "⏹️ Stopped the test early. The results are with Dana Whitlock in Wayside Table."
    )


async def test_the_end_of_its_time_stops_only_that_test(cog, channel):
    cog._active[GUILD_ID] = SimpleNamespace(test_id=uuid.uuid4(), text_channel=channel)
    with patch.object(cog, "_stop_recording", AsyncMock()) as stop:
        await cog._end_test(GUILD_ID, TEST_ID)
    stop.assert_not_awaited()


# ── Startup: recovery ignores tests/, the sweep clears abandoned ones ─────────


async def test_crash_recovery_never_looks_in_tests(bot, tmp_path):
    test_dir = tmp_path / TESTS_DIRNAME / str(TEST_ID)
    test_dir.mkdir(parents=True)
    raw = test_dir / f"{TEST_ID}_111_raw{PerUserPCMSink.RAW_SUFFIX}"
    raw.write_bytes(b"\x01\x02" * 64_000)
    bot.api.get_session_summary = AsyncMock()
    bot.api.post_audio_tracks = AsyncMock()

    counts = await recover_interrupted_recordings(bot, str(tmp_path))

    assert counts == {"sessions": 0, "recovered": 0, "failed": 0}
    bot.api.get_session_summary.assert_not_awaited()
    bot.api.post_audio_tracks.assert_not_awaited()


def test_the_startup_sweep_deletes_abandoned_test_audio_and_keeps_handed_over(tmp_path):
    tests = tmp_path / TESTS_DIRNAME
    abandoned = tests / str(uuid.uuid4())
    abandoned.mkdir(parents=True)
    (abandoned / "111.wav").write_bytes(b"RIFF" + b"\x01" * 100)
    handed = tests / str(TEST_ID)
    handed.mkdir()
    (handed / "111.wav").write_bytes(b"RIFF" + b"\x01" * 100)
    (handed / HANDOFF_MARKER).write_text(str(TEST_ID))

    assert clear_abandoned_tests(str(tmp_path)) == 1
    assert not abandoned.exists()
    assert handed.exists()


def test_the_session_sweep_never_takes_the_tests_directory_for_a_session(tmp_path):
    """Old enough and holding no WAV of its own, ``tests/`` looked like an empty
    session directory to the sweep — which would have deleted every test the
    backend was still transcribing."""
    import os
    import time

    handed = tmp_path / TESTS_DIRNAME / str(TEST_ID)
    handed.mkdir(parents=True)
    (handed / "111.wav").write_bytes(b"RIFF" + b"\x01" * 100)
    (handed / HANDOFF_MARKER).write_text(str(TEST_ID))
    old = time.time() - 7200
    os.utime(tmp_path / TESTS_DIRNAME, (old, old))

    _cleanup_audio_temp(str(tmp_path), min_age_minutes=60)

    assert handed.exists()


# ── The HTTP route ───────────────────────────────────────────────────────────


BOT_API_KEY = "test-bot-key-abcdef1234567890"


@pytest.fixture
def http_bot():
    b = MagicMock()
    b.settings = MagicMock()
    b.settings.bot_api_key = BOT_API_KEY
    return b


@pytest.fixture
async def client(http_bot):
    app = await _build_web_app(http_bot)
    async with TestClient(TestServer(app)) as c:
        yield c


def _cog(http_bot, result=None, error=None):
    cog = MagicMock()
    cog.start_test_from_api = AsyncMock(
        return_value=result or {"voice_channel": "The Accord", "announced_in": "channel"},
        side_effect=error,
    )
    cog.stop_from_api = AsyncMock()
    http_bot.get_cog.return_value = cog
    return cog


async def test_record_test_needs_the_key(client, http_bot):
    _cog(http_bot)
    resp = await client.post("/record/test", json={}, headers={"X-Bot-Key": "wrong"})
    assert resp.status == 401


async def test_record_test_starts_one(client, http_bot):
    cog = _cog(http_bot)

    resp = await client.post(
        "/record/test",
        json={
            "test_id": str(TEST_ID),
            "guild_id": str(GUILD_ID),
            "channel_id": str(CAMPAIGN_CHANNEL_ID),
            "seconds": 30,
            "campaign_name": "The Amberwake Accord",
            "started_by": "Dana Whitlock",
        },
        headers={"X-Bot-Key": BOT_API_KEY},
    )

    assert resp.status == 200
    assert await resp.json() == {
        "started": True,
        "voice_channel": "The Accord",
        "announced_in": "channel",
    }
    cog.start_test_from_api.assert_awaited_once_with(
        TEST_ID,
        GUILD_ID,
        CAMPAIGN_CHANNEL_ID,
        seconds=30,
        campaign_name="The Amberwake Accord",
        started_by="Dana Whitlock",
        chime_on=True,
    )


async def test_record_test_relays_a_refusal_as_409(client, http_bot):
    _cog(http_bot, error=RuntimeError(NO_ONE_TO_TEST))

    resp = await client.post(
        "/record/test",
        json={"test_id": str(TEST_ID), "guild_id": str(GUILD_ID), "seconds": 30},
        headers={"X-Bot-Key": BOT_API_KEY},
    )

    assert resp.status == 409
    assert await resp.json() == {"detail": NO_ONE_TO_TEST}


async def test_record_test_refuses_a_malformed_body(client, http_bot):
    _cog(http_bot)
    resp = await client.post(
        "/record/test",
        json={"test_id": "not-a-uuid", "guild_id": str(GUILD_ID)},
        headers={"X-Bot-Key": BOT_API_KEY},
    )
    assert resp.status == 400


async def test_record_stop_passes_a_test_id_through(client, http_bot):
    cog = _cog(http_bot)

    resp = await client.post(
        "/record/stop",
        json={"guild_id": str(GUILD_ID), "test_id": str(TEST_ID)},
        headers={"X-Bot-Key": BOT_API_KEY},
    )

    assert resp.status == 200
    cog.stop_from_api.assert_awaited_once_with(GUILD_ID, TEST_ID)


async def test_record_stop_without_a_test_id_is_unchanged(client, http_bot):
    cog = _cog(http_bot)

    resp = await client.post(
        "/record/stop", json={"guild_id": str(GUILD_ID)}, headers={"X-Bot-Key": BOT_API_KEY}
    )

    assert resp.status == 200
    cog.stop_from_api.assert_awaited_once_with(GUILD_ID)
