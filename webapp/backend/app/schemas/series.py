"""Pydantic schemas for recurring session series (#98)."""

import enum
import uuid
from datetime import date, datetime, time

from pydantic import BaseModel, Field, model_validator

from app.models.session_series import SeriesCadence


class SeriesEditScope(str, enum.Enum):
    """Scope of a series edit.

    future_unmaterialized  — only change the series definition; already
                             materialized occurrences are left as-is and only
                             future materializations use the new rule.
    future_all             — also recompute future materialized occurrences that
                             are still unmodified (not individually rescheduled).
    """

    future_unmaterialized = "future_unmaterialized"
    future_all = "future_all"


class SeriesCreate(BaseModel):
    cadence: SeriesCadence
    weekday: int = Field(ge=0, le=6)  # 0=Monday .. 6=Sunday
    time_of_day: time
    start_date: date
    until_date: date | None = None
    count: int | None = Field(default=None, gt=0)
    default_duration_minutes: int = Field(gt=0)
    title_template: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def validate_end_condition(self) -> "SeriesCreate":
        if self.until_date is not None and self.count is not None:
            raise ValueError(
                "Specify at most one end condition: until_date or count "
                "(or neither for an open-ended series)"
            )
        if self.until_date is not None and self.until_date < self.start_date:
            raise ValueError("until_date must be on or after start_date")
        return self


class SeriesUpdate(BaseModel):
    """All fields optional. Unset fields leave the series definition unchanged."""

    cadence: SeriesCadence | None = None
    weekday: int | None = Field(default=None, ge=0, le=6)
    time_of_day: time | None = None
    start_date: date | None = None
    until_date: date | None = None
    count: int | None = Field(default=None, gt=0)
    default_duration_minutes: int | None = Field(default=None, gt=0)
    title_template: str | None = Field(default=None, max_length=200)
    scope: SeriesEditScope = SeriesEditScope.future_unmaterialized

    @model_validator(mode="after")
    def validate_end_condition(self) -> "SeriesUpdate":
        if self.until_date is not None and self.count is not None:
            raise ValueError("Specify at most one end condition: until_date or count")
        return self


class SeriesSessionItem(BaseModel):
    """One occurrence a series has produced (``IS-368``, #729).

    The router has always returned the *rule* and never its occurrences, so
    CAMP-4 — "managed from the Sessions list and from any session in it" — had
    no way to ask which sessions a series actually made.

    ``rescheduled`` is the fact a GM editing the rule needs and cannot work out
    from anything else here: this occurrence's time no longer matches the one
    the rule computes for its date, so somebody moved it by hand, and
    ``scope=future_all`` will deliberately leave it alone. Everything else that
    puts an occurrence out of the rule's reach — it is in the past, it was
    cancelled, it has been played — is readable from ``status`` and
    ``confirmed_time``.
    """

    id: uuid.UUID
    # "Session 15" (#760, D86). Taken when the occurrence was materialised.
    number: int | None = None
    title: str | None
    status: str
    confirmed_time: datetime | None
    end_time: datetime | None
    # The occurrence's calendar date in the campaign's zone — the series' own
    # idea of which occurrence this is. Null only for a row written before the
    # column existed, in which case ``rescheduled`` cannot be judged and is
    # reported false.
    series_occurrence_date: date | None
    rescheduled: bool = False


class SeriesResponse(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    cadence: SeriesCadence
    weekday: int
    time_of_day: time
    start_date: date
    until_date: date | None
    count: int | None
    default_duration_minutes: int
    title_template: str | None
    created_by: uuid.UUID | None
    active: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
