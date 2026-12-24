"""Searching imported reference content (#553 §5).

Rows are built directly rather than imported, so each test says exactly what
differs between the records whose ordering or visibility it is about. Every
name and description is invented for this file.
"""

from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.content_pack import ContentPack
from app.models.reference_entry import ReferenceEntry
from app.services import game_system_service


async def make_pack(
    db: AsyncSession,
    *,
    key: str,
    scope: str = "instance",
    campaign_id: uuid.UUID | None = None,
    status: str = "active",
    system_id: uuid.UUID | None = None,
    licence: dict | None = None,
    name: str | None = None,
) -> ContentPack:
    systems = await game_system_service.ensure_builtin_systems(db)
    pack = ContentPack(
        scope=scope,
        campaign_id=campaign_id,
        system_id=system_id or systems["dnd5e"].id,
        key=key,
        name=name or key.replace("-", " ").title(),
        format="questboard",
        status=status,
        licence=licence or {},
        default_visibility="members",
        counts={},
    )
    db.add(pack)
    await db.flush()
    return pack


async def make_entry(
    db: AsyncSession,
    pack: ContentPack,
    *,
    slug: str,
    name: str,
    kind: str = "creature",
    level: float | None = None,
    traits: list[str] | None = None,
    summary: str = "",
    body_md: str = "",
    visibility: str = "members",
    stats: dict | None = None,
    licence: dict | None = None,
) -> ReferenceEntry:
    entry = ReferenceEntry(
        pack_id=pack.id,
        system_id=pack.system_id,
        kind=kind,
        slug=slug,
        name=name,
        level=level,
        traits=traits or [],
        summary=summary,
        body_md=body_md,
        visibility=visibility,
        stats=stats,
        licence=licence,
        extra={},
        source_ref={},
    )
    db.add(entry)
    await db.flush()
    return entry


@pytest_asyncio.fixture
async def instance_pack(db: AsyncSession) -> ContentPack:
    return await make_pack(db, key="emberhollow-bestiary")


# ── Ranking ───────────────────────────────────────────────────────────────────


async def test_a_name_prefix_outranks_a_body_match(
    gm_client: AsyncClient, db, instance_pack
):
    await make_entry(
        db,
        instance_pack,
        slug="ash-revenant",
        name="Ash Revenant",
        summary="Gloomfen, gloomfen, gloomfen.",
        body_md="The gloomfen is where the gloomfen revenants gather in gloomfen.",
    )
    await make_entry(
        db,
        instance_pack,
        slug="gloomfen-warden",
        name="Gloomfen Warden",
        summary="A patient fen-dweller.",
        body_md="It waits under the reeds.",
    )

    resp = await gm_client.get(
        "/api/game-systems/dnd5e/reference", params={"q": "gloomfen"}
    )
    assert resp.status_code == 200
    names = [row["name"] for row in resp.json()]
    assert names[0] == "Gloomfen Warden"
    assert "Ash Revenant" in names


async def test_a_campaign_pack_beats_an_instance_pack_for_the_same_slug(
    gm_client: AsyncClient, db, campaign, instance_pack
):
    await make_entry(
        db,
        instance_pack,
        slug="gloomfen-warden",
        name="Gloomfen Warden",
        summary="The published version.",
    )
    campaign_pack = await make_pack(
        db, key="our-table", scope="campaign", campaign_id=campaign.id
    )
    await make_entry(
        db,
        campaign_pack,
        slug="gloomfen-warden",
        name="Gloomfen Warden (our table)",
        summary="Ours has two heads.",
    )

    resp = await gm_client.get(
        "/api/game-systems/dnd5e/reference",
        params={"q": "gloomfen", "campaign_id": str(campaign.id)},
    )
    assert resp.status_code == 200
    rows = resp.json()
    assert len(rows) == 2, rows
    # The campaign's version first, and both are returned with their source.
    assert rows[0]["source"]["scope"] == "campaign"
    assert rows[0]["source"]["pack_name"] == "Our Table"
    assert rows[1]["source"]["scope"] == "instance"


async def test_without_a_campaign_only_instance_packs_are_searched(
    gm_client: AsyncClient, db, campaign, instance_pack
):
    campaign_pack = await make_pack(
        db, key="our-table", scope="campaign", campaign_id=campaign.id
    )
    await make_entry(
        db, campaign_pack, slug="fen-drake", name="Fen Drake", visibility="members"
    )
    await make_entry(db, instance_pack, slug="cinder-moth", name="Cinder Moth")

    resp = await gm_client.get("/api/game-systems/dnd5e/reference")
    assert resp.status_code == 200
    assert [row["name"] for row in resp.json()] == ["Cinder Moth"]


async def test_a_non_member_cannot_search_a_campaigns_packs(
    player_client: AsyncClient, campaign, db, instance_pack
):
    resp = await player_client.get(
        "/api/game-systems/dnd5e/reference",
        params={"campaign_id": str(campaign.id)},
    )
    assert resp.status_code == 403


# ── Visibility ────────────────────────────────────────────────────────────────


async def _seed_gm_and_member_records(db, campaign_id) -> None:
    """One GM-only record and one member-visible one, in a campaign pack."""
    campaign_pack = await make_pack(
        db, key="gm-notes", scope="campaign", campaign_id=campaign_id
    )
    await make_entry(
        db,
        campaign_pack,
        slug="the-hollow-king",
        name="The Hollow King",
        visibility="gm",
        summary="Do not show this to the table yet.",
    )
    await make_entry(
        db, campaign_pack, slug="cinder-moth", name="Cinder Moth", visibility="members"
    )


async def test_a_gm_sees_the_gm_only_records_of_their_campaign(
    gm_client: AsyncClient, db, campaign_with_player
):
    await _seed_gm_and_member_records(db, campaign_with_player.id)
    rows = (
        await gm_client.get(
            "/api/game-systems/dnd5e/reference",
            params={"campaign_id": str(campaign_with_player.id)},
        )
    ).json()
    assert {row["name"] for row in rows} == {"The Hollow King", "Cinder Moth"}


async def test_gm_only_records_are_hidden_from_players(
    player_client: AsyncClient, db, campaign_with_player
):
    await _seed_gm_and_member_records(db, campaign_with_player.id)
    rows = (
        await player_client.get(
            "/api/game-systems/dnd5e/reference",
            params={"campaign_id": str(campaign_with_player.id)},
        )
    ).json()
    assert {row["name"] for row in rows} == {"Cinder Moth"}


async def test_a_player_gets_404_for_a_gm_only_record(
    player_client: AsyncClient, db, campaign_with_player
):
    campaign_pack = await make_pack(
        db,
        key="gm-notes",
        scope="campaign",
        campaign_id=campaign_with_player.id,
    )
    entry = await make_entry(
        db,
        campaign_pack,
        slug="the-hollow-king",
        name="The Hollow King",
        visibility="gm",
    )
    resp = await player_client.get(f"/api/reference/{entry.id}")
    assert resp.status_code == 404


async def test_a_gm_can_read_their_own_gm_only_record_in_full(
    gm_client: AsyncClient, db, campaign
):
    campaign_pack = await make_pack(
        db, key="gm-notes", scope="campaign", campaign_id=campaign.id
    )
    entry = await make_entry(
        db,
        campaign_pack,
        slug="the-hollow-king",
        name="The Hollow King",
        visibility="gm",
        body_md="He keeps his crown in the peat.",
        stats={"system": "dnd5e", "schema_version": 1, "values": {"hit_points": 210}},
    )
    resp = await gm_client.get(f"/api/reference/{entry.id}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["body_md"] == "He keeps his crown in the peat."
    assert body["stats"]["values"]["hit_points"] == 210
    assert body["source"]["pack_name"] == "Gm Notes"


async def test_a_record_in_a_campaign_pack_is_invisible_to_outsiders(
    player_client: AsyncClient, db, campaign
):
    campaign_pack = await make_pack(
        db, key="our-table", scope="campaign", campaign_id=campaign.id
    )
    entry = await make_entry(
        db, campaign_pack, slug="fen-drake", name="Fen Drake", visibility="members"
    )
    assert (await player_client.get(f"/api/reference/{entry.id}")).status_code == 404


# ── Pack status ───────────────────────────────────────────────────────────────


async def test_a_disabled_pack_vanishes_from_results(
    gm_client: AsyncClient, db, instance_pack
):
    entry = await make_entry(
        db, instance_pack, slug="gloomfen-warden", name="Gloomfen Warden"
    )
    before = await gm_client.get(
        "/api/game-systems/dnd5e/reference", params={"q": "gloomfen"}
    )
    assert len(before.json()) == 1

    instance_pack.status = "disabled"
    await db.flush()

    after = await gm_client.get(
        "/api/game-systems/dnd5e/reference", params={"q": "gloomfen"}
    )
    assert after.json() == []
    assert (await gm_client.get(f"/api/reference/{entry.id}")).status_code == 404


async def test_an_importing_pack_is_not_searchable(gm_client: AsyncClient, db):
    pack = await make_pack(db, key="half-there", status="importing")
    await make_entry(db, pack, slug="gloomfen-warden", name="Gloomfen Warden")
    resp = await gm_client.get(
        "/api/game-systems/dnd5e/reference", params={"q": "gloomfen"}
    )
    assert resp.json() == []


# ── Filters ───────────────────────────────────────────────────────────────────


async def test_kind_and_level_filters(gm_client: AsyncClient, db, instance_pack):
    await make_entry(
        db, instance_pack, slug="cinder-moth", name="Cinder Moth", level=0.25
    )
    await make_entry(db, instance_pack, slug="fen-drake", name="Fen Drake", level=6)
    await make_entry(
        db,
        instance_pack,
        slug="lantern-of-quiet-hours",
        name="Lantern of Quiet Hours",
        kind="spell",
        level=2,
    )

    only_spells = await gm_client.get(
        "/api/game-systems/dnd5e/reference", params={"kind": "spell"}
    )
    assert [row["name"] for row in only_spells.json()] == ["Lantern of Quiet Hours"]

    mid = await gm_client.get(
        "/api/game-systems/dnd5e/reference",
        params={"kind": "creature", "level_min": 1, "level_max": 10},
    )
    assert [row["name"] for row in mid.json()] == ["Fen Drake"]


async def test_results_carry_their_source_and_whether_they_have_stats(
    gm_client: AsyncClient, db
):
    licence = {
        "id": "custom-open",
        "name": "Emberhollow Open Terms",
        "url": None,
        "notice": "Shared under the Emberhollow Open Terms.",
        "redistributable": True,
    }
    pack = await make_pack(db, key="emberhollow-bestiary", licence=licence)
    await make_entry(
        db,
        pack,
        slug="fen-drake",
        name="Fen Drake",
        stats={"system": "dnd5e", "schema_version": 1, "values": {"hit_points": 84}},
        traits=["dragon", "bog"],
    )
    resp = await gm_client.get("/api/game-systems/dnd5e/reference", params={"q": "fen"})
    row = resp.json()[0]
    assert row["has_stats"] is True
    assert row["traits"] == ["dragon", "bog"]
    assert row["source"]["licence"]["notice"].startswith("Shared under")
    assert row["source"]["pack_id"] == str(pack.id)


async def test_the_search_is_scoped_to_one_game_system(gm_client: AsyncClient, db):
    systems = await game_system_service.ensure_builtin_systems(db)
    pf2e_pack = await make_pack(db, key="pf-bestiary", system_id=systems["pf2e"].id)
    await make_entry(db, pf2e_pack, slug="fen-drake", name="Fen Drake")

    assert (
        await gm_client.get("/api/game-systems/dnd5e/reference", params={"q": "fen"})
    ).json() == []
    assert (
        len(
            (
                await gm_client.get(
                    "/api/game-systems/pf2e/reference", params={"q": "fen"}
                )
            ).json()
        )
        == 1
    )


async def test_an_unknown_system_key_returns_nothing_rather_than_erroring(
    gm_client: AsyncClient, db, instance_pack
):
    await make_entry(db, instance_pack, slug="fen-drake", name="Fen Drake")
    resp = await gm_client.get("/api/game-systems/not-a-system/reference")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.parametrize("query", ["gloom%", "gloom_", "gloom\\"])
async def test_like_metacharacters_in_the_query_are_not_wildcards(
    gm_client: AsyncClient, db, instance_pack, query
):
    await make_entry(db, instance_pack, slug="gloomfen-warden", name="Gloomfen Warden")
    resp = await gm_client.get("/api/game-systems/dnd5e/reference", params={"q": query})
    assert resp.status_code == 200
    assert [row["name"] for row in resp.json()] == []


async def test_search_requires_a_session(anon_client: AsyncClient):
    resp = await anon_client.get("/api/game-systems/dnd5e/reference")
    assert resp.status_code == 401


async def test_a_second_campaigns_pack_is_not_visible_to_the_first(
    gm_client: AsyncClient, db, campaign, gm_user
):
    other = Campaign(name="Second Table", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    db.add(CampaignMember(campaign_id=other.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()
    other_pack = await make_pack(
        db, key="their-table", scope="campaign", campaign_id=other.id
    )
    await make_entry(
        db, other_pack, slug="fen-drake", name="Fen Drake", visibility="members"
    )

    resp = await gm_client.get(
        "/api/game-systems/dnd5e/reference",
        params={"campaign_id": str(campaign.id)},
    )
    assert resp.json() == []


async def test_the_paged_search_keeps_another_campaigns_packs_out(
    gm_client: AsyncClient, dnd5e_campaign, db
):
    """The caller runs a campaign of the same game system, but not this one."""
    from app.models.campaign import Campaign
    from app.models.user import User

    other = User(
        oidc_sub="o-9",
        oidc_issuer="https://i.example",
        email="o9@example.com",
        display_name="Other",
    )
    db.add(other)
    await db.flush()
    elsewhere = Campaign(
        name="Elsewhere",
        owner_id=other.id,
        game_system_id=dnd5e_campaign.game_system_id,
    )
    db.add(elsewhere)
    await db.flush()
    theirs = await make_pack(
        db, key="theirs", scope="campaign", campaign_id=elsewhere.id
    )
    await make_entry(db, theirs, slug="gloomfen", name="Gloomfen Thing")
    resp = await gm_client.get(
        "/api/game-systems/dnd5e/reference/page",
        params={"q": "Gloomfen", "campaign_id": str(elsewhere.id)},
    )
    assert resp.status_code == 403, resp.text
