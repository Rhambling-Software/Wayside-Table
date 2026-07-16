"""Tests for RecordingCog — /record start|stop and the audio pipeline."""

import asyncio
import uuid
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch, call

import discord
import pytest

from questboard_bot.cogs.recording import (
    HANDOFF_MARKER,
    PerUserPCMSink,
    RecordingCog,
    _RecordingSession,
)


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
    sink.audio_files = {}  # No audio captured.
    sink.close = MagicMock()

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
    # The sink has already streamed a raw 48 kHz stereo WAV to disk.
    raw_wav = tmp_path / f"{SESSION_UUID}_123456_raw.wav"
    raw_wav.write_bytes(b"RIFF....fake 48k stereo wav")

    sink = MagicMock()
    sink.audio_files = {123456: raw_wav}
    sink.close = MagicMock()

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

    # The finalize path closes the streaming writers and deletes the raw WAV.
    sink.close.assert_called_once()
    assert not raw_wav.exists()
    # Converted 16 kHz mono WAV landed in the session dir.
    assert (session_dir / "123456.wav").exists()


async def test_process_api_error_sends_warning(cog, bot, channel, tmp_path):
    raw_wav = tmp_path / f"{SESSION_UUID}_123456_raw.wav"
    raw_wav.write_bytes(b"RIFF....fake 48k stereo wav")

    sink = MagicMock()
    sink.audio_files = {123456: raw_wav}
    sink.close = MagicMock()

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
    raw_wav = tmp_path / f"{SESSION_UUID}_123456_raw.wav"
    raw_wav.write_bytes(b"RIFF....fake 48k stereo wav")

    sink = MagicMock()
    sink.audio_files = {123456: raw_wav}
    sink.close = MagicMock()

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
    sink.audio_files = {}  # Empty — just testing the stop flow.
    sink.close = MagicMock()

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


# ── PerUserPCMSink: streaming to disk (#82) ────────────────────────────────────
#
# The sink decodes Opus itself, so these tests patch discord.opus.Decoder with a
# fake that returns a fixed 20 ms stereo PCM frame. Every real packet therefore
# yields the same 3840-byte / 960-sample-frame payload, letting us assert exact
# on-disk frame counts and byte content without a native Opus codec.

# One 20 ms frame of 48 kHz stereo s16 PCM = 960 samples × 2 ch × 2 bytes.
_FRAME_BYTES = 960 * 2 * 2                 # 3840
_FRAMES_PER_PACKET = 960                   # WAV sample-frames per 20 ms packet
_SPEECH_FRAME = b"\x11\x22" * (960 * 2)    # non-zero, distinguishable from silence
_SILENCE_FRAME = bytes(_FRAME_BYTES)
# Any non-empty, non-DTX payload; content is irrelevant because decode is faked.
_REAL_PACKET = b"\xfc\x01\x02\x03"


class _FakeDecoder:
    """Stand-in for discord.opus.Decoder — decode() returns a fixed PCM frame."""

    def decode(self, opus_bytes, fec=False):
        return _SPEECH_FRAME


def _speaker(uid: int):
    m = MagicMock()
    m.id = uid
    return m


def _packet(opus_bytes):
    return SimpleNamespace(opus=opus_bytes)


def _read_wav(path: Path):
    with wave.open(str(path), "rb") as rf:
        params = (rf.getframerate(), rf.getnchannels(), rf.getsampwidth())
        nframes = rf.getnframes()
        data = rf.readframes(nframes)
    return params, nframes, data


def _make_sink(tmp_path):
    return PerUserPCMSink(tmp_path, SESSION_UUID)


async def test_sink_first_packet_writes_valid_wav(tmp_path):
    sink = _make_sink(tmp_path)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        sink.write(_speaker(111), _packet(_REAL_PACKET))
    sink.close()

    path = sink.audio_files[111]
    assert isinstance(path, Path) and path.exists()
    (rate, channels, width), nframes, data = _read_wav(path)
    assert (rate, channels, width) == (48_000, 2, 2)
    assert nframes == _FRAMES_PER_PACKET
    assert data == _SPEECH_FRAME


async def test_sink_late_joiner_gets_leading_silence(tmp_path):
    sink = _make_sink(tmp_path)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        # First speaker defines the session timeline: two 20 ms frames.
        sink.write(_speaker(111), _packet(_REAL_PACKET))
        sink.write(_speaker(111), _packet(_REAL_PACKET))
        # Second speaker joins late — must be padded with 2 frames of leading
        # silence to align, then their one speech frame.
        sink.write(_speaker(222), _packet(_REAL_PACKET))
    sink.close()

    _, nframes, data = _read_wav(sink.audio_files[222])
    assert nframes == _FRAMES_PER_PACKET * 3          # 2 silence + 1 speech
    assert data[: _FRAME_BYTES * 2] == _SILENCE_FRAME * 2
    assert data[_FRAME_BYTES * 2 :] == _SPEECH_FRAME


async def test_sink_dtx_packet_writes_one_silence_frame(tmp_path):
    sink = _make_sink(tmp_path)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        sink.write(_speaker(111), _packet(_REAL_PACKET))             # 1 speech frame
        sink.write(_speaker(111), _packet(PerUserPCMSink._OPUS_DTX))  # 1 silence frame
    sink.close()

    _, nframes, data = _read_wav(sink.audio_files[111])
    assert nframes == _FRAMES_PER_PACKET * 2
    assert data[:_FRAME_BYTES] == _SPEECH_FRAME
    assert data[_FRAME_BYTES:] == _SILENCE_FRAME


async def test_sink_gap_then_frames_for_late_joiner(tmp_path):
    # Combines the timeline mechanics: leading-silence padding on join, a DTX
    # silence frame, and speech frames — verify the total duration is exact.
    sink = _make_sink(tmp_path)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        for _ in range(3):
            sink.write(_speaker(111), _packet(_REAL_PACKET))   # timeline = 3 frames
        sink.write(_speaker(222), _packet(_REAL_PACKET))       # +3 silence, +1 speech
        sink.write(_speaker(222), _packet(PerUserPCMSink._OPUS_DTX))  # +1 silence
        sink.write(_speaker(222), _packet(_REAL_PACKET))       # +1 speech
    sink.close()

    _, nframes, data = _read_wav(sink.audio_files[222])
    assert nframes == _FRAMES_PER_PACKET * 6                   # 3 + 1 + 1 + 1
    assert data[: _FRAME_BYTES * 3] == _SILENCE_FRAME * 3      # leading silence
    assert data[_FRAME_BYTES * 3 : _FRAME_BYTES * 4] == _SPEECH_FRAME
    assert data[_FRAME_BYTES * 4 : _FRAME_BYTES * 5] == _SILENCE_FRAME  # DTX
    assert data[_FRAME_BYTES * 5 :] == _SPEECH_FRAME


async def test_sink_tracks_bytes_written_and_holds_no_buffer(tmp_path):
    sink = _make_sink(tmp_path)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        sink.write(_speaker(111), _packet(_REAL_PACKET))
        sink.write(_speaker(111), _packet(_REAL_PACKET))

        # Live progress is tracked while the writer is still open (no close yet).
        assert sink.bytes_written()[111] == _FRAME_BYTES * 2

    # No whole-session in-memory PCM buffer is retained anywhere.
    assert not hasattr(sink, "_buffers")
    assert all(isinstance(p, Path) for p in sink.audio_files.values())
    sink.close()


async def test_sink_close_is_idempotent(tmp_path):
    sink = _make_sink(tmp_path)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        sink.write(_speaker(111), _packet(_REAL_PACKET))
    sink.close()
    # A second close (e.g. cleanup() then _process()) must not raise.
    sink.close()
    _, nframes, _ = _read_wav(sink.audio_files[111])
    assert nframes == _FRAMES_PER_PACKET


async def test_sink_no_packets_produces_no_files(tmp_path):
    sink = _make_sink(tmp_path)
    sink.close()
    assert sink.audio_files == {}
    assert sink.bytes_written() == {}
