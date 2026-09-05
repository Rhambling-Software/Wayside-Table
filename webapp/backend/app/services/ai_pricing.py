"""Turn recorded token and second counts into a dollar estimate (#357).

Every figure this module produces is an **estimate from published list rates**,
and everything downstream carries that fact: ``SessionUsage.cost_is_estimate``
is True for anything computed here, ``pricing_as_of`` records which edition of
the table it came from, and the admin page puts a badge on each number. That is
not modesty. A dollar sign reads as authoritative, and this one is not:

* No bundled provider tells us what it actually charged. Both hosted APIs return
  token counts; neither returns a price. A provider that ever does sets
  ``cost_is_estimate=False``, which is why that is a column and not a constant.
* List rates ignore volume discounts, committed-use pricing, batch-mode
  discounts and free tiers, all of which a real invoice reflects.
* Rates change, and a table in source changes only when someone edits it. Hence
  :data:`PRICING_AS_OF`, stored on every row: a cost computed last quarter
  should keep saying what it cost last quarter rather than being silently
  restated against today's prices.

## Self-hosted has no dollar figure, and that is the answer

Ollama, llama.cpp and the bundled Whisper return ``None`` here rather than
``0.00``. Free and unpriceable are different claims and only one of them should
be summed into a monthly total: a campaign whose costs are all ``None`` must
show "compute time" in the UI, not "$0.00", which would read as "this is free"
when what it means is "you paid for it in electricity and a GPU". The seconds
already on the row are that currency.

## Cached tokens are not a rounding error

Both hosted providers bill a cached prompt prefix at a fraction of the input
rate — a tenth on Anthropic, an eighth to a half on OpenAI — and this pipeline
sends the same campaign context on every call of a run, so on a long session the
cached share is most of the input. Ignoring it would over-state a hosted bill
several-fold.

The two spell the relationship in opposite directions, which is the one piece of
real per-provider knowledge in this module:

* **OpenAI** reports ``prompt_tokens`` *including* the cached ones, so the
  uncached part is ``prompt_tokens - cached_tokens``.
* **Anthropic** reports ``input_tokens`` *excluding* them, so the two add.

Getting that backwards double-bills on one provider and under-bills on the
other, invisibly, because both produce a plausible number.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

#: When this table was last checked against the providers' published pricing.
#:
#: Deliberately the date of the *data*, not of the release. It is four months
#: behind an operator reading this in production, and it should look it — the
#: number on screen is only as good as this date, and someone quoting a customer
#: price from it should re-check first.
PRICING_AS_OF = date(2026, 5, 1)

_MILLION = Decimal(1_000_000)
#: Costs are stored in a NUMERIC(12, 6); a session's spend is cents, so six
#: decimal places is the difference between "0.00" and a usable number.
_QUANTUM = Decimal("0.000001")


@dataclass(frozen=True)
class TokenRates:
    """Published per-1M-token list rates for one model family, in USD."""

    input_per_mtok: Decimal
    output_per_mtok: Decimal
    cached_input_per_mtok: Decimal


def _rates(inp: str, out: str, cached: str) -> TokenRates:
    return TokenRates(Decimal(inp), Decimal(out), Decimal(cached))


#: Rates by provider, keyed on a **model-id prefix**.
#:
#: Prefixes rather than exact ids because hosted model ids carry dated snapshot
#: suffixes (``claude-haiku-4-5-20251001``) and an exact-match table would go
#: stale the day a provider published a new snapshot of the same model at the
#: same price — silently, by returning None. The longest matching prefix wins,
#: so ``gpt-4o-mini`` is not read as ``gpt-4o``.
#:
#: An unknown model gets ``None``, not a default rate. A guessed price is worse
#: than no price: it is indistinguishable from a measured one on screen.
TOKEN_RATES: dict[str, dict[str, TokenRates]] = {
    "anthropic": {
        # Cache reads are 0.1x input on every current Claude model.
        "claude-haiku-4-5": _rates("1.00", "5.00", "0.10"),
        "claude-sonnet-4-5": _rates("3.00", "15.00", "0.30"),
        "claude-sonnet-4": _rates("3.00", "15.00", "0.30"),
        "claude-opus-4": _rates("15.00", "75.00", "1.50"),
        # Pre-4 ids, still valid and still pinned by cost-conscious operators.
        "claude-3-5-haiku": _rates("0.80", "4.00", "0.08"),
        "claude-3-5-sonnet": _rates("3.00", "15.00", "0.30"),
        "claude-3-opus": _rates("15.00", "75.00", "1.50"),
    },
    "openai": {
        "gpt-4o-mini": _rates("0.15", "0.60", "0.075"),
        "gpt-4o": _rates("2.50", "10.00", "1.25"),
        "gpt-4.1-nano": _rates("0.10", "0.40", "0.025"),
        "gpt-4.1-mini": _rates("0.40", "1.60", "0.10"),
        "gpt-4.1": _rates("2.00", "8.00", "0.50"),
        "gpt-5-nano": _rates("0.05", "0.40", "0.005"),
        "gpt-5-mini": _rates("0.25", "2.00", "0.025"),
        "gpt-5": _rates("1.25", "10.00", "0.125"),
        "o4-mini": _rates("1.10", "4.40", "0.275"),
        "o3-mini": _rates("1.10", "4.40", "0.275"),
        "o3": _rates("2.00", "8.00", "0.50"),
    },
}

#: Providers whose ``prompt_tokens`` count already contains the cached prefix.
#: See the module docstring — getting this wrong is invisible in the output.
PROMPT_TOKENS_INCLUDE_CACHED = {"openai": True, "anthropic": False}

#: Per-hour list rates for managed ASR, by provider name.
#:
#: Empty, and correctly so: the only bundled ASR adapter is the self-hosted
#: Whisper server (``app.providers.registry.ASR_PROVIDERS``), which has no list
#: rate. The hook exists because ASR is the dominant cost in the projection this
#: milestone is meant to check — roughly two thirds of a managed session — so
#: the day a managed adapter is added, pricing it must be a line here rather
#: than a change to :func:`estimate_costs`.
ASR_HOURLY_USD: dict[str, Decimal] = {}

#: ASR adapters that run on the operator's own hardware. Their cost is the
#: ``asr_seconds`` already on the row.
SELF_HOSTED_ASR = {"local_whisper", ""}

#: LLM adapters that run on the operator's own hardware, likewise.
SELF_HOSTED_LLM = {"ollama", "llamacpp"}


def lookup_token_rates(provider: str | None, model: str | None) -> TokenRates | None:
    """The rates for *model* on *provider*, or None if nothing here covers it.

    None is the honest answer for three different situations — a self-hosted
    provider, a hosted model published after this table was written, and a
    gateway serving something we cannot name — and all three want the same
    treatment: no dollar figure, and the seconds shown instead.
    """
    family = TOKEN_RATES.get((provider or "").strip().lower())
    if not family:
        return None
    model_id = (model or "").strip().lower()
    if not model_id:
        return None
    # Longest prefix wins: "gpt-4o-mini" must not be priced as "gpt-4o".
    match = max(
        (prefix for prefix in family if model_id.startswith(prefix)),
        key=len,
        default=None,
    )
    return family[match] if match else None


def _quantise(value: Decimal) -> Decimal:
    return value.quantize(_QUANTUM, rounding=ROUND_HALF_UP)


def _as_int(value) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def estimate_llm_cost(
    *,
    provider: str | None,
    model: str | None,
    prompt_tokens,
    completion_tokens,
    cached_tokens,
) -> Decimal | None:
    """List-rate cost of one run's LLM tokens, or None if unpriceable."""
    rates = lookup_token_rates(provider, model)
    if rates is None:
        return None

    prompt = _as_int(prompt_tokens)
    completion = _as_int(completion_tokens)
    cached = _as_int(cached_tokens)

    if PROMPT_TOKENS_INCLUDE_CACHED.get((provider or "").strip().lower(), False):
        # OpenAI: the cached tokens are already inside prompt_tokens, so charging
        # both would bill them twice. Clamped at zero because a provider that
        # reported cached > prompt is describing something we cannot model, and
        # a negative bill is worse than a slightly high one.
        uncached = max(0, prompt - cached)
    else:
        # Anthropic: input_tokens excludes them, so prompt is already uncached.
        uncached = prompt

    total = (
        Decimal(uncached) * rates.input_per_mtok
        + Decimal(cached) * rates.cached_input_per_mtok
        + Decimal(completion) * rates.output_per_mtok
    ) / _MILLION
    return _quantise(total)


def estimate_asr_cost(
    *, provider: str | None, audio_seconds_transcribed
) -> Decimal | None:
    """List-rate cost of the audio actually sent to ASR, or None if self-hosted.

    Priced on what was *transcribed*, not what was recorded: a managed provider
    bills the audio it receives, so the VAD pre-pass is a real discount and must
    show as one — measuring that discount is half the reason this table exists.
    """
    rate = ASR_HOURLY_USD.get((provider or "").strip().lower())
    if rate is None:
        return None
    try:
        seconds = max(0.0, float(audio_seconds_transcribed or 0.0))
    except (TypeError, ValueError):
        return None
    return _quantise(Decimal(str(seconds)) / Decimal(3600) * rate)


def estimate_costs(
    usage_row,
) -> tuple[Decimal | None, Decimal | None, bool, date | None]:
    """Price one usage row: ``(asr_cost, llm_cost, is_estimate, pricing_as_of)``.

    Duck-typed on the columns of :class:`~app.models.session_usage.SessionUsage`
    so it can be called on a row that has not been persisted — which is how it
    is used: ``usage_service`` prices the row on the way in, so the stored
    numbers are the ones computed under the rates named by ``pricing_as_of``,
    and reading them back later needs no pricing logic at all.

    ``is_estimate`` is True for everything this module computes, by definition.
    It is returned rather than assumed so the day a provider reports its actual
    charge, the call site that writes it does not have to remember to flip the
    column.

    ``pricing_as_of`` is None when neither side could be priced. That is the
    difference between "this run cost nothing we can name" and "this run was
    priced, at zero", and a self-hosted deployment is the first case for every
    row it will ever write.
    """
    asr_cost = estimate_asr_cost(
        provider=getattr(usage_row, "asr_provider", None),
        audio_seconds_transcribed=getattr(usage_row, "audio_seconds_transcribed", 0),
    )
    llm_cost = estimate_llm_cost(
        provider=getattr(usage_row, "llm_provider", None),
        model=getattr(usage_row, "llm_model", None),
        prompt_tokens=getattr(usage_row, "llm_prompt_tokens", 0),
        completion_tokens=getattr(usage_row, "llm_completion_tokens", 0),
        cached_tokens=getattr(usage_row, "llm_cached_tokens", 0),
    )
    priced = asr_cost is not None or llm_cost is not None
    return asr_cost, llm_cost, True, (PRICING_AS_OF if priced else None)
