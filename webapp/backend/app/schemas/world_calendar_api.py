"""Request and response shapes of the in-world calendar's API (#126).

The calendar's own definition format is ``app.schemas.world_calendar``; this
module is what travels over the wire around it.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.world_calendar import CalendarDefinition

#: The ``format`` and ``version`` a calendar file carries.
FILE_FORMAT = "questboard-calendar"
FILE_VERSION = 1


class CalendarOut(BaseModel):
    """``GET /campaigns/{id}/calendar``: the calendar, or ``null`` for none."""

    id: uuid.UUID
    campaign_id: uuid.UUID
    name: str
    definition: dict[str, Any]
    revision: int
    #: A preset key, ``custom``, ``file`` or ``copied``.
    source: str
    updated_at: datetime
    #: The end of the latest dated played session, as the campaign home draws it.
    today: WorldToday | None = None


class WorldToday(BaseModel):
    """The campaign's "today" in the story (C9)."""

    label: str
    date: dict[str, Any]
    moons: list[dict[str, Any]] = Field(default_factory=list)
    session_number: int | None = None


class CalendarSave(BaseModel):
    """``PUT /campaigns/{id}/calendar``."""

    model_config = ConfigDict(extra="forbid")

    definition: CalendarDefinition
    #: A preset key (when the GM chose one), or ``custom``.
    source: str = Field(default="custom", max_length=40)
    #: The revision the editor loaded; a different one refuses the save.
    expected_revision: int | None = None


class CalendarCheck(BaseModel):
    """``POST /campaigns/{id}/calendar/check``."""

    model_config = ConfigDict(extra="forbid")

    definition: CalendarDefinition


class CalendarUse(BaseModel):
    """One stored date a change would break."""

    #: ``session`` or ``timeline``
    kind: str
    #: "Session 3" or the wiki event's title
    label: str
    #: The date as stored, for the editor to show or move
    date: dict[str, Any]
    reason: str
    session_id: uuid.UUID | None = None
    entry_id: uuid.UUID | None = None


class CalendarCheckResult(BaseModel):
    can_save: bool
    #: Dates that no longer exist under the new calendar (the save is refused).
    invalid: list[CalendarUse] = Field(default_factory=list)
    #: Stored dates that would get a different place in the sort order.
    moved: int = 0
    #: How many stored dates the calendar has against it.
    in_use: int = 0


class CalendarFile(BaseModel):
    """A calendar as a file (C3). ``GET`` returns it; ``PUT .../file`` takes it."""

    model_config = ConfigDict(extra="forbid")

    format: str = Field(default=FILE_FORMAT)
    version: int = Field(default=FILE_VERSION)
    definition: CalendarDefinition


class CalendarPreset(BaseModel):
    key: str
    name: str
    description: str
    definition: dict[str, Any]


CalendarOut.model_rebuild()
