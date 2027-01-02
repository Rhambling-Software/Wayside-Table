"""CLI entry point: ``python -m evals`` (#349).

Run from ``webapp/backend`` (so both the ``app`` and ``evals`` packages are
importable), e.g.::

    python -m evals --provider stub
    python -m evals --fixtures evals/fixtures/private --provider stub
    python -m evals --provider live --record

See README.md for the full option list, the metric definitions, and how the
stub and live providers differ.
"""

from __future__ import annotations

import argparse
import os
import asyncio
import subprocess
import sys
from datetime import datetime, timezone

from app.models.campaign import SUMMARY_LENGTHS
from app.services.summary_style import STANDARD, SummaryStyle, clean_instructions
from evals.detail import render_detail_report
from evals.fixtures import load_fixtures
from evals.providers import LiveProvider, ProviderError
from evals.runner import (
    DEFAULT_CONTEXT_TOKENS,
    DEFAULT_FIXTURE_DIR,
    FixtureRunResult,
    aggregate_metrics,
    append_history,
    check_thresholds,
    render_report,
    render_variance_report,
    run_all,
    to_history_records,
)


def _git_sha() -> str:
    """The commit these numbers describe.

    ``QB_EVAL_GIT_SHA`` wins, because the usual way to run this is inside a
    container that has the repo bind-mounted but no ``git`` binary — which
    silently recorded every run as "unknown", and a score you cannot attach to
    a commit cannot answer "did that prompt change help?", which is the whole
    reason the history file exists.
    """
    override = os.environ.get("QB_EVAL_GIT_SHA", "").strip()
    if override:
        return override
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        return result.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m evals",
        description="Golden-transcript accuracy eval harness for the summarisation pipeline.",
    )
    parser.add_argument(
        "--fixtures",
        type=str,
        default=str(DEFAULT_FIXTURE_DIR),
        help="Directory of fixture JSON files (default: evals/fixtures/synthetic)",
    )
    parser.add_argument(
        "--provider",
        choices=["stub", "live"],
        default="stub",
        help="'stub' (default) is deterministic and network-free; "
        "'live' calls a real LLM configured via QB_EVAL_* env vars",
    )
    parser.add_argument(
        "--record",
        action="store_true",
        help="Append one JSON line per scored fixture to evals/results/history.jsonl",
    )
    parser.add_argument(
        "--context-tokens",
        type=int,
        default=None,
        help="Override the context-window budget used to size transcript "
        "windows (default: QB_EVAL_CONTEXT_TOKENS, else a generous built-in default)",
    )
    parser.add_argument(
        "--repeat",
        type=int,
        default=1,
        metavar="N",
        help="Run every fixture N times and report min/mean/max per metric. "
        "A single run of a sampled pipeline is not a measurement — use this "
        "before claiming a change helped (#423)",
    )
    parser.add_argument(
        "--detail",
        action="store_true",
        help="Also print how specific the verified beats are: words per beat, "
        "and names found in the cited lines, elsewhere, or nowhere (#1189). "
        "A report only; no threshold reads it",
    )
    parser.add_argument(
        "--length",
        choices=SUMMARY_LENGTHS,
        default=STANDARD,
        help="A campaign's summary length (#1869). Live provider only",
    )
    parser.add_argument(
        "--instructions",
        default=None,
        help="A campaign's summary instructions (#1869). Live provider only. Run "
        "with and without before changing what is said around them",
    )
    parser.add_argument("--fail-under-coverage", type=float, default=None)
    parser.add_argument("--fail-under-attribution", type=float, default=None)
    parser.add_argument(
        "--fail-under-chronology",
        type=float,
        default=None,
        help="Checked against the normalised (0-1) chronology score, not raw tau",
    )
    parser.add_argument("--fail-under-beat-validation", type=float, default=None)
    parser.add_argument(
        "--fail-under-precision",
        type=float,
        default=None,
        help=(
            "Mean precision (#586): the share of each fixture's forbidden "
            "claims the summary did NOT make. Only fixtures that pin forbidden "
            "claims count toward the mean."
        ),
    )
    parser.add_argument(
        "--fail-under-pronouns",
        type=float,
        default=None,
        help=(
            "Mean pronouns (#1378): the share of third-person pronouns for "
            "fixture characters that were the character's own. Only fixtures "
            "with characters, and a pronoun to score, count toward the mean."
        ),
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)

    from pathlib import Path

    fixtures_dir = Path(args.fixtures)
    fixtures = load_fixtures(fixtures_dir)
    if not fixtures:
        print(f"No fixtures found in {fixtures_dir}", file=sys.stderr)
        return 1

    live_provider = None
    if args.provider == "live":
        try:
            live_provider = LiveProvider.from_env()
        except ProviderError as exc:
            print(str(exc), file=sys.stderr)
            return 1

    context_tokens = (
        args.context_tokens
        or (live_provider.target.context_tokens if live_provider else None)
        or DEFAULT_CONTEXT_TOKENS
    )
    if live_provider is not None:
        # The window the runner sizes transcript excerpts against is also the
        # window the request declares. They used to be able to disagree —
        # --context-tokens moved one and not the other — which makes a run
        # unattributable to either number.
        live_provider = live_provider.with_window(context_tokens)
        live_provider.style = SummaryStyle(
            length=args.length, instructions=clean_instructions(args.instructions)
        )

    repeat = max(1, args.repeat)
    runs: list[list[FixtureRunResult]] = []
    for attempt in range(repeat):
        run = asyncio.run(
            run_all(
                fixtures,
                provider_kind=args.provider,
                context_tokens=context_tokens,
                live_provider=live_provider,
            )
        )
        runs.append(run)
        if repeat > 1:
            print(f"\n--- run {attempt + 1} of {repeat} ---")
        print(render_report(run))
        if args.detail:
            print()
            print(render_detail_report(run))

    if repeat > 1:
        print()
        print(render_variance_report(runs))

    # Every run is recorded, not just the last: the point of repeating is that
    # the spread is the finding, and a history holding only one of N runs would
    # hide exactly what the repeat was for.
    if args.record:
        recorded = 0
        for run in runs:
            records = to_history_records(
                run,
                git_sha=_git_sha(),
                timestamp=datetime.now(timezone.utc).isoformat(),
            )
            append_history(records)
            recorded += len(records)
        print(f"\nRecorded {recorded} result(s) to evals/results/history.jsonl")

    # Thresholds are checked against the final run. With --repeat the variance
    # table above is what to read; a pass/fail on an averaged score would let a
    # catastrophic run hide behind good ones.
    results = runs[-1]

    aggregates = aggregate_metrics(results)
    breaches = check_thresholds(
        aggregates,
        fail_under_coverage=args.fail_under_coverage,
        fail_under_attribution=args.fail_under_attribution,
        fail_under_chronology=args.fail_under_chronology,
        fail_under_beat_validation=args.fail_under_beat_validation,
        fail_under_precision=args.fail_under_precision,
        fail_under_pronouns=args.fail_under_pronouns,
    )
    if breaches:
        print("\nThreshold breach(es):", file=sys.stderr)
        for breach in breaches:
            print(f"  - {breach}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
