"""Schemas for a session's prep sheet (lane 6, #732, D38–D41)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.schemas.shelf import ColdOpenRecap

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


class PrepSheetOut(BaseModel):
    """A session's prep sheet.

    ``version`` 0 means nobody has saved the sheet yet: there is no row, and
    the first save must say ``expected_version: 0``. ``beat_notes`` is the
    session's, sheet or no sheet. ``plan_stale`` is IS-329: the beats or what
    the GM wants changed after the plan was drafted.

    Lane 6 PR 1b adds the sheet's items; PR 2 its history.
    """

    session: PrepSessionOut
    want: str | None = None
    beat_notes: str | None = None
    plan: dict | None = None
    plan_drafted_at: datetime | None = None
    inputs_changed_at: datetime | None = None
    plan_stale: bool = False
    version: int
    updated_at: datetime | None = None
    updated_by: Person | None = None
    # "Where we left it": the cold open's recap, not a second one.
    where_we_left: ColdOpenRecap | None = None
    carried: list[CarriedPinOut] = Field(default_factory=list)


class PrepSheetUpdate(BaseModel):
    """An autosave (D40). Only the fields sent are written.

    ``expected_version`` is the version the page loaded, and is required: this
    endpoint exists for autosave, so a save that can't say what it was made
    on is refused rather than allowed to overwrite another window.
    """

    want: str | None = Field(default=None, max_length=WANT_MAX)
    beat_notes: str | None = None
    expected_version: int = Field(ge=0)

    @field_validator("want")
    @classmethod
    def _clean_want(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        return v or None


class PrepConflictResponse(BaseModel):
    """The 409: what to say, and the sheet as the other window left it, so the
    page can offer "Keep mine" or "Use the other window's"."""

    detail: str
    current: PrepSheetOut
