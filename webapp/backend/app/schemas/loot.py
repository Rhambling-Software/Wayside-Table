"""Pydantic schemas for the party loot ledger and XP / gold tracking (#112)."""

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field, model_validator

from app.models.loot import XpAwardScope


# ── Loot ────────────────────────────────────────────────────────────────────


class LootCreate(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    qty: int = Field(default=1, ge=1)
    est_value: str | None = Field(default=None, max_length=100)
    currency: str | None = Field(default=None, max_length=30)
    holder_user_id: uuid.UUID | None = None  # NULL = party pool
    notes: str | None = Field(default=None, max_length=5000)
    session_id: uuid.UUID | None = None


class LootUpdate(BaseModel):
    """All fields optional; unset fields are left unchanged."""

    name: str | None = Field(default=None, min_length=1, max_length=300)
    qty: int | None = Field(default=None, ge=1)
    est_value: str | None = Field(default=None, max_length=100)
    currency: str | None = Field(default=None, max_length=30)
    notes: str | None = Field(default=None, max_length=5000)
    session_id: uuid.UUID | None = None


class LootTransfer(BaseModel):
    """Set the holder of a loot entry. ``holder_user_id`` NULL = party pool."""

    holder_user_id: uuid.UUID | None = None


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

    model_config = {"from_attributes": True}


# ── XP ──────────────────────────────────────────────────────────────────────


class XpCreate(BaseModel):
    amount: int
    scope: XpAwardScope
    member_user_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=1000)
    session_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def validate_member(self) -> "XpCreate":
        if self.scope == XpAwardScope.member and self.member_user_id is None:
            raise ValueError("member_user_id is required when scope is 'member'")
        if self.scope == XpAwardScope.party and self.member_user_id is not None:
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

    model_config = {"from_attributes": True}


# ── Gold ────────────────────────────────────────────────────────────────────


class GoldCreate(BaseModel):
    amount: Decimal  # signed: positive = credit, negative = debit
    currency: str | None = Field(default=None, max_length=30)
    description: str | None = Field(default=None, max_length=1000)
    member_user_id: uuid.UUID | None = None  # NULL = party fund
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

    model_config = {"from_attributes": True}


# ── Totals ──────────────────────────────────────────────────────────────────


class XpTotals(BaseModel):
    # Sum of scope=party awards (applies to the whole party, split is a table
    # convention left to the GM — reported as a single pool).
    party_xp: int
    # Sum of scope=member awards, keyed by member user id.
    per_member: dict[uuid.UUID, int]


class LootHolderTotal(BaseModel):
    count: int  # number of distinct (non-deleted) loot rows
    qty: int  # summed quantity across those rows


class LootTotals(BaseModel):
    party_pool: LootHolderTotal
    per_holder: dict[uuid.UUID, LootHolderTotal]


class GoldTotals(BaseModel):
    total: Decimal  # sum of every entry, party fund + member-attributed
    party_fund: Decimal  # sum of entries with member_user_id NULL
    per_member: dict[uuid.UUID, Decimal]


class LedgerTotals(BaseModel):
    xp: XpTotals
    loot: LootTotals
    gold: GoldTotals
