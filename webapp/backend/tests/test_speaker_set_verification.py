"""Every speaker we send must come back (#343).

The transcription server can skip a track it cannot read and still answer 200
with everyone else's speech. Nothing downstream notices: empty segments are
filtered silently, and the merged transcript looks complete because it *is*
complete for everyone who is in it.

From a GM's side that reads as misattribution rather than absence. The missing
player's actions survive only in other people's reactions to them, so the
summary credits whoever reacted — which is the complaint that started this
milestone.

The tension this has to hold: #348 means every track reaching transcription has
real speech, but a player who only ever says "yeah" can still legitimately come
back empty. Failing a whole session over them would be the quiet-player mistake
in a new place.
"""

from pathlib import Path

import pytest

from app.services.recorded_tracks import Track
from app.services.transcript_assembly import (
    SPEAKER_MISSING_MIN_SPEECH_SECONDS,
    check_every_speaker_was_transcribed,
)


def _track(owner, label=None):
    return Track(
        path=Path(f"/tmp/{owner}.wav"), label=label or f"S{owner}", owner_id=owner
    )


def _seg(owner, text="words"):
    return {
        "start": 1.0,
        "end": 2.0,
        "text": text,
        "speaker": f"S{owner}",
        "track_owner_id": owner,
    }


# ── The failure this exists for ──────────────────────────────────────────────


def test_a_skipped_speaker_fails_the_session(caplog):
    tracks = [_track("111", "Kira"), _track("222", "Bryn")]
    segments = [_seg("111")]  # the server silently dropped Bryn's track

    with pytest.raises(RuntimeError, match="Bryn"):
        check_every_speaker_was_transcribed(
            tracks, segments, {"111": 600.0, "222": 600.0}
        )


def test_the_error_names_who_is_missing_and_how_much_they_said():
    """A GM has to know which player to go and check."""
    tracks = [_track("111", "Kira"), _track("222", "Bryn"), _track("333", "Tam")]
    segments = [_seg("111")]

    with pytest.raises(RuntimeError) as excinfo:
        check_every_speaker_was_transcribed(
            tracks, segments, {"111": 600.0, "222": 400.0, "333": 300.0}
        )

    message = str(excinfo.value)
    assert "Bryn" in message and "Tam" in message
    assert "400s" in message
    assert "2 speaker(s)" in message


def test_the_non_vad_path_treats_any_absence_as_a_failure():
    """Without speech durations there is nothing to excuse an absence.

    On that path the whole track was sent, and #348 already removed the silent
    ones, so a speaker who produced nothing was skipped.
    """
    tracks = [_track("111"), _track("222")]

    with pytest.raises(RuntimeError, match="S222"):
        check_every_speaker_was_transcribed(tracks, [_seg("111")])


# ── The quiet player must not fail the session ───────────────────────────────


def test_a_barely_speaking_player_is_warned_about_not_failed(caplog):
    """The tension in this check, in one test.

    Three seconds of "yeah" can legitimately transcribe to nothing. Their words
    are genuinely missing and that is worth saying — but it is not evidence the
    server dropped a track, and a session must not fail over it.
    """
    tracks = [_track("111", "Kira"), _track("222", "Sol_Invictus")]
    segments = [_seg("111")]

    with caplog.at_level("WARNING"):
        check_every_speaker_was_transcribed(
            tracks, segments, {"111": 600.0, "222": 3.0}
        )

    assert "Sol_Invictus" in "\n".join(caplog.messages)


def test_the_threshold_is_where_the_two_cases_divide():
    tracks = [_track("111", "Kira"), _track("222", "Quiet")]
    segments = [_seg("111")]
    below = SPEAKER_MISSING_MIN_SPEECH_SECONDS - 1
    at = SPEAKER_MISSING_MIN_SPEECH_SECONDS

    # Below: a warning, session proceeds.
    check_every_speaker_was_transcribed(tracks, segments, {"111": 600.0, "222": below})

    # At and above: a speaker with this much to say produced nothing — skipped.
    with pytest.raises(RuntimeError):
        check_every_speaker_was_transcribed(tracks, segments, {"111": 600.0, "222": at})


# ── Normal runs are untouched ────────────────────────────────────────────────


def test_a_complete_response_passes():
    tracks = [_track("111"), _track("222"), _track("333")]
    segments = [_seg("111"), _seg("222"), _seg("333"), _seg("111")]

    check_every_speaker_was_transcribed(tracks, segments, {})


def test_no_tracks_is_not_an_error():
    check_every_speaker_was_transcribed([], [], {})


def test_a_speaker_with_one_segment_counts_as_present():
    # Presence, not volume, is what this check is about — the thin-but-present
    # case belongs to the coverage guards, not here.
    tracks = [_track("111"), _track("222")]

    check_every_speaker_was_transcribed(
        tracks, [_seg("111"), _seg("222")], {"111": 600.0, "222": 600.0}
    )
