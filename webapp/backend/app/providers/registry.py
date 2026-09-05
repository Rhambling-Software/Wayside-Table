"""Resolve a stored config to a provider (#350, #351).

This is the module that replaces guessing.

``generate_structured_text`` dispatched on URL substrings — ``"anthropic.com" in
endpoint_url``, ``":11434" in url or "ollama" in url.lower()``, else llama.cpp —
and the four ``_qa_*`` functions in ``audio_service`` repeated the same
heuristic independently. It works for the three obvious hosted URLs and fails
for everything else: a self-hoster behind a reverse proxy on their own domain is
classified as llama.cpp regardless of what is actually behind it, and so is an
OpenAI-compatible gateway on a custom host.

So provider identity becomes **configuration**, with the old heuristic kept as a
named, logged fallback rather than the mechanism.

## Why the sniff stays

Every existing deployment has a stored config with a URL and no provider field.
Removing the heuristic would break all of them on upgrade, which is exactly the
kind of self-hoster-hostile change v4.2.0 exists to avoid. So an unset provider
still gets sniffed — and gets a log line naming what was guessed, so an operator
can see the guess and pin it in Admin → Bot Settings.

The sniff is a migration path with a visible exit, not a permanent mechanism.
"""

from __future__ import annotations

import logging

from app.providers.asr import AsrProvider, LocalWhisperProvider
from app.providers.llm import (
    AnthropicProvider,
    LlamaCppProvider,
    LLMConfig,
    LlmProvider,
    OllamaProvider,
    OpenAiProvider,
)

log = logging.getLogger(__name__)


class UnknownProvider(ValueError):
    """Raised when a config names a provider that does not exist.

    Deliberately not a silent fallback to a default. A typo'd provider name is a
    misconfiguration an operator wants to hear about, and quietly running an
    entire campaign's summarisation through the wrong adapter is precisely the
    failure this package exists to prevent.
    """


LLM_PROVIDERS: dict[str, type] = {
    "anthropic": AnthropicProvider,
    "openai": OpenAiProvider,
    "ollama": OllamaProvider,
    "llamacpp": LlamaCppProvider,
}

ASR_PROVIDERS: dict[str, type] = {
    "local_whisper": LocalWhisperProvider,
}

#: The provider assumed when nothing is configured and nothing matches. Same
#: choice the old ``else`` branch made, so upgrade behaviour is unchanged.
DEFAULT_LLM_PROVIDER = "llamacpp"
DEFAULT_ASR_PROVIDER = "local_whisper"


def sniff_llm_provider(endpoint_url: str) -> str:
    """Guess a provider name from *endpoint_url*, the pre-#351 way.

    Preserved verbatim in behaviour so that an upgrade changes nothing for a
    deployment that had a working config. Callers log the guess; see
    :func:`resolve_llm_provider`.
    """
    url = endpoint_url or ""
    if "anthropic.com" in url:
        return "anthropic"
    if "openai.com" in url:
        return "openai"
    if ":11434" in url or "ollama" in url.lower():
        return "ollama"
    return DEFAULT_LLM_PROVIDER


def _coerce_window(context_tokens: int | None) -> int:
    """Return a usable window, or 0 meaning "use the provider's own default".

    Mirrors ``llm_service.resolve_window``'s tolerance deliberately — it cannot
    be imported here, because ``llm_service`` imports this module. A junk value
    (``0``, ``-1``, ``None``, ``""``, ``"not-a-number"``) must fall back rather
    than raise: ``if context_tokens:`` used to read all of those as "send no
    ``num_ctx`` at all", silently restoring Ollama's 2k default, and raising
    instead would merely trade a silent hole for a dead pipeline.
    """
    try:
        window = int(context_tokens or 0)
    except (TypeError, ValueError):
        return 0
    return window if window > 0 else 0


def resolve_llm_provider(
    endpoint_url: str,
    *,
    provider: str | None = None,
    model: str = "",
    context_tokens: int | None = None,
) -> LlmProvider:
    """Build the LLM provider for a config.

    *provider* is the configured name and wins outright. When it is unset the
    URL is sniffed and the guess is logged at INFO, naming the field an operator
    should set to stop guessing.

    *context_tokens* overrides the provider's own default window. An operator
    who knows their deployment's real window should say so — the class defaults
    are conservative starting points, and under-declaring costs extra chunking
    while over-declaring costs silent truncation.
    """
    name = (provider or "").strip().lower()
    if name:
        if name not in LLM_PROVIDERS:
            raise UnknownProvider(
                f"Unknown LLM provider {name!r}. "
                f"Known providers: {', '.join(sorted(LLM_PROVIDERS))}."
            )
    else:
        name = sniff_llm_provider(endpoint_url)
        log.info(
            "No LLM provider configured; guessed %r from the endpoint URL. Set "
            "the provider explicitly in Admin → Bot Settings — the guess is a "
            "URL substring match and is wrong for any proxy or gateway on a "
            "custom domain.",
            name,
        )

    cls = LLM_PROVIDERS[name]
    kwargs: dict = {"model": model}
    window = _coerce_window(context_tokens)
    if window:
        kwargs["context_tokens"] = window
    return cls(**kwargs)


def llm_provider_for(target: LLMConfig) -> LlmProvider:
    """Build the LLM provider for *target*.

    The form every generation path uses (#484). :func:`resolve_llm_provider`
    still takes the fields loose, for callers that genuinely have them loose —
    but anything holding an :class:`LLMConfig` should come through here, so the
    window, the model and the configured provider name cannot be passed on in
    three-quarters of a set.
    """
    return resolve_llm_provider(
        target.endpoint_url,
        provider=target.provider,
        model=target.model,
        context_tokens=target.context_tokens,
    )


def resolve_asr_provider(
    endpoint_url: str,
    *,
    provider: str | None = None,
    api_key: str = "",
) -> AsrProvider:
    """Build the ASR provider for a config.

    There is only one implementation today, so there is nothing to sniff — an
    unset provider takes the bundled server. The signature matches the LLM side
    so that adding a managed adapter is a registry entry and a config field
    rather than a change here.
    """
    name = (provider or DEFAULT_ASR_PROVIDER).strip().lower()
    if name not in ASR_PROVIDERS:
        raise UnknownProvider(
            f"Unknown ASR provider {name!r}. "
            f"Known providers: {', '.join(sorted(ASR_PROVIDERS))}."
        )
    return ASR_PROVIDERS[name](endpoint_url, api_key)
