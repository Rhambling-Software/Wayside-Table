"""Plan & billing, phase 1 (#642, HOME-7, D49, D71).

Two halves, and the first is the one every instance that exists today runs:
**there is no billing**, ``GET /api/me/plan`` answers ``{"hosted": false}`` and
nothing else, and the three actions answer 501. That is not a stub being
tested for tidiness — it is the contract the frame reads to decide whether the
whole of HOME-7 exists at all, so it has to be exactly that shape.

The second half is the contract the page renders, exercised against a fake
hosted provider that lives here and nowhere else. No real instance is hosted,
so this is the only place the hosted answer can be seen; what is asserted is
the *shape*, because the shape is what the page is written against. What a real
provider puts in those fields is its own business, and Stripe's.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings as app_settings
from app.services import entitlement_service, settings_service

PLAN = "/api/me/plan"
NOT_HOSTED = "This instance is not a hosted one."


# ── A fake hosted provider ────────────────────────────────────────────────────


class FakeHostedProvider:
    """A hosted instance, invented, so the contract can be looked at.

    Every figure is a stand-in for something a payment provider would answer.
    The prices are read from ``settings_service``, not typed, because that is
    the one behaviour of a real provider this fake must share (D71).
    """

    name = "fake_hosted"

    def __init__(self):
        self.added: list[str] = []
        self.removed: list[list[str]] = []
        self.bought: list[int] = []
        self.first_slot = False

    def hosted(self) -> bool:
        return True

    async def plan_for(self, db, user):
        pricing = await settings_service.get_plan_pricing(db)
        campaign_id = str(uuid.uuid4())
        return entitlement_service.Plan(
            provider=entitlement_service.Provider(
                name="Stripe", portal_url="https://billing.example/portal/abc"
            ),
            slots=entitlement_service.Slots(
                count=2,
                price_monthly=pricing.slot_price_monthly,
                monthly_total=pricing.slot_price_monthly * 2,
                next_payment_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
                in_use=[
                    entitlement_service.SlotUse(
                        campaign_id=campaign_id,
                        name="The Amberwake Accord",
                        role_line="You own it and run it",
                    )
                ],
                free=1,
            ),
            credits=entitlement_service.Credits(
                balance=212,
                price_per_block=pricing.credit_block_price,
                block_size=pricing.credit_block_size,
                per_hour=pricing.credits_per_hour,
                used_this_month=[
                    entitlement_service.CreditUse(
                        campaign_id=campaign_id,
                        name="The Amberwake Accord",
                        line="Session 13 recorded, 2 h 51 m · 171",
                        credits=194,
                    )
                ],
                costs=[
                    entitlement_service.CreditCost(
                        label="An hour of recording, transcribed and summarised",
                        credits=pricing.credits_per_hour,
                    )
                ],
            ),
            payment=None,
            return_state=None,
        )

    async def add_slot(self, db, user):
        self.added.append(str(user.id))
        pricing = await settings_service.get_plan_pricing(db)
        if self.first_slot:
            return {"checkout_url": "https://checkout.example/slot"}
        return {"ok": True, "monthly_total": pricing.slot_price_monthly * 3}

    async def remove_slots(self, db, user, keep):
        self.removed.append(keep)
        pricing = await settings_service.get_plan_pricing(db)
        return {"ok": True, "monthly_total": pricing.slot_price_monthly}

    async def buy_credits(self, db, user, credits):
        self.bought.append(credits)
        return {"checkout_url": f"https://checkout.example/credits/{credits}"}


@pytest.fixture
def hosted(monkeypatch) -> FakeHostedProvider:
    """Swap the instance's provider for the fake one, for one test."""
    fake = FakeHostedProvider()
    monkeypatch.setitem(entitlement_service.PROVIDERS, "fake_hosted", fake)
    monkeypatch.setattr(app_settings, "entitlements_provider", "fake_hosted")
    return fake


# ── Self-hosted: the answer every real instance gives ─────────────────────────


async def test_a_self_hosted_instance_says_only_that_it_is_not_hosted(
    player_client: AsyncClient,
):
    """Exactly ``{"hosted": false}``.

    Not a body of nulls: "no slots" and "no such thing as slots" are different
    facts, and D49 is the second one. The frame hides the account-menu row, the
    Contents entry and the page on this answer, so anything extra here would be
    a price or a limit appearing on an instance that has neither.
    """
    response = await player_client.get(PLAN)
    assert response.status_code == 200
    assert response.json() == {"hosted": False}


async def test_the_plan_needs_a_signed_in_person(anon_client: AsyncClient):
    assert (await anon_client.get(PLAN)).status_code == 401


async def test_the_three_actions_are_501_on_a_self_hosted_instance(
    player_client: AsyncClient,
):
    """Not 404 — the route exists and is documented — and not 403, because
    nobody is being refused. There is simply nothing there to do."""
    add = await player_client.post(f"{PLAN}/slots")
    assert add.status_code == 501
    assert add.json()["detail"] == NOT_HOSTED

    remove = await player_client.request(
        "DELETE", f"{PLAN}/slots", json={"keep": [str(uuid.uuid4())]}
    )
    assert remove.status_code == 501
    assert remove.json()["detail"] == NOT_HOSTED

    buy = await player_client.post(f"{PLAN}/credits/checkout", json={"credits": 600})
    assert buy.status_code == 501
    assert buy.json()["detail"] == NOT_HOSTED


async def test_the_service_says_unlimited_rather_than_empty(
    db: AsyncSession, player_user
):
    """``plan_for`` is ``None`` here, and ``None`` means unlimited.

    Anything that learns to enforce a limit later reads this the same way: a
    ``None`` plan never blocks anything.
    """
    assert entitlement_service.hosted() is False
    assert await entitlement_service.plan_for(db, player_user) is None


def test_an_unknown_provider_is_an_error_not_a_free_instance(monkeypatch):
    """A hosted instance that loses its provider to a typo must not quietly
    start giving everything away."""
    monkeypatch.setattr(app_settings, "entitlements_provider", "stripo")
    with pytest.raises(RuntimeError) as caught:
        entitlement_service.provider()
    assert "stripo" in str(caught.value)


# ── The prices are the operator's, read once (D71) ────────────────────────────


async def test_the_prices_default_to_d49s_provisional_ones(db: AsyncSession):
    pricing = await settings_service.get_plan_pricing(db)
    assert pricing.slot_price_monthly == 4.0
    assert pricing.credit_block_price == 1.0
    assert pricing.credit_block_size == 60
    assert pricing.credits_per_hour == 60


async def test_a_price_the_operator_set_is_the_one_that_is_read(db: AsyncSession):
    await settings_service.set_setting(
        db, settings_service.KEY_PLAN_PRICING, {"slot_price_monthly": 6.5}
    )
    pricing = await settings_service.get_plan_pricing(db)
    assert pricing.slot_price_monthly == 6.5
    # Field by field: setting one price does not silently lose the rest.
    assert pricing.credit_block_size == 60


async def test_a_broken_price_row_falls_back_rather_than_charging_nothing(
    db: AsyncSession,
):
    await settings_service.set_setting(
        db,
        settings_service.KEY_PLAN_PRICING,
        {"slot_price_monthly": 0, "credit_block_size": "sixty"},
    )
    pricing = await settings_service.get_plan_pricing(db)
    assert pricing.slot_price_monthly == 4.0
    assert pricing.credit_block_size == 60


# ── Hosted: the shape the page is written against ─────────────────────────────


async def test_a_hosted_plan_carries_everything_the_page_draws(
    player_client: AsyncClient, hosted: FakeHostedProvider
):
    body = (await player_client.get(PLAN)).json()

    assert body["hosted"] is True
    assert body["provider"]["name"] == "Stripe"
    assert body["provider"]["portal_url"].startswith("https://")

    slots = body["slots"]
    assert slots["count"] == 2
    assert slots["price_monthly"] == 4.0
    assert slots["monthly_total"] == 8.0
    assert slots["free"] == 1
    assert slots["in_use"][0]["role_line"] == "You own it and run it"
    assert slots["next_payment_at"].startswith("2026-10-01")

    credits = body["credits"]
    assert credits["balance"] == 212
    assert credits["block_size"] == 60
    assert credits["price_per_block"] == 1.0
    assert credits["per_hour"] == 60
    assert credits["used_this_month"][0]["credits"] == 194
    assert credits["costs"][0]["credits"] == 60

    # Absent, not null: there is no failed payment and nobody has just come
    # back from paying.
    assert "payment" not in body
    assert "return" not in body


async def test_a_hosted_plan_quotes_the_operators_prices(
    db: AsyncSession, player_client: AsyncClient, hosted: FakeHostedProvider
):
    """D71: the numbers on the page are read from Admin, never typed twice."""
    await settings_service.set_setting(
        db,
        settings_service.KEY_PLAN_PRICING,
        {"slot_price_monthly": 5.0, "credits_per_hour": 90},
    )
    body = (await player_client.get(PLAN)).json()
    assert body["slots"]["price_monthly"] == 5.0
    assert body["slots"]["monthly_total"] == 10.0
    assert body["credits"]["per_hour"] == 90


async def test_a_first_slot_goes_to_the_providers_page(
    player_client: AsyncClient, hosted: FakeHostedProvider
):
    """IS-376. Nothing at the provider to charge yet, so this leaves."""
    hosted.first_slot = True
    body = (await player_client.post(f"{PLAN}/slots")).json()
    assert body["checkout_url"] == "https://checkout.example/slot"
    assert body.get("ok") is False


async def test_a_later_slot_only_asks(
    player_client: AsyncClient, hosted: FakeHostedProvider
):
    body = (await player_client.post(f"{PLAN}/slots")).json()
    assert body["ok"] is True
    assert body["monthly_total"] == 12.0
    assert body["checkout_url"] is None


async def test_removing_a_slot_says_which_campaigns_stay_active(
    player_client: AsyncClient, hosted: FakeHostedProvider
):
    """IS-194: the owner chooses; the rest goes read-only, never deleted."""
    keep = str(uuid.uuid4())
    response = await player_client.request(
        "DELETE", f"{PLAN}/slots", json={"keep": [keep]}
    )
    assert response.status_code == 200
    assert response.json()["monthly_total"] == 4.0
    assert hosted.removed == [[keep]]


async def test_buying_credits_answers_a_url_and_never_a_charge(
    player_client: AsyncClient, hosted: FakeHostedProvider
):
    """IS-364, IS-372: the money is taken on the provider's page, not here."""
    response = await player_client.post(
        f"{PLAN}/credits/checkout", json={"credits": 600}
    )
    assert response.status_code == 200
    assert response.json()["checkout_url"].endswith("/600")
    assert hosted.bought == [600]


async def test_credits_are_sold_in_blocks_and_nothing_else(
    player_client: AsyncClient, hosted: FakeHostedProvider
):
    response = await player_client.post(
        f"{PLAN}/credits/checkout", json={"credits": 47}
    )
    assert response.status_code == 400
    assert "blocks of 300, 600, 1,200" in response.json()["detail"]
    assert hosted.bought == []


async def test_the_blocks_follow_the_operators_block_size(
    db: AsyncSession, player_client: AsyncClient, hosted: FakeHostedProvider
):
    """The three amounts are multiples of the configured block, not three more
    numbers to keep in step with it (D71). A 100-credit block sells 500, 1,000
    and 2,000; 600 stops being one of them."""
    await settings_service.set_setting(
        db, settings_service.KEY_PLAN_PRICING, {"credit_block_size": 100}
    )
    assert (
        await player_client.post(f"{PLAN}/credits/checkout", json={"credits": 500})
    ).status_code == 200
    refused = await player_client.post(
        f"{PLAN}/credits/checkout", json={"credits": 600}
    )
    assert refused.status_code == 400
    assert "blocks of 500, 1,000, 2,000" in refused.json()["detail"]


async def test_a_payment_that_failed_and_a_payment_coming_back(
    player_client: AsyncClient, hosted: FakeHostedProvider, monkeypatch
):
    """IS-375 and IS-373, the two states that are the server's to know.

    ``return`` is the server's word rather than the redirect's: the page also
    reads ``?return=`` off its own address, and this is what lets the server
    disagree — "you are back" is not "you have paid".
    """
    failed_at = datetime.now(timezone.utc)
    original = hosted.plan_for

    async def with_payment(db, user):
        plan = await original(db, user)
        plan.payment = entitlement_service.Payment(
            failed_at=failed_at, grace_until=failed_at + timedelta(days=14)
        )
        plan.return_state = "confirming"
        return plan

    monkeypatch.setattr(hosted, "plan_for", with_payment)

    body = (await player_client.get(PLAN)).json()
    assert body["payment"]["failed_at"].startswith(failed_at.strftime("%Y-%m-%d"))
    assert body["payment"]["grace_until"] > body["payment"]["failed_at"]
    assert body["return"] == "confirming"


# ── Admin: plan pricing (A7, D144, IS-398) ─────────────────────────────────────
#
# What Admin → Plans & entitlements writes and the plan page reads (D71: never
# typed twice). The GET answers on every instance, since reading defaults back
# is not a request to price anything; the PUT is hosted only.


async def test_get_plan_pricing_reports_d49s_defaults_on_a_fresh_instance(
    admin_client: AsyncClient,
):
    resp = await admin_client.get("/api/admin/settings/plan-pricing")
    assert resp.status_code == 200
    assert resp.json() == {
        "slot_price_monthly": 4.0,
        "credit_block_price": 1.0,
        "credit_block_size": 60,
        "credits_per_hour": 60,
    }


async def test_put_plan_pricing_is_501_on_a_self_hosted_instance(
    admin_client: AsyncClient,
):
    resp = await admin_client.put(
        "/api/admin/settings/plan-pricing",
        json={
            "slot_price_monthly": 5.0,
            "credit_block_price": 1.5,
            "credit_block_size": 60,
            "credits_per_hour": 60,
        },
    )
    assert resp.status_code == 501
    assert resp.json() == {"detail": NOT_HOSTED}


async def test_put_plan_pricing_writes_all_four_fields_and_is_read_back(
    admin_client: AsyncClient, hosted: FakeHostedProvider, db: AsyncSession
):
    resp = await admin_client.put(
        "/api/admin/settings/plan-pricing",
        json={
            "slot_price_monthly": 6.0,
            "credit_block_price": 2.0,
            "credit_block_size": 100,
            "credits_per_hour": 80,
        },
    )
    assert resp.status_code == 200
    assert resp.json() == {
        "slot_price_monthly": 6.0,
        "credit_block_price": 2.0,
        "credit_block_size": 100,
        "credits_per_hour": 80,
    }

    pricing = await settings_service.get_plan_pricing(db)
    assert pricing.slot_price_monthly == 6.0
    assert pricing.credit_block_price == 2.0
    assert pricing.credit_block_size == 100
    assert pricing.credits_per_hour == 80

    read_back = await admin_client.get("/api/admin/settings/plan-pricing")
    assert read_back.json() == resp.json()


async def test_put_plan_pricing_is_audited(
    admin_client: AsyncClient, hosted: FakeHostedProvider, db: AsyncSession
):
    from sqlalchemy import select

    from app.models.audit_log import AuditLog

    resp = await admin_client.put(
        "/api/admin/settings/plan-pricing",
        json={
            "slot_price_monthly": 6.0,
            "credit_block_price": 2.0,
            "credit_block_size": 100,
            "credits_per_hour": 80,
        },
    )
    assert resp.status_code == 200

    row = (
        await db.execute(
            select(AuditLog).where(
                AuditLog.event == "admin.settings.plan_pricing.updated"
            )
        )
    ).scalar_one()
    assert row.context["slot_price_monthly"] == 6.0


async def test_plan_pricing_endpoints_are_admin_only(gm_client: AsyncClient):
    assert (await gm_client.get("/api/admin/settings/plan-pricing")).status_code == 403
    assert (
        await gm_client.put(
            "/api/admin/settings/plan-pricing",
            json={
                "slot_price_monthly": 1.0,
                "credit_block_price": 1.0,
                "credit_block_size": 1,
                "credits_per_hour": 1,
            },
        )
    ).status_code == 403


async def test_put_plan_pricing_refuses_a_price_of_zero(
    admin_client: AsyncClient, hosted: FakeHostedProvider
):
    resp = await admin_client.put(
        "/api/admin/settings/plan-pricing",
        json={
            "slot_price_monthly": 0,
            "credit_block_price": 2.0,
            "credit_block_size": 100,
            "credits_per_hour": 80,
        },
    )
    assert resp.status_code == 422
