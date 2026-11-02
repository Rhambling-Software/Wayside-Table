"""Leg 3: the LLM summary of the *ASR* transcript, scored (#506).

The three legs, for the record:

1. **ASR** (``asr_leg``): audio -> transcript, scored against the manifest.
2. **LLM on the golden transcript** (``python -m evals --provider live`` over
   ``fixtures/synthetic_session/eval``): the summariser on perfect input.
3. **LLM on the ASR transcript** (this module): the same summariser, the same
   fixture events, the same scorers, on what the transcriber actually returned.

Leg 3 minus leg 2 is what ASR error costs the summary, and the only way to get
that number honestly is for both legs to run the *same* code. So nothing here
summarises or scores: ``evals.runner.run_fixture`` does, exactly as it does for
leg 2, and this module only swaps the fixture's transcript for the ASR one
(``dataclasses.replace``) and wraps the result in a record.

Free of the network except through the provider handed in: with the stub
provider the whole of it runs offline, which is how the tests cover it.
"""

from __future__ import annotations

import asyncio
import dataclasses
from pathlib import Path

from evals import runner
from evals.fixtures import Fixture, load_fixture
from evals.providers import EvalProvider
from evals.synthetic_session import paths

#: The committed leg-2 fixture. It is built from the ``full`` assembly's golden
#: transcript, so its events are only meaningful against ``full``: ``ic_only``
#: renders fewer registers and would be scored against events it cannot contain.
FIXTURE_PATH = paths.FIXTURE_DIR / "eval" / "halloway_reach.json"
SUPPORTED_ASSEMBLIES = ("full",)

LEG_NAME = "summary_from_asr"

#: Metrics reported as leg 3 minus leg 2. Higher is better for every one.
DELTA_FIELDS = (
    "coverage",
    "attribution",
    "chronology_normalised",
    "beat_validation_rate",
    "precision",
)


def asr_fixture(fixture: Fixture, transcript: str) -> Fixture:
    """*fixture* with its golden transcript replaced by the ASR one.

    Events, forbidden claims, identities and stub beats are untouched: they are
    the ground truth, and the point is to see what survives a worse transcript.
    """
    return dataclasses.replace(
        fixture, id=f"{fixture.id}-asr", transcript=transcript.rstrip("\n")
    )


def load_leg2_fixture(path: Path | None = None) -> Fixture:
    return load_fixture(path or FIXTURE_PATH)


def run_summary(
    fixture: Fixture, provider: EvalProvider, context_tokens: int
) -> runner.FixtureRunResult:
    """One fixture through the summariser and scorers -- leg 2's own function."""
    return asyncio.run(runner.run_fixture(fixture, provider, context_tokens))


def history_record(result: runner.FixtureRunResult) -> dict | None:
    """The result as ``runner.to_history_records`` writes it, or ``None`` if skipped."""
    rows = runner.to_history_records([result], git_sha="", timestamp="")
    if not rows:
        return None
    row = rows[0]
    row.pop("git_sha", None)
    row.pop("timestamp", None)
    return row


def build_record(
    *,
    asr_result: runner.FixtureRunResult,
    asr_record: dict | None,
    golden_result: runner.FixtureRunResult | None,
    provenance: dict | None,
    transcript_source: str,
) -> dict:
    """The JSON record for one leg-3 run.

    ``summary_leg`` is the history-record shape the other legs write, so the
    same readers work on it. ``asr`` is the ASR leg's own scored record (WER,
    marker detection...) when the transcript was produced in this run, ``None``
    when it was read from a file. ``baseline`` and ``delta`` are present only
    when leg 2 was run alongside.
    """
    leg3 = history_record(asr_result)
    record: dict = {
        "leg": LEG_NAME,
        "fixture_id": asr_result.fixture_id,
        "provider": asr_result.provider,
        "model": asr_result.model,
        "transcript_source": transcript_source,
        "skipped_reason": asr_result.skipped_reason,
        "summary_leg": leg3,
        "asr": asr_record,
        "run": provenance,
        "baseline": None,
        "delta": None,
    }
    if golden_result is not None:
        base = history_record(golden_result)
        record["baseline"] = base
        if base and leg3:
            record["delta"] = {
                k: (
                    round(leg3[k] - base[k], 4)
                    if leg3.get(k) is not None and base.get(k) is not None
                    else None
                )
                for k in DELTA_FIELDS
            }
    return record


def render_table(record: dict) -> str:
    """A short human table: leg 3, and leg 2 / delta when there is a baseline."""

    def fmt(v: float | None) -> str:
        return f"{v:.3f}" if v is not None else "n/a"

    leg3 = record.get("summary_leg")
    if not leg3:
        return f"skipped: {record.get('skipped_reason')}"
    base = record.get("baseline") or {}
    delta = record.get("delta") or {}
    lines = []
    asr = record.get("asr")
    if asr:
        lines.append(
            f"ASR: session WER {asr['wer']['session']:.2%}, markers "
            f"{asr['markers']['detected']}/{asr['markers']['total']} "
            f"({asr['markers']['session_detection_rate']:.1%}), "
            f"{asr['segments']} segments"
        )
    head = f"{'metric':<24}{'leg 3 (ASR)':>12}"
    if base:
        head += f"{'leg 2 (golden)':>16}{'3 minus 2':>11}"
    lines += [head, "-" * len(head)]
    for key in DELTA_FIELDS:
        row = f"{key:<24}{fmt(leg3.get(key)):>12}"
        if base:
            row += f"{fmt(base.get(key)):>16}{fmt(delta.get(key)):>11}"
        lines.append(row)
    lines.append(
        f"provider={record['provider']} model={record['model']} "
        f"wall={leg3.get('wall_seconds')}s llm_calls={leg3.get('llm_calls')}"
    )
    return "\n".join(lines)
