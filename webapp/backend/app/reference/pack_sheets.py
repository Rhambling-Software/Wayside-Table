"""Sheet definitions in content packs: pack format v2 (lane 11 PR 8, #737).

A ``.qbpack`` may carry ``sheets/<kind>.json`` definitions (and
``sheets/fixtures/*.json``), listed in ``manifest.json`` under
``sheet_definitions`` (character-sheets spec 4.5). This module is the server
half: what the importer does with them, and the pack's disable, remove and
export paths.

**Who may bring one (owner answer L9).** An administrator's *instance* pack
only. A GM's campaign pack keeps its content; its definitions are ignored,
and the report says so.

**Validated before anything is activated.** Each definition goes through the
same :func:`app.sheets.validator.validate` the ``questboard pack validate``
command uses, with the pack's fixtures and the versions already stored for
that system and kind. A definition that fails is *not* activated — and the
pack's content still imports. Nothing here raises for a bad definition.

**Never deleted (D83).** Disabling or removing a pack marks its definitions
``deprecated``; sheets made under them stay readable. So does importing a newer
file that no longer carries them (#1739). Enabling restores the ones the pack's
last file carried, if nothing newer has been activated since. A newer version
beats the built-in one because the active definition is simply the highest
active version (D220).

The report, one entry per definition file::

    {"file", "entity_kind", "version", "status": "activated"|"refused"|"ignored",
     "errors": [Issue], "warnings": [Issue],
     "fixtures": {"passed", "failed", "failures"},
     "definition_id": uuid|None, "note"?: str}

``Issue`` is the validator's ``{code, message, where, at?, path?,
suggestion?}`` — ``suggestion`` is the did-you-mean.
"""

from __future__ import annotations

import copy
import logging
import uuid
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.content_pack import ContentPack
from app.models.game_system import GameSystem
from app.models.sheet import CharacterSheet, SheetDefinition
from app.sheets.definition_model import digest as definition_digest
from app.sheets.validator import validate

logger = logging.getLogger(__name__)

#: The key ``PackMeta.extra`` carries the adapter's read under.
EXTRA_KEY = "sheet_definitions"

IGNORED_NOTE = (
    "Only an administrator's pack may bring a sheet definition, so this "
    "campaign pack's definitions were ignored. Its content was imported."
)


def _issue(code: str, message: str, where: str = "") -> dict:
    return {"code": code, "message": message, "where": where}


def _entry(file: str, document: Any) -> dict:
    sheet = document.get("sheet") if isinstance(document, dict) else None
    sheet = sheet if isinstance(sheet, dict) else {}
    kind = sheet.get("entity_kind")
    version = sheet.get("version")
    return {
        "file": file,
        "entity_kind": kind if isinstance(kind, str) else None,
        "version": version if isinstance(version, int) else None,
        "status": "refused",
        "errors": [],
        "warnings": [],
        "fixtures": {"passed": 0, "failed": 0, "failures": []},
        "definition_id": None,
        "field_count": None,
    }


def _stem(file: str) -> str:
    return file.rsplit("/", 1)[-1].removesuffix(".json")


def _fixtures_for(file: str, fixtures: dict, all_stems: list[str]) -> dict:
    """The fixtures that run against *file*: those whose name starts with its
    stem (``character-*.json`` for ``character.json``); a fixture that starts
    with none of the definitions' stems runs against all of them."""
    stem = _stem(file)
    chosen: dict[str, Any] = {}
    for name, document in fixtures.items():
        base = _stem(name)
        owners = [s for s in all_stems if base.startswith(s)]
        if not owners or stem in owners:
            chosen[name] = document
    return chosen


async def _stored_versions(
    db: AsyncSession, system_id: uuid.UUID, kind: str | None
) -> dict[int, SheetDefinition]:
    rows = (
        await db.execute(
            select(SheetDefinition).where(
                SheetDefinition.system_id == system_id,
                SheetDefinition.entity_kind == kind,
            )
        )
    ).scalars()
    return {row.version: row for row in rows}


async def apply(
    db: AsyncSession,
    pack: ContentPack,
    system: GameSystem,
    meta_extra: dict,
    *,
    scope: str,
) -> tuple[list[dict], list[str]]:
    """Validate and activate the pack's definitions; return
    ``(report entries, warnings)``. Does not commit."""
    read = (meta_extra or {}).get(EXTRA_KEY)
    if not isinstance(read, dict):
        await _drop_missing(db, pack, system, [])
        return [], []
    files: list[dict] = read.get("files") or []
    fixtures: dict = read.get("fixtures") or {}

    if scope != "instance":
        report = []
        for item in files:
            entry = _entry(item["file"], item.get("document"))
            entry["status"] = "ignored"
            entry["note"] = IGNORED_NOTE
            report.append(entry)
        return report, [IGNORED_NOTE] if files else []

    stems = [_stem(item["file"]) for item in files]
    report: list[dict] = []
    warnings: list[str] = []
    for item in files:
        entry = await _apply_one(db, pack, system, item, fixtures, stems)
        report.append(entry)
        if entry["status"] == "refused":
            warnings.append(
                f"{entry['file']}: this sheet definition was not activated "
                f"({len(entry['errors'])} problem"
                f"{'' if len(entry['errors']) == 1 else 's'}). "
                "The pack's content was imported."
            )
    await _drop_missing(db, pack, system, report)
    return report, warnings


def _kind_of(entry: dict) -> str:
    """The kind an entry is for; its file's name when it couldn't be read."""
    return entry.get("entity_kind") or _stem(entry.get("file") or "")


def _carried(row: SheetDefinition, system_id: uuid.UUID, report: list[dict]) -> bool:
    """Whether the pack's last file still stands behind *row*. A file whose own
    definition was refused leaves the one before it in use."""
    if row.system_id != system_id:
        return False
    for entry in report:
        if _kind_of(entry) == row.entity_kind:
            activated = entry.get("status") == "activated"
            return not activated or row.version <= entry["version"]
    return False


async def _drop_missing(
    db: AsyncSession, pack: ContentPack, system: GameSystem, report: list[dict]
) -> None:
    """Deprecate the definitions this pack brought before and no longer does."""
    rows = (
        await db.execute(
            select(SheetDefinition).where(
                SheetDefinition.pack_id == pack.id,
                SheetDefinition.status == "active",
            )
        )
    ).scalars()
    for row in rows:
        if not _carried(row, system.id, report):
            row.status = "deprecated"
    await db.flush()


async def _apply_one(
    db: AsyncSession,
    pack: ContentPack,
    system: GameSystem,
    item: dict,
    fixtures: dict,
    stems: list[str],
) -> dict:
    file = item["file"]
    document = item.get("document")
    entry = _entry(file, document)
    if item.get("error"):
        entry["errors"].append(_issue("schema", item["error"]))
        return entry

    kind = entry["entity_kind"]
    stored = await _stored_versions(db, system.id, kind) if kind else {}

    # The same pack again, or the pack after it was removed and put back: the
    # same document is not a "version that is not above the stored one".
    digest = definition_digest(document) if isinstance(document, dict) else None
    same = next(
        (
            row
            for row in stored.values()
            if row.source == "pack"
            and row.digest == digest
            and row.pack_id in (pack.id, None)
        ),
        None,
    )
    existing_versions = [v for v, row in stored.items() if row is not same]

    chosen = _fixtures_for(file, fixtures, stems)
    runnable = {}
    unreadable = []
    for name, fixture in chosen.items():
        if isinstance(fixture, dict) and "__error__" in fixture:
            unreadable.append((name, fixture["__error__"]))
        elif isinstance(fixture, dict):
            copy_ = copy.deepcopy(fixture)
            copy_.pop("definition", None)  # a pack's fixtures run on its own
            runnable[name] = copy_
        else:
            unreadable.append((name, f"{name} is not a JSON object"))

    result = validate(
        document,
        existing_versions=existing_versions,
        fixtures=runnable,
        expect_system=system.key,
        expect_kind=None,
        previous={v: row.definition for v, row in stored.items()},
    ).to_dict()
    entry["errors"] = result["errors"]
    entry["warnings"] = result["warnings"]
    entry["fixtures"] = result["fixtures"]
    entry["field_count"] = result["field_count"]
    for name, why in unreadable:
        entry["fixtures"]["failed"] += 1
        entry["fixtures"]["failures"].append(
            {"file": name, "path": "file", "expected": "a sheet fixture", "got": why}
        )
    if entry["errors"] or entry["fixtures"]["failed"]:
        return entry

    fixtures_report = {
        "passed": entry["fixtures"]["passed"],
        "failed": 0,
        "failures": [],
        "files": {n: copy.deepcopy(f) for n, f in runnable.items()},
    }
    sheet = document["sheet"]
    if same is not None:
        same.status = "active"
        same.pack_id = pack.id
        same.fixtures_report = fixtures_report
        row = same
    else:
        row = SheetDefinition(
            system_id=system.id,
            entity_kind=sheet["entity_kind"],
            version=sheet["version"],
            status="active",
            source="pack",
            pack_id=pack.id,
            key=str(sheet["id"]),
            name=str(sheet.get("name") or sheet["id"]),
            licence=sheet.get("licence"),
            definition=document,
            digest=digest,
            fixtures_report=fixtures_report,
        )
        db.add(row)
    await db.flush()
    entry["status"] = "activated"
    entry["definition_id"] = str(row.id)
    return entry


# ── Disable, remove, enable ──────────────────────────────────────────────────


async def deprecate_for_pack(db: AsyncSession, pack: ContentPack) -> int:
    """A disabled or removed pack's definitions become ``deprecated``. They are
    never deleted: a sheet keeps the version it was made under (D83)."""
    result = await db.execute(
        update(SheetDefinition)
        .where(SheetDefinition.pack_id == pack.id, SheetDefinition.status == "active")
        .values(status="deprecated", updated_at=func.now())
    )
    return result.rowcount or 0


async def restore_for_pack(db: AsyncSession, pack: ContentPack) -> int:
    """Re-enabling: a deprecated definition of this pack is active again if the
    pack's last file carried it and it is still newer than every other active
    version for its system and kind."""
    report = (pack.counts or {}).get("sheet_definitions") or []
    rows = (
        await db.execute(
            select(SheetDefinition).where(
                SheetDefinition.pack_id == pack.id,
                SheetDefinition.status == "deprecated",
            )
        )
    ).scalars()
    restored = 0
    for row in rows:
        if not _carried(row, pack.system_id, report):
            continue
        newest_other = await db.scalar(
            select(func.max(SheetDefinition.version)).where(
                SheetDefinition.system_id == row.system_id,
                SheetDefinition.entity_kind == row.entity_kind,
                SheetDefinition.status == "active",
                SheetDefinition.pack_id.is_distinct_from(pack.id),
            )
        )
        if newest_other is None or row.version > newest_other:
            row.status = "active"
            restored += 1
    if restored:
        await db.flush()
    return restored


# ── Export ────────────────────────────────────────────────────────────────────


async def for_export(
    db: AsyncSession, pack: ContentPack
) -> tuple[dict[str, dict], dict[str, dict]]:
    """``({"sheets/<kind>.json": definition}, {"sheets/fixtures/<f>.json": doc})``:
    the newest version of each kind the pack carries."""
    rows = (
        await db.execute(
            select(SheetDefinition)
            .where(SheetDefinition.pack_id == pack.id)
            .order_by(SheetDefinition.entity_kind, SheetDefinition.version.desc())
        )
    ).scalars()
    definitions: dict[str, dict] = {}
    fixtures: dict[str, dict] = {}
    for row in rows:
        path = f"sheets/{row.entity_kind}.json"
        if path in definitions:
            continue
        definitions[path] = row.definition
        for name, document in ((row.fixtures_report or {}).get("files") or {}).items():
            fixtures[name] = document
    return definitions, fixtures


# ── Route #21 ─────────────────────────────────────────────────────────────────


async def admin_list(db: AsyncSession) -> list[dict]:
    """Every definition on the instance, for the Admin packs page (IS-430)."""
    sheets = (
        select(CharacterSheet.definition_id, func.count().label("n"))
        .group_by(CharacterSheet.definition_id)
        .subquery()
    )
    rows = (
        await db.execute(
            select(
                SheetDefinition,
                GameSystem.key,
                ContentPack.id,
                ContentPack.name,
                func.coalesce(sheets.c.n, 0),
            )
            .join(GameSystem, GameSystem.id == SheetDefinition.system_id)
            .outerjoin(ContentPack, ContentPack.id == SheetDefinition.pack_id)
            .outerjoin(sheets, sheets.c.definition_id == SheetDefinition.id)
            .order_by(
                GameSystem.key,
                SheetDefinition.entity_kind,
                SheetDefinition.version.desc(),
            )
        )
    ).all()
    out = []
    for row, system_key, pack_id, pack_name, count in rows:
        report = row.fixtures_report or {}
        out.append(
            {
                "id": row.id,
                "system_key": system_key,
                "entity_kind": row.entity_kind,
                "version": row.version,
                "status": row.status,
                "source": row.source,
                "name": row.name,
                "pack": {"id": pack_id, "name": pack_name}
                if pack_id is not None
                else None,
                "sheets_count": int(count),
                "fixtures": {
                    "passed": int(report.get("passed") or 0),
                    "failed": int(report.get("failed") or 0),
                    "failures": report.get("failures") or [],
                },
            }
        )
    return out
