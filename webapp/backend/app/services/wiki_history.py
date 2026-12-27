"""Which of a page's old versions a reader may have (#1644, D409).

A version holds the page as it was, so it has the audience the page had then
(``LoreEntryVersion.audience``). GMs keep the whole History. For anyone else it
starts where the page was last shared with them: the newest version they could
not have read, and everything before it, is left out, even if the page had been
open to them earlier still.

Versions from before the audience was recorded have none. One counts as shared
with a reader only when something shows they already had the page: they made it,
or they had edited it by then.

:func:`pages` turns those versions into the History a reader is shown (#1825):
the page now and each page it was, with who saved it and when.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass
from datetime import datetime

from app.models.lore_entry import LoreEntry
from app.models.lore_entry_version import LoreEntryVersion
from app.services import wiki_audience
from app.services.audience_service import Viewer


def was_outside(viewer: Viewer, version: LoreEntryVersion, entry: LoreEntry) -> bool:
    """Whether the page is known to have been closed to *viewer* then."""
    if viewer.is_gm or version.audience is None:
        return False
    return not viewer.can_see(
        wiki_audience.item_audience({"audience": version.audience}, entry)
    )


def _had_the_page(
    user_id: uuid.UUID, older: Sequence[LoreEntryVersion], entry: LoreEntry
) -> bool:
    return entry.created_by == user_id or any(v.edited_by == user_id for v in older)


def readable_versions(
    viewer: Viewer, versions: Sequence[LoreEntryVersion], entry: LoreEntry
) -> list[LoreEntryVersion]:
    """The part of *versions* (all of the page's, newest first) that *viewer*
    may read."""
    if viewer.is_gm:
        return list(versions)
    out: list[LoreEntryVersion] = []
    for i, version in enumerate(versions):
        if was_outside(viewer, version, entry):
            break
        if version.audience is None and not _had_the_page(
            viewer.user_id, versions[i:], entry
        ):
            break
        out.append(version)
    return out


def version_title(viewer: Viewer, version: LoreEntryVersion, entry: LoreEntry) -> str:
    """What the page was called then, as *viewer* may read it: a name it no
    longer goes by only if it is one of its other names they can see (a former
    name is the GMs' until they share it, #1377), else the name it has now.
    ``entry.aliases`` must be loaded."""
    if viewer.is_gm:
        return version.title
    now = wiki_audience.title_for(entry, viewer)
    if wiki_audience.is_unidentified(entry):
        return now
    names = {a.alias.casefold() for a in wiki_audience.visible_aliases(viewer, entry)}
    return version.title if version.title.casefold() in names else now


NOW = "now"
"""The id of the page as it is, which has no version row of its own."""


@dataclass
class Page:
    """The page as it was between two saves, or as it is now."""

    id: str
    source: LoreEntry | LoreEntryVersion
    saved_at: datetime | None
    saved_by: uuid.UUID | None
    ids: frozenset[str]
    """Every version that reads the same to this reader. ``id`` is the newest."""
    first: bool = False
    """The page as it was made."""
    shared: bool = False
    """The page as it was when it was shared with this reader."""
    same_as: Page | None = None
    """The newest earlier page that reads the same: a restore."""


def pages(
    viewer: Viewer,
    versions: Sequence[LoreEntryVersion],
    entry: LoreEntry,
    view: Callable[[LoreEntry | LoreEntryVersion], Hashable],
) -> list[Page]:
    """The page's History for *viewer*, newest first. *versions* is all of the
    page's, newest first, and *view* what this reader sees of one, as something
    to compare.

    A version row is the page **before** a save, and carries that save's author
    and time. So the page that save made is the next newer row (or the page
    now), and the oldest row is the page as it was made.

    Saves that changed nothing *viewer* can see aren't told: pages in a row
    that read the same are one, saved when it first read so.
    """
    readable = readable_versions(viewer, versions, entry)
    sources: list[LoreEntry | LoreEntryVersion] = [entry, *readable]
    out: list[Page] = []
    looks: list[Hashable] = []
    for i, source in enumerate(sources):
        look = view(source)
        page_id = NOW if i == 0 else str(source.id)
        first = shared = False
        if i < len(versions):
            saved_at, saved_by = versions[i].created_at, versions[i].edited_by
            if i == len(readable):
                # The last this reader may have. If the one before is known to
                # have been closed to them, this save is the one that shared it.
                # Otherwise nothing is known about it that is theirs to know.
                shared = True
                if not was_outside(viewer, versions[i], entry):
                    saved_at = saved_by = None
        else:
            first = True
            saved_at, saved_by = entry.created_at, entry.created_by
        if looks and looks[-1] == look:
            held = out[-1]
            held.saved_at, held.saved_by = saved_at, saved_by
            held.ids |= {page_id}
            held.first, held.shared = first, shared
            continue
        looks.append(look)
        out.append(
            Page(
                id=page_id,
                source=source,
                saved_at=saved_at,
                saved_by=saved_by,
                ids=frozenset({page_id}),
                first=first,
                shared=shared,
            )
        )
    newest: dict[Hashable, Page] = {}
    for page, look in zip(reversed(out), reversed(looks), strict=True):
        page.same_as = newest.get(look)
        newest[look] = page
    return out


__all__ = ["NOW", "Page", "pages", "readable_versions", "version_title", "was_outside"]
