"""Schemas for the campaign-wide Planning page (lane 6, #732, PREP-4).

**No Foundry anywhere (P2(a)).** The drawing's "Foundry connected · 23 maps",
a scene's paired map and "Its map was deleted in Foundry" wait for the v5.0.0
connection (#5, #6), as D113 ruled for Table mode. Nothing here names a map or
a pairing, so a page can't draw one by accident.
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.prep import PrepItemOut, SessionRef


class PlanningCampaignOut(BaseModel):
    """ "The Amberwake Accord · for the GM"."""

    id: uuid.UUID
    name: str


class PlanningSessionOut(BaseModel):
    """A session ahead, and what its sheet holds: "3 beats · the plan drafted ·
    5 cards on the shelf", or "Nothing yet" when every count is nought.

    ``beats`` counts the non-blank lines of the session's beat notes.
    ``has_sheet`` is whether the sheet has been saved yet ("Open the sheet"
    rather than "Start its sheet"). ``items`` is what was put into the sheet.
    ``shelf_cards`` counts the pins riding the shelf even if nobody has opened
    it since they were made.
    """

    id: uuid.UUID
    number: int | None = None
    title: str | None = None
    status: str
    scheduling_mode: str
    confirmed_time: datetime | None = None
    beats: int = 0
    plan_drafted: bool = False
    has_sheet: bool = False
    items: int = 0
    shelf_cards: int = 0


class PlanningPinOut(BaseModel):
    """Something pinned: "Pike · Creature / Pinned in Session 11 · on the
    sheets". An ended one reads "Ended: Captain Marrow, carried Sessions
    8–11" from ``start`` and ``end``.

    A pin always rides the sheets from ``start`` (to ``end``, if it has one).
    ``on_shelf`` is whether it rides the shelves too (P3): from
    ``shelf_start``, once the GM put it on one. ``title`` is the snapshot's; a
    wiki pin's reads live, as its card does.
    """

    pin_id: uuid.UUID
    card_kind: str
    title: str | None = None
    snapshot: dict
    generation_result_id: uuid.UUID | None = None
    lore_entry_id: uuid.UUID | None = None
    reference_entry_id: uuid.UUID | None = None
    scene_id: uuid.UUID | None = None
    start: SessionRef
    end: SessionRef | None = None
    shelf_start: SessionRef | None = None
    pinned: bool
    on_shelf: bool


class PinStoppedOut(BaseModel):
    """Unpin from Planning (P8(a)): the session the pin stopped at, which the
    undo banner names, and the pin as it now is."""

    stopped_at: SessionRef
    pin: PlanningPinOut


class PlanningSceneOut(BaseModel):
    """A scene in the library: "Sessions 13–14 · 3 cards", or "Made for
    Session 14 · empty".

    ``sessions`` are the sessions whose shelves have live cards filed in it,
    in play order; ``total_cards`` counts those cards. ``made_for`` is the
    session whose sheet it was made on, if it was.
    """

    id: uuid.UUID
    name: str
    sort: int
    made_for: SessionRef | None = None
    sessions: list[SessionRef] = Field(default_factory=list)
    total_cards: int = 0
    created_at: datetime
    updated_at: datetime


class PlanningArcOut(BaseModel):
    """A story arc, as ``GET …/planning/arcs`` lists it."""

    model_config = {"from_attributes": True}

    id: uuid.UUID
    campaign_id: uuid.UUID
    title: str
    status: str
    sort_order: int
    notes: str | None = None
    created_at: datetime
    updated_at: datetime


class PlanningQuestOut(BaseModel):
    """An open quest (rumoured or active), for the margin's quests window."""

    id: uuid.UUID
    title: str
    status: str
    notes: str | None = None
    player_visible: bool = False
    introduced_session_id: uuid.UUID | None = None
    linked_lore_entry_id: uuid.UUID | None = None


class PlanningOut(BaseModel):
    """``GET /api/campaigns/{id}/planning``: the page in one read.

    * ``sessions_ahead``: being played first, then soonest by date, then the
      undated (still being voted on) oldest first. The first is the campaign
      list's ``prep_session``.
    * ``pins``: carried now, oldest pin first. ``ended_pins``: the most
      recently ended few, most recent first.
    * ``scenes``, ``arcs`` (in their order, deleted ones left out) and
      ``quests`` (open ones).
    * ``later``: what is kept For later (IS-352, P11).
    """

    campaign: PlanningCampaignOut
    sessions_ahead: list[PlanningSessionOut] = Field(default_factory=list)
    pins: list[PlanningPinOut] = Field(default_factory=list)
    ended_pins: list[PlanningPinOut] = Field(default_factory=list)
    scenes: list[PlanningSceneOut] = Field(default_factory=list)
    arcs: list[PlanningArcOut] = Field(default_factory=list)
    quests: list[PlanningQuestOut] = Field(default_factory=list)
    later: list[PrepItemOut] = Field(default_factory=list)


class ArcOrderBody(BaseModel):
    """``PUT …/planning/arcs/order``: the campaign's arcs, in their new order."""

    ids: list[uuid.UUID] = Field(min_length=1)
