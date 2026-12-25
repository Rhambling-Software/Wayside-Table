"""Writing a native ``.qbpack`` back out (#553 §6, §7).

Export is not a backup. It answers "may I take this somewhere else", and the
answer is decided per record, from the licence the source declared:

* a record carrying its own licence with ``redistributable = True`` goes in
  (Foundry's pf2e packs mark ORC content this way, per record);
* a record in a ``questboard``-format pack whose *pack* licence is
  redistributable goes in, because a native pack is authored rather than
  extracted and its manifest is the author's own declaration;
* everything else is **withheld** and listed in the manifest with the reason.

The default is to withhold. A pack whose licence is unknown — which is what an
uploaded JSON array with no manifest always is — exports as a manifest full of
reasons and no records, and that is the correct outcome: Wayside Table has no
basis on which to hand that content to someone else, and quietly including it
would make the export a laundering step.

Every licence notice attached to anything included is copied into the manifest
verbatim, so a pack that leaves here carries the attribution its licence
requires with it.
"""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.content_pack import ContentPack
from app.models.game_system import GameSystem
from app.models.reference_entry import ReferenceEntry
from app.reference.adapters.questboard import (
    MANIFEST_FORMAT,
    MANIFEST_FORMAT_VERSION,
    MANIFEST_FORMAT_VERSION_SHEETS,
    MANIFEST_NAME,
    RECORDS_NAME,
)
from app.reference import pack_sheets
from app.version import APP_VERSION

WITHHELD_NO_LICENCE = (
    "the source declared no license, so there is no basis for redistributing it"
)
WITHHELD_NOT_REDISTRIBUTABLE = "its license doesn't permit redistribution"
WITHHELD_UNKNOWN = "its license doesn't say whether it may be redistributed"


def _redistributable(licence: dict | None) -> bool | None:
    if not isinstance(licence, dict):
        return None
    value = licence.get("redistributable")
    return value if isinstance(value, bool) else None


def decide(entry: ReferenceEntry, pack: ContentPack) -> tuple[bool, str | None]:
    """Return ``(include, reason_if_withheld)`` for one record."""
    own = _redistributable(entry.licence)
    if own is True:
        return True, None
    if own is False:
        return False, WITHHELD_NOT_REDISTRIBUTABLE

    pack_licence = _redistributable(pack.licence)
    if pack.format == "questboard" and pack_licence is True:
        return True, None
    if pack_licence is False:
        return False, WITHHELD_NOT_REDISTRIBUTABLE
    if pack_licence is None and not (pack.licence or {}):
        return False, WITHHELD_NO_LICENCE
    if pack.format != "questboard" and pack_licence is True:
        # The pack says it may be shared, but this record came out of somebody
        # else's file and carries no licence of its own. The pack's word does
        # not extend to it.
        return False, WITHHELD_UNKNOWN
    return False, WITHHELD_UNKNOWN


def _notice(licence: dict | None) -> dict | None:
    if not isinstance(licence, dict):
        return None
    if not licence.get("notice") and not licence.get("name"):
        return None
    return {
        "id": licence.get("id"),
        "name": licence.get("name"),
        "url": licence.get("url"),
        "notice": licence.get("notice"),
    }


def _marker(notice: dict) -> str:
    return json.dumps(notice, sort_keys=True)


async def record_notices(
    db: AsyncSession, packs: list[ContentPack], *, gm: bool
) -> dict[uuid.UUID, list[dict]]:
    """The notices the records of *packs* carry themselves, by pack: each one
    once, leaving out what the pack's own licence already says. A pack made of
    several documents has no licence of its own, so these are the only place
    its credits are (#1741). Without *gm*, those of GM-only records are left
    out, as the records are."""
    if not packs:
        return {}
    stmt = (
        select(ReferenceEntry.pack_id, ReferenceEntry.licence)
        .where(
            ReferenceEntry.pack_id.in_([pack.id for pack in packs]),
            ReferenceEntry.licence.is_not(None),
        )
        .distinct()
    )
    if not gm:
        stmt = stmt.where(ReferenceEntry.visibility != "gm")
    own = {pack.id: _notice(pack.licence) for pack in packs}
    found: dict[uuid.UUID, dict[str, dict]] = {}
    for pack_id, licence in (await db.execute(stmt)).all():
        notice = _notice(licence)
        if notice is not None and notice != own[pack_id]:
            found.setdefault(pack_id, {})[_marker(notice)] = notice
    return {
        pack_id: [notices[marker] for marker in sorted(notices)]
        for pack_id, notices in found.items()
    }


def _record_json(entry: ReferenceEntry) -> dict:
    return {
        "kind": entry.kind,
        "slug": entry.slug,
        "name": entry.name,
        "level": float(entry.level) if entry.level is not None else None,
        "traits": entry.traits or [],
        "summary": entry.summary,
        "body_md": entry.body_md,
        "stats": entry.stats,
        "fields": entry.fields or {},
        "extra": entry.extra or {},
        "visibility": entry.visibility,
        "source_ref": entry.source_ref or {},
        "licence": entry.licence,
    }


def export_filename(pack: ContentPack) -> str:
    return f"{pack.key}.qbpack"


async def export_pack(db: AsyncSession, pack: ContentPack) -> tuple[bytes, dict]:
    """Build the ``.qbpack`` for *pack*. Returns ``(zip_bytes, manifest)``."""
    entries = list(
        (
            await db.execute(
                select(ReferenceEntry)
                .where(ReferenceEntry.pack_id == pack.id)
                .order_by(ReferenceEntry.kind, ReferenceEntry.slug)
            )
        ).scalars()
    )

    included: list[ReferenceEntry] = []
    withheld: list[dict] = []
    for entry in entries:
        keep, reason = decide(entry, pack)
        if keep:
            included.append(entry)
        else:
            withheld.append(
                {
                    "kind": entry.kind,
                    "slug": entry.slug,
                    "name": entry.name,
                    "reason": reason,
                }
            )

    notices: list[dict] = []
    seen: set[str] = set()
    for licence in [pack.licence] + [entry.licence for entry in included]:
        notice = _notice(licence)
        if notice is None:
            continue
        marker = _marker(notice)
        if marker in seen:
            continue
        seen.add(marker)
        notices.append(notice)

    by_kind: dict[str, int] = {}
    for entry in included:
        by_kind[entry.kind] = by_kind.get(entry.kind, 0) + 1

    manifest = {
        "format": MANIFEST_FORMAT,
        "format_version": MANIFEST_FORMAT_VERSION,
        "key": pack.key,
        "name": pack.name,
        "version": pack.version,
        "system_key": None,
        "publisher": pack.publisher,
        "description": pack.description,
        "language": pack.language,
        "licence": pack.licence or {},
        "created_at": datetime.now(timezone.utc).isoformat(),
        "generator": f"Wayside Table {APP_VERSION}",
        "counts": {"records": len(included), "by_kind": dict(sorted(by_kind.items()))},
        "withheld": withheld,
        "notices": notices,
    }

    manifest["system_key"] = await db.scalar(
        select(GameSystem.key).where(GameSystem.id == pack.system_id)
    )

    # Pack format v2: the definitions (and their fixtures) go back into
    # sheets/. They follow the pack's licence like its records do: a native
    # pack whose manifest says it may be shared carries them, anything else
    # withholds them.
    definitions, fixtures = await pack_sheets.for_export(db, pack)
    if definitions:
        if pack.format == "questboard" and _redistributable(pack.licence) is True:
            manifest["format_version"] = MANIFEST_FORMAT_VERSION_SHEETS
            manifest["sheet_definitions"] = sorted(definitions)
        else:
            for path, document in definitions.items():
                manifest["withheld"].append(
                    {
                        "kind": "sheet_definition",
                        "slug": path,
                        "name": (document.get("sheet") or {}).get("name", path),
                        "reason": WITHHELD_NOT_REDISTRIBUTABLE
                        if _redistributable(pack.licence) is False
                        else WITHHELD_UNKNOWN,
                    }
                )
            definitions, fixtures = {}, {}

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            MANIFEST_NAME, json.dumps(manifest, indent=2, ensure_ascii=False)
        )
        archive.writestr(
            RECORDS_NAME,
            "\n".join(
                json.dumps(_record_json(entry), ensure_ascii=False)
                for entry in included
            ),
        )
        for path, document in {**definitions, **fixtures}.items():
            archive.writestr(path, json.dumps(document, indent=2, ensure_ascii=False))
    return buffer.getvalue(), manifest
