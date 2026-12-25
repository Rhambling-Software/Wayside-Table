"""The recorded tracks themselves: how long they are, and whether anybody spoke.

Part of what was one file, ``audio_service.py`` (#1669).
"""

import array
from dataclasses import dataclass
import logging
from pathlib import Path
import wave


log = logging.getLogger(__name__)


#: What reading a WAV raises when the file is missing, damaged or cut short. An
#: empty file is an ``EOFError``, not a ``wave.Error`` (#1605).
UNREADABLE_WAV = (OSError, wave.Error, EOFError)

# Peak 16-bit sample below which a track is treated as containing no speech
# (#348). Roughly -60 dBFS: comfortably under any real utterance, comfortably
# over the dither and comfort noise a silent Discord client emits.
_SILENT_TRACK_PEAK = 32


# ── Transcription ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Track:
    """One speaker's audio file and the identity that owns it.

    ``owner_id`` is the Discord user id the bot named the file after, and
    ``label`` is what ``speaker_service`` resolved it to — already unique within
    the session.

    Ownership is authoritative. The transcription server's echoed speaker string
    is advisory at most: it used to take *precedence* over the known owner, so a
    server running diarization, or normalising to something like ``SPEAKER_00``,
    could silently relabel an entire track and break character mapping with it
    (#342).
    """

    path: Path
    label: str
    owner_id: str


def _wav_duration_seconds(wav_path: Path) -> float:
    """Return the duration of a PCM WAV file in seconds (no ffmpeg needed)."""
    with wave.open(str(wav_path), "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate()
    if rate <= 0:
        return 0.0
    return frames / float(rate)


def total_track_seconds(tracks: list["Track"]) -> float:
    """Total audio across every track, in seconds (#357).

    The quantity a managed ASR provider bills and a local one spends GPU time
    on, which is **not** the length of the session: five players recorded for
    three hours is fifteen track-hours, because each speaker is a separate file
    and each file is transcribed on its own (#342).

    Needed because the VAD path already returns before/after seconds and the
    untrimmed path returns ``(segments, None, None)`` — so without this, the
    deployments that do not run VAD would be the ones with no audio figure at
    all. Reads WAV headers, not audio: a few bytes per track.

    A track whose header cannot be read contributes 0 rather than raising. This
    is telemetry being gathered beside a completed transcription; failing the
    session over it would be the wrong trade.
    """
    total = 0.0
    for track in tracks:
        try:
            total += _wav_duration_seconds(track.path)
        except Exception as exc:  # noqa: BLE001 — telemetry must not fail a run
            log.warning(
                "Could not read the duration of %s for usage telemetry: %s",
                track.label,
                exc,
            )
    return total


def drop_silent_tracks(tracks: list[Track]) -> tuple[list[Track], list[Track]]:
    """Split *tracks* into those worth transcribing and those that are silent.

    The bot already declines to upload a track with no speech (#348), but it
    cannot be the only line of defence: a track can also reach here from an
    older recording, a hand-placed directory, or a bot running a version behind
    the backend.

    It matters because of what silence does downstream. Whisper hallucinates
    repeated phantom text on silence — it is one of its best-documented failure
    modes — and attribution here is per track, so those invented lines would be
    published under the name of whoever owned the file. Someone who sat quietly
    through a session would be credited with things they never said.

    Detection scans for the first audible sample rather than decoding: a track
    that never rises above the floor *anywhere* contains nothing a transcriber
    could find, and finding that out is far cheaper than sending 77 minutes of
    nothing to a GPU.

    The scan is exhaustive, not sampled (#425). Sampling made the guard weaker
    the longer the session ran, and a guard against losing a quiet player that
    loses quiet players is worse than no guard at all.
    """
    speaking: list[Track] = []
    silent: list[Track] = []
    for track in tracks:
        try:
            audible = has_audible_speech(track.path, _SILENT_TRACK_PEAK)
        except EOFError:
            # The file ends inside its own header, so it holds no audio. One
            # such track must not stop everyone else's from being transcribed.
            log.warning("The file for %r is empty; leaving it out", track.label)
            silent.append(track)
            continue
        except UNREADABLE_WAV as exc:
            # Unreadable is not the same as silent — let transcription decide,
            # rather than quietly dropping a speaker over a stat() failure.
            log.warning(
                "Could not measure %r for silence; keeping it: %s", track.label, exc
            )
            speaking.append(track)
            continue
        (speaking if audible else silent).append(track)
    return speaking, silent


def merge_uncaptured_members(
    presence_ids: list[str] | None, silent_tracks: list[Track] | None
) -> list[str]:
    """Add the owners of backend-dropped tracks to the uncaptured list (#425).

    Dropping a silent track and telling nobody is half a guard. The bot already
    reports the people *it* declined to upload, and the GM sees them as attendance
    source ``in_channel_silent`` — but a track dropped here reached the same state
    by a different route and said nothing beyond a log line. The person vanished
    from the transcript, the summary was written without them, and the pipeline
    reported success.

    That route is not hypothetical: :func:`drop_silent_tracks` exists precisely
    for recordings the current bot did not produce — an older session, a
    hand-placed directory, a bot one version behind — which are exactly the cases
    where the bot's own report is absent.

    Merged rather than assigned, mirroring the bot's own merge: the two paths can
    each find someone the other did not, and the snapshot taken at stop already
    holds members who produced no packets at all.

    Returns a sorted list so the stored value does not depend on set ordering.
    """
    ids = set(presence_ids or [])
    ids |= {track.owner_id for track in (silent_tracks or []) if track.owner_id}
    return sorted(ids)


def narrow_speakers_to_captured(
    speakers: dict[str, str], silent_tracks: list[Track] | None
) -> dict[str, str]:
    """Drop the owners of silent tracks from *speakers* (#432).

    The necessary other half of :func:`merge_uncaptured_members`, and the reason
    that function did nothing for a release. ``speakers`` is built from every
    discovered WAV, before the silent ones are dropped, and it describes
    *captured speakers* — which a dropped owner is no longer.

    Both values are handed to ``generate_attendance_proposals``, which assigns
    ``spoke`` to every id in ``speakers`` first and then assigns
    ``in_channel_silent`` only to uncaptured ids **not already proposed**. So
    leaving a dropped owner in ``speakers`` meant ``spoke`` always won, and the
    person who never made a sound was reported to the GM as having spoken — the
    precise opposite of what #425 set out to fix.

    #425 tested ``merge_uncaptured_members`` on its own, where it is correct.
    The defect lived only in the pairing, so nothing saw it. Keep these two
    functions adjacent, and change them together.
    """
    dropped = {track.owner_id for track in (silent_tracks or []) if track.owner_id}
    if not dropped:
        return speakers
    return {owner: name for owner, name in speakers.items() if owner not in dropped}


# Frames read per iteration when scanning for speech. One second at 16 kHz —
# large enough that the loop overhead is irrelevant, small enough that a track
# whose speaker talks early stops almost immediately.
_SCAN_CHUNK_FRAMES = 16_000


def has_audible_speech(path: Path, threshold: int = 0) -> bool:
    """Does *path* contain any sample at or above *threshold*?

    Reads the file sequentially and **stops at the first sample loud enough**,
    rather than probing a fixed number of positions (#425). Sampling was the
    original approach and it silently degraded with file length: reads were
    capped at one second while their spacing scaled with the file, so a
    77-minute session got 32 seconds inspected out of 4,639 — 0.69% — with
    145-second gaps. It could only guarantee finding a speaker whose audio
    contained one contiguous block longer than that gap.

    That is exactly the wrong guarantee. A quiet player does not speak in one
    long block; they say a few words every several minutes, so their speech
    fell between the probes and their whole track was dropped before
    transcription, with the pipeline reporting success. Sol_Invictus spoke 163
    seconds of a 4,639-second session.

    Scanning is also *faster* in the case that matters. Anyone who speaks at
    all ends the loop as soon as they do; only a genuinely silent track is read
    to the end, and being certain about that one is the entire point.
    """
    with wave.open(str(path), "rb") as wf:
        if not wf.getnframes() or wf.getsampwidth() != 2:
            return False
        channels = wf.getnchannels()
        while True:
            chunk = wf.readframes(_SCAN_CHUNK_FRAMES)
            if not chunk:
                return False
            if audioop_max(chunk, 2 * channels) >= threshold:
                return True


def audioop_max(fragment: bytes, _width: int) -> int:
    """Largest absolute 16-bit sample in *fragment*.

    Hand-rolled because ``audioop`` was removed in Python 3.13 and this is the
    only thing the codebase wanted from it.
    """
    peak = 0
    for value in array.array("h", fragment[: len(fragment) - (len(fragment) % 2)]):
        magnitude = -value if value < 0 else value
        if magnitude > peak:
            peak = magnitude
    return peak


def _last_loud_frame(fragment: bytes, channels: int, threshold: int) -> int | None:
    """Index of the last frame in *fragment* at or above *threshold*, or None."""
    samples = array.array("h", fragment[: len(fragment) - (len(fragment) % 2)])
    for i in range(len(samples) - 1, -1, -1):
        value = samples[i]
        if (-value if value < 0 else value) >= threshold:
            return i // max(1, channels)
    return None


def last_audible_second(path: Path, threshold: int = 0) -> float | None:
    """When *path* last contains a sample at or above *threshold*.

    The mirror image of :func:`has_audible_speech`, and scanned from the end for
    the same reason that one scans from the start: the answer is usually found
    immediately. A track whose speaker was still talking near the end resolves
    on the first chunk read; only a track with a long silent tail is walked back
    through, and walking back through silence is exactly the measurement being
    asked for.

    Returns ``None`` for a track that is audible nowhere, or one this cannot
    read — callers must treat that as "unknown", never as zero.
    """
    with wave.open(str(path), "rb") as wf:
        frames = wf.getnframes()
        if not frames or wf.getsampwidth() != 2:
            return None
        rate = wf.getframerate() or 0
        if rate <= 0:
            return None
        channels = wf.getnchannels() or 1

        pos = frames
        while pos > 0:
            start = max(0, pos - _SCAN_CHUNK_FRAMES)
            wf.setpos(start)
            chunk = wf.readframes(pos - start)
            if not chunk:
                return None
            offset = _last_loud_frame(chunk, channels, threshold)
            if offset is not None:
                return (start + offset + 1) / rate
            pos = start
    return None


def audible_extent_seconds(tracks: list[Track], threshold: int = 0) -> float | None:
    """How far into the session any track still had something to transcribe.

    The latest audible moment across *tracks*. ``None`` when no track could be
    measured, which callers must treat as unknown rather than assuming silence.
    """
    latest: float | None = None
    for track in tracks:
        try:
            end = last_audible_second(track.path, threshold)
        except UNREADABLE_WAV as exc:
            log.warning(
                "Could not measure the audible extent of %r: %s", track.label, exc
            )
            continue
        if end is not None and (latest is None or end > latest):
            latest = end
    return latest
