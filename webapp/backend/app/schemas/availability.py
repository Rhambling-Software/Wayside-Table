"""Pydantic schemas for standing availability, absences, and the availability grid."""

import uuid
from datetime import date, datetime, time

from pydantic import BaseModel, Field, model_validator


# ── Weekly availability ─────────────────────────────────────────────────────────


class WeeklyAvailabilityWindow(BaseModel):
    """A single recurring weekly window in the user's own timezone.

    ``weekday`` is 0=Monday .. 6=Sunday (``datetime.weekday()`` semantics). An
    end before the start is on the next day: 20:00 to 01:00 (#1643).
    """

    weekday: int = Field(ge=0, le=6)
    start_time: time
    end_time: time

    @model_validator(mode="after")
    def _validate_range(self) -> "WeeklyAvailabilityWindow":
        if self.end_time == self.start_time:
            raise ValueError("The start and end times are the same.")
        return self


class WeeklyAvailabilityUpdate(BaseModel):
    """PUT body — the caller's full weekly availability set (replace semantics)."""

    windows: list[WeeklyAvailabilityWindow] = Field(
        default_factory=list, max_length=100
    )


class WeeklyAvailabilityResponse(BaseModel):
    windows: list[WeeklyAvailabilityWindow]


# ── Absences ────────────────────────────────────────────────────────────────────


class AbsenceCreate(BaseModel):
    start_date: date
    end_date: date
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _validate_range(self) -> "AbsenceCreate":
        if self.end_date < self.start_date:
            raise ValueError("The last day can't be before the first day.")
        return self


class AbsenceResponse(BaseModel):
    id: uuid.UUID
    start_date: date
    end_date: date
    note: str | None = None

    model_config = {"from_attributes": True}


# ── Availability grid ───────────────────────────────────────────────────────────


class MemberAvailability(BaseModel):
    """A member's verdicts, aligned positionally with the requested times."""

    user_id: uuid.UUID
    display_name: str
    verdicts: list[str]


class AvailabilityGridResponse(BaseModel):
    times: list[datetime]
    members: list[MemberAvailability]
