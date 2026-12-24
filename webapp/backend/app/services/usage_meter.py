"""Count what the LLM actually consumed, without threading a parameter (#357).

Per-session cost telemetry needs to know how many calls a run made and how many
tokens each one used. The tokens are already read — every provider's
``read_usage`` normalises them and ``llm_service._check_usage`` is the one place
all of that lands — but they are used for a truncation check and then dropped.

## Why a ContextVar and not a parameter

The obvious implementation is an accumulator passed down from ``process_audio``.
That is the design #484 just spent a release **removing**: an object threaded
through a dozen frames means every new call site must remember to pass it, and
the ones that forget are invisible — they do not fail, they just do not count.
Seventeen of eighteen call sites failed to pass a context window for exactly
that reason (#337), and the fix was to stop passing things.

A :class:`contextvars.ContextVar` inverts it. ``process_audio`` opens a scope;
every LLM call made underneath it — however deep, through ``summarise`` and
``_dispatch_prose`` and ``generate_structured_text`` and whatever is written
next year — is counted with no parameter anywhere in between. Contextvars follow
``await``, so the whole async call tree inside the scope sees the same meter.

## Inert by default

``record_llm_call`` with no active scope does nothing at all. That matters
because the same transports serve the web app: a GM pressing "generate an NPC"
or asking ``/ask`` a question goes through ``_check_usage`` too, and those calls
belong to no session run. They are silently not counted rather than counted
against whatever ran last.

## What it does not do

There is one meter per scope and it keeps the **first** provider and model it
sees. A run that changed provider halfway through would be attributed to the
first — which cannot happen today, because ``process_audio`` resolves one
``llm_cfg`` at the top and every call in the run uses it. If per-call attribution
is ever needed, this becomes a list of calls rather than a set of counters.

Nothing here may raise into a generation path. A telemetry bug that failed a
GM's summary would be a strictly worse outcome than no telemetry, so the record
path swallows and logs — the same inversion ``_persist_summarisation_run``
applies to provenance.
"""

from __future__ import annotations

import contextvars
import logging
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator

from app.providers.llm import Usage
from app.services.ai_pricing import TokenCounts

log = logging.getLogger(__name__)


@dataclass
class UsageMeter:
    """Running totals for the LLM calls made inside one or more scopes."""

    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    seconds: float = 0.0
    """Wall time of the metered scopes, not the sum of individual requests.

    A scope is opened around a *phase* — summarisation, highlight extraction —
    so this includes the prompt assembly and parsing either side of the HTTP
    call. That is the honest number for "how long did the LLM part of this run
    take", and it is the one a self-hoster reads as GPU occupancy.
    """

    provider: str = ""
    model: str = ""

    #: Set when calls arrived from more than one provider or model, so a
    #: surprising attribution can be recognised rather than guessed at.
    mixed: bool = field(default=False)

    truncated: bool = field(default=False)
    """True when any call in the scope stopped at its output cap.

    ``Usage`` has carried this per call all along; it was read for the
    truncation check in ``llm_service._check_usage`` and then dropped. Keeping
    the disjunction costs one field and gives a caller that made a single
    metered call — the hardware preflight probe (#507) — a structural way to
    tell "the endpoint answered with nothing because the budget ran out" from
    "the endpoint answered with nothing". Only llama.cpp raises on that
    (:class:`~app.services.llm_service.OutputBudgetExhausted`); the other
    transports hand back an empty string, and this is how those are recognised.
    """

    prompt_truncations: int = 0
    """How many calls reported far fewer prompt tokens than were sent (#1187).

    The same check that logs "the prompt may have been truncated"; a count so a
    caller can tell whether it fired inside one phase by comparing before and
    after.
    """

    requests: list[TokenCounts] = field(default_factory=list)
    """The same tokens, one entry per call.

    Some models charge a long prompt at a higher rate for the whole request, so
    the totals alone cannot say what a run cost (#1711).
    """

    def record(
        self,
        usage: Usage,
        *,
        provider: str = "",
        model: str = "",
        prompt_truncated: bool = False,
    ) -> None:
        """Add one provider response to the totals."""
        self.calls += 1
        if prompt_truncated:
            self.prompt_truncations += 1
        tokens = TokenCounts(
            prompt=_as_int(usage.prompt_tokens),
            completion=_as_int(usage.completion_tokens),
            cached=_as_int(getattr(usage, "cached_tokens", None)),
        )
        self.requests.append(tokens)
        self.prompt_tokens += tokens.prompt
        self.completion_tokens += tokens.completion
        self.cached_tokens += tokens.cached
        self.truncated = self.truncated or bool(getattr(usage, "truncated", False))

        if provider:
            if not self.provider:
                self.provider = provider
            elif self.provider != provider:
                self.mixed = True
        if model:
            if not self.model:
                self.model = model
            elif self.model != model:
                self.mixed = True


def _as_int(value) -> int:
    """Tokens, or 0 for anything a provider did not report or garbled."""
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


_current_meter: contextvars.ContextVar[UsageMeter | None] = contextvars.ContextVar(
    "questboard_usage_meter", default=None
)


@contextmanager
def meter_scope(meter: UsageMeter | None = None) -> Iterator[UsageMeter]:
    """Count every LLM call made inside this block into *meter*.

    Pass an existing meter to accumulate across several blocks — ``process_audio``
    meters summarisation and highlight extraction separately because there is a
    stretch of database work between them, and both belong to the same run. Each
    block's wall time is added, so ``seconds`` is time spent in metered phases
    rather than the span between the first and the last.

    Re-entrant by construction: the previous meter is restored on exit, so a
    nested scope cannot leave a stale accumulator visible to whatever runs next
    in the worker.
    """
    meter = meter if meter is not None else UsageMeter()
    token = _current_meter.set(meter)
    started = time.monotonic()
    try:
        yield meter
    finally:
        meter.seconds += time.monotonic() - started
        _current_meter.reset(token)


def current_meter() -> UsageMeter | None:
    """The meter in scope, or None. Exposed for tests and for callers that want
    to know whether they are being measured."""
    return _current_meter.get()


def record_llm_call(
    usage: Usage,
    *,
    provider: str = "",
    model: str = "",
    prompt_truncated: bool = False,
) -> None:
    """Add one call to the active meter; do nothing when there is not one.

    Called from ``llm_service._check_usage``, which every transport already goes
    through — one funnel rather than a line per call site, so a transport added
    later is counted without anyone remembering to count it.
    """
    meter = _current_meter.get()
    if meter is None:
        return
    try:
        meter.record(
            usage, provider=provider, model=model, prompt_truncated=prompt_truncated
        )
    except Exception as exc:  # noqa: BLE001 — telemetry must not fail a summary
        log.warning("Could not record LLM usage for cost telemetry: %s", exc)
