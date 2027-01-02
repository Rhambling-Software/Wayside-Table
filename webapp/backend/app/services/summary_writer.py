"""Writing a session's summary from its transcript.

Part of what was one file, ``audio_service.py`` (#1669).
"""

from dataclasses import dataclass, field as dataclass_field, replace
import logging
import os
import re

from app.config import ai_timeouts
from app.providers.llm import LLMConfig
from app.providers.registry import llm_provider_for
from app.services import beat_service, llm_transport, play_evidence, provider_slots
from app.services.llm_service import (
    ContextWindowExceededError,
    _check_usage,
    effective_prompt_budget_tokens,
    estimate_tokens,
    fits_in_context,
    preflight_prompt,
    prompt_budget_tokens,
    record_context_ratio,
    resolve_window,
    sample_evenly,
)
from app.services.lore_writer import _format_canonical_names_context
from app.services.summary_style import SummaryStyle
from app.services.transcript_assembly import compact_transcript


log = logging.getLogger(__name__)


# Output cap for prose generations. Well above what a 3-6 paragraph summary
# needs (400-900 tokens), but bounded — the previous 1024 clipped occasionally
# and silently, and llama.cpp had no cap at all (#338).
_PROSE_MAX_TOKENS = 4096

# Lines of overlap between adjacent transcript windows, so an exchange split
# across a boundary is visible from both sides (#331).
#
# Overridable, because #331 asks for "configurable overlap" and a module constant
# is not that. Same shape as QB_EXTRACTION_CONTEXT_CAP below and for the same
# reason: the useful value moves with the model and the transcript, and it should
# be tunable with the #349 harness rather than by argument. Zero disables overlap.
_WINDOW_OVERLAP_LINES = max(0, int(os.environ.get("QB_WINDOW_OVERLAP_LINES") or 2))

# How many times _summarise_chunked may fold its own notes down before giving up
# and sampling them to fit instead (#331). Folding only terminates if each pass
# shrinks the text, and a model is under no obligation to shorten what it is
# given — unbounded, that recursion climbs until the OOM killer takes the worker
# and the session sits in "processing" forever with nothing logged.
_MAX_FOLD_DEPTH = 3

_SUMMARISE_SYSTEM_PROMPT = (
    "You are a campaign scribe for a tabletop RPG group. "
    "The transcript is a list of lines in the exact format "
    "'[HH:MM:SS] Speaker: text'. The leading timestamp is when the line was "
    "spoken, and the name before the colon is who spoke it. "
    "A line showing two timestamps spans that range and overlapped another "
    "speaker — treat the two as simultaneous, not sequential. "
    "Write a concise session summary (3–6 paragraphs) from the transcript below. "
    "Narrate events in the order they happened, following the timestamps — do "
    "not reorganise the session by theme or importance. "
    "Cover: key events and encounters, important NPC introductions or revelations, "
    "and significant player decisions. "
    # Asked for as content, not by name (#595) — see beat_service.HOOK_INSTRUCTION.
    f"{beat_service.HOOK_INSTRUCTION}"
    "Use plain prose — no bullet lists. Do not repeat filler or crosstalk."
)


# ── Summarisation ─────────────────────────────────────────────────────────────


_WINDOW_SYSTEM_PROMPT = (
    "You are a campaign scribe for a tabletop RPG group. "
    "You are given ONE CONSECUTIVE EXCERPT from a longer session transcript, in "
    "the format '[HH:MM:SS] Speaker: text'. The leading timestamp is when the "
    "line was spoken and the name before the colon is who spoke it. "
    "A line showing two timestamps spans that range and overlapped another "
    "speaker — treat the two as simultaneous, not sequential. "
    "List what happens in this excerpt, in the order it happens, as 4-8 short "
    "bullet points. Name who does what. Note any NPC introduced, location "
    "reached, item found, or decision made. "
    "Do not speculate about what happened before or after the excerpt, and do "
    "not write an introduction or a conclusion — these notes will be combined "
    "with others."
)

_REDUCE_SYSTEM_PROMPT = (
    "You are a campaign scribe for a tabletop RPG group. "
    "You are given notes from consecutive excerpts of ONE session, each labelled "
    "with the time range it covers. They are already in chronological order. "
    "Write the session summary (3-6 paragraphs) from them, following that order "
    "— do not reorganise the session by theme or importance. "
    "Cover: key events and encounters, important NPC introductions or "
    "revelations, and significant player decisions. "
    # Asked for as content, not by name (#595) — see beat_service.HOOK_INSTRUCTION.
    f"{beat_service.HOOK_INSTRUCTION}"
    "Use plain prose — no bullet lists, and do not mention the excerpts, the "
    "notes, or the time ranges. "
    "Do not introduce events, people or places that do not appear in the notes."
)


@dataclass(frozen=True)
class TranscriptWindow:
    """One consecutive slice of a transcript, small enough to summarise alone."""

    index: int
    total: int
    text: str
    start_label: str | None = None
    end_label: str | None = None
    dice: tuple[str, ...] = ()
    """The window's public Foundry events, one line each (D359). Empty for a
    session with no play record, which then prompts exactly as it always did."""

    @property
    def range_label(self) -> str:
        if self.start_label and self.end_label:
            return f"{self.start_label}-{self.end_label}"
        return f"part {self.index + 1} of {self.total}"


# Matches both the plain ``[HH:MM:SS]`` stamp and the ``[HH:MM:SS-HH:MM:SS]``
# overlap range (#345); group 1 is always the leading *start* stamp, which is
# all a window label needs.
_TIMESTAMP_RE = re.compile(r"^\[(\d{2}:\d{2}:\d{2})(?:-\d{2}:\d{2}:\d{2})?\]")


def split_transcript_windows(
    transcript: str, max_prompt_tokens: int, overlap_lines: int | None = None
) -> list[TranscriptWindow]:
    """Split *transcript* into consecutive windows that each fit the budget.

    Splits on line boundaries only — never mid-line, which would hand a model an
    unattributed fragment. Timestamps are read from the line prefix purely to
    label each window's range; a transcript a GM has hand-edited into a different
    shape still chunks correctly, just without range labels.

    *overlap_lines* is how many trailing lines repeat at the head of the next
    window, so an exchange split across a boundary is visible from both sides.
    Defaults to ``_WINDOW_OVERLAP_LINES``; 0 disables it.

    Chunking here is a **context-management device, not an ordering device**.
    Windows are consecutive and are recombined in order, so nothing about the
    session's chronology depends on the model. That distinction matters: naive
    chunking — summarise pieces to prose, then ask a model to stitch them — genuinely
    does scramble a timeline, which is the objection this design has to answer.
    """
    overlap = _WINDOW_OVERLAP_LINES if overlap_lines is None else max(0, overlap_lines)
    lines = [line for line in transcript.splitlines() if line.strip()]
    if not lines:
        return []

    budget = max(1, max_prompt_tokens)
    chunks: list[list[str]] = []
    current: list[str] = []
    current_tokens = 0

    for line in lines:
        line_tokens = estimate_tokens(line) + 1
        if current and current_tokens + line_tokens > budget:
            chunks.append(current)
            # Carry a couple of lines forward so an exchange spanning the
            # boundary is visible from both sides.
            current = current[-overlap:] if overlap else []
            current_tokens = sum(estimate_tokens(x) + 1 for x in current)
        current.append(line)
        current_tokens += line_tokens

    if current:
        chunks.append(current)

    def _stamp(line: str) -> str | None:
        match = _TIMESTAMP_RE.match(line)
        return match.group(1) if match else None

    total = len(chunks)
    return [
        TranscriptWindow(
            index=idx,
            total=total,
            text="\n".join(chunk),
            start_label=_stamp(chunk[0]),
            end_label=_stamp(chunk[-1]),
        )
        for idx, chunk in enumerate(chunks)
    ]


async def _dispatch_prose(
    prompt: str,
    *,
    target: LLMConfig,
    system_prompt: str,
    record: "SummarisationRecord | None" = None,
) -> str:
    """Send one prose generation to the provider *target* names.

    *record*, when given, is marked if the provider cut the response off at its
    output cap (#338). Every prose call in a run shares one record: a summary is
    truncated if *any* of its parts was, and a GM asking "is what I am reading
    cut short" does not care which call it happened in.

    The provider is *resolved*, not sniffed. This function used to branch on
    ``"anthropic.com" in endpoint_url`` and friends even after #351 gave the
    config an explicit provider field, so an operator who pinned ``anthropic``
    on a gateway of their own got structured generation and ``/ask`` routed
    correctly and their session summaries sent — with an Anthropic key in a
    Bearer header — to the llama.cpp transport (#484). One resolve, the same one
    ``answer_question`` and ``generate_structured_text`` do, and the explicit
    setting wins everywhere or nowhere.
    """
    provider = llm_provider_for(target)
    name = provider.capabilities.name
    # The provider's declared window, as everywhere else: an explicit setting
    # wins, and a config that declares nothing gets the provider's own rather
    # than one universal guess (#336, #337). The prose paths carry the largest
    # prompts in the product, so an undeclared window matters most here.
    window = provider.capabilities.context_tokens

    preflight_prompt(
        prompt=prompt,
        context_tokens=window,
        provider=name,
        system_prompt=system_prompt,
    )

    async def _send() -> str:
        reply = await llm_transport.send(
            prompt,
            target,
            provider=provider,
            timeout=ai_timeouts().prose_seconds,
            system=system_prompt,
            max_tokens=_PROSE_MAX_TOKENS,
            # A reasoning model on llama.cpp spends thinking tokens out of the
            # slot the prompt is in too, and then returns clipped prose as the
            # session summary (#338).
            think=False if name == "llamacpp" else None,
        )
        usage = _check_usage(
            provider=provider,
            payload=reply.payload,
            prompt=prompt,
            json_mode=False,
            target=target,
        )
        if usage.truncated and record is not None:
            record.truncated = True
        return reply.text

    # The other half of the pair with ``generate_structured_text`` (#356): these
    # two functions are where every LLM path in the product resolves its
    # provider, so a cap here is a cap everywhere.
    #
    # This one waits in place rather than handing the task back to the queue.
    # By the time prose is being written the transcription is already paid for,
    # and re-running the task to get a slot would repeat the expensive half to
    # save the cheap one.
    return await provider_slots.run_with_slot(
        _send,
        kind=provider_slots.KIND_LLM,
        provider=name,
        host=provider_slots.endpoint_host(target.endpoint_url),
        limit=provider_slots.resolve_limit(
            provider_slots.KIND_LLM, provider.capabilities.concurrency_limit
        ),
        ttl=provider_slots.call_lease_ttl(ai_timeouts().prose_seconds),
        wait_seconds=provider_slots.LLM_WAIT_CEILING_SECONDS,
    )


# Extraction windows are capped here rather than sized by the provider's whole
# context (#423).
#
# Window size used to follow the declared context, so a 131k model was handed an
# entire 77-minute session — 21,346 tokens of transcript — and asked to find
# every event in it. Nothing else tried in #423 moved the floor; this did.
#
# Swept on a real session, four runs per point, qwen3.5-9B:
#
#   windows  coverage floor  coverage mean  attribution  beat validation
#      1          0.455          0.568         0.533          0.747
#      2          0.545          0.614         0.810          0.729
#      3          0.455          0.523         0.425          0.736
#      4          0.727          0.818         0.804          0.795
#      7          0.727          0.773         0.615          0.723
#
# Four windows — a ~7,000-token budget — is best or tied-best on everything. The
# floor goes from 5 of 11 events to 8 of 11 worst-case.
#
# The tail is the interesting part. Going finer than four does *not* cost
# coverage: seven windows holds the same floor. What it costs is **attribution**
# (0.804 to 0.615) and validation rate (0.795 to 0.723). Each window carries less
# surrounding dialogue, so the model has less to ground "who did this" in and
# cites less reliably. Window size trades finding events against attributing
# them, which is not the boundary-loss effect predicted here before the sweep.
#
# The dip at three is unexplained and is probably where the boundaries happen to
# fall in this one transcript; four runs cannot separate that from noise. It does
# not change where the optimum is, and it is recorded rather than smoothed over.
#
# It costs no extra tokens — the same transcript is read either way, in more and
# smaller pieces. #340 and #341 were right to fit more into a window for *cost*;
# the opposite holds for extraction *quality*, and they do not conflict because
# they concern different calls.
#
# Only extraction is capped. Compose is handed a beat list, not a transcript,
# and wants all the context it can get to write across the whole session.
#
# A token budget rather than a window count, so a three-hour session gets more
# windows of the same size rather than four huge ones. Overridable because this
# is one model on one session, and the useful size will move with the model —
# tune it with the #349 harness rather than by argument.
_EXTRACTION_CONTEXT_CAP = int(os.environ.get("QB_EXTRACTION_CONTEXT_CAP") or 11264)


def extraction_windows(transcript: str, header: str, context_tokens: int) -> list:
    """Split *transcript* into windows small enough to be read attentively.

    Shared with the #349 eval harness so both size windows identically — the
    harness having its own copy of this arithmetic is how an earlier fix
    measured as doing nothing.
    """
    effective = min(context_tokens, _EXTRACTION_CONTEXT_CAP)
    budget = max(1, prompt_budget_tokens(effective) - estimate_tokens(header) - 512)
    return split_transcript_windows(transcript, budget)


# Calls per window, per pass (#572). One retry, not a policy: the failures this
# exists for are intermittent — on the session that motivated it, window 4 of 5
# failed on every pass while its neighbours went through against the same
# endpoint, the same model and the same prompt shape — so a second call recovers
# the window that was about to be lost, and a window that fails twice in a row
# is a different problem, which a third call would not fix either.
_WINDOW_ATTEMPTS = 2

#: What one window did in one pass. ``"beats"`` is the only outcome that put
#: anything into the session's favour; ``"empty"`` is a parseable answer saying
#: this excerpt held no events, which is a legitimate thing for a quiet stretch
#: of a session to say; ``"error"`` is every attempt raising.
_WINDOW_BEATS = "beats"
_WINDOW_EMPTY = "empty"
_WINDOW_ERROR = "error"


def _beats_prompt(header: str, window) -> str:
    """The user prompt for one beats-extraction excerpt (shared with the retry below)."""
    return (
        f"{header}"
        f"Transcript excerpt {window.index + 1} of {window.total} "
        f"({window.range_label}):\n{window.text}\n\n"
        f"{play_evidence.dice_block(window.dice)}"
        f"Extract the beats from this excerpt now."
    )


async def _extract_one_pass(
    windows,
    header: str,
    *,
    extract,
    attempt: int,
    context_tokens: int | None = None,
    endpoint_url: str | None = None,
) -> tuple[list, dict[int, str]]:
    """One extraction pass over every window.

    Returns ``(raw_beats, outcomes)``, where *outcomes* maps a window index to
    what that window did this pass — see the ``_WINDOW_*`` constants. The caller
    needs that distinction to tell a stretch of session that was *lost* from one
    that genuinely held no events.

    A failed window is logged and skipped rather than fatal: one bad window must
    not lose a session, and the caller decides whether enough survived. But
    "logged" was doing very little (#572). The line ended in ``%s`` of the
    exception, which for a provider error carrying no message — llama.cpp's,
    routinely — printed ``Beat extraction failed for window 4/5 (pass 1): `` and
    stopped. The type and the repr always say something, and "the model returned
    nothing parseable" is now said in different words from "the call raised".

    Each window gets ``_WINDOW_ATTEMPTS`` calls before it is given up on, since
    the failures are intermittent per window rather than a property of the
    excerpt.

    **A** :class:`~app.services.llm_service.ContextWindowExceededError` **is not
    one of those intermittent failures** (#613, #614): the endpoint rejected
    this exact prompt as too large, and asking again with the same prompt would
    reject it again for the same reason, spending a call to learn nothing.
    Instead, this window's excerpt is re-split at the ratio the endpoint just
    demonstrated (``llm_service.record_context_ratio`` /
    ``effective_prompt_budget_tokens``) and each resulting piece is tried
    **once** — not looped, matching the "one retry" rule everywhere else this
    error is handled — before the window is given up on for this pass. Only
    happens when *context_tokens* and *endpoint_url* are given; callers that
    omit them (the #349 eval harness, today) get the pre-#614 behaviour: the
    rejection falls through to the generic ``except Exception`` below and is
    retried against the unchanged prompt like any other failure.
    """
    raw_beats: list = []
    outcomes: dict[int, str] = {}
    for window in windows:
        prompt = _beats_prompt(header, window)
        outcomes[window.index] = _WINDOW_ERROR
        for call in range(1, _WINDOW_ATTEMPTS + 1):
            try:
                found = await extract(
                    prompt,
                    window_index=window.index,
                    total_windows=window.total,
                )
            except ContextWindowExceededError as exc:
                if context_tokens is None or endpoint_url is None:
                    log.warning(
                        "Beat extraction: window %d/%d rejected as too large "
                        "for the endpoint's context window, but no endpoint "
                        "was given to calibrate against — falling back to a "
                        "plain retry (pass %d, attempt %d/%d)",
                        window.index + 1,
                        window.total,
                        attempt + 1,
                        call,
                        _WINDOW_ATTEMPTS,
                    )
                    continue
                log.warning(
                    "Beat extraction: window %d/%d rejected as too large for "
                    "the endpoint's context window (estimated %d tokens; the "
                    "endpoint counted %d against a %d-token window) — "
                    "recording the ratio and retrying once with a smaller "
                    "split (pass %d)",
                    window.index + 1,
                    window.total,
                    exc.estimated_tokens,
                    exc.n_prompt_tokens,
                    exc.n_ctx,
                    attempt + 1,
                )
                record_context_ratio(
                    endpoint_url,
                    n_prompt_tokens=exc.n_prompt_tokens,
                    estimated_tokens=exc.estimated_tokens,
                )
                corrected_budget = max(
                    1,
                    effective_prompt_budget_tokens(
                        min(context_tokens, _EXTRACTION_CONTEXT_CAP), endpoint_url
                    )
                    - estimate_tokens(header)
                    - 512,
                )
                sub_windows = split_transcript_windows(window.text, corrected_budget)
                if window.dice:
                    # The parent's events, shared out among the pieces by time
                    # (D359), so a re-split prompt keeps the block.
                    sub_windows = play_evidence.attach_dice(
                        sub_windows, _dice_pairs(window.dice)
                    )
                sub_found: list = []
                sub_ok = bool(sub_windows)
                for sub in sub_windows:
                    sub_prompt = _beats_prompt(
                        header, replace(sub, index=window.index, total=window.total)
                    )
                    try:
                        sub_result = await extract(
                            sub_prompt,
                            window_index=window.index,
                            total_windows=window.total,
                        )
                    except Exception as retry_exc:  # noqa: BLE001
                        log.warning(
                            "Beat extraction: retry after re-split still "
                            "failed for window %d/%d: %s: %r",
                            window.index + 1,
                            window.total,
                            type(retry_exc).__name__,
                            retry_exc,
                        )
                        sub_ok = False
                        continue
                    if sub_result:
                        sub_found.extend(sub_result)
                if sub_found:
                    outcomes[window.index] = _WINDOW_BEATS
                    raw_beats.extend(sub_found)
                elif sub_ok:
                    # Every piece answered, and every answer was "nothing
                    # here" — a legitimate quiet excerpt, not a loss.
                    outcomes[window.index] = _WINDOW_EMPTY
                # else: outcomes[window.index] stays _WINDOW_ERROR — at least
                # one piece of this window is genuinely unaccounted for.
                break
            except Exception as exc:  # noqa: BLE001 — one window is not a session
                log.warning(
                    "Beat extraction failed for window %d/%d (pass %d, attempt "
                    "%d/%d): %s: %r",
                    window.index + 1,
                    window.total,
                    attempt + 1,
                    call,
                    _WINDOW_ATTEMPTS,
                    type(exc).__name__,
                    exc,
                )
                continue
            if found:
                outcomes[window.index] = _WINDOW_BEATS
                raw_beats.extend(found)
            else:
                # Not a failure. The extractor answered, and the answer was "no
                # events in this excerpt", which the prompt explicitly allows.
                # Logged in its own words so that a session full of these is not
                # read as a session full of provider errors, or the reverse.
                outcomes[window.index] = _WINDOW_EMPTY
                log.info(
                    "Beat extraction returned no beats for window %d/%d "
                    "(pass %d, attempt %d) — an answer, not a failure",
                    window.index + 1,
                    window.total,
                    attempt + 1,
                    call,
                )
            break
    return raw_beats, outcomes


async def gather_validated_beats(
    windows,
    header: str,
    *,
    extract,
    transcript: str,
    identities: list,
    record: "SummarisationRecord | None" = None,
    failed_windows: list | None = None,
    context_tokens: int | None = None,
    endpoint_url: str | None = None,
) -> list:
    """Extract, validate and merge beats, taking more passes while they pay off.

    *extract* is injected so this one implementation serves both the pipeline
    and the #349 eval harness. The harness previously kept its own copy of this
    loop, which is how a compose fix once measured as changing nothing — it was
    never running the code under test. Anything the pipeline does to gather
    beats belongs here, not in two places free to drift apart.

    *context_tokens* and *endpoint_url*, both optional, are forwarded to
    :func:`_extract_one_pass` so a window rejected as too large for the
    endpoint's context window can be re-split and retried once against the
    endpoint it was actually rejected by (#613, #614). Omitted by the #349 eval
    harness, which has no live endpoint to calibrate against — a rejection
    there falls back to the pre-#614 plain retry, unchanged.

    Passes continue until one adds no new validated beat, bounded by
    ``MIN_``/``MAX_BEAT_EXTRACTION_PASSES``. A fixed two passes raised the mean
    and left the floor untouched, because the worst run is the one where both
    draws were poor and no fixed count rescues it. Stopping on the first dry
    pass instead spends the extra calls only on the sessions going badly, which
    are exactly the sessions setting the floor.

    Validation happens per pass, before merging, on purpose: "did this pass find
    anything new" has to mean anything new *that survives checking*, or a pass
    returning fresh hallucinations would look like progress and keep the loop
    running.

    A window that never once came back is reported rather than absorbed (#572).
    *failed_windows*, when given, is extended with the indices of windows whose
    every attempt in every pass raised — a stretch of the session about which
    nothing is known, as opposed to one the extractor read and found quiet. The
    same list lands on *record* as ``windows_failed``; the out-parameter exists
    because the #349 harness calls this without a record and the caller that
    writes the summary needs the indices to name the missing range to the GM.

    A window that errored in one pass and returned an empty answer in another is
    counted as failed too: the empty answer says nothing about the excerpt when
    the extractor has already demonstrated it cannot read it. A window that
    produced beats even once is never counted, however badly its other passes
    went — that stretch of session did reach the summary.
    """
    validations: list = []
    produced: set[int] = set()
    errored: set[int] = set()
    # What dedupe removed, per rule, summed over every pass (#588).
    removed: dict[str, int] = {}
    for attempt in range(max(1, beat_service.MAX_BEAT_EXTRACTION_PASSES)):
        raw, outcomes = await _extract_one_pass(
            windows,
            header,
            extract=extract,
            attempt=attempt,
            context_tokens=context_tokens,
            endpoint_url=endpoint_url,
        )
        for index, outcome in outcomes.items():
            if outcome == _WINDOW_BEATS:
                produced.add(index)
            elif outcome == _WINDOW_ERROR:
                errored.add(index)
        # Sorted on every merge, not only inside a pass (#566). `validate_beats`
        # orders what one pass returned and `dedupe_beats` preserves list order,
        # so the merged list was pass one's beats followed by pass two's — and
        # every run takes at least two passes. `render_beats_for_compose` sorts
        # again at the door, which is the guarantee; this keeps the list here in
        # the order everything else reading it (the record, the logs, the
        # recovery reminder) assumes it is in.
        merged = beat_service.in_time_order(
            beat_service.dedupe_beats(
                validations + beat_service.validate_beats(raw, transcript, identities),
                removed=removed,
            )
        )
        # Only beats that *survived checking* count as progress — which is what
        # the docstring above has always claimed and what the code did not do
        # (#333). `len(merged) - len(validations)` counted flagged beats too, so
        # a pass returning fresh, distinct hallucinations looked exactly like a
        # pass finding real events and kept the loop running to the cap. Each
        # extra pass is a full re-extraction over every window, so that is real
        # money spent on being told nothing.
        gained = sum(1 for r in merged if r.ok) - sum(1 for r in validations if r.ok)
        validations = merged
        log.info(
            "Beat extraction pass %d: %d new beat(s), %d total",
            attempt + 1,
            gained,
            len(validations),
        )
        if record is not None:
            record.extraction_passes = attempt + 1
        # `<= 0`, not `== 0`: dedupe now prefers a verified beat over an
        # unverified duplicate, so a pass can legitimately leave the verified
        # count unchanged or lower it while improving the set.
        if attempt + 1 >= beat_service.MIN_BEAT_EXTRACTION_PASSES and gained <= 0:
            break

    lost = sorted(errored - produced)
    if lost:
        # The failure #572 is about: on the replayed session this was window 4
        # of 5 — the payoff — and the only trace was one warning per pass with
        # an empty message on the end of it.
        log.warning(
            "Beat extraction never returned anything for %d of %d window(s) "
            "(%s) — that stretch of the session is not represented in the "
            "summary",
            len(lost),
            len(windows),
            ", ".join(f"{index + 1}" for index in lost),
        )
    if failed_windows is not None:
        failed_windows.extend(lost)

    # Every beat any pass validated, less the ones still standing: most of it is
    # normally a later pass re-finding what an earlier one did. The exact
    # duplicate rule's share is logged apart, because it is the new one (#588)
    # and the one whose effect is worth watching.
    collapsed = sum(removed.values())
    if collapsed:
        log.info(
            "Dedupe removed %d beat(s) across the passes: %d by shared citation "
            "and actor, %d exact duplicate(s) — same words, same second (#588)",
            collapsed,
            removed.get(beat_service.DEDUPE_SAME_EVENT, 0),
            removed.get(beat_service.DEDUPE_EXACT_DUPLICATE, 0),
        )
    if record is not None:
        # A list either way, never None: this run measured it, and `[]` is the
        # stronger claim that every window was read — the same convention
        # `hallucination_drops` set.
        record.windows_failed = list(lost)
        # A number whenever dedupe ran, 0 included; None stays for the runs
        # that never got here.
        record.beats_collapsed = collapsed
    return validations


# A window nobody could read, said out loud (#572).
#
# The pipeline's whole argument is that a GM can trust a summary because the
# things it cannot do are visible. A window that returned nothing in every pass
# is a stretch of the session the summary silently does not cover, and on the
# run that motivated this it was the payoff — the last twenty minutes, missing,
# with nothing on the page to say so.
#
# Plain prose at the end of the summary rather than a field on the record,
# because the person who needs to know is reading the summary. The record
# carries it too (`windows_failed`), for the run history.
#
# Timestamps to the minute: the range comes from a window boundary, which lands
# wherever a line happened to fall, and printing seconds would claim a precision
# that is not there.
_WINDOW_RANGE_RE = re.compile(r"^(\d{2}:\d{2}):\d{2}\s*-\s*(\d{2}:\d{2}):\d{2}$")

# "What's next?" — the hook COMPOSE_SYSTEM_PROMPT asks for, with the apostrophe
# the model actually typed, straight or curly, or absent.
_WHATS_NEXT_RE = re.compile(r"what.{0,1}s\s+next", re.IGNORECASE)

# A line that is the hook and nothing else: the phrase, with only punctuation,
# markup or whitespace either side of it — "What's next?", "**What’s next?**",
# "## Whats next". Anchored at both ends, so a sentence that merely contains the
# phrase ("Nobody knows what's next.") can never match.
_BARE_HOOK_RE = re.compile(rf"[\W_]*{_WHATS_NEXT_RE.pattern}[\W_]*", re.IGNORECASE)


def drop_empty_hook(summary: str) -> tuple[str, bool]:
    """Remove a closing "What's next?" heading that has nothing after it (#595).

    Every summary prompt asked for "a short 'What's next?' hook", and Gemma 4 26B
    printed the quoted phrase as a heading and stopped. The prompts now ask for
    what the paragraph must say; this is for the model that does it anyway,
    because a summary ending on an unanswered heading reads as cut off.

    Only the **last non-empty line** is considered, and only when that line is
    the phrase alone. A hook followed by content — on the same line or the next
    — is untouched, as is "what's next" anywhere mid-text. Everything before the
    removed line is returned unchanged apart from trailing whitespace.

    Returns ``(summary, dropped)``. Pure, so the caller decides what to record.
    """
    if not summary or not summary.strip():
        return summary, False
    lines = summary.rstrip().split("\n")
    if not _BARE_HOOK_RE.fullmatch(lines[-1].strip()):
        return summary, False
    return "\n".join(lines[:-1]).rstrip(), True


def _guard_empty_hook(summary: str, record: "SummarisationRecord | None") -> str:
    """:func:`drop_empty_hook`, recorded on *record* and in the log when it fires."""
    cleaned, dropped = drop_empty_hook(summary)
    if dropped:
        log.info(
            'The summary ended on a bare "What\'s next?" heading with nothing '
            "after it — removed (#595)"
        )
        if record is not None:
            record.hook_dropped = True
    return cleaned


def _unsummarised_window_sentence(range_label: str) -> str:
    """One sentence naming a stretch of session the summariser did not read."""
    match = _WINDOW_RANGE_RE.match((range_label or "").strip())
    where = f" (from {match.group(1)} to {match.group(2)})" if match else ""
    return (
        f"Part of the session{where} couldn't be summarized because the "
        "summarizer returned nothing for it; the transcript is complete."
    )


def note_unsummarised_windows(summary: str, range_labels: list[str]) -> str:
    """Append the missing-window sentences to *summary*.

    Placed before the "What's next?" hook when one can be found, because the
    hook is the summary's closing line and a note tacked after it reads as part
    of the fiction. Otherwise at the end, which is still better than nowhere.

    Never rewrites a word of the composed prose: the note is inserted at a
    paragraph boundary and everything either side of it is left byte-identical.
    """
    if not summary or not summary.strip() or not range_labels:
        return summary

    note = " ".join(_unsummarised_window_sentence(label) for label in range_labels)

    breaks = list(re.finditer(r"\n[ \t]*\n", summary))
    starts = [0] + [match.end() for match in breaks]
    ends = [match.start() for match in breaks] + [len(summary)]
    for position, (start, end) in enumerate(zip(starts, ends)):
        # Never the first paragraph: a summary that opens by looking ahead would
        # otherwise put the note above everything it is a note about.
        if position and _WHATS_NEXT_RE.search(summary[start:end]):
            return f"{summary[:start]}{note}\n\n{summary[start:]}"
    return f"{summary.rstrip()}\n\n{note}"


def _prose_fallback(record: "SummarisationRecord | None") -> None:
    """Give up on beats, and unsay what the beats attempt measured (#572).

    ``windows_failed`` describes the summary the GM ends up with. When this
    path declines, the caller summarises the *whole* transcript as prose, so
    nothing is missing from what they read — and a window index left on the
    record would say the opposite, on a run whose ``used_beats`` is already
    ``false``. The same reason a window the extractor read and found quiet is
    not counted: a false alarm here is what stops the true one being believed.

    Returns None, so the two call sites read as the ``return None`` they were.
    """
    if record is not None:
        record.windows_failed = None
        record.windows_read = None
    return None


def _dice_pairs(lines: tuple[str, ...]) -> list[tuple[float, str]]:
    """Read ``[HH:MM:SS] ...`` dice lines back into ``(offset, line)``."""
    pairs = []
    for line in lines:
        m = _TIMESTAMP_RE.match(line)
        at = play_evidence._seconds_of(m.group(1)) if m else None
        if at is not None:
            pairs.append((float(at), line))
    return pairs


def mark_bookmarked_beats(validations: list, bookmarks_s: list[float]) -> list:
    """Mark beats within a minute of a bookmark essential (D353, #607).

    The same mechanism as a GM's emphasis: ``Beat.emphasised`` puts the beat on
    top of the compose cap, marks it in the compose input and makes it required.
    Only in this run: nothing is stored as the GM's own emphasis.
    """
    out = []
    for result in validations:
        beat = result.beat
        if not beat.emphasised and play_evidence.near_a_bookmark(
            beat.t_start,
            beat.t_end,
            bookmarks_s,
            play_evidence.BOOKMARK_BEAT_WINDOW_S,
        ):
            result = replace(result, beat=replace(beat, emphasised=True))
        out.append(result)
    return out


async def _summarise_from_beats(
    transcript: str,
    *,
    header: str,
    identities: list,
    target: LLMConfig,
    record: "SummarisationRecord | None" = None,
    raw_transcript: str | None = None,
    play: "play_evidence.PlayEvidence | None" = None,
    style: SummaryStyle = SummaryStyle(),
) -> str | None:
    """Extract structured beats, validate them in code, then compose prose.

    *play* is the session's public Foundry record (D359, D353): its non-chat
    events ride in each window's prompt as "What the dice said", and a beat
    within a minute of a bookmark is marked essential before compose.

    *transcript* is the compacted view every prompt and every citation works
    from. *raw_transcript* is the same session before compaction, carried down
    only for the answer-shaped check (#584), which asks how a line was *said* —
    a question a merged run of lines cannot answer.

    Returns None when nothing usable survives, so the caller can fall back to
    prose summarisation rather than failing the session. A provider that cannot
    hold a JSON shape, or a model that cites nothing, should degrade to a worse
    summary — not to no summary.

    What this buys over prose chunking is that both reported failure modes stop
    being matters of trust. Chronology is a ``sorted()`` over beat start times,
    and every claimed actor is checked against the lines the model cited.
    """
    # The caller used to resolve this and pass it down; the target carries it
    # now, and ``resolve_window`` applies the same conservative fallback for a
    # config that declares nothing.
    context_tokens = resolve_window(target.context_tokens)
    windows = extraction_windows(transcript, header, context_tokens)
    if not windows:
        return None
    if play:
        windows = play_evidence.attach_dice(windows, play.dice)
    log.info(
        "Extracting beats from %d window(s) of a %d-token context",
        len(windows),
        context_tokens,
    )
    if record is not None:
        record.windows_read = len(windows)

    def _note_schema_not_enforced() -> None:
        if record is not None:
            record.schema_degraded = True

    async def _extract(prompt: str, *, window_index: int, total_windows: int) -> list:
        return await beat_service.extract_beats(
            prompt,
            target=target,
            on_repair=_note_schema_not_enforced,
        )

    # Filled by `gather_validated_beats` with the windows nothing was ever
    # returned for. Read here rather than from the record because the record is
    # optional and the GM-facing note is not (#572).
    failed_windows: list[int] = []
    validations = await gather_validated_beats(
        windows,
        header,
        extract=_extract,
        transcript=transcript,
        identities=identities,
        record=record,
        failed_windows=failed_windows,
        context_tokens=context_tokens,
        endpoint_url=target.endpoint_url,
    )
    missing_ranges = [
        windows[index].range_label
        for index in failed_windows
        if 0 <= index < len(windows)
    ]
    if play and play.bookmarks_s:
        validations = mark_bookmarked_beats(validations, play.bookmarks_s)

    if record is not None:
        # Recorded before the survival check below, so a run where nothing
        # validated still leaves evidence of what was extracted and why every
        # beat was rejected — that is the run a GM most needs to see, and the
        # one that used to leave nothing behind but a fallback summary.
        record.validations = list(validations)

    if not validations:
        log.warning(
            "Beat extraction produced nothing across %d window(s)", len(windows)
        )
        return _prose_fallback(record)

    valid = [result for result in validations if result.ok]
    log.info(
        "Beat validation: %s across %d window(s)",
        beat_service.summarise_validation(validations),
        len(windows),
    )
    for result in validations:
        if not result.ok:
            # Flagged, not silently dropped — a real event with a bad citation
            # would otherwise vanish with nothing to show for it. What it says
            # is on the run's record: a session's content isn't logged.
            log.info(
                "Unverified beat [%s]: %d problem(s)",
                result.beat.range_label,
                len(result.problems),
            )

    if not valid:
        log.warning("No beat survived validation — falling back to prose summarisation")
        return _prose_fallback(record)

    if all(result.beat.kind == beat_service.TABLE_ADMIN for result in valid):
        # Table talk is never narrated (#596), so compose would be handed an
        # empty list, and the model answers that by asking for the events (#1882).
        log.warning(
            "Only table talk was verified — falling back to prose summarisation"
        )
        return _prose_fallback(record)

    _log_answer_shaped_beats(
        validations,
        transcript=transcript,
        identities=identities,
        raw_transcript=raw_transcript,
    )
    _log_unlabelled_table_admin(validations, identities=identities)

    return await compose_from_validations(
        validations,
        header=header,
        identities=identities,
        target=target,
        record=record,
        missing_ranges=missing_ranges,
        style=style,
    )


async def compose_from_validations(
    validations: list,
    *,
    header: str,
    identities: list,
    target: LLMConfig,
    record: "SummarisationRecord | None" = None,
    missing_ranges: list[str] | None = None,
    style: SummaryStyle = SummaryStyle(),
) -> str:
    """Write the summary prose from already-validated beats (#424).

    Everything the beats path does *after* extraction and validation: select
    what gets narrated, compose, condense first if the list will not fit, guard
    the empty hook, ask again for dropped events, run the critic, and note any
    stretch of session the summariser never read.

    Two callers, one step. ``_summarise_from_beats`` hands over what it just
    extracted; ``summary_recompose_service`` hands over a stored run's beats
    with a GM's corrections applied. Split out of the former rather than copied
    for the latter because a copy is exactly how #349's harness came to measure
    a compose step the product was no longer running (see
    ``recover_dropped_events``) — and a GM's correction that produced different
    prose from a different compose would be a second, unmeasured summariser.

    *missing_ranges* are the ``range_label``s of windows nothing was returned
    for; they become the plain sentence :func:`note_unsummarised_windows` adds.
    Only ``ok`` entries in *validations* are ever narrated — the caller decides
    what ``ok`` means, which is how a GM-rewritten beat that failed validation
    reaches the prose: its caller clears the problems it vouched past.

    *style* is the campaign's length and instructions (#1869): how many events
    the prose is written from, and how it reads. The checks below don't change
    with it.
    """
    if record is not None:
        record.style = style
    context_tokens = resolve_window(target.context_tokens)
    valid = [result for result in validations if result.ok]
    missing_ranges = list(missing_ranges or [])

    # What the *summary* is written from, which on a long session is a subset of
    # what the run verified (#568). Everything else keeps the full list: the
    # record stores every beat, and the event log under the summary renders every
    # verified one, so capping here narrows the prose and loses nothing.
    for_compose = beat_service.select_beats_for_compose(
        validations, limit=style.event_limit
    )
    # Counted on the verified beats either side, because below the cap
    # `for_compose` is the whole list — flagged beats included — and comparing
    # lengths would read that as a selection having happened. Table admin is
    # never narrated at any size (#596), so it is not counted as left out.
    selected = sum(1 for result in for_compose if result.ok)
    narratable = sum(
        1 for result in valid if result.beat.kind != beat_service.TABLE_ADMIN
    )
    if selected < narratable:
        log.info(
            "Summarising from %d of %d verified event(s) — the rest are in the "
            "session's event log, which renders all of them",
            selected,
            narratable,
        )

    system_prompt = style.apply(beat_service.COMPOSE_SYSTEM_PROMPT, events=selected)

    rendered = beat_service.render_beats_for_compose(for_compose)
    compose_prompt = (
        f"{header}Verified events, in order:\n{rendered}\n\n"
        f"Write the session summary now."
    )
    if not fits_in_context(compose_prompt, context_tokens):
        log.info("Beat list exceeds the compose budget — condensing it first")
        rendered = await _summarise_chunked(
            rendered,
            header=header,
            target=target,
            record=record,
            # This is a beat list, not a transcript, and saying so matters:
            # the default prompts describe '[HH:MM:SS] Speaker: text' excerpts
            # and would have the model read a rendered beat list as dialogue
            # (#334). Both passes get prompts that name what they are actually
            # holding, and both are told nothing may be dropped — the list has
            # already been filtered twice.
            window_system_prompt=beat_service.CONDENSE_BEATS_SYSTEM_PROMPT,
            reduce_system_prompt=beat_service.CONDENSE_BEATS_SYSTEM_PROMPT,
        )
        compose_prompt = (
            f"{header}Verified events, in order:\n{rendered}\n\n"
            f"Write the session summary now."
        )

    summary = await _dispatch_prose(
        compose_prompt,
        target=target,
        system_prompt=system_prompt,
        record=record,
    )

    async def _compose(prompt: str) -> str:
        return await _dispatch_prose(
            prompt,
            target=target,
            system_prompt=system_prompt,
            record=record,
        )

    composed = await recover_dropped_events(
        summary,
        # The selected list, not the full one (#568). This step asks the model
        # again for events the first draft left out; handing it events the prompt
        # deliberately never mentioned would re-request the whole session on the
        # retry and undo the cap.
        validations=for_compose,
        compose_prompt=compose_prompt,
        compose=_compose,
    )
    # Before the missing-window note, deliberately (#595). The note is placed
    # relative to the hook, so a bare heading still present at that point would
    # decide where the note goes and then be removed from under it — or, if the
    # guard ran later and missed it, survive because the note was placed above.
    composed = _guard_empty_hook(composed, record)
    _log_unsupported_sentences(
        # The full list here, on the other hand. This asks "does the prose name
        # anyone no verified beat accounts for", and a name from a beat the
        # selection left out is a real person from this session, not an
        # invention — so the wider set is the correct allowed set, and the
        # narrower one would cry wolf.
        composed,
        validations=validations,
        identities=identities,
        record=record,
    )
    # After the critic, deliberately: the note is this pipeline's own prose, and
    # running a hallucination check over a sentence the pipeline wrote about
    # itself would be checking our work against our work.
    return note_unsummarised_windows(composed, missing_ranges)


def _log_answer_shaped_beats(
    validations: list,
    *,
    transcript: str,
    identities: list,
    raw_transcript: str | None = None,
) -> None:
    """Count verified beats that may be answers to questions rather than events.

    The failure #584 records: a GM line answering "where were we before?" in the
    present tense, extracted as a reveal, and repeated faithfully by every
    summariser because it passed every check the validator can make. The fix is
    the extraction prompt; this is the measurement that says whether it worked.
    See ``beat_service.answer_shaped_beats`` for why it reports rather than
    rejects.

    Log only, like the critic below. Nothing is dropped, nothing is rewritten,
    and the count is deliberately all that is logged: the beat's own text is the
    GM answering a question in a real session, and the beats are already
    persisted with their citations for anyone who needs to look one up.
    """
    findings = beat_service.answer_shaped_beats(
        validations, transcript, identities, raw_transcript=raw_transcript
    )
    if not findings:
        return
    log.info(
        "%d verified beat(s) cite only a short %s reply that follows a player's "
        "question — those may be context rather than events (#584)",
        len(findings),
        beat_service.GM_LABEL,
    )


def _log_unlabelled_table_admin(validations: list, *, identities: list) -> None:
    """Say how many verified beats look like table admin but were labelled
    ``other`` (#596).

    The extraction prompt asks for ``table_admin`` on the table running the
    game, and whether a given model complies is not something a test can tell
    us. One line per run, zero included, because zero is the answer we are
    hoping to read. Changes nothing: see ``beat_service.looks_like_table_admin``
    for why a regex over a model's sentence may count but not relabel.

    The count only — never a beat's text, which is a sentence about a real
    session, for the same reason ``_log_answer_shaped_beats`` logs none.
    """
    count = len(beat_service.unlabelled_table_admin(validations, identities))
    log.info("%d beats look like table admin but were labelled other (#596)", count)


def _log_unsupported_sentences(
    summary: str,
    *,
    validations: list,
    identities: list,
    record: "SummarisationRecord | None",
) -> None:
    """Log any composed sentence the critic pass (#334) cannot ground.

    ``recover_dropped_events`` checks the opposite failure — a verified event
    missing from the prose. This is its complement: a name in the prose that
    no verified beat or speaker accounts for, which is the hallucination
    direction the prompt alone used to be trusted to prevent. See
    ``beat_service.unsupported_sentences`` for what "unsupported" means and
    why it is deliberately conservative.

    Log only, on purpose. Never raises, never rewrites *summary*, and the
    caller's return value is untouched either way — a summary the GM can read
    beats one withheld because a heuristic was unsure.
    """
    findings = beat_service.unsupported_sentences(validations, identities, summary)
    if record is not None:
        record.unsupported_sentences = len(findings)
    if not findings:
        return
    # The reason, never the sentence. This module's own invariant is that
    # neither the transcript nor the summary is ever written to logs (see the
    # module docstring), and a flagged sentence is a fragment of the summary —
    # which for a session of real people talking is exactly the content that
    # invariant exists to keep out of log aggregators and support tickets.
    #
    # Nothing is lost by it: the reason already names the ungrounded name, which
    # is the actionable half. Anyone who needs the sentence has the summary.
    log.warning(
        "Composed summary has %d sentence(s) naming someone no verified beat "
        "accounts for: %s",
        len(findings),
        "; ".join(sorted({reason for _, reason in findings})),
    )


async def recover_dropped_events(
    summary: str,
    *,
    validations: list,
    compose_prompt: str,
    compose,
) -> str:
    """Ask once more for any verified event the first draft left out (#423).

    Everything else in this pipeline checks the model's work in code rather than
    trusting it, and compose was the last step that did not. Measured on a real
    session, it discarded roughly a quarter of the events extraction had found
    and the validator had confirmed — one of them in three runs out of three,
    so a stricter prompt alone is a hope, not a guarantee.

    Deliberately bounded and non-fatal. One retry, and the result is kept only
    if it actually covers more; a worse second draft is discarded. The check is
    a heuristic (see ``unrepresented_beats``) so it will sometimes re-request an
    event that was already there — which costs one extra call, against the
    alternative of a GM silently never learning their session had more in it.

    *compose* is injected rather than called directly so the #349 eval harness
    runs this exact code instead of its own copy of it. It had a copy, which is
    how the first version of this fix measured as doing nothing at all: the
    harness mirrored the compose sequence, so a change to the real one was
    invisible to the thing built to measure changes to it.

    **A GM-emphasised event counts first** (#607). "Covers more" is judged on
    emphasised events missing, then on all events missing, so a retry that
    brings back an event the GM marked as essential is kept even if it loses an
    ordinary one — the GM said which of the two the summary must have.
    """
    if not summary:
        return summary

    missing = beat_service.unrepresented_beats(validations, summary)
    if not missing:
        return summary

    def _shortfall(beats: list) -> tuple[int, int]:
        return (sum(1 for beat in beats if beat.emphasised), len(beats))

    log.info(
        "Compose left out %d of %d verified event(s), %d of them emphasised by "
        "the GM; asking again",
        len(missing),
        sum(1 for v in validations if v.ok),
        _shortfall(missing)[0],
    )
    try:
        retry = await compose(
            f"{compose_prompt}\n\n"
            f"{beat_service.render_missing_beats_reminder(missing)}"
        )
    except Exception as exc:  # noqa: BLE001 — the first draft is still good
        log.warning("Retry for dropped events failed, keeping first draft: %s", exc)
        return summary

    if not retry:
        return summary

    still_missing = beat_service.unrepresented_beats(validations, retry)
    if _shortfall(still_missing) >= _shortfall(missing):
        # No better. Keeping the first draft rather than a second one that
        # covers no more but may have drifted in other ways.
        log.info(
            "Retry recovered nothing (%d still missing) — keeping the first draft",
            len(still_missing),
        )
        return summary

    log.info(
        "Retry recovered %d event(s); %d still unrepresented, %d of them "
        "emphasised by the GM",
        len(missing) - len(still_missing),
        len(still_missing),
        _shortfall(still_missing)[0],
    )
    if still_missing:
        # Surfaced rather than swallowed: these are events the transcript
        # supports that the summary does not mention, which is exactly the kind
        # of quiet loss this milestone exists to make visible.
        log.warning(
            "Summary does not represent %d verified event(s): %s",
            len(still_missing),
            "; ".join(f"[{b.range_label}]" for b in still_missing),
        )
    return retry


async def _summarise_chunked(
    transcript: str,
    *,
    header: str,
    target: LLMConfig,
    record: "SummarisationRecord | None" = None,
    window_system_prompt: str | None = None,
    reduce_system_prompt: str | None = None,
    style: SummaryStyle = SummaryStyle(),
    depth: int = 0,
) -> str:
    """Summarise a transcript too large for one prompt, in order.

    The two system prompts are overridable because this function is also used to
    condense an over-long *beat list* (#334), which is not a transcript and must
    not be described to the model as one — the default prompts tell it it is
    reading ``'[HH:MM:SS] Speaker: text'`` excerpts, and a rendered beat list is
    ``[hh:mm:ss-hh:mm:ss] (kind) actors: summary``.

    Map each consecutive window to short notes, then reduce the ordered notes
    into prose. Chronology is carried by the *ordering of the windows*, which is
    fixed in code — the model never sees the whole session at once and so is
    never in a position to reorder it.

    Windows are summarised sequentially rather than concurrently. A local
    llama.cpp server has a small fixed slot count, and firing every window at
    once would queue behind it anyway or trip a hosted provider's rate limit.
    Each window's call now takes a declared provider slot on its way out
    (#356), so widening this loop is a real option on an endpoint that declares
    the capacity — but it is a separate change, and sequential is still what a
    one-slot box wants.
    """
    context_tokens = resolve_window(target.context_tokens)
    budget = prompt_budget_tokens(context_tokens)
    # Leave room for the header, which is repeated on every window.
    window_budget = max(1, budget - estimate_tokens(header) - 256)
    windows = split_transcript_windows(transcript, window_budget)
    if not windows:
        return ""
    if record is not None:
        record.windows_read = len(windows)

    log.info(
        "Transcript exceeds the prompt budget — summarising in %d window(s) of "
        "~%d tokens against a %d-token window",
        len(windows),
        window_budget,
        context_tokens,
    )

    notes: list[str] = []
    for window in windows:
        prompt = (
            f"{header}"
            f"Excerpt {window.index + 1} of {window.total} "
            f"({window.range_label}):\n{window.text}\n\n"
            f"List what happens in this excerpt now."
        )
        note = await _dispatch_prose(
            prompt,
            target=target,
            system_prompt=window_system_prompt or _WINDOW_SYSTEM_PROMPT,
            record=record,
        )
        if note.strip():
            notes.append(f"--- {window.range_label} ---\n{note.strip()}")

    if not notes:
        raise RuntimeError(
            "No excerpt produced any notes — the transcript may be empty or the "
            "model returned nothing for every window."
        )

    joined = "\n\n".join(notes)
    reduce_prompt = (
        f"{header}Session notes, in order:\n{joined}\n\nWrite the session summary now."
    )

    # The reduce input is normally far smaller than one window, but a very long
    # session with many windows can grow it. Fold the notes down a level rather
    # than sending an over-long prompt — the same failure this exists to avoid.
    #
    # Bounded, because folding only terminates if each pass actually shrinks the
    # text, and nothing guarantees a model does that. A model that answers a
    # condense request with something the same length — or longer — recursed
    # here forever: the process climbs until the OOM killer takes the worker,
    # and a GM sees a session stuck processing with no error anywhere. Found by
    # writing the first test for this branch, which killed the runner.
    if not fits_in_context(reduce_prompt, context_tokens) and depth >= _MAX_FOLD_DEPTH:
        log.warning(
            "Notes still exceed the budget after %d condensing pass(es) — sampling "
            "them to fit rather than folding again. The model is not shortening "
            "what it is given.",
            depth,
        )
        # sample_evenly rather than truncate: no contiguous slice of a session's
        # notes is the right answer, and the end of the session is exactly what
        # head-truncation would drop (#340).
        joined = sample_evenly(joined, int(prompt_budget_tokens(context_tokens) * 3))
        reduce_prompt = (
            f"{header}Session notes, in order:\n{joined}\n\n"
            f"Write the session summary now."
        )
    elif not fits_in_context(reduce_prompt, context_tokens):
        log.info(
            "Reduce prompt still exceeds the budget across %d windows — "
            "condensing the notes once more",
            len(notes),
        )
        return await _summarise_chunked(
            joined,
            header=header,
            target=target,
            record=record,
            # The recursion is over *notes* now, not the original input, so the
            # caller's override no longer describes what the model is reading —
            # but neither does the transcript-shaped default. Notes are what the
            # window prompt produces, so the defaults are right from here down.
            window_system_prompt=None,
            reduce_system_prompt=None,
            style=style,
            depth=depth + 1,
        )

    return await _dispatch_prose(
        reduce_prompt,
        target=target,
        # The writing, and so the only call here the style reaches (#1869).
        system_prompt=style.apply(reduce_system_prompt or _REDUCE_SYSTEM_PROMPT),
        record=record,
    )


@dataclass
class SummarisationRecord:
    """What a summarisation run did, for the caller to persist (#332, #333).

    Filled in as the run proceeds and left alone on the prose fallback, where
    there are no beats to record. Passing a mutable record rather than changing
    ``summarise``'s return type keeps its two dozen call sites untouched — and
    a caller that does not care about the detail simply does not pass one.

    The beats used to exist only inside this module for the length of one task.
    Everything that wanted them — showing a GM the events behind their summary,
    tracking validation rate over time, anything built on the structure — needed
    them to outlive it.
    """

    validations: list = dataclass_field(default_factory=list)
    extraction_passes: int = 0
    used_beats: bool = False
    """False when the run fell back to prose, which is itself worth recording:
    it means chronology and attribution were trusted rather than checked."""

    unsupported_sentences: int = 0
    """How many composed sentences the critic pass could not ground in a
    verified beat or speaker identity (#334) — a count, not the sentences
    themselves, so this record does not become a second place the prose
    summary gets stored. The critic is log-only: this is provenance, not a
    gate, and a nonzero count here never means the summary was changed or
    withheld."""

    schema_degraded: bool = False
    """The schema was not enforced for this run.

    On llama.cpp and Ollama the beat schema compiles to a decoding grammar: a
    conforming server *cannot* emit malformed JSON. Two things set this, and
    the order is the point:

    * **Up front** (#358), when :func:`llm_provider_for` resolves a provider
      that *declares* ``ADVISORY`` or ``NONE`` schema enforcement. No output has
      been seen yet; none needs to be. This is the honest reading of #332's
      "providers without schema enforcement are flagged as degraded".
    * **At repair time** (#332), when the tolerant parser had to fix what came
      back. Kept, because it also catches a provider that claims enforcement and
      does not deliver it — precisely #281, where a documented llama.cpp request
      shape was silently ignored while unit tests stayed green.

    Repair alone was the original criterion and is too weak on its own: it fires
    only on the runs where unenforced output happened to be *visibly* broken,
    and stays False for the runs where it was plausible and wrong.
    """

    capability_gaps: list[dict] | None = None
    """What the configured providers could not do, at the time of this run (#358).

    Populated before generation starts, so it describes the configuration rather
    than the outcome. ``process_audio`` seeds it with both sides (ASR and LLM);
    :func:`summarise` fills in the LLM side for any other caller, so a record
    passed in from anywhere carries at least the gaps that could affect the
    prose. ``None`` means nothing was resolved — never "no gaps", which is
    ``[]``.
    """

    hallucination_drops: dict[str, int] | None = None
    """What the hallucination filter removed before this run read the transcript,
    as ``{reason: count}`` (#569).

    Seeded by ``process_audio``, which is the only caller that runs the filter —
    every other caller of :func:`summarise` is handed a transcript that was
    filtered on the run that produced it, and leaves this ``None``. ``None``
    therefore means "not measured on this run", where ``{}`` is the stronger claim
    that the filter ran and found nothing. Counts, never the text: the dropped
    lines are gone deliberately, and this record must not become the place they
    come back.
    """

    transcription_losses: dict | None = None
    """The speech this run's transcript is missing (#1609), as
    ``TranscriptionLosses.as_record`` gives it. ``None`` when nothing was lost."""

    windows_failed: list[int] | None = None
    """Extraction windows nothing was ever returned for, by index (#572).

    Set by :func:`gather_validated_beats`, which is the only place that knows,
    and unset again by :func:`_prose_fallback` if the beats path then declines —
    so it is a list exactly when the summary was written from beats, including
    the empty list when every window was read. The same convention
    :attr:`hallucination_drops` uses: ``None`` is "not measured", ``[]`` is
    "measured, nothing lost".

    Indices rather than time ranges, because a window's index is the thing the
    logs and the pass loop talk about. The range the GM is told about is
    resolved from the window itself where the summary is written, which is the
    only place that still has the windows.
    """

    name_snaps: dict[str, int] | None = None
    """Character names this run's transcript had to be corrected to, and how
    often, as ``{canonical name: count}`` (#579).

    Seeded by ``process_audio``, the only caller that runs the snap — every
    other caller of :func:`summarise` is handed a transcript that was corrected
    on the run that produced it, and leaves this ``None``. ``None`` is therefore
    "not measured on this run", where ``{}`` is the stronger claim that the step
    ran and found nothing to fix, the same convention
    :attr:`hallucination_drops` uses.

    Names here, unlike everywhere else in this record. They are the campaign's
    own content and the record is where campaign content already lives (the
    speaker legend is right beside it); what must not carry them is the *log
    line*, which says how many and how many names and nothing else.
    """

    vocabulary_style: str | None = None
    """Which mechanism the campaign's proper nouns were sent to the ASR in
    (#577) — ``initial_prompt``, ``hotwords``, or ``none``.

    Seeded by ``process_audio``, the only caller that transcribes; every other
    caller of :func:`summarise` reads a transcript somebody else produced and
    leaves this ``None``, which is "not recorded" rather than "no bias".

    A plain string, not the :class:`~app.providers.asr.VocabularyStyle` enum,
    because it is on its way to a text column and a JSON response: a build that
    grows a fourth style must not make an older reader of a stored value fail.

    What it does **not** carry is how many terms went with it. A run whose
    campaign wiki was empty records the style it would have used, and reads the
    same as one that sent a hundred names. The count is in the worker log; this
    column answers "which mechanism", which is the axis the switch moves.
    """

    windows_read: int | None = None
    """How many windows the transcript was read in (#1187): 1 when it went in
    whole, more when it was chunked. ``None`` is "not measured"."""

    prompt_truncated: bool | None = None
    """Truncation of the prompt's start was detected on this run (#1187): a
    provider reported consuming far fewer prompt tokens than were sent.
    ``None`` is "not measured"; False is "checked, not detected"."""

    truncated: bool = False
    """The model ran out of output budget somewhere in this run (#338).

    Prose cut off at ``max_tokens`` is returned rather than raised — half a
    summary a GM can read and correct beats no summary at all — and that stays
    defensible only while the GM can *tell*. Until this, the sole trace was a
    worker log line, so a summary that stopped mid-sentence was indistinguishable
    from one that ended there.

    Set by any prose call in the run: the single-shot summary, a window note, the
    reduce step, or the compose step. It is deliberately not per-call, because
    what a GM needs to know is "is what I am reading cut short", and any one of
    those being clipped makes the answer yes.
    """

    style: SummaryStyle | None = None
    """The length and instructions the prose was written with (#1869)."""

    hook_dropped: bool = False
    """The summary ended on a bare "What's next?" heading, removed by
    :func:`drop_empty_hook` (#595).

    Set on either path — the composed summary before its missing-window note,
    or the prose fallback — and never for a hook with something after it. True
    means the reworded prompt did not hold for this run's model; the summary
    itself is complete.
    """

    beats_collapsed: int | None = None
    """How many beats dedupe removed across this run's passes (#588).

    Both rules together — one event cited twice, and the same words at the same
    second — so ``len(validations) + beats_collapsed`` is every beat any pass
    validated. The per-rule split is logged by :func:`gather_validated_beats`,
    which sets this. ``None`` is "not measured", for a run that never extracted
    beats; ``0`` is the stronger claim that dedupe ran and removed nothing, the
    :attr:`hallucination_drops` convention. Deliberately *not* unset by
    :func:`_prose_fallback`, unlike ``windows_failed``: the beats of a run that
    fell back are still stored, and this describes them, not the prose.
    """


def declare_capability_gaps(
    record: "SummarisationRecord | None", target: LLMConfig
) -> None:
    """Stamp *record* with what *target*'s provider cannot do, before it runs.

    Two things happen here, both from the *declaration* rather than from any
    output:

    * ``schema_degraded`` is set when the resolved provider does not enforce a
      schema. #351 built that declaration and nothing read it, so the only way a
      run got flagged was for the tolerant parser to trip over visibly broken
      JSON — which is a symptom of the same cause and misses every run where the
      unenforced output was plausible and wrong.
    * ``capability_gaps`` gains any LLM-side gap not already recorded.
      ``process_audio`` seeds the record with both sides first, so in production
      this adds nothing; for every other caller of :func:`summarise` it is the
      only thing that records anything at all.

    Never raises. A stored provider name this build does not know
    (``UnknownProvider``) is a real misconfiguration, but failing a summary over
    a provenance stamp would be exactly the inversion
    ``_persist_summarisation_run`` already guards against.
    """
    if record is None:
        return
    try:
        from app.services.capability_service import (
            derive_capability_gaps,
            gaps_as_dicts,
        )

        capabilities = llm_provider_for(target).capabilities
        if not capabilities.enforces_schema:
            record.schema_degraded = True

        known = {gap.get("code") for gap in (record.capability_gaps or [])}
        fresh = [
            gap
            for gap in gaps_as_dicts(
                derive_capability_gaps(llm=capabilities, llm_config=target)
            )
            if gap["code"] not in known
        ]
        if fresh or record.capability_gaps is None:
            record.capability_gaps = list(record.capability_gaps or []) + fresh
    except Exception as exc:  # noqa: BLE001 — provenance must not cost a summary
        log.warning("Could not resolve capability gaps for this run: %s", exc)


def summary_header(
    campaign_name: str,
    game_system: str | None,
    canonical_names: list[dict] | None,
    speaker_legend: str,
    pronoun_notes: str = "",
) -> str:
    """The context every summarisation prompt opens with.

    One function because two callers must produce the same bytes: ``summarise``
    for a session being summarised from its transcript, and a recompose (#424)
    writing the same session's summary again from corrected beats. A header that
    differed between them would make "the GM's corrections changed the summary"
    and "the prompt changed" indistinguishable.

    *pronoun_notes* is ``pronoun_context.notes``: the pronouns of the players,
    their characters and the wiki's people the transcript names, each kind
    labelled, with the instruction not to guess anyone else's (#999). After
    the legend, because the legend says who the labels are and this says what
    to call them. Empty when nobody has given any.
    """
    context = campaign_name + (f" ({game_system})" if game_system else "")
    return (
        f"Campaign: {context}\n\n"
        f"{_format_canonical_names_context(canonical_names)}"
        f"{speaker_legend}"
        f"{pronoun_notes}"
    )


async def summarise(
    transcript: str,
    campaign_name: str,
    game_system: str | None,
    target: LLMConfig,
    canonical_names: list[dict] | None = None,
    speaker_legend: str = "",
    identities: list | None = None,
    record: "SummarisationRecord | None" = None,
    use_beats: bool = True,
    pronoun_notes: str = "",
    play: "play_evidence.PlayEvidence | None" = None,
    style: SummaryStyle = SummaryStyle(),
) -> str:
    """Return a summary string for *transcript*.

    *style* is the campaign's length and instructions (#1869). It reaches the
    call that writes the prose, on every path, and no other.

    *play* is the session's public Foundry record (#1382): see
    :func:`_summarise_from_beats`. Only the beats path uses it.

    *target* names the endpoint, model, window and provider to summarise with —
    one object, passed on unchanged to every call this makes (#484).

    *speaker_legend* comes from ``speaker_service.format_legend`` and describes
    who each transcript label is. It replaces the old ``character_map`` /
    ``gm_names`` pair, which asked the model to rename players to characters
    itself and to guess which GM lines were NPCs speaking (#329). Labels in the
    transcript are now already correct, so the legend is descriptive rather than
    instructive.

    *pronoun_notes* comes from ``pronoun_context.notes`` and rides in the
    header beside the legend, so every prompt this makes — each window's event
    extraction, the compose, the prose fallback — is told the same pronouns
    (#999).

    Raises RuntimeError on failure.
    """
    if not transcript.strip():
        # The pipeline guards this upstream, but reaching a provider with an
        # empty transcript would spend a call to be told nothing came back.
        raise RuntimeError("Wayside Table can't summarize an empty transcript.")

    # Before anything is generated, not after something goes wrong (#358).
    declare_capability_gaps(record, target)
    if record is not None:
        record.style = style

    # Everything downstream of here — window splitting, beat extraction, beat
    # validation, prose chunking — works from the compacted form (#341). It must
    # be the *same* text throughout: the validator resolves cited timestamps
    # against this transcript, so indexing a different rendering than the model
    # was shown would fail every citation. The stored transcript is untouched;
    # this is a view built for the prompt.
    original_chars = len(transcript)
    # Kept, not just shadowed: one check downstream is about how a line was said
    # rather than what it says, and compaction is exactly what destroys that
    # (#584). Nothing else may use it — a prompt built from this text would cite
    # stamps the validator cannot resolve.
    raw_transcript = transcript
    transcript = compact_transcript(transcript)
    if original_chars:
        log.info(
            "Transcript compacted for prompting: %d → %d chars (%.0f%% smaller)",
            original_chars,
            len(transcript),
            100 * (1 - len(transcript) / original_chars),
        )

    context = campaign_name + (f" ({game_system})" if game_system else "")

    # Everything that precedes the transcript. Repeated on every window in the
    # chunked path, so each excerpt is read with the same campaign context and
    # the same speaker legend as the whole.
    header = summary_header(
        campaign_name, game_system, canonical_names, speaker_legend, pronoun_notes
    )

    prompt = (
        f"{header}" f"Transcript:\n{transcript}\n\n" f"Write the session summary now."
    )

    estimated = estimate_tokens(prompt)
    log.info(
        "Summarising %d chars (~%d tokens) for %r against a %s-token window",
        len(transcript),
        estimated,
        context,
        target.context_tokens or "unknown",
    )

    summary = None
    window = target.context_tokens

    if not use_beats:
        # The pre-v4.0.0 path, kept behind an admin setting for one release
        # (#334). Distinct from the automatic fallback below, which handles a
        # provider that cannot hold a JSON shape: this is an operator choosing
        # last release's behaviour deliberately. Logged every time, because a
        # session summarised this way has no verified beats behind it and the
        # reason should not have to be guessed at later.
        log.warning(
            "Summarisation mode is 'prose' — chronology and attribution are not "
            "being checked against the transcript for this session (#334)."
        )

    if identities and use_beats:
        # Preferred path: structured beats, validated in code, then composed
        # (#332, #333, #334). Requires resolved speaker identities, because the
        # validator checks a claimed actor against the speakers of the lines the
        # model cited — without them there is nothing to check against.
        summary = await _summarise_from_beats(
            transcript,
            header=header,
            identities=identities,
            target=target,
            record=record,
            raw_transcript=raw_transcript,
            play=play,
            style=style,
        )
        if summary is not None and record is not None:
            record.used_beats = True

    if summary is None:
        # Fallback: prose. Worse — chronology and attribution go back to being
        # trusted rather than checked — but a provider that cannot hold a JSON
        # shape should still get a summary. The beats path logs why it declined.
        if record is not None:
            record.windows_read = 1
        if window and not fits_in_context(prompt, window):
            summary = await _summarise_chunked(
                transcript,
                header=header,
                target=target,
                record=record,
                style=style,
            )
        else:
            summary = await _dispatch_prose(
                prompt,
                target=target,
                system_prompt=style.apply(_SUMMARISE_SYSTEM_PROMPT),
                record=record,
            )
        # The beats path guards its own output, before its missing-window note;
        # this is the same guard for the prose paths (#595).
        summary = _guard_empty_hook(summary, record)

    if not summary:
        raise RuntimeError(
            "LLM returned an empty summary — check the model and endpoint configuration."
        )
    log.info("Summary complete: %d chars", len(summary))
    return summary
