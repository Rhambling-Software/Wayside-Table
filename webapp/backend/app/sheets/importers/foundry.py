"""Reading a Foundry pf2e actor's build into a Wayside Table sheet (#1249).

Pure, like the Pathbuilder importer beside it: the build projection the
module reported (``app.foundry.adapters.pf2e_character.project_build``) and
the pack's ``imports.foundry`` map in, an :class:`ImportResult` out. The server
(:mod:`app.services.sheet_import`) fits it to the definition, matches rows to
rules records (by compendium id, then slug, then name), merges lists three
ways against the last sync, and saves a new version.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.sheets.importers import EntryDraft, ImportResult

SOURCE = "foundry"

DEFAULT_MAPPING: dict[str, Any] = {
    "lists": {
        "feats": "feats",
        "class_features": "class_features",
        "inventory": "inventory",
        "spells": "spells",
        "cantrips": "cantrips",
        "focus_spells": "focus_spells",
    },
    "lores": "lores",
    # What a row's fields may carry; anything else is left out.
    "row_fields": {
        "feats": ["slot", "level"],
        "class_features": ["slot", "level"],
        "inventory": ["qty", "where", "invested"],
        "spells": ["rank", "prepared"],
        "cantrips": [],
        "focus_spells": [],
    },
    "kinds": {
        "feats": "feat",
        "class_features": "feat",
        "inventory": "item",
        "spells": "spell",
        "cantrips": "spell",
        "focus_spells": "spell",
    },
}


def default_mapping() -> Mapping[str, Any]:
    return DEFAULT_MAPPING


def from_projection(
    projection: Mapping[str, Any],
    mapping: Mapping[str, Any] | None = None,
    *,
    document_id: str | None = None,
    include_consumables: bool = True,
) -> ImportResult:
    """The projection as an :class:`ImportResult`. *include_consumables*:
    consumables and ammunition are read in as inventory rows (their counts are
    play state afterwards, and not part of the build's hash)."""
    m = mapping or DEFAULT_MAPPING
    scalars = projection.get("scalars") or {}
    name = scalars.get("name")
    result = ImportResult(
        format="foundry",
        source_ref={
            "kind": SOURCE,
            "id": document_id,
            "name": name if isinstance(name, str) else None,
            "format": "foundry",
        },
    )
    for path, value in scalars.items():
        result.put(path, value, f"actor.{path}")
    lores = projection.get("lores")
    if isinstance(lores, list) and lores:
        result.put(
            m.get("lores", "lores"),
            [{"name": r["name"], "rank": r["rank"]} for r in lores],
            "lores",
        )
    lists: Mapping[str, str] = m.get("lists", {})
    fields_ok: Mapping[str, list] = m.get("row_fields", {})
    kinds: Mapping[str, str] = m.get("kinds", {})
    buckets = dict(projection.get("lists") or {})
    if include_consumables:
        buckets["inventory"] = list(buckets.get("inventory") or []) + list(
            (projection.get("extras") or {}).get("consumables") or []
        )
    for bucket, rows in buckets.items():
        field = lists.get(bucket)
        if field is None or not isinstance(rows, list):
            continue
        allowed = set(fields_ok.get(bucket, []))
        for i, row in enumerate(rows):
            if not isinstance(row, Mapping) or not isinstance(row.get("name"), str):
                continue
            fields = {
                k: v for k, v in (row.get("fields") or {}).items() if k in allowed
            }
            result.entries.append(
                EntryDraft(
                    field=field,
                    kind=kinds.get(bucket, row.get("kind") or "item"),
                    match_name=row["name"],
                    name=row["name"],
                    fields=fields,
                    source=f"{bucket}[{i}]",
                    ref_id=row.get("source")
                    if isinstance(row.get("source"), str)
                    else None,
                    slug=row.get("slug") if isinstance(row.get("slug"), str) else None,
                )
            )
    for line in projection.get("notes") or []:
        if isinstance(line, str):
            result.report.skipped("actor", line[:120], "Not on the sheet.")
    return result
