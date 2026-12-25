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

import array
import wave
from pathlib import Path

import pytest

from app.services import recorded_tracks, transcript_assembly
from app.services.recorded_tracks import Track
from app.services.transcript_assembly import (
    DURATION_GUARD_MIN_SECONDS,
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
        transcript_assembly,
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
#
# The denominator here is the *audible* extent of the tracks, not the wall
# clock (#431), so these need real audio rather than a stubbed duration.

_RATE = 20  # a coarse frame rate keeps multi-hour fixtures small


def _write_track(path: Path, *, total_seconds: float, audible_until: float) -> Track:
    """A mono track of *total_seconds* carrying speech only up to *audible_until*."""
    loud_frames = int(audible_until * _RATE)
    silent_frames = int(total_seconds * _RATE) - loud_frames
    speech = array.array("h", [6000, -6000] * ((loud_frames + 1) // 2))[:loud_frames]
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(_RATE)
        w.writeframes(speech.tobytes() + bytes(silent_frames * 2))
    return Track(path=path, label=path.stem, owner_id=path.stem)


def test_transcript_spanning_the_session_passes(tmp_path):
    track = _write_track(tmp_path / "a.wav", total_seconds=3600, audible_until=3600)
    segments = [{"start": 0.0, "end": 10.0}, {"start": 3000.0, "end": 3550.0}]
    check_transcript_covers_session(segments, 3600, [track])


def test_transcript_ending_early_is_rejected(tmp_path):
    # Tracks audible right to the end, but the timeline stops at ~30%: this is
    # the real failure — transcription returned only part of what was sent.
    track = _write_track(tmp_path / "a.wav", total_seconds=10800, audible_until=10800)
    segments = [{"start": 0.0, "end": 3287.0}]

    with pytest.raises(RuntimeError) as exc:
        check_transcript_covers_session(segments, 3 * 3600, [track])

    assert "only part of what was sent" in str(exc.value)


def test_a_long_silent_tail_does_not_destroy_a_good_transcript(tmp_path):
    """#431: two hours of play, fifty minutes of forgotten recording after it.

    Nothing stops a recording when the channel empties, and every track is
    tail-padded to the wall clock — so measuring the transcript against the
    clock failed a session that was complete and correctly attributed, after
    the GPU work had already been paid for, identically on every retry.

    Run this against the pre-#431 guard and it raises.
    """
    tracks = [
        _write_track(tmp_path / "gm.wav", total_seconds=7200, audible_until=3000),
        _write_track(tmp_path / "p1.wav", total_seconds=7200, audible_until=2860),
    ]
    segments = [{"start": 0.0, "end": 12.0}, {"start": 2900.0, "end": 2950.0}]

    check_transcript_covers_session(segments, 7200, tracks)


def test_a_silent_tail_does_not_hide_a_genuinely_truncated_transcript(tmp_path):
    """The tail is generous, not blind: coverage is still judged against audio.

    Same silent tail as above, but the transcript stops a long way short of the
    speech that *is* there. Widening the guard must not turn it off.
    """
    tracks = [
        _write_track(tmp_path / "gm.wav", total_seconds=7200, audible_until=3000),
    ]
    segments = [{"start": 0.0, "end": 900.0}]

    with pytest.raises(RuntimeError) as exc:
        check_transcript_covers_session(segments, 7200, tracks)

    assert "3000s" in str(exc.value)


def test_unmeasurable_tracks_skip_the_check_rather_than_guessing(tmp_path):
    """Silent everywhere means unknown, and unknown must not fall back to the clock."""
    track = _write_track(tmp_path / "a.wav", total_seconds=7200, audible_until=0)
    check_transcript_covers_session([{"start": 0.0, "end": 5.0}], 7200, [track])


def test_empty_segments_do_not_trip_the_transcript_guard(tmp_path):
    # An empty transcript raises its own, clearer error further down the path.
    track = _write_track(tmp_path / "a.wav", total_seconds=3600, audible_until=3600)
    check_transcript_covers_session([], 3600, [track])


def test_transcript_guard_is_skipped_for_short_recordings(tmp_path):
    track = _write_track(tmp_path / "a.wav", total_seconds=700, audible_until=700)
    check_transcript_covers_session(
        [{"start": 0.0, "end": 1.0}], DURATION_GUARD_MIN_SECONDS, [track]
    )


# ── last_audible_second ───────────────────────────────────────────────────────


def test_last_audible_second_finds_the_end_of_speech(tmp_path):
    track = _write_track(tmp_path / "a.wav", total_seconds=1200, audible_until=400)
    found = recorded_tracks.last_audible_second(tmp_path / "a.wav", 32)
    assert found == pytest.approx(400, abs=1.0)
    assert track.path.exists()


def test_last_audible_second_is_none_for_a_silent_track(tmp_path):
    _write_track(tmp_path / "a.wav", total_seconds=1200, audible_until=0)
    assert recorded_tracks.last_audible_second(tmp_path / "a.wav", 32) is None


def test_audible_extent_takes_the_latest_speaker(tmp_path):
    tracks = [
        _write_track(tmp_path / "a.wav", total_seconds=1200, audible_until=300),
        _write_track(tmp_path / "b.wav", total_seconds=1200, audible_until=815),
        _write_track(tmp_path / "c.wav", total_seconds=1200, audible_until=0),
    ]
    extent = recorded_tracks.audible_extent_seconds(tracks, 32)
    assert extent == pytest.approx(815, abs=1.0)


def test_quiet_speech_below_the_drop_threshold_is_not_counted_as_audible(tmp_path):
    """The extent uses the same threshold as drop_silent_tracks, deliberately.

    A track nothing would transcribe must not extend the window a transcript is
    expected to cover.
    """
    path = tmp_path / "a.wav"
    faint = array.array("h", [8, -8] * 4000)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(_RATE)
        w.writeframes(faint.tobytes())
    assert recorded_tracks.last_audible_second(path, 32) is None
