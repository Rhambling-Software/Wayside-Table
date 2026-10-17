"""The in-world calendar's definition format (#126, design C2 and C4).

A calendar *definition* is a JSON document. This module validates it; the
arithmetic over it lives in ``app/services/world_calendar.py`` (and, identically,
``webapp/frontend/src/calendar/engine.js``), which work on the plain dict form.

Shape::

    {
      "name": "Calendar of Harptos",
      "months": [                       # ordered; a date's ``m`` indexes this list
        {"id": "hammer", "name": "Hammer", "days": 30},                          # a month
        {"id": "midwinter", "name": "Midwinter", "days": 1, "kind": "festival",
         "outside_week": true},    # a day outside any month
        {"id": "leap", "name": "Leap Day", "days": 1, "kind": "leap",  # present only in some years
         "rules": [{"every": 4, "offset": 0, "skip": false}],
         "reads_as": {"month_index": 1, "day": 29}}              # optional, see below
      ],
      "week":  {"length": 7, "names": ["Mon", ...] | null, "offset": 0},
      "moons": [{"name": "Moon", "cycle_days": 29.53,
                 "full_on": {"y": 1, "m": 0, "d": 5, "precision": "day", "about": false}}],
      "era":   {"label": "DR", "before_label": "before DR"},
      "format": {"order": "dmy"}        # or "mdy"
    }

Conventions the arithmetic relies on:

* **Years.** Year 1 is the first year of the era and the year before it is year
  -1 ("1 before"); there is no year 0. Day zero of the sort number is the first
  day of year 1; earlier days are negative.
* **Leap rules** apply in order, like Gregorian: start with "absent"; each rule
  whose ``every`` divides ``year - offset`` sets the entry present, or absent
  when ``skip`` is true. Gregorian is ``+every 4, skip every 100, +every 400``.
  Rules are evaluated on the *astronomical* year (year 1 -> 1, year -1 -> 0,
  year -2 -> -1) so that the proleptic Gregorian calendar comes out right.
* **reads_as** (leap entries only) makes the entry read as a day of a month:
  Gregorian's Feb 29 is a leap entry placed after February with
  ``reads_as: {month_index: 1, day: 29}``, so it prints "29 February".
* **ids.** Every entry has a short ``id``, unique in the definition, made by the
  editor and never shown. Stored dates keep ``m`` as an index; the id is how a
  change to the calendar finds the same entry at its new position.
* **outside_week** (festival and leap entries, default false): the day has no
  weekday and the week count skips it. Otherwise every day counts in the week.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_YEAR = 100_000
MAX_ENTRIES = 100
MAX_MOONS = 10
MAX_WEEK = 30
#: Cap on the period of a leap entry's rules (the lcm of its ``every`` values).
MAX_LEAP_PERIOD = 10_000


class WorldDate(BaseModel):
    """A stored in-world date: what the GM picked, not a day count (C4)."""

    model_config = ConfigDict(extra="forbid")

    y: int
    m: int = Field(default=0, ge=0)
    d: int = Field(default=1, ge=1)
    precision: Literal["day", "month", "year"] = "day"
    about: bool = False

    @field_validator("y")
    @classmethod
    def _year(cls, v: int) -> int:
        if v == 0:
            raise ValueError("there is no year 0: the year before 1 is -1")
        if abs(v) > MAX_YEAR:
            raise ValueError(f"year must be between -{MAX_YEAR} and {MAX_YEAR}")
        return v


class LeapRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    every: int = Field(ge=1, le=MAX_LEAP_PERIOD)
    offset: int = 0
    skip: bool = False


class ReadsAs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    month_index: int = Field(ge=0)
    day: int = Field(ge=1)


class Entry(BaseModel):
    """One slot in the year: a month, a festival day or a leap day."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=24, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=60)
    days: int = Field(ge=1, le=1000)
    outside_week: bool = False
    kind: Literal["month", "festival", "leap"] = "month"
    rules: list[LeapRule] | None = None
    reads_as: ReadsAs | None = None

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("a name cannot be blank")
        return v

    @model_validator(mode="after")
    def _kind_rules(self) -> Entry:
        if self.outside_week and self.kind == "month":
            raise ValueError(
                f"'{self.name}' is a month; only a festival or leap day can be outside the week"
            )
        if self.kind in ("festival", "leap") and self.days != 1:
            raise ValueError(f"{self.kind} day '{self.name}' must be exactly 1 day")
        if self.kind == "leap":
            if not self.rules:
                raise ValueError(f"leap day '{self.name}' needs at least one rule")
            period = 1
            for r in self.rules:
                period = period * r.every // math.gcd(period, r.every)
            if period > MAX_LEAP_PERIOD:
                raise ValueError(
                    f"the rules of leap day '{self.name}' repeat only every {period} years; "
                    f"the limit is {MAX_LEAP_PERIOD}"
                )
        else:
            if self.rules:
                raise ValueError(
                    f"'{self.name}' is not a leap day, so it cannot have rules"
                )
            if self.reads_as is not None:
                raise ValueError(f"only a leap day can have reads_as ('{self.name}')")
        return self


class Week(BaseModel):
    model_config = ConfigDict(extra="forbid")

    length: int = Field(default=7, ge=1, le=MAX_WEEK)
    names: list[str] | None = None
    #: Weekday index of day zero (the first day of year 1).
    offset: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _check(self) -> Week:
        if self.names is not None:
            if len(self.names) != self.length:
                raise ValueError(
                    f"the week has {self.length} days but {len(self.names)} day names"
                )
            if any(not n.strip() or len(n) > 40 for n in self.names):
                raise ValueError("week day names must be 1 to 40 characters")
        if self.offset >= self.length:
            raise ValueError(
                f"week offset must be less than the week length ({self.length})"
            )
        return self


class Moon(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=60)
    cycle_days: float = Field(gt=0, le=100_000)
    full_on: WorldDate

    @field_validator("cycle_days")
    @classmethod
    def _finite(cls, v: float) -> float:
        if not math.isfinite(v):
            raise ValueError("cycle_days must be a finite number")
        return v

    @field_validator("full_on")
    @classmethod
    def _day(cls, v: WorldDate) -> WorldDate:
        if v.precision != "day":
            raise ValueError("a moon's full_on must be an exact day")
        return v


class Era(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(default="", max_length=30)
    before_label: str = Field(default="", max_length=30)


class DateFormat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order: Literal["dmy", "mdy"] = "dmy"


class CalendarDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="", max_length=100)
    months: list[Entry] = Field(min_length=1, max_length=MAX_ENTRIES)
    week: Week = Field(default_factory=Week)
    moons: list[Moon] = Field(default_factory=list, max_length=MAX_MOONS)
    era: Era = Field(default_factory=Era)
    format: DateFormat = Field(default_factory=DateFormat)

    @model_validator(mode="after")
    def _check(self) -> CalendarDefinition:
        ids: set[str] = set()
        for e in self.months:
            if e.id in ids:
                raise ValueError(
                    f"two entries have the id '{e.id}'; ids must be unique"
                )
            ids.add(e.id)
        seen: set[str] = set()
        for e in self.months:
            key = e.name.casefold()
            if key in seen:
                raise ValueError(
                    f"two entries are named '{e.name}'; names must be unique"
                )
            seen.add(key)
        if not any(e.kind != "leap" for e in self.months):
            raise ValueError(
                "a year needs at least one month or festival day that is always present"
            )
        for i, e in enumerate(self.months):
            if e.reads_as is not None:
                ra = e.reads_as
                if ra.month_index >= len(self.months):
                    raise ValueError(
                        f"'{e.name}' reads_as month_index {ra.month_index} is out of range"
                    )
                if self.months[ra.month_index].kind != "month":
                    raise ValueError(
                        f"'{e.name}' reads_as must point at a month, not a festival or leap day"
                    )
        # Moons are anchored on a real date of this calendar.
        from app.services import world_calendar as engine

        d = self.model_dump()
        for moon in self.moons:
            try:
                engine.validate_date(d, moon.full_on.model_dump())
            except engine.CalendarError as exc:
                raise ValueError(f"moon '{moon.name}' full_on: {exc}") from exc
        return self
