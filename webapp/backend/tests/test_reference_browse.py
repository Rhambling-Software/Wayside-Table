"""Browsing the rules: kinds with counts, and numbered pages (#1240).

Every name is invented for this file.
"""

from __future__ import annotations

import uuid

from httpx import AsyncClient
from sqlalchemy import insert

from app.models.campaign import Campaign
from app.models.reference_entry import ReferenceEntry
from app.services import game_system_service

from tests.test_reference_search import make_entry, make_pack

KINDS = "/api/game-systems/dnd5e/reference/kinds"
PAGE = "/api/game-systems/dnd5e/reference/page"


async def bulk(db, pack, n, *, kind="spell", prefix="Row", level=None):
    """Cheap seeding: n rows with zero-padded names so A-Z is the index order."""
    await db.execute(
        insert(ReferenceEntry),
        [
            {
                "pack_id": pack.id,
                "system_id": pack.system_id,
                "kind": kind,
                "slug": f"{prefix.lower()}-{i:05d}",
                "name": f"{prefix} {i:05d}",
                "level": level(i) if level else None,
                "traits": [],
                "summary": "",
                "body_md": "",
                "visibility": "members",
                "extra": {},
                "source_ref": {},
            }
            for i in range(n)
        ],
    )
    await db.flush()


def by_kind(body):
    return {k["kind"]: k for k in body["kinds"]}


# ── kinds ─────────────────────────────────────────────────────────────────────


async def test_kinds_come_in_the_systems_order_with_counts_and_labels(
    gm_client: AsyncClient, db
):
    pack = await make_pack(db, key="order-pack")
    for kind in ("other", "ancestry", "creature", "spell", "item"):
        await make_entry(db, pack, slug=f"{kind}-1", name=f"{kind} one", kind=kind)
    await make_entry(db, pack, slug="spell-2", name="spell two", kind="spell")

    body = (await gm_client.get(KINDS)).json()
    assert [k["kind"] for k in body["kinds"]] == [
        "spell",
        "creature",
        "item",
        "ancestry",
        "other",
    ]
    kinds = by_kind(body)
    assert kinds["spell"] == {
        "kind": "spell",
        "label": "Spells",
        "count": 2,
        "gm_only": 0,
    }
    assert kinds["item"]["label"] == "Equipment"
    assert kinds["ancestry"]["label"] == "Species"  # dnd5e
    assert body["gm_only_total"] == 0


async def test_pf2e_keeps_the_ancestries_label(gm_client: AsyncClient, db):
    systems = await game_system_service.ensure_builtin_systems(db)
    pack = await make_pack(db, key="pf-pack", system_id=systems["pf2e"].id)
    await make_entry(db, pack, slug="a", name="A", kind="ancestry")
    body = (await gm_client.get("/api/game-systems/pf2e/reference/kinds")).json()
    assert body["kinds"][0]["label"] == "Ancestries"


async def _seed_gm_only(db, campaign):
    pack = await make_pack(
        db, key="our-table", scope="campaign", campaign_id=campaign.id
    )
    await make_entry(db, pack, slug="a", name="A", kind="spell")
    await make_entry(db, pack, slug="b", name="B", kind="spell", visibility="gm")
    await make_entry(db, pack, slug="c", name="C", kind="rule", visibility="gm")


async def test_gm_only_records_are_counted_for_a_gm(
    gm_client: AsyncClient, db, campaign
):
    await _seed_gm_only(db, campaign)
    gm = (await gm_client.get(KINDS, params={"campaign_id": str(campaign.id)})).json()
    assert by_kind(gm)["spell"]["count"] == 2
    assert by_kind(gm)["spell"]["gm_only"] == 1
    assert by_kind(gm)["rule"]["gm_only"] == 1
    assert gm["gm_only_total"] == 2


async def test_gm_only_records_are_not_counted_for_a_player(
    player_client: AsyncClient, db, campaign_with_player
):
    campaign = campaign_with_player
    await _seed_gm_only(db, campaign)
    pl = (
        await player_client.get(KINDS, params={"campaign_id": str(campaign.id)})
    ).json()
    assert by_kind(pl)["spell"]["count"] == 1
    assert by_kind(pl)["spell"]["gm_only"] == 0
    assert "rule" not in by_kind(pl)  # a count of 0 is omitted
    assert pl["gm_only_total"] == 0


async def test_disabled_and_foreign_campaign_packs_are_not_counted(
    gm_client: AsyncClient, db, campaign, gm_user
):
    live = await make_pack(db, key="live")
    off = await make_pack(db, key="off", status="disabled")
    other = Campaign(name="Elsewhere", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    foreign = await make_pack(db, key="foreign", scope="campaign", campaign_id=other.id)
    mine = await make_pack(db, key="mine", scope="campaign", campaign_id=campaign.id)
    for pack in (live, off, foreign, mine):
        await make_entry(db, pack, slug=pack.key, name=pack.key, kind="spell")

    params = {"campaign_id": str(campaign.id)}
    body = (await gm_client.get(KINDS, params=params)).json()
    assert by_kind(body)["spell"]["count"] == 2  # live + mine
    assert {p["name"] for p in body["packs"]} == {"Live", "Mine"}
    assert {p["scope"] for p in body["packs"]} == {"instance", "campaign"}

    # Without the campaign in hand its pack is not there.
    body = (await gm_client.get(KINDS)).json()
    assert by_kind(body)["spell"]["count"] == 1


async def test_kinds_pack_filter_narrows_counts_but_not_the_pack_list(
    gm_client: AsyncClient, db
):
    one = await make_pack(db, key="one")
    two = await make_pack(db, key="two")
    await make_entry(db, one, slug="a", name="A", kind="spell")
    await make_entry(db, two, slug="b", name="B", kind="spell")
    await make_entry(db, two, slug="c", name="C", kind="feat")

    body = (await gm_client.get(KINDS, params={"pack_id": str(one.id)})).json()
    assert [(k["kind"], k["count"]) for k in body["kinds"]] == [("spell", 1)]
    assert len(body["packs"]) == 2


async def test_a_pack_with_no_visible_record_is_not_offered(
    player_client: AsyncClient, db, campaign_with_player
):
    pack = await make_pack(db, key="gm-eyes")
    await make_entry(db, pack, slug="a", name="A", visibility="gm")
    body = (await player_client.get(KINDS)).json()
    assert body == {"kinds": [], "packs": [], "gm_only_total": 0}


async def test_kinds_non_member_is_refused(player_client: AsyncClient, campaign):
    resp = await player_client.get(KINDS, params={"campaign_id": str(campaign.id)})
    assert resp.status_code == 403


async def test_kinds_requires_a_session(anon_client: AsyncClient):
    assert (await anon_client.get(KINDS)).status_code == 401


# ── page ──────────────────────────────────────────────────────────────────────


async def test_walking_every_page_of_a_big_kind_yields_each_record_once(
    gm_client: AsyncClient, db
):
    pack = await make_pack(db, key="big")
    await bulk(db, pack, 620)
    seen: list[str] = []
    page = 1
    while True:
        resp = await gm_client.get(
            PAGE, params={"kind": "spell", "page": page, "per_page": 100}
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 620
        assert body["capped"] is False
        assert body["page"] == page and body["per_page"] == 100
        seen += [row["id"] for row in body["items"]]
        if not body["items"]:
            break
        page += 1
    assert page == 8  # seven pages of data, the eighth is past the end
    assert len(seen) == 620 and len(set(seen)) == 620

    names = [
        row["name"]
        for row in (
            await gm_client.get(
                PAGE, params={"kind": "spell", "page": 6, "per_page": 100}
            )
        ).json()["items"]
    ]
    assert names[0] == "Row 00500" and names[-1] == "Row 00599"


async def test_a_page_past_the_end_is_empty_with_the_true_total(
    gm_client: AsyncClient, db
):
    pack = await make_pack(db, key="few")
    await bulk(db, pack, 3)
    body = (await gm_client.get(PAGE, params={"kind": "spell", "page": 9})).json()
    assert body["items"] == [] and body["total"] == 3 and body["capped"] is False


async def test_page_parameters_are_validated(gm_client: AsyncClient):
    assert (await gm_client.get(PAGE, params={"page": 0})).status_code == 422
    assert (await gm_client.get(PAGE, params={"per_page": 101})).status_code == 422
    assert (await gm_client.get(PAGE, params={"per_page": 0})).status_code == 422


async def test_default_page_size_is_fifty(gm_client: AsyncClient, db):
    pack = await make_pack(db, key="fifty")
    await bulk(db, pack, 60)
    body = (await gm_client.get(PAGE, params={"kind": "spell"})).json()
    assert body["per_page"] == 50 and len(body["items"]) == 50


async def test_filter_and_query_together(gm_client: AsyncClient, db):
    pack = await make_pack(db, key="mix")
    await make_entry(db, pack, slug="a", name="Fen Dart", kind="spell", level=1)
    await make_entry(db, pack, slug="b", name="Fen Bolt", kind="spell", level=5)
    await make_entry(db, pack, slug="c", name="Fen Hound", kind="creature", level=1)
    await make_entry(db, pack, slug="d", name="Hill Dart", kind="spell", level=1)

    body = (
        await gm_client.get(
            PAGE,
            params={"kind": "spell", "q": "fen", "level_min": 0, "level_max": 3},
        )
    ).json()
    assert [r["name"] for r in body["items"]] == ["Fen Dart"]
    assert body["total"] == 1
    # The level range ignores both the level filter and the query.
    assert body["level_range"] == {"min": 1.0, "max": 5.0}


async def test_level_range_is_null_without_a_kind_or_levels(gm_client: AsyncClient, db):
    pack = await make_pack(db, key="lv")
    await make_entry(db, pack, slug="a", name="A", kind="rule")
    await make_entry(db, pack, slug="b", name="B", kind="spell", level=2)
    none = (await gm_client.get(PAGE)).json()["level_range"]
    assert none == {"min": None, "max": None}
    rule = (await gm_client.get(PAGE, params={"kind": "rule"})).json()["level_range"]
    assert rule == {"min": None, "max": None}


async def test_pack_filter_on_the_page_route(gm_client: AsyncClient, db):
    one = await make_pack(db, key="one")
    two = await make_pack(db, key="two")
    await make_entry(db, one, slug="a", name="Alpha", kind="spell", level=1)
    await make_entry(db, two, slug="b", name="Beta", kind="spell", level=7)

    body = (
        await gm_client.get(PAGE, params={"kind": "spell", "pack_id": str(two.id)})
    ).json()
    assert [r["name"] for r in body["items"]] == ["Beta"]
    assert body["total"] == 1
    assert body["level_range"] == {"min": 7.0, "max": 7.0}

    with_q = (
        await gm_client.get(PAGE, params={"q": "alpha", "pack_id": str(two.id)})
    ).json()
    assert with_q["items"] == [] and with_q["total"] == 0


async def test_a_broad_query_is_capped_at_the_candidates(gm_client: AsyncClient, db):
    pack = await make_pack(db, key="broad")
    await bulk(db, pack, 520, prefix="Gloom")

    first = (await gm_client.get(PAGE, params={"q": "gloom", "per_page": 100})).json()
    assert first["capped"] is True and first["total"] == 500
    assert len(first["items"]) == 100

    seen = []
    for page in range(1, 7):
        body = (
            await gm_client.get(
                PAGE, params={"q": "gloom", "per_page": 100, "page": page}
            )
        ).json()
        seen += [r["id"] for r in body["items"]]
    assert len(seen) == 500 and len(set(seen)) == 500


async def test_a_query_just_under_the_cap_is_not_capped(gm_client: AsyncClient, db):
    pack = await make_pack(db, key="narrow")
    await bulk(db, pack, 12, prefix="Gloom")
    body = (await gm_client.get(PAGE, params={"q": "gloom"})).json()
    assert body["capped"] is False and body["total"] == 12


async def test_the_page_lists_gm_only_records_for_a_gm(
    gm_client: AsyncClient, db, campaign
):
    await _seed_gm_only(db, campaign)
    params = {"kind": "spell", "campaign_id": str(campaign.id)}
    body = (await gm_client.get(PAGE, params=params)).json()
    assert body["total"] == 2


async def test_the_page_hides_gm_only_records_from_players(
    player_client: AsyncClient, db, campaign_with_player
):
    campaign = campaign_with_player
    await _seed_gm_only(db, campaign)
    params = {"kind": "spell", "campaign_id": str(campaign.id)}
    body = (await player_client.get(PAGE, params=params)).json()
    assert body["total"] == 1
    assert [r["name"] for r in body["items"]] == ["A"]


async def test_page_non_member_is_refused(player_client: AsyncClient, campaign):
    resp = await player_client.get(PAGE, params={"campaign_id": str(campaign.id)})
    assert resp.status_code == 403


async def test_page_items_have_the_search_shape(gm_client: AsyncClient, db):
    pack = await make_pack(db, key="shape")
    await make_entry(db, pack, slug="a", name="A", kind="spell", stats={"x": 1})
    item = (await gm_client.get(PAGE, params={"kind": "spell"})).json()["items"][0]
    search = (await gm_client.get("/api/game-systems/dnd5e/reference")).json()[0]
    assert item == search
    assert uuid.UUID(item["id"])
