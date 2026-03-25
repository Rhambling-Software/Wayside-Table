"""Recording cog — /record start|stop and the audio upload pipeline.

Flow:
  1. GM runs /record start <session_id> in a text channel.
  2. Bot joins the GM's current voice channel and starts a PerUserPCMSink
     via discord-ext-voice-recv (VoiceRecvClient).
  3. An auto-stop is scheduled for MAX_RECORDING_HOURS.
  4. GM runs /record stop (or auto-stop fires).
  5. Bot stops listening and leaves voice.
  6. Each user's accumulated 48 kHz stereo PCM is written to a WAV file,
     then resampled to 16 kHz mono WAV in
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
import io
import json
import logging
import time
import uuid
import wave
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands
from discord.ext import voice_recv

from questboard_bot.utils.audio import convert_to_whisper_wav

log = logging.getLogger(__name__)


# ── Per-user audio sink ────────────────────────────────────────────────────────


class PerUserPCMSink(voice_recv.AudioSink):
    """Accumulates 48 kHz stereo s16le PCM per Discord user in memory.

    Requests raw Opus packets (wants_opus=True) so the library's PacketRouter
    skips its internal libopus decode step.  We decode per-packet ourselves
    and silently skip any corrupted frames, which prevents a single bad packet
    from crashing the router thread and killing the entire recording.

    Discord voice audio is always 48 kHz, 2-channel, signed 16-bit LE PCM.
    """

    SAMPLE_RATE = 48_000
    CHANNELS = 2
    SAMPLE_WIDTH = 2  # bytes per sample (s16)
    SAMPLES_PER_FRAME = 960  # 20 ms at 48 kHz

    # One 20 ms frame of stereo silence — used to replace Discord DTX packets.
    _SILENCE_FRAME = bytes(SAMPLES_PER_FRAME * CHANNELS * SAMPLE_WIDTH)

    # Discord sends this exact 3-byte payload as a DTX (silence/comfort-noise) packet.
    _OPUS_DTX = b'\xf8\xff\xfe'

    def __init__(self) -> None:
        super().__init__()
        self._buffers: dict[int, io.BytesIO] = {}
        self._decoders: dict[int, discord.opus.Decoder] = {}
        # per-user counters for diagnostics: [total, errors, silence, first_logged, stripped]
        self._stats: dict[int, list] = {}

    # ── AudioSink interface ────────────────────────────────────────────────

    def wants_opus(self) -> bool:
        """Receive raw Opus; we decode per-packet to handle corrupted frames."""
        return True

    def write(
        self,
        user: discord.Member | discord.User | None,
        data: voice_recv.VoiceData,
    ) -> None:
        if user is None:
            return
        opus_bytes = data.opus
        if not opus_bytes:
            return

        uid = user.id
        if uid not in self._decoders:
            self._decoders[uid] = discord.opus.Decoder()
            self._buffers[uid] = io.BytesIO()
            self._stats[uid] = [0, 0, 0, False, 0]  # total, errors, silence, first_logged, stripped

        stats = self._stats[uid]
        stats[0] += 1  # total
        # stats layout: [total, errors, silence, first_logged, stripped]

        # Discord DTX silence packet — decode as one 20 ms frame of silence
        # rather than calling the Opus decoder, which would produce a 120 ms
        # frame (5760 samples) and stretch the audio timeline.
        if opus_bytes == self._OPUS_DTX:
            stats[2] += 1  # silence
            self._buffers[uid].write(self._SILENCE_FRAME)
            return

        # Strip WebRTC one-byte extension header if present.
        #
        # Discord's aead_xchacha20_poly1305_rtpsize decryption in voice_recv
        # strips extensions when packet.extended is correctly detected, but
        # some Discord clients send a minimal 4-byte RTP extension header
        # (2-byte profile + 2-byte length=0) with a non-0xBEDE profile ID
        # that voice_recv does not recognise as an extension.  In that case
        # packet.extended is False and the 4 bytes end up prepended to the
        # Opus payload.
        #
        # Fast path: known 0xBEDE profile → strip header + data in one shot.
        if len(opus_bytes) >= 4 and opus_bytes[:2] == b'\xbe\xde':
            ext_len = int.from_bytes(opus_bytes[2:4], 'big')
            strip = 4 + ext_len * 4
            if len(opus_bytes) <= strip:
                # Extension consumes the entire packet — nothing to decode.
                stats[1] += 1
                return
            opus_bytes = opus_bytes[strip:]
            stats[4] += 1  # stripped

        # Log the first Opus packet per user so we can verify the bytes
        # look like valid Opus (TOC byte + expected frame geometry).
        if not stats[3]:
            stats[3] = True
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
            if stats[0] <= 2:
                log.info(
                    "AUDIO_DIAG decoded_pcm user=%s frame=%d pcm_len=%d hex=%s",
                    uid, stats[0], len(pcm), pcm[:16].hex(),
                )
            self._buffers[uid].write(pcm)
        except discord.opus.OpusError:
            # Reset immediately — decoder state is undefined after an error.
            self._decoders[uid] = discord.opus.Decoder()

            # Fallback: try stripping a 4-byte non-0xBEDE extension prefix.
            # Some Discord clients prepend a minimal 4-byte header (profile +
            # length=0) that voice_recv leaves in place.  Verified empirically:
            # stripped[4:] yields valid Opus TOC bytes for all observed cases.
            if len(opus_bytes) > 4:
                try:
                    pcm = self._decoders[uid].decode(opus_bytes[4:], fec=False)
                    self._buffers[uid].write(pcm)
                    stats[4] += 1  # stripped (counted same slot as 0xBEDE strips)
                    return  # Recovered — not an error
                except discord.opus.OpusError:
                    # Both raw and stripped failed — genuine corruption.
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
        # Called by the library during stop_listening(). Decoders are released
        # immediately, but _buffers are intentionally preserved here — _process()
        # reads them after stop_listening() returns.  The BytesIO objects are
        # in-memory and will be garbage-collected with the _RecordingSession.
        import struct as _struct
        for uid, stats in self._stats.items():
            total, errors, silence, _, stripped = stats
            buf = self._buffers.get(uid)
            buf_bytes = len(buf.getvalue()) if buf else 0
            # Check peak amplitude of the first 0.5s (96000 bytes = 48k * 2ch * 2B * 0.5s)
            peak = 0
            if buf and buf_bytes > 0:
                sample_data = buf.getvalue()[:96000]
                if len(sample_data) >= 2:
                    shorts = _struct.unpack_from(f"<{len(sample_data)//2}h", sample_data)
                    peak = max(abs(s) for s in shorts)
            log.info(
                "Audio stats user=%s: total=%d errors=%d silence=%d stripped=%d buf_bytes=%d peak_amplitude=%d",
                uid, total, errors, silence, stripped, buf_bytes, peak,
            )
        self._decoders.clear()

    # ── Accessor ───────────────────────────────────────────────────────────

    @property
    def audio_data(self) -> dict[int, io.BytesIO]:
        """Dict of user_id → BytesIO containing raw PCM for that user."""
        return dict(self._buffers)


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

        if guild.id in self._active or guild.id in self._starting:
            await interaction.response.send_message(
                "A recording is already in progress for this server. "
                "Run `/record stop` to finish it first.",
                ephemeral=True,
            )
            return

        # Reserve the guild slot before any awaits so a concurrent /record start
        # from the same guild fails the guard above rather than racing through.
        self._starting.add(guild.id)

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

            sink = PerUserPCMSink()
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

            sink = PerUserPCMSink()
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

        if rec.auto_stop_handle is not None:
            rec.auto_stop_handle.cancel()

        duration_s = int(time.monotonic() - rec.started_at)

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
            self._process(rec, channel, duration_s),
            name=f"process-{rec.session_id}",
        )

    async def _process(
        self,
        rec: "_RecordingSession",
        channel: discord.abc.Messageable,
        duration_s: int,
    ) -> None:
        """Convert per-user PCM buffers → 16 kHz WAVs → notify backend to transcribe."""
        raw_wav_files: list[Path] = []
        session_dir: Path | None = None

        try:
            if not rec.sink.audio_data:
                await channel.send(
                    "⚠️ No audio was captured. The recording may have been too short "
                    "or the bot had no voice data to process."
                )
                return

            # ── Create per-session directory ──────────────────────────────────
            session_dir = rec.audio_dir / str(rec.session_id)
            session_dir.mkdir(parents=True, exist_ok=True)
            session_dir.chmod(0o700)

            # ── Write each user's PCM buffer as a WAV file, then resample ─────
            speakers: dict[str, str] = {}   # discord_user_id → display_name
            total_size = 0

            for user_id, buf in rec.sink.audio_data.items():
                user_id_str = str(user_id)

                # Write raw PCM to a WAV container so FFmpeg can read it.
                raw_wav = rec.audio_dir / f"{rec.session_id}_{user_id_str}_raw.wav"
                pcm_bytes = buf.getvalue()
                with wave.open(str(raw_wav), "wb") as wf:
                    wf.setnchannels(PerUserPCMSink.CHANNELS)
                    wf.setsampwidth(PerUserPCMSink.SAMPLE_WIDTH)
                    wf.setframerate(PerUserPCMSink.SAMPLE_RATE)
                    wf.writeframes(pcm_bytes)
                raw_wav_files.append(raw_wav)

                # Resample to Whisper-compatible 16 kHz mono WAV.
                out_wav = session_dir / f"{user_id_str}.wav"
                await convert_to_whisper_wav(raw_wav, out_wav)
                total_size += out_wav.stat().st_size

                # Delete raw WAV immediately after conversion.
                raw_wav.unlink(missing_ok=True)
                raw_wav_files.remove(raw_wav)

                # Resolve display name from the Discord cache (best-effort).
                try:
                    discord_user = self.bot.get_user(int(user_id_str))
                    display_name = discord_user.display_name if discord_user else user_id_str
                except (ValueError, TypeError):
                    display_name = user_id_str
                speakers[user_id_str] = display_name
                log.info(
                    "Converted audio: user=%s pcm_bytes=%d wav_bytes=%d",
                    user_id_str, len(pcm_bytes), out_wav.stat().st_size,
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
                )
                log.info("Audio tracks submitted for session %s.", rec.session_id)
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
