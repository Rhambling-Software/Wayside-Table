"""The server has an owner (D68, IS-397, lane 9 A).

Covers the guards (owner cannot be demoted, deleted, or delete themselves),
the offer flow, ``UserResponse.is_server_owner``, D56's write, About this
server, the campaign list's new fields and the hand-on notification, the
audit log's name filters and resolved names, and ``GET /admin/overview``.

One HTTP client per test (see conftest's own note on why): a flow needing a
second person's turn drives it through ``ownership_service`` directly on the
shared ``db`` session rather than opening a second client.
"""

import uuid

import pytest
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.notification import Notification
from app.models.server_ownership_offer import ServerOwnershipOffer
from app.models.user import User
from app.services import ownership_service


async def _make_admin(db: AsyncSession, *, name: str = "Second Admin") -> User:
    user = User(
        oidc_sub=f"admin-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
        email=f"{name.lower().replace(' ', '-')}@test.example",
        is_admin=True,
    )
    db.add(user)
    await db.flush()
    return user


# ── Guards ───────────────────────────────────────────────────────────────────


async def test_the_owner_cannot_be_demoted(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    admin_user.is_server_owner = True
    await _make_admin(db)  # a second administrator exists, and it still refuses
    await db.flush()

    resp = await admin_client.patch(
        f"/api/admin/users/{admin_user.id}/admin",
        params={"is_admin": False},
    )
    assert resp.status_code == 409
    assert "Hand the server on first" in resp.json()["detail"]
    await db.refresh(admin_user)
    assert admin_user.is_admin is True


async def test_the_owner_cannot_be_deleted(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    admin_user.is_server_owner = True
    other = await _make_admin(db)
    await db.flush()

    resp = await admin_client.delete(f"/api/admin/users/{other.id}")
    assert resp.status_code == 204  # a non-owner admin can still be deleted

    resp = await admin_client.delete(f"/api/admin/users/{admin_user.id}")
    assert resp.status_code == 409
    assert "Hand the server on first" in resp.json()["detail"]


async def test_the_owner_cannot_delete_their_own_account(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    admin_user.is_server_owner = True
    await _make_admin(db)  # not the last admin either
    await db.flush()

    resp = await admin_client.delete("/api/me")
    assert resp.status_code == 409
    assert "Hand the server on first" in resp.json()["detail"]


async def test_a_non_owner_admin_can_still_demote_themselves(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    """Not part of this fix: unaffected by D68 (see test_last_admin_guard)."""
    await _make_admin(db)
    resp = await admin_client.patch(
        f"/api/admin/users/{admin_user.id}/admin",
        params={"is_admin": False},
    )
    assert resp.status_code == 200


# ── UserResponse ─────────────────────────────────────────────────────────────


async def test_me_reports_server_ownership(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    resp = await admin_client.get("/api/me")
    assert resp.json()["is_server_owner"] is False

    admin_user.is_server_owner = True
    await db.flush()
    resp = await admin_client.get("/api/me")
    assert resp.json()["is_server_owner"] is True


# ── The offer flow ───────────────────────────────────────────────────────────


async def test_only_the_owner_may_offer_the_server(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    other = await _make_admin(db)
    await db.flush()

    resp = await admin_client.post(
        "/api/admin/server-owner/offers", json={"to_user_id": str(other.id)}
    )
    assert resp.status_code == 403


async def test_the_owner_offers_and_the_recipient_accepts(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    admin_user.is_server_owner = True
    recipient = await _make_admin(db)
    await db.flush()

    resp = await admin_client.post(
        "/api/admin/server-owner/offers", json={"to_user_id": str(recipient.id)}
    )
    assert resp.status_code == 201
    offer_id = resp.json()["id"]

    # A bell notification was written for the recipient.
    notified = await db.scalar(
        select(Notification).where(
            Notification.user_id == recipient.id,
            Notification.kind == "server_ownership_offer",
        )
    )
    assert notified is not None

    # A second offer is refused while one is open.
    resp = await admin_client.post(
        "/api/admin/server-owner/offers", json={"to_user_id": str(recipient.id)}
    )
    assert resp.status_code == 409

    # The recipient's turn, driven directly rather than a second client.
    offer = await ownership_service.accept_server_offer(db, recipient)
    assert str(offer.id) == offer_id
    await db.flush()

    await db.refresh(admin_user)
    await db.refresh(recipient)
    assert admin_user.is_server_owner is False
    assert recipient.is_server_owner is True

    # The old owner was told the outcome.
    told = await db.scalar(
        select(Notification).where(
            Notification.user_id == admin_user.id,
            Notification.kind == "ownership_answered",
            Notification.subject_type == "server_ownership_offer",
        )
    )
    assert told is not None


async def test_the_owner_can_withdraw_the_offer(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    admin_user.is_server_owner = True
    recipient = await _make_admin(db)
    offer = await ownership_service.create_server_offer(db, admin_user, recipient.id)
    await db.flush()

    resp = await admin_client.delete(f"/api/admin/server-owner/offers/{offer.id}")
    assert resp.status_code == 204

    resp = await admin_client.get("/api/admin/server-owner")
    assert resp.json()["open_offer"] is None


async def test_a_recipient_who_is_no_longer_admin_cannot_accept(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    admin_user.is_server_owner = True
    recipient = await _make_admin(db)
    await ownership_service.create_server_offer(db, admin_user, recipient.id)
    await db.flush()
    recipient.is_admin = False
    await db.flush()

    try:
        await ownership_service.accept_server_offer(db, recipient)
        raised = False
    except ownership_service.OwnershipError as exc:
        raised = True
        assert exc.status_code == 409
    assert raised


async def test_an_expired_offer_cannot_be_accepted(admin_user: User, db: AsyncSession):
    admin_user.is_server_owner = True
    recipient = await _make_admin(db)
    offer = ServerOwnershipOffer(
        from_user_id=admin_user.id,
        to_user_id=recipient.id,
        created_at=datetime.now(timezone.utc) - timedelta(days=8),
        expires_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    db.add(offer)
    await db.flush()

    try:
        await ownership_service.accept_server_offer(db, recipient)
        raised = False
    except ownership_service.OfferExpired:
        raised = True
    assert raised
    await db.refresh(offer)
    assert offer.outcome == "expired"


async def test_a_stale_server_offer_reads_as_gone_and_the_task_resolves_it(
    admin_user: User, db: AsyncSession
):
    """#1178: reads do not resolve a stale offer; expire_due_offers does."""
    admin_user.is_server_owner = True
    recipient = await _make_admin(db)
    offer = ServerOwnershipOffer(
        from_user_id=admin_user.id,
        to_user_id=recipient.id,
        created_at=datetime.now(timezone.utc) - timedelta(days=8),
        expires_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    db.add(offer)
    await db.flush()

    assert await ownership_service.get_open_server_offer(db, expire=False) is None
    await db.refresh(offer)
    assert offer.resolved_at is None

    assert await ownership_service.expire_due_offers(db) == 1
    await db.refresh(offer)
    assert offer.outcome == "expired"


# ── D56: who a GM can find by name ──────────────────────────────────────────


async def test_member_search_scope_read_defaults_to_anyone(admin_client: AsyncClient):
    """The getter has existed since #855; this is its first admin-facing read
    (lane 9 page 4a, D56's radio cards need it to pre-select the saved one)."""
    resp = await admin_client.get("/api/admin/settings/member-search-scope")
    assert resp.status_code == 200
    assert resp.json() == {"scope": "anyone"}


async def test_member_search_scope_read_reflects_a_write(admin_client: AsyncClient):
    await admin_client.put(
        "/api/admin/settings/member-search-scope", json={"scope": "played_with"}
    )
    resp = await admin_client.get("/api/admin/settings/member-search-scope")
    assert resp.status_code == 200
    assert resp.json() == {"scope": "played_with"}


async def test_member_search_scope_write(admin_client: AsyncClient, db: AsyncSession):
    resp = await admin_client.put(
        "/api/admin/settings/member-search-scope", json={"scope": "played_with"}
    )
    assert resp.status_code == 200
    assert resp.json()["scope"] == "played_with"

    from app.services import settings_service

    assert await settings_service.get_member_search_scope(db) == "played_with"


async def test_member_search_scope_rejects_unknown_values(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/settings/member-search-scope", json={"scope": "everyone!!"}
    )
    assert resp.status_code == 400


# ── About this server ────────────────────────────────────────────────────────


async def test_about_this_server_round_trip(admin_client: AsyncClient):
    resp = await admin_client.get("/api/admin/settings/about")
    assert resp.status_code == 200
    assert resp.json()["server_name"] == ""

    resp = await admin_client.put(
        "/api/admin/settings/about",
        json={
            "server_name": "Amberwake",
            "operator_name": "Dana",
            "contact": "dana@example.com",
            "blurb": "For a few groups of friends.",
            "privacy_words": "We keep recordings until you approve the summary.",
            "show_numbers": False,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["contact_email"] == "dana@example.com"
    assert body["contact_url"] == ""
    assert body["show_numbers"] is False

    # A link goes into contact_url instead.
    resp = await admin_client.put(
        "/api/admin/settings/about",
        json={"contact": "https://example.com/contact"},
    )
    assert resp.json()["contact_email"] == ""
    assert resp.json()["contact_url"] == "https://example.com/contact"


@pytest.mark.parametrize("field", ["terms_url", "privacy_url"])
async def test_about_takes_only_the_address_of_a_page(
    admin_client: AsyncClient, field: str
):
    """Every visitor is sent there, so never a script or half an address (#1871)."""
    url = "/api/admin/settings/about"
    for bad in (
        "javascript:alert(1)",
        "example.com/terms",
        "/terms",
        "https://",
        "https://[",
        "https://example.com/a b",
    ):
        resp = await admin_client.put(url, json={field: bad})
        assert resp.status_code == 400, bad
        assert "must start with https://" in resp.json()["detail"]
    good = await admin_client.put(url, json={field: " https://example.com/terms "})
    assert good.json()[field] == "https://example.com/terms"
    assert (await admin_client.put(url, json={})).json()[field] == ""


# ── Campaigns: the list's new fields, members, and the hand-on notice ───────


async def test_campaign_list_reports_owner_last_seen_and_own_ai(
    admin_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    owner = await db.get(User, campaign.owner_id)
    owner.last_login_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    await db.flush()

    resp = await admin_client.get("/api/admin/campaigns")
    assert resp.status_code == 200
    row = next(c for c in resp.json() if c["id"] == str(campaign.id))
    assert row["owner_last_seen_at"] is not None
    assert row["uses_own_ai"] is False
    assert row["delivery_failing_since"] is None


async def test_campaign_list_uses_own_ai_when_a_row_has_an_endpoint(
    admin_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    from app.models.campaign_ai_settings import CampaignAiSettings

    db.add(
        CampaignAiSettings(
            campaign_id=campaign.id, llm_endpoint_url="https://llm.example.com"
        )
    )
    await db.flush()

    resp = await admin_client.get("/api/admin/campaigns")
    row = next(c for c in resp.json() if c["id"] == str(campaign.id))
    assert row["uses_own_ai"] is True


async def test_admin_can_list_a_campaigns_members(
    admin_client: AsyncClient, campaign: Campaign, player_user: User, db: AsyncSession
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()

    resp = await admin_client.get(f"/api/admin/campaigns/{campaign.id}/members")
    assert resp.status_code == 200
    user_ids = {m["user_id"] for m in resp.json()}
    assert str(player_user.id) in user_ids
    assert str(campaign.owner_id) in user_ids


async def test_reassign_owner_notifies_both_owners(
    admin_client: AsyncClient,
    campaign: Campaign,
    player_user: User,
    db: AsyncSession,
):
    previous_owner_id = campaign.owner_id
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()

    resp = await admin_client.put(
        f"/api/admin/campaigns/{campaign.id}/owner",
        json={"user_id": str(player_user.id)},
    )
    assert resp.status_code == 200

    rows = (
        (
            await db.execute(
                select(Notification).where(Notification.kind == "campaign_handed_on")
            )
        )
        .scalars()
        .all()
    )
    told = {n.user_id for n in rows}
    assert previous_owner_id in told
    assert player_user.id in told


# ── Audit log: name filters, categories, and resolved names ────────────────


async def test_audit_log_actor_and_campaign_name_filters(
    admin_client: AsyncClient, admin_user: User, campaign: Campaign, db: AsyncSession
):
    from app.services import audit_service

    await audit_service.log_event(
        db,
        event="admin.about.updated",
        description="About this server updated",
        actor_id=admin_user.id,
        campaign_id=campaign.id,
    )
    await db.flush()

    resp = await admin_client.get(
        "/api/admin/audit-log", params={"actor": admin_user.display_name[:4]}
    )
    assert resp.status_code == 200
    assert any(e["event"] == "admin.about.updated" for e in resp.json())

    resp = await admin_client.get(
        "/api/admin/audit-log", params={"campaign": campaign.name[:4]}
    )
    assert any(e["event"] == "admin.about.updated" for e in resp.json())

    resp = await admin_client.get(
        "/api/admin/audit-log", params={"actor": "no one has this name"}
    )
    assert resp.json() == []


async def test_audit_log_category_filter(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    from app.services import audit_service

    await audit_service.log_event(
        db,
        event="admin.about.updated",
        description="About this server updated",
        actor_id=admin_user.id,
    )
    await audit_service.log_event(
        db,
        event="admin.role.granted",
        description="Admin granted",
        actor_id=admin_user.id,
    )
    await db.flush()

    resp = await admin_client.get(
        "/api/admin/audit-log", params={"category": "settings"}
    )
    events = {e["event"] for e in resp.json()}
    assert "admin.about.updated" in events
    assert "admin.role.granted" not in events

    resp = await admin_client.get(
        "/api/admin/audit-log", params={"category": "not-a-real-category"}
    )
    assert resp.json() == []


async def test_audit_log_resolves_names(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    from app.services import audit_service

    await audit_service.log_event(
        db,
        event="admin.settings.bot.updated",
        description="Bot integration settings updated",
        actor_id=admin_user.id,
    )
    # A system event: no actor at all.
    await audit_service.log_event(
        db,
        event="retention.enforced",
        description="Retention enforced by the sweep",
        actor_id=None,
    )
    await db.flush()

    resp = await admin_client.get("/api/admin/audit-log")
    entries = resp.json()
    by_actor = {e["actor_name"] for e in entries}
    assert admin_user.effective_display_name in by_actor
    assert "The system" in by_actor


# ── GET /admin/overview ──────────────────────────────────────────────────────


async def test_overview_reports_the_owner_and_counts(
    admin_client: AsyncClient, admin_user: User, campaign: Campaign, db: AsyncSession
):
    admin_user.is_server_owner = True
    await db.flush()

    resp = await admin_client.get("/api/admin/overview")
    assert resp.status_code == 200
    body = resp.json()
    assert body["owner_name"] == admin_user.effective_display_name
    assert body["admin_count"] >= 1
    assert body["campaign_count"] >= 1
    assert isinstance(body["ai_gap_counts"], dict)
    assert isinstance(body["skipped_setup_steps"], list)


async def test_overview_lists_skipped_setup_steps_with_sections(
    admin_client: AsyncClient, db: AsyncSession
):
    from app.services import settings_service

    await settings_service.record_setup_step(db, "backups", "skipped")
    await db.flush()

    resp = await admin_client.get("/api/admin/overview")
    steps = {s["step"]: s["section"] for s in resp.json()["skipped_setup_steps"]}
    assert steps.get("backups") == "backup"


async def test_a_non_admin_cannot_reach_the_overview(player_client: AsyncClient):
    resp = await player_client.get("/api/admin/overview")
    assert resp.status_code == 403


@pytest.mark.parametrize("new_owner_sorts_first", [True, False])
async def test_a_handover_succeeds_whichever_owner_sorts_first(
    db: AsyncSession, new_owner_sorts_first: bool
):
    """A single flush writes both rows in primary-key order, and the one-owner
    index is checked row by row, so accepting must clear the old owner first.
    Both id orders are forced here — the order random UUIDs happen to fall in
    is exactly what let this pass locally and fail in CI."""
    low = uuid.UUID("00000000-0000-4000-8000-000000000001")
    high = uuid.UUID("ffffffff-ffff-4fff-bfff-fffffffffff1")
    old_id, new_id = (high, low) if new_owner_sorts_first else (low, high)
    old = User(
        id=old_id,
        oidc_sub=f"old-{old_id}",
        oidc_issuer="http://test-issuer",
        display_name="Dana Whitlock",
        email=f"dana-{old_id}@test.example",
        is_admin=True,
        is_server_owner=True,
    )
    new = User(
        id=new_id,
        oidc_sub=f"new-{new_id}",
        oidc_issuer="http://test-issuer",
        display_name="Tomás Reyes",
        email=f"tomas-{new_id}@test.example",
        is_admin=True,
    )
    db.add_all([old, new])
    await db.flush()

    await ownership_service.create_server_offer(db, old, new.id)
    await ownership_service.accept_server_offer(db, new)
    await db.flush()

    await db.refresh(old)
    await db.refresh(new)
    assert old.is_server_owner is False
    assert new.is_server_owner is True
