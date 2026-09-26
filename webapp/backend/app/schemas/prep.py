"""Schemas for a session's prep sheet (lane 6, #732, D38–D41)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.prep_item import PREP_ITEM_KINDS
from app.schemas.shelf import NOTE_TEXT_MAX, NOTE_TITLE_MAX, ColdOpenRecap

#: "One line is enough": the same bound as the plan's ``direction``, which it
#: becomes when the plan is drafted (``SessionPrepParams``).
WANT_MAX = 2000


class PrepSessionOut(BaseModel):
    """The session the sheet is for, as the sheet's header reads it."""

    id: uuid.UUID
    campaign_id: uuid.UUID
    number: int | None = None
    title: str | None
    status: str
    confirmed_time: datetime | None
    series_id: uuid.UUID | None = None


class SessionRef(BaseModel):
    """A session named in a pin's span: "Carried from Session 8"."""

    session_id: uuid.UUID
    number: int | None = None
    title: str | None = None


class Person(BaseModel):
    id: uuid.UUID
    name: str


class CarriedPinOut(BaseModel):
    """A pin riding onto this sheet from an earlier one (D39, IS-333–IS-335).

    ``start`` is where it was pinned; ``end`` is where it was unpinned (null
    while it is still carried, so ``pinned`` is true). ``shelf_start`` is
    where it reached the shelves (P3): null for a pin that is on the sheets
    only. ``on_shelf`` is whether this session's shelf has it now.
    """

    pin_id: uuid.UUID
    card_kind: str
    generation_result_id: uuid.UUID | None = None
    lore_entry_id: uuid.UUID | None = None
    reference_entry_id: uuid.UUID | None = None
    snapshot: dict
    scene_id: uuid.UUID | None = None
    start: SessionRef
    end: SessionRef | None = None
    shelf_start: SessionRef | None = None
    pinned: bool
    on_shelf: bool


class PinSpanOut(BaseModel):
    """An item's pin (D39): where it rides the sheets from (``start``), where
    it ended, and where it reached the shelves (``shelf_start``, P3)."""

    pin_id: uuid.UUID
    scene_id: uuid.UUID | None = None
    start: SessionRef
    end: SessionRef | None = None
    shelf_start: SessionRef | None = None
    pinned: bool


class HistoryKeptBy(BaseModel):
    """What keeps a run (lane 6, D39, PR-150): an item in a sheet (``session``
    null for For later; ``pin`` its span), or the plan a sheet names."""

    as_: str = Field(alias="as", serialization_alias="as")
    item_id: uuid.UUID | None = None
    session: SessionRef | None = None
    pin: "PinSpanOut | None" = None

    model_config = {"populate_by_name": True}


class GenerationResultResponse(BaseModel):
    """A Workbench run, as History and a tool's own response read it.

    ``label``, ``kept_by``, ``clears_at`` and ``replaced`` say what it was,
    where it lives and when it clears (lane 6, PR-150); History's reads fill
    them (``history_service.run_views``), and a tool's own response leaves
    them at their defaults.
    """

    id: uuid.UUID
    tool_id: str
    params: dict
    output: dict | None
    status: str
    error: str | None
    pinned: bool
    session_id: uuid.UUID | None
    created_at: datetime
    token_usage: dict | None
    deleted_at: datetime | None = None
    label: str = ""
    kept_by: HistoryKeptBy | None = None
    clears_at: datetime | None = None
    replaced: bool = False
    model_config = {"from_attributes": True}


class PrepItemOut(BaseModel):
    """Something kept in a prep sheet, or For later (``session_id`` null).

    ``section`` is ``generated``, ``rules`` or ``wiki`` (P10). ``on_shelf`` and
    ``shelf_card_id`` are its card on its session's shelf, if it has one now.
    """

    id: uuid.UUID
    campaign_id: uuid.UUID
    session_id: uuid.UUID | None = None
    section: str
    kind: str
    generation_result_id: uuid.UUID | None = None
    lore_entry_id: uuid.UUID | None = None
    reference_entry_id: uuid.UUID | None = None
    snapshot: dict
    sort: int
    pin: PinSpanOut | None = None
    on_shelf: bool = False
    shelf_card_id: uuid.UUID | None = None
    removed_at: datetime | None = None
    created_at: datetime


class PrepItemCreate(BaseModel):
    """Insert into sheet, or Keep for later: a finished run, a wiki article, a
    content pack's record, or a note the GM writes. Where it lands is the
    kind's section (P10)."""

    kind: str
    generation_result_id: uuid.UUID | None = None
    lore_entry_id: uuid.UUID | None = None
    reference_entry_id: uuid.UUID | None = None
    title: str | None = Field(default=None, max_length=NOTE_TITLE_MAX)
    text: str | None = Field(default=None, max_length=NOTE_TEXT_MAX)

    @model_validator(mode="after")
    def _require_source(self) -> "PrepItemCreate":
        needs = {
            "generation": self.generation_result_id,
            "lore": self.lore_entry_id,
            "rule": self.reference_entry_id,
        }
        if self.kind not in PREP_ITEM_KINDS:
            raise ValueError(f"kind must be one of {list(PREP_ITEM_KINDS)}")
        if self.kind in needs and needs[self.kind] is None:
            raise ValueError(f"A {self.kind} item needs its source's id.")
        if self.kind != "note" and (self.title is not None or self.text is not None):
            raise ValueError("Only a note is written with a title and text.")
        return self


class PrepItemMove(BaseModel):
    """ "Move to Session 14's sheet"."""

    session_id: uuid.UUID


class ShelveBody(BaseModel):
    """Add to shelf, in a scene (TB-085); leave it out for No scene."""

    scene_id: uuid.UUID | None = None


class PlanPartOut(BaseModel):
    """A scene or a secret of the plan, and its card if it went to the shelf."""

    text: str = ""
    shelf_card_id: uuid.UUID | None = None
    on_shelf: bool = False


class PlanNpcOut(BaseModel):
    """An NPC of the plan: its wiki article when one has that name."""

    name: str = ""
    note: str = ""
    lore_entry_id: uuid.UUID | None = None
    shelf_card_id: uuid.UUID | None = None
    on_shelf: bool = False


class PrepPlanOut(BaseModel):
    """The drafted plan (D38): Strong start, Scenes, Secrets & clues, NPCs and
    Loose ends."""

    strong_start: str = ""
    scenes: list[PlanPartOut] = Field(default_factory=list)
    secrets: list[PlanPartOut] = Field(default_factory=list)
    npcs: list[PlanNpcOut] = Field(default_factory=list)
    loose_ends: list[str] = Field(default_factory=list)


_PART_MAX = 2000
_PARTS_MAX = 50


class PlanPartIn(BaseModel):
    text: str = Field(default="", max_length=_PART_MAX)
    shelf_card_id: uuid.UUID | None = None


class PlanNpcIn(BaseModel):
    name: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=_PART_MAX)
    lore_entry_id: uuid.UUID | None = None
    shelf_card_id: uuid.UUID | None = None


class PrepPlanIn(BaseModel):
    """The plan as the GM edits it: the same five parts. A part's card (and an
    NPC's article) are kept as the page sends them back."""

    strong_start: str = Field(default="", max_length=_PART_MAX)
    scenes: list[PlanPartIn] = Field(default_factory=list, max_length=_PARTS_MAX)
    secrets: list[PlanPartIn] = Field(default_factory=list, max_length=_PARTS_MAX)
    npcs: list[PlanNpcIn] = Field(default_factory=list, max_length=_PARTS_MAX)
    loose_ends: list[str] = Field(default_factory=list, max_length=_PARTS_MAX)


class PlanRunOut(BaseModel):
    """The run the sheet names for its plan: ``pending`` is drafting,
    ``failed`` is "The plan could not be drafted"."""

    id: uuid.UUID
    status: str
    error: str | None = None
    created_at: datetime


class PlanUseBody(BaseModel):
    result_id: uuid.UUID


class PlanShelfBody(BaseModel):
    """One part of the plan onto the shelf (IS-330)."""

    part: str
    index: int = Field(ge=0)
    scene_id: uuid.UUID | None = None


class PrepSheetOut(BaseModel):
    """A session's prep sheet.

    ``version`` 0 means nobody has saved the sheet yet: there is no row, and
    the first save must say ``expected_version: 0``. ``beat_notes`` is the
    session's, sheet or no sheet. ``plan_stale`` is IS-329: the beats or what
    the GM wants changed after the plan was drafted.

    ``plan_run`` is the run the plan was (or is being) drafted by. ``items``
    are what was put into this sheet, live only, in section order. Lane 6 PR 2
    adds the sheet's history.
    """

    session: PrepSessionOut
    want: str | None = None
    beat_notes: str | None = None
    plan: PrepPlanOut | None = None
    plan_run: PlanRunOut | None = None
    plan_drafted_at: datetime | None = None
    inputs_changed_at: datetime | None = None
    plan_stale: bool = False
    version: int
    updated_at: datetime | None = None
    updated_by: Person | None = None
    # "Where we left it": the cold open's recap, not a second one.
    where_we_left: ColdOpenRecap | None = None
    items: list[PrepItemOut] = Field(default_factory=list)
    carried: list[CarriedPinOut] = Field(default_factory=list)
    # "Made for this sheet and not kept", newest first (PR 2).
    history: list[GenerationResultResponse] = Field(default_factory=list)


class PrepSheetUpdate(BaseModel):
    """An autosave (D40). Only the fields sent are written.

    ``expected_version`` is the version the page loaded, and is required: this
    endpoint exists for autosave, so a save that can't say what it was made
    on is refused rather than allowed to overwrite another window.
    """

    want: str | None = Field(default=None, max_length=WANT_MAX)
    beat_notes: str | None = None
    # The GM's edit of the plan (D38): the GM's typing, so it saves under the
    # version. It names the draft it was made on, ``plan_drafted_at`` as the
    # page read it (null for a plan written by hand): a draft that lands
    # meanwhile doesn't move the version, and this is what stops the edit
    # writing over it.
    plan: PrepPlanIn | None = None
    plan_drafted_at: datetime | None = None
    expected_version: int = Field(ge=0)

    @field_validator("want")
    @classmethod
    def _clean_want(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        return v or None

    @model_validator(mode="after")
    def _plan_names_its_draft(self) -> "PrepSheetUpdate":
        if "plan" in self.model_fields_set and (
            "plan_drafted_at" not in self.model_fields_set
        ):
            raise ValueError(
                "A plan edit says which draft it was made on (plan_drafted_at)."
            )
        return self


class PrepConflictResponse(BaseModel):
    """The 409: what to say, and the sheet as the other window left it, so the
    page can offer "Keep mine" or "Use the other window's"."""

    detail: str
    current: PrepSheetOut
