"""Recording cog — /record start|stop and the audio upload pipeline.

Flow:
  1. GM runs /record start <session_id> in a text channel.
  2. Bot joins the GM's current voice channel and starts a PerUserPCMSink
     via discord-ext-voice-recv (VoiceRecvClient).
  3. An auto-stop is scheduled for MAX_RECORDING_HOURS.
  4. GM runs /record stop (or auto-stop fires).
  5. Bot stops listening and leaves voice.
  6. Each user's 48 kHz stereo PCM has already been streamed to an on-disk WAV
     during capture; on stop those writers are closed and each raw WAV is
     resampled to 16 kHz mono WAV in
     {audio_temp_dir}/{session_id}/{discord_user_id}.wav (utils/audio.py).
  7. A speakers.json is written to the session directory mapping
     discord_user_id → display_name for backend speaker attribution.
  8. Bot notifies the backend via POST /api/bot/sessions/{id}/audio
     with the session directory path.
  9. Backend Celery task reads the WAVs, transcribes each speaker in
     parallel via Whisper, merges an attributed transcript, and
     summarises with the configured LLM.

Only one recording can be active per guild at a time.

Nothing from the recording is ever written to logs — only metadata:
session_id, duration in seconds, file sizes, speaker count.
"""

import asyncio
import json
import logging
import struct
import time
import uuid
import wave
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands
from discord.ext import voice_recv

from questboard_bot.services.recording_status import (
    build_recording_status,
    inactive_recording_status,
)
from questboard_bot.services.redis_bus import publish_recording_status
from questboard_bot.utils.audio import convert_to_whisper_wav

log = logging.getLogger(__name__)

# Written into a session dir once the backend has acked the audio upload and
# queued process_audio. Tells the bot's own audio_temp sweep (main.py) that
# this directory is now backend-owned and must never be swept, regardless of
# age. A leading dot keeps it out of process_audio's `session_dir.glob("*.wav")`
# and out of the speakers.json read.
HANDOFF_MARKER = ".handed-off"

# Denial messages for /record start|stop. They are deliberately distinct: a
# member must be able to tell "Quest Board says you're not the GM" apart from
# "Quest Board couldn't be asked", because the second one is a fail-closed deny
# that a retry may resolve.
DENIED_NOT_AUTHORIZED = (
    "Only the campaign GM or a member with **Manage Server** can start or stop "
    "a recording."
)
DENIED_UNVERIFIABLE = (
    "Could not verify your permission to do that right now — Quest Board is "
    "unreachable, or no campaign is linked to this server. Try again shortly."
)


# ── Per-user audio sink ────────────────────────────────────────────────────────


class PerUserPCMSink(voice_recv.AudioSink):
    """Streams 48 kHz stereo s16le PCM per Discord user to on-disk WAV files.

    Requests raw Opus bytes (wants_opus=True) and decodes them ourselves so we
    can skip the jitter buffer's PLC frames.  Rather than accumulating each
    speaker's PCM in a ``BytesIO`` (which grows toward full session length and
    is copied wholesale at stop), we open a ``wave.Wave_write`` per speaker on
    their first packet and ``writeframesraw`` each packet's PCM straight to the
    ``audio_temp`` volume.  Resident memory is therefore bounded to the OS file
    buffer plus one Opus frame regardless of session length; a crash also keeps
    whatever was already flushed to disk.

    The on-disk raw WAVs (``{session_id}_{user_id}_raw.wav`` in the audio_temp
    base dir) are the exact 48 kHz stereo files the finalize path used to build
    in RAM — ``_process`` resamples each to 16 kHz mono with FFmpeg unchanged.

    Discord voice audio is always 48 kHz, 2-channel, signed 16-bit LE PCM.
    """

    SAMPLE_RATE = 48_000
    CHANNELS = 2
    SAMPLE_WIDTH = 2  # bytes per sample (s16)

    # Discord sends this exact 3-byte payload as a DTX (silence/comfort-noise) packet.
    _OPUS_DTX = b'\xf8\xff\xfe'
    # One 20 ms frame of silence (960 samples × 2 ch × 2 bytes).
    _SILENCE_FRAME = bytes(960 * 2 * 2)
    # One second of silence, reused to pad late-joining speakers in bounded
    # chunks instead of allocating a single multi-GB zero buffer.
    _SILENCE_CHUNK = bytes(48_000 * 2 * 2)

    def __init__(self, out_dir: Path, session_id: uuid.UUID) -> None:
        super().__init__()
        self._out_dir = Path(out_dir)
        self._session_id = session_id
        self._writers: dict[int, wave.Wave_write] = {}
        self._paths: dict[int, Path] = {}
        self._decoders: dict[int, discord.opus.Decoder] = {}
        # user_id → total bytes streamed to that speaker's WAV (silence + PCM).
        # Used for live status reporting; independent of OS flush timing.
        self._written_bytes: dict[int, int] = {}
        # [total, errors, first_logged]
        self._stats: dict[int, list] = {}
        # Bytes on the first speaker's timeline — used to pad late-joining speakers.
        self._session_bytes: int = 0
        self._closed = False

    # ── AudioSink interface ────────────────────────────────────────────────

    def wants_opus(self) -> bool:
        """Receive raw Opus bytes; we decode ourselves to skip jitter-buffer PLC frames."""
        return True

    def _open_writer(self, uid: int) -> None:
        """Open (and register) a fresh 48 kHz stereo WAV writer for *uid*."""
        path = self._out_dir / f"{self._session_id}_{uid}_raw.wav"
        writer = wave.open(str(path), "wb")
        writer.setnchannels(self.CHANNELS)
        writer.setsampwidth(self.SAMPLE_WIDTH)
        writer.setframerate(self.SAMPLE_RATE)
        self._writers[uid] = writer
        self._paths[uid] = path
        self._written_bytes[uid] = 0

    def _write_frames(self, uid: int, data: bytes) -> None:
        # writeframesraw avoids a header seek per packet; close() patches the
        # RIFF/data sizes once at the end.
        self._writers[uid].writeframesraw(data)
        self._written_bytes[uid] += len(data)

    def _write_silence(self, uid: int, nbytes: int) -> None:
        """Stream *nbytes* of silence to *uid*'s WAV in bounded chunks."""
        writer = self._writers[uid]
        chunk = self._SILENCE_CHUNK
        remaining = nbytes
        while remaining > 0:
            n = min(remaining, len(chunk))
            writer.writeframesraw(chunk if n == len(chunk) else chunk[:n])
            remaining -= n
        self._written_bytes[uid] += nbytes

    def write(
        self,
        user: discord.Member | discord.User | None,
        data: voice_recv.VoiceData,
    ) -> None:
        if user is None:
            return
        opus_bytes = data.opus
        if not opus_bytes:
            # FakePackets (jitter-buffer PLC) have no decrypted_data — skip them.
            return

        uid = user.id
        if uid not in self._writers:
            self._decoders[uid] = discord.opus.Decoder()
            self._open_writer(uid)
            # Pad with silence so this speaker's timeline aligns with the session start.
            if self._session_bytes > 0:
                self._write_silence(uid, self._session_bytes)
            self._stats[uid] = [0, 0, False]  # total, errors, first_logged

        stats = self._stats[uid]
        stats[0] += 1

        # DTX silence packet — write one 20 ms silence frame to keep timeline.
        if opus_bytes == self._OPUS_DTX:
            self._write_frames(uid, self._SILENCE_FRAME)
            if uid == next(iter(self._writers)):
                self._session_bytes += len(self._SILENCE_FRAME)
            return

        # Log the first packet to verify Opus TOC bytes.
        if not stats[2]:
            stats[2] = True
            try:
                frames = discord.opus.Decoder.packet_get_nb_frames(opus_bytes)
                spf = discord.opus.Decoder.packet_get_samples_per_frame(opus_bytes)
            except Exception:
                frames = spf = -1
            log.info(
                "AUDIO_DIAG first_packet user=%s len=%d toc=0x%02x frames=%d spf=%d hex=%s",
                uid, len(opus_bytes), opus_bytes[0], frames, spf,
                opus_bytes[:16].hex(),
            )

        try:
            pcm = self._decoders[uid].decode(opus_bytes, fec=False)
            self._write_frames(uid, pcm)
            if uid == next(iter(self._writers)):
                self._session_bytes += len(pcm)
        except discord.opus.OpusError:
            self._decoders[uid] = discord.opus.Decoder()
            stats[1] += 1
            if stats[1] <= 3:
                log.info(
                    "AUDIO_DIAG error_packet user=%s error_count=%d len=%d toc=0x%02x hex=%s",
                    uid, stats[1], len(opus_bytes),
                    opus_bytes[0] if opus_bytes else 0,
                    opus_bytes[:16].hex(),
                )

    def cleanup(self) -> None:
        # Called by voice_recv on stop_listening(). Close the writers (finalising
        # each WAV header) but leave the files on disk — _process() reads them.
        self.close()

    def close(self) -> None:
        """Close all WAV writers, finalising their headers. Idempotent."""
        if self._closed:
            return
        self._closed = True
        for uid, writer in self._writers.items():
            try:
                writer.close()
            except Exception as exc:
                log.warning("Error closing WAV writer for user %s: %s", uid, exc)
        for uid, stats in self._stats.items():
            total, errors, _ = stats
            path = self._paths.get(uid)
            file_bytes = path.stat().st_size if path and path.exists() else 0
            peak = self._peak_amplitude(path) if path else 0
            log.info(
                "Audio stats user=%s: total=%d errors=%d file_bytes=%d peak_amplitude=%d",
                uid, total, errors, file_bytes, peak,
            )
        self._decoders.clear()

    @staticmethod
    def _peak_amplitude(path: Path) -> int:
        """Peak |sample| over the first ~0.5 s of *path* (bounded diagnostic read)."""
        try:
            with wave.open(str(path), "rb") as rf:
                frames = rf.readframes(min(rf.getnframes(), 24_000))
        except Exception:
            return 0
        if len(frames) < 2:
            return 0
        shorts = struct.unpack_from(f"<{len(frames) // 2}h", frames)
        return max((abs(s) for s in shorts), default=0)

    # ── Accessors ──────────────────────────────────────────────────────────

    @property
    def audio_files(self) -> dict[int, Path]:
        """Dict of user_id → on-disk raw 48 kHz stereo WAV path for that user."""
        return dict(self._paths)

    def bytes_written(self) -> dict[int, int]:
        """Dict of user_id → total PCM bytes streamed so far (live progress)."""
        return dict(self._written_bytes)


# ── Cog ───────────────────────────────────────────────────────────────────────


class RecordingCog(commands.Cog, name="Recording"):
    """Voice recording, transcription, and summarisation pipeline."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        # guild_id → _RecordingSession  (one active recording per guild)
        self._active: dict[int, "_RecordingSession"] = {}
        # guild IDs currently going through the setup awaits (between guard check and
        # state insertion) — prevents a second /record start slipping through the gap.
        self._starting: set[int] = set()
        self._publish_tasks: dict[int, asyncio.Task] = {}

    # ── Authorization ─────────────────────────────────────────────────────────

    async def _denial_reason(self, interaction: discord.Interaction) -> str | None:
        """Return None if the invoker may control recording, else a denial message.

        Manage Server is checked first: it is local and free.  Otherwise the
        invoker must be the verified-linked Quest Board GM of a campaign in this
        guild, which costs one API call.  Any failure to resolve that — network
        error, no campaign linked — denies.
        """
        perms = getattr(interaction.user, "guild_permissions", None)
        if perms is not None and perms.manage_guild:
            return None

        try:
            gms = await self.bot.api.get_guild_gms(str(interaction.guild.id))
        except Exception as exc:
            log.warning(
                "Could not resolve GMs for guild %s: %s", interaction.guild.id, exc
            )
            return DENIED_UNVERIFIABLE

        if gms is None:
            return DENIED_UNVERIFIABLE

        user_id = str(interaction.user.id)
        if any(gm.discord_user_id == user_id for gm in gms):
            return None
        return DENIED_NOT_AUTHORIZED

    # ── /record group ─────────────────────────────────────────────────────────

    record = app_commands.Group(
        name="record",
        description="Record a voice session for transcription.",
    )

    @record.command(name="start", description="Start recording the current voice session.")
    @app_commands.describe(session_id="Quest Board session ID to attach the recording to.")
    async def record_start(
        self, interaction: discord.Interaction, session_id: str
    ) -> None:
        """Join the GM's voice channel and begin recording."""
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message(
                "This command must be used in a server.", ephemeral=True
            )
            return

        denial = await self._denial_reason(interaction)
        if denial is not None:
            await interaction.response.send_message(denial, ephemeral=True)
            return

        if guild.id in self._active or guild.id in self._starting:
            await interaction.response.send_message(
                "A recording is already in progress for this server. "
                "Run `/record stop` to finish it first.",
                ephemeral=True,
            )
            return

        # Validate the session_id format early.
        try:
            session_uuid = uuid.UUID(session_id)
        except ValueError:
            await interaction.response.send_message(
                f"`{session_id}` is not a valid session ID. "
                "Copy the UUID from the Quest Board session page.",
                ephemeral=True,
            )
            return

        # The GM must be in a voice channel.
        member = interaction.user
        if not isinstance(member, discord.Member) or member.voice is None or member.voice.channel is None:
            await interaction.response.send_message(
                "You need to be in a voice channel to start a recording.",
                ephemeral=True,
            )
            return

        voice_channel = member.voice.channel

        # Reserve the guild slot before any awaits so a concurrent /record start
        # from the same guild fails the guard above rather than racing through.
        self._starting.add(guild.id)
        try:
            # Fetch session metadata for the announcement (best-effort).
            session_title = "Unknown Session"
            campaign_name = "Quest Board"
            game_system: str | None = None
            try:
                timeslots = await self.bot.api.get_session_timeslots(session_uuid)
                campaign_name = timeslots.campaign_name or campaign_name
                game_system = timeslots.game_system
            except Exception as exc:
                log.warning("Could not fetch session metadata for %s: %s", session_id, exc)

            await interaction.response.defer()

            # Join the voice channel using VoiceRecvClient for audio receiving.
            try:
                vc = await voice_channel.connect(cls=voice_recv.VoiceRecvClient)
            except discord.ClientException as exc:
                await interaction.followup.send(
                    f"Could not join voice channel: {exc}", ephemeral=True
                )
                return
            except Exception as exc:
                log.error("Unexpected error joining voice channel: %s", exc)
                await interaction.followup.send(
                    "An unexpected error occurred while joining the voice channel.",
                    ephemeral=True,
                )
                return

            # Set up the sink and start listening.
            audio_dir = Path(self.bot.settings.audio_temp_dir)
            audio_dir.mkdir(parents=True, exist_ok=True)
            audio_dir.chmod(0o700)

            sink = PerUserPCMSink(audio_dir, session_uuid)
            vc.listen(sink)

            rec = _RecordingSession(
                session_id=session_uuid,
                session_title=session_title,
                campaign_name=campaign_name,
                game_system=game_system,
                guild_id=str(guild.id),
                channel_id=str(interaction.channel_id),
                voice_client=vc,
                sink=sink,
                text_channel=interaction.channel,
                audio_dir=audio_dir,
                started_at=time.monotonic(),
            )
            self._active[guild.id] = rec
            self._start_status_publisher(guild.id)

            # Schedule the auto-stop.
            max_seconds = self.bot.settings.max_recording_hours * 3600
            rec.auto_stop_handle = asyncio.get_event_loop().call_later(
                max_seconds,
                lambda: asyncio.create_task(
                    self._auto_stop(guild.id, interaction.channel),
                    name=f"auto-stop-{guild.id}",
                ),
            )

            await interaction.followup.send(
                embed=_recording_started_embed(session_title, campaign_name, voice_channel.name)
            )
            log.info(
                "Recording started: session=%s guild=%s voice_channel=%s",
                session_id, guild.id, voice_channel.name,
            )
        finally:
            self._starting.discard(guild.id)

    # ── API-triggered start/stop (called from the webapp via aiohttp handler) ───

    async def start_from_api(
        self,
        session_id: uuid.UUID,
        guild_id: int,
        text_channel_id: int,
    ) -> dict:
        """Start a recording triggered by the webapp (no Discord interaction).

        Finds the most-populated non-AFK voice channel in the guild and joins
        it.  The text channel (notification_channel_id) is used for announcements.
        Returns a dict with ``voice_channel`` name on success, raises RuntimeError
        on failure.
        """
        guild = self.bot.get_guild(guild_id)
        if guild is None:
            raise RuntimeError("Bot is not in this server.")

        if guild.id in self._active or guild.id in self._starting:
            raise RuntimeError("A recording is already in progress for this server.")

        self._starting.add(guild.id)
        try:
            text_channel = guild.get_channel(text_channel_id)

            # Pick the most-populated non-AFK voice channel.
            afk_id = guild.afk_channel.id if guild.afk_channel else None
            candidates = [
                ch for ch in guild.voice_channels
                if ch.id != afk_id and len(ch.members) > 0
            ]
            if not candidates:
                raise RuntimeError(
                    "No one is in a voice channel. Join a voice channel first, "
                    "then start the recording."
                )
            voice_channel = max(candidates, key=lambda ch: len(ch.members))

            try:
                vc = await voice_channel.connect(cls=voice_recv.VoiceRecvClient)
            except discord.ClientException as exc:
                raise RuntimeError(f"Could not join voice channel: {exc}") from exc

            session_title = "Unknown Session"
            campaign_name = "Quest Board"
            game_system: str | None = None
            try:
                timeslots = await self.bot.api.get_session_timeslots(session_id)
                session_title = timeslots.title or session_title
                campaign_name = timeslots.campaign_name or campaign_name
                game_system = timeslots.game_system
            except Exception as exc:
                log.warning("Could not fetch session metadata for %s: %s", session_id, exc)

            audio_dir = Path(self.bot.settings.audio_temp_dir)
            audio_dir.mkdir(parents=True, exist_ok=True)

            sink = PerUserPCMSink(audio_dir, session_id)
            vc.listen(sink)

            rec = _RecordingSession(
                session_id=session_id,
                session_title=session_title,
                campaign_name=campaign_name,
                game_system=game_system,
                guild_id=str(guild.id),
                channel_id=str(text_channel_id),
                voice_client=vc,
                sink=sink,
                text_channel=text_channel,
                audio_dir=audio_dir,
                started_at=time.monotonic(),
            )
            self._active[guild.id] = rec
            self._start_status_publisher(guild.id)

            max_seconds = self.bot.settings.max_recording_hours * 3600
            rec.auto_stop_handle = asyncio.get_event_loop().call_later(
                max_seconds,
                lambda: asyncio.create_task(
                    self._auto_stop(guild.id, text_channel),
                    name=f"auto-stop-{guild.id}",
                ),
            )

            if text_channel:
                await text_channel.send(
                    embed=_recording_started_embed(session_title, campaign_name, voice_channel.name)
                )

            log.info(
                "Recording started via API: session=%s guild=%s voice_channel=%s",
                session_id, guild_id, voice_channel.name,
            )
            return {"voice_channel": voice_channel.name}
        finally:
            self._starting.discard(guild.id)

    async def stop_from_api(self, guild_id: int) -> None:
        """Stop an active recording triggered by the webapp."""
        if guild_id not in self._active:
            raise RuntimeError("No recording is currently active in this server.")
        rec = self._active[guild_id]
        text_channel = rec.text_channel
        await self._stop_recording(guild_id, text_channel)

    @record.command(name="stop", description="Stop recording and process the transcript.")
    async def record_stop(self, interaction: discord.Interaction) -> None:
        """Stop the active recording and kick off the processing pipeline."""
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message(
                "This command must be used in a server.", ephemeral=True
            )
            return

        denial = await self._denial_reason(interaction)
        if denial is not None:
            await interaction.response.send_message(denial, ephemeral=True)
            return

        if guild.id not in self._active:
            await interaction.response.send_message(
                "No recording is currently active in this server.",
                ephemeral=True,
            )
            return

        await interaction.response.defer()
        await self._stop_recording(guild.id, interaction.channel)

    # ── Internal stop / pipeline ──────────────────────────────────────────────

    async def _auto_stop(self, guild_id: int, channel: discord.TextChannel) -> None:
        """Called by the scheduled auto-stop when MAX_RECORDING_HOURS elapses."""
        if guild_id not in self._active:
            return
        log.info("Auto-stopping recording for guild %s (max hours reached).", guild_id)
        await channel.send(
            "⏱️ Maximum recording time reached — stopping automatically."
        )
        await self._stop_recording(guild_id, channel)

    async def _stop_recording(
        self, guild_id: int, channel: discord.abc.Messageable
    ) -> None:
        """Stop listening and hand off to the processing pipeline."""
        rec = self._active.pop(guild_id, None)
        if rec is None:
            return

        self._stop_status_publisher(guild_id)
        await self._publish_status(guild_id, inactive_recording_status())

        if rec.auto_stop_handle is not None:
            rec.auto_stop_handle.cancel()

        duration_s = int(time.monotonic() - rec.started_at)

        # Snapshot the in-channel-but-silent members (#114) BEFORE we disconnect,
        # while the voice channel membership is still known. These are members
        # present in voice with no captured audio; the backend proposes them as
        # attendance source=in_channel_silent.
        try:
            status = build_recording_status(self.bot, rec)
            uncaptured_member_ids = [
                m["user_id"] for m in status.get("uncaptured_members", [])
            ]
        except Exception as exc:
            log.warning("Could not compute uncaptured members for guild %s: %s", guild_id, exc)
            uncaptured_member_ids = []

        try:
            rec.voice_client.stop_listening()
        except Exception as exc:
            log.warning("Error stopping recording sink: %s", exc)

        try:
            await rec.voice_client.disconnect(force=True)
        except Exception as exc:
            log.warning("Error disconnecting from voice: %s", exc)

        await channel.send(
            "⏹️ Recording stopped. Processing transcript — this may take a few minutes…"
        )

        asyncio.create_task(
            self._process(rec, channel, duration_s, uncaptured_member_ids),
            name=f"process-{rec.session_id}",
        )

    def _start_status_publisher(self, guild_id: int) -> None:
        self._stop_status_publisher(guild_id)
        self._publish_tasks[guild_id] = asyncio.create_task(
            self._status_publisher(guild_id),
            name=f"recording-status-{guild_id}",
        )

    def _stop_status_publisher(self, guild_id: int) -> None:
        task = self._publish_tasks.pop(guild_id, None)
        if task is not None:
            task.cancel()

    async def _status_publisher(self, guild_id: int) -> None:
        try:
            while guild_id in self._active:
                rec = self._active[guild_id]
                await self._publish_status(guild_id, build_recording_status(self.bot, rec))
                await asyncio.sleep(2)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Recording status publisher stopped for guild %s: %s", guild_id, exc)

    async def _publish_status(self, guild_id: int, payload: dict) -> None:
        try:
            await publish_recording_status(self.bot.settings.redis_url, guild_id, payload)
        except Exception as exc:
            log.warning("Could not publish recording status for guild %s: %s", guild_id, exc)

    async def _process(
        self,
        rec: "_RecordingSession",
        channel: discord.abc.Messageable,
        duration_s: int,
        uncaptured_member_ids: list[str] | None = None,
    ) -> None:
        """Resample the streamed per-user WAVs → 16 kHz WAVs → notify backend."""
        # Ensure every WAV writer is closed and its header finalised before we
        # read the files (idempotent — cleanup() normally closed them at stop).
        rec.sink.close()

        audio_files = rec.sink.audio_files
        # Track every raw WAV so a mid-loop failure still cleans them all up.
        raw_wav_files: list[Path] = list(audio_files.values())
        session_dir: Path | None = None

        try:
            if not audio_files:
                await channel.send(
                    "⚠️ No audio was captured. The recording may have been too short "
                    "or the bot had no voice data to process."
                )
                return

            # ── Create per-session directory ──────────────────────────────────
            session_dir = rec.audio_dir / str(rec.session_id)
            session_dir.mkdir(parents=True, exist_ok=True)
            session_dir.chmod(0o700)

            # ── Resample each user's streamed raw WAV to 16 kHz mono ──────────
            speakers: dict[str, str] = {}   # discord_user_id → display_name
            total_size = 0

            for user_id, raw_wav in audio_files.items():
                user_id_str = str(user_id)
                if not raw_wav.exists():
                    continue
                raw_bytes = raw_wav.stat().st_size

                # Resample the already-on-disk 48 kHz stereo WAV to a
                # Whisper-compatible 16 kHz mono WAV.
                out_wav = session_dir / f"{user_id_str}.wav"
                await convert_to_whisper_wav(raw_wav, out_wav)
                total_size += out_wav.stat().st_size

                # Delete raw WAV immediately after conversion.
                raw_wav.unlink(missing_ok=True)
                if raw_wav in raw_wav_files:
                    raw_wav_files.remove(raw_wav)

                # Resolve display name from the Discord cache (best-effort).
                try:
                    discord_user = self.bot.get_user(int(user_id_str))
                    display_name = discord_user.display_name if discord_user else user_id_str
                except (ValueError, TypeError):
                    display_name = user_id_str
                speakers[user_id_str] = display_name
                log.info(
                    "Converted audio: user=%s raw_bytes=%d wav_bytes=%d",
                    user_id_str, raw_bytes, out_wav.stat().st_size,
                )

            # ── Write speakers.json for backend attribution ───────────────────
            speakers_file = session_dir / "speakers.json"
            speakers_file.write_text(json.dumps(speakers, ensure_ascii=False))

            log.info(
                "Audio prepared: session=%s speakers=%d duration=%ds total_bytes=%d",
                rec.session_id, len(speakers), duration_s, total_size,
            )

            # ── Notify backend (session dir stays on volume) ──────────────────
            try:
                await self.bot.api.post_audio_tracks(
                    session_id=rec.session_id,
                    session_dir=str(session_dir),
                    guild_id=rec.guild_id,
                    channel_id=rec.channel_id,
                    duration_seconds=duration_s,
                    uncaptured_member_ids=uncaptured_member_ids or [],
                )
                log.info("Audio tracks submitted for session %s.", rec.session_id)
                # Mark the dir as backend-owned so the bot's startup sweep never
                # touches it, however long it sits waiting on Whisper/Celery or
                # GM review. Leading-dot name — ignored by process_audio's
                # session_dir.glob("*.wav") and speakers.json reads.
                (session_dir / HANDOFF_MARKER).write_text(str(rec.session_id))
            except Exception as exc:
                log.error(
                    "Failed to notify backend for session %s: %s", rec.session_id, exc
                )
                await channel.send(
                    "⚠️ The recording was saved but could not be submitted to Quest Board. "
                    "Check the bot logs — an admin can retry processing from the console."
                )
                return

            await channel.send(
                embed=_uploaded_embed(rec.session_title, rec.campaign_name, duration_s)
            )

        except Exception as exc:
            log.exception(
                "Unhandled error in recording pipeline for session %s: %s",
                rec.session_id, exc,
            )
            await channel.send(
                f"⚠️ An error occurred while processing the recording: {exc}\n"
                "Check the bot logs for details."
            )

        finally:
            # Clean up any leftover raw WAV files.
            for p in raw_wav_files:
                p.unlink(missing_ok=True)


# ── Data class ─────────────────────────────────────────────────────────────────


class _RecordingSession:
    """Holds all state for one active or recently-completed recording."""

    __slots__ = (
        "session_id", "session_title", "campaign_name", "game_system",
        "guild_id", "channel_id",
        "voice_client", "sink", "text_channel", "audio_dir",
        "started_at", "auto_stop_handle",
    )

    def __init__(
        self,
        session_id: uuid.UUID,
        session_title: str,
        campaign_name: str,
        game_system: str | None,
        guild_id: str,
        channel_id: str,
        voice_client: voice_recv.VoiceRecvClient,
        sink: PerUserPCMSink,
        text_channel,
        audio_dir: Path,
        started_at: float,
    ) -> None:
        self.session_id = session_id
        self.session_title = session_title
        self.campaign_name = campaign_name
        self.game_system = game_system
        self.guild_id = guild_id
        self.channel_id = channel_id
        self.voice_client = voice_client
        self.sink = sink
        self.text_channel = text_channel
        self.audio_dir = audio_dir
        self.started_at = started_at
        self.auto_stop_handle: asyncio.TimerHandle | None = None


# ── Embed helpers ─────────────────────────────────────────────────────────────

_COLOR_RECORDING = 0xED4245   # Red — live
_COLOR_UPLOADED = 0xFEE75C    # Yellow — processing


def _recording_started_embed(
    session_title: str, campaign_name: str, voice_channel_name: str
) -> discord.Embed:
    embed = discord.Embed(
        title=f"🔴 Recording started — {session_title}",
        color=_COLOR_RECORDING,
    )
    embed.add_field(name="Voice channel", value=voice_channel_name, inline=True)
    embed.set_footer(
        text=f"{campaign_name} • Run /record stop when the session ends"
    )
    return embed


def _uploaded_embed(
    session_title: str,
    campaign_name: str,
    duration_s: int,
) -> discord.Embed:
    hours, remainder = divmod(duration_s, 3600)
    minutes = remainder // 60
    duration_label = f"{hours}h {minutes}m" if hours else f"{minutes}m"

    embed = discord.Embed(
        title=f"⏳ Recording uploaded — {session_title}",
        description="The audio has been submitted for transcription and summarisation. "
                    "You'll be notified here when the summary is ready.",
        color=_COLOR_UPLOADED,
    )
    embed.add_field(name="Duration", value=duration_label, inline=True)
    embed.set_footer(text=f"{campaign_name} • Processing on Quest Board")
    return embed


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(RecordingCog(bot))
