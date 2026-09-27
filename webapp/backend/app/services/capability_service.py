"""Turn declared provider capabilities into gaps a GM would notice (#358).

``app.providers`` already declares everything that differs between providers —
:class:`~app.providers.asr.AsrCapabilities` and
:class:`~app.providers.llm.LlmCapabilities` name word timestamps, schema
enforcement, the context window, whether an over-long prompt is silently cut,
and whether prompt tokens come back at all. Until this module nothing read any
of it. The declarations existed so the pipeline could *branch*; nobody was ever
told what the branch cost them.

That matters because of who hits it. A self-hoster picks a model on VRAM and
price, gets segment-only timestamps and a 32k window, and sees quote citations
land a second late and a summary written in four passes. With nothing naming
the cause, the reasonable conclusion is "Quest Board is bad at this" rather than
"this endpoint cannot do that, and here is the setting that changes it".

## A gap is a consequence, not a mechanism

Every :class:`CapabilityGap` says what a GM will *see*. "The provider does not
report ``prompt_tokens``" is a fact about a JSON body; "if a transcript
overflows, nothing can tell you it was cut" is the thing worth reading. The
mechanism belongs in the provider docstrings, which is where it already is.

## Pure, so it can be tested without a database or a network

:func:`derive_capability_gaps` takes capability objects and an
:class:`~app.providers.llm.LLMConfig` and returns a list. No session, no HTTP,
no settings. That is what lets one unit test cover each gap by constructing the
capabilities that produce it — including combinations no bundled provider
declares today, which is exactly where a future adapter will land.

## The chunking gap borrows the summariser's arithmetic

"Your window is small" is not actionable. "A typical session is summarised in
four passes instead of one" is. Getting that number right means using the
summariser's *own* budgeting — :func:`~app.services.llm_service.prompt_budget_tokens`
and ``audio_service.split_transcript_windows`` — rather than a second copy of
the arithmetic that drifts from it. The #349 harness having its own copy of
window sizing is how an earlier fix measured as doing nothing; this module does
not repeat that.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache

from app.providers.asr import AsrCapabilities, VocabularyStyle
from app.providers.llm import LlmCapabilities, LLMConfig, SchemaEnforcement
from app.services.llm_service import (
    estimate_tokens,
    prompt_budget_tokens,
    resolve_window,
)

log = logging.getLogger(__name__)

# ── Gap codes ────────────────────────────────────────────────────────────────
#
# A deliberately separate namespace from the ``DEGRADED_*`` codes in
# ``app.providers``. Those say what happened to *one result* — this run's words
# were interpolated, this run's JSON needed repair. These say what the
# *configuration* cannot do, before anything has run. Collapsing the two would
# make "your setup will always approximate quote timings" and "this particular
# transcript got approximated" the same sentence, and only one of them has a
# fix an operator can apply.

GAP_SCHEMA_NOT_ENFORCED = "llm_schema_not_enforced"
GAP_WINDOW_NEEDS_CHUNKING = "llm_window_needs_chunking"
GAP_NO_PROMPT_TOKEN_REPORTING = "llm_no_prompt_token_reporting"
GAP_FRONT_TRUNCATES = "llm_front_truncates"
GAP_PROVIDER_GUESSED = "llm_provider_guessed"
GAP_NO_WORD_TIMESTAMPS = "asr_no_word_timestamps"
GAP_NO_VOCABULARY = "asr_no_vocabulary"

SEVERITY_HIGH = "high"
SEVERITY_MEDIUM = "medium"
SEVERITY_LOW = "low"

_SEVERITY_ORDER = {SEVERITY_HIGH: 0, SEVERITY_MEDIUM: 1, SEVERITY_LOW: 2}


@dataclass(frozen=True)
class CapabilityGap:
    """One thing the configured providers cannot do, in a GM's terms.

    ``code`` is the stable identifier — it is stored on a run
    (``summarisation_runs.capability_gaps``) and read back months later, so a
    new code must not break an old reader and an existing one must not change
    meaning. ``title`` and ``consequence`` are prose and may be reworded freely.
    """

    code: str
    severity: str
    title: str
    consequence: str

    def as_dict(self) -> dict:
        return {
            "code": self.code,
            "severity": self.severity,
            "title": self.title,
            "consequence": self.consequence,
        }


# ── The representative session ───────────────────────────────────────────────
#
# "Does this window need chunking?" only has an answer relative to a transcript
# size, so one is fixed here and stated rather than left implicit.
#
# The reference session is 3.5 hours with five speakers — the shape Quest Board
# was built for, and the one every self-hoster's first real recording is. Its
# size is derived, not measured, because a measurement from one campaign would
# be no more honest and would look authoritative:
#
#   210 minutes x ~130 words per minute across all five per-speaker tracks
#   (a busy table, netting off the pizza and the dice-rolling) ~= 27,000 words.
#   At ~6 characters a word that is ~165,000 characters of dialogue, plus the
#   "[HH:MM:SS] Speaker Name: " prefix on each of ~1,800 rendered lines, so
#   ~205,000 characters in total -> ~60,000 tokens at the pipeline's own
#   3.4 characters-per-token estimate.
#
# Round numbers on purpose. This decides whether a *warning* appears, so being
# within a factor of ~1.3 is the whole requirement; a spuriously precise figure
# would invite tuning it instead of reading it.
REPRESENTATIVE_TRANSCRIPT_TOKENS = 60_000

# What precedes the transcript in a summarisation prompt — campaign context,
# canonical names, and the resolved speaker legend — repeated on every window.
# A five-member campaign with a handful of canonical names lands around here.
REPRESENTATIVE_HEADER_TOKENS = 500

# Mirrors the reserve ``audio_service._summarise_chunked`` leaves for the window
# instruction text. Kept as a named constant rather than imported because it is
# a private local there; if the two drift the chunk count moves by well under
# one window, which this gap does not turn on.
_WINDOW_RESERVE_TOKENS = 256

_REPRESENTATIVE_LINE = (
    "[01:23:45] Player Three: they push the door open and check the corridor "
    "for tripwires before anyone else steps through"
)


@lru_cache(maxsize=1)
def _representative_transcript() -> str:
    """A synthetic transcript of :data:`REPRESENTATIVE_TRANSCRIPT_TOKENS`.

    Text rather than a token count, because the real splitter works on lines and
    is what produces the number shown to the operator. Cached: it is ~200 KB and
    identical on every call.
    """
    per_line = estimate_tokens(_REPRESENTATIVE_LINE) + 1
    lines = max(1, REPRESENTATIVE_TRANSCRIPT_TOKENS // per_line)
    return "\n".join([_REPRESENTATIVE_LINE] * lines)


def summarisation_chunks(context_tokens: int | None) -> int:
    """Passes a representative session takes at *context_tokens*.

    Runs the summariser's own window splitter against the same budget
    ``_summarise_chunked`` computes, so the number shown in Admin is the number
    the pipeline would actually produce — not an independent estimate that can
    quietly disagree with it.
    """
    # Imported here, not at module scope: ``audio_service`` reaches back into
    # this module to stamp a run's gaps, and a module-level import in both
    # directions is a cycle. By the time this runs, both are loaded.
    from app.services.audio_service import split_transcript_windows

    window = resolve_window(context_tokens)
    budget = max(
        1,
        prompt_budget_tokens(window)
        - REPRESENTATIVE_HEADER_TOKENS
        - _WINDOW_RESERVE_TOKENS,
    )
    return max(1, len(split_transcript_windows(_representative_transcript(), budget)))


# ── Derivation ───────────────────────────────────────────────────────────────


def _llm_gaps(caps: LlmCapabilities, config: LLMConfig | None) -> list[CapabilityGap]:
    gaps: list[CapabilityGap] = []

    # The highest-risk gap. Everything accuracy-critical in the pipeline —
    # beat extraction, quote highlights, lore candidates — asks for JSON
    # against a schema. On a provider that enforces it the model *cannot*
    # answer with anything else; on one that does not, the request is accepted
    # and ignored (#281) and the tolerant parser decides what the model meant.
    if caps.schema_enforcement is not SchemaEnforcement.ENFORCED:
        advisory = caps.schema_enforcement is SchemaEnforcement.ADVISORY
        gaps.append(
            CapabilityGap(
                code=GAP_SCHEMA_NOT_ENFORCED,
                severity=SEVERITY_HIGH,
                title="The model is not held to the format Quest Board asks for",
                consequence=(
                    "Beats, highlights and lore candidates are read back out of "
                    "whatever the model happened to write, so events can be "
                    "dropped, merged or mis-attributed with nothing failing. "
                    "Summaries from this endpoint are marked as produced under "
                    "a limited configuration. "
                    + (
                        "This provider accepts the format request and ignores "
                        "it, which is why it looks like it is working."
                        if advisory
                        else "This provider has no mechanism for it at all."
                    )
                    + " Switching to llama.cpp, Ollama, OpenAI or Anthropic "
                    "restores it."
                ),
            )
        )

    chunks = summarisation_chunks(caps.context_tokens)
    if chunks > 1:
        gaps.append(
            CapabilityGap(
                code=GAP_WINDOW_NEEDS_CHUNKING,
                severity=SEVERITY_MEDIUM,
                title=f"A typical session is summarised in {chunks} passes, not one",
                consequence=(
                    f"This endpoint's {caps.context_tokens:,}-token window cannot "
                    f"hold a 3.5-hour, five-player session, so it is read in "
                    f"{chunks} consecutive pieces and the notes are folded "
                    "together. Chronology is safe — the pieces are recombined in "
                    "order by code, never by the model — but a callback the "
                    "model would have spotted across the whole evening can be "
                    "missed, and it costs "
                    f"{chunks} calls instead of one. Raise 'Context window' if "
                    "your server really serves more than this."
                ),
            )
        )

    if not caps.reports_prompt_tokens:
        gaps.append(
            CapabilityGap(
                code=GAP_NO_PROMPT_TOKEN_REPORTING,
                severity=SEVERITY_MEDIUM,
                title="Quest Board cannot tell whether the whole transcript arrived",
                consequence=(
                    "This provider does not say how much of each prompt it read, "
                    "so the check that warns when a transcript was cut on its way "
                    "in cannot run. If your configured context window is larger "
                    "than the endpoint really serves, a session can be summarised "
                    "from part of itself and look completely normal."
                ),
            )
        )

    if caps.front_truncates:
        # Front-truncation is survivable when the endpoint at least reports how
        # much it read — the warning fires and an operator can lower the window.
        # With no prompt-token reporting there is nothing left to notice it,
        # which is a materially worse position than either flag alone.
        detectable = caps.reports_prompt_tokens
        gaps.append(
            CapabilityGap(
                code=GAP_FRONT_TRUNCATES,
                severity=SEVERITY_LOW if detectable else SEVERITY_MEDIUM,
                title="An over-long prompt loses its beginning rather than failing",
                consequence=(
                    "This endpoint answers a too-large request with a normal "
                    "reply written from the end of it, discarding the start — "
                    "which is where the campaign context and the speaker legend "
                    "sit. The result is a confident summary of the last part of "
                    "a session, with the players named wrongly. "
                    + (
                        "Quest Board warns in the logs when it detects this; "
                        "set 'Context window' to what your server actually "
                        "serves and it stops happening."
                        if detectable
                        else "Nothing here can detect it, because this provider "
                        "also does not report prompt tokens."
                    )
                ),
            )
        )

    if config is not None and not (config.provider or "").strip():
        gaps.append(
            CapabilityGap(
                code=GAP_PROVIDER_GUESSED,
                severity=SEVERITY_LOW,
                title="The provider was guessed from the URL, not configured",
                consequence=(
                    f"Nothing is pinned in Bot Settings, so the endpoint was read "
                    f"as {caps.name!r} by matching its URL. That guess is right "
                    "for the obvious hosted URLs and wrong for a gateway or "
                    "reverse proxy on your own domain — and it decides the "
                    "JSON-schema format, how truncation is detected and the "
                    "default window. Set 'Provider' explicitly to stop guessing."
                ),
            )
        )

    return gaps


def _asr_gaps(caps: AsrCapabilities) -> list[CapabilityGap]:
    gaps: list[CapabilityGap] = []

    if not caps.word_timestamps:
        gaps.append(
            CapabilityGap(
                code=GAP_NO_WORD_TIMESTAMPS,
                severity=SEVERITY_MEDIUM,
                title="Quote timings are estimated rather than measured",
                consequence=(
                    "This transcription service returns a time for each "
                    "sentence, not for each word, so Quest Board spreads the "
                    "words across the sentence to fill the gap. Jumping to a "
                    "quote lands within a few seconds rather than on it, and a "
                    "beat's cited range is approximate — accurate enough to "
                    "find the moment, not to trust to the second."
                ),
            )
        )

    if caps.vocabulary is VocabularyStyle.NONE:
        # The remedy differs, and only one of the two is something the operator
        # can act on this evening. A managed API that has no keyterms mechanism
        # is simply a fact about the vendor; the bundled server declaring this
        # means the *older* image is deployed, and updating it turns the
        # capability on. Branching on the provider name is the only way to tell
        # them apart — capabilities describe what a provider can do, not which
        # build of it answered — and naming the fix is the whole point of #358.
        bundled = caps.name == "local_whisper"
        gaps.append(
            CapabilityGap(
                code=GAP_NO_VOCABULARY,
                # Raised from low in v4.2.1 (#506), on the strength of #355's
                # measurement rather than on a judgement about how it feels.
                # The vocabulary list is worth between ten and twenty-five
                # points of proper-noun recall on identical audio against the
                # same server, at no cost in word error rate — the largest
                # single effect anything in v4.2.0 measured. A gap that big
                # ranked below "your provider was guessed from the URL" was
                # telling operators the wrong thing to fix first.
                severity=SEVERITY_MEDIUM,
                title="Campaign names cannot be given to the transcriber",
                consequence=(
                    "This service takes no vocabulary hints, so the names your "
                    "table invented — characters, places, the NPC everyone "
                    "argues about — come back mis-heard, spelled differently "
                    "each time they are said, and nothing downstream can "
                    "repair them: the summary, the beats and the wiki "
                    "suggestions all read the transcript, not the audio. "
                    "Measured on a fixed 30-minute session, sending the "
                    "campaign's names to the transcriber recovers roughly ten "
                    "to twenty-five points of proper-noun recall with no cost "
                    "to the rest of the words."
                    + (
                        " The bundled transcription server gained vocabulary "
                        "bias in v4.2.0: update it to the current image and "
                        "this goes away, along with estimated quote timings. "
                        "Existing transcripts are not reprocessed — the "
                        "improvement applies to sessions recorded afterwards."
                        if bundled
                        else ""
                    )
                ),
            )
        )

    return gaps


def derive_capability_gaps(
    *,
    asr: AsrCapabilities | None = None,
    llm: LlmCapabilities | None = None,
    llm_config: LLMConfig | None = None,
) -> list[CapabilityGap]:
    """Every gap the given configuration has, worst first.

    A ``None`` side contributes nothing rather than a "not configured" gap:
    unconfigured is a different question, answered by the caller, and reporting
    it here would put "you have no LLM" in the same list as "your LLM rounds
    quote timings".

    *llm_config* is what makes the guessed-provider gap possible — the resolved
    capabilities cannot say whether their provider was named or sniffed, only
    which one won.
    """
    gaps: list[CapabilityGap] = []
    if llm is not None:
        gaps.extend(_llm_gaps(llm, llm_config))
    if asr is not None:
        gaps.extend(_asr_gaps(asr))
    # Stable within a severity: sorted() is a stable sort, so the declaration
    # order above survives and two identical configurations always render the
    # same list.
    return sorted(gaps, key=lambda gap: _SEVERITY_ORDER.get(gap.severity, 99))


def gaps_as_dicts(gaps: list[CapabilityGap]) -> list[dict]:
    """JSON form, for the API and for ``summarisation_runs.capability_gaps``."""
    return [gap.as_dict() for gap in gaps]


# ── Resolving what is actually configured ────────────────────────────────────
#
# Everything above is pure. Everything below reads the stored settings and is
# the only part that needs a database. Kept in the same module because a caller
# wanting "describe my configuration" should not have to know that answering it
# takes a settings read, a registry lookup and a derivation.


def _asr_declaration(caps: AsrCapabilities) -> dict:
    return {
        "provider": caps.name,
        "word_timestamps": caps.word_timestamps,
        "vocabulary": caps.vocabulary.value,
        "max_vocabulary_terms": caps.max_vocabulary_terms,
        "max_audio_seconds": caps.max_audio_seconds,
        "max_bytes": caps.max_bytes,
        "concurrency_limit": caps.concurrency_limit,
        "async_completion": caps.async_completion,
        "enforces_own_rate_limit": caps.enforces_own_rate_limit,
    }


def _llm_declaration(caps: LlmCapabilities, config: LLMConfig) -> dict:
    return {
        "provider": caps.name,
        # The distinction the guessed-provider gap turns on, exposed
        # separately so the UI can label the provider it shows as chosen or
        # inferred without parsing the gap list.
        "provider_pinned": bool((config.provider or "").strip()),
        "model": config.model or None,
        "context_tokens": caps.context_tokens,
        "schema_enforcement": caps.schema_enforcement.value,
        "front_truncates": caps.front_truncates,
        "reports_prompt_tokens": caps.reports_prompt_tokens,
        "prompt_caching": caps.prompt_caching,
        "batch_mode": caps.batch_mode,
        "reasoning": caps.reasoning,
        "concurrency_limit": caps.concurrency_limit,
        "summarisation_chunks": summarisation_chunks(caps.context_tokens),
    }


async def describe_asr(db, campaign_id=None, *, override=None) -> dict:
    """The ASR side: what is configured, what it declares, and what it cannot do.

    Not configured is *data*, not an error — this endpoint's job is to describe
    configuration, which is the fourth case in ``settings_service``'s policy
    list. A stored provider name this build does not know is reported the same
    way, with the reason, rather than 500ing the page an operator opened to
    find out what is wrong.

    *campaign_id* describes that campaign's own provider where it has one
    (#128). Omitted, it describes the instance's — which is what Admin wants,
    and what the whole-deployment view has always meant.

    *override*, a ``WhisperConfig``, describes that exact configuration
    instead of resolving one from storage (A10, D147) — the Test button on
    what is typed but not yet saved probes and declares the same values,
    rather than the stored ones the declaration would otherwise fall back to.
    """
    from app.providers.asr import resolve_capabilities
    from app.providers.registry import UnknownProvider, resolve_asr_provider
    from app.services import settings_service

    config = (
        override
        if override is not None
        else await settings_service.get_whisper_config(db, campaign_id=campaign_id)
    )
    if config is None:
        return {
            "configured": False,
            "detail": (
                "No transcription endpoint is set. Sessions cannot be "
                "transcribed until one is configured below."
            ),
            "gaps": [],
        }
    try:
        # Resolved, not read (#352). The bundled server's declaration depends on
        # which build is behind the URL, and this endpoint exists to answer
        # "what can my setup do" — reading a stale or never-probed value would
        # make the panel that explains the gaps the last thing to learn about
        # them. Cached per endpoint, so opening Admin is not a probe per view.
        caps = await resolve_capabilities(
            resolve_asr_provider(
                config.endpoint_url,
                provider=config.provider,
                api_key=config.api_key,
            )
        )
    except UnknownProvider as exc:
        return {"configured": False, "detail": str(exc), "gaps": []}

    return {
        "configured": True,
        "detail": None,
        **_asr_declaration(caps),
        "gaps": gaps_as_dicts(derive_capability_gaps(asr=caps)),
    }


async def describe_llm(db, campaign_id=None, *, override=None) -> dict:
    """The LLM side. Same contract as :func:`describe_asr`, campaign scope and
    *override* included."""
    from app.providers.registry import UnknownProvider, llm_provider_for
    from app.services import settings_service

    config = (
        override
        if override is not None
        else await settings_service.get_llm_config(db, campaign_id=campaign_id)
    )
    if config is None:
        return {
            "configured": False,
            "detail": (
                "No LLM endpoint is set, or the one that is set was rejected by "
                "URL policy. Summaries, lore and /ask are unavailable until one "
                "is configured below."
            ),
            "gaps": [],
        }
    try:
        caps = llm_provider_for(config).capabilities
    except UnknownProvider as exc:
        return {"configured": False, "detail": str(exc), "gaps": []}

    return {
        "configured": True,
        "detail": None,
        **_llm_declaration(caps, config),
        "gaps": gaps_as_dicts(derive_capability_gaps(llm=caps, llm_config=config)),
    }


async def describe_ai_configuration(db, campaign_id=None) -> dict:
    """Both sides plus their merged gap list, worst first.

    The merged list is what Admin renders. It is a concatenation rather than a
    fresh derivation because no gap spans the two sides — the ASR provider's
    limits and the LLM's are independent — and re-sorting keeps "the schema is
    not enforced" at the top regardless of which side contributed it.
    """
    asr = await describe_asr(db, campaign_id=campaign_id)
    llm = await describe_llm(db, campaign_id=campaign_id)
    gaps = sorted(
        [*llm["gaps"], *asr["gaps"]],
        key=lambda gap: _SEVERITY_ORDER.get(gap.get("severity"), 99),
    )
    return {"asr": asr, "llm": llm, "gaps": gaps}
