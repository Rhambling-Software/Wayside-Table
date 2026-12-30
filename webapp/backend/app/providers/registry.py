"""Resolve a stored config to a provider (#350, #351).

This is the module that replaces guessing.

``generate_structured_text`` dispatched on URL substrings — ``"anthropic.com" in
endpoint_url``, ``":11434" in url or "ollama" in url.lower()``, else llama.cpp —
and the four functions that answered questions repeated the same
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
can see the guess and pin it in Admin → AI models.

The sniff is a migration path with a visible exit, not a permanent mechanism.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from app.providers.asr import AsrProvider, LocalWhisperProvider
from app.providers.asr_assemblyai import AssemblyAiProvider
from app.providers.asr_openai import OpenAiCompatibleAsrProvider
from app.providers.llm import (
    AnthropicProvider,
    LlamaCppProvider,
    LLMConfig,
    LlmProvider,
    OllamaProvider,
    OpenAiProvider,
)

if TYPE_CHECKING:
    from app.services.settings_service import WhisperConfig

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
    # Named for the wire shape, not the vendor: OpenAI, Groq and any server
    # speaking ``POST /v1/audio/transcriptions`` all select this one. Calling it
    # "openai" and documenting the rest is better than three registry entries
    # pointing at the same class, which would imply differences that do not
    # exist and would need a fourth the next time somebody ships a clone.
    "openai": OpenAiCompatibleAsrProvider,
    "assemblyai": AssemblyAiProvider,
}

#: Hosts known to speak the OpenAI transcription dialect. Matched on the parsed
#: host rather than as a URL substring — deliberately tighter than
#: :func:`sniff_llm_provider`, which predates this module and whose substring
#: form also matches a path or a query string. What is being decided here is
#: which API an audio file and a key are sent to, so a look-alike match is not
#: a small error.
_OPENAI_API_HOST = "api.openai.com"
_OPENAI_ASR_HOSTS = (_OPENAI_API_HOST, "api.groq.com")
#: ``api.assemblyai.com`` and, for the EU, ``api.eu.assemblyai.com``.
_ASSEMBLYAI_HOST = "assemblyai.com"

#: The provider assumed when nothing is configured and nothing matches. Same
#: choice the old ``else`` branch made, so upgrade behaviour is unchanged.
DEFAULT_LLM_PROVIDER = "llamacpp"
DEFAULT_ASR_PROVIDER = "local_whisper"


def _is_host(endpoint_url: str, *known: str) -> bool:
    """Whether *endpoint_url* is served by one of *known*, or a subdomain of it."""
    host = (urlparse(endpoint_url or "").hostname or "").lower()
    return any(host == name or host.endswith(f".{name}") for name in known)


#: Used when an OpenAI endpoint is configured with no model name. OpenAI names it
#: as the replacement for ``gpt-4o-mini``, which stops answering on 14 Jan 2027.
DEFAULT_OPENAI_MODEL = "gpt-6-luna"


def openai_model_fields(model: str) -> dict[str, str]:
    """The request fields that name the model of an OpenAI chat call.

    The default model thinks before it answers unless told otherwise, and that
    hidden text counts against the output cap, so a call with no model chosen
    also asks for none. A model the admin chose is sent as named and nothing
    else, because some models refuse the setting.
    """
    if model:
        return {"model": model}
    return {"model": DEFAULT_OPENAI_MODEL, "reasoning_effort": "none"}


def openai_output_cap(endpoint_url: str, max_tokens: int) -> dict[str, int]:
    """The request field that caps the output of an OpenAI-style chat call.

    OpenAI has deprecated ``max_tokens`` and its reasoning models refuse a
    request that carries it. ``max_completion_tokens`` replaces it and works on
    every OpenAI model. Other servers that speak the same dialect may know only
    the old name, so the new one goes to OpenAI's own address alone (#1712).
    """
    if _is_host(endpoint_url, _OPENAI_API_HOST):
        return {"max_completion_tokens": max_tokens}
    return {"max_tokens": max_tokens}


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
            "the provider explicitly in Admin → AI models — the guess is a "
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


def sniff_asr_provider(endpoint_url: str) -> str:
    """Guess an ASR provider name from *endpoint_url*.

    Only the hosts whose dialect is not in question are recognised;
    everything else is the bundled server, which is what every existing
    deployment has and what an unset provider has always meant. So an upgrade
    changes nothing for anybody who was already working, and somebody who
    pastes an OpenAI or Groq URL into the field is not told their self-hosted
    Whisper is unreachable.

    A self-hosted OpenAI-compatible server on a custom domain is *not* detected
    — it cannot be, from a URL — and has to be selected explicitly. That is the
    same visible exit :func:`sniff_llm_provider` has, and the reason the select
    exists at all.
    """
    if _is_host(endpoint_url, *_OPENAI_ASR_HOSTS):
        return "openai"
    if _is_host(endpoint_url, _ASSEMBLYAI_HOST):
        return "assemblyai"
    return DEFAULT_ASR_PROVIDER


def resolve_asr_provider(
    endpoint_url: str,
    *,
    provider: str | None = None,
    api_key: str = "",
    model: str = "",
    campaign_address: bool = False,
) -> AsrProvider:
    """Build the ASR provider for a config.

    *provider* is the configured name and wins outright; an unset one is
    sniffed from the URL and the guess is logged, exactly as on the LLM side.

    *model* is passed to every adapter, including the bundled one, which has no
    use for it — the WhisperX server chooses its own model and takes no such
    parameter. Uniform construction is deliberate: the alternative is the
    registry knowing which adapters take which arguments, which is the kind of
    per-provider knowledge this module exists to hold in one table.

    *campaign_address* says a GM typed the address, so the adapter checks where
    its connections go (``app.services.guarded_http``).
    """
    name = (provider or "").strip().lower()
    if name:
        if name not in ASR_PROVIDERS:
            raise UnknownProvider(
                f"Unknown ASR provider {name!r}. "
                f"Known providers: {', '.join(sorted(ASR_PROVIDERS))}."
            )
    else:
        name = sniff_asr_provider(endpoint_url)
        if name != DEFAULT_ASR_PROVIDER:
            log.info(
                "No ASR provider configured; guessed %r from the endpoint "
                "URL's host. Set it explicitly in Admin → AI models.",
                name,
            )
    return ASR_PROVIDERS[name](
        endpoint_url, api_key, model, campaign_address=campaign_address
    )


def asr_provider_for(config: WhisperConfig) -> AsrProvider:
    """Build the ASR provider for *config*, the counterpart of
    :func:`llm_provider_for`: whoever holds the whole config passes the whole
    config on, so nothing in it is left behind."""
    return resolve_asr_provider(
        config.endpoint_url,
        provider=config.provider,
        api_key=getattr(config, "api_key", ""),
        model=getattr(config, "model", "") or "",
        campaign_address=getattr(config, "campaign_address", False),
    )
