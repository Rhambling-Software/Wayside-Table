"""Swappable ASR and LLM providers behind a normalised contract (#350, #351).

Wayside Table must run on self-hosted CPU, self-hosted GPU, or any of several
managed APIs without a rewrite. That is the whole of the v4.2.0 milestone, and
this package is its foundation: everything else in the milestone hangs off
having a provider *object* that declares what it can do.

Two contracts live here, deliberately separate because they fail differently:

- :mod:`app.providers.asr` — one job per track, word-level timestamps, and no
  say whatsoever in who was speaking. :mod:`app.providers.asr_openai` is the
  second implementation of it, and the reason "swap your provider" is a claim
  about the code rather than about one adapter.
- :mod:`app.providers.llm` — a declared context window, declared schema
  enforcement, and reported prompt tokens so truncation is detectable.

:mod:`app.providers.registry` resolves a stored config to a provider. It is the
piece that replaces guessing the provider from a URL substring.

:mod:`app.providers.errors` carries the three failures a caller acts on
differently — throttled, input too large, everything else — and
:mod:`app.providers.stub` is a deterministic ASR adapter that makes the
conformance suite (#359) a test of the *contract* rather than of the one
implementation that happens to exist.

Nothing here talks to the database or to settings; a provider is constructed
from a plain config object so it can be built in a test without either.
"""

from app.providers.asr import (
    AsrCapabilities,
    AsrJob,
    AsrProvider,
    LocalWhisperProvider,
    Segment,
    TranscriptionResult,
    VocabularyStyle,
    Word,
    audio_duration_seconds,
    degradation_codes,
    enforce_input_limits,
    parse_aligned_segments,
    probe_local_whisper_capabilities,
    reset_capability_cache,
    resolve_capabilities,
    retry_after_seconds,
    segments_to_words,
    transcribe_to_completion,
    words_to_segments,
)
from app.providers.asr_assemblyai import AssemblyAiProvider
from app.providers.asr_openai import OpenAiCompatibleAsrProvider
from app.providers.errors import (
    ProviderError,
    ProviderInputTooLargeError,
    ProviderRateLimitError,
)
from app.providers.llm import (
    DEFAULT_CONTEXT_TOKENS,
    LLMConfig,
    LlmCapabilities,
    LlmProvider,
    SchemaEnforcement,
)
from app.providers.registry import (
    ASR_PROVIDERS,
    LLM_PROVIDERS,
    UnknownProvider,
    llm_provider_for,
    resolve_asr_provider,
    resolve_llm_provider,
    sniff_asr_provider,
    sniff_llm_provider,
)
from app.providers.stub import StubAsrProvider

__all__ = [
    "AssemblyAiProvider",
    "ASR_PROVIDERS",
    "LLM_PROVIDERS",
    "AsrCapabilities",
    "AsrJob",
    "AsrProvider",
    "DEFAULT_CONTEXT_TOKENS",
    "LLMConfig",
    "LlmCapabilities",
    "LlmProvider",
    "LocalWhisperProvider",
    "OpenAiCompatibleAsrProvider",
    "ProviderError",
    "ProviderInputTooLargeError",
    "ProviderRateLimitError",
    "SchemaEnforcement",
    "Segment",
    "StubAsrProvider",
    "TranscriptionResult",
    "UnknownProvider",
    "VocabularyStyle",
    "Word",
    "audio_duration_seconds",
    "degradation_codes",
    "enforce_input_limits",
    "llm_provider_for",
    "parse_aligned_segments",
    "probe_local_whisper_capabilities",
    "reset_capability_cache",
    "resolve_asr_provider",
    "resolve_capabilities",
    "resolve_llm_provider",
    "retry_after_seconds",
    "segments_to_words",
    "sniff_asr_provider",
    "sniff_llm_provider",
    "transcribe_to_completion",
    "words_to_segments",
]
