"""The definition validator (lane 11, contract §3.2 "Validator").

``validate(definition, *, existing_versions, fixtures)`` returns a
``Report``: errors stop a definition, warnings do not, and the fixtures
line says how many of the definition's own fixtures evaluate to what they
expect. The upload report (ADMIN-11) shows it as it is, did-you-mean
suggestions included.

The checks, by the contract's numbering:

1. structure (Pydantic), ``sheet.system``/``entity_kind`` match the pack,
   size ≤ 512 KiB, ≤ 2,000 fields after repeat expansion, expressions
   ≤ 2,000 characters, nesting ≤ 64;
2. every expression parses;
3. every ``@path`` resolves (did-you-mean within 2 edits), ``lookup``/
   ``step`` name a table, ``rank`` takes a rank field;
4. no dice in expressions;
5. no cycles among computed/``when``/modifier edges;
6. a derivation names one label per top-level ``+``/``-`` term;
7. views, reveal groups, generators, steps, levels, advancement and the
   other lists name real fields/generators;
8. a pack's version is above every version already stored;
9. warnings: a block view has a heading, reminders exist, ``imports.generic``
   exists, a licence that needs a notice has one;
10. fixtures evaluate to their expected values.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.sheets import dice
from app.sheets import expr as E
from app.sheets.definition_model import Definition, canonical_json
from app.sheets.evaluator import (
    CompiledDefinition,
    Issue,
    _compile,
    did_you_mean,
    function_hint,
    evaluate,
    fields_declared,
    glob_match,
    values_equal,
)
from app.sheets.definition_model import digest as definition_digest

# A definition can come from an uploaded pack, so its size is bounded: bytes
# because it is stored and sent to every browser, fields because repeat groups
# multiply and each is evaluated, nesting so the recursive walks can't overflow
# the stack. What evaluating it may cost is bounded by ``expr.MAX_WORK``.
MAX_BYTES = 512 * 1024
MAX_FIELDS = 2000
MAX_NESTING = 64
BUILTIN_DIR = Path(__file__).with_name("builtin")
NOTICE_LICENCES = ("orc",)
WARNING_CODES = frozenset(
    {
        "unused_modifier",
        "no_heading",
        "no_block",
        "no_reminders",
        "no_generic_import",
        "licence_notice",
    }
)
_DICE_PATH = re.compile(r"@[A-Za-z0-9_$.]+(?:\[\*\][A-Za-z0-9_$.]*)*")


class Report:
    def __init__(self) -> None:
        self.errors: list[Issue] = []
        self.warnings: list[Issue] = []
        self.fixtures: dict[str, Any] = {"passed": 0, "failed": 0, "failures": []}
        self.field_count = 0

    @property
    def ok(self) -> bool:
        return not self.errors and not self.fixtures["failed"]

    def add(self, issue: Issue) -> None:
        (self.warnings if issue.code in WARNING_CODES else self.errors).append(issue)

    def error(self, code: str, message: str, where: str, **kw: Any) -> None:
        self.errors.append(Issue(code, message, where, **kw))

    def warn(self, code: str, message: str, where: str, **kw: Any) -> None:
        self.warnings.append(Issue(code, message, where, **kw))

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "errors": [i.to_dict() for i in self.errors],
            "warnings": [i.to_dict() for i in self.warnings],
            "fixtures": self.fixtures,
            "field_count": self.field_count,
        }


def _depth(document: Any) -> int:
    deepest = 0
    stack = [(document, 1)]
    while stack:
        node, d = stack.pop()
        if isinstance(node, Mapping):
            deepest = max(deepest, d)
            stack.extend((v, d + 1) for v in node.values())
        elif isinstance(node, list):
            deepest = max(deepest, d)
            stack.extend((v, d + 1) for v in node)
    return deepest


def _loc(loc: Iterable[Any]) -> str:
    out = ""
    for part in loc:
        out += (
            f"[{part}]" if isinstance(part, int) else (f".{part}" if out else str(part))
        )
    return out


class _Checker:
    def __init__(self, cd: CompiledDefinition, report: Report):
        self.cd = cd
        self.report = report
        self.rank_fields = cd.rank_fields()
        self.names = cd.path_names()

    # expressions not owned by a field ---------------------------------------

    def expr(
        self,
        src: Any,
        where: str,
        *,
        bound: frozenset[str] = frozenset(),
        paths: bool = True,
    ) -> None:
        try:
            compiled = E.compile_expr(src, bound=bound)
        except E.ExprError as exc:
            self.report.error(
                exc.code,
                exc.message,
                where,
                at=exc.at,
                path=exc.path,
                suggestion=function_hint(exc),
            )
            return
        if not paths:
            return
        for exc in E.check_names(
            compiled,
            tables=self.cd.tables,
            rank_fields=self.rank_fields,
            scales=self.cd.scales,
        ):
            self.report.error(exc.code, exc.message, where, at=exc.at, path=exc.path)
        for node in compiled.paths():
            _, issue = self.cd.resolve(node)
            if issue is not None:
                issue.where = where
                self.report.add(issue)

    # field references --------------------------------------------------------

    def exists(self, name: str) -> bool:
        """A field path, a resource/percentile sub-path, a glob matching at
        least one field, or ``<list field>[*].<column>``."""
        if name in self.cd.fields or name in self.names:
            return True
        if E.STAR in name:
            prefix, _, rest = name.partition(E.STAR)
            f = self.cd.fields.get(prefix)
            cols = self.cd.list_columns(f) if f is not None else None
            if cols is None:
                return False
            col = rest.lstrip(".").split(".")[0]
            return col == "" or col in cols
        if "*" in name:
            glob = tuple(name.split("."))
            return any(glob_match(glob, p) for p in self.cd.fields)
        return False

    def ref(self, name: Any, where: str) -> None:
        if not isinstance(name, str) or not self.exists(name):
            hint = did_you_mean(str(name), self.names)
            self.report.error(
                "unknown_path",
                f"'{name}' is not a field of this definition",
                where,
                path=str(name),
                suggestion=hint,
            )


def validate(
    definition: Any,
    *,
    existing_versions: Iterable[int] = (),
    fixtures: Mapping[str, Any] | None = None,
    expect_system: str | None = None,
    expect_kind: str | None = None,
    previous: Mapping[int, Mapping[str, Any]] | None = None,
) -> Report:
    """Validate one definition document. ``fixtures`` maps a file name to a
    sheet fixture (contract §3.5; ``definition`` may be omitted).
    ``previous`` maps the versions already stored for this system and kind to
    their documents: with it, a migration's source paths are checked against
    the version it starts from."""
    report = Report()
    fixtures = fixtures or {}

    # 1. Size, nesting, structure.
    if not isinstance(definition, Mapping):
        report.error("schema", "a definition is a JSON object", "")
        return _no_fixtures(report, fixtures)
    size = len(canonical_json(definition).encode("utf-8"))
    if size > MAX_BYTES:
        report.error(
            "limit", f"the definition is {size:,} bytes; the most is {MAX_BYTES:,}", ""
        )
    if _depth(definition) > MAX_NESTING:
        report.error(
            "limit", f"the definition is nested more than {MAX_NESTING} deep", ""
        )
    if report.errors:
        return _no_fixtures(report, fixtures)
    try:
        model = Definition.model_validate(definition)
    except ValidationError as exc:
        for err in exc.errors():
            report.error("schema", err["msg"], _loc(err["loc"]))
        return _no_fixtures(report, fixtures)

    sheet = model.sheet
    if expect_system is not None and sheet.system != expect_system:
        report.error(
            "mismatch",
            f"sheet.system is '{sheet.system}', not '{expect_system}'",
            "sheet.system",
        )
    if expect_kind is not None and sheet.entity_kind != expect_kind:
        report.error(
            "mismatch",
            f"sheet.entity_kind is '{sheet.entity_kind}', not '{expect_kind}'",
            "sheet.entity_kind",
        )
    # 8. Versions only go up.
    existing = [v for v in existing_versions if isinstance(v, int)]
    if existing and sheet.version <= max(existing):
        report.error(
            "version",
            f"version {sheet.version} is not above the stored version {max(existing)}",
            "sheet.version",
        )

    # Counted before anything is expanded: a small file can ask for half a
    # million fields (#1707).
    report.field_count = fields_declared(definition)
    if report.field_count > MAX_FIELDS:
        report.error(
            "limit",
            f"{report.field_count:,} fields after repeat expansion; the most is {MAX_FIELDS:,}",
            "",
        )
        return _no_fixtures(report, fixtures)

    # 2–6. Compile: parse, names, paths, dice, derivations, cycles.
    cd = _compile(definition, definition_digest(definition))
    report.field_count = len(cd.fields)
    for issue in cd.issues:
        report.add(issue)

    check = _Checker(cd, report)
    _check_fields(check, definition)
    _check_other_expressions(check, model)
    _check_references(check, model, definition)
    _check_sheet_layout(check, model)
    _check_warnings(check, model)
    _check_migrations(check, model, previous)

    # 10. Fixtures.
    for name in sorted(fixtures):
        failures = run_fixture(fixtures[name], definition, file=name)
        if failures:
            report.fixtures["failed"] += 1
            report.fixtures["failures"].extend(failures)
        else:
            report.fixtures["passed"] += 1
    return report


def _no_fixtures(report: Report, fixtures: Mapping[str, Any]) -> Report:
    report.fixtures["failed"] = len(fixtures)
    report.fixtures["failures"] = [
        {"file": name, "path": "", "expected": "a valid definition", "got": None}
        for name in sorted(fixtures)
    ]
    return report


def _check_fields(check: _Checker, definition: Mapping) -> None:
    cd = check.cd
    generators = definition.get("generators") or {}
    for path, f in cd.fields.items():
        spec = f.spec
        gen = spec.get("generator")
        if gen is not None and gen not in generators:
            check.report.error(
                "unknown_generator",
                f"there is no generator '{gen}'",
                f"{f.where}.generator",
                suggestion=did_you_mean(gen, list(generators)),
            )
        if f.type == "rank" and spec.get("scale") not in cd.scales:
            check.report.error(
                "unknown_scale",
                f"there is no scale '{spec.get('scale')}'",
                f"{f.where}.scale",
                suggestion=did_you_mean(str(spec.get("scale")), list(cd.scales)),
            )
        # A row's own `when` (rows/entries columns) may use row.* and entry.*.
        for col_name, col in (spec.get("row") or {}).items():
            if isinstance(col, Mapping) and col.get("when") is not None:
                check.expr(
                    col["when"], f"{f.where}.row.{col_name}.when", bound=E.ALL_LOCALS
                )
    for kind, spec in (definition.get("entries") or {}).items():
        for col_name, col in (spec.get("row") or {}).items():
            if isinstance(col, Mapping) and col.get("when") is not None:
                check.expr(
                    col["when"],
                    f"entries.{kind}.row.{col_name}.when",
                    bound=E.ALL_LOCALS,
                )


def _view_pages(model: Definition):
    """Every sheet view's pages with their path: ``sheet`` and each edition."""
    yield "views.sheet", model.views.sheet
    for edition, pages in model.views.sheet_editions.items():
        yield f"views.sheet_editions.{edition}", pages


def _check_other_expressions(check: _Checker, model: Definition) -> None:
    for prefix, pages in _view_pages(model):
        for i, page in enumerate(pages):
            if page.when is not None:
                check.expr(page.when, f"{prefix}[{i}].when")
    for n, level in model.levels.items():
        if isinstance(level.hp, (str, int, float)):
            check.expr(level.hp, f"levels.{n}.hp")
    if model.advancement is not None:
        for i, op in enumerate(model.advancement.on_level):
            check.expr(op.value, f"advancement.on_level[{i}].value")
    for kind, mapping in model.project_from.items():
        for path, src in mapping.items():
            # Over the *other* definition, so parse only.
            check.expr(src, f"project_from.{kind}.{path}", paths=False)
    for gkey, gen in model.generators.items():
        for i, method in enumerate(gen.methods):
            where = f"generators.{gkey}.methods[{i}]"
            if method.kind == "fixed":
                check.expr(method.expr, f"{where}.expr")
            elif method.kind == "roll":
                problem = dice.validate(method.expr)
                if problem is not None:
                    check.report.error(
                        "dice", problem.message, f"{where}.expr", at=problem.at
                    )
                for m in _DICE_PATH.finditer(method.expr):
                    check.expr(m.group(0), f"{where}.expr")
            elif method.kind == "point_buy":
                if method.floor > method.ceil:
                    check.report.error("generator", "floor is above ceil", where)
                else:
                    missing = [
                        str(v)
                        for v in range(method.floor, method.ceil + 1)
                        if str(v) not in method.cost
                    ]
                    if missing:
                        check.report.error(
                            "generator",
                            f"no cost for {', '.join(missing)}",
                            f"{where}.cost",
                        )


def _check_sheet_layout(check: _Checker, model: Definition) -> None:
    """Placement (#1513): ``column`` and ``span`` mean something only on a
    ``layout: "sheet"`` page, ``area`` only on a ``layout: "paper"`` page, and a
    group must fit inside the page's columns."""
    for prefix, pages in _view_pages(model):
        for i, page in enumerate(pages):
            _check_page_layout(check, page, f"{prefix}[{i}]")


def _check_page_layout(check: _Checker, page: Any, where: str) -> None:
    is_sheet = page.layout == "sheet"
    is_paper = page.layout == "paper"
    if page.columns is not None and not (is_sheet or is_paper):
        check.report.error(
            "layout",
            "columns is only for a page whose layout is 'sheet' or 'paper'",
            f"{where}.columns",
        )
    if is_sheet and page.columns is not None and page.columns > 3:
        check.report.error(
            "layout",
            "a 'sheet' page has at most 3 columns (use 'paper' for more)",
            f"{where}.columns",
        )
    columns = page.columns or (12 if is_paper else 3)
    for j, group in enumerate(page.groups):
        at = f"{where}.groups[{j}]"
        for key in ("column", "span"):
            if getattr(group, key) is not None and not is_sheet:
                check.report.error(
                    "layout",
                    f"{key} is only for a group on a page whose layout is 'sheet'",
                    f"{at}.{key}",
                )
        if group.area is not None and not is_paper:
            check.report.error(
                "layout",
                "area is only for a group on a page whose layout is 'paper'",
                f"{at}.area",
            )
        if is_sheet:
            column, span = group.column or 1, group.span or 1
            if column + span - 1 > columns:
                check.report.error(
                    "layout",
                    f"column {column} with span {span} runs past the page's "
                    f"{columns} columns",
                    at,
                )
        if is_paper and group.area is not None:
            area = group.area
            if area.col + area.span - 1 > columns:
                check.report.error(
                    "layout",
                    f"col {area.col} with span {area.span} runs past the page's "
                    f"{columns} columns",
                    f"{at}.area",
                )
        if group.style in ("box", "boxes") and not (is_sheet or is_paper):
            check.report.error(
                "layout",
                f"style '{group.style}' is only for a sheet or paper page",
                f"{at}.style",
            )
        if group.style in PAPER_ONLY_STYLES and not is_paper:
            check.report.error(
                "layout",
                f"style '{group.style}' is only for a paper page",
                f"{at}.style",
            )
    if page.captions is not None and not is_paper:
        check.report.error(
            "layout",
            "captions is only for a page whose layout is 'paper'",
            f"{where}.captions",
        )


#: An optional rule's key (#1513): read as ``@ext.option_<key>``.
OPTION_KEY = re.compile(r"[a-z][a-z0-9_]{0,40}")

#: The printed sheet's own shapes (#1513): drawn only on a paper page.
PAPER_ONLY_STYLES = frozenset(
    {
        "banner",
        "oval",
        "shield",
        "pool",
        "ability",
        "ruled",
        "toggle",
        "checks",
        "stats",
        "slots",
        "spells",
        "attune",
        "levels",
    }
)


def _check_references(check: _Checker, model: Definition, definition: Mapping) -> None:
    for key in model.options:
        if not OPTION_KEY.fullmatch(key):
            check.report.error(
                "options",
                f"'{key}' is not an option key (lower case, digits and _)",
                f"options.{key}",
            )
    for path, columns in model.hot_rows.items():
        spec = (definition.get("fields") or {}).get(path)
        if not isinstance(spec, Mapping) or spec.get("type") not in ("rows", "entries"):
            check.report.error(
                "hot_rows",
                f"'{path}' is not a list of this definition",
                f"hot_rows.{path}",
            )
            continue
        cols = row_columns(definition, spec)
        for column in columns:
            if column not in cols:
                check.report.error(
                    "hot_rows",
                    f"'{column}' is not a column of '{path}'",
                    f"hot_rows.{path}",
                )
    generators = set(model.generators)
    for gkey in model.generators:
        check.ref(gkey, f"generators.{gkey}")
    for i, step in enumerate(model.steps):
        for j, name in enumerate(step.fields):
            check.ref(name, f"steps[{i}].fields[{j}]")
        for j, choose in enumerate(step.choose):
            if isinstance(choose.from_, str):
                check.expr(choose.from_, f"steps[{i}].choose[{j}].from", paths=False)
    for n, level in model.levels.items():
        if not n.isdigit():
            check.report.error("schema", "a level is a whole number", f"levels.{n}")
        if level.hp is not None and not isinstance(level.hp, (str, int, float)):
            if level.hp.generator not in generators:
                check.report.error(
                    "unknown_generator",
                    f"there is no generator '{level.hp.generator}'",
                    f"levels.{n}.hp.generator",
                    suggestion=did_you_mean(level.hp.generator, list(generators)),
                )
    adv = model.advancement
    if adv is not None:
        for key in ("current", "next", "level"):
            value = getattr(adv, key)
            if value is not None:
                check.ref(value, f"advancement.{key}")
        for i, op in enumerate(adv.on_level):
            check.ref(op.path, f"advancement.on_level[{i}].path")
    reveal_ids = {r.id for r in model.reveal}
    for prefix, pages in _view_pages(model):
        for i, page in enumerate(pages):
            for j, group in enumerate(page.groups):
                for k, block in enumerate(group.blocks):
                    if block.field is not None:
                        check.ref(
                            block.field,
                            f"{prefix}[{i}].groups[{j}].blocks[{k}].field",
                        )
    for i, item in enumerate(model.views.block):
        if item.field is not None:
            check.ref(item.field, f"views.block[{i}].field")
        for j, name in enumerate(item.fields or []):
            check.ref(name, f"views.block[{i}].fields[{j}]")
        if item.group is not None and item.group not in reveal_ids:
            check.report.error(
                "unknown_reveal",
                f"there is no reveal group '{item.group}'",
                f"views.block[{i}].group",
                suggestion=did_you_mean(item.group, sorted(reveal_ids)),
            )
    for i, group in enumerate(model.reveal):
        for j, name in enumerate(group.fields):
            check.ref(name, f"reveal[{i}].fields[{j}]")
    for i, name in enumerate(model.draft_fields):
        check.ref(name, f"draft_fields[{i}]")
    for legacy, name in model.legacy_map.items():
        check.ref(name, f"legacy_map.{legacy}")
    for kind, mapping in model.project_from.items():
        for path in mapping:
            check.ref(path, f"project_from.{kind}")
    for rkey, rest in model.rests.items():
        for i, op in enumerate(rest.ops):
            _check_rest_op(check, op, f"rests.{rkey}.ops[{i}]")


def _check_migrations(
    check: _Checker,
    model: Definition,
    previous: Mapping[int, Mapping[str, Any]] | None,
) -> None:
    """D83: a definition carries the migrations that arrive at its own
    version. Each is held to this definition (the paths it writes, the
    expressions it works out) and, when the earlier version is known, to
    that one (the paths it reads)."""
    report = check.report
    seen: set[tuple[int, int]] = set()
    for i, mig in enumerate(model.migrations):
        where = f"migrations[{i}]"
        if mig.to != model.sheet.version:
            report.error(
                "migration",
                f"this is version {model.sheet.version}, and a migration here "
                f"arrives at version {mig.to}",
                f"{where}.to",
            )
        if (mig.from_, mig.to) in seen:
            report.error(
                "migration",
                f"two migrations go from version {mig.from_} to {mig.to}",
                where,
            )
        seen.add((mig.from_, mig.to))
        source: _Checker | None = None
        if previous is not None:
            doc = previous.get(mig.from_)
            if doc is None:
                report.error(
                    "migration",
                    f"there is no stored version {mig.from_} to migrate from",
                    f"{where}.from",
                )
            else:
                source = _Checker(_compile(doc, definition_digest(doc)), Report())
        for j, op in enumerate(mig.ops):
            at = f"{where}.ops[{j}]"
            if op.op in ("default", "compute"):
                writes, reads = [("path", op.path)], []
            elif op.op == "drop":
                writes, reads = [], [("path", op.path)]
            else:
                writes = [("to_path", op.to_path)]
                reads = [("from_path", op.from_path)]
            for key, path in writes:
                check.ref(path, f"{at}.{key}")
            if source is not None:
                for key, path in reads:
                    if not source.exists(path):
                        report.error(
                            "unknown_path",
                            f"'{path}' is not a field of version {mig.from_}",
                            f"{at}.{key}",
                            path=path,
                            suggestion=did_you_mean(path, source.names),
                        )
            if op.op == "compute":
                spec = check.cd.fields.get(op.path)
                if spec is not None and spec.spec.get("type") in (
                    "computed",
                    "derived_rows",
                ):
                    report.error(
                        "migration",
                        f"'{op.path}' is worked out by the sheet; a migration "
                        "can only set a value someone types",
                        f"{at}.path",
                    )
                try:
                    compiled = E.compile_expr(op.expr)
                except E.ExprError as exc:
                    report.error(exc.code, exc.message, f"{at}.expr", at=exc.at)
                else:
                    for exc in E.check_names(
                        compiled,
                        tables=check.cd.tables,
                        rank_fields=check.rank_fields,
                        scales=check.cd.scales,
                    ):
                        report.error(exc.code, exc.message, f"{at}.expr", at=exc.at)


def row_columns(definition: Mapping, spec: Mapping) -> dict[str, Mapping]:
    """The columns a list field's rows keep: a ``rows`` field's ``row``; an
    ``entries`` field's own ``row`` and each of its kinds' (``entries.<kind>.row``)."""
    out: dict[str, Mapping] = {}
    if spec.get("type") == "entries":
        kinds = definition.get("entries") or {}
        for kind in spec.get("kinds") or []:
            out.update(((kinds.get(kind) or {}).get("row")) or {})
    out.update(spec.get("row") or {})
    return out


def _check_rest_op(check: _Checker, op: Any, where: str) -> None:
    """A rest's op (lane 11 PR 11): its paths name fields of the right type,
    its expressions parse and resolve (``where`` over ``row.*``)."""
    fields = check.cd.fields

    def typed(path: str, types: tuple[str, ...], at: str) -> None:
        if "*" in path:
            glob = tuple(path.split("."))
            found = [f for p, f in fields.items() if glob_match(glob, p)]
        else:
            f = fields.get(path)
            found = [f] if f is not None else []
        if not found:
            check.ref(path, at)
            return
        if any(f.type not in types for f in found):
            check.report.error(
                "rest_op",
                f"'{path}' is not a {' or '.join(types)}",
                at,
                path=path,
            )

    if op.op == "restore":
        typed(op.path, ("resource",), f"{where}.path")
    elif op.op == "set":
        base, _, last = op.path.rpartition(".")
        if last == "temp" and fields.get(base) is not None:
            typed(base, ("resource",), f"{where}.path")
        else:
            typed(op.path, ("resource", "track"), f"{where}.path")
    elif op.op == "rows":
        typed(op.path, ("entries", "rows"), f"{where}.path")
        f = fields.get(op.path)
        cols = row_columns(check.cd.definition, f.spec) if f is not None else None
        if cols is not None and op.column not in cols:
            check.report.error(
                "rest_op",
                f"'{op.path}' has no column '{op.column}'",
                f"{where}.column",
                suggestion=did_you_mean(str(op.column), cols),
            )
    elif op.op == "spend":
        typed(op.path, ("resource",), f"{where}.path")
        typed(op.into, ("resource",), f"{where}.into")
    for key in ("value", "die", "each", "note"):
        src = getattr(op, key)
        if src is not None and not isinstance(src, bool):
            check.expr(src, f"{where}.{key}")
    if op.where is not None:
        check.expr(op.where, f"{where}.where", bound=frozenset({"row"}))


def _check_warnings(check: _Checker, model: Definition) -> None:
    sheet = model.sheet
    generic = sheet.system == "generic"
    if model.views.block and not any(
        item.type == "heading" for item in model.views.block
    ):
        check.report.warn("no_heading", "the block view has no heading", "views.block")
    if sheet.entity_kind == "creature" and not model.views.block:
        check.report.warn(
            "no_block", "a creature definition has no block view", "views"
        )
    if not generic and not model.reminders:
        check.report.warn("no_reminders", "there are no reminders", "reminders")
    if not generic and "generic" not in model.imports:
        check.report.warn(
            "no_generic_import",
            "there is no imports.generic, so generic sheets cannot be promoted",
            "imports",
        )
    lic = sheet.licence
    if lic is not None and not (lic.notice or "").strip():
        lid = lic.id.lower()
        if lid in NOTICE_LICENCES or lid.startswith("cc-by"):
            check.report.warn(
                "licence_notice",
                f"the {lic.id} licence needs a notice",
                "sheet.licence",
            )


# ── Fixtures ─────────────────────────────────────────────────────────────────


def load_builtin(ref: str) -> dict[str, Any]:
    """``"generic/character"`` -> ``builtin/generic/character.json``."""
    system, _, kind = ref.partition("/")
    path = BUILTIN_DIR / system / f"{kind}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _terms_as_lists(derivation: Mapping[str, Any] | None) -> list[list[Any]] | None:
    if derivation is None:
        return None
    return [
        [t["label"], t["value"]] + ([t["note"]] if "note" in t else [])
        for t in derivation.get("terms") or []
    ]


def run_fixture(
    doc: Mapping[str, Any],
    definition: Mapping[str, Any] | None = None,
    *,
    file: str = "",
) -> list[dict]:
    """Evaluate one sheet fixture; the failures, empty when it passes.

    ``expect`` may hold ``values`` (each listed path equals), ``derivations``
    (path -> the terms as ``[label, value]`` or ``[label, value, note]``),
    ``modifiers`` (path -> ``[label, value, applied]`` in order),
    ``overrides`` (path -> ``{value, computed, reason}``), ``absent`` (each
    listed path is absent), ``present`` (each is not), and ``errors`` (the
    exact set of ``{path, code}``; when omitted there must be none)."""
    target = doc.get("definition")
    if isinstance(target, str):
        target = load_builtin(target)
    if not isinstance(target, Mapping):
        target = definition
    failures: list[dict] = []

    def fail(path: str, expected: Any, got: Any) -> None:
        failures.append({"file": file, "path": path, "expected": expected, "got": got})

    if not isinstance(target, Mapping):
        fail("definition", "a definition", None)
        return failures
    sheet = {k: doc.get(k) for k in ("data", "entries", "resources", "overrides")}
    result = evaluate(target, sheet, doc.get("reference"), doc.get("ext"))
    expect = doc.get("expect") or {}

    for path, want in (expect.get("values") or {}).items():
        got = result["values"].get(path)
        if not values_equal(want, got):
            fail(f"values.{path}", want, got)
    for path, want in (expect.get("derivations") or {}).items():
        got = _terms_as_lists(result["derivations"].get(path))
        if got is None or len(got) != len(want):
            fail(f"derivations.{path}", want, got)
            continue
        for w, g in zip(want, got, strict=True):
            if (
                w[0] != g[0]
                or not values_equal(w[1], g[1])
                or (len(w) > 2 and (len(g) < 3 or w[2] != g[2]))
            ):
                fail(f"derivations.{path}", want, got)
                break
    for path, want in (expect.get("modifiers") or {}).items():
        d = result["derivations"].get(path)
        got = (
            [[m["label"], m["value"], m["applied"]] for m in d["modifiers"]]
            if d
            else None
        )
        if not values_equal(want, got):
            fail(f"modifiers.{path}", want, got)
    for path, want in (expect.get("overrides") or {}).items():
        d = result["derivations"].get(path)
        got = d.get("override") if d else None
        if got is None or any(not values_equal(v, got.get(k)) for k, v in want.items()):
            fail(f"overrides.{path}", want, got)
    for path in expect.get("absent") or []:
        if path not in result["absent"]:
            fail(f"absent.{path}", "absent", "present")
    for path in expect.get("present") or []:
        if path in result["absent"]:
            fail(f"present.{path}", "present", "absent")
    want_errors = {(e["path"], e["code"]) for e in expect.get("errors") or []}
    got_errors = {(e["path"], e["code"]) for e in result["errors"]}
    if want_errors != got_errors:
        fail(
            "errors",
            [{"path": p, "code": c} for p, c in sorted(want_errors)],
            [{"path": p, "code": c} for p, c in sorted(got_errors)],
        )
    return failures
