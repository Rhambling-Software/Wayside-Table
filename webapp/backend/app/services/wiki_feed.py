"""Recent changes: one feed, filtered per reader (lane 8 PR 2b, #734, IS-051,
D60).

:func:`record_event` is called from every lore-entry write path
(``lore_service.create_lore_entry``, ``update_lore_entry``,
``delete_lore_entry`` and ``restore_lore_entry``, plus this module's own
:mod:`app.services.wiki_merge`) in the same transaction as the write itself,
so a event is never recorded for a write that then rolled back.

:func:`list_recent` is the one read: "Nobody learns that something they
cannot see has changed" (the crawl test's rule, extended here) means an event
about a page outside the reader's audience is dropped outright, a ``deleted``
event is a GM's only, and an ``updated`` or ``renamed`` event is shown only
when the reader's own rendered view of the page actually changed — the
version it names is the page *before* that edit, so this reader's view of it
then is compared against the live page's view now. One made while the page was
not shared with them is dropped too (#1644).
"""

from __future__ import annotations

import base64
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.lore_entry import LoreEntry
from app.models.lore_entry_version import LoreEntryVersion
from app.models.wiki_event import WikiEvent
from app.services import wiki_audience, wiki_history, wiki_text
from app.services.audience_service import Roster, Viewer

#: The drawing's filters (6b:1007): All, Revealed, New pages, Updated, and
#: Deleted (a GM's only). ``None`` means "All".
FILTER_KINDS: dict[str, tuple[str, ...] | None] = {
    "all": None,
    "revealed": ("revealed",),
    "new": ("created",),
    "updated": ("updated", "renamed", "merged"),
    "deleted": ("deleted",),
}

#: How many raw rows to consider per page, before per-reader filtering drops
#: some — capped rather than unbounded (a chatty campaign's feed is still one
#: query, not a table scan for a page nobody used yet).
_CANDIDATE_LIMIT = 400
DEFAULT_LIMIT = 50


async def record_event(
    db: AsyncSession,
    entry: LoreEntry,
    kind: str,
    *,
    actor_id: uuid.UUID | None,
    version_id: uuid.UUID | None = None,
    session_id: uuid.UUID | None = None,
) -> None:
    """Add one event row. The caller commits (this only ``db.add``s), so it
    lands in the same transaction as the write it describes."""
    db.add(
        WikiEvent(
            campaign_id=entry.campaign_id,
            kind=kind,
            lore_entry_id=entry.id,
            version_id=version_id,
            actor_id=actor_id,
            session_id=session_id,
        )
    )


@dataclass(frozen=True)
class RecentChange:
    id: uuid.UUID
    kind: str
    lore_entry_id: uuid.UUID
    title: str
    actor_id: uuid.UUID | None
    session_id: uuid.UUID | None
    created_at: datetime
    is_gm_only: bool
    """Whether this line is one only the GMs can read (their own GM-only
    edit, or a deletion): the drawing marks these ("the GM's own GM-only
    lines marked")."""


def reader_view(
    body: str,
    sidebar_fields: list[dict] | None,
    timeline_events: list[dict] | None,
    entry: LoreEntry,
    viewer: Viewer,
    roster: Roster | None,
) -> tuple:
    """What this reader would see of one snapshot: enough to tell whether an
    edit changed anything *for them* (§3.5's "four of the five")."""
    return (
        wiki_text.render_for(body, viewer, roster),
        tuple(
            (item.get("id"), item.get("label"), item.get("value"))
            for item in wiki_audience.visible_items(viewer, sidebar_fields, entry)
        ),
        tuple(
            (item.get("id"), item.get("label"), item.get("date"), item.get("text"))
            for item in wiki_audience.visible_items(viewer, timeline_events, entry)
        ),
    )


def encode_cursor(at: datetime) -> str:
    return base64.urlsafe_b64encode(at.isoformat().encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> datetime:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        return datetime.fromisoformat(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("That cursor isn't one this list gave out.") from exc


async def list_recent(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    viewer: Viewer,
    roster: Roster | None,
    *,
    filter: str | None = None,
    cursor: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> tuple[list[RecentChange], str | None]:
    """Up to *limit* events this reader may learn of, newest first, and the
    cursor for the next page (``None`` when there is nothing more)."""
    limit = max(1, min(limit, DEFAULT_LIMIT))
    kinds = FILTER_KINDS.get(filter or "all", None)

    conditions = [WikiEvent.campaign_id == campaign_id]
    if kinds is not None:
        conditions.append(WikiEvent.kind.in_(kinds))
    if cursor is not None:
        conditions.append(WikiEvent.created_at < decode_cursor(cursor))
    if not viewer.is_gm:
        # A trashed page is not theirs to read at all, and neither is news of
        # its deletion.
        conditions.append(WikiEvent.kind != "deleted")
        conditions.append(LoreEntry.deleted_at.is_(None))

    rows = (
        await db.execute(
            select(WikiEvent, LoreEntry)
            .join(LoreEntry, LoreEntry.id == WikiEvent.lore_entry_id)
            .where(*conditions, wiki_audience.sql_page_visible(viewer))
            .order_by(WikiEvent.created_at.desc(), WikiEvent.id.desc())
            .limit(_CANDIDATE_LIMIT)
        )
    ).all()

    version_ids = {e.version_id for e, _ in rows if e.version_id is not None}
    versions: dict[uuid.UUID, LoreEntryVersion] = {}
    if version_ids:
        for v in (
            await db.execute(
                select(LoreEntryVersion).where(LoreEntryVersion.id.in_(version_ids))
            )
        ).scalars():
            versions[v.id] = v

    out: list[RecentChange] = []
    next_cursor: datetime | None = None
    for event, entry in rows:
        if len(out) >= limit:
            next_cursor = event.created_at
            break
        if event.kind in ("updated", "renamed") and event.version_id is not None:
            version = versions.get(event.version_id)
            if version is not None:
                if wiki_history.was_outside(viewer, version, entry):
                    continue
                before = reader_view(
                    version.body,
                    version.sidebar_fields,
                    version.timeline_events,
                    entry,
                    viewer,
                    roster,
                )
                after = reader_view(
                    entry.body,
                    entry.sidebar_fields,
                    entry.timeline_events,
                    entry,
                    viewer,
                    roster,
                )
                if before == after:
                    continue
        page_audience = wiki_audience.page_audience(entry)
        out.append(
            RecentChange(
                id=event.id,
                kind=event.kind,
                lore_entry_id=entry.id,
                title=wiki_audience.title_for(entry, viewer),
                actor_id=event.actor_id,
                session_id=event.session_id,
                created_at=event.created_at,
                is_gm_only=event.kind == "deleted" or page_audience.kind == "gm",
            )
        )
    else:
        # The loop ran to the end of the candidates without filling the page.
        # If that end was the candidate cap rather than the table's own end,
        # there may be more beyond it that per-reader filtering hasn't seen
        # yet, so the next page still has somewhere to continue from.
        next_cursor = rows[-1][0].created_at if len(rows) == _CANDIDATE_LIMIT else None
    return out, (encode_cursor(next_cursor) if next_cursor is not None else None)


__all__ = [
    "DEFAULT_LIMIT",
    "FILTER_KINDS",
    "RecentChange",
    "decode_cursor",
    "encode_cursor",
    "list_recent",
    "reader_view",
    "record_event",
]
