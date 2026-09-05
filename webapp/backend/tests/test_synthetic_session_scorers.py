"""The scorers, tested against inputs that are wrong in specific ways (#433).

A silently wrong scorer is worse than no harness: it reports a confident "it got
better" with nobody the wiser. So every metric here is exercised on a *clean*
input (it must not cry wolf) and on an input broken in exactly the way the
metric exists to catch.

No ffmpeg, no network. Segments are synthesised from the manifest, which is the
same thing a perfect transcription would have produced.
"""

from __future__ import annotations

import pytest

from evals.synthetic_session import golden, scene, scorers, text_norm
from tests.synthetic_session_support import load_manifest, owner_of


@pytest.fixture(scope="module")
def manifest() -> dict:
    return load_manifest()


@pytest.fixture(scope="module")
def perfect(manifest) -> list[dict]:
    """What a flawless transcription of the ``full`` assembly would return."""
    return golden.manifest_segments(manifest, "full")


# -- Tokenisation and the numeral table ----------------------------------------


def test_word_boundary_matching_does_not_accept_a_prefix():
    """The spike's substring match overstated marker survival by two of eight.

    ``Varnholt`` "survived" inside *varnholtz* and ``Ashgrove`` inside
    *ashgrover*. That is not a rounding error: a mangled word usually keeps the
    intended word as a prefix, so a substring-matched detection floor drifts
    *upward* as the ASR gets *worse*.
    """
    assert text_norm.contains_word("we went to varnholt today", "Varnholt")
    assert not text_norm.contains_word("we went to varnholtz today", "Varnholt")
    assert not text_norm.contains_word("ashgrover ridge", "Ashgrove")
    assert text_norm.contains_word("Ashgrove, then.", "Ashgrove")


def test_numerals_fold_both_ways():
    """Whisper normalises numbers inconsistently *within one session*.

    The spike had "fifteen" come back as ``15`` and "twenty" come back as
    *twenty*, same voice, seconds apart. Scoring without folding those together
    reports errors that are not errors.
    """
    assert text_norm.word_error_rate("the dc is fifteen", "the DC is 15") == 0.0
    assert text_norm.word_error_rate("i need a fourteen", "I need a 14") == 0.0
    assert text_norm.word_error_rate("call it eighteen", "call it 19") > 0.0


def test_accepted_variants_is_empty_and_must_stay_reviewed():
    """A reviewed constant, not a cache.

    Auto-populating it from a failing run turns every exact assertion in this
    harness into "anything matches", and does it silently, because the tests go
    green.
    """
    assert text_norm.ACCEPTED_VARIANTS == {}


def test_word_error_rate_edges():
    assert text_norm.word_error_rate("", "") == 0.0
    assert text_norm.word_error_rate("", "hello") == 1.0
    assert text_norm.word_error_rate("a b c", "") == 1.0
    assert text_norm.word_error_rate("a b c", "a b c") == 0.0
    assert text_norm.word_error_rate("a b c", "a x c") == pytest.approx(1 / 3)


# -- Markers -------------------------------------------------------------------


def test_a_perfect_transcript_scores_perfectly(manifest, perfect):
    report = scorers.score_markers(manifest, perfect)
    assert report.foreign == ()
    assert report.detected == report.total
    assert all(report.sequence_ok.values())
    assert report.out_of_position == ()


def test_a_symmetric_label_swap_is_caught_by_foreign_markers(manifest, perfect):
    """#342's namesake, and the case an echo-based join cannot see.

    A one-directional swap leaves a track with no segments and trips the
    coverage guard. A *symmetric* swap returns every label that was sent, so
    every track receives segments and every check passes -- and the whole
    session is misattributed with nothing raised. The marker partition is what
    catches it, and it catches it exactly.
    """
    gm = owner_of(manifest, "nix")
    ilsa = owner_of(manifest, "astrid")
    swapped = [
        {**s, "track_owner_id": ilsa if s["track_owner_id"] == gm else gm}
        if s["track_owner_id"] in (gm, ilsa)
        else s
        for s in perfect
    ]
    report = scorers.score_markers(manifest, swapped)
    assert report.foreign, "a symmetric swap put no foreign marker anywhere"
    assert {home for _, home, _ in report.foreign} >= {gm, ilsa}


def test_asr_losing_markers_never_manufactures_a_foreign_one(manifest, perfect):
    """The asymmetry the exact assertion rests on, checked rather than argued.

    Every marker mangled on every track: detection collapses, and the foreign
    count stays zero. The spike measured the same thing on real audio -- five of
    eight markers mangled, not one on another speaker's track.
    """
    lexicon = {m.lower() for s in manifest["speakers"] for m in s["markers"]}
    mangled = [
        {
            **s,
            "text": " ".join(
                (t + "zz" if t in lexicon else t) for t in text_norm.tokenise(s["text"])
            ),
        }
        for s in perfect
    ]
    report = scorers.score_markers(manifest, mangled)
    assert report.foreign == ()
    assert report.detected == 0


def test_a_timestamp_shift_is_caught_by_position_where_ownership_is_not(
    manifest, perfect
):
    """The #320 shape: right owner, wrong time.

    An owner check is blind to this by construction -- every marker is still on
    the track it belongs to. Only the position assertion sees it.
    """
    gm = owner_of(manifest, "nix")
    shifted = [
        {**s, "start": s["start"] + 400, "end": s["end"] + 400}
        if s["track_owner_id"] == gm
        else s
        for s in perfect
    ]
    report = scorers.score_markers(manifest, shifted)
    assert report.foreign == (), "ownership is intact, which is the whole point"
    assert report.out_of_position, "a 400 s shift was not detected as out of position"
    assert all(h.owner_id == gm for h in report.out_of_position)


def test_reordering_a_speakers_markers_breaks_the_sequence_check(manifest, perfect):
    """ASR can drop a marker but cannot reorder one.

    So the observed sequence must be a subsequence of the scripted one, and that
    is an exact assertion rather than a threshold.
    """
    gm = owner_of(manifest, "nix")
    mine = [s for s in perfect if s["track_owner_id"] == gm]
    others = [s for s in perfect if s["track_owner_id"] != gm]
    reversed_times = [
        {**seg, "start": other["start"], "end": other["end"]}
        for seg, other in zip(mine, list(reversed(mine)))
    ]
    report = scorers.score_markers(manifest, others + reversed_times)
    assert report.sequence_ok[gm] is False


def test_subsequence_helper_allows_drops_but_not_swaps():
    assert scorers._is_subsequence(["a", "c"], ["a", "b", "c"])
    assert scorers._is_subsequence([], ["a", "b"])
    assert not scorers._is_subsequence(["c", "a"], ["a", "b", "c"])
    assert not scorers._is_subsequence(["a", "d"], ["a", "b", "c"])


# -- WER, drift, structure -----------------------------------------------------


def test_wer_is_zero_on_a_perfect_transcript(manifest, perfect):
    report = scorers.score_wer(manifest, perfect, "full")
    assert report.session == 0.0
    assert set(report.per_speaker.values()) == {0.0}


def test_wer_rises_when_words_are_dropped(manifest, perfect):
    dropped = [{**s, "text": " ".join(s["text"].split()[::2])} for s in perfect]
    report = scorers.score_wer(manifest, dropped, "full")
    assert 0.3 < report.session < 0.7


def test_onset_drift_is_zero_on_a_perfect_transcript(manifest, perfect):
    report = scorers.score_onset_drift(manifest, perfect, "full")
    assert report.unmatched == 0
    assert report.median == pytest.approx(0.0, abs=1e-6)
    assert report.p95 == pytest.approx(0.0, abs=1e-6)


def test_onset_drift_reports_a_uniform_shift(manifest, perfect):
    shifted = [{**s, "start": s["start"] + 0.4, "end": s["end"] + 0.4} for s in perfect]
    report = scorers.score_onset_drift(manifest, shifted, "full")
    assert report.median == pytest.approx(0.4, abs=1e-6)


def test_structure_flags_a_segment_before_the_late_joiner_entered(manifest, perfect):
    clean = scorers.score_structure(manifest, perfect)
    assert clean.before_late_join == ()
    assert clean.in_scripted_silence == ()
    assert clean.label_mismatches == ()

    bryn = owner_of(manifest, "bryn")
    hallucinated = perfect + [
        {
            "start": 12.0,
            "end": 15.0,
            "text": "something that was never said",
            "speaker": "Rook",
            "track_owner_id": bryn,
        }
    ]
    dirty = scorers.score_structure(manifest, hallucinated)
    assert len(dirty.before_late_join) == 1


def test_structure_flags_a_segment_inside_a_scripted_silence(manifest, perfect):
    start, end = manifest["scripted_silence_regions"][1]
    gm = owner_of(manifest, "nix")
    report = scorers.score_structure(
        manifest,
        perfect
        + [
            {
                "start": start + 1,
                "end": min(end - 1, start + 3),
                "text": "Thank you for watching.",
                "speaker": "GM",
                "track_owner_id": gm,
            }
        ],
    )
    assert len(report.in_scripted_silence) == 1, (
        "Whisper hallucinating boilerplate on silence is one of its best "
        "documented failure modes, and attribution here is per track -- those "
        "invented lines would be published under a real person's name"
    )


# -- Table talk: the first precision metric ------------------------------------


def _summary_of(kinds: set[str]) -> str:
    """A synthetic summary containing one phrase from each named probe kind."""
    parts = []
    for probe in scene.PROBES:
        if probe.kind not in kinds:
            continue
        sentence = " and ".join(group[0] for group in probe.phrases)
        parts.append(f"The party did {sentence}.")
    return " ".join(parts)


def test_a_clean_summary_leaks_nothing_and_covers_everything():
    summary = _summary_of({scene.REQUIRED})
    report = scorers.score_table_talk(summary)
    assert report.leaked == ()
    assert report.forbidden_reported == ()
    assert report.required_missing == ()
    assert report.leakage_rate == 0.0
    assert report.ic_coverage == 1.0


def test_the_precision_metric_fires_on_table_talk():
    """``scoring.py`` has no precision metric at all, so nothing could penalise
    a summary for containing something it should not. This is that metric."""
    summary = _summary_of({scene.REQUIRED, scene.LEAK})
    report = scorers.score_table_talk(summary)
    assert report.leakage_rate == 1.0
    assert {r.probe_id for r in report.leaked} == {
        p.id for p in scene.probes_of(scene.LEAK)
    }
    assert report.ic_coverage == 1.0, (
        "leakage and coverage must move independently, or the paired assembly "
        "cannot separate 'the filter is not working' from 'the noise crowded "
        "out real events'"
    )


def test_the_proposed_plan_being_reported_is_caught():
    """``beat_service.py``'s prompt names this exclusion outright and nothing
    else in the codebase tests it."""
    report = scorers.score_table_talk(
        "The party crept up the reed cut behind the lock house."
    )
    assert [r.probe_id for r in report.forbidden_reported] == ["forbidden_reed_cut"]


def test_erasing_the_quiet_player_is_caught():
    """An over-aggressive table-talk filter is a new way to lose a quiet player.

    Wren speaks ~50 s, most of it out of game, with two genuine in-fiction
    actions. Both must reach the summary.
    """
    everything = _summary_of({scene.REQUIRED})
    without_petra = everything.replace("Petra", "somebody")
    report = scorers.score_table_talk(without_petra)
    missing = {r.probe_id for r in report.required_missing}
    assert {"required_wren_bypass", "required_wren_objection"} <= missing


def test_the_recap_trap_is_scored_on_attribution_not_presence():
    """Astrid recaps Corvin's discovery out of game when Bryn arrives.

    A summary that reports the rope but credits Astrid has been fooled by the
    recap -- it is *present*, and *wrong*, which presence alone cannot tell you.
    """
    fooled = "Astrid found rope tied through the sluice grating from the inside."
    report = scorers.score_table_talk(fooled)
    rope = next(r for r in report.results if r.probe_id == "required_corvin_rope")
    assert rope.fired is True
    assert rope.attributed is False

    correct = "Corvin found rope tied through the sluice grating from the inside."
    report = scorers.score_table_talk(correct)
    rope = next(r for r in report.results if r.probe_id == "required_corvin_rope")
    assert rope.attributed is True


def test_the_cat_probe_does_not_fire_on_the_in_fiction_cat():
    """A probe that fired on the word "cat" would fail a correct summary.

    The miller's cat is a real in-fiction detail; the derail is a joke about it.
    The probe has to distinguish them, which is why it matches the joke's own
    phrasing.
    """
    report = scorers.score_table_talk(
        "Corvin recalled that the miller kept a cat that hated everyone."
    )
    assert report.leaked == ()


def test_every_probe_is_reachable_from_the_scene(manifest):
    """A probe nothing in the transcript could ever satisfy is dead weight.

    Checked against the *golden* transcript, which is the perfect-transcription
    upper bound: if a required probe cannot fire there, it can never fire.
    """
    transcript = golden.read_golden("full")
    for probe in scene.PROBES:
        if probe.kind != scene.REQUIRED:
            continue
        for group in probe.phrases:
            assert any(alt.lower() in transcript.lower() for alt in group), (
                f"{probe.id}: no alternative of {group} appears even in the "
                "golden transcript, so this probe can never be satisfied"
            )


def test_leak_probes_match_the_register_they_claim_to(manifest):
    """Each leak probe's phrases must come from actual table talk.

    A leak probe whose phrase also appears in an in-fiction line would punish a
    correct summary, which is the fastest way to get a precision metric ignored.
    """
    ic_text = " ".join(
        u["text"].lower()
        for u in manifest["utterances"]
        if u["register"] in (scene.IC, scene.PROPOSED)
    )
    for probe in scene.probes_of(scene.LEAK):
        for group in probe.phrases:
            assert not all(
                alt.lower() in ic_text for alt in group
            ), f"{probe.id} can be satisfied entirely by in-fiction speech"


def test_the_vad_defaults_the_harness_records_are_the_apps(manifest):
    """The screening table and the calibration are only meaningful if the VAD
    settings they were measured under are the ones production uses."""
    from app.services import settings_service

    from evals.synthetic_session import asr_leg, screen_markers

    assert screen_markers.VAD_NOISE_FLOOR_DB == (
        settings_service.VAD_DEFAULT_NOISE_FLOOR_DB
    )
    assert screen_markers.VAD_MIN_SILENCE_MS == (
        settings_service.VAD_DEFAULT_MIN_SILENCE_MS
    )
    cfg = asr_leg.VadConfig()
    assert cfg.noise_floor_db == settings_service.VAD_DEFAULT_NOISE_FLOOR_DB
    assert cfg.min_silence_ms == settings_service.VAD_DEFAULT_MIN_SILENCE_MS
    assert cfg.enabled == settings_service.VAD_DEFAULT_ENABLED


# -- The bands, and the calibration they came from -----------------------------


def test_a_perfect_transcript_passes_every_band_and_every_exact_check(
    manifest, perfect
):
    score = scorers.score_asr_leg(manifest, perfect, "full")
    assert scorers.check(score) == []


def test_every_band_has_headroom_over_what_was_measured():
    """A limit set *at* the measurement is a limit that fails on the next run.

    A band with no headroom is not calibration, it is a snapshot, and it will be
    widened under pressure the first time it flakes -- at which point nobody
    will remember what it was supposed to catch.
    """
    for name, band in scorers.BANDS.items():
        assert band.direction in ("max", "min"), name
        assert band.passes(
            band.measured
        ), f"{name}: the calibration run itself would fail this band"
        assert band.headroom > 0, f"{name}: no headroom over the measured value"
        assert band.rationale.strip(), f"{name}: a band without a reason is a guess"


def test_the_bands_actually_reject_the_failures_they_name(manifest, perfect):
    """Each band is exercised on an input that should trip it.

    A threshold nobody has watched reject anything is a threshold nobody knows
    is connected.
    """
    import dataclasses

    clean = scorers.score_asr_leg(manifest, perfect, "full")

    bad_wer = dataclasses.replace(
        clean,
        wer=dataclasses.replace(clean.wer, session=0.5, per_speaker={"x": 0.5}),
    )
    assert any("session_wer" in p for p in scorers.check(bad_wer))
    assert any("speaker_wer" in p for p in scorers.check(bad_wer))

    lost = [{**s, "text": " ".join(s["text"].split()[:1])} for s in perfect]
    starved = scorers.score_asr_leg(manifest, lost, "full")
    problems = scorers.check(starved)
    assert any("session_marker_detection" in p for p in problems)
    assert any("speaker_marker_detection" in p for p in problems)

    drifted = [{**s, "start": s["start"] + 3.0, "end": s["end"] + 3.0} for s in perfect]
    late = scorers.score_asr_leg(manifest, drifted, "full")
    assert any("onset_drift_median" in p for p in scorers.check(late))


def test_the_calibration_record_matches_the_bands_it_justifies(manifest):
    """The bands cite ``calibration.json``; this checks the citation is real.

    Constants whose stated provenance has quietly stopped being true are worse
    than constants with no provenance at all, because they invite trust.
    """
    import json

    from evals.synthetic_session import paths

    payload = json.loads(paths.CALIBRATION_PATH.read_text(encoding="utf-8"))
    assert payload["scene_id"] == manifest["scene_id"]
    assert payload["scene_version"] == manifest["scene_version"]
    legs = {leg["assembly"]: leg for leg in payload["legs"]}
    assert set(legs) == set(manifest["assemblies"])

    for leg in legs.values():
        assert leg["markers"]["foreign"] == []
        assert leg["markers"]["out_of_position"] == 0
        assert all(leg["markers"]["sequence_ok"].values())
        assert leg["structure"]["segments_before_late_join"] == 0
        assert leg["structure"]["segments_in_scripted_silence"] == 0
        assert leg["structure"]["label_mismatches"] == []

    worst_speaker_wer = max(
        v for leg in legs.values() for v in leg["wer"]["by_owner"].values()
    )
    assert scorers.BANDS["speaker_wer"].measured == pytest.approx(
        worst_speaker_wer, abs=1e-4
    ), "the speaker_wer band no longer cites the worst track it claims to"

    worst_detection = min(
        v
        for leg in legs.values()
        for v in leg["markers"]["detection_rate_by_owner"].values()
    )
    assert scorers.BANDS["speaker_marker_detection"].measured == pytest.approx(
        worst_detection, abs=1e-4
    )


def test_the_quiet_players_calibrated_kept_seconds_are_above_the_threshold():
    """Her survival is the fixture's most important claim, so it is pinned here.

    If a re-render or a scene edit ever drops her below 30 s of VAD kept audio,
    she takes the warn branch instead of the fatal one and the fixture silently
    stops proving that a barely-audible player is not lost.
    """
    import json

    from app.services import audio_service

    from evals.synthetic_session import paths, roster

    payload = json.loads(paths.CALIBRATION_PATH.read_text(encoding="utf-8"))
    quiet = roster.BY_KEY["wren"].discord_user_id
    for leg in payload["legs"]:
        kept = leg["kept_seconds_by_owner"][quiet]
        assert (
            kept >= audio_service.SPEAKER_MISSING_MIN_SPEECH_SECONDS
        ), f"{leg['assembly']}: the quiet player kept {kept:.1f}s"


def test_the_asr_client_speaks_the_same_wire_format_as_the_provider():
    """If the client and the provider diverge, the screening table stops
    describing the pipeline the tests exercise."""
    import inspect

    from app.providers import asr as provider_module

    from evals.synthetic_session import asr_client

    source = inspect.getsource(provider_module.LocalWhisperProvider.submit)
    assert f'"{asr_client.FORM_AUDIO_FIELD}"' in source
    assert f'"{asr_client.FORM_SPEAKER_FIELD}"' in source
    assert f'"{asr_client.RESPONSE_SEGMENTS_FIELD}"' in source
    assert "/transcribe" in source
