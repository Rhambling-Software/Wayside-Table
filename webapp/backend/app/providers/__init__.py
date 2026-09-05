"""Swappable ASR and LLM providers behind a normalised contract (#350, #351).

Quest Board must run on self-hosted CPU, self-hosted GPU, or any of several
managed APIs without a rewrite. That is the whole of the v4.2.0 milestone, and
this package is its foundation: everything else in the milestone hangs off
having a provider *object* that declares what it can do.

Two contracts live here, deliberately separate because they fail differently:

- :mod:`app.providers.asr` — one job per track, word-level timestamps, and no
  say whatsoever in who was speaking.
- :mod:`app.providers.llm` — a declared context window, declared schema
  enforcement, and reported prompt tokens so truncation is detectable.

:mod:`app.providers.registry` resolves a stored config to a provider. It is the
piece that replaces guessing the provider from a URL substring.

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
    segments_to_words,
    transcribe_to_completion,
    words_to_segments,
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
    sniff_llm_provider,
)

__all__ = [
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
    "SchemaEnforcement",
    "Segment",
    "TranscriptionResult",
    "UnknownProvider",
    "VocabularyStyle",
    "Word",
    "llm_provider_for",
    "resolve_asr_provider",
    "resolve_llm_provider",
    "segments_to_words",
    "sniff_llm_provider",
    "transcribe_to_completion",
    "words_to_segments",
]
