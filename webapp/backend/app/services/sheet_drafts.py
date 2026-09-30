"""What a stat-block draft fills: the creature definition's ``draft_fields``
(lane 11 PR 7, #737; IS-432, route #20).

``generate_statblock`` and ``convert_stats`` used to fill the twelve fields of
a system's legacy schema. They now fill the fields the campaign's **creature
sheet definition** names in ``draft_fields`` (``abilities.*.mod`` expanded),
checked by the sheet's own rules (``sheet_values``), and approving the draft
writes the page's **sheet** (``sheet_service.write_draft_values``), not
``stats``. A definition with no ``draft_fields`` (the generic one) has nothing
to target, and the generator keeps its free-form fallback.

The draft stages ``current_stats`` as::

    {"kind": "sheet_draft", "system", "definition_id", "definition_version",
     "values": {path: value}, "labels": {path: label}, "visibility": "gm"}

(``labels`` so the review can name each line before PR 14 draws it). A draft
staged before the upgrade still holds a legacy envelope; it is approved
through the compat shim.

Converting between *systems* is phase 2 (#958): a draft targets the
campaign's own system.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.services import sheet_definitions_service as defs
from app.services import sheet_values
from app.sheets import legacy

STAGED_KIND = "sheet_draft"
_VISIBILITIES = ("public", "gm")


def is_staged(value: Any) -> bool:
    return isinstance(value, Mapping) and value.get("kind") == STAGED_KIND


def _glob(spec: str, path: str) -> bool:
    a, b = spec.split("."), path.split(".")
    return len(a) == len(b) and all(x == "*" or x == y for x, y in zip(a, b))


def _type_text(spec: Mapping[str, Any]) -> str:
    t = spec.get("type")
    bounds = []
    if spec.get("min") is not None:
        bounds.append(f"at least {spec['min']}")
    if spec.get("max") is not None:
        bounds.append(f"at most {spec['max']}")
    tail = f" ({', '.join(bounds)})" if bounds else ""
    if t == "int":
        return f"a whole number{tail}"
    if t in ("modifier", "dots"):
        return f"a whole number, a modifier like 7 or -1{tail}"
    if t in ("number", "quantity", "percentile"):
        unit = f" in {spec['unit']}" if spec.get("unit") else ""
        return f"a number{unit}{tail}"
    if t == "str":
        return "a short text"
    if t == "text":
        return "a text"
    if t == "bool":
        return "true or false"
    if t == "enum":
        choices = ", ".join(str(c) for c in spec.get("choices") or [])
        free = " (or your own)" if spec.get("free") else ""
        return f"exactly one of: {choices}{free}" if choices else "a short text"
    if t == "tags":
        return "a JSON array of short texts"
    if t == "action_cost":
        return 'one of "one", "two", "three", "free", "reaction", "varies"'
    if t == "dice_expr":
        return "dice, like 2d6+4"
    if t == "die":
        return "a die, like d8"
    if t == "rows":
        cols = "; ".join(
            f"{k} ({_type_text(c)})"
            for k, c in (spec.get("row") or {}).items()
            if isinstance(c, Mapping)
        )
        return f"a JSON array of objects, each with: {cols}"
    return "a value"


@dataclass
class DraftTarget:
    """The fields one campaign's stat-block draft fills."""

    ref: defs.DefinitionRef
    paths: list[str]
    specs: dict[str, Mapping[str, Any]]
    labels: dict[str, str]
    scales: Mapping[str, Any]

    def describe(self) -> str:
        """The prompt's field list: ``- key — Label: type``."""
        return "\n".join(
            f"  - {p} — {self.labels[p]}: {_type_text(self.specs[p])}"
            for p in self.paths
        )

    def validate(self, values: Any) -> dict[str, Any]:
        """The values, cleaned by the sheet's own rules; ValueError naming
        every problem (the model's retry guidance, the router's 400)."""
        if not isinstance(values, Mapping):
            raise ValueError("values must be an object")
        out: dict[str, Any] = {}
        problems: list[str] = []
        for key, value in values.items():
            spec = self.specs.get(key)
            if spec is None:
                problems.append(f"Unknown stat field '{key}'")
                continue
            if value is None or value == "" or value == []:
                continue
            clean, found = sheet_values.check(spec, value, key, scales=self.scales)
            if found:
                problems.extend(f"'{path}' {message}" for path, message in found)
                continue
            out[key] = clean
        if problems:
            raise ValueError("; ".join(problems[:10]))
        return out

    def staged(self, values: Mapping[str, Any], visibility: str = "gm") -> dict:
        return {
            "kind": STAGED_KIND,
            "system": self.ref.system_key,
            "definition_id": str(self.ref.id),
            "definition_version": self.ref.version,
            "values": dict(values),
            "labels": {p: self.labels[p] for p in self.paths},
            "visibility": visibility if visibility in _VISIBILITIES else "gm",
        }


async def _target(db: AsyncSession, ref: defs.DefinitionRef) -> DraftTarget | None:
    cd = await defs.compiled(db, ref)
    fields = {path: f.spec for path, f in cd.fields.items()}
    paths: list[str] = []
    specs: dict[str, Mapping[str, Any]] = {}
    for want in cd.definition.get("draft_fields") or []:
        found = [p for p in fields if _glob(want, p)] if "*" in want else [want]
        for path in found:
            spec = legacy.spec_for(fields, path)
            if (
                spec is None
                or path in specs
                or spec.get("type") in sheet_values.NOT_WRITABLE
            ):
                continue
            paths.append(path)
            specs[path] = spec
    if not paths:
        return None
    return DraftTarget(
        ref=ref,
        paths=paths,
        specs=specs,
        labels={p: str(specs[p].get("label") or p) for p in paths},
        scales=cd.scales,
    )


async def for_campaign(
    db: AsyncSession, campaign: Campaign | None
) -> DraftTarget | None:
    """The campaign's creature definition's draft fields, or None when there
    is nothing to target (no linked system, or a definition without
    ``draft_fields`` — the generic one)."""
    if campaign is None or campaign.game_system_id is None:
        return None
    ref = await defs.for_campaign(db, campaign, "creature")
    if ref.system_id != campaign.game_system_id:
        return None
    return await _target(db, ref)


async def for_staged(db: AsyncSession, staged: Mapping[str, Any]) -> DraftTarget | None:
    """The target a staged draft was made against (its definition, even if
    a newer one has become active since)."""
    try:
        ref = await defs.get_ref(db, uuid.UUID(str(staged.get("definition_id"))))
    except ValueError:
        return None
    return await _target(db, ref) if ref is not None else None


def clean_staged(target: DraftTarget, value: Mapping[str, Any] | None) -> dict:
    """A GM's edit of the staged values in the review (#213): checked, and
    stamped again from the target (never the client's)."""
    value = value or {}
    visibility = value.get("visibility") or "gm"
    if visibility not in _VISIBILITIES:
        raise ValueError("stats visibility must be public or gm")
    return target.staged(target.validate(value.get("values") or {}), visibility)


__all__ = [
    "STAGED_KIND",
    "DraftTarget",
    "clean_staged",
    "for_campaign",
    "for_staged",
    "is_staged",
]
