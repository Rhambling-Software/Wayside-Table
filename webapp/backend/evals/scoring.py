"""Deterministic scorers for the accuracy eval harness (#349).

Every scorer here takes a fixture's events and a produced summary string and
returns a small, frozen dataclass carrying **both** the score and the
evidence behind it — a bare number is not something a human (or CI) can act
on when it drops.

No model is involved in scoring itself: everything is a case-insensitive
substring search plus arithmetic, so a score is reproducible and explainable
by construction.

── Locating an event in the summary ─────────────────────────────────────────

An event's ``mentions`` is a list of groups; each group is a list of
alternative phrases. The event is judged **covered** when every group has at
least one alternative present as a case-insensitive substring somewhere in
the summary (this is exactly the ``coverage`` definition below).

Attribution and chronology both need a single character offset standing in
for "where in the summary this event was described", even though a covered
event's groups can in principle match at different points in the text. This
module defines that point as the *earliest* offset among **all** matched
alternatives, from **any** group — i.e. the first textual evidence, of any
kind, that the event appears at all. That is a simplification of "first
matching mention" (the spec does not pin down which group's match should
count when they disagree), chosen because it is the smallest rule that is
still deterministic and easy to explain, and because in practice a covered
event's groups tend to land in the same sentence or an adjacent one. See
``README.md`` for the same note in user-facing form.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Sequence

if TYPE_CHECKING:
    from app.services.beat_service import BeatValidation

    from evals.fixtures import FixtureEvent, ForbiddenClaim


# ── Locating mentions ─────────────────────────────────────────────────────────


def _group_offsets(text_lower: str, group: tuple[str, ...]) -> list[int]:
    """Every start offset in *text_lower* where an alternative from *group* matches."""
    offsets: list[int] = []
    for alt in group:
        alt_lower = alt.lower().strip()
        if not alt_lower:
            continue
        start = 0
        while True:
            idx = text_lower.find(alt_lower, start)
            if idx == -1:
                break
            offsets.append(idx)
            start = idx + 1
    return offsets


def _event_mention_offset(event: "FixtureEvent", summary: str) -> int | None:
    """The event's first-mention offset in *summary*, or ``None`` if not covered.

    ``None`` when any mention group has no match at all — coverage requires
    every group to be satisfied, not just one.
    """
    text_lower = summary.lower()
    all_offsets: list[int] = []
    for group in event.mentions:
        group_offsets = _group_offsets(text_lower, group)
        if not group_offsets:
            return None
        all_offsets.extend(group_offsets)
    return min(all_offsets) if all_offsets else None


# ── Coverage ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class CoverageResult:
    score: float | None
    """``matched / total``. ``None`` when the fixture has no events at all —
    there is nothing to have covered, so a score of 0.0 or 1.0 would both be
    inventions."""
    matched_event_ids: tuple[str, ...]
    missed_event_ids: tuple[str, ...]
    total_events: int


def score_coverage(events: Sequence["FixtureEvent"], summary: str) -> CoverageResult:
    matched: list[str] = []
    missed: list[str] = []
    for event in events:
        offset = _event_mention_offset(event, summary)
        (matched if offset is not None else missed).append(event.id)
    total = len(events)
    score = (len(matched) / total) if total else None
    return CoverageResult(
        score=score,
        matched_event_ids=tuple(matched),
        missed_event_ids=tuple(missed),
        total_events=total,
    )


# ── Precision: what the summary should not say ─────────────────────────────
#
# The other four scorers are all recall or correctness measures over what the
# summary *does* contain, so none of them can mark it down for an extra claim
# that is false. #584 was exactly that shape — a verified-but-wrong beat that
# put the party in a town they had only discussed — and it scored 1.000 on all
# four while a person reading the prose spotted it immediately (#586).
#
# A forbidden claim fires on the same matching rule as coverage: every group
# must have at least one alternative present. That symmetry is the point — the
# thing that proves an event was described is the thing that proves an invented
# one was asserted, so there is one matching rule in this module and not two.


@dataclass(frozen=True)
class PrecisionResult:
    score: float | None
    """``clean / total``. 1.0 means no forbidden claim appeared. ``None`` when
    the fixture pins none — "not measured", which is not the same as a clean
    pass and must not be averaged as one."""
    fired_claim_ids: tuple[str, ...]
    """Claims the summary made anyway. These are the finding; the score is the
    headline."""
    clean_claim_ids: tuple[str, ...]
    total_claims: int


def score_precision(
    forbidden: Sequence["ForbiddenClaim"], summary: str
) -> PrecisionResult:
    text_lower = summary.lower()
    fired: list[str] = []
    clean: list[str] = []
    for claim in forbidden:
        groups = [group for group in claim.mentions if any(a.strip() for a in group)]
        # A claim with no usable groups can never fire. Treating it as clean
        # would quietly reward an unfinished fixture, so it is counted as clean
        # but is exactly what the "every group" rule below would say anyway.
        asserted = bool(groups) and all(
            _group_offsets(text_lower, group) for group in groups
        )
        (fired if asserted else clean).append(claim.id)
    total = len(forbidden)
    score = (len(clean) / total) if total else None
    return PrecisionResult(
        score=score,
        fired_claim_ids=tuple(fired),
        clean_claim_ids=tuple(clean),
        total_claims=total,
    )


# ── Attribution ────────────────────────────────────────────────────────────

# Sentence boundary: '.', '!' or '?' followed by whitespace, per spec. This is
# deliberately naive (no abbreviation handling) — good enough for the short,
# plain-prose sentences beat rendering and compose both produce, and simple
# enough that a reader can verify a scored sentence by eye.
_SENTENCE_BOUNDARY_RE = re.compile(r"[.!?]\s+")


def _sentence_spans(text: str) -> list[tuple[int, int]]:
    """Contiguous ``(start, end)`` spans partitioning *text* into sentences."""
    spans: list[tuple[int, int]] = []
    start = 0
    for match in _SENTENCE_BOUNDARY_RE.finditer(text):
        spans.append((start, match.end()))
        start = match.end()
    if start < len(text):
        spans.append((start, len(text)))
    return spans


def _sentence_containing(spans: list[tuple[int, int]], offset: int) -> tuple[int, int]:
    for span_start, span_end in spans:
        if span_start <= offset < span_end:
            return span_start, span_end
    # Only reachable for a degenerate offset (e.g. an empty summary); fall
    # back to the last known span, or an empty one.
    return spans[-1] if spans else (0, 0)


@dataclass(frozen=True)
class AttributionCheck:
    event_id: str
    ok: bool
    actor_found: str | None
    """Which of the event's actors was found in the sentence, if any."""
    sentence: str
    """The sentence checked, for diagnosing a failure without re-deriving it."""


@dataclass(frozen=True)
class AttributionResult:
    score: float | None
    """Fraction of *covered* events whose first mention shares a sentence with
    one of that event's actors. ``None`` when no event was covered — there is
    nothing to check, which is not the same as a perfect or failing score."""
    checks: tuple[AttributionCheck, ...]
    note: str | None = None


def score_attribution(
    events: Sequence["FixtureEvent"], summary: str
) -> AttributionResult:
    spans = _sentence_spans(summary)
    checks: list[AttributionCheck] = []
    for event in events:
        offset = _event_mention_offset(event, summary)
        if offset is None:
            continue  # not covered; attribution is only defined over covered events
        span_start, span_end = _sentence_containing(spans, offset)
        sentence = summary[span_start:span_end]
        sentence_lower = sentence.lower()
        found = next(
            (
                actor
                for actor in event.actors
                if actor and actor.lower() in sentence_lower
            ),
            None,
        )
        checks.append(
            AttributionCheck(
                event_id=event.id,
                ok=found is not None,
                actor_found=found,
                sentence=sentence.strip(),
            )
        )

    if not checks:
        return AttributionResult(
            score=None, checks=(), note="not measurable: no covered events"
        )

    ok_count = sum(1 for c in checks if c.ok)
    return AttributionResult(score=ok_count / len(checks), checks=tuple(checks))


# ── Chronology ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ChronologyEventPosition:
    event_id: str
    window_start_seconds: int
    mention_offset: int


@dataclass(frozen=True)
class ChronologyResult:
    tau: float | None
    """Kendall tau-b in [-1, 1] between ground-truth window order and the
    order events actually appear in the summary. ``None`` (not 0.0 or 1.0)
    when fewer than two events are covered — order is not a meaningful
    concept for zero or one point."""
    normalised: float | None
    """``(tau + 1) / 2``, in [0, 1], for callers that want a 0-1 scale
    consistent with the other metrics. ``None`` exactly when ``tau`` is."""
    order: tuple[ChronologyEventPosition, ...]
    """Covered events, in ground-truth (window start) order, alongside where
    each actually landed in the summary — the evidence for *tau*."""
    note: str | None = None


def _kendall_tau_b(xs: Sequence[float], ys: Sequence[float]) -> float:
    """Kendall's tau-b for paired sequences *xs* and *ys*, handling ties.

    Implemented by hand (O(n^2), fine for the small event counts a session
    summary ever has) rather than pulling in scipy for one statistic.

    A pair tied in both x and y is excluded from every count (neither
    concordant, discordant, nor a tie-only-in-one-side, matching the
    standard tau-b definition). If the tie structure makes the denominator
    zero (e.g. one side has no variation at all), tau-b is undefined by the
    formula; this returns 0.0 in that case rather than raising or dividing by
    zero, since "no detectable association" is a defensible reading and the
    caller should not have to special-case a ZeroDivisionError.
    """
    n = len(xs)
    concordant = discordant = ties_x_only = ties_y_only = 0
    for i in range(n):
        for j in range(i + 1, n):
            dx = xs[i] - xs[j]
            dy = ys[i] - ys[j]
            if dx == 0 and dy == 0:
                continue
            if dx == 0:
                ties_x_only += 1
            elif dy == 0:
                ties_y_only += 1
            elif (dx > 0) == (dy > 0):
                concordant += 1
            else:
                discordant += 1

    n0 = n * (n - 1) // 2
    denom = math.sqrt((n0 - ties_x_only) * (n0 - ties_y_only))
    if denom == 0:
        return 0.0
    return (concordant - discordant) / denom


def score_chronology(
    events: Sequence["FixtureEvent"], summary: str
) -> ChronologyResult:
    positions: list[tuple["FixtureEvent", int]] = []
    for event in events:
        offset = _event_mention_offset(event, summary)
        if offset is not None:
            positions.append((event, offset))

    ordered = sorted(positions, key=lambda p: p[0].window_start_seconds)
    order = tuple(
        ChronologyEventPosition(
            event_id=event.id,
            window_start_seconds=event.window_start_seconds,
            mention_offset=offset,
        )
        for event, offset in ordered
    )

    if len(positions) < 2:
        return ChronologyResult(
            tau=None,
            normalised=None,
            order=order,
            note="not measurable: fewer than 2 covered events",
        )

    xs = [event.window_start_seconds for event, _ in positions]
    ys = [offset for _, offset in positions]
    tau = _kendall_tau_b(xs, ys)
    normalised = (tau + 1) / 2
    return ChronologyResult(tau=tau, normalised=normalised, order=order)


# ── Beat validation rate ───────────────────────────────────────────────────


@dataclass(frozen=True)
class BeatValidationResult:
    rate: float | None
    """``valid / total``. ``None`` (not 0.0) when no beat was emitted at all —
    a provider that produced nothing is a different failure than one whose
    every beat failed validation."""
    valid_count: int
    total_count: int
    problems: tuple[tuple[str, tuple[str, ...]], ...]
    """``(beat summary, problems)`` for every beat that failed validation."""


def score_beat_validation(
    validations: Sequence["BeatValidation"],
) -> BeatValidationResult:
    total = len(validations)
    if total == 0:
        return BeatValidationResult(
            rate=None, valid_count=0, total_count=0, problems=()
        )
    valid = sum(1 for v in validations if v.ok)
    problems = tuple((v.beat.summary, v.problems) for v in validations if not v.ok)
    return BeatValidationResult(
        rate=valid / total, valid_count=valid, total_count=total, problems=problems
    )


# ── Bundling them ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class FixtureScore:
    coverage: CoverageResult
    attribution: AttributionResult
    chronology: ChronologyResult
    beat_validation: BeatValidationResult
    precision: PrecisionResult


def score_summary(
    events: Sequence["FixtureEvent"],
    summary: str,
    validations: Sequence["BeatValidation"],
    forbidden: Sequence["ForbiddenClaim"] = (),
) -> FixtureScore:
    """Every scorer over one summary.

    *forbidden* defaults to empty so a caller that predates #586 still works
    and gets ``precision.score is None`` — "not measured" — rather than a
    fabricated 1.0.
    """
    return FixtureScore(
        coverage=score_coverage(events, summary),
        attribution=score_attribution(events, summary),
        chronology=score_chronology(events, summary),
        beat_validation=score_beat_validation(validations),
        precision=score_precision(forbidden, summary),
    )
