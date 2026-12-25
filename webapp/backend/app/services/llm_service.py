"""LLM transport layer — provider-agnostic structured text generation.

Extracted from ``audio_service`` (#134, GM Workbench foundational refactor) as
the low-level layer other services talk to. ``audio_service`` re-exports the
names below unchanged so existing imports (``from app.services.audio_service
import generate_structured_text``) keep working; domain functions that build
lore proposals, name options, stat blocks, etc. still live in
``audio_service`` and call back into this module through that re-export.

generate_structured_text() is the single entry point. Provider selection is
``app.providers.registry`` (#351): a configured provider name wins, and an
unset one falls back to the old URL-substring guess with a log line naming the
field to set. This module keeps the transports; the provider object owns what
genuinely differs between them — declared capabilities, the JSON-schema
spelling, and how usage is reported.

That last one closed a real gap. ``_warn_if_prompt_truncated`` used to be
called from exactly one site — the Ollama path — so a front-truncated prompt on
llama.cpp, Anthropic or OpenAI produced no signal at all. Usage reading is now
normalised through the provider, so one check covers all four, and it is
suppressed only where a low count is genuinely ambiguous (prefix caching).

extract_json_object() tolerantly parses a JSON object out of a raw model
response (handles markdown code fences, leading/trailing prose, and structural
damage such as a truncated tail — see repair_json_object and #279).

A response the model cut short at max_tokens is rejected before it ever reaches
that parser when json_mode is set — see _reject_if_truncated and #293. The
tolerant parser cannot tell a truncated object from a legitimately short one,
so letting one through would silently discard results.

This module must not import from ``audio_service`` — it is the lower layer.

Neither the prompt nor the raw model response is ever written to logs.
"""

import json
import logging
import re

import httpx

from app.config import BASE_LLM_TIMEOUT_SECONDS, ai_timeouts
from app.providers.llm import (
    DEFAULT_CONTEXT_TOKENS as _PROVIDER_DEFAULT_CONTEXT_TOKENS,
    LLMConfig,
    LlmProvider,
    Usage,
)
from app.providers.registry import (
    llm_provider_for,
    openai_model_fields,
    openai_output_cap,
    resolve_llm_provider,
)
from app.services import provider_slots
from app.services.guarded_http import ai_client
from app.services.provider_slots import raise_for_rate_limit
from app.services.usage_meter import record_llm_call

log = logging.getLogger(__name__)

# The GPU-profile structured-generation deadline, re-exported for the callers
# that still name a constant. The number that is actually *used* comes from
# ``ai_timeouts().llm_seconds`` and is resolved per call, because on the CPU
# profile it is six times this (#353) — a module constant read at import cannot
# express that, and a five-minute cap on a CPU box turns "slow" into "failed".
_LLM_TIMEOUT = BASE_LLM_TIMEOUT_SECONDS


# ── Running out of output budget before saying anything (#232, #507) ──────────


class OutputBudgetExhausted(RuntimeError):
    """The model spent its whole output cap before emitting any visible text.

    Raised where a provider reports ``finish_reason="length"`` alongside empty
    content: on a reasoning model that means the entire ``max_tokens`` budget
    went on hidden thinking, so the request did not fail — it simply never got
    as far as an answer.

    A ``RuntimeError`` subclass, deliberately. Every caller that already writes
    ``except RuntimeError`` keeps working unchanged, and so does every test
    matching on the message. What it adds is a *type*, so a caller that can do
    something about the condition — the hardware preflight probe, which retries
    with a budget a thinking model can actually use (#507) — recognises it
    without matching English prose in a message that exists to be read by an
    operator and is therefore free to be reworded.
    """

    def __init__(
        self, message: str, *, provider: str = "", max_tokens: int | None = None
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.max_tokens = max_tokens


class ReplyCutShort(RuntimeError):
    """Prose that had to be whole stopped at the output cap (#1689).

    The message is shown to the GM as the reason their draft failed, so it is
    written for them and names no provider.
    """

    def __init__(self) -> None:
        super().__init__(
            "The AI’s reply stopped before the end, so it wasn’t used. "
            "Try again, or shorten the page first."
        )


# ── A prompt the endpoint itself rejected as too large (#613, #614) ──────────


class ContextWindowExceededError(RuntimeError):
    """The endpoint refused the request because the prompt overran its context.

    Raised where a transport's non-200 response body parses as llama.cpp's
    ``exceed_context_size_error`` shape::

        {"error":{"code":400,"message":"...","type":"exceed_context_size_error",
          "n_prompt_tokens":43382,"n_ctx":40960}}

    which is the server's own, measured token count — a real tokenizer, not
    the char-count estimate this module uses everywhere else. The gap between
    the two is the whole reason this exists: a real merged-transcript prompt
    that :func:`estimate_tokens` sized at 27174 tokens was counted by llama.cpp
    at 43382 against a 40960-token window, a 1.6x under-count, because every
    line of a diarized transcript carries a ``[01:12:47] Name (label): ``
    stamp plus short disfluent fragments that this estimator's constant was
    never tuned against.

    A ``RuntimeError`` subclass, deliberately, for the same reason
    :class:`OutputBudgetExhausted` is one: every caller that already writes
    ``except Exception`` or ``except RuntimeError`` around a
    ``generate_structured_text`` call keeps working completely unchanged if it
    ignores this type, and a caller that *can* recover — the three windowing
    callers this shipped with (#614) — catches the type instead of matching
    English prose in a message an operator is free to reword.

    *n_ctx* and *n_prompt_tokens* are the endpoint's own numbers, verbatim from
    the error body. *estimated_tokens* is what :func:`estimate_tokens` said
    about the prompt actually sent (prompt + system prompt), captured here
    because it is the other half of the ratio a caller needs to calibrate
    against this endpoint — see :func:`record_context_ratio`. *provider* is the
    normalised provider name (``"ollama"``, ``"llamacpp"``), not the
    human-readable label each transport's message text uses.

    Deliberately does **not** carry the endpoint URL: a caller that wants to
    calibrate against it already has ``target.endpoint_url`` in scope, and
    duplicating it here would just be one more thing that could disagree with
    the config the caller is about to retry against.
    """

    def __init__(
        self,
        message: str,
        *,
        n_ctx: int,
        n_prompt_tokens: int,
        estimated_tokens: int,
        provider: str = "",
    ) -> None:
        super().__init__(message)
        self.n_ctx = n_ctx
        self.n_prompt_tokens = n_prompt_tokens
        self.estimated_tokens = estimated_tokens
        self.provider = provider


# ── Prompt budgeting (#331, #336) ─────────────────────────────────────────────
#
# Nothing here estimated prompt size before sending, and nothing checked
# afterwards whether the server had actually consumed the whole prompt. #293
# added a guard for responses truncated at the *output* cap; this is the input
# side of the same problem, and the more dangerous one — an over-long prompt can
# be silently front-truncated, taking the system prompt and speaker legend with
# it and summarising the tail of a session as though it were the whole thing.

# Characters per token. A rough average for English prose with this tokenizer
# family; deliberately on the low side so the estimate errs toward "too big".
# Real counting needs a provider tokenizer, which the provider abstraction
# (#351) will expose — this is good enough to decide whether to chunk.
_CHARS_PER_TOKEN = 3.4

# Fraction of the window a single prompt may occupy. The remainder is for
# generation, which on a self-hosted slot shares the same budget as the prompt —
# and for a reasoning model, thinking tokens come out of it too.
PROMPT_BUDGET_FRACTION = 0.7

# The window assumed when a caller does not declare one. Re-exported, not
# defined: it moved down to ``app.providers.llm`` with :class:`LLMConfig`
# (#484), which is the leaf package and therefore the one place it can live
# without a cycle. The rationale for having a default at all — and for it being
# conservative — is recorded there.
DEFAULT_CONTEXT_TOKENS = _PROVIDER_DEFAULT_CONTEXT_TOKENS


def resolve_window(context_tokens: int | None) -> int:
    """Return the window to budget against, falling back to the safe default."""
    try:
        window = int(context_tokens or 0)
    except (TypeError, ValueError):
        window = 0
    return window if window > 0 else DEFAULT_CONTEXT_TOKENS


def estimate_tokens(text: str) -> int:
    """Approximate the token count of *text*.

    An estimate, not a measurement. It exists to answer "must this be chunked?",
    where being roughly right and slightly pessimistic beats being exact and
    expensive.
    """
    if not text:
        return 0
    return int(len(text) / _CHARS_PER_TOKEN) + 1


def chars_for_token_budget(tokens: int) -> int:
    """The inverse of :func:`estimate_tokens`: characters for a *tokens* budget.

    Exists for the one caller (the lore extraction pipeline, #614) that chunks
    by character count rather than by ``estimate_tokens`` over rendered lines,
    and therefore needs a token budget translated back into characters to
    re-chunk a rejected prompt at a corrected size. Uses the same
    ``_CHARS_PER_TOKEN`` constant ``estimate_tokens`` does, so the two stay
    consistent by construction rather than by two constants that could drift.
    """
    return max(1, int(tokens * _CHARS_PER_TOKEN))


def prompt_budget_tokens(context_tokens: int) -> int:
    """Largest prompt, in tokens, that may be sent against *context_tokens*."""
    return max(1, int(context_tokens * PROMPT_BUDGET_FRACTION))


def fits_in_context(text: str, context_tokens: int) -> bool:
    """True when *text* fits within the prompt budget for *context_tokens*."""
    return estimate_tokens(text) <= prompt_budget_tokens(context_tokens)


# ── Per-endpoint calibration, learned from a rejection (#613, #614) ───────────
#
# estimate_tokens() is a fixed char/token ratio, picked to be "roughly right
# and slightly pessimistic" for ordinary prose (see the constant's own
# comment) — and #613's scope decision is that it stays that way: the beats
# pipeline's summaries are good today on the strength of it, and are not being
# re-tuned. What follows is a recovery path for the callers whose text does
# not look like the prose it was tuned on, discovered only when the endpoint
# itself says so.
#
# One process-wide cache keyed by endpoint URL, not one per LLMConfig or
# provider adapter — the same reasoning as the ASR capability cache
# (``app.providers.asr``, see the comment above ``_capability_cache`` there):
# a fresh LLMConfig/adapter is built per call, so anything held on an instance
# would never be seen again by the next call that needs it, and the thing
# being learned — how far off this *endpoint's* tokenizer runs from our
# estimate for this *kind* of text — is a property of the endpoint, not of
# whichever caller happened to trip the rejection first.
#
# Not keyed on API key or model, for the same reason the ASR cache is not
# keyed on API key: a rotated key does not change how the server counts
# tokens, and keying on it would silently double the cache on every rotation
# for no benefit. A model swap behind the same URL could in principle change
# the tokenizer — accepted, because the alternative (probing per model) is not
# available from a 400 response, and the cost of being wrong is a window sized
# a little more conservatively than necessary, not a rejected request.
_context_ratio_cache: dict[str, float] = {}


def reset_context_ratio_cache() -> None:
    """Forget every calibrated endpoint. For tests, and for nothing else.

    Mirrors ``app.providers.asr.reset_capability_cache`` — a test that scripts
    one endpoint's rejection must not leave a ratio behind for the next test's
    endpoint of the same URL.
    """
    _context_ratio_cache.clear()


def record_context_ratio(
    endpoint_url: str, *, n_prompt_tokens: int, estimated_tokens: int
) -> float | None:
    """Record how far *endpoint_url*'s own count ran past our estimate.

    Keeps the **highest** ratio observed per endpoint: the budget a caller
    re-splits against has to survive the worst under-count seen so far, not
    the average one, so a better (lower) ratio measured later must never
    overwrite a worse one already on file.

    A ratio at or below 1.0 is ignored outright — the estimate was already
    pessimistic, or exactly right, so there is nothing to correct, and storing
    it would let one lucky prompt erase a real measurement made moments
    earlier. ``estimated_tokens <= 0`` (a caller that measured nothing usable)
    is likewise a no-op.

    Returns the ratio now in effect for *endpoint_url* — the one just
    recorded, or whatever higher ratio was already cached — or ``None`` when
    there was nothing to record and nothing was cached before. Callers do not
    need the return value to apply the correction; :func:`effective_prompt_budget_tokens`
    reads the cache itself. It exists so a caller can log what it just learned
    without a second lookup.
    """
    key = endpoint_url.rstrip("/")
    if estimated_tokens <= 0:
        return _context_ratio_cache.get(key)
    ratio = n_prompt_tokens / estimated_tokens
    if ratio <= 1.0:
        return _context_ratio_cache.get(key)
    if ratio > _context_ratio_cache.get(key, 0.0):
        _context_ratio_cache[key] = ratio
    return _context_ratio_cache.get(key)


def effective_prompt_budget_tokens(context_tokens: int, endpoint_url: str) -> int:
    """:func:`prompt_budget_tokens`, narrowed by whatever *endpoint_url* has taught us.

    Behaves exactly as :func:`prompt_budget_tokens` when nothing has been
    calibrated for this endpoint, which is every endpoint until its first
    rejection — a call that already succeeds today is completely unaffected by
    this function existing (#613's scope boundary: nothing here changes
    ``estimate_tokens``, ``_CHARS_PER_TOKEN`` or ``PROMPT_BUDGET_FRACTION``,
    and no successful call ever reaches the code path that populates the
    cache). Once a rejection has recorded a ratio, the ordinary budget is
    divided by it, so a caller re-splitting after a
    :class:`ContextWindowExceededError` asks for windows sized against what
    this endpoint has already demonstrated it can actually hold, not against
    the estimate that just got a request rejected.

    Deliberately **never written back to settings.** ``target.context_tokens``
    is the operator's own hand-set value, ``Settings.llm_config`` is stored
    encrypted, and ``LLMConfig`` is a frozen dataclass — persisting a learned
    correction into any of them would be a silent, unauditable config edit,
    exactly the shape of bug this module exists to avoid elsewhere (see
    ``num_ctx`` in :func:`_structured_ollama`). This cache is process-local and
    in-memory on purpose: a fresh process re-learns the ratio on its first
    rejection rather than trusting a stale one, and no operator-visible number
    ever moves without the operator moving it.
    """
    budget = prompt_budget_tokens(context_tokens)
    ratio = _context_ratio_cache.get(endpoint_url.rstrip("/"))
    if not ratio:
        return budget
    return max(1, int(budget / ratio))


_WORD_RE = re.compile(r"[a-z0-9']+")


def rank_by_word_overlap(query: str, entries: list[dict], limit: int) -> list[dict]:
    """Return the *limit* entries sharing the most words with *query*.

    Something has to be dropped once a campaign wiki outgrows the context
    window. The question is which — and "whatever the query returned first",
    which in practice meant alphabetical, is the worst answer available: a
    campaign with 200 NPCs answered every question, and matched every new
    candidate, against the ones whose names start with A (#340).

    Word overlap is a crude relevance signal. It needs no index, is
    deterministic, and beats alphabetical by a wide margin. Ties break on title
    so the same input builds the same prompt twice running.

    Entries are dicts with ``title`` and ``body`` keys. Returns *entries*
    unchanged when it already fits.
    """
    if len(entries) <= limit:
        return entries

    asked = set(_WORD_RE.findall(query.lower()))

    def _score(entry: dict) -> tuple[int, str]:
        title = str(entry.get("title") or "")
        words = set(_WORD_RE.findall(f"{title} {entry.get('body') or ''}".lower()))
        # Negated so a plain ascending sort puts the best matches first.
        return (-len(asked & words), title.lower())

    return sorted(entries, key=_score)[:limit]


def truncate(text: str | None, limit: int) -> str:
    """Cut *text* to *limit* characters, marking that something was dropped."""
    if not text:
        return ""
    text = text.strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def truncate_keeping_ends(text: str | None, limit: int) -> str:
    """Truncate from the *middle*, keeping both the opening and the closing.

    Plain head-truncation is wrong for a session summary used as context (#271):
    the end is where the party actually left off — the cliffhanger, the
    unresolved threat, the door they just opened — and that is usually the most
    useful sentence in it. But the opening establishes who and where, which is
    worth keeping too. So keep roughly the first third and the last two thirds
    and mark the gap, rather than silently dropping the ending.

    Lives here, in the lowest layer, because it is needed on both sides of the
    ``generation_service`` → ``audio_service`` dependency and importing upward
    would be circular (#340).
    """
    if not text:
        return ""
    text = text.strip()
    if len(text) <= limit:
        return text
    marker = "\n  […]\n"
    budget = limit - len(marker)
    if budget <= 0:
        return text[:limit].rstrip() + "…"
    head = budget // 3
    tail = budget - head
    return text[:head].rstrip() + marker + text[-tail:].lstrip()


def sample_evenly(text: str | None, limit: int, blocks: int = 8) -> str:
    """Keep *limit* characters spread evenly across the whole of *text*.

    For extraction — "who and what appeared in this session" — no contiguous
    slice is the right answer. Head truncation keeps the first twenty minutes of
    a three-hour session and every NPC introduced after that simply never
    existed; middle-out keeps both ends and loses the middle. Entities are
    introduced throughout, so coverage beats continuity (#340).

    Splits *text* into *blocks* equal spans of lines and takes an equal share of
    each, marking the gaps. Falls back to :func:`truncate_keeping_ends` when the
    text is too short to divide usefully.
    """
    if not text:
        return ""
    text = text.strip()
    if len(text) <= limit:
        return text

    marker = "\n  […]\n"
    gaps = len(marker) * (blocks - 1)
    per_block = (limit - gaps) // blocks
    lines = text.splitlines()
    if len(lines) <= blocks or per_block < 1:
        return truncate_keeping_ends(text, limit)

    step = len(lines) / blocks
    kept = []
    for i in range(blocks):
        block = "\n".join(lines[int(i * step) : int((i + 1) * step)])
        # Every block contributes its opening, except the last, which
        # contributes its close — otherwise the very end of the session falls
        # off the back of the final block and is lost exactly as it was under
        # head truncation, just less obviously.
        block = (
            block[-per_block:].lstrip()
            if i == blocks - 1
            else block[:per_block].rstrip()
        )
        if block:
            kept.append(block)
    return marker.join(kept)


# Upper bound on truncate-and-close attempts in repair_json_object. Each attempt
# is a full json.loads of the (already small) response, so this only exists to
# keep a pathological response from turning into quadratic work.
_MAX_JSON_REPAIR_ATTEMPTS = 200


def _parse_context_exceeded_error(body_text: str) -> tuple[int, int] | None:
    """Return ``(n_ctx, n_prompt_tokens)`` when *body_text* is llama.cpp's
    ``exceed_context_size_error``, else ``None``.

    The shape being matched, verbatim from a real rejection (#613)::

        {"error":{"code":400,"message":"...","type":"exceed_context_size_error",
          "n_prompt_tokens":43382,"n_ctx":40960}}

    Deliberately defensive at every step — a malformed body, a body that is
    valid JSON but not an object, an ``error`` that is not an object, a
    ``type`` that is not this one, or ``n_ctx``/``n_prompt_tokens`` that are
    missing or not coercible to ``int`` all return ``None`` rather than raise.
    A 400 of any other shape must still become the plain, unchanged
    ``RuntimeError`` every caller already catches — see
    :func:`_raise_for_transport_error`, which is the only caller of this
    function and treats ``None`` exactly that way.
    """
    try:
        payload = json.loads(body_text)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    if not isinstance(error, dict):
        return None
    if error.get("type") != "exceed_context_size_error":
        return None
    try:
        n_ctx = int(error.get("n_ctx"))
        n_prompt_tokens = int(error.get("n_prompt_tokens"))
    except (TypeError, ValueError):
        return None
    return n_ctx, n_prompt_tokens


def _raise_for_transport_error(
    resp: httpx.Response,
    *,
    label: str,
    provider: str,
    prompt: str,
    system_prompt: str,
) -> None:
    """Raise for a non-200 *resp*: :class:`ContextWindowExceededError` when the
    body says the prompt overran the endpoint's context window, else the same
    plain ``RuntimeError`` every transport has always raised. A no-op when
    *resp* is a 200.

    *label* is the exact word each transport's message has always used
    ("Ollama", "llama.cpp") — kept separate from *provider* (the normalised
    ``capabilities.name``, e.g. ``"ollama"``, carried on the raised exception)
    so the generic-shaped-400 message is unchanged, character for character
    (#614: a reworded message is exactly the kind of drive-by "improvement"
    that would silently break a test — or an operator's grep — matching the
    old one for no functional gain).

    Parses the **untruncated** ``resp.text``. Every call site's own
    ``resp.text[:200]`` truncation, kept below for the generic message, exists
    only for a human reading a log line; the ``exceed_context_size_error``
    body only just fits inside 200 characters, so truncating before parsing
    would silently disable recognising the one payload this function exists
    to recognise.
    """
    if resp.status_code == 200:
        return
    parsed = _parse_context_exceeded_error(resp.text)
    if parsed is not None:
        n_ctx, n_prompt_tokens = parsed
        estimated = estimate_tokens(prompt) + estimate_tokens(system_prompt)
        raise ContextWindowExceededError(
            f"{label} returned {resp.status_code}: the prompt "
            f"({n_prompt_tokens} tokens, counted by the endpoint) exceeds its "
            f"{n_ctx}-token context window (estimated {estimated} tokens here).",
            n_ctx=n_ctx,
            n_prompt_tokens=n_prompt_tokens,
            estimated_tokens=estimated,
            provider=provider,
        )
    raise RuntimeError(f"{label} returned {resp.status_code}: {resp.text[:200]}")


def _is_ollama_url(url: str) -> bool:
    """Return True if *url* looks like an Ollama endpoint.

    Ollama's default port is 11434 and its hostname often contains 'ollama'.
    """
    return ":11434" in url or "ollama" in url.lower()


def _reject_if_truncated(
    *,
    truncated: bool,
    json_mode: bool,
    provider: str,
    completion_tokens: int | None = None,
    whole: bool = False,
) -> bool:
    """Handle a response the model stopped because it ran out of output budget.

    Returns whether the response was truncated. **Raises for structured output
    and returns for prose**, and that asymmetry is deliberate — see below before
    "fixing" either half to match the other.

    Structured output (``json_mode=True``) **raises.** A response cut off at
    ``max_tokens`` is not a short answer, it is a structurally incomplete
    object, and ``repair_json_object`` will faithfully salvage the longest
    parsing prefix from it — turning "12 proposals, 9 of them lost" into
    "3 proposals", with nothing to distinguish that from a session which
    genuinely had 3 (#293). Rejecting is the only honest option: the caller can
    retry with a larger budget, but it cannot detect the loss on its own.

    Prose output (``json_mode=False``) **returns, flagged.** Ryan's call on
    #338, recorded 2026-08-28: half a summary a GM can read and correct beats no
    summary at all, which is what raising here would produce. Partial prose is
    merely short; partial JSON is untrustworthy. A GM can see that a summary
    stops mid-sentence and fix it — nobody can see that a proposal list quietly
    lost nine entries.

    That leniency is only defensible while the truncation is *visible*. Callers
    on the summary path pass a record through so it reaches
    ``SummarisationRun.truncated`` and, from there, the GM; the return value is
    what carries it up. A caller that ignores the return value and logs nothing
    turns "returned, flagged" back into "silently clipped", which is the bug and
    not the policy.

    Prose that *replaces* existing text (``whole=True``) **raises**
    :class:`ReplyCutShort` (#1689). A rewritten wiki page that stops halfway is
    not a short page: approving it deletes the half that is missing, and the
    text it replaces was fine. Refusing loses nothing, because the page is still
    there.

    Neither the prompt nor the response is logged — only the token count.
    """
    if not truncated:
        return False
    log.warning(
        "%s hit the output cap (completion_tokens=%s); response is truncated — %s",
        provider,
        completion_tokens if completion_tokens is not None else "unknown",
        "rejecting, structured output cannot be partial"
        if json_mode
        else "rejecting, this reply replaces existing text"
        if whole
        else "returning the prose as-is",
    )
    if json_mode:
        raise RuntimeError(
            f"{provider} truncated its response at the output cap (max_tokens). "
            "A partial JSON object cannot be trusted — retry with a higher "
            "max_tokens, or send less context."
        )
    if whole:
        raise ReplyCutShort()
    return True


def preflight_prompt(
    *,
    prompt: str,
    context_tokens: int,
    provider: str,
    system_prompt: str = "",
) -> bool:
    """Warn when *prompt* is too large for *context_tokens*. Returns "it fits".

    The input-side counterpart to :func:`_warn_if_prompt_truncated`, and the
    earlier of the two: this runs before the request, so the log line exists
    even when the provider reports nothing back (llama.cpp with context shift
    enabled returns a perfectly ordinary 200 for a prompt whose front it just
    discarded).

    Deliberately a warning and not a raise, which is a **departure from #336**,
    whose acceptance criteria ask for over-budget prompts to "route to the
    chunked path". Two reasons. Routing is not available from here: this layer
    cannot know how to split a lore-merge or statblock prompt, and only the
    callers that own a chunked path — :func:`audio_service.summarise`,
    ``extraction_windows`` — can do it. And the number being compared is an
    estimate: ``estimate_tokens`` is characters over a constant and deliberately
    runs pessimistic, so a raise here would refuse prompts that would have
    worked. Refusing to summarise a session beats summarising a tenth of one,
    but it does not beat summarising all of it.

    ``_warn_if_prompt_truncated`` made the same call for the same kind of
    reason (its count is ambiguous under prefix caching). Both become hard
    checks once the provider abstraction can declare a real tokenizer and
    whether the backend front-truncates (#351, v4.2.0).

    Neither prompt nor system prompt is logged — only sizes.
    """
    estimated = estimate_tokens(prompt) + estimate_tokens(system_prompt)
    budget = prompt_budget_tokens(context_tokens)
    if estimated <= budget:
        return True
    log.warning(
        "%s prompt is ~%d tokens against a %d-token budget (%d-token window at "
        "%.0f%%) — it will be sent anyway, but a backend that front-truncates "
        "will drop the system prompt and the speaker legend and answer from "
        "what is left. Raise the context window in Admin → Bot Settings if the "
        "endpoint really is larger.",
        provider,
        estimated,
        budget,
        context_tokens,
        PROMPT_BUDGET_FRACTION * 100,
    )
    return False


# Below this fraction of the estimated prompt size, the server almost certainly
# did not see the whole prompt. Generous, because the estimate is approximate.
_PROMPT_CONSUMED_MIN_RATIO = 0.5


def _warn_if_prompt_truncated(
    *,
    prompt: str,
    consumed_tokens,
    provider: str,
    prompt_caching: bool = False,
) -> bool:
    """Log when a provider reports consuming far fewer prompt tokens than sent.

    Returns True when the warning fired, so the run can record that truncation
    was detected on it (#1187). False means "not detected", which includes the
    providers that cannot be checked.

    Deliberately a warning rather than a hard failure. Providers that cache a
    prompt prefix legitimately report only the newly evaluated tokens, so a low
    count is ambiguous — it means either "your prompt was truncated" or "most of
    it was already cached", and from here those look identical.

    *prompt_caching* is that declaration, arriving with the provider abstraction
    (#351): on a caching provider the check is skipped outright rather than
    firing a warning nobody can act on. It stays a warning and not a raise on
    the others because ``estimate_tokens`` is deliberately pessimistic — see
    :func:`preflight_prompt`, which made the same call for the same reason.
    """
    if prompt_caching:
        # A low count here means "cache hit" at least as often as "truncated",
        # and a warning that cries wolf on every second request trains an
        # operator to ignore the one that matters.
        return False
    try:
        consumed = int(consumed_tokens)
    except (TypeError, ValueError):
        return False
    if consumed <= 0:
        return False

    estimated = estimate_tokens(prompt)
    if estimated and consumed < _PROMPT_CONSUMED_MIN_RATIO * estimated:
        log.warning(
            "%s reported consuming %d prompt tokens against an estimated %d — "
            "the prompt may have been truncated, or a cached prefix reused. "
            "If summaries look like they cover only part of the input, check "
            "the configured context window.",
            provider,
            consumed,
            estimated,
        )
        return True
    return False


def _check_usage(
    *,
    provider: LlmProvider,
    payload: dict,
    prompt: str,
    json_mode: bool,
    target: LLMConfig | None = None,
    whole: bool = False,
) -> Usage:
    """Run both truncation checks against one provider's response, and count it.

    The single place either check happens, so a new transport cannot forget one
    — which is exactly how three of the four paths ended up with no input-side
    check at all. Returns the normalised :class:`Usage` so callers can record
    it (``SummarisationRun.truncated``).

    It is also where per-session cost telemetry is taken (#357). Every transport
    already comes through here with a parsed response in hand, so metering here
    counts each of them — and each one written later — without a line at any
    call site and without threading an accumulator down through the pipeline;
    see :mod:`app.services.usage_meter` for why that inversion matters. The
    meter is inert unless a scope is open, so a GM's ad-hoc generation is not
    billed to whatever session ran last.

    *target* is what the call was aimed at. Needed only to name the model in the
    telemetry — the provider object knows which adapter it is but not, reliably,
    which model id the operator configured. Optional so a transport that does
    not have one still gets both checks.

    Output-side raises for structured output, and for prose that has to be
    *whole*, and returns for the rest; that asymmetry is settled and
    load-bearing, see :func:`_reject_if_truncated`. It runs last: a reply that
    is refused was still paid for, so it is counted first.
    """
    usage = provider.read_usage(payload)
    prompt_truncated = _warn_if_prompt_truncated(
        prompt=prompt,
        consumed_tokens=usage.prompt_tokens,
        provider=provider.capabilities.name,
        prompt_caching=provider.capabilities.prompt_caching,
    )
    checked = Usage(
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=usage.completion_tokens,
        truncated=bool(usage.truncated),
        cached_tokens=usage.cached_tokens,
    )
    record_llm_call(
        checked,
        provider=provider.capabilities.name,
        model=(target.model if target is not None else "") or "",
        prompt_truncated=prompt_truncated,
    )
    _reject_if_truncated(
        truncated=checked.truncated,
        json_mode=json_mode,
        provider=provider.capabilities.name,
        completion_tokens=usage.completion_tokens,
        whole=whole,
    )
    return checked


_LORE_PROPOSAL_SYSTEM_PROMPT = (
    "You are a campaign continuity editor for a tabletop RPG wiki. "
    "You review one session's summary/transcript alongside the current approved lore. "
    "Return only JSON shaped like "
    '{"proposals":[{"entry_type":"<type>",'
    '"title":"...","body":"...","proposed_for_entry_id":"uuid-or-null"}]}. '
    "Valid entry_type values: player_character, npc, settlement, country, geography, "
    "organization, deity, business, historical_event, artifact, creature, concept, document. "
    "Use proposed_for_entry_id when the session materially updates an existing lore entry. "
    "Use null when a genuinely new lore entry should be created. "
    "Do not invent facts unsupported by the supplied session context. "
    "Prefer 0-6 high-signal proposals over speculative or low-value ones."
)


async def generate_structured_text(
    prompt: str,
    target: LLMConfig,
    *,
    system_prompt: str = _LORE_PROPOSAL_SYSTEM_PROMPT,
    max_tokens: int | None = 2048,
    json_mode: bool = True,
    timeout: float | None = None,
    json_schema: dict | None = None,
    wait_for_slot: bool = True,
    whole: bool = False,
) -> str:
    """Return a text completion for the given prompt.

    By default requests JSON output (json_mode=True) as required by lore
    proposal tasks.  Pass json_mode=False for prose outputs such as the
    campaign storyline.  Pass ``timeout=ai_timeouts().prose_seconds`` for
    long-form prose.

    ``timeout=None`` (the default) resolves ``ai_timeouts().llm_seconds`` at
    call time rather than at import, which is what lets the CPU profile apply
    at all: the value is a property of the hardware the endpoint runs on, and
    that is not known when this module is loaded (#353).

    Pass ``max_tokens=None`` to opt out of an output cap entirely, which is
    useful for prose flows where the model may use reasoning tokens before
    producing visible output (e.g. local reasoning models). Anthropic still
    requires a value, so a high fallback is used there; OpenAI / llama.cpp
    omit the field when None.

    *target* carries the whole destination — endpoint, key, model, window and
    provider name — as one object, and is passed on unchanged (#484). That is
    the point: an endpoint and a window and a provider name that disagree
    describe a deployment nobody has, and the loose form let a new call site
    omit one field of a config it was already holding, which is how seventeen of
    eighteen sites ended up with no declared window (#337) and how a self-hoster
    behind a gateway could be routed correctly on some paths and not others.

    Pass *json_schema* to constrain the response to a shape rather than merely
    asking for "some JSON". Every provider here supports it, and each spells it
    differently — see :func:`_apply_json_schema`. It is worth passing wherever
    the shape is known: on llama.cpp and Ollama the schema becomes a decoding
    grammar, so a small local model *cannot* emit malformed JSON, which is the
    difference between a 3B model being usable for this and not. Callers
    without a fixed shape omit it and rely on the tolerant parser as before.

    The request holds one of the provider's concurrency slots for its duration
    (#356), waiting in place if they are all busy. Anything running inside an
    HTTP request already skips that wait automatically — see
    ``provider_slots.serving_a_request`` — so ``wait_for_slot=False`` is only
    for a caller outside one that still must not block, such as a probe.

    Pass ``whole=True`` when the reply takes the place of text that already
    exists, such as a rewritten wiki page. Prose cut off at the output cap then
    raises :class:`ReplyCutShort` instead of coming back short (#1689).
    """
    # Resolved once, here, rather than in each provider function: every path
    # below budgets against the same number, and a caller that declared nothing
    # gets a real window instead of no budgeting at all (#336, #337).
    #
    # An explicit ``target.context_tokens`` still wins — an operator who has
    # measured their endpoint knows better than a class default. Only when it is
    # unset does the provider's own declared window apply, which for Anthropic
    # and OpenAI is the model's documented window and therefore more accurate
    # than the universal conservative default. Ollama and llama.cpp declare that
    # same conservative number, so the local paths are unchanged.
    llm = llm_provider_for(target)
    window = llm.capabilities.context_tokens
    name = llm.capabilities.name

    if timeout is None:
        timeout = ai_timeouts().llm_seconds

    preflight_prompt(
        prompt=prompt,
        context_tokens=window,
        provider=name,
        system_prompt=system_prompt,
    )

    async def _send() -> str:
        if name == "anthropic":
            return await _structured_anthropic(
                prompt,
                target,
                system_prompt=system_prompt,
                max_tokens=max_tokens,
                json_mode=json_mode,
                timeout=timeout,
                json_schema=json_schema,
                provider=llm,
                whole=whole,
            )
        if name == "openai":
            return await _structured_openai(
                prompt,
                target,
                system_prompt=system_prompt,
                max_tokens=max_tokens,
                json_mode=json_mode,
                timeout=timeout,
                json_schema=json_schema,
                provider=llm,
                whole=whole,
            )
        if name == "ollama":
            return await _structured_ollama(
                prompt,
                target,
                system_prompt=system_prompt,
                json_mode=json_mode,
                timeout=timeout,
                json_schema=json_schema,
                provider=llm,
                whole=whole,
            )
        return await _structured_llamacpp(
            prompt,
            target,
            system_prompt=system_prompt,
            max_tokens=max_tokens,
            json_mode=json_mode,
            timeout=timeout,
            json_schema=json_schema,
            provider=llm,
            whole=whole,
        )

    # One place, covering every structured path (#356). The alternative — a cap
    # at each of the eighteen call sites — is the shape of bug this module was
    # extracted to stop: seventeen of them would be right and the eighteenth,
    # written next month, would not, with no test able to notice.
    return await provider_slots.run_with_slot(
        _send,
        kind=provider_slots.KIND_LLM,
        provider=name,
        host=provider_slots.endpoint_host(target.endpoint_url),
        limit=provider_slots.resolve_limit(
            provider_slots.KIND_LLM, llm.capabilities.concurrency_limit
        ),
        ttl=provider_slots.call_lease_ttl(timeout),
        wait_seconds=(
            provider_slots.LLM_WAIT_CEILING_SECONDS if wait_for_slot else 0.0
        ),
    )


def _apply_json_schema(body: dict, provider: str, schema: dict | None) -> None:
    """Attach *schema* to *body* in the shape *provider* expects, in place.

    Four providers, four spellings — including two that look alike and are not:
    llama.cpp puts the schema directly under ``response_format`` while OpenAI
    nests it one level deeper under a ``json_schema`` key. Getting that wrong
    fails only at runtime, against a backend the developer may not have, which
    is the same shape of bug as the Anthropic prefill this replaced. Keeping all
    four in one place is the point.

    A ``None`` schema leaves *body* alone: the caller has already set whatever
    "just give me JSON" mode the provider offers.
    """
    if not schema:
        return
    if provider == "anthropic":
        # Only json_schema exists here — there is no free-form JSON mode — and
        # every object in the schema must set additionalProperties: false.
        body["output_config"] = {"format": {"type": "json_schema", "schema": schema}}
    elif provider == "openai":
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": "quest_board_response",
                "schema": schema,
                "strict": True,
            },
        }
    elif provider == "llamacpp":
        # BOTH spellings, deliberately (#281).
        #
        # llama.cpp's own README documents the flat form — the schema directly
        # under response_format — and #339 shipped only that on the strength of
        # it. Tested against a real endpoint, the flat form is **silently
        # ignored**: an impossible schema returns 200 instead of erroring, and
        # an adversarial prompt walks straight through it and returns prose.
        # Every json_schema call in production was doing nothing at all.
        #
        # The OpenAI-nested form is enforced on that same endpoint: the same
        # adversarial prompt comes back schema-conformant, and an impossible
        # schema 400s with a grammar-compilation error. The difference is that
        # "llama.cpp" in the wild is often a router or proxy in front of
        # llama.cpp that implements the OpenAI contract and not the native one.
        #
        # A self-hoster's endpoint could be either, and we cannot ask. Sending
        # both costs a duplicated schema in the request body and is harmless on
        # every server tested — each reads the key it knows and ignores the
        # other. Guessing one and being wrong costs the guarantee entirely,
        # silently, which is what happened here.
        body["response_format"] = {
            "type": "json_schema",
            "schema": schema,
            "json_schema": {
                "name": "quest_board_response",
                "schema": schema,
                "strict": True,
            },
        }
    elif provider == "ollama":
        # `format` takes the schema object itself, in place of the string "json".
        body["format"] = schema


async def _structured_ollama(
    prompt: str,
    target: LLMConfig,
    *,
    system_prompt: str,
    json_mode: bool = True,
    timeout: float | None = None,
    json_schema: dict | None = None,
    provider: LlmProvider | None = None,
    whole: bool = False,
) -> str:
    if timeout is None:
        timeout = ai_timeouts().llm_seconds
    provider = provider or resolve_llm_provider(
        target.endpoint_url,
        provider="ollama",
        model=target.model,
        context_tokens=target.context_tokens,
    )
    url = f"{target.endpoint_url.rstrip('/')}/api/generate"
    body = {
        "model": target.model or "llama3",
        "system": system_prompt,
        "prompt": prompt,
        "stream": False,
    }
    # Ollama's default context is 2048-4096 tokens and it **silently truncates**
    # anything longer — no error, no warning, a plausible-looking answer built
    # from a fraction of the input. `num_ctx` was never set anywhere in this
    # repository, so every Ollama deployment had been summarising roughly 2-3%
    # of a session while presenting it as the whole thing (#337). Ollama is the
    # most likely local backend a self-hoster reaches for, which makes this the
    # quietest failure in the product.
    #
    # Unconditional, not `if context_tokens:`. That guard was the bug's second
    # half: it made the protection opt-in, and seventeen of eighteen call sites
    # did not opt in. An undeclared window now resolves to the conservative
    # default (see DEFAULT_CONTEXT_TOKENS) — which is still eight times what
    # Ollama would have applied on its own, and the same value the summarise
    # path, the largest prompt in the product, has been sending all along.
    body["options"] = {
        **body.get("options", {}),
        "num_ctx": provider.capabilities.context_tokens,
    }
    if json_mode:
        body["format"] = "json"
        # Ollama's analogue of the llama.cpp chat_template_kwargs switch below
        # (#232) — without it a reasoning model spends its whole budget in the
        # separate "thinking" field and "response" comes back empty. Scoped to
        # json_mode for the same reason: structured output never benefits from
        # reasoning tokens, so turning it off is always safe here, whereas
        # prose generation may genuinely want them (see _structured_llamacpp).
        body["think"] = False
        # Greedy decoding, as on the llama.cpp path (#423) and for the same
        # reason: extraction against a fixed schema has one right answer, and
        # sampling variety can only move away from it.
        #
        # Honesty about verification: the llama.cpp change was measured against
        # real hardware, this one was not — no Ollama instance was reachable.
        # It goes in anyway because self-hosted is a first-class target and
        # leaving Ollama with an 8x variance bug is worse than the small risk
        # here; ``options`` is already the shape this function uses for num_ctx
        # above, so it is a proven envelope, not a guess at one. Worth probing
        # on a real Ollama alongside the ``format: <schema>`` question.
        body["options"] = {**body.get("options", {}), "temperature": 0}
        provider.apply_schema(body, json_schema)
    async with ai_client(
        timeout=timeout, campaign_address=target.campaign_address
    ) as client:
        resp = await client.post(url, json=body)
    raise_for_rate_limit(resp, provider="ollama")
    _raise_for_transport_error(
        resp,
        label="Ollama",
        provider="ollama",
        prompt=prompt,
        system_prompt=system_prompt,
    )
    data = resp.json()
    _check_usage(
        provider=provider,
        payload=data,
        prompt=prompt,
        json_mode=json_mode,
        target=target,
        whole=whole,
    )
    return (data.get("response") or "").strip()


async def _structured_llamacpp(
    prompt: str,
    target: LLMConfig,
    *,
    system_prompt: str,
    max_tokens: int | None,
    json_mode: bool = True,
    timeout: float | None = None,
    json_schema: dict | None = None,
    provider: LlmProvider | None = None,
    whole: bool = False,
) -> str:
    if timeout is None:
        timeout = ai_timeouts().llm_seconds
    provider = provider or resolve_llm_provider(
        target.endpoint_url,
        provider="llamacpp",
        model=target.model,
        context_tokens=target.context_tokens,
    )
    if not target.model:
        raise RuntimeError(
            "LLM model name is required for llama.cpp — set it in Admin → Bot Settings."
        )
    url = f"{target.endpoint_url.rstrip('/')}/v1/chat/completions"
    headers = {"Authorization": f"Bearer {target.api_key}"} if target.api_key else {}
    body = {
        "model": target.model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
        # Reasoning models (e.g. Qwen3 served via llama.cpp) otherwise spend the
        # entire max_tokens budget on hidden reasoning_content before emitting a
        # single character of JSON, yielding an empty/truncated response. Both
        # llama.cpp and vLLM forward chat_template_kwargs into the chat template,
        # which turns the think block off for models that honour it and is
        # silently ignored by those that don't. Structured output never benefits
        # from reasoning tokens, so disabling it is always safe under json_mode.
        #
        # Deliberately NOT sent for prose (json_mode=False, #232): prose flows
        # pass max_tokens=None precisely so a reasoning model can spend tokens
        # thinking before it writes, on the theory that the reasoning improves
        # narrative quality — turning it off there would be a quality
        # trade-off this module has no basis to make on the operator's behalf.
        body["chat_template_kwargs"] = {"enable_thinking": False}
        # Greedy decoding, for the same reason and with the same boundary as
        # enable_thinking above (#423). llama.cpp's default sampling is tuned
        # for creative writing, and we were sending none of our own — so every
        # structured extraction ran at that default. Extraction against a fixed
        # schema has nothing to gain from sampling diversity: there is one right
        # answer in the transcript and variety can only move away from it.
        #
        # Measured, not assumed. Against the dev llama.cpp server, three
        # identical beat-extraction requests returned three different bodies;
        # with temperature 0, five identical requests returned five identical
        # bodies. End to end that showed up as summary coverage varying 8x run
        # to run on one real session — a GM could get 1 of 11 events or 8 of 11
        # from the same recording, with nothing reporting that anything was
        # wrong. ``top_k: 1`` was also tried and is redundant: temperature 0 is
        # already greedy here, and it produced a byte-identical response.
        #
        # Not sent for prose (json_mode=False), matching #232's reasoning: for
        # narrative the operator may well want the variety, and that is not a
        # trade-off this module should make on their behalf.
        body["temperature"] = 0
        # Replaces the json_object mode above: llama.cpp compiles the schema
        # into a GBNF grammar, so a malformed response becomes impossible
        # rather than merely discouraged.
        provider.apply_schema(body, json_schema)
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    async with ai_client(
        timeout=timeout, campaign_address=target.campaign_address
    ) as client:
        resp = await client.post(url, headers=headers, json=body)
    raise_for_rate_limit(resp, provider="llamacpp")
    _raise_for_transport_error(
        resp,
        label="llama.cpp",
        provider="llamacpp",
        prompt=prompt,
        system_prompt=system_prompt,
    )
    data = resp.json()
    choices = data.get("choices", [])
    if not choices:
        raise RuntimeError("llama.cpp returned no choices")
    choice = choices[0]
    content = choice.get("message", {}).get("content") or ""
    if not content.strip():
        finish_reason = choice.get("finish_reason")
        log.warning(
            "llama.cpp returned empty content (finish_reason=%r, usage=%r)",
            finish_reason,
            data.get("usage"),
        )
        if finish_reason == "length":
            # Distinct from the generic case below: the server did not refuse
            # or misbehave, it ran the request to the output cap and simply
            # never got to visible text. For a reasoning model that almost
            # always means the whole budget went on hidden reasoning_content —
            # under json_mode this call already asks the endpoint to disable
            # thinking (chat_template_kwargs above), but not every model
            # honours that, so the operator still needs to be told what to try.
            #
            # Typed (#507) so a caller that can retry with a larger budget can
            # tell this apart from every other RuntimeError this transport
            # raises, without reading the sentence below.
            #
            # Metered before the raise, also #507. The answer is missing but
            # the *tokens are not*: the model decoded a full budget's worth,
            # took real wall clock doing it, and on a self-hosted slot occupied
            # the GPU for all of it. The hardware preflight derives its
            # generation rate from exactly that — completion tokens over
            # elapsed time — so throwing the usage away with the exception is
            # what left the bundled reasoning stack unmeasurable. Every other
            # transport reaches ``_check_usage`` on this path and records it;
            # this one is the only one that raises first.
            #
            # Recorded directly rather than through ``_check_usage`` on
            # purpose: that helper's checks are about whether the returned
            # content can be trusted, and under ``json_mode`` it raises its own
            # error for them. There is no content here to trust — only a
            # measurement to keep.
            record_llm_call(
                provider.read_usage(data),
                provider=provider.capabilities.name,
                model=target.model or "",
            )
            raise OutputBudgetExhausted(
                "LLM hit its output token limit (max_tokens) before producing "
                "any visible text (finish_reason='length'). If this is a "
                "reasoning model, it likely spent the whole budget on hidden "
                "reasoning — disable thinking at the endpoint, or raise "
                "max_tokens in Admin → Bot Settings.",
                provider=provider.capabilities.name,
                max_tokens=max_tokens,
            )
        raise RuntimeError(
            f"LLM returned an empty response (finish_reason={finish_reason!r}). "
            "The prompt may be too long or the model may not support json_object mode."
        )
    _check_usage(
        provider=provider,
        payload=data,
        prompt=prompt,
        json_mode=json_mode,
        target=target,
        whole=whole,
    )
    return content.strip()


async def _structured_anthropic(
    prompt: str,
    target: LLMConfig,
    *,
    system_prompt: str,
    max_tokens: int | None,
    json_mode: bool = True,
    timeout: float | None = None,
    json_schema: dict | None = None,
    provider: LlmProvider | None = None,
    whole: bool = False,
) -> str:
    if timeout is None:
        timeout = ai_timeouts().llm_seconds
    provider = provider or resolve_llm_provider(
        target.endpoint_url,
        provider="anthropic",
        model=target.model,
        context_tokens=target.context_tokens,
    )
    headers = {
        "x-api-key": target.api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": target.model or "claude-haiku-4-5-20251001",
        # Anthropic requires max_tokens; treat None as "no caller-imposed cap"
        # by using a high value that's unlikely to clip wiki-scale prose.
        "max_tokens": max_tokens if max_tokens is not None else 16384,
        "system": system_prompt,
        "messages": [{"role": "user", "content": prompt}],
    }
    if json_mode:
        # No temperature here either, for the same reason as the OpenAI path
        # (#423): extended thinking requires temperature 1 and rejects anything
        # else, so sending 0 would break exactly the models a GM is most likely
        # to pick for this. Deferred to v4.2.0's capability flags.
        #
        # JSON output used to be steered by prefilling the assistant turn with
        # "{". That was removed from Claude 4.6 onward and now returns a 400, so
        # configuring any current model broke every structured feature in the
        # product at once — with an error that reads like a Quest Board bug
        # (#339). The pinned default still accepted it, which is what kept this
        # latent. Callers that declare a shape get it enforced; the rest fall
        # back to the system prompt plus the tolerant parser, same as any other
        # provider without a schema.
        provider.apply_schema(body, json_schema)
    async with ai_client(
        timeout=timeout, campaign_address=target.campaign_address
    ) as client:
        resp = await client.post(target.endpoint_url, headers=headers, json=body)
    raise_for_rate_limit(resp, provider="anthropic")
    if resp.status_code != 200:
        raise RuntimeError(
            f"Anthropic API returned {resp.status_code}: {resp.text[:200]}"
        )
    data = resp.json()
    content = data.get("content", [])
    text = "".join(
        block.get("text", "") for block in content if block.get("type") == "text"
    ).strip()
    _check_usage(
        provider=provider,
        payload=data,
        prompt=prompt,
        json_mode=json_mode,
        target=target,
        whole=whole,
    )
    # No longer re-attaches a leading "{" — nothing is prefilled any more, so the
    # model's own response is already the complete object.
    return text


async def _structured_openai(
    prompt: str,
    target: LLMConfig,
    *,
    system_prompt: str,
    max_tokens: int | None,
    json_mode: bool = True,
    timeout: float | None = None,
    json_schema: dict | None = None,
    provider: LlmProvider | None = None,
    whole: bool = False,
) -> str:
    if timeout is None:
        timeout = ai_timeouts().llm_seconds
    provider = provider or resolve_llm_provider(
        target.endpoint_url,
        provider="openai",
        model=target.model,
        context_tokens=target.context_tokens,
    )
    headers = {"Authorization": f"Bearer {target.api_key}"}
    body: dict = {
        **openai_model_fields(target.model),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
    }
    if max_tokens is not None:
        body.update(openai_output_cap(target.endpoint_url, max_tokens))
    if json_mode:
        body["response_format"] = {"type": "json_object"}
        # No temperature here, unlike the self-hosted paths (#423). Not an
        # oversight: the o-series reasoning models reject any temperature other
        # than the default with a 400, so sending 0 would break every hosted
        # user who has configured one — trading an intermittent quality problem
        # for a total outage. #339 was exactly that shape of mistake, from
        # trusting a documented request field without putting it against the
        # real endpoint, and there is no OpenAI key here to check with.
        # Belongs with v4.2.0's capability flags, which is where "can this
        # provider take a temperature" is supposed to be answerable.
        provider.apply_schema(body, json_schema)
    async with ai_client(
        timeout=timeout, campaign_address=target.campaign_address
    ) as client:
        resp = await client.post(target.endpoint_url, headers=headers, json=body)
    raise_for_rate_limit(resp, provider="openai")
    if resp.status_code != 200:
        raise RuntimeError(f"OpenAI API returned {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    choices = data.get("choices", [])
    if not choices:
        raise RuntimeError("OpenAI returned no choices")
    _check_usage(
        provider=provider,
        payload=data,
        prompt=prompt,
        json_mode=json_mode,
        target=target,
        whole=whole,
    )
    # Null when the model refuses or answers with something other than text; an
    # empty reply, which every caller already handles, not a crash.
    return (choices[0].get("message", {}).get("content") or "").strip()


def _scan_json_structure(
    text: str,
) -> tuple[list[str], bool, list[tuple[int, tuple, bool]]]:
    """Walk a JSON prefix, tracking bracket depth outside string literals.

    Returns ``(stack, in_string, cuts)`` where ``stack`` is the list of still-open
    closing characters (outermost first), ``in_string`` is True if the scan ended
    inside a string literal, and ``cuts`` is a list of ``(index_exclusive,
    stack_at_that_point, is_element_boundary)`` marking positions where the text
    could be truncated.

    ``is_element_boundary`` distinguishes a cut that drops a whole element
    (a comma, or a closed container) from one that merely ends a value inside a
    still-open object (a closing quote). Only the former can be trusted not to
    leave a half-populated object behind, so callers should prefer them.
    """
    stack: list[str] = []
    cuts: list[tuple[int, tuple, bool]] = []
    in_str = False
    esc = False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
                # A closed string ends a *value*, but if we are inside an object
                # that object may still be missing keys — not an element boundary.
                cuts.append((i + 1, tuple(stack), False))
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            stack.append("}")
        elif ch == "[":
            stack.append("]")
        elif ch in "}]":
            if stack and stack[-1] == ch:
                stack.pop()
                cuts.append((i + 1, tuple(stack), True))
            else:
                # Unbalanced close — the structure is broken from here on.
                break
        elif ch == ",":
            # Truncating *before* the comma drops the element that follows it.
            cuts.append((i, tuple(stack), True))
    return stack, in_str, cuts


def repair_json_object(text: str) -> tuple[dict | None, bool]:
    """Parse a JSON object from a model response, repairing structural damage.

    Returns ``(parsed, repaired)``. ``repaired`` is True when the response did
    not parse as-is and structural repair was required — callers that cannot
    tolerate a partially-truncated object (e.g. schema-targeted stat blocks)
    should treat that flag as a reason to reject rather than accept. Returns
    ``(None, False)`` when even the repairs fail. Never raises.

    **Contract, and the one thing to be careful about:** repair preserves the
    longest prefix that parses, so a repaired result can contain an element that
    is *structurally* valid but *semantically* incomplete — e.g. a truncation
    inside ``{"speaker": "B", "quote": "half a sen`` recovers as
    ``{"speaker": "B"}``, an object silently missing the key that mattered.
    There is no general way to tell that apart from an object that legitimately
    omits an optional key, so **callers must validate required fields, not just
    shape** (``extract_highlights`` does: a quote without a non-empty ``quote``
    string is dropped). Where that is not practical, use ``strict=True`` on
    ``extract_json_object`` and reject repaired parses outright.

    Necessary because a JSON-mode endpoint may not actually enforce the grammar
    (#279): a llama.cpp router was observed returning ``finish_reason=stop``
    with a truncated or over-closed object on ~2/3 of large prompts. Every
    repair candidate is validated with ``json.loads`` before being returned, so
    this can only ever return something that genuinely parses.
    """
    if not text or not text.strip():
        return None, False
    candidate = text.strip()
    # Strip markdown code fences (```json ... ``` or ``` ... ```)
    fenced = re.sub(r"^```[a-zA-Z]*\s*", "", candidate)
    fenced = re.sub(r"\s*```$", "", fenced).strip()
    if fenced:
        candidate = fenced

    # 1. Clean parse — the overwhelmingly common case.
    try:
        parsed = json.loads(candidate)
    except ValueError:
        pass
    else:
        if isinstance(parsed, dict):
            return parsed, False
        # Well-formed JSON that simply isn't an object (most often a bare
        # ``[...]`` where the caller expected ``{"key": [...]}``). This is NOT
        # damage, so it must NOT be repaired: digging the first ``{`` out of a
        # valid array would silently discard every element after the first and
        # present the fragment as if it were the whole response. Report failure
        # and let the caller apply its own shape-coercion fallback.
        return None, False

    start = candidate.find("{")
    if start == -1:
        return None, False
    body = candidate[start:]

    # 2. raw_decode consumes the first complete object and ignores whatever
    #    trails it — this covers both surrounding prose and the observed
    #    "one extra closing brace" shape.
    try:
        parsed, _ = json.JSONDecoder().raw_decode(body)
        if isinstance(parsed, dict):
            return parsed, True
    except ValueError:
        pass

    # 3. Structural repair: close what is still open. If the response was cut
    #    mid-string we cannot just append closers, so fall back to truncating
    #    at successively earlier completed elements (newest first, to preserve
    #    as much content as possible) and closing from there.
    stack, in_str, cuts = _scan_json_structure(body)
    attempts: list[str] = []
    if not in_str and stack:
        attempts.append(body + "".join(reversed(stack)))

    # Latest cut first, so we keep as much real content as possible. We
    # deliberately do NOT prefer element boundaries (commas / closed
    # containers) over value boundaries: the nearest element boundary is
    # often much earlier and would discard a complete trailing element for
    # no benefit. The cost is that a repair can leave an object missing keys
    # it was about to receive — see the contract note in repair_json_object.
    for cut_idx, cut_stack, _is_boundary in reversed(cuts):
        if not cut_stack:
            continue
        attempts.append(body[:cut_idx] + "".join(reversed(list(cut_stack))))
        if len(attempts) >= _MAX_JSON_REPAIR_ATTEMPTS:
            break

    for attempt in attempts:
        try:
            parsed = json.loads(attempt)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            return parsed, True

    return None, False


def extract_json_object(text: str, *, strict: bool = False) -> dict:
    """Extract and parse the first top-level JSON object from a model response.

    Tolerates markdown fences, surrounding prose, and (unless ``strict``)
    structural damage such as a truncated tail or an extra closing brace —
    see ``repair_json_object``. A repaired parse is logged at WARNING so the
    endpoint's misbehaviour is visible rather than silent.

    Pass ``strict=True`` to reject a repaired (possibly truncated) object —
    appropriate where a partial result would be written as if it were complete.
    """
    parsed, repaired = repair_json_object(text)
    if parsed is None:
        # The response itself is never logged — only its size.
        log.warning("LLM response not parseable as JSON (%d chars)", len(text or ""))
        raise ValueError("LLM did not return a JSON object")
    if repaired:
        if strict:
            log.warning(
                "LLM returned structurally invalid JSON (%d chars); "
                "repair succeeded but strict=True — rejecting",
                len(text),
            )
            raise ValueError("LLM returned invalid JSON (repair rejected under strict)")
        log.warning(
            "LLM returned structurally invalid JSON (%d chars); "
            "recovered by structural repair — the endpoint is not enforcing "
            "its JSON grammar (see #279)",
            len(text),
        )
    return parsed
