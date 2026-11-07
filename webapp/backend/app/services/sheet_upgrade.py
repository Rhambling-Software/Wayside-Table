"""Update to version n: moving a sheet onto a newer definition (#958, D83).

A definition is versioned (``sheet_definitions``); a pack update adds a newer
one and the old stays, deprecated, never deleted, so a sheet on version 1
keeps reading with version 1 (``character_sheets.definition_id`` is its own
row) until someone moves it. Moving it is offered, never forced, and it is
the GM's to do (D83: "the GM applies them when ready"):

* ``preview_upgrade`` works out what the migrations would do and saves
  nothing;
* ``apply_upgrade`` does it: the sheet as it was is kept as a version first
  (so a dropped value is recoverable), then the migrated source half, the new
  definition, and a version of kind ``migration``. Putting either back through
  the versions list also puts the definition back (``sheet_service.restore``).

The hot half (``resources``) is written at the table with no version, so a
migration doesn't reach it: ops are over the source half (``data``,
``entries``, ``overrides``, audience and locks), as §3.1 versions it.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.content_pack import utcnow
from app.models.sheet import SheetDefinition
from app.services import sheet_definitions_service as defs
from app.services import sheet_service as S
from app.services.sheet_service import Ctx, SheetChanged, SheetError
from app.sheets import migrate
from app.sheets.definition_model import Migration

NOT_THE_GM = "Only a GM can update a sheet to a new version."
STILL_STARTING = "Finish making this character before updating it."
ALREADY = "This sheet is already on version {n} or a later one."
NO_VERSION = "There is no version {n} of this sheet's rules to update to."
NO_PATH = (
    "Version {n} doesn't say how to update a sheet from version {have}. "
    "The sheet reads as it is."
)

#: Words for the summary line, by op.
_VERBS = {
    "rename": "renamed",
    "move": "moved",
    "default": "filled in",
    "drop": "dropped",
    "compute": "worked out",
}


def _guard(ctx: Ctx) -> None:
    if not ctx.access.can_upgrade:
        raise SheetError(NOT_THE_GM, 403)
    if ctx.sheet.status == "creating":
        raise SheetError(STILL_STARTING, 422)


async def _plan(db: AsyncSession, ctx: Ctx, to: int) -> dict[str, Any]:
    _guard(ctx)
    sheet = ctx.sheet
    target = await defs.ref_for_version(
        db, ctx.ref.system_id, sheet.entity_kind, to, active_only=True
    )
    if target is None:
        raise SheetError(NO_VERSION.format(n=to), 404)
    have = sheet.definition_version
    if to <= have:
        raise SheetError(ALREADY.format(n=have), 422)

    rows = (
        await db.execute(
            select(SheetDefinition.version, SheetDefinition.definition).where(
                SheetDefinition.system_id == ctx.ref.system_id,
                SheetDefinition.entity_kind == sheet.entity_kind,
                SheetDefinition.version > have,
                SheetDefinition.version <= to,
            )
        )
    ).all()
    migrations: dict[int, list[Migration]] = {}
    for version, document in rows:
        try:
            migrations[version] = [
                Migration.model_validate(m)
                for m in (document or {}).get("migrations") or []
            ]
        except ValidationError:  # validated on upload; a stored oddity is no path
            migrations[version] = []
    chain = migrate.plan_path(migrations, have, to)
    if chain is None:
        raise SheetError(NO_PATH.format(n=to, have=have), 422)

    contexts: dict[int, Mapping[str, Any]] = {}
    target_cd = None
    for mig in chain:
        ref = await defs.ref_for_version(
            db, ctx.ref.system_id, sheet.entity_kind, mig.to
        )
        cd = await defs.compiled(db, ref)
        if mig.to == to:
            target_cd = cd
        contexts[mig.to] = {
            "tables": cd.tables,
            "scales": cd.scales,
            "fields": {p: f.spec for p, f in cd.fields.items()},
        }
    state = migrate.State(
        data=copy.deepcopy(sheet.data or {}),
        entries=copy.deepcopy(sheet.entries or []),
        overrides=copy.deepcopy(sheet.overrides or {}),
        visibility=copy.deepcopy(sheet.field_visibility or {}),
        locked=list(sheet.locked_paths or []),
    )
    try:
        after, changed = migrate.run(chain, state, contexts)
    except migrate.MigrationError as exc:
        raise SheetError(
            f"This update can't be applied to this sheet: {exc.message}.",
            422,
            [{"path": exc.path, "message": exc.message}],
        ) from exc

    source_fields = S.fields_of(ctx.cd)
    target_fields = S.fields_of(target_cd)

    def label(path: str) -> str:
        spec = target_fields.get(path) or source_fields.get(path) or {}
        return str(spec.get("label") or path)

    return {
        "target": target,
        "target_cd": target_cd,
        "chain": chain,
        "after": after,
        "changed": changed,
        "label": label,
    }


def _summary(changed: list[migrate.Changed]) -> str:
    counts: dict[str, int] = {}
    for c in changed:
        key = "drop" if c.dropped else c.op
        counts[key] = counts.get(key, 0) + 1
    return ", ".join(f"{n} {_VERBS[op]}" for op, n in counts.items())


async def preview_upgrade(db: AsyncSession, ctx: Ctx, to: int) -> dict[str, Any]:
    """What Update to version *to* would change on this sheet. Saves nothing."""
    plan = await _plan(db, ctx, to)
    target = plan["target"]
    changes = [c.out(plan["label"]) for c in plan["changed"]]
    return {
        "from_version": ctx.sheet.definition_version,
        "to_version": to,
        "definition": {"id": target.id, "name": target.name, "version": target.version},
        "steps": [
            {"from_version": m.from_, "to_version": m.to, "note": m.note}
            for m in plan["chain"]
        ],
        "changes": changes,
        "dropped": [c for c in changes if c["dropped"]],
        "summary": _summary(plan["changed"]),
        "sheet_version": ctx.sheet.version,
    }


async def apply_upgrade(
    db: AsyncSession, ctx: Ctx, to: int, expected_version: int
) -> dict[str, Any]:
    """Update the sheet to version *to*. Raises :class:`SheetChanged` for a
    stale ``expected_version``."""
    _guard(ctx)
    if expected_version != ctx.sheet.version:
        raise SheetChanged()
    plan = await _plan(db, ctx, to)
    sheet = ctx.sheet
    have = sheet.definition_version
    target = plan["target"]
    after: migrate.State = plan["after"]
    now = utcnow()
    # The sheet as it was, first: what a drop removes is in this version, and
    # putting it back puts the old definition back too.
    await S.record_version(
        db,
        sheet,
        "migration",
        ctx.user.id,
        f"Version {have}, before updating to version {to}",
        now=now,
    )
    await db.flush()

    ctx.ref = target
    ctx.cd = plan["target_cd"]
    sheet.definition_id = target.id
    sheet.definition_version = target.version

    change = S.Change(ctx)
    change.data = after.data
    change.entries = after.entries
    change.overrides = after.overrides
    change.visibility = after.visibility
    change.locked = after.locked
    history = list(change.source_ref.get("migrations") or [])
    history.append(
        {
            "from": have,
            "to": to,
            "at": now.isoformat(),
            "by": str(ctx.user.id),
            "dropped": [
                {"path": c.path, "rows": c.rows} for c in plan["changed"] if c.dropped
            ],
        }
    )
    change.source_ref["migrations"] = history
    said = _summary(plan["changed"])
    summary = f"Updated to version {to}" + (f": {said}" if said else "")
    resolved, evaluation = await S._save(
        db, ctx, change, kind="migration", summary=summary
    )
    return await S.sheet_out(db, ctx, resolved=resolved, evaluation=evaluation)
