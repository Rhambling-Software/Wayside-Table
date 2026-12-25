"""Reading another tool's character into a Wayside Table sheet (#958, D82).

An importer is **pure**: it takes what the other tool gave (a parsed JSON
document, a PDF's form fields) and the pack's ``imports.<tool>`` map, and
answers an :class:`ImportResult` — the sheet's values, the content rows it
asks for (by name; the server resolves them against the campaign's rules), and
a :class:`Report` of what was read and what was not. No database, no network,
no file system, no AI. The server (:mod:`app.services.sheet_import`) checks the
result against the campaign's definition, matches names to rules records, and
saves — or only shows it.

Pathbuilder's format is undocumented, so this is an importer and never a
storage format: the sheet is Wayside Table's afterwards.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from app.services import sheet_values


class ImportRefused(Exception):
    """The input is not something this importer reads: a ``detail`` fit for
    the user, and the HTTP ``status`` (422 by default)."""

    def __init__(self, detail: str, status: int = 422):
        super().__init__(detail)
        self.detail = detail
        self.status = status


@dataclass
class EntryDraft:
    """One content row the import asks for: a feat, an item, a spell."""

    #: The sheet's list (``feats``, ``inventory``…).
    field: str
    #: The rules record's kind (``feat``, ``item``, ``spell``).
    kind: str
    #: The name to look up in the campaign's rules.
    match_name: str
    #: The name the row is shown under (``Additional Lore (Farming)``).
    name: str
    fields: dict[str, Any] = field(default_factory=dict)
    overrides: dict[str, Any] = field(default_factory=dict)
    #: Where in the source it came from, for the report.
    source: str = ""
    #: The rules record's id in the source's own library (a Foundry
    #: compendium document id), tried before the name.
    ref_id: str | None = None
    #: The record's slug in that library, tried between the id and the name.
    slug: str | None = None

    def item(self) -> dict[str, Any]:
        """The ``add_entry`` body for this row (without a ``ref``)."""
        out: dict[str, Any] = {
            "field": self.field,
            "kind": self.kind,
            "name": self.name,
            "fields": dict(self.fields),
            "overrides": dict(self.overrides),
        }
        return out


@dataclass
class Report:
    """What was read, what was not, and what to look at (D82)."""

    #: ``{path, source, value}`` — a sheet value that was read.
    read: list[dict[str, Any]] = field(default_factory=list)
    #: ``{source, value, reason}`` — something in the source that did not land.
    not_read: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def skipped(self, source: str, value: Any, reason: str) -> None:
        self.not_read.append(
            {"source": source, "value": _show(value), "reason": reason}
        )

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)


def _show(value: Any) -> Any:
    """A value as the report shows it: short, and never a structure."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    text = value if isinstance(value, str) else repr(value)
    return text if len(text) <= 120 else text[:117] + "…"


@dataclass
class Check:
    """A number the other tool worked out, to hold the sheet's against."""

    path: str
    theirs: int | float
    source: str


@dataclass
class ImportResult:
    """An importer's answer."""

    #: ``json`` or ``sheet`` (the PDF).
    format: str
    #: ``{kind: "pathbuilder", id, name, format}`` — provenance (D82).
    source_ref: dict[str, Any]
    #: ``{field path: value}``, to be checked and written as a PATCH's data.
    data: dict[str, Any] = field(default_factory=dict)
    #: Where each ``data`` path came from (the report's "read").
    sources: dict[str, str] = field(default_factory=dict)
    entries: list[EntryDraft] = field(default_factory=list)
    report: Report = field(default_factory=Report)
    checks: list[Check] = field(default_factory=list)

    def put(self, path: str, value: Any, source: str) -> None:
        self.data[path] = value
        self.sources[path] = source

    def drop(self, path: str) -> None:
        self.data.pop(path, None)
        self.sources.pop(path, None)


def fit(
    result: ImportResult,
    fields: Mapping[str, Mapping[str, Any]],
    scales: Mapping[str, Any] | None,
) -> ImportResult:
    """Hold *result* to the definition: a value its field refuses, a field the
    sheet does not have and a list that takes no such kind move from ``data``
    and ``entries`` to the report's "not read", saying why. Values come out
    normalised as the sheet would store them."""
    for path in list(result.data):
        spec = fields.get(path)
        source = result.sources.get(path, path)
        value = result.data[path]
        if spec is None:
            result.report.skipped(source, value, "This sheet has no such field.")
            result.drop(path)
            continue
        clean, problems = sheet_values.check(spec, value, path, scales=scales)
        if problems:
            result.report.skipped(source, value, f"Doesn't fit: {problems[0][1]}.")
            result.drop(path)
            continue
        result.data[path] = clean
    kept: list[EntryDraft] = []
    for draft in result.entries:
        spec = fields.get(draft.field)
        if spec is None or spec.get("type") != "entries":
            result.report.skipped(
                draft.source or draft.name, draft.name, "This sheet has no such list."
            )
            continue
        kinds = spec.get("kinds") or []
        if kinds and draft.kind not in kinds:
            result.report.skipped(
                draft.source or draft.name,
                draft.name,
                f"The {spec.get('label') or draft.field} list takes {', '.join(kinds)}.",
            )
            continue
        kept.append(draft)
    result.entries = kept
    return result
