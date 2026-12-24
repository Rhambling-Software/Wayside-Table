"""The LLM provider contract (#351).

Two of this project's most damaging pipeline bugs came from not knowing the
context window: prompts were sent without a budget, and truncation was never
detected. This module makes both a declared, queryable property of a provider
object instead of an assumption at each of eighteen call sites.

## This module declares; it does not execute

No HTTP happens here. ``llm_service`` owns the transports — including quirks
that were expensive to learn, like llama.cpp needing *both* schema spellings
(#281) — and consults a provider for the three things that genuinely differ:

- what it can do (:class:`LlmCapabilities`)
- how it spells a JSON schema (:meth:`LlmProvider.apply_schema`)
- how it reports usage (:meth:`LlmProvider.read_usage`)

Keeping the dependency pointing that way means ``app.providers`` imports nothing
from ``app.services``, so a provider can be constructed in a test with no
database, no settings, and no event loop.

:class:`LLMConfig` lives here for the same reason. It is the one parameter every
generation path takes (#484) — an endpoint, a key, a model, a window and a
provider name, travelling as a single object rather than five loose arguments a
caller can get out of step. The settings layer builds one from stored settings;
nothing below it needs a database to construct one.

## Why usage reading is part of the contract

Every provider reports tokens in a different shape, and today only one of the
four is read for prompt consumption: ``_warn_if_prompt_truncated`` is called
from the Ollama path alone. llama.cpp, Anthropic and OpenAI all parse ``usage``
for *completion* tokens and never look at the prompt side, so a front-truncated
prompt on three of four providers passes with no signal at all.

Normalising that read is what lets one check cover every provider, and it is
also the raw material for per-session cost telemetry (#357).

## Schema enforcement is a three-state property, not a boolean

``response_format: {"type": "json_object"}`` is advisory and demonstrably not
enforced on the current deployment, which is why the tolerant parser exists. A
provider that cannot *enforce* a schema must say so, so the pipeline can fall
back to that parser and **mark the result degraded** rather than silently
trusting it. See :class:`SchemaEnforcement`.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol, runtime_checkable

# Degradation codes, mirroring the ASR side. Strings for the same reason: they
# reach the front end (#358) and stored provenance.
DEGRADED_SCHEMA_UNENFORCED = "schema_not_enforced"
DEGRADED_WINDOW_UNDECLARED = "context_window_undeclared"

# The window assumed when nobody declares one.
#
# This package is the leaf — it imports nothing from ``app.services`` — so it is
# the one place the constant can live. ``llm_service.DEFAULT_CONTEXT_TOKENS``,
# ``settings_service.LLM_DEFAULT_CONTEXT_TOKENS`` and the ``context_tokens``
# defaults on the two self-hosted providers below are all aliases of it.
#
# Its value is less important than the fact that there *is* one. ``None`` used
# to mean "no budgeting at all": no preflight, and — the expensive half — no
# ``num_ctx`` on Ollama, so the request fell back to Ollama's 2-4k default and
# was silently truncated (#337). Of the eighteen generate_structured_text call
# sites, one passed a window. Threading it through the other seventeen fixes
# those seventeen and leaves the eighteenth, written next month, unprotected
# again, with no test able to notice.
#
# So the default is a real window rather than an absence. Under-declaring costs
# extra chunking; over-declaring costs silent truncation, which is the failure
# this pipeline has a history of — hence a conservative number and not an
# optimistic one. A caller that knows the true window still passes it (#336).
DEFAULT_CONTEXT_TOKENS = 32_768


@dataclass(frozen=True)
class LLMConfig:
    """One LLM to talk to: where it is, how to authenticate, and what it can hold.

    Lives here rather than in ``settings_service`` because it is the parameter
    every generation path takes (#484), and the transport layer cannot import
    from the settings layer without a cycle. ``settings_service`` builds one
    from stored settings and re-exports the name; nothing else needs a database
    to construct one.

    Frozen because it is a *target*, not a scratchpad. It is passed unchanged
    through a dozen frames — a function that mutated it would change what every
    later frame is talking to, silently. Use :func:`dataclasses.replace` to
    derive a variant.
    """

    endpoint_url: str
    api_key: str
    model: str

    context_tokens: int = DEFAULT_CONTEXT_TOKENS
    """Usable context window in tokens, for prompt budgeting (#331, #336).

    Nothing in the pipeline knew this before, so prompts were assembled and sent
    in hope. A transcript that overflowed produced a silent front-truncation on
    some backends — losing the system prompt and the speaker legend with it, and
    summarising the tail of a session as though it were the whole thing.
    """

    provider: str = ""
    """Which LLM adapter to use, or "" to guess from the endpoint URL (#351).

    The guess is a URL substring match — ``anthropic.com``, ``openai.com``,
    ``:11434``/``ollama``, else llama.cpp — which is right for the three obvious
    hosted URLs and wrong for everything else. A self-hoster running a gateway
    or reverse proxy on their own domain is read as llama.cpp regardless of what
    is behind it, and gets that provider's schema spelling, truncation
    semantics and window defaults.

    Empty stays the default so no existing deployment changes behaviour on
    upgrade; ``registry.resolve_llm_provider`` logs whenever it has to guess.
    """

    campaign_address: bool = False
    """Whether a GM typed the address, for their own campaign. The connection
    is then checked (``app.services.guarded_http``); an administrator's is not.
    """


class SchemaEnforcement(Enum):
    """How seriously a provider takes a JSON schema.

    ``ENFORCED`` — constrained decoding. On llama.cpp and Ollama the schema
    becomes a GBNF grammar, so the model *cannot* emit malformed JSON; on
    Anthropic and OpenAI it is structured output. This is the difference between
    a 3B local model being usable for beat extraction and not.

    ``ADVISORY`` — the request is accepted and ignored. Worth knowing about
    precisely because it looks like success: an impossible schema returns 200
    and an adversarial prompt walks straight through (#281).

    ``NONE`` — no schema mechanism at all.
    """

    NONE = "none"
    ADVISORY = "advisory"
    ENFORCED = "enforced"


@dataclass(frozen=True)
class Usage:
    """What a provider reported about one request.

    ``prompt_tokens`` is the number that makes silent front-truncation visible;
    ``truncated`` is the output-side signal ``_reject_if_truncated`` acts on.
    Both are ``None``/``False`` when the provider said nothing, which is itself
    information — see :attr:`LlmCapabilities.reports_prompt_tokens`.
    """

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    truncated: bool = False

    cached_tokens: int | None = None
    """Prompt tokens the provider served from a cached prefix (#357).

    Billed at a fraction of the input rate on both providers that report it, so
    a cost estimate that ignores it can be several times too high. ``None``
    means the provider said nothing, which is not the same as zero.

    The two reporters disagree about what ``prompt_tokens`` then *means*:
    OpenAI's includes these tokens, Anthropic's ``input_tokens`` excludes them.
    Both are passed on as reported rather than normalised here — this dataclass
    describes what a provider said — and ``app.services.ai_pricing`` holds the
    per-provider knowledge of which arithmetic to do.
    """


@dataclass(frozen=True)
class LlmCapabilities:
    """What a provider can do, declared rather than assumed."""

    name: str
    #: Usable context window in tokens. The summariser sizes its chunk windows
    #: from this, which is what makes one code path correct on a 9B local model
    #: and a 1M-context hosted one.
    context_tokens: int
    schema_enforcement: SchemaEnforcement
    #: True when an over-long prompt is silently cut rather than rejected.
    #: llama.cpp with context shift returns an ordinary 200 for a prompt whose
    #: front it just discarded. This is the flag that can eventually turn
    #: ``preflight_prompt`` from a warning into a hard check (#359 first).
    front_truncates: bool
    reports_prompt_tokens: bool
    #: True when the provider bills or reports a cached prompt prefix. A low
    #: reported prompt-token count is ambiguous on such a provider — truncation
    #: and a cache hit look identical — so the truncation check must not fire.
    prompt_caching: bool = False
    batch_mode: bool = False
    #: True for models that emit reasoning tokens before visible output. Those
    #: tokens come out of the same budget, so an output cap that ignores them
    #: yields an empty response rather than a short one.
    reasoning: bool = False
    #: How many requests this provider will genuinely serve at once (#356).
    #:
    #: ``None`` means "no cap of our own" — the provider polices itself and
    #: publishes a rate limit, so the right behaviour on overload is to back off
    #: on a 429 rather than to hold a queue here. That is the honest declaration
    #: for a managed API, whose real limit is per-account, per-model and changes
    #: without notice; inventing a number for it would only be wrong.
    #:
    #: A self-hosted number is a real one: llama.cpp serves ``--parallel`` slots
    #: and Ollama serialises by default. Those are the deployments where
    #: exceeding the limit produces a queue collapse rather than a 429, which is
    #: why they get a declared figure and the hosted ones do not.
    #:
    #: An operator overrides any of this with ``QB_LLM_CONCURRENCY_LIMIT``; see
    #: :func:`app.services.provider_slots.resolve_limit`.
    concurrency_limit: int | None = None

    @property
    def enforces_schema(self) -> bool:
        return self.schema_enforcement is SchemaEnforcement.ENFORCED


@runtime_checkable
class LlmProvider(Protocol):
    """Declare capabilities, spell a schema, read usage. Nothing else."""

    capabilities: LlmCapabilities

    def apply_schema(self, body: dict, schema: dict | None) -> None:
        """Attach *schema* to *body* in this provider's spelling, in place."""
        ...

    def read_usage(self, payload: dict) -> Usage:
        """Normalise this provider's usage/stop-reason reporting."""
        ...


def _openai_usage(payload: dict) -> Usage:
    """Shared by every OpenAI-shaped response (OpenAI, llama.cpp, and most
    gateways in front of either)."""
    usage = payload.get("usage") or {}
    choices = payload.get("choices") or [{}]
    # OpenAI reports the cached portion *inside* prompt_tokens, under
    # prompt_tokens_details. llama.cpp and most gateways omit the block
    # entirely, which stays None rather than becoming a zero they never claimed.
    details = usage.get("prompt_tokens_details") or {}
    return Usage(
        prompt_tokens=usage.get("prompt_tokens"),
        completion_tokens=usage.get("completion_tokens"),
        truncated=(choices[0] or {}).get("finish_reason") == "length",
        cached_tokens=details.get("cached_tokens"),
    )


class AnthropicProvider:
    """Anthropic Messages API.

    Structured output only — there is no free-form JSON mode — and every object
    in the schema must set ``additionalProperties: false``. Prefix caching is
    real and billed, so reported input tokens are not a truncation signal.
    """

    def __init__(self, *, model: str = "", context_tokens: int = 200_000) -> None:
        self.model = model
        self.capabilities = LlmCapabilities(
            name="anthropic",
            context_tokens=context_tokens,
            schema_enforcement=SchemaEnforcement.ENFORCED,
            front_truncates=False,
            reports_prompt_tokens=True,
            prompt_caching=True,
            batch_mode=True,
            reasoning=False,
            # No cap of ours (#356). Anthropic publishes per-account rate
            # limits that no code here can know, and enforcing a guessed number
            # would throttle a paying account below what it bought. The 429 is
            # the signal, and honouring its Retry-After is the response.
            concurrency_limit=None,
        )

    def apply_schema(self, body: dict, schema: dict | None) -> None:
        if not schema:
            return
        body["output_config"] = {"format": {"type": "json_schema", "schema": schema}}

    def read_usage(self, payload: dict) -> Usage:
        usage = payload.get("usage") or {}
        # Anthropic's input_tokens *excludes* the cached prefix, so these are
        # additional tokens rather than a subset — the opposite of OpenAI's
        # arrangement, which ai_pricing has to know about to avoid billing the
        # same tokens twice on one provider and not at all on the other.
        #
        # Read and creation are summed. They bill differently (roughly 0.1x and
        # 1.25x of input), but this pipeline sends no cache_control blocks, so
        # creation is zero on every request it makes today; treating the sum as
        # cache reads is exact now and slightly under-counts only if explicit
        # caching is ever added, at which point they want separate columns.
        cached = usage.get("cache_read_input_tokens")
        created = usage.get("cache_creation_input_tokens")
        cached_total = (
            None
            if cached is None and created is None
            else (cached or 0) + (created or 0)
        )
        return Usage(
            prompt_tokens=usage.get("input_tokens"),
            completion_tokens=usage.get("output_tokens"),
            truncated=payload.get("stop_reason") == "max_tokens",
            cached_tokens=cached_total,
        )


class OpenAiProvider:
    """OpenAI Chat Completions.

    Schema nests one level deeper than llama.cpp's flat form — two spellings
    that look alike and are not. Getting it wrong fails only at runtime.
    """

    def __init__(self, *, model: str = "", context_tokens: int = 128_000) -> None:
        self.model = model
        self.capabilities = LlmCapabilities(
            name="openai",
            context_tokens=context_tokens,
            schema_enforcement=SchemaEnforcement.ENFORCED,
            front_truncates=False,
            reports_prompt_tokens=True,
            prompt_caching=True,
            batch_mode=True,
            reasoning=False,
            # As Anthropic: a published, per-account rate limit we cannot know
            # (#356). Back off on the 429 instead of guessing a slot count.
            concurrency_limit=None,
        )

    def apply_schema(self, body: dict, schema: dict | None) -> None:
        if not schema:
            return
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": "quest_board_response",
                "schema": schema,
                "strict": True,
            },
        }

    def read_usage(self, payload: dict) -> Usage:
        return _openai_usage(payload)


class OllamaProvider:
    """Ollama ``/api/generate``.

    ``front_truncates`` is the important declaration here. Ollama's default
    context is 2048-4096 tokens and it truncates the prompt **silently** — the
    defect behind #337 — so ``num_ctx`` must be set on every request and a low
    ``prompt_eval_count`` is a genuine truncation signal rather than a cache
    artefact.
    """

    def __init__(
        self, *, model: str = "", context_tokens: int = DEFAULT_CONTEXT_TOKENS
    ) -> None:
        self.model = model
        self.capabilities = LlmCapabilities(
            name="ollama",
            context_tokens=context_tokens,
            schema_enforcement=SchemaEnforcement.ENFORCED,
            front_truncates=True,
            reports_prompt_tokens=True,
            prompt_caching=False,
            batch_mode=False,
            reasoning=False,
            # One (#356). Ollama's default ``OLLAMA_NUM_PARALLEL`` is 1 for
            # anything that does not comfortably fit twice in VRAM, and a
            # second concurrent generation on a single-GPU box does not run
            # twice as fast — it runs both at half speed and doubles the chance
            # of an eviction reload between them. An operator who has raised
            # ``OLLAMA_NUM_PARALLEL`` says so with QB_LLM_CONCURRENCY_LIMIT.
            concurrency_limit=1,
        )

    def apply_schema(self, body: dict, schema: dict | None) -> None:
        if not schema:
            return
        # ``format`` takes the schema object itself, in place of the string
        # "json".
        body["format"] = schema

    def read_usage(self, payload: dict) -> Usage:
        return Usage(
            prompt_tokens=payload.get("prompt_eval_count"),
            completion_tokens=payload.get("eval_count"),
            truncated=payload.get("done_reason") == "length",
        )


class LlamaCppProvider:
    """llama.cpp's OpenAI-compatible server, and anything proxying it.

    Sends **both** schema spellings, deliberately (#281). llama.cpp's own README
    documents the flat form; tested against a real endpoint that form is
    silently ignored, while the OpenAI-nested form is enforced. "llama.cpp" in
    the wild is often a router implementing the OpenAI contract rather than the
    native one, and we cannot ask which. Sending both costs a duplicated schema
    and is harmless on every server tested; guessing one and being wrong costs
    the guarantee entirely, silently.

    Capability is therefore declared ``ENFORCED`` on the strength of the nested
    form. ``front_truncates`` is True because context shift returns an ordinary
    200 for a prompt whose front it discarded.
    """

    def __init__(
        self, *, model: str = "", context_tokens: int = DEFAULT_CONTEXT_TOKENS
    ) -> None:
        self.model = model
        self.capabilities = LlmCapabilities(
            name="llamacpp",
            context_tokens=context_tokens,
            schema_enforcement=SchemaEnforcement.ENFORCED,
            front_truncates=True,
            reports_prompt_tokens=True,
            prompt_caching=False,
            batch_mode=False,
            # Local reasoning models are common on this path, and their thinking
            # tokens share the output budget — hence max_tokens=None being a
            # supported choice for prose here.
            reasoning=True,
            # Two, matching the documented ``--parallel 2`` this project's own
            # deployment runs (#356). llama.cpp rejects nothing when it is
            # oversubscribed — it queues internally and every in-flight request
            # slows down together, so a burst turns into a pile of requests all
            # approaching their timeout at once rather than a clean backlog.
            # A self-hoster running ``--parallel 4`` sets
            # QB_LLM_CONCURRENCY_LIMIT=4.
            concurrency_limit=2,
        )

    def apply_schema(self, body: dict, schema: dict | None) -> None:
        if not schema:
            return
        body["response_format"] = {
            "type": "json_schema",
            "schema": schema,
            "json_schema": {
                "name": "quest_board_response",
                "schema": schema,
                "strict": True,
            },
        }

    def read_usage(self, payload: dict) -> Usage:
        return _openai_usage(payload)
