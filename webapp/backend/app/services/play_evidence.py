"""The Foundry play record as evidence for the transcript and the summary (#1382).

Contract: ``docs/design/foundry-play-record.md``, "Phase A, the second half".

* **Typed chat (D358).** Public ``chat`` events become transcript lines spoken
  by ``"[typed] <name>"``, inside the recording and never filtered.
* **Grounded summaries (D359).** Each extraction window gets a "What the dice
  said" block listing the window's public, non-chat events.
* **Bookmarks (D353).** Beats within 60 seconds of a bookmark are essential, and
  quotes within 10 seconds of one lead the highlights.

Only ``public`` events ever reach this module's outputs, except bookmark times,
which carry no text: the audience rule (D360) is enforced here, once, at load.
Nothing in here logs a name, a summary or a line of chat.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign_character import CampaignCharacter
from app.models.foundry import FoundryEvent
from app.models.session import Session
from app.services.foundry_play import public_view, timeline_offset

TYPED_PREFIX = "[typed] "

#: How far from a bookmark a beat counts as the same pivotal moment (D353).
BOOKMARK_BEAT_WINDOW_S = 60
#: How far from a bookmark a quote leads the highlight candidates (D353).
BOOKMARK_QUOTE_WINDOW_S = 10

#: One block, not a document: a session's worth of rolls would otherwise crowd
#: out the transcript the window exists to carry.
DICE_LINES_MAX = 120

DICE_INSTRUCTION = (
    "What the dice said: for numbers and outcomes (a hit or a miss, damage, a "
    "save, who went down), use this block whenever it covers them. For what "
    "people said and decided, use the transcript."
)


@dataclass(frozen=True)
class PlayLine:
    """One public event placed on the recording's timeline."""

    offset_s: float
    kind: str
    actor_name: str | None
    user_name: str | None
    summary: str
    outcome: str | None = None
    text: str | None = None
    actor_document_id: str | None = None
    author_user_id: str | None = None
    author_member_id: str | None = None


@dataclass
class PlayEvidence:
    """What the pipeline may use of a session's play record. Public only."""

    lines: list[PlayLine] = field(default_factory=list)
    bookmarks_s: list[float] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.lines or self.bookmarks_s)

    @property
    def dice(self) -> list[tuple[float, str]]:
        """``(offset, line)`` for the "What the dice said" block: public events
        that are not chat or a bookmark. A bookmark's label is typed by anyone
        at the table, and this block is framed as the authority on outcomes, so
        it stays out; bookmarks act through their times (D353)."""
        return [
            (line.offset_s, dice_line(line))
            for line in self.lines
            if line.kind not in ("chat", "bookmark")
        ]


def _stamp(seconds: float) -> str:
    h, rem = divmod(max(0, int(seconds)), 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def dice_line(line: PlayLine) -> str:
    """``[00:12:03] Mira's Longsword against the bandit: 24, a critical hit``."""
    text = f"[{_stamp(line.offset_s)}] {line.summary}"
    if line.outcome and line.outcome not in text:
        text += f" ({line.outcome})"
    return text


async def load(db: AsyncSession, session: Session) -> PlayEvidence:
    """The session's public play events, ordered by time, with offsets from
    ``recording_t0`` (or ``started_at``). Events with no offset are dropped.
    GM-only events are not read at all."""
    rows = (
        (
            await db.execute(
                select(FoundryEvent)
                .where(
                    FoundryEvent.session_id == session.id,
                    FoundryEvent.audience == "public",
                )
                .order_by(FoundryEvent.at, FoundryEvent.source_id)
            )
        )
        .scalars()
        .all()
    )
    evidence = PlayEvidence()
    for row in rows:
        offset = timeline_offset(row.at, session)
        if offset is None:
            continue
        # The public form only: a creature the players can't see is "a creature"
        # here too, because players read what these outputs feed (D366).
        summary, actor_name, data = public_view(row)
        outcome = data.get("outcome")
        text = data.get("text")
        evidence.lines.append(
            PlayLine(
                offset_s=offset,
                kind=row.kind,
                actor_name=actor_name,
                user_name=row.user_name,
                summary=summary,
                outcome=outcome if isinstance(outcome, str) else None,
                text=text if isinstance(text, str) else None,
                actor_document_id=row.actor_document_id,
                author_user_id=row.author_user_id,
                author_member_id=(
                    str(row.author_member_id) if row.author_member_id else None
                ),
            )
        )
        if row.kind == "bookmark":
            evidence.bookmarks_s.append(offset)
    return evidence


# ── D358: typed chat ─────────────────────────────────────────────────────────


async def chat_owners(
    db: AsyncSession, campaign_id, evidence: PlayEvidence
) -> dict[str, str]:
    """``actor_document_id -> member user id`` for the actors the chat came
    from, through the campaign's linked characters (member sync). An actor with
    no linked character is absent: nobody can be said to own those lines."""
    ids = {
        line.actor_document_id
        for line in evidence.lines
        if line.kind == "chat" and line.actor_document_id
    }
    if not ids:
        return {}
    rows = await db.execute(
        select(CampaignCharacter.foundry_document_id, CampaignCharacter.user_id).where(
            CampaignCharacter.campaign_id == campaign_id,
            CampaignCharacter.foundry_document_id.in_(ids),
        )
    )
    return {doc: str(user) for doc, user in rows.all()}


async def author_owners(
    db: AsyncSession, campaign_id, evidence: PlayEvidence
) -> dict[str, str]:
    """``Foundry user id -> member user id`` for the people who typed the chat,
    through the Foundry users linked to members (D368). An author who is not
    linked is absent."""
    ids = {
        line.author_user_id
        for line in evidence.lines
        if line.kind == "chat" and line.author_user_id
    }
    if not ids:
        return {}
    from app.services import foundry_members

    linked = await foundry_members.linked_users(db, campaign_id)
    return {uid: str(member) for uid, member in linked.items() if uid in ids}


def typed_chat_segments(
    evidence: PlayEvidence,
    duration_seconds: float | None,
    owners: dict[str, str] | None = None,
    authors: dict[str, str] | None = None,
) -> list[dict]:
    """Segment dicts for the public chat inside the recording, one per message.

    Shaped like a transcribed segment (``start``, ``end``, ``text``,
    ``speaker``) with no ``track_owner_id``: nobody's audio owns it. Never run
    through the hallucination filter: someone typed it.
    """
    segments: list[dict] = []
    for line in evidence.lines:
        if line.kind != "chat" or not line.text or not line.text.strip():
            continue
        if line.offset_s < 0:
            continue
        if duration_seconds is not None and line.offset_s > duration_seconds:
            continue
        # The author, when linked to a member, owns the line (D368). If the
        # speaking actor belongs to a different member, the author typed as
        # someone else's character: the line is theirs, and it carries their
        # Foundry user's name, not that character's.
        by_actor = (owners or {}).get(line.actor_document_id or "")
        # Stamped at ingest, else the author's current link.
        by_author = line.author_member_id or (authors or {}).get(
            line.author_user_id or ""
        )
        owner = by_author or by_actor
        spoofed = bool(by_author and by_actor and by_author != by_actor)
        if spoofed:
            who = (line.user_name or "").strip() or "Someone"
        else:
            who = (line.actor_name or line.user_name or "").strip() or "Someone"
        segment = {
            "start": float(line.offset_s),
            "end": float(line.offset_s),
            "text": line.text.strip(),
            "speaker": f"{TYPED_PREFIX}{who}",
        }
        # The member who typed it, so erasing the member removes it like a
        # spoken line: its author's member, else the member whose linked
        # character spoke it. Neither linked: no owner.
        if owner:
            segment["track_owner_id"] = owner
        segments.append(segment)
    return segments


# ── D359: the dice block ─────────────────────────────────────────────────────


def _seconds_of(label: str | None) -> int | None:
    if not label:
        return None
    parts = label.split(":")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return None
    return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])


def attach_dice(windows: list, dice: list[tuple[float, str]]) -> list:
    """Give each window the events that fall in its stretch: from its first line
    up to the next window's first line (the first window from the start of the
    recording, the last to its end), so every event lands in exactly one.

    A window with no readable range gets none. Returns the windows, replaced.
    """
    from dataclasses import replace

    if not dice or not windows:
        return windows
    starts = [_seconds_of(getattr(w, "start_label", None)) for w in windows]
    out = []
    for i, window in enumerate(windows):
        lo = -float("inf") if i == 0 else starts[i]
        nxt = starts[i + 1] if i + 1 < len(windows) else None
        hi = float("inf") if nxt is None else nxt
        if lo is None or (i + 1 < len(windows) and nxt is None):
            out.append(window)
            continue
        mine = tuple(text for at, text in dice if lo <= at < hi)
        out.append(replace(window, dice=mine[:DICE_LINES_MAX]))
    return out


def dice_block(lines: tuple[str, ...]) -> str:
    """The prompt block, or an empty string when the window has none."""
    if not lines:
        return ""
    return "What the dice said:\n" + "\n".join(lines) + f"\n({DICE_INSTRUCTION})\n\n"


# ── D353: bookmarks ──────────────────────────────────────────────────────────


def near_a_bookmark(
    start_s: float, end_s: float, bookmarks_s: list[float], within_s: float
) -> bool:
    """True when the interval ``[start_s, end_s]`` comes within *within_s* of any
    bookmark."""
    return any(start_s - within_s <= b <= end_s + within_s for b in bookmarks_s)


_STAMP_RE = re.compile(r"\[?(\d{2}):(\d{2}):(\d{2})")


def is_bookmarked_quote(
    highlight: dict, bookmarks_s: list[float], within_s: float | None = None
) -> bool:
    """True for a quote whose stamp is within *within_s* of a bookmark."""
    if highlight.get("kind") != "quote":
        return False
    m = _STAMP_RE.match(highlight.get("timestamp_ref") or "")
    if not m:
        return False
    at = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    within = BOOKMARK_QUOTE_WINDOW_S if within_s is None else within_s
    return near_a_bookmark(at, at, bookmarks_s, within)


def bookmarked_first(
    highlights: list[dict], bookmarks_s: list[float], within_s: float | None = None
) -> list[dict]:
    """*highlights* with the quotes within *within_s* of a bookmark first, each
    group in its original order."""
    if not bookmarks_s:
        return highlights
    first = [h for h in highlights if is_bookmarked_quote(h, bookmarks_s, within_s)]
    rest = [h for h in highlights if not is_bookmarked_quote(h, bookmarks_s, within_s)]
    return first + rest


__all__ = [
    "PlayEvidence",
    "PlayLine",
    "load",
    "typed_chat_segments",
    "attach_dice",
    "dice_block",
    "bookmarked_first",
    "is_bookmarked_quote",
    "near_a_bookmark",
]
