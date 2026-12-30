"""The sheet evaluator (lane 11, #737; contract §3.4 "Evaluation order").

``evaluate(definition, sheet, reference, ext)`` turns a definition and one
sheet's source values into every derived value, with the named terms the
sheet prints under each (its *derivation*). The browser's
``src/sheets/evaluate.js`` is the same algorithm; the conformance fixtures
under ``conformance/sheet/`` pin them together.

A definition is compiled once per digest (``compile_definition``, an LRU):
``repeat`` groups are expanded into flat field paths with ``$`` substituted,
every expression is parsed, every ``@path`` is resolved against the
declared fields, and the dependency graph (computed/``when``/modifier
edges) gives a topological order. Compile problems are ``issues``; the
validator reports them, and the evaluator treats a field whose expression
did not parse as broken (null plus a runtime error) — it never throws.

Per field, in this order: ``when`` (false -> the field is *absent*, null to
its dependents), the base value (the expression, the source value or its
default, the hot resource), modifiers (``add`` stacked, then ``multiply``,
``upgrade``, ``downgrade``, ``cap``, ``override``), a manual override if the
field is ``overridable``, and ``round`` last.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from collections.abc import Mapping
from typing import Any

from app.sheets import expr as E
from app.sheets.definition_model import digest as definition_digest

HOT_TYPES = frozenset({"resource", "track"})
LIST_TYPES = frozenset({"rows", "entries", "derived_rows"})
# Types whose value is never modified: prose, lists, the hot half.
UNMODIFIED_TYPES = frozenset(
    {"richtext", "rows", "entries", "derived_rows", "resource", "track"}
)
ENTRY_ROW_KEYS = ("id", "kind", "name", "fields", "entry")
RESOURCE_SUBPATHS = ("current", "max", "temp")
MODES = ("add", "multiply", "override", "upgrade", "downgrade", "cap")
NUMERIC_MODES = frozenset({"add", "multiply", "upgrade", "downgrade", "cap"})

_CACHE_SIZE = 64
_CACHE: OrderedDict[str, CompiledDefinition] = OrderedDict()
_DYNAMIC: dict[tuple[str, frozenset[str]], E.Expr | E.ExprError] = {}
_DYNAMIC_SIZE = 4096


# ── Compile ──────────────────────────────────────────────────────────────────


class Issue:
    """Something the compile found. ``fatal`` issues break the expression
    they are in; the others are the validator's errors only."""

    __slots__ = ("code", "message", "where", "at", "path", "suggestion", "fatal")

    def __init__(
        self,
        code: str,
        message: str,
        where: str,
        *,
        at: int | None = None,
        path: str | None = None,
        suggestion: str | None = None,
        fatal: bool = False,
    ):
        self.code = code
        self.message = message
        self.where = where
        self.at = at
        self.path = path
        self.suggestion = suggestion
        self.fatal = fatal

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "where": self.where,
        }
        if self.at is not None:
            out["at"] = self.at
        if self.path is not None:
            out["path"] = self.path
        if self.suggestion is not None:
            out["suggestion"] = self.suggestion
        return out

    def key(self) -> tuple:
        return (self.code, self.where, self.at, self.message)


def levenshtein(a: str, b: str, limit: int = 2) -> int:
    """Edit distance, giving up (returning ``limit + 1``) once it must exceed
    ``limit``."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
        if min(cur) > limit:
            return limit + 1
        prev = cur
    return prev[-1]


def did_you_mean(name: str, candidates: Any, limit: int = 2) -> str | None:
    """The closest candidate within ``limit`` edits (ties: alphabetical)."""
    best: tuple[int, str] | None = None
    for cand in candidates:
        d = levenshtein(name, cand, limit)
        if d <= limit and (best is None or (d, cand) < best):
            best = (d, cand)
    return best[1] if best else None


def function_hint(exc: E.ExprError) -> str | None:
    """For an unknown_function error, the closest function name."""
    if exc.code != "unknown_function" or not exc.subject:
        return None
    return did_you_mean(exc.subject, E.FUNCTIONS)


def glob_match(glob: tuple[str, ...], path: str) -> bool:
    """``*`` matches exactly one dotted segment; other segments literally."""
    segs = path.split(".")
    if len(segs) != len(glob):
        return False
    return all(g == "*" or g == s for g, s in zip(glob, segs, strict=True))


def _round(value: Any, how: str | None) -> Any:
    if how is None or not E.is_number(value) or not math.isfinite(value):
        return value
    if how == "down":
        return float(math.floor(value))
    if how == "up":
        return float(math.ceil(value))
    return E.round_half_away(float(value))


class CColumn:
    __slots__ = ("name", "expr", "derivation", "terms", "selectors", "round", "stack")


class CField:
    __slots__ = (
        "path",
        "type",
        "spec",
        "where",
        "when",
        "expr",
        "max_expr",
        "filter",
        "over",
        "where_expr",
        "columns",
        "derivation",
        "terms",
        "selectors",
        "row_defaults",
        "broken",
    )

    def __init__(self, path: str, spec: Mapping[str, Any], where: str):
        self.path = path
        self.type = spec.get("type")
        self.spec = spec
        self.where = where
        self.when = self.expr = self.max_expr = self.filter = self.over = (
            self.where_expr
        ) = None
        self.columns: list[CColumn] = []
        # (label, note expr, label expr) per term
        self.derivation: list[tuple[str, E.Expr | None, E.Expr | None]] = []
        self.terms: list[tuple[int, E.Node]] = []
        self.selectors: list[str] = []
        self.row_defaults: dict[str, Any] = {}
        self.broken = False


class CMod:
    """A modifier ready to apply: from the definition, an entry, or a
    condition."""

    __slots__ = (
        "label",
        "target",
        "glob",
        "mode",
        "value",
        "when",
        "label_expr",
        "stack",
        "loc",
        "where",
        "broken",
    )

    def __init__(self):
        self.label: str = ""
        self.target = ""
        self.glob: tuple[str, ...] = ()
        self.mode = "add"
        self.value: E.Expr | None = None
        self.when: E.Expr | None = None
        self.label_expr: E.Expr | None = None
        self.stack = "untyped"
        self.loc: dict[str, Any] | None = None
        self.where = ""
        self.broken = False

    def matches(self, path: str, selectors: list[str]) -> bool:
        if glob_match(self.glob, path):
            return True
        return any(glob_match(self.glob, s) for s in selectors)


class CompiledDefinition:
    def __init__(self, definition: Mapping[str, Any], digest: str):
        self.definition = definition
        self.digest = digest
        self.tables: dict[str, Any] = dict(definition.get("tables") or {})
        self.scales: dict[str, Any] = dict(definition.get("scales") or {})
        self.fields: dict[str, CField] = {}
        self.modifiers: list[CMod] = []
        self.issues: list[Issue] = []
        self.kind_row_defaults: dict[str, dict[str, Any]] = {}
        self.order: list[str] = []
        self.max_nodes: dict[str, str] = {}  # "hp.max" -> "hp"
        self.deps: dict[str, list[str]] = {}
        self.cycles: list[list[str]] = []
        # every compiled expression: (where, expr, owner field path or None)
        self.exprs: list[tuple[str, E.Expr, str | None]] = []
        self._seen: set[tuple] = set()

    # issues -----------------------------------------------------------------

    def add_issue(self, issue: Issue) -> None:
        k = issue.key()
        if k not in self._seen:
            self._seen.add(k)
            self.issues.append(issue)

    def expr_issue(self, exc: E.ExprError, where: str, fatal: bool = True) -> None:
        self.add_issue(
            Issue(
                exc.code,
                exc.message,
                where,
                at=exc.at,
                path=exc.path,
                suggestion=function_hint(exc),
                fatal=fatal,
            )
        )

    # names ------------------------------------------------------------------

    def rank_fields(self) -> dict[str, str]:
        return {
            p: f.spec.get("scale") for p, f in self.fields.items() if f.type == "rank"
        }

    def path_names(self) -> list[str]:
        out: list[str] = []
        for p, f in self.fields.items():
            out.append(p)
            if f.type == "resource":
                out.extend(f"{p}.{s}" for s in RESOURCE_SUBPATHS)
            elif f.type == "percentile":
                out.extend(f"{p}.{d}" for d in f.spec.get("derive") or [])
            elif f.type == "entries":
                out.append(f"entries.{p}")
        return out

    def list_columns(self, f: CField) -> list[str] | None:
        if f.type == "entries":
            return list(ENTRY_ROW_KEYS)
        if f.type == "rows":
            return list((f.spec.get("row") or {}).keys())
        if f.type == "derived_rows":
            return [c.name for c in f.columns]
        return None

    def resolve(self, node: E.Path) -> tuple[str | None, Issue | None]:
        """Static resolution of a path: the dependency node it reads (or
        None for tables/ext/conditions/hot values), or an unknown_path issue
        carrying a did-you-mean."""
        segs = node.segs
        text = node.text
        head = segs[0]
        if head in ("tables", "ext", "conditions"):
            if head == "tables":
                table = self.tables.get(segs[1])
                key = ".".join(segs[2:])
                if isinstance(table, Mapping) and key not in table:
                    hint = did_you_mean(key, [str(k) for k in table])
                    return None, Issue(
                        "unknown_path",
                        f"table '{segs[1]}' has no key '{key}'",
                        "",
                        at=node.at,
                        path=text,
                        suggestion=f"@tables.{segs[1]}.{hint}" if hint else None,
                    )
            return None, None
        if node.star >= 0:
            prefix = node.key
            owner = prefix[len("entries.") :] if head == "entries" else prefix
            f = self.fields.get(owner)
            if (
                f is None
                or f.type not in LIST_TYPES
                or (head == "entries" and f.type != "entries")
            ):
                pool = [
                    (f"entries.{p}" if head == "entries" else p)
                    for p, g in self.fields.items()
                    if g.type in LIST_TYPES
                    and (head != "entries" or g.type == "entries")
                ]
                hint = did_you_mean(prefix, pool)
                return None, Issue(
                    "unknown_path",
                    f"{E.render_path(tuple(prefix.split('.')))} is not a list field",
                    "",
                    at=node.at,
                    path=text,
                    suggestion=f"@{hint}[*]" if hint else None,
                )
            rest = segs[node.star + 1 :]
            if rest and rest[0] != E.STAR:
                cols = self.list_columns(f) or []
                if rest[0] not in cols:
                    hint = did_you_mean(rest[0], cols)
                    return f.path, Issue(
                        "unknown_path",
                        f"the rows of '{f.path}' have no '{rest[0]}'",
                        "",
                        at=node.at,
                        path=text,
                        suggestion=f"@{prefix}[*].{hint}" if hint else None,
                    )
            return f.path, None
        full = node.key
        if head == "entries":
            owner = full[len("entries.") :]
            f = self.fields.get(owner)
            if f is not None and f.type == "entries":
                return owner, None
        elif full in self.fields:
            return full, None
        else:
            base, _, last = full.rpartition(".")
            f = self.fields.get(base)
            if f is not None:
                if f.type == "resource" and last in RESOURCE_SUBPATHS:
                    return (f"{base}.max" if last == "max" else base), None
                if f.type == "percentile" and last in (f.spec.get("derive") or []):
                    return base, None
        hint = did_you_mean(full, self.path_names())
        return None, Issue(
            "unknown_path",
            f"{text} is not a field of this definition",
            "",
            at=node.at,
            path=text,
            suggestion=f"@{hint}" if hint else None,
        )


def _subst_spec(spec: Any, binding: E.RepeatBinding) -> Any:
    """A repeat template's field with ``$`` substituted into its text keys
    (label, hint, group, selectors, derivation labels). Expressions are
    substituted by the lexer, so they are left alone here."""
    if not isinstance(spec, Mapping):
        return spec
    out = dict(spec)
    for key in ("label", "hint", "group"):
        if isinstance(out.get(key), str):
            out[key] = E.substitute_text(out[key], binding)
    if isinstance(out.get("selectors"), list):
        out["selectors"] = [
            E.substitute_text(s, binding) if isinstance(s, str) else s
            for s in out["selectors"]
        ]
    if isinstance(out.get("derivation"), list):
        items = []
        for item in out["derivation"]:
            if isinstance(item, str):
                items.append(E.substitute_text(item, binding))
            elif isinstance(item, Mapping) and isinstance(item.get("label"), str):
                items.append(
                    {**item, "label": E.substitute_text(item["label"], binding)}
                )
            else:
                items.append(item)
        out["derivation"] = items
    return out


def _row_defaults(row: Any) -> dict[str, Any]:
    if not isinstance(row, Mapping):
        return {}
    return {
        name: col["default"]
        for name, col in row.items()
        if isinstance(col, Mapping) and col.get("default") is not None
    }


def _compile_mod(
    cd: CompiledDefinition | None,
    spec: Any,
    where: str,
    *,
    bound: frozenset[str],
    repeat: E.RepeatBinding | None = None,
    dynamic: bool = False,
) -> tuple[CMod | None, list[E.ExprError]]:
    problems: list[E.ExprError] = []
    if (
        not isinstance(spec, Mapping)
        or not isinstance(spec.get("target"), str)
        or "value" not in spec
    ):
        return None, [E.ExprError("parse", "a modifier needs a target and a value", 0)]
    mode = spec.get("mode", "add")
    if mode not in MODES:
        return None, [E.ExprError("parse", f"unknown modifier mode '{mode}'", 0)]
    m = CMod()
    m.label = spec.get("label") if isinstance(spec.get("label"), str) else ""
    m.target = spec["target"]
    m.glob = tuple(m.target.split("."))
    m.mode = mode
    m.stack = spec.get("stack") if isinstance(spec.get("stack"), str) else "untyped"
    m.where = where
    for key in ("value", "when", "label_expr"):
        src = spec.get(key)
        if src is None:
            continue
        try:
            compiled = (
                _dynamic_expr(src, bound)
                if dynamic
                else E.compile_expr(src, repeat=repeat, bound=bound)
            )
        except E.ExprError as exc:
            problems.append(exc)
            m.broken = True
            continue
        setattr(m, key, compiled)
        if cd is not None:
            cd.exprs.append((f"{where}.{key}", compiled, None))
    if m.value is None:
        m.broken = True
    return m, problems


def _dynamic_expr(src: Any, bound: frozenset[str]) -> E.Expr:
    key = (str(src), bound)
    found = _DYNAMIC.get(key)
    if found is None:
        try:
            found = E.compile_expr(src, bound=bound)
        except E.ExprError as exc:
            found = exc
        if len(_DYNAMIC) >= _DYNAMIC_SIZE:
            _DYNAMIC.clear()
        _DYNAMIC[key] = found
    if isinstance(found, E.ExprError):
        raise found
    return found


def _compile_field(
    cd: CompiledDefinition, path: str, spec: Mapping, where: str, binding
) -> CField:
    f = CField(path, spec, where)
    f.selectors = [s for s in spec.get("selectors") or [] if isinstance(s, str)]

    def cx(src: Any, key: str, bound: frozenset[str] = frozenset()) -> E.Expr | None:
        try:
            compiled = E.compile_expr(src, repeat=binding, bound=bound)
        except E.ExprError as exc:
            cd.expr_issue(exc, f"{where}.{key}")
            f.broken = True
            return None
        cd.exprs.append((f"{where}.{key}", compiled, path))
        return compiled

    def derivation(
        items: Any, key: str, bound: frozenset[str]
    ) -> list[tuple[str, E.Expr | None, E.Expr | None]]:
        out: list[tuple[str, E.Expr | None, E.Expr | None]] = []
        for i, item in enumerate(items or []):
            if isinstance(item, str):
                out.append((item, None, None))
            elif isinstance(item, Mapping):
                # `note` and `note_expr` are the same thing (an expression);
                # `note_expr` is the spelling that says so.
                note_key = "note_expr" if item.get("note_expr") is not None else "note"
                note = item.get(note_key)
                label_expr = item.get("label_expr")
                out.append(
                    (
                        str(item.get("label", "")),
                        cx(note, f"{key}[{i}].{note_key}", bound)
                        if note is not None
                        else None,
                        cx(label_expr, f"{key}[{i}].label_expr", bound)
                        if label_expr is not None
                        else None,
                    )
                )
        return out

    if spec.get("when") is not None:
        f.when = cx(spec["when"], "when")
    t = f.type
    if t == "computed":
        f.expr = cx(spec.get("expr"), "expr")
        f.derivation = derivation(spec.get("derivation"), "derivation", frozenset())
    elif t == "resource":
        if spec.get("max_expr") is not None:
            f.max_expr = cx(spec["max_expr"], "max_expr")
        f.derivation = derivation(spec.get("derivation"), "derivation", frozenset())
    elif t == "entries":
        if spec.get("filter") is not None:
            f.filter = cx(spec["filter"], "filter", E.ALL_LOCALS)
        f.row_defaults = _row_defaults(spec.get("row"))
    elif t == "rows":
        f.row_defaults = _row_defaults(spec.get("row"))
    elif t == "derived_rows":
        f.over = cx(spec.get("over"), "over")
        if spec.get("where") is not None:
            f.where_expr = cx(spec["where"], "where", E.ALL_LOCALS)
        for name, col in (spec.get("columns") or {}).items():
            if not isinstance(col, Mapping):
                continue
            c = CColumn()
            c.name = name
            c.expr = cx(col.get("expr"), f"columns.{name}.expr", E.ALL_LOCALS)
            c.derivation = derivation(
                col.get("derivation"), f"columns.{name}.derivation", E.ALL_LOCALS
            )
            c.terms = c.expr.terms() if c.expr is not None else []
            c.selectors = [s for s in col.get("selectors") or [] if isinstance(s, str)]
            c.round = col.get("round")
            c.stack = col.get("stack") or "flat"
            f.columns.append(c)
    if f.expr is not None:
        f.terms = f.expr.terms()
    elif f.max_expr is not None:
        f.terms = f.max_expr.terms()
    return f


def fields_declared(definition: Mapping[str, Any]) -> int:
    """How many fields a definition has once its repeats are expanded, counted
    without expanding them."""
    total = len(definition.get("fields") or {})
    for rg in (definition.get("repeat") or {}).values():
        if isinstance(rg, Mapping):
            total += len(rg.get("keys") or []) * len(rg.get("fields") or {})
    return total


def compile_definition(definition: Mapping[str, Any]) -> CompiledDefinition:
    """Compile (or fetch from the LRU, keyed by digest) a definition."""
    dg = definition_digest(definition)
    found = _CACHE.get(dg)
    if found is not None:
        _CACHE.move_to_end(dg)
        return found
    cd = _compile(definition, dg)
    _CACHE[dg] = cd
    if len(_CACHE) > _CACHE_SIZE:
        _CACHE.popitem(last=False)
    return cd


def _compile(defn: Mapping[str, Any], dg: str) -> CompiledDefinition:
    cd = CompiledDefinition(defn, dg)

    # 1. Expand: repeat groups first (in document order), then fields.
    raw: list[tuple[str, Any, E.RepeatBinding | None, str]] = []
    for group, rg in (defn.get("repeat") or {}).items():
        if not isinstance(rg, Mapping):
            continue
        labels = rg.get("labels") or {}
        params = rg.get("params") or {}
        for key in rg.get("keys") or []:
            key = str(key)
            binding = E.RepeatBinding(key, labels.get(key), params.get(key))
            for name, spec in (rg.get("fields") or {}).items():
                raw.append(
                    (
                        f"{group}.{key}.{name}",
                        _subst_spec(spec, binding),
                        binding,
                        f'repeat["{group}"].fields["{name}"]',
                    )
                )
    for path, spec in (defn.get("fields") or {}).items():
        raw.append((path, spec, None, f'fields["{path}"]'))

    for path, spec, binding, where in raw:
        if not isinstance(spec, Mapping):
            continue
        if path in cd.fields:
            cd.add_issue(
                Issue("duplicate", f"'{path}' is declared twice", where, path=path)
            )
            continue
        cd.fields[path] = _compile_field(cd, path, spec, where, binding)

    for path, f in cd.fields.items():
        if f.type == "resource":
            cd.max_nodes[f"{path}.max"] = path
            for sub in RESOURCE_SUBPATHS:
                if f"{path}.{sub}" in cd.fields:
                    cd.add_issue(
                        Issue(
                            "duplicate",
                            f"'{path}.{sub}' is the resource's own value; it cannot also be a field",
                            cd.fields[f"{path}.{sub}"].where,
                            path=f"{path}.{sub}",
                        )
                    )

    for kind, spec in (defn.get("entries") or {}).items():
        if isinstance(spec, Mapping):
            cd.kind_row_defaults[kind] = _row_defaults(spec.get("row"))

    # 2. The definition's own modifiers.
    for i, spec in enumerate(defn.get("modifiers") or []):
        m, problems = _compile_mod(cd, spec, f"modifiers[{i}]", bound=frozenset())
        for exc in problems:
            cd.expr_issue(exc, f"modifiers[{i}]")
        if m is not None:
            if not m.label:
                m.label = str(spec.get("id") or m.target)
            cd.modifiers.append(m)

    # 3. Names, paths, derivations.
    rank_fields = cd.rank_fields()
    for where, compiled, owner in cd.exprs:
        for exc in E.check_names(
            compiled, tables=cd.tables, rank_fields=rank_fields, scales=cd.scales
        ):
            cd.expr_issue(exc, where, fatal=False)
        for node in compiled.paths():
            _, issue = cd.resolve(node)
            if issue is not None:
                issue.where = where
                cd.add_issue(issue)
    for f in cd.fields.values():
        _check_derivation(
            cd, f.where, f.derivation, f.terms, bool(f.expr or f.max_expr)
        )
        for c in f.columns:
            _check_derivation(
                cd,
                f"{f.where}.columns.{c.name}",
                c.derivation,
                c.terms,
                c.expr is not None,
            )

    # 4. The graph, its cycles, and a topological order.
    _graph(cd)
    return cd


def _check_derivation(cd, where, derivation, terms, has_expr) -> None:
    if derivation and has_expr and len(derivation) != len(terms):
        cd.add_issue(
            Issue(
                "derivation_terms",
                f"the derivation names {len(derivation)} terms but the expression has {len(terms)}",
                f"{where}.derivation",
            )
        )


def _expr_deps(cd: CompiledDefinition, compiled: E.Expr | None) -> list[str]:
    if compiled is None:
        return []
    out = []
    for node in compiled.paths():
        dep, _ = cd.resolve(node)
        if dep is not None:
            out.append(dep)
    return out


def _graph(cd: CompiledDefinition) -> None:
    deps: dict[str, list[str]] = {}
    for path, f in cd.fields.items():
        d: list[str] = []
        d += _expr_deps(cd, f.when)
        d += _expr_deps(cd, f.expr)
        d += _expr_deps(cd, f.filter)
        d += _expr_deps(cd, f.over)
        d += _expr_deps(cd, f.where_expr)
        for _, note, label_expr in f.derivation:
            d += _expr_deps(cd, note) + _expr_deps(cd, label_expr)
        for c in f.columns:
            d += _expr_deps(cd, c.expr)
            for _, note, label_expr in c.derivation:
                d += _expr_deps(cd, note) + _expr_deps(cd, label_expr)
        deps[path] = d
        if f.type == "resource":
            deps[f"{path}.max"] = [path] + _expr_deps(cd, f.max_expr)
    # Modifier edges: a target depends on whatever its modifiers read.
    for m in cd.modifiers:
        mdeps = (
            _expr_deps(cd, m.value)
            + _expr_deps(cd, m.when)
            + _expr_deps(cd, m.label_expr)
        )
        hit = False
        for path, f in cd.fields.items():
            targets = []
            if f.type not in UNMODIFIED_TYPES and m.matches(path, f.selectors):
                targets.append(path)
            if f.type == "resource" and glob_match(m.glob, f"{path}.max"):
                targets.append(f"{path}.max")
            if f.type == "derived_rows" and any(
                m.matches(f"{path}.{c.name}", c.selectors) for c in f.columns
            ):
                targets.append(path)
            for t in targets:
                hit = True
                deps[t] = deps[t] + mdeps
        if not hit:
            cd.add_issue(
                Issue(
                    "unused_modifier",
                    f"modifier target '{m.target}' matches no field",
                    m.where,
                )
            )
    cd.deps = deps

    # Iterative DFS: post-order is a topological order (dependencies first).
    color: dict[str, int] = {}
    order: list[str] = []
    seen_cycles: set[frozenset] = set()
    for root in deps:
        if root in color:
            continue
        color[root] = 1
        stack = [(root, iter(deps[root]))]
        trail = [root]
        while stack:
            node, it = stack[-1]
            pushed = False
            for dep in it:
                if dep not in deps:
                    continue
                state = color.get(dep)
                if state is None:
                    color[dep] = 1
                    stack.append((dep, iter(deps[dep])))
                    trail.append(dep)
                    pushed = True
                    break
                if state == 1:
                    cycle = trail[trail.index(dep) :] + [dep]
                    sig = frozenset(cycle)
                    if sig not in seen_cycles:
                        seen_cycles.add(sig)
                        cd.cycles.append(cycle)
                        where = (
                            cd.fields[cycle[0]].where
                            if cycle[0] in cd.fields
                            else cycle[0]
                        )
                        cd.add_issue(
                            Issue(
                                "cycle",
                                "a cycle: " + " → ".join(cycle),
                                where,
                                path=cycle[0],
                            )
                        )
            if not pushed:
                stack.pop()
                trail.pop()
                color[node] = 2
                order.append(node)
    cd.order = order


# ── Evaluate ─────────────────────────────────────────────────────────────────


class _Run:
    """One evaluation. Implements the expression environment (``get``,
    ``tables``, ``scales``, ``ext``, ``rank_scale``, ``has``)."""

    def __init__(
        self, cd: CompiledDefinition, sheet: Mapping, reference: Mapping, ext: Mapping
    ):
        self.cd = cd
        self.fields = cd.fields
        self.tables = cd.tables
        self.scales = cd.scales
        self.ext = dict(ext or {})
        sheet = sheet or {}
        self.data = sheet.get("data") if isinstance(sheet.get("data"), Mapping) else {}
        self.resources = (
            sheet.get("resources")
            if isinstance(sheet.get("resources"), Mapping)
            else {}
        )
        self.overrides = (
            sheet.get("overrides")
            if isinstance(sheet.get("overrides"), Mapping)
            else {}
        )
        self.reference = reference if isinstance(reference, Mapping) else {}
        self.memo: dict[str, Any] = {}
        self.max_memo: dict[str, Any] = {}
        self.presence: dict[str, bool] = {}
        self.visiting: set[str] = set()
        self.absent: set[str] = set()
        self.errors: list[dict[str, str]] = []
        self._error_paths: set[str] = set()
        self.derivations: dict[str, Any] = {}
        self.mod_state: dict[int, tuple[bool, Any]] = {}
        self.work_left = E.MAX_WORK

        self.has_pairs: set[tuple[str, str]] = set()
        self.conditions: dict[str, Mapping] = {}
        raw_conditions = self.resources.get("conditions")
        condition_items = []
        if isinstance(raw_conditions, Mapping):
            for slug in sorted(raw_conditions):
                cond = raw_conditions[slug]
                if not isinstance(cond, Mapping):
                    cond = {"value": cond}
                self.conditions[str(slug).replace("-", "_")] = cond
                self.has_pairs.add(("condition", str(slug)))
                condition_items.append((str(slug), cond))

        self.rows: list[tuple[dict[str, Any], Any]] = []  # (row object, owning field)
        for raw in sheet.get("entries") or []:
            if isinstance(raw, Mapping):
                self._add_row(raw)

        self.mods: list[CMod] = [m for m in cd.modifiers if not m.broken]
        for i, m in enumerate(cd.modifiers):
            if m.broken:
                self.error(m.where)
        for obj, _field in self.rows:
            entry = obj["entry"]
            self._add_dynamic_mods(
                entry.get("modifiers") if isinstance(entry, Mapping) else None,
                f"entries[{obj['id']}]",
                {"it": obj, "row": obj["fields"], "entry": entry},
                str(obj["name"] or ""),
            )
        for slug, cond in condition_items:
            ref = cond.get("ref") if isinstance(cond.get("ref"), Mapping) else {}
            live = (
                self.reference.get(str(ref.get("entry_id")))
                if ref.get("entry_id")
                else None
            )
            live = live if isinstance(live, Mapping) else {}
            fields = (
                live.get("fields") if isinstance(live.get("fields"), Mapping) else {}
            )
            name = live.get("name") or ref.get("name") or slug
            value = cond.get("value")
            label = (
                f"{name} {E.format_number(value)}" if E.is_number(value) else str(name)
            )
            self._add_dynamic_mods(
                fields.get("modifiers"),
                f"conditions.{slug}",
                {"it": cond, "row": cond, "entry": fields},
                label,
            )

        # Which modifiers name a path outright, and the few that must be tried
        # against it. A sheet has hundreds of paths and dozens of modifiers, so
        # trying each on each was most of an evaluation (#1152).
        self.mods_at: dict[str, list[int]] = {}
        self.wild_mods: list[int] = []
        for index, m in enumerate(self.mods):
            if "*" in m.glob:
                self.wild_mods.append(index)
            else:
                self.mods_at.setdefault(m.target, []).append(index)

    # rows and modifiers -----------------------------------------------------

    def _add_row(self, raw: Mapping) -> None:
        ref = raw.get("ref") if isinstance(raw.get("ref"), Mapping) else None
        entry_id = ref.get("entry_id") if ref else None
        live = self.reference.get(str(entry_id)) if entry_id is not None else None
        live = live if isinstance(live, Mapping) else None
        snapshot = (
            raw.get("snapshot") if isinstance(raw.get("snapshot"), Mapping) else {}
        )
        if live is not None:
            base = live.get("fields")
            kind = raw.get("kind") or live.get("kind")
            name = raw.get("name") or live.get("name")
            slug = live.get("slug") or (ref or {}).get("slug")
        else:
            base = snapshot.get("fields")
            kind = raw.get("kind") or (ref or {}).get("kind")
            name = raw.get("name") or (ref or {}).get("name")
            slug = (ref or {}).get("slug")
        entry = dict(base) if isinstance(base, Mapping) else {}
        if isinstance(raw.get("overrides"), Mapping):
            entry.update(raw["overrides"])
        owner = raw.get("field")
        # A kind that is not a string (malformed row) has no row defaults;
        # looking it up would raise on an unhashable list or object.
        defaults = (
            self.cd.kind_row_defaults.get(kind) if isinstance(kind, str) else None
        )
        fields: dict[str, Any] = dict(defaults or {})
        owner_field = self.fields.get(owner) if isinstance(owner, str) else None
        if owner_field is not None:
            fields.update(owner_field.row_defaults)
        if isinstance(raw.get("fields"), Mapping):
            fields.update(raw["fields"])
        obj = {
            "id": raw.get("id"),
            "kind": kind,
            "name": name,
            "fields": fields,
            "entry": entry,
        }
        self.rows.append((obj, owner))
        if isinstance(kind, str) and isinstance(slug, str):
            self.has_pairs.add((kind, slug))

    def _add_dynamic_mods(
        self, specs: Any, where: str, loc: dict[str, Any], label: str
    ) -> None:
        if not isinstance(specs, list):
            return
        for i, spec in enumerate(specs):
            m, problems = _compile_mod(
                None, spec, f"{where}.modifiers[{i}]", bound=E.ALL_LOCALS, dynamic=True
            )
            if m is None or problems or m.broken:
                self.error(f"{where}.modifiers[{i}]")
                continue
            m.loc = loc
            if not m.label:
                m.label = label
            self.mods.append(m)

    def error(self, path: str) -> None:
        if path not in self._error_paths:
            self._error_paths.add(path)
            self.errors.append({"path": path, "code": "runtime"})

    # the expression environment --------------------------------------------

    def rank_scale(self, path: str) -> str | None:
        f = self.fields.get(path)
        return f.spec.get("scale") if f is not None and f.type == "rank" else None

    def has(self, kind: str, slug: str) -> bool:
        return (kind, slug) in self.has_pairs

    def get(self, path: str) -> Any:
        if path in self.fields:
            return self.field_value(path)
        if path.startswith("entries."):
            owner = self.fields.get(path[len("entries.") :])
            if owner is not None and owner.type == "entries":
                return self.field_value(owner.path)
            return None
        if path.startswith("conditions."):
            parts = path.split(".")
            if len(parts) == 3 and parts[2] == "value":
                cond = self.conditions.get(parts[1])
                if cond is None:
                    return None
                value = cond.get("value")
                return True if value is None else value
            return None
        base, _, last = path.rpartition(".")
        f = self.fields.get(base)
        if f is not None:
            if f.type == "resource" and last in RESOURCE_SUBPATHS:
                if not self.present(base):
                    return None
                if last == "max":
                    return self.resource_max(base)
                if last == "current":
                    return self.field_value(base)
                raw = self.resources.get(base)
                temp = raw.get("temp") if isinstance(raw, Mapping) else None
                return temp if temp is not None else 0
            if f.type == "percentile" and last in (f.spec.get("derive") or []):
                v = self.field_value(base)
                if v is None:
                    return None
                return float(math.floor(E.to_number(v) / (2 if last == "half" else 5)))
        return self.data.get(path)

    # fields -----------------------------------------------------------------

    def _guarded(self, key: str, report: str, fn, fallback=None):
        if key in self.visiting:
            self.error(report)
            return fallback
        self.visiting.add(key)
        try:
            return fn()
        except Exception:  # noqa: BLE001 - evaluation is total; anything odd is null
            self.error(report)
            return fallback
        finally:
            self.visiting.discard(key)

    def present(self, path: str) -> bool:
        if path in self.presence:
            return self.presence[path]
        f = self.fields[path]
        if f.when is None:
            ok = True
        else:
            ok = bool(
                self._guarded(
                    "?" + path, path, lambda: E.truthy(f.when.evaluate(self)), False
                )
            )
        self.presence[path] = ok
        if not ok:
            self.absent.add(path)
        return ok

    def field_value(self, path: str) -> Any:
        if path in self.memo:
            return self.memo[path]
        value = self._guarded(path, path, lambda: self._compute(self.fields[path]))
        self.memo[path] = value
        return value

    def _compute(self, f: CField) -> Any:
        if f.broken:
            self.error(f.path)
            return None
        if not self.present(f.path):
            return None
        t = f.type
        if t == "computed":
            return self._computed(f)
        if t == "derived_rows":
            return self._derived_rows(f)
        if t == "entries":
            return self._entries(f)
        if t == "rows":
            rows = self.data.get(f.path)
            if not isinstance(rows, list):
                return []
            return [
                {**f.row_defaults, **r} if isinstance(r, Mapping) else r for r in rows
            ]
        if t == "richtext":
            return None
        if t in HOT_TYPES:
            raw = self.resources.get(f.path)
            if isinstance(raw, Mapping):
                raw = raw.get("current", raw.get("value"))
            if raw is None:
                return self.resource_max(f.path) if t == "resource" else 0.0
            return raw
        base = self.data.get(f.path)
        if base is None:
            base = f.spec.get("default")
        pairs = self._mods_for(f.path, f.selectors)
        if not pairs:
            return base
        value, listing = self._apply(base, pairs, f.spec.get("stack") or "flat")
        self.derivations[f.path] = {
            "total": E.normalise(value),
            "terms": [],
            "modifiers": listing,
            "override": None,
        }
        return value

    def _terms(self, terms, derivation, loc) -> list[dict[str, Any]]:
        out = []
        for (sign, node), (label, note, label_expr) in zip(
            terms, derivation, strict=False
        ):
            value = E.finite(sign * E.to_number(node.ev(self, loc)))
            if label_expr is not None:
                text = label_expr.evaluate(self, loc)
                if text is not None:
                    label = E.to_text(text)
            term: dict[str, Any] = {"label": label, "value": E.normalise(value)}
            if note is not None:
                text = note.evaluate(self, loc)
                if text is not None:
                    term["note"] = E.to_text(text)
            out.append(term)
        return out

    def _computed(self, f: CField) -> Any:
        spec = f.spec
        value = f.expr.evaluate(self)
        terms = self._terms(f.terms, f.derivation, None) if f.derivation else []
        pairs = self._mods_for(f.path, f.selectors)
        listing: list[dict[str, Any]] = []
        if pairs:
            value, listing = self._apply(value, pairs, spec.get("stack") or "flat")
        override = None
        manual = self.overrides.get(f.path) if spec.get("overridable") else None
        if isinstance(manual, Mapping) and "value" in manual:
            computed = _round(value, spec.get("round"))
            reason = manual.get("reason")
            override = {
                "value": E.normalise(manual["value"]),
                "reason": reason if isinstance(reason, str) else "",
                "computed": E.normalise(computed),
            }
            value = manual["value"]
        value = _round(value, spec.get("round"))
        self.derivations[f.path] = {
            "total": E.normalise(value),
            "terms": terms,
            "modifiers": listing,
            "override": override,
        }
        return value

    def resource_max(self, path: str) -> Any:
        if path in self.max_memo:
            return self.max_memo[path]
        value = self._guarded(
            "max:" + path, path + ".max", lambda: self._resource_max(self.fields[path])
        )
        self.max_memo[path] = value
        return value

    def _resource_max(self, f: CField) -> Any:
        if f.broken or not self.present(f.path):
            return None
        spec = f.spec
        target = f"{f.path}.max"
        if f.max_expr is not None:
            value = f.max_expr.evaluate(self)
            terms = self._terms(f.terms, f.derivation, None) if f.derivation else []
        else:
            value = (
                spec.get("max")
                if E.is_number(spec.get("max"))
                else self.data.get(target)
            )
            terms = []
        pairs = self._mods_for(target, [])
        listing: list[dict[str, Any]] = []
        if pairs:
            value, listing = self._apply(value, pairs, spec.get("stack") or "flat")
        if f.max_expr is not None or listing:
            self.derivations[target] = {
                "total": E.normalise(value),
                "terms": terms,
                "modifiers": listing,
                "override": None,
            }
        return value

    def _entries(self, f: CField) -> list[dict[str, Any]]:
        kinds = f.spec.get("kinds")
        out = []
        for obj, owner in self.rows:
            if owner != f.path:
                continue
            if kinds and obj["kind"] not in kinds:
                continue
            if f.filter is not None and not E.truthy(
                f.filter.evaluate(self, E.bind_element(obj))
            ):
                continue
            out.append(obj)
        return out

    def _derived_rows(self, f: CField) -> list[dict[str, Any]]:
        items = f.over.evaluate(self)
        if not isinstance(items, list):
            return []
        out: list[dict[str, Any]] = []
        for element in items:
            loc = E.bind_element(element)
            if f.where_expr is not None and not E.truthy(
                f.where_expr.evaluate(self, loc)
            ):
                continue
            index = len(out)
            row: dict[str, Any] = {}
            for c in f.columns:
                if c.expr is None:
                    row[c.name] = None
                    continue
                value = c.expr.evaluate(self, loc)
                terms = self._terms(c.terms, c.derivation, loc) if c.derivation else []
                pairs = self._mods_for(f"{f.path}.{c.name}", c.selectors)
                listing: list[dict[str, Any]] = []
                if pairs:
                    value, listing = self._apply(value, pairs, c.stack)
                value = _round(value, c.round)
                if c.derivation or listing:
                    self.derivations[f"{f.path}[{index}].{c.name}"] = {
                        "total": E.normalise(value),
                        "terms": terms,
                        "modifiers": listing,
                        "override": None,
                    }
                row[c.name] = value
            out.append(row)
        return out

    # modifiers --------------------------------------------------------------

    def _mod_value(self, index: int, m: CMod) -> tuple[bool, Any, str]:
        """(active, value, label): ``label_expr``, when it gives a value,
        replaces the modifier's fixed label."""
        if index in self.mod_state:
            return self.mod_state[index]

        def resolve() -> tuple[bool, Any, str]:
            if m.when is not None and not E.truthy(m.when.evaluate(self, m.loc)):
                return False, None, m.label
            value = m.value.evaluate(self, m.loc)
            label = m.label
            if m.label_expr is not None:
                text = m.label_expr.evaluate(self, m.loc)
                if text is not None:
                    label = E.to_text(text)
            return True, value, label

        state = self._guarded(f"mod:{index}", m.where, resolve, (False, None, m.label))
        self.mod_state[index] = state
        return state

    def _mods_for(self, path: str, selectors: list[str]) -> list[tuple[CMod, Any, str]]:
        out = []
        # In the order they were added, each once: what ``_apply`` goes by.
        found = {i for p in (path, *selectors) for i in self.mods_at.get(p, ())}
        found.update(i for i in self.wild_mods if self.mods[i].matches(path, selectors))
        for index in sorted(found):
            m = self.mods[index]
            active, value, label = self._mod_value(index, m)
            if active and value is not None:
                out.append((m, value, label))
        return out

    def _apply(
        self, base: Any, found: list[tuple[CMod, Any, str]], stack_mode: str
    ) -> tuple[Any, list[dict]]:
        pairs = [(m, value) for m, value, _ in found]
        listing = [
            {
                "label": label,
                "value": E.normalise(value)
                if m.mode == "override"
                else E.normalise(E.to_number(value)),
                "stack": m.stack,
                "mode": m.mode,
                "applied": False,
            }
            for m, value, label in found
        ]
        numeric = base is None or isinstance(base, bool) or E.is_number(base)
        value = base
        if numeric and any(m.mode in NUMERIC_MODES for m, _ in pairs):
            x = E.to_number(base)
            adds = [
                (i, E.to_number(v), m)
                for i, (m, v) in enumerate(pairs)
                if m.mode == "add"
            ]
            chosen: set[int] = set()
            if stack_mode == "bonus":
                best: dict[str, tuple[float, int]] = {}
                worst: dict[str, tuple[float, int]] = {}
                for i, n, m in adds:
                    if m.stack == "untyped":
                        chosen.add(i)
                    elif n >= 0:
                        if m.stack not in best or n > best[m.stack][0]:
                            best[m.stack] = (n, i)
                    elif m.stack not in worst or n < worst[m.stack][0]:
                        worst[m.stack] = (n, i)
                chosen.update(i for _, i in best.values())
                chosen.update(i for _, i in worst.values())
            else:
                chosen.update(i for i, _, _ in adds)
            for i, n, _ in adds:
                if i in chosen:
                    x += n
                    listing[i]["applied"] = True
            for i, (m, v) in enumerate(pairs):
                if m.mode == "multiply":
                    x *= E.to_number(v)
                    listing[i]["applied"] = True
            for mode, pick, better in (
                ("upgrade", max, lambda a, b: a > b),
                ("downgrade", min, lambda a, b: a < b),
                ("cap", min, lambda a, b: a < b),
            ):
                cands = [
                    (E.to_number(v), i)
                    for i, (m, v) in enumerate(pairs)
                    if m.mode == mode
                ]
                if not cands:
                    continue
                target = pick(n for n, _ in cands)
                if better(target, x):
                    x = target
                    listing[next(i for n, i in cands if n == target)]["applied"] = True
            value = E.finite(x)
        overrides = [i for i, (m, _) in enumerate(pairs) if m.mode == "override"]
        if overrides:
            last = overrides[-1]
            value = pairs[last][1]
            listing[last]["applied"] = True
        return value, listing


def evaluate(
    definition: Mapping[str, Any] | CompiledDefinition,
    sheet: Mapping[str, Any] | None = None,
    reference: Mapping[str, Any] | None = None,
    ext: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate one sheet. ``sheet`` is ``{data, entries, resources,
    overrides}``; ``reference`` maps an entry id to its resolved pack record
    ``{kind, slug, name, fields}``; ``ext`` carries server-injected values
    (``xp_awarded``, ``milestone``, ``level_waiting``). Returns::

        {"values": {path: value}, "derivations": {path: {total, terms,
         modifiers, override}}, "absent": [path], "errors": [{path, code}]}

    Never raises on sheet data; a definition that did not compile cleanly
    evaluates what it can.
    """
    cd = (
        definition
        if isinstance(definition, CompiledDefinition)
        else compile_definition(definition)
    )
    run = _Run(cd, sheet or {}, reference or {}, ext or {})
    for node in cd.order:
        if node in cd.fields:
            run.field_value(node)
        elif node in cd.max_nodes:
            run.resource_max(cd.max_nodes[node])

    values: dict[str, Any] = {}
    for path, f in cd.fields.items():
        if path in run.absent:
            continue
        t = f.type
        value = run.memo.get(path)
        if t == "resource":
            mx = run.max_memo.get(path)
            if mx is not None:
                values[f"{path}.max"] = E.normalise(mx)
            continue
        if t in ("track", "richtext", "entries"):
            continue
        if t == "computed":
            values[path] = E.normalise(value)
            continue
        if t in ("rows", "derived_rows"):
            values[path] = E.normalise(value if value is not None else [])
            continue
        if value is not None:
            values[path] = E.normalise(value)
            if t == "percentile":
                for d in f.spec.get("derive") or []:
                    values[f"{path}.{d}"] = E.normalise(run.get(f"{path}.{d}"))
    return {
        "values": values,
        "derivations": run.derivations,
        "absent": [p for p in cd.fields if p in run.absent],
        "errors": run.errors,
    }


def scope(
    definition: Mapping[str, Any] | CompiledDefinition,
    sheet: Mapping[str, Any] | None = None,
    reference: Mapping[str, Any] | None = None,
    ext: Mapping[str, Any] | None = None,
) -> _Run:
    """One sheet as an expression environment, for an expression the
    definition keeps outside its fields (a rest's ``value``, ``where``,
    ``note``). Fields are worked out as they are read."""
    cd = (
        definition
        if isinstance(definition, CompiledDefinition)
        else compile_definition(definition)
    )
    return _Run(cd, sheet or {}, reference or {}, ext or {})


def evaluate_expr(env: _Run, src: Any, loc: Mapping[str, Any] | None = None) -> Any:
    """*src* over *env* (from :func:`scope`), with ``loc`` bound (``row``);
    None when it does not parse. Never raises."""
    try:
        compiled = E.compile_expr(src, bound=frozenset(loc or {}))
        return E.normalise(compiled.evaluate(env, dict(loc) if loc else None))
    except Exception:  # noqa: BLE001 - evaluation is total
        return None


# ── Comparing results (fixtures) ─────────────────────────────────────────────


def values_equal(expected: Any, got: Any) -> bool:
    """Fixture equality: numbers within 1e-9 (after normalisation), booleans
    only equal booleans, lists and objects element-wise."""
    if expected is None:
        return got is None
    if isinstance(expected, bool) or isinstance(got, bool):
        return isinstance(expected, bool) and isinstance(got, bool) and expected == got
    if E.is_number(expected):
        g = E.normalise(got) if E.is_number(got) else None
        return g is not None and abs(float(g) - float(expected)) <= 1e-9
    if isinstance(expected, str):
        return isinstance(got, str) and expected == got
    if isinstance(expected, list):
        return (
            isinstance(got, list)
            and len(got) == len(expected)
            and all(values_equal(e, g) for e, g in zip(expected, got, strict=True))
        )
    if isinstance(expected, Mapping):
        return (
            isinstance(got, Mapping)
            and set(got) == set(expected)
            and all(values_equal(v, got[k]) for k, v in expected.items())
        )
    return expected == got
