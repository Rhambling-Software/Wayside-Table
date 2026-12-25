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
when that edit changed the reader's own view of the page: its name, pronouns,
text, facts or timeline. The version the event names is the page *before* the
edit; the page after it is the version kept by the next edit, or the live page
when there has been none. One made while the page was not shared with them is
dropped too (#1644).
"""

from __future__ import annotations

import base64
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.lore_entry import LoreEntry
from app.models.lore_entry_version import LoreEntryVersion
from app.models.wiki_event import WikiEvent
from app.services import wiki_audience, wiki_history, wiki_text
from app.services.audience_service import (
    AUDIENCE_GM,
    AUDIENCE_TABLE,
    Audience,
    Roster,
    Viewer,
)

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


async def change_audience(
    db: AsyncSession,
    entry: LoreEntry,
    audience: Audience,
    *,
    actor_id: uuid.UUID | None,
) -> None:
    """Store *audience* on a page that exists, and record a ``revealed`` event
    when that shows a GMs' page to anyone, or a page to the whole table. The
    caller commits."""
    before = entry.audience_kind or AUDIENCE_TABLE
    await wiki_audience.set_page_audience(db, entry, audience)
    if audience.kind == before or getattr(entry, "proposed_by_bot", False):
        return
    if before == AUDIENCE_GM or audience.kind == AUDIENCE_TABLE:
        await record_event(db, entry, "revealed", actor_id=actor_id)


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


def _items_as_read(
    viewer: Viewer, items: list[dict] | None, entry: LoreEntry
) -> list[tuple]:
    """Each fact or timeline row *viewer* may read, whole. Who else may read it
    is only for a GM to know, so only a GM's view changes with it."""
    return [
        (
            {
                key: value
                for key, value in item.items()
                if key not in ("id", "audience", "visibility")
                and value not in (None, "")
            },
            wiki_audience.item_audience(item, entry) if viewer.is_gm else None,
        )
        for item in wiki_audience.visible_items(viewer, items, entry)
    ]


def reader_view(
    page: LoreEntry | LoreEntryVersion,
    entry: LoreEntry,
    viewer: Viewer,
    roster: Roster | None,
) -> tuple:
    """What this reader would see of *page*, which is *entry* itself or one of
    its old versions: enough to tell whether an edit changed anything *for
    them* (§3.5's "four of the five"). ``entry.aliases`` and ``entry.owners``
    must be loaded."""
    if page is entry:
        title = wiki_audience.title_for(entry, viewer)
    else:
        title = wiki_history.version_title(viewer, page, entry)
    return (
        title,
        # Beside a name kept from a player, the old pronouns say as much as
        # the name would.
        (page.pronouns if viewer.is_gm else entry.pronouns) or None,
        wiki_text.render_for(page.body, viewer, roster),
        _items_as_read(viewer, page.sidebar_fields, entry),
        _items_as_read(viewer, page.timeline_events, entry),
    )


def encode_cursor(event: WikiEvent) -> str:
    """The last event looked at. The next page starts right after it, also
    between two events of the same moment (#1651)."""
    raw = f"{event.created_at.isoformat()} {event.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        at, event_id = raw.split(" ")
        when = datetime.fromisoformat(at)
        if when.tzinfo is None:
            raise ValueError("no time zone")
        return when, uuid.UUID(event_id)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("That cursor isn't one this list gave out.") from exc


async def _following_versions(
    db: AsyncSession, version_ids: set[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    """For each of these versions that has one, the version its page kept next."""
    if not version_ids:
        return {}
    pages = select(LoreEntryVersion.lore_entry_id).where(
        LoreEntryVersion.id.in_(version_ids)
    )
    ordered = (
        select(
            LoreEntryVersion.id,
            func.lead(LoreEntryVersion.id)
            .over(
                partition_by=LoreEntryVersion.lore_entry_id,
                order_by=(LoreEntryVersion.created_at, LoreEntryVersion.id),
            )
            .label("next_id"),
        )
        .where(LoreEntryVersion.lore_entry_id.in_(pages))
        .subquery()
    )
    rows = await db.execute(
        select(ordered.c.id, ordered.c.next_id).where(
            ordered.c.id.in_(version_ids), ordered.c.next_id.is_not(None)
        )
    )
    return {version_id: next_id for version_id, next_id in rows}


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
        conditions.append(
            tuple_(WikiEvent.created_at, WikiEvent.id) < decode_cursor(cursor)
        )
    if not viewer.is_gm:
        # A trashed page is not theirs to read at all, and neither is news of
        # its deletion.
        conditions.append(WikiEvent.kind != "deleted")
        conditions.append(LoreEntry.deleted_at.is_(None))

    rows = (
        await db.execute(
            select(WikiEvent, LoreEntry)
            .join(LoreEntry, LoreEntry.id == WikiEvent.lore_entry_id)
            .options(selectinload(LoreEntry.aliases), selectinload(LoreEntry.owners))
            .where(*conditions, wiki_audience.sql_page_visible(viewer))
            .order_by(WikiEvent.created_at.desc(), WikiEvent.id.desc())
            .limit(_CANDIDATE_LIMIT)
        )
    ).all()

    version_ids = {e.version_id for e, _ in rows if e.version_id is not None}
    following = await _following_versions(db, version_ids)
    versions: dict[uuid.UUID, LoreEntryVersion] = {}
    if version_ids:
        wanted = version_ids | set(following.values())
        for v in (
            await db.execute(
                select(LoreEntryVersion).where(LoreEntryVersion.id.in_(wanted))
            )
        ).scalars():
            versions[v.id] = v

    out: list[RecentChange] = []
    # Where the next page starts, when there may be one.
    last: WikiEvent | None = None
    more = len(rows) == _CANDIDATE_LIMIT
    for event, entry in rows:
        if len(out) >= limit:
            more = True
            break
        last = event
        if event.kind in ("updated", "renamed") and event.version_id is not None:
            version = versions.get(event.version_id)
            if version is not None:
                after = versions.get(following.get(event.version_id), entry)
                if any(
                    wiki_history.was_outside(viewer, page, entry)
                    for page in (version, after)
                    if page is not entry
                ):
                    continue
                if reader_view(version, entry, viewer, roster) == reader_view(
                    after, entry, viewer, roster
                ):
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
    # The candidate limit reached is not the end either: there may be events
    # past it that this reader can see.
    return out, (encode_cursor(last) if more and last is not None else None)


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
