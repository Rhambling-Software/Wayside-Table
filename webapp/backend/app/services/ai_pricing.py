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
rate — from a fortieth to a half, depending on the model — and this pipeline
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

## Where the numbers came from

Every rate was read from the vendor's own pricing page on :data:`PRICING_AS_OF`,
except the one Groq row, which was last confirmed earlier (see the row). Rates
are the *standard* ones: no batch, flex, priority or regional pricing.

A model its vendor has switched off has no row. Nothing can be sent to it, so
nothing new needs pricing, and rows already stored keep the cost they were
given at the time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, NamedTuple

#: When this table was last checked against the providers' published pricing.
#:
#: Deliberately the date of the *data*, not of the release. The number on screen
#: is only as good as this date, and someone quoting a customer price from it
#: should re-check first. Move it only after reading every row again.
PRICING_AS_OF = date(2026, 12, 24)

_MILLION = Decimal(1_000_000)
#: Costs are stored in a NUMERIC(12, 6); a session's spend is cents, so six
#: decimal places is the difference between "0.00" and a usable number.
_QUANTUM = Decimal("0.000001")


@dataclass(frozen=True)
class TokenRates:
    """Published per-1M-token list rates for one model, in USD.

    Some models charge more for a long prompt. The higher rates then apply to
    the **whole request**, not to the tokens past the line, so a price depends
    on how long each request was and not only on the total. *long_prompt* holds
    those rates and *long_prompt_over* the number of input tokens, cached ones
    included, a request has to exceed to be charged at them.
    """

    input_per_mtok: Decimal
    output_per_mtok: Decimal
    cached_input_per_mtok: Decimal
    long_prompt_over: int | None = None
    long_prompt: TokenRates | None = None


def _rates(
    inp: str,
    out: str,
    cached: str,
    *,
    over: int | None = None,
    long: tuple[str, str, str] | None = None,
) -> TokenRates:
    return TokenRates(
        Decimal(inp),
        Decimal(out),
        Decimal(cached),
        long_prompt_over=over,
        long_prompt=_rates(*long) if long else None,
    )


#: Where OpenAI's long-context rates start, on every model that has them.
_OPENAI_LONG = 272_000

#: Rates by provider, keyed on the **exact model id**.
#:
#: A dated snapshot of a listed model (``claude-haiku-4-5-20251001``,
#: ``gpt-4o-2024-08-06``) is priced as that model: see :func:`_named_row`.
#: Nothing else is. These used to be prefixes, and every new model whose name
#: extended an old one was then priced as the old one: ``claude-opus-5-5`` at
#: ``claude-opus-5``'s rate, ``gpt-5.5-pro`` at ``gpt-5``'s, a twenty-fourfold
#: miss (#1711).
#:
#: An unknown model gets ``None``, not a default rate. A guessed price is worse
#: than no price: it is indistinguishable from a measured one on screen.
TOKEN_RATES: dict[str, dict[str, TokenRates]] = {
    "anthropic": {
        # Input, output, cache reads. The cached share of the input rate differs
        # between models, so read all three.
        "claude-fable-5-2": _rates("8.00", "40.00", "0.20"),
        "claude-mythos-5-2": _rates("8.00", "40.00", "0.20"),
        "claude-fable-5-1": _rates("10.00", "50.00", "0.25"),
        "claude-mythos-5-1": _rates("10.00", "50.00", "0.25"),
        "claude-fable-5": _rates("10.00", "50.00", "1.00"),
        "claude-mythos-5": _rates("10.00", "50.00", "1.00"),
        "claude-opus-5-6": _rates("4.00", "20.00", "0.20"),
        "claude-opus-5-5": _rates("4.00", "20.00", "0.20"),
        "claude-opus-5": _rates("5.00", "25.00", "0.50"),
        "claude-opus-4-8": _rates("5.00", "25.00", "0.50"),
        "claude-opus-4-7": _rates("5.00", "25.00", "0.50"),
        "claude-opus-4-6": _rates("5.00", "25.00", "0.50"),
        "claude-opus-4-5": _rates("5.00", "25.00", "0.50"),
        "claude-opus-4-1": _rates("15.00", "75.00", "1.50"),
        "claude-opus-4-0": _rates("15.00", "75.00", "1.50"),
        "claude-opus-4": _rates("15.00", "75.00", "1.50"),
        "claude-sonnet-5-6": _rates("2.00", "10.00", "0.10"),
        "claude-sonnet-5-5": _rates("2.00", "10.00", "0.10"),
        "claude-sonnet-5": _rates("2.00", "10.00", "0.20"),
        "claude-sonnet-4-6": _rates("3.00", "15.00", "0.30"),
        "claude-sonnet-4-5": _rates("3.00", "15.00", "0.30"),
        "claude-sonnet-4-0": _rates("3.00", "15.00", "0.30"),
        "claude-sonnet-4": _rates("3.00", "15.00", "0.30"),
        "claude-haiku-5-5": _rates(
            "0.10", "0.50", "0.01", over=100_000, long=("0.50", "2.50", "0.05")
        ),
        "claude-haiku-4-5": _rates("1.00", "5.00", "0.10"),
    },
    "openai": {
        # Input, output, cached input.
        "gpt-6.3-astra": _rates(
            "8.00", "40.00", "0.40", over=_OPENAI_LONG, long=("16.00", "60.00", "0.80")
        ),
        "gpt-6.2-astra": _rates(
            "8.00", "40.00", "0.40", over=_OPENAI_LONG, long=("16.00", "60.00", "0.80")
        ),
        "gpt-6-astra": _rates(
            "10.00", "50.00", "1.00", over=_OPENAI_LONG, long=("20.00", "75.00", "2.00")
        ),
        "gpt-6.2-sol": _rates(
            "2.00", "10.00", "0.10", over=_OPENAI_LONG, long=("4.00", "15.00", "0.20")
        ),
        "gpt-6.1-sol": _rates(
            "2.00", "10.00", "0.10", over=_OPENAI_LONG, long=("4.00", "15.00", "0.20")
        ),
        "gpt-6-sol": _rates(
            "2.00", "10.00", "0.20", over=_OPENAI_LONG, long=("4.00", "15.00", "0.40")
        ),
        "gpt-6.1-terra": _rates(
            "1.00", "5.00", "0.05", over=_OPENAI_LONG, long=("2.00", "7.50", "0.10")
        ),
        "gpt-6-luna": _rates(
            "0.10", "0.50", "0.01", over=_OPENAI_LONG, long=("0.20", "0.75", "0.02")
        ),
        "gpt-5.6-sol": _rates(
            "5.00", "30.00", "0.50", over=_OPENAI_LONG, long=("10.00", "45.00", "1.00")
        ),
        "gpt-5.6-terra": _rates(
            "2.00", "12.00", "0.20", over=_OPENAI_LONG, long=("4.00", "18.00", "0.40")
        ),
        "gpt-5.6-luna": _rates(
            "0.20", "1.20", "0.02", over=_OPENAI_LONG, long=("0.40", "1.80", "0.04")
        ),
        "gpt-5.5": _rates(
            "5.00", "30.00", "0.50", over=_OPENAI_LONG, long=("10.00", "45.00", "1.00")
        ),
        # The pro models have no cached rate, so a cached token costs the same
        # as any other.
        "gpt-5.5-pro": _rates(
            "30.00",
            "180.00",
            "30.00",
            over=_OPENAI_LONG,
            long=("60.00", "270.00", "60.00"),
        ),
        "gpt-5.4": _rates(
            "2.50", "15.00", "0.25", over=_OPENAI_LONG, long=("5.00", "22.50", "0.50")
        ),
        "gpt-5.4-pro": _rates(
            "30.00",
            "180.00",
            "30.00",
            over=_OPENAI_LONG,
            long=("60.00", "270.00", "60.00"),
        ),
        "gpt-5.4-mini": _rates("0.75", "4.50", "0.075"),
        "gpt-5.4-nano": _rates("0.20", "1.25", "0.02"),
        "gpt-5.2": _rates("1.75", "14.00", "0.175"),
        "gpt-5.2-pro": _rates("21.00", "168.00", "21.00"),
        "gpt-5.1": _rates("1.25", "10.00", "0.125"),
        "gpt-4.1": _rates("2.00", "8.00", "0.50"),
        "gpt-4.1-mini": _rates("0.40", "1.60", "0.10"),
        "gpt-4o": _rates("2.50", "10.00", "1.25"),
        "gpt-4o-mini": _rates("0.15", "0.60", "0.075"),
    },
}

#: Providers whose ``prompt_tokens`` count already contains the cached prefix.
#: See the module docstring — getting this wrong is invisible in the output.
PROMPT_TOKENS_INCLUDE_CACHED = {"openai": True, "anthropic": False}

_ASSEMBLYAI_RATES = {
    # Read 2026-12-30: $0.21, and $0.05 more with a list of names, which a
    # session nearly always sends.
    "assemblyai-stt-3-7": Decimal("0.26"),
}

#: Per-hour list rates for managed ASR, keyed on **host then model**.
#:
#: Not on the adapter name, which is what this used to be and could not work.
#: ``app.providers.registry.ASR_PROVIDERS`` names its entry ``openai`` for the
#: *wire shape* — ``POST /v1/audio/transcriptions`` — and OpenAI, Groq and every
#: compatible self-hosted server select it. One key covering rates that differ
#: by ninefold, plus an unpriceable local server, is not a key. The host is
#: what distinguishes a vendor, and the model is what distinguishes a rate
#: inside one, so both are on the usage row (``asr_endpoint_host``,
#: ``asr_model``) and both are read here.
#:
#: An unknown host or an unknown model gets ``None``, as on the LLM side: a
#: gateway on a custom domain could be reselling either vendor at any markup,
#: and a made-up number is indistinguishable on screen from a measured one.
ASR_HOURLY_USD: dict[str, dict[str, Decimal]] = {
    "api.openai.com": {
        # $0.006/minute — the price whisper-1 launched at and gpt-4o-transcribe
        # matched.
        "whisper-1": Decimal("0.36"),
        "gpt-4o-transcribe": Decimal("0.36"),
        "gpt-4o-transcribe-diarize": Decimal("0.36"),
        "gpt-transcribe": Decimal("0.27"),
        # Half of it, and the reason the model matters as much as the host.
        "gpt-4o-mini-transcribe": Decimal("0.18"),
    },
    "api.assemblyai.com": _ASSEMBLYAI_RATES,
    "api.eu.assemblyai.com": _ASSEMBLYAI_RATES,
    "api.groq.com": {
        # Confirmed 2026-09-05, not at PRICING_AS_OF: Groq's page could not be
        # read when the rest of this file was last checked.
        "whisper-large-v3-turbo": Decimal("0.04"),
        # ``whisper-large-v3`` is deliberately absent. It is a model Groq
        # serves and prices, but not at a figure confirmed against their
        # pricing page while this table was written, and an unpriced row says
        # "compute time" while a wrongly-priced one says a number. Add it here
        # with the rate, not to :func:`estimate_asr_cost`.
    },
}

#: Groq bills a **10-second minimum per request**, and this table cannot see it.
#:
#: The VAD pre-pass cuts a track into speech spans and transcribes each one as
#: its own request (``audio_service.transcribe_with_optional_vad``); the median
#: span is around five seconds, so a real Groq invoice runs roughly 1.77x the
#: audio-seconds this module prices. The usage row records no ASR request
#: count — only seconds — so the correction cannot be applied from here, and
#: inventing a multiplier from an assumed span length would be a guess wearing
#: a measurement's clothes.
#:
#: So the Groq figure is documented as a **floor**: the real bill is at least
#: this and plausibly most of twice it. Modelling it properly means recording
#: the request count on the row, at which point the multiplier becomes
#: ``max(seconds, 10 * requests) / seconds`` and stops being an assumption.
GROQ_MINIMUM_BILLED_SECONDS = 10.0

#: ASR adapters that run on the operator's own hardware. Their cost is the
#: ``asr_seconds`` already on the row.
SELF_HOSTED_ASR = {"local_whisper", ""}

#: LLM adapters that run on the operator's own hardware, likewise.
SELF_HOSTED_LLM = {"ollama", "llamacpp"}


#: What a vendor appends to a model's name to pin one snapshot of it:
#: ``-20251001`` on Anthropic, ``-2024-08-06`` on OpenAI.
_SNAPSHOT_DATE = re.compile(r"-(?:\d{8}|\d{4}-\d{2}-\d{2})$")


def _named_row(table: dict, model: str | None):
    """The value in *table* for *model*, or for the model it is a snapshot of.

    Only a trailing date is ignored, because a dated snapshot costs what its
    model costs. Any other difference in the name is a different model, and what
    that one costs is not known from here (#1711).
    """
    model_id = (model or "").strip().lower()
    found = table.get(model_id)
    if found is None:
        found = table.get(_SNAPSHOT_DATE.sub("", model_id))
    return found


def _normalise_host(host: str | None) -> str:
    """A stored endpoint host, reduced to something matchable.

    The row stores what ``provider_slots.endpoint_host`` produced, which is a
    ``host:port`` netloc — the same string the concurrency limiter keys a slot
    on, deliberately reused rather than a second nearly-identical notion of
    "which box". A port never distinguishes a *rate*, so it is dropped here.
    """
    raw = (host or "").strip().lower()
    if raw.startswith("["):  # [::1]:9000 — an IPv6 literal, never a vendor
        return raw[1:].split("]", 1)[0]
    return raw.split(":", 1)[0]


def lookup_asr_hourly_rate(host: str | None, model: str | None) -> Decimal | None:
    """The per-hour rate for *model* on *host*, or None if nothing covers it.

    Subdomains of a known host count as that host, matching
    ``registry.sniff_asr_provider``: the two agree about what "this is OpenAI"
    means, or a run could be routed to an adapter and then priced as though it
    had not been.
    """
    wanted = _normalise_host(host)
    if not wanted:
        return None
    for known, models in ASR_HOURLY_USD.items():
        if wanted == known or wanted.endswith(f".{known}"):
            return _named_row(models, model)
    return None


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
    return _named_row(family, model)


def _quantise(value: Decimal) -> Decimal:
    return value.quantize(_QUANTUM, rounding=ROUND_HALF_UP)


def _as_int(value) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


class TokenCounts(NamedTuple):
    """The tokens of one request, or of a whole run, as the provider counts them."""

    prompt: int
    completion: int
    cached: int


def _charge(rates: TokenRates, tokens: TokenCounts, *, includes_cached: bool):
    """What *tokens* cost at *rates*, in millionths of a dollar."""
    if includes_cached:
        # OpenAI: the cached tokens are already inside prompt_tokens, so charging
        # both would bill them twice. Clamped at zero because a provider that
        # reported cached > prompt is describing something we cannot model, and
        # a negative bill is worse than a slightly high one.
        uncached = max(0, tokens.prompt - tokens.cached)
    else:
        # Anthropic: input_tokens excludes them, so prompt is already uncached.
        uncached = tokens.prompt
    return (
        Decimal(uncached) * rates.input_per_mtok
        + Decimal(tokens.cached) * rates.cached_input_per_mtok
        + Decimal(tokens.completion) * rates.output_per_mtok
    )


def estimate_llm_cost(
    *,
    provider: str | None,
    model: str | None,
    prompt_tokens,
    completion_tokens,
    cached_tokens,
    requests: Iterable[TokenCounts] | None = None,
) -> Decimal | None:
    """List-rate cost of one run's LLM tokens, or None if unpriceable.

    *requests* is the same tokens split by request, and is needed only for a
    model that charges more for a long prompt. Without it, a run whose whole
    input would fit in one short prompt is still certain to be all short ones.
    A longer run could be either, so it gets no price.
    """
    rates = lookup_token_rates(provider, model)
    if rates is None:
        return None

    includes_cached = PROMPT_TOKENS_INCLUDE_CACHED.get(
        (provider or "").strip().lower(), False
    )

    def is_long(tokens: TokenCounts) -> bool:
        if rates.long_prompt is None:
            return False
        sent = tokens.prompt if includes_cached else tokens.prompt + tokens.cached
        return sent > rates.long_prompt_over

    run = TokenCounts(
        _as_int(prompt_tokens), _as_int(completion_tokens), _as_int(cached_tokens)
    )
    if not is_long(run):
        return _quantise(
            _charge(rates, run, includes_cached=includes_cached) / _MILLION
        )
    if requests is None:
        return None
    total = sum(
        (
            _charge(
                rates.long_prompt if is_long(tokens) else rates,
                tokens,
                includes_cached=includes_cached,
            )
            for tokens in requests
        ),
        Decimal(0),
    )
    return _quantise(total / _MILLION)


def estimate_asr_cost(
    *,
    provider: str | None,
    host: str | None = None,
    model: str | None = None,
    audio_seconds_transcribed,
) -> Decimal | None:
    """List-rate cost of the audio actually sent to ASR, or None if unpriceable.

    Priced on what was *transcribed*, not what was recorded: a managed provider
    bills the audio it receives, so the VAD pre-pass is a real discount and must
    show as one — measuring that discount is half the reason this table exists.

    *provider* is the resolved adapter name and is used only to rule a run
    out. A self-hosted adapter has no list rate whatever its URL says, and
    checking it first means a local server reachable through a proxy whose
    hostname happens to match a vendor's cannot be billed at that vendor's
    rate. Everything else is decided by *host* and *model*.

    **On Groq this is a floor, not an estimate** — see
    :data:`GROQ_MINIMUM_BILLED_SECONDS`. The per-request 10-second minimum
    applies to every VAD span, most of which are shorter than that, so the real
    invoice is materially higher than the number returned here. It is still
    returned, because "roughly this, and no less" is a great deal more useful
    to an operator sizing a managed tier than no figure at all, and
    ``cost_is_estimate`` is already True on every row.
    """
    if (provider or "").strip().lower() in SELF_HOSTED_ASR:
        return None
    rate = lookup_asr_hourly_rate(host, model)
    if rate is None:
        return None
    try:
        seconds = max(0.0, float(audio_seconds_transcribed or 0.0))
    except (TypeError, ValueError):
        return None
    return _quantise(Decimal(str(seconds)) / Decimal(3600) * rate)


def estimate_costs(
    usage_row,
    *,
    llm_requests: Iterable[TokenCounts] | None = None,
) -> tuple[Decimal | None, Decimal | None, bool, date | None]:
    """Price one usage row: ``(asr_cost, llm_cost, is_estimate, pricing_as_of)``.

    Duck-typed on the columns of :class:`~app.models.session_usage.SessionUsage`
    so it can be called on a row that has not been persisted — which is how it
    is used: ``usage_service`` prices the row on the way in, so the stored
    numbers are the ones computed under the rates named by ``pricing_as_of``,
    and reading them back later needs no pricing logic at all.

    *llm_requests* is the run's LLM tokens request by request, which the row
    does not keep: see :func:`estimate_llm_cost`.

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
        # ``getattr`` with a default, like every other column read here: this
        # is duck-typed on the row rather than typed against it, and a caller
        # holding a row from before these two columns existed should get an
        # unpriced ASR side rather than an AttributeError.
        host=getattr(usage_row, "asr_endpoint_host", None),
        model=getattr(usage_row, "asr_model", None),
        audio_seconds_transcribed=getattr(usage_row, "audio_seconds_transcribed", 0),
    )
    llm_cost = estimate_llm_cost(
        provider=getattr(usage_row, "llm_provider", None),
        model=getattr(usage_row, "llm_model", None),
        prompt_tokens=getattr(usage_row, "llm_prompt_tokens", 0),
        completion_tokens=getattr(usage_row, "llm_completion_tokens", 0),
        cached_tokens=getattr(usage_row, "llm_cached_tokens", 0),
        requests=llm_requests,
    )
    priced = asr_cost is not None or llm_cost is not None
    return asr_cost, llm_cost, True, (PRICING_AS_OF if priced else None)
