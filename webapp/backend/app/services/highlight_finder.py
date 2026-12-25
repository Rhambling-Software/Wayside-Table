"""Finding a session's memorable quotes, and where they were said.

Part of what was one file, ``audio_service.py`` (#1669).
"""

from dataclasses import dataclass, replace
import logging

from app.providers.llm import LLMConfig
from app.services import play_evidence
from app.services.llm_service import (
    ContextWindowExceededError,
    effective_prompt_budget_tokens,
    estimate_tokens,
    fits_in_context,
    generate_structured_text,
    prompt_budget_tokens,
    record_context_ratio,
    repair_json_object,
    resolve_window,
    sample_evenly,
)
from app.services.summary_writer import split_transcript_windows
from app.services.transcript_assembly import (
    _COMPACT_MAX_RUN_SECONDS,
    _format_timestamp,
    _overlap_owner,
    order_segments,
)


log = logging.getLogger(__name__)


# ── Highlights / quote board extraction (#116) ────────────────────────────────

_HIGHLIGHTS_SYSTEM_PROMPT = (
    "You extract memorable quotes and key moments from a tabletop RPG session "
    "transcript. The transcript is a list of lines in the exact format "
    "'[HH:MM:SS] Speaker: text'. A line showing two timestamps spans that range "
    "and overlapped another speaker — treat the two as simultaneous, not "
    "sequential. Respond with JSON ONLY (no prose, no markdown "
    "fences), matching this schema:\n"
    '{"quotes": [{"speaker": "<name>", "quote": "<verbatim line text>", '
    '"timestamp_ref": "[HH:MM:SS]"}], "moments": ["<one-line description>"]}\n'
    "Rules:\n"
    "- Each quote MUST be lifted VERBATIM from a single transcript line: copy the "
    "spoken text exactly, character for character, with no paraphrasing, "
    "rewording, or added punctuation. If you cannot copy it exactly, omit it.\n"
    "- 'speaker' is the attributed name shown before the colon on that line.\n"
    "- 'timestamp_ref' is that line's leading [HH:MM:SS] stamp — for a line "
    "showing a range, use only the first (start) stamp.\n"
    "- Pick the funniest, most dramatic, or most memorable lines.\n"
    "- Return at most the requested number of quotes and 2-3 short 'moments'.\n"
    "- 'moments' are your own brief descriptions of key events (these need not be "
    "verbatim).\n"
    "- If nothing is memorable, return empty lists."
)


# The shape _HIGHLIGHTS_SYSTEM_PROMPT describes, in the form providers enforce.
# Every property required and additionalProperties false throughout: Anthropic
# mandates the latter, OpenAI's strict mode mandates both.
_HIGHLIGHTS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["quotes", "moments"],
    "properties": {
        "quotes": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["speaker", "quote", "timestamp_ref"],
                "properties": {
                    "speaker": {"type": "string"},
                    "quote": {"type": "string"},
                    "timestamp_ref": {"type": "string"},
                },
            },
        },
        "moments": {"type": "array", "items": {"type": "string"}},
    },
}


def _normalize_for_match(s: str) -> str:
    """Lowercase and collapse all runs of whitespace to a single space.

    Used to compare an LLM-returned quote against the transcript so trivial
    whitespace/case differences don't cause a real quote to be dropped, while a
    hallucinated line still fails the substring check.
    """
    return " ".join(s.split()).lower()


class _UnreadableHighlights(ValueError):
    """The model answered a window with something that is not JSON."""


def _parse_highlights_json(raw: str) -> dict:
    """Parse the model's highlights response defensively.

    Delegates to the shared tolerant parser (``llm_service.repair_json_object``),
    which handles markdown fences, surrounding prose, and structural damage such
    as a truncated tail or an extra closing brace. Raises
    ``_UnreadableHighlights`` when nothing can be read, so that window counts as
    failed instead of as one with nothing memorable in it (#1628).

    A truncated response is *accepted* here (repaired), because a partial list of
    quotes is still useful and every quote is independently substring-validated
    against the transcript downstream. That is why this caller does not use
    ``strict=True``.

    Both outcomes are logged at WARNING (#279): before this, a parse failure was
    indistinguishable from "the model found nothing memorable", which is how an
    endpoint that silently ignores its JSON grammar went unnoticed for a full
    release cycle. The response itself is never logged — only its size.
    """
    parsed, repaired = repair_json_object(raw) if raw else (None, False)
    if parsed is None:
        log.warning(
            "extract_highlights: response was not parseable as JSON (%d chars) — "
            "this is a parse failure, NOT an empty result",
            len(raw or ""),
        )
        raise _UnreadableHighlights("the response was not JSON")
    if repaired:
        log.warning(
            "extract_highlights: response was structurally invalid (%d chars) and "
            "was recovered by repair; some highlights may have been truncated away",
            len(raw),
        )
    return parsed


# How many "moments" one session's quote board may carry (#575).
#
# The model is asked for two or three per call, which was two or three per
# session while there was one call. Windowing makes it two or three per window,
# so a long session would arrive with fifteen of them — the highlights stop
# being highlights. Capped for the session rather than per call, and generously
# enough that nothing changes for a transcript that still fits in one window.
def _moments_cap(max_quotes: int) -> int:
    return max(3, max_quotes)


def _highlights_prompt(header: str, window, total: int) -> str:
    """The user prompt for one excerpt of a transcript."""
    if total == 1:
        return (
            f"{header}Transcript:\n{window.text}\n\n"
            "Extract the quotes and moments now as JSON."
        )
    return (
        f"{header}Transcript excerpt {window.index + 1} of {total} "
        f"({window.range_label}):\n{window.text}\n\n"
        "Extract the quotes and moments now as JSON."
    )


def _interleave(per_window: list[list], limit: int) -> list:
    """Take from each window in turn, up to *limit* items.

    Round-robin rather than in order, because taking the first *limit* items
    means taking them all from the opening of the session — the same failure
    head-truncation has, arriving by a different route (#340). A quote board
    that is five lines from the first twenty minutes of a four-hour session is
    not a quote board.
    """
    taken: list = []
    for rank in range(max((len(items) for items in per_window), default=0)):
        for items in per_window:
            if len(taken) >= limit:
                return taken
            if rank < len(items):
                taken.append(items[rank])
    return taken


@dataclass(frozen=True)
class HighlightsExtraction:
    """What :func:`extract_highlights` produced, and how much of it is missing.

    ``highlights`` alone was the whole return value before #614, and that was
    the bug: a caller receiving a nonempty list had no way to tell "this is
    the session's quote board" from "this is the quote board minus the window
    that got rejected" — and ``tasks.recording_tasks.process_audio`` persisted
    both cases identically, by delete-then-reinsert. On the session that
    motivated the fix, window 1 of 2 was rejected as too large for the
    endpoint's context window, the retry (see ``ContextWindowExceededError``
    in ``llm_service``) also failed, and the board that got written held only
    the last twenty minutes of the session — after the delete had already
    destroyed the good one from an earlier run.

    ``failed_windows`` counts windows whose LLM call never returned something
    usable, even after the one #614 retry — never windows that answered "no
    memorable lines here", which is a legitimate and silent outcome recorded
    nowhere, same as it always was. A caller that persists ``highlights`` by
    replacing what is already stored must treat any nonzero count as "this is
    not the whole board" and skip the replace — see ``process_audio``.
    """

    highlights: list[dict]
    failed_windows: int = 0


def _highlights_from_response(
    data: dict, *, max_quotes: int, normalized_transcript: str
) -> tuple[list[dict], list[dict]]:
    """Turn one parsed highlights response into ``(quotes, moments)``.

    Split out of ``extract_highlights`` so the #614 retry path — which calls
    this once per re-split sub-excerpt — validates a retried response exactly
    as the first attempt would have, rather than by a second, drifting copy of
    the same filtering.
    """
    quotes: list[dict] = []
    raw_quotes = data.get("quotes")
    if isinstance(raw_quotes, list):
        for item in raw_quotes:
            if len(quotes) >= max_quotes:
                break
            if not isinstance(item, dict):
                continue
            quote_text = item.get("quote")
            if not isinstance(quote_text, str) or not quote_text.strip():
                continue
            # Hallucination filter: the quote must appear verbatim (modulo
            # whitespace/case) in the transcript. Checked against the whole
            # transcript rather than the excerpt, because the excerpts
            # overlap and a quote from the seam is still a real quote.
            if _normalize_for_match(quote_text) not in normalized_transcript:
                continue
            speaker = item.get("speaker")
            timestamp_ref = item.get("timestamp_ref")
            quotes.append(
                {
                    "kind": "quote",
                    "speaker": speaker
                    if isinstance(speaker, str) and speaker
                    else None,
                    "text": quote_text.strip(),
                    "timestamp_ref": (
                        timestamp_ref
                        if isinstance(timestamp_ref, str) and timestamp_ref
                        else None
                    ),
                }
            )

    moments: list[dict] = []
    raw_moments = data.get("moments")
    if isinstance(raw_moments, list):
        for moment in raw_moments:
            if isinstance(moment, str) and moment.strip():
                moments.append(
                    {
                        "kind": "moment",
                        "speaker": None,
                        "text": moment.strip(),
                        "timestamp_ref": None,
                    }
                )
    return quotes, moments


async def extract_highlights(
    transcript: str,
    campaign_name: str,
    game_system: str | None,
    target: LLMConfig,
    *,
    max_quotes: int = 5,
    pronoun_notes: str = "",
    bookmarks_s: list[float] | None = None,
) -> HighlightsExtraction:
    """Extract validated quotes + key moments from a diarized *transcript*.

    Returns a :class:`HighlightsExtraction` — see its docstring for why a bare
    list stopped being enough (#614). ``.highlights`` is a list of dicts::

        {"kind": "quote"|"moment", "speaker": str|None,
         "text": str, "timestamp_ref": str|None}

    Quotes are validated against the transcript: a quote is dropped unless its
    text (whitespace-normalised, lowercased) is a substring of the transcript
    (whitespace-normalised, lowercased) — this filters LLM hallucinations.
    Moments are free-form and are not substring-checked.

    **Windowed, like every other call in this module that reads a whole
    transcript** (#575). This one sent the compacted transcript in a single
    prompt whatever its size, so a real session produced

        llamacpp prompt is ~31348 tokens against a 22937-token budget
        (32768-token window at 70%) — it will be sent anyway

    and a backend that front-truncates then answered from whatever fitted, with
    the system prompt and the front of the session dropped and no error
    anywhere. "Send it anyway" is a reasonable default for a *warning* — the
    token count is an estimate and refusing to summarise beats summarising a
    tenth of a session — but it is not a reasonable design for the one caller
    that knows how to split its own input. So the transcript is split into
    windows that fit, each window is asked separately, and the results are
    merged with the session-wide cap applied here rather than trusted to the
    model.

    **A window the endpoint itself rejects as too large gets one retry**
    (#613, #614). ``estimate_tokens`` under-counts a merged transcript — every
    line carries a ``[HH:MM:SS] Speaker: `` stamp plus short disfluent
    fragments its char/token ratio was never tuned against — so a window sized
    to fit the estimate can still overrun what the endpoint actually counts.
    On a :class:`ContextWindowExceededError`, the ratio the endpoint just
    demonstrated is recorded (``llm_service.record_context_ratio``) and this
    window's own text is re-split at the corrected budget and asked again,
    once. A window that fails twice running is not retried a third time — see
    ``llm_service.ContextWindowExceededError`` and #572 for the same "one
    retry, not a policy" reasoning applied to a different failure.

    Sequential, not concurrent, for the same reason ``_summarise_chunked`` is: a
    local llama.cpp server has a small fixed slot count and firing every window
    at once queues behind it anyway.

    Never raises: a window whose call fails (initial call, and retry if one was
    attempted) is logged, counted in ``failed_windows``, and skipped — this
    returns whatever was validated (possibly ``[]``) even when every window
    failed. The transcript itself is never logged.

    *pronoun_notes* (``pronoun_context.notes``, #999) is for the key moments,
    which are sentences about people; a quote is copied, not written. It sits
    in the header, so it is counted in the budget each window is sized by.
    """
    if max_quotes < 0:
        max_quotes = 0
    context = campaign_name + (f" ({game_system})" if game_system else "")
    header = (
        f"Campaign: {context}\nReturn at most {max_quotes} quotes.\n\n"
        f"{pronoun_notes}"
    )

    # The window this call is actually budgeted against, resolved the same way
    # every other path here resolves it (#336, #337): an explicit setting wins,
    # and a config that declares nothing gets the conservative default rather
    # than no budgeting at all.
    context_tokens = resolve_window(target.context_tokens)
    # Overhead outside the excerpt itself — header, system prompt, and room for
    # the response — subtracted from whichever prompt budget is in effect.
    # Kept as one number so the #614 retry below asks for exactly the same
    # shape of budget the first attempt did, just against a corrected total.
    overhead = (
        estimate_tokens(header) + estimate_tokens(_HIGHLIGHTS_SYSTEM_PROMPT) + 512
    )
    budget = max(1, prompt_budget_tokens(context_tokens) - overhead)
    windows = split_transcript_windows(transcript, budget)
    if not windows:
        return HighlightsExtraction(highlights=[])
    if len(windows) > 1:
        log.info(
            "Extracting highlights from %d window(s) of a %d-token context",
            len(windows),
            context_tokens,
        )

    normalized_transcript = _normalize_for_match(transcript)
    quotes_by_window: list[list[dict]] = []
    moments_by_window: list[list[dict]] = []
    failed_windows = 0

    async def _call(prompt: str) -> tuple[list[dict], list[dict]] | None:
        """One LLM call for one excerpt. ``None`` when the model found nothing;
        an answer that can't be read raises, and so counts as a failed window
        (#1628). ``ContextWindowExceededError`` propagates so the caller can
        retry."""
        raw = await generate_structured_text(
            prompt,
            target,
            system_prompt=_HIGHLIGHTS_SYSTEM_PROMPT,
            json_mode=True,
            json_schema=_HIGHLIGHTS_SCHEMA,
        )
        data = _parse_highlights_json(raw)
        if not data:
            return None
        return _highlights_from_response(
            data,
            # A wider intake when there are bookmarks, so a bookmarked quote the
            # model listed late is not cut before it can lead; the session's cap
            # is applied below (D353).
            max_quotes=max_quotes * 4 if bookmarks_s else max_quotes,
            normalized_transcript=normalized_transcript,
        )

    for window in windows:
        prompt = _highlights_prompt(header, window, len(windows))
        if not fits_in_context(prompt + _HIGHLIGHTS_SYSTEM_PROMPT, context_tokens):
            # The explicit decision this call used to leave to a log line
            # (#575). A window can still overrun its budget when a single line
            # is longer than the whole allowance, and there is no smaller
            # boundary to split on — so the excerpt is sampled across its whole
            # span rather than sent to be front-truncated by the server, which
            # would drop the system prompt first and answer from the tail.
            log.warning(
                "Highlights excerpt %d/%d exceeds the prompt budget even as one "
                "window — sampling it to fit rather than sending it anyway",
                window.index + 1,
                len(windows),
            )
            sampled = replace(window, text=sample_evenly(window.text, budget * 3))
            prompt = _highlights_prompt(header, sampled, len(windows))

        try:
            outcome = await _call(prompt)
        except ContextWindowExceededError as exc:
            log.warning(
                "extract_highlights: window %d/%d rejected as too large for "
                "the endpoint's context window (estimated %d tokens; the "
                "endpoint counted %d against a %d-token window) — recording "
                "the ratio and retrying once with a smaller split",
                window.index + 1,
                len(windows),
                exc.estimated_tokens,
                exc.n_prompt_tokens,
                exc.n_ctx,
            )
            record_context_ratio(
                target.endpoint_url,
                n_prompt_tokens=exc.n_prompt_tokens,
                estimated_tokens=exc.estimated_tokens,
            )
            corrected_budget = max(
                1,
                effective_prompt_budget_tokens(context_tokens, target.endpoint_url)
                - overhead,
            )
            sub_windows = split_transcript_windows(window.text, corrected_budget)
            all_sub_ok = bool(sub_windows)
            for sub in sub_windows:
                # Labelled as the original window's position, not the
                # sub-split's own — otherwise the model is told "excerpt 2 of
                # 3" using the resplit's numbering while every other prompt in
                # this call uses the outer windows', which is not a label
                # anything downstream reads but would be a confusing thing to
                # show a model mid-session.
                sub = replace(sub, index=window.index, total=window.total)
                sub_prompt = _highlights_prompt(header, sub, len(windows))
                try:
                    sub_outcome = await _call(sub_prompt)
                except Exception as retry_exc:
                    # One retry, not a loop (#572's reasoning, applied here):
                    # a sub-excerpt that fails after the re-split is given up
                    # on rather than split again.
                    log.warning(
                        "extract_highlights: retry for window %d/%d still "
                        "failed (%s) — giving up on this window",
                        window.index + 1,
                        len(windows),
                        type(retry_exc).__name__,
                    )
                    all_sub_ok = False
                    continue
                if sub_outcome is not None:
                    quotes_by_window.append(sub_outcome[0])
                    moments_by_window.append(sub_outcome[1])
            if not all_sub_ok:
                # However much of the re-split came back, at least one piece
                # of this window's text is unaccounted for — the caller must
                # not trust this as a complete board (see HighlightsExtraction).
                failed_windows += 1
            continue
        except Exception as exc:
            # One window is not the session: the rest of the quote board is
            # still worth having. The type, never the message, which a provider
            # can echo the prompt into.
            log.warning(
                "extract_highlights: LLM call failed for window %d/%d: %s",
                window.index + 1,
                len(windows),
                type(exc).__name__,
            )
            failed_windows += 1
            continue

        if outcome is None:
            continue
        quotes_by_window.append(outcome[0])
        moments_by_window.append(outcome[1])

    # The caps are the session's, not each call's. Taken round-robin so a long
    # session's quotes come from all of it rather than from its first window.
    #
    # A quote within ten seconds of a bookmark goes first (D353): the table
    # said that moment mattered, so it is taken before the round-robin.
    if bookmarks_s:
        led = [
            q
            for quotes in quotes_by_window
            for q in quotes
            if play_evidence.is_bookmarked_quote(q, bookmarks_s)
        ][:max_quotes]
        others = [[q for q in quotes if q not in led] for quotes in quotes_by_window]
        results = led + _interleave(others, max_quotes - len(led))
    else:
        results = _interleave(quotes_by_window, max_quotes)
    results.extend(_interleave(moments_by_window, _moments_cap(max_quotes)))
    return HighlightsExtraction(highlights=results, failed_windows=failed_windows)


# ── Anchoring highlights to real utterances (#346) ────────────────────────────


@dataclass(frozen=True)
class HighlightAnchoring:
    """What anchoring had to change, as a model-quality signal."""

    total: int = 0
    """Quotes considered."""
    speaker_corrected: int = 0
    """Quotes the model attributed to the wrong person."""
    timestamp_corrected: int = 0
    """Quotes whose cited timestamp was not where the words actually are."""
    ambiguous: int = 0
    """Quotes matching more than one utterance; resolved, but worth knowing."""
    dropped: int = 0
    """Quotes not found in any single utterance — usually stitched from two."""

    @property
    def summary(self) -> str:
        return (
            f"{self.total} quote(s): {self.speaker_corrected} speaker "
            f"correction(s), {self.timestamp_corrected} timestamp correction(s), "
            f"{self.ambiguous} ambiguous, {self.dropped} dropped"
        )


def _word_anchor(segment: dict, needle: str) -> float | None:
    """Where in *segment* the phrase *needle* actually starts, in seconds (#352).

    ``None`` when the segment carries no words, when the phrase cannot be
    located in them, or when the word it starts on was **interpolated** — an
    invented position is not a better answer than the segment start, which was
    at least measured, and presenting one as if it were would be exactly the
    dishonesty the ``interpolated`` flag exists to prevent.

    Matched against the words joined back together rather than against
    ``segment["text"]``, so the character offset maps onto a word index without
    assuming the two agree about whitespace. A provider whose words do not
    reconstruct its own text simply does not match, and the caller falls back.
    """
    words = segment.get("words") or []
    if not needle or not words:
        return None

    texts = [_normalize_for_match(str(word.get("word") or "")) for word in words]
    if not all(texts):
        return None

    joined = " ".join(texts)
    offset = 0
    for index, text in enumerate(texts):
        # Only at a word boundary: a phrase starting mid-token is a coincidence
        # of substrings, not the utterance the quote came from.
        if joined.startswith(needle, offset):
            word = words[index]
            if word.get("interpolated"):
                return None
            try:
                return float(word["start"])
            except (KeyError, TypeError, ValueError):
                return None
        offset += len(text) + 1
    return None


def _same_track_runs(ordered: list[dict]) -> list[dict]:
    """Consecutive segments from one track, joined into synthetic utterances.

    The transcript the model reads is *compacted* (#341): consecutive lines from
    the same speaker are merged into one, their texts joined with a space. So a
    quote lifted from it can genuinely span two segments, and dropping it as a
    cross-speaker stitch would discard a real quote from one identifiable
    person.

    Only same-track and only consecutive, which is what makes this safe. Two
    segments with somebody else's line between them are not one utterance, and
    two segments from different tracks have no single speaker to credit — that
    case stays dropped, which is #346's rule and the reason it exists.

    Runs are capped at ``_COMPACT_MAX_RUN_SECONDS`` for the same reason
    ``compact_transcript`` caps them: past that the compacted transcript starts
    a new line too, so a longer join would match text the model never saw.
    """
    runs: list[dict] = []
    current: list[dict] = []

    def _flush() -> None:
        if len(current) < 2:
            return
        words: list[dict] = []
        for seg in current:
            words.extend(seg.get("words") or [])
        runs.append(
            {
                "start": current[0]["start"],
                "end": current[-1]["end"],
                "text": " ".join(str(seg.get("text") or "") for seg in current),
                "speaker": current[0].get("speaker"),
                "track_owner_id": current[0].get("track_owner_id"),
                "words": words,
            }
        )

    for seg in ordered:
        if (
            current
            and _overlap_owner(seg) == _overlap_owner(current[0])
            and seg["start"] - current[0]["start"] <= _COMPACT_MAX_RUN_SECONDS
        ):
            current.append(seg)
            continue
        _flush()
        current = [seg]
    _flush()
    return runs


def anchor_highlights(
    highlights: list[dict], segments: list[dict]
) -> tuple[list[dict], HighlightAnchoring]:
    """Re-attribute each quote to the utterance it was actually lifted from.

    ``extract_highlights`` proves a quote is *real* — its text appears verbatim
    in the transcript — but the ``speaker`` and ``timestamp_ref`` beside it stay
    LLM-asserted. So a quote could be genuine, verbatim, and captioned with the
    wrong player's name, then published to the whole group on the quote board.

    The quote text is the part already verified, so it is used as the key: find
    the segment whose text contains it and take the speaker and timestamp from
    *that*, discarding what the model claimed. Attribution comes from the track
    the audio came from, the same rule the rest of the pipeline follows (#342).

    ## The timestamp is the first word of the quote, when that was measured

    A segment is an utterance, not a sentence: "and then — hold on, I want to
    check something first — I cast fireball" is one segment, and captioning the
    fireball line with the segment's start sends a reader twenty seconds early.
    Since #352 the segments carry per-word timings, so the anchor is the start
    of the word the quote begins on.

    Only when that word was *measured*. An interpolated span is a guess at a
    position within a segment whose bounds were measured, so preferring it to
    the segment start would trade a real number for an invented one — see
    :func:`_word_anchor`. Everything without measured words therefore behaves
    exactly as it did before: the segment start, unchanged.

    A quote matching no single segment is looked for across consecutive
    segments **from one track**, because the transcript the model reads is
    compacted and a same-speaker run renders as one line (#341). One spanning
    two *speakers* is still dropped: there is no single person to credit, and
    publishing it under either name would be a misattribution by construction.

    *segments* is the merged segment list. When it is empty — a session recorded
    before rows existed, or any caller without them — the highlights are
    returned untouched rather than being dropped wholesale.

    Moments carry no attribution and pass through unchanged.
    """
    if not segments:
        return highlights, HighlightAnchoring()

    ordered = order_segments(segments)
    indexed = [
        (_normalize_for_match(str(seg.get("text") or "")), seg) for seg in ordered
    ]
    # Built once, and only consulted when a quote matches no single segment.
    runs = [
        (_normalize_for_match(str(run["text"])), run)
        for run in _same_track_runs(ordered)
    ]

    anchored: list[dict] = []
    total = speaker_fixed = stamp_fixed = ambiguous = dropped = 0

    for item in highlights:
        if item.get("kind") != "quote":
            anchored.append(item)
            continue

        total += 1
        needle = _normalize_for_match(str(item.get("text") or ""))
        matches = [seg for text, seg in indexed if needle and needle in text]

        if not matches:
            matches = [run for text, run in runs if needle and needle in text]
            if not matches:
                dropped += 1
                continue

        chosen = matches[0]
        if len(matches) > 1:
            ambiguous += 1
            # Several people said the same words. Nothing here is authoritative,
            # so prefer the one the model pointed at — it is at least evidence —
            # and fall back to the earliest, which `order_segments` makes stable.
            claimed = str(item.get("timestamp_ref") or "").strip().strip("[]")
            preferred = [
                seg for seg in matches if _format_timestamp(seg["start"]) == claimed
            ] or [seg for seg in matches if seg.get("speaker") == item.get("speaker")]
            if preferred:
                chosen = preferred[0]

        true_speaker = chosen.get("speaker") or None
        anchor = _word_anchor(chosen, needle)
        true_stamp = (
            f"[{_format_timestamp(chosen['start'] if anchor is None else anchor)}]"
        )
        if item.get("speaker") != true_speaker:
            speaker_fixed += 1
        if item.get("timestamp_ref") != true_stamp:
            stamp_fixed += 1

        anchored.append({**item, "speaker": true_speaker, "timestamp_ref": true_stamp})

    return anchored, HighlightAnchoring(
        total=total,
        speaker_corrected=speaker_fixed,
        timestamp_corrected=stamp_fixed,
        ambiguous=ambiguous,
        dropped=dropped,
    )
