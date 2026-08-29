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


# ── Detection must not weaken as the session gets longer (#425) ──────────────


def _scattered_speech_wav(path, *, seconds, utterances, utterance_seconds, peak=9000):
    """A full-length track whose speech is spread thinly across the session.

    The realistic shape of a quiet player: a few words every several minutes,
    never one long block. Written frame-by-frame in chunks so a 77-minute file
    does not need 148 MB of Python objects to build.
    """
    rate = 16000
    total = int(seconds * rate)
    run = int(utterance_seconds * rate)
    # Evenly spaced, starting part-way in so the file opens on silence.
    starts = [int((i + 1) * total / (utterances + 1)) for i in range(utterances)]
    speech = set()
    for start in starts:
        speech.update(range(start, min(total, start + run)))

    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        chunk = 16000
        for base in range(0, total, chunk):
            block = bytearray()
            for i in range(base, min(base + chunk, total)):
                block += struct.pack("<h", peak if i in speech else 0)
            w.writeframes(bytes(block))
    return path


def test_a_quiet_player_survives_a_full_length_session(tmp_path):
    """The #425 regression, at the length where the old guard broke.

    The previous implementation probed 32 fixed positions for one second each,
    145 seconds apart on a 77-minute file — 0.69% of it. Whether a player
    survived depended on whether their speech happened to line up with those
    positions, which is arithmetic coincidence rather than anything about them.
    Measured against the old code, this shape (80 seconds of speech) was
    **dropped**, while 6 seconds arranged differently was kept.

    This fixture is chosen because it fails against the old implementation. The
    obvious one does not: 40 utterances of 4 seconds resonates with the probe
    spacing and gets kept, so a test built from it would have passed before and
    after the fix and proved nothing — which is exactly what the *previous*
    regression test did, citing this incident and then using a 60-second file
    where the probes overlap and the assertion cannot fail.
    """
    path = _scattered_speech_wav(
        tmp_path / "sol_invictus.wav",
        seconds=4639,
        utterances=20,
        utterance_seconds=4,
    )

    speaking, dropped = drop_silent_tracks([_track(path, "Sol_Invictus")])

    assert [t.label for t in speaking] == ["Sol_Invictus"]
    assert dropped == []


def test_speech_scattered_as_single_seconds_survives(tmp_path):
    """Eight one-second remarks across 77 minutes — also dropped by the old
    guard, and about as quiet as a present player gets."""
    path = _scattered_speech_wav(
        tmp_path / "occasional.wav",
        seconds=4639,
        utterances=8,
        utterance_seconds=1,
    )

    speaking, dropped = drop_silent_tracks([_track(path, "Occasional")])

    assert [t.label for t in speaking] == ["Occasional"]
    assert dropped == []


def test_a_single_word_late_in_a_long_session_is_still_found(tmp_path):
    """The hardest case: one short utterance, once, near the end.

    Nothing about where a person speaks should decide whether they are kept.
    """
    rate = 16000
    total = 3600 * rate
    with wave.open(str(tmp_path / "one_word.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        chunk = 16000
        spoke_at = total - (90 * rate)  # 90 seconds from the end
        for base in range(0, total, chunk):
            block = bytearray()
            for i in range(base, min(base + chunk, total)):
                loud = spoke_at <= i < spoke_at + (rate // 2)  # half a second
                block += struct.pack("<h", 9000 if loud else 0)
            w.writeframes(bytes(block))

    speaking, dropped = drop_silent_tracks(
        [_track(tmp_path / "one_word.wav", "Barely Spoke")]
    )

    assert [t.label for t in speaking] == ["Barely Spoke"]
    assert dropped == []


def test_a_genuinely_silent_full_length_track_is_still_dropped(tmp_path):
    """The other half: exhaustive scanning must not make the guard useless.

    A full-length silent track is the case the guard exists for, and it is the
    one file that gets read all the way to the end.
    """
    rate = 16000
    total = 4639 * rate
    with wave.open(str(tmp_path / "silent.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        block = bytes(2 * 16000)
        for _ in range(total // 16000):
            w.writeframes(block)

    speaking, dropped = drop_silent_tracks(
        [_track(tmp_path / "silent.wav", "Sat Quietly")]
    )

    assert speaking == []
    assert [t.label for t in dropped] == ["Sat Quietly"]


# ── Dropping is only half the guard (#425) ───────────────────────────────────
#
# The scan above is exhaustive now, so a quiet player is no longer dropped by
# accident. But a track that *is* genuinely silent still gets dropped, and until
# #425 that was recorded nowhere a GM could see it — the bot reported the people
# it declined to upload, and the backend reported its own drops to a log.
#
# The gap is not hypothetical. `drop_silent_tracks` exists specifically for
# recordings the current bot did not produce (an older session, a hand-placed
# directory, a bot a version behind), which are exactly the cases where the
# bot's own report is missing.


def test_a_backend_dropped_speaker_is_reported_as_uncaptured(tmp_path):
    """Present but never captured — the same state the bot reports, reached by
    the other route."""
    from app.services.audio_service import merge_uncaptured_members

    silent = _track(_wav(tmp_path / "quiet.wav", peak=0), "111")

    assert merge_uncaptured_members([], [silent]) == ["111"]


def test_the_bot_and_backend_reports_are_merged_not_replaced(tmp_path):
    """Either path can find someone the other did not.

    The bot's snapshot holds members who produced no packets at all; the backend
    catches full-length silent files. Assigning rather than merging would drop
    whichever list was written second — silently, and only for sessions where
    both happened.
    """
    from app.services.audio_service import merge_uncaptured_members

    silent = _track(_wav(tmp_path / "quiet.wav", peak=0), "222")

    assert merge_uncaptured_members(["111"], [silent]) == ["111", "222"]


def test_a_speaker_reported_by_both_appears_once(tmp_path):
    from app.services.audio_service import merge_uncaptured_members

    silent = _track(_wav(tmp_path / "quiet.wav", peak=0), "111")

    assert merge_uncaptured_members(["111"], [silent]) == ["111"]


def test_nothing_dropped_leaves_the_bot_report_untouched():
    """The common case: the guard found nothing and must not invent anyone."""
    from app.services.audio_service import merge_uncaptured_members

    assert merge_uncaptured_members(["111"], []) == ["111"]
    assert merge_uncaptured_members([], []) == []
    assert merge_uncaptured_members(None, None) == []


# ── #432: the dropped owner must leave `speakers` too ──────────────────────────


def test_narrow_speakers_removes_dropped_owners(tmp_path):
    """merge_uncaptured_members and narrow_speakers_to_captured are a pair.

    One adds the dropped owner to the uncaptured list; the other removes them
    from the captured-speaker dict. #425 shipped only the first, so attendance
    still resolved them as `spoke` and the fix did nothing for a release.
    """
    from app.services.audio_service import (
        merge_uncaptured_members,
        narrow_speakers_to_captured,
    )

    loud = _wav(tmp_path / "111.wav", peak=9000)
    quiet = _wav(tmp_path / "222.wav", peak=0)
    tracks = [
        Track(path=loud, label="Alice", owner_id="111"),
        Track(path=quiet, label="Mute", owner_id="222"),
    ]
    speaking, silent = drop_silent_tracks(tracks)
    assert [t.owner_id for t in speaking] == ["111"]
    assert [t.owner_id for t in silent] == ["222"]

    speakers = {"111": "Alice", "222": "Mute"}
    narrowed = narrow_speakers_to_captured(speakers, silent)
    uncaptured = merge_uncaptured_members([], silent)

    # The two halves must agree: dropped owners leave one and enter the other,
    # and must never appear in both — that overlap is the whole defect.
    assert narrowed == {"111": "Alice"}
    assert uncaptured == ["222"]
    assert not set(narrowed) & set(uncaptured)


def test_narrow_speakers_is_a_no_op_without_drops():
    from app.services.audio_service import narrow_speakers_to_captured

    speakers = {"111": "Alice", "222": "Bryn"}
    assert narrow_speakers_to_captured(speakers, []) == speakers
    assert narrow_speakers_to_captured(speakers, None) == speakers


def test_narrow_speakers_keeps_an_owner_the_bot_reported_but_did_not_drop():
    """Only backend-dropped tracks are removed here.

    A member the *bot* reported as uncaptured never had a WAV, so they are not
    in `speakers` to begin with; nothing about that path changes.
    """
    from app.services.audio_service import narrow_speakers_to_captured

    speakers = {"111": "Alice"}
    assert narrow_speakers_to_captured(speakers, []) == {"111": "Alice"}
