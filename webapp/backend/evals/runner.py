"""Runs fixtures through a provider and scores the result (#349).

For every fixture: build ``SpeakerIdentity`` objects from it, ask the
provider for beats, validate them in code exactly as the app does
(``beat_service.validate_beats``), and render the validated beats
(``beat_service.render_beats_for_compose``). That rendering is handed to the
provider's ``compose`` step; when compose has nothing to offer (the stub),
the rendering itself is scored as the "summary" — see README.md for why that
is a meaningful thing to score at all.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.services import beat_service
from app.services import audio_service
from app.services.audio_service import (
    compact_transcript,
    estimate_tokens,
    split_transcript_windows,
)
from app.services.speaker_service import format_legend

from evals import scoring
from evals.fixtures import Fixture
from evals.providers import EvalProvider, NoStubBeatsError, StubProvider

DEFAULT_FIXTURE_DIR = Path(__file__).parent / "fixtures" / "synthetic"
RESULTS_PATH = Path(__file__).parent / "results" / "history.jsonl"

# Used when neither --context-tokens nor QB_EVAL_CONTEXT_TOKENS is given.
# Deliberately generous: fixtures are short session excerpts, not full
# multi-hour sessions, so this comfortably fits one in a single window.
DEFAULT_CONTEXT_TOKENS = 32_768

# Reserved headroom subtracted from the window budget for the instruction
# text wrapped around each excerpt (mirrors audio_service's own margin).
_PROMPT_OVERHEAD_TOKENS = 512


@dataclass(frozen=True)
class FixtureRunResult:
    fixture_id: str
    provider: str
    model: str
    summary: str | None
    skipped_reason: str | None
    coverage: scoring.CoverageResult | None
    attribution: scoring.AttributionResult | None
    chronology: scoring.ChronologyResult | None
    beat_validation: scoring.BeatValidationResult | None

    coverage_in_beats: scoring.CoverageResult | None = None
    """Coverage scored against the *verified beats*, before compose ran.

    `coverage` says how many known events reached the summary a GM reads.
    This says how many got as far as being found and validated. The gap
    between them is what compose dropped, and the two need opposite fixes: an
    event that was never extracted cannot be recovered by tuning compose, and
    one that was extracted, verified, and then left out of the prose will not
    be recovered by extracting harder.

    Free to compute — `score_coverage` is pure code and the rendering already
    exists — so it is always measured rather than hidden behind a flag.
    """


def _build_header(fixture: Fixture) -> str:
    legend = format_legend(list(fixture.identities))
    return f"Campaign: {fixture.title}\n\n{legend}"


async def _gather_beats(
    provider: EvalProvider,
    header: str,
    transcript: str,
    context_tokens: int,
    identities: list,
) -> list:
    """Windowing, extraction, validation and merging — all production code.

    This used to be its own copy of the loop. That is precisely how a fix to
    the real pipeline once measured as doing nothing (#423): the harness never
    executed it. Now the only thing that differs is where the beats come from,
    which means the adaptive pass count and the dedupe rule are measured as the
    pipeline actually runs them rather than as the harness remembers them.
    """
    budget = max(1, context_tokens - estimate_tokens(header) - _PROMPT_OVERHEAD_TOKENS)
    windows = split_transcript_windows(transcript, budget)
    return await audio_service.gather_validated_beats(
        windows,
        header,
        extract=provider.get_beats,
        transcript=transcript,
        identities=identities,
    )


async def run_fixture(
    fixture: Fixture, provider: EvalProvider, context_tokens: int
) -> FixtureRunResult:
    """Run one fixture through *provider* and score the result.

    Never branches on the provider's type: a fixture with nothing for the
    stub to return is detected by catching ``NoStubBeatsError`` (which only
    ``StubProvider`` ever raises), and whether prose was actually composed or
    the validated beat rendering is being scored instead is decided by
    whether ``provider.compose`` returned ``None`` — not by which provider
    this is.
    """
    header = _build_header(fixture)

    try:
        transcript = compact_transcript(fixture.transcript)
        validations = await _gather_beats(
            provider, header, transcript, context_tokens, list(fixture.identities)
        )
    except NoStubBeatsError as exc:
        return FixtureRunResult(
            fixture_id=fixture.id,
            provider=provider.name,
            model=provider.model_name,
            summary=None,
            skipped_reason=str(exc),
            coverage=None,
            attribution=None,
            chronology=None,
            beat_validation=None,
        )

    rendered = beat_service.render_beats_for_compose(validations)

    compose_prompt = f"{header}Verified events, in order:\n{rendered}\n\nWrite the session summary now."
    summary = await provider.compose(compose_prompt)
    if summary is None:
        summary = rendered
    else:
        # The production dropped-event recovery, called rather than mirrored.
        # This harness re-implements the compose *sequence*, and the first time
        # a fix landed on the real one the harness measured it as doing nothing
        # — because it never ran it (#423). Anything the pipeline does to a
        # summary after composing it has to be reached from here or this stops
        # measuring the product.
        summary = await audio_service.recover_dropped_events(
            summary,
            validations=validations,
            compose_prompt=compose_prompt,
            compose=provider.compose,
        )

    return FixtureRunResult(
        fixture_id=fixture.id,
        provider=provider.name,
        model=provider.model_name,
        summary=summary,
        skipped_reason=None,
        coverage=scoring.score_coverage(fixture.events, summary),
        attribution=scoring.score_attribution(fixture.events, summary),
        chronology=scoring.score_chronology(fixture.events, summary),
        beat_validation=scoring.score_beat_validation(validations),
        coverage_in_beats=scoring.score_coverage(fixture.events, rendered),
    )


def make_provider(
    kind: str, fixture: Fixture, live_provider: EvalProvider | None
) -> EvalProvider:
    if kind == "stub":
        return StubProvider(fixture.stub_beats)
    if live_provider is None:
        raise ValueError(
            "provider kind 'live' requires a configured LiveProvider instance"
        )
    return live_provider


async def run_all(
    fixtures: list[Fixture],
    *,
    provider_kind: str,
    context_tokens: int,
    live_provider: EvalProvider | None = None,
) -> list[FixtureRunResult]:
    results: list[FixtureRunResult] = []
    for fixture in fixtures:
        provider = make_provider(provider_kind, fixture, live_provider)
        results.append(await run_fixture(fixture, provider, context_tokens))
    return results


# ── Reporting ──────────────────────────────────────────────────────────────


def _fmt(value: float | None) -> str:
    return f"{value:.3f}" if value is not None else "n/a"


def render_report(results: list[FixtureRunResult]) -> str:
    """Render a readable per-fixture table plus totals. Pure and deterministic —
    no timestamps or other non-reproducible content, so two runs over the
    same fixtures with the stub provider render identical text."""
    header = (
        f"{'fixture':<28} {'provider':<8} {'model':<12} {'coverage':>9} "
        f"{'attrib.':>8} {'chron.(tau)':>12} {'chron.(0-1)':>12} "
        f"{'beat val.':>10} {'cov.in beats':>13}"
    )
    lines = [header, "-" * len(header)]

    for result in results:
        if result.skipped_reason:
            lines.append(
                f"{result.fixture_id:<28} {result.provider:<8} {result.model:<12} "
                f"skipped: {result.skipped_reason}"
            )
            continue
        lines.append(
            f"{result.fixture_id:<28} {result.provider:<8} {result.model:<12} "
            f"{_fmt(result.coverage.score if result.coverage else None):>9} "
            f"{_fmt(result.attribution.score if result.attribution else None):>8} "
            f"{_fmt(result.chronology.tau if result.chronology else None):>12} "
            f"{_fmt(result.chronology.normalised if result.chronology else None):>12} "
            f"{_fmt(result.beat_validation.rate if result.beat_validation else None):>10}"
            f" {_fmt(result.coverage_in_beats.score if result.coverage_in_beats else None):>13}"
        )

    aggregates = aggregate_metrics(results)
    lines.append("-" * len(header))
    lines.append(
        f"{'TOTAL (mean over scored fixtures)':<28} {'':<8} {'':<12} "
        f"{_fmt(aggregates['coverage']):>9} "
        f"{_fmt(aggregates['attribution']):>8} "
        f"{'':>12} "
        f"{_fmt(aggregates['chronology_normalised']):>12} "
        f"{_fmt(aggregates['beat_validation_rate']):>10}"
    )
    skipped = sum(1 for r in results if r.skipped_reason)
    if skipped:
        lines.append(f"({skipped} fixture(s) skipped — see rows above)")
    return "\n".join(lines)


def _mean(values: list[float]) -> float | None:
    filtered = [v for v in values if v is not None]
    return sum(filtered) / len(filtered) if filtered else None


def aggregate_metrics(results: list[FixtureRunResult]) -> dict[str, float | None]:
    """Mean of each metric across every fixture that was actually scored.

    A fixture skipped for lacking ``stub_beats`` contributes nothing to any
    aggregate — it was never scored, not scored as zero.
    """
    scored = [r for r in results if r.skipped_reason is None]
    return {
        "coverage": _mean(
            [
                r.coverage.score
                for r in scored
                if r.coverage and r.coverage.score is not None
            ]
        ),
        "attribution": _mean(
            [
                r.attribution.score
                for r in scored
                if r.attribution and r.attribution.score is not None
            ]
        ),
        "chronology_normalised": _mean(
            [
                r.chronology.normalised
                for r in scored
                if r.chronology and r.chronology.normalised is not None
            ]
        ),
        "beat_validation_rate": _mean(
            [
                r.beat_validation.rate
                for r in scored
                if r.beat_validation and r.beat_validation.rate is not None
            ]
        ),
    }


def check_thresholds(
    aggregates: dict[str, float | None],
    *,
    fail_under_coverage: float | None = None,
    fail_under_attribution: float | None = None,
    fail_under_chronology: float | None = None,
    fail_under_beat_validation: float | None = None,
) -> list[str]:
    """Return breach messages for any threshold the mean aggregate falls below.

    Chronology is checked on the **normalised** (0-1) scale so all four
    thresholds share the same range — pass the same 0-1 numbers you would for
    coverage or attribution.
    """
    checks = [
        ("coverage", fail_under_coverage),
        ("attribution", fail_under_attribution),
        ("chronology_normalised", fail_under_chronology),
        ("beat_validation_rate", fail_under_beat_validation),
    ]
    breaches: list[str] = []
    for key, threshold in checks:
        if threshold is None:
            continue
        value = aggregates.get(key)
        if value is None:
            breaches.append(
                f"{key}: no scored fixture produced a measurable value to check "
                f"against threshold {threshold:.3f}"
            )
            continue
        if value < threshold:
            breaches.append(
                f"{key}: mean {value:.3f} is below the required {threshold:.3f}"
            )
    return breaches


# ── History recording ──────────────────────────────────────────────────────


def to_history_records(
    results: list[FixtureRunResult], *, git_sha: str, timestamp: str
) -> list[dict]:
    """One JSON-able dict per *scored* fixture, for appending to history.jsonl.

    A skipped fixture has nothing worth recording — there is no score.
    """
    records = []
    for r in results:
        if r.skipped_reason:
            continue
        records.append(
            {
                "timestamp": timestamp,
                "git_sha": git_sha,
                "fixture_id": r.fixture_id,
                "provider": r.provider,
                "model": r.model,
                "coverage": r.coverage.score if r.coverage else None,
                "attribution": r.attribution.score if r.attribution else None,
                "chronology_tau": r.chronology.tau if r.chronology else None,
                "chronology_normalised": r.chronology.normalised
                if r.chronology
                else None,
                "beat_validation_rate": r.beat_validation.rate
                if r.beat_validation
                else None,
            }
        )
    return records


def append_history(records: list[dict], path: Path = RESULTS_PATH) -> None:
    """Append *records* to *path*, one JSON object per line. Never rewrites
    existing history — only ever opened in append mode."""
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for record in records:
            fh.write(json.dumps(record, sort_keys=True) + "\n")


def render_variance_report(runs: list[list[FixtureRunResult]]) -> str:
    """Render min/mean/max per metric per fixture across *runs*.

    Variance is a first-class output rather than something you discover by
    running the harness three times by hand and comparing (#423). A single run
    of a sampled pipeline is not a measurement: before greedy decoding landed,
    three runs over one real session put coverage anywhere between 0.091 and
    0.727, so any two of them could have supported opposite conclusions about
    whether a change helped.

    The spread column is what to read. A number that moves more between
    identical runs than it moved after your change has not told you anything
    about your change.
    """
    if not runs:
        return "no runs"

    by_fixture: dict[str, list[FixtureRunResult]] = {}
    for run in runs:
        for result in run:
            by_fixture.setdefault(result.fixture_id, []).append(result)

    header = (
        f"{'fixture':<24} {'metric':<16} {'n':>3} {'min':>8} {'mean':>8} "
        f"{'max':>8} {'spread':>8}"
    )
    lines = [f"Variance across {len(runs)} run(s)", header, "-" * len(header)]

    getters = (
        ("coverage", lambda r: r.coverage.score if r.coverage else None),
        (
            "cov.in beats",
            lambda r: r.coverage_in_beats.score if r.coverage_in_beats else None,
        ),
        ("attribution", lambda r: r.attribution.score if r.attribution else None),
        ("chronology(tau)", lambda r: r.chronology.tau if r.chronology else None),
        (
            "beat validation",
            lambda r: r.beat_validation.rate if r.beat_validation else None,
        ),
    )

    for fixture_id, results in by_fixture.items():
        for name, get in getters:
            values = [v for v in (get(r) for r in results) if v is not None]
            if not values:
                lines.append(
                    f"{fixture_id:<24} {name:<16} {0:>3} "
                    f"{'n/a':>8} {'n/a':>8} {'n/a':>8} {'n/a':>8}"
                )
                continue
            lo, hi = min(values), max(values)
            mean = sum(values) / len(values)
            lines.append(
                f"{fixture_id:<24} {name:<16} {len(values):>3} "
                f"{lo:>8.3f} {mean:>8.3f} {hi:>8.3f} {hi - lo:>8.3f}"
            )
    return "\n".join(lines)
