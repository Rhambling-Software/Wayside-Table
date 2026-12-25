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

pytestmark = pytest.mark.synthetic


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
    report = scorers.score_markers(manifest, perfect, "full")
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
    report = scorers.score_markers(manifest, swapped, "full")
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
    report = scorers.score_markers(manifest, mangled, "full")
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
    report = scorers.score_markers(manifest, shifted, "full")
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
    report = scorers.score_markers(manifest, others + reversed_times, "full")
    assert report.sequence_ok[gm] is False


# -- The denominator is the assembly's own script (#506) -----------------------


def _two_line_manifest() -> dict:
    """One speaker, two lines, one marker each -- and one of them is table talk.

    Small enough that the denominator can be read off by eye, which is the
    point: the real manifest's four excluded occurrences are correct but are
    not something a reader can verify without a script.
    """
    return {
        "assemblies": {
            "full": {"registers": ["ic", "ooc"]},
            "ic_only": {"registers": ["ic"]},
        },
        "speakers": [{"discord_user_id": "1", "markers": ["Halloway", "Marlgate"]}],
        "utterances": [
            {
                "id": "u0",
                "speaker": "nix",
                "discord_user_id": "1",
                "register": "ic",
                "start_s": 10.0,
                "speech_start_s": 10.0,
                "text": "we reach Halloway by dusk",
                "markers": ["Halloway"],
                "marker_indices": [0],
            },
            {
                "id": "u1",
                "speaker": "nix",
                "discord_user_id": "1",
                "register": "ooc",
                "start_s": 30.0,
                "speech_start_s": 30.0,
                "text": "hold on, is Marlgate the one from last week",
                "markers": ["Marlgate"],
                "marker_indices": [0],
            },
        ],
    }


def test_a_marker_spoken_only_out_of_character_leaves_the_ic_denominator():
    """The bug: ``ic_only`` was scored over the whole manifest's markers.

    ``ic_only`` renders no out-of-character audio, so a marker spoken only
    there could not be transcribed by any transcriber. Counting it as a miss
    understated the assembly and, worse, made part of the gap between the two
    assemblies arithmetic rather than a measurement of the ASR.
    """
    manifest = _two_line_manifest()
    ic_segments = [
        {
            "start": 10.0,
            "end": 14.0,
            "text": "we reach Halloway by dusk",
            "speaker": "GM",
            "track_owner_id": "1",
        }
    ]

    ic = scorers.score_markers(manifest, ic_segments, "ic_only")

    assert (ic.detected, ic.total) == (1, 1)
    assert ic.session_detection_rate == 1.0
    # And it says which occurrence it left out, so the smaller denominator is
    # readable rather than something to be inferred from a rate that moved.
    assert [(e.marker, e.register) for e in ic.excluded] == [("Marlgate", "ooc")]


def test_the_full_assembly_still_counts_every_scripted_marker():
    """The half that must not move. ``full`` renders every register, so its
    denominator is the whole script and the committed calibration figures for
    it still mean what they said."""
    manifest = _two_line_manifest()
    ic_segments = [
        {
            "start": 10.0,
            "end": 14.0,
            "text": "we reach Halloway by dusk",
            "speaker": "GM",
            "track_owner_id": "1",
        }
    ]

    full = scorers.score_markers(manifest, ic_segments, "full")

    assert (full.detected, full.total) == (1, 2)
    assert full.session_detection_rate == 0.5
    assert full.excluded == ()


def test_the_committed_scene_excludes_four_occurrences_from_ic_only(manifest):
    """The same claim against the real fixture, so the numbers in the README
    and in the band rationales are checked rather than asserted in prose."""
    full = scorers.score_markers(manifest, [], "full")
    ic = scorers.score_markers(manifest, [], "ic_only")

    assert full.total == 54
    assert full.excluded == ()
    assert ic.total == 50
    assert {e.register for e in ic.excluded} == {"ooc", "meta"}
    assert len(ic.excluded) == 4


def test_a_flawless_ic_only_transcript_can_now_reach_100_percent(manifest):
    """The consequence, stated as the thing a reader would check.

    A perfect transcription of the ``ic_only`` audio used to score 50/54 —
    92.6% — with the missing four being lines that assembly does not contain.
    A metric whose ceiling is unreachable cannot say how far from the ceiling a
    real run is, which is the whole job of a detection rate.
    """
    report = scorers.score_markers(
        manifest, golden.manifest_segments(manifest, "ic_only"), "ic_only"
    )

    assert (report.detected, report.total) == (50, 50)
    assert report.session_detection_rate == 1.0
    assert report.foreign == ()
    assert all(report.sequence_ok.values())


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


def test_the_bands_describe_the_control_and_the_record_says_so(manifest):
    """Every band cites ``legs``; ``legs`` has to be the un-biased run.

    Before #502 the leg could not pass a vocabulary, so this was true by
    inability. It is now a choice, and a choice nobody wrote down is a choice
    somebody undoes: re-recording ``--vocabulary markers`` into ``legs`` would
    move ``session_marker_detection``'s measured figure from 64.8% to 88.9% and
    silently re-derive a floor meant to catch a *broken* pipeline from a run
    with the mitigation turned on.
    """
    import json

    from evals.synthetic_session import paths

    payload = json.loads(paths.CALIBRATION_PATH.read_text(encoding="utf-8"))
    for leg in payload["legs"]:
        assert leg["run"]["vocabulary_mode"] == "none"
        assert leg["run"]["vocabulary_terms"] == 0


def test_the_recorded_vocabulary_runs_show_the_effect_they_are_cited_for(manifest):
    """The #355 measurement, pinned as a record rather than as a rerun.

    The run itself needs a GPU and 6 minutes, so what is asserted here is that
    the committed evidence still says what the README and the issue quote it as
    saying -- the same contract as
    ``test_the_calibration_record_matches_the_bands_it_justifies``.
    """
    import json

    from evals.synthetic_session import paths

    payload = json.loads(paths.CALIBRATION_PATH.read_text(encoding="utf-8"))
    control = {leg["assembly"]: leg for leg in payload["legs"]}
    variants = payload["vocabulary_legs"]
    assert "markers" in variants, "the #355 comparison run is missing"

    for mode, legs in variants.items():
        assert {leg["assembly"] for leg in legs} == set(manifest["assemblies"])
        for leg in legs:
            base = control[leg["assembly"]]
            assert leg["run"]["vocabulary_mode"] == mode
            assert leg["run"]["vocabulary_terms"] > 0

            # The headline. Bias raised marker recall in every assembly and
            # every mode measured; a record that stopped saying so would mean
            # the vocabulary stopped reaching the model.
            assert (
                leg["markers"]["session_detection_rate"]
                > base["markers"]["session_detection_rate"]
            ), f"{mode}/{leg['assembly']}: no lift"

            # The finding that licenses ``foreign_markers == 0`` staying exact.
            # Every speaker's markers were in every speaker's prompt, so the
            # model was offered the chance to put one on the wrong track.
            assert leg["markers"]["foreign"] == []
            assert leg["markers"]["out_of_position"] == 0
            assert leg["structure"]["label_mismatches"] == []

            # WER is the tripwire for prompt echo: a model that started
            # reciting its initial_prompt would insert words by the dozen.
            assert leg["wer"]["session"] <= base["wer"]["session"] + 0.005

            # Vocabulary cannot move VAD -- it is decided by ffmpeg before a
            # byte is sent. Identical kept seconds is what makes the two runs
            # a comparison of the same audio rather than of two sessions.
            assert leg["kept_seconds_by_owner"] == base["kept_seconds_by_owner"]


def test_the_quiet_players_calibrated_kept_seconds_are_above_the_threshold():
    """Her survival is the fixture's most important claim, so it is pinned here.

    If a re-render or a scene edit ever drops her below 30 s of VAD kept audio,
    she takes the warn branch instead of the fatal one and the fixture silently
    stops proving that a barely-audible player is not lost.
    """
    import json

    from app.services import transcript_assembly

    from evals.synthetic_session import paths, roster

    payload = json.loads(paths.CALIBRATION_PATH.read_text(encoding="utf-8"))
    quiet = roster.BY_KEY["wren"].discord_user_id
    for leg in payload["legs"]:
        kept = leg["kept_seconds_by_owner"][quiet]
        assert (
            kept >= transcript_assembly.SPEAKER_MISSING_MIN_SPEECH_SECONDS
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


# -- The ASR leg's configuration (#502) ---------------------------------------
#
# The leg used to call ``transcribe_with_optional_vad`` with four positional
# arguments and nothing else, so every number in ``calibration.json`` was
# measured with vocabulary bias off against a server that honours it -- and
# nothing said so. These tests pin the two halves of the fix: the terms are
# assembled from the manifest rather than typed out, and they actually reach
# the production call.


def test_the_marker_vocabulary_is_every_screened_marker_exactly_once(manifest):
    """The union across speakers, deduplicated, in manifest order.

    Per-speaker lists would be a pipeline nobody can build: the wiki knows the
    campaign's proper nouns, not who is about to say which. Handing every
    speaker every marker is also what makes ``foreign_markers == 0`` worth
    asserting on a biased run -- the model is now *offered* the chance to put
    Corvin's names on Petra's track.
    """
    from evals.synthetic_session import asr_leg

    terms = asr_leg.marker_vocabulary(manifest)
    flat = [m for s in manifest["speakers"] for m in (s.get("markers") or [])]

    assert terms == list(dict.fromkeys(flat))
    assert len(terms) == len(set(terms)) == len(flat), "markers are private per speaker"
    assert terms == sorted(terms, key=flat.index)


def test_the_whole_marker_list_fits_inside_what_the_adapter_will_send(manifest):
    """A truncated list would make the comparison a lie about which terms lost.

    ``LocalWhisperProvider.submit`` slices to ``max_vocabulary_terms`` before
    joining, so a fixture with more markers than the cap would bias the model
    toward a prefix while the report claimed the whole lexicon.
    """
    from app.providers.asr import _LOCAL_MAX_VOCABULARY_TERMS

    from evals.synthetic_session import asr_leg

    assert len(asr_leg.marker_vocabulary(manifest)) <= _LOCAL_MAX_VOCABULARY_TERMS


def test_resolve_vocabulary_covers_its_three_modes(manifest, tmp_path):
    from evals.synthetic_session import asr_leg

    assert asr_leg.resolve_vocabulary("none", manifest) == ("none", [])
    mode, terms = asr_leg.resolve_vocabulary("markers", manifest)
    assert mode == "markers"
    assert terms == asr_leg.marker_vocabulary(manifest)

    listing = tmp_path / "terms.txt"
    listing.write_text(
        "# a comment\nGreymarch\n\n  Ashen Covenant  \nGreymarch\n", encoding="utf-8"
    )
    mode, terms = asr_leg.resolve_vocabulary(f"file:{listing}", manifest)
    assert mode == "file:terms.txt"
    assert terms == ["Greymarch", "Ashen Covenant"]

    with pytest.raises(ValueError):
        asr_leg.resolve_vocabulary("markers-ish", manifest)


def _stub_the_audio_path(monkeypatch, captured):
    """Everything ``run_leg`` calls except the one call under test."""
    from app.services import audio_service, recorded_tracks, transcript_assembly

    from evals.synthetic_session import asr_leg

    async def fake_transcribe(tracks, endpoint, api_key, cfg, *args, **kwargs):
        captured.update(kwargs)
        return [], 0.0, 0.0

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", fake_transcribe)
    monkeypatch.setattr(
        recorded_tracks, "drop_silent_tracks", lambda tracks: (tracks, [])
    )
    monkeypatch.setattr(
        transcript_assembly, "derive_session_duration", lambda d: 1800.0
    )
    monkeypatch.setattr(
        transcript_assembly, "check_tracks_cover_session", lambda *a, **k: None
    )
    monkeypatch.setattr(
        transcript_assembly, "check_transcript_covers_session", lambda *a, **k: None
    )
    monkeypatch.setattr(
        transcript_assembly, "merge_attributed_transcript", lambda segs: ""
    )
    monkeypatch.setattr(asr_leg, "measure_vad_kept", lambda path, cfg: 0.0)


def test_the_leg_hands_provider_model_and_vocabulary_to_the_production_call(
    manifest, monkeypatch, tmp_path
):
    """This is #502 itself: the three settings the caller settles, forwarded.

    Asserted on the keyword arguments of the real function rather than on the
    transcript, because a leg that silently dropped them produced perfectly
    plausible output -- 72.2% marker detection -- and the only visible symptom
    was a number nobody could reproduce with bias on.
    """
    import asyncio

    from evals.synthetic_session import asr_leg

    captured: dict = {}
    _stub_the_audio_path(monkeypatch, captured)

    leg = asyncio.run(
        asr_leg.run_leg(
            tmp_path,
            manifest,
            "full",
            endpoint="http://asr.invalid",
            asr_provider="local_whisper",
            asr_model="large-v3-turbo",
            vocabulary=asr_leg.marker_vocabulary(manifest),
            vocabulary_mode="markers",
        )
    )

    assert captured["asr_provider"] == "local_whisper"
    assert captured["asr_model"] == "large-v3-turbo"
    assert captured["vocabulary"] == tuple(asr_leg.marker_vocabulary(manifest))
    assert leg.vocabulary_mode == "markers"
    assert leg.vocabulary == tuple(asr_leg.marker_vocabulary(manifest))


def test_the_leg_defaults_to_no_bias_and_no_named_provider(
    manifest, monkeypatch, tmp_path
):
    """The control has to be the pipeline with nothing configured.

    ``asr_provider=None`` is what makes ``resolve_asr_provider`` sniff, which
    is what a self-hoster who has set nothing gets. Passing ``""`` instead
    would still sniff, but only by accident of a falsy check.
    """
    import asyncio

    from evals.synthetic_session import asr_leg

    captured: dict = {}
    _stub_the_audio_path(monkeypatch, captured)

    leg = asyncio.run(asr_leg.run_leg(tmp_path, manifest, "full", endpoint="http://x"))

    assert captured["vocabulary"] == ()
    assert captured["asr_provider"] is None
    assert captured["asr_model"] == ""
    assert leg.vocabulary_mode == "none"


def test_the_artifact_stem_keeps_a_biased_run_off_the_controls_files():
    from evals.synthetic_session import asr_leg

    assert asr_leg.artifact_stem("full", "none") == "full"
    assert asr_leg.artifact_stem("full", "markers") == "full.vocab-markers"
    assert asr_leg.artifact_stem("ic_only", "file:t.txt") == "ic_only.vocab-file_t.txt"


def test_the_cli_passes_its_three_new_flags_through_to_the_leg(monkeypatch):
    """CLI plumbing, with no server and no audio.

    Both directions are asserted: the flags that were given, and the default,
    which has to stay exactly what the calibration run measured or the control
    stops being a control.
    """
    from evals.synthetic_session import __main__ as cli
    from evals.synthetic_session import asr_client, asr_leg, scorers

    calls: list[dict] = []

    def fake_run(assembly, out, **kwargs):
        calls.append({"assembly": assembly, **kwargs})
        return asr_leg.LegResult(
            assembly=assembly,
            segments=[],
            transcript="",
            kept_seconds={},
            original_seconds=0.0,
            total_kept_seconds=0.0,
            silent_dropped=[],
            elapsed_s=0.0,
            asr_provider=kwargs.get("asr_provider") or "",
            asr_model=kwargs.get("asr_model") or "",
            vocabulary_mode=kwargs.get("vocabulary_mode", "none"),
            vocabulary=tuple(kwargs.get("vocabulary") or ()),
        )

    monkeypatch.setattr(asr_client, "is_reachable", lambda endpoint: True)
    monkeypatch.setattr(asr_leg, "run", fake_run)
    monkeypatch.setattr(scorers, "check", lambda score, kept=None: [])
    monkeypatch.delenv("QB_SYNTH_ASR_PROVIDER", raising=False)
    monkeypatch.delenv("QB_SYNTH_ASR_MODEL", raising=False)

    assert (
        cli.main(
            [
                "asr-leg",
                "--assembly",
                "full",
                "--vocabulary",
                "markers",
                "--asr-provider",
                "local_whisper",
                "--asr-model",
                "large-v3-turbo",
            ]
        )
        == 0
    )
    assert calls[-1]["asr_provider"] == "local_whisper"
    assert calls[-1]["asr_model"] == "large-v3-turbo"
    assert calls[-1]["vocabulary_mode"] == "markers"
    assert len(calls[-1]["vocabulary"]) == 24

    calls.clear()
    assert cli.main(["asr-leg", "--assembly", "ic_only"]) == 0
    assert calls[-1]["vocabulary"] == []
    assert calls[-1]["vocabulary_mode"] == "none"
    assert calls[-1]["asr_provider"] == ""
    assert calls[-1]["asr_model"] == ""


def test_the_cli_reads_its_provider_and_model_defaults_from_the_environment(
    monkeypatch,
):
    """So the docker run in README.md is a matter of -e flags."""
    from evals.synthetic_session import __main__ as cli

    monkeypatch.setenv("QB_SYNTH_ASR_PROVIDER", "openai")
    monkeypatch.setenv("QB_SYNTH_ASR_MODEL", "whisper-1")
    parser = cli.build_parser()
    args = parser.parse_args(["asr-leg"])
    assert (args.asr_provider, args.asr_model) == ("openai", "whisper-1")
    assert args.vocabulary == "none"


def test_an_unreadable_vocabulary_file_stops_the_run_rather_than_biasing_nothing(
    monkeypatch, tmp_path
):
    """Falling back to no bias would silently turn the experiment into the
    control and record it under the wrong name."""
    from evals.synthetic_session import __main__ as cli
    from evals.synthetic_session import asr_client, asr_leg

    monkeypatch.setattr(asr_client, "is_reachable", lambda endpoint: True)
    monkeypatch.setattr(
        asr_leg, "run", lambda *a, **k: pytest.fail("the leg should not have run")
    )
    missing = tmp_path / "nope.txt"
    assert (
        cli.main(["asr-leg", "--assembly", "full", f"--vocabulary=file:{missing}"]) == 2
    )


def test_history_lines_carry_the_configuration_that_produced_the_numbers():
    """A marker-detection figure with no vocabulary mode next to it is not a
    measurement anybody can compare against another one."""
    from evals.synthetic_session import __main__ as cli

    record = {
        "assembly": "full",
        "segments": 367,
        "markers": {
            "total": 54,
            "detected": 39,
            "session_detection_rate": 0.7222,
            "detection_rate_by_owner": {"1": 0.75},
            "foreign": [],
            "sequence_ok": {"1": True},
            "out_of_position": 0,
        },
        "wer": {"session": 0.0373, "by_owner": {"1": 0.0213, "2": 0.0616}},
        "onset_drift": {
            "median": 0.068,
            "p95_abs": 2.107,
            "matched": 217,
            "unmatched": 1,
        },
        "structure": {
            "segments_before_late_join": 0,
            "segments_in_scripted_silence": 0,
            "label_mismatches": [],
        },
        "elapsed_s": 86.6,
        "run": {
            "vocabulary_mode": "markers",
            "vocabulary_terms": 24,
            "vocabulary": ["Halloway"],
            "asr_provider": "local_whisper",
            "asr_model": "(whatever the server has loaded)",
        },
    }
    (line,) = cli.asr_history_records([record], git_sha="abc1234", timestamp="t")

    assert line["leg"] == "asr"
    assert line["fixture_id"] == "synthetic-session-asr-full"
    assert line["vocabulary_mode"] == "markers"
    assert line["vocabulary_terms"] == 24
    assert line["provider"] == "local_whisper"
    assert line["marker_detection"] == 0.7222
    assert line["markers_detected"] == 39
    assert line["foreign_markers"] == 0
    assert line["worst_speaker_wer"] == 0.0616
    assert line["git_sha"] == "abc1234"


def test_a_biased_run_is_recorded_beside_the_control_not_over_it(monkeypatch, tmp_path):
    """``legs`` is what every band constant cites and what
    ``scorers._calibrated_kept`` reads. Recording an experiment into it would
    re-derive the thresholds from the experiment."""
    import json

    from evals.synthetic_session import __main__ as cli
    from evals.synthetic_session import paths

    target = tmp_path / "calibration.json"
    monkeypatch.setattr(paths, "CALIBRATION_PATH", target)

    manifest = {"scene_id": "s", "scene_version": 1}
    cli._record_calibration(
        [{"assembly": "full", "control": True}],
        endpoint="http://asr",
        health={},
        manifest=manifest,
        vocabulary_mode="none",
    )
    cli._record_calibration(
        [{"assembly": "full", "control": False}],
        endpoint="http://asr",
        health={},
        manifest=manifest,
        vocabulary_mode="markers",
    )

    cli._record_calibration(
        [{"assembly": "full", "control": False, "diluted": True}],
        endpoint="http://asr",
        health={},
        manifest=manifest,
        vocabulary_mode="file:realistic.txt",
    )

    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["legs"] == [{"assembly": "full", "control": True}]
    # Keyed by mode: two different lists are two different questions, and the
    # second must not answer over the first.
    assert payload["vocabulary_legs"] == {
        "markers": [{"assembly": "full", "control": False}],
        "file:realistic.txt": [{"assembly": "full", "control": False, "diluted": True}],
    }
    assert set(payload["recorded_at"]) == {
        "legs",
        "vocabulary_legs.markers",
        "vocabulary_legs.file:realistic.txt",
    }
