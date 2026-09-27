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

from app.models.lore_entry import LoreEntry, LoreEntryAlias, LoreLink, LoreSessionAppearance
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


def _mentions(text: str, name: str) -> bool:
    """Whether *name* appears as its own word(s) in *text*, ignoring case."""
    if not name.strip():
        return False
    pattern = r"(?<!\w)" + re.escape(name.strip()) + r"(?!\w)"
    return re.search(pattern, text, re.IGNORECASE) is not None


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
        # The visible body, with existing [[links]] removed so a name spelled
        # inside one isn't also flagged as a bare mention of the same page.
        haystack = wiki_links.LINK.sub(" ", wiki_text.strip_markers(mentioner.body))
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
            out.append(
                {"a": _page_out(a), "b": _page_out(b), "exact": key_a == key_b}
            )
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
