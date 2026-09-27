"""What a restart does to a recording, and what the channel is told (#393).

#399 made the audio survive: raw capture tracks are converted and handed off
at the next start, and the sweep no longer deletes them. It could not make the
*explanation* survive, because everything needed to give one — which channel,
which session, what it was called — lived in a dict in the process that died.
The channel was left showing "🔴 Recording started" from four hours earlier
with no stop message, which reads exactly like the bot having eaten the
session.

These cover the announcement that closes that loop, and its three honest
outcomes.
"""

import asyncio
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from questboard_bot.cogs.recording import (
    HANDOFF_MARKER,
    RecordingCog,
    _RecordingSession,
    announce_interrupted_recordings,
    handed_off_dirs,
)

SESSION_UUID = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
SESSION_ID = str(SESSION_UUID)
GUILD_ID = 777666555444333222
CHANNEL_ID = 999888777666555444


def _said(send_call) -> str:
    """A post's text and its embed's words (the posts are embeds since lane 10)."""
    parts = [send_call.args[0] if send_call.args else ""]
    embed = send_call.kwargs.get("embed")
    if embed is not None:
        parts += [embed.title or "", embed.description or ""]
        parts += [f"{f.name} {f.value}" for f in embed.fields]
    return " ".join(p for p in parts if p)


@pytest.fixture
def cog(bot):
    return RecordingCog(bot)


def _state(**overrides) -> dict:
    state = {
        "guild_id": str(GUILD_ID),
        "session_id": SESSION_ID,
        "session_title": "The Sunken Tower",
        "channel_id": str(CHANNEL_ID),
        "started_at": 1_700_000_000.0,
    }
    state.update(overrides)
    return state


@pytest.fixture
def announced(bot, channel, tmp_path):
    """A bot with one persisted interrupted recording and a reachable channel."""
    bot.settings.redis_url = "redis://fake:6379/0"
    bot.settings.audio_temp_dir = str(tmp_path)
    bot.get_channel = MagicMock(return_value=channel)
    return bot


# ── The three outcomes ────────────────────────────────────────────────────────


async def test_it_says_the_audio_was_recovered(announced, channel, tmp_path):
    session_dir = tmp_path / SESSION_ID
    session_dir.mkdir()
    (session_dir / HANDOFF_MARKER).write_text(SESSION_ID)

    with patch(
        "questboard_bot.cogs.recording.load_all_active_recordings",
        AsyncMock(return_value=[_state()]),
    ), patch(
        "questboard_bot.cogs.recording.clear_active_recording", AsyncMock()
    ):
        posted = await announce_interrupted_recordings(announced, str(tmp_path))

    assert posted == 1
    message = _said(channel.send.call_args)
    # EX-015, in the one shape. D96: no promise of a summary "when ready".
    assert message.startswith("Recovered · The Sunken Tower")
    assert "I restarted during the session" in message
    assert "is being transcribed now" in message
    assert "ready" not in message


async def test_it_names_the_session_by_number_when_the_start_recorded_it(
    announced, channel, tmp_path
):
    with patch(
        "questboard_bot.cogs.recording.load_all_active_recordings",
        AsyncMock(return_value=[_state(session_number=14)]),
    ), patch(
        "questboard_bot.cogs.recording.clear_active_recording", AsyncMock()
    ):
        await announce_interrupted_recordings(announced, str(tmp_path))

    assert _said(channel.send.call_args).startswith("Nothing to recover · Session 14")


async def test_it_says_the_audio_is_safe_but_not_submitted_yet(
    announced, channel, tmp_path
):
    """A handoff that has not succeeded yet is not the same as a lost session."""
    (tmp_path / f"{SESSION_ID}_123456_raw.16k-mono.s16le").write_bytes(b"pcm" * 100)

    with patch(
        "questboard_bot.cogs.recording.load_all_active_recordings",
        AsyncMock(return_value=[_state()]),
    ), patch(
        "questboard_bot.cogs.recording.clear_active_recording", AsyncMock()
    ):
        await announce_interrupted_recordings(announced, str(tmp_path))

    message = _said(channel.send.call_args)
    assert message.startswith("Recovered, not yet sent · The Sunken Tower")
    assert "is safe" in message
    assert "I will keep trying" in message


async def test_it_admits_when_nothing_was_captured(announced, channel, tmp_path):
    with patch(
        "questboard_bot.cogs.recording.load_all_active_recordings",
        AsyncMock(return_value=[_state()]),
    ), patch(
        "questboard_bot.cogs.recording.clear_active_recording", AsyncMock()
    ):
        await announce_interrupted_recordings(announced, str(tmp_path))

    message = _said(channel.send.call_args)
    assert message.startswith("Nothing to recover · The Sunken Tower")
    assert "before anyone had spoken" in message
    assert "/record start" in message


async def test_the_message_never_carries_a_raw_exception(announced, channel, tmp_path):
    with patch(
        "questboard_bot.cogs.recording.load_all_active_recordings",
        AsyncMock(return_value=[_state()]),
    ), patch(
        "questboard_bot.cogs.recording.clear_active_recording", AsyncMock()
    ):
        await announce_interrupted_recordings(announced, str(tmp_path))

    message = _said(channel.send.call_args)
    assert "Traceback" not in message
    assert "Exception" not in message


# ── Housekeeping ──────────────────────────────────────────────────────────────


async def test_the_state_is_cleared_once_announced(announced, channel, tmp_path):
    cleared = AsyncMock()
    with patch(
        "questboard_bot.cogs.recording.load_all_active_recordings",
        AsyncMock(return_value=[_state()]),
    ), patch("questboard_bot.cogs.recording.clear_active_recording", cleared):
        await announce_interrupted_recordings(announced, str(tmp_path))

    cleared.assert_awaited_once()


async def test_a_channel_that_has_gone_away_is_not_retried_for_ever(
    announced, tmp_path
):
    """An undeliverable message will not become deliverable at the next restart."""
    announced.get_channel = MagicMock(return_value=None)
    announced.fetch_channel = AsyncMock(side_effect=Exception("unknown channel"))
    cleared = AsyncMock()

    with patch(
        "questboard_bot.cogs.recording.load_all_active_recordings",
        AsyncMock(return_value=[_state()]),
    ), patch("questboard_bot.cogs.recording.clear_active_recording", cleared):
        posted = await announce_interrupted_recordings(announced, str(tmp_path))

    assert posted == 0
    cleared.assert_awaited_once()


async def test_nothing_is_said_without_redis(bot, tmp_path):
    """A deployment with no Redis keeps the old silence; recovery still runs."""
    bot.settings.redis_url = ""
    assert await announce_interrupted_recordings(bot, str(tmp_path)) == 0


async def test_nothing_is_said_when_no_recording_was_interrupted(announced, tmp_path):
    with patch(
        "questboard_bot.cogs.recording.load_all_active_recordings",
        AsyncMock(return_value=[]),
    ):
        assert await announce_interrupted_recordings(announced, str(tmp_path)) == 0


def test_handed_off_dirs_finds_a_second_take(tmp_path):
    """Recording a session twice suffixes the directory (#397)."""
    take2 = tmp_path / f"{SESSION_ID}-take2"
    take2.mkdir()
    (take2 / HANDOFF_MARKER).write_text(SESSION_ID)

    assert handed_off_dirs(tmp_path, SESSION_ID) == [take2]


def test_handed_off_dirs_ignores_an_unacknowledged_directory(tmp_path):
    (tmp_path / SESSION_ID).mkdir()

    assert handed_off_dirs(tmp_path, SESSION_ID) == []


# ── /record stop after a restart ──────────────────────────────────────────────


async def test_stop_answers_honestly_after_a_restart(cog, bot, interaction):
    """"No recording is currently active" was true of the process, not the evening."""
    interaction.guild.id = GUILD_ID
    interaction.user.guild_permissions.manage_guild = True

    with patch(
        "questboard_bot.cogs.recording.load_active_recording",
        AsyncMock(return_value=_state()),
    ), patch("questboard_bot.cogs.recording.clear_active_recording", AsyncMock()):
        await cog.record_stop(interaction)

    message = interaction.response.send_message.call_args.args[0]
    assert "The Sunken Tower" in message
    assert "restarted" in message
    assert "No recording is currently active in this server." not in message


async def test_stop_still_says_nothing_is_active_when_nothing_was(cog, interaction):
    interaction.user.guild_permissions.manage_guild = True

    with patch(
        "questboard_bot.cogs.recording.load_active_recording",
        AsyncMock(return_value=None),
    ):
        await cog.record_stop(interaction)

    message = interaction.response.send_message.call_args.args[0]
    assert message == "No recording is currently active in this server."


# ── The live recording is persisted at all ────────────────────────────────────


async def test_stopping_clears_the_persisted_state(cog, bot, channel, tmp_path):
    voice_client = MagicMock()
    voice_client.disconnect = AsyncMock()
    rec = _RecordingSession(
        session_id=SESSION_UUID,
        session_title="The Sunken Tower",
        campaign_name="Camp",
        game_system=None,
        guild_id=str(GUILD_ID),
        channel_id=str(CHANNEL_ID),
        voice_client=voice_client,
        sink=MagicMock(),
        text_channel=channel,
        audio_dir=tmp_path,
        started_at=0.0,
    )
    cog._active[GUILD_ID] = rec
    cleared = AsyncMock()

    with patch(
        "questboard_bot.cogs.recording.clear_active_recording", cleared
    ), patch.object(cog, "_process", AsyncMock()):
        await cog._stop_recording(GUILD_ID, channel)
        await asyncio.sleep(0)  # let the pipeline task start and finish

    cleared.assert_awaited_once()
