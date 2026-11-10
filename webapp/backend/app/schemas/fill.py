"""Request bodies for Fill it in (#1328, docs/design/fill-it-in.md "HTTP")."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field, field_validator

#: At most this many new pages in one save, and facts on one page.
MAX_NEW_PAGES = 12
MAX_FACTS = 40
#: How many of the campaign's own pages a link fact's menu offers.
MAX_OFFERS = 8
_MAX_FILLED = 60


class FillContext(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class FillRollIn(BaseModel):
    entry_type: str = Field(max_length=50)
    #: A fact's label, or null for "Roll the rest".
    fact: str | None = Field(default=None, max_length=80)
    #: What the editor already has, by fact label.
    filled: dict[str, str] = Field(default_factory=dict)
    context: FillContext = Field(default_factory=FillContext)
    #: Labels the editor shows as known values (D320), never rolled over.
    known: list[str] = Field(default_factory=list, max_length=_MAX_FILLED)

    @field_validator("filled")
    @classmethod
    def _filled(cls, v: dict[str, str]) -> dict[str, str]:
        if len(v) > _MAX_FILLED:
            raise ValueError("Too many facts")
        for label, value in v.items():
            if len(label) > 80 or len(value) > 1000:
                raise ValueError("A fact is too long")
        return v


class FillCompanyIn(BaseModel):
    size: Literal["small", "medium", "large"] | None = None
    trade: str | None = Field(default=None, max_length=40)
    location_id: uuid.UUID | None = None


class FillFactIn(BaseModel):
    label: str = Field(max_length=80)
    value: str | None = Field(default=None, max_length=300)
    #: A fact that is another new page of this save.
    page_key: str | None = Field(default=None, max_length=20)
    #: A fact that is a page the campaign already has.
    related_entry_id: uuid.UUID | None = None
    visibility: str = Field(default="public", max_length=20)


class FillPageIn(BaseModel):
    #: The editor's page, if it already exists (only its facts are written).
    id: uuid.UUID | None = None
    #: A new page's key, named by the facts that point at it.
    key: str | None = Field(default=None, max_length=20)
    entry_type: str = Field(max_length=50)
    title: str = Field(max_length=200)
    body: str = Field(default="", max_length=100000)
    facts: list[FillFactIn] = Field(default_factory=list, max_length=MAX_FACTS)


class FillSaveIn(BaseModel):
    page: FillPageIn
    pages: list[FillPageIn] = Field(default_factory=list, max_length=MAX_NEW_PAGES)
