"""The assembler produces the bot's directory contract (#433).

These need ffmpeg, and they build 30-minute six-track sessions, so they are the
slow half of the harness's CI story. What they buy is the thing every downstream
number rests on: if the assembled audio is not what it was last time, every WER,
drift and marker figure moves for a reason that has nothing to do with the
pipeline.

## Why the reference is a fingerprint and not a hash

It used to be a hash, and the hash was not portable. libopus's float decoder and
ffmpeg's resampler both pick their kernels from the CPU's SIMD features at run
time, and the kernels disagree in the last bit. Measured on this fixture: an
AVX-512 workstation and a QEMU VM with SSE4.2 only, running the *same* backend
image with the same ffmpeg 7.1.5 and libopus 1.5.2, produced different PCM for
all five speech tracks -- and per-window RMS vectors that differ by at most one
int16 LSB in one window out of 7 200, with the peak identical on every track.

So the contract is: sample count exactly, silence exactly, the all-zero track's
hash exactly, and per-window RMS inside a band that a last-bit difference cannot
reach but a real change cannot hide in. The exact hash is still asserted --
against a second assembly in the same environment, which is what "the assembler
is deterministic" actually means.
"""

from __future__ import annotations

import json
import wave

import pytest

from evals.synthetic_session import assemble, golden, paths, scene
from tests.synthetic_session_support import (
    build_session,
    load_manifest,
    requires_ffmpeg,
)

pytestmark = pytest.mark.synthetic


@pytest.fixture(scope="module")
def manifest() -> dict:
    return load_manifest()


@pytest.fixture(scope="module")
def sessions(manifest, tmp_path_factory) -> dict:
    """Both assemblies, built once. Six 30-minute tracks each is not cheap."""
    root = tmp_path_factory.mktemp("synthetic-session")
    return {
        name: build_session(manifest, name, root / name)
        for name in sorted(manifest["assemblies"])
    }


@requires_ffmpeg
def test_the_track_fingerprint_matches_the_manifest_for_every_assembly(
    sessions, manifest
):
    """The quiet workhorse.

    Sample count, peak, silence and per-window RMS against the manifest, for
    every track of every assembly. Asserting it every run turns a toolchain
    change from a silent shift in every downstream number into a loud error --
    which is why it is worth the minute it costs.
    """
    for name, result in sessions.items():
        problems = assemble.check_against_manifest(result, manifest)
        assert problems == [], f"{name}: " + "; ".join(problems)


@requires_ffmpeg
def test_the_measured_deviation_from_the_manifest_is_a_last_bit_deviation(
    sessions, manifest
):
    """Not just inside the band -- *far* inside it.

    A band nobody measures against is a band that has quietly widened to fit
    whatever is happening. This pins the actual distance: on the reference
    machine it is zero, and on the no-AVX CPU the fixture was cross-checked on
    it was one LSB in one window. Anything approaching the band itself means
    something real moved and the band is about to stop being an alarm.
    """
    from evals.synthetic_session import audio_chain

    for name, result in sessions.items():
        reference = manifest["assemblies"][name]["track_fingerprint"]
        for track in result.tracks:
            stats = audio_chain.fingerprint_deviation(
                reference[track.discord_user_id], track.fingerprint
            )
            assert stats["max_abs"] <= 2, (
                f"{name}/{track.discord_user_id}: worst window is "
                f"{stats['max_abs']} LSB from the manifest, which is more than "
                "two CPUs rounding differently. The band would still pass; that "
                "is the point of measuring instead of only banding."
            )
            assert stats["peak_abs"] <= 2, (
                f"{name}/{track.discord_user_id}: peak {stats['peak_measured']} "
                f"vs {stats['peak_expected']}"
            )


@requires_ffmpeg
def test_assembling_the_same_session_twice_is_bit_identical(
    sessions, manifest, tmp_path_factory
):
    """The exact hash, asserted where it is actually a property: one machine.

    This is what the manifest's ``track_sha256`` cannot promise and what the
    fingerprint deliberately does not test. If the assembler ever acquires a
    dependence on a temporary path, a dict ordering or a clock, every downstream
    number becomes unreproducible even on the machine that produced it -- and no
    tolerance-based check would notice, because the drift would be tiny and
    everywhere.
    """
    again = build_session(
        manifest, "full", tmp_path_factory.mktemp("determinism") / "full"
    )
    assert again.track_sha256 == sessions["full"].track_sha256
    assert again.track_fingerprint == sessions["full"].track_fingerprint


@requires_ffmpeg
def test_the_silent_tracks_hash_is_asserted_exactly(sessions, manifest):
    """The one place the exact hash is portable, and it is not portable by luck.

    An FIR filter over an all-zero support emits zeros on every code path, so a
    track with no signal on it reproduces bit-for-bit on any CPU. That makes the
    silent track the control in the experiment: it matching while the five
    speech tracks do not is what says "the pipeline is fine, the CPU rounds
    differently" rather than "the audio changed".
    """
    import dataclasses

    silent = next(s["discord_user_id"] for s in manifest["speakers"] if s["silent"])
    for name, result in sessions.items():
        track = next(t for t in result.tracks if t.discord_user_id == silent)
        assert track.fingerprint["peak"] == 0
        assert (
            track.track_sha256 == manifest["assemblies"][name]["track_sha256"][silent]
        ), name

        # And the check fires when it drifts. Without this the exactness above
        # is an assertion the test makes, not one the harness makes -- and the
        # harness's is the one CI runs.
        drifted = dataclasses.replace(
            result,
            tracks=tuple(
                dataclasses.replace(t, track_sha256="0" * 64)
                if t.discord_user_id == silent
                else t
                for t in result.tracks
            ),
        )
        problems = assemble.check_against_manifest(drifted, manifest)
        assert any("digital silence" in problem for problem in problems), problems


@requires_ffmpeg
def test_the_two_assemblies_differ_only_where_the_registers_do(sessions, manifest):
    full = sessions["full"].track_sha256
    ic_only = sessions["ic_only"].track_sha256
    assert set(full) == set(ic_only)
    silent = next(s["discord_user_id"] for s in manifest["speakers"] if s["silent"])
    for owner in full:
        if owner == silent:
            assert full[owner] == ic_only[owner], (
                "the silent track is zeros in both assemblies, so its hash must "
                "be identical -- if it is not, the assembler is not writing "
                "digital silence"
            )
        else:
            assert full[owner] != ic_only[owner], (
                f"{owner}: both assemblies produced identical audio, so the "
                "register filter did nothing for this speaker"
            )


@requires_ffmpeg
def test_every_track_spans_the_whole_session(sessions, manifest):
    """The #320 property. Everything downstream assumes it."""
    for name, result in sessions.items():
        for track in result.tracks:
            with wave.open(str(track.path), "rb") as wf:
                seconds = wf.getnframes() / wf.getframerate()
                assert wf.getframerate() == 16_000
                assert wf.getnchannels() == 1
            assert abs(seconds - manifest["duration_seconds"]) < 0.05, (
                f"{name}/{track.discord_user_id}: {seconds:.2f}s of a "
                f"{manifest['duration_seconds']}s session"
            )


@requires_ffmpeg
def test_the_silent_track_is_bit_exact_zero_and_gets_dropped(sessions, manifest):
    """Precondition first, then the guard.

    ``drop_silent_tracks`` scans for the first sample at or above amplitude 32.
    A dither floor above that leaves the track undropped and the fixture green
    and worthless -- so the precondition is asserted before the behaviour, not
    inferred from it.
    """
    from app.services import recorded_tracks

    silent = next(s["discord_user_id"] for s in manifest["speakers"] if s["silent"])
    for name, result in sessions.items():
        track = next(t for t in result.tracks if t.discord_user_id == silent)
        assert track.peak_amplitude == 0, f"{name}: peak {track.peak_amplitude}"
        assert recorded_tracks.has_audible_speech(track.path, 32) is False

        from tests.synthetic_session_support import tracks_for

        speaking, dropped = recorded_tracks.drop_silent_tracks(
            tracks_for(result.session_dir, manifest)
        )
        assert [t.owner_id for t in dropped] == [silent]
        assert silent not in {t.owner_id for t in speaking}


@requires_ffmpeg
def test_the_quiet_channel_is_about_twenty_decibels_down(sessions, manifest):
    """Measured, not assumed -- it is what puts the -45 dB VAD floor under load."""
    import math

    quiet = next(
        s["discord_user_id"]
        for s in manifest["speakers"]
        if s["profile"] and s["profile"]["level_db"] <= -18
    )
    loud = next(
        s["discord_user_id"]
        for s in manifest["speakers"]
        if s["profile"] and s["profile"]["level_db"] >= -1
    )
    tracks = {t.discord_user_id: t for t in sessions["full"].tracks}
    delta = 20 * math.log10(tracks[quiet].peak_amplitude / tracks[loud].peak_amplitude)
    assert -26 <= delta <= -14, f"{delta:.1f} dB between the quiet and loud tracks"


@requires_ffmpeg
def test_the_directory_is_the_bot_contract(sessions, manifest):
    """Filenames, ``speakers.json`` and ``presence.json``, exactly as the bot writes.

    ``speakers.json`` deliberately includes the silent owner. The current bot
    would have dropped it, but ``drop_silent_tracks`` exists for directories the
    current bot did not produce, and leaving the owner in is the input shape
    that makes ``narrow_speakers_to_captured`` (#432) reachable at all.
    """
    for name, result in sessions.items():
        speakers = json.loads(
            (result.session_dir / "speakers.json").read_text(encoding="utf-8")
        )
        expected = {
            s["discord_user_id"]: s["display_name"]
            for s in manifest["speakers"]
            if s["has_track"]
        }
        assert speakers == expected, name
        for owner in speakers:
            assert (result.session_dir / f"{owner}.wav").exists()

        presence = json.loads(
            (result.session_dir / "presence.json").read_text(encoding="utf-8")
        )
        assert presence == manifest["presence_uncaptured"]
        assert set(presence).isdisjoint(speakers), (
            "a presence-only member must not also have a track; they are two "
            "different states and the attendance proposal treats them so"
        )


@requires_ffmpeg
def test_derived_duration_and_the_guards_pass_on_a_clean_run(sessions, manifest):
    """The guards must *run*, not be skipped. Half of what a green run proves."""
    from app.services import recorded_tracks, transcript_assembly

    from tests.synthetic_session_support import tracks_for

    for name, result in sessions.items():
        duration = transcript_assembly.derive_session_duration(result.session_dir)
        assert duration == manifest["duration_seconds"], name
        assert duration > transcript_assembly.DURATION_GUARD_MIN_SECONDS
        speaking, _ = recorded_tracks.drop_silent_tracks(
            tracks_for(result.session_dir, manifest)
        )
        transcript_assembly.check_tracks_cover_session(speaking, duration)


@requires_ffmpeg
def test_a_clip_that_does_not_match_its_hash_stops_the_assembly(manifest, tmp_path):
    """The manifest is the authority; the clips are build output.

    Verification is on by default precisely so a drifted clip surfaces at
    assembly time rather than as an unexplained shift in a WER number.
    """
    clips = tmp_path / "clips"
    clips.mkdir()
    for utterance in manifest["utterances"]:
        (clips / utterance["clip"]).write_bytes(
            (paths.CLIPS_DIR / utterance["clip"]).read_bytes()
        )
    victim = manifest["utterances"][0]["clip"]
    (clips / victim).write_bytes((clips / victim).read_bytes() + b"\x00\x00\x00\x00")
    with pytest.raises(RuntimeError, match="does not match the manifest"):
        assemble.assemble(
            "full", tmp_path / "session", manifest=manifest, clips_dir=clips
        )


def test_an_unknown_assembly_is_a_loud_error(manifest, tmp_path):
    with pytest.raises(KeyError):
        assemble.assemble("does_not_exist", tmp_path / "x", manifest=manifest)


# -- The band itself, exercised on synthetic vectors ---------------------------
#
# No audio: these say what the comparison accepts and what it refuses, which is
# the part a reader has to trust and the part that is easiest to get wrong in a
# direction nobody notices (a band that accepts everything).


def _fingerprint(values: list[int], *, peak: int | None = None) -> dict:
    import struct

    return {
        "window_ms": 250,
        "samples": len(values) * 4000,
        "peak": max(values) if peak is None else peak,
        "rms": struct.pack(f">{len(values)}H", *values).hex(),
    }


def test_a_last_bit_difference_passes_the_band():
    from evals.synthetic_session import audio_chain

    reference = _fingerprint([0, 0, 41, 900, 4000, 12000, 0])
    rounded = _fingerprint([0, 0, 42, 901, 3999, 12001, 0], peak=12000)
    assert audio_chain.fingerprint_differences(reference, rounded) == []


def test_a_real_change_in_one_window_fails_the_band():
    """Half a window's level is nothing like a rounding difference."""
    from evals.synthetic_session import audio_chain

    reference = _fingerprint([0, 900, 4000, 12000, 0])
    drifted = _fingerprint([0, 900, 2000, 12000, 0], peak=12000)
    problems = audio_chain.fingerprint_differences(reference, drifted)
    assert any("outside the RMS band" in problem for problem in problems), problems


def test_silence_is_exact_rather_than_banded():
    """A window the reference calls digital silence may not acquire signal.

    This is the assertion that survives the move away from an exact hash: gaps,
    the tail padding and everything before the late joiner's first word are
    literal zeros through the resampler on any CPU, so nothing about them needs
    a tolerance.
    """
    from evals.synthetic_session import audio_chain

    reference = _fingerprint([0, 0, 4000, 0, 0])
    leaked = _fingerprint([0, 1, 4000, 0, 0], peak=4000)
    problems = audio_chain.fingerprint_differences(reference, leaked)
    assert any("digital silence" in problem for problem in problems), problems


def test_a_shorter_track_fails_on_the_sample_count():
    from evals.synthetic_session import audio_chain

    reference = _fingerprint([0, 4000, 4000, 0])
    short = _fingerprint([0, 4000, 4000])
    problems = audio_chain.fingerprint_differences(reference, short)
    assert any("sample count" in problem for problem in problems), problems


def test_the_peak_is_banded_and_not_free():
    from evals.synthetic_session import audio_chain

    reference = _fingerprint([0, 4000], peak=20000)
    nudged = _fingerprint([0, 4000], peak=20002)
    louder = _fingerprint([0, 4000], peak=22000)
    assert audio_chain.fingerprint_differences(reference, nudged) == []
    assert any(
        "peak" in problem
        for problem in audio_chain.fingerprint_differences(reference, louder)
    )


def test_the_golden_transcripts_are_what_the_renderer_produces(manifest):
    """Byte-identical, through ``order_segments`` -> ``mark_overlapping`` ->
    ``merge_attributed_transcript``.

    ``beat_service`` parses ``[HH:MM:SS] Speaker:`` lines back out of the
    rendered transcript to verify a claimed actor really spoke a cited line, so
    the format is load-bearing. Deriving the golden file through the real
    renderer means a change to that format breaks here, loudly, in the same
    commit -- instead of silently desynchronising a hand-written fixture.
    """
    for name in manifest["assemblies"]:
        assert golden.derive(manifest, name) + "\n" == golden.read_golden(name), name


def test_the_golden_transcript_marks_overlap_as_a_range(manifest):
    lines = golden.read_golden("full").splitlines()
    ranges = [line for line in lines if line.startswith("[") and "-" in line[:21]]
    assert ranges, (
        "no line renders a timestamp range, so mark_overlapping's whole reason "
        "for existing is unexercised"
    )
    assert len(ranges) < len(lines) // 2, (
        "a universal range on every line was rejected as a design: the second "
        "stamp costs more tokens than compaction saves"
    )


def test_the_ic_only_transcript_drops_table_talk_and_keeps_the_rest(manifest):
    full = golden.read_golden("full")
    ic_only = golden.read_golden("ic_only")
    assert len(ic_only.splitlines()) < len(full.splitlines())
    ooc_texts = [
        u["text"]
        for u in manifest["utterances"]
        if u["register"] in (scene.OOC, scene.META)
    ]
    for text in ooc_texts:
        assert text not in ic_only
    ic_texts = [u["text"] for u in manifest["utterances"] if u["register"] == scene.IC]
    for text in ic_texts[:20]:
        assert text in ic_only


def test_the_golden_transcript_parses_back_with_beat_services_own_parser(manifest):
    """The format is not merely stable, it is the one ``beat_service`` reads.

    A golden file that no longer round-trips through the parser that verifies
    beat evidence would be a fixture agreeing with itself while the pipeline
    moved on.
    """
    from app.services import beat_service

    for name in manifest["assemblies"]:
        parsed = 0
        for line in golden.read_golden(name).splitlines():
            stamp = line[1 : line.index("]")].split("-")[0]
            if beat_service.parse_timestamp(stamp) is not None:
                parsed += 1
        assert parsed == len(golden.read_golden(name).splitlines()), name
