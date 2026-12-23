"""Which of a page's old versions a reader may have (#1644, D409).

A version holds the page as it was, so it has the audience the page had then
(``LoreEntryVersion.audience``). GMs keep the whole History. For anyone else it
starts where the page was last shared with them: the newest version they could
not have read, and everything before it, is left out, even if the page had been
open to them earlier still.

Versions from before the audience was recorded have none. One counts as shared
with a reader only when something shows they already had the page: they made it,
or they had edited it by then.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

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


__all__ = ["readable_versions", "version_title", "was_outside"]
