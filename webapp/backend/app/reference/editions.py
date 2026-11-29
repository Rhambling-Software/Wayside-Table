"""Which D&D 5e rules a pack or an entry belongs to (D371).

A GM chooses per campaign whether the game uses the 2024 rules (SRD 5.2.1,
Open5e's ``srd-2024`` document) or the 2014 rules (SRD 5.1, ``srd-2014``).
Content is never blocked by edition: it is labelled, and where the same thing
exists in both, the campaign's edition comes first.

A pack's edition is read from the documents it came from: the starter's
manifest names them in ``source.documents``; an Open5e upload keeps each
record's ``extra.document_key``.
"""

from __future__ import annotations

import uuid
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

#: The campaign setting's values, and the Open5e document each one means.
EDITION_DOCUMENTS: dict[str, str] = {"2024": "srd-2024", "2014": "srd-2014"}
DOCUMENT_EDITIONS: dict[str, str] = {v: k for k, v in EDITION_DOCUMENTS.items()}

DEFAULT_EDITION = "2024"


def campaign_edition(campaign: Any) -> str:
    """The campaign's 5e rules, ``"2024"`` when it has none set."""
    value = getattr(campaign, "dnd5e_rules", None)
    return value if value in EDITION_DOCUMENTS else DEFAULT_EDITION


def edition_of(documents: Iterable[str | None]) -> str | None:
    """``"2024"``, ``"2014"``, ``"mixed"``, or None when no SRD is among them."""
    editions = {DOCUMENT_EDITIONS[d] for d in documents if d in DOCUMENT_EDITIONS}
    if not editions:
        return None
    if len(editions) > 1:
        return "mixed"
    return editions.pop()


def preferred_documents(edition: str | None) -> tuple[str, ...]:
    """The SRD documents best first: the campaign's edition, then the other."""
    first = EDITION_DOCUMENTS.get(edition or DEFAULT_EDITION, "srd-2024")
    return (first,) + tuple(d for d in EDITION_DOCUMENTS.values() if d != first)


def _source_documents(source: Any) -> list[str] | None:
    documents = (source or {}).get("documents") if isinstance(source, dict) else None
    if isinstance(documents, list):
        return [d for d in documents if isinstance(d, str)]
    return None


async def pack_editions(db: AsyncSession, packs: list[Any], dnd5e_ids: set) -> dict:
    """``{pack id: edition or None}`` for the 5e packs among *packs*.

    A pack whose source names its documents is read from there; the rest are
    read from their entries' ``extra.document_key`` in one query.
    """
    from app.models.reference_entry import ReferenceEntry

    result: dict[uuid.UUID, str | None] = {}
    unknown: list[uuid.UUID] = []
    for pack in packs:
        if pack.system_id not in dnd5e_ids:
            continue
        documents = _source_documents(pack.source)
        if documents:
            result[pack.id] = edition_of(documents)
        else:
            unknown.append(pack.id)
    if unknown:
        key = ReferenceEntry.extra["document_key"].astext
        rows = (
            await db.execute(
                select(ReferenceEntry.pack_id, key)
                .where(ReferenceEntry.pack_id.in_(unknown))
                .distinct()
            )
        ).all()
        found: dict[uuid.UUID, list[str]] = {}
        for pack_id, document in rows:
            found.setdefault(pack_id, []).append(document)
        for pack_id in unknown:
            result[pack_id] = edition_of(found.get(pack_id, []))
    return result
