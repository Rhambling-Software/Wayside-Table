"""A wiki page's History (#1825, D419): the list, one version as the page it
was, and what changed between any two.

Mounted under ``/api/campaigns`` with ``lore``, whose restore these pages use.
Every version is cut for the reader before it is listed, drawn or compared, so
nothing here can show, count or hint at what they are outside.
"""

import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_campaign_member
from app.database import get_db
from app.models.lore_entry import LoreEntry
from app.models.lore_entry_version import LoreEntryVersion
from app.models.user import User
from app.routers.lore_common import _article_links, _page_reader, _readable_entry
from app.services import (
    audience_service,
    lore_service,
    sheet_projection,
    wiki_audience,
    wiki_compare,
    wiki_edit,
    wiki_facts,
    wiki_history,
    wiki_links,
    wiki_text,
)
from app.services.wiki_history import NOW, Page

router = APIRouter()


class HistoryPageOut(BaseModel):
    """When one version was saved, and by whom."""

    #: ``now`` for the page as it is, else a version's id.
    id: str
    saved_at: datetime | None
    #: Null for someone who has left the campaign, and for an import.
    saved_by: str | None
    is_now: bool
    #: The page as it was made.
    is_first: bool
    #: The page as it was when it was shared with this reader.
    is_shared: bool


class ChangesOut(BaseModel):
    """What one save changed, in numbers."""

    renamed_from: str | None = None
    kind: bool = False
    pronouns: bool = False
    paragraphs_added: int = 0
    paragraphs_removed: int = 0
    paragraphs_changed: int = 0
    #: Only the spacing of the text changed.
    spacing: bool = False
    facts: int = 0
    timeline: int = 0
    #: The facts or the timeline are the same rows in another order.
    reordered: bool = False
    stats: bool = False


class HistoryRowOut(HistoryPageOut):
    #: The version before this one, which ``changes`` is measured from.
    before_id: str | None
    changes: ChangesOut | None
    #: The version this one is the same as: a restore.
    same_as: HistoryPageOut | None
    #: A GM's list: no player can see what this save changed.
    gm_only: bool


class HistoryOut(BaseModel):
    title: str
    entry_type: str
    total: int
    #: Send it back as ``if_version_id`` when restoring.
    version_id: uuid.UUID | None
    can_restore: bool
    versions: list[HistoryRowOut]


class PageThenOut(HistoryPageOut):
    title: str
    entry_type: str
    pronouns: str | None
    text: str
    sidebar_fields: list[dict]
    timeline_events: list[dict]
    links: list[dict]
    older_id: str | None
    newer_id: str | None
    version_id: uuid.UUID | None
    can_restore: bool


class WasNow(BaseModel):
    was: str | None
    now: str | None


class RowChangeOut(BaseModel):
    op: Literal["added", "removed", "changed"]
    was: dict | None
    now: dict | None
    #: What the row says is the same: its link, or who can see it, isn't.
    only_details: bool = False


class ComparisonOut(BaseModel):
    title: str
    before: HistoryPageOut
    after: HistoryPageOut
    same: bool
    name: WasNow | None
    kind: WasNow | None
    pronouns: WasNow | None
    text: list[dict]
    spacing: bool
    facts: list[RowChangeOut]
    facts_reordered: bool
    timeline: list[RowChangeOut]
    timeline_reordered: bool
    stats: bool
    version_id: uuid.UUID | None
    can_restore: bool
    #: Every version there is to choose from, newest first.
    versions: list[HistoryPageOut]


@dataclass
class _Cut:
    """One version, as its reader has it."""

    title: str
    entry_type: str
    pronouns: str | None
    text: str
    facts: list[dict]
    timeline: list[dict]
    stats: dict | None


@dataclass
class _History:
    reader: object
    entry: LoreEntry
    pages: list[Page]
    cuts: dict[str, _Cut]

    @property
    def can_restore(self) -> bool:
        """D69, as the restore itself asks."""
        reader = self.reader
        return reader.is_gm or reader.roster.plays_page(
            reader.viewer.user_id, self.entry.id
        )

    @property
    def title(self) -> str:
        return wiki_audience.title_for(self.entry, self.reader.viewer)

    def find(self, page_id: str) -> int:
        for i, page in enumerate(self.pages):
            if page_id in page.ids:
                return i
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that version. Check the link and try again.",
        )

    def cut(self, page: Page) -> _Cut:
        return self.cuts[page.id]

    def saved(self, page: Page) -> dict:
        return {
            "id": page.id,
            "saved_at": page.saved_at,
            "saved_by": self.reader.roster.name(page.saved_by),
            "is_now": page.id == NOW,
            "is_first": page.first,
            "is_shared": page.shared,
        }


def _cut(
    source: LoreEntry | LoreEntryVersion, entry: LoreEntry, viewer, roster
) -> _Cut:
    # A player's copy keeps the kind of page and the pronouns it has now: beside
    # a name kept from them, the old ones say as much as the name would.
    kept = source if viewer.is_gm else entry
    stats = source.stats if viewer.is_gm else None
    return _Cut(
        title=wiki_audience.title_for(entry, viewer)
        if source is entry
        else wiki_history.version_title(viewer, source, entry),
        entry_type=wiki_facts.type_value(kept.entry_type),
        pronouns=kept.pronouns or None,
        text=wiki_text.as_read(source.body, viewer, roster),
        facts=_rows(source.sidebar_fields, entry, viewer, roster),
        timeline=_rows(source.timeline_events, entry, viewer, roster),
        # A sheet has a history of its own. The copy of it a page keeps isn't
        # part of the page's.
        stats=None if sheet_projection.is_projection(stats) else stats,
    )


def _rows(items: list[dict] | None, entry: LoreEntry, viewer, roster) -> list[dict]:
    """The rows this reader may see. Who else may see one is for a GM."""
    out = []
    for item in wiki_audience.visible_items(viewer, items, entry):
        row = {
            k: v
            for k, v in item.items()
            if k not in ("audience", "visibility") and v not in (None, "")
        }
        if viewer.is_gm:
            row["audience"] = _plain(
                audience_service.to_wire(
                    wiki_audience.item_audience(item, entry), roster
                )
            )
        out.append(row)
    return out


def _look(cut: _Cut) -> str:
    """A version as something to compare: the same for two that read the same."""
    return json.dumps(
        [
            cut.title,
            cut.entry_type,
            cut.pronouns,
            cut.text,
            [_without_id(r) for r in cut.facts],
            [_without_id(r) for r in cut.timeline],
            cut.stats,
        ],
        sort_keys=True,
    )


def _plain(value) -> dict:
    return json.loads(json.dumps(value, default=str))


async def _history(
    db: AsyncSession, campaign_id: uuid.UUID, entry_id: uuid.UUID, user: User
) -> _History:
    """The page's History for *user*: whoever may edit the page (D69), from
    where it was last shared with them (D409)."""
    reader = await _page_reader(db, campaign_id, user.id)
    entry = await _readable_entry(db, campaign_id, entry_id, reader)
    if not reader.is_gm and reader.right(entry) != wiki_edit.EDIT:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can't see this page's history.",
        )

    versions = await lore_service.list_lore_versions(db, entry_id)
    cuts: dict[int, _Cut] = {}

    def look(source) -> str:
        cuts[id(source)] = _cut(source, entry, reader.viewer, reader.roster)
        return _look(cuts[id(source)])

    pages = wiki_history.pages(reader.viewer, versions, entry, look)
    return _History(reader, entry, pages, {p.id: cuts[id(p.source)] for p in pages})


def _reordered(old: list[dict], new: list[dict], changed: list[dict]) -> bool:
    """Whether the rows both hold are in another order."""
    if changed:
        return False
    return [r.get("id") for r in old] != [r.get("id") for r in new] and [
        _without_id(r) for r in old
    ] != [_without_id(r) for r in new]


def _without_id(row: dict) -> dict:
    return {k: v for k, v in row.items() if k != "id"}


def _compare(a: _Cut, b: _Cut, budget: wiki_compare.Budget | None = None) -> dict:
    """What differs between two versions, both cut for one reader."""

    def pair(was, now) -> dict | None:
        return None if was == now else {"was": was, "now": now}

    text = wiki_compare.compare_text(a.text, b.text, budget)
    changed = any(s["op"] != wiki_compare.SAME for s in text)
    facts = wiki_compare.compare_items(a.facts, b.facts, name="label", value="value")
    timeline = wiki_compare.compare_items(
        a.timeline, b.timeline, name="title", value="details"
    )
    return {
        "name": pair(a.title, b.title),
        "kind": pair(a.entry_type, b.entry_type),
        "pronouns": pair(a.pronouns, b.pronouns),
        "text": text if changed else [],
        # The words and their blocks are the same and the text isn't.
        "spacing": not changed and a.text != b.text,
        "facts": facts,
        "facts_reordered": _reordered(a.facts, b.facts, facts),
        "timeline": timeline,
        "timeline_reordered": _reordered(a.timeline, b.timeline, timeline),
        "stats": a.stats != b.stats,
    }


def _changes(diff: dict) -> dict:
    counts = wiki_compare.tally(diff["text"])
    return {
        "renamed_from": diff["name"]["was"] if diff["name"] else None,
        "kind": diff["kind"] is not None,
        "pronouns": diff["pronouns"] is not None,
        "paragraphs_added": counts[wiki_compare.ADDED],
        "paragraphs_removed": counts[wiki_compare.REMOVED],
        "paragraphs_changed": counts[wiki_compare.CHANGED],
        "spacing": diff["spacing"],
        "facts": len(diff["facts"]),
        "timeline": len(diff["timeline"]),
        "reordered": diff["facts_reordered"] or diff["timeline_reordered"],
        "stats": diff["stats"],
    }


def _players_see_no_change(history: _History, page: Page, before: Page) -> bool:
    """A GM's row: whether every player who can open the page reads the same
    before and after this save. Never said of a page only the GMs can open,
    where it is true of every row."""
    entry, roster = history.entry, history.reader.roster
    asked = False
    for person in roster.people.values():
        if person.is_gm:
            continue
        viewer = roster.viewer(person.user_id)
        if not wiki_audience.can_see_page(viewer, entry):
            continue
        asked = True
        now, was = (
            _look(_cut(p.source, entry, viewer, roster)) for p in (page, before)
        )
        if now != was:
            return False
    return asked


@router.get(
    "/{campaign_id}/lore/{entry_id}/history",
    response_model=HistoryOut,
)
async def list_page_history(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    limit: int = Query(30, ge=1, le=500),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """The page's versions, newest first, starting with the page as it is:
    when each was saved, by whom, and what that save changed.

    For whoever may edit the page. A save that changed nothing this reader can
    see is left out, and a player's list starts where the page was last shared
    with them (D409).
    """
    history = await _history(db, campaign_id, entry_id, current_user)
    budget = wiki_compare.Budget()
    rows = []
    for i, page in enumerate(history.pages[:limit]):
        before = history.pages[i + 1] if i + 1 < len(history.pages) else None
        rows.append(
            {
                **history.saved(page),
                "before_id": before.id if before else None,
                "changes": _changes(
                    _compare(history.cut(before), history.cut(page), budget)
                )
                if before
                else None,
                "same_as": history.saved(page.same_as) if page.same_as else None,
                "gm_only": bool(before)
                and history.reader.is_gm
                and _players_see_no_change(history, page, before),
            }
        )
    return {
        "title": history.title,
        "entry_type": wiki_facts.type_value(history.entry.entry_type),
        "total": len(history.pages),
        "version_id": history.entry.version_id,
        "can_restore": history.can_restore,
        "versions": rows,
    }


# Before ``/history/{page_id}``, which would take "compare" for an id.
@router.get(
    "/{campaign_id}/lore/{entry_id}/history/compare",
    response_model=ComparisonOut,
)
async def compare_page_versions(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    before: str = Query(max_length=40),
    after: str = Query(NOW, max_length=40),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """What changed from one version to another. Either may be ``now``, and
    they may be given in either order of age."""
    history = await _history(db, campaign_id, entry_id, current_user)
    old = history.pages[history.find(before)]
    new = history.pages[history.find(after)]
    diff = _compare(history.cut(old), history.cut(new))
    return {
        "title": history.title,
        "before": history.saved(old),
        "after": history.saved(new),
        "same": not any(diff.values()),
        **diff,
        "version_id": history.entry.version_id,
        "can_restore": history.can_restore,
        "versions": [history.saved(p) for p in history.pages],
    }


@router.get(
    "/{campaign_id}/lore/{entry_id}/history/{page_id}",
    response_model=PageThenOut,
)
async def read_page_version(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    page_id: str,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """One version as the page it was: its name, text, facts and timeline, and
    the versions before and after it. Its links go where they would today."""
    history = await _history(db, campaign_id, entry_id, current_user)
    at = history.find(page_id)
    page = history.pages[at]
    cut = history.cut(page)
    names = await wiki_links.load_names(db, campaign_id)
    return {
        **history.saved(page),
        "title": cut.title,
        "entry_type": cut.entry_type,
        "pronouns": cut.pronouns,
        "text": cut.text,
        "sidebar_fields": cut.facts,
        "timeline_events": cut.timeline,
        "links": await _article_links(
            db,
            campaign_id,
            SimpleNamespace(text=cut.text, sidebar_fields=cut.facts),
            history.reader.viewer,
            names,
        ),
        "older_id": history.pages[at + 1].id if at + 1 < len(history.pages) else None,
        "newer_id": history.pages[at - 1].id if at else None,
        "version_id": history.entry.version_id,
        "can_restore": history.can_restore,
    }
