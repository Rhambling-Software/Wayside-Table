"""Tests for versioned stat schemas, the stats envelope, and validation (#139).

Since lane 11 PR 7 (D205) the page's ``stats`` input is a compatibility shim:
it is checked against the creature sheet definition and written into the
page's **sheet**; ``stats`` in the response is the sheet's projection, whose
``legacy`` member (the GMs' only) is the block in the old editor's keys.
"""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_entry_version import LoreEntryVersion
from app.services import game_system_service
from app.services.game_system_service import validate_stats_values


# ── Schema seeding / self-heal ──────────────────────────────────────────────


async def test_ensure_builtin_schemas_seeds_dnd5e_and_pf2e(db: AsyncSession):
    schemas = await game_system_service.ensure_builtin_schemas(db)
    assert set(schemas.keys()) == {"dnd5e", "pf2e"}
    for key in ("dnd5e", "pf2e"):
        schema = schemas[key]
        assert schema.version == 1
        assert schema.status == "active"
        # v1 covers npc + creature only.
        assert set(schema.definition.keys()) == {"npc", "creature"}
        assert schema.definition["npc"]["groups"]
        assert schema.definition["creature"]["groups"]


async def test_ensure_builtin_schemas_is_idempotent(db: AsyncSession):
    from app.models.game_system_schema import GameSystemSchema

    first = await game_system_service.ensure_builtin_schemas(db)
    second = await game_system_service.ensure_builtin_schemas(db)
    assert first["dnd5e"].id == second["dnd5e"].id
    assert first["pf2e"].id == second["pf2e"].id

    # Calling twice does not create duplicate (system, version) rows.
    rows = (
        (
            await db.execute(
                select(GameSystemSchema).where(
                    GameSystemSchema.system_id == game_system_service.DND5E_SYSTEM_ID
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1


async def test_get_active_schema_returns_none_for_generic(db: AsyncSession):
    schema = await game_system_service.get_active_schema(
        db, game_system_service.GENERIC_SYSTEM_ID
    )
    assert schema is None


# ── stats columns are nullable ──────────────────────────────────────────────


async def test_lore_entry_stats_defaults_to_none(db: AsyncSession, campaign: Campaign):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Statless NPC",
        body="No stats here.",
    )
    db.add(entry)
    await db.flush()
    assert entry.stats is None


async def test_lore_entry_version_stats_nullable():
    version = LoreEntryVersion(
        lore_entry_id=uuid.uuid4(),
        entry_type="npc",
        title="V",
        body="b",
    )
    # No FK enforcement issue: lore_entry_id points at a non-existent row, so
    # just assert the model allows stats=None at the Python level.
    assert version.stats is None


# ── validate_stats_values (unit) ────────────────────────────────────────────


@pytest.fixture
def dnd5e_definition() -> dict:
    return game_system_service.load_builtin_schemas()["dnd5e"]["definition"]


def test_validate_stats_values_accepts_conforming_npc(dnd5e_definition: dict):
    validate_stats_values(
        dnd5e_definition,
        "npc",
        {
            "armor_class": 15,
            "hit_points": 45,
            "strength": 18,
            "size": "Medium",
            "creature_type": "Humanoid",
            "speed": "30 ft.",
            "challenge_rating": "3",
        },
    )


def test_validate_stats_values_rejects_wrong_type(dnd5e_definition: dict):
    with pytest.raises(ValueError):
        validate_stats_values(dnd5e_definition, "npc", {"armor_class": "high"})


def test_validate_stats_values_rejects_bool_for_int(dnd5e_definition: dict):
    # bool is a subclass of int in Python but must not satisfy an int field.
    with pytest.raises(ValueError):
        validate_stats_values(dnd5e_definition, "npc", {"armor_class": True})


def test_validate_stats_values_rejects_out_of_range_int(dnd5e_definition: dict):
    with pytest.raises(ValueError):
        validate_stats_values(dnd5e_definition, "npc", {"strength": 99})


def test_validate_stats_values_rejects_unknown_enum_choice(dnd5e_definition: dict):
    with pytest.raises(ValueError):
        validate_stats_values(dnd5e_definition, "npc", {"size": "Colossal"})


def test_validate_stats_values_rejects_unknown_field(dnd5e_definition: dict):
    with pytest.raises(ValueError):
        validate_stats_values(dnd5e_definition, "npc", {"mana": 10})


def test_validate_stats_values_rejects_unknown_entry_type(dnd5e_definition: dict):
    with pytest.raises(ValueError):
        validate_stats_values(dnd5e_definition, "settlement", {"armor_class": 15})


def test_validate_stats_values_allows_partial(dnd5e_definition: dict):
    # Missing fields are fine; only armor_class supplied.
    validate_stats_values(dnd5e_definition, "npc", {"armor_class": 15})


# ── Lore CRUD: the stat block is the sheet's (lane 11 PR 13) ────────────────

SHEET_ONLY = {"detail": "Stats are edited on the sheet."}


async def test_create_lore_entry_with_stats_is_refused(
    gm_client: AsyncClient, dnd5e_campaign: Campaign, db: AsyncSession
):
    resp = await gm_client.post(
        f"/api/campaigns/{dnd5e_campaign.id}/lore",
        json={
            "entry_type": "npc",
            "title": "Goblin Boss",
            "body": "A cunning goblin.",
            "stats": {"values": {"armor_class": 15, "strength": 12}},
        },
    )
    assert resp.status_code == 422, resp.text
    assert resp.json() == SHEET_ONLY
    # Nothing was made.
    found = await db.execute(
        select(LoreEntry).where(
            LoreEntry.campaign_id == dnd5e_campaign.id, LoreEntry.title == "Goblin Boss"
        )
    )
    assert found.scalars().first() is None


async def test_update_lore_entry_with_stats_is_refused_and_changes_nothing(
    gm_client: AsyncClient, dnd5e_campaign: Campaign
):
    create = await gm_client.post(
        f"/api/campaigns/{dnd5e_campaign.id}/lore",
        json={"entry_type": "creature", "title": "Owlbear", "body": "Grr."},
    )
    assert create.status_code == 201
    entry_id = create.json()["id"]

    patched = await gm_client.patch(
        f"/api/campaigns/{dnd5e_campaign.id}/lore/{entry_id}",
        json={
            "body": "Changed.",
            "stats": {"values": {"hit_points": 59, "size": "Large"}},
        },
    )
    assert patched.status_code == 422, patched.text
    assert patched.json() == SHEET_ONLY

    after = await gm_client.get(f"/api/campaigns/{dnd5e_campaign.id}/lore/{entry_id}")
    assert after.status_code == 200
    assert after.json()["entry"]["body"] == "Grr."
    assert after.json()["entry"]["stats"] is None


async def test_update_lore_entry_without_stats_still_saves(
    gm_client: AsyncClient, dnd5e_campaign: Campaign
):
    create = await gm_client.post(
        f"/api/campaigns/{dnd5e_campaign.id}/lore",
        json={"entry_type": "npc", "title": "Kobold", "body": "Small."},
    )
    entry_id = create.json()["id"]
    patched = await gm_client.patch(
        f"/api/campaigns/{dnd5e_campaign.id}/lore/{entry_id}",
        json={"body": "Small and sneaky.", "stats": None},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["body"] == "Small and sneaky."


# ── Schema endpoint ─────────────────────────────────────────────────────────


async def test_get_schema_endpoint_requires_auth(anon_client: AsyncClient):
    resp = await anon_client.get(
        f"/api/game-systems/{game_system_service.DND5E_SYSTEM_ID}/schema"
    )
    assert resp.status_code == 401


async def test_get_schema_endpoint_returns_dnd5e(gm_client: AsyncClient):
    resp = await gm_client.get(
        f"/api/game-systems/{game_system_service.DND5E_SYSTEM_ID}/schema"
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["system_id"] == str(game_system_service.DND5E_SYSTEM_ID)
    assert data["system_key"] == "dnd5e"
    assert data["version"] == 1
    assert data["status"] == "active"
    assert set(data["definition"].keys()) == {"npc", "creature"}


async def test_get_schema_endpoint_404_for_generic(gm_client: AsyncClient):
    resp = await gm_client.get(
        f"/api/game-systems/{game_system_service.GENERIC_SYSTEM_ID}/schema"
    )
    assert resp.status_code == 404
