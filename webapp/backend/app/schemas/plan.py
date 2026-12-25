"""The plan page's contract — ``/api/me/plan…`` (#642 phase 1, HOME-7).

Every field here is something the drawing shows. Nothing is computed by the
client: the monthly total, the free-slot count, the hours an amount of credit
buys and the line under each campaign's usage are all the provider's answers,
because on a hosted instance they are facts about what has been charged and
not arithmetic the page may do for itself.

On a self-hosted instance the whole response is ``{"hosted": false}`` and
nothing else is sent — not empty slots and zero credits, which would be a plan
that happens to be empty rather than the absence of plans (D49).
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class ProviderInfo(BaseModel):
    """Who takes the money. Wayside Table never sees a card (IS-372)."""

    name: str
    #: Payment details and invoices, on the provider's own page (IS-374).
    portal_url: str


class SlotUseInfo(BaseModel):
    campaign_id: uuid.UUID
    name: str
    #: "You own it and run it" — in words, because "owner+gm" is not a sentence.
    role_line: str


class SlotsInfo(BaseModel):
    count: int
    price_monthly: float
    monthly_total: float
    next_payment_at: datetime | None = None
    in_use: list[SlotUseInfo] = Field(default_factory=list)
    free: int = 0


class CreditUseInfo(BaseModel):
    campaign_id: uuid.UUID
    name: str
    line: str
    credits: int


class CreditCostInfo(BaseModel):
    label: str
    credits: int


class CreditsInfo(BaseModel):
    balance: int
    price_per_block: float
    block_size: int
    #: How many credits an hour of recording, transcribed and summarised, costs
    #: — the number the page turns a balance into "about 3½ hours" with.
    per_hour: int
    used_this_month: list[CreditUseInfo] = Field(default_factory=list)
    costs: list[CreditCostInfo] = Field(default_factory=list)


class PaymentInfo(BaseModel):
    """A payment that failed, and when the grace period ends (IS-375)."""

    failed_at: datetime
    grace_until: datetime


class PlanResponse(BaseModel):
    """``GET /api/me/plan``.

    ``hosted: false`` is the whole answer on every instance that exists today
    — the endpoint is served with ``response_model_exclude_none``, so a key
    that does not apply is simply not there rather than present and null.

    ``return`` is the server's word on a payment just come back from the
    provider (IS-373): ``confirming`` while it has not been confirmed,
    ``added`` once it has, ``left`` when somebody came back without paying. The
    page also reads ``?return=`` off its own address, because that is what the
    provider's redirect carries; this field is what lets the server disagree,
    which it must be able to do — "you are back" is not "you have paid".
    """

    hosted: bool
    provider: ProviderInfo | None = None
    slots: SlotsInfo | None = None
    credits: CreditsInfo | None = None
    payment: PaymentInfo | None = None
    # `return` is a Python keyword, so the field is named for what it is and
    # carries the wire name as its alias. FastAPI serialises by alias.
    return_state: str | None = Field(default=None, alias="return")

    model_config = {"populate_by_name": True}


class SlotAdded(BaseModel):
    """``POST /api/me/plan/slots``.

    Two shapes, because there are two situations (IS-376). A first slot has
    nothing at the provider to charge, so it answers with a ``checkout_url``
    and the person goes there to pay. A later slot is charged to the details
    the provider already holds, so it answers ``ok`` and the new monthly total,
    which the page had already said in the dialog.
    """

    ok: bool = False
    checkout_url: str | None = None
    monthly_total: float | None = None


class SlotsRemoval(BaseModel):
    """``DELETE /api/me/plan/slots`` — which campaigns stay active (IS-194).

    The owner chooses; everything not kept goes read-only, and nothing is ever
    deleted. An empty list is legal: it means none of them, which is what
    dropping to no slots at all looks like.
    """

    keep: list[uuid.UUID] = Field(default_factory=list)


class SlotsRemoved(BaseModel):
    ok: bool = True
    monthly_total: float | None = None


class CreditsCheckout(BaseModel):
    """``POST /api/me/plan/credits/checkout`` — credits are bought in blocks."""

    credits: int


class CheckoutStarted(BaseModel):
    checkout_url: str
