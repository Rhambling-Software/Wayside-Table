"""Answering a question about a campaign, and testing the connection.

Part of what was one file, ``audio_service.py`` (#1669).
"""

from dataclasses import dataclass
import logging

from app.config import ai_timeouts
from app.providers.llm import LLMConfig
from app.providers.registry import llm_provider_for
from app.services import llm_transport, pronoun_context, provider_slots
from app.services.llm_service import (
    _check_usage,
    preflight_prompt,
    rank_by_word_overlap,
    truncate,
    truncate_keeping_ends,
)
from app.services.summary_writer import _PROSE_MAX_TOKENS


log = logging.getLogger(__name__)


# The admin "test connection" button and nothing else. Short on purpose — it is
# a button someone is watching — but scaled with the profile like everything
# else, because a 30-second cap on a CPU endpoint could only ever report
# failure, and a test that always says "broken" tells the operator nothing.
_TEST_LLM_TIMEOUT = 30.0

_QA_SYSTEM_PROMPT = (
    "You are a knowledgeable campaign historian for a tabletop RPG group. "
    "Answer questions using only the session summaries and campaign wiki entries provided. "
    "If the answer cannot be found in either source, say so clearly. "
    "Be concise and cite which sessions or wiki entries are relevant where possible."
)


# ── Campaign Q&A ──────────────────────────────────────────────────────────────


# ── /ask context budget (#340) ────────────────────────────────────────────────
#
# This prompt used to be built from ten complete session summaries plus *every*
# approved lore entry at full body length — a context that grew with the wiki,
# forever, until it silently overflowed whatever window the endpoint had. On a
# campaign a year in that is tens of thousands of tokens for a one-line question.
#
# Budgets follow the #271 pattern: bounded per item and in count, summaries
# truncated from the middle so the end of the session survives.
_ASK_SUMMARY_CHARS = 1200
_ASK_MAX_LORE_ENTRIES = 40
_ASK_LORE_BODY_CHARS = 400


@dataclass(frozen=True)
class QaAnswer:
    """One ``/ask`` answer, and whether the model ran out of room saying it.

    A tuple would do, but the flag is the whole point of #426 and a bare
    ``[1]`` at the call site is exactly how it would get dropped again.
    """

    text: str
    truncated: bool = False


async def answer_question(
    question: str,
    session_summaries: list[dict],
    campaign_name: str,
    target: LLMConfig,
    lore_entries: list[dict] | None = None,
    *,
    pronoun_notes: str = "",
) -> QaAnswer:
    """Answer *question* using session summaries and optionally lore entries as context.

    Each item in session_summaries must have "title" and "summary" keys.
    Each item in lore_entries must have "type", "title", and "body" keys, and
    may have "pronouns": the page's own, printed beside its title (#999).
    *pronoun_notes* is ``pronoun_context.notes`` for the campaign's characters.

    The context is bounded (#340) — see the budget constants above. Callers may
    pass everything they have; what does not fit is dropped here, and the count
    of what was dropped is logged.

    ## Why this returns a flag (#426)

    #340 bounded what goes *into* the prompt. Nothing checked what came back:
    every question skipped ``_reject_if_truncated``, so an answer cut off
    at the output cap was indistinguishable from a complete one — it is prose,
    so it simply stops. On Ollama it was worse, because no ``options`` dict was
    sent at all and the *prompt* was silently cut to a 2-4k default, so the
    model answered a question it had only been shown part of.

    Truncation **flags rather than raises**, per Ryan's call on #338: half an
    answer a GM can read beats none at all. That leniency is only defensible
    while the truncation is visible, which is what this return value is for —
    unlike the summary path there is no ``SummarisationRun`` to hang it on, so
    it travels in the response body and the bot renders it.

    Raises RuntimeError on LLM failure.
    """
    context_lines = []
    for i, s in enumerate(session_summaries, 1):
        title = s.get("title") or f"Session {i}"
        summary = truncate_keeping_ends(s.get("summary"), _ASK_SUMMARY_CHARS)
        context_lines.append(f"--- {title} ---\n{summary}")
    context = "\n\n".join(context_lines)

    prompt_parts = [f"Campaign: {campaign_name}\n\nSession summaries:\n{context}"]

    all_lore = lore_entries or []
    used_lore = rank_by_word_overlap(question, all_lore, _ASK_MAX_LORE_ENTRIES)
    if used_lore:
        lore_lines = []
        for e in used_lore:
            body = truncate(e.get("body"), _ASK_LORE_BODY_CHARS)
            pronouns = pronoun_context.pronoun_text(e.get("pronouns"))
            lore_lines.append(
                f"[{e['type'].upper()}] {e['title']}"
                + (f" ({pronouns})" if pronouns else "")
                + f"\n{body}"
            )
        prompt_parts.append("Campaign wiki:\n" + "\n\n".join(lore_lines))

    if pronoun_notes.strip():
        prompt_parts.append(pronoun_notes.strip())

    prompt_parts.append(f"Question: {question}\n\nAnswer:")
    prompt = "\n\n".join(prompt_parts)

    log.info(
        "Answering question for %r using %d sessions and %d of %d lore entries "
        "(%d chars of prompt)",
        campaign_name,
        len(session_summaries),
        len(used_lore),
        len(all_lore),
        len(prompt),
    )

    # Registry rather than the URL sniff these four paths each used to repeat
    # (#351). The provider is what supplies the window below and the truncation
    # semantics inside each transport.
    provider = llm_provider_for(target)
    window = provider.capabilities.context_tokens

    # /ask was one of the fifteen call sites #336 never reached. The prompt is
    # bounded by the constants above, but "bounded" and "fits" are different
    # claims — a 40-entry wiki slice against a 4k local window does not.
    preflight_prompt(
        prompt=prompt,
        context_tokens=window,
        provider=provider.capabilities.name,
        system_prompt=_QA_SYSTEM_PROMPT,
    )

    name = provider.capabilities.name

    async def _send() -> tuple[str, bool]:
        reply = await llm_transport.send(
            prompt,
            target,
            provider=provider,
            timeout=ai_timeouts().llm_seconds,
            system=_QA_SYSTEM_PROMPT,
            max_tokens=_PROSE_MAX_TOKENS,
        )
        usage = _check_usage(
            provider=provider,
            payload=reply.payload,
            prompt=prompt,
            json_mode=False,
            target=target,
        )
        return reply.text, usage.truncated

    # A slot, but no wait (#356). /ask is somebody typing in Discord and
    # watching for a reply; fifteen minutes of silence while a summarisation
    # backlog drains is worse than being told the queue is full, and unlike the
    # pipeline there is nothing expensive already spent that a retry would
    # repeat. The slot is still *taken* when one is free, so a question asked
    # during a burst still counts against the endpoint's real capacity rather
    # than sneaking past the cap.
    answer, truncated = await provider_slots.run_with_slot(
        _send,
        kind=provider_slots.KIND_LLM,
        provider=name,
        host=provider_slots.endpoint_host(target.endpoint_url),
        limit=provider_slots.resolve_limit(
            provider_slots.KIND_LLM, provider.capabilities.concurrency_limit
        ),
        ttl=provider_slots.call_lease_ttl(ai_timeouts().llm_seconds),
        wait_seconds=0.0,
    )

    return QaAnswer(text=answer, truncated=truncated)


# ── Connection tests ───────────────────────────────────────────────────────────
#
# A probe, not a generation call — it exists only to tell an admin "this
# endpoint is reachable and configured correctly". 16 tokens was plenty for a
# non-reasoning model's "OK", but a reasoning model spends that whole budget
# on hidden thinking and comes back with nothing visible, which reads as a
# dead endpoint on a perfectly healthy one (#232). Raised for headroom and
# paired with the same thinking-disable each provider's structured call uses,
# where that provider actually exposes a toggle for it.

_TEST_LLM_MAX_TOKENS = 64

# Shown instead of an empty string when the probe can tell reasoning consumed
# the budget rather than the endpoint being broken — still confirms the round
# trip worked, which is the only thing this call promises.
_TEST_LLM_REASONING_ONLY_REPLY = (
    "(model responded with reasoning only — connection OK, no visible text)"
)


async def test_llm(target: LLMConfig) -> str:
    """Send a minimal prompt to the LLM and return the response text.

    Resolves the provider the same way generation does, which is the whole
    value of the button: it probes the adapter a real request would use. It used
    to branch on the endpoint URL and ignore the configured provider outright,
    so a gateway on a custom domain with ``anthropic`` pinned was probed as
    llama.cpp — reporting a healthy connection against a transport nothing else
    in the product would have chosen, or a failure against one the operator had
    never selected (#484).

    Raises RuntimeError on failure.
    """
    prompt = "Reply with the single word: OK"
    llm = llm_provider_for(target)
    name = llm.capabilities.name

    async def _send() -> str:
        reply = await llm_transport.send(
            prompt,
            target,
            provider=llm,
            timeout=ai_timeouts().scaled(_TEST_LLM_TIMEOUT),
            max_tokens=_TEST_LLM_MAX_TOKENS,
            think=False,
            # A probe is a few words long: no window to declare.
            declare_window=False,
        )
        if not reply.text and reply.reasoned:
            return _TEST_LLM_REASONING_ONLY_REPLY
        return reply.text

    # Slotted like everything else, and like /ask it does not wait (#356). The
    # button probes what generation would really do, and generation now goes
    # through a cap — so a probe that ignored the cap would be reporting on a
    # request the product would not have made. When the queue is full the
    # operator gets ProviderBusy's message, which says in as many words that
    # nothing was sent and the endpoint is not the problem.
    return await provider_slots.run_with_slot(
        _send,
        kind=provider_slots.KIND_LLM,
        provider=name,
        host=provider_slots.endpoint_host(target.endpoint_url),
        limit=provider_slots.resolve_limit(
            provider_slots.KIND_LLM, llm.capabilities.concurrency_limit
        ),
        ttl=provider_slots.call_lease_ttl(ai_timeouts().scaled(_TEST_LLM_TIMEOUT)),
        wait_seconds=0.0,
    )
