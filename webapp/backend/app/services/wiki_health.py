"""Wiki health: five lists a GM can act on (lane 8 PR 2b, #734, IS-055 to
IS-060).

GM-only (``GET /campaigns/{id}/wiki/health``), so nothing here filters by
audience — a GM reads every page. Each list is capped; a campaign with more
than the cap has bigger problems than this page can show at once.

* **Wanted** — a link whose target doesn't exist yet (``lore_links.to_entry_id
  IS NULL``), grouped by the name it wants, with how many pages want it.
* **Unlinked mentions** — a page's title or alias appearing as plain text in
  another page's visible body, with no ``[[link]]`` already there. Read both
  ways: ``A mentions B`` and ``B mentions A`` are two different findings.
  :func:`link_mention` (``POST ...lore/{id}/link-mention``, D301) makes the
  link a row's "Link it" stands for, using the very same matcher
  (:func:`find_mention` over :func:`_bare_text`) so the two cannot disagree.
* **Possible duplicates** — two pages whose titles (or a title and an alias)
  are the same once normalised, or close enough (:func:`difflib.SequenceMatcher`)
  to be worth a look.
* **Orphans** — a live page nothing links to.
* **Stale** — a page last edited before a session it appeared in: the story
  moved past it without anyone going back to update it.
"""

from __future__ import annotations

import difflib
import re
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.lore_entry import (
    LoreEntry,
    LoreEntryAlias,
    LoreLink,
    LoreSessionAppearance,
)
from app.models.lore_entry_version import LoreEntryVersion
from app.models.session import Session
from app.services import wiki_links, wiki_text

#: Above this many live pages, a duplicate scan (O(n^2) over titles) is
#: skipped rather than made to pay for itself with a slow request; the GM
#: still gets every other list.
_DUPLICATE_SCAN_CAP = 400
#: A near-duplicate needs at least this close a match to be worth a look.
_DUPLICATE_RATIO = 0.85
#: How many rows each list returns at most.
_LIST_CAP = 100

_WORD = re.compile(r"\w+")


@dataclass
class HealthReport:
    wanted: list[dict] = field(default_factory=list)
    unlinked_mentions: list[dict] = field(default_factory=list)
    possible_duplicates: list[dict] = field(default_factory=list)
    orphans: list[dict] = field(default_factory=list)
    stale: list[dict] = field(default_factory=list)


def _page_out(entry: LoreEntry) -> dict:
    return {
        "id": str(entry.id),
        "title": entry.title,
        "entry_type": getattr(entry.entry_type, "value", entry.entry_type),
    }


async def _live_pages(db: AsyncSession, campaign_id: uuid.UUID) -> list[LoreEntry]:
    return list(
        (
            await db.execute(
                select(LoreEntry)
                .where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.deleted_at.is_(None),
                    LoreEntry.proposed_by_bot.is_(False),
                )
                .order_by(LoreEntry.title, LoreEntry.id)
            )
        )
        .scalars()
        .all()
    )


async def _wanted(db: AsyncSession, campaign_id: uuid.UUID) -> list[dict]:
    rows = (
        await db.execute(
            select(LoreLink.to_title, LoreLink.to_key, LoreLink.from_entry_id)
            .join(LoreEntry, LoreEntry.id == LoreLink.from_entry_id)
            .where(
                LoreLink.campaign_id == campaign_id,
                LoreLink.to_entry_id.is_(None),
                LoreEntry.deleted_at.is_(None),
                LoreEntry.proposed_by_bot.is_(False),
            )
        )
    ).all()
    by_key: dict[str, dict] = {}
    for row in rows:
        item = by_key.setdefault(
            row.to_key, {"title": row.to_title, "wanted_by": set()}
        )
        item["wanted_by"].add(row.from_entry_id)
    out = [
        {
            "title": item["title"],
            "wanted_by": [str(i) for i in sorted(item["wanted_by"], key=str)],
            "count": len(item["wanted_by"]),
        }
        for item in by_key.values()
    ]
    out.sort(key=lambda r: (-r["count"], r["title"].casefold()))
    return out[:_LIST_CAP]


async def _orphans(
    db: AsyncSession, campaign_id: uuid.UUID, pages: list[LoreEntry]
) -> list[dict]:
    linked = set(
        (
            await db.execute(
                select(LoreLink.to_entry_id.distinct()).where(
                    LoreLink.campaign_id == campaign_id,
                    LoreLink.to_entry_id.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    return [_page_out(p) for p in pages if p.id not in linked][:_LIST_CAP]


def _blank(m: re.Match) -> str:
    return " " * len(m.group(0))


#: Where a name is not a bare mention: a web link's address, a bare address, a
#: footnote's label, a heading's anchor. Every run is **bounded** (a member
#: writes this text, and an unmatched opener must not scan to the end of the
#: line for every opener after it): a construct longer than its bound is not
#: recognised, so a name inside it counts as a bare mention.
_WEB_TARGET = re.compile(r"(?<=\])\([^)\n]{0,200}\)")
_BARE_URL = re.compile(r"https?://\S{1,500}", re.IGNORECASE)
_FOOTNOTE_LABEL = re.compile(r"\[\^[^\]\n]{0,100}\]")
_HEADING_ANCHOR = re.compile(r"\{#[^}\n]{0,100}\}")
_CODE = re.compile(r"(?<!`)(`{1,8})(?!`)[^`\n]{0,500}?(?<!`)\1(?!`)")
_EOL = re.compile(r"(\r\n|\r|\n)")
#: A page longer than this is not searched at all, and a line longer than the
#: second is not searched either (it is no prose): the work stays linear.
_BODY_SCAN_CAP = 500_000
_LINE_SCAN_CAP = 10_000


def _bare_text(body: str | None) -> str:
    """*body* with everything that is not a bare mention blanked to spaces,
    **the same length** and with the same line breaks, so a position found in
    it is a position in the stored text.

    Blanked: ``:::`` marker lines (text inside a block stays), fenced code,
    inline code, ``[[links]]`` and ``![[embeds]]``, a web link's address, a
    bare address, a footnote's ``[^label]`` and a heading's ``{#anchor}``.
    A page over ``_BODY_SCAN_CAP`` characters, or a line over
    ``_LINE_SCAN_CAP``, is blanked whole: nothing in it is a mention.
    """
    body = body or ""
    if len(body) > _BODY_SCAN_CAP:
        return _EOL.sub(lambda m: m.group(0), re.sub(r"[^\r\n]", " ", body))
    parts = _EOL.split(body)
    lines = parts[0::2]
    fenced = wiki_text._fenced(lines)
    for i, line in enumerate(lines):
        if (
            fenced[i]
            or len(line) > _LINE_SCAN_CAP
            or wiki_text.MARKER.match(line)
        ):
            lines[i] = " " * len(line)
            continue
        line = _CODE.sub(_blank, line)
        line = wiki_links.LINK.sub(_blank, line)
        for pattern in (_WEB_TARGET, _BARE_URL, _FOOTNOTE_LABEL, _HEADING_ANCHOR):
            line = pattern.sub(_blank, line)
        lines[i] = line
    parts[0::2] = lines
    return "".join(parts)


def _matches(text: str, name: str):
    """The first place *name* appears as its own word(s) in *text*, ignoring
    case, as a one-item iterator (or none)."""
    if not name.strip():
        return iter(())
    pattern = r"(?<!\w)" + re.escape(name.strip()) + r"(?!\w)"
    found = re.search(pattern, text, re.IGNORECASE)
    return iter(() if found is None else (found,))


def _mentions(text: str, name: str) -> bool:
    """Whether *name* appears as its own word(s) in *text*, ignoring case."""
    return next(_matches(text, name), None) is not None


def find_mention(text: str, names: list[str]) -> list[re.Match]:
    """The first bare mention of each of *names* in *text* (already
    :func:`_bare_text`), earliest first, the longer name first where two start
    together. One per name is enough: whether a mention can be written as a
    link depends on the name, not on the place."""
    found = [m for name in names for m in _matches(text, name)]
    found.sort(key=lambda m: (m.start(), -(m.end() - m.start())))
    return found


async def _unlinked_mentions(
    db: AsyncSession, campaign_id: uuid.UUID, pages: list[LoreEntry]
) -> list[dict]:
    if len(pages) > _DUPLICATE_SCAN_CAP:
        return []
    names: dict[uuid.UUID, list[str]] = {p.id: [p.title] for p in pages}
    for alias in (
        await db.execute(
            select(LoreEntryAlias.lore_entry_id, LoreEntryAlias.alias).where(
                LoreEntryAlias.lore_entry_id.in_([p.id for p in pages])
            )
        )
    ).all():
        names.setdefault(alias.lore_entry_id, []).append(alias.alias)

    already_linked: set[tuple[uuid.UUID, uuid.UUID]] = set(
        (r.from_entry_id, r.to_entry_id)
        for r in (
            await db.execute(
                select(LoreLink.from_entry_id, LoreLink.to_entry_id).where(
                    LoreLink.campaign_id == campaign_id,
                    LoreLink.to_entry_id.is_not(None),
                )
            )
        ).all()
    )

    out: list[dict] = []
    for mentioner in pages:
        # The body with everything that is not a bare mention blanked (an
        # existing [[link]], code, a marker line, an address), so a name
        # spelled there isn't flagged; :func:`link_mention` reads it the same.
        haystack = _bare_text(mentioner.body)
        for target in pages:
            if target.id == mentioner.id:
                continue
            if (mentioner.id, target.id) in already_linked:
                continue
            if any(_mentions(haystack, name) for name in names.get(target.id, [])):
                out.append(
                    {
                        "from": _page_out(mentioner),
                        "to": _page_out(target),
                    }
                )
                if len(out) >= _LIST_CAP:
                    return out
    return out


async def _possible_duplicates(pages: list[LoreEntry]) -> list[dict]:
    if len(pages) > _DUPLICATE_SCAN_CAP:
        return []
    seen: set[frozenset[uuid.UUID]] = set()
    out: list[dict] = []
    for i, a in enumerate(pages):
        key_a = wiki_links.key(a.title)
        for b in pages[i + 1 :]:
            key_b = wiki_links.key(b.title)
            pair = frozenset({a.id, b.id})
            if pair in seen:
                continue
            if key_a == key_b:
                ratio = 1.0
            else:
                ratio = difflib.SequenceMatcher(None, key_a, key_b).ratio()
                if ratio < _DUPLICATE_RATIO:
                    continue
            seen.add(pair)
            out.append({"a": _page_out(a), "b": _page_out(b), "exact": key_a == key_b})
            if len(out) >= _LIST_CAP:
                return out
    return out


async def _stale(
    db: AsyncSession, campaign_id: uuid.UUID, pages: list[LoreEntry]
) -> list[dict]:
    if not pages:
        return []
    appearances = (
        await db.execute(
            select(
                LoreSessionAppearance.lore_entry_id,
                Session.id,
                Session.number,
                Session.confirmed_time,
                Session.created_at,
            )
            .join(Session, Session.id == LoreSessionAppearance.session_id)
            .where(
                LoreSessionAppearance.lore_entry_id.in_([p.id for p in pages]),
                Session.campaign_id == campaign_id,
            )
        )
    ).all()
    latest: dict[uuid.UUID, tuple] = {}
    for row in appearances:
        at = row.confirmed_time or row.created_at
        current = latest.get(row.lore_entry_id)
        if current is None or at > current[0]:
            latest[row.lore_entry_id] = (at, row.number)
    out = []
    for p in pages:
        seen = latest.get(p.id)
        if seen is None:
            continue
        at, number = seen
        if at > p.updated_at:
            out.append({**_page_out(p), "appeared_in_session": number})
    out.sort(key=lambda r: -r["appeared_in_session"])
    return out[:_LIST_CAP]


async def report(db: AsyncSession, campaign_id: uuid.UUID) -> HealthReport:
    pages = await _live_pages(db, campaign_id)
    return HealthReport(
        wanted=await _wanted(db, campaign_id),
        unlinked_mentions=await _unlinked_mentions(db, campaign_id, pages),
        possible_duplicates=await _possible_duplicates(pages),
        orphans=await _orphans(db, campaign_id, pages),
        stale=await _stale(db, campaign_id, pages),
    )


__all__ = ["HealthReport", "report"]


# -- "Link it" (D301) ---------------------------------------------------------


class LinkMentionError(Exception):
    """Why a mention was not linked; ``status`` is the HTTP answer."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


MENTION_GONE = "That mention is gone; the page has changed."
_NOT_IN_A_LINK = re.compile(r"[\[\]|#\n\r]")


@dataclass
class LinkedMention:
    mentioner: LoreEntry
    target: LoreEntry
    written: str
    version_id: uuid.UUID
    """The page's version now (its ``version_id``)."""
    undo_version_id: uuid.UUID
    """The snapshot of the page as it was: ``.../versions/{id}/restore``."""


def _link_text(
    names: wiki_links.NameIndex, target: LoreEntry, matched: str, aliases: list[str]
) -> str | None:
    """The link to write for *matched*, in the form that reaches *target*:
    its title, else (a title two pages share) an alias that is only its own.
    ``[[Title]]`` when *matched* reads exactly as that; else
    ``[[Title|matched]]``, so the sentence keeps its own words."""
    for name in [target.title, *aliases]:
        if _NOT_IN_A_LINK.search(name) or _NOT_IN_A_LINK.search(matched):
            continue
        if names.resolve(wiki_links.key(name)) != target.id:
            continue
        return f"[[{name}]]" if name == matched else f"[[{name}|{matched}]]"
    return None


async def link_mention(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    from_id: uuid.UUID,
    to_id: uuid.UUID,
    *,
    editor_id: uuid.UUID,
) -> LinkedMention:
    """Link the first bare mention of *to_id* in *from_id*'s text, as that
    editor's ordinary edit (:func:`lore_service.update_lore_entry`: version,
    link index, Recent changes, summary). GM-only; the caller checks that."""
    from app.services import lore_service

    if from_id == to_id:
        raise LinkMentionError(404, "Lore entry not found")
    await db.execute(
        select(LoreEntry.id).where(LoreEntry.id == from_id).with_for_update()
    )
    mentioner = await lore_service.get_lore_entry(db, from_id, campaign_id, fresh=True)
    target = await lore_service.get_lore_entry(db, to_id, campaign_id)
    if (
        mentioner is None
        or target is None
        or mentioner.proposed_by_bot
        or target.proposed_by_bot
    ):
        raise LinkMentionError(404, "Lore entry not found")

    already = await db.scalar(
        select(LoreLink.id)
        .where(
            LoreLink.campaign_id == campaign_id,
            LoreLink.from_entry_id == mentioner.id,
            LoreLink.to_entry_id == target.id,
        )
        .limit(1)
    )
    if already is not None:
        raise LinkMentionError(409, MENTION_GONE)

    body = mentioner.body or ""
    aliases = list(
        (
            await db.execute(
                select(LoreEntryAlias.alias).where(
                    LoreEntryAlias.lore_entry_id == target.id
                )
            )
        )
        .scalars()
        .all()
    )
    names = await wiki_links.load_names(db, campaign_id)
    haystack = _bare_text(body)
    mentions = find_mention(haystack, [target.title, *aliases])
    chosen: tuple[int, int, str] | None = None
    for m in mentions:
        written = _link_text(names, target, body[m.start() : m.end()], aliases)
        if written is not None:
            chosen = (m.start(), m.end(), written)
            break
    if chosen is None:
        if mentions:
            raise LinkMentionError(
                422,
                "That name means more than one page, so it can't be linked "
                "from here. Link it in the editor.",
            )
        raise LinkMentionError(409, MENTION_GONE)
    start, end, written = chosen

    updated = await lore_service.update_lore_entry(
        db,
        mentioner,
        {"body": body[:start] + written + body[end:]},
        editor_id=editor_id,
    )
    snapshot = await db.scalar(
        select(LoreEntryVersion.id)
        .where(LoreEntryVersion.lore_entry_id == mentioner.id)
        .order_by(LoreEntryVersion.created_at.desc())
        .limit(1)
    )
    return LinkedMention(
        mentioner=updated,
        target=target,
        written=written,
        version_id=updated.version_id,
        undo_version_id=snapshot,
    )
