"""Plan & billing — ``/api/me/plan…`` (#642 phase 1, HOME-7, D49).

Mounted on ``/api`` beside ``/api/me/…``: this is the signed-in person's own
plan, the same family as their notification settings and their calendar feed.

**Every instance that exists today answers ``{"hosted": false}``**, and that is
the point of the endpoint rather than a caveat on it. The frame asks once and
shows or hides the whole of HOME-7 — the account menu's row, the Contents entry
and the page — on the answer, so a self-hoster is never shown a price, a slot
or a credit anywhere in the product (D49). The three actions answer ``501``
there, with a sentence saying why.

Wayside Table never sees a card. Paying happens on the provider's own page: the
two actions that cost money hand back a ``checkout_url`` to navigate to, and
payment details and invoices are a link into the provider's portal (IS-372,
IS-374). There is no card field anywhere in this codebase and there should
never be one — it is what keeps card data out of the project's PCI scope.
"""

import dataclasses

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.database import get_db
from app.limiter import limiter
from app.models.user import User
from app.schemas.plan import (
    CheckoutStarted,
    CreditsCheckout,
    PlanResponse,
    SlotAdded,
    SlotsRemoval,
    SlotsRemoved,
)
from app.services import entitlement_service

router = APIRouter()

#: The blocks credits are sold in, as multiples of the configured block size
#: (D71: the size and the price are the operator's, so the amounts follow them
#: rather than being three more numbers to keep in step). With the provisional
#: 60-credit block that is 300, 600 and 1,200 — the three the dialog offers.
CREDIT_BLOCK_MULTIPLES: tuple[int, ...] = (5, 10, 20)


def _not_hosted() -> HTTPException:
    """``501``: the route exists, nobody is refused, there is nothing to do."""
    return HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=entitlement_service.NotHostedError.detail,
    )


@router.get(
    "/me/plan",
    response_model=PlanResponse,
    response_model_exclude_none=True,
)
async def get_my_plan(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> PlanResponse:
    """This person's plan, or the fact that plans do not exist here.

    ``response_model_exclude_none`` so the self-hosted answer is exactly
    ``{"hosted": false}``: a body full of nulls reads as a plan that happens to
    be empty, and the difference between "no slots" and "no such thing as
    slots" is the whole of D49.
    """
    plan = await entitlement_service.plan_for(db, current_user)
    if plan is None:
        return PlanResponse(hosted=False)
    # ``asdict`` rather than field-by-field: the provider answers in the
    # service's dataclasses and the wire shape is these schemas, so one
    # recursive conversion keeps the two from drifting a field at a time.
    return PlanResponse(hosted=True, **dataclasses.asdict(plan))


@router.post("/me/plan/slots", response_model=SlotAdded)
@limiter.limit("20/minute")
async def add_plan_slot(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SlotAdded:
    """Add one campaign slot (IS-376).

    A first slot has nothing at the provider to charge and answers with a
    ``checkout_url``; a later one is charged to the details already held and
    answers ``ok`` with the new monthly total. Which of the two it is, is the
    provider's to know — the page asked the right question in either case.
    """
    try:
        return SlotAdded(
            **await entitlement_service.provider().add_slot(db, current_user)
        )
    except entitlement_service.NotHostedError:
        raise _not_hosted()


@router.delete("/me/plan/slots", response_model=SlotsRemoved)
@limiter.limit("20/minute")
async def remove_plan_slots(
    request: Request,
    data: SlotsRemoval,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SlotsRemoved:
    """Drop a slot, saying which campaigns stay active (IS-194).

    What is not kept becomes read-only. Nothing is deleted, everyone can still
    read it, export still works, and adding the slot back picks up where it
    was — which is why this asks rather than refuses.
    """
    keep = [str(campaign_id) for campaign_id in data.keep]
    try:
        return SlotsRemoved(
            **await entitlement_service.provider().remove_slots(db, current_user, keep)
        )
    except entitlement_service.NotHostedError:
        raise _not_hosted()


@router.post("/me/plan/credits/checkout", response_model=CheckoutStarted)
@limiter.limit("20/minute")
async def buy_credits(
    request: Request,
    data: CreditsCheckout,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CheckoutStarted:
    """Start a credit purchase at the provider (IS-364).

    Answers a URL to navigate to, never a charge: the money is taken on the
    provider's page and the credits appear once it confirms (IS-373).
    """
    pricing = await entitlement_service.pricing(db)
    offered = {pricing.credit_block_size * n for n in CREDIT_BLOCK_MULTIPLES}
    if data.credits not in offered:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Credits are sold in blocks of "
                + ", ".join(f"{amount:,}" for amount in sorted(offered))
                + "."
            ),
        )
    try:
        return CheckoutStarted(
            **await entitlement_service.provider().buy_credits(
                db, current_user, data.credits
            )
        )
    except entitlement_service.NotHostedError:
        raise _not_hosted()
