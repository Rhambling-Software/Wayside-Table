"""A rule's link to its rules pack in a campaign's export, and back in on
import (#1070; export schema 19).

Four of a campaign's rows point at a record of a content pack: a shelf
**card**, a **pin** and a **prep item** of kind ``rule``
(``reference_entry_id``), and a wiki **page** made from a record with "Make it
ours" (``source_reference_entry_id``). Each keeps its own copy of what it
needs (a card's snapshot, a page's text), so it reads without the record; the
link is what lets it open the record again, and what tells a pin that a shelf
already has its rule.

Before schema 19 the link did not travel, and every one of the four came back
standing alone. A database id means nothing on another server, so the file
names the record the way a person would: **which pack, and which record in
it**.

**What the file says** (``rule_ref`` on a card, a pin and a prep item;
``based_on_rule`` on a page)::

    {"pack": {"key": "amberwake-bestiary", "scope": "instance",
              "system_key": "dnd5e", "version": "1.2", "sha256": "…"},
     "kind": "creature", "slug": "tide-drowner"}

* ``pack.key`` with ``pack.scope`` is the pack: an instance's packs have one
  key each (``uq_content_packs_instance_key``), and a pack loaded again from
  the same source takes the same key (``reference.import_service.persist``).
* ``kind`` with ``slug`` is the record in it (``uq_reference_entries_slug``).
  Both survive a pack being loaded again, which the record's id does not.
* ``version`` is what the pack calls itself, which many formats do not say,
  and ``sha256`` is the hash of the file it was loaded from. Together they
  say whether the pack here is the same one. Neither is needed to find it.

No id is written, and none is read.

**What an import does with it.** The pack is looked for among this server's
**instance** packs that are **in use**: the ones every campaign may search
(``reference.search_service``). Then:

* the pack is here and has a record of that kind and slug: the link is made
  again, whether the pack is the same version or another;
* the pack is here and has no such record (another version dropped or renamed
  it): the row stands alone;
* the pack is not here: the row stands alone.

"Not here" is also a pack that is **disabled** or still loading, one of
another game system than the file names, one named by a rightsholder's
**notice that nobody has decided yet** (received or being reviewed: the
operator has been told and has not answered, and an import is not the moment
to add new links to it), and a **campaign's own** pack, which does not travel
with the campaign. The answer does not say which, so it never says that a
pack an admin took down exists.

A reference that is not this shape (a missing part, text where an object
belongs, a name too long, text the database cannot compare) is no reference:
the row stands alone and the import goes on. Nothing of a reference is ever
stored. It is only compared with what this server holds.

A row that stands alone is whole: it is what every imported rule was before
schema 19, and what a card is on its own server after its pack is removed.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.content_notice import ContentNotice
from app.models.content_pack import ContentPack
from app.models.game_system import GameSystem
from app.models.reference_entry import ReferenceEntry
from app.reference.adapters.base import KINDS
from app.services import archive_json

#: The key a card, a pin and a prep item carry their reference under.
CARD_REF = "rule_ref"
#: The key a page made from a record carries its reference under.
PAGE_REF = "based_on_rule"

#: The longest a name in a reference may be. A pack's key and a record's slug
#: are slugs of at most 120 characters (``reference.slugs``); a version is a
#: few. Longer than these is not a reference this server could have written.
KEY_MAX = 200
SLUG_MAX = 200
VERSION_MAX = 100
SYSTEM_KEY_MAX = 100
SHA256_LENGTH = 64

#: The most different records one import looks for. A campaign with every
#: record of a large bestiary on its shelves is under it; past it the rest
#: stand alone, so a file cannot make the import ask for ever.
REFS_MAX = 5000
_CHUNK = 500

#: Why a row stands alone, as the answer counts them.
NO_PACK = "no_pack"
NO_ENTRY = "no_entry"

#: A notice nobody has decided: see the module's "Not here".
UNDECIDED_NOTICE = ("received", "reviewing")


@dataclass(frozen=True)
class Ref:
    """One reference, read and bounded. Hashable: the same record is looked
    for once however many rows name it."""

    pack_key: str
    scope: str
    system_key: str
    version: str | None
    sha256: str | None
    kind: str
    slug: str


@dataclass(frozen=True)
class Found:
    """The record a reference names, on this server."""

    entry_id: uuid.UUID
    pack_id: uuid.UUID
    #: The pack here is not known to be the one the file was made with.
    other_version: bool


def _name(value: Any, longest: int) -> str | None:
    if not isinstance(value, str) or not value or len(value) > longest:
        return None
    try:
        archive_json.check(value, "a rule's reference")
    except archive_json.Refused:
        return None
    return value


def read(raw: Any) -> Ref | None:
    """The file's reference, or None for anything that is not one."""
    if not isinstance(raw, dict) or not isinstance(raw.get("pack"), dict):
        return None
    pack = raw["pack"]
    pack_key = _name(pack.get("key"), KEY_MAX)
    system_key = _name(pack.get("system_key"), SYSTEM_KEY_MAX)
    slug = _name(raw.get("slug"), SLUG_MAX)
    kind = raw.get("kind")
    scope = pack.get("scope")
    if (
        pack_key is None
        or system_key is None
        or slug is None
        or not isinstance(kind, str)
        or kind not in KINDS
        or not isinstance(scope, str)
        or scope not in ("instance", "campaign")
    ):
        return None
    version = pack.get("version")
    if version is not None:
        version = _name(version, VERSION_MAX)
        if version is None:
            return None
    sha256 = pack.get("sha256")
    if sha256 is not None:
        sha256 = _name(sha256, SHA256_LENGTH)
        if sha256 is None or len(sha256) != SHA256_LENGTH:
            return None
    return Ref(
        pack_key=pack_key,
        scope=scope,
        system_key=system_key,
        version=version,
        sha256=sha256.lower() if sha256 else None,
        kind=kind,
        slug=slug,
    )


def _sha256(pack: ContentPack) -> str | None:
    value = (pack.source or {}).get("sha256") if isinstance(pack.source, dict) else None
    return value.lower() if isinstance(value, str) and value else None


# ── Export ───────────────────────────────────────────────────────────────────


async def refs_out(
    db: AsyncSession, entry_ids: Iterable[uuid.UUID | None]
) -> dict[uuid.UUID, dict]:
    """Each record's reference as the file writes it, by the record's id."""
    wanted = list({i for i in entry_ids if i is not None})
    out: dict[uuid.UUID, dict] = {}
    for start in range(0, len(wanted), _CHUNK):
        rows = await db.execute(
            select(ReferenceEntry.id, ReferenceEntry.kind, ReferenceEntry.slug)
            .add_columns(ContentPack, GameSystem.key)
            .join(ContentPack, ContentPack.id == ReferenceEntry.pack_id)
            .join(GameSystem, GameSystem.id == ContentPack.system_id)
            .where(ReferenceEntry.id.in_(wanted[start : start + _CHUNK]))
        )
        for entry_id, kind, slug, pack, system_key in rows:
            out[entry_id] = {
                "pack": {
                    "key": pack.key,
                    "scope": pack.scope,
                    "system_key": system_key,
                    "version": pack.version,
                    "sha256": _sha256(pack),
                },
                "kind": kind,
                "slug": slug,
            }
    return out


# ── Import ───────────────────────────────────────────────────────────────────


@dataclass
class Links:
    """What this server holds of the records a file names, and the count of
    what was done with each row that named one.

    One made with nothing (``Links()``) finds nothing and counts nothing:
    what a file older than schema 19 is read with, so a reference in one is
    not a reference.
    """

    reads: bool = False
    _found: dict[Ref, Found] = field(default_factory=dict)
    _why: dict[Ref, str] = field(default_factory=dict)
    relinked: int = 0
    other_version: int = 0
    left_alone: int = 0
    no_pack: int = 0
    no_entry: int = 0

    def link(self, raw: Any, *, unless=None) -> Found | None:
        """The record *raw* names, for a row that is being written, and the
        row counted. *unless* is asked of a record that was found; if it says
        yes the row stands alone after all (a shelf holds one card of a
        record)."""
        if not self.reads:
            return None
        ref = read(raw)
        if ref is None:
            return None
        found = self._found.get(ref)
        if found is None:
            self.left_alone += 1
            if self._why.get(ref, NO_PACK) == NO_ENTRY:
                self.no_entry += 1
            else:
                self.no_pack += 1
            return None
        if unless is not None and unless(found):
            self.left_alone += 1
            return None
        self.relinked += 1
        if found.other_version:
            self.other_version += 1
        return found

    def report(self) -> dict:
        return {
            "relinked": self.relinked,
            "other_version": self.other_version,
            "left_alone": self.left_alone,
            "no_pack": self.no_pack,
            "no_entry": self.no_entry,
        }


def _rows(value: Any) -> list[dict]:
    return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []


def _section(data: dict, name: str) -> dict:
    value = data.get(name)
    return value if isinstance(value, dict) else {}


def refs_in_file(data: dict) -> list[Any]:
    """Every reference the file carries, as it carries it, wherever an import
    would read one."""
    shelf = _section(data, "shelf")
    raws = [
        row.get(CARD_REF)
        for rows in (
            shelf.get("cards"),
            shelf.get("pins"),
            _section(data, "prep").get("items"),
        )
        for row in _rows(rows)
    ]
    raws += [
        page.get(PAGE_REF)
        for pages in (data.get("lore_entries"), _section(data, "wiki_bin").get("pages"))
        for page in _rows(pages)
    ]
    return [raw for raw in raws if raw is not None]


def _same_version(ref: Ref, pack: ContentPack) -> bool:
    """Is the pack here the one the file was made with? The file's hash says
    so when both have one; otherwise the version does, when the pack states
    one. A pack that says neither is not known to be the same."""
    here = _sha256(pack)
    if ref.sha256 and here:
        return ref.sha256 == here
    return ref.version is not None and ref.version == pack.version


async def resolve(db: AsyncSession, raws: Iterable[Any]) -> Links:
    """Look for every record *raws* name among what this server holds and an
    importer may use. Reads only; see the module docstring for the rule."""
    links = Links(reads=True)
    refs: list[Ref] = []
    seen: set[Ref] = set()
    for raw in raws:
        ref = read(raw)
        if ref is None or ref in seen:
            continue
        seen.add(ref)
        if len(refs) < REFS_MAX and ref.scope == "instance":
            refs.append(ref)
    if not refs:
        return links

    keys = sorted({ref.pack_key for ref in refs})
    packs: dict[str, tuple[ContentPack, str]] = {}
    for start in range(0, len(keys), _CHUNK):
        rows = await db.execute(
            select(ContentPack, GameSystem.key)
            .join(GameSystem, GameSystem.id == ContentPack.system_id)
            .where(
                ContentPack.scope == "instance",
                ContentPack.campaign_id.is_(None),
                ContentPack.status == "active",
                ContentPack.key.in_(keys[start : start + _CHUNK]),
            )
        )
        for pack, system_key in rows:
            packs[pack.key] = (pack, system_key)
    if not packs:
        return links

    under_notice: set[str] = set()
    for targets in await db.scalars(
        select(ContentNotice.targets).where(ContentNotice.status.in_(UNDECIDED_NOTICE))
    ):
        named = targets.get("pack_ids") if isinstance(targets, dict) else None
        if isinstance(named, list):
            under_notice.update(str(i).lower() for i in named)

    wanted: dict[uuid.UUID, list[Ref]] = {}
    for ref in refs:
        pack, system_key = packs.get(ref.pack_key, (None, None))
        if (
            pack is None
            or system_key != ref.system_key
            or str(pack.id).lower() in under_notice
        ):
            continue
        links._why[ref] = NO_ENTRY
        wanted.setdefault(pack.id, []).append(ref)

    by_id = {pack.id: pack for pack, _system in packs.values()}
    for pack_id, pack_refs in wanted.items():
        slugs = sorted({ref.slug for ref in pack_refs})
        here: dict[tuple[str, str], uuid.UUID] = {}
        for start in range(0, len(slugs), _CHUNK):
            rows = await db.execute(
                select(ReferenceEntry.id, ReferenceEntry.kind, ReferenceEntry.slug)
                .where(
                    ReferenceEntry.pack_id == pack_id,
                    ReferenceEntry.slug.in_(slugs[start : start + _CHUNK]),
                )
                # Held until the import commits (``FOR KEY SHARE``, the lock
                # a foreign key takes itself): loading the pack again deletes
                # every record of it, and one that went between this look
                # and the row that points at it would fail the whole import.
                .with_for_update(read=True, key_share=True)
            )
            for entry_id, kind, slug in rows:
                here[(kind, slug)] = entry_id
        for ref in pack_refs:
            entry_id = here.get((ref.kind, ref.slug))
            if entry_id is not None:
                links._found[ref] = Found(
                    entry_id=entry_id,
                    pack_id=pack_id,
                    other_version=not _same_version(ref, by_id[pack_id]),
                )
    return links
