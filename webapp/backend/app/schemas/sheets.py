"""Request bodies for the sheet routes (lane 11 PR 3, #737; contract §3.8).

Responses are the service's dicts (``SheetOut`` and friends, documented in
``docs/design/lane11-build-contract.md`` §3.8): their keys follow the
definition, so a model per shape would only restate the contract.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.services.audience_service import AudienceIn


class EntryRef(BaseModel):
    entry_id: uuid.UUID


class EntryAdd(BaseModel):
    """A row for an ``entries`` field: from content (``ref``) or typed by
    hand (``name``)."""

    field: str | None = Field(default=None, max_length=200)
    ref: EntryRef | None = None
    name: str | None = Field(default=None, max_length=200)
    kind: str | None = Field(default=None, max_length=40)
    fields: dict[str, Any] | None = None
    overrides: dict[str, Any] | None = None


class EntryUpdate(BaseModel):
    id: str = Field(max_length=64)
    fields: dict[str, Any] | None = None
    overrides: dict[str, Any] | None = None


class EntriesPatch(BaseModel):
    add: list[EntryAdd] = Field(default_factory=list, max_length=200)
    update: list[EntryUpdate] = Field(default_factory=list, max_length=500)
    remove: list[str] = Field(default_factory=list, max_length=500)


class OverrideIn(BaseModel):
    value: float
    reason: str = Field(max_length=200)


class SheetCreate(BaseModel):
    data: dict[str, Any] | None = None
    entries: list[EntryAdd] | None = Field(default=None, max_length=200)


class CreationChoices(BaseModel):
    """What a step of Start a character chose (lane 11 PR 15): a generator's
    method, PF2e's boosts by source (``{source: [attribute key]}``, plus
    ``flaws``), the content a step named (kept for the page, not trusted)."""

    methods: dict[str, str | None] | None = None
    boosts: dict[str, dict[str, list[str]]] | None = None
    picked: dict[str, dict[str, Any] | None] | None = None


class SheetPatch(BaseModel):
    """Autosave (D40): the changes, on the version the page loaded. A
    ``null`` value clears (a source value, an override, an audience).

    ``resources_rev`` is the hot half its lists were read with. Without the
    current one, what a list says of its hot columns (a use's ``spent``) is
    old, and the sheet's own is kept (#1708)."""

    expected_version: int
    resources_rev: int | None = None
    data: dict[str, Any] | None = None
    entries: EntriesPatch | None = None
    overrides: dict[str, OverrideIn | None] | None = None
    visibility: dict[str, AudienceIn | None] | None = None
    locks: dict[str, bool] | None = None
    summary_hint: str | None = Field(default=None, max_length=200)
    creation: CreationChoices | None = None


class EntryPost(BaseModel):
    """Route #6: one row from content, appended."""

    field: str | None = Field(default=None, max_length=200)
    ref: EntryRef
    name: str | None = Field(default=None, max_length=200)
    fields: dict[str, Any] | None = None


class ResourceOp(BaseModel):
    """One change to the hot half. ``row`` + ``column`` change one hot
    column of one row of a list (an ``entries`` row's id, a ``rows`` row's
    index): Cast's ``expended``, a feature's ``spent``. ``name`` is what a
    ``rows`` row is called: its index can be out of date, and then the row of
    that name is the one changed (#1708)."""

    path: str = Field(max_length=200)
    op: Literal["set", "add", "reset"]
    value: Any = None
    part: Literal["current", "temp"] | None = None
    row: str | int | None = None
    column: str | None = Field(default=None, max_length=100)
    name: str | None = Field(default=None, max_length=200)


class ResourcesIn(BaseModel):
    ops: list[ResourceOp] = Field(min_length=1, max_length=50)


class SpendIn(BaseModel):
    """5e's short rest: how many Hit Point Dice, and what they came to at
    the table (the server rolls nothing, D85)."""

    count: int = Field(ge=0, le=40)
    rolled: int | None = Field(default=None, ge=0, le=1000)


class RestIn(BaseModel):
    """Route #14: a rest from the definition's ``rests``; ``preview`` says
    what it would do and does nothing."""

    rest: str = Field(min_length=1, max_length=60)
    preview: bool = False
    spend: SpendIn | None = None


class RestoreIn(BaseModel):
    expected_version: int


class ConvertApplyIn(BaseModel):
    """Convert a sheet from another system, accepting a draft (#958): the
    draft's values and entries as the person left them, the old keys each value
    was made from (the draft's ``from_keys``, so it keeps their audience), the
    version of the sheet they looked at, and their say-so to replace it."""

    data: dict[str, Any] = Field(default_factory=dict)
    sources: dict[str, list[str]] = Field(default_factory=dict)
    entries: list[dict[str, Any]] = Field(default_factory=list, max_length=500)
    expected_version: int = Field(ge=1)
    replace: bool = False


class RevealIn(BaseModel):
    """Route #16, Show the table (D206): the ``reveal`` groups to show, and
    where a live showing goes while a session is being played."""

    groups: list[str] = Field(max_length=100)
    targets: list[Literal["players", "discord", "screen"]] = Field(
        default_factory=lambda: ["players"], max_length=3
    )


class TakeBackIn(BaseModel):
    """Route #17, Take it back: the groups (every one when left out)."""

    groups: list[str] | None = Field(default=None, max_length=100)


class ProjectIn(BaseModel):
    """Route #18, Make a block (IS-421): the new page's title."""

    title: str | None = Field(default=None, max_length=200)


class CreationStart(BaseModel):
    """Route #22: start a character — for yourself, or (a GM) for
    ``for_user_id``; for a character already on Members (``character_id``),
    or on a person's page with an empty sheet (``lore_entry_id``)."""

    character_id: uuid.UUID | None = None
    for_user_id: uuid.UUID | None = None
    name: str | None = Field(default=None, max_length=200)
    lore_entry_id: uuid.UUID | None = None
    #: The page's own id for this request: the same one again, after an answer
    #: that was lost, carries on what the first made (#1753).
    request_id: uuid.UUID | None = None


class RollIn(BaseModel):
    """Route #23: roll a generator's method (D85: creation and levelling
    only)."""

    generator: str = Field(min_length=1, max_length=200)
    method: str | None = Field(default=None, max_length=60)
    step: str | None = Field(default=None, max_length=60)
    level: int | None = Field(default=None, ge=1, le=30)


class FinishIn(BaseModel):
    expected_version: int


class LevelHpIn(BaseModel):
    """A level's hit points (IS-418): the generator's method, and the roll
    it was (route #23 with ``level``) when it was rolled."""

    method: str | None = Field(default=None, max_length=60)
    roll_id: str | None = Field(default=None, max_length=64)


class LevelUpIn(BaseModel):
    """Route #27, level up's preview (lane 11 PR 16): the level to reach
    (the next one) and what its steps chose, ``{step id: value}`` — a feat
    ``{entry_id}`` or ``{name}``, a skill's key, boosts' keys, an
    improvement ``{mode: "asi", plus: {key: n}}`` or ``{mode: "feat", …}``."""

    to_level: int | None = Field(default=None, ge=2, le=30)
    choices: dict[str, Any] = Field(default_factory=dict, max_length=40)
    hp: LevelHpIn | None = None


class LevelApplyIn(LevelUpIn):
    """Route #28, Reach level n: the preview's body, on the version the page
    loaded."""

    expected_version: int
