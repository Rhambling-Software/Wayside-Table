"""Facts the session may have changed, suggested for a GM to approve (#1280).

After a session is summarised, the worker asks the campaign's own LLM one
narrow, schema-constrained question per page that appeared in the session:
did any of this page's allowed facts change? (D323.) A suggested change is
kept only if its quote is found in the transcript; its speaker and second are
taken from the transcript line that matched, never from the model. Everything
here is the GMs': nothing is on a player's read, in an export or in Discord.

The allowed facts (D323), by page type:

* ``Status`` (``Alive``, ``Dead``, ``Missing``, ``Unknown``): NPC, player
  character, creature, deity;
* ``Allegiances`` (free text): NPC;
* ``Ruler``: settlement, country; ``Leader``: organization; ``Owner``:
  business.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.services import ai_use, usage_service
from app.models.fact_suggestion import (
    CHANGED,
    PENDING,
    REJECTED,
    USED,
    FactSuggestion,
)
from app.models.lore_entry import ALIAS_KIND, LoreEntry, LoreSessionAppearance
from app.models.session import Session
from app.models.session_beat import SummarisationRun
from app.models.transcript_segment import TranscriptSegment
from app.services import wiki_facts

logger = logging.getLogger(__name__)

STATUS_LABEL = "Status"
STATUS_VALUES = ("Alive", "Dead", "Missing", "Unknown")

#: The facts a page of each type may be suggested a change to (D323), in the
#: order the prompt lists them.
ALLOWED_FACTS: dict[str, tuple[str, ...]] = {
    "npc": (STATUS_LABEL, "Allegiances"),
    "player_character": (STATUS_LABEL,),
    "creature": (STATUS_LABEL,),
    "deity": (STATUS_LABEL,),
    "settlement": ("Ruler",),
    "country": ("Ruler",),
    "organization": ("Leader",),
    "business": ("Owner",),
}

#: Most transcript lines one page's question is given (the newest are dropped
#: first), and the longest value a fact holds (the sidebar's own limit).
MAX_EXCERPT_SEGMENTS = 40
MAX_VALUE = 300
MAX_QUOTE = 600

SYSTEM_PROMPT = (
    "You check a tabletop role-playing campaign's wiki against the transcript "
    "of one session. Reply with JSON only, in the shape asked for. Never invent "
    "a change: report one only when a transcript line itself says that the "
    "fact changed, and quote that line's words exactly as they appear. The quote "
    "must contain the new value and the word that says it (rules, leads, owns, "
    "swore to, died, vanished), not only a mention of the page or the person."
)

COUNT_KEYS = (
    "pages_asked",
    "suggested",
    "dropped_no_quote",
    "dropped_unsupported",
    "dropped_same",
    "failed_calls",
    "skipped_cap",
)

#: Most pages one session's pass asks about (#1342): its linked pages first,
#: then the ones the transcript names most. The rest are counted, not asked.
MAX_PAGES_PER_SESSION = 12
#: A title or alias shorter than this is never matched to find a page the
#: session did not link (#1342): "Ob" or "Al" would be "mentioned" by half of
#: any transcript.
MIN_MENTION_NAME = 3


#: Words a quote must hold for it to *say* the change, not only mention the
#: page (the dev rehearsal of 4.7.0: "Tamsin Reed doesn't so much greet you as
#: size you up" was offered as Sallow Reach's Ruler). Whole words, lower case.
SUPPORT_CUES: dict[str, tuple[str, ...]] = {
    "Ruler": (
        "rule",
        "rules",
        "ruled",
        "ruling",
        "ruler",
        "reign",
        "reigns",
        "reigned",
        "lord",
        "lady",
        "baron",
        "baroness",
        "count",
        "countess",
        "duke",
        "duchess",
        "king",
        "queen",
        "prince",
        "princess",
        "mayor",
        "governor",
        "reeve",
        "steward",
        "regent",
        "council",
        "chief",
        "chieftain",
        "runs",
        "ran",
        "charge",
        "throne",
        "crowned",
        "seat",
    ),
    "Leader": (
        "lead",
        "leads",
        "led",
        "leader",
        "leading",
        "head",
        "heads",
        "headed",
        "chief",
        "captain",
        "master",
        "mistress",
        "guildmaster",
        "boss",
        "commander",
        "commands",
        "commanded",
        "runs",
        "ran",
        "charge",
        "founder",
        "founded",
        "elected",
        "succeeded",
    ),
    "Owner": (
        "own",
        "owns",
        "owned",
        "owner",
        "bought",
        "buys",
        "sold",
        "sells",
        "proprietor",
        "landlord",
        "landlady",
        "keeper",
        "runs",
        "ran",
        "behind",
        "belongs",
        "inherited",
        "deed",
    ),
    "Allegiances": (
        "serve",
        "serves",
        "served",
        "sworn",
        "swore",
        "swears",
        "loyal",
        "allegiance",
        "allied",
        "ally",
        "allies",
        "joined",
        "joins",
        "works",
        "working",
        "league",
        "sides",
        "sided",
        "spy",
        "spies",
        "turned",
        "traitor",
        "betray",
        "betrayed",
        "betrays",
        "member",
        "pledged",
    ),
}
STATUS_CUES: dict[str, tuple[str, ...]] = {
    "Dead": (
        "dead",
        "died",
        "dies",
        "killed",
        "kill",
        "slain",
        "slew",
        "murdered",
        "drowned",
        "executed",
        "perished",
        "corpse",
        "body",
        "buried",
        "funeral",
        "took",
        "fell",
    ),
    "Missing": (
        "missing",
        "vanished",
        "disappeared",
        "gone",
        "lost",
        "taken",
        "kidnapped",
        "abducted",
        "fled",
        "nowhere",
        "took",
    ),
    "Alive": (
        "alive",
        "survived",
        "survives",
        "lives",
        "living",
        "breathing",
        "returned",
        "rescued",
        "back",
    ),
    "Unknown": ("unknown", "knows", "uncertain", "unsure"),
}
_STOP = {"the", "of", "and", "a", "an", "to", "in", "on", "at", "for", "de", "von"}
#: Other words too common to find a page by (#1342).
_COMMON = {
    "she", "they", "him", "her", "his", "them", "you", "your", "our", "its",
    "this", "that", "who", "man", "men", "one", "yes", "not", "but", "was",
    "are", "all", "we",
}  # fmt: skip


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9']+", normalise(text)))


def supports(label: str, value: str, quote: str) -> bool:
    """Whether *quote* says the change, not only mentions the page: it names
    the new value (any word of it that isn't a small word) and holds a word
    that fits the fact, or for Status a word for that status."""
    words = _words(quote)
    if label == STATUS_LABEL:
        return bool(words & set(STATUS_CUES.get(value, ())))
    names = {w for w in _words(value) if w not in _STOP and len(w) > 2}
    return bool(names & words) and bool(words & set(SUPPORT_CUES.get(label, ())))


def new_counts() -> dict[str, int]:
    return {k: 0 for k in COUNT_KEYS}


def allowed_for(entry_type: str) -> tuple[str, ...]:
    return ALLOWED_FACTS.get(entry_type, ())


# ── The question ─────────────────────────────────────────────────────────────


def build_schema(entry_type: str) -> dict:
    """The JSON schema the answer is constrained to, for a page of this type."""
    labels = list(allowed_for(entry_type))
    value: dict[str, Any] = {"type": "string"}
    if labels == [STATUS_LABEL]:
        value = {"type": "string", "enum": list(STATUS_VALUES)}
    return {
        "type": "object",
        "properties": {
            "changes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "fact": {"type": "string", "enum": labels},
                        "value": value,
                        "quote": {"type": "string"},
                        "at_seconds": {"type": "number"},
                    },
                    "required": ["fact", "value", "quote", "at_seconds"],
                },
            }
        },
        "required": ["changes"],
    }


def _clock(seconds: float) -> str:
    s = int(max(seconds, 0))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def build_prompt(
    *,
    title: str,
    type_label: str,
    aliases: list[str],
    entry_type: str,
    current: dict[str, str],
    excerpts: list[TranscriptSegment],
) -> str:
    """The question for one page: its name, type, other names, the values it
    holds now for the facts in question, and the transcript lines that
    mention it."""
    lines = [
        f"Page: {title}",
        f"Type: {type_label}",
        "Also called: " + (", ".join(aliases) if aliases else "(no other names)"),
        "",
        "Facts that may be reported, and what the page says now:",
    ]
    for label in allowed_for(entry_type):
        now = current.get(label.casefold(), "")
        extra = f" (one of {', '.join(STATUS_VALUES)})" if label == STATUS_LABEL else ""
        lines.append(f"- {label}{extra}: {now or '(empty)'}")
    lines += [
        "",
        "Transcript lines that mention the page:",
    ]
    for seg in excerpts:
        lines.append(f"[{_clock(seg.start_seconds)}] {seg.speaker_label}: {seg.text}")
    lines += [
        "",
        'Answer {"changes": [...]}. Return an empty list unless one of these lines '
        "itself says that one of the facts above changed in this session. For each "
        "change give the fact's name, its new value, the exact words of the line "
        "that says so, and the second they were said. The quoted words must "
        'contain the new value and say the change ("Tamsin Reed rules Sallow '
        'Reach now", "they buried Harrow"); a line that only mentions the page '
        "or the person is not enough.",
    ]
    return "\n".join(lines)


# ── Reading the transcript ───────────────────────────────────────────────────

_EDGE = " \t\r\n.,;:!?\"'`“”‘’«»()[]{}-–—…"


def normalise(text: str) -> str:
    """Casefolded, whitespace collapsed, curly quotes straightened and the
    surrounding punctuation and quotes stripped."""
    t = (
        (text or "")
        .replace("’", "'")
        .replace("‘", "'")
        .replace("“", '"')
        .replace("”", '"')
    )
    return re.sub(r"\s+", " ", t).casefold().strip(_EDGE)


def mention_pattern(names: list[str], min_len: int = 2) -> re.Pattern | None:
    names = sorted({n.strip() for n in names if n and len(n.strip()) >= min_len})
    if not names:
        return None
    body = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(rf"(?<!\w)(?:{body})(?!\w)", re.IGNORECASE)


def discovery_names(names: list[str]) -> list[str]:
    """The names that may *find* a page the session did not link (#1342):
    at least :data:`MIN_MENTION_NAME` characters and not a small word (a page
    titled "The" would otherwise be named on every line)."""
    return [
        n.strip()
        for n in names
        if n
        and len(n.strip()) >= MIN_MENTION_NAME
        and normalise(n) not in _STOP
        and normalise(n) not in _COMMON
    ]


def excerpts_for(
    segments: list[TranscriptSegment], pattern: re.Pattern | None
) -> list[TranscriptSegment]:
    """The lines that mention the page, one either side of each, in order,
    at most :data:`MAX_EXCERPT_SEGMENTS` (the newest are dropped first)."""
    if pattern is None:
        return []
    hit = {i for i, s in enumerate(segments) if pattern.search(s.text or "")}
    if not hit:
        return []
    keep = set()
    for i in hit:
        keep.update(j for j in (i - 1, i, i + 1) if 0 <= j < len(segments))
    return [segments[i] for i in sorted(keep)][:MAX_EXCERPT_SEGMENTS]


def match_quote(
    quote: str, excerpts: list[TranscriptSegment]
) -> tuple[TranscriptSegment, list[TranscriptSegment]] | None:
    """The excerpt line the quote is found in (D323): inside one line, or
    across two adjacent ones (then the line it starts in). Returns that line
    and every line the quote came from, or ``None`` when it is in neither."""
    q = normalise(quote)
    if not q:
        return None
    texts = [normalise(s.text) for s in excerpts]
    for seg, text in zip(excerpts, texts):
        if q in text:
            return seg, [seg]
    for i in range(len(excerpts) - 1):
        if excerpts[i + 1].seq != excerpts[i].seq + 1:
            continue
        if q in normalise(f"{excerpts[i].text} {excerpts[i + 1].text}"):
            return excerpts[i], [excerpts[i], excerpts[i + 1]]
    return None


def clean_value(label: str, raw: Any) -> str | None:
    """The value as it is stored, or ``None`` if it is not one the fact
    takes (an empty or over-long one, or a Status outside the four)."""
    value = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not value or len(value) > MAX_VALUE:
        return None
    if label == STATUS_LABEL:
        for allowed in STATUS_VALUES:
            if value.casefold() == allowed.casefold():
                return allowed
        return None
    return value


def stored_value(sidebar_fields: list | None, label: str) -> str:
    """The page's filled row with this label (any audience), or ``""``."""
    for row in sidebar_fields or []:
        if (
            isinstance(row, dict)
            and str(row.get("label") or "").strip().casefold() == label.casefold()
            and str(row.get("value") or "").strip()
        ):
            return str(row["value"]).strip()
    return ""


def validate_changes(
    raw: Any,
    *,
    entry_type: str,
    sidebar_fields: list | None,
    excerpts: list[TranscriptSegment],
    counts: dict[str, int],
) -> list[dict]:
    """The model's ``changes`` that survive D323's checks, each with the
    speaker and second of the line its quote was found in. One per fact (the
    first wins). Drops are counted on *counts*."""
    labels = {label.casefold(): label for label in allowed_for(entry_type)}
    if not isinstance(raw, list):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        label = labels.get(str(item.get("fact") or "").strip().casefold())
        if label is None or label.casefold() in seen:
            continue
        value = clean_value(label, item.get("value"))
        if value is None:
            continue
        quote = re.sub(r"\s+", " ", str(item.get("quote") or "")).strip()
        found = match_quote(quote, excerpts)
        if found is None:
            counts["dropped_no_quote"] += 1
            continue
        seg, involved = found
        if not supports(label, value, quote):
            counts["dropped_unsupported"] += 1
            continue
        old = stored_value(sidebar_fields, label)
        if old and old.casefold() == value.casefold():
            counts["dropped_same"] += 1
            continue
        seen.add(label.casefold())
        out.append(
            {
                "label": label,
                "old_value": old or None,
                "value": value,
                "quote": quote[:MAX_QUOTE],
                "speaker": seg.speaker_label,
                "at_seconds": float(seg.start_seconds),
                "segment_seqs": [int(x.seq) for x in involved],
            }
        )
    return out


# ── The pass over one session ────────────────────────────────────────────────


async def _newest_run(db: AsyncSession, session_id: uuid.UUID):
    return await db.scalar(
        select(SummarisationRun)
        .where(SummarisationRun.session_id == session_id)
        .order_by(SummarisationRun.created_at.desc())
        .limit(1)
    )


def _other_names(page: LoreEntry) -> list[str]:
    """A page's other names: not its former names, which are never offered to
    the model or to a reader (#1377)."""
    return [a.alias for a in page.aliases if a.alias and a.kind == ALIAS_KIND]


async def _candidates(
    db: AsyncSession, session: Session, segments: list[TranscriptSegment]
) -> tuple[list[LoreEntry], int]:
    """The pages to ask about (#1342): the session's linked pages, then every
    other live page of the campaign that the transcript names, the most named
    first, at most :data:`MAX_PAGES_PER_SESSION`. Returns them and how many
    more there were. Two queries, however many pages the campaign has."""
    linked_ids = set(
        (
            await db.execute(
                select(LoreSessionAppearance.lore_entry_id).where(
                    LoreSessionAppearance.session_id == session.id
                )
            )
        )
        .scalars()
        .all()
    )
    pages = (
        (
            await db.execute(
                select(LoreEntry)
                .options(selectinload(LoreEntry.aliases))
                .where(
                    LoreEntry.campaign_id == session.campaign_id,
                    LoreEntry.deleted_at.is_(None),
                    LoreEntry.proposed_by_bot.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    pages = [p for p in pages if allowed_for(wiki_facts.type_value(p.entry_type))]
    texts = [seg.text or "" for seg in segments]

    # A linked page the transcript never names has no excerpts, so it is never
    # asked; it must not take one of the capped places either.
    linked = []
    for p in pages:
        if p.id not in linked_ids:
            continue
        pattern = mention_pattern([p.title or "", *_other_names(p)])
        if pattern is not None and any(pattern.search(t) for t in texts):
            linked.append(p)
    linked.sort(key=lambda p: (p.title or "").casefold())
    mentioned: list[tuple[int, str, LoreEntry]] = []
    for p in pages:
        if p.id in linked_ids:
            continue
        names = discovery_names([p.title or "", *_other_names(p)])
        pattern = mention_pattern(names, MIN_MENTION_NAME)
        if pattern is None:
            continue
        n = sum(len(pattern.findall(t)) for t in texts)
        if n:
            mentioned.append((n, (p.title or "").casefold(), p))
    mentioned.sort(key=lambda m: (-m[0], m[1]))
    ordered = linked + [m[2] for m in mentioned]
    return (
        ordered[:MAX_PAGES_PER_SESSION],
        max(len(ordered) - MAX_PAGES_PER_SESSION, 0),
    )


async def _lines(db: AsyncSession, session_id: uuid.UUID) -> list[TranscriptSegment]:
    """The session's lines as they are in the database now."""
    rows = await db.scalars(
        select(TranscriptSegment)
        .where(TranscriptSegment.session_id == session_id)
        .order_by(TranscriptSegment.seq)
        .execution_options(populate_existing=True)
    )
    return list(rows)


async def _lines_to_store_from(
    db: AsyncSession, session: Session
) -> list[TranscriptSegment]:
    """The session's lines, held still until the next commit (#1690).

    The model takes a while, and the lines it was shown may have been erased,
    corrected or put in the bin since. An erasure removes the suggestions it
    can see, so one stored after it from the old lines would bring the words
    back. Under the erasure lock there is no "after": either the erasure is
    finished and these are the lines it left, or it waits and then finds the
    suggestion. Empty when the session or its transcript is gone.
    """
    from app.retention import readable_transcript
    from app.services import member_erasure

    await member_erasure.lock(db, session.campaign_id)
    held = await db.scalar(
        select(Session.id).where(Session.id == session.id).with_for_update()
    )
    if held is None:
        return []
    await db.refresh(session, ["transcript", "transcript_trashed_at"])
    if readable_transcript(session) is None:
        return []
    return await _lines(db, session.id)


def _same_fact(label: str, value: str) -> tuple[str, str]:
    """A label and value as compared: case and spacing aside."""
    return " ".join(label.split()).casefold(), " ".join(value.split()).casefold()


async def suggest_for_session(
    db: AsyncSession, session_id: uuid.UUID
) -> dict[str, int] | None:
    """Ask about every page of the session and keep what survives. Returns the
    counts, or ``None`` when it was skipped (no LLM, no transcript lines)."""
    from app.retention import readable_transcript
    from app.services import settings_service

    session = await db.get(Session, session_id)
    if session is None:
        return None
    # A transcript in the bin is sent to no model (#680).
    if readable_transcript(session) is None:
        return None
    segments = await _lines(db, session_id)
    if not segments:
        return None
    try:
        llm_cfg = await settings_service.require_llm_config(
            db, campaign_id=session.campaign_id
        )
    except settings_service.LlmNotConfiguredError:
        return None
    if not await ai_use.allowed(db, session.campaign_id, "wiki.facts", llm_cfg):
        return None
    async with usage_service.recorded(session.campaign_id, "wiki.facts", llm_cfg):
        return await _suggest(db, session, segments, llm_cfg)


async def _suggest(
    db: AsyncSession, session: Session, segments: list, llm_cfg
) -> dict[str, int]:
    from app.services import llm_service

    session_id = session.id
    entries, skipped_cap = await _candidates(db, session, segments)

    counts = new_counts()
    counts["skipped_cap"] = skipped_cap
    for entry in entries:
        etype = wiki_facts.type_value(entry.entry_type)
        aliases = _other_names(entry)
        pattern = mention_pattern([entry.title or "", *aliases])
        excerpts = excerpts_for(segments, pattern)
        keep: list[dict] = []
        if excerpts:
            counts["pages_asked"] += 1
            current = {
                label.casefold(): stored_value(entry.sidebar_fields, label)
                for label in allowed_for(etype)
            }
            prompt = build_prompt(
                title=entry.title,
                type_label=wiki_facts.TYPE_LABELS.get(etype, etype),
                aliases=aliases,
                entry_type=etype,
                current=current,
                excerpts=excerpts,
            )
            try:
                raw = await llm_service.generate_structured_text(
                    prompt,
                    llm_cfg,
                    system_prompt=SYSTEM_PROMPT,
                    max_tokens=1024,
                    json_schema=build_schema(etype),
                )
                payload = _parse(raw)
            except Exception as exc:  # noqa: BLE001 - one page must not stop the rest
                logger.warning(
                    "suggest_fact_changes: call failed session=%s entry=%s: %s",
                    session_id,
                    entry.id,
                    exc,
                )
                counts["failed_calls"] += 1
                # The page's earlier suggestions stand: nothing was learned.
                continue
            segments = await _lines_to_store_from(db, session)
            if not segments:
                # Nothing left to quote. What removed the lines removed the
                # suggestions made from them.
                await db.commit()
                break
            # Checked against the lines as they are now, not as they were sent.
            excerpts = excerpts_for(segments, pattern)
            keep = validate_changes(
                payload.get("changes"),
                entry_type=etype,
                sidebar_fields=entry.sidebar_fields,
                excerpts=excerpts,
                counts=counts,
            )
            counts["suggested"] += len(keep)
        # A re-run replaces this page's pending ones, never a decided one.
        await db.execute(
            delete(FactSuggestion).where(
                FactSuggestion.session_id == session_id,
                FactSuggestion.lore_entry_id == entry.id,
                FactSuggestion.status == PENDING,
            )
        )
        # Nor does it bring back one the GM said no to: this session says the
        # same thing every time it is read (#1696).
        refused = {
            _same_fact(label, value)
            for label, value in await db.execute(
                select(FactSuggestion.label, FactSuggestion.value).where(
                    FactSuggestion.session_id == session_id,
                    FactSuggestion.lore_entry_id == entry.id,
                    FactSuggestion.status == REJECTED,
                )
            )
        }
        asked = len(keep)
        keep = [c for c in keep if _same_fact(c["label"], c["value"]) not in refused]
        counts["suggested"] -= asked - len(keep)
        for change in keep:
            db.add(
                FactSuggestion(
                    campaign_id=session.campaign_id,
                    lore_entry_id=entry.id,
                    session_id=session_id,
                    **change,
                )
            )
        await db.commit()

    run = await _newest_run(db, session_id)
    if run is not None:
        run.fact_suggestions = dict(counts)
        await db.commit()
    return counts


def _parse(raw: str) -> dict:
    from app.services.llm_service import extract_json_object

    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        data = extract_json_object(raw)
    if not isinstance(data, dict):
        raise ValueError("The answer was not a JSON object.")
    return data


async def sessions_to_backfill(
    db: AsyncSession,
    campaign_id: uuid.UUID | None = None,
    force_zero_asked: bool = False,
) -> list[uuid.UUID]:
    """Processed sessions (transcript lines, not binned) newest first whose
    newest run has no ``fact_suggestions`` yet. With *force_zero_asked*, also
    those whose newest run asked about no page (#1342): they were run when only
    linked pages were asked about."""
    newest = (
        select(
            SummarisationRun.session_id,
            func.max(SummarisationRun.created_at).label("at"),
        )
        .group_by(SummarisationRun.session_id)
        .subquery()
    )
    stmt = (
        select(Session.id, SummarisationRun.fact_suggestions)
        .select_from(Session)
        .outerjoin(newest, newest.c.session_id == Session.id)
        .outerjoin(
            SummarisationRun,
            (SummarisationRun.session_id == Session.id)
            & (SummarisationRun.created_at == newest.c.at),
        )
        # Sessions with transcript lines, not in the bin (#680): the task
        # would skip a binned one anyway, and the text itself is never read.
        .where(
            Session.transcript_trashed_at.is_(None),
            select(TranscriptSegment.id)
            .where(TranscriptSegment.session_id == Session.id)
            .exists(),
        )
        .order_by(
            func.coalesce(Session.started_at, Session.confirmed_time)
            .desc()
            .nulls_last(),
            Session.number.desc().nulls_last(),
        )
    )
    if campaign_id is not None:
        stmt = stmt.where(Session.campaign_id == campaign_id)
    rows = (await db.execute(stmt)).all()
    return [
        sid
        for sid, done in rows
        if done is None
        or (force_zero_asked and int((done or {}).get("pages_asked") or 0) == 0)
    ]


# ── Reading them ─────────────────────────────────────────────────────────────


def _session_part(session: Session) -> dict:
    return {"id": session.id, "number": session.number, "title": session.title}


def suggestion_out(
    s: FactSuggestion,
    *,
    session: Session,
    entry: LoreEntry | None = None,
    include_entry: bool = True,
) -> dict:
    out: dict[str, Any] = {
        "id": s.id,
        "label": s.label,
        "old_value": s.old_value,
        "value": s.value,
        "quote": s.quote,
        "speaker": s.speaker,
        "at_seconds": s.at_seconds,
        "status": s.status,
        "session": _session_part(session),
    }
    if entry is not None:
        etype = wiki_facts.type_value(entry.entry_type)
        if include_entry:
            out["entry"] = {
                "id": entry.id,
                "title": entry.title,
                "entry_type": etype,
                "type_label": wiki_facts.TYPE_LABELS.get(etype, etype),
            }
        out["written"] = bool(stored_value(entry.sidebar_fields, s.label))
    return out


async def list_pending(db: AsyncSession, campaign_id: uuid.UUID) -> list[dict]:
    """The campaign's pending suggestions, newest session first, then the
    page's title."""
    rows = (
        await db.execute(
            select(FactSuggestion, Session, LoreEntry)
            .join(Session, Session.id == FactSuggestion.session_id)
            .join(LoreEntry, LoreEntry.id == FactSuggestion.lore_entry_id)
            .where(
                FactSuggestion.campaign_id == campaign_id,
                FactSuggestion.status == PENDING,
                LoreEntry.deleted_at.is_(None),
                Session.transcript_trashed_at.is_(None),
            )
            .order_by(
                Session.number.desc().nulls_last(),
                func.lower(LoreEntry.title),
                FactSuggestion.label,
            )
        )
    ).all()
    return [suggestion_out(s, session=sess, entry=e) for s, sess, e in rows]


async def pending_for_entry(
    db: AsyncSession, campaign_id: uuid.UUID, entry_id: uuid.UUID
) -> list[dict]:
    """One page's pending suggestions (the article read, GM only): the list's
    shape without ``entry``."""
    entry = await db.get(LoreEntry, entry_id)
    rows = (
        await db.execute(
            select(FactSuggestion, Session)
            .join(Session, Session.id == FactSuggestion.session_id)
            .where(
                FactSuggestion.campaign_id == campaign_id,
                FactSuggestion.lore_entry_id == entry_id,
                FactSuggestion.status == PENDING,
                Session.transcript_trashed_at.is_(None),
            )
            .order_by(Session.number.desc().nulls_last(), FactSuggestion.label)
        )
    ).all()
    return [
        suggestion_out(s, session=sess, entry=entry, include_entry=False)
        for s, sess in rows
    ]


async def pending_count_for_session(db: AsyncSession, session_id: uuid.UUID) -> int:
    return int(
        await db.scalar(
            select(func.count())
            .select_from(FactSuggestion)
            .join(LoreEntry, LoreEntry.id == FactSuggestion.lore_entry_id)
            .join(Session, Session.id == FactSuggestion.session_id)
            .where(
                FactSuggestion.session_id == session_id,
                FactSuggestion.status == PENDING,
                LoreEntry.deleted_at.is_(None),
                Session.transcript_trashed_at.is_(None),
            )
        )
        or 0
    )


# ── The transcript's life ────────────────────────────────────────────────────
#
# A suggestion's quote and speaker are copies of the transcript, so they go
# when it goes. A pending suggestion is of no use without its quote and is
# deleted; a decided one keeps its status, label and values (they are what the
# page now says, and the counts), and loses only the copy.


async def forget_transcript(db: AsyncSession, session_ids) -> None:
    """The transcript of these sessions was destroyed (the retention sweep):
    delete their pending suggestions, blank the copies on the decided ones."""
    ids = list(session_ids)
    if not ids:
        return
    await db.execute(
        delete(FactSuggestion).where(
            FactSuggestion.session_id.in_(ids), FactSuggestion.status == PENDING
        )
    )
    await db.execute(
        update(FactSuggestion)
        .where(FactSuggestion.session_id.in_(ids))
        .values(quote=None, speaker=None, segment_seqs=None)
    )


async def forget_speakers(
    db: AsyncSession, session_id: uuid.UUID, *, seqs: set[int]
) -> int:
    """A member's words were erased from this session (#118): the suggestions
    whose quote came from any of the erased lines (their ``seq``, the rows the
    erasure redacted, whatever matched them: track owner or name) go the same
    way. Returns how many were touched."""
    if not seqs:
        return 0
    rows = (
        await db.execute(
            select(
                FactSuggestion.id, FactSuggestion.status, FactSuggestion.segment_seqs
            ).where(
                FactSuggestion.session_id == session_id,
                FactSuggestion.segment_seqs.is_not(None),
            )
        )
    ).all()
    hit = [r for r in rows if seqs & {int(x) for x in r.segment_seqs or []}]
    pending = [r.id for r in hit if r.status == PENDING]
    decided = [r.id for r in hit if r.status != PENDING]
    if pending:
        await db.execute(delete(FactSuggestion).where(FactSuggestion.id.in_(pending)))
    if decided:
        await db.execute(
            update(FactSuggestion)
            .where(FactSuggestion.id.in_(decided))
            .values(quote=None, speaker=None, segment_seqs=None)
        )
    return len(hit)


# ── Deciding ─────────────────────────────────────────────────────────────────


class FactSuggestionError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


NO_SUCH = "There is no such suggestion."
ALREADY_DECIDED = "That suggestion has already been decided."
PAGE_GONE = "That page is no longer there."
EDITED_SINCE = "This fact was changed after it was used, so it can't be undone."
NEWER_WAITING = (
    "A newer suggestion for this fact is waiting, so this one can't be restored."
)
NOT_USED = "That suggestion has not been used."
VALUE_MISSING = "A fact needs a value."
VALUE_TOO_LONG = f"A fact's value can be at most {MAX_VALUE} characters."
VALUE_NOT_A_STATUS = "Status is one of Alive, Dead, Missing or Unknown."


async def get_suggestion(
    db: AsyncSession, campaign_id: uuid.UUID, suggestion_id: uuid.UUID
) -> FactSuggestion:
    s = await db.scalar(
        select(FactSuggestion)
        .where(
            FactSuggestion.id == suggestion_id,
            FactSuggestion.campaign_id == campaign_id,
        )
        .with_for_update()
    )
    if s is None:
        raise FactSuggestionError(404, NO_SUCH)
    return s


async def _live_entry(db: AsyncSession, s: FactSuggestion) -> LoreEntry:
    entry = await db.scalar(
        select(LoreEntry)
        .where(
            LoreEntry.id == s.lore_entry_id,
            LoreEntry.campaign_id == s.campaign_id,
            LoreEntry.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if entry is None:
        raise FactSuggestionError(409, PAGE_GONE)
    return entry


def _row_index(rows: list, label: str) -> int | None:
    for i, row in enumerate(rows):
        if (
            isinstance(row, dict)
            and str(row.get("label") or "").strip().casefold() == label.casefold()
        ):
            return i
    return None


def _checked_value(label: str, raw: str | None, default: str) -> str:
    if raw is None:
        return default
    value = re.sub(r"\s+", " ", raw).strip()
    if not value:
        raise FactSuggestionError(422, VALUE_MISSING)
    if len(value) > MAX_VALUE:
        raise FactSuggestionError(422, VALUE_TOO_LONG)
    if label == STATUS_LABEL:
        fixed = clean_value(label, value)
        if fixed is None:
            raise FactSuggestionError(422, VALUE_NOT_A_STATUS)
        return fixed
    return value


async def use(
    db: AsyncSession,
    s: FactSuggestion,
    *,
    value: str | None,
    user_id: uuid.UUID,
) -> tuple[LoreEntry, dict]:
    """Write the fact as the GM's own through the ordinary page update, so
    the page's history records it (D324). Returns the page and the update's
    ``made`` (``version_id``)."""
    from app.services import lore_service

    if s.status != PENDING:
        raise FactSuggestionError(409, ALREADY_DECIDED)
    entry = await _live_entry(db, s)
    final = _checked_value(s.label, value, s.value)
    rows = [dict(r) if isinstance(r, dict) else r for r in entry.sidebar_fields or []]
    at = _row_index(rows, s.label)
    if at is None:
        s.previous_row = None
        rows.append(
            {
                "id": str(uuid.uuid4()),
                "label": s.label,
                "value": final,
                "audience": {"kind": "table"},
            }
        )
    else:
        s.previous_row = dict(rows[at])
        rows[at] = {**rows[at], "value": final}
    s.used_value = final
    s.status = USED if final == s.value else CHANGED
    s.decided_by_id = user_id
    s.decided_at = datetime.now(timezone.utc)
    made: dict = {}
    # One commit, inside the update, for the page and the suggestion.
    await lore_service.update_lore_entry(
        db, entry, {"sidebar_fields": rows}, editor_id=user_id, made=made
    )
    return entry, made


async def undo(
    db: AsyncSession, s: FactSuggestion, *, user_id: uuid.UUID
) -> tuple[LoreEntry, dict]:
    """Put the sidebar row back as it was, and the suggestion to pending.
    Refused when the fact was edited since."""
    from app.services import lore_service

    if s.status not in (USED, CHANGED):
        raise FactSuggestionError(409, NOT_USED)
    entry = await _live_entry(db, s)
    rows = [dict(r) if isinstance(r, dict) else r for r in entry.sidebar_fields or []]
    at = _row_index(rows, s.label)
    if at is None or str(rows[at].get("value") or "").strip() != (s.used_value or ""):
        raise FactSuggestionError(409, EDITED_SINCE)
    other = await db.scalar(
        select(FactSuggestion.id).where(
            FactSuggestion.session_id == s.session_id,
            FactSuggestion.lore_entry_id == s.lore_entry_id,
            func.lower(FactSuggestion.label) == s.label.lower(),
            FactSuggestion.status == PENDING,
            FactSuggestion.id != s.id,
        )
    )
    if other is not None:
        raise FactSuggestionError(409, NEWER_WAITING)
    if s.previous_row is None:
        del rows[at]
    else:
        rows[at] = dict(s.previous_row)
    s.status = PENDING
    s.used_value = None
    s.previous_row = None
    s.decided_by_id = None
    s.decided_at = None
    made: dict = {}
    await lore_service.update_lore_entry(
        db, entry, {"sidebar_fields": rows}, editor_id=user_id, made=made
    )
    return entry, made


async def dismiss(db: AsyncSession, s: FactSuggestion, *, user_id: uuid.UUID) -> None:
    if s.status != PENDING:
        raise FactSuggestionError(409, ALREADY_DECIDED)
    s.status = REJECTED
    s.decided_by_id = user_id
    s.decided_at = datetime.now(timezone.utc)
    await db.commit()
