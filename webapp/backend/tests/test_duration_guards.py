"""Tests for the session-duration invariants guarding process_audio (#324).

These are the checks that would have caught #320 on its first occurrence. The
capture bug produced per-speaker tracks far shorter than the recorded session,
and nothing anywhere compared them against the duration the pipeline was
already being handed.

Note what is deliberately *not* tested as a signal: timestamp monotonicity.
``merge_attributed_transcript`` sorts by start time, so its output is
non-decreasing for any input whatsoever — that check validates the ``sorted()``
call, not the data. The detectable signal was always magnitude.
"""

import wave
from pathlib import Path

import pytest

from app.services import audio_service
from app.services.audio_service import (
    DURATION_GUARD_MIN_SECONDS,
    Track,
    check_tracks_cover_session,
    check_transcript_covers_session,
)


@pytest.fixture
def track_durations(monkeypatch):
    """Stub the WAV duration probe, keyed by filename.

    Real multi-hour 16 kHz WAVs would be hundreds of megabytes; the wiring
    against a genuine file is covered separately below.
    """
    durations: dict[str, float] = {}
    monkeypatch.setattr(
        audio_service,
        "_wav_duration_seconds",
        lambda p: durations[Path(p).name],
    )
    return durations


def _tracks(*names: str) -> list[Track]:
    return [
        Track(path=Path(f"{n.lower()}.wav"), label=n, owner_id=f"owner-{n.lower()}")
        for n in names
    ]


# ── check_tracks_cover_session ────────────────────────────────────────────────


def test_tracks_spanning_the_session_pass(track_durations):
    track_durations.update({"alice.wav": 3600.0, "bob.wav": 3598.0})
    check_tracks_cover_session(_tracks("Alice", "Bob"), 3600)


def test_short_track_is_rejected_and_names_the_speaker(track_durations):
    track_durations.update({"alice.wav": 3600.0, "bob.wav": 900.0})

    with pytest.raises(RuntimeError) as exc:
        check_tracks_cover_session(_tracks("Alice", "Bob"), 3600)

    message = str(exc.value)
    assert "Bob" in message, "the operator needs to know which track was short"
    assert "25%" in message


def test_the_production_incident_would_have_been_caught(track_durations):
    """Session 56cc4dee: ~3 h recorded, real track lengths 607-3287 s."""
    track_durations.update({"desertcreosote.wav": 3287.0, "clio.wav": 607.0})

    with pytest.raises(RuntimeError):
        check_tracks_cover_session(_tracks("DesertCreosote", "Clio"), 3 * 3600)


def test_track_just_inside_tolerance_passes(track_durations):
    # 90% is the bar; a track a little under full length is normal.
    track_durations.update({"alice.wav": 3600.0 * 0.95})
    check_tracks_cover_session(_tracks("Alice"), 3600)


def test_guard_is_skipped_for_short_recordings(track_durations):
    # Below the threshold, timing noise dominates and the check is meaningless.
    track_durations.update({"alice.wav": 1.0})
    check_tracks_cover_session(_tracks("Alice"), DURATION_GUARD_MIN_SECONDS)


def test_guard_is_skipped_when_duration_is_unknown(track_durations):
    # The manual reprocess endpoints pass 0. Re-running an already-suspect
    # recording is deliberately allowed as an explicit admin action.
    track_durations.update({"alice.wav": 1.0})
    check_tracks_cover_session(_tracks("Alice"), 0)


def test_guard_reads_a_real_wav_file(tmp_path):
    """Exercise the actual duration probe, not just the stub."""
    path = tmp_path / "alice.wav"
    # A low frame rate keeps the file small while still describing a long track.
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(100)
        w.writeframes(bytes(70_000 * 2))  # 70_000 frames @ 100 Hz = 700 s

    track = Track(path=path, label="Alice", owner_id="111")
    check_tracks_cover_session([track], 700)

    with pytest.raises(RuntimeError):
        check_tracks_cover_session([track], 3600)


# ── check_transcript_covers_session ───────────────────────────────────────────


def test_transcript_spanning_the_session_passes():
    segments = [{"start": 0.0, "end": 10.0}, {"start": 3000.0, "end": 3550.0}]
    check_transcript_covers_session(segments, 3600)


def test_transcript_ending_early_is_rejected():
    # The compressed-clock signature: ~55 min of timeline for a 3 h session.
    segments = [{"start": 0.0, "end": 3287.0}]

    with pytest.raises(RuntimeError) as exc:
        check_transcript_covers_session(segments, 3 * 3600)

    assert "shared session clock" in str(exc.value)


def test_empty_segments_do_not_trip_the_transcript_guard():
    # An empty transcript raises its own, clearer error further down the path.
    check_transcript_covers_session([], 3600)


def test_transcript_guard_is_skipped_for_short_recordings():
    check_transcript_covers_session(
        [{"start": 0.0, "end": 1.0}], DURATION_GUARD_MIN_SECONDS
    )
