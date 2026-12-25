"""What a person is entitled to, and whether anything is owed for it (#642).

Phase 1 of #642, and deliberately only phase 1: **the interface, and the
provider every real instance runs.** No table, no column, no Stripe, no
scheduled job — one seam, so that the UI HOME-7 draws and the checks the rest
of the app will eventually make ("has this owner a free slot?", "are there
credits left to record with?") have somewhere to ask, and so that the answer
on a self-hosted Wayside Table is a single honest ``None``.

The two questions
-----------------
``hosted()``            is there billing on this instance at all?
``plan_for(db, user)``  what does this person's plan look like, or ``None``?

``None`` is not "no plan"; it is **"the question does not apply here"**. A
self-hosted instance has no slots, no credits, no payment and nothing to show
— everything is unlimited because there is nobody to bill (D49) — and the
whole of HOME-7 is absent from the account menu as a result. Anything that
learns to enforce a limit later must read this the same way: a ``None`` plan
never blocks anything.

Why a provider object rather than four ``if hosted:`` branches
--------------------------------------------------------------
Because the hosted side is a *different system*: prices come from Admin →
Plans & entitlements (D71), slots and credits live at a payment provider, and
every state change is something Stripe confirms rather than something this
process decides. Keeping that behind one interface is what stops the payment
model leaking into campaign creation, recording and the bot — each of which
will one day ask "may I?" and must keep working, unchanged, on an instance
where the answer is always yes.

Prices are read from ``settings_service.get_plan_pricing`` and never typed
twice (D71). A provider that quotes a number the operator did not set is a bug.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings as app_settings
from app.models.user import User
from app.services import settings_service


class NotHostedError(Exception):
    """Raised when a billing action is asked of an instance that has no billing.

    The endpoints turn this into ``501 {"detail": "This instance is not a
    hosted one."}``: not a 404, because the route exists and is documented, and
    not a 403, because nobody is being refused — there is simply nothing there
    to do. A self-hoster who finds one of these by hand should be told what
    they have found.
    """

    detail = "This instance is not a hosted one."


# ── The shapes the page renders ───────────────────────────────────────────────


@dataclass
class SlotUse:
    """One campaign holding a slot."""

    campaign_id: str
    name: str
    #: "You own it and run it" — what this person is to the campaign, in words.
    role_line: str


@dataclass
class Slots:
    count: int
    price_monthly: float
    monthly_total: float
    next_payment_at: datetime | None
    in_use: list[SlotUse] = field(default_factory=list)
    #: ``count - len(in_use)``, carried rather than derived so the provider
    #: stays the one authority on what the person has paid for.
    free: int = 0


@dataclass
class CreditUse:
    """What one campaign spent this month, and on what."""

    campaign_id: str
    name: str
    #: "Session 13 recorded, 2 h 51 m · 171 · prep tools · 14" — one line, built
    #: by the provider, because how usage is broken down is its business.
    line: str
    credits: int


@dataclass
class CreditCost:
    label: str
    credits: int


@dataclass
class Credits:
    balance: int
    price_per_block: float
    block_size: int
    per_hour: int
    used_this_month: list[CreditUse] = field(default_factory=list)
    costs: list[CreditCost] = field(default_factory=list)


@dataclass
class Payment:
    """A payment that did not go through, and how long until it bites."""

    failed_at: datetime
    grace_until: datetime


@dataclass
class Provider:
    name: str
    #: Where payment details and invoices live. Always the provider's own page:
    #: Wayside Table never sees a card (IS-372, IS-374).
    portal_url: str


@dataclass
class Plan:
    """Everything HOME-7 draws, for one person."""

    provider: Provider
    slots: Slots
    credits: Credits
    payment: Payment | None = None
    #: "confirming" | "added" | "left", when a payment has just come back from
    #: the provider (IS-373). The provider's word, not the redirect's: the page
    #: waits for this rather than believing a query parameter.
    return_state: str | None = None


# ── The interface ─────────────────────────────────────────────────────────────


class EntitlementProvider(Protocol):
    """What an instance's billing, if it has any, has to be able to answer."""

    name: str

    def hosted(self) -> bool: ...

    async def plan_for(self, db: AsyncSession, user: User) -> Plan | None: ...

    async def add_slot(self, db: AsyncSession, user: User) -> dict: ...

    async def remove_slots(
        self, db: AsyncSession, user: User, keep: list[str]
    ) -> dict: ...

    async def buy_credits(self, db: AsyncSession, user: User, credits: int) -> dict: ...


class SelfHostedProvider:
    """No billing, no limits, nothing to show — the only provider that ships.

    Every answer here is "there is no such thing on this instance", and that is
    the correct answer rather than a stub: a self-hosted Wayside Table is not a
    hosted one with the payments turned off, it is a Wayside Table where slots
    and credits do not exist as concepts. The four methods are the whole of it.
    """

    name = "self_hosted"

    def hosted(self) -> bool:
        return False

    async def plan_for(self, db: AsyncSession, user: User) -> Plan | None:
        return None

    async def add_slot(self, db: AsyncSession, user: User) -> dict:
        raise NotHostedError()

    async def remove_slots(self, db: AsyncSession, user: User, keep: list[str]) -> dict:
        raise NotHostedError()

    async def buy_credits(self, db: AsyncSession, user: User, credits: int) -> dict:
        raise NotHostedError()


#: Name → provider. A hosted deployment registers its own here and names it in
#: ``QB_ENTITLEMENTS_PROVIDER``; a test swaps one in the same way.
PROVIDERS: dict[str, EntitlementProvider] = {"self_hosted": SelfHostedProvider()}


def provider() -> EntitlementProvider:
    """The provider this instance runs.

    An unknown name raises rather than falling back to the free one: a hosted
    instance that has lost its provider to a typo must not quietly start giving
    everything away, and this is read on the first request rather than at
    import, so the message names the configured value.
    """
    name = app_settings.entitlements_provider
    try:
        return PROVIDERS[name]
    except KeyError:
        raise RuntimeError(
            f"QB_ENTITLEMENTS_PROVIDER is {name!r}, which is not a known "
            f"entitlements provider. Known: {', '.join(sorted(PROVIDERS))}."
        )


# ── What the rest of the app asks ─────────────────────────────────────────────


def hosted() -> bool:
    """Whether this instance bills anybody for anything."""
    return provider().hosted()


async def plan_for(db: AsyncSession, user: User) -> Plan | None:
    """*user*'s plan, or ``None`` where plans do not exist.

    ``None`` means unlimited. Read it that way.
    """
    return await provider().plan_for(db, user)


async def pricing(db: AsyncSession) -> settings_service.PlanPricing:
    """The prices this instance quotes (D71). One source, read, never typed."""
    return await settings_service.get_plan_pricing(db)
