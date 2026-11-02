"""Browse definitions: each game system's own filters, as data (#1242, D310).

``app/sheets/builtin/<system>/browse.json`` declares, per kind of reference
record, the filters the rules browser offers (a spell's tradition and rank, a
creature's size, an item's price) and the sorts beyond A-Z. It is data, not
code, for the reason D76 gave for sheet definitions: a third system needs a
file, not a release. ``app/sheets/browse.schema.json`` is generated from the
models below (``python -m app.reference.browse_defs``) and a test fails when it
is stale, exactly as for ``definition.schema.json``.

Three things read the definition, and they must agree, so they share this
module:

* :func:`facets_for` turns a record into its ``facets`` (the small JSONB column
  the filters query), at import and when a definition's ``version`` changes;
* :func:`parse_selection` turns the ``f_<key>`` / ``sort`` query parameters
  into a validated :class:`Selection`;
* the search and counting code builds its SQL from that selection.

Stored values are raw, with one rule: text is stored lower-case, so
``f_size=medium`` matches however the source capitalised it. ``scale`` is for
display only: a price stored in copper is *shown* in gold, and a range typed in
gold is divided back by the scale to compare against what is stored.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

BUILTIN_DIR = Path(__file__).resolve().parent.parent / "sheets" / "builtin"
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "sheets" / "browse.schema.json"

#: The key under which a record's facets carry the definition version they were
#: computed from. Filter keys cannot collide with it: they start with a letter.
VERSION_KEY = "_v"

#: The generic level filter: a column, not a declared filter, so the sheet's
#: routes take it as ``f_level`` too (the page sends level_min/level_max).
LEVEL_KEY = "level"

NAME_SORT = "name"
NAME_SORT_LABEL = "A–Z"

_KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_SYSTEM_KEY = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
#: The columns a ``from`` path may start at, besides the JSON columns.
_COLUMNS = ("level", "traits", "name", "summary")
_JSON_COLUMNS = ("fields", "stats", "extra")


class BrowseError(ValueError):
    """A filter or sort the request named is not one we can apply (a 400)."""


# ── The document ──────────────────────────────────────────────────────────────


class Meta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=80)
    system: str = Field(pattern=_SYSTEM_KEY.pattern)
    version: int = Field(ge=1)


class ValueChoice(BaseModel):
    """A choice with a label of its own, where the value is not how it reads."""

    model_config = ConfigDict(extra="forbid")

    value: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=80)


class FilterDef(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    key: str = Field(pattern=_KEY.pattern)
    label: str = Field(min_length=1, max_length=60)
    type: Literal["range", "choice", "multi", "flag"]
    from_: str = Field(alias="from", min_length=1, max_length=120)
    #: The choices and their order (choice, multi).
    values: list[str | ValueChoice] | None = None
    #: What a record without the field has (choice).
    absent: str | None = Field(default=None, min_length=1, max_length=80)
    #: Only these count (choice, multi), for a value that is only a trait.
    only: list[str] | None = None
    #: These never count (choice, multi).
    exclude: list[str] | None = None
    #: Stored number x scale = displayed number (range). Copper to gold: 0.01.
    scale: float | None = Field(default=None, gt=0)
    unit: str | None = Field(default=None, max_length=20)
    #: The generic level filter this one takes the place of (range).
    replaces: Literal["level"] | None = None

    @model_validator(mode="after")
    def _check(self) -> "FilterDef":
        listy = self.type in ("choice", "multi")
        for name in ("values", "absent", "only", "exclude"):
            if getattr(self, name) is not None and not listy:
                raise ValueError(f"{self.key}: {name} is for choice and multi filters")
        if self.absent is not None and self.type != "choice":
            raise ValueError(f"{self.key}: absent is for choice filters")
        if self.scale is not None and self.type != "range":
            raise ValueError(f"{self.key}: scale is for range filters")
        if self.replaces is not None and self.type != "range":
            raise ValueError(f"{self.key}: replaces is for range filters")
        root = self.from_.split(".")[0]
        if root not in _COLUMNS and root not in _JSON_COLUMNS:
            raise ValueError(
                f"{self.key}: from must start at one of "
                + ", ".join(_COLUMNS + _JSON_COLUMNS)
            )
        if root in _JSON_COLUMNS and "." not in self.from_:
            raise ValueError(f"{self.key}: from {self.from_!r} needs a path inside it")
        seen: set[str] = set()
        for choice in self.values or []:
            value = (choice if isinstance(choice, str) else choice.value).lower()
            if value in seen:
                raise ValueError(f"{self.key}: value {value!r} is listed twice")
            seen.add(value)
        return self

    # -- What the stored facet and the page need ------------------------------

    def choice_values(self) -> list[tuple[str, str]]:
        """``[(value, label)]`` in the declared order."""
        out: list[tuple[str, str]] = []
        for choice in self.values or []:
            if isinstance(choice, str):
                value, label = choice.lower(), None
            else:
                value, label = choice.value.lower(), choice.label
            out.append((value, label or label_for(value)))
        return out

    def label_of(self, value: str) -> str:
        for known, label in self.choice_values():
            if known == value:
                return label
        return label_for(value)


class SortDef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: ``name`` (A-Z), ``level`` (the column), or the key of a range filter.
    key: str = Field(pattern=_KEY.pattern)
    label: str = Field(min_length=1, max_length=40)


#: The facts a sheet can give a ``fits`` rule (#1243, D314). The sheet side
#: (``sheet_service.fit_facts``) fills in those it can; one it cannot is simply
#: missing, and the rule that needs it is left out of what fits.
FACTS: dict[str, str] = {
    "character.level": "The character's level.",
    "character.class": "The character's class, lower-case (the record's name).",
    "character.ancestry": "The character's ancestry, lower-case.",
    "character.tradition": "The sheet's spellcasting tradition (PF2e).",
    "character.highest_rank": (
        "The highest spell rank the character has slots for (PF2e); the "
        "cantrip rank (half the level, rounded up) when no slot is set."
    ),
    "character.highest_slot": (
        "The highest spell slot level (5e: a slot table's top level, or the "
        "Pact Magic slot level)."
    ),
    "character.gold": (
        "The coin on the sheet in gold pieces (platinum x10, silver /10, copper /100)."
    ),
    "step.level": (
        "The level being reached at Level up; the character's level elsewhere."
    ),
    "step.category": (
        "The feat category of the step (or of the list field) being filled."
    ),
    "step.owner": (
        "Whose feat a class or ancestry feat is: the character's class at a "
        "class step, their ancestry at an ancestry step; none at any other."
    ),
}


class FitDef(BaseModel):
    """One filter's value for "what fits this character at this step" (D314).

    ``is`` takes a fact as the value (a choice or multi filter); ``range_to``
    makes a range from ``range_from`` (a number, default open) up to a fact.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    filter: str = Field(pattern=_KEY.pattern)
    is_: str | None = Field(default=None, alias="is")
    range_to: str | None = None
    range_from: float | None = None

    @model_validator(mode="after")
    def _check(self) -> "FitDef":
        if (self.is_ is None) == (self.range_to is None):
            raise ValueError(f"{self.filter}: give exactly one of is, range_to")
        if self.range_from is not None and self.range_to is None:
            raise ValueError(f"{self.filter}: range_from needs range_to")
        for fact in (self.is_, self.range_to):
            if fact is not None and fact not in FACTS:
                raise ValueError(
                    f"{self.filter}: {fact!r} is not a fact the sheet gives "
                    f"({', '.join(sorted(FACTS))})"
                )
        return self


class KindDef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filters: list[FilterDef] = Field(default_factory=list)
    sorts: list[SortDef] = Field(default_factory=list)
    #: What fits a character at a step, by filter (#1243, D314).
    fits: list[FitDef] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self) -> "KindDef":
        keys = [f.key for f in self.filters]
        if len(set(keys)) != len(keys):
            raise ValueError("a filter key is used twice")
        replaced = any(f.replaces == "level" for f in self.filters)
        fit_keys = [f.filter for f in self.fits]
        if len(set(fit_keys)) != len(fit_keys):
            raise ValueError("a fits rule is given twice for one filter")
        for fit in self.fits:
            if fit.filter == LEVEL_KEY:
                if replaced:
                    raise ValueError("level fits, but a range filter replaces level")
            elif fit.filter not in keys:
                raise ValueError(f"fits names {fit.filter!r}, which is no filter")
        ranges = {f.key for f in self.filters if f.type == "range"}
        sort_keys = [s.key for s in self.sorts]
        if len(set(sort_keys)) != len(sort_keys):
            raise ValueError("a sort key is used twice")
        for sort in self.sorts:
            if sort.key not in ranges and sort.key not in (NAME_SORT, "level"):
                raise ValueError(
                    f"sort {sort.key!r} is not name, level or a range filter's key"
                )
        return self


class BrowseDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    browse: Meta
    kinds: dict[str, KindDef]

    @property
    def version(self) -> int:
        return self.browse.version


def label_for(value: str) -> str:
    """The value with its first letter capitalised (and the rest left alone)."""
    return value[:1].upper() + value[1:]


def json_schema() -> dict:
    return BrowseDefinition.model_json_schema(by_alias=True)


def write_schema(path: Path = SCHEMA_PATH) -> None:
    path.write_text(
        json.dumps(json_schema(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def parse_definition(document: Any) -> BrowseDefinition:
    """Validate *document*; raises ``pydantic.ValidationError`` with the reason."""
    return BrowseDefinition.model_validate(document)


# ── Loading ───────────────────────────────────────────────────────────────────


def definition_for(system_key: str) -> BrowseDefinition | None:
    """The shipped browse definition of *system_key*, or None (cached)."""
    return _load((system_key or "").strip().lower())


@lru_cache(maxsize=32)
def _load(key: str) -> BrowseDefinition | None:
    if not _SYSTEM_KEY.match(key):
        return None
    path = BUILTIN_DIR / key / "browse.json"
    if not path.is_file():
        return None
    return parse_definition(json.loads(path.read_text(encoding="utf-8")))


def filters_for(system_key: str, kind: str | None) -> list[FilterDef]:
    definition = definition_for(system_key)
    if definition is None or not kind:
        return []
    kind_def = definition.kinds.get(kind)
    return list(kind_def.filters) if kind_def else []


def sorts_for(system_key: str, kind: str | None) -> list[SortDef]:
    """The kind's sorts with A-Z always first."""
    out = [SortDef(key=NAME_SORT, label=NAME_SORT_LABEL)]
    definition = definition_for(system_key)
    if definition is None or not kind:
        return out
    kind_def = definition.kinds.get(kind)
    if kind_def:
        out.extend(s for s in kind_def.sorts if s.key != NAME_SORT)
    return out


# ── Facets: what is stored per record ─────────────────────────────────────────


def _get(row: Any, name: str) -> Any:
    if isinstance(row, Mapping):
        return row.get(name)
    return getattr(row, name, None)


def resolve(row: Any, path: str) -> Any:
    """The value at *path* (``level``, ``fields.rank``, ``stats.values.size``)."""
    parts = path.split(".")
    current = _get(row, parts[0])
    for part in parts[1:]:
        if isinstance(current, Mapping) and part in current:
            current = current[part]
        else:
            return None
    return current


def to_number(value: Any) -> int | float | None:
    """A finite number from a number or numeric text, else None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = (
            Decimal(str(value).strip()) if not isinstance(value, Decimal) else value
        )
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite():
        return None
    if number == number.to_integral_value():
        return int(number)
    return float(number)


def _texts(value: Any) -> list[str]:
    """Lower-case, trimmed text from a string or a list of them."""
    items = value if isinstance(value, (list, tuple)) else [value]
    out: list[str] = []
    for item in items:
        if isinstance(item, bool) or item is None:
            continue
        if isinstance(item, (str, int, float)):
            text = str(item).strip().lower()
            if text:
                out.append(text)
    return out


def _facet(flt: FilterDef, row: Any) -> Any:
    """The stored value of one filter for one record, or None for no value."""
    raw = resolve(row, flt.from_)
    if flt.type == "range":
        return to_number(raw)
    if flt.type == "flag":
        return raw if isinstance(raw, bool) else None
    items = _texts(raw)
    only = {v.lower() for v in flt.only} if flt.only is not None else None
    drop = {v.lower() for v in flt.exclude or []}
    declared = {v for v, _ in flt.choice_values()}
    items = [i for i in items if (only is None or i in only) and i not in drop]
    items = list(dict.fromkeys(items))
    if declared:
        # Canonical spelling is the declared one; both are lower-case already.
        items = [i for i in items if i in declared] + [
            i for i in items if i not in declared
        ]
    if flt.type == "choice":
        if items:
            return items[0]
        return flt.absent.lower() if flt.absent else None
    return items or None


def facets_for(
    definition: BrowseDefinition | None, kind: str, row: Any
) -> dict[str, Any]:
    """The facets of one record: each declared filter's value, where it has one,
    and ``_v``, the definition version they were computed from.

    *row* is anything with the reference columns as keys or attributes: the
    importer's row dict or a ``ReferenceEntry``. A system with no definition
    has none, and its records are left as they are (``{}``).
    """
    if definition is None:
        return {}
    facets: dict[str, Any] = {VERSION_KEY: definition.version}
    kind_def = definition.kinds.get(kind)
    for flt in kind_def.filters if kind_def else []:
        value = _facet(flt, row)
        if value is not None:
            facets[flt.key] = value
    return facets


# ── A request's filters ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class FilterSelection:
    """One filter the request set. ``lo`` and ``hi`` are in stored units."""

    filter: FilterDef
    values: tuple[str, ...] = ()
    lo: Decimal | None = None
    hi: Decimal | None = None
    flag: bool = False


@dataclass(frozen=True)
class Selection:
    """The validated ``f_*`` and ``sort`` of a request."""

    kind: str | None = None
    filters: tuple[FilterSelection, ...] = ()
    sort: str = NAME_SORT
    #: The kind's filters, for the counts (all of them, set or not).
    declared: tuple[FilterDef, ...] = field(default_factory=tuple)

    def __bool__(self) -> bool:
        return bool(self.filters) or self.sort != NAME_SORT


def _decimal(text: str, key: str) -> Decimal | None:
    text = text.strip()
    if not text:
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise BrowseError(
            f"The {key} filter needs numbers, like 1..5, 3.. or ..5."
        ) from None
    if not number.is_finite():
        raise BrowseError(f"The {key} filter needs numbers, like 1..5, 3.. or ..5.")
    return number


def _select(flt: FilterDef, raw: str) -> FilterSelection | None:
    raw = raw.strip()
    if flt.type == "flag":
        if raw.lower() in ("1", "true"):
            return FilterSelection(flt, flag=True)
        if not raw:
            return None
        raise BrowseError(f"The {flt.key} filter takes 1, to show only those.")
    if flt.type == "range":
        if not raw:
            return None
        if ".." not in raw or raw.count("..") != 1:
            raise BrowseError(
                f"The {flt.key} filter needs a range like 1..5, 3.. or ..5."
            )
        lo_text, hi_text = raw.split("..")
        lo, hi = _decimal(lo_text, flt.key), _decimal(hi_text, flt.key)
        if lo is None and hi is None:
            raise BrowseError(
                f"The {flt.key} filter needs a range like 1..5, 3.. or ..5."
            )
        scale = Decimal(str(flt.scale)) if flt.scale else Decimal(1)
        return FilterSelection(
            flt,
            lo=lo / scale if lo is not None else None,
            hi=hi / scale if hi is not None else None,
        )
    values = tuple(
        dict.fromkeys(v.strip().lower() for v in raw.split(",") if v.strip())
    )
    return FilterSelection(flt, values=values) if values else None


def parse_selection(
    system_key: str,
    kind: str | None,
    params: Mapping[str, str],
    sort: str | None = None,
) -> Selection:
    """Validate the ``f_<key>`` values (*params*, keyed without the prefix) and
    the sort against the kind's declared filters. Raises :class:`BrowseError`
    with the sentence to show."""
    declared = filters_for(system_key, kind)
    by_key = {f.key: f for f in declared}
    chosen: list[FilterSelection] = []
    for key, raw in params.items():
        flt = by_key.get(key)
        if flt is None:
            raise BrowseError(f"No such filter: {key}")
        picked = _select(flt, raw)
        if picked is not None:
            chosen.append(picked)
    sort_key = (sort or NAME_SORT).strip().lower() or NAME_SORT
    if sort_key != NAME_SORT and sort_key not in {
        s.key for s in sorts_for(system_key, kind)
    }:
        raise BrowseError(f"No such sort: {sort_key}")
    order = {f.key: i for i, f in enumerate(declared)}
    chosen.sort(key=lambda c: order[c.filter.key])
    return Selection(
        kind=kind, filters=tuple(chosen), sort=sort_key, declared=tuple(declared)
    )


# ── What fits a character (#1243, D314) ───────────────────────────────────────


def _number_text(number: Any) -> str:
    value = to_number(number)
    if value is None:
        return ""
    if isinstance(value, float):
        return format(Decimal(str(round(value, 2))).normalize(), "f")
    return str(value)


def fits_for(
    system_key: str, kind: str | None, facts: Mapping[str, Any]
) -> dict[str, str]:
    """``{filter key: value as an f_ parameter}`` for the kind's ``fits`` rules,
    from *facts* (see :data:`FACTS`). A rule whose fact is missing is left out
    rather than guessed."""
    definition = definition_for(system_key)
    kind_def = definition.kinds.get(kind or "") if definition else None
    out: dict[str, str] = {}
    for rule in kind_def.fits if kind_def else []:
        if rule.is_ is not None:
            texts = _texts(facts.get(rule.is_))
            if texts:
                out[rule.filter] = ",".join(texts)
            continue
        top = _number_text(facts.get(rule.range_to or ""))
        if top:
            low = _number_text(rule.range_from) if rule.range_from is not None else ""
            out[rule.filter] = f"{low}..{top}"
    return out


def split_level(params: Mapping[str, str]) -> tuple[dict[str, str], str | None]:
    """*params* without the generic ``level``, and that value if it was given."""
    rest = {k: v for k, v in params.items() if k != LEVEL_KEY}
    return rest, params.get(LEVEL_KEY)


def parse_level(text: str | None) -> tuple[float | None, float | None]:
    """``(level_min, level_max)`` from an ``f_level`` range like ``..6``."""
    if text is None or not text.strip():
        return None, None
    flt = FilterDef(key=LEVEL_KEY, label="Level", type="range", **{"from": "level"})
    picked = _select(flt, text)
    if picked is None:
        return None, None
    return (
        float(picked.lo) if picked.lo is not None else None,
        float(picked.hi) if picked.hi is not None else None,
    )


def display(flt: FilterDef, stored: Any) -> float | int | None:
    """A stored number as the page shows it (copper to gold)."""
    if stored is None:
        return None
    number = Decimal(str(stored)) * Decimal(str(flt.scale or 1))
    number = number.quantize(Decimal("0.000001")).normalize()
    return int(number) if number == number.to_integral_value() else float(number)


if __name__ == "__main__":  # pragma: no cover
    write_schema()
    print(f"wrote {SCHEMA_PATH}")
