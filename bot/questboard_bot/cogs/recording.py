"""Recording cog — /record start|stop and the audio upload pipeline.

Flow:
  1. GM runs /record start <session_id> in a text channel.
  2. Bot joins the GM's current voice channel and starts a PerUserPCMSink
     via discord-ext-voice-recv (VoiceRecvClient).
  3. An auto-stop is scheduled for MAX_RECORDING_HOURS.
  4. GM runs /record stop (or auto-stop fires).
  5. Bot stops listening and leaves voice.
  6. Each user's audio has already been converted to 16 kHz mono and streamed
     to an on-disk headerless .s16le track during capture, placed against a
     single session wall clock so every track covers the same span; on stop
     those writers are tail-padded to the session duration, closed, and each
     raw track is wrapped in a WAV header as
     {audio_temp_dir}/{session_id}/{discord_user_id}.wav (utils/audio.py).
  7. A speakers.json is written to the session directory mapping
     discord_user_id → display_name for backend speaker attribution.
  8. Bot notifies the backend via POST /api/bot/sessions/{id}/audio
     with the session directory path.
  9. Backend Celery task reads the WAVs, transcribes each speaker's track
     via Whisper, merges an attributed transcript, and
     summarises with the configured LLM.

Only one recording can be active per guild at a time.

Nothing from the recording is ever written to logs — only metadata:
session_id, duration in seconds, file sizes, speaker count.
"""

import asyncio
import json
import logging
import re
import shutil
import struct
import time
import uuid
import wave
from datetime import timezone
from pathlib import Path

import discord
import numpy as np
from discord import app_commands
from discord.ext import commands
from discord.ext import voice_recv

from questboard_bot.api_client import (
    AudioAlreadySubmittedError,
    QuestBoardApiError,
    user_message_for,
)
from questboard_bot.services.recording_state import (
    clear_active_recording,
    load_active_recording,
    load_all_active_recordings,
    save_active_recording,
)
from questboard_bot.services.recording_status import (
    build_recording_status,
    inactive_recording_status,
    unknown_speaker_label,
)
from questboard_bot import faces
from questboard_bot.services import voice_link
from questboard_bot.utils import capture_health, chime
from questboard_bot.services.redis_bus import publish_recording_status
from questboard_bot.utils.audio import convert_to_whisper_wav, wrap_raw_as_wav
from questboard_bot.utils.resample import Downsampler

log = logging.getLogger(__name__)

# Written into a session dir once the backend has acked the audio upload and
# queued process_audio. Tells the bot's own audio_temp sweep (main.py) that
# this directory is now backend-owned and must never be swept, regardless of
# age. A leading dot keeps it out of process_audio's `session_dir.glob("*.wav")`
# and out of the speakers.json read.
HANDOFF_MARKER = ".handed-off"

# Written into a session dir the moment it is created, before anything is sent
# anywhere (#399). Records what the handoff needs so a failed upload can be
# retried on the next startup, and — more importantly — states plainly that
# this directory holds a real recording.
#
# The marker above only ever appeared *after* a successful ack, which left four
# ways to end up with hours of captured speech in an unmarked directory: the
# upload failing, the bot crashing between the ack and the marker write, the
# bot crashing mid-recording, and #397's own "this session already has a
# transcript" branch, which tells the GM in bold that **nothing was lost** and
# then returns without marking anything. The sweep deleted all four an hour
# later.
RECORDING_MANIFEST = ".recording.json"
#: The stop's verdict on whether the audio decoded (#1492 follow-up), beside
#: the WAVs. Leading dot, like the manifest, so nothing globbing ``*.json``
#: for speakers takes it for one.
CAPTURE_HEALTH_FILE = ".capture-health.json"

# Test the bot (D124, #824): a short recording attached to no session. Its
# audio lives in {audio_temp}/tests/{test_id}/ — raw tracks and WAVs alike —
# and never in the root, because the root is what crash recovery reads: a raw
# track there is taken for an interrupted *session* and posted to a session
# route that would 404 for ever. Recovery never looks in here, and a test cut
# short by a crash is marked failed by the backend's sweep instead. A test's
# audio is never kept (D150), so the startup sweep deletes any it finds that
# the backend has not taken (``clear_abandoned_tests``).
TESTS_DIRNAME = "tests"
# D150's thirty seconds is the backend's to choose; these only bound what the
# bot will agree to, so a bad request cannot turn a test into a session.
TEST_MIN_SECONDS = 5
TEST_MAX_SECONDS = 120
NO_ONE_TO_TEST = "Nobody is in a voice channel. Join one, then test."


#: How a half-converted directory's ``last_error`` starts, so recovery can tell
#: it from one that is finished but was refused.
CONVERSION_UNFINISHED = "conversion did not finish"

#: A take id, as the sink writes it into its raw tracks' names (#1613).
_TAKE_ID = re.compile(r"[0-9a-f]{8}")


def write_recording_manifest(
    session_dir: Path,
    *,
    session_id,
    guild_id: str,
    channel_id: str,
    take_id: str | None = None,
) -> None:
    """Record what this directory is, and what a retry would need.

    Best-effort: a manifest that cannot be written must not fail a recording
    that has already been captured. The sweep's safety does not depend on this
    file — it refuses to delete any directory containing audio regardless — so
    a missing manifest costs an automatic retry, not the recording.
    """
    payload = {
        "session_id": str(session_id),
        "guild_id": str(guild_id or ""),
        "channel_id": str(channel_id or ""),
        "created_at": time.time(),
        "handed_off": False,
        "attempts": 0,
        "last_error": None,
    }
    # Which take of the session this directory holds (#1613). Recovery matches
    # raw tracks to their own directory by it.
    if isinstance(take_id, str):
        payload["take_id"] = take_id
    try:
        (session_dir / RECORDING_MANIFEST).write_text(json.dumps(payload))
    except OSError as exc:
        log.warning("Could not write recording manifest in %s: %s", session_dir, exc)


def read_recording_manifest(session_dir: Path) -> dict | None:
    """The manifest for *session_dir*, or None if absent or unreadable."""
    try:
        return json.loads((session_dir / RECORDING_MANIFEST).read_text())
    except (OSError, ValueError):
        return None


def update_recording_manifest(session_dir: Path, **fields) -> None:
    """Merge *fields* into the manifest. Best-effort, for the same reason."""
    current = read_recording_manifest(session_dir) or {}
    current.update(fields)
    try:
        (session_dir / RECORDING_MANIFEST).write_text(json.dumps(current))
    except OSError as exc:
        log.warning("Could not update recording manifest in %s: %s", session_dir, exc)


def mark_handed_off(session_dir: Path, session_id) -> None:
    """Mark the directory as the backend's, so the sweep never touches it.

    Never raises: the backend has the audio by now, and an error here must not
    be told to the table as a recording that wasn't sent. Without the marker it
    is offered again at the next start, which the backend answers without
    starting over (#1608).
    """
    try:
        (session_dir / HANDOFF_MARKER).write_text(str(session_id))
    except OSError as exc:
        log.error("Could not mark %s as handed off: %s", session_dir, exc)


def read_speakers_map(session_dir: Path) -> dict[str, str]:
    """Names already attributed in *session_dir*, or {} if there are none yet."""
    try:
        loaded = json.loads((session_dir / "speakers.json").read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(loaded, dict):
        return {}
    return {str(k): str(v) for k, v in loaded.items()}


def _mark_conversion_incomplete(
    session_dir: Path | None, speakers: dict[str, str], duration_s: int
) -> None:
    """Leave a half-converted session directory safe for the startup passes (#520).

    A stop that fails partway leaves the session in two places: the speakers
    already converted, here, and the raw tracks of the ones that were not, in
    the audio_temp root. Both are needed to make it whole, and the two startup
    passes would otherwise fight over them — ``_retry_pending_handoffs`` runs
    first and would post this directory as though it were finished, with no
    duration on it to drive the backend's coverage guards (#421), and
    ``recover_interrupted_recordings`` would then find the handoff marker and
    drop the surviving raw tracks as already submitted.

    Marking it not-to-retry leaves recovery as the only pass that will touch
    it. It converts the survivors into this same directory and hands off the
    complete set.

    Two things are written down because only this run knows them: the session's
    true length, which the surviving raw tracks understate whenever the longest
    track was one of the converted ones, and the names of the speakers already
    converted, who have no raw track left to be named from.
    """
    if session_dir is None or not session_dir.is_dir():
        return

    if speakers:
        merged = read_speakers_map(session_dir) | speakers
        try:
            (session_dir / "speakers.json").write_text(
                json.dumps(merged, ensure_ascii=False)
            )
        except OSError as exc:
            log.warning(
                "Could not record partial speaker names in %s: %s", session_dir, exc
            )

    update_recording_manifest(
        session_dir,
        duration_seconds=duration_s,
        retry=False,
        last_error=(
            f"{CONVERSION_UNFINISHED}; the remaining raw tracks are converted "
            "and handed off by the recovery pass at the next start"
        ),
    )


# Every raw-capture suffix this build can read, and what it means. Headerless
# files carry no format of their own, so this table *is* the format (#176).
#
# Newest first: the suffixes share a ".s16le" tail, so a legacy track would also
# match the shorter pattern if it were tried first.
RAW_TRACK_FORMATS: dict[str, tuple[int, int]] = {
    # (sample_rate, channels)
    ".16k-mono.s16le": (16_000, 1),
    # Written by builds before #176, when the sink streamed Discord's native
    # format and FFmpeg resampled after the fact. Still read, because crash
    # recovery can find one on a volume that survived the upgrade — and reading
    # it with today's constants would report six times its real duration.
    ".s16le": (48_000, 2),
}


def raw_track_format(path: Path) -> tuple[int, int] | None:
    """(sample_rate, channels) for a raw track, or None if unrecognised."""
    for suffix, fmt in RAW_TRACK_FORMATS.items():
        if path.name.endswith(suffix):
            return fmt
    return None


def raw_bytes_per_second(path: Path) -> int | None:
    """Wall-clock byte rate of a raw track, or None if its format is unknown."""
    fmt = raw_track_format(path)
    if fmt is None:
        return None
    rate, channels = fmt
    return rate * channels * 2


def min_speech_bytes(path: Path) -> int:
    """Half a second of audio, in *this* track's format (#176).

    A fixed byte count stopped meaning a fixed duration the moment two capture
    formats could coexist on one volume: 16 000 bytes is half a second of
    16 kHz mono but a twelfth of a second of 48 kHz stereo, so a legacy track
    holding a cough would clear a threshold meant to exclude one.
    """
    bps = raw_bytes_per_second(path)
    if bps is None:
        return RecordingCog.MIN_SPEECH_BYTES
    return bps // 2


def holds_speech(path: Path) -> bool:
    """Whether *path* holds at least :func:`min_speech_bytes` of real audio.

    Not its size: a track is padded with silence up to the last packet, so
    somebody whose microphone never worked can have hours of nothing. The
    padding is exact zeros, so what counts is each 20 ms with anything in it.
    """
    enough = min_speech_bytes(path)
    frame = (raw_bytes_per_second(path) or RecordingCog.MIN_SPEECH_BYTES * 2) // 50
    heard = 0
    with open(path, "rb") as track:
        while chunk := track.read(frame * 5000):
            if chunk.count(0) != len(chunk):
                samples = np.frombuffer(chunk, dtype=np.uint8)
                starts = np.arange(0, len(samples), frame)
                heard += frame * int(np.count_nonzero(np.add.reduceat(samples != 0, starts)))
            if heard >= enough:
                return True
    return False


async def finalise_raw_track(raw_track: Path, out_wav: Path) -> None:
    """Turn a headerless raw track into the 16 kHz mono WAV the backend reads.

    Dispatches on the track's own format. Since #176 the sink already emits
    Whisper's format, so the common path only needs a WAV header written around
    it — no subprocess, and no re-reading a large file to re-encode it into the
    format it is already in. A track from before that change still goes through
    FFmpeg, declared at *its* rate rather than today's.
    """
    fmt = raw_track_format(raw_track)
    if fmt is None:
        raise RuntimeError(f"Unknown raw capture format: {raw_track.name}")
    rate, channels = fmt
    if (rate, channels) == (PerUserPCMSink.SAMPLE_RATE, PerUserPCMSink.CHANNELS):
        await wrap_raw_as_wav(raw_track, out_wav, rate=rate, channels=channels)
    else:
        await convert_to_whisper_wav(
            raw_track,
            out_wav,
            raw_s16le=True,
            input_rate=rate,
            input_channels=channels,
        )


def group_raw_tracks(audio_temp_dir: Path) -> dict[str, list[tuple[str, Path]]]:
    """Group leftover raw capture files by the recording they belong to (#399).

    Raw tracks are ``{session_id}_{take_id}_{user_id}_raw.16k-mono.s16le`` in
    the audio_temp base directory, and the normal stop path deletes each one the
    moment it has been converted. Their presence at startup therefore means one
    thing: that recording never finished converting — the bot died mid-session
    or mid-stop.
    No marker or manifest is needed to know it, which matters because a crash
    during recording happens before either exists.

    Every format in :data:`RAW_TRACK_FORMATS` is collected, not just the one
    this build writes: a volume that survived an upgrade can hold tracks from
    the previous capture format, and those are somebody's session too.

    One session can be recorded more than once, and each recording has its own
    clock, so two takes must never be merged (#1613). Tracks from before takes
    had ids are ``{session_id}_{user_id}_raw…`` and are grouped by session.

    Returns ``{key: [(user_id, path), ...]}``, where the key is
    ``{session_id}_{take_id}``, or the bare session id for an older track (see
    :func:`_split_recording_key`). Files whose name does not parse are skipped
    rather than guessed at.
    """
    grouped: dict[str, list[tuple[str, Path]]] = {}
    seen: set[Path] = set()
    for suffix in RAW_TRACK_FORMATS:
        for f in sorted(audio_temp_dir.glob(f"*_raw{suffix}")):
            # The suffixes share a ".s16le" tail, so the legacy pattern also
            # matches a current-format track. First match wins, and the table
            # is ordered newest-first for exactly that reason.
            if f in seen:
                continue
            seen.add(f)
            _collect_raw_track(grouped, f, suffix)
    return grouped


def _collect_raw_track(
    grouped: dict[str, list[tuple[str, Path]]], f: Path, suffix: str
) -> None:
    stem = f.name[: -len(f"_raw{suffix}")]
    key, _, user_id = stem.rpartition("_")
    session_id, take_id = _split_recording_key(key)
    if not session_id or not user_id:
        log.warning("Ignoring unparseable raw track name: %s", f.name)
        return
    try:
        # The session id becomes a directory name and a request path, so it
        # is checked rather than trusted. These are the bot's own files, but
        # "no guessing" should be literal: a name that does not parse is
        # skipped, never turned into a path.
        uuid.UUID(session_id)
    except ValueError:
        log.warning("Ignoring raw track with a non-UUID session id: %s", f.name)
        return
    if take_id is not None and not _TAKE_ID.fullmatch(take_id):
        log.warning("Ignoring raw track with an unreadable take id: %s", f.name)
        return
    grouped.setdefault(key, []).append((user_id, f))


def _split_recording_key(key: str) -> tuple[str, str | None]:
    """``(session_id, take_id)`` from a :func:`group_raw_tracks` key.

    The take id is None for tracks written before takes had one.
    """
    session_id, sep, take_id = key.partition("_")
    return session_id, (take_id if sep else None)


def take_dirs(base: Path, session_id) -> list[Path]:
    """Every directory holding a take of *session_id*, handed off or not.

    Takes after the first are suffixed (``{session_id}-take2``), so the bare
    name is not the only place to look (#397).
    """
    if not base.is_dir():
        return []
    candidates = [base / str(session_id), *sorted(base.glob(f"{session_id}-take*"))]
    return [d for d in candidates if d.is_dir()]


def fresh_take_dir(base: Path, session_id) -> Path:
    """Where a new take of *session_id* goes: never a directory in use (#1613).

    The first take keeps the bare session id, so nothing about the backend
    contract or the handoff sweep changes; only a later take needs a suffix.
    The directory is not created here.
    """
    bare = base / str(session_id)
    in_use = bare.exists() and (
        any(bare.glob("*.wav"))
        or (bare / RECORDING_MANIFEST).exists()
        or (bare / HANDOFF_MARKER).exists()
    )
    if not in_use:
        return bare
    take = 2
    while (base / f"{session_id}-take{take}").exists():
        take += 1
    return base / f"{session_id}-take{take}"


def _wav_seconds(path: Path) -> float | None:
    """How much audio *path* really holds, or None if it is not a readable WAV.

    The header alone is not enough: it is provisional until the file is closed,
    so a crash can leave one promising more than was written.
    """
    try:
        size = path.stat().st_size
        with wave.open(str(path), "rb") as w:
            frame = w.getsampwidth() * w.getnchannels()
            return min(w.getnframes(), size // frame) / w.getframerate()
    except (OSError, EOFError, wave.Error, ZeroDivisionError):
        return None


def _is_copied(raw_track: Path, out_wav: Path) -> bool:
    """Does *out_wav* hold the whole of *raw_track*?

    Compared by length: a WAV cut off by a crash is shorter than its track, and
    another take's WAV for the same person is very unlikely to match it to a
    tenth of a second.
    """
    wav_seconds = _wav_seconds(out_wav)
    bps = raw_bytes_per_second(raw_track)
    if wav_seconds is None or bps is None:
        return False
    try:
        raw_seconds = raw_track.stat().st_size / bps
    except OSError:
        return False
    return abs(raw_seconds - wav_seconds) <= 0.1


def _would_replace_more(raw_track: Path, out_wav: Path) -> bool:
    """Would converting *raw_track* over *out_wav* lose audio?"""
    bps = raw_bytes_per_second(raw_track)
    if not out_wav.exists() or bps is None:
        return False
    return (_wav_seconds(out_wav) or 0.0) > raw_track.stat().st_size / bps + 0.1


def _own_take_dir(
    base: Path, session_id: str, take_id: str | None, tracks: list[tuple[str, Path]]
) -> Path | None:
    """The directory this take already started converting into, if there is one.

    With a take id it is the directory whose manifest names it. Tracks from an
    older build have none, so theirs is a directory that is not the backend's,
    names no take, and either was left half-converted or already holds one of
    these tracks. Anything less certain is another take's, and is left alone.
    """
    for d in take_dirs(base, session_id):
        manifest = read_recording_manifest(d) or {}
        if take_id is not None:
            if manifest.get("take_id") == take_id:
                return d
            continue
        if manifest.get("take_id") or (d / HANDOFF_MARKER).exists():
            continue
        if any(_would_replace_more(raw, d / f"{uid}.wav") for uid, raw in tracks):
            continue
        if _conversion_unfinished(manifest) or any(
            _is_copied(raw, d / f"{uid}.wav") for uid, raw in tracks
        ):
            return d
    return None


def _conversion_unfinished(manifest: dict) -> bool:
    return manifest.get("retry") is False and str(
        manifest.get("last_error") or ""
    ).startswith(CONVERSION_UNFINISHED)


def raw_duration_seconds(tracks: list[tuple[str, Path]]) -> int:
    """Wall-clock length of an interrupted recording, from the bytes on disk.

    Exact rather than estimated, and this is the part that makes recovery
    honest at all. Placement in these files is *absolute*: every track is
    padded with silence from the session's t0 before each append (see
    PerUserPCMSink), so byte offset N is always N / BYTES_PER_SECOND seconds
    from the start — for every speaker, including one who first spoke an hour
    in. The longest track is therefore the session length, and the tracks are
    already mutually aligned.

    Without that property a recovered recording could not be merged at all:
    per-speaker timelines on their own private clocks scramble the session,
    which is the whole of #320.

    Each track is measured against **its own** byte rate rather than a shared
    constant (#176). A bot upgraded mid-session leaves 48 kHz stereo tracks on
    the same volume the new build writes 16 kHz mono ones to, and the two are
    6× apart: dividing both by today's rate would report an hour of audio as
    six, which the backend's duration invariant (#324) would then reject on a
    recording that is perfectly fine. A track whose format cannot be
    established contributes nothing rather than a guess.
    """
    longest = 0.0
    for _, path in tracks:
        bps = raw_bytes_per_second(path)
        if bps is None:
            log.warning("Ignoring raw track of unknown format: %s", path.name)
            continue
        try:
            longest = max(longest, path.stat().st_size / bps)
        except OSError:
            continue
    return int(longest)


def has_captured_audio(path: Path) -> bool:
    """Does *path* hold anything a person actually said?

    The question the sweep must answer before deleting anything. A directory
    with a non-empty WAV is hours of somebody's session; a directory with none
    is a scratch dir from a crash that never captured a packet.

    Zero-byte files count as nothing: a track opened and never written to is
    exactly the never-recorded case this is meant to let through.
    """
    try:
        if path.is_file():
            return path.stat().st_size > 0
        return any(f.stat().st_size > 0 for f in path.glob("*.wav"))
    except OSError:
        # Unreadable is not empty. Refuse to call it deletable.
        return True

# Denial messages for /record start|stop. They are deliberately distinct: a
# member must be able to tell "Wayside Table says you're not the GM" apart from
# "Wayside Table couldn't be asked", because the second one is a fail-closed deny
# that a retry may resolve.
DENIED_NOT_AUTHORIZED = (
    "Only the campaign GM or a member with **Manage Server** can start or stop "
    "a recording.\n\n"
    "If you *are* the GM: Wayside Table recognizes you here only once your Discord account is linked to your Wayside Table account. Run `/link`, "
    "finish it in the browser, then try again."
)
DENIED_UNVERIFIABLE = (
    "I couldn't check your permission: either I can't reach Wayside Table, or no campaign is linked to this server.\n\nIf this server is new, a GM needs to put this server's ID into the campaign's **Discord Server ID / Guild ID** field in Wayside Table. Otherwise, try again in a minute."
)


# D171 (O3 option (c)): the owner decided against #839's refusal. The
# announcement is still tried in the same order — campaign/command channel,
# then the voice channel's own chat — but when neither takes it the recording
# starts anyway, since the group's standing consent does not depend on it. The
# GM is warned in the same words wherever the warning shows: here, privately;
# on the web, as a line on the recording panel while it records.
UNANNOUNCED_WARNING = (
    "I'm recording, but I couldn't post the announcement. Tell the table you're recording."
)


#: What a GM is told when the bot is recording as many games as it may (D423).
FULL = (
    "Wayside Table is recording as many games as it can right now. "
    "Try again in a few minutes."
)


def _unannounced_warning(session_title: str) -> str:
    """Told privately to the GM when nobody could be told (D171)."""
    return f"🔴 Recording **{session_title}**. {UNANNOUNCED_WARNING}"


# Refused at start rather than discovered at stop (#393). The metadata fetch
# used to be best-effort, so a well-formed UUID for a session that does not
# exist started a recording quite happily and the 404 only surfaced when the
# upload was attempted — hours later, with the audio already captured against
# an id nothing would accept.
SESSION_NOT_FOUND = (
    "I couldn't find that session in Wayside Table, so I haven't started recording.\n\n"
    "Pick the session from the list that appears as you type: `/record start` "
    "offers this server's upcoming and in-progress sessions."
)


def session_url(bot, session_id) -> str:
    """Public URL of a session's page, or "" if no public URL is configured."""
    base = str(getattr(bot.settings, "questboard_public_url", "") or "").rstrip("/")
    return f"{base}/sessions/{session_id}" if base else ""


def retry_hint(bot, session_id) -> str:
    """"A GM can retry from the session page", with the address if we have one.

    The failure messages used to end with "an admin can retry processing from
    the console" (#393) — advice for whoever runs the server, not for the table
    reading it, who on a hosted instance is not that person and has no console
    to go to.
    """
    url = session_url(bot, session_id)
    if url:
        return f"A GM can retry processing from the session page: {url}"
    return "A GM can retry processing from the session's page in Wayside Table."


def _started_at_stamp(state: dict) -> str:
    """" at <Discord timestamp>" for a persisted start time, or "" if absent.

    Rendered as a Discord timestamp so everyone reads it in their own timezone,
    which for a party spread across three of them is the difference between a
    fact and a puzzle.
    """
    started_at = state.get("started_at")
    try:
        return f" that started <t:{int(float(started_at))}:t>"
    except (TypeError, ValueError):
        return ""


# ── Per-user audio sink ────────────────────────────────────────────────────────


class PerUserPCMSink(voice_recv.AudioSink):
    """Streams 16 kHz mono s16le PCM per Discord user to on-disk raw files.

    Requests raw Opus bytes (wants_opus=True) and decodes them ourselves so we
    can skip the jitter buffer's PLC frames.  Rather than accumulating each
    speaker's PCM in a ``BytesIO`` (which grows toward full session length and
    is copied wholesale at stop), we open one file per speaker on their first
    packet and append each packet's PCM straight to the ``audio_temp`` volume.
    Resident memory is therefore bounded to the OS file buffer plus one Opus
    frame regardless of session length; a crash also keeps whatever was already
    flushed to disk.

    **Every track shares one wall clock.**  Discord delivers packets only while
    a user is transmitting, so appending on arrival would delete every pause
    from that speaker's track — the track would end up as long as the speaker's
    total talk time rather than the session, and each speaker's timestamps would
    be on their own private, compressed clock.  Merging those across speakers
    scrambles the whole session (#320).

    So placement is absolute, not incremental: before appending a packet we
    compute where it belongs from ``clock() - t0`` and pad that speaker's file
    with silence to close any gap.  Placement error per talk spurt is bounded by
    the jitter-buffer delivery delay plus ``GAP_THRESHOLD_BYTES`` and is
    **non-cumulative** — it cannot grow over a four-hour session.  Mutes, leaves,
    rejoins, reconnects, region changes and packet loss all become silence for
    free, because the clock does not care why packets stopped.

    Discord delivers 48 kHz stereo, and the sink converts each frame to
    Whisper's 16 kHz mono as it arrives (#176), so that is what reaches disk —
    32 KB/s of wall clock rather than 192, and no post-stop resampling pass.
    The conversion filters before decimating; see ``utils/resample.py`` for why
    that is not optional.

    Files are **headerless**
    (``{session_id}_{take_id}_{user_id}_raw.16k-mono.s16le`` in the audio_temp
    base dir), not WAV. The take id is this sink's own, so recording a session
    again never opens a file an earlier, interrupted take left behind (#1613).
    Headerless was originally forced by size —
    gap-filled 48 kHz stereo reached 4.15 GB at the 6-hour cap and overflowed
    WAV's 4 GB RIFF field (#321) — and 16 kHz mono lands at 0.69 GB, comfortably
    inside it. They stay headerless anyway: a header written at open time is a
    header with the wrong length in it if the bot dies, and crash recovery
    (#399) would rather have bytes it can measure than a file it must repair.
    ``_process`` wraps the finished track in a WAV header without re-encoding.

    The suffix names the format because these files carry no header to name it
    themselves — see ``RAW_TRACK_FORMATS``.
    """

    # What lands on disk (#176). Discord delivers 48 kHz stereo; the sink
    # converts to Whisper's format during capture, so these describe the
    # *output*. 32 kB/s against the old 192 kB/s — a six-hour session is 0.69 GB
    # where it used to be 4.15 GB, which is what pushed these files past WAV's
    # 4 GB size field and made them headerless in #321.
    SAMPLE_RATE = 16_000
    CHANNELS = 1
    SAMPLE_WIDTH = 2  # bytes per sample (s16)
    BYTES_PER_SECOND = SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH  # 32_000
    # One sample frame across all channels. Every write offset and pad length
    # must be a multiple of this or the channels swap and every subsequent
    # sample is garbage.
    FRAME_ALIGN = CHANNELS * SAMPLE_WIDTH  # 2

    # Suffix for the headerless raw capture files. It names the format, and
    # that is the point: these files carry no header, so their sample rate and
    # channel count are knowable only from the code that wrote them. When the
    # format changed here, every track already on disk became unreadable by the
    # constants above — and #399 now *automatically* recovers leftover tracks
    # at startup, so an upgrade mid-session would have read 48 kHz stereo bytes
    # as 16 kHz mono and reported six times the real duration, silently.
    #
    # See RAW_TRACK_FORMATS for how a track's format is resolved on the way
    # back in. Any future format change adds an entry there and a new suffix
    # here; it must never redefine an existing one.
    RAW_SUFFIX = ".16k-mono.s16le"

    # Gaps shorter than this are absorbed rather than padded. Without it,
    # ordinary arrival jitter would insert 1-2 frame pads *inside* continuous
    # speech and audibly stretch it. The cost is at most this much placement
    # error per talk spurt — irrelevant at Whisper's segment granularity.
    GAP_THRESHOLD_SECONDS = 0.250
    GAP_THRESHOLD_BYTES = int(GAP_THRESHOLD_SECONDS * BYTES_PER_SECOND)

    # Discord sends this exact 3-byte payload as a DTX (silence/comfort-noise) packet.
    _OPUS_DTX = b'\xf8\xff\xfe'
    # One 20 ms frame of silence, at the *output* rate (320 samples × 1 × 2).
    _SILENCE_FRAME = bytes(320 * 1 * 2)
    # One second of silence, reused to pad gaps in bounded chunks instead of
    # allocating a single multi-GB zero buffer.
    _SILENCE_CHUNK = bytes(16_000 * 1 * 2)

    def __init__(
        self,
        out_dir: Path,
        session_id: uuid.UUID,
        *,
        started_at: float | None = None,
        clock=time.monotonic,
        take_id: str | None = None,
    ) -> None:
        """*started_at* is the session's t0 on *clock*'s timebase.

        The cog passes the same ``time.monotonic()`` sample it stores as
        ``_RecordingSession.started_at``, so track lengths and the reported
        ``duration_s`` share one origin and the duration invariant is exact.
        Tests inject a fake clock.
        """
        super().__init__()
        self._out_dir = Path(out_dir)
        self._session_id = session_id
        self.take_id = take_id or uuid.uuid4().hex[:8]
        self._clock = clock
        self._t0 = clock() if started_at is None else started_at
        self._writers: dict[int, object] = {}
        self._paths: dict[int, Path] = {}
        self._decoders: dict[int, discord.opus.Decoder] = {}
        # user_id → 48 kHz stereo → 16 kHz mono converter (#176). One per
        # speaker because the anti-aliasing filter is stateful: it needs the
        # tail of the previous frame, and sharing one across speakers would mix
        # them into each other's output.
        self._resamplers: dict[int, Downsampler] = {}
        # user_id → last SSRC seen. Opus is stateful, so a rejoin (which gets a
        # fresh SSRC) must not be decoded through the previous stream's decoder.
        self._ssrc: dict[int, int] = {}
        # user_id → total bytes streamed to that speaker's file (silence + PCM).
        # This is the track's wall-clock position; independent of OS flush timing.
        self._written_bytes: dict[int, int] = {}
        # user_id → decoded speech bytes only, excluding gap and DTX silence.
        # Kept separate because once gaps are filled, total bytes tracks elapsed
        # time for everyone and stops answering "is this person's mic actually
        # reaching us?" — which is the question the live dashboard is for.
        self._speech_bytes: dict[int, int] = {}
        # [total, errors, first_logged]
        self._stats: dict[int, list] = {}
        # [packets, undecodable] after each speaker's first
        # capture_health.SETTLE_PACKETS: what the health check reads (#1502).
        self._settled: dict[int, list] = {}
        self._closed = False
        # Where the tracks ended, in seconds from t0; None until closed (#1614).
        self._closed_seconds: float | None = None
        # Speakers whose last write failed: their position on disk is unknown
        # until _resync measures it (#1614).
        self._unsynced: set[int] = set()
        self._write_errors = 0
        self._last_write_error: float | None = None

    # ── AudioSink interface ────────────────────────────────────────────────

    def wants_opus(self) -> bool:
        """Receive raw Opus bytes; we decode ourselves to skip jitter-buffer PLC frames."""
        return True

    def _open_writer(self, uid: int) -> None:
        """Open (and register) a fresh headerless s16le writer for *uid*."""
        path = self._out_dir / (
            f"{self._session_id}_{self.take_id}_{uid}_raw{self.RAW_SUFFIX}"
        )
        self._writers[uid] = path.open("wb")
        self._paths[uid] = path
        self._written_bytes[uid] = 0
        self._speech_bytes[uid] = 0

    def _write_frames(self, uid: int, data: bytes) -> None:
        self._writers[uid].write(data)
        self._written_bytes[uid] += len(data)

    def _write_silence(self, uid: int, nbytes: int) -> None:
        """Stream *nbytes* of silence to *uid*'s track in bounded chunks."""
        if nbytes <= 0:
            return
        writer = self._writers[uid]
        chunk = self._SILENCE_CHUNK
        remaining = nbytes
        while remaining > 0:
            n = min(remaining, len(chunk))
            writer.write(chunk if n == len(chunk) else chunk[:n])
            remaining -= n
        self._written_bytes[uid] += nbytes

    def _elapsed_bytes(self, at: float | None = None) -> int:
        """Frame-aligned byte offset of wall-clock time *at* (default: now)."""
        elapsed = (self._clock() if at is None else at) - self._t0
        if elapsed <= 0:
            return 0
        target = int(elapsed * self.BYTES_PER_SECOND)
        return target - (target % self.FRAME_ALIGN)

    def _fill_gap(self, uid: int) -> None:
        """Pad *uid*'s track with silence up to the current wall-clock position.

        This is what keeps every track on one timeline. The target is absolute
        against our own clock, so error cannot accumulate: a packet arriving
        forty minutes into the session pads exactly forty minutes, whether the
        speaker has been silent throughout or only just rejoined.

        Gaps below the threshold are left alone so ordinary jitter does not
        stretch continuous speech, and a negative gap (packets arriving faster
        than real time, e.g. a jitter-buffer burst) never truncates.
        """
        gap = self._elapsed_bytes() - self._written_bytes[uid]
        if gap >= self.GAP_THRESHOLD_BYTES:
            self._write_silence(uid, gap - (gap % self.FRAME_ALIGN))
            # The silence is written straight to disk rather than pushed
            # through the filter, so the filter's history still holds audio
            # from before the gap. Clearing it stops that bleeding a few
            # milliseconds of minutes-old speech into the first frame after
            # the gap (#176).
            resampler = self._resamplers.get(uid)
            if resampler is not None:
                resampler.reset()

    def _resync(self, uid: int) -> None:
        """Find where *uid*'s track really ends after a failed write (#1614).

        A write that failed may have left part of itself in the file, so the
        counter can be behind it. Placement is absolute, so once the position is
        known the next gap fill turns whatever was lost into silence and the
        track stays aligned with the others.
        """
        writer = self._writers[uid]
        position = writer.tell()
        stray = position % self.FRAME_ALIGN
        if stray:
            # Half a sample got through; complete it, or every later one is noise.
            position += writer.write(bytes(self.FRAME_ALIGN - stray))
        self._written_bytes[uid] = position
        self._unsynced.discard(uid)

    def _note_write_error(self, uid: int, exc: OSError) -> None:
        now = self._clock()
        if not self.not_saving():
            log.error(
                "Could not save audio for user %s (%s). Still recording, and "
                "trying again with each packet.",
                uid, exc,
            )
        self._write_errors += 1
        self._last_write_error = now
        if uid in self._writers:
            self._unsynced.add(uid)

    def write(
        self,
        user: discord.Member | discord.User | None,
        data: voice_recv.VoiceData,
    ) -> None:
        """Save one packet. A disk error loses that packet, not the recording.

        Nothing may escape to the receive library: its router thread stops at
        the first exception and closes this sink on the way out, which ended
        every speaker's track while the bot still said it was recording (#1614).
        """
        if user is None or self._closed:
            return
        try:
            self._write_packet(user, data)
        except OSError as exc:
            self._note_write_error(user.id, exc)

    def _write_packet(
        self,
        user: discord.Member | discord.User,
        data: voice_recv.VoiceData,
    ) -> None:
        opus_bytes = data.opus
        if not opus_bytes:
            # FakePackets (jitter-buffer PLC) have no decrypted_data — skip them.
            # These fire only on sequence-number gaps, which do not occur across
            # silence, so they were never a timeline mechanism; accepting them
            # would also re-open the PLC explosion of 02898b3.
            return

        uid = user.id
        ssrc = getattr(getattr(data, "packet", None), "ssrc", None)

        if uid not in self._writers:
            self._decoders[uid] = discord.opus.Decoder()
            self._resamplers[uid] = Downsampler()
            self._open_writer(uid)
            self._stats[uid] = [0, 0, False]  # total, errors, first_logged
            self._settled[uid] = [0, 0]
            if ssrc is not None:
                self._ssrc[uid] = ssrc
        elif ssrc is not None and self._ssrc.get(uid) != ssrc:
            # Leave/rejoin, voice-server failover or a region change gives the
            # user a new SSRC. Opus is stateful, so decoding the new stream
            # through the old decoder garbles its first frames (#322).
            log.info(
                "AUDIO_DIAG ssrc_change user=%s old=%s new=%s",
                uid, self._ssrc.get(uid), ssrc,
            )
            self._ssrc[uid] = ssrc
            self._decoders[uid] = discord.opus.Decoder()
            # A new stream is a discontinuity for the filter too, not just for
            # the Opus decoder.
            self._resamplers[uid].reset()

        stats = self._stats[uid]
        stats[0] += 1
        settled = stats[0] > capture_health.SETTLE_PACKETS
        if settled:
            self._settled[uid][0] += 1

        # Place this packet on the session timeline before writing anything.
        if uid in self._unsynced:
            self._resync(uid)
        self._fill_gap(uid)

        # DTX silence packet — write one 20 ms frame of silence.
        if opus_bytes == self._OPUS_DTX:
            self._write_frames(uid, self._SILENCE_FRAME)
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
            # Opus always decodes to Discord's native 48 kHz stereo; the sink
            # stores Whisper's 16 kHz mono, so the conversion happens here
            # rather than in a pass over the whole file after the recording
            # ends (#176). Everything downstream — gap arithmetic, the duration
            # invariant, MIN_SPEECH_BYTES — is denominated in the stored format.
            pcm = self._resamplers[uid].process(
                self._decoders[uid].decode(opus_bytes, fec=False)
            )
            self._write_frames(uid, pcm)
            self._speech_bytes[uid] += len(pcm)
        except discord.opus.OpusError:
            self._decoders[uid] = discord.opus.Decoder()
            stats[1] += 1
            if settled:
                self._settled[uid][1] += 1
            if stats[1] <= 3:
                log.info(
                    "AUDIO_DIAG error_packet user=%s error_count=%d len=%d toc=0x%02x hex=%s",
                    uid, stats[1], len(opus_bytes),
                    opus_bytes[0] if opus_bytes else 0,
                    opus_bytes[:16].hex(),
                )

    def cleanup(self) -> None:
        # The library listens to a voice_link.Feed, not to this sink, so
        # stopping doesn't call this: the cog calls close(pad_to=...) itself.
        # This is the AudioSink fallback and pads by the clock.
        self.close()

    def close(self, pad_to: float | None = None) -> None:
        """Tail-pad every track to *pad_to* seconds, then close. Idempotent.

        Padding the tail is what makes all tracks the same length: without it a
        speaker who stops talking twenty minutes before the end leaves a track
        twenty minutes short, and the backend's duration invariant (#324) would
        fire on a recording that is actually fine.

        *pad_to* defaults to elapsed wall clock, which is correct for the
        ``cleanup()`` path; ``_process`` passes the ``duration_s`` it reports to
        the backend so the two agree exactly.
        """
        if self._closed:
            return
        self._closed = True

        target = (
            self._elapsed_bytes()
            if pad_to is None
            else self._elapsed_bytes(self._t0 + pad_to)
        )
        self._closed_seconds = target / self.BYTES_PER_SECOND
        for uid in self._writers:
            try:
                if uid in self._unsynced:
                    self._resync(uid)
                self._write_silence(uid, target - self._written_bytes[uid])
            except Exception as exc:
                self._write_errors += 1
                log.warning("Error tail-padding track for user %s: %s", uid, exc)

        for uid, writer in self._writers.items():
            try:
                writer.close()
            except Exception as exc:
                self._write_errors += 1
                log.warning("Error closing track writer for user %s: %s", uid, exc)

        for uid, stats in self._stats.items():
            total, errors, _ = stats
            path = self._paths.get(uid)
            file_bytes = path.stat().st_size if path and path.exists() else 0
            written = self._written_bytes.get(uid, 0)
            ratio = (written / target) if target else 0.0
            peak = self._peak_amplitude(path) if path else 0
            # ratio is the capture tripwire (#327): with a correct session clock
            # it must be ~1.0. Anything near 0.2 means tracks are speech-only
            # again and the timeline has regressed. One grep after the first
            # real session settles it.
            log.info(
                "Audio stats user=%s: total=%d errors=%d file_bytes=%d "
                "written_bytes=%d expected_bytes=%d ratio=%.3f peak_amplitude=%d",
                uid, total, errors, file_bytes, written, target, ratio, peak,
            )
            if target and ratio < 0.9:
                log.warning(
                    "AUDIO_DIAG short_track user=%s ratio=%.3f written=%d expected=%d "
                    "— track is shorter than the session; the timeline may be wrong",
                    uid, ratio, written, target,
                )
        self._decoders.clear()

    @classmethod
    def _peak_amplitude(cls, path: Path) -> int:
        """Peak |sample| sampled across *path* (bounded diagnostic read).

        Deliberately samples several windows spread through the file rather than
        reading the head: every track now *starts* with silence whenever its
        speaker was not the first to talk, so a head-only read reports 0 for
        almost everyone and would mislead exactly the investigation this
        diagnostic exists for.
        """
        window = 64 * 1024
        try:
            size = path.stat().st_size
            if size < cls.FRAME_ALIGN:
                return 0
            offsets = [int(size * f) for f in (0.0, 0.2, 0.4, 0.6, 0.8)]
            peak = 0
            with path.open("rb") as fh:
                for off in offsets:
                    off -= off % cls.FRAME_ALIGN
                    fh.seek(min(off, max(0, size - window)))
                    chunk = fh.read(window)
                    n = len(chunk) // 2
                    if n:
                        peak = max(peak, max(map(abs, struct.unpack_from(f"<{n}h", chunk))))
            return peak
        except Exception:
            return 0

    # ── Accessors ──────────────────────────────────────────────────────────

    @property
    def audio_files(self) -> dict[int, Path]:
        """Dict of user_id → on-disk headerless 16 kHz mono s16le path."""
        return dict(self._paths)

    @property
    def closed(self) -> bool:
        return self._closed

    #: How long after the last failed write the tracks still count as not saving.
    NOT_SAVING_SECONDS = 10.0

    def not_saving(self) -> bool:
        """True while audio is being lost because it can't be written (#1614)."""
        last = self._last_write_error
        return last is not None and self._clock() - last < self.NOT_SAVING_SECONDS

    def recorded_seconds(self, duration_s: int) -> int:
        """How much of *duration_s* these tracks cover, for the backend (#1614).

        The backend refuses tracks shorter than the duration it is given,
        because that is what a broken timeline looks like. So this gives a
        shorter one only where the reason is known: the tracks were closed
        before the stop, or the disk refused the end of them. Any other short
        track is still reported against the full duration and still refused.
        """
        seconds = duration_s
        if self._closed_seconds is not None:
            seconds = min(seconds, int(self._closed_seconds))
        if self._write_errors:
            sizes = [p.stat().st_size for p in self._paths.values() if p.exists()]
            if sizes:
                seconds = min(seconds, max(sizes) // self.BYTES_PER_SECOND)
        # A normal stop can land a sample under the second through rounding.
        return seconds if duration_s - seconds > 1 else duration_s

    def bytes_written(self) -> dict[int, int]:
        """Dict of user_id → total bytes streamed so far (track wall-clock position)."""
        return dict(self._written_bytes)

    def speech_bytes_written(self) -> dict[int, int]:
        """Dict of user_id → decoded speech bytes only, excluding silence."""
        return dict(self._speech_bytes)

    def packet_stats(self) -> dict[int, list]:
        """Dict of user_id → ``[packets, undecodable]`` (#1492 follow-up).

        Packets are every one handed to the sink with audio in it, DTX
        included; undecodable are those the Opus decoder refused. Each
        speaker's first ``SETTLE_PACKETS`` are left out: a stream's first
        moments fail while encryption keys settle, and on prod a healthy
        30-second test lost 54 of 529 packets that way (2026-12-04). Copies,
        so the caller can read them off the packet thread safely.
        """
        return {uid: list(counts) for uid, counts in list(self._settled.items())}


# ── /record start session picker ──────────────────────────────────────────────


async def _leave(vc) -> None:
    """Leave a voice channel joined for a recording that never began: sitting
    there would refuse the next start."""
    if vc is None:
        return
    try:
        await vc.disconnect(force=True)
    except Exception as exc:
        log.warning("Could not leave voice after a failed start: %s", exc)


def _session_choice_label(item) -> str:
    """"Session 14 · Tuesday's Heist — 12 Mar 2026" (EX-011), inside 100 chars.

    Leads with the number, the same convention as every other post since lane
    10's one shape — a GM picking between two campaigns' sessions in one
    server needs the number `/history` and the channel posts already use, not
    just a title.
    """
    title = (item.title or "Untitled session").strip()
    when = ""
    if item.confirmed_time is not None:
        dt = item.confirmed_time
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        when = dt.strftime("%d %b %Y")
    live = " • in progress" if str(item.status).endswith("in_progress") else ""
    label = f"{title} — {when}{live}" if when else f"{title}{live}"
    if item.number is not None:
        label = f"Session {item.number} · {label}"
    return label[:100]


async def session_id_autocomplete(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    """Offer this guild's recordable sessions for `/record start`'s argument.

    The command used to require a UUID that no other command in the bot could
    give you (#393): `/next` shows one session and omits its id, `/history`
    lists only completed ones, and what was left was copying it out of a
    browser's address bar. A GM about to start a session is not sitting in
    front of the web app.

    Deliberately silent on failure: an autocomplete that raises puts Discord's
    own generic error over the typing box, which is worse than an empty list —
    with an empty list a GM can still paste an id, which is exactly what the
    command did before.

    Not a cog method. ``app_commands.autocomplete`` invokes the callback as
    ``callback(interaction, value)`` with no binding (only the
    ``@command.autocomplete`` decorator form passes one), so the bot is reached
    through the interaction rather than through ``self``.
    """
    guild = interaction.guild
    client = getattr(interaction, "client", None)
    if guild is None or client is None:
        return []
    try:
        sessions = await client.api.get_recordable_sessions(str(guild.id))
    except Exception as exc:
        log.warning(
            "Could not load recordable sessions for guild %s: %s", guild.id, exc
        )
        return []

    needle = (current or "").strip().lower()
    choices = []
    for item in sessions:
        label = _session_choice_label(item)
        session_id = str(item.session_id)
        if needle and needle not in label.lower() and needle not in session_id:
            continue
        choices.append(app_commands.Choice(name=label, value=session_id))
        if len(choices) == 25:  # Discord's hard limit on autocomplete results.
            break
    return choices


# ── Cog ───────────────────────────────────────────────────────────────────────


class RecordingCog(commands.Cog, name="Recording"):
    """Voice recording, transcription, and summarisation pipeline."""

    # Decoded speech below this is treated as "never actually spoke" (#348).
    # Half a second, so a cough or a stray comfort-noise burst does not qualify
    # a track for transcription, while anyone who says even one short word
    # comfortably clears it. Deliberately not zero: DTX clients emit a trickle
    # of packets while their owner is silent, which would otherwise read as
    # speech and put a full-length silent track in front of Whisper.
    MIN_SPEECH_BYTES = PerUserPCMSink.BYTES_PER_SECOND // 2

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        # guild_id → _RecordingSession  (one active recording per guild)
        self._active: dict[int, "_RecordingSession"] = {}
        # guild IDs currently going through the setup awaits (between guard check and
        # state insertion) — prevents a second /record start slipping through the gap.
        self._starting: set[int] = set()
        self._publish_tasks: dict[int, asyncio.Task] = {}
        # Discord's main connection, which a voice drop is weighed against
        # (D411): whether it is up, and when it last came back.
        self._gateway_up = True
        self._gateway_back_at: float | None = None

    # ── Discord's main connection (D411) ──────────────────────────────────────

    #: A voice link lost this soon after the main connection came back was lost
    #: with it, whatever Discord then says about the channel.
    GATEWAY_SETTLE_SECONDS = 10.0

    @commands.Cog.listener()
    async def on_disconnect(self) -> None:
        self._gateway_up = False

    @commands.Cog.listener()
    async def on_resumed(self) -> None:
        self._gateway_is_back()

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        self._gateway_is_back()

    def _gateway_is_back(self) -> None:
        if not self._gateway_up:
            self._gateway_up = True
            self._gateway_back_at = time.monotonic()

    def _gateway_steady(self) -> bool:
        back = self._gateway_back_at
        return self._gateway_up and (
            back is None or time.monotonic() - back > self.GATEWAY_SETTLE_SECONDS
        )

    # ── Telling the backend a recording is starting (D10, D116, #731, #843) ──

    # Whether this process has already said the backend predates
    # recording-started. Said once, not on every /record start.
    _told_old_backend = False

    async def _refusal_from_backend(
        self, session_id: uuid.UUID, guild_id: int, *, dry_run: bool = False
    ) -> str | None:
        """Ask the backend whether this session may be recorded.

        The web page's Start goes through the backend, which refuses a session
        that is not confirmed or being played (D10) and makes a confirmed one
        live (D116). ``/record start`` in Discord used to go straight to the
        voice channel and did neither. Returns the backend's sentence when it
        refuses, else None — including when it cannot be asked: an older
        backend without the endpoint, or one that is down. Capture is the part
        that cannot be redone later, so only a definite "no" stops it.

        *dry_run* (#843) checks without flipping the session live. The caller
        checks before joining voice and flips (``dry_run=False``) only after
        it has actually joined and started capture — checking and flipping in
        one call, before the join, left a session live with nothing being
        recorded whenever the join then failed (D116).
        """
        try:
            started = await self.bot.api.post_recording_started(
                session_id, str(guild_id), dry_run=dry_run
            )
        except QuestBoardApiError as exc:
            if exc.status_code == 404:
                # Not this server's session (the backend says so the same way
                # as for no session at all). An older backend's missing route
                # never gets here: the client returns None for that.
                return SESSION_NOT_FOUND
            if exc.status_code == 409:
                return user_message_for(exc)
            log.warning("Could not tell Wayside Table recording started for %s: %s", session_id, exc)
            return None
        except Exception as exc:
            log.warning("Could not tell Wayside Table recording started for %s: %s", session_id, exc)
            return None
        if started is None and not RecordingCog._told_old_backend:
            RecordingCog._told_old_backend = True
            log.info(
                "Wayside Table has no recording-started endpoint (an older backend): "
                "/record start will not mark sessions as being played."
            )
        return None

    # ── Authorization ─────────────────────────────────────────────────────────

    async def _denial_reason(self, interaction: discord.Interaction) -> str | None:
        """Return None if the invoker may control recording, else a denial message.

        Manage Server is checked first: it is local and free.  Otherwise the
        invoker must be the verified-linked Wayside Table GM of a campaign in this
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
    @app_commands.describe(session_id="The session to attach this recording to.")
    @app_commands.autocomplete(session_id=session_id_autocomplete)
    async def record_start(
        self, interaction: discord.Interaction, session_id: str
    ) -> None:
        """Join the GM's voice channel and begin recording."""
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message(
                "Use this command in a server.", ephemeral=True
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
        if self._is_full():
            await interaction.response.send_message(FULL, ephemeral=True)
            return

        # Validate the session_id format early.
        try:
            session_uuid = uuid.UUID(session_id)
        except ValueError:
            await interaction.response.send_message(
                f"`{session_id}` isn't a session ID I recognize.\n\n"
                "Pick the session from the list that appears as you type, "
                "rather than typing one in.",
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
        vc = None
        try:
            # Deferred before the lookup rather than after it: Discord gives an
            # interaction three seconds to be acknowledged and the call below
            # has a thirty-second timeout, so a slow backend used to eat the
            # interaction outright.
            #
            # Deferred ephemerally (#843): a public defer makes the *first*
            # followup after it public regardless of its own ephemeral flag,
            # which made every refusal below — SESSION_NOT_FOUND, the backend's
            # 409s, a failed voice join, D171's "couldn't announce" warning —
            # visible to the whole channel whenever it happened to land first.
            # The one followup that must stay public either way is the
            # announcement itself, which is why it is posted through
            # ``interaction.channel`` below rather than ``interaction.followup``.
            await interaction.response.defer(ephemeral=True, thinking=True)

            session_title = "Unknown session"
            campaign_name = "Wayside Table"
            game_system: str | None = None
            session_number: int | None = None
            try:
                timeslots = await self.bot.api.get_session_timeslots(session_uuid)
            except QuestBoardApiError as exc:
                if exc.status_code == 404:
                    # A definite answer that this session does not exist. Refuse
                    # now, rather than record four hours against an id nothing
                    # will accept and surface the 404 at stop (#393).
                    await interaction.followup.send(SESSION_NOT_FOUND, ephemeral=True)
                    return
                log.warning(
                    "Could not fetch session metadata for %s: %s", session_id, exc
                )
                timeslots = None
            except Exception as exc:
                # Anything short of a 404 — a timeout, a 5xx, DNS — is not
                # evidence that the session is wrong, and capture is the part
                # that cannot be redone later. Start anyway, and label the
                # embed with what little we have.
                log.warning(
                    "Could not fetch session metadata for %s: %s", session_id, exc
                )
                timeslots = None

            chime_on = bool(getattr(timeslots, "recording_chime", True))
            if timeslots is not None:
                # This block assigned campaign_name and game_system and silently
                # skipped the title, so every recording started from the slash
                # command announced itself as "Unknown Session" and said it
                # again at upload — while the identical block on the API path
                # (start_from_api, below) had always set it (#393).
                session_title = timeslots.title or session_title
                campaign_name = timeslots.campaign_name or campaign_name
                game_system = timeslots.game_system
                session_number = _number_of(timeslots)

            # Checked through the backend before the voice join, as the web
            # page's Start does: a session that is not confirmed or being
            # played is refused in the backend's words (D10). Check-only
            # (#843): the session is not flipped live yet. It used to flip
            # here, before the join, so a join that then failed left the
            # session ``in_progress`` with nothing being recorded (D116). The
            # real flip happens below, once capture has actually started.
            refusal = await self._refusal_from_backend(
                session_uuid, guild.id, dry_run=True
            )
            if refusal is not None:
                await interaction.followup.send(refusal, ephemeral=True)
                return

            # Join the voice channel using VoiceRecvClient for audio receiving.
            try:
                vc = await voice_channel.connect(cls=voice_link.RecordingVoiceClient)
            except discord.ClientException as exc:
                await interaction.followup.send(
                    f"I couldn't join the voice channel. Details: {exc}", ephemeral=True
                )
                return
            except Exception as exc:
                log.error("Unexpected error joining voice channel: %s", exc)
                await interaction.followup.send(
                    "Something went wrong while I joined the voice channel. Try `/record start` again.",
                    ephemeral=True,
                )
                return

            # Announce, then capture (#839): in the channel the command was
            # run in, as it always was, and if that post fails, in the voice
            # channel's own chat. D171: if neither takes it, record anyway —
            # the group's standing consent does not depend on the post — and
            # tell the GM privately that nobody at the table has been told.
            #
            # Posted through ``interaction.channel`` rather than
            # ``interaction.followup`` (#843): the interaction is now deferred
            # ephemerally, and a followup message's visibility is tied to the
            # defer, not to any flag passed to ``send``. A plain channel object
            # has no such coupling, so the announcement stays public.
            announced = await self._announce(
                session_uuid,
                [("command", interaction.channel), ("voice_chat", voice_channel)],
                faces.recording_started(
                    faces.recording_label(session_number, session_title),
                    _voice_mention(voice_channel),
                    _display_name(interaction.user),
                ),
            )
            if announced is None:
                log.warning(
                    "Recording %s starting with no announcement posted anywhere.",
                    session_uuid,
                )
                announced_in = None
                text_channel = interaction.channel
                channel_id = str(interaction.channel_id)
            elif announced[0] == "voice_chat":
                announced_in = "voice_chat"
                text_channel = voice_channel
                channel_id = str(voice_channel.id)
            else:
                announced_in = "command"
                text_channel = interaction.channel
                channel_id = str(interaction.channel_id)

            # Set up the sink and start listening.
            audio_dir = Path(self.bot.settings.audio_temp_dir)
            audio_dir.mkdir(parents=True, exist_ok=True)
            audio_dir.chmod(0o700)

            # One monotonic sample is the session's t0. The sink places every
            # packet against it and _stop_recording derives duration_s from it,
            # so track lengths and the duration reported to the backend share a
            # single origin and the duration invariant (#324) is exact.
            started_at = time.monotonic()
            # The same moment on the wall clock, sent as ``t0_utc`` on the
            # audio handoff so the Foundry play record can line its events up
            # with the recording (#1382). Both run on one host, so the clocks agree.
            started_utc = time.time()
            sink = PerUserPCMSink(audio_dir, session_uuid, started_at=started_at)
            feed = voice_link.listen(vc, sink)

            # The real flip (#843), now that voice is joined and capture has
            # actually started: nothing left after this can leave the session
            # live with no recording, because there is a recording. A refusal
            # here (a race since the dry run — the session cancelled from
            # under it, say) only warns: capture is the part that cannot be
            # redone, so it is not undone for a status field.
            flip_refusal = await self._refusal_from_backend(session_uuid, guild.id)
            if flip_refusal is not None:
                log.warning(
                    "Recording %s capturing, but the backend would not mark it "
                    "in_progress: %s",
                    session_uuid, flip_refusal,
                )

            rec = _RecordingSession(
                session_id=session_uuid,
                session_title=session_title,
                campaign_name=campaign_name,
                game_system=game_system,
                guild_id=str(guild.id),
                channel_id=channel_id,
                voice_client=vc,
                sink=sink,
                text_channel=text_channel,
                audio_dir=audio_dir,
                started_at=started_at,
                started_utc=started_utc,
                announced_in=announced_in,
                session_number=session_number,
            )
            rec.feed = feed
            rec.chime = chime_on is not False
            self._active[guild.id] = rec
            vc = None  # the recording's to leave from here on
            await self._remember_active_recording(rec)
            self._start_status_publisher(guild.id)
            self._watch_keys(rec)
            await self._update_presence()

            # Schedule the auto-stop.
            max_seconds = self.bot.settings.max_recording_hours * 3600
            rec.auto_stop_handle = asyncio.get_event_loop().call_later(
                max_seconds,
                lambda: asyncio.create_task(
                    self._auto_stop(guild.id, text_channel),
                    name=f"auto-stop-{guild.id}",
                ),
            )

            if announced_in is None:
                # The deferred interaction still needs an answer, or Discord
                # leaves "thinking…" on screen — and here it is also the only
                # way the GM learns nobody else has been told (D171).
                await self._tell_privately(interaction, _unannounced_warning(session_title))
            elif announced_in == "voice_chat":
                await self._tell_privately(
                    interaction,
                    f"🔴 Recording **{session_title}**. I couldn't post here, so "
                    f"I announced it in {voice_channel.name}'s chat.",
                )
            else:
                # #843: the announcement itself now goes through
                # ``interaction.channel`` rather than ``interaction.followup``,
                # so this ephemeral defer would otherwise never be answered and
                # Discord would leave "Wayside Table is thinking…" on the GM's
                # screen indefinitely (the same fix as record_stop, #393).
                await self._tell_privately(
                    interaction, f"🔴 Recording **{session_title}** has started."
                )
            log.info(
                "Recording started: session=%s guild=%s voice_channel=%s announced_in=%s",
                session_id, guild.id, voice_channel.name, announced_in,
            )
        except Exception:
            if vc is None:
                raise
            # In voice, and nothing is capturing. The deferred command still
            # needs an answer.
            log.exception("Could not start recording session %s", session_id)
            await self._tell_privately(
                interaction,
                "Something went wrong, and I'm not recording. Try `/record start` again.",
            )
        finally:
            self._starting.discard(guild.id)
            await _leave(vc)

    # ── API-triggered start/stop (called from the webapp via aiohttp handler) ───

    async def start_from_api(
        self,
        session_id: uuid.UUID,
        guild_id: int,
        text_channel_id: int | None,
        started_by: str | None = None,
        chime_on: bool | None = None,
    ) -> dict:
        """Start a recording triggered by the webapp (no Discord interaction).

        Finds the most-populated non-AFK voice channel in the guild and joins
        it, then announces the recording before capturing anything (#839): in
        the campaign's channel (``text_channel_id``), or if there is none or
        the post fails, in the voice channel's own chat. D171: if neither
        takes the post, it records anyway rather than refusing — the group's
        standing consent does not depend on the announcement landing.

        *started_by* is the GM's name, when the backend sent it, for "Dana has
        started recording in …" (EX-010). *chime_on* is the campaign's chime
        setting (#1502); None from an older backend, which then reads it from
        the session's timeslots, and on when those don't say.

        Returns a dict with the ``voice_channel`` name and ``announced_in``
        (``"channel"``, ``"voice_chat"``, or ``None`` when nobody could be
        told) on success. Still raises RuntimeError for the failures that have
        nothing to do with the announcement: no guild, already recording, no
        one in voice, or the voice channel refusing the join.
        """
        guild = self.bot.get_guild(guild_id)
        if guild is None:
            raise RuntimeError("The bot isn't in this server.")

        if guild.id in self._active or guild.id in self._starting:
            raise RuntimeError(self._busy_sentence(guild.id))
        if self._is_full():
            raise RuntimeError(FULL)

        self._starting.add(guild.id)
        vc = None
        try:
            # None when the campaign has no channel, and 0 from a backend
            # older than #839, which sent "0" for none: nothing to look up.
            text_channel = guild.get_channel(text_channel_id) if text_channel_id else None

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
                vc = await voice_channel.connect(cls=voice_link.RecordingVoiceClient)
            except discord.ClientException as exc:
                raise RuntimeError(f"I couldn't join the voice channel. Details: {exc}") from exc

            session_title = "Unknown session"
            campaign_name = "Wayside Table"
            game_system: str | None = None
            session_number: int | None = None
            try:
                timeslots = await self.bot.api.get_session_timeslots(session_id)
                session_title = timeslots.title or session_title
                campaign_name = timeslots.campaign_name or campaign_name
                game_system = timeslots.game_system
                session_number = _number_of(timeslots)
                if chime_on is None:
                    chime_on = bool(getattr(timeslots, "recording_chime", True))
            except Exception as exc:
                log.warning("Could not fetch session metadata for %s: %s", session_id, exc)

            # Announce, then capture (#839). The announcement is the one thing
            # the group's standing consent asks for, and this used to post it
            # after capture had started: a campaign with no channel recorded
            # with no announcement at all, and a post that failed left the
            # recording running while the web page said it had failed.
            #
            # D171: when neither post lands, record anyway rather than refuse
            # — ``announced_in`` carries None through to the web path, which
            # warns the GM instead of gating the start on it.
            announced = await self._announce(
                session_id,
                [("channel", text_channel), ("voice_chat", voice_channel)],
                faces.recording_started(
                    faces.recording_label(session_number, session_title),
                    _voice_mention(voice_channel),
                    started_by or None,
                ),
            )
            if announced is None:
                log.warning(
                    "Recording %s starting with no announcement posted anywhere.",
                    session_id,
                )
                announced_in = None
                # Neither channel took the post, but the voice channel's chat
                # is guaranteed to exist — used only so "stopped", the
                # auto-stop and a restart's explanation (#393) have somewhere
                # to try, the same as a normal recording's text_channel.
                text_channel = text_channel or voice_channel
            else:
                announced_in, text_channel = announced

            audio_dir = Path(self.bot.settings.audio_temp_dir)
            audio_dir.mkdir(parents=True, exist_ok=True)
            audio_dir.chmod(0o700)

            # See the /record start path: one monotonic sample is the session t0.
            started_at = time.monotonic()
            started_utc = time.time()  # t0 on the wall clock (#1382), as above
            sink = PerUserPCMSink(audio_dir, session_id, started_at=started_at)
            feed = voice_link.listen(vc, sink)

            rec = _RecordingSession(
                session_id=session_id,
                session_title=session_title,
                campaign_name=campaign_name,
                game_system=game_system,
                guild_id=str(guild.id),
                # Where the start was announced, so that "stopped", the
                # auto-stop and a restart's explanation (#393) are said there.
                channel_id=str(text_channel.id),
                voice_client=vc,
                sink=sink,
                text_channel=text_channel,
                audio_dir=audio_dir,
                started_at=started_at,
                started_utc=started_utc,
                announced_in=announced_in,
                session_number=session_number,
            )
            rec.feed = feed
            rec.chime = chime_on is not False
            self._active[guild.id] = rec
            vc = None  # the recording's to leave from here on
            await self._remember_active_recording(rec)
            self._start_status_publisher(guild.id)
            self._watch_keys(rec)
            await self._update_presence()

            max_seconds = self.bot.settings.max_recording_hours * 3600
            rec.auto_stop_handle = asyncio.get_event_loop().call_later(
                max_seconds,
                lambda: asyncio.create_task(
                    self._auto_stop(guild.id, text_channel),
                    name=f"auto-stop-{guild.id}",
                ),
            )

            log.info(
                "Recording started via API: session=%s guild=%s voice_channel=%s announced_in=%s",
                session_id, guild_id, voice_channel.name, announced_in,
            )
            return {"voice_channel": voice_channel.name, "announced_in": announced_in}
        finally:
            self._starting.discard(guild.id)
            await _leave(vc)

    # ── Test the bot (D124, #824) ─────────────────────────────────────────────

    async def start_test_from_api(
        self,
        test_id: uuid.UUID,
        guild_id: int,
        text_channel_id: int | None,
        *,
        seconds: int,
        campaign_name: str,
        started_by: str,
        chime_on: bool = True,
    ) -> dict:
        """Record a short test, attached to no session, for the backend.

        The same capture path as a session, and the same invariants: the sink
        streams each speaker straight to disk with absolute placement against
        one t0, nothing is buffered in memory, and the stop wraps each track in
        a WAV header and writes ``speakers.json`` exactly as for a session.
        Only *where* differs — ``{audio_temp}/tests/{test_id}/`` — so crash
        recovery never mistakes it for a session.

        Announced the same way too (D171): the campaign's channel, then the
        voice channel's own chat, and if neither takes it the test records
        anyway and ``announced_in`` is None for the page to warn about. The
        words say it is a test and that nothing from it reaches the table.

        Stops by itself after *seconds*, or earlier on ``/record stop`` or the
        backend's stop. Raises RuntimeError, in words the page shows, for no
        server, a recording already running, or nobody in voice.
        """
        guild = self.bot.get_guild(guild_id)
        if guild is None:
            raise RuntimeError("The bot isn't in this campaign's Discord server.")
        if guild.id in self._active or guild.id in self._starting:
            raise RuntimeError(self._busy_sentence(guild.id))
        if self._is_full():
            raise RuntimeError(FULL)
        seconds = max(TEST_MIN_SECONDS, min(int(seconds), TEST_MAX_SECONDS))

        self._starting.add(guild.id)
        try:
            text_channel = guild.get_channel(text_channel_id) if text_channel_id else None
            afk_id = guild.afk_channel.id if guild.afk_channel else None
            candidates = [
                ch for ch in guild.voice_channels
                if ch.id != afk_id and len(ch.members) > 0
            ]
            if not candidates:
                raise RuntimeError(NO_ONE_TO_TEST)
            voice_channel = max(candidates, key=lambda ch: len(ch.members))

            try:
                vc = await voice_channel.connect(cls=voice_link.RecordingVoiceClient)
            except discord.ClientException as exc:
                raise RuntimeError(f"I couldn't join the voice channel. Details: {exc}") from exc

            try:
                announced = await self._announce(
                    test_id,
                    [("channel", text_channel), ("voice_chat", voice_channel)],
                    faces.test_started(
                        started_by, campaign_name, _voice_mention(voice_channel), seconds
                    ),
                )
                if announced is None:
                    log.warning(
                        "Test %s starting with no announcement posted anywhere.", test_id
                    )
                    announced_in = None
                    text_channel = text_channel or voice_channel
                else:
                    announced_in, text_channel = announced

                test_dir = Path(self.bot.settings.audio_temp_dir) / TESTS_DIRNAME / str(test_id)
                test_dir.mkdir(parents=True, exist_ok=True)
                for folder in (test_dir.parent, test_dir):
                    try:
                        folder.chmod(0o700)
                    except OSError:
                        pass

                # One monotonic sample is the test's t0, as for a session.
                started_at = time.monotonic()
                sink = PerUserPCMSink(test_dir, test_id, started_at=started_at)
                feed = voice_link.listen(vc, sink)
            except Exception:
                # Nothing is capturing; do not leave the bot sitting in voice.
                await _leave(vc)
                raise

            rec = _RecordingSession(
                session_id=None,
                session_title="a test of the bot",
                campaign_name=campaign_name,
                game_system=None,
                guild_id=str(guild.id),
                channel_id=str(text_channel.id),
                voice_client=vc,
                sink=sink,
                text_channel=text_channel,
                audio_dir=test_dir,
                started_at=started_at,
                announced_in=announced_in,
                test_id=test_id,
                started_by=started_by,
                test_seconds=seconds,
            )
            rec.feed = feed
            rec.chime = chime_on is not False
            self._active[guild.id] = rec
            # Not persisted for a restart's explanation (#393): a test cut short
            # is the backend sweep's to mark failed, and its audio is not kept.
            self._start_status_publisher(guild.id)
            self._watch_keys(rec)
            await self._update_presence()

            rec.auto_stop_handle = asyncio.get_event_loop().call_later(
                seconds,
                lambda: asyncio.create_task(
                    self._end_test(guild.id, test_id),
                    name=f"end-test-{test_id}",
                ),
            )
            log.info(
                "Test started via API: test=%s guild=%s voice_channel=%s seconds=%d "
                "announced_in=%s",
                test_id, guild_id, voice_channel.name, seconds, announced_in,
            )
            return {"voice_channel": voice_channel.name, "announced_in": announced_in}
        finally:
            self._starting.discard(guild.id)

    def _is_full(self) -> bool:
        """Whether ``MAX_RECORDINGS_AT_ONCE`` leaves no room for one more (D423).

        Asked only before a start. A recording that is running is never ended,
        and one that lost its voice link keeps its place while it rejoins.
        """
        limit = self.bot.settings.max_recordings_at_once
        # A start is in both for a moment, just before it leaves _starting.
        running = len(self._active.keys() | self._starting)
        if limit <= 0 or running < limit:
            return False
        log.warning(
            "Refused a recording: %d are running and MAX_RECORDINGS_AT_ONCE is %d.",
            running, limit,
        )
        return True

    def _busy_sentence(self, guild_id: int) -> str:
        rec = self._active.get(guild_id)
        if rec is not None and rec.test_id is not None:
            who = rec.started_by or "Someone"
            return f"{who} is already testing the bot in this server."
        return "A recording is already in progress for this server."

    async def _end_test(self, guild_id: int, test_id: uuid.UUID) -> None:
        """The test's thirty seconds are up: stop it, if it is still this one."""
        rec = self._active.get(guild_id)
        if rec is None or rec.test_id != test_id:
            return
        await self._stop_recording(guild_id, rec.text_channel)

    async def _process_test(
        self,
        rec: "_RecordingSession",
        channel: discord.abc.Messageable,
        duration_s: int,
        uncaptured_member_ids: list[str] | None = None,
    ) -> None:
        """Wrap the test's tracks as WAVs, hand them over, and say it is done.

        Mirrors ``_process`` for everything the backend reads — silent tracks
        dropped (#348), each audible one wrapped in a WAV header without a
        re-encode, names resolved nickname-first (#344), ``speakers.json``
        beside them — and differs in what happens to the audio if the handoff
        does not land: a session's is kept and retried, a test's is deleted
        (D150). A test is cheap to run again; somebody's voice kept for no
        reason is not.
        """
        test_dir: Path = rec.audio_dir
        handed_off = False
        try:
            rec.sink.close(pad_to=float(duration_s))
            duration_s = _recorded_seconds(rec, duration_s)
            health = _assess_capture(rec)
            speech = rec.sink.speech_bytes_written()
            silent_ids = {str(uid) for uid in (uncaptured_member_ids or [])}
            names: dict[str, str] = {}
            speakers: list[dict] = []
            for user_id, raw_track in rec.sink.audio_files.items():
                user_id_str = str(user_id)
                if not raw_track.exists():
                    continue
                captured = speech.get(user_id, 0)
                if captured < self.MIN_SPEECH_BYTES:
                    silent_ids.add(user_id_str)
                    raw_track.unlink(missing_ok=True)
                    continue
                await finalise_raw_track(raw_track, test_dir / f"{user_id_str}.wav")
                raw_track.unlink(missing_ok=True)
                name = _resolve_speaker_name(self.bot, rec.guild_id, user_id_str)
                names[user_id_str] = name
                speakers.append({
                    "discord_user_id": user_id_str,
                    "name": name,
                    "seconds": round(captured / PerUserPCMSink.BYTES_PER_SECOND, 1),
                })
            (test_dir / "speakers.json").write_text(json.dumps(names, ensure_ascii=False))
            silent = [
                {
                    "discord_user_id": uid,
                    "name": _resolve_speaker_name(self.bot, rec.guild_id, uid),
                }
                for uid in sorted(silent_ids - set(names))
            ]
            log.info(
                "Test audio prepared: test=%s speakers=%d silent=%d duration=%ds",
                rec.test_id, len(speakers), len(silent), duration_s,
            )
            try:
                await self.bot.api.post_recording_test_audio(
                    test_id=rec.test_id,
                    path=str(test_dir),
                    guild_id=rec.guild_id,
                    duration_seconds=duration_s,
                    speakers=speakers,
                    silent=silent,
                    stopped_early=duration_s < (rec.test_seconds or 0) - 1,
                    capture={
                        "damaged": health["damaged"],
                        "undecodable_ratio": health["undecodable_ratio"],
                        "damaged_speakers": health["damaged_speakers"],
                    },
                )
                handed_off = True
                (test_dir / HANDOFF_MARKER).write_text(str(rec.test_id))
            except QuestBoardApiError as exc:
                # 409: the backend already has it, so it is the backend's to
                # delete. Anything else (404: the GM closed the test) is not.
                handed_off = exc.status_code == 409
                log.warning("Test %s was not handed over: %s", rec.test_id, exc)
            except Exception as exc:
                log.warning("Could not hand test %s over: %s", rec.test_id, exc)
        except Exception as exc:
            log.exception(
                "Could not prepare the audio of test %s: %s", rec.test_id, type(exc).__name__
            )
        finally:
            if handed_off:
                for leftover in test_dir.glob("*_raw*"):
                    leftover.unlink(missing_ok=True)
            else:
                shutil.rmtree(test_dir, ignore_errors=True)

        try:
            await channel.send(
                embed=faces.test_finished(rec.started_by, rec.campaign_name)
            )
        except Exception as exc:
            log.warning("Could not post the end of test %s: %s", rec.test_id, exc)

    # ── The announcement comes first (#839) ───────────────────────────────────

    async def _announce(self, session_id, places, embed: discord.Embed):
        """Post the recording announcement in the first of *places* that takes it.

        *places* is ``(label, target)`` pairs in order of preference; a target
        is anything with ``send(embed=...)`` — a channel, a voice channel's own
        chat, an interaction's followup — or None to skip. Any failure to post
        (no Send Messages, a deleted channel, a category where a channel was
        expected) moves on to the next; each is logged with *session_id* and
        the reason, so a run of failures is diagnosable afterwards.

        Returns ``(label, target)`` for the one that took it, or None when none
        did — D171: the caller records anyway and warns the GM instead.
        """
        for label, target in places:
            if target is None:
                continue
            try:
                await target.send(embed=embed)
            except Exception as exc:
                log.warning(
                    "Could not announce recording %s in %s: %s", session_id, label, exc
                )
                continue
            return label, target
        return None

    async def _tell_privately(self, interaction: discord.Interaction, message: str) -> None:
        """Answer the GM's deferred ``/record start``, if Discord will take it.

        Best-effort: when this is needed the interaction's own followup has
        just failed once, and a second failure must not turn into a traceback.
        """
        try:
            await interaction.followup.send(message, ephemeral=True)
        except Exception as exc:
            log.warning("Could not answer /record start: %s", exc)

    async def stop_from_api(self, guild_id: int, test_id: uuid.UUID | None = None) -> None:
        """Stop an active recording triggered by the webapp.

        With *test_id* (Test the bot, D124), only that test: a GM stopping a
        test early must never stop somebody's session in the same server.
        """
        if guild_id not in self._active:
            raise RuntimeError("No recording is running in this server.")
        rec = self._active[guild_id]
        if test_id is not None and rec.test_id != test_id:
            raise RuntimeError("That test isn't running.")
        text_channel = rec.text_channel
        await self._stop_recording(guild_id, text_channel)

    @record.command(name="stop", description="Stop recording and process the transcript.")
    async def record_stop(self, interaction: discord.Interaction) -> None:
        """Stop the active recording and kick off the processing pipeline."""
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message(
                "Use this command in a server.", ephemeral=True
            )
            return

        denial = await self._denial_reason(interaction)
        if denial is not None:
            await interaction.response.send_message(denial, ephemeral=True)
            return

        if guild.id not in self._active:
            # Nothing in *this process*, which is not the same as nothing
            # happening (#393). A restart used to make the bot flatly deny a
            # recording it had announced an hour earlier and whose audio it was
            # still holding.
            lost = await self._interrupted_recording_notice(guild.id)
            await interaction.response.send_message(
                lost or "No recording is running in this server.",
                ephemeral=True,
            )
            return

        # Ephemeral: the public announcement is the channel message that
        # _stop_recording posts, and the GM's acknowledgement does not need to
        # be a second copy of it.
        await interaction.response.defer(ephemeral=True)
        rec = self._active.get(guild.id)
        if rec is None:  # somebody else's stop got here first
            await interaction.followup.send(STOPPING_RECEIPT, ephemeral=True)
            return
        if rec.test_id is not None:
            # A test (D124): its closing line goes where it was announced, and
            # what was captured so far is still transcribed.
            who = rec.started_by or "the GM"
            await self._stop_recording(guild.id, rec.text_channel)
            await interaction.followup.send(
                f"⏹️ Stopped the test early. The results are with {who} in Wayside Table.",
                ephemeral=True,
            )
            return
        await self._stop_recording(guild.id, interaction.channel)
        # A deferred interaction has to be answered or Discord leaves "Wayside
        # Table is thinking…" on screen for ever (#393). Only Discord's receipt:
        # the table hears what happened in the post that follows the handoff
        # (EX-012, EX-014), so this does not say it twice.
        await interaction.followup.send(STOPPING_RECEIPT, ephemeral=True)

    # ── Internal stop / pipeline ──────────────────────────────────────────────

    async def _auto_stop(self, guild_id: int, channel: discord.TextChannel) -> None:
        """Called by the scheduled auto-stop when MAX_RECORDING_HOURS elapses (EX-013)."""
        rec = self._active.get(guild_id)
        if rec is None:
            return
        log.info("Auto-stopping recording for guild %s (max hours reached).", guild_id)
        try:
            await channel.send(
                embed=faces.limit_reached(
                    _label(rec), int(self.bot.settings.max_recording_hours)
                )
            )
        except Exception as exc:
            # The stop matters more than saying so.
            log.warning("Could not post the recording limit for guild %s: %s", guild_id, exc)
        await self._stop_recording(guild_id, channel)

    async def _update_presence(self) -> None:
        """The bot's status line (D158): "Recording · /help" while any
        recording runs here, with no session and no time, since one status is
        shown in every server the bot is in; otherwise "Wayside Table · /help".

        Best-effort: a status that failed to change must never stop a
        recording from starting or ending.
        """
        text = faces.STATUS_RECORDING if self._active else faces.STATUS_IDLE
        try:
            await self.bot.change_presence(
                activity=discord.Activity(type=discord.ActivityType.watching, name=text)
            )
        except Exception as exc:
            log.debug("Could not update the bot's status line: %s", exc)

    async def _stop_recording(
        self, guild_id: int, channel: discord.abc.Messageable
    ) -> None:
        """Stop listening and hand off to the processing pipeline."""
        rec = self._active.pop(guild_id, None)
        if rec is None:
            return

        # This recording now has an ending, so it is no longer something a
        # restart has to explain (#393). A test never wrote that state.
        if rec.test_id is None:
            await clear_active_recording(self._redis_url(), guild_id)

        self._stop_status_publisher(guild_id)
        await self._publish_status(guild_id, inactive_recording_status())
        await self._update_presence()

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

        # The receive layer's counters live on the reader, which stopping
        # tears down, so they are read first (#1492 follow-up).
        rec.receive_at_stop = capture_health.receive_health(rec.voice_client)

        # The falling chime, while the bot is still in the channel to play it
        # (#1502). Only when the keys came: without them nobody would hear it.
        if rec.chime and rec.keys_ok and rec.lost_at is None:
            await chime.play(rec.voice_client, chime.stopped_pcm(), timeout=2.0)

        try:
            rec.voice_client.stop_listening()
        except Exception as exc:
            log.warning("Error stopping recording sink: %s", exc)

        if rec.lost_at is not None:
            # Off the air since then: the tracks end where the audio did, so
            # the length reported is what was captured.
            rec.sink.close(pad_to=max(0.0, rec.lost_at - rec.started_at))
            await voice_link.drop(rec.voice_client)
        else:
            try:
                await rec.voice_client.disconnect(force=True)
            except Exception as exc:
                log.warning("Error disconnecting from voice: %s", exc)

        if rec.test_id is not None:
            # A test says one thing when it ends — that it has, and where the
            # results are — once the handoff has been tried.
            asyncio.create_task(
                self._process_test(rec, channel, duration_s, uncaptured_member_ids),
                name=f"process-test-{rec.test_id}",
            )
            return

        # No "Recording stopped" post here (EXT-2): the table hears what
        # happened once, in the post that follows the handoff — saved, kept,
        # or nothing recorded — rather than twice, with the first one only a
        # promise.
        asyncio.create_task(
            self._process(rec, channel, duration_s, uncaptured_member_ids),
            name=f"process-{rec.session_id}",
        )

    # ── The chimes (#1502) ────────────────────────────────────────────────────

    #: How long between two trouble tones and posts for one recording.
    TROUBLE_EVERY_SECONDS = 300.0

    def _watch_keys(self, rec: "_RecordingSession") -> None:
        asyncio.create_task(self._when_keys_arrive(rec), name=f"keys-{rec.guild_id}")

    def _still_recording(self, rec: "_RecordingSession") -> bool:
        try:
            return self._active.get(int(rec.guild_id)) is rec
        except (TypeError, ValueError):
            return False

    async def _when_keys_arrive(self, rec: "_RecordingSession") -> None:
        """Chime once the bot can hear the channel; say so in text if it can't.

        Holding the keys is what decides whether anything said is recorded:
        on 2026-12-04 a prod test lost its first twenty seconds to keys that
        had not arrived. Past ``KEYS_TIMEOUT_SECONDS`` the table is told in
        text, which needs no voice keys to be seen, and the chime still comes
        if the keys turn up later. Never raises; recording never waits on it.
        """
        vc = rec.voice_client

        def current() -> bool:
            # A rejoin (D411) starts a watch of its own for the new connection.
            return (
                self._still_recording(rec)
                and rec.voice_client is vc
                and rec.lost_at is None
            )

        try:
            arrived = await chime.wait_for_keys(vc)
            if not current():
                return
            if arrived:
                rec.keys_ok = True
            else:
                rec.keys_ok = False
                log.warning(
                    "CHIME keys_late recording=%s: no voice keys after %ss",
                    rec.session_id or f"test:{rec.test_id}", chime.KEYS_TIMEOUT_SECONDS,
                )
                await self._post_quietly(rec, faces.cannot_hear_yet(_label(rec)))
                while current() and not chime.keys_ready(vc):
                    await asyncio.sleep(1.0)
                if not current():
                    return
                rec.keys_ok = True
                log.info("CHIME keys_arrived_late recording=%s", rec.session_id or f"test:{rec.test_id}")
            if rec.chime and current():
                await chime.play(vc, chime.ready_pcm())
        except Exception as exc:  # noqa: BLE001
            log.info("The ready chime did not run: %s", exc)

    def _sound_trouble(self, rec: "_RecordingSession") -> None:
        """The low tone and a post, when the live check says the audio stopped
        decoding — at most every ``TROUBLE_EVERY_SECONDS``."""
        now = time.monotonic()
        if rec.trouble_at is not None and now - rec.trouble_at < self.TROUBLE_EVERY_SECONDS:
            return
        rec.trouble_at = now
        log.warning(
            "CHIME trouble recording=%s: the last minute's audio is not decoding",
            rec.session_id or f"test:{rec.test_id}",
        )

        async def _go() -> None:
            await self._post_quietly(rec, faces.audio_trouble(_label(rec)))
            if rec.chime:
                await chime.play(rec.voice_client, chime.trouble_pcm())

        asyncio.create_task(_go(), name=f"trouble-{rec.guild_id}")

    def _say_not_saving(self, rec: "_RecordingSession") -> None:
        """Tell the channel the disk is refusing the audio (#1614), at most
        every ``TROUBLE_EVERY_SECONDS``."""
        now = time.monotonic()
        if (
            rec.not_saving_at is not None
            and now - rec.not_saving_at < self.TROUBLE_EVERY_SECONDS
        ):
            return
        rec.not_saving_at = now
        asyncio.create_task(
            self._post_quietly(rec, faces.audio_not_saving(_label(rec))),
            name=f"not-saving-{rec.guild_id}",
        )

    async def _end_cut_off(self, guild_id: int, rec: "_RecordingSession") -> None:
        """End a recording whose capture has already stopped (#1614): someone
        took the bot out of the channel, or it could not get back in (D411).
        What was captured is handed over as it would be at any other stop.
        """
        if self._active.get(guild_id) is not rec:
            return
        log.warning(
            "Capture ended early for recording=%s: ending it and sending what was saved",
            rec.session_id or f"test:{rec.test_id}",
        )
        # A test says one thing, when it ends.
        if rec.test_id is None:
            await self._post_quietly(rec, faces.recording_cut_off(_label(rec)))
        await self._stop_recording(guild_id, rec.text_channel)

    # ── Losing the voice channel (D411) ───────────────────────────────────────

    #: How long to keep trying to get back into the channel.
    REJOIN_FOR_SECONDS = 15 * 60.0
    #: The waits before each try; the last one repeats.
    REJOIN_WAITS = (0.0, 2.0, 5.0, 10.0, 15.0)

    def _lost_since(self, rec: "_RecordingSession") -> float | None:
        """When *rec* stopped hearing its channel, or None while it can, or
        while the library may still get the connection back by itself."""
        feed = rec.feed
        if feed is None:
            return None
        if feed.ended_at is not None:
            return min(feed.ended_at, rec.down_since or feed.ended_at)
        if voice_link.is_up(rec.voice_client):
            rec.down_since = None
            return None
        now = time.monotonic()
        if rec.down_since is None:
            rec.down_since = now
        if now - rec.down_since < voice_link.OWN_RECONNECT_SECONDS:
            return None
        return rec.down_since

    def _check_voice(self, guild_id: int, rec: "_RecordingSession") -> bool:
        """Act on a lost voice connection. False when the recording is over.

        A person taking the bot out of the channel ends the recording; anything
        else is the network, and the bot goes back (D411). A test is seconds
        long, so it just ends.
        """
        if rec.lost_at is not None:
            return True  # already on its way back
        lost_at = self._lost_since(rec)
        if lost_at is None:
            return True
        rec.lost_at = lost_at
        # Nothing the old connection still delivers may be written after this.
        rec.feed.cleanup()
        put_out = (
            getattr(rec.voice_client, "put_out", False) is True and self._gateway_steady()
        )
        if put_out or rec.test_id is not None:
            # Its own task: stopping cancels the publisher this runs in.
            asyncio.create_task(
                self._end_cut_off(guild_id, rec), name=f"cut-off-{guild_id}"
            )
            return False
        log.warning(
            "VOICE_LINK lost recording=%s: joining the channel again", rec.session_id
        )
        asyncio.create_task(self._rejoin(guild_id, rec), name=f"rejoin-{guild_id}")
        return True

    async def _rejoin(self, guild_id: int, rec: "_RecordingSession") -> None:
        """Get *rec* back into its voice channel, or end it (D411).

        The sink stays open throughout and every packet is placed against the
        recording's own start, so the time away becomes silence and what
        follows lands where it was said.
        """
        channel = rec.voice_client.channel
        give_up_at = time.monotonic() + self.REJOIN_FOR_SECONDS
        await voice_link.drop(rec.voice_client)
        tries = 0
        while self._still_recording(rec) and time.monotonic() < give_up_at:
            await asyncio.sleep(self.REJOIN_WAITS[min(tries, len(self.REJOIN_WAITS) - 1)])
            tries += 1
            if not self._gateway_up or not self._still_recording(rec):
                continue
            try:
                # Discord's main connection may have come back with new objects.
                channel = self.bot.get_channel(channel.id) or channel
                vc = await channel.connect(cls=voice_link.RecordingVoiceClient)
            except Exception as exc:  # noqa: BLE001
                log.info(
                    "VOICE_LINK try %d for recording=%s failed: %s",
                    tries, rec.session_id, exc or type(exc).__name__,
                )
                continue
            if not self._still_recording(rec):
                # Stopped while this was joining.
                await voice_link.drop(vc)
                return
            try:
                feed = voice_link.listen(vc, rec.sink)
            except Exception as exc:  # noqa: BLE001
                log.info("VOICE_LINK could not listen after rejoining: %s", exc)
                await voice_link.drop(vc)
                continue
            self._back_on_air(rec, vc, feed)
            return
        if self._still_recording(rec):
            log.warning("VOICE_LINK gave up on recording=%s", rec.session_id)
            await self._end_cut_off(guild_id, rec)

    def _back_on_air(self, rec: "_RecordingSession", vc, feed) -> None:
        away = time.monotonic() - rec.lost_at
        rec.voice_client, rec.feed = vc, feed
        rec.lost_at = rec.down_since = None
        rec.keys_ok = None
        # The new connection counts from zero.
        rec.live_health.restart(rec.sink.packet_stats())
        log.info("VOICE_LINK back recording=%s after %.0fs", rec.session_id, away)
        self._watch_keys(rec)
        now = time.monotonic()
        if rec.rejoin_said_at is not None and now - rec.rejoin_said_at < self.TROUBLE_EVERY_SECONDS:
            return  # a link that keeps dropping must not fill the channel
        rec.rejoin_said_at = now
        asyncio.create_task(
            self._post_quietly(rec, faces.recording_rejoined(_label(rec), away)),
            name=f"rejoined-{rec.guild_id}",
        )

    async def _post_quietly(self, rec: "_RecordingSession", embed: discord.Embed) -> None:
        channel = rec.text_channel
        if channel is None:
            return
        try:
            await channel.send(embed=embed)
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not post about the recording's audio: %s", exc)

    # ── State that outlives the process (#393) ────────────────────────────────

    def _redis_url(self) -> str:
        return str(getattr(self.bot.settings, "redis_url", "") or "")

    async def _remember_active_recording(self, rec: "_RecordingSession") -> None:
        """Persist enough about this recording to explain it after a restart.

        Best-effort by design: ``save_active_recording`` swallows its own
        failures, because a Redis outage must cost the restart message and not
        the session.
        """
        await save_active_recording(
            self._redis_url(),
            rec.guild_id,
            session_id=rec.session_id,
            session_title=rec.session_title,
            channel_id=rec.channel_id,
            session_number=rec.session_number,
            take_id=rec.sink.take_id,
        )

    async def _interrupted_recording_notice(self, guild_id: int) -> str | None:
        """What to tell a GM who runs `/record stop` after a restart, or None.

        The channel is normally told at startup (see
        :func:`announce_interrupted_recordings`), which also clears the state.
        This is the path where that could not happen — the channel was deleted,
        or the bot may no longer post in it — and the only person asking is the
        GM in front of us.
        """
        state = await load_active_recording(self._redis_url(), guild_id)
        if state is None:
            return None
        await clear_active_recording(self._redis_url(), guild_id)
        title = state.get("session_title") or "that session"
        return (
            f"No recording is running now. The recording of **{title}**{_started_at_stamp(state)} stopped when Wayside Table's bot restarted.\n\nWhen the bot comes back, it picks up and processes any audio it already captured, so nothing is lost. {retry_hint(self.bot, state.get('session_id'))}"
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
        failing = False
        try:
            while guild_id in self._active:
                rec = self._active[guild_id]
                if rec.sink.closed is True:
                    # Its own task: stopping cancels this one.
                    asyncio.create_task(
                        self._end_cut_off(guild_id, rec), name=f"cut-off-{guild_id}"
                    )
                    return
                try:
                    if not self._check_voice(guild_id, rec):
                        return
                    await self._publish_tick(guild_id, rec)
                    failing = False
                except Exception as exc:  # noqa: BLE001
                    # One bad tick must not end the loop: it is also what
                    # notices a recording that was cut off (#1614).
                    if not failing:
                        log.warning(
                            "Could not build recording status for guild %s: %s",
                            guild_id, exc,
                        )
                    failing = True
                await asyncio.sleep(2)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Recording status publisher stopped for guild %s: %s", guild_id, exc)

    async def _publish_tick(self, guild_id: int, rec: "_RecordingSession") -> None:
        payload = build_recording_status(self.bot, rec)
        await self._publish_status(guild_id, payload)
        if (payload.get("audio_health") or {}).get("damaged") is True:
            self._sound_trouble(rec)
        if payload.get("not_saving") is True:
            self._say_not_saving(rec)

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
        """Wrap the streamed per-user raw tracks as WAVs and notify the backend."""
        # Close every writer before we read the files, tail-padding each track to
        # the exact duration we are about to report to the backend so all tracks
        # are the same length and the duration invariant (#324) holds. Idempotent:
        # a recording that lost its connection was closed at its last audio.
        rec.sink.close(pad_to=float(duration_s))
        duration_s = _recorded_seconds(rec, duration_s)
        health = _assess_capture(rec)

        audio_files = rec.sink.audio_files
        # Tracks not yet accounted for. Entries leave as each one is converted
        # or discarded as silent, so what remains at the end is what a failure
        # left unconverted — see the `finally` below, which keeps it (#520).
        raw_track_files: list[Path] = list(audio_files.values())
        session_dir: Path | None = None
        # discord_user_id → display_name, filled in as each track converts.
        # Out here rather than in the try because the failure path below writes
        # what it holds: a speaker converted before the failure has no raw track
        # left to name them from, so a name dropped here is one the backend
        # cannot recover (#520).
        speakers: dict[str, str] = {}

        try:
            if not audio_files:
                await channel.send(embed=faces.nothing_recorded(_label(rec)))
                return

            # ── Create per-session directory ──────────────────────────────────
            # Each take gets its own directory (#397). The path used to be
            # {audio_temp}/{session_id}/ with per-user filenames inside it, so
            # recording the same session twice — "part 2 after the break" is the
            # obvious way to do that — overwrote the first take's WAVs on disk.
            # That loss was unrecoverable: no reprocess could bring part 1 back,
            # because the source audio was gone.
            #
            # fresh_take_dir says which name is free; recovery uses it too.
            session_dir = fresh_take_dir(rec.audio_dir, rec.session_id)
            if session_dir.name != str(rec.session_id):
                log.info(
                    "Session %s already has a take on disk; writing this one to "
                    "%s instead of overwriting it.",
                    rec.session_id,
                    session_dir.name,
                )
            session_dir.mkdir(parents=True, exist_ok=True)
            session_dir.chmod(0o700)

            # Before anything is converted or sent (#399). If the process dies
            # from here on, the next startup can still tell what this directory
            # is and try the handoff again.
            write_recording_manifest(
                session_dir,
                session_id=rec.session_id,
                guild_id=rec.guild_id,
                channel_id=rec.channel_id,
                take_id=rec.sink.take_id,
            )
            # Until the last track is converted this is a fragment (#1613). A
            # crash in the loop below would otherwise leave a directory the
            # startup retry posts as if it were whole, and recovery would then
            # take the rest of the raw tracks for leftovers. Cleared below, with
            # the payload.
            _mark_conversion_incomplete(session_dir, {}, duration_s)

            # ── Wrap each user's streamed raw track as a 16 kHz mono WAV ──────
            total_size = 0
            speech_bytes = rec.sink.speech_bytes_written()
            silent_user_ids: list[str] = []

            for user_id, raw_track in audio_files.items():
                user_id_str = str(user_id)
                if not raw_track.exists():
                    continue
                raw_bytes = raw_track.stat().st_size

                # A track with no real speech is worse than no track (#348).
                # Capture fills gaps with silence, so someone who joins voice
                # and never says a word now produces a full-length silent file
                # — and Whisper is well documented to hallucinate repeated
                # phantom text on silence. Attribution is per track, so those
                # invented lines would be published under that person's name: a
                # fresh misattribution vector, created by fixing the last one.
                #
                # _speech_bytes counts decoded voice packets only, never the
                # silence written to hold the clock, so this measures whether
                # anything was said without scanning any audio. DTX comfort
                # noise decodes to a trickle, hence a floor rather than zero.
                captured = speech_bytes.get(user_id, 0)
                if captured < self.MIN_SPEECH_BYTES:
                    log.info(
                        "Dropping silent track for user %s: %.2fs of speech in a "
                        "%ds recording — reporting them present but uncaptured",
                        user_id_str,
                        captured / PerUserPCMSink.BYTES_PER_SECOND,
                        duration_s,
                    )
                    silent_user_ids.append(user_id_str)
                    raw_track.unlink(missing_ok=True)
                    if raw_track in raw_track_files:
                        raw_track_files.remove(raw_track)
                    continue

                # Wrap the already-on-disk headerless track in a WAV header.
                # Since #176 it is already 16 kHz mono, so this writes 44 bytes
                # of RIFF rather than re-encoding; the input carries no header,
                # so its format is declared rather than read.
                out_wav = session_dir / f"{user_id_str}.wav"
                await finalise_raw_track(raw_track, out_wav)
                total_size += out_wav.stat().st_size

                # Delete the raw track immediately after conversion.
                raw_track.unlink(missing_ok=True)
                if raw_track in raw_track_files:
                    raw_track_files.remove(raw_track)

                # Resolve display name from the Discord cache (best-effort).
                # Prefer the guild member, whose display_name is the server
                # nickname — that is what people are called at this table, and
                # players who set their nickname to their character name lose
                # that identity if we fall back to the global name. The live
                # recording dashboard already resolves the member first, so
                # taking the global name here made the name a GM saw during the
                # session differ from the one in the transcript (#344).
                #
                # If both the guild-member and global-user caches miss, the raw
                # Discord snowflake used to be written into speakers.json as if
                # it were a name — unreadable, and it ended up as a transcript
                # speaker label. unknown_speaker_label gives a readable
                # placeholder instead, shaped like the backend's own fallback
                # for a missing speakers.json entry, so the two agree (#344).
                try:
                    uid = int(user_id_str)
                    guild = self.bot.get_guild(int(rec.guild_id))
                    member = guild.get_member(uid) if guild else None
                    discord_user = member or self.bot.get_user(uid)
                    display_name = (
                        discord_user.display_name
                        if discord_user is not None
                        else unknown_speaker_label(user_id_str)
                    )
                except (ValueError, TypeError):
                    display_name = unknown_speaker_label(user_id_str)
                speakers[user_id_str] = display_name
                log.info(
                    "Converted audio: user=%s raw_bytes=%d wav_bytes=%d",
                    user_id_str, raw_bytes, out_wav.stat().st_size,
                )

            # Someone whose track was dropped for silence was present but never
            # captured — exactly what uncaptured_member_ids means, and what the
            # GM sees as attendance source `in_channel_silent`. Merged rather
            # than assigned: the snapshot taken at stop already holds members
            # who produced no packets at all, and these are a different route
            # to the same state (#348).
            if silent_user_ids:
                uncaptured_member_ids = sorted(
                    set(uncaptured_member_ids or []) | set(silent_user_ids)
                )

            if not speakers:
                await channel.send(embed=faces.nothing_recorded(_label(rec)))
                return

            # ── Write speakers.json for backend attribution ───────────────────
            speakers_file = session_dir / "speakers.json"
            speakers_file.write_text(json.dumps(speakers, ensure_ascii=False))
            # Beside the audio, for whoever looks into a bad transcript later:
            # the counters say whether the audio was broken before Whisper
            # ever saw it (#1492 follow-up). Counts and ids only, no names.
            _write_capture_health(session_dir, health)

            log.info(
                "Audio prepared: session=%s speakers=%d silent_dropped=%d "
                "duration=%ds total_bytes=%d",
                rec.session_id, len(speakers), len(silent_user_ids),
                duration_s, total_size,
            )

            # ── Notify backend (session dir stays on volume) ──────────────────
            #
            # Record the exact payload first, so a retry sends the same thing
            # rather than a reconstruction (#399). duration_seconds especially:
            # defaulting it to 0 on a retry would silently disable the coverage
            # guards, which is how #421 went unnoticed.
            update_recording_manifest(
                session_dir,
                duration_seconds=duration_s,
                uncaptured_member_ids=uncaptured_member_ids or [],
                t0_utc=rec.started_utc,
                retry=True,
                last_error=None,
            )
            try:
                await self.bot.api.post_audio_tracks(
                    session_id=rec.session_id,
                    session_dir=str(session_dir),
                    guild_id=rec.guild_id,
                    channel_id=rec.channel_id,
                    duration_seconds=duration_s,
                    uncaptured_member_ids=uncaptured_member_ids or [],
                    t0_utc=rec.started_utc,
                )
                log.info("Audio tracks submitted for session %s.", rec.session_id)
                # Mark the dir as backend-owned so the bot's startup sweep never
                # touches it, however long it sits waiting on Whisper/Celery or
                # GM review. Leading-dot name — ignored by process_audio's
                # session_dir.glob("*.wav") and speakers.json reads.
                mark_handed_off(session_dir, rec.session_id)
                update_recording_manifest(
                    session_dir, handed_off=True, last_error=None
                )
            except AudioAlreadySubmittedError:
                # Not a failure: the backend refused rather than overwrite an
                # existing transcript, and this take's audio is safe on disk in
                # its own directory (#397).
                #
                # "Safe on disk" was not true until #399. This branch returned
                # without marking anything, so the sweep deleted the take an
                # hour later — while the message below promised in bold that
                # nothing was lost. Recorded as a terminal outcome rather than a
                # retryable one: re-posting would get the same refusal, and the
                # decision to replace an existing transcript is a GM's to make.
                update_recording_manifest(
                    session_dir,
                    handed_off=False,
                    last_error="session already has a transcript; not retried",
                    retry=False,
                )
                log.info(
                    "Session %s already has a transcript; this take was kept at %s "
                    "and not submitted.",
                    rec.session_id,
                    session_dir.name,
                )
                await channel.send(
                    embed=faces.not_sent_again(
                        _label(rec), session_url(self.bot, rec.session_id) or None
                    )
                )
                return
            except Exception as exc:
                log.error(
                    "Failed to notify backend for session %s: %s", rec.session_id, exc
                )
                # Retryable, and now actually retried — on the next startup, and
                # never swept in the meantime (#399). Before this the promise
                # below was false: the directory was unmarked, so the sweep
                # deleted the recording an hour later and the "admin can retry"
                # advice pointed at nothing.
                update_recording_manifest(
                    session_dir, handed_off=False, last_error=str(exc)[:500], retry=True
                )
                await channel.send(embed=faces.kept_not_sent(_label(rec)))
                return

            await channel.send(
                embed=faces.recording_saved(
                    _label(rec), len(speakers), duration_s,
                    damaged=_damaged_names(self.bot, rec, health),
                )
            )

        except Exception as exc:
            log.exception(
                "Unhandled error in recording pipeline for session %s: %s",
                rec.session_id, exc,
            )
            # The exception goes to the log, never to the channel (#393). It
            # can carry internal paths and library internals, it means nothing
            # to the table, and on a hosted instance the people reading it are
            # not the people who could act on it.
            await channel.send(
                embed=faces.recording_problem(
                    _label(rec), retry_hint(self.bot, rec.session_id)
                )
            )

        finally:
            # Anything still listed here was never converted, and a raw track
            # is the only copy of that speaker's audio.
            #
            # This used to unlink the lot. On the success path the list is
            # already empty — each track is removed the moment its WAV is
            # written, or when it is discarded as silent — so the sweep only
            # ever ran after a failure, and destroyed exactly the audio that
            # failure had left behind (#520). Disk full partway through the
            # loop was the worst case: the tracks that had not been reached
            # yet were still intact, and were deleted anyway.
            #
            # Leaving them is what lets recover_interrupted_recordings convert
            # and hand them off at the next start (#399), which treats leftover
            # raw tracks as the signal that a recording never finished. An
            # operator can also take them by hand; either way they are on disk
            # to take.
            survivors = [p for p in raw_track_files if p.exists()]
            if survivors:
                log.warning(
                    "Session %s: %d raw capture track(s) were never converted. "
                    "Leaving them on disk for recovery at the next start: %s",
                    rec.session_id,
                    len(survivors),
                    ", ".join(p.name for p in survivors),
                )
                _mark_conversion_incomplete(session_dir, speakers, duration_s)


# ── Did the audio decode? (#1492 follow-up) ───────────────────────────────────


def _assess_capture(rec: "_RecordingSession") -> dict:
    """The stop's verdict on *rec*'s audio, logged once as CAPTURE_HEALTH.

    Never raises: a diagnostic that broke the handoff would lose the very
    recording it was meant to vouch for.
    """
    try:
        stats = rec.sink.packet_stats()
        live = getattr(rec, "live_health", None)
        health = capture_health.assess(
            stats,
            getattr(rec, "receive_at_stop", None),
            baseline=getattr(live, "receive_baseline", None),
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not assess capture health: %s", exc)
        return {
            "packets": 0, "undecodable": 0, "undecodable_ratio": 0.0,
            "damaged": False, "damaged_speakers": [], "speakers": {},
        }
    log_level = logging.WARNING if health["damaged"] else logging.INFO
    log.log(
        log_level,
        "CAPTURE_HEALTH recording=%s packets=%d undecodable=%d ratio=%.3f "
        "damaged=%s damaged_speakers=%s receive=%s",
        rec.session_id or f"test:{rec.test_id}",
        health["packets"], health["undecodable"], health["undecodable_ratio"],
        health["damaged"], ",".join(health["damaged_speakers"]) or "-",
        health.get("receive"),
    )
    return health


def _write_capture_health(session_dir: Path, health: dict) -> None:
    try:
        (session_dir / CAPTURE_HEALTH_FILE).write_text(json.dumps(health))
    except Exception as exc:  # noqa: BLE001 — best effort, like the log line
        log.warning("Could not write %s: %s", CAPTURE_HEALTH_FILE, exc)


def _damaged_names(bot, rec: "_RecordingSession", health: dict) -> list[str] | None:
    """None when the audio was fine; else who it failed for, by name.

    An empty list means the recording as a whole was damaged without any one
    speaker standing out — what a failing receive layer looks like, since its
    losses never reach a speaker's track.
    """
    if not health.get("damaged"):
        return None
    return [
        _resolve_speaker_name(bot, rec.guild_id, uid)
        for uid in health.get("damaged_speakers") or []
    ]


# ── Data class ─────────────────────────────────────────────────────────────────


def _recorded_seconds(rec: "_RecordingSession", duration_s: int) -> int:
    """The duration to report for *rec*; see ``PerUserPCMSink.recorded_seconds``."""
    seconds = rec.sink.recorded_seconds(duration_s)
    if not isinstance(seconds, int) or seconds >= duration_s:
        return duration_s
    log.warning(
        "Recording %s ran %ds but its tracks end at %ds; reporting what was captured",
        rec.session_id or f"test:{rec.test_id}", duration_s, seconds,
    )
    return seconds


class _RecordingSession:
    """Holds all state for one active or recently-completed recording."""

    __slots__ = (
        "session_id", "session_title", "campaign_name", "game_system",
        "guild_id", "channel_id",
        "voice_client", "sink", "text_channel", "audio_dir",
        "started_at", "started_utc", "auto_stop_handle", "announced_in",
        "test_id", "started_by", "test_seconds", "session_number",
        "live_health", "receive_at_stop",
        "chime", "keys_ok", "trouble_at", "not_saving_at",
        "feed", "down_since", "lost_at", "rejoin_said_at",
    )

    def __init__(
        self,
        session_id: uuid.UUID | None,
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
        announced_in: str | None = None,
        test_id: uuid.UUID | None = None,
        started_by: str | None = None,
        test_seconds: int | None = None,
        session_number: int | None = None,
        started_utc: float | None = None,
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
        # The same moment as ``started_at``, on the wall clock (epoch seconds):
        # sent as ``t0_utc`` on the audio handoff (#1382). None for a test.
        self.started_utc = started_utc
        self.auto_stop_handle: asyncio.TimerHandle | None = None
        # Where the start announcement landed: "command", "channel" or
        # "voice_chat", or None when nobody could be told (D171) — carried
        # into every live-status read so the warning survives a page reload,
        # not just the moment Start was clicked.
        self.announced_in = announced_in
        # Test the bot (D124): set for a test, which has no session. Its
        # audio_dir is {audio_temp}/tests/{test_id}, and started_by is the
        # GM's name the backend gave, for the announcement and closing line.
        self.test_id = test_id
        self.started_by = started_by
        self.test_seconds = test_seconds
        # "Session 14" (D86), for every post about this recording (lane 10).
        # None from a backend that sent no number; the posts use the title.
        self.session_number = session_number
        # Whether the audio is decoding (#1492 follow-up): the live check over
        # the last minute, and the receive layer's counters read at the stop,
        # before the reader is torn down.
        self.live_health = capture_health.LiveHealth()
        self.receive_at_stop: dict | None = None
        # The chimes (#1502): whether this campaign wants them; whether the
        # voice keys arrived (None while still waiting); and when the trouble
        # tone and post last went, so they come at most every five minutes.
        self.chime = True
        self.keys_ok: bool | None = None
        self.trouble_at: float | None = None
        self.not_saving_at: float | None = None  # the same, for #1614's post
        # The voice link (D411): the current connection's feed into the sink;
        # when it was first seen down; and when the recording went off the air,
        # set until it is back.
        self.feed: voice_link.Feed | None = None
        self.down_since: float | None = None
        self.lost_at: float | None = None
        self.rejoin_said_at: float | None = None  # when the channel was last told


# ── The posts' pieces (lane 10) ───────────────────────────────────────────────
#
# Every post a recording makes is built by questboard_bot.faces, in the one
# shape. These only find what the faces are given.

#: /record stop's private reply: only Discord's receipt. The table hears what
#: happened in the post that follows the handoff (EX-012).
STOPPING_RECEIPT = (
    "Stopping. I'll post in the channel once I've handed the audio to Wayside Table."
)


def _number_of(timeslots) -> int | None:
    """The session's number from the timeslots read, if it is a real one."""
    number = getattr(timeslots, "number", None)
    return number if isinstance(number, int) and not isinstance(number, bool) else None


def _label(rec: "_RecordingSession") -> str:
    """"Session 14" for a recording's posts, or its title without a number."""
    return faces.recording_label(
        getattr(rec, "session_number", None), getattr(rec, "session_title", None)
    )


def _voice_mention(channel) -> str:
    """The voice channel as a Discord mention, which Discord draws with its
    speaker icon and current name; its name if it has no usable id."""
    channel_id = getattr(channel, "id", None)
    if isinstance(channel_id, int) and not isinstance(channel_id, bool):
        return f"<#{channel_id}>"
    return str(getattr(channel, "name", "") or "the voice channel")


def _display_name(user) -> str | None:
    """What the table calls the person who pressed Start, or None."""
    name = getattr(user, "display_name", None)
    return name if isinstance(name, str) and name.strip() else None


async def recover_interrupted_recordings(bot, audio_temp_dir: str) -> dict[str, int]:
    """Finalise recordings the bot died in the middle of, and hand them off (#399).

    A crash mid-session leaves per-speaker raw tracks on disk and nothing else:
    no session directory, no manifest, no marker — those are all created at
    stop. Until now the sweep called such a directory "an incomplete
    conversion" with "nothing to preserve" and deleted it, destroying hours of
    already-captured speech. #399's first pass stopped the deleting; this
    finishes the job the crash interrupted.

    Safe to do automatically because the raw tracks are already aligned — see
    ``raw_duration_seconds``. Nothing is reconstructed or guessed: the audio is
    converted as-is, and the only thing recovered from elsewhere is what the
    speakers were called.

    Idempotent by construction: a raw track is deleted only after it converts,
    so a second run sees nothing. Re-submitting a session the backend has
    already transcribed is refused by #397's guard rather than overwriting it.

    Returns counts. Never raises — a recovery that fails must leave the audio
    exactly where it was for someone to look at, not take the bot down with it.
    """
    counts = {"sessions": 0, "recovered": 0, "failed": 0}
    base = Path(audio_temp_dir)
    if not base.is_dir():
        return counts

    grouped = group_raw_tracks(base)
    counts["sessions"] = len(grouped)
    if not grouped:
        return counts

    # Oldest first: the backend takes one recording of a session at a time
    # (#1608), so when two takes of one are both recovered the first is
    # transcribed. The later is refused for now, kept, and offered again at the
    # next start.
    for key, tracks in sorted(grouped.items(), key=lambda kv: _last_written(kv[1])):
        session_id, take_id = _split_recording_key(key)
        try:
            if await _recover_one_recording(bot, base, session_id, take_id, tracks):
                counts["recovered"] += 1
        except Exception as exc:
            counts["failed"] += 1
            log.error(
                "Could not recover interrupted recording for session %s: %s. "
                "The raw tracks are untouched at %s.",
                session_id,
                exc,
                base,
            )
    return counts


def _last_written(tracks: list[tuple[str, Path]]) -> float:
    """When the newest of *tracks* was last written to, or 0 if none can say."""
    newest = 0.0
    for _, path in tracks:
        try:
            newest = max(newest, path.stat().st_mtime)
        except OSError:
            continue
    return newest


def _drop_tracks_already_sent(
    base: Path,
    session_id: str,
    take_id: str | None,
    tracks: list[tuple[str, Path]],
) -> list[tuple[str, Path]]:
    """Release the raw tracks the backend already has; return the rest (#1613).

    A handed-off directory for the *session* used to be enough to delete every
    raw track with that session's id. It is not: the directory may be an
    earlier take, and then these tracks are the only copy of the later one. So
    a track goes only when a handed-off directory of its own take holds a WAV
    of the same length.
    """
    sent = []
    for d in handed_off_dirs(base, session_id):
        if (read_recording_manifest(d) or {}).get("take_id") == take_id:
            sent.append(d)
    if not sent:
        return tracks

    remaining = [
        (uid, raw)
        for uid, raw in tracks
        if not any(_is_copied(raw, d / f"{uid}.wav") for d in sent)
    ]
    copied = [raw for uid, raw in tracks if (uid, raw) not in remaining]
    if copied:
        log.info(
            "Session %s was already handed off; dropping %d leftover raw track(s) "
            "it holds a copy of.",
            session_id,
            len(copied),
        )
        _drop_raw_tracks(copied)
    return remaining


async def _recover_one_recording(
    bot,
    base: Path,
    session_id: str,
    take_id: str | None,
    tracks: list[tuple[str, Path]],
) -> bool:
    """Convert and hand off one interrupted recording. True if it was submitted."""
    # Already the backend's. _retry_pending_handoffs runs first (setup_hook,
    # before the gateway is even up) and may have just succeeded on a directory
    # whose raw tracks are still here because the crash landed between the
    # conversion and the ack. The backend answers a repeat of the directory it
    # is working on without starting it again (#1608), but a fresh conversion
    # here would be a new directory, and it would refuse that one.
    tracks = _drop_tracks_already_sent(base, session_id, take_id, tracks)
    if not tracks:
        return False

    # This take's own directory if it got as far as having one, else a new one.
    # Never another take's: writing into that would replace its WAVs (#1613).
    session_dir = _own_take_dir(base, session_id, take_id, tracks)
    if session_dir is not None and (session_dir / HANDOFF_MARKER).exists():
        # The take was sent without these. A short one is someone who never
        # spoke; a longer one should not happen, so it is kept for a person.
        silent = [p for _, p in tracks if p.stat().st_size < min_speech_bytes(p)]
        _drop_raw_tracks(silent)
        kept = [p.name for _, p in tracks if p not in silent]
        if kept:
            log.warning(
                "Session %s was handed off without %d raw track(s) that hold "
                "audio. Keeping them: %s",
                session_id,
                len(kept),
                ", ".join(kept),
            )
        return False
    if session_dir is None:
        session_dir = fresh_take_dir(base, session_id)

    # What a previous run already knows about this session. Read before
    # anything is written, because a stop that failed partway through
    # conversion leaves a half-finished directory here (#520): some speakers
    # converted, their raw tracks already released, and the session's true
    # length recorded because the surviving raws understate it whenever the
    # longest track was one of the converted ones.
    prior = read_recording_manifest(session_dir) or {}
    duration_s = max(
        raw_duration_seconds(tracks), int(prior.get("duration_seconds") or 0)
    )
    if duration_s <= 0:
        # Tracks were opened but nothing was ever written — the genuinely
        # never-recorded case the sweep is entitled to clear.
        log.info("Session %s has raw tracks but no audio; leaving them.", session_id)
        return False

    # Decide what is audible before creating anything on disk. Same silence
    # policy as the normal stop path: a speaker who was present but never
    # audible must be proposed for attendance, not for having spoken — the
    # defect #425 fixed and #432 found still reachable.
    audible: list[tuple[str, Path]] = []
    silent_user_ids: list[str] = []
    for user_id_str, raw_track in tracks:
        try:
            heard = await asyncio.to_thread(holds_speech, raw_track)
        except OSError:
            continue
        if not heard:
            silent_user_ids.append(user_id_str)
        else:
            audible.append((user_id_str, raw_track))

    if not audible:
        log.info(
            "Session %s has %d raw track(s), none above the speech threshold; "
            "leaving them in place.",
            session_id,
            len(silent_user_ids),
        )
        return False

    # Only the backend knows which guild and channel this session belongs to —
    # the filenames carry the session and user ids and nothing else. This is
    # not merely a nicety for nicknames: POST /audio matches the session
    # against the guild id, and process_audio hands the channel straight to
    # the session_summarised event. Guessing either produces a rejected
    # handoff or a silent one.
    #
    # So a failed lookup stops here rather than proceeding with blanks. Nothing
    # is deleted, nothing is half-written, and the next start tries again — the
    # backend being briefly down at boot is an ordinary thing, not a reason to
    # spend the only copy of a session on a request that cannot succeed.
    summary = await bot.api.get_session_summary(uuid.UUID(session_id))
    guild_id = summary.guild_id or ""
    channel_id = summary.notification_channel_id or ""
    if not guild_id:
        log.warning(
            "Session %s has raw tracks but no guild on its campaign; leaving "
            "them in place. Nothing was deleted.",
            session_id,
        )
        return False

    # When the recording began, if a stop got far enough to write it down.
    # Without it the Foundry play record can't be lined up with the audio.
    t0 = prior.get("t0_utc")
    t0_utc = t0 if isinstance(t0, (int, float)) else None

    session_dir.mkdir(parents=True, exist_ok=True)
    write_recording_manifest(
        session_dir,
        session_id=session_id,
        guild_id=guild_id,
        channel_id=channel_id,
        take_id=take_id,
    )

    # Not a candidate for the handoff retry until the conversion below
    # finishes — for the same reason a failed stop marks its own directory
    # (#520). If this pass dies partway, what is here is a fragment, and the
    # raw tracks that would complete it are still on disk for the next one.
    _mark_conversion_incomplete(session_dir, {}, duration_s)

    # Start from the names the interrupted run attributed, so finishing its
    # directory adds speakers rather than replacing them with only the ones
    # this pass converted (#520).
    speakers: dict[str, str] = read_speakers_map(session_dir)
    converted: list[Path] = []
    for user_id_str, raw_track in audible:
        out_wav = session_dir / f"{user_id_str}.wav"
        await finalise_raw_track(raw_track, out_wav)
        converted.append(raw_track)
        speakers[user_id_str] = _resolve_speaker_name(bot, guild_id, user_id_str)

    # A crash during a stop's conversion leaves WAVs whose names were never
    # written down (#1613): only a failure that was caught records them.
    for wav in session_dir.glob("*.wav"):
        if wav.stem not in speakers:
            speakers[wav.stem] = _resolve_speaker_name(bot, guild_id, wav.stem)

    (session_dir / "speakers.json").write_text(json.dumps(speakers, ensure_ascii=False))
    # Complete: every audible track has its WAV and every name is in
    # speakers.json, so the handoff retry may have it if the POST below fails.
    update_recording_manifest(
        session_dir,
        duration_seconds=duration_s,
        uncaptured_member_ids=sorted(silent_user_ids),
        t0_utc=t0_utc,
        retry=True,
        last_error=None,
    )

    try:
        await bot.api.post_audio_tracks(
            session_id=uuid.UUID(session_id),
            session_dir=str(session_dir),
            guild_id=guild_id,
            channel_id=channel_id,
            duration_seconds=duration_s,
            uncaptured_member_ids=sorted(silent_user_ids),
            t0_utc=t0_utc,
        )
    except AudioAlreadySubmittedError:
        # The session was transcribed some other way. Keep the take, stop
        # retrying it — replacing a transcript is a GM's decision (#397).
        update_recording_manifest(
            session_dir,
            handed_off=False,
            last_error="session already has a transcript; not retried",
            retry=False,
        )
        _drop_raw_tracks(converted)
        log.info(
            "Recovered take for session %s kept at %s but not submitted — the "
            "session already has a transcript.",
            session_id,
            session_dir.name,
        )
        return False

    mark_handed_off(session_dir, session_id)
    update_recording_manifest(session_dir, handed_off=True, last_error=None)
    # Only now: a raw track deleted before its handoff succeeded would leave
    # the WAV as the sole copy, converted from something already gone.
    _drop_raw_tracks(converted)
    log.info(
        "Recovered an interrupted recording: session=%s speakers=%d silent=%d "
        "duration=%ds",
        session_id,
        len(speakers),
        len(silent_user_ids),
        duration_s,
    )
    return True


async def announce_interrupted_recordings(bot, audio_temp_dir: str) -> int:
    """Tell each channel what became of the recording a restart cut short (#393).

    #399 made the *audio* survive a crash: raw tracks are converted and handed
    off at the next start, and the sweep no longer deletes them. What it could
    not do is say so, because everything needed to say it — which channel,
    which session, what it was called — lived in a dict in the dead process.
    The channel was left showing "🔴 Recording started" from four hours earlier,
    with no stop message and no explanation, which is indistinguishable from
    the bot having quietly eaten the session.

    Runs after :func:`recover_interrupted_recordings` so it can report what
    actually happened rather than what was hoped for. Three outcomes, and the
    difference between them matters to whoever is reading:

    * handed off — the audio was recovered and is being transcribed;
    * raw tracks still present — the handoff has not succeeded yet (the backend
      may have been down at boot); it is kept and retried, nothing is lost;
    * neither — nothing had been captured before the restart, so there is no
      recording for that session.

    Returns the number of announcements posted. Never raises: this runs
    fire-and-forget from ``on_ready`` and must not take the bot down with it.
    """
    redis_url = str(getattr(bot.settings, "redis_url", "") or "")
    if not redis_url:
        # Nothing was persisted, so there is nothing to explain. A deployment
        # without Redis keeps the old silence; #399's recovery still runs.
        return 0

    states = await load_all_active_recordings(redis_url)
    if not states:
        return 0

    base = Path(audio_temp_dir)
    raw_sessions = set(group_raw_tracks(base)) if base.is_dir() else set()

    posted = 0
    for state in states:
        guild_id = state.get("guild_id") or ""
        session_id = str(state.get("session_id") or "")
        try:
            if await _announce_one_interruption(bot, base, raw_sessions, state):
                posted += 1
        except Exception as exc:
            log.warning(
                "Could not announce the interrupted recording for guild %s "
                "(session %s): %s",
                guild_id,
                session_id,
                exc,
            )
        finally:
            # Cleared either way. A message that could not be delivered will
            # not become deliverable by being retried at every restart, and
            # `/record stop` has its own answer for the GM who asks.
            await clear_active_recording(redis_url, guild_id)
    if posted:
        log.info("Explained %d recording(s) interrupted by a restart.", posted)
    return posted


async def _announce_one_interruption(
    bot, base: Path, raw_sessions: set, state: dict
) -> bool:
    """Post one interruption notice. True if it reached a channel."""
    session_id = str(state.get("session_id") or "")
    channel_id = state.get("channel_id") or ""
    if not session_id or not channel_id:
        return False

    channel = bot.get_channel(int(channel_id))
    if channel is None:
        channel = await bot.fetch_channel(int(channel_id))
    if channel is None:
        return False

    # EX-015, in the one shape. "Session 14" when the start recorded its
    # number; a state written by an older bot has only the title.
    number = state.get("session_number")
    label = faces.recording_label(
        number if isinstance(number, int) else None,
        state.get("session_title") or None,
    )

    # D96: none of these promises a summary "when it is ready" — it reaches
    # the channel only once a GM has approved it.
    take_id = state.get("take_id")
    if isinstance(take_id, str) and take_id:
        outcome = _take_outcome(base, raw_sessions, session_id, take_id)
    elif handed_off_dirs(base, session_id):
        # A state from before takes had ids can only be judged by session.
        outcome = "sent"
    else:
        outcome = "kept" if session_id in raw_sessions else "nothing"

    if outcome == "sent":
        embed = faces.recovered(label)
    elif outcome == "kept":
        embed = faces.recovered_not_sent(label)
    elif outcome == "refused":
        embed = faces.not_sent_again(label, session_url(bot, session_id) or None)
    else:
        embed = faces.nothing_to_recover(label)

    await channel.send(embed=embed)
    log.info(
        "Announced the interrupted recording of session %s in channel %s.",
        session_id,
        channel_id,
    )
    return True


def _take_outcome(base: Path, raw_keys: set, session_id: str, take_id: str) -> str:
    """What became of one interrupted take: sent, kept, refused or nothing.

    Judged by the take rather than the session (#1613): an earlier take the
    backend has says nothing about the one the restart cut short.
    """
    own = _own_take_dir(base, session_id, take_id, [])
    if own is not None and (own / HANDOFF_MARKER).exists():
        return "sent"
    if f"{session_id}_{take_id}" in raw_keys:
        return "kept"
    if own is None or not has_captured_audio(own):
        return "nothing"
    manifest = read_recording_manifest(own) or {}
    if manifest.get("retry") is False and not _conversion_unfinished(manifest):
        # The session already has a transcript, and replacing it is a GM's call.
        return "refused"
    return "kept"


def clear_abandoned_tests(audio_temp_dir: str) -> int:
    """Delete Test the bot audio that no backend has taken (D124, D150).

    Runs once at startup, from the audio sweep, before this process can have
    started a test of its own. A test directory without the handoff marker is
    therefore from a process that died mid-test, and a test's audio is never
    kept: unlike a session's, it is not recovered, retried or held for anyone.
    The backend's sweep marks that test failed. A marked directory is the
    backend's, which deletes it the moment it is transcribed.

    Returns the number of directories removed. Never raises.
    """
    base = Path(audio_temp_dir) / TESTS_DIRNAME
    if not base.is_dir():
        return 0
    removed = 0
    for d in sorted(base.iterdir()):
        try:
            if not d.is_dir():
                continue
            if (d / HANDOFF_MARKER).exists():
                continue
            shutil.rmtree(d, ignore_errors=True)
            removed += 1
        except OSError as exc:
            log.warning("Could not clear abandoned test audio %s: %s", d.name, exc)
    if removed:
        log.info("Deleted the audio of %d test(s) a previous run never handed over.", removed)
    return removed


def handed_off_dirs(base: Path, session_id: str) -> list[Path]:
    """Session directories for *session_id* the backend has acknowledged.

    Takes are suffixed (``{session_id}-take2``) when a session is recorded
    twice (#397), so the bare name is not the only place to look.
    """
    return [d for d in take_dirs(base, session_id) if (d / HANDOFF_MARKER).exists()]


def _resolve_speaker_name(bot, guild_id: str, user_id_str: str) -> str:
    """Guild nickname if we can get it, global name next, placeholder last.

    Same order as the normal stop path and for the same reason: the nickname is
    what people are called at that table, and a player who set theirs to their
    character name loses that identity to the global name (#344).
    """
    # Each step is guarded separately so a failure in one does not skip the
    # next. Folding them into a single try means an unparseable guild id costs
    # the *global* name too, and the transcript falls all the way to
    # "Unknown speaker" for someone Discord could have named perfectly well.
    #
    # Broad excepts on purpose throughout: a name that cannot be resolved is a
    # cosmetic loss, and the placeholder is what the normal path already falls
    # back to. Failing the recovery over one would trade the recording for it.
    try:
        uid = int(user_id_str)
    except (TypeError, ValueError):
        return unknown_speaker_label(user_id_str)

    try:
        guild = bot.get_guild(int(guild_id)) if guild_id else None
        member = guild.get_member(uid) if guild else None
        if member is not None:
            return member.display_name
    except Exception:
        pass

    try:
        discord_user = bot.get_user(uid)
        if discord_user is not None:
            return discord_user.display_name
    except Exception:
        pass

    return unknown_speaker_label(user_id_str)


def _drop_raw_tracks(tracks: list[Path]) -> None:
    """Release raw capture tracks whose audio is safely elsewhere.

    Every caller must be able to answer "where is the other copy?" first — the
    handoff has been acked, or the directory was already the backend's.
    """
    for raw_track in tracks:
        raw_track.unlink(missing_ok=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(RecordingCog(bot))
