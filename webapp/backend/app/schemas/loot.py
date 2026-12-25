"""Pydantic schemas for the party loot ledger and XP / gold tracking (#112).

Lane 8 PR 3 (D198, IS-119 to IS-121) gives them to characters: a line's
holder is ``holder`` (``{kind: pool | character | npc | place,
character_id?, entry_id?}``), an award's or a movement's is ``character_id``.
The old ``holder_user_id`` and ``member_user_id`` are still accepted and still
returned, for one release, so the old ledger page keeps working; a request
that sends the new field wins.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.models.loot import XpAwardScope
from app.schemas.checks import INT_MAX, never_null


class HolderIn(BaseModel):
    """Who holds a line: the pool, a character, or an NPC's or a place's
    page (IS-120)."""

    kind: Literal["pool", "character", "npc", "place"]
    character_id: uuid.UUID | None = None
    entry_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _one(self) -> "HolderIn":
        if self.kind == "character" and (
            self.character_id is None or self.entry_id is not None
        ):
            raise ValueError("A character holds it: name the character.")
        if self.kind in ("npc", "place") and (
            self.entry_id is None or self.character_id is not None
        ):
            raise ValueError("An NPC or a place holds it: name its page.")
        if self.kind == "pool" and (
            self.character_id is not None or self.entry_id is not None
        ):
            raise ValueError("The pool names nobody.")
        return self


class HolderOut(BaseModel):
    kind: str
    character_id: uuid.UUID | None = None
    entry_id: uuid.UUID | None = None
    name: str | None = None
    """What to call them; None for a page this reader can't see."""


class PageRef(BaseModel):
    id: uuid.UUID
    title: str


# ── Loot ────────────────────────────────────────────────────────────────────


class LootCreate(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    qty: int = Field(default=1, ge=1, le=INT_MAX)
    est_value: str | None = Field(default=None, max_length=100)
    currency: str | None = Field(default=None, max_length=30)
    holder_user_id: uuid.UUID | None = None  # legacy; NULL = party pool
    holder: HolderIn | None = None
    party_id: uuid.UUID | None = None
    lore_entry_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=5000)
    session_id: uuid.UUID | None = None


class LootUpdate(BaseModel):
    """All fields optional; unset fields are left unchanged."""

    name: str | None = Field(default=None, min_length=1, max_length=300)
    qty: int | None = Field(default=None, ge=1, le=INT_MAX)
    est_value: str | None = Field(default=None, max_length=100)
    currency: str | None = Field(default=None, max_length=30)
    notes: str | None = Field(default=None, max_length=5000)
    session_id: uuid.UUID | None = None
    party_id: uuid.UUID | None = None
    lore_entry_id: uuid.UUID | None = None
    """IS-119: the item's page, once it is notable (null unlinks it)."""

    _given = never_null("name", "qty")


class LootTransfer(BaseModel):
    """Give a line to someone (CA-166). ``holder`` wins over the legacy
    ``holder_user_id`` (NULL = party pool)."""

    holder_user_id: uuid.UUID | None = None
    holder: HolderIn | None = None
    session_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=1000)


class CustodyIn(BaseModel):
    """Something that happened to an item (IS-121): a GM's record."""

    event: Literal["found", "given", "taken", "sold", "lost"]
    to: HolderIn | None = None
    session_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=1000)


class LootResponse(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    session_id: uuid.UUID | None
    name: str
    qty: int
    est_value: str | None
    currency: str | None
    holder_user_id: uuid.UUID | None
    notes: str | None
    created_by_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    # Lane 8 PR 3.
    holder: HolderOut | None = None
    party_id: uuid.UUID | None = None
    page: PageRef | None = None
    deleted_at: datetime | None = None

    model_config = {"from_attributes": True}


# ── XP ──────────────────────────────────────────────────────────────────────


class XpCreate(BaseModel):
    amount: int = Field(ge=-INT_MAX, le=INT_MAX)
    scope: XpAwardScope
    member_user_id: uuid.UUID | None = None  # legacy
    character_id: uuid.UUID | None = None
    party_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=1000)
    session_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def validate_member(self) -> "XpCreate":
        named = self.member_user_id is not None or self.character_id is not None
        if self.scope == XpAwardScope.member and not named:
            raise ValueError(
                "character_id (or member_user_id) is required when scope is 'member'"
            )
        if self.scope == XpAwardScope.party and named:
            raise ValueError("member_user_id must be null when scope is 'party'")
        return self


class XpResponse(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    session_id: uuid.UUID | None
    amount: int
    scope: XpAwardScope
    member_user_id: uuid.UUID | None
    note: str | None
    created_by_id: uuid.UUID | None
    created_at: datetime
    character_id: uuid.UUID | None = None
    #: Sent in a list: the character's name, whoever plays it now or no longer.
    character_name: str | None = None
    party_id: uuid.UUID | None = None
    deleted_at: datetime | None = None

    model_config = {"from_attributes": True}


# ── Gold ────────────────────────────────────────────────────────────────────


class GoldCreate(BaseModel):
    amount: Decimal  # signed: positive = credit, negative = debit
    currency: str | None = Field(default=None, max_length=30)
    description: str | None = Field(default=None, max_length=1000)
    member_user_id: uuid.UUID | None = None  # legacy; NULL = party fund
    character_id: uuid.UUID | None = None
    party_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = None


class GoldResponse(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    session_id: uuid.UUID | None
    amount: Decimal
    currency: str | None
    description: str | None
    member_user_id: uuid.UUID | None
    created_by_id: uuid.UUID | None
    created_at: datetime
    character_id: uuid.UUID | None = None
    #: Sent in a list: the character's name, whoever plays it now or no longer.
    character_name: str | None = None
    party_id: uuid.UUID | None = None
    deleted_at: datetime | None = None

    model_config = {"from_attributes": True}


# ── Totals ──────────────────────────────────────────────────────────────────


class XpTotals(BaseModel):
    # Sum of scope=party awards (applies to the whole party, split is a table
    # convention left to the GM — reported as a single pool).
    party_xp: int
    # Sum of scope=member awards, keyed by member user id (legacy).
    per_member: dict[uuid.UUID, int]
    # Lane 8 PR 3 (D198, CA-171): keyed by character id.
    per_character: dict[uuid.UUID, int] = {}


class LootHolderTotal(BaseModel):
    count: int  # number of distinct (non-deleted) loot rows
    qty: int  # summed quantity across those rows


class LootTotals(BaseModel):
    party_pool: LootHolderTotal
    per_holder: dict[uuid.UUID, LootHolderTotal]
    per_character: dict[uuid.UUID, LootHolderTotal] = {}


class GoldTotals(BaseModel):
    total: Decimal  # sum of every entry, party fund + member-attributed
    party_fund: Decimal  # sum of entries with member_user_id NULL
    per_member: dict[uuid.UUID, Decimal]
    per_character: dict[uuid.UUID, Decimal] = {}


class LedgerTotals(BaseModel):
    xp: XpTotals
    loot: LootTotals
    gold: GoldTotals


class CustodyOut(BaseModel):
    id: uuid.UUID
    loot_entry_id: uuid.UUID | None
    lore_entry_id: uuid.UUID | None
    event: str
    from_holder: HolderOut | None
    to_holder: HolderOut | None
    session_id: uuid.UUID | None
    note: str | None
    created_at: datetime
