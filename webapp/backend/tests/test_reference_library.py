"""The rules library: GM-only records outside a campaign (D306), the library
listing, and an admin browsing one pack (#1241). Every name is invented.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from httpx import AsyncClient

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.reference import search_service
from app.services import game_system_service

from tests.test_reference_search import make_entry, make_pack

KINDS = "/api/game-systems/dnd5e/reference/kinds"
PAGE = "/api/game-systems/dnd5e/reference/page"
LIBRARY = "/api/reference/library"


async def _seed(db):
    pack = await make_pack(db, key="lib-pack")
    pub = await make_entry(db, pack, slug="a", name="Alder", kind="spell", level=1)
    gm = await make_entry(
        db, pack, slug="b", name="Birch", kind="spell", level=5, visibility="gm"
    )
    return pack, pub, gm


async def _join_as_player(db, campaign, user):
    db.add(
        CampaignMember(campaign_id=campaign.id, user_id=user.id, role=MemberRole.player)
    )
    await db.flush()


# ── D306 ──────────────────────────────────────────────────────────────────────


async def test_a_player_sees_no_gm_records_in_the_library(
    player_client: AsyncClient, db, dnd5e_campaign, player_user
):
    await _join_as_player(db, dnd5e_campaign, player_user)
    pack, pub, gm = await _seed(db)
    body = (await player_client.get(KINDS)).json()
    assert body["gm_only_total"] == 0
    assert body["kinds"][0]["count"] == 1
    assert (await player_client.get(f"/api/reference/{gm.id}")).status_code == 404
    assert (await player_client.get(f"/api/reference/{pub.id}")).status_code == 200


async def test_a_gm_of_a_campaign_of_that_system_sees_them(
    gm_client: AsyncClient, db, dnd5e_campaign
):
    pack, pub, gm = await _seed(db)
    body = (await gm_client.get(KINDS)).json()
    assert body["gm_only_total"] == 1
    assert body["kinds"][0]["count"] == 2
    page = (await gm_client.get(PAGE, params={"kind": "spell"})).json()
    assert page["total"] == 2
    assert page["level_range"] == {"min": 1.0, "max": 5.0}
    assert (await gm_client.get(f"/api/reference/{gm.id}")).status_code == 200


async def test_a_gm_of_another_system_does_not(
    gm_client: AsyncClient, db, gm_user, game_systems
):
    other = Campaign(
        name="Other",
        game_system="Pathfinder 2e",
        game_system_id=game_systems["pf2e"].id,
        owner_id=gm_user.id,
    )
    db.add(other)
    await db.flush()
    db.add(CampaignMember(campaign_id=other.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()
    pack, pub, gm = await _seed(db)
    body = (await gm_client.get(KINDS)).json()
    assert body["gm_only_total"] == 0
    assert body["kinds"][0]["count"] == 1
    assert (await gm_client.get(f"/api/reference/{gm.id}")).status_code == 404


async def test_a_gm_of_a_trashed_campaign_does_not(
    gm_client: AsyncClient, db, dnd5e_campaign
):
    dnd5e_campaign.deleted_at = datetime.now(timezone.utc)
    await db.flush()
    pack, pub, gm = await _seed(db)
    body = (await gm_client.get(KINDS)).json()
    assert body["gm_only_total"] == 0
    assert (await gm_client.get(f"/api/reference/{gm.id}")).status_code == 404


async def test_an_admin_sees_them(admin_client: AsyncClient, db):
    pack, pub, gm = await _seed(db)
    body = (await admin_client.get(KINDS)).json()
    assert body["gm_only_total"] == 1
    assert body["kinds"][0]["gm_only"] == 1
    assert (await admin_client.get(f"/api/reference/{gm.id}")).status_code == 200


async def test_inside_a_campaign_nothing_changes(
    player_client: AsyncClient, db, dnd5e_campaign, player_user
):
    await _join_as_player(db, dnd5e_campaign, player_user)
    await _seed(db)
    resp = await player_client.get(
        KINDS, params={"campaign_id": str(dnd5e_campaign.id)}
    )
    assert resp.json()["gm_only_total"] == 0


async def test_library_gm_helper(db, gm_user, player_user, dnd5e_campaign):
    sid = game_system_service.DND5E_SYSTEM_ID
    assert await search_service.library_gm(db, gm_user, sid) is True
    assert await search_service.library_gm(db, player_user, sid) is False
    assert await search_service.library_gm(db, None, sid) is False
    assert await search_service.library_gm(db, gm_user, uuid.uuid4()) is False


async def test_the_library_never_includes_a_campaign_packs_records(
    gm_client: AsyncClient, db, dnd5e_campaign
):
    pack = await make_pack(
        db, key="ours", scope="campaign", campaign_id=dnd5e_campaign.id
    )
    await make_entry(db, pack, slug="own", name="Own Thing", kind="spell")
    body = (await gm_client.get(KINDS)).json()
    assert body["kinds"] == []
    assert body["packs"] == []
    assert (await gm_client.get(PAGE)).json()["total"] == 0
    assert (await gm_client.get(LIBRARY)).json()["systems"] == []


# ── /reference/library ────────────────────────────────────────────────────────


async def test_library_lists_systems_with_packs_only(
    player_client: AsyncClient, db, game_systems
):
    zeta = await make_pack(db, key="zeta", name="Zeta")
    alpha = await make_pack(db, key="alpha", name="Alpha")
    await make_entry(db, zeta, slug="z", name="Z")
    await make_entry(db, alpha, slug="a", name="A")
    pf = await make_pack(
        db, key="pfp", name="PF Pack", system_id=game_systems["pf2e"].id
    )
    await make_entry(db, pf, slug="p", name="P")
    await make_pack(db, key="empty-pack", name="Empty")  # no records

    resp = await player_client.get(LIBRARY)
    assert resp.status_code == 200
    systems = resp.json()["systems"]
    names = [s["name"] for s in systems]
    assert names == sorted(names)
    by_key = {s["key"]: s for s in systems}
    assert set(by_key) == {"dnd5e", "pf2e"}
    assert [p["name"] for p in by_key["dnd5e"]["packs"]] == ["Alpha", "Zeta"]
    assert set(by_key["dnd5e"]) == {"id", "key", "name", "packs", "gm_visible"}
    assert by_key["dnd5e"]["gm_visible"] is False


async def test_library_gm_visible_follows_the_caller(
    gm_client: AsyncClient, db, dnd5e_campaign, game_systems
):
    for key, sysid in (("a", game_systems["dnd5e"].id), ("b", game_systems["pf2e"].id)):
        pack = await make_pack(db, key=f"p-{key}", system_id=sysid)
        await make_entry(db, pack, slug=key, name=key.upper())
    by_key = {s["key"]: s for s in (await gm_client.get(LIBRARY)).json()["systems"]}
    assert by_key["dnd5e"]["gm_visible"] is True
    assert by_key["pf2e"]["gm_visible"] is False


async def test_library_leaves_out_disabled_packs_and_their_systems(
    player_client: AsyncClient, db, game_systems
):
    live = await make_pack(db, key="live", name="Live")
    await make_entry(db, live, slug="l", name="L")
    off = await make_pack(db, key="off", name="Off", status="disabled")
    await make_entry(db, off, slug="o", name="O")
    pf = await make_pack(
        db, key="pf-off", status="disabled", system_id=game_systems["pf2e"].id
    )
    await make_entry(db, pf, slug="p", name="P")
    systems = (await player_client.get(LIBRARY)).json()["systems"]
    assert [s["key"] for s in systems] == ["dnd5e"]
    assert [p["name"] for p in systems[0]["packs"]] == ["Live"]


async def test_library_needs_a_sign_in(anon_client: AsyncClient):
    assert (await anon_client.get(LIBRARY)).status_code == 401


# ── Admin browse of one pack ──────────────────────────────────────────────────


def _admin(pack):
    return f"/api/admin/content-packs/{pack.id}/browse"


async def test_admin_browses_a_disabled_pack(admin_client: AsyncClient, db):
    pack = await make_pack(db, key="off", status="disabled")
    a = await make_entry(db, pack, slug="a", name="Alder", kind="spell", level=1)
    await make_entry(
        db, pack, slug="b", name="Birch", kind="spell", level=5, visibility="gm"
    )
    await make_entry(db, pack, slug="c", name="Cedar", kind="creature", level=9)

    kinds = (await admin_client.get(f"{_admin(pack)}/kinds")).json()
    assert [k["kind"] for k in kinds["kinds"]] == ["spell", "creature"]
    assert kinds["kinds"][0]["label"] == "Spells"
    assert kinds["kinds"][0]["count"] == 2
    assert kinds["gm_only_total"] == 1  # GM records included
    assert kinds["packs"] == [
        {"id": str(pack.id), "name": pack.name, "scope": "instance"}
    ]

    page = (await admin_client.get(f"{_admin(pack)}/page")).json()
    assert page["total"] == 3 and page["page"] == 1 and page["per_page"] == 50

    ranged = (
        await admin_client.get(
            f"{_admin(pack)}/page",
            params={"kind": "spell", "level_min": 2, "level_max": 6},
        )
    ).json()
    assert [i["name"] for i in ranged["items"]] == ["Birch"]
    assert ranged["level_range"] == {"min": 1.0, "max": 5.0}

    searched = (
        await admin_client.get(f"{_admin(pack)}/page", params={"q": "ced"})
    ).json()
    assert [i["name"] for i in searched["items"]] == ["Cedar"]

    entry = await admin_client.get(f"{_admin(pack)}/{a.id}")
    assert entry.status_code == 200
    assert entry.json()["name"] == "Alder"


async def test_admin_browse_reads_a_gm_only_entry_in_a_campaign_pack(
    admin_client: AsyncClient, db, campaign
):
    pack = await make_pack(
        db, key="ours", scope="campaign", campaign_id=campaign.id, status="disabled"
    )
    gm = await make_entry(db, pack, slug="g", name="Gnarl", visibility="gm")
    resp = await admin_client.get(f"{_admin(pack)}/{gm.id}")
    assert resp.status_code == 200
    assert resp.json()["visibility"] == "gm"


async def test_admin_browse_entry_from_another_pack_is_404(
    admin_client: AsyncClient, db
):
    one = await make_pack(db, key="one")
    two = await make_pack(db, key="two")
    entry = await make_entry(db, two, slug="t", name="Two")
    resp = await admin_client.get(f"{_admin(one)}/{entry.id}")
    assert resp.status_code == 404
    assert resp.json() == {
        "detail": "Wayside Table can't find that reference entry. Check the link and try again."
    }
    assert (await admin_client.get(f"{_admin(one)}/page")).json()["total"] == 0


async def test_admin_browse_unknown_pack_is_404(admin_client: AsyncClient):
    ghost = uuid.uuid4()
    for tail in ("kinds", "page", str(uuid.uuid4())):
        resp = await admin_client.get(f"/api/admin/content-packs/{ghost}/browse/{tail}")
        assert resp.status_code == 404


async def test_admin_browse_refuses_a_non_admin(gm_client: AsyncClient, db):
    pack = await make_pack(db, key="p")
    entry = await make_entry(db, pack, slug="e", name="E")
    for tail in ("kinds", "page", str(entry.id)):
        resp = await gm_client.get(f"{_admin(pack)}/{tail}")
        assert resp.status_code == 403
