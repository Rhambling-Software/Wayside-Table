"""A reprocess is guarded the same as a first pass (#421).

Both retry endpoints used to queue `process_audio` with a duration of 0. The
stated reason was that an admin re-running an already-suspect recording should
not be blocked — but 0 does not mean "proceed anyway", it means *both* duration
invariants return immediately:

  * check_tracks_cover_session  — every per-speaker track spans the session
  * check_transcript_covers_session — the merged timeline covers most of it

Those are the guards that exist to catch #320, where per-speaker tracks ran on
their own compressed clocks and produced a scrambled, misattributed transcript
that read fine to a human. A retry is when you want them most: something has
already gone wrong with this recording.

The duration was never really unknown. Every track spans the whole session by
construction since #320, so the longest track is the session.
"""

import struct
import wave

import pytest

from app.services.recorded_tracks import Track
from app.services.transcript_assembly import (
    DURATION_GUARD_MIN_SECONDS,
    check_tracks_cover_session,
    derive_session_duration,
)


def _write_wav(path, seconds, rate=16000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<h", 0) * int(seconds * rate))
    return path


# ── Deriving the duration ────────────────────────────────────────────────────


def test_the_session_is_as_long_as_its_longest_track(tmp_path):
    _write_wav(tmp_path / "111.wav", 1200)
    _write_wav(tmp_path / "222.wav", 1200)

    assert derive_session_duration(tmp_path) == 1200


def test_a_short_track_does_not_shrink_the_session(tmp_path):
    """The broken case must not define the session length.

    If a mis-clocked track set the duration, the guard would compare each track
    against the shortest one and never fire — the check would validate itself
    into always passing, which is worse than not running.
    """
    _write_wav(tmp_path / "111.wav", 1200)
    _write_wav(tmp_path / "222.wav", 90)  # the #320 signature

    assert derive_session_duration(tmp_path) == 1200


def test_an_empty_directory_yields_zero(tmp_path):
    assert derive_session_duration(tmp_path) == 0


def test_an_unreadable_track_is_skipped_not_fatal(tmp_path):
    # Sizing a session must never be the thing that fails a reprocess.
    _write_wav(tmp_path / "111.wav", 1200)
    (tmp_path / "222.wav").write_bytes(b"not a wav file at all")

    assert derive_session_duration(tmp_path) == 1200


def test_non_wav_files_in_the_session_directory_are_ignored(tmp_path):
    _write_wav(tmp_path / "111.wav", 1200)
    (tmp_path / "speakers.json").write_text('{"111": "Kira"}')
    (tmp_path / "presence.json").write_text("[]")

    assert derive_session_duration(tmp_path) == 1200


# ── The guard the derived duration re-arms ───────────────────────────────────


def test_a_mis_clocked_track_is_caught_once_the_duration_is_real(tmp_path):
    """The whole point of #421.

    With the derived duration this raises; with the old hardcoded 0 it returned
    silently and rebuilt the same scrambled transcript.
    """
    good = _write_wav(tmp_path / "111.wav", 4639)
    short = _write_wav(tmp_path / "222.wav", 400)
    tracks = [
        Track(path=good, label="DesertCreosote", owner_id="111"),
        Track(path=short, label="Sol_Invictus", owner_id="222"),
    ]

    duration = derive_session_duration(tmp_path)

    with pytest.raises(RuntimeError, match="Sol_Invictus"):
        check_tracks_cover_session(tracks, duration)


def test_a_healthy_recording_still_passes(tmp_path):
    # The shape of tonight's recovered session: every track identical in length.
    paths = [_write_wav(tmp_path / f"{i}.wav", 4639) for i in range(1, 4)]
    tracks = [
        Track(path=p, label=f"S{i}", owner_id=str(i)) for i, p in enumerate(paths, 1)
    ]

    check_tracks_cover_session(tracks, derive_session_duration(tmp_path))


def test_a_short_session_is_still_exempt(tmp_path):
    """Below the floor, timing noise dominates and the guard is meaningless."""
    short = _write_wav(tmp_path / "111.wav", 30)
    tracks = [Track(path=short, label="Kira", owner_id="111")]

    duration = derive_session_duration(tmp_path)
    assert duration < DURATION_GUARD_MIN_SECONDS

    # Must not raise.
    check_tracks_cover_session(tracks, duration)
