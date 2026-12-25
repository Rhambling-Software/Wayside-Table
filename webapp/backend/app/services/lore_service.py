"""Campaign lore entry business logic."""

import logging
import re
import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.enqueue import enqueue, off_loop
from app.models.campaign import Campaign
from app.models.lore_entry import (
    ALIAS_KIND,
    FORMER_KIND,
    LoreEntry,
    LoreEntryAlias,
    LoreEntryOwner,
    LoreEntryOwnerRole,
    LoreSessionAppearance,
    LoreType,
)
from app.models.lore_entry_version import LoreEntryVersion
from app.models.session import Session
from app.models.transcript_segment import TranscriptSegment
from app.services import (
    audio_service,
    pronoun_context,
    search_rank,
    wiki_audience,
    wiki_feed,
    wiki_links,
    wiki_text,
)
from app.services.audience_service import Audience, Roster, Viewer

_MAX_CONTEXT_LORE_ENTRIES = 40
_MAX_CONTEXT_BODY_CHARS = 1200
_MAX_TRANSCRIPT_CHARS = 16000
_MAX_SESSION_LORE_PROPOSALS = 12
_MAX_SESSION_LORE_PROPOSALS_PER_TYPE = 6

# Multi-pass pipeline constants
# ~4000 tokens ≈ 16000 chars for most models; 200-char overlap keeps context
# across sentence boundaries at chunk edges.
_CHUNK_TARGET_CHARS = 16_000
_CHUNK_OVERLAP_CHARS = 200


def _truncate(value: str | None, limit: int) -> str:
    text = (value or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _normalise_key(value: str) -> str:
    return " ".join(value.lower().split())


def _normalise_entity_key(value: str) -> str:
    text = _normalise_key(value)
    text = re.sub(r"[^\w\s]", " ", text)
    text = re.sub(r"\b(a|an|the)\b", " ", text)
    return " ".join(text.split())


def _body_contains(existing_body: str | None, candidate_body: str | None) -> bool:
    existing = _normalise_key(existing_body or "")
    candidate = _normalise_key(candidate_body or "")
    return bool(
        existing and candidate and (candidate in existing or existing == candidate)
    )


def _merge_unique_body(existing_body: str, candidate_body: str) -> str:
    existing = (existing_body or "").strip()
    candidate = (candidate_body or "").strip()
    if not candidate or _body_contains(existing, candidate):
        return existing
    if not existing:
        return candidate
    return f"{existing}\n\n{candidate}"


def _coerce_uuid(value: str | None) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _entry_name_keys(entry: LoreEntry) -> set[str]:
    """A page's own names: its title and its aliases."""
    keys = {_normalise_entity_key(entry.title)}
    for alias in getattr(entry, "aliases", []) or []:
        keys.add(_normalise_entity_key(alias.alias))
    keys.discard("")
    return keys


def _entry_table_key(entry: LoreEntry) -> str | None:
    """The name the model is shown for an unidentified item (#993): the
    players' name for it, which is not among its title or aliases."""
    if not wiki_audience.is_unidentified(entry):
        return None
    return _normalise_entity_key(wiki_audience.table_title(entry)) or None


def _entry_entity_keys(entry: LoreEntry) -> set[str]:
    """Every name a proposal may call this page by: its own names, and for
    an unidentified item the table's name for it as well (#993)."""
    keys = _entry_name_keys(entry)
    table_key = _entry_table_key(entry)
    if table_key:
        keys.add(table_key)
    return keys


def title_to_write(target: LoreEntry, proposed_title: str | None) -> str:
    """The title an approved proposal writes to *target* (#993).

    A proposal about an unidentified item may be named by the players' name
    for it, which the model was shown; writing that would rename the page
    and lose its true title, so the page keeps its own."""
    proposed = (proposed_title or "").strip()
    if not proposed:
        return target.title
    if _entry_table_key(target) == _normalise_entity_key(proposed):
        return target.title
    return proposed


def _find_existing_lore_match(
    approved_entries: list[LoreEntry],
    entry_type: LoreType,
    title: str,
) -> LoreEntry | None:
    key = _normalise_entity_key(title)
    if not key:
        return None
    for entry in approved_entries:
        if entry.entry_type == entry_type and key in _entry_name_keys(entry):
            return entry
    # Only the players' name matched, which two items can share ("A dusty
    # potion"). Unlike a title, that is not a mistake, so nothing is guessed:
    # an ambiguous name is no match, and the proposal is offered as new (the
    # model can still name a page by its id).
    named = [
        entry
        for entry in approved_entries
        if entry.entry_type == entry_type and _entry_table_key(entry) == key
    ]
    return named[0] if len(named) == 1 else None


def _prepare_lore_proposals(
    items: list[dict],
    approved_entries: list[LoreEntry],
    session_id: uuid.UUID,
) -> tuple[list[dict], dict[str, int]]:
    """Validate, merge, and cap raw LLM lore proposals before persistence."""
    approved_by_id = {entry.id: entry for entry in approved_entries}
    prepared_by_key: dict[tuple, dict] = {}
    ordered_keys: list[tuple] = []
    per_type_counts: dict[str, int] = defaultdict(int)
    stats = {
        "skipped_existing": 0,
        "skipped_duplicate": 0,
        "skipped_over_limit": 0,
        "skipped_invalid": 0,
    }

    for item in items:
        if not isinstance(item, dict):
            stats["skipped_invalid"] += 1
            continue
        title = (item.get("title") or "").strip()
        body = (item.get("body") or "").strip()
        if not title or not body:
            stats["skipped_invalid"] += 1
            continue

        try:
            entry_type = _validate_lore_type(str(item.get("entry_type") or "concept"))
        except ValueError:
            entry_type = LoreType.concept

        target_id = _coerce_uuid(item.get("proposed_for_entry_id"))
        if target_id and target_id not in approved_by_id:
            target_id = None

        if target_id is None:
            matched_entry = _find_existing_lore_match(
                approved_entries, entry_type, title
            )
            if matched_entry is not None:
                target_id = matched_entry.id

        if target_id:
            target = approved_by_id[target_id]
            if _body_contains(target.body, body):
                stats["skipped_existing"] += 1
                continue
            entry_type = target.entry_type
            title = target.title
            dedupe_key = ("target", target_id)
        else:
            dedupe_key = ("new", entry_type.value, _normalise_entity_key(title))
            if not dedupe_key[2]:
                stats["skipped_invalid"] += 1
                continue

        existing = prepared_by_key.get(dedupe_key)
        if existing is not None:
            merged_body = _merge_unique_body(existing["body"], body)
            if merged_body == existing["body"]:
                stats["skipped_duplicate"] += 1
            else:
                existing["body"] = merged_body
            continue

        if (
            len(ordered_keys) >= _MAX_SESSION_LORE_PROPOSALS
            or per_type_counts[entry_type.value] >= _MAX_SESSION_LORE_PROPOSALS_PER_TYPE
        ):
            stats["skipped_over_limit"] += 1
            continue

        prepared_by_key[dedupe_key] = {
            "entry_type": entry_type.value,
            "title": title,
            "body": body,
            "linked_session_id": session_id,
            "proposed_for_entry_id": target_id,
        }
        ordered_keys.append(dedupe_key)
        per_type_counts[entry_type.value] += 1

    return [prepared_by_key[key] for key in ordered_keys], stats


def visible_timeline_events(entry: LoreEntry, viewer: Viewer) -> list[dict]:
    """The timeline events on *entry* that this reader is allowed to see.

    For the campaign timeline (#729), which merges these events with sessions
    and milestones on a page every member of the campaign reads. The page's
    own audience comes first — a page the reader can't see contributes
    nothing — then each event's (``wiki_audience.item_audience``), the same
    rule the article uses.

    Requires ``entry.owners`` and ``entry.audience_people`` to be loaded.
    """
    if not wiki_audience.can_see_page(viewer, entry):
        return []
    return wiki_audience.visible_items(viewer, entry.timeline_events, entry)


#: Which chapter of the wiki each entry type sorts into. The grouping the wiki
#: is drawn with (lane 6b, ``TYPE_GROUP``); it lives here because it is a fact
#: about the type, and the campaign timeline needs it to say "From her page,
#: People" without a second, drifting copy.
WIKI_CHAPTERS: dict[LoreType, str] = {
    LoreType.player_character: "People",
    LoreType.npc: "People",
    LoreType.deity: "People",
    LoreType.settlement: "Places",
    LoreType.country: "Places",
    LoreType.geography: "Places",
    LoreType.organization: "Groups",
    LoreType.business: "Groups",
    LoreType.artifact: "Things",
    LoreType.historical_event: "Events",
    LoreType.creature: "Lore",
    LoreType.concept: "Lore",
    LoreType.document: "Lore",
}


def chapter_for(entry_type: LoreType) -> str:
    """The wiki chapter *entry_type* belongs to.

    Falls back to ``Lore``, the catch-all chapter, so a type added to
    :class:`LoreType` without a chapter is filed rather than dropped.
    """
    return WIKI_CHAPTERS.get(entry_type, "Lore")


def _visible_structured_text(entry: LoreEntry, viewer: Viewer) -> str:
    parts: list[str] = []
    for item in wiki_audience.visible_items(viewer, entry.sidebar_fields, entry):
        parts.extend(str(item.get(key) or "") for key in ("label", "value"))
    for item in wiki_audience.visible_items(viewer, entry.timeline_events, entry):
        parts.extend(str(item.get(key) or "") for key in ("title", "details"))
    return " ".join(parts)


def chunk_text(
    text: str,
    target_chars: int = _CHUNK_TARGET_CHARS,
    overlap_chars: int = _CHUNK_OVERLAP_CHARS,
) -> list[str]:
    """Split *text* into overlapping chunks of approximately *target_chars*.

    Splits preferentially at paragraph boundaries (double newline), then
    sentence boundaries (period/question/exclamation followed by whitespace),
    then hard-cuts at *target_chars* if no boundary is found.  Each chunk
    after the first starts *overlap_chars* before the previous chunk's end so
    entities mentioned at chunk edges are not missed.

    Returns a list of non-empty strings.  A text shorter than *target_chars*
    is returned as a single-element list.
    """
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= target_chars:
        return [text]

    chunks: list[str] = []
    pos = 0
    while pos < len(text):
        end = min(pos + target_chars, len(text))
        if end == len(text):
            chunks.append(text[pos:].strip())
            break
        # Try paragraph boundary first (look back up to 20% of target).
        search_start = max(pos, end - target_chars // 5)
        para_cut = text.rfind("\n\n", search_start, end)
        if para_cut != -1:
            cut = para_cut + 2
        else:
            # Try sentence boundary.
            sent_cut = -1
            for punct in (".\n", ".\t", ". ", "? ", "! ", "?\n", "!\n"):
                idx = text.rfind(punct, search_start, end)
                if idx != -1 and idx > sent_cut:
                    sent_cut = idx + len(punct)
            cut = sent_cut if sent_cut != -1 else end

        chunk = text[pos:cut].strip()
        if chunk:
            chunks.append(chunk)
        # Next chunk starts with overlap so boundary entities aren't lost.
        pos = max(pos + 1, cut - overlap_chars)

    return [c for c in chunks if c]


# ── Segment-aware chunking (#335) ─────────────────────────────────────────
# chunk_text above hard-cuts by character count with a boundary preference —
# it has no idea where one person's utterance ends and another's begins, so a
# cut can open a chunk on half a sentence with no speaker attached, or close
# one mid-statement so the extractor sees a claim nobody actually made.
# TranscriptSegment rows (#335) carry that boundary; chunk_segments and
# sample_evenly_over_segments pack whole rows instead of characters, so a
# chunk or sample edge only ever falls between two utterances, never inside
# one.
#
# Rows are deliberately not backfilled for sessions recorded before #335 —
# the migration left history untouched rather than fabricate structure a
# regex re-parse could not reliably assert. chunk_transcript_for_extraction
# and generate_session_lore_proposals's own single-pass sampling are the
# entry points a caller should use: both pack rows when they exist and fall
# back to a character-based equivalent for sessions that will never have any.

# A chunk built from overlapping segments repeats this many whole segments
# from the tail of the previous chunk at the head of the next one. chunk_text
# does the equivalent with `overlap_chars` (a couple hundred characters) so an
# entity named right at a chunk edge is not stranded with no context on
# either side; chunk_segments lost that property outright when it replaced
# chunk_text for sessions with rows, since it had no character offset to
# repeat a slice of. 2 whole segments is usually enough to carry one short
# exchange (a question and its answer) across the join intact, without
# doubling the chunk count the way repeating whole *chunks* worth of segments
# would.
_CHUNK_OVERLAP_SEGMENTS = 2


def _format_segment_timestamp(seconds: float) -> str:
    total = int(seconds or 0)
    h, remainder = divmod(total, 3600)
    m, s = divmod(remainder, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _render_segment_line(
    segment: TranscriptSegment, end_seconds: float | None = None
) -> str:
    """Render one segment as a transcript line, in the stored transcript's own format.

    Delegates to ``audio_service.render_transcript_line`` instead of keeping a
    second definition of the ``[HH:MM:SS] speaker: text`` shape here: the two
    used to disagree on the one case that matters, a line that overlapped a
    different track's speech. The stored transcript renders that as
    ``[start-end]`` rather than ``[start]`` (#345); this function used to
    always emit a single stamp, so a chunk's text differed from the
    transcript a GM was actually looking at for exactly the lines most likely
    to matter (simultaneous speech). *end_seconds*, when given, is that
    range's close — callers pass it only for a segment
    :func:`render_segment_lines` has determined overlaps a different track.
    """
    return audio_service.render_transcript_line(
        segment.start_seconds, segment.speaker_label, segment.text, end=end_seconds
    )


def render_segment_lines(segments: Sequence[TranscriptSegment]) -> list[str]:
    """Render *segments*, in ``seq`` order, exactly as the stored transcript would.

    Shared by every segment-aware sampler/chunker below so their output always
    matches ``audio_service.render_transcript_from_rows`` byte-for-byte for the
    same rows — including the ``[start-end]`` form on a line that overlapped a
    different track's speech (#345), decided by the same
    ``audio_service.mark_overlapping`` rule that decides it for the persisted
    transcript.
    """
    ordered = sorted(segments, key=lambda s: s.seq)
    overlapping = audio_service.mark_overlapping(
        [
            {
                "start": s.start_seconds,
                "end": s.end_seconds,
                "track_owner_id": s.track_owner_id,
                "speaker": s.speaker_label,
            }
            for s in ordered
        ]
    )
    return [
        _render_segment_line(
            segment, end_seconds=segment.end_seconds if i in overlapping else None
        )
        for i, segment in enumerate(ordered)
    ]


def chunk_segments(
    segments: Sequence[TranscriptSegment],
    target_chars: int = _CHUNK_TARGET_CHARS,
    overlap_segments: int = _CHUNK_OVERLAP_SEGMENTS,
) -> list[str]:
    """Pack whole ``TranscriptSegment`` rows into chunks of about *target_chars*.

    Rows are rendered one per line (see :func:`render_segment_lines`) in
    ``seq`` order and packed greedily: a chunk is closed and a new one
    started the moment adding the next line would push it over *target_chars*.
    A chunk's text is therefore always a run of *whole* lines — a segment is
    either entirely in a chunk or entirely in the next one, never split
    across the join.

    Every chunk after the first opens with the last *overlap_segments* whole
    lines of the chunk before it, repeated verbatim (see the module comment
    above ``_CHUNK_OVERLAP_SEGMENTS``) — so a segment can legitimately appear
    at the tail of one chunk and again at the head of the next. Pass
    ``overlap_segments=0`` to get the plain, non-overlapping packing. The
    overlap is dropped (not padded, not partially included) whenever
    including it would push a chunk past *target_chars* — carrying it forward
    is a nice-to-have; staying within budget is not negotiable, and an
    already oversized chunk (see below) gains nothing from repeating any of
    itself.

    A segment longer than *target_chars* on its own is still emitted as a
    (oversized) chunk by itself, unconditionally, rather than being dropped
    or endlessly retried — hard-cutting it would put us right back to the
    mid-utterance splits this function exists to avoid.

    Returns an empty list for an empty *segments*.
    """
    ordered = sorted(segments, key=lambda s: s.seq)
    if not ordered:
        return []
    lines = render_segment_lines(ordered)

    chunks: list[list[str]] = []
    prev_tail: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        current = list(prev_tail)
        current_len = sum(len(s) for s in current) + max(len(current) - 1, 0)
        added_new = False
        while i < n:
            line = lines[i]
            added_len = len(line) if not current else len(line) + 1
            if current and current_len + added_len > target_chars:
                break
            current.append(line)
            current_len += added_len
            i += 1
            added_new = True
        if not added_new:
            # Either the carried-over overlap alone already fills the budget,
            # or this is a single line at the very start of the transcript
            # that is, on its own, oversized. Force it in unconditionally so
            # a line is never silently dropped and the loop always makes
            # forward progress.
            line = lines[i]
            current.append(line)
            current_len += len(line) if len(current) == 1 else len(line) + 1
            i += 1
        chunks.append(current)
        prev_tail = (
            current[-overlap_segments:]
            if overlap_segments > 0 and current_len <= target_chars
            else []
        )
    return ["\n".join(c) for c in chunks]


def _take_whole_lines_by_budget(lines: Sequence[str], budget: int) -> list[str]:
    """Whole lines from the front of *lines* that fit within *budget* chars.

    Always keeps at least the first line, even when it alone exceeds
    *budget* — the same "never cut, never drop" rule :func:`chunk_segments`
    applies to an oversized segment.
    """
    if not lines:
        return []
    kept: list[str] = [lines[0]]
    total = len(lines[0])
    for line in lines[1:]:
        added = len(line) + 1
        if total + added > budget:
            break
        kept.append(line)
        total += added
    return kept


def sample_evenly_over_segments(
    segments: Sequence[TranscriptSegment],
    limit: int,
    blocks: int = 8,
) -> str:
    """Line-granular analogue of ``llm_service.sample_evenly`` for segment rows.

    The single-pass lore pipeline used to run ``sample_evenly`` directly on
    the raw transcript *characters* — the right shape (spread across the
    whole session, not just its first N minutes, per #340) applied to the
    wrong unit, so a sample boundary could open or close mid-utterance
    exactly like the character-based ``chunk_text`` did before #335 gave
    chunking a segment-aware alternative. This is the same idea, over whole
    rendered segment lines (see :func:`render_segment_lines`) instead of
    characters, so a sample boundary only ever falls between two utterances.

    Splits the segments into *blocks* equal spans (by position, mirroring
    ``sample_evenly``) and keeps as many whole lines from each span as fit in
    its share of *limit* — from the span's start, except the last span, which
    is kept from its end, so the very end of the session is not the part
    silently dropped. A single line that alone exceeds a span's whole share
    is still kept in full rather than cut or dropped, same as
    :func:`chunk_segments`'s handling of an oversized segment.

    Falls back to keeping whole lines from both ends of the session — a
    line-granular analogue of ``llm_service.truncate_keeping_ends`` — when
    there are too few segments to divide into *blocks* meaningfully.

    Returns the whole rendered transcript, unsampled, when it already fits
    within *limit*. Returns ``""`` for empty *segments*.
    """
    ordered = sorted(segments, key=lambda s: s.seq)
    if not ordered:
        return ""
    lines = render_segment_lines(ordered)
    full_text = "\n".join(lines)
    if len(full_text) <= limit:
        return full_text

    marker = "\n  […]\n"
    gaps = len(marker) * (blocks - 1)
    per_block = (limit - gaps) // blocks

    if len(lines) <= blocks or per_block < 1:
        budget = max(limit - len(marker), 1)
        head_budget = max(budget // 3, 1)
        tail_budget = max(budget - head_budget, 1)
        head_lines = _take_whole_lines_by_budget(lines, head_budget)
        tail_source = list(reversed(lines[len(head_lines) :]))
        tail_lines = list(
            reversed(_take_whole_lines_by_budget(tail_source, tail_budget))
        )
        if not tail_lines:
            return "\n".join(head_lines)
        return "\n".join(head_lines) + marker + "\n".join(tail_lines)

    step = len(lines) / blocks
    kept_blocks: list[str] = []
    for i in range(blocks):
        block_lines = lines[int(i * step) : int((i + 1) * step)]
        if not block_lines:
            continue
        if i == blocks - 1:
            # The last span contributes its close instead of its opening, so
            # the very end of the session is not what silently falls off —
            # same reasoning as sample_evenly's own last block.
            kept = list(
                reversed(
                    _take_whole_lines_by_budget(list(reversed(block_lines)), per_block)
                )
            )
        else:
            kept = _take_whole_lines_by_budget(block_lines, per_block)
        if kept:
            kept_blocks.append("\n".join(kept))
    return marker.join(kept_blocks)


def chunk_transcript_for_extraction(
    summary: str | None,
    transcript: str | None,
    segments: Sequence[TranscriptSegment] | None,
    target_chars: int = _CHUNK_TARGET_CHARS,
    overlap_chars: int = _CHUNK_OVERLAP_CHARS,
    overlap_segments: int = _CHUNK_OVERLAP_SEGMENTS,
) -> list[str]:
    """Chunk a session's material for the multi-pass lore extractor.

    Prefers packing whole *segments* (see :func:`chunk_segments`) so no chunk
    opens or closes mid-utterance. *summary*, when present, becomes its own
    leading chunk rather than being merged into a segment-packed chunk — it
    has no segment boundaries of its own, so it is kept out of the packing
    logic that exists to respect them.

    Falls back to the character-based :func:`chunk_text` over
    ``summary + transcript`` when *segments* is empty or ``None`` — the case
    for every session recorded before #335, whose rows were deliberately not
    backfilled. Without this fallback, switching a caller over to this
    function would silently stop producing lore for every session that
    predates it.
    """
    prefix = (summary or "").strip()
    if segments:
        segment_chunks = chunk_segments(
            segments, target_chars=target_chars, overlap_segments=overlap_segments
        )
        if prefix:
            return [prefix, *segment_chunks]
        return segment_chunks

    source = f"{prefix}\n\n" if prefix else ""
    source += (transcript or "").strip()
    return chunk_text(source, target_chars, overlap_chars)


def _validate_lore_type(value: str) -> LoreType:
    try:
        return LoreType(value)
    except ValueError as exc:
        raise ValueError(
            f"Invalid entry_type '{value}'. Must be one of: {[t.value for t in LoreType]}"
        ) from exc


async def list_lore_entries(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    search: str | None = None,
    entry_type: str | None = None,
    viewer: Viewer | None = None,
    roster: Roster | None = None,
) -> list[LoreEntry]:
    """Return approved (non-proposed) lore entries for a campaign, ordered by type then title.

    With *viewer*, only the pages they may see (one query: the page's
    audience is in the WHERE), and *search* matches only what they can read
    of each — the text rendered for them (*roster* resolves its blocks), the
    facts and timeline rows they can see, and the aliases. Without a viewer
    (the GM's own tools and the server's tasks) every page is returned and
    *search* reads it as a GM would.

    A *search* is answered best name match first (``search_rank``, #1020):
    the page the query names, then the ones whose name or alias starts with
    it, then the ones that only mention it, each of those in the browsing
    order. Case and accents don't count, in the match or the order.

    Optional *entry_type* filters to a single LoreType value.
    """
    from sqlalchemy.orm import selectinload

    q = (
        select(LoreEntry)
        .options(
            selectinload(LoreEntry.session_appearances),
            selectinload(LoreEntry.owners),
            selectinload(LoreEntry.aliases),
            selectinload(LoreEntry.audience_people),
        )
        .where(
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.proposed_by_bot == False,  # noqa: E712
            # Trashed entries are invisible everywhere but the trash (#408).
            LoreEntry.deleted_at.is_(None),
        )
    )
    if viewer is not None:
        q = q.where(wiki_audience.sql_page_visible(viewer))
    if entry_type:
        try:
            q = q.where(LoreEntry.entry_type == LoreType(entry_type))
        except ValueError:
            pass
    reader = viewer or wiki_text.GM_VIEWER
    # By the title as the reader knows it (#877): sorted by its true name, an
    # unidentified item's place in a player's list would say where that name
    # falls in the alphabet.
    q = q.order_by(
        LoreEntry.entry_type, wiki_audience.sql_title_for(reader), LoreEntry.id
    )
    result = await db.execute(q)
    entries = list(result.scalars().all())
    if not search:
        return entries

    needle = search_rank.fold(search)
    if not needle:
        return entries
    # What each page is called to this reader, kept for the ranking below.
    named: dict[uuid.UUID, tuple[str, list[str]]] = {}
    filtered: list[LoreEntry] = []
    for entry in entries:
        # An unidentified item is found by what the party calls it (IS-122):
        # never by its true name, nor by its aliases, which would give it away.
        title = wiki_audience.title_for(entry, reader)
        aliases = (
            []
            if title != entry.title
            else [
                alias.alias
                for alias in getattr(entry, "aliases", [])
                # A former name is found only by who may read it (#1377).
                if wiki_audience.alias_visible(reader, alias, entry)
            ]
        )
        haystack_parts = [
            title,
            wiki_text.strip_markers(wiki_audience.render(entry, reader, roster)),
            _visible_structured_text(entry, reader),
            " ".join(aliases),
        ]
        haystack = search_rank.fold(" ".join(part or "" for part in haystack_parts))
        if needle in haystack:
            filtered.append(entry)
            named[entry.id] = (title, aliases)
    # The page named by the query first, then the ones that only mention it
    # (#1020), each tier in the browsing order above. Ranked on the names
    # this reader was matched on, so the order says nothing the list doesn't,
    # and before any caller pages or caps the list.
    return search_rank.rank(
        filtered,
        search,
        name=lambda entry: named[entry.id][0],
        aliases=lambda entry: named[entry.id][1],
    )


async def list_bot_proposals(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    limit: int | None = None,
    offset: int = 0,
) -> list[LoreEntry]:
    """Return pending bot-proposed lore entries for a campaign (GM view only).

    When *limit* is given the query is paginated; ``LoreEntry.id`` is a stable
    tiebreaker so pages never overlap or shuffle.
    """
    from sqlalchemy.orm import selectinload

    query = (
        select(LoreEntry)
        .options(
            selectinload(LoreEntry.session_appearances),
            selectinload(LoreEntry.owners),
            selectinload(LoreEntry.aliases),
            selectinload(LoreEntry.audience_people),
        )
        .where(
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.proposed_by_bot == True,  # noqa: E712
            LoreEntry.deleted_at.is_(None),
        )
        .order_by(LoreEntry.bot_proposed_at, LoreEntry.title, LoreEntry.id)
    )
    if limit is not None:
        query = query.limit(limit).offset(offset)
    result = await db.execute(query)
    return list(result.scalars().all())


async def count_bot_proposals(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    """Return the total number of pending bot-proposed lore entries.

    Filtered exactly like ``list_bot_proposals`` above, trashed entries
    included (#524). This is the ``X-Total-Count`` the proposals page pages on,
    so a count that does not match the listing is not merely a cosmetic
    disagreement with the dashboard's "Needs you" figure — it promises a page
    of proposals that comes back empty, and the gap grows with every proposal
    a GM deletes.
    """
    from sqlalchemy import func

    return int(
        await db.scalar(
            select(func.count())
            .select_from(LoreEntry)
            .where(
                LoreEntry.campaign_id == campaign_id,
                LoreEntry.proposed_by_bot == True,  # noqa: E712
                LoreEntry.deleted_at.is_(None),
            )
        )
        or 0
    )


# How long to coalesce relationship-proposal runs after an approval (#286).
# A GM approving a batch of proposals clicks through them one at a time; without
# this, each click would fire its own LLM pass over a nearly-identical entry set.
_RELATIONSHIP_DEBOUNCE_SECONDS = 120


async def collect_relationship_focus(campaign_id: uuid.UUID) -> set[uuid.UUID]:
    """Take the entries approved during the current debounce window (#289).

    The pass reasons over every approved entry in the campaign, which on a
    mature wiki is a lot of entries and no reason to prefer any pair over
    another. It used to get that steer from the triggering session — entries
    were flagged ``[appeared this session]`` and the prompt said to prioritise
    pairs involving them.

    Campaign scoping removed the single triggering session, and with it that
    steer. But approval is the trigger, so the entries approved during the
    window are a better focus than the old one ever was: they are precisely the
    material that is new, whether it came from a session or a GM typing an NPC
    in by hand — which was the case the old flag could not serve at all.

    Read-and-clear, so a later window starts empty. Returns an empty set when
    Redis is unavailable; the caller then runs unfocused rather than not at all.
    """
    import logging

    try:
        from app import redis_pool

        key = f"lore_rel_focus:{campaign_id}"
        async with redis_pool.adhoc_client() as r:
            members = await r.smembers(key)
            await r.delete(key)
        return {uuid.UUID(m) for m in members}
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "could not read the relationship focus set for campaign %s: %s",
            campaign_id,
            exc,
        )
        return set()


async def schedule_relationship_proposals(
    campaign_id: uuid.UUID, entry_id: uuid.UUID | None = None
) -> None:
    """Schedule a debounced relationship-proposal pass for a campaign.

    Relationship proposals used to fire when the lore *pipeline* finished — but
    the task only considers entries with ``proposed_by_bot == False``, and
    everything the pipeline had just produced was still an unapproved proposal.
    It therefore ran at the exact moment new material appeared and structurally
    could not see any of it (#286). Approval is the correct trigger: that is
    when an entry becomes one of the entries this task reasons about.

    Debounced through a Redis marker so a GM approving eight proposals in a row
    causes one pass over the final set, not eight over successive prefixes. The
    first approval schedules the run; later ones inside the window are no-ops
    and are picked up by the already-scheduled pass.

    Keyed on campaign, not session (#289) — the work itself is campaign-scoped
    (every approved entry in the campaign, not just ones tied to one session),
    and a plain entry an admin writes by hand has no session at all. Keying on
    session also meant two sessions in the same campaign approving concurrently
    scheduled two passes over the same, largely overlapping entry set instead
    of coalescing into one.

    Never raises — a relationship suggestion is a nice-to-have and must not fail
    the approval that triggered it.
    """
    import logging

    try:
        from app import redis_pool
        from app.tasks.reminder_tasks import propose_lore_relationships

        key = f"lore_rel_pending:{campaign_id}"
        focus_key = f"lore_rel_focus:{campaign_id}"
        async with redis_pool.adhoc_client() as r:
            # Record what was approved before deciding whether to schedule, so
            # the approvals that arrive *inside* an open window still steer the
            # pass they are folded into rather than being invisible to it.
            if entry_id is not None:
                await r.sadd(focus_key, str(entry_id))
                await r.expire(focus_key, _RELATIONSHIP_DEBOUNCE_SECONDS * 4)
            first = await r.set(key, "1", nx=True, ex=_RELATIONSHIP_DEBOUNCE_SECONDS)
        if not first:
            return  # a pass is already scheduled and will see this approval too
        await off_loop(
            propose_lore_relationships.apply_async,
            args=[str(campaign_id)],
            countdown=_RELATIONSHIP_DEBOUNCE_SECONDS,
        )
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "could not schedule relationship proposals for campaign %s: %s",
            campaign_id,
            exc,
        )


async def enqueue_lore_entry_summary(entry: LoreEntry) -> None:
    """Queue the one-line summary for an entry whose body has just become canon.

    ``generate_lore_entry_summary`` used to have exactly one caller — the manual
    regenerate-summary endpoint — despite its docstring claiming it also fired on
    entry creation (#285). Everything created automatically therefore had
    ``summary = NULL`` permanently, and since bot proposals are how the wiki
    mostly gets populated after a session, that was most of the wiki.

    Deliberately *not* fired when a bot proposal is first written: a proposal may
    never be approved, and summarising rejected proposals burns tokens for
    content that never becomes canon. The trigger is the moment an entry becomes
    real — created directly, approved, or its body edited.

    Fire-and-forget: a broker failure must not fail the write that just
    succeeded. The task itself no-ops when no LLM is configured.
    """
    import logging

    # The summary is written from the table's view (lane 8): a page whose
    # text is all GM blocks has nothing to summarise.
    if entry is None or not wiki_text.table_view(entry.body).strip():
        return
    if getattr(entry, "proposed_by_bot", False):
        return
    try:
        from app.tasks.reminder_tasks import generate_lore_entry_summary

        await enqueue(generate_lore_entry_summary, str(entry.id))
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "could not enqueue lore entry summary for %s: %s", entry.id, exc
        )


async def create_lore_entry_draft(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    creator_id: uuid.UUID,
    entry_type: LoreType,
    title: str,
    body: str,
    linked_session_id: uuid.UUID | None,
    gm_notes: str | None = None,
    pronouns: str | None = None,
    player_private_notes: str | None = None,
    sidebar_fields: list[dict] | None = None,
    timeline_events: list[dict] | None = None,
    stats: dict | None = None,
    audience: Audience | None = None,
    image_caption: str | None = None,
    image_map_id: uuid.UUID | None = None,
    facts_dismissed: list[str] | None = None,
    entry_id: uuid.UUID | None = None,
    relink: bool = True,
) -> LoreEntry:
    """A new page, **not committed**: everything :func:`create_lore_entry`
    does except the commit, the reload and the summary (#1328, a bundle's
    pages are one transaction). *entry_id* lets the caller choose the id, so a
    fact on another page of the same bundle can name it before it exists;
    *relink* is turned off for all but the last page of a bundle.
    """
    if (gm_notes or "").strip() or (player_private_notes or "").strip():
        body = wiki_text.compose_legacy(gm_notes, body)
        if (player_private_notes or "").strip():
            body = wiki_text.compose_legacy(None, body, player_private_notes, ":::gm")
    entry = LoreEntry(
        id=entry_id or uuid.uuid4(),
        campaign_id=campaign_id,
        created_by=creator_id,
        entry_type=entry_type,
        title=title,
        # No NUL characters, which the database refuses (#1651).
        body=body.replace("\0", ""),
        linked_session_id=linked_session_id,
        pronouns=pronouns,
        sidebar_fields=sidebar_fields or [],
        timeline_events=timeline_events or [],
        stats=stats,
        image_caption=image_caption,
        image_map_id=image_map_id,
        facts_dismissed=facts_dismissed or [],
    )
    db.add(entry)
    await db.flush()
    if audience is not None and audience.kind != wiki_audience.TABLE.kind:
        await wiki_audience.set_page_audience(db, entry, audience)
    # Its links are records from the first save, and a link anyone wrote to
    # this name before the page existed now finds it (lane 8 PR 2a).
    await wiki_links.index_page(db, entry, fresh=True)
    if relink:
        await wiki_links.relink(db, campaign_id)
    await wiki_feed.record_event(db, entry, "created", actor_id=creator_id)
    return entry


async def create_lore_entry(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    creator_id: uuid.UUID,
    entry_type: LoreType,
    title: str,
    body: str,
    linked_session_id: uuid.UUID | None,
    gm_notes: str | None = None,
    pronouns: str | None = None,
    player_private_notes: str | None = None,
    sidebar_fields: list[dict] | None = None,
    timeline_events: list[dict] | None = None,
    stats: dict | None = None,
    audience: Audience | None = None,
    image_caption: str | None = None,
    image_map_id: uuid.UUID | None = None,
    facts_dismissed: list[str] | None = None,
) -> LoreEntry:
    """A new page. *audience* defaults to everyone at the table (D166: a
    page written by hand, or from a session's suggestions); the caller
    decides otherwise (a page saved from a Prep tool starts at GMs only).

    *gm_notes* and *player_private_notes* are the old page's boxes: they go
    into the text as blocks (a new page has no owners yet, so private notes
    start as the GMs' own, like the old box before anyone owned the page).
    """
    from sqlalchemy.orm import selectinload

    entry = await create_lore_entry_draft(
        db,
        campaign_id=campaign_id,
        creator_id=creator_id,
        entry_type=entry_type,
        title=title,
        body=body,
        linked_session_id=linked_session_id,
        gm_notes=gm_notes,
        pronouns=pronouns,
        player_private_notes=player_private_notes,
        sidebar_fields=sidebar_fields,
        timeline_events=timeline_events,
        stats=stats,
        audience=audience,
        image_caption=image_caption,
        image_map_id=image_map_id,
        facts_dismissed=facts_dismissed,
    )
    await db.commit()
    await db.refresh(entry)
    await db.execute(
        select(LoreEntry)
        .options(
            selectinload(LoreEntry.session_appearances),
            selectinload(LoreEntry.owners),
            selectinload(LoreEntry.aliases),
            selectinload(LoreEntry.audience_people),
        )
        .where(LoreEntry.id == entry.id)
    )
    await enqueue_lore_entry_summary(entry)
    return entry


async def get_lore_entry(
    db: AsyncSession,
    entry_id: uuid.UUID,
    campaign_id: uuid.UUID,
    *,
    include_deleted: bool = False,
    fresh: bool = False,
    for_update: bool = False,
) -> LoreEntry | None:
    """Fetch a single lore entry with session appearances eagerly loaded.

    Trashed entries are excluded unless *include_deleted* is set (#408). This
    is the getter almost every endpoint funnels through, so the default is what
    decides whether a deleted entry is reachable at all — the opt-in exists for
    the two callers that legitimately need one: restoring it, and purging it.

    With *for_update* the page is locked and read as it is now, for a caller
    that writes back what it reads (#1648).
    """
    from sqlalchemy.orm import selectinload

    query = (
        select(LoreEntry)
        .options(
            selectinload(LoreEntry.session_appearances),
            selectinload(LoreEntry.owners),
            selectinload(LoreEntry.aliases),
            selectinload(LoreEntry.audience_people),
        )
        .where(LoreEntry.id == entry_id, LoreEntry.campaign_id == campaign_id)
    )
    if not include_deleted:
        query = query.where(LoreEntry.deleted_at.is_(None))
    if for_update:
        query = query.with_for_update(of=LoreEntry)
    if fresh or for_update:
        # Past whatever this session already holds (a save that lost a race).
        query = query.execution_options(populate_existing=True)
    return await db.scalar(query)


async def list_session_appearances(
    db: AsyncSession, entry_id: uuid.UUID
) -> list[uuid.UUID]:
    """Return session IDs for a lore entry's appearances."""
    result = await db.execute(
        select(LoreSessionAppearance.session_id).where(
            LoreSessionAppearance.lore_entry_id == entry_id
        )
    )
    return list(result.scalars().all())


async def set_session_appearances(
    db: AsyncSession, entry_id: uuid.UUID, session_ids: list[uuid.UUID]
) -> None:
    """Replace all session appearances for a lore entry."""
    await db.execute(
        delete(LoreSessionAppearance).where(
            LoreSessionAppearance.lore_entry_id == entry_id
        )
    )
    for sid in session_ids:
        db.add(LoreSessionAppearance(lore_entry_id=entry_id, session_id=sid))
    await db.commit()


async def add_session_appearance(
    db: AsyncSession, entry_id: uuid.UUID, session_id: uuid.UUID
) -> None:
    """Add a single session appearance (idempotent)."""
    existing = await db.scalar(
        select(LoreSessionAppearance).where(
            LoreSessionAppearance.lore_entry_id == entry_id,
            LoreSessionAppearance.session_id == session_id,
        )
    )
    if existing is None:
        db.add(LoreSessionAppearance(lore_entry_id=entry_id, session_id=session_id))
        await db.commit()


async def remove_session_appearance(
    db: AsyncSession, entry_id: uuid.UUID, session_id: uuid.UUID
) -> None:
    """Remove a single session appearance."""
    await db.execute(
        delete(LoreSessionAppearance).where(
            LoreSessionAppearance.lore_entry_id == entry_id,
            LoreSessionAppearance.session_id == session_id,
        )
    )
    await db.commit()


async def create_bot_lore_proposals(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    session_id: uuid.UUID,
    proposals: list[dict],
) -> list[LoreEntry]:
    """Create lore entries proposed by the bot (pending GM approval)."""
    now = datetime.now(timezone.utc)
    await db.execute(
        delete(LoreEntry).where(
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.linked_session_id == session_id,
            LoreEntry.proposed_by_bot == True,  # noqa: E712
            # One the GM discarded keeps its time in the trash (#1599).
            LoreEntry.deleted_at.is_(None),
        )
    )
    entries = []
    for p in proposals[:_MAX_SESSION_LORE_PROPOSALS]:
        entry = LoreEntry(
            campaign_id=campaign_id,
            entry_type=LoreType(p["entry_type"]),
            title=p["title"],
            body=p["body"],
            linked_session_id=p.get("linked_session_id") or session_id,
            proposed_for_entry_id=p.get("proposed_for_entry_id"),
            proposed_by_bot=True,
            bot_proposed_at=now,
        )
        db.add(entry)
        entries.append(entry)
    await db.commit()
    for e in entries:
        await db.refresh(e)

    # One row per batch, not per proposal (#655). Twelve suggestions from one
    # session are one thing to go and do, and the sentence counts them —
    # ``render`` recounts the still-pending ones at read time, so a GM who has
    # approved half sees the half that is left rather than the number that
    # arrived. The subject is the session for that reason: it is what the
    # count is *of*, and it is what the delete above is scoped by.
    #
    # Both paths into proposals come through here (the bot's own upload and
    # ``generate_session_lore_proposals``), so this is the single hook.
    if entries:
        from app.models.notification import NotificationKind
        from app.services import notification_service

        await notification_service.notify_campaign(
            db,
            kind=NotificationKind.wiki_suggestions,
            campaign_id=campaign_id,
            subject_type="session",
            subject_id=session_id,
            gm_only=True,
        )
        await db.commit()
    return entries


async def clear_pending_bot_proposals(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    session_id: uuid.UUID,
) -> int:
    """Delete a session's still-pending bot lore proposals (#610).

    Scoped exactly like ``create_bot_lore_proposals``' own delete above:
    ``proposed_by_bot`` and ``linked_session_id`` together are what
    distinguish "the bot suggested this and nobody has acted on it yet" from
    an entry the GM already approved. Approval flips ``proposed_by_bot`` to
    False (see ``approve_lore_proposal`` below), so an approved entry can
    never match this filter and is never touched here, whatever else happens
    to the session's lore generation state.

    Called when a GM edits a session's summary after wiki suggestions were
    already generated from the old one — the proposals reflect content that
    no longer exists, and leaving them would let the GM approve a suggestion
    for a scene that got rewritten out. Returns the number of rows removed,
    so the caller has something more useful to log than "done".
    """
    result = await db.execute(
        delete(LoreEntry).where(
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.linked_session_id == session_id,
            LoreEntry.proposed_by_bot == True,  # noqa: E712
            # One the GM discarded keeps its time in the trash (#1599).
            LoreEntry.deleted_at.is_(None),
        )
    )
    await db.commit()
    return result.rowcount or 0


class PageChangedError(Exception):
    """The page was edited while the model was merging a suggestion into it.
    The message is for the GM."""

    def __init__(self) -> None:
        super().__init__(
            "Someone changed this page while the suggestion was being merged into "
            "it. Approve the suggestion again."
        )


class PageInTrashError(ValueError):
    """The page a suggestion is for is in the trash (#1599)."""

    def __init__(self) -> None:
        super().__init__(
            "The page this suggestion is for is in the trash. Restore the page "
            "first, or discard the suggestion."
        )


async def approve_lore_proposal(
    db: AsyncSession,
    entry: LoreEntry,
    llm_cfg=None,
) -> LoreEntry:
    """Approve a bot proposal, either creating a new entry or updating an existing one.

    When updating an existing entry and llm_cfg is provided, the LLM merges the
    new content into the existing body — incorporating genuinely new information
    and discarding duplicates — rather than blindly appending.

    NOTE: As of the wiki draft pipeline (see ``draft_service``), the frontend
    routes merge-style approvals (proposed_for_entry_id is set) through
    ``draft_service.start_merge_draft`` so the GM can review the LLM-merged
    result before it overwrites the entry. The merge branch below is preserved
    as a fallback for direct API callers and the existing test suite.
    """
    if entry.proposed_for_entry_id:
        target = await db.get(LoreEntry, entry.proposed_for_entry_id)
        if (
            target
            and target.campaign_id == entry.campaign_id
            and target.deleted_at is not None
        ):
            raise PageInTrashError
        if target and target.campaign_id == entry.campaign_id:
            # The model reads, and rewrites, only the table's view; every
            # block goes back where it was (wiki_text.merge_edit), and the
            # proposal's text can't open or close one.
            stored_body = target.body or ""
            merged_onto = (target.version_id, target.body)
            existing_body = wiki_text.render_for(
                stored_body, wiki_text.TABLE_VIEWER
            ).strip()
            new_body = wiki_text.escape_markers(entry.body or "").strip()

            if existing_body and new_body and llm_cfg is not None:
                from app.services.audio_service import merge_lore_entry_body

                merged_body = await merge_lore_entry_body(
                    existing_body,
                    new_body,
                    # The name the table reads, as the text is (#877): what
                    # the model writes goes straight into the table's view.
                    wiki_audience.table_title(target),
                    llm_cfg,
                    # The page's own, for the prose about its subject (#999).
                    pronouns=target.pronouns,
                )
            elif existing_body and new_body:
                # Degraded merge: a blind append instead of an LLM merge. Better
                # than refusing the approval, but the GM gets a visibly worse
                # entry, so it must not pass unremarked (#287). Note llm_cfg is
                # also None when the endpoint is *configured but invalid*, so
                # this covers a typo'd URL, not just an unconfigured install.
                if llm_cfg is None:
                    logging.getLogger(__name__).warning(
                        "approve_lore_proposal: no usable LLM config; appending "
                        "proposal to entry %s instead of merging. The entry will "
                        "contain both bodies verbatim.",
                        target.id,
                    )
                merged_body = existing_body + "\n\n" + new_body
            else:
                merged_body = new_body or existing_body

            # The model can take minutes, and the page wasn't held meanwhile.
            target = await get_lore_entry(
                db, target.id, target.campaign_id, include_deleted=True, for_update=True
            )
            if target is None or merged_onto != (target.version_id, target.body):
                raise PageChangedError
            merged_body = wiki_text.merge_edit(
                stored_body,
                wiki_text.escape_markers(merged_body),
                wiki_text.TABLE_VIEWER,
                None,
            )
            updated = await update_lore_entry(
                db,
                target,
                {
                    "entry_type": entry.entry_type,
                    "title": title_to_write(target, entry.title),
                    "body": merged_body,
                    "linked_session_id": entry.linked_session_id,
                },
                editor_id=None,
            )
            await db.delete(entry)
            await db.commit()
            await schedule_relationship_proposals(updated.campaign_id, updated.id)
            return await get_lore_entry(db, updated.id, updated.campaign_id) or updated
    entry.proposed_by_bot = False
    entry.bot_proposed_at = None
    entry.proposed_for_entry_id = None
    # Now a page with a name: its links count, and links to its name find it.
    await db.flush()
    await wiki_links.index_page(db, entry)
    await wiki_links.relink(db, entry.campaign_id)
    await db.commit()
    # The common approval path: the body is unchanged, but the entry has only
    # now become canon, so this is its first eligible moment for a summary
    # (#285). The merge branch above goes through update_lore_entry instead.
    await enqueue_lore_entry_summary(entry)
    await schedule_relationship_proposals(entry.campaign_id, entry.id)
    return await get_lore_entry(db, entry.id, entry.campaign_id) or entry


async def list_lore_versions(db: AsyncSession, entry_id: uuid.UUID) -> list:
    """Return version snapshots for a lore entry, newest first."""
    from app.models.lore_entry_version import LoreEntryVersion

    result = await db.execute(
        select(LoreEntryVersion)
        .where(LoreEntryVersion.lore_entry_id == entry_id)
        .order_by(LoreEntryVersion.created_at.desc())
    )
    return list(result.scalars().all())


async def update_lore_entry(
    db: AsyncSession,
    entry: LoreEntry,
    updates: dict,
    editor_id: uuid.UUID | None = None,
    *,
    keep_old_title: bool = True,
    rename_kind: str | None = None,
    made: dict | None = None,
    commit: bool = True,
    audience: Audience | None = None,
) -> LoreEntry:
    """Snapshot current content, then apply a partial update.

    *audience*, if given, is the page's new audience. A save that also changes
    who may read the page passes it here rather than setting it first, so the
    version kept is the page as it was, with the audience it had (#1644).

    With *commit* off the change is flushed and the page returned as it is,
    for a caller whose save is one transaction with others (#1328).

    *made*, if given, is filled with ``snapshot_id`` (the version row this save
    wrote, the page as it was) and ``version_id`` (the page's new version), as
    this save made them, so a caller never has to look them up after the commit
    (when a concurrent save could have been the newest).

    A version is written whenever body, title, or entry_type changes.
    Only keys present in `updates` are written.

    Lane 8 PR 2a: the page's ``version_id`` moves on with every snapshot
    (a save that started from the old one is a 409); its links and footnotes
    are re-recorded when the text changes; and a renamed page keeps its old
    name as another name, so links to it still work (IS-036) — unless
    *keep_old_title* is off (D72's renaming of the other page, whose bare
    name is "an alias of neither").

    *rename_kind* (#1377) is what a rename does with the old name: ``alias``
    (another name for the same thing), ``former`` (a name change: kept, but
    the GMs' only until they widen who may see it) or ``none``. Without it
    *keep_old_title* decides: on is ``alias``, off is ``none``. For any kind,
    a name the page now has stops being one of its other names.
    """
    from app.models.lore_entry_version import LoreEntryVersion

    # The old page's boxes (lane 8): the notes are blocks in the text now, so
    # a caller still passing them (a GM's own path) rewrites those blocks.
    if "gm_notes" in updates or "player_private_notes" in updates:
        updates = dict(updates)
        legacy: dict = {}
        if "gm_notes" in updates:
            legacy["gm_notes"] = updates.pop("gm_notes")
        if "player_private_notes" in updates:
            legacy["private_notes"] = updates.pop("player_private_notes")
        updates["body"] = wiki_text.replace_legacy(
            updates.get("body", entry.body),
            private_header=await wiki_audience.private_notes_header(db, entry),
            foot=wiki_audience.is_character_page(
                updates.get("entry_type", entry.entry_type)
            ),
            **legacy,
        )

    old_title = entry.title
    # Captured before the update is applied so the summary is only regenerated
    # when what it is written from genuinely changed (#285) — editing a page's
    # GM notes should not spend an LLM call on a summary that would come out the
    # same. The name the table reads is part of it: a rename drops the old
    # summary (``wiki_summary``, #1646), which may use the old name.
    #
    # The summary is written from the table's view (lane 8), so only a change
    # to what the table reads counts: a GM editing their own block doesn't
    # spend an LLM call either.
    body_changed = "body" in updates and wiki_text.table_view(
        updates["body"]
    ) != wiki_text.table_view(entry.body)
    old_table_title = wiki_audience.table_title(entry)

    snapshot_fields = {
        "body",
        "title",
        "entry_type",
        "pronouns",
        "sidebar_fields",
        "timeline_events",
        "stats",
    }
    snapshotted_version_id: uuid.UUID | None = None
    if any(k in updates for k in snapshot_fields):
        entry_type_str = (
            entry.entry_type.value
            if hasattr(entry.entry_type, "value")
            else str(entry.entry_type)
        )
        snapshotted_version_id = uuid.uuid4()
        db.add(
            LoreEntryVersion(
                id=snapshotted_version_id,
                lore_entry_id=entry.id,
                entry_type=entry_type_str,
                title=entry.title,
                pronouns=entry.pronouns,
                body=entry.body,
                sidebar_fields=entry.sidebar_fields or [],
                timeline_events=entry.timeline_events or [],
                stats=entry.stats,
                audience=await wiki_audience.audience_to_keep(db, entry),
                edited_by=editor_id,
                # The clock, not the transaction's start: two saves in one
                # transaction (a rename and the links it rewrites) still
                # order, and "who saved last" (IS-049's 409) is the last.
                created_at=datetime.now(timezone.utc),
            )
        )
        entry.version_id = uuid.uuid4()
        if made is not None:
            made["snapshot_id"] = snapshotted_version_id
            made["version_id"] = entry.version_id

    if audience is not None:
        await wiki_audience.set_page_audience(db, entry, audience)
    for key, value in updates.items():
        setattr(entry, key, value)
    renamed = "title" in updates and entry.title != old_title
    mode = rename_kind or (ALIAS_KIND if keep_old_title else "none")
    if mode not in (ALIAS_KIND, FORMER_KIND, "none"):
        raise ValueError(f"Unknown rename_kind {mode!r}")
    if renamed and wiki_links.key(old_title) != wiki_links.key(entry.title):
        # The current name is not also an old one (renaming back to a name
        # the page used to have).
        await db.execute(
            delete(LoreEntryAlias).where(
                LoreEntryAlias.lore_entry_id == entry.id,
                func.lower(LoreEntryAlias.alias) == entry.title.lower(),
            )
        )
    if (
        renamed
        and mode != "none"
        and wiki_links.key(old_title) != wiki_links.key(entry.title)
    ):
        # Exact, case-insensitive: ``ilike`` would read a title's own "%" or
        # "_" as wildcards and match some other name.
        alias_exists = await db.scalar(
            select(LoreEntryAlias).where(
                LoreEntryAlias.lore_entry_id == entry.id,
                func.lower(LoreEntryAlias.alias) == old_title.lower(),
            )
        )
        # A rename only ever hides a name, never publishes one: an alias can
        # become a former name, but a former name stays one (and keeps its
        # audience) whatever the rename asked. Only the GM's own route on the
        # name itself turns a former name back into an alias.
        if (
            alias_exists is not None
            and alias_exists.kind == ALIAS_KIND
            and mode == FORMER_KIND
        ):
            alias_exists.kind = FORMER_KIND
            alias_exists.audience = None
        if alias_exists is None:
            session_rows = (
                (
                    await db.execute(
                        select(Session.id)
                        .join(
                            LoreSessionAppearance,
                            LoreSessionAppearance.session_id == Session.id,
                        )
                        .where(LoreSessionAppearance.lore_entry_id == entry.id)
                        .order_by(
                            Session.confirmed_time.nulls_last(), Session.created_at
                        )
                    )
                )
                .scalars()
                .all()
            )
            db.add(
                LoreEntryAlias(
                    lore_entry_id=entry.id,
                    alias=old_title,
                    kind=mode,
                    audience=None,
                    start_session_id=session_rows[0] if session_rows else None,
                    end_session_id=session_rows[-1] if session_rows else None,
                )
            )
    if "body" in updates:
        await wiki_links.index_page(db, entry)
    if renamed and not getattr(entry, "proposed_by_bot", False):
        await wiki_links.relink(db, entry.campaign_id)
    if snapshotted_version_id is not None and not getattr(
        entry, "proposed_by_bot", False
    ):
        await wiki_feed.record_event(
            db,
            entry,
            "renamed" if renamed else "updated",
            actor_id=editor_id,
            version_id=snapshotted_version_id,
        )
    if not commit:
        await db.flush()
        return entry
    await db.commit()
    if body_changed or wiki_audience.table_title(entry) != old_table_title:
        await enqueue_lore_entry_summary(entry)
    # Expire relationship collections so the reload query fetches fresh rows
    # rather than returning the already-initialized (possibly stale) list from
    # the SQLAlchemy identity map.
    db.expire(entry, ["aliases", "owners", "session_appearances"])
    refreshed = await db.scalar(
        select(LoreEntry)
        .options(
            selectinload(LoreEntry.session_appearances),
            selectinload(LoreEntry.owners),
            selectinload(LoreEntry.aliases),
            selectinload(LoreEntry.audience_people),
        )
        .where(LoreEntry.id == entry.id)
    )
    return refreshed or entry


async def get_lore_version(
    db: AsyncSession,
    version_id: uuid.UUID,
    entry_id: uuid.UUID,
) -> LoreEntryVersion | None:
    """One version snapshot, scoped to the entry it belongs to.

    Scoped rather than fetched by id alone so a version id from another entry —
    or another campaign — cannot be restored onto this one.
    """
    return await db.scalar(
        select(LoreEntryVersion).where(
            LoreEntryVersion.id == version_id,
            LoreEntryVersion.lore_entry_id == entry_id,
        )
    )


async def restore_lore_version(
    db: AsyncSession,
    entry: LoreEntry,
    version: LoreEntryVersion,
    *,
    editor_id: uuid.UUID | None = None,
) -> LoreEntry:
    """Roll *entry* back to *version* (#408).

    The version table has always existed and always been read-only: recovering
    an earlier body meant copying it out of the history view and pasting it back
    into the editor, field by field, with the sidebar and timeline JSON left to
    reconstruct by hand.

    Deliberately routed through :func:`update_lore_entry` rather than assigning
    the fields here. That function is what snapshots the current state before
    changing anything, so a restore is itself recorded as a version and is
    itself undoable — which is the difference between an undo and a second way
    to lose the text you had. It also means restore inherits the rest of that
    path's behaviour (search vector, summary regeneration, alias handling)
    instead of quietly diverging from it.
    """
    return await update_lore_entry(
        db,
        entry,
        {
            "entry_type": version.entry_type,
            "title": version.title,
            "pronouns": version.pronouns,
            # The notes are in the text since lane 8 (the migration moved every
            # version's too), so the body brings them back with it.
            "body": version.body,
            "sidebar_fields": version.sidebar_fields or [],
            "timeline_events": version.timeline_events or [],
            # A page with a sheet keeps its sheet's projection (lane 11): only
            # the sheet writes it, and an old copy would carry old audiences.
            "stats": entry.stats
            if _is_sheet_projection(entry.stats) or _is_sheet_projection(version.stats)
            else version.stats,
        },
        editor_id=editor_id,
    )


def _is_sheet_projection(stats) -> bool:
    from app.services.sheet_projection import is_projection

    return is_projection(stats)


async def delete_lore_entry(
    db: AsyncSession, entry: LoreEntry, *, deleted_by: uuid.UUID | None = None
) -> None:
    """Move a lore entry to the trash (#408).

    This used to be ``db.delete(entry)``, and because
    ``lore_entry_versions.lore_entry_id`` is ON DELETE CASCADE, the entry's
    entire edit history went with it in the same statement — so a GM who
    deleted the wrong entry had nothing to recover from, not even the version
    list they could have rebuilt it from by hand.

    Nothing is removed here now. The row stays, its versions stay, reads
    exclude it, and ``purge_trashed_lore_entries`` does the real deletion once
    the grace period has elapsed.
    """
    entry.deleted_at = datetime.now(timezone.utc)
    entry.deleted_by_id = deleted_by
    # Links to its name no longer find it (lane 8 PR 2a); its own links stay
    # recorded, for when it comes back.
    await db.flush()
    await wiki_links.relink(db, entry.campaign_id)
    if not getattr(entry, "proposed_by_bot", False):
        await wiki_feed.record_event(db, entry, "deleted", actor_id=deleted_by)
    await db.commit()


async def restore_lore_entry(
    db: AsyncSession, entry: LoreEntry, *, restored_by: uuid.UUID | None = None
) -> LoreEntry:
    """Take a lore entry back out of the trash (#408)."""
    entry.deleted_at = None
    entry.deleted_by_id = None
    await db.flush()
    await wiki_links.relink(db, entry.campaign_id)
    if not getattr(entry, "proposed_by_bot", False):
        await wiki_feed.record_event(db, entry, "restored", actor_id=restored_by)
    await db.commit()
    await db.refresh(entry)
    return entry


async def list_trashed_lore_entries(
    db: AsyncSession, campaign_id: uuid.UUID
) -> list[LoreEntry]:
    """Entries in this campaign's trash, most recently deleted first.

    The one query that deliberately looks *for* ``deleted_at``; everything else
    filters it out.
    """
    result = await db.execute(
        select(LoreEntry)
        .where(
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.deleted_at.is_not(None),
        )
        .order_by(LoreEntry.deleted_at.desc())
    )
    return list(result.scalars().all())


async def list_lore_owners(
    db: AsyncSession,
    entry_id: uuid.UUID,
) -> list[LoreEntryOwner]:
    result = await db.execute(
        select(LoreEntryOwner).where(LoreEntryOwner.lore_entry_id == entry_id)
    )
    return list(result.scalars().all())


async def replace_lore_owners(
    db: AsyncSession,
    entry: LoreEntry,
    assignments: list[tuple[uuid.UUID, LoreEntryOwnerRole]],
) -> list[LoreEntryOwner]:
    await db.execute(
        delete(LoreEntryOwner).where(LoreEntryOwner.lore_entry_id == entry.id)
    )
    for user_id, owner_role in assignments:
        db.add(
            LoreEntryOwner(
                lore_entry_id=entry.id,
                user_id=user_id,
                owner_role=owner_role,
            )
        )
    await db.commit()
    return await list_lore_owners(db, entry.id)


async def generate_session_lore_proposals(
    db: AsyncSession,
    session: Session,
) -> dict:
    """Generate reviewable lore proposals from a session transcript and/or summary."""
    from app.retention import readable_transcript
    from app.services import game_system_service, settings_service

    # A transcript in the bin is sent to no model (#680); the summary,
    # which stays as written, still is.
    transcript = readable_transcript(session)
    if not (session.summary or transcript):
        raise ValueError(
            "This session does not have a summary or transcript to analyse yet."
        )

    # Policy 1 (require it) — see settings_service's module docstring. Typed so
    # a task that retries transport errors does not also retry this (#287).
    # Scoped to the session's campaign, so the group's own LLM extracts the
    # group's own lore (#128).
    llm_cfg = await settings_service.require_llm_config(
        db, campaign_id=session.campaign_id
    )

    campaign = await db.get(Campaign, session.campaign_id)
    if campaign is None:
        raise ValueError("Campaign not found for this session.")

    approved_entries = await list_lore_entries(db, session.campaign_id)
    approved_lines = []
    for entry in approved_entries[:_MAX_CONTEXT_LORE_ENTRIES]:
        approved_lines.append(
            "\n".join(
                [
                    f"ID: {entry.id}",
                    f"Type: {entry.entry_type.value}",
                    # An unidentified item by the name the table knows it by.
                    f"Title: {wiki_audience.table_title(entry)}",
                    # The page's own pronouns, on its own entry (#999), read
                    # by the rule its text is: the table's pages only.
                    *(
                        [f"Pronouns: {pronoun_context.page_pronouns(entry)}"]
                        if pronoun_context.page_pronouns(entry)
                        else []
                    ),
                    # The table's view only: a GM block in the prompt could
                    # come back as a public suggestion (lane 8).
                    "Body: "
                    + _truncate(
                        wiki_audience.table_text(entry), _MAX_CONTEXT_BODY_CHARS
                    ),
                ]
            )
        )

    system_context = await game_system_service.resolve_system_prompt_context(
        db, campaign
    )
    prompt_parts = [
        f"Campaign: {campaign.name}",
        f"Game system: {system_context or 'Unknown'}",
        f"Session ID: {session.id}",
        f"Session title: {session.title or 'Untitled session'}",
        f"Session status: {session.status.value if hasattr(session.status, 'value') else session.status}",
    ]
    if session.confirmed_time:
        prompt_parts.append(f"Confirmed time: {session.confirmed_time.isoformat()}")
    if session.summary:
        prompt_parts.append(f"Session summary:\n{session.summary.strip()}")
    if transcript:
        # Sampled across the whole session rather than head-truncated (#340).
        # This mode used to keep the first 16,000 characters — roughly the first
        # twenty minutes of a three-hour session — so every NPC, place and
        # faction introduced after that was invisible to lore extraction, with
        # nothing to indicate anything had been dropped.
        #
        # Sampled over whole TranscriptSegment rows (#335) when they exist, so
        # a sample boundary lands between two utterances rather than inside
        # one — this single-pass path used to sample the raw transcript
        # characters directly, exactly the mid-utterance-cut defect #335
        # otherwise closed everywhere else. Rows are not backfilled for
        # sessions recorded before #335, so this falls back to the original
        # character-based sample_evenly for them.
        segment_rows = list(
            (
                await db.execute(
                    select(TranscriptSegment).where(
                        TranscriptSegment.session_id == session.id
                    )
                )
            )
            .scalars()
            .all()
        )
        if segment_rows:
            sampled_transcript = sample_evenly_over_segments(
                segment_rows, _MAX_TRANSCRIPT_CHARS
            )
        else:
            from app.services.llm_service import sample_evenly

            sampled_transcript = sample_evenly(transcript, _MAX_TRANSCRIPT_CHARS)

        prompt_parts.append(
            "Session transcript (sampled evenly across the session):\n"
            + sampled_transcript
        )
    prompt_parts.append(
        "Approved lore entries:\n"
        + ("\n\n".join(approved_lines) if approved_lines else "(none yet)")
    )
    # Whose pronouns the editor is told (#999): the players the transcript
    # names and the characters they play, each kind labelled. The wiki's
    # people carry theirs on their own entries above, so none are repeated
    # here.
    pronoun_notes = await pronoun_context.notes(
        db, session.campaign_id, context=f"session={session.id}"
    )
    if pronoun_notes:
        prompt_parts.append(pronoun_notes.strip())
    prompt_parts.append(
        "Return JSON only. Use existing IDs for updates when the session materially changes an "
        "existing lore entry. Use null for proposed_for_entry_id for genuinely new lore. "
        "Do not emit duplicate proposals for unchanged lore. For player-character entries, "
        "proposals should only cover public wiki information that the whole table would know "
        "after the session; never invent or imply private character notes."
    )

    raw = await audio_service.generate_structured_text(
        "\n\n".join(prompt_parts),
        llm_cfg,
    )
    payload = audio_service.extract_json_object(raw)
    items = payload.get("proposals")
    if items is None:
        raise ValueError("LLM response did not include a 'proposals' array.")
    if not isinstance(items, list):
        raise ValueError("LLM response 'proposals' must be an array.")

    valid_proposals, proposal_stats = _prepare_lore_proposals(
        items,
        approved_entries,
        session.id,
    )

    created = await create_bot_lore_proposals(
        db,
        campaign_id=session.campaign_id,
        session_id=session.id,
        proposals=valid_proposals,
    )
    return {
        "count": len(created),
        "updated_count": sum(
            1 for item in valid_proposals if item["proposed_for_entry_id"]
        ),
        "new_count": sum(
            1 for item in valid_proposals if not item["proposed_for_entry_id"]
        ),
        "skipped_existing": proposal_stats["skipped_existing"],
        "skipped_duplicate": proposal_stats["skipped_duplicate"],
        "skipped_over_limit": proposal_stats["skipped_over_limit"],
        "skipped_invalid": proposal_stats["skipped_invalid"],
    }
