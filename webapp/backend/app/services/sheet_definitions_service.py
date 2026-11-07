"""Sheet definitions: the built-in ones, which is active, and a compile cache
(lane 11 PR 3, #737; contract §3.1).

**Built in (D220).** PF2e, 5e and generic definitions are data files under
``app/sheets/builtin/<system key>/{character,creature}.json``.
:func:`ensure_builtin` writes them into ``sheet_definitions`` — inserting a
missing row, and updating a ``builtin`` row in place when its file's digest
has changed (a non-breaking fix; a breaking change is a new ``version``). It
runs at start-up (``app.main``) and again whenever a lookup finds nothing, so
the test harness, which builds tables with ``create_all``, self-heals the way
``game_system_service.ensure_builtin_systems`` does.

**Active.** The definition for (system, kind) is the highest ``version`` with
``status = 'active'``, so a pack's newer version wins (D220). A system with
none — and a campaign with no linked system — gets the **generic** system's
(owner answer L2: a group is never blocked).

**Compiled.** Compiling a definition expands its repeats and parses every
expression; :func:`compiled` keeps the result per (definition id, digest), so
a request loads the (possibly large) document from the database only on a
miss.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.game_system import GameSystem
from app.models.sheet import SheetDefinition
from app.services import game_system_service
from app.sheets.definition_model import digest as definition_digest
from app.sheets.evaluator import CompiledDefinition, compile_definition

logger = logging.getLogger(__name__)

BUILTIN_DIR = Path(__file__).resolve().parent.parent / "sheets" / "builtin"
BUILTIN_KINDS = ("character", "creature")
GENERIC_KEY = "generic"

#: Which sheet a page type has (IS-426): every other type has none.
PAGE_KINDS = {
    "player_character": "character",
    "npc": "creature",
    "creature": "creature",
}


@dataclass(frozen=True)
class BuiltinFile:
    system_key: str
    system_id: uuid.UUID
    entity_kind: str
    version: int
    key: str
    name: str
    licence: dict | None
    definition: dict
    digest: str


_BUILTIN_FILES: list[BuiltinFile] | None = None


def builtin_files() -> list[BuiltinFile]:
    """Every built-in definition file, read once per process."""
    global _BUILTIN_FILES
    if _BUILTIN_FILES is None:
        out: list[BuiltinFile] = []
        for key, system in game_system_service.BUILTIN_SYSTEMS.items():
            for kind in BUILTIN_KINDS:
                path = BUILTIN_DIR / key / f"{kind}.json"
                if not path.is_file():
                    continue
                with path.open(encoding="utf-8") as fh:
                    document = json.load(fh)
                sheet = document.get("sheet") or {}
                out.append(
                    BuiltinFile(
                        system_key=key,
                        system_id=system["id"],
                        entity_kind=sheet.get("entity_kind", kind),
                        version=int(sheet.get("version", 1)),
                        key=str(sheet.get("id") or f"{key}-{kind}"),
                        name=str(sheet.get("name") or f"{key} {kind}"),
                        licence=sheet.get("licence"),
                        definition=document,
                        digest=definition_digest(document),
                    )
                )
        _BUILTIN_FILES = out
    return _BUILTIN_FILES


async def ensure_builtin(db: AsyncSession) -> int:
    """Insert or refresh the built-in definition rows; returns how many rows
    it wrote. Idempotent, and safe against a concurrent first use (a lost
    insert race is simply the other writer's row)."""
    await game_system_service.ensure_builtin_systems(db)
    files = builtin_files()
    if not files:
        return 0
    rows = (
        await db.execute(
            select(SheetDefinition).where(
                SheetDefinition.system_id.in_({f.system_id for f in files})
            )
        )
    ).scalars()
    existing = {(r.system_id, r.entity_kind, r.version): r for r in rows}
    written = 0
    for f in files:
        row = existing.get((f.system_id, f.entity_kind, f.version))
        if row is None:
            try:
                async with db.begin_nested():
                    db.add(
                        SheetDefinition(
                            system_id=f.system_id,
                            entity_kind=f.entity_kind,
                            version=f.version,
                            status="active",
                            source="builtin",
                            key=f.key,
                            name=f.name,
                            licence=f.licence,
                            definition=f.definition,
                            digest=f.digest,
                            fixtures_report={},
                        )
                    )
                written += 1
            except IntegrityError:
                logger.info("Built-in sheet definition %s written elsewhere", f.key)
        elif row.source == "builtin" and row.digest != f.digest:
            row.definition = f.definition
            row.digest = f.digest
            row.key = f.key
            row.name = f.name
            row.licence = f.licence
            written += 1
    if written:
        await db.flush()
    return written


# ── Which definition ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class DefinitionRef:
    """A definition row without its document (see :func:`compiled`)."""

    id: uuid.UUID
    system_id: uuid.UUID
    system_key: str
    system_short_name: str
    entity_kind: str
    version: int
    status: str
    source: str
    key: str
    name: str
    licence: dict | None
    digest: str


_REF_COLUMNS = (
    SheetDefinition.id,
    SheetDefinition.system_id,
    GameSystem.key,
    GameSystem.short_name,
    SheetDefinition.entity_kind,
    SheetDefinition.version,
    SheetDefinition.status,
    SheetDefinition.source,
    SheetDefinition.key,
    SheetDefinition.name,
    SheetDefinition.licence,
    SheetDefinition.digest,
)


def _ref(row) -> DefinitionRef:
    return DefinitionRef(*row)


async def get_ref(db: AsyncSession, definition_id: uuid.UUID) -> DefinitionRef | None:
    row = (
        await db.execute(
            select(*_REF_COLUMNS)
            .join(GameSystem, GameSystem.id == SheetDefinition.system_id)
            .where(SheetDefinition.id == definition_id)
        )
    ).first()
    return _ref(row) if row else None


async def _active(
    db: AsyncSession, system_id: uuid.UUID, entity_kind: str
) -> DefinitionRef | None:
    row = (
        await db.execute(
            select(*_REF_COLUMNS)
            .join(GameSystem, GameSystem.id == SheetDefinition.system_id)
            .where(
                SheetDefinition.system_id == system_id,
                SheetDefinition.entity_kind == entity_kind,
                SheetDefinition.status == "active",
            )
            .order_by(SheetDefinition.version.desc())
            .limit(1)
        )
    ).first()
    return _ref(row) if row else None


async def ref_for_version(
    db: AsyncSession,
    system_id: uuid.UUID,
    entity_kind: str,
    version: int,
    *,
    active_only: bool = False,
) -> DefinitionRef | None:
    """One stored version of a system's definition. Deprecated versions are
    kept (D83), so a sheet's own is always found; *active_only* is for
    choosing a version to move to."""
    q = (
        select(*_REF_COLUMNS)
        .join(GameSystem, GameSystem.id == SheetDefinition.system_id)
        .where(
            SheetDefinition.system_id == system_id,
            SheetDefinition.entity_kind == entity_kind,
            SheetDefinition.version == version,
        )
    )
    if active_only:
        q = q.where(SheetDefinition.status == "active")
    row = (await db.execute(q)).first()
    return _ref(row) if row else None


async def ensure_generated(db: AsyncSession, system_id: uuid.UUID) -> bool:
    """Explode a **non-builtin** system's legacy stat schema (a pack's
    ``system.json``) into its ``generated`` creature definition (D205, §3.1),
    if it has a schema and no creature definition yet. The data migration
    does this once for every system there was; this covers a system added
    since (the importer calls it) and the test harness. True if it wrote."""
    from app.models.game_system_schema import GameSystemSchema
    from app.sheets import legacy

    if system_id in {s["id"] for s in game_system_service.BUILTIN_SYSTEMS.values()}:
        return False
    if await db.scalar(
        select(SheetDefinition.id)
        .where(
            SheetDefinition.system_id == system_id,
            SheetDefinition.entity_kind == "creature",
        )
        .limit(1)
    ):
        return False
    system = await db.get(GameSystem, system_id)
    schema = await db.scalar(
        select(GameSystemSchema.definition)
        .where(
            GameSystemSchema.system_id == system_id,
            GameSystemSchema.status == "active",
        )
        .order_by(GameSystemSchema.version.desc())
        .limit(1)
    )
    if system is None or not schema:
        return False
    document = legacy.explode(
        system_key=system.key, system_name=system.name, schema_definition=schema
    )
    if document is None:
        return False
    try:
        async with db.begin_nested():
            db.add(
                SheetDefinition(
                    system_id=system_id,
                    entity_kind="creature",
                    version=1,
                    status="active",
                    source="generated",
                    key=document["sheet"]["id"],
                    name=document["sheet"]["name"],
                    licence=None,
                    definition=document,
                    digest=definition_digest(document),
                    fixtures_report={},
                )
            )
    except IntegrityError:
        logger.info("Generated definition for %s written elsewhere", system_id)
        return False
    return True


async def active_definition(
    db: AsyncSession, system_id: uuid.UUID | None, entity_kind: str
) -> DefinitionRef:
    """The active definition for *system_id* and *entity_kind*, else the
    generic system's (L2). Self-heals the built-in rows on a miss, and a
    non-builtin system's generated creature definition (D205)."""
    generic = game_system_service.GENERIC_SYSTEM_ID
    if system_id is not None:
        found = await _active(db, system_id, entity_kind)
        if found is None and await ensure_builtin(db):
            found = await _active(db, system_id, entity_kind)
        if (
            found is None
            and entity_kind == "creature"
            and await ensure_generated(db, system_id)
        ):
            found = await _active(db, system_id, entity_kind)
        if found is not None:
            return found
    found = await _active(db, generic, entity_kind)
    if found is None:
        await ensure_builtin(db)
        found = await _active(db, generic, entity_kind)
    if found is None:  # pragma: no cover - the generic files ship with the app
        raise LookupError(f"No {entity_kind} sheet definition at all")
    return found


async def latest_version(
    db: AsyncSession, system_id: uuid.UUID, entity_kind: str
) -> int | None:
    found = await _active(db, system_id, entity_kind)
    return found.version if found else None


async def for_campaign(
    db: AsyncSession, campaign: Campaign, entity_kind: str
) -> DefinitionRef:
    return await active_definition(db, campaign.game_system_id, entity_kind)


async def document(db: AsyncSession, ref: DefinitionRef) -> dict[str, Any]:
    """The definition document behind *ref* (compiled cache first)."""
    return dict((await compiled(db, ref)).definition)


# ── Compiled ────────────────────────────────────────────────────────────────

_CACHE_SIZE = 64
_COMPILED: OrderedDict[tuple[uuid.UUID, str], CompiledDefinition] = OrderedDict()


async def compiled(db: AsyncSession, ref: DefinitionRef) -> CompiledDefinition:
    """The compiled definition for *ref*, loading its document only on a
    cache miss."""
    key = (ref.id, ref.digest)
    found = _COMPILED.get(key)
    if found is not None:
        _COMPILED.move_to_end(key)
        return found
    document = await db.scalar(
        select(SheetDefinition.definition).where(SheetDefinition.id == ref.id)
    )
    cd = compile_definition(document or {})
    _COMPILED[key] = cd
    if len(_COMPILED) > _CACHE_SIZE:
        _COMPILED.popitem(last=False)
    return cd


def summary(ref: DefinitionRef, latest: int | None) -> dict[str, Any]:
    """``SheetOut.definition`` / route #2's DefSummary."""
    return {
        "id": ref.id,
        "version": ref.version,
        "status": ref.status,
        "latest_version": latest if latest is not None else ref.version,
        "name": ref.name,
        "licence": ref.licence,
        "digest": ref.digest,
        "system": {
            "id": ref.system_id,
            "key": ref.system_key,
            "short_name": ref.system_short_name,
        },
    }
