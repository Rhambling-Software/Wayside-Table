"""The sheet definition document, as Pydantic models (lane 11, contract §3.2).

A definition is data: every key below is read, nothing is executed.
``definition.schema.json`` beside this file is generated from ``Definition``
(``python -m app.sheets.definition_model``) and a test fails when it is stale.

Structure only — what Pydantic can say about one key at a time. The
cross-references (every ``@path`` resolves, no cycles, views name real
fields…) are ``validator.py``'s.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_PATH = Path(__file__).with_name("definition.schema.json")

FIELD_TYPES = (
    "int",
    "number",
    "modifier",
    "str",
    "text",
    "richtext",
    "bool",
    "enum",
    "tags",
    "quantity",
    "die",
    "percentile",
    "dice_expr",
    "resource",
    "track",
    "rank",
    "dots",
    "action_cost",
    "rows",
    "entries",
    "computed",
    "derived_rows",
)
FieldType = Literal[
    "int",
    "number",
    "modifier",
    "str",
    "text",
    "richtext",
    "bool",
    "enum",
    "tags",
    "quantity",
    "die",
    "percentile",
    "dice_expr",
    "resource",
    "track",
    "rank",
    "dots",
    "action_cost",
    "rows",
    "entries",
    "computed",
    "derived_rows",
]

# Keys every field takes.
COMMON_KEYS = frozenset(
    {
        "type",
        "label",
        "hint",
        "group",
        "when",
        "audience",
        "locked",
        "generator",
        "selectors",
        "required",
    }
)
# Keys each type takes on top of the common ones.
TYPE_KEYS: dict[str, frozenset[str]] = {
    "int": frozenset({"min", "max", "step", "default", "stack"}),
    "number": frozenset({"min", "max", "step", "default", "stack"}),
    "modifier": frozenset({"min", "max", "default", "stack"}),
    "str": frozenset({"max_length", "default"}),
    "text": frozenset({"max_length", "default"}),
    "richtext": frozenset({"wiki_section"}),
    "bool": frozenset({"default"}),
    "enum": frozenset({"choices", "from", "free", "default"}),
    "tags": frozenset({"choices", "from", "free", "default"}),
    "quantity": frozenset({"unit", "min", "max", "default", "stack"}),
    "die": frozenset({"steps", "default"}),
    "percentile": frozenset({"derive", "default"}),
    "dice_expr": frozenset({"default"}),
    "resource": frozenset({"max_expr", "max", "min", "reset", "derivation", "stack"}),
    "track": frozenset({"size", "labels", "segments"}),
    "rank": frozenset({"scale", "default"}),
    "dots": frozenset({"max", "default"}),
    "action_cost": frozenset({"default"}),
    "rows": frozenset({"row", "min", "max", "sort"}),
    "entries": frozenset({"kinds", "row", "filter"}),
    "computed": frozenset({"expr", "round", "overridable", "derivation", "stack"}),
    "derived_rows": frozenset({"over", "where", "columns"}),
}
REQUIRED_KEYS: dict[str, tuple[str, ...]] = {
    "computed": ("expr",),
    "rank": ("scale",),
    "rows": ("row",),
    "derived_rows": ("over", "columns"),
    "richtext": ("wiki_section",),
}
# Types a row inside a ``rows``/``entries`` field may have: plain source values.
ROW_TYPES = frozenset(
    {
        "int",
        "number",
        "modifier",
        "str",
        "text",
        "bool",
        "enum",
        "tags",
        "quantity",
        "die",
        "percentile",
        "dice_expr",
        "rank",
        "dots",
        "action_cost",
    }
)

Scalar = int | float | str | bool | None
ExprText = Annotated[str | int | float, Field(description="An expression (§3.4)")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Licence(_Strict):
    id: str
    name: str | None = None
    url: str | None = None
    notice: str | None = None


class SheetMeta(_Strict):
    id: str = Field(min_length=1, max_length=100)
    system: str = Field(min_length=1, max_length=100)
    entity_kind: Literal["character", "creature", "group"]
    version: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=200)
    licence: Licence | None = None


class Scale(_Strict):
    names: list[str] = Field(min_length=1)
    bonus: list[int | float]

    @model_validator(mode="after")
    def _same_length(self) -> Scale:
        if len(self.bonus) != len(self.names):
            raise ValueError("a scale has one bonus per name")
        return self


class DerivationNote(_Strict):
    """A derivation term with expressions. ``label`` is the fixed text;
    ``label_expr``, when it gives a non-null value, replaces it (its text).
    ``note`` / ``note_expr`` (the same thing, two spellings; one of them)
    is the term's note, left off when it gives null."""

    label: str
    label_expr: ExprText | None = None
    note: ExprText | None = None
    note_expr: ExprText | None = None

    @model_validator(mode="after")
    def _one_note(self) -> DerivationNote:
        if self.note is not None and self.note_expr is not None:
            raise ValueError("a derivation term takes note or note_expr, not both")
        if self.note is None and self.note_expr is None and self.label_expr is None:
            raise ValueError(
                "a derivation term object needs label_expr, note or note_expr"
            )
        return self


DerivationItem = str | DerivationNote


class Column(_Strict):
    expr: ExprText
    label: str | None = None
    derivation: list[DerivationItem] | None = None
    selectors: list[str] | None = None
    round: Literal["down", "up", "nearest"] | None = None
    stack: Literal["bonus", "flat"] | None = None


class FieldDef(_Strict):
    """One field. Which keys apply depends on ``type`` (``TYPE_KEYS``)."""

    type: FieldType
    label: str | None = None
    hint: str | None = None
    group: str | None = None
    when: ExprText | None = None
    audience: Literal["table", "party", "gm"] | None = None
    locked: bool | None = None
    generator: str | None = None
    selectors: list[str] | None = None
    required: bool | None = None
    # numbers
    min: int | float | None = None
    max: int | float | None = None
    step: int | float | None = None
    default: Any = None
    stack: Literal["bonus", "flat"] | None = None
    # text
    max_length: int | None = Field(default=None, ge=1)
    wiki_section: str | None = None
    # choices
    choices: list[str] | None = None
    from_: str | None = Field(default=None, alias="from")
    free: bool | None = None
    # misc types
    unit: str | None = None
    steps: list[str] | None = None
    derive: list[Literal["half", "fifth"]] | None = None
    max_expr: ExprText | None = None
    reset: list[str] | str | None = None
    size: int | None = Field(default=None, ge=1)
    labels: list[str] | None = None
    segments: int | None = Field(default=None, ge=1)
    scale: str | None = None
    # lists
    row: dict[str, FieldDef] | None = None
    sort: str | None = None
    kinds: list[str] | None = None
    filter: ExprText | None = None
    over: ExprText | None = None
    where: ExprText | None = None
    columns: dict[str, Column] | None = None
    # computed
    expr: ExprText | None = None
    round: Literal["down", "up", "nearest"] | None = None
    overridable: bool | None = None
    derivation: list[DerivationItem] | None = None

    @model_validator(mode="after")
    def _keys_fit_type(self) -> FieldDef:
        allowed = COMMON_KEYS | TYPE_KEYS[self.type]
        present = {
            ("from" if name == "from_" else name) for name in self.model_fields_set
        }
        extra = sorted(present - allowed)
        if extra:
            raise ValueError(f"a {self.type} field does not take {', '.join(extra)}")
        missing = [k for k in REQUIRED_KEYS.get(self.type, ()) if k not in present]
        if missing:
            raise ValueError(f"a {self.type} field needs {', '.join(missing)}")
        if self.type == "resource" and "max_expr" in present and "max" in present:
            raise ValueError("a resource takes max_expr or max, not both")
        if self.row is not None:
            for name, spec in self.row.items():
                if spec.type not in ROW_TYPES:
                    raise ValueError(f"row column '{name}' cannot be a {spec.type}")
        return self


class RepeatGroup(_Strict):
    keys: list[str] = Field(min_length=1)
    labels: dict[str, str] = Field(default_factory=dict)
    params: dict[str, dict[str, Scalar]] = Field(default_factory=dict)
    fields: dict[str, FieldDef] = Field(min_length=1)


class EntryKind(_Strict):
    row: dict[str, FieldDef] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _row_types(self) -> EntryKind:
        for name, spec in self.row.items():
            if spec.type not in ROW_TYPES:
                raise ValueError(f"row field '{name}' cannot be a {spec.type}")
        return self


class Modifier(_Strict):
    id: str | None = None
    label: str | None = None
    # Evaluated where `value` is; a non-null result's text replaces `label`
    # in the derivation's modifier listing.
    label_expr: ExprText | None = None
    target: str = Field(min_length=1)
    mode: Literal["add", "multiply", "override", "upgrade", "downgrade", "cap"] = "add"
    value: ExprText
    when: ExprText | None = None
    stack: str = "untyped"
    source: str | None = None


class _Method(_Strict):
    id: str | None = None
    label: str | None = None
    hint: str | None = None


class ArrayMethod(_Method):
    kind: Literal["array"]
    values: list[int] = Field(min_length=1)
    assign: Literal["free"] = "free"


class PointBuyMethod(_Method):
    kind: Literal["point_buy"]
    budget: int = Field(ge=0)
    floor: int
    ceil: int
    cost: dict[str, int]


class RollMethod(_Method):
    kind: Literal["roll"]
    expr: str
    times: int = Field(default=1, ge=1, le=20)
    assign: Literal["free", "in_order"] | None = None
    reroll: Literal["none", "once", "any"] = "none"
    per_level: bool | None = None


class BoostsMethod(_Method):
    kind: Literal["boosts"]
    steps: list[str] = Field(min_length=1)
    free: int = Field(default=0, ge=0)
    cap: int | None = None
    partial_above: int | None = None


class FixedMethod(_Method):
    kind: Literal["fixed"]
    expr: ExprText


Method = Annotated[
    ArrayMethod | PointBuyMethod | RollMethod | BoostsMethod | FixedMethod,
    Field(discriminator="kind"),
]


class Generator(_Strict):
    methods: list[Method] = Field(min_length=1)


class ChooseFrom(_Strict):
    kind: str
    category: str | None = None
    level_max: int | None = None


class Choose(_Strict):
    choose: int = Field(ge=1)
    from_: str | ChooseFrom = Field(alias="from")


class Step(_Strict):
    id: str
    label: str
    hint: str | None = None
    fields: list[str] = Field(default_factory=list)
    choose: list[Choose] = Field(default_factory=list)


class OnLevelOp(_Strict):
    op: Literal["add", "set"]
    path: str
    value: ExprText


class Advancement(_Strict):
    kind: Literal["xp", "milestone"]
    mode: Literal["reset", "cumulative"] | None = None
    current: str | None = None
    next: str | None = None
    level: str | None = None
    thresholds: str | None = None
    or_gm: bool | None = None
    on_level: list[OnLevelOp] = Field(default_factory=list)


class LevelChoice(_Strict):
    kind: Literal["feat", "skill_increase", "asi_or_feat", "spell", "boost"]
    category: str | None = None
    max_rank: str | None = None
    count: int | None = Field(default=None, ge=1)


class HpGenerator(_Strict):
    generator: str


class Level(_Strict):
    hp: ExprText | HpGenerator | None = None
    grants: list[str] = Field(default_factory=list)
    boosts: int | None = Field(default=None, ge=0)
    choose: list[LevelChoice] = Field(default_factory=list)


REST_OPS = ("restore", "set", "rows", "condition", "spend")


class ResourceOp(_Strict):
    """One thing a rest does to the hot half (lane 11 PR 11). Five ops:

    ``restore {path, value?}``
        A resource, or a glob of them (``slots.*.left``): back to its max, or
        with ``value`` (an expression) that much more, never past the max.
    ``set {path, value}``
        A resource's current (``<resource>.temp`` for its temporary points) or
        a track, to ``value`` (an expression).
    ``rows {path, column, value, where?}``
        Every row of a list (``entries`` or ``rows``) for which ``where`` (an
        expression over ``row.*``) holds: ``column`` becomes ``value``. A column
        a rest resets is a *hot* column: the table may change it row by row
        (route #7's ``{path, row, column}``), with no version.
    ``condition {slug, add? | remove?}``
        A condition's value moves by ``add`` (gone at 0), or it goes.
    ``spend {path, into, die, each?}``
        The rest's one choice: spend ``count`` of resource ``path`` (5e's Hit
        Point Dice) and add the ``rolled`` total the player read off the dice
        (``count`` to ``count × die``) plus ``count × each`` to resource
        ``into``, never less than 1 per die (SRD 5.2.1).

    ``note`` (an expression) is what the rest dialog prints beside the line;
    ``label`` names a glob's line ("Spell slots").
    """

    op: Literal["restore", "set", "rows", "condition", "spend"]
    label: str | None = Field(default=None, max_length=100)
    path: str | None = None
    value: ExprText | bool | None = None
    column: str | None = None
    where: ExprText | None = None
    slug: str | None = None
    add: int | None = None
    remove: bool | None = None
    into: str | None = None
    die: ExprText | None = None
    each: ExprText | None = None
    note: ExprText | None = None

    @model_validator(mode="after")
    def _needs(self) -> ResourceOp:
        need = {
            "restore": ("path",),
            "set": ("path", "value"),
            "rows": ("path", "column", "value"),
            "condition": ("slug",),
            "spend": ("path", "into", "die"),
        }[self.op]
        missing = [k for k in need if getattr(self, k) is None]
        if missing:
            raise ValueError(f"a '{self.op}' op needs {', '.join(missing)}")
        if self.op == "condition" and (self.add is None) == (self.remove is None):
            raise ValueError("a 'condition' op has one of add or remove")
        return self


class Rest(_Strict):
    label: str | None = None
    hint: str | None = Field(default=None, max_length=200)
    ops: list[ResourceOp] = Field(default_factory=list)


class Action(_Strict):
    name: str
    cost: str | None = None
    text: str | None = None
    traits: list[str] | None = None


class SheetBlock(_Strict):
    field: str | None = None
    text: str | None = None
    layout: Literal["row", "column"] | None = None
    label: str | None = None
    #: A ``rows`` list with a ``source`` column, split by where each row came
    #: from (#1513): ``source_of`` keeps the rows whose source names what the
    #: field it names holds (Species Traits: ``"species"``), ``source_not``
    #: the rows whose source does not (Class Features: ``"species"``).
    source_of: str | None = None
    source_not: str | None = None
    #: A list's rows by their columns (#1513): ``keep`` the rows whose column
    #: holds one of the values, ``drop`` the rows that do (Held Items:
    #: ``{"where": ["held"]}``; Free Actions and Reactions: ``{"cost":
    #: ["free", "reaction"]}``). An entry's column is its row's, else its
    #: content's (``category``).
    keep: dict[str, list[str]] | None = None
    drop: dict[str, list[str]] | None = None

    @model_validator(mode="after")
    def _one_of(self) -> SheetBlock:
        if (self.field is None) == (self.text is None):
            raise ValueError("a block has a field or a text, not both")
        return self


class GroupArea(_Strict):
    col: int = Field(ge=1, le=12)
    span: int = Field(default=1, ge=1, le=12)
    row: int | None = Field(default=None, ge=1)
    rows: int = Field(default=1, ge=1)
    #: On a page of column stacks (no ``row``): start a new band here, below
    #: everything before it, rather than joining a stack above (#1513).
    #: Pathfinder's Skills begin under the defences, not under Armor Class.
    break_: bool | None = Field(default=None, alias="break")


class SheetGroup(_Strict):
    title: str | None = None
    columns: int | None = Field(default=None, ge=1, le=4)
    audience_group: bool | None = None
    #: Placement on a ``layout: "sheet"`` page (#1513): the first of the
    #: page's columns this group sits in (default 1) and how many it spans
    #: (default 1). Neither means anything on a flow page.
    column: int | None = Field(default=None, ge=1, le=3)
    span: int | None = Field(default=None, ge=1, le=3)
    #: A group of figures drawn as tight rows (label left, value right, the
    #: proficiency a dot at the row's start) on a sheet page (#1513).
    compact: bool | None = None
    #: How a group is drawn on a sheet or paper page: "default", "compact"
    #: (``compact: true`` is an alias), "box" (one figure as a paper sheet's
    #: stat box) or "boxes" (a row of such boxes, one per field). On a paper
    #: page also the printed sheet's own shapes (#1513): "banner" (each value
    #: on a line, its label under it; ``columns`` across, a block with
    #: ``layout: "row"`` the full width), "oval" (values stacked in a rounded
    #: frame, Level over XP), "shield" (the first figure in a shield, a bool
    #: or equipped-shield toggle beneath), "pool" (a resource as Current,
    #: Temp and Max), "ability" (a modifier in a circle with its score in a
    #: tab, then rows with proficiency circles), "ruled" (text on ruled
    #: lines), "toggle" (one bool drawn as a box to tick) and "checks" (a
    #: tags field with fixed choices, each a diamond with its name), "stats"
    #: (a value on a line, then figures in boxes beside their labels: the
    #: 2024 spellcasting block), "slots" (spell slots by level, a total and a
    #: diamond per slot, filled when spent), "spells" (cantrips and spells in
    #: one table by level, with concentration, ritual and material) and
    #: "attune" (a line per attunement slot, a diamond and the attuned item)
    #: and "levels" (the 2014 spell page: a block per spell level, its slots'
    #: total and expended, and each spell with its prepared circle).
    style: (
        Literal[
            "default",
            "compact",
            "box",
            "boxes",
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
        ]
        | None
    ) = None
    #: Placement on a ``layout: "paper"`` page: grid column (1-12), how many
    #: columns it spans, and optionally the grid row and how many rows it takes.
    area: GroupArea | None = None
    blocks: list[SheetBlock] = Field(default_factory=list)


class Page(_Strict):
    page: str
    id: str | None = None
    when: ExprText | None = None
    #: "flow" (the default) lets the groups wrap as they fit; "sheet" lays
    #: them out in ``columns`` columns, like the system's printed sheet (#1513).
    #: "paper" places groups on an explicit grid (``area``) of ``columns``
    #: columns (1-12, default 12), like the system's paper sheet.
    layout: Literal["flow", "sheet", "paper"] | None = None
    #: The columns of a "sheet" page (default 3, at most 3) or a "paper" page
    #: (default 12, at most 12).
    columns: int | None = Field(default=None, ge=1, le=12)
    #: Where a paper page names its boxes: "top" (the default) or "foot", the
    #: 2014 D&D sheet's way of printing each box's name along its bottom edge.
    captions: Literal["top", "foot"] | None = None
    groups: list[SheetGroup] = Field(default_factory=list)


class BlockItem(_Strict):
    type: Literal[
        "heading",
        "traits",
        "inline",
        "property",
        "table",
        "saves",
        "list",
        "text",
        "rule",
    ]
    field: str | None = None
    fields: list[str] | None = None
    label: str | None = None
    text: str | None = None
    conditioned: bool | None = None
    group: str | None = None


class Views(_Strict):
    sheet: list[Page] = Field(default_factory=list)
    #: Per-rules-edition replacements for ``sheet`` (D&D 5e: "2014", "2024").
    #: The frontend uses ``sheet_editions[campaign.dnd5e_rules]`` when present,
    #: else ``sheet``. Each edition's pages are validated like ``sheet``.
    sheet_editions: dict[str, list[Page]] = Field(default_factory=dict)
    block: list[BlockItem] = Field(default_factory=list)


class Reveal(_Strict):
    id: str
    label: str
    fields: list[str] = Field(min_length=1)


class Reminder(_Strict):
    title: str
    text: str


class _Op(_Strict):
    #: What the preview says about this op, in the GM's words (optional).
    note: str | None = Field(default=None, max_length=200)


class RenameOp(_Op):
    """``rename {from_path, to_path}``: a field keeps its value under a new
    path: its value, override, audience, lock and any rows listed under it."""

    op: Literal["rename"]
    from_path: str = Field(min_length=1)
    to_path: str = Field(min_length=1)

    @model_validator(mode="after")
    def _differ(self) -> RenameOp:
        if self.from_path == self.to_path:
            raise ValueError("a rename needs two different paths")
        return self


class MoveOp(_Op):
    """``move {from_path, to_path, kinds?}``: a field's value to another path,
    or (``kinds``) only the rows of those entry kinds from one list to
    another. Nothing is overwritten: a value already at ``to_path`` stays and
    the moved one is listed as dropped."""

    op: Literal["move"]
    from_path: str = Field(min_length=1)
    to_path: str = Field(min_length=1)
    kinds: list[str] | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _differ(self) -> MoveOp:
        if self.from_path == self.to_path:
            raise ValueError("a move needs two different paths")
        return self


class DefaultOp(_Op):
    """``default {path, value}``: set only if the sheet has no value there."""

    op: Literal["default"]
    path: str = Field(min_length=1)
    value: Any


class DropOp(_Op):
    """``drop {path}``: the value leaves the sheet. It is listed in the
    preview, and kept in the version the update is made from."""

    op: Literal["drop"]
    path: str = Field(min_length=1)


class ComputeOp(_Op):
    """``compute {path, expr}``: set ``path`` to ``expr``, an expression
    (§3.4, no dice) over the sheet's stored values as the ops before it left
    them (``@path``) and the new definition's ``@tables``."""

    op: Literal["compute"]
    path: str = Field(min_length=1)
    expr: ExprText


MigrationOp = Annotated[
    RenameOp | MoveOp | DefaultOp | DropOp | ComputeOp,
    Field(discriminator="op"),
]
MIGRATION_OPS = ("rename", "move", "default", "drop", "compute")


class Migration(_Strict):
    """What a sheet on version ``from`` needs to read as version ``to`` (D83).
    A definition carries the migrations that *arrive* at its own version;
    they run only when the GM chooses Update to version n."""

    from_: int = Field(alias="from", ge=1)
    to: int = Field(ge=2)
    note: str | None = Field(default=None, max_length=300)
    ops: list[MigrationOp] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def _forward(self) -> Migration:
        if self.to <= self.from_:
            raise ValueError("a migration goes to a higher version")
        return self


class SheetOption(_Strict):
    """An optional rule a campaign's GM turns on or off for its sheets
    (#1513). A sheet reads it as ``@ext.option_<key>``."""

    label: str = Field(min_length=1, max_length=120)
    hint: str | None = Field(default=None, max_length=400)
    default: bool = False


class Definition(_Strict):
    """A sheet definition document (contract §3.2)."""

    sheet: SheetMeta
    scales: dict[str, Scale] = Field(default_factory=dict)
    tables: dict[str, dict[str, Any]] = Field(default_factory=dict)
    repeat: dict[str, RepeatGroup] = Field(default_factory=dict)
    fields: dict[str, FieldDef] = Field(default_factory=dict)
    entries: dict[str, EntryKind] = Field(default_factory=dict)
    modifiers: list[Modifier] = Field(default_factory=list)
    generators: dict[str, Generator] = Field(default_factory=dict)
    steps: list[Step] = Field(default_factory=list)
    advancement: Advancement | None = None
    levels: dict[str, Level] = Field(default_factory=dict)
    rests: dict[str, Rest] = Field(default_factory=dict)
    #: ``{list path: [column]}``: columns of a list changed at the table, row
    #: by row with no version, beside the ones a rest resets (#1513: a
    #: shield's ``equipped``, which the Armor Class box's Shield toggles).
    hot_rows: dict[str, list[str]] = Field(default_factory=dict)
    #: Optional rules the GM may turn on for a campaign (#1513), by key
    #: (``[a-z][a-z0-9_]*``): read as ``@ext.option_<key>``.
    options: dict[str, SheetOption] = Field(default_factory=dict)
    actions: dict[str, list[Action]] = Field(default_factory=dict)
    views: Views = Field(default_factory=Views)
    reveal: list[Reveal] = Field(default_factory=list)
    reminders: list[Reminder] = Field(default_factory=list)
    project_from: dict[str, dict[str, ExprText]] = Field(default_factory=dict)
    legacy_map: dict[str, str] = Field(default_factory=dict)
    draft_fields: list[str] = Field(default_factory=list)
    imports: dict[str, Any] = Field(default_factory=dict)
    exports: dict[str, Any] = Field(default_factory=dict)
    migrations: list[Migration] = Field(default_factory=list)


def canonical_json(document: Any) -> str:
    """Sorted keys, no whitespace — what a definition's digest is taken over."""
    return json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def digest(document: Any) -> str:
    return hashlib.sha256(canonical_json(document).encode("utf-8")).hexdigest()


def json_schema() -> dict[str, Any]:
    schema = Definition.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    return schema


def write_schema(path: Path = SCHEMA_PATH) -> None:
    path.write_text(
        json.dumps(json_schema(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":  # pragma: no cover
    write_schema()
    print(f"wrote {SCHEMA_PATH}")
