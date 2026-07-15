"""Tests for RecordingCog — /record start|stop and the audio pipeline."""

import asyncio
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch, call

import discord
import pytest

from questboard_bot.cogs.recording import HANDOFF_MARKER, RecordingCog, _RecordingSession


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture
def cog(bot):
    return RecordingCog(bot)


SESSION_UUID = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
SESSION_ID_STR = str(SESSION_UUID)


@pytest.fixture
def member_in_voice(interaction):
    """Interaction user is a Member with an active voice state."""
    member = MagicMock(spec=discord.Member)
    vc_channel = MagicMock()
    vc_channel.name = "General"
    member.voice = MagicMock()
    member.voice.channel = vc_channel
    interaction.user = member
    return interaction


@pytest.fixture
def mock_voice_client():
    vc = AsyncMock(spec=discord.VoiceClient)
    vc.stop_recording = MagicMock()
    vc.disconnect = AsyncMock()
    vc.listen = MagicMock()  # VoiceRecvClient method, not on base VoiceClient spec
    return vc


# ── /record start ─────────────────────────────────────────────────────────────


async def test_record_start_no_guild(cog, interaction):
    interaction.guild = None
    await cog.record_start(interaction, SESSION_ID_STR)
    interaction.response.send_message.assert_called_once()
    assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True


async def test_record_start_already_active(cog, interaction):
    cog._active[interaction.guild.id] = MagicMock()
    await cog.record_start(interaction, SESSION_ID_STR)
    interaction.response.send_message.assert_called_once()
    msg = interaction.response.send_message.call_args.args[0]
    assert "already in progress" in msg


async def test_record_start_already_starting(cog, interaction):
    cog._starting.add(interaction.guild.id)
    await cog.record_start(interaction, SESSION_ID_STR)
    interaction.response.send_message.assert_called_once()
    msg = interaction.response.send_message.call_args.args[0]
    assert "already in progress" in msg
    cog._starting.discard(interaction.guild.id)


async def test_record_start_invalid_session_id(cog, interaction):
    await cog.record_start(interaction, "not-a-uuid")
    interaction.response.send_message.assert_called_once()
    assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True


async def test_record_start_invalid_session_id_does_not_strand_guard(cog, interaction):
    await cog.record_start(interaction, "not-a-uuid")
    assert interaction.guild.id not in cog._starting

    # A subsequent start attempt must not be rejected by the (now-empty) guard.
    interaction.response.send_message.reset_mock()
    await cog.record_start(interaction, "still-not-a-uuid")
    msg = interaction.response.send_message.call_args.args[0]
    assert "already in progress" not in msg


async def test_record_start_user_not_in_voice(cog, interaction):
    # user is a Member but not in a voice channel.
    member = MagicMock(spec=discord.Member)
    member.voice = None
    interaction.user = member
    await cog.record_start(interaction, SESSION_ID_STR)
    interaction.response.send_message.assert_called_once()
    msg = interaction.response.send_message.call_args.args[0]
    assert "voice channel" in msg


async def test_record_start_user_not_in_voice_does_not_strand_guard(cog, interaction):
    member = MagicMock(spec=discord.Member)
    member.voice = None
    interaction.user = member
    await cog.record_start(interaction, SESSION_ID_STR)
    assert interaction.guild.id not in cog._starting

    # A subsequent start attempt must not be rejected by the (now-empty) guard.
    interaction.response.send_message.reset_mock()
    await cog.record_start(interaction, SESSION_ID_STR)
    msg = interaction.response.send_message.call_args.args[0]
    assert "already in progress" not in msg


async def test_record_start_user_not_member(cog, interaction):
    # user is a discord.User (no voice attribute in the Member sense).
    user = MagicMock(spec=discord.User)
    interaction.user = user
    await cog.record_start(interaction, SESSION_ID_STR)
    interaction.response.send_message.assert_called_once()


async def test_record_start_success(cog, bot, member_in_voice, mock_voice_client, tmp_path):
    bot.settings.audio_temp_dir = str(tmp_path)
    bot.settings.max_recording_hours = 6
    bot.api.get_session_timeslots.return_value = MagicMock(
        campaign_name="Test Campaign", game_system="D&D 5e"
    )

    voice_channel = member_in_voice.user.voice.channel
    voice_channel.connect = AsyncMock(return_value=mock_voice_client)

    with patch("questboard_bot.cogs.recording.asyncio.get_event_loop") as mock_loop:
        mock_loop.return_value.call_later = MagicMock(return_value=MagicMock())
        await cog.record_start(member_in_voice, SESSION_ID_STR)

    assert member_in_voice.guild.id in cog._active
    member_in_voice.followup.send.assert_called_once()
    embed = member_in_voice.followup.send.call_args.kwargs.get("embed")
    assert embed is not None
    assert "Recording started" in embed.title


async def test_record_start_removes_from_starting_on_error(cog, bot, member_in_voice, tmp_path):
    bot.settings.audio_temp_dir = str(tmp_path)
    bot.settings.max_recording_hours = 6
    bot.api.get_session_timeslots.side_effect = Exception("metadata fetch error")

    voice_channel = member_in_voice.user.voice.channel
    voice_channel.connect = AsyncMock(side_effect=discord.ClientException("cannot connect"))

    await cog.record_start(member_in_voice, SESSION_ID_STR)

    # guild_id should be cleaned up from _starting even on error.
    assert member_in_voice.guild.id not in cog._starting


# ── Authorization (#100) ──────────────────────────────────────────────────────


from questboard_bot.api_client import LinkedUser
from questboard_bot.cogs.recording import DENIED_NOT_AUTHORIZED, DENIED_UNVERIFIABLE


def _member(*, manage_guild: bool, user_id: int = 444333222111000999):
    member = MagicMock(spec=discord.Member)
    member.id = user_id
    member.guild_permissions = MagicMock()
    member.guild_permissions.manage_guild = manage_guild
    return member


async def test_denial_reason_allows_manage_guild(cog, interaction):
    interaction.user = _member(manage_guild=True)
    # Manage Server is sufficient on its own — no GM lookup needed.
    assert await cog._denial_reason(interaction) is None
    cog.bot.api.get_guild_gms.assert_not_called()


async def test_denial_reason_allows_linked_gm(cog, interaction):
    interaction.user = _member(manage_guild=False, user_id=555)
    cog.bot.api.get_guild_gms.return_value = [
        LinkedUser(user_id=uuid.uuid4(), display_name="GM", discord_user_id="555"),
    ]
    assert await cog._denial_reason(interaction) is None


async def test_denial_reason_denies_non_gm(cog, interaction):
    interaction.user = _member(manage_guild=False, user_id=999)
    cog.bot.api.get_guild_gms.return_value = [
        LinkedUser(user_id=uuid.uuid4(), display_name="GM", discord_user_id="555"),
    ]
    assert await cog._denial_reason(interaction) == DENIED_NOT_AUTHORIZED


async def test_denial_reason_denies_when_api_fails(cog, interaction):
    interaction.user = _member(manage_guild=False)
    cog.bot.api.get_guild_gms.side_effect = Exception("backend unreachable")
    # Fail closed, and with the message that tells the user a retry may help.
    assert await cog._denial_reason(interaction) == DENIED_UNVERIFIABLE


async def test_denial_reason_denies_when_no_campaign_linked(cog, interaction):
    interaction.user = _member(manage_guild=False)
    cog.bot.api.get_guild_gms.return_value = None  # 404 → guild has no campaign
    assert await cog._denial_reason(interaction) == DENIED_UNVERIFIABLE


async def test_record_start_denied_does_not_touch_state(cog, interaction):
    interaction.user = _member(manage_guild=False, user_id=999)
    cog.bot.api.get_guild_gms.return_value = []  # no GMs → not authorized

    await cog.record_start(interaction, SESSION_ID_STR)

    interaction.response.send_message.assert_called_once()
    assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True
    # The denial must land before any recording state is reserved.
    assert interaction.guild.id not in cog._starting
    assert interaction.guild.id not in cog._active


async def test_record_stop_denied_leaves_active_recording(cog, interaction):
    interaction.user = _member(manage_guild=False, user_id=999)
    cog.bot.api.get_guild_gms.return_value = []
    cog._active[interaction.guild.id] = MagicMock()  # a recording is running

    await cog.record_stop(interaction)

    interaction.response.send_message.assert_called_once()
    assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True
    # An unauthorized stop must not kill the in-progress recording.
    assert interaction.guild.id in cog._active


# ── /record stop ─────────────────────────────────────────────────────────────


async def test_record_stop_no_guild(cog, interaction):
    interaction.guild = None
    await cog.record_stop(interaction)
    interaction.response.send_message.assert_called_once()
    assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True


async def test_record_stop_no_active_recording(cog, interaction):
    await cog.record_stop(interaction)
    interaction.response.send_message.assert_called_once()
    msg = interaction.response.send_message.call_args.args[0]
    assert "No recording" in msg


async def test_record_stop_triggers_pipeline(cog, interaction, mock_voice_client, bot, tmp_path):
    rec = _RecordingSession(
        session_id=SESSION_UUID,
        session_title="Test",
        campaign_name="Camp",
        game_system=None,
        guild_id=str(interaction.guild.id),
        channel_id=str(interaction.channel_id),
        voice_client=mock_voice_client,
        sink=MagicMock(),
        text_channel=interaction.channel,
        audio_dir=tmp_path,
        started_at=0.0,
    )
    cog._active[interaction.guild.id] = rec

    with patch.object(cog, "_stop_recording", new_callable=AsyncMock) as mock_stop:
        await cog.record_stop(interaction)
        mock_stop.assert_called_once_with(interaction.guild.id, interaction.channel)


# ── _process pipeline ─────────────────────────────────────────────────────────


async def test_process_no_audio_sends_warning(cog, bot, channel, tmp_path):
    sink = MagicMock()
    sink.audio_data = {}  # No audio captured.

    rec = _RecordingSession(
        session_id=SESSION_UUID,
        session_title="Test",
        campaign_name="Camp",
        game_system=None,
        guild_id="12345",
        channel_id="99999",
        voice_client=MagicMock(),
        sink=sink,
        text_channel=channel,
        audio_dir=tmp_path,
        started_at=0.0,
    )

    await cog._process(rec, channel, 60)

    channel.send.assert_called_once()
    assert "No audio" in channel.send.call_args.args[0]


async def test_process_success(cog, bot, channel, tmp_path):
    # Set up fake audio data.
    fake_audio = MagicMock()
    fake_audio.getvalue.return_value = b"fake wav data"

    sink = MagicMock()
    sink.audio_data = {"123456": fake_audio}

    rec = _RecordingSession(
        session_id=SESSION_UUID,
        session_title="Test Session",
        campaign_name="Test Campaign",
        game_system=None,
        guild_id="12345",
        channel_id="99999",
        voice_client=MagicMock(),
        sink=sink,
        text_channel=channel,
        audio_dir=tmp_path,
        started_at=0.0,
    )

    async def fake_convert(input_path, output_path):
        output_path.write_bytes(b"fake 16khz wav")

    with patch("questboard_bot.cogs.recording.convert_to_whisper_wav", side_effect=fake_convert):
        await cog._process(rec, channel, 120)

    bot.api.post_audio_tracks.assert_called_once()
    call_kwargs = bot.api.post_audio_tracks.call_args.kwargs
    assert call_kwargs["session_id"] == SESSION_UUID
    assert call_kwargs["duration_seconds"] == 120
    assert str(SESSION_UUID) in call_kwargs["session_dir"]

    # Success embed posted.
    channel.send.assert_called_once()
    embed = channel.send.call_args.kwargs.get("embed")
    assert embed is not None
    assert "uploaded" in embed.title.lower()

    # Handoff marker written so the bot's own audio_temp sweep never touches
    # this now backend-owned directory.
    session_dir = tmp_path / str(SESSION_UUID)
    assert (session_dir / HANDOFF_MARKER).exists()


async def test_process_api_error_sends_warning(cog, bot, channel, tmp_path):
    fake_audio = MagicMock()
    fake_audio.getvalue.return_value = b"fake wav data"

    sink = MagicMock()
    sink.audio_data = {"123456": fake_audio}

    rec = _RecordingSession(
        session_id=SESSION_UUID,
        session_title="Test",
        campaign_name="Camp",
        game_system=None,
        guild_id="12345",
        channel_id="99999",
        voice_client=MagicMock(),
        sink=sink,
        text_channel=channel,
        audio_dir=tmp_path,
        started_at=0.0,
    )

    async def fake_convert(input_path, output_path):
        output_path.write_bytes(b"fake 16khz wav")

    bot.api.post_audio_tracks.side_effect = Exception("backend unreachable")

    with patch("questboard_bot.cogs.recording.convert_to_whisper_wav", side_effect=fake_convert):
        await cog._process(rec, channel, 60)

    channel.send.assert_called_once()
    assert "could not be submitted" in channel.send.call_args.args[0].lower()

    # No marker on a failed upload — the dir is a genuine orphan, still
    # subject to the bot's own age-gated sweep.
    session_dir = tmp_path / str(SESSION_UUID)
    assert not (session_dir / HANDOFF_MARKER).exists()


async def test_process_cleans_up_raw_wav_files(cog, bot, channel, tmp_path):
    fake_audio = MagicMock()
    fake_audio.getvalue.return_value = b"fake wav data"

    sink = MagicMock()
    sink.audio_data = {"123456": fake_audio}

    rec = _RecordingSession(
        session_id=SESSION_UUID,
        session_title="Test",
        campaign_name="Camp",
        game_system=None,
        guild_id="12345",
        channel_id="99999",
        voice_client=MagicMock(),
        sink=sink,
        text_channel=channel,
        audio_dir=tmp_path,
        started_at=0.0,
    )

    async def fake_convert(input_path, output_path):
        output_path.write_bytes(b"fake 16khz wav")

    with patch("questboard_bot.cogs.recording.convert_to_whisper_wav", side_effect=fake_convert):
        await cog._process(rec, channel, 60)

    # Raw _raw.wav files should be deleted; session subdir with converted WAVs remains.
    top_level = list(tmp_path.iterdir())
    assert not any(f.name.endswith("_raw.wav") for f in top_level), "Raw WAVs not cleaned up"
    assert len(top_level) == 1
    session_subdir = top_level[0]
    assert session_subdir.is_dir()
    assert session_subdir.name == str(SESSION_UUID)


# ── _auto_stop ────────────────────────────────────────────────────────────────


async def test_auto_stop_no_active_recording_is_noop(cog, channel):
    # Should not raise when guild is no longer active.
    await cog._auto_stop(99999, channel)
    channel.send.assert_not_called()


async def test_auto_stop_sends_message_and_stops(cog, channel, mock_voice_client, tmp_path):
    sink = MagicMock()
    sink.audio_data = {}  # Empty — just testing the stop flow.

    rec = _RecordingSession(
        session_id=SESSION_UUID,
        session_title="T",
        campaign_name="C",
        game_system=None,
        guild_id="12345",
        channel_id="99999",
        voice_client=mock_voice_client,
        sink=sink,
        text_channel=channel,
        audio_dir=tmp_path,
        started_at=0.0,
    )
    guild_id = 12345
    cog._active[guild_id] = rec

    await cog._auto_stop(guild_id, channel)

    # Announcement sent and recording removed from _active.
    channel.send.assert_called()
    assert guild_id not in cog._active
