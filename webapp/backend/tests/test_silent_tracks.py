"""Silent tracks never reach transcription (#348).

A misattribution vector created by fixing the previous one. Since #320, capture
fills gaps with silence so every track spans the whole session — which means a
player who joins voice and never says a word now produces a *full-length,
entirely silent* file rather than no file at all.

Whisper hallucinates repeated phantom text on silence; it is one of its
best-documented failure modes. Attribution here is per track, so those invented
lines would be published under that person's name. Someone who sat quietly
through a session would be credited with things they never said.
"""

import struct
import wave

from app.services.audio_service import Track, drop_silent_tracks


def _wav(path, *, peak=0, seconds=2.0, rate=16000):
    """A mono 16 kHz WAV whose loudest sample is *peak*."""
    frames = int(seconds * rate)
    samples = bytearray()
    for i in range(frames):
        # Put the signal in the middle of the file, not the start: every real
        # track opens with silence unless its owner spoke first.
        value = peak if (frames // 3) <= i < (2 * frames // 3) else 0
        samples += struct.pack("<h", value)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(samples))
    return path


def _track(path, label):
    return Track(path=path, label=label, owner_id=label)


# ── The failure this prevents ────────────────────────────────────────────────


def test_a_digitally_silent_track_is_dropped(tmp_path):
    silent = _track(_wav(tmp_path / "quiet.wav", peak=0), "Sat Quietly")

    speaking, dropped = drop_silent_tracks([silent])

    assert speaking == []
    assert [t.label for t in dropped] == ["Sat Quietly"]


def test_comfort_noise_is_not_mistaken_for_speech(tmp_path):
    """A DTX client emits a trickle of very quiet frames while nobody talks.

    Treating that as speech would put a full-length silent track in front of
    Whisper — the exact thing this guard exists to stop.
    """
    noise = _track(_wav(tmp_path / "dtx.wav", peak=8), "Idle Client")

    speaking, dropped = drop_silent_tracks([noise])

    assert speaking == []
    assert len(dropped) == 1


def test_a_track_with_real_speech_is_kept(tmp_path):
    loud = _track(_wav(tmp_path / "talker.wav", peak=12000), "Talker")

    speaking, dropped = drop_silent_tracks([loud])

    assert [t.label for t in speaking] == ["Talker"]
    assert dropped == []


def test_one_brief_utterance_is_enough_to_keep_a_track(tmp_path):
    """The quiet-player case, which must not be mistaken for the silent one.

    Sol_Invictus in the 2026-08-26 session spoke for 163 seconds out of 4639 —
    3.5% of the recording. A guard that dropped them would silently delete a
    real participant from the transcript.
    """
    path = tmp_path / "brief.wav"
    frames = 16000 * 60  # a minute of silence...
    samples = bytearray(struct.pack("<h", 0) * frames)
    # ...with a half-second of speech buried in the middle of it.
    for i in range(frames // 2, frames // 2 + 8000):
        struct.pack_into("<h", samples, i * 2, 9000)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(bytes(samples))

    speaking, dropped = drop_silent_tracks([_track(path, "Sol_Invictus")])

    assert [t.label for t in speaking] == ["Sol_Invictus"]
    assert dropped == []


# ── Behaviour around the edges ───────────────────────────────────────────────


def test_the_silent_and_the_speaking_are_separated_not_reordered(tmp_path):
    tracks = [
        _track(_wav(tmp_path / "a.wav", peak=9000), "A"),
        _track(_wav(tmp_path / "b.wav", peak=0), "B"),
        _track(_wav(tmp_path / "c.wav", peak=9000), "C"),
    ]

    speaking, dropped = drop_silent_tracks(tracks)

    assert [t.label for t in speaking] == ["A", "C"]
    assert [t.label for t in dropped] == ["B"]


def test_an_unreadable_track_is_kept_rather_than_dropped(tmp_path):
    """Unreadable is not the same as silent.

    Dropping a speaker because a stat() failed would delete them from the
    session over an IO error. Let transcription be the thing that fails.
    """
    broken = tmp_path / "broken.wav"
    broken.write_bytes(b"this is not a wav file")

    speaking, dropped = drop_silent_tracks([_track(broken, "Unreadable")])

    assert [t.label for t in speaking] == ["Unreadable"]
    assert dropped == []


def test_no_tracks_is_not_an_error(tmp_path):
    assert drop_silent_tracks([]) == ([], [])
