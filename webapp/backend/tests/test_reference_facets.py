"""A game system's own filters when browsing the rules (#1242, D310-D313).

Browse definitions as data, the ``facets`` they fill, the ``f_*`` / ``sort``
parameters, and the counts on each choice. Every name and number is invented
for this file; the paths the definitions read are the ones the real starter
packs carry (checked against ``pf2e-orc.qbpack`` and ``open5e-srd.qbpack``).
"""

from __future__ import annotations

import copy
import json
from decimal import Decimal
from pathlib import Path

import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy import select, text

from app.models.reference_entry import ReferenceEntry
from app.reference import browse_defs, facet_service
from tests.content_pack_support import AFFIRMED, qbpack_bytes, manifest, upload_files
from tests.test_reference_search import make_entry, make_pack

PF = "/api/game-systems/pf2e/reference"
D5 = "/api/game-systems/dnd5e/reference"
BACKEND_ROOT = Path(__file__).resolve().parent.parent


# ── seeding ───────────────────────────────────────────────────────────────────


async def add(db, pack, system, kind, slug, *, name=None, level=None, **cols):
    """An entry whose facets are computed the way the importer computes them."""
    entry = await make_entry(
        db,
        pack,
        slug=slug,
        name=name or slug.replace("-", " ").title(),
        kind=kind,
        level=level,
        traits=cols.pop("traits", None),
        visibility=cols.pop("visibility", "members"),
        stats=cols.pop("stats", None),
    )
    entry.fields = cols.pop("fields", {})
    entry.facets = browse_defs.facets_for(
        browse_defs.definition_for(system), kind, entry
    )
    await db.flush()
    return entry


async def pf2e_pack(db, game_systems, key="pf-pack", **kw):
    return await make_pack(db, key=key, system_id=game_systems["pf2e"].id, **kw)


async def seed_spells(db, pack):
    spec = [
        ("alder", ["arcane", "occult"], 1, False, False, []),
        ("birch", ["occult"], 3, False, False, ["uncommon"]),
        ("cedar", ["primal"], 5, True, False, ["rare"]),
        ("dogwood", [], 2, False, True, []),
    ]
    for slug, trads, rank, cantrip, focus, traits in spec:
        await add(
            db,
            pack,
            "pf2e",
            "spell",
            slug,
            level=rank,
            traits=traits,
            fields={
                "traditions": trads,
                "rank": rank,
                "cantrip": cantrip,
                "focus": focus,
            },
        )
    # No rank at all: sorts last.
    await add(db, pack, "pf2e", "spell", "elm", level=None, fields={})


def names(body):
    return [item["slug"] for item in body["items"]]


def by_key(body):
    return {f["key"]: f for f in body["filters"]}


def counts(filt):
    return {c["value"]: c["count"] for c in filt["choices"]}


# ── the filter types narrow ───────────────────────────────────────────────────


async def test_a_multi_filter_matches_any_of_its_values(
    gm_client: AsyncClient, db, game_systems
):
    pack = await pf2e_pack(db, game_systems)
    await seed_spells(db, pack)
    page = await gm_client.get(f"{PF}/page", params={"kind": "spell"})
    assert page.json()["total"] == 5

    one = await gm_client.get(
        f"{PF}/page", params={"kind": "spell", "f_tradition": "occult"}
    )
    assert names(one.json()) == ["alder", "birch"]
    two = await gm_client.get(
        f"{PF}/page", params={"kind": "spell", "f_tradition": "primal,occult"}
    )
    assert two.json()["total"] == 3
    assert two.json()["total"] == len(two.json()["items"])


async def test_a_choice_filter_and_absent_common(
    gm_client: AsyncClient, db, game_systems
):
    pack = await pf2e_pack(db, game_systems)
    await seed_spells(db, pack)
    uncommon = await gm_client.get(
        f"{PF}/page", params={"kind": "spell", "f_rarity": "uncommon"}
    )
    assert names(uncommon.json()) == ["birch"]
    # No rarity trait means common: "Common" is a choice like the others.
    common = await gm_client.get(
        f"{PF}/page", params={"kind": "spell", "f_rarity": "common"}
    )
    assert names(common.json()) == ["alder", "dogwood", "elm"]


async def test_a_flag_filter(gm_client: AsyncClient, db, game_systems):
    pack = await pf2e_pack(db, game_systems)
    await seed_spells(db, pack)
    cantrips = await gm_client.get(
        f"{PF}/page", params={"kind": "spell", "f_cantrip": "1"}
    )
    assert names(cantrips.json()) == ["cedar"]
    focus = await gm_client.get(f"{PF}/page", params={"kind": "spell", "f_focus": "1"})
    assert names(focus.json()) == ["dogwood"]


async def test_a_range_filter_takes_either_side_open(
    gm_client: AsyncClient, db, game_systems
):
    pack = await pf2e_pack(db, game_systems)
    await seed_spells(db, pack)

    async def got(value):
        resp = await gm_client.get(
            f"{PF}/page", params={"kind": "spell", "f_rank": value}
        )
        assert resp.status_code == 200, resp.text
        return sorted(names(resp.json()))

    assert await got("1..3") == ["alder", "birch", "dogwood"]
    assert await got("..2") == ["alder", "dogwood"]
    assert await got("3..") == ["birch", "cedar"]


async def test_filters_combine_with_the_query_and_each_other(
    gm_client: AsyncClient, db, game_systems
):
    pack = await pf2e_pack(db, game_systems)
    await seed_spells(db, pack)
    both = await gm_client.get(
        f"{PF}/page",
        params={"kind": "spell", "f_tradition": "occult", "f_rank": "2.."},
    )
    assert names(both.json()) == ["birch"]
    searched = await gm_client.get(
        f"{PF}/page",
        params={"kind": "spell", "f_tradition": "occult", "q": "alder"},
    )
    assert names(searched.json()) == ["alder"]
    levelled = await gm_client.get(
        f"{PF}/page",
        params={"kind": "spell", "f_tradition": "occult", "level_max": 1},
    )
    assert names(levelled.json()) == ["alder"]


async def test_price_is_typed_in_gold_and_stored_in_copper(
    gm_client: AsyncClient, db, game_systems
):
    pack = await pf2e_pack(db, game_systems)
    for slug, cp, bulk in (
        ("pebble", 10, 0.1),
        ("lamp", 5000, 1),
        ("anvil", 25000, 6),
    ):
        await add(
            db,
            pack,
            "pf2e",
            "item",
            slug,
            level=1,
            fields={"price_cp": cp, "bulk": bulk, "category": "gear"},
        )
    await add(db, pack, "pf2e", "item", "gift", level=1, fields={"category": "gear"})

    async def got(**params):
        resp = await gm_client.get(f"{PF}/page", params={"kind": "item", **params})
        assert resp.status_code == 200, resp.text
        return sorted(names(resp.json()))

    assert await got(f_price="1..100") == ["lamp"]  # 50 gp
    assert await got(f_price="..0.5") == ["pebble"]  # 10 cp = 0.1 gp
    assert await got(f_price="200..") == ["anvil"]  # 250 gp
    assert await got(f_bulk="..1") == ["lamp", "pebble"]

    body = (await gm_client.get(f"{PF}/filters", params={"kind": "item"})).json()
    price = by_key(body)["price"]
    assert price["unit"] == "gp"
    assert price["range"] == {"min": 0.1, "max": 250}
    assert by_key(body)["bulk"]["range"] == {"min": 0.1, "max": 6}


async def test_a_class_or_ancestry_is_only_the_traits_that_count(
    gm_client: AsyncClient, db, game_systems
):
    pack = await pf2e_pack(db, game_systems)
    await add(
        db,
        pack,
        "pf2e",
        "feat",
        "lunge",
        level=1,
        traits=["fighter", "flourish", "uncommon"],
        fields={"category": "class"},
    )
    await add(
        db,
        pack,
        "pf2e",
        "feat",
        "snarl",
        level=1,
        traits=["goblin", "general"],
        fields={"category": "ancestry"},
    )
    page = await gm_client.get(
        f"{PF}/page", params={"kind": "feat", "f_class_or_ancestry": "fighter"}
    )
    assert names(page.json()) == ["lunge"]
    body = (await gm_client.get(f"{PF}/filters", params={"kind": "feat"})).json()
    held = counts(by_key(body)["class_or_ancestry"])
    assert held == {"fighter": 1, "goblin": 1}  # flourish, general: not counted


# ── the filters response ──────────────────────────────────────────────────────


async def test_counts_leave_out_their_own_filter(
    gm_client: AsyncClient, db, game_systems
):
    pack = await pf2e_pack(db, game_systems)
    await seed_spells(db, pack)

    base = (await gm_client.get(f"{PF}/filters", params={"kind": "spell"})).json()
    trad = by_key(base)["tradition"]
    # Declared order, a zero stays.
    assert [c["value"] for c in trad["choices"]] == [
        "arcane",
        "divine",
        "occult",
        "primal",
    ]
    assert counts(trad) == {"arcane": 1, "divine": 0, "occult": 2, "primal": 1}
    assert [c["label"] for c in trad["choices"]][0] == "Arcane"

    both = (
        await gm_client.get(
            f"{PF}/filters",
            params={
                "kind": "spell",
                "f_tradition": "occult",
                "f_rarity": "uncommon",
            },
        )
    ).json()
    # Tradition is counted with rarity applied but not with itself...
    assert counts(by_key(both)["tradition"]) == {
        "arcane": 0,
        "divine": 0,
        "occult": 1,
        "primal": 0,
    }
    # ...and rarity with tradition applied but not with itself.
    assert counts(by_key(both)["rarity"]) == {
        "common": 1,
        "uncommon": 1,
        "rare": 0,
        "unique": 0,
    }
    # A flag counts the records with it true under the other filters.
    assert by_key(both)["cantrip"]["count"] == 0
    assert by_key(base)["cantrip"]["count"] == 1


async def test_counts_follow_the_query_and_the_level(
    gm_client: AsyncClient, db, game_systems
):
    pack = await pf2e_pack(db, game_systems)
    await seed_spells(db, pack)
    body = (
        await gm_client.get(
            f"{PF}/filters", params={"kind": "spell", "level_max": 2, "q": "alder"}
        )
    ).json()
    assert counts(by_key(body)["tradition"])["occult"] == 1
    assert counts(by_key(body)["tradition"])["primal"] == 0


async def test_rank_replaces_level_and_carries_its_range(
    gm_client: AsyncClient, db, game_systems
):
    pack = await pf2e_pack(db, game_systems)
    await seed_spells(db, pack)
    body = (await gm_client.get(f"{PF}/filters", params={"kind": "spell"})).json()
    rank = by_key(body)["rank"]
    assert rank["type"] == "range"
    assert rank["replaces"] == "level"
    assert rank["range"] == {"min": 1, "max": 5}
    assert rank["choices"] is None and rank["count"] is None
    assert by_key(body)["tradition"]["replaces"] is None
    assert list(by_key(body)) == ["tradition", "rank", "cantrip", "focus", "rarity"]


async def test_a_filter_no_visible_record_can_fill_is_left_out(
    gm_client: AsyncClient, db
):
    """The 5e SRD has no magic items, so no rarity or attunement appears."""
    pack = await make_pack(db, key="srd-ish")
    await add(db, pack, "dnd5e", "item", "rope", fields={"category": "gear"})
    await add(db, pack, "dnd5e", "item", "lute", fields={"category": "tool"})
    body = (await gm_client.get(f"{D5}/filters", params={"kind": "item"})).json()
    assert list(by_key(body)) == ["category"]
    assert counts(by_key(body)["category"]) == {"gear": 1, "tool": 1}

    # A pack that brings them brings the filters.
    magic = await make_pack(db, key="magic")
    await add(
        db,
        magic,
        "dnd5e",
        "item",
        "ring",
        fields={"category": "wondrous", "rarity": "very-rare", "attunement": True},
    )
    body = (await gm_client.get(f"{D5}/filters", params={"kind": "item"})).json()
    assert list(by_key(body)) == ["category", "rarity", "attunement"]
    rarity = by_key(body)["rarity"]
    assert [c["label"] for c in rarity["choices"]][3] == "Very rare"
    assert counts(rarity)["very-rare"] == 1
    page = await gm_client.get(
        f"{D5}/page", params={"kind": "item", "f_attunement": "1"}
    )
    assert names(page.json()) == ["ring"]


async def test_a_kind_with_no_filters_answers_with_just_a_to_z(
    gm_client: AsyncClient, db
):
    pack = await make_pack(db, key="rules-pack")
    await make_entry(db, pack, slug="r", name="R", kind="rule")
    body = (await gm_client.get(f"{D5}/filters", params={"kind": "rule"})).json()
    assert body == {"filters": [], "sorts": [{"key": "name", "label": "A–Z"}]}


async def test_unlisted_choices_follow_the_listed_and_sort_by_count(
    gm_client: AsyncClient, db
):
    pack = await make_pack(db, key="cats")
    for i, cat in enumerate(["gear", "gear", "gear", "tool", "tool", "zeppelin"]):
        await add(db, pack, "dnd5e", "item", f"i{i}", fields={"category": cat})
    body = (await gm_client.get(f"{D5}/filters", params={"kind": "item"})).json()
    # No `values` in the definition: by count, then name.
    assert [c["value"] for c in by_key(body)["category"]["choices"]] == [
        "gear",
        "tool",
        "zeppelin",
    ]


# ── sorts ─────────────────────────────────────────────────────────────────────


async def test_a_sort_is_by_the_number_nulls_last_then_name(
    gm_client: AsyncClient, db, game_systems
):
    pack = await pf2e_pack(db, game_systems)
    await seed_spells(db, pack)
    await add(
        db,
        pack,
        "pf2e",
        "spell",
        "ash",
        level=2,
        fields={"rank": 2, "traditions": ["arcane"]},
    )
    ranked = await gm_client.get(f"{PF}/page", params={"kind": "spell", "sort": "rank"})
    assert names(ranked.json()) == [
        "alder",  # 1
        "ash",  # 2, then by name
        "dogwood",  # 2
        "birch",  # 3
        "cedar",  # 5
        "elm",  # none: last
    ]
    default = await gm_client.get(f"{PF}/page", params={"kind": "spell"})
    assert names(default.json()) == [
        "alder",
        "ash",
        "birch",
        "cedar",
        "dogwood",
        "elm",
    ]
    with_filter = await gm_client.get(
        f"{PF}/page",
        params={"kind": "spell", "sort": "rank", "f_tradition": "arcane"},
    )
    assert names(with_filter.json()) == ["alder", "ash"]


async def test_a_sort_with_a_query_reorders_the_best_matches(
    gm_client: AsyncClient, db, game_systems
):
    pack = await pf2e_pack(db, game_systems)
    for slug, price in (("zeta lamp", 9000), ("alpha lamp", 100), ("mid lamp", 500)):
        await add(
            db,
            pack,
            "pf2e",
            "item",
            slug.replace(" ", "-"),
            name=slug.title(),
            fields={"price_cp": price, "category": "gear"},
        )
    page = await gm_client.get(
        f"{PF}/page", params={"kind": "item", "q": "lamp", "sort": "price"}
    )
    assert names(page.json()) == ["alpha-lamp", "mid-lamp", "zeta-lamp"]


async def test_level_sort_uses_the_column(gm_client: AsyncClient, db, game_systems):
    pack = await pf2e_pack(db, game_systems)
    for slug, level in (("c", 3), ("a", 9), ("b", 1)):
        await add(db, pack, "pf2e", "creature", slug, level=level)
    page = await gm_client.get(
        f"{PF}/page", params={"kind": "creature", "sort": "level"}
    )
    assert names(page.json()) == ["b", "c", "a"]


async def test_sorts_are_the_kinds_declared_ones_with_a_to_z_first(
    gm_client: AsyncClient, db, game_systems
):
    pack = await pf2e_pack(db, game_systems)
    await add(
        db,
        pack,
        "pf2e",
        "item",
        "lamp",
        level=2,
        fields={"price_cp": 100, "category": "gear"},
    )
    body = (await gm_client.get(f"{PF}/filters", params={"kind": "item"})).json()
    assert [s["key"] for s in body["sorts"]] == ["name", "level", "price"]
    assert body["sorts"][0]["label"] == "A–Z"

    # Nothing in this scope has a price: no point offering to sort by it.
    other = await make_pack(db, key="d5pack")
    await add(db, other, "dnd5e", "creature", "bat", level=0.25)
    body = (await gm_client.get(f"{D5}/filters", params={"kind": "creature"})).json()
    assert [s["key"] for s in body["sorts"]] == ["name", "cr"]
    assert by_key(body)["cr"]["replaces"] == "level"
    assert by_key(body)["cr"]["range"] == {"min": 0.25, "max": 0.25}


# ── refusals ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("route", ["page", "filters"])
async def test_an_unknown_filter_is_a_400_naming_it(
    gm_client: AsyncClient, db, game_systems, route
):
    pack = await pf2e_pack(db, game_systems)
    await seed_spells(db, pack)
    resp = await gm_client.get(
        f"{PF}/{route}", params={"kind": "spell", "f_colour": "red"}
    )
    assert resp.status_code == 400
    assert resp.json() == {"detail": "No such filter: colour"}
    # A real filter, on a kind that does not have it.
    resp = await gm_client.get(
        f"{PF}/{route}", params={"kind": "creature", "f_tradition": "occult"}
    )
    assert resp.status_code == 400
    assert resp.json()["detail"] == "No such filter: tradition"


@pytest.mark.parametrize(
    "key,value",
    [
        ("f_rank", "high"),
        ("f_rank", "1-3"),
        ("f_rank", "1..x"),
        ("f_rank", ".."),
        ("f_rank", "1..2..3"),
        ("f_rank", "nan.."),
        ("f_cantrip", "maybe"),
    ],
)
async def test_a_malformed_value_is_a_400_with_a_sentence(
    gm_client: AsyncClient, db, game_systems, key, value
):
    resp = await gm_client.get(f"{PF}/page", params={"kind": "spell", key: value})
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail.startswith("The ") and detail.endswith(".")


async def test_an_unknown_sort_is_a_400(gm_client: AsyncClient, db, game_systems):
    resp = await gm_client.get(f"{PF}/page", params={"kind": "spell", "sort": "price"})
    assert resp.status_code == 400
    assert resp.json() == {"detail": "No such sort: price"}


async def test_a_system_with_no_definition_has_no_filters(
    gm_client: AsyncClient, db, game_systems
):
    await make_pack(db, key="gen", system_id=game_systems["generic"].id)
    body = (
        await gm_client.get(
            "/api/game-systems/generic/reference/filters", params={"kind": "spell"}
        )
    ).json()
    assert body["filters"] == []
    resp = await gm_client.get(
        "/api/game-systems/generic/reference/page",
        params={"kind": "spell", "f_x": "1"},
    )
    assert resp.status_code == 400


async def test_filters_need_a_member_of_the_campaign(
    player_client: AsyncClient, db, campaign
):
    resp = await player_client.get(
        f"{D5}/filters", params={"kind": "spell", "campaign_id": str(campaign.id)}
    )
    assert resp.status_code in (403, 404)


# ── scope and visibility ──────────────────────────────────────────────────────


async def _seed_with_a_secret(db, game_systems):
    pack = await pf2e_pack(db, game_systems)
    await seed_spells(db, pack)
    await add(
        db,
        pack,
        "pf2e",
        "spell",
        "secret",
        level=1,
        visibility="gm",
        fields={"traditions": ["divine"], "rank": 7},
    )


async def test_the_library_counts_gm_only_records_for_an_admin(
    admin_client: AsyncClient, db, game_systems
):
    """D306: the library shows an admin the GM-only records, and counts them."""
    await _seed_with_a_secret(db, game_systems)
    seen = (await admin_client.get(f"{PF}/filters", params={"kind": "spell"})).json()
    assert counts(by_key(seen)["tradition"])["divine"] == 1
    assert by_key(seen)["rank"]["range"]["max"] == 7


async def test_the_library_leaves_gm_only_records_out_of_a_players_counts(
    player_client: AsyncClient, db, game_systems
):
    await _seed_with_a_secret(db, game_systems)
    hidden = (await player_client.get(f"{PF}/filters", params={"kind": "spell"})).json()
    assert counts(by_key(hidden)["tradition"])["divine"] == 0
    assert by_key(hidden)["rank"]["range"]["max"] == 5
    page = await player_client.get(
        f"{PF}/page", params={"kind": "spell", "f_tradition": "divine"}
    )
    assert page.json()["total"] == 0


async def test_a_disabled_pack_and_a_foreign_campaign_pack_are_not_counted(
    gm_client: AsyncClient, db, game_systems, campaign
):
    live = await pf2e_pack(db, game_systems, key="live")
    off = await pf2e_pack(db, game_systems, key="off", status="disabled")
    mine = await pf2e_pack(
        db, game_systems, key="mine", scope="campaign", campaign_id=campaign.id
    )
    for pack in (live, off, mine):
        await add(
            db,
            pack,
            "pf2e",
            "spell",
            f"s-{pack.key}",
            level=1,
            fields={"traditions": ["occult"], "rank": 1},
        )
    outside = (await gm_client.get(f"{PF}/filters", params={"kind": "spell"})).json()
    assert counts(by_key(outside)["tradition"])["occult"] == 1  # live only
    inside = (
        await gm_client.get(
            f"{PF}/filters", params={"kind": "spell", "campaign_id": str(campaign.id)}
        )
    ).json()
    assert counts(by_key(inside)["tradition"])["occult"] == 2  # live + mine


async def test_the_pack_filter_narrows_the_filters(
    gm_client: AsyncClient, db, game_systems
):
    a = await pf2e_pack(db, game_systems, key="aa")
    b = await pf2e_pack(db, game_systems, key="bb")
    await add(db, a, "pf2e", "spell", "x", fields={"traditions": ["arcane"]})
    await add(db, b, "pf2e", "spell", "y", fields={"traditions": ["divine"]})
    body = (
        await gm_client.get(
            f"{PF}/filters", params={"kind": "spell", "pack_id": str(b.id)}
        )
    ).json()
    assert counts(by_key(body)["tradition"])["divine"] == 1
    assert counts(by_key(body)["tradition"])["arcane"] == 0


async def test_the_admin_browse_of_one_pack_filters_whatever_its_status(
    admin_client: AsyncClient, db, game_systems
):
    pack = await pf2e_pack(db, game_systems, status="disabled")
    await seed_spells(db, pack)
    await add(
        db,
        pack,
        "pf2e",
        "spell",
        "secret",
        level=1,
        visibility="gm",
        fields={"traditions": ["divine"], "rank": 7},
    )
    base = f"/api/admin/content-packs/{pack.id}/browse"
    body = (await admin_client.get(f"{base}/filters", params={"kind": "spell"})).json()
    assert counts(by_key(body)["tradition"]) == {
        "arcane": 1,
        "divine": 1,
        "occult": 2,
        "primal": 1,
    }
    page = await admin_client.get(
        f"{base}/page",
        params={"kind": "spell", "f_tradition": "occult", "sort": "rank"},
    )
    assert names(page.json()) == ["alder", "birch"]

    bad = await admin_client.get(
        f"{base}/page", params={"kind": "spell", "f_nope": "1"}
    )
    assert bad.status_code == 400
    assert bad.json() == {"detail": "No such filter: nope"}
    bad = await admin_client.get(
        f"{base}/filters", params={"kind": "spell", "f_nope": "1"}
    )
    assert bad.status_code == 400


async def test_the_admin_browse_filters_are_admin_only(
    gm_client: AsyncClient, db, game_systems
):
    pack = await pf2e_pack(db, game_systems)
    denied = await gm_client.get(
        f"/api/admin/content-packs/{pack.id}/browse/filters", params={"kind": "spell"}
    )
    assert denied.status_code in (401, 403)


# ── facets_for ────────────────────────────────────────────────────────────────


def _pf():
    return browse_defs.definition_for("pf2e")


def test_facets_for_a_spell_stores_raw_values_and_the_version():
    row = {
        "level": 3,
        "traits": ["uncommon", "fire"],
        "fields": {
            "traditions": ["Arcane", "occult", "arcane"],
            "rank": 3,
            "cantrip": False,
            "focus": False,
        },
        "stats": None,
        "extra": {},
    }
    assert browse_defs.facets_for(_pf(), "spell", row) == {
        "_v": 1,
        "tradition": ["arcane", "occult"],
        "rank": 3,
        "cantrip": False,
        "focus": False,
        "rarity": "uncommon",
    }


def test_facets_for_applies_absent_exclude_and_lower_cases_text():
    creature = {
        "level": 2,
        "traits": ["undead", "rare"],
        "fields": {},
        "stats": {"values": {"size": "Medium"}},
        "extra": {},
    }
    got = browse_defs.facets_for(_pf(), "creature", creature)
    assert got["size"] == "medium"  # the pack stores "Medium"
    assert got["traits"] == ["undead"]  # the rarity is not also a trait
    assert got["rarity"] == "rare"

    plain = dict(creature, traits=["beast"])
    assert browse_defs.facets_for(_pf(), "creature", plain)["rarity"] == "common"


def test_facets_for_leaves_out_what_a_record_does_not_have():
    got = browse_defs.facets_for(
        _pf(), "spell", {"level": None, "traits": [], "fields": {"traditions": []}}
    )
    assert "tradition" not in got and "rank" not in got and "cantrip" not in got
    assert got["rarity"] == "common"
    assert got["_v"] == 1
    # A kind the definition says nothing about carries only the version.
    assert browse_defs.facets_for(_pf(), "rule", {"traits": ["x"]}) == {"_v": 1}
    # A system with no definition carries nothing.
    assert browse_defs.facets_for(None, "spell", {"traits": ["x"]}) == {}


def test_facets_for_numbers_are_numbers_and_prices_stay_in_copper():
    item = {
        "level": 1,
        "traits": [],
        "fields": {"price_cp": "250", "bulk": 0.1, "category": "Gear"},
    }
    got = browse_defs.facets_for(_pf(), "item", item)
    assert got["price"] == 250  # not 2.5: scale is for display only
    assert got["bulk"] == 0.1
    assert got["category"] == "gear"
    assert browse_defs.facets_for(_pf(), "item", dict(item, fields={"bulk": True}))
    assert "bulk" not in browse_defs.facets_for(
        _pf(), "item", dict(item, fields={"bulk": True})
    )


def test_facets_for_reads_a_column_and_accepts_a_decimal_level():
    d5 = browse_defs.definition_for("dnd5e")
    got = browse_defs.facets_for(
        d5, "creature", {"level": Decimal("0.125"), "stats": {"values": {}}}
    )
    assert got["cr"] == 0.125
    json.dumps(got)  # storable


def test_display_turns_copper_into_gold():
    price = next(f for f in browse_defs.filters_for("pf2e", "item") if f.key == "price")
    assert browse_defs.display(price, 25000) == 250
    assert browse_defs.display(price, 10) == 0.1
    assert browse_defs.display(price, None) is None


# ── refill ────────────────────────────────────────────────────────────────────


async def test_refill_recomputes_only_the_stale_rows(db, game_systems):
    pack = await pf2e_pack(db, game_systems)
    stale = await make_entry(db, pack, slug="old", name="Old", kind="spell", level=2)
    stale.fields = {"traditions": ["primal"], "rank": 2}
    wrong = await make_entry(db, pack, slug="wrong", name="Wrong", kind="spell")
    wrong.fields = {"traditions": ["divine"]}
    wrong.facets = {"_v": 0, "tradition": ["arcane"]}
    fresh = await make_entry(db, pack, slug="fresh", name="Fresh", kind="spell")
    fresh.fields = {"traditions": ["divine"]}
    fresh.facets = {"_v": 1, "tradition": ["marker"]}  # current: not touched
    generic = await make_pack(db, key="gen", system_id=game_systems["generic"].id)
    plain = await make_entry(db, generic, slug="g", name="G", kind="spell")
    await db.flush()
    before = (
        await db.execute(
            select(ReferenceEntry.updated_at).where(ReferenceEntry.id == stale.id)
        )
    ).scalar_one()

    found = await facet_service.refill_facets(db)
    assert found["refilled"] == 2
    assert found["checked_systems"] == 2  # pf2e and dnd5e have definitions
    await db.refresh(stale)
    await db.refresh(wrong)
    await db.refresh(fresh)
    await db.refresh(plain)
    assert stale.facets["tradition"] == ["primal"] and stale.facets["rank"] == 2
    assert stale.facets["_v"] == 1
    assert wrong.facets["tradition"] == ["divine"]
    assert fresh.facets["tradition"] == ["marker"]
    assert plain.facets == {}  # no definition for the generic system
    assert stale.updated_at == before  # a refill is not an edit

    # Idempotent: a second pass finds nothing.
    assert (await facet_service.refill_facets(db))["refilled"] == 0


async def test_refill_can_be_limited_to_one_system(db, game_systems):
    pf = await pf2e_pack(db, game_systems)
    d5 = await make_pack(db, key="d5")
    one = await make_entry(db, pf, slug="a", name="A", kind="spell")
    two = await make_entry(db, d5, slug="b", name="B", kind="spell")
    await db.flush()
    found = await facet_service.refill_facets(db, "dnd5e")
    assert found == {"checked_systems": 1, "refilled": 1}
    await db.refresh(one)
    await db.refresh(two)
    assert one.facets == {} and two.facets["_v"] == 1


async def test_a_bumped_definition_version_reaches_old_rows(
    db, game_systems, monkeypatch
):
    pack = await pf2e_pack(db, game_systems)
    entry = await add(
        db, pack, "pf2e", "spell", "a", fields={"traditions": ["arcane"], "rank": 1}
    )
    assert entry.facets["_v"] == 1
    bumped = copy.deepcopy(_pf())
    bumped.browse.version = 2
    monkeypatch.setattr(
        browse_defs, "definition_for", lambda key: bumped if key == "pf2e" else None
    )
    assert (await facet_service.refill_facets(db))["refilled"] == 1
    await db.refresh(entry)
    assert entry.facets["_v"] == 2


# ── the import fills facets ───────────────────────────────────────────────────


async def test_an_import_fills_facets_from_the_definition(
    admin_client: AsyncClient, game_systems, db
):
    records = [
        {
            "kind": "spell",
            "slug": "ember-lantern",
            "name": "Ember Lantern",
            "level": 3,
            "traits": [],
            "summary": "A lamp.",
            "body_md": "A lamp that burns.",
            "visibility": "members",
            "fields": {
                "level": 3,
                "school": "evocation",
                "classes": ["wizard", "bard"],
                "ritual": False,
                "concentration": True,
                "casting_time": "1 action",
                "range": "self",
                "duration": "1 hour",
                "components": ["V"],
            },
        },
        {
            "kind": "item",
            "slug": "plain-rope",
            "name": "Plain Rope",
            "level": None,
            "traits": [],
            "summary": "Rope.",
            "body_md": "Fifty feet.",
            "visibility": "members",
            "fields": {"category": "gear", "cost_cp": 100},
        },
    ]
    resp = await admin_client.post(
        "/api/admin/content-packs",
        files=upload_files(
            qbpack_bytes(records, pack_manifest=manifest(key="facet-pack")),
            "facets.qbpack",
        ),
        data={"system_key": "dnd5e", **AFFIRMED},
    )
    assert resp.status_code == 201, resp.text
    rows = {
        r.slug: r for r in (await db.execute(select(ReferenceEntry))).scalars().all()
    }
    spell = rows["ember-lantern"].facets
    assert spell["_v"] == 1
    assert spell["school"] == "evocation"
    assert spell["class"] == ["wizard", "bard"]
    assert spell["ritual"] is False and spell["concentration"] is True
    assert rows["plain-rope"].facets == {"_v": 1, "category": "gear"}

    # And the browser finds them through the filters straight away.
    page = await admin_client.get(
        f"{D5}/page",
        params={"kind": "spell", "f_class": "bard", "f_concentration": "1"},
    )
    assert names(page.json()) == ["ember-lantern"]


# ── the definitions themselves ────────────────────────────────────────────────


@pytest.mark.parametrize("system", ["pf2e", "dnd5e"])
def test_the_shipped_definitions_validate(system):
    path = browse_defs.BUILTIN_DIR / system / "browse.json"
    definition = browse_defs.parse_definition(json.loads(path.read_text("utf-8")))
    assert definition.browse.system == system
    assert browse_defs.definition_for(system).version == definition.version
    for kind, kind_def in definition.kinds.items():
        assert kind_def.filters or kind_def.sorts, kind


def test_the_committed_schema_is_not_stale():
    committed = json.loads(browse_defs.SCHEMA_PATH.read_text(encoding="utf-8"))
    assert committed == browse_defs.json_schema(), (
        "browse.schema.json is out of date: regenerate it with "
        "`python -m app.reference.browse_defs`"
    )


def _doc(**filter_overrides):
    flt = {"key": "k", "label": "K", "type": "choice", "from": "fields.k"}
    flt.update(filter_overrides)
    return {
        "browse": {"id": "t", "system": "pf2e", "version": 1},
        "kinds": {"spell": {"filters": [flt], "sorts": []}},
    }


@pytest.mark.parametrize(
    "overrides,reason",
    [
        ({"type": "slider"}, "type"),
        ({"key": "_v"}, "match pattern"),
        ({"key": "Bad Key"}, "key"),
        ({"scale": 0.5}, "scale is for range"),
        ({"absent": "x", "type": "multi"}, "absent is for choice"),
        ({"type": "flag", "only": ["x"]}, "only"),
        ({"from": "nowhere.x"}, "from must start"),
        ({"from": "fields"}, "needs a path"),
        ({"values": ["a", "A"]}, "twice"),
        ({"surprise": 1}, "surprise"),
    ],
)
def test_a_malformed_definition_is_refused_with_the_reason(overrides, reason):
    with pytest.raises(ValidationError) as caught:
        browse_defs.parse_definition(_doc(**overrides))
    assert reason in str(caught.value)


def test_a_sort_must_name_level_or_a_range_filter():
    doc = _doc()
    doc["kinds"]["spell"]["sorts"] = [{"key": "k", "label": "K"}]
    with pytest.raises(ValidationError) as caught:
        browse_defs.parse_definition(doc)
    assert "not name, level or a range filter" in str(caught.value)


def test_a_filter_key_may_not_repeat():
    doc = _doc()
    doc["kinds"]["spell"]["filters"].append(dict(doc["kinds"]["spell"]["filters"][0]))
    with pytest.raises(ValidationError) as caught:
        browse_defs.parse_definition(doc)
    assert "used twice" in str(caught.value)


def test_definition_for_refuses_a_path_and_an_unknown_system():
    assert browse_defs.definition_for("../pf2e") is None
    assert browse_defs.definition_for("nothing") is None
    assert browse_defs.definition_for("PF2e") is browse_defs.definition_for("pf2e")


# ── the migration ─────────────────────────────────────────────────────────────


def test_the_migration_adds_the_column_and_one_gin_index_and_undoes_both():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)
    revision = scripts.get_revision("b1242c0d1e2f")
    assert revision.down_revision == "a1269b0c1d2e"
    assert len(scripts.get_heads()) == 1

    source = (
        BACKEND_ROOT
        / "alembic"
        / "versions"
        / "b1242c0d1e2f_reference_entries_facets.py"
    ).read_text("utf-8")
    assert "USING gin (facets jsonb_path_ops)" in source
    assert "server_default=sa.text(\"'{}'::jsonb\")" in source
    assert "DROP INDEX IF EXISTS ix_reference_entries_facets" in source
    assert 'drop_column("reference_entries", "facets")' in source


async def test_the_model_has_the_column_and_the_index(db):
    index = (
        await db.execute(
            text(
                "select indexdef from pg_indexes "
                "where indexname = 'ix_reference_entries_facets'"
            )
        )
    ).scalar_one()
    assert "gin" in index and "jsonb_path_ops" in index
    default = (
        await db.execute(
            text(
                "select column_default, is_nullable from information_schema.columns "
                "where table_name = 'reference_entries' and column_name = 'facets'"
            )
        )
    ).one()
    assert "'{}'::jsonb" in default[0] and default[1] == "NO"
