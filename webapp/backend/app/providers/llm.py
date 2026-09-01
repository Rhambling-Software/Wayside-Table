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
    return Usage(
        prompt_tokens=usage.get("prompt_tokens"),
        completion_tokens=usage.get("completion_tokens"),
        truncated=(choices[0] or {}).get("finish_reason") == "length",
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
        )

    def apply_schema(self, body: dict, schema: dict | None) -> None:
        if not schema:
            return
        body["output_config"] = {"format": {"type": "json_schema", "schema": schema}}

    def read_usage(self, payload: dict) -> Usage:
        usage = payload.get("usage") or {}
        return Usage(
            prompt_tokens=usage.get("input_tokens"),
            completion_tokens=usage.get("output_tokens"),
            truncated=payload.get("stop_reason") == "max_tokens",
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

    def __init__(self, *, model: str = "", context_tokens: int = 32_768) -> None:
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

    def __init__(self, *, model: str = "", context_tokens: int = 32_768) -> None:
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
            # The current deployment runs --parallel 2 (#356).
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
