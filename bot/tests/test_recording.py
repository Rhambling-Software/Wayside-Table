"""Tests for RecordingCog — /record start|stop and the audio pipeline."""

import asyncio
import json
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch, call

import discord
import pytest

import questboard_bot.cogs.recording
from questboard_bot.cogs.recording import (
    FULL,
    HANDOFF_MARKER,
    RECORDING_MANIFEST,
    STOPPING_RECEIPT,
    PerUserPCMSink,
    RecordingCog,
    _RecordingSession,
)
from questboard_bot.services.recording_status import (
    build_recording_status,
    unknown_speaker_label,
)


def _said(send_call) -> str:
    """Everything a post says: its text, and its embed's title, description,
    fields and footer (the recording posts are embeds since lane 10)."""
    parts = [send_call.args[0] if send_call.args else ""]
    parts.append(send_call.kwargs.get("content") or "")
    embed = send_call.kwargs.get("embed")
    if embed is not None:
        parts += [embed.title or "", embed.description or ""]
        parts += [f"{f.name} {f.value}" for f in embed.fields]
        if embed.footer and embed.footer.text:
            parts.append(embed.footer.text)
    return " ".join(p for p in parts if p)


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


# ── The limit on recordings at once (D423) ───────────────────────────────────


def _others_recording(cog, n):
    cog._active.update({900 + i: MagicMock() for i in range(n)})


async def test_record_start_is_refused_when_the_bot_is_full(cog, bot, interaction):
    bot.settings.max_recordings_at_once = 2
    _others_recording(cog, 2)

    await cog.record_start(interaction, SESSION_ID_STR)

    interaction.response.send_message.assert_awaited_once_with(FULL, ephemeral=True)
    assert interaction.guild.id not in cog._starting
    assert len(cog._active) == 2


async def test_the_web_page_is_told_when_the_bot_is_full(cog, bot):
    bot.settings.max_recordings_at_once = 1
    _others_recording(cog, 1)
    bot.get_guild.return_value = MagicMock(id=1)

    with pytest.raises(RuntimeError, match="as many games as it can"):
        await cog.start_from_api(uuid.uuid4(), 1, None)
    with pytest.raises(RuntimeError, match="as many games as it can"):
        await cog.start_test_from_api(
            uuid.uuid4(), 1, None, seconds=30, campaign_name="x", started_by="y"
        )


@pytest.mark.parametrize(
    "limit, active, starting, full",
    [
        (0, 50, 0, False),
        (-1, 50, 0, False),
        (3, 2, 0, False),
        (3, 3, 0, True),
        (3, 2, 1, True),
        # Lowered while more are running: those go on, and no new one starts.
        (1, 3, 0, True),
    ],
)
def test_what_counts_as_full(cog, bot, limit, active, starting, full):
    bot.settings.max_recordings_at_once = limit
    _others_recording(cog, active)
    cog._starting.update(range(starting))
    assert cog._is_full() is full


def test_a_recording_just_begun_is_counted_once(cog, bot):
    """For a moment a start is in both, before it leaves ``_starting``."""
    bot.settings.max_recordings_at_once = 2
    _others_recording(cog, 1)
    cog._starting.add(900)
    assert cog._is_full() is False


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
        campaign_name="Test Campaign", game_system="D&D 5e", title="The Sunken Tower",
        number=14,
    )

    voice_channel = member_in_voice.user.voice.channel
    voice_channel.connect = AsyncMock(return_value=mock_voice_client)
    voice_channel.id = 5550001
    member_in_voice.user.display_name = "Dana"

    with patch("questboard_bot.cogs.recording.asyncio.get_event_loop") as mock_loop:
        mock_loop.return_value.call_later = MagicMock(return_value=MagicMock())
        await cog.record_start(member_in_voice, SESSION_ID_STR)

    assert member_in_voice.guild.id in cog._active
    # The announcement goes to the channel, not the (now ephemeral) followup
    # (#843), so it stays visible to the whole table.
    member_in_voice.channel.send.assert_called_once()
    embed = member_in_voice.channel.send.call_args.kwargs.get("embed")
    assert embed is not None
    # EX-010, in the one shape: who, and the voice channel as a mention.
    assert embed.title == "● Recording · Session 14 · The Sunken Tower"
    assert embed.description == (
        "Dana has started recording in <#5550001>. Each voice is kept as its own track."
    )
    # D158: the status line says a recording runs, and nothing more.
    bot.change_presence.assert_awaited()
    activity = bot.change_presence.await_args.kwargs["activity"]
    assert activity.name == "Recording · /help"
    # The deferred interaction still gets a private answer, or Discord leaves
    # "thinking…" on the GM's screen forever (#843).
    member_in_voice.followup.send.assert_called_once()
    assert member_in_voice.followup.send.call_args.kwargs.get("ephemeral") is True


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
    sink.speech_bytes_written = MagicMock(
        return_value={uid: 1_920_000 for uid in sink.audio_files}
    )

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
    # EX-014: "Nothing recorded · …", in the one shape.
    assert _said(channel.send.call_args).startswith("Nothing recorded · Test")


async def test_process_success(cog, bot, channel, tmp_path):
    # The sink has already streamed a raw 48 kHz stereo WAV to disk.
    raw_wav = tmp_path / f"{SESSION_UUID}_123456_raw.s16le"
    raw_wav.write_bytes(b"fake headerless 48k stereo s16le")

    sink = MagicMock()
    sink.audio_files = {123456: raw_wav}
    sink.close = MagicMock()
    sink.speech_bytes_written = MagicMock(
        return_value={uid: 1_920_000 for uid in sink.audio_files}
    )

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
        started_utc=1_760_000_000.5,
    )

    async def fake_convert(input_path, output_path, **kwargs):
        output_path.write_bytes(b"fake 16khz wav")

    with patch("questboard_bot.cogs.recording.convert_to_whisper_wav", side_effect=fake_convert):
        await cog._process(rec, channel, 120)

    bot.api.post_audio_tracks.assert_called_once()
    call_kwargs = bot.api.post_audio_tracks.call_args.kwargs
    assert call_kwargs["session_id"] == SESSION_UUID
    assert call_kwargs["duration_seconds"] == 120
    # The wall-clock t0 taken beside the monotonic one rides on the handoff (#1382).
    assert call_kwargs["t0_utc"] == 1_760_000_000.5
    # ...and in the manifest, so a retry after a failed post sends the same t0.
    manifest = json.loads((Path(call_kwargs["session_dir"]) / ".recording.json").read_text())
    assert manifest["t0_utc"] == 1_760_000_000.5
    assert str(SESSION_UUID) in call_kwargs["session_dir"]

    # Success embed posted.
    channel.send.assert_called_once()
    embed = channel.send.call_args.kwargs.get("embed")
    assert embed is not None
    # EX-014: "Recording saved · …: One voice, 2 minutes."
    assert embed.title == "Recording saved · Test Session"
    assert embed.description.startswith("One voice, 2 minutes. Wayside Table has it")

    # Handoff marker written so the bot's own audio_temp sweep never touches
    # this now backend-owned directory.
    session_dir = tmp_path / str(SESSION_UUID)
    assert (session_dir / HANDOFF_MARKER).exists()

    # The finalize path closes the streaming writers and deletes the raw WAV.
    sink.close.assert_called_once()
    assert not raw_wav.exists()
    # Converted 16 kHz mono WAV landed in the session dir.
    assert (session_dir / "123456.wav").exists()


def _rec_for(tmp_path, channel, sink):
    return _RecordingSession(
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


async def test_process_does_not_overwrite_an_earlier_take(cog, bot, channel, tmp_path):
    """A second recording of one session must not destroy the first's audio (#397).

    "Part 2 after the break" is the obvious way for a GM to record the same
    session twice, and the loss was unrecoverable — no reprocess could bring
    part 1 back once its WAVs were gone.
    """
    existing = tmp_path / str(SESSION_UUID)
    existing.mkdir()
    (existing / "123456.wav").write_bytes(b"the first take, already converted")

    raw = tmp_path / f"{SESSION_UUID}_123456_raw.s16le"
    raw.write_bytes(b"fake headerless 48k stereo s16le")
    sink = MagicMock()
    sink.audio_files = {123456: raw}
    sink.close = MagicMock()
    sink.speech_bytes_written = MagicMock(
        return_value={uid: 1_920_000 for uid in sink.audio_files}
    )

    async def fake_convert(input_path, output_path, **kwargs):
        output_path.write_bytes(b"the second take")

    with patch("questboard_bot.cogs.recording.convert_to_whisper_wav", side_effect=fake_convert):
        await cog._process(_rec_for(tmp_path, channel, sink), channel, 60)

    # The first take is untouched...
    assert (existing / "123456.wav").read_bytes() == b"the first take, already converted"
    # ...and the second landed beside it.
    take2 = tmp_path / f"{SESSION_UUID}-take2"
    assert (take2 / "123456.wav").read_bytes() == b"the second take"

    submitted = bot.api.post_audio_tracks.call_args.kwargs["session_dir"]
    assert submitted.endswith("-take2")


async def test_process_reports_a_refused_resubmission_as_preserved_not_failed(
    cog, bot, channel, tmp_path
):
    """A 409 is a deliberate refusal, not an outage — say so (#397)."""
    from questboard_bot.api_client import AudioAlreadySubmittedError

    raw = tmp_path / f"{SESSION_UUID}_123456_raw.s16le"
    raw.write_bytes(b"fake headerless 48k stereo s16le")
    sink = MagicMock()
    sink.audio_files = {123456: raw}
    sink.close = MagicMock()
    sink.speech_bytes_written = MagicMock(
        return_value={uid: 1_920_000 for uid in sink.audio_files}
    )

    bot.api.post_audio_tracks.side_effect = AudioAlreadySubmittedError(
        "This session already has a transcript."
    )

    async def fake_convert(input_path, output_path, **kwargs):
        output_path.write_bytes(b"fake 16khz wav")

    with patch("questboard_bot.cogs.recording.convert_to_whisper_wav", side_effect=fake_convert):
        await cog._process(_rec_for(tmp_path, channel, sink), channel, 60)

    message = _said(channel.send.call_args)
    assert message.startswith("Not sent again · Test")
    assert "already has a transcript" in message
    assert "I kept this recording but didn't send it" in message
    # Must not read as a transient failure the GM should retry.
    assert "did not answer" not in message

    # No handoff marker: the backend does not own this directory.
    assert not (tmp_path / str(SESSION_UUID) / HANDOFF_MARKER).exists()


async def test_process_prefers_the_guild_nickname_for_speaker_names(
    cog, bot, channel, tmp_path
):
    """speakers.json should use the server nickname, not the global name (#344).

    A player whose nickname is their character name loses that identity if we
    fall back to the global name — and the live recording dashboard already
    resolves the guild member first, so the name the GM saw during the session
    would not match the one in the transcript.
    """
    raw = tmp_path / f"{SESSION_UUID}_123456_raw.s16le"
    raw.write_bytes(b"fake headerless 48k stereo s16le")

    member = SimpleNamespace(display_name="Kira")           # server nickname
    global_user = SimpleNamespace(display_name="ash_2001")  # global handle
    guild = MagicMock()
    guild.get_member = MagicMock(return_value=member)
    bot.get_guild = MagicMock(return_value=guild)
    bot.get_user = MagicMock(return_value=global_user)

    sink = MagicMock()
    sink.audio_files = {123456: raw}
    sink.close = MagicMock()
    sink.speech_bytes_written = MagicMock(
        return_value={uid: 1_920_000 for uid in sink.audio_files}
    )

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

    async def fake_convert(input_path, output_path, **kwargs):
        output_path.write_bytes(b"fake 16khz wav")

    with patch("questboard_bot.cogs.recording.convert_to_whisper_wav", side_effect=fake_convert):
        await cog._process(rec, channel, 60)

    speakers = json.loads((tmp_path / str(SESSION_UUID) / "speakers.json").read_text())
    assert speakers == {"123456": "Kira"}


async def test_process_falls_back_to_the_global_name_outside_a_guild(
    cog, bot, channel, tmp_path
):
    raw = tmp_path / f"{SESSION_UUID}_123456_raw.s16le"
    raw.write_bytes(b"fake headerless 48k stereo s16le")

    bot.get_guild = MagicMock(return_value=None)
    bot.get_user = MagicMock(return_value=SimpleNamespace(display_name="ash_2001"))

    sink = MagicMock()
    sink.audio_files = {123456: raw}
    sink.close = MagicMock()
    sink.speech_bytes_written = MagicMock(
        return_value={uid: 1_920_000 for uid in sink.audio_files}
    )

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

    async def fake_convert(input_path, output_path, **kwargs):
        output_path.write_bytes(b"fake 16khz wav")

    with patch("questboard_bot.cogs.recording.convert_to_whisper_wav", side_effect=fake_convert):
        await cog._process(rec, channel, 60)

    speakers = json.loads((tmp_path / str(SESSION_UUID) / "speakers.json").read_text())
    assert speakers == {"123456": "ash_2001"}


async def test_process_uses_a_readable_placeholder_when_both_caches_miss(
    cog, bot, channel, tmp_path
):
    """A cache miss must never write a bare snowflake into speakers.json (#344).

    The `bot` fixture already defaults get_guild/get_user to None, but this
    test sets them explicitly so the intent survives if that default changes.
    """
    raw = tmp_path / f"{SESSION_UUID}_123456_raw.s16le"
    raw.write_bytes(b"fake headerless 48k stereo s16le")

    bot.get_guild = MagicMock(return_value=None)
    bot.get_user = MagicMock(return_value=None)

    sink = MagicMock()
    sink.audio_files = {123456: raw}
    sink.close = MagicMock()
    sink.speech_bytes_written = MagicMock(
        return_value={uid: 1_920_000 for uid in sink.audio_files}
    )

    async def fake_convert(input_path, output_path, **kwargs):
        output_path.write_bytes(b"fake 16khz wav")

    with patch("questboard_bot.cogs.recording.convert_to_whisper_wav", side_effect=fake_convert):
        await cog._process(_rec_for(tmp_path, channel, sink), channel, 60)

    speakers = json.loads((tmp_path / str(SESSION_UUID) / "speakers.json").read_text())
    assert speakers == {"123456": "Unknown speaker 3456"}
    assert "123456" not in speakers.values()


def test_unknown_speaker_label_matches_the_backends_missing_key_shape():
    """Shape must agree with recording_tasks.py's fallback for an absent
    speakers.json key (``f"Unknown speaker {stem[-4:]}"``) so a present-but-
    unresolved name and an absent one read the same way to a GM (#344).
    """
    assert unknown_speaker_label(123456) == "Unknown speaker 3456"
    assert unknown_speaker_label("99") == "Unknown speaker 99"


async def test_live_dashboard_also_uses_the_placeholder_on_a_cache_miss(bot):
    """The live status feed must not show a bare snowflake either (#344).

    recording_status.py had the identical bare `str(user_id)` fallback as
    recording.py — whatever the transcript side shows, the dashboard the GM
    watches during the session must agree.
    """
    bot.get_user = MagicMock(return_value=None)
    sink = MagicMock()
    sink.BYTES_PER_SECOND = PerUserPCMSink.BYTES_PER_SECOND
    sink.bytes_written = MagicMock(return_value={123456: 1_920_000})
    sink.speech_bytes_written = MagicMock(return_value={123456: 1_920_000})

    voice_client = MagicMock()
    voice_client.channel.members = []  # no guild-member cache hit either

    rec = SimpleNamespace(
        started_at=0.0,
        session_id=SESSION_UUID,
        session_title="Test",
        sink=sink,
        voice_client=voice_client,
    )

    status = build_recording_status(bot, rec)
    assert status["speakers"][0]["display_name"] == "Unknown speaker 3456"


def _status_sink(track_bytes: dict[int, int], speech_bytes: dict[int, int]):
    """A sink stand-in that reports bytes in the real capture format."""
    sink = MagicMock()
    sink.BYTES_PER_SECOND = PerUserPCMSink.BYTES_PER_SECOND
    sink.bytes_written = MagicMock(return_value=track_bytes)
    sink.speech_bytes_written = MagicMock(return_value=speech_bytes)
    return sink


async def test_live_status_converts_bytes_at_the_sinks_own_rate(bot):
    """Seconds must be derived from the rate the sink actually writes (#565).

    recording_status.py kept a private 192_000 (48 kHz stereo) constant after
    #176 moved the conversion into the capture path, so every figure on the
    live panel came out at a sixth of its true value.
    """
    bot.get_user = MagicMock(return_value=SimpleNamespace(display_name="Aster"))
    rate = PerUserPCMSink.BYTES_PER_SECOND
    rec = SimpleNamespace(
        started_at=0.0,
        session_id=SESSION_UUID,
        session_title="Test",
        sink=_status_sink({111: 90 * rate}, {111: 30 * rate}),
        voice_client=SimpleNamespace(channel=SimpleNamespace(members=[])),
    )

    speaker = build_recording_status(bot, rec)["speakers"][0]
    assert speaker["track_seconds"] == 90
    assert speaker["seconds_captured"] == 30


async def test_live_status_does_not_trip_the_lag_warning_on_a_healthy_track(bot):
    """The panel's tripwire must stay quiet for a track level with the clock.

    The frontend flags a speaker when `track_seconds < elapsed_seconds - 60`
    once two minutes have passed (RecordingPanel.jsx, #327). At a sixth of the
    true length every speaker cleared that bar on every session, which made the
    one warning that would show a real clock loss (#320) meaningless.
    """
    import time as _time

    bot.get_user = MagicMock(return_value=SimpleNamespace(display_name="Aster"))
    elapsed = 40 * 60
    rate = PerUserPCMSink.BYTES_PER_SECOND
    rec = SimpleNamespace(
        started_at=_time.monotonic() - elapsed,
        session_id=SESSION_UUID,
        session_title="Test",
        # Gap-filled against the session clock, so the track is level with it.
        sink=_status_sink({111: elapsed * rate}, {111: 12 * 60 * rate}),
        voice_client=SimpleNamespace(channel=SimpleNamespace(members=[])),
    )

    status = build_recording_status(bot, rec)
    speaker = status["speakers"][0]
    assert speaker["track_seconds"] >= status["elapsed_seconds"] - 60
    assert speaker["seconds_captured"] == 12 * 60


async def test_live_status_says_which_speakers_are_still_in_the_channel(bot):
    """A speaker is everyone heard this recording, so the payload says who is
    still there (#731, D120), or "4 of 5 here" counts someone who went home."""
    bot.get_user = MagicMock(return_value=None)
    rate = PerUserPCMSink.BYTES_PER_SECOND
    wren = SimpleNamespace(id=111, display_name="Wren", bot=False)
    rec = SimpleNamespace(
        started_at=0.0,
        session_id=SESSION_UUID,
        session_title="Test",
        sink=_status_sink({111: 60 * rate, 222: 60 * rate}, {111: 30 * rate, 222: 20 * rate}),
        voice_client=SimpleNamespace(channel=SimpleNamespace(members=[wren])),
    )

    speakers = {s["user_id"]: s for s in build_recording_status(bot, rec)["speakers"]}
    assert speakers["111"]["in_channel"] is True
    assert speakers["222"]["in_channel"] is False


async def test_live_status_does_not_guess_who_left_without_a_channel(bot):
    """A voice client with no channel (mid-reconnect) is not evidence that
    everyone walked out: the key is left off, which the backend reads as here."""
    bot.get_user = MagicMock(return_value=None)
    rate = PerUserPCMSink.BYTES_PER_SECOND
    rec = SimpleNamespace(
        started_at=0.0,
        session_id=SESSION_UUID,
        session_title="Test",
        sink=_status_sink({111: 60 * rate}, {111: 30 * rate}),
        voice_client=SimpleNamespace(channel=None),
    )

    speaker = build_recording_status(bot, rec)["speakers"][0]
    assert "in_channel" not in speaker


async def test_process_api_error_sends_warning(cog, bot, channel, tmp_path):
    raw_wav = tmp_path / f"{SESSION_UUID}_123456_raw.s16le"
    raw_wav.write_bytes(b"fake headerless 48k stereo s16le")

    sink = MagicMock()
    sink.audio_files = {123456: raw_wav}
    sink.close = MagicMock()
    sink.speech_bytes_written = MagicMock(
        return_value={uid: 1_920_000 for uid in sink.audio_files}
    )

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

    async def fake_convert(input_path, output_path, **kwargs):
        output_path.write_bytes(b"fake 16khz wav")

    bot.api.post_audio_tracks.side_effect = Exception("backend unreachable")

    with patch("questboard_bot.cogs.recording.convert_to_whisper_wav", side_effect=fake_convert):
        await cog._process(rec, channel, 60)

    channel.send.assert_called_once()
    said = _said(channel.send.call_args)
    assert said.startswith("Recording kept, not yet sent · Test")
    # The retry is the next start's (#399), and it says so.
    assert "the next time I start" in said

    # No marker on a failed upload — the dir is a genuine orphan, still
    # subject to the bot's own age-gated sweep.
    session_dir = tmp_path / str(SESSION_UUID)
    assert not (session_dir / HANDOFF_MARKER).exists()


async def test_process_cleans_up_raw_track_files(cog, bot, channel, tmp_path):
    raw_wav = tmp_path / f"{SESSION_UUID}_123456_raw.s16le"
    raw_wav.write_bytes(b"fake headerless 48k stereo s16le")

    sink = MagicMock()
    sink.audio_files = {123456: raw_wav}
    sink.close = MagicMock()
    sink.speech_bytes_written = MagicMock(
        return_value={uid: 1_920_000 for uid in sink.audio_files}
    )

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

    async def fake_convert(input_path, output_path, **kwargs):
        output_path.write_bytes(b"fake 16khz wav")

    with patch("questboard_bot.cogs.recording.convert_to_whisper_wav", side_effect=fake_convert):
        await cog._process(rec, channel, 60)

    # Raw capture tracks should be deleted; session subdir with converted WAVs remains.
    top_level = list(tmp_path.iterdir())
    assert not any(
        f.name.endswith("_raw.s16le") for f in top_level
    ), "Raw capture tracks not cleaned up"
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
    sink.speech_bytes_written = MagicMock(
        return_value={uid: 1_920_000 for uid in sink.audio_files}
    )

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

# What the *decoder* hands back: one 20 ms frame of Discord's native 48 kHz
# stereo s16 PCM = 960 samples × 2 ch × 2 bytes. Unchanged by #176 — Opus still
# decodes to 48 kHz stereo; the conversion happens after.
_FRAME_BYTES = 960 * 2 * 2                 # 3840
_FRAMES_PER_PACKET = 960                   # sample-frames per 20 ms packet
_SPEECH_FRAME = b"\x11\x22" * (960 * 2)    # non-zero, distinguishable from silence
_SILENCE_FRAME = bytes(_FRAME_BYTES)

# What actually lands on *disk* for that same 20 ms, after the sink resamples
# to 16 kHz mono (#176). These were one number until the sink started
# converting during capture; conflating them again would make the byte
# assertions below silently meaningless.
_ON_DISK_FRAME_BYTES = int(0.020 * PerUserPCMSink.BYTES_PER_SECOND)  # 640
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


def _packet(opus_bytes, ssrc=None):
    # data.packet is absent unless a test cares about SSRC; the sink reads it
    # defensively, which is also what keeps it working with older voice_recv
    # payload shapes.
    packet = SimpleNamespace(ssrc=ssrc) if ssrc is not None else None
    return SimpleNamespace(opus=opus_bytes, packet=packet)


class _FakeClock:
    """Deterministic stand-in for time.monotonic() — set .t to move time."""

    def __init__(self, t: float = 0.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def _read_raw(path: Path) -> bytes:
    """Read a headerless 16 kHz mono s16le capture track."""
    return path.read_bytes()


def _sec(seconds: float) -> int:
    """Frame-aligned byte offset of *seconds* into a 16 kHz mono s16le track."""
    n = int(seconds * PerUserPCMSink.BYTES_PER_SECOND)
    return n - (n % PerUserPCMSink.FRAME_ALIGN)


def _make_sink(tmp_path, clock):
    return PerUserPCMSink(tmp_path, SESSION_UUID, started_at=0.0, clock=clock)


def _speak(sink, uid, clock, start, count, ssrc=None):
    """Write *count* consecutive 20 ms speech packets beginning at *start* seconds."""
    for i in range(count):
        clock.t = start + 0.02 * i
        sink.write(_speaker(uid), _packet(_REAL_PACKET, ssrc=ssrc))


async def test_sink_first_packet_writes_headerless_track(tmp_path):
    clk = _FakeClock(0.0)
    sink = _make_sink(tmp_path, clk)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        sink.write(_speaker(111), _packet(_REAL_PACKET))
    sink.close(pad_to=0.02)

    path = sink.audio_files[111]
    assert isinstance(path, Path) and path.exists()
    # endswith, not .suffix: the suffix names the capture format and has two
    # dotted parts (".16k-mono.s16le"), because a headerless file cannot say
    # what rate it is any other way (#176).
    assert path.name.endswith(PerUserPCMSink.RAW_SUFFIX)
    # Headerless — the file is exactly the PCM, no RIFF container.
    written = _read_raw(path)
    assert len(written) == _ON_DISK_FRAME_BYTES
    # Resampled, so it is no longer byte-identical to what the decoder returned;
    # what matters is that real audio got through rather than silence.
    assert written != bytes(len(written))


async def test_track_duration_equals_wall_clock(tmp_path):
    """The core invariant: every track spans the whole session, on one clock.

    This is the regression test for #320. It fails against the pre-fix sink in
    three independent ways: speaker A's track is ~2 s rather than 300 s, B's
    leading pad equals A's *byte count* rather than 120 s, and nothing tail-pads.
    """
    clk = _FakeClock(0.0)
    sink = _make_sink(tmp_path, clk)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        _speak(sink, 111, clk, 0.0, 50)      # A: 0.00 – 1.00 s
        _speak(sink, 111, clk, 60.0, 50)     # A: 60.00 – 61.00 s
        _speak(sink, 222, clk, 120.0, 25)    # B first speaks at 120 s
    clk.t = 300.0
    sink.close(pad_to=300.0)

    tolerance = _sec(0.3)
    for uid in (111, 222):
        assert abs(len(_read_raw(sink.audio_files[uid])) - _sec(300)) <= tolerance

    a = _read_raw(sink.audio_files[111])
    b = _read_raw(sink.audio_files[222])

    # A's second spurt sits at its true offset rather than being appended to
    # the first — this is the whole point of the fix.
    assert a[_sec(60.2):_sec(60.4)] != bytes(_sec(0.4) - _sec(0.2))
    # The gap between A's spurts is real silence, not deleted.
    assert a[_sec(30):_sec(31)] == bytes(_sec(31) - _sec(30))
    # B is silent for its entire pre-join span, then speaks at its true offset.
    assert b[:_sec(119)] == bytes(_sec(119))
    assert b[_sec(120.2):_sec(120.4)] != bytes(_sec(120.4) - _sec(120.2))


async def test_sink_track_advances_without_any_other_speaker(tmp_path):
    """B reaches wall clock with no packets from A after the first second.

    Under the old model B was padded to A's byte count, so a quiet A froze
    everyone else's timeline. This permanently kills those semantics.
    """
    clk = _FakeClock(0.0)
    sink = _make_sink(tmp_path, clk)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        _speak(sink, 111, clk, 0.0, 1)       # A speaks once and never again
        _speak(sink, 222, clk, 30.0, 1)      # B speaks at 30 s
    sink.close(pad_to=40.0)

    b = _read_raw(sink.audio_files[222])
    assert len(b) == _sec(40)
    assert b[:_sec(30)] == bytes(_sec(30))


async def test_sink_rejoin_places_speech_at_true_offset(tmp_path):
    """A leave/rejoin appears as silence, not as compressed-out time."""
    clk = _FakeClock(0.0)
    sink = _make_sink(tmp_path, clk)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        _speak(sink, 111, clk, 0.0, 10, ssrc=1)
        _speak(sink, 111, clk, 200.0, 10, ssrc=2)   # rejoined, new SSRC
    sink.close(pad_to=210.0)

    a = _read_raw(sink.audio_files[111])
    assert len(a) == _sec(210)
    assert a[_sec(100):_sec(101)] == bytes(_sec(101) - _sec(100))
    assert a[_sec(200):_sec(200.1)] != bytes(_sec(200.1) - _sec(200))


async def test_sink_resets_decoder_on_ssrc_change(tmp_path):
    """Opus is stateful — a rejoin must not decode through the old decoder (#322)."""
    created: list = []

    class _CountingDecoder(_FakeDecoder):
        def __init__(self) -> None:
            created.append(self)

    clk = _FakeClock(0.0)
    sink = _make_sink(tmp_path, clk)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _CountingDecoder):
        sink.write(_speaker(111), _packet(_REAL_PACKET, ssrc=1))
        clk.t = 0.02
        sink.write(_speaker(111), _packet(_REAL_PACKET, ssrc=1))
        assert len(created) == 1, "same SSRC must reuse the decoder"
        clk.t = 0.04
        sink.write(_speaker(111), _packet(_REAL_PACKET, ssrc=2))
        assert len(created) == 2, "new SSRC must get a fresh decoder"
    sink.close(pad_to=0.06)


async def test_sink_small_jitter_does_not_pad_inside_speech(tmp_path):
    """A hiccup below the threshold must not stretch continuous speech."""
    clk = _FakeClock(0.0)
    sink = _make_sink(tmp_path, clk)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        sink.write(_speaker(111), _packet(_REAL_PACKET))
        clk.t = 0.12   # 100 ms late — under the 250 ms gap threshold
        sink.write(_speaker(111), _packet(_REAL_PACKET))
    sink.close(pad_to=0.16)

    a = _read_raw(sink.audio_files[111])
    # Back to back, no pad: two 20 ms frames of audio and nothing between them.
    two_frames = a[: _ON_DISK_FRAME_BYTES * 2]
    assert len(two_frames) == _ON_DISK_FRAME_BYTES * 2
    assert two_frames != bytes(len(two_frames))


async def test_sink_dtx_packet_writes_one_silence_frame(tmp_path):
    clk = _FakeClock(0.0)
    sink = _make_sink(tmp_path, clk)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        sink.write(_speaker(111), _packet(_REAL_PACKET))              # 1 speech frame
        clk.t = 0.02
        sink.write(_speaker(111), _packet(PerUserPCMSink._OPUS_DTX))  # 1 silence frame
    sink.close(pad_to=0.04)

    data = _read_raw(sink.audio_files[111])
    assert len(data) == _ON_DISK_FRAME_BYTES * 2
    # The speech frame is resampled; the DTX frame is written as literal zeros.
    assert data[:_ON_DISK_FRAME_BYTES] != bytes(_ON_DISK_FRAME_BYTES)
    assert data[_ON_DISK_FRAME_BYTES:] == bytes(_ON_DISK_FRAME_BYTES)


async def test_sink_pads_are_frame_aligned(tmp_path):
    """A misaligned pad swaps the stereo channels and garbles all audio after it."""
    clk = _FakeClock(0.0)
    sink = _make_sink(tmp_path, clk)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        sink.write(_speaker(111), _packet(_REAL_PACKET))
        clk.t = 7.7777777          # deliberately not on a frame boundary
        sink.write(_speaker(111), _packet(_REAL_PACKET))
    sink.close(pad_to=9.3333333)

    size = sink.audio_files[111].stat().st_size
    assert size % PerUserPCMSink.FRAME_ALIGN == 0


async def test_sink_tracks_speech_separately_from_track_position(tmp_path):
    clk = _FakeClock(0.0)
    sink = _make_sink(tmp_path, clk)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        sink.write(_speaker(111), _packet(_REAL_PACKET))
        clk.t = 60.0
        sink.write(_speaker(111), _packet(_REAL_PACKET))

        # Track position follows the wall clock; speech counts only decoded
        # audio, so the live dashboard can still answer "is their mic working?".
        assert sink.bytes_written()[111] == _sec(60) + _ON_DISK_FRAME_BYTES
        assert sink.speech_bytes_written()[111] == _ON_DISK_FRAME_BYTES * 2

    # No whole-session in-memory PCM buffer, and no first-speaker byte counter.
    assert not hasattr(sink, "_buffers")
    assert not hasattr(sink, "_session_bytes")
    assert all(isinstance(p, Path) for p in sink.audio_files.values())
    sink.close(pad_to=60.1)


async def test_sink_cleanup_pads_using_the_clock(tmp_path):
    """cleanup() has no duration to pad to."""
    clk = _FakeClock(0.0)
    sink = _make_sink(tmp_path, clk)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        sink.write(_speaker(111), _packet(_REAL_PACKET))
    clk.t = 12.0
    sink.cleanup()

    assert sink.audio_files[111].stat().st_size == _sec(12)


async def test_sink_close_is_idempotent(tmp_path):
    clk = _FakeClock(0.0)
    sink = _make_sink(tmp_path, clk)
    with patch("questboard_bot.cogs.recording.discord.opus.Decoder", _FakeDecoder):
        sink.write(_speaker(111), _packet(_REAL_PACKET))
    sink.close(pad_to=1.0)
    # A second close (cleanup() then _process()) must not raise or re-pad.
    sink.close(pad_to=1.0)

    assert sink.audio_files[111].stat().st_size == _sec(1)


async def test_sink_no_packets_produces_no_files(tmp_path):
    sink = _make_sink(tmp_path, _FakeClock(0.0))
    sink.close(pad_to=10.0)
    assert sink.audio_files == {}
    assert sink.bytes_written() == {}
    assert sink.speech_bytes_written() == {}



# ── A failed conversion must not take the audio with it (#520) ───────────────
#
# Every raw track is the only copy of that speaker's audio until its WAV is
# written. The cleanup at the end of _process used to unlink every track still
# outstanding — which on the success path is none, because each one is released
# as it converts, and after a failure is precisely the audio the failure left
# behind.


def _current_format_raw(tmp_path, uid, seconds=10):
    """A raw capture track in the format the sink writes today (#176)."""
    raw = tmp_path / f"{SESSION_UUID}_{uid}_raw{PerUserPCMSink.RAW_SUFFIX}"
    raw.write_bytes(b"" * int(seconds * PerUserPCMSink.BYTES_PER_SECOND / 2))
    return raw


async def _process_failing_on(cog, channel, tmp_path, fail_uid, uids=(111, 222, 333)):
    """Drive _process over *uids*, raising while converting *fail_uid*."""
    audio_files = {uid: _current_format_raw(tmp_path, uid) for uid in uids}

    sink = MagicMock()
    sink.audio_files = audio_files
    sink.close = MagicMock()
    sink.speech_bytes_written = MagicMock(
        return_value={uid: 10 * PerUserPCMSink.BYTES_PER_SECOND for uid in uids}
    )

    real = questboard_bot.cogs.recording.finalise_raw_track

    async def flaky(raw_track, out_wav):
        if f"_{fail_uid}_raw" in raw_track.name:
            raise OSError(28, "No space left on device")
        await real(raw_track, out_wav)

    with patch("questboard_bot.cogs.recording.finalise_raw_track", flaky):
        await cog._process(_rec_for(tmp_path, channel, sink), channel, 3600)

    return audio_files, tmp_path / str(SESSION_UUID)


async def test_a_failed_conversion_keeps_every_track_it_never_converted(
    cog, bot, channel, tmp_path
):
    """Disk full on the second of three tracks must not cost the third (#520)."""
    audio_files, session_dir = await _process_failing_on(cog, channel, tmp_path, 222)

    assert (session_dir / "111.wav").exists(), "the track that converted is kept"
    assert not audio_files[111].exists(), "and its raw is released, as on success"

    assert audio_files[222].exists(), "the track that failed to convert is the only copy"
    assert audio_files[333].exists(), "the track never reached is untouched"


async def test_a_half_converted_directory_is_left_for_recovery_not_for_retry(
    cog, bot, channel, tmp_path
):
    """The two startup passes must not fight over a half-finished session (#520).

    _retry_pending_handoffs runs first and would post this directory as though
    it were complete — and recover_interrupted_recordings would then see the
    handoff marker and drop the surviving raw tracks as already submitted, so
    the audio kept above would be deleted on the next start after all.
    """
    _, session_dir = await _process_failing_on(cog, channel, tmp_path, 222)

    manifest = json.loads((session_dir / RECORDING_MANIFEST).read_text())
    assert manifest["retry"] is False, "the handoff retry must not claim this directory"
    assert manifest["handed_off"] is False
    assert manifest["duration_seconds"] == 3600, (
        "only this run knows the session's true length — the surviving raw "
        "tracks understate it whenever the longest track already converted"
    )

    speakers = json.loads((session_dir / "speakers.json").read_text())
    assert "111" in speakers, (
        "a speaker converted before the failure has no raw track left to be "
        "named from, so their name has to be written down here"
    )


async def test_a_crash_during_conversion_never_leaves_a_postable_fragment(
    cog, bot, channel, tmp_path
):
    """A kill runs no except block, so the mark has to be there first (#1613)."""
    seen = []
    real = questboard_bot.cogs.recording.finalise_raw_track

    async def watching(raw_track, out_wav):
        seen.append(json.loads((out_wav.parent / RECORDING_MANIFEST).read_text()))
        await real(raw_track, out_wav)

    raw = _current_format_raw(tmp_path, 111)
    sink = MagicMock()
    sink.audio_files = {111: raw}
    sink.speech_bytes_written = MagicMock(
        return_value={111: 10 * PerUserPCMSink.BYTES_PER_SECOND}
    )
    bot.api.post_audio_tracks = AsyncMock(side_effect=ConnectionError("down"))
    with patch("questboard_bot.cogs.recording.finalise_raw_track", watching):
        await cog._process(_rec_for(tmp_path, channel, sink), channel, 3600)

    assert [m["retry"] for m in seen] == [False]
    assert seen[0]["duration_seconds"] == 3600
    after = json.loads(
        (tmp_path / str(SESSION_UUID) / RECORDING_MANIFEST).read_text()
    )
    assert after["retry"] is True, "whole now, so a failed upload is retried"


# ── Silent tracks are never uploaded (#348) ──────────────────────────────────
#
# A misattribution vector created by fixing the previous one. Since #320 the
# sink pads every track to the full session length, so a player who joins voice
# and never speaks now produces a full-length *silent* file rather than none.
# Whisper hallucinates phantom text on silence, and attribution is per track —
# those invented lines would be published under that person's name.


async def _process_with_speech(cog, bot, channel, tmp_path, speech_by_user):
    """Drive _process with one raw track per user and the given speech counts."""
    audio_files = {}
    for uid in speech_by_user:
        raw = tmp_path / f"{SESSION_UUID}_{uid}_raw.s16le"
        raw.write_bytes(b"fake headerless 48k stereo s16le")
        audio_files[uid] = raw

    sink = MagicMock()
    sink.audio_files = audio_files
    sink.close = MagicMock()
    sink.speech_bytes_written = MagicMock(return_value=dict(speech_by_user))

    async def fake_convert(input_path, output_path, **kwargs):
        output_path.write_bytes(b"fake 16khz wav")

    with patch(
        "questboard_bot.cogs.recording.convert_to_whisper_wav", side_effect=fake_convert
    ):
        await cog._process(_rec_for(tmp_path, channel, sink), channel, 3600)


async def test_a_member_who_never_spoke_is_not_uploaded(cog, bot, channel, tmp_path):
    await _process_with_speech(cog, bot, channel, tmp_path, {111: 10 * 192_000, 222: 0})

    kwargs = bot.api.post_audio_tracks.call_args.kwargs
    session_dir = Path(kwargs["session_dir"])
    assert (session_dir / "111.wav").exists()
    assert not (session_dir / "222.wav").exists(), (
        "a silent track must not reach Whisper — it comes back as hallucinated "
        "speech attributed to this member"
    )


async def test_the_silent_member_is_reported_as_present_but_uncaptured(
    cog, bot, channel, tmp_path
):
    """Dropping them quietly would be its own bug.

    "Present, never captured" is a real state — it is what attendance autofill
    shows as in_channel_silent. Simply omitting them would make a player who sat
    in voice all evening look like they were never there.
    """
    await _process_with_speech(cog, bot, channel, tmp_path, {111: 10 * 192_000, 222: 0})

    kwargs = bot.api.post_audio_tracks.call_args.kwargs
    assert "222" in kwargs["uncaptured_member_ids"]


async def test_comfort_noise_alone_does_not_qualify_as_speech(
    cog, bot, channel, tmp_path
):
    # A DTX client emits a trickle of packets while its owner says nothing.
    await _process_with_speech(
        cog, bot, channel, tmp_path, {111: 10 * 192_000, 222: 4_000}
    )

    kwargs = bot.api.post_audio_tracks.call_args.kwargs
    assert not (Path(kwargs["session_dir"]) / "222.wav").exists()


async def test_one_short_utterance_is_enough_to_be_recorded(
    cog, bot, channel, tmp_path
):
    """The quiet player must not be mistaken for the silent one.

    In the 2026-08-26 session one player spoke for 163 seconds out of 4639 —
    3.5% of the recording, and every word of it real.
    """
    await _process_with_speech(
        cog, bot, channel, tmp_path, {111: 10 * 192_000, 222: 192_000}
    )

    kwargs = bot.api.post_audio_tracks.call_args.kwargs
    assert (Path(kwargs["session_dir"]) / "222.wav").exists()
    assert "222" not in kwargs["uncaptured_member_ids"]


async def test_a_session_where_nobody_spoke_is_not_submitted(
    cog, bot, channel, tmp_path
):
    await _process_with_speech(cog, bot, channel, tmp_path, {111: 0, 222: 0})

    bot.api.post_audio_tracks.assert_not_called()
    assert "Nobody spoke while I was in the voice channel" in _said(channel.send.call_args)


# ── /record start: session identity (#393) ────────────────────────────────────
#
# The slash path assigned campaign_name and game_system from the fetched
# metadata and silently skipped the title, so every recording started from
# Discord announced itself as "Unknown session" and said it again at upload.
# The identical block on the API path had always set it, and no test exercised
# the slash path's metadata handling at all.


def _api_error(status_code: int, detail: str = ""):
    from questboard_bot.api_client import QuestBoardApiError

    resp = MagicMock()
    resp.status_code = status_code
    resp.json = MagicMock(return_value={"detail": detail})
    resp.request = MagicMock()
    return QuestBoardApiError(resp, detail)


async def _start_via_slash(cog, interaction, mock_voice_client, session_id=None):
    voice_channel = interaction.user.voice.channel
    voice_channel.connect = AsyncMock(return_value=mock_voice_client)
    with patch("questboard_bot.cogs.recording.asyncio.get_event_loop") as mock_loop:
        mock_loop.return_value.call_later = MagicMock(return_value=MagicMock())
        await cog.record_start(interaction, session_id or SESSION_ID_STR)


async def test_record_start_uses_the_real_session_title(
    cog, bot, member_in_voice, mock_voice_client, tmp_path
):
    bot.settings.audio_temp_dir = str(tmp_path)
    bot.api.get_session_timeslots.return_value = MagicMock(
        title="The Sunken Tower", campaign_name="Test Campaign", game_system="D&D 5e"
    )

    await _start_via_slash(cog, member_in_voice, mock_voice_client)

    rec = cog._active[member_in_voice.guild.id]
    assert rec.session_title == "The Sunken Tower"
    embed = member_in_voice.channel.send.call_args.kwargs["embed"]
    assert "The Sunken Tower" in embed.title
    assert "Unknown session" not in embed.title


async def test_the_upload_embed_carries_the_real_title(cog, bot, channel, tmp_path):
    """The same title has to survive to the "Recording uploaded" message."""
    raw = tmp_path / f"{SESSION_UUID}_123456_raw.s16le"
    raw.write_bytes(b"fake headerless 48k stereo s16le")
    sink = MagicMock()
    sink.audio_files = {123456: raw}
    sink.close = MagicMock()
    sink.speech_bytes_written = MagicMock(return_value={123456: 1_920_000})

    rec = _RecordingSession(
        session_id=SESSION_UUID,
        session_title="The Sunken Tower",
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

    async def fake_convert(input_path, output_path, **kwargs):
        output_path.write_bytes(b"fake 16khz wav")

    with patch(
        "questboard_bot.cogs.recording.convert_to_whisper_wav", side_effect=fake_convert
    ):
        await cog._process(rec, channel, 60)

    embed = channel.send.call_args.kwargs["embed"]
    assert "The Sunken Tower" in embed.title


async def test_record_start_refuses_a_session_that_does_not_exist(
    cog, bot, member_in_voice, mock_voice_client, tmp_path
):
    """A wrong-but-well-formed UUID used to surface as a 404 at stop, hours later."""
    bot.settings.audio_temp_dir = str(tmp_path)
    bot.api.get_session_timeslots.side_effect = _api_error(404, "Wayside Table can't find that session. Check the link and try again.")

    await _start_via_slash(cog, member_in_voice, mock_voice_client)

    assert member_in_voice.guild.id not in cog._active
    assert member_in_voice.guild.id not in cog._starting
    mock_voice_client.listen.assert_not_called()
    message = member_in_voice.followup.send.call_args.args[0]
    assert "couldn't find that session" in message.lower()


async def test_record_start_survives_a_backend_that_is_merely_unreachable(
    cog, bot, member_in_voice, mock_voice_client, tmp_path
):
    """Only a 404 is evidence the session is wrong. Capture cannot be redone."""
    bot.settings.audio_temp_dir = str(tmp_path)
    bot.api.get_session_timeslots.side_effect = _api_error(503, "upstream down")

    await _start_via_slash(cog, member_in_voice, mock_voice_client)

    assert member_in_voice.guild.id in cog._active


async def test_record_start_defers_before_the_metadata_lookup(
    cog, bot, member_in_voice, mock_voice_client, tmp_path
):
    """Discord allows three seconds; the lookup has a thirty-second timeout."""
    order = []
    member_in_voice.response.defer = AsyncMock(side_effect=lambda *a, **k: order.append("defer"))
    bot.settings.audio_temp_dir = str(tmp_path)
    bot.api.get_session_timeslots.side_effect = lambda *a, **k: order.append("fetch")

    await _start_via_slash(cog, member_in_voice, mock_voice_client)

    assert order[:2] == ["defer", "fetch"]


async def test_record_start_defers_ephemerally(
    cog, bot, member_in_voice, mock_voice_client, tmp_path
):
    """#843: a public defer makes the *first* followup after it public
    regardless of its own ``ephemeral`` flag, which leaked every refusal below
    it — SESSION_NOT_FOUND, the backend's 409s, a failed voice join, D171's
    "couldn't announce" warning — to the whole channel."""
    bot.settings.audio_temp_dir = str(tmp_path)

    await _start_via_slash(cog, member_in_voice, mock_voice_client)

    member_in_voice.response.defer.assert_awaited_once()
    assert member_in_voice.response.defer.call_args.kwargs.get("ephemeral") is True


async def test_record_start_announcement_stays_public_despite_the_ephemeral_defer(
    cog, bot, member_in_voice, mock_voice_client, tmp_path
):
    """The one followup that must stay visible to the table either way is the
    announcement itself, so it is posted through the channel rather than
    through the (now ephemeral) interaction followup."""
    bot.settings.audio_temp_dir = str(tmp_path)

    await _start_via_slash(cog, member_in_voice, mock_voice_client)

    member_in_voice.channel.send.assert_called_once()
    assert member_in_voice.channel.send.call_args.kwargs.get("embed") is not None
    # Nothing sent to the (ephemeral) followup carries the announcement embed.
    for c in member_in_voice.followup.send.call_args_list:
        assert c.kwargs.get("embed") is None


# ── /record start goes through the backend (D10, D116, #731) ──────────────────


async def test_record_start_checks_before_joining_and_flips_after_capture_starts(
    cog, bot, member_in_voice, mock_voice_client, tmp_path
):
    """#843: the session is only *checked* against the backend before the
    voice join, and only *flipped* live (D116) once the bot has actually
    joined voice and started capture — so a join that then fails can never
    leave a session ``in_progress`` with nothing being recorded."""
    order = []
    bot.settings.audio_temp_dir = str(tmp_path)
    bot.api.post_recording_started.side_effect = (
        lambda *a, dry_run=False, **k: order.append(("backend", dry_run))
    )
    voice_channel = member_in_voice.user.voice.channel

    async def connect(*args, **kwargs):
        order.append(("connect", None))
        return mock_voice_client

    mock_voice_client.listen.side_effect = lambda *a, **k: order.append(("listen", None))

    with patch("questboard_bot.cogs.recording.asyncio.get_event_loop") as mock_loop:
        mock_loop.return_value.call_later = MagicMock(return_value=MagicMock())
        voice_channel.connect = AsyncMock(side_effect=connect)
        await cog.record_start(member_in_voice, SESSION_ID_STR)

    assert order == [
        ("backend", True),
        ("connect", None),
        ("listen", None),
        ("backend", False),
    ]
    assert bot.api.post_recording_started.await_count == 2
    first_call, second_call = bot.api.post_recording_started.await_args_list
    assert first_call.args == (SESSION_UUID, str(member_in_voice.guild.id))
    assert first_call.kwargs == {"dry_run": True}
    assert second_call.args == (SESSION_UUID, str(member_in_voice.guild.id))
    assert second_call.kwargs == {"dry_run": False}
    assert member_in_voice.guild.id in cog._active


async def test_record_start_never_flips_when_the_voice_join_fails(
    cog, bot, member_in_voice, tmp_path
):
    """#843: a join failure comes after only the check-only call, so the
    session is never told it is live for a recording that never happened."""
    bot.settings.audio_temp_dir = str(tmp_path)
    voice_channel = member_in_voice.user.voice.channel
    voice_channel.connect = AsyncMock(side_effect=discord.ClientException("full"))

    await cog.record_start(member_in_voice, SESSION_ID_STR)

    assert bot.api.post_recording_started.await_count == 1
    only_call = bot.api.post_recording_started.await_args
    assert only_call.kwargs == {"dry_run": True}
    assert member_in_voice.guild.id not in cog._active


async def test_record_start_shows_the_backends_refusal_and_records_nothing(
    cog, bot, member_in_voice, mock_voice_client, tmp_path
):
    """D10: a session not confirmed or being played is refused in the
    backend's own words, and the bot never joins the channel."""
    bot.settings.audio_temp_dir = str(tmp_path)
    refusal = "Recording is only for a session that is confirmed or being played."
    bot.api.post_recording_started.side_effect = _api_error(409, refusal)

    await _start_via_slash(cog, member_in_voice, mock_voice_client)

    member_in_voice.user.voice.channel.connect.assert_not_called()
    assert member_in_voice.guild.id not in cog._active
    assert member_in_voice.guild.id not in cog._starting
    member_in_voice.followup.send.assert_called_once_with(refusal, ephemeral=True)


async def test_record_start_refuses_another_servers_session(
    cog, bot, member_in_voice, mock_voice_client, tmp_path
):
    """The backend's 404 for a session not bound to this server."""
    bot.settings.audio_temp_dir = str(tmp_path)
    bot.api.post_recording_started.side_effect = _api_error(404, "Wayside Table can't find that session. Check the link and try again.")

    await _start_via_slash(cog, member_in_voice, mock_voice_client)

    member_in_voice.user.voice.channel.connect.assert_not_called()
    message = member_in_voice.followup.send.call_args.args[0]
    assert "couldn't find that session" in message.lower()


async def test_record_start_on_an_older_backend_records_as_before_and_says_so_once(
    cog, bot, member_in_voice, mock_voice_client, tmp_path, monkeypatch, caplog
):
    """A new bot beside a backend without recording-started (the client's
    None) records, and says once — not on every start — why sessions are not
    being marked live."""
    monkeypatch.setattr(RecordingCog, "_told_old_backend", False)
    bot.settings.audio_temp_dir = str(tmp_path)
    bot.api.post_recording_started.return_value = None

    with caplog.at_level("INFO", logger="questboard_bot.cogs.recording"):
        await _start_via_slash(cog, member_in_voice, mock_voice_client)
        assert member_in_voice.guild.id in cog._active
        cog._active.clear()
        await _start_via_slash(cog, member_in_voice, mock_voice_client)

    assert member_in_voice.guild.id in cog._active
    told = [r for r in caplog.records if "recording-started" in r.getMessage()]
    assert len(told) == 1
    assert told[0].levelname == "INFO"


async def test_record_start_survives_a_backend_that_cannot_be_told(
    cog, bot, member_in_voice, mock_voice_client, tmp_path
):
    """Only a definite no stops capture, which cannot be redone later."""
    bot.settings.audio_temp_dir = str(tmp_path)
    bot.api.post_recording_started.side_effect = _api_error(503, "upstream down")

    await _start_via_slash(cog, member_in_voice, mock_voice_client)

    assert member_in_voice.guild.id in cog._active


async def test_record_start_persists_the_recording(
    cog, bot, member_in_voice, mock_voice_client, tmp_path
):
    bot.settings.audio_temp_dir = str(tmp_path)
    bot.api.get_session_timeslots.return_value = MagicMock(
        title="The Sunken Tower", campaign_name="Test Campaign", game_system=None
    )
    saved = AsyncMock(return_value=True)

    with patch("questboard_bot.cogs.recording.save_active_recording", saved):
        await _start_via_slash(cog, member_in_voice, mock_voice_client)

    kwargs = saved.await_args.kwargs
    assert kwargs["session_title"] == "The Sunken Tower"
    assert str(kwargs["session_id"]) == SESSION_ID_STR


# ── /record stop fulfils its interaction (#393) ───────────────────────────────


async def test_record_stop_answers_the_deferred_interaction(
    cog, interaction, mock_voice_client, tmp_path, channel
):
    """It deferred and then only posted to the channel, so the GM was left
    looking at "Wayside Table is thinking…" for ever."""
    rec = _RecordingSession(
        session_id=SESSION_UUID,
        session_title="The Sunken Tower",
        campaign_name="Camp",
        game_system=None,
        guild_id=str(interaction.guild.id),
        channel_id=str(interaction.channel_id),
        voice_client=mock_voice_client,
        sink=MagicMock(),
        text_channel=channel,
        audio_dir=tmp_path,
        started_at=0.0,
    )
    cog._active[interaction.guild.id] = rec

    with patch.object(cog, "_stop_recording", new_callable=AsyncMock):
        await cog.record_stop(interaction)

    interaction.response.defer.assert_awaited_once()
    interaction.followup.send.assert_awaited_once()
    message = interaction.followup.send.call_args.args[0]
    # EX-012: only Discord's receipt; the table hears it in the post after.
    assert message == STOPPING_RECEIPT
    assert interaction.followup.send.call_args.kwargs.get("ephemeral") is True


# ── The session picker (#393) ─────────────────────────────────────────────────


def _recordable(title, status="confirmed", when=None):
    from datetime import datetime, timezone

    from questboard_bot.api_client import RecordableSession

    return RecordableSession(
        session_id=SESSION_UUID,
        title=title,
        confirmed_time=when or datetime(2026, 3, 12, 19, 0, tzinfo=timezone.utc),
        status=status,
    )


async def test_autocomplete_offers_title_and_date_and_returns_the_id(bot, interaction):
    from questboard_bot.cogs.recording import session_id_autocomplete

    interaction.client = bot
    bot.api.get_recordable_sessions = AsyncMock(
        return_value=[_recordable("The Sunken Tower")]
    )

    choices = await session_id_autocomplete(interaction, "")

    assert len(choices) == 1
    assert "The Sunken Tower" in choices[0].name
    assert "12 Mar 2026" in choices[0].name
    assert choices[0].value == SESSION_ID_STR


async def test_autocomplete_marks_a_session_already_in_progress(bot, interaction):
    from questboard_bot.cogs.recording import session_id_autocomplete

    interaction.client = bot
    bot.api.get_recordable_sessions = AsyncMock(
        return_value=[_recordable("Tonight's Game", status="in_progress")]
    )

    choices = await session_id_autocomplete(interaction, "")

    assert "in progress" in choices[0].name


async def test_autocomplete_filters_on_what_has_been_typed(bot, interaction):
    from questboard_bot.cogs.recording import session_id_autocomplete

    interaction.client = bot
    bot.api.get_recordable_sessions = AsyncMock(
        return_value=[_recordable("The Sunken Tower"), _recordable("Market Day")]
    )

    choices = await session_id_autocomplete(interaction, "sunken")

    assert [c.name.split(" — ")[0] for c in choices] == ["The Sunken Tower"]


async def test_autocomplete_is_empty_rather_than_broken_when_the_api_fails(
    bot, interaction
):
    """A raising autocomplete puts Discord's own error over the typing box;
    an empty one still lets a GM paste an id, which is the old behaviour."""
    from questboard_bot.cogs.recording import session_id_autocomplete

    interaction.client = bot
    bot.api.get_recordable_sessions = AsyncMock(side_effect=Exception("backend down"))

    assert await session_id_autocomplete(interaction, "") == []


# ── Failure messages read for a hosted customer (#393) ────────────────────────


async def test_a_pipeline_failure_never_posts_the_exception(
    cog, bot, channel, tmp_path
):
    sink = MagicMock()
    sink.audio_files = {123456: tmp_path / "missing.s16le"}
    sink.close = MagicMock()
    sink.speech_bytes_written = MagicMock(
        side_effect=RuntimeError("psycopg2.OperationalError: /var/lib/secret")
    )

    rec = _RecordingSession(
        session_id=SESSION_UUID,
        session_title="The Sunken Tower",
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

    message = _said(channel.send.call_args)
    assert "psycopg2" not in message
    assert "/var/lib/secret" not in message
    assert "session page" in message


async def test_the_retry_advice_points_at_the_session_page_not_a_console(
    cog, bot, channel, tmp_path
):
    raw = tmp_path / f"{SESSION_UUID}_123456_raw.s16le"
    raw.write_bytes(b"fake headerless 48k stereo s16le")
    sink = MagicMock()
    sink.audio_files = {123456: raw}
    sink.close = MagicMock()
    sink.speech_bytes_written = MagicMock(return_value={123456: 1_920_000})
    bot.api.post_audio_tracks.side_effect = Exception("backend unreachable")

    async def fake_convert(input_path, output_path, **kwargs):
        output_path.write_bytes(b"fake 16khz wav")

    with patch(
        "questboard_bot.cogs.recording.convert_to_whisper_wav", side_effect=fake_convert
    ):
        await cog._process(_rec_for(tmp_path, channel, sink), channel, 60)

    message = _said(channel.send.call_args)
    assert "console" not in message
    # Nothing on the session page can send audio Wayside Table never received;
    # the bot sends it again itself at its next start (#399), and says so.
    assert "I'll send it again the next time I start" in message


# ── The announcement comes first (#839) ───────────────────────────────────────
#
# The group's standing consent has exactly one condition: the channel is told
# when recording begins. A recording started from the web page used to record
# with no announcement at all when the campaign had no channel ("0"), and to
# keep recording when the post failed, because it posted only after capture had
# started. Now the bot announces first — the campaign's channel, else the voice
# channel's own chat, where the people being recorded are — and records only
# once somebody has been told.


GUILD_ID = 777666555444333222
CAMPAIGN_CHANNEL_ID = 999888777666555444


def _forbidden():
    return discord.Forbidden(MagicMock(), "Missing Permissions")


def _voice_channel(mock_voice_client, *, name="The Lantern Room"):
    voice = MagicMock()
    voice.id = 555444333222111000
    voice.name = name
    voice.members = [MagicMock()]
    voice.connect = AsyncMock(return_value=mock_voice_client)
    voice.send = AsyncMock()
    return voice


def _campaign_channel(*, name="the-accord"):
    ch = AsyncMock(spec=discord.TextChannel)
    ch.id = CAMPAIGN_CHANNEL_ID
    ch.name = name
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
    bot.get_guild.return_value = guild
    return guild


async def test_api_start_keeps_the_audio_directory_private(
    cog, bot, mock_voice_client, tmp_path
):
    audio = tmp_path / "audio"
    audio.mkdir(mode=0o755)
    bot.settings.audio_temp_dir = str(audio)
    _server(bot, _voice_channel(mock_voice_client), _campaign_channel())

    await _start_via_api(cog, CAMPAIGN_CHANNEL_ID)

    assert audio.stat().st_mode & 0o777 == 0o700


async def _start_via_api(cog, text_channel_id):
    with patch("questboard_bot.cogs.recording.asyncio.get_event_loop") as mock_loop:
        mock_loop.return_value.call_later = MagicMock(return_value=MagicMock())
        return await cog.start_from_api(SESSION_UUID, GUILD_ID, text_channel_id)


def _announced(target) -> bool:
    return any(
        c.kwargs.get("embed") is not None
        and c.kwargs["embed"].title.startswith("● Recording · ")
        for c in target.send.await_args_list
    )


async def test_api_start_announces_in_the_campaigns_channel(
    cog, bot, mock_voice_client, tmp_path
):
    bot.settings.audio_temp_dir = str(tmp_path)
    voice = _voice_channel(mock_voice_client)
    campaign_channel = _campaign_channel()
    _server(bot, voice, campaign_channel)

    result = await _start_via_api(cog, CAMPAIGN_CHANNEL_ID)

    assert _announced(campaign_channel)
    voice.send.assert_not_awaited()
    mock_voice_client.listen.assert_called_once()
    assert result["announced_in"] == "channel"
    assert result["voice_channel"] == "The Lantern Room"
    assert cog._active[GUILD_ID].text_channel is campaign_channel


@pytest.mark.parametrize("no_channel", [None, 0])
async def test_api_start_without_a_campaign_channel_announces_in_the_voice_chat(
    cog, bot, mock_voice_client, tmp_path, no_channel
):
    """None from a new backend, 0 from an older one that still sends "0"."""
    bot.settings.audio_temp_dir = str(tmp_path)
    voice = _voice_channel(mock_voice_client)
    _server(bot, voice)

    result = await _start_via_api(cog, no_channel)

    assert _announced(voice)
    mock_voice_client.listen.assert_called_once()
    assert result["announced_in"] == "voice_chat"
    rec = cog._active[GUILD_ID]
    # Where "stopped" and the auto-stop are said, and where a restart explains
    # an interrupted recording (#393): the place the start was announced.
    assert rec.text_channel is voice
    assert rec.channel_id == str(voice.id)


async def test_api_start_falls_back_to_the_voice_chat_when_the_channel_refuses(
    cog, bot, mock_voice_client, tmp_path
):
    bot.settings.audio_temp_dir = str(tmp_path)
    voice = _voice_channel(mock_voice_client)
    campaign_channel = _campaign_channel()
    campaign_channel.send.side_effect = _forbidden()
    _server(bot, voice, campaign_channel)

    result = await _start_via_api(cog, CAMPAIGN_CHANNEL_ID)

    assert _announced(voice)
    mock_voice_client.listen.assert_called_once()
    assert result["announced_in"] == "voice_chat"
    assert cog._active[GUILD_ID].text_channel is voice


async def test_api_start_records_anyway_when_nobody_could_be_told(
    cog, bot, mock_voice_client, tmp_path, caplog
):
    """D171: the owner decided against #839's refusal — record anyway, and
    say so through ``announced_in`` rather than a 409."""
    bot.settings.audio_temp_dir = str(tmp_path)
    voice = _voice_channel(mock_voice_client)
    voice.send.side_effect = _forbidden()
    campaign_channel = _campaign_channel()
    campaign_channel.send.side_effect = _forbidden()
    _server(bot, voice, campaign_channel)

    with caplog.at_level("WARNING"):
        result = await _start_via_api(cog, CAMPAIGN_CHANNEL_ID)

    mock_voice_client.listen.assert_called_once()
    mock_voice_client.disconnect.assert_not_awaited()
    assert GUILD_ID in cog._active
    assert GUILD_ID not in cog._starting
    assert result["announced_in"] is None
    assert result["voice_channel"] == "The Lantern Room"
    rec = cog._active[GUILD_ID]
    assert rec.announced_in is None
    # Nothing captured is announced anywhere; "stopped" and the auto-stop
    # still have somewhere to try — the campaign's channel, since it exists.
    assert rec.text_channel is campaign_channel
    # The session id and why each post failed are in the log, never the key.
    assert SESSION_ID_STR in caplog.text
    assert "Missing Permissions" in caplog.text


async def test_api_start_without_a_channel_or_voice_chat_records_anyway(
    cog, bot, mock_voice_client, tmp_path
):
    bot.settings.audio_temp_dir = str(tmp_path)
    voice = _voice_channel(mock_voice_client)
    voice.send.side_effect = _forbidden()
    _server(bot, voice)

    result = await _start_via_api(cog, None)

    mock_voice_client.listen.assert_called_once()
    assert GUILD_ID in cog._active
    assert result["announced_in"] is None
    rec = cog._active[GUILD_ID]
    assert rec.text_channel is voice
    assert rec.channel_id == str(voice.id)


async def test_api_start_announces_before_it_listens(
    cog, bot, mock_voice_client, tmp_path
):
    order = []
    bot.settings.audio_temp_dir = str(tmp_path)
    voice = _voice_channel(mock_voice_client)
    campaign_channel = _campaign_channel()
    campaign_channel.send.side_effect = lambda *a, **k: order.append("announce")
    mock_voice_client.listen.side_effect = lambda *a, **k: order.append("listen")
    _server(bot, voice, campaign_channel)

    await _start_via_api(cog, CAMPAIGN_CHANNEL_ID)

    assert order == ["announce", "listen"]


async def test_slash_start_announces_before_it_listens(
    cog, bot, member_in_voice, mock_voice_client, tmp_path
):
    order = []
    bot.settings.audio_temp_dir = str(tmp_path)
    # The announcement is posted to the channel, not the followup (#843), so
    # it stays public once the interaction is deferred ephemerally.
    member_in_voice.channel.send.side_effect = lambda *a, **k: order.append("announce")
    mock_voice_client.listen.side_effect = lambda *a, **k: order.append("listen")

    await _start_via_slash(cog, member_in_voice, mock_voice_client)

    assert order == ["announce", "listen"]


async def test_slash_start_falls_back_to_the_voice_chat(
    cog, bot, member_in_voice, mock_voice_client, tmp_path
):
    bot.settings.audio_temp_dir = str(tmp_path)
    voice = member_in_voice.user.voice.channel
    voice.id = 555444333222111000
    voice.send = AsyncMock()

    async def channel_send(*args, **kwargs):
        if kwargs.get("embed") is not None:
            raise _forbidden()

    member_in_voice.channel.send.side_effect = channel_send

    await _start_via_slash(cog, member_in_voice, mock_voice_client)

    assert _announced(voice)
    mock_voice_client.listen.assert_called_once()
    rec = cog._active[member_in_voice.guild.id]
    assert rec.text_channel is voice
    assert rec.channel_id == str(voice.id)


async def test_slash_start_records_anyway_and_warns_privately_when_nobody_could_be_told(
    cog, bot, member_in_voice, mock_voice_client, tmp_path, caplog
):
    """D171: `/record start` records rather than refusing, and warns the GM
    ephemerally with the same meaning the web path's warning line has."""
    bot.settings.audio_temp_dir = str(tmp_path)
    voice = member_in_voice.user.voice.channel
    voice.send = AsyncMock(side_effect=_forbidden())
    member_in_voice.channel.name = "general"

    async def channel_send(*args, **kwargs):
        if kwargs.get("embed") is not None:
            raise _forbidden()

    member_in_voice.channel.send.side_effect = channel_send

    with caplog.at_level("WARNING"):
        await _start_via_slash(cog, member_in_voice, mock_voice_client)

    mock_voice_client.listen.assert_called_once()
    mock_voice_client.disconnect.assert_not_awaited()
    assert member_in_voice.guild.id in cog._active
    assert member_in_voice.guild.id not in cog._starting
    rec = cog._active[member_in_voice.guild.id]
    assert rec.announced_in is None
    last = member_in_voice.followup.send.await_args
    assert last.kwargs.get("ephemeral") is True
    assert "couldn't post the announcement" in last.args[0]
    assert "tell the table you're recording" in last.args[0].lower()
    assert SESSION_ID_STR in caplog.text


# ── After stop: D96's words (#839) ────────────────────────────────────────────


def test_the_upload_embed_does_not_promise_the_summary_in_discord():
    """D96: the GMs are told in Wayside Table, and Discord hears only once a GM
    approves the summary (EX-014, "Recording saved")."""
    from questboard_bot import faces

    embed = faces.recording_saved("Session 14", 5, 3 * 3600 + 40 * 60)

    assert "notified here" not in embed.description
    assert "when it is ready" not in embed.description
    assert embed.description == (
        "Five voices, 3 hours 40 minutes. Wayside Table has it, and "
        "I'll post the summary here once the GM approves it."
    )


async def test_record_stop_does_not_promise_the_summary_in_this_channel(
    cog, interaction, mock_voice_client, tmp_path, channel
):
    rec = _RecordingSession(
        session_id=SESSION_UUID,
        session_title="The Sunken Tower",
        campaign_name="Camp",
        game_system=None,
        guild_id=str(interaction.guild.id),
        channel_id=str(interaction.channel_id),
        voice_client=mock_voice_client,
        sink=MagicMock(),
        text_channel=channel,
        audio_dir=tmp_path,
        started_at=0.0,
    )
    cog._active[interaction.guild.id] = rec

    with patch.object(cog, "_stop_recording", new_callable=AsyncMock):
        await cog.record_stop(interaction)

    message = interaction.followup.send.call_args.args[0]
    assert "in this channel when it is ready" not in message
    assert "summary" not in message


# ── The longest a recording can run (#1620) ───────────────────────────────────


@pytest.mark.parametrize("started_in", ["discord", "quest_board"])
async def test_a_forgotten_recording_stops_itself(
    cog, bot, member_in_voice, mock_voice_client, tmp_path, started_in
):
    bot.settings.audio_temp_dir = str(tmp_path)
    bot.settings.max_recording_hours = 5
    cog._stop_recording = AsyncMock()

    with patch("questboard_bot.cogs.recording.asyncio.get_event_loop") as loop:
        call_later = loop.return_value.call_later = MagicMock()
        if started_in == "discord":
            guild_id = member_in_voice.guild.id
            voice = member_in_voice.user.voice.channel
            voice.connect = AsyncMock(return_value=mock_voice_client)
            await cog.record_start(member_in_voice, SESSION_ID_STR)
        else:
            guild_id = GUILD_ID
            _server(bot, _voice_channel(mock_voice_client), _campaign_channel())
            await cog.start_from_api(SESSION_UUID, GUILD_ID, CAMPAIGN_CHANNEL_ID)

    seconds, stop = call_later.call_args.args
    assert seconds == 5 * 3600

    channel = cog._active[guild_id].text_channel
    await stop()

    cog._stop_recording.assert_awaited_once_with(guild_id, channel)


# ── A start or a stop that goes wrong (#1629) ────────────────────────────────


async def test_a_start_that_fails_after_joining_leaves_voice(cog, bot, mock_voice_client, tmp_path):
    bot.settings.audio_temp_dir = str(tmp_path)
    voice, channel = _voice_channel(mock_voice_client), _campaign_channel()
    _server(bot, voice, channel)
    with patch(
        "questboard_bot.cogs.recording.voice_link.listen", side_effect=OSError("disk")
    ), pytest.raises(OSError):
        await _start_via_api(cog, CAMPAIGN_CHANNEL_ID)
    mock_voice_client.disconnect.assert_awaited_once_with(force=True)
    assert GUILD_ID not in cog._active and GUILD_ID not in cog._starting


async def test_a_command_that_fails_after_joining_leaves_voice_and_says_so(
    cog, bot, member_in_voice, mock_voice_client, tmp_path
):
    bot.settings.audio_temp_dir = str(tmp_path)
    voice = member_in_voice.user.voice.channel
    voice.connect = AsyncMock(return_value=mock_voice_client)
    with patch("questboard_bot.cogs.recording.voice_link.listen", side_effect=OSError("disk")):
        await cog.record_start(member_in_voice, SESSION_ID_STR)
    mock_voice_client.disconnect.assert_awaited_once_with(force=True)
    said = member_in_voice.followup.send.call_args
    assert "not recording" in said.args[0] and said.kwargs["ephemeral"] is True
    assert member_in_voice.guild.id not in cog._active


async def test_two_stops_at_once_both_get_an_answer(cog, interaction):
    from questboard_bot.cogs.recording import STOPPING_RECEIPT

    cog._active[interaction.guild.id] = MagicMock(test_id=None)
    # The other stop finishes while this one is being acknowledged.
    interaction.response.defer.side_effect = lambda **k: cog._active.clear()
    await cog.record_stop(interaction)
    interaction.followup.send.assert_awaited_once_with(STOPPING_RECEIPT, ephemeral=True)


def test_a_marker_that_cannot_be_written_is_not_an_error(tmp_path, caplog):
    from questboard_bot.cogs.recording import mark_handed_off

    mark_handed_off(tmp_path / "gone", SESSION_UUID)
    assert "Could not mark" in caplog.text
