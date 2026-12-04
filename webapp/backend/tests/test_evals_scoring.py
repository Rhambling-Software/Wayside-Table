"""Tests for the golden-transcript accuracy eval harness's scorers (#349).

These test the scorers themselves, not just that the harness runs — a
silently wrong scorer would be worse than no harness at all, since it would
report a false "it got better" or "it got worse" with nobody the wiser.
"""

from __future__ import annotations

import asyncio
import math
from pathlib import Path

import pytest

from app.services import pronoun_context
from app.services.beat_service import Beat, BeatValidation
from evals import runner, scoring
from evals.fixtures import (
    FixtureCharacter,
    FixtureEvent,
    ForbiddenClaim,
    load_fixture,
    load_fixtures,
)
from evals.providers import StubProvider

SYNTHETIC_DIR = Path(__file__).parent.parent / "evals" / "fixtures" / "synthetic"


def _event(
    id: str,
    *,
    actors: tuple[str, ...] = (),
    window: tuple[str, str] = ("00:00:00", "00:00:10"),
    mentions: tuple[tuple[str, ...], ...] = (),
) -> FixtureEvent:
    return FixtureEvent(
        id=id,
        description="",
        actors=actors,
        window=window,
        evidence=(),
        mentions=mentions,
    )


def _forbidden(
    id: str, *, mentions: tuple[tuple[str, ...], ...] = ()
) -> ForbiddenClaim:
    return ForbiddenClaim(id=id, description="", mentions=mentions)


def _beat_validation(**overrides) -> BeatValidation:
    base = dict(
        t_start=0,
        t_end=10,
        actors=("Astrid",),
        kind="combat",
        summary="Astrid did something.",
        evidence=(0,),
        narrated=False,
    )
    base.update(overrides)
    problems = base.pop("problems", ())
    return BeatValidation(beat=Beat(**base), problems=problems)


# ── Coverage ───────────────────────────────────────────────────────────────


def test_coverage_requires_every_group_and_any_alternative_within_it():
    # Two groups; each has two alternatives. The summary satisfies the first
    # group via its second alternative and the second group via its first —
    # coverage must accept that combination, not require a specific one.
    event = _event("e1", mentions=(("critical", "crit"), ("ooze", "slime monster")))
    summary = "The party fought a crit against the ooze."
    result = scoring.score_coverage([event], summary)
    assert result.score == 1.0
    assert result.matched_event_ids == ("e1",)
    assert result.missed_event_ids == ()


def test_coverage_misses_when_one_group_has_no_alternative_present():
    event = _event("e1", mentions=(("critical", "crit"), ("ooze",)))
    summary = "The party fought bravely and won."  # neither group present
    result = scoring.score_coverage([event], summary)
    assert result.score == 0.0
    assert result.missed_event_ids == ("e1",)


def test_coverage_is_none_for_zero_events():
    result = scoring.score_coverage([], "anything")
    assert result.score is None
    assert result.total_events == 0


# ── Attribution ────────────────────────────────────────────────────────────


def test_attribution_passes_when_actor_shares_the_mention_sentence():
    event = _event("e1", actors=("Astrid",), mentions=(("critical", "crit"), ("ooze",)))
    summary = "Astrid landed a critical hit on the ooze. Fenwick cheered."
    result = scoring.score_attribution([event], summary)
    assert result.score == 1.0
    assert result.checks[0].ok is True
    assert result.checks[0].actor_found == "Astrid"


def test_attribution_fails_when_actor_is_in_a_different_sentence():
    event = _event("e1", actors=("Astrid",), mentions=(("critical", "crit"), ("ooze",)))
    # The mention (critical hit on the ooze) is in the first sentence; Astrid's
    # name only appears in the second, unrelated sentence.
    summary = "Someone landed a critical hit on the ooze. Astrid cheered from the back."
    result = scoring.score_attribution([event], summary)
    assert result.score == 0.0
    assert result.checks[0].ok is False
    assert result.checks[0].actor_found is None


def test_attribution_is_none_when_nothing_is_covered():
    event = _event("e1", actors=("Astrid",), mentions=(("critical",),))
    result = scoring.score_attribution([event], "Nothing relevant happened.")
    assert result.score is None
    assert result.checks == ()
    assert result.note is not None


# ── Chronology ─────────────────────────────────────────────────────────────


def test_chronology_perfect_order_is_tau_one():
    e1 = _event("e1", window=("00:00:10", "00:00:20"), mentions=(("first",),))
    e2 = _event("e2", window=("00:01:00", "00:01:10"), mentions=(("second",),))
    e3 = _event("e3", window=("00:02:00", "00:02:10"), mentions=(("third",),))
    summary = "first happened. then second happened. then third happened."
    result = scoring.score_chronology([e1, e2, e3], summary)
    assert result.tau == pytest.approx(1.0)
    assert result.normalised == pytest.approx(1.0)


def test_chronology_exact_reversal_is_tau_negative_one():
    e1 = _event("e1", window=("00:00:10", "00:00:20"), mentions=(("first",),))
    e2 = _event("e2", window=("00:01:00", "00:01:10"), mentions=(("second",),))
    e3 = _event("e3", window=("00:02:00", "00:02:10"), mentions=(("third",),))
    summary = "third happened. then second happened. then first happened."
    result = scoring.score_chronology([e1, e2, e3], summary)
    assert result.tau == pytest.approx(-1.0)
    assert result.normalised == pytest.approx(0.0)


def test_chronology_is_none_below_two_covered_events():
    e1 = _event("e1", window=("00:00:10", "00:00:20"), mentions=(("first",),))
    e2 = _event("e2", window=("00:01:00", "00:01:10"), mentions=(("never present",),))
    result = scoring.score_chronology([e1, e2], "first happened, nothing else.")
    assert result.tau is None
    assert result.normalised is None
    assert result.note is not None


def test_chronology_zero_covered_events_is_also_none():
    e1 = _event("e1", window=("00:00:10", "00:00:20"), mentions=(("absent",),))
    result = scoring.score_chronology([e1], "nothing matches at all.")
    assert result.tau is None
    assert result.normalised is None


def test_kendall_tau_b_handles_ties_without_dividing_by_zero():
    # x has a tie (two events share a window start second); this must not
    # raise ZeroDivisionError and must return a value in [-1, 1].
    tau = scoring._kendall_tau_b([0, 0, 10, 20], [0, 5, 10, 20])
    assert -1.0 <= tau <= 1.0
    assert math.isfinite(tau)


def test_kendall_tau_b_all_tied_on_one_side_returns_zero_not_crash():
    # Every x is identical -> denominator would be zero under the raw formula.
    tau = scoring._kendall_tau_b([5, 5, 5], [1, 2, 3])
    assert tau == 0.0


# ── Beat validation rate ───────────────────────────────────────────────────


def test_beat_validation_rate_is_none_not_zero_when_nothing_was_emitted():
    result = scoring.score_beat_validation([])
    assert result.rate is None
    assert result.valid_count == 0
    assert result.total_count == 0


def test_beat_validation_rate_counts_valid_over_total():
    validations = [
        _beat_validation(),
        _beat_validation(problems=("cites nothing",)),
    ]
    result = scoring.score_beat_validation(validations)
    assert result.rate == 0.5
    assert result.valid_count == 1
    assert result.total_count == 2
    assert len(result.problems) == 1


# ── Precision: claims the summary must not make (#586) ─────────────────────


def test_precision_is_one_when_no_forbidden_claim_appears():
    claims = [_forbidden("in-ironroot", mentions=(("in ironroot hold",),))]

    result = scoring.score_precision(claims, "The party took the east fork instead.")

    assert result.score == 1.0
    assert result.fired_claim_ids == ()
    assert result.clean_claim_ids == ("in-ironroot",)


def test_precision_falls_when_the_summary_makes_the_claim():
    claims = [_forbidden("in-ironroot", mentions=(("in ironroot hold",),))]

    result = scoring.score_precision(
        claims, "They spent the night in Ironroot Hold before moving on."
    )

    assert result.score == 0.0
    assert result.fired_claim_ids == ("in-ironroot",)


def test_any_alternative_in_a_group_fires_the_claim():
    """The whole point of groups: a claim is about meaning, not wording."""
    claims = [
        _forbidden(
            "reached-ironroot",
            mentions=(("arrived at ironroot hold", "reached ironroot hold"),),
        )
    ]

    for phrasing in (
        "The party arrived at Ironroot Hold at dusk.",
        "The party reached Ironroot Hold at dusk.",
    ):
        assert scoring.score_precision(claims, phrasing).score == 0.0


def test_a_claim_needs_every_group_before_it_fires():
    """Same rule as coverage, for the same reason — one matching rule, not two.

    "Ironroot Hold" alone is fine: the session discusses it. It is only a false
    claim when combined with having gone there.
    """
    claims = [
        _forbidden(
            "reached-ironroot",
            mentions=(("ironroot hold",), ("arrived", "reached", "entered")),
        )
    ]

    kept = scoring.score_precision(
        claims, "They could see Ironroot Hold from the road."
    )
    fired = scoring.score_precision(
        claims, "They reached Ironroot Hold before nightfall."
    )

    assert kept.score == 1.0
    assert fired.score == 0.0


def test_precision_is_none_when_the_fixture_pins_nothing():
    """Not measured, which is not the same as a clean pass.

    Scoring an unpinned fixture as 1.0 would let the mean rise as fixtures
    *without* the check were added — the aggregate excludes None for that
    reason.
    """
    result = scoring.score_precision([], "Anything at all.")

    assert result.score is None
    assert result.total_claims == 0


def test_a_claim_with_no_usable_phrases_never_fires():
    """An unfinished fixture entry must not silently pass as evidence of
    anything — it cannot fire, and it is counted so the total shows it."""
    result = scoring.score_precision(
        [_forbidden("empty", mentions=((" ",),))], "Anything at all."
    )

    assert result.score == 1.0
    assert result.total_claims == 1


def test_precision_is_case_insensitive_like_every_other_matcher_here():
    claims = [_forbidden("in-ironroot", mentions=(("in ironroot hold",),))]

    assert scoring.score_precision(claims, "They stayed IN IRONROOT HOLD.").score == 0.0


# ── Runner determinism ─────────────────────────────────────────────────────


def test_runner_stub_output_is_deterministic_across_two_runs():
    fixtures = load_fixtures(SYNTHETIC_DIR)
    assert fixtures, "expected at least one synthetic fixture to exist"

    async def _run_once() -> str:
        results = await runner.run_all(
            fixtures, provider_kind="stub", context_tokens=runner.DEFAULT_CONTEXT_TOKENS
        )
        return runner.render_report(results)

    report_a = asyncio.run(_run_once())
    report_b = asyncio.run(_run_once())
    assert report_a == report_b


def test_stub_provider_raises_clean_error_when_fixture_has_no_stub_beats():
    provider = StubProvider(stub_beats=None)
    with pytest.raises(Exception):
        asyncio.run(provider.get_beats("prompt", window_index=0, total_windows=1))


# ── Synthetic fixtures match their own pinned expectations ──────────────────


@pytest.mark.parametrize(
    "fixture_path", sorted(SYNTHETIC_DIR.glob("*.json")), ids=lambda p: p.stem
)
def test_synthetic_fixture_matches_its_expected_scores(fixture_path):
    from evals.fixtures import load_fixture

    fixture = load_fixture(fixture_path)
    assert fixture.expected, f"{fixture.id} is missing an 'expected' block"

    result = asyncio.run(
        runner.run_fixture(
            fixture,
            StubProvider(fixture.stub_beats),
            context_tokens=runner.DEFAULT_CONTEXT_TOKENS,
        )
    )
    assert result.skipped_reason is None

    expected = fixture.expected
    assert result.coverage.score == pytest.approx(expected["coverage"])
    assert result.attribution.score == pytest.approx(expected["attribution"])
    assert result.chronology.tau == pytest.approx(expected["chronology_tau"])
    assert result.chronology.normalised == pytest.approx(
        expected["chronology_normalised"]
    )
    assert result.beat_validation.rate == pytest.approx(
        expected["beat_validation_rate"]
    )
    # Precision (#586) is the one metric that can fall when a summary grows, so
    # a fixture pinning forbidden claims must pin the number too — otherwise a
    # regression that starts asserting one of them changes no asserted value.
    if "precision" in expected:
        assert result.precision.score == pytest.approx(expected["precision"]), (
            f"precision {result.precision.score} != {expected['precision']}; "
            f"fired: {result.precision.fired_claim_ids}"
        )
    else:
        assert (
            not fixture.forbidden
        ), f"{fixture.id} pins forbidden claims but no expected precision"
    # Phrases the scored summary must not contain (#596). The four scorers are
    # all recall or correctness measures, so nothing in them can fail a summary
    # for saying something it should not; this is the one precision check a
    # synthetic fixture can pin, and it is optional.
    for phrase in expected.get("absent", ()):
        assert phrase.casefold() not in result.summary.casefold(), phrase
    # Pronouns (#1378): a fixture with characters pins its number, and one
    # without measures nothing.
    if "pronouns" in expected:
        assert fixture.characters, f"{fixture.id} pins pronouns but has no characters"
        assert result.pronouns.score == pytest.approx(expected["pronouns"])
        assert result.pronouns.correct == expected["pronouns_correct"]
        assert result.pronouns.slips == expected["pronouns_slips"]
    else:
        assert (
            not fixture.characters
        ), f"{fixture.id} has characters but no expected pronouns"
        assert result.pronouns.score is None


# ── Pronouns (#1378) ────────────────────────────────────────────────────────


def _chars(*pairs: tuple[str, str]) -> list[FixtureCharacter]:
    return [FixtureCharacter(name=n, pronouns=p) for n, p in pairs]


WREN = ("Wren Halloway", "they/them")
SABLE = ("Sable", "xe/xem/xyr/xyrs/xemself")


def test_pronouns_clean_they_them_scores_one():
    result = scoring.score_pronouns(
        _chars(WREN),
        "Wren Halloway picked the lock with their own tools. "
        "The lock gave way for them, and they went in.",
    )
    assert result.score == 1.0
    assert (result.correct, result.slips) == (3, 0)
    assert result.characters[0].slipping_sentences == ()


def test_pronouns_a_slip_to_he_is_counted_and_shown():
    result = scoring.score_pronouns(
        _chars(WREN),
        "Wren read the marks on the page. He worked out the number.\n"
        "Wren kept their own counsel.",
    )
    assert (result.correct, result.slips) == (1, 1)
    assert result.score == pytest.approx(0.5)
    evidence = result.characters[0]
    assert evidence.name == "Wren Halloway"
    assert evidence.slipping_sentences == ("He worked out the number.",)


def test_pronouns_a_mixed_set_accepts_either_family_and_refuses_a_third():
    result = scoring.score_pronouns(
        _chars(("Ottoline Marsh", "she/they")),
        "Ottoline smiled. She waved, and they left with her cloak. He stayed.",
    )
    assert (result.correct, result.slips) == (3, 1)


def test_pronouns_a_neopronoun_set_is_correct_and_they_is_a_slip():
    result = scoring.score_pronouns(
        _chars(SABLE),
        "Sable raised xyr lantern. Xe stepped forward, and they followed xem.",
    )
    # xyr, Xe, xem are Sable's; "they" is not.
    assert (result.correct, result.slips) == (3, 1)


def test_pronouns_a_neopronoun_is_not_a_slip_for_someone_else():
    result = scoring.score_pronouns(
        _chars(WREN, SABLE), "Wren watched as xe crossed the bridge."
    )
    assert (result.correct, result.slips) == (0, 1)


def test_pronouns_they_for_a_group_is_not_counted():
    result = scoring.score_pronouns(
        _chars(SABLE),
        "Sable led the party through the gate and they all cheered. "
        "Sable and Mirren spoke, and they agreed. "
        "Sable raised xyr hand.",
    )
    assert (result.correct, result.slips) == (1, 0)


def test_pronouns_a_sentence_naming_two_characters_counts_for_neither():
    result = scoring.score_pronouns(
        _chars(WREN, SABLE), "Wren and Sable agreed that he was right."
    )
    assert result.score is None
    assert (result.correct, result.slips) == (0, 0)


def test_pronouns_a_following_sentence_belongs_to_the_last_named_character():
    result = scoring.score_pronouns(
        _chars(WREN, SABLE),
        "Sable lit the lamp. Xe waited. Wren came in. She sat down. Xe stayed.",
    )
    # Xe: Sable's. She, Xe after Wren: both slips.
    assert (result.correct, result.slips) == (1, 2)


def test_pronouns_a_line_break_ends_the_carry_over():
    result = scoring.score_pronouns(
        _chars(WREN), "Wren opened the door.\nThe cook said she was late."
    )
    assert result.score is None


def test_pronouns_speech_in_quotes_is_ignored():
    result = scoring.score_pronouns(
        _chars(("Dax", "he/him")), 'Dax said "she is lost" and shrugged his shoulders.'
    )
    assert (result.correct, result.slips) == (1, 0)


def test_pronouns_none_without_characters_or_without_a_pronoun():
    assert scoring.score_pronouns([], "She went home.").score is None
    assert scoring.score_pronouns(_chars(WREN), "Wren went home.").score is None


def test_pronouns_an_unparsable_set_is_not_scored():
    result = scoring.score_pronouns(
        _chars(("Dax", "any"), WREN), "Dax shrugged. He left. Wren sat. They slept."
    )
    assert (result.correct, result.slips) == (1, 0)
    assert [c.name for c in result.characters] == ["Wren Halloway"]


def test_pronouns_evidence_is_clipped():
    long_sentence = "Wren " + "waited " * 60 + "and he left."
    result = scoring.score_pronouns(_chars(WREN), long_sentence)
    (clipped,) = result.characters[0].slipping_sentences
    assert len(clipped) <= 160


def test_the_pronoun_block_reaches_the_summariser_as_production_writes_it():
    from evals.runner import _build_header

    fixture = load_fixture(SYNTHETIC_DIR / "pronouns_neopronouns.json")
    header = _build_header(fixture)
    assert "Sable: xe/xem/xyr/xyrs/xemself (xe, xem, xyr, xyrs, xemself)" in header
    assert "Briar Quillfeather: fae/faer/faer/faers/faerself" in header
    assert pronoun_context.INSTRUCTION in header
    # After the legend, as summary_header puts it.
    assert header.index("Sable \u2014") < header.index(pronoun_context.HEADING)


def test_a_fixture_without_characters_has_the_header_it_always_had():
    from evals.runner import _build_header

    fixture = load_fixture(SYNTHETIC_DIR / "clean_run.json")
    assert fixture.characters == ()
    assert pronoun_context.HEADING not in _build_header(fixture)


def test_the_slipping_fixture_scores_low_on_pronouns_only():
    fixture = load_fixture(SYNTHETIC_DIR / "pronouns_they_slip.json")
    result = asyncio.run(
        runner.run_fixture(
            fixture,
            StubProvider(fixture.stub_beats),
            context_tokens=runner.DEFAULT_CONTEXT_TOKENS,
        )
    )
    assert result.pronouns.score == pytest.approx(2 / 3)
    assert result.coverage.score == 1.0
    assert result.attribution.score == 1.0
    assert result.beat_validation.rate == 1.0
    assert "He worked out" in result.pronouns.characters[0].slipping_sentences[0]


def test_pronouns_in_the_report_the_aggregate_and_the_history():
    fixtures = load_fixtures(SYNTHETIC_DIR)
    results = asyncio.run(
        runner.run_all(
            fixtures,
            provider_kind="stub",
            context_tokens=runner.DEFAULT_CONTEXT_TOKENS,
        )
    )
    report = runner.render_report(results)
    assert "pronouns" in report.splitlines()[0]

    # Mean over the three fixtures with characters: (2/3 + 1 + 1) / 3. The
    # fixtures without characters are left out, not averaged in as 1.0.
    aggregates = runner.aggregate_metrics(results)
    assert aggregates["pronouns"] == pytest.approx((2 / 3 + 1 + 1) / 3)

    records = {
        r["fixture_id"]: r
        for r in runner.to_history_records(results, git_sha="x", timestamp="t")
    }
    assert records["pronouns-they-slip"]["pronouns"] == pytest.approx(2 / 3)
    assert records["pronouns-they-slip"]["pronouns_slips"] == 1
    assert records["clean-run"]["pronouns"] is None


def test_fail_under_pronouns_is_checked_against_the_mean():
    aggregates = {"pronouns": 0.8}
    assert runner.check_thresholds(aggregates, fail_under_pronouns=0.7) == []
    (breach,) = runner.check_thresholds(aggregates, fail_under_pronouns=0.9)
    assert breach.startswith("pronouns: mean 0.800")
    (missing,) = runner.check_thresholds({"pronouns": None}, fail_under_pronouns=0.5)
    assert "no scored fixture" in missing


def test_fail_under_pronouns_flag_is_parsed_and_gates_the_exit_code(capsys):
    from evals.__main__ import main

    assert main(["--provider", "stub", "--fail-under-pronouns", "0.5"]) == 0
    assert main(["--provider", "stub", "--fail-under-pronouns", "0.99"]) == 1
    capsys.readouterr()


def test_stub_run_over_the_pronoun_fixtures_is_deterministic():
    directory = SYNTHETIC_DIR
    fixtures = [f for f in load_fixtures(directory) if f.id.startswith("pronouns-")]
    assert len(fixtures) == 3

    def _once() -> str:
        results = asyncio.run(
            runner.run_all(
                fixtures,
                provider_kind="stub",
                context_tokens=runner.DEFAULT_CONTEXT_TOKENS,
            )
        )
        return runner.render_report(results)

    assert _once() == _once()
