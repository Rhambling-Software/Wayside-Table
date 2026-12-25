"""Who may act on a pack, and what an action leaves behind (#553 §6).

The two rules under test are asymmetric on purpose. An admin's authority runs
across the whole instance, campaign packs included, because a host served with
a rightsholder's notice has to be able to act on any content on their server
(#555). A GM's runs to their own campaign and stops: an instance pack is not
theirs to disable, and from the campaign routes it does not exist at all.
"""

from __future__ import annotations

import uuid

from httpx import AsyncClient
from sqlalchemy import func, select

from app.models.audit_log import AuditLog
from app.models.content_pack import ContentPack
from app.models.reference_entry import ReferenceEntry
from app.reference import import_service
from app.reference.affirmation import AFFIRMATION_VERSION
from app.routers import content_packs
from tests.content_pack_support import AFFIRMED, qbpack_bytes, upload_files
from tests.test_reference_search import make_entry, make_pack


async def _import_campaign_pack(client: AsyncClient, campaign_id) -> dict:
    resp = await client.post(
        f"/api/campaigns/{campaign_id}/content-packs",
        files=upload_files(qbpack_bytes(), "emberhollow.qbpack"),
        data={"system_key": "dnd5e", **AFFIRMED},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["pack"]


# ── Admin over instance packs ─────────────────────────────────────────────────


async def test_an_admin_can_disable_and_re_enable_a_pack(
    admin_client: AsyncClient, db, admin_user
):
    pack = await make_pack(db, key="emberhollow-bestiary")
    await make_entry(db, pack, slug="fen-drake", name="Fen Drake")

    disabled = await admin_client.post(
        f"/api/admin/content-packs/{pack.id}/disable",
        json={"reason": "Notice received from the author."},
    )
    assert disabled.status_code == 200, disabled.text
    body = disabled.json()
    assert body["status"] == "disabled"
    assert body["status_detail"] == "Notice received from the author."
    assert body["disabled_by"] == str(admin_user.id)
    assert body["disabled_at"] is not None

    # The point of disabling: it stops being findable, immediately.
    gone = await admin_client.get(
        "/api/game-systems/dnd5e/reference", params={"q": "fen"}
    )
    assert gone.json() == []

    enabled = await admin_client.post(f"/api/admin/content-packs/{pack.id}/enable")
    assert enabled.status_code == 200
    assert enabled.json()["status"] == "active"
    assert enabled.json()["disabled_at"] is None

    back = await admin_client.get(
        "/api/game-systems/dnd5e/reference", params={"q": "fen"}
    )
    assert len(back.json()) == 1


async def test_disabling_and_removing_are_audited(admin_client: AsyncClient, db):
    pack = await make_pack(db, key="emberhollow-bestiary")
    await make_entry(db, pack, slug="fen-drake", name="Fen Drake")

    await admin_client.post(
        f"/api/admin/content-packs/{pack.id}/disable", json={"reason": "notice"}
    )
    await admin_client.post(f"/api/admin/content-packs/{pack.id}/enable")
    await admin_client.delete(f"/api/admin/content-packs/{pack.id}")

    events = (
        (
            await db.execute(
                # Other tests' tasks commit audit rows of their own.
                select(AuditLog.event)
                .where(AuditLog.event.startswith("content_pack."))
                .order_by(AuditLog.created_at)
            )
        )
        .scalars()
        .all()
    )
    assert events == [
        "content_pack.disable",
        "content_pack.enable",
        "content_pack.remove",
    ]
    row = (
        await db.execute(
            select(AuditLog).where(AuditLog.event == "content_pack.remove")
        )
    ).scalar_one()
    assert row.target_type == "content_pack"
    assert row.target_id == str(pack.id)


async def test_removing_a_pack_takes_its_records_with_it(admin_client: AsyncClient, db):
    pack = await make_pack(db, key="emberhollow-bestiary")
    await make_entry(db, pack, slug="fen-drake", name="Fen Drake")
    await make_entry(db, pack, slug="cinder-moth", name="Cinder Moth")

    resp = await admin_client.delete(f"/api/admin/content-packs/{pack.id}")
    assert resp.status_code == 204

    assert await db.scalar(select(func.count()).select_from(ContentPack)) == 0
    assert await db.scalar(select(func.count()).select_from(ReferenceEntry)) == 0


async def test_admin_pack_routes_reject_a_non_admin(gm_client: AsyncClient, db):
    pack = await make_pack(db, key="emberhollow-bestiary")
    assert (
        await gm_client.get(f"/api/admin/content-packs/{pack.id}")
    ).status_code == 403
    assert (
        await gm_client.post(
            f"/api/admin/content-packs/{pack.id}/disable", json={"reason": "no"}
        )
    ).status_code == 403
    assert (
        await gm_client.delete(f"/api/admin/content-packs/{pack.id}")
    ).status_code == 403


# ── Admin over campaign packs ─────────────────────────────────────────────────


async def test_an_admin_can_disable_and_remove_a_campaign_pack(
    admin_client: AsyncClient, db, campaign
):
    """A host must be able to act on any content on the instance (#555)."""
    pack = await make_pack(
        db, key="our-table", scope="campaign", campaign_id=campaign.id
    )
    await make_entry(db, pack, slug="fen-drake", name="Fen Drake")

    disabled = await admin_client.post(
        f"/api/admin/content-packs/{pack.id}/disable",
        json={"reason": "Rightsholder notice."},
    )
    assert disabled.status_code == 200
    assert disabled.json()["scope"] == "campaign"
    assert disabled.json()["status"] == "disabled"

    removed = await admin_client.delete(f"/api/admin/content-packs/{pack.id}")
    assert removed.status_code == 204
    assert await db.scalar(select(func.count()).select_from(ContentPack)) == 0

    audited = (
        await db.execute(
            select(AuditLog).where(AuditLog.event == "content_pack.remove")
        )
    ).scalar_one()
    assert audited.campaign_id == campaign.id


async def test_an_admin_can_list_every_campaign_pack(
    admin_client: AsyncClient, db, campaign
):
    await make_pack(db, key="our-table", scope="campaign", campaign_id=campaign.id)
    resp = await admin_client.get("/api/content-packs", params={"scope": "campaign"})
    assert resp.status_code == 200
    assert [pack["key"] for pack in resp.json()] == ["our-table"]


# ── GM over their own campaign, and only that ─────────────────────────────────


async def test_a_gm_can_read_and_remove_their_own_campaign_pack(
    gm_client: AsyncClient, db, campaign
):
    pack = await _import_campaign_pack(gm_client, campaign.id)

    fetched = await gm_client.get(
        f"/api/campaigns/{campaign.id}/content-packs/{pack['id']}"
    )
    assert fetched.status_code == 200
    assert fetched.json()["key"] == "emberhollow-bestiary"

    removed = await gm_client.delete(
        f"/api/campaigns/{campaign.id}/content-packs/{pack['id']}"
    )
    assert removed.status_code == 204
    assert await db.scalar(select(func.count()).select_from(ContentPack)) == 0


async def test_a_gm_cannot_touch_an_instance_pack_through_the_campaign_routes(
    gm_client: AsyncClient, db, campaign
):
    """404, not 403: the pack is genuinely not in this campaign."""
    pack = await make_pack(db, key="emberhollow-bestiary")

    for method, path in (
        ("get", f"/api/campaigns/{campaign.id}/content-packs/{pack.id}"),
        ("delete", f"/api/campaigns/{campaign.id}/content-packs/{pack.id}"),
        ("get", f"/api/campaigns/{campaign.id}/content-packs/{pack.id}/export"),
    ):
        resp = await getattr(gm_client, method)(path)
        assert resp.status_code == 404, (method, path, resp.text)

    # …and it is still there.
    assert await db.scalar(select(func.count()).select_from(ContentPack)) == 1


async def test_a_gm_cannot_reach_another_campaigns_pack(
    gm_client: AsyncClient, db, campaign, gm_user
):
    from app.models.campaign import Campaign, CampaignMember, MemberRole

    other = Campaign(name="Second Table", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    db.add(CampaignMember(campaign_id=other.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()
    theirs = await make_pack(
        db, key="their-table", scope="campaign", campaign_id=other.id
    )

    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/content-packs/{theirs.id}"
    )
    assert resp.status_code == 404


async def test_a_player_cannot_read_a_campaign_pack_through_the_gm_route(
    player_client: AsyncClient, db, campaign_with_player
):
    pack = await make_pack(
        db,
        key="our-table",
        scope="campaign",
        campaign_id=campaign_with_player.id,
    )
    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/content-packs/{pack.id}"
    )
    assert resp.status_code == 403


async def test_an_unknown_pack_id_is_a_404_not_a_500(
    admin_client: AsyncClient,
):
    missing = uuid.uuid4()
    assert (
        await admin_client.delete(f"/api/admin/content-packs/{missing}")
    ).status_code == 404
    assert (
        await admin_client.post(f"/api/admin/content-packs/{missing}/enable")
    ).status_code == 404


# ── Starters ──────────────────────────────────────────────────────────────────


async def test_the_starters_are_the_packs_of_this_versions_release(
    admin_client: AsyncClient, monkeypatch
):
    """The URL follows APP_VERSION, so an rc fetches from the rc's own release."""
    monkeypatch.setattr(content_packs, "APP_VERSION", "9.9.9-rc2")
    resp = await admin_client.get("/api/admin/content-packs/starters")
    assert resp.status_code == 200
    by_key = {s["key"]: s for s in resp.json()}
    assert set(by_key) == {"pf2e-orc", "open5e-srd", "open5e-srd-2014"}
    base = f"{content_packs.STARTER_RELEASE_BASE}/v9.9.9-rc2"
    assert by_key["pf2e-orc"]["url"] == f"{base}/pf2e-orc.qbpack"
    assert by_key["open5e-srd"]["url"] == f"{base}/open5e-srd.qbpack"
    assert by_key["pf2e-orc"]["system_key"] == "pf2e"
    assert by_key["open5e-srd"]["system_key"] == "dnd5e"
    assert by_key["pf2e-orc"]["licence"]["id"] == "orc"
    assert "TX 9-307-067" in by_key["pf2e-orc"]["licence"]["notice"]
    assert by_key["open5e-srd"]["licence"]["id"] == "cc-by-4.0"
    assert "Wizards of the Coast LLC" in by_key["open5e-srd"]["licence"]["notice"]


async def test_each_5e_starter_is_one_edition(admin_client: AsyncClient, monkeypatch):
    """D371: the 2024 and the 2014 rules are separate starters, each labelled."""
    monkeypatch.setattr(content_packs, "APP_VERSION", "9.9.9")
    resp = await admin_client.get("/api/admin/content-packs/starters")
    by_key = {s["key"]: s for s in resp.json()}
    new, old = by_key["open5e-srd"], by_key["open5e-srd-2014"]
    assert (new["edition"], old["edition"]) == ("2024", "2014")
    assert new["name"] == "D&D 5e SRD 5.2.1 (2024)"
    assert old["name"] == "D&D 5e SRD 5.1 (2014)"
    base = f"{content_packs.STARTER_RELEASE_BASE}/v9.9.9"
    assert old["url"] == f"{base}/open5e-srd-2014.qbpack"
    assert old["licence"]["id"] == "cc-by-4.0"
    assert "System Reference Document 5.1" in old["licence"]["notice"]
    assert "5.2.1" not in old["licence"]["notice"]
    assert by_key["pf2e-orc"]["edition"] is None


async def test_fetching_a_starter_asks_for_this_versions_asset(
    admin_client: AsyncClient, game_systems, monkeypatch
):
    asked: list[str] = []

    async def fake_fetch(url, **_kwargs):
        asked.append(url)
        raise import_service.PackFetchError("stopped here")

    monkeypatch.setattr(content_packs, "APP_VERSION", "9.9.9")
    monkeypatch.setattr(import_service, "fetch_pack", fake_fetch)
    resp = await admin_client.post(
        "/api/admin/content-packs/starters/open5e-srd",
        json={"affirmed": True, "affirmation_version": AFFIRMATION_VERSION},
    )
    assert asked == [f"{content_packs.STARTER_RELEASE_BASE}/v9.9.9/open5e-srd.qbpack"]
    assert resp.status_code != 404


async def test_an_unknown_starter_is_a_404_rather_than_a_uuid_parse_error(
    admin_client: AsyncClient,
):
    """`starters` must be routed before `{pack_id}` or this would be a 422."""
    resp = await admin_client.post(
        "/api/admin/content-packs/starters/no-such-starter",
        json={"affirmed": True, "affirmation_version": "2026-09"},
    )
    assert resp.status_code == 404
    assert "no-such-starter" in resp.json()["detail"]


async def test_the_starter_list_is_admin_only(gm_client: AsyncClient):
    assert (await gm_client.get("/api/admin/content-packs/starters")).status_code == 403
