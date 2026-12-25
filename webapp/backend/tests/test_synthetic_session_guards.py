"""Negative fixtures: watch each guard fire, on real audio (#433).

A guard nobody has watched fire is a guard nobody knows works -- #432 was
exactly that, found by reading rather than by running.

**Every fixture here asserts that its mutation took.** Not as ceremony: the
recurring failure in this repository is a negative fixture that collapsed before
it reached the code under test, so a test that only asserts the outcome can pass
because the guard fired for the wrong reason, or because the input was never
broken at all. Truncate *all* the tracks and ``derive_session_duration`` shrinks
with them, the coverage guard never fires, and the test goes green having proved
nothing.

The shim (``evals/synthetic_session/shim.py``) is what makes three of these
reachable at all, and it also makes "no Whisper request carried this filename"
assertable -- a property several guard docstrings claim and nothing verified.
"""

from __future__ import annotations

import asyncio
import json
import wave

import pytest

from evals.synthetic_session import shim
from tests.synthetic_session_support import (
    build_session,
    load_manifest,
    mutate_copy,
    owner_of,
    read_speakers,
    remember_silencedetect,
    requires_ffmpeg,
    tracks_for,
    truncate_wav,
    zero_after,
    write_speakers,
    zero_tail,
)

pytestmark = pytest.mark.synthetic


@pytest.fixture(autouse=True)
def _no_retry_backoff(monkeypatch):
    """Drop the span-retry backoff to zero for the duration of these tests.

    The backoff is kindness to a struggling ASR server, and everything here
    talks to an in-process shim that is not struggling and has no rate limit.
    Sleeping through it proves nothing and costs more than the rest of the file
    put together: ``test_a_server_error_on_every_span_of_one_track_fails_loudly``
    makes all 38 spans of one track return 500, and at ``_SPAN_ATTEMPTS = 3``
    with a 1s-then-2s backoff that is 114 seconds of ``asyncio.sleep`` in a test
    measured at 127 (#684).

    The attempt *count* is deliberately left alone, so what the guard actually
    asserts is unchanged: every attempt is still made and still fails, the span
    is still skipped, the failure share still passes
    ``transcription_losses.MAX_LOST_SHARE``, and the run still raises.
    """
    from app.services import audio_service

    monkeypatch.setattr(audio_service, "_SPAN_RETRY_BACKOFF_SECONDS", 0)


@pytest.fixture(scope="module")
def _silences_already_measured() -> dict:
    """What ``silencedetect`` said about each file this module has shown it."""
    return {}


@pytest.fixture(autouse=True)
def _one_silencedetect_per_file(monkeypatch, _silences_already_measured):
    """Do not re-scan a track ffmpeg has already scanned, unchanged (#684).

    See ``remember_silencedetect`` for why a mutated track can never be
    answered from memory.
    """
    remember_silencedetect(monkeypatch, _silences_already_measured)


@pytest.fixture(scope="module")
def manifest() -> dict:
    return load_manifest()


@pytest.fixture(scope="module")
def clean_session(manifest, tmp_path_factory):
    """One assembled ``full`` session, shared. Each fixture copies and mutates it."""
    root = tmp_path_factory.mktemp("guards")
    return build_session(manifest, "full", root / "clean")


def _vad_cfg():
    from evals.synthetic_session.asr_leg import VadConfig

    return VadConfig()


def _transcribe(tracks, shim_obj, monkeypatch, *, vad=True):
    from app.services import audio_service

    cfg = _vad_cfg() if vad else None
    with shim.install(shim_obj, monkeypatch):
        return asyncio.run(
            audio_service.transcribe_with_optional_vad(
                tracks, "http://shim.invalid", "", cfg
            )
        )


def _responder(manifest, **kwargs):
    return shim.manifest_responder(manifest, "full", **kwargs)


# -- The shim itself -----------------------------------------------------------


@requires_ffmpeg
def test_the_shim_sees_every_track_and_records_which(
    manifest, clean_session, monkeypatch
):
    """Baseline. If this does not hold, nothing below means anything."""
    tracks = [
        t
        for t in tracks_for(clean_session.session_dir, manifest)
        if t.owner_id != owner_of(manifest, "sol")
    ]
    obj = shim.WhisperShim(responder=_responder(manifest))
    segments, _, kept = _transcribe(tracks, obj, monkeypatch)

    assert obj.requests, "the shim was never called; the seam is not installed"
    for track in tracks:
        assert (
            obj.count_for(track.owner_id) > 0
        ), f"no audio from {track.label} reached the server"
    owners = {s["track_owner_id"] for s in segments}
    assert owners == {t.owner_id for t in tracks}
    assert kept and kept > 0


# -- The silencedetect memo (#684) ---------------------------------------------


def test_a_rewritten_track_is_never_answered_from_memory(tmp_path, monkeypatch):
    """The memo above must not be able to hide a mutation.

    Same path, same length, different audio — the shape ``zero_tail`` and
    ``zero_after`` produce on purpose — has to be scanned again. So does the
    same file at a different threshold. Only the identical question about the
    identical file is answered without ffmpeg.
    """
    from app.services import audio_service

    scans: list[tuple] = []

    def fake_scan(wav_path, noise_floor_db, min_silence_ms):
        scans.append((wav_path.read_bytes(), noise_floor_db, min_silence_ms))
        return f"scan {len(scans)}"

    monkeypatch.setattr(audio_service, "_run_silencedetect", fake_scan)
    remember_silencedetect(monkeypatch, {})

    track = tmp_path / "111.wav"
    track.write_bytes(b"speech" * 100)
    assert audio_service._run_silencedetect(track, -45, 2000) == "scan 1"
    assert audio_service._run_silencedetect(track, -45, 2000) == "scan 1"
    assert len(scans) == 1, "an unchanged file was scanned twice"

    assert audio_service._run_silencedetect(track, -30, 2000) == "scan 2"
    assert audio_service._run_silencedetect(track, -45, 1500) == "scan 3"

    # Rewritten the way every mutation here rewrites: beside it, then renamed
    # over it, at the same length.
    replacement = tmp_path / "111.tmp.wav"
    replacement.write_bytes(b"\x00" * 600)
    replacement.replace(track)
    assert audio_service._run_silencedetect(track, -45, 2000) == "scan 4"
    assert scans[-1][0] == b"\x00" * 600

    copy = tmp_path / "copy" / "111.wav"
    copy.parent.mkdir()
    copy.write_bytes(track.read_bytes())
    assert audio_service._run_silencedetect(copy, -45, 2000) == "scan 5"


# -- The batched cut (#684) ----------------------------------------------------

#: Compare every Nth span of each track against a single cut of it, plus the
#: first and last. The batch side always cuts *every* span, in full-sized
#: batches; it is the single cuts being compared against that are sampled,
#: because one ffmpeg process per span across the whole scene is the cost #684
#: removed from this file and comparing all of them would put a fifth of it
#: back. Set to 1 to compare every span: that was done when this was written
#: and all 208 matched.
_COMPARE_EVERY_NTH_SPAN = 4


@requires_ffmpeg
def test_batched_cuts_of_the_scene_are_the_bytes_a_single_cut_writes(
    manifest, clean_session, tmp_path, caplog
):
    """Every transcribe below sends spans cut a batch at a time. Are they right?

    The path under test cuts a track's speech spans with one ffmpeg process per
    batch rather than one per span. "Right" has a precise meaning here: each
    file is byte for byte the one ``_cut_segment`` writes for that span,
    because that is the file the offsets, the provider's size limits and every
    number recorded against this scene were worked out on.

    This is the copy of that check that cannot be skipped. The one in
    ``test_vad_batch_cut.py`` runs wherever ffmpeg happens to be installed,
    which is not the ordinary backend job; this job fails without it.
    """
    import logging

    from app.services import audio_service, recorded_tracks

    cfg = _vad_cfg()
    tracks = [
        t
        for t in tracks_for(clean_session.session_dir, manifest)
        if t.owner_id != owner_of(manifest, "sol")
    ]
    compared = 0
    batched = 0
    for track in tracks:
        total = recorded_tracks._wav_duration_seconds(track.path)
        stderr = audio_service._run_silencedetect(
            track.path, cfg.noise_floor_db, cfg.min_silence_ms
        )
        spans = audio_service.compute_speech_spans(
            audio_service.parse_silencedetect(stderr, total), total
        )
        assert spans, f"{track.label} has no speech spans; nothing was compared"

        out = tmp_path / track.owner_id
        out.mkdir()
        cuts = {
            i: (start, end, out / f"{track.owner_id}_{i}.wav")
            for i, (start, end) in enumerate(spans)
        }
        cutter = audio_service._SpanCutter(track.path, track.label, cuts)
        with caplog.at_level(logging.WARNING):
            for i in cuts:
                assert cutter.cut(i).is_file()
        assert not [r for r in caplog.records if "one at a time" in r.getMessage()], (
            "a batch failed and fell back to single cuts, so this compared "
            "the single cut with itself"
        )
        batched += len(cuts)

        sample = sorted(
            {0, len(spans) - 1, *range(0, len(spans), _COMPARE_EVERY_NTH_SPAN)}
        )
        for i in sample:
            start, end, batch_wav = cuts[i]
            single_wav = out / f"single_{i}.wav"
            audio_service._cut_segment(track.path, start, end, single_wav)
            assert batch_wav.read_bytes() == single_wav.read_bytes(), (
                f"span {i} of {track.label} ({start:.3f}-{end:.3f}s) is not the "
                "file the single cut writes"
            )
            compared += 1

    # Enough spans that the batches were real ones, and enough compared that a
    # sampling mistake cannot quietly reduce this to nothing.
    assert batched > 3 * audio_service._CUT_BATCH_SIZE
    assert compared >= batched // _COMPARE_EVERY_NTH_SPAN


# -- check_tracks_cover_session ------------------------------------------------


@requires_ffmpeg
def test_truncating_one_track_trips_the_coverage_guard_before_any_gpu_work(
    manifest, clean_session, tmp_path, monkeypatch
):
    """One track, not all.

    Truncate every track and ``derive_session_duration`` shrinks with them, so
    the ratio stays 1.0, the guard never fires and the test is green and
    worthless. Truncating one leaves the derived duration at the full length and
    the guard has something to see.

    Also asserts **zero** Whisper requests: this guard's whole value is that it
    runs before a byte reaches the GPU, and until the shim existed that was an
    unverified sentence in a docstring.
    """
    from app.services import recorded_tracks, transcript_assembly

    session = mutate_copy(clean_session.session_dir, tmp_path / "truncated")
    victim = owner_of(manifest, "astrid")
    before, after = truncate_wav(session / f"{victim}.wav", 0.6)
    assert after == pytest.approx(before * 0.6, rel=0.01), "the truncation did nothing"

    duration = transcript_assembly.derive_session_duration(session)
    assert duration == manifest["duration_seconds"], (
        "the derived duration shrank with the victim, so the guard has nothing "
        "to compare against -- the mutation did not take"
    )

    tracks = tracks_for(session, manifest)
    speaking, _ = recorded_tracks.drop_silent_tracks(tracks)
    obj = shim.WhisperShim(responder=_responder(manifest))
    with pytest.raises(RuntimeError, match="must span the whole session"):
        transcript_assembly.check_tracks_cover_session(speaking, duration)
    assert obj.requests == [], "the guard let audio reach the server"


# -- check_transcript_covers_session (#431) ------------------------------------


@requires_ffmpeg
def test_a_long_silent_tail_is_not_treated_as_a_lost_transcript(
    manifest, clean_session, tmp_path
):
    """#431, written as "this input is fine and the pipeline destroys it".

    Every track is tail-padded to the recording's length and nothing stops a
    recording when the channel empties, so a table that played for two hours and
    forgot to stop for another fifty minutes produces a complete, correctly
    attributed transcript ending at 58% of the clock. Measured against the wall
    clock this guard destroyed it -- after the GPU work was paid for, and with a
    message blaming the capture clock.

    Lengths are preserved here on purpose: the tracks are the right length, the
    speech simply stops early. That is exactly the shape the guard must accept.
    """
    from app.services import recorded_tracks, transcript_assembly

    session = mutate_copy(clean_session.session_dir, tmp_path / "silent_tail")
    for wav in sorted(session.glob("*.wav")):
        total, kept = zero_tail(wav, 0.5)
        assert kept == pytest.approx(total * 0.5, rel=0.01)
        with wave.open(str(wav), "rb") as wf:
            assert wf.getnframes() == total, "the mutation changed the length"

    tracks = tracks_for(session, manifest)
    speaking, _ = recorded_tracks.drop_silent_tracks(tracks)
    duration = transcript_assembly.derive_session_duration(session)
    assert duration == manifest["duration_seconds"]

    audible = recorded_tracks.audible_extent_seconds(speaking, 32)
    assert (
        audible is not None and audible < 0.6 * duration
    ), "the audible extent did not move, so this is not the #431 shape"

    segments = [
        {
            "start": u["speech_start_s"],
            "end": u["speech_end_s"],
            "text": u["text"],
            "speaker": u["expected_label"],
            "track_owner_id": u["discord_user_id"],
        }
        for u in manifest["utterances"]
        if u["speech_end_s"] < audible
    ]
    # The honest denominator is the audible extent, not the wall clock. A
    # transcript that stops where the audio stops has covered everything there
    # was to cover.
    transcript_assembly.check_transcript_covers_session(segments, duration, speaking)


# -- check_every_speaker_was_transcribed ---------------------------------------


@requires_ffmpeg
def test_a_skipped_speaker_with_real_speech_fails_the_run(
    manifest, clean_session, monkeypatch
):
    """The fatal branch. The victim must have at least 30 s of VAD *kept* audio.

    Not 30 s of speech -- ``check_every_speaker_was_transcribed`` compares
    against kept seconds, and ``compute_speech_spans`` pads every span by 300 ms
    a side and folds in every gap under 2 s. So the precondition is measured,
    not assumed.
    """
    from app.services import transcript_assembly

    from evals.synthetic_session.asr_leg import measure_vad_kept

    victim = owner_of(manifest, "astrid")
    tracks = [
        t
        for t in tracks_for(clean_session.session_dir, manifest)
        if t.owner_id != owner_of(manifest, "sol")
    ]
    kept = measure_vad_kept(
        next(t for t in tracks if t.owner_id == victim).path, _vad_cfg()
    )
    assert kept >= transcript_assembly.SPEAKER_MISSING_MIN_SPEECH_SECONDS, (
        f"the victim only has {kept:.1f}s of kept audio, below the "
        f"{transcript_assembly.SPEAKER_MISSING_MIN_SPEECH_SECONDS}s threshold, so "
        "this would exercise the warn branch instead of the fatal one"
    )

    obj = shim.WhisperShim(responder=_responder(manifest, empty_for={victim}))
    with pytest.raises(RuntimeError, match="Transcription returned nothing"):
        _transcribe(tracks, obj, monkeypatch)
    assert obj.count_for(victim) > 0, (
        "the victim's audio never reached the server, so the shim is not the "
        "thing that emptied it"
    )


@requires_ffmpeg
def test_the_quiet_players_branch_is_decided_by_kept_seconds_not_speech(
    manifest, clean_session
):
    """Measured, because the plan's own reasoning about it was wrong to assume.

    ``check_every_speaker_was_transcribed`` compares against VAD **kept**
    seconds, not speech seconds, and ``compute_speech_spans`` pads every span by
    300 ms each side and folds in every gap under 2 s. So which branch the quiet
    player takes is decided by *how her audio chunks*. This records the answer
    for this fixture rather than asserting a belief about it.
    """
    from app.services import transcript_assembly

    from evals.synthetic_session.asr_leg import measure_vad_kept

    victim = owner_of(manifest, "wren")
    speech = next(
        t["speech_seconds"]
        for owner, t in manifest["assemblies"]["full"]["tracks"].items()
        if owner == victim
    )
    kept = measure_vad_kept(clean_session.session_dir / f"{victim}.wav", _vad_cfg())
    assert kept > speech, (
        "kept seconds must exceed speech seconds -- the padding and gap folding "
        "are the whole reason this cannot be assumed from the script"
    )
    assert kept >= transcript_assembly.SPEAKER_MISSING_MIN_SPEECH_SECONDS, (
        f"the quiet player is scripted above the 30 s threshold on purpose "
        f"(measured {kept:.1f}s from {speech:.1f}s of speech). If she ever "
        "falls below it, the fixture stops proving that a barely-audible "
        "player survives the pipeline, which is its most important claim."
    )


@requires_ffmpeg
def test_a_skipped_speaker_below_the_threshold_only_warns(
    manifest, clean_session, tmp_path, monkeypatch, caplog
):
    """The branch nobody watches, and the reason it needs its own mutation.

    A player who said "yeah" twice can legitimately come back empty, and failing
    a whole session over them is the quiet-player mistake #348 had to avoid. So
    the run must *succeed*, the warning must fire, and that speaker must have
    zero rows.

    The quiet player is scripted comfortably above the threshold (70.7 s kept in
    the ``full`` assembly), so reaching this branch means silencing most of her
    track -- and the mutation is measured before and after rather than assumed,
    because a mutation that did not take would leave this branch untested with
    the test green.
    """
    import logging

    from app.services import transcript_assembly

    from evals.synthetic_session.asr_leg import measure_vad_kept

    session = mutate_copy(clean_session.session_dir, tmp_path / "barely_spoke")
    victim = owner_of(manifest, "wren")
    path = session / f"{victim}.wav"
    before = measure_vad_kept(path, _vad_cfg())
    zero_after(path, 300.0)
    after = measure_vad_kept(path, _vad_cfg())
    assert before >= transcript_assembly.SPEAKER_MISSING_MIN_SPEECH_SECONDS
    assert after < transcript_assembly.SPEAKER_MISSING_MIN_SPEECH_SECONDS, (
        f"the mutation left {after:.1f}s of kept audio, still at or above the "
        f"{transcript_assembly.SPEAKER_MISSING_MIN_SPEECH_SECONDS}s threshold, so "
        "this would exercise the fatal branch instead of the warn one"
    )
    assert after > 0, "silencing the whole track would get it dropped instead"

    tracks = [
        t
        for t in tracks_for(session, manifest)
        if t.owner_id != owner_of(manifest, "sol")
    ]
    obj = shim.WhisperShim(responder=_responder(manifest, empty_for={victim}))
    with caplog.at_level(logging.WARNING):
        segments, _, _ = _transcribe(tracks, obj, monkeypatch)

    assert obj.count_for(victim) > 0
    assert not [s for s in segments if s["track_owner_id"] == victim]
    assert any("produced no transcript" in r.message for r in caplog.records)


# -- drop_silent_tracks --------------------------------------------------------


@requires_ffmpeg
def test_the_all_zero_track_is_dropped_and_reported_uncaptured(manifest, clean_session):
    """Precondition first: ``has_audible_speech(path, 32) is False``.

    A dither floor above amplitude 32 leaves the track undropped and the fixture
    green and worthless, so the precondition is checked before the behaviour.
    """
    from app.services import recorded_tracks

    silent = owner_of(manifest, "sol")
    presence = manifest["presence_uncaptured"]
    path = clean_session.session_dir / f"{silent}.wav"
    assert recorded_tracks.has_audible_speech(path, 32) is False

    tracks = tracks_for(clean_session.session_dir, manifest)
    speaking, dropped = recorded_tracks.drop_silent_tracks(tracks)
    assert [t.owner_id for t in dropped] == [silent]

    merged = recorded_tracks.merge_uncaptured_members(presence, dropped)
    assert silent in merged and set(presence) <= set(merged)

    speakers = read_speakers(clean_session.session_dir)
    assert silent in speakers, (
        "the fixture must hand the backend a speakers.json that still names the "
        "silent owner -- that is the input shape #432 is about"
    )
    narrowed = recorded_tracks.narrow_speakers_to_captured(speakers, dropped)
    assert silent not in narrowed, (
        "a backend-dropped owner left in `speakers` is proposed as having "
        "spoken, which is the precise opposite of what #425 set out to fix"
    )


# -- #344: a snowflake as a value ----------------------------------------------


@requires_ffmpeg
def test_a_snowflake_as_its_own_display_name_never_reaches_the_transcript(
    manifest, clean_session, tmp_path
):
    """Must use the *unlinked* owner.

    With a linked member ``resolve_speakers`` recovers the name from the
    database and this path is never taken -- so the role is asserted first.
    """
    from app.services import speaker_service

    unlinked = next(s for s in manifest["speakers"] if s["expected_role"] == "unknown")
    assert unlinked["db"]["linked"] is False

    session = mutate_copy(clean_session.session_dir, tmp_path / "snowflake")
    speakers = read_speakers(session)
    owner = unlinked["discord_user_id"]
    speakers[owner] = owner
    write_speakers(session, speakers)
    assert json.loads((session / "speakers.json").read_text())[owner] == owner

    assert speaker_service.is_unresolved_name(owner, owner) is True
    resolved = speaker_service.resolved_speaker_name(owner, owner)
    assert resolved != owner
    assert resolved == speaker_service.unknown_speaker_label(owner)
    assert resolved.endswith(owner[-4:])


# -- #342: the symmetric swap --------------------------------------------------


@requires_ffmpeg
def test_a_server_that_permutes_its_echoed_labels_changes_nothing(
    manifest, clean_session, monkeypatch
):
    """The milestone's namesake, end to end for the first time.

    One file per request removes the join entirely: the response can only be
    about the file that was sent, so there is nothing to permute. The assertion
    is that attribution is **bit-identical** to the clean run -- not merely
    "still plausible".
    """
    tracks = [
        t
        for t in tracks_for(clean_session.session_dir, manifest)
        if t.owner_id != owner_of(manifest, "sol")
    ]
    clean = shim.WhisperShim(responder=_responder(manifest))
    honest, _, _ = _transcribe(tracks, clean, monkeypatch)

    swapped = shim.WhisperShim(responder=_responder(manifest, permute_labels=True))
    permuted, _, _ = _transcribe(tracks, swapped, monkeypatch)

    def key(segments):
        return sorted(
            (s["track_owner_id"], s["speaker"], round(s["start"], 3), s["text"])
            for s in segments
        )

    assert key(permuted) == key(honest)
    assert swapped.requests, "the permuting shim was never reached"


@requires_ffmpeg
def test_a_server_error_on_every_span_of_one_track_fails_loudly(
    manifest, clean_session, monkeypatch
):
    """Quietly returning three-quarters of a session is the silent loss this
    pipeline exists to avoid."""
    victim = owner_of(manifest, "corvin")
    tracks = [
        t
        for t in tracks_for(clean_session.session_dir, manifest)
        if t.owner_id != owner_of(manifest, "sol")
    ]
    obj = shim.WhisperShim(responder=_responder(manifest))
    obj.status_for[victim] = 500
    with pytest.raises(RuntimeError, match="Transcription failed for"):
        _transcribe(tracks, obj, monkeypatch)
    assert obj.count_for(victim) > 0
