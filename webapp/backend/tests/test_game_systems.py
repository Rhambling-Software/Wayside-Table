"""Tests for the game system registry (#133)."""

from httpx import AsyncClient

from app.services import game_system_service


async def test_list_game_systems_requires_auth(anon_client: AsyncClient):
    resp = await anon_client.get("/api/game-systems")
    assert resp.status_code == 401


async def test_list_game_systems_returns_builtins(gm_client: AsyncClient):
    resp = await gm_client.get("/api/game-systems")
    assert resp.status_code == 200
    data = resp.json()
    keys = {item["key"] for item in data}
    assert keys == {"dnd5e", "pf2e", "generic", "honeyheist"}


async def test_list_game_systems_shape(gm_client: AsyncClient):
    resp = await gm_client.get("/api/game-systems")
    assert resp.status_code == 200
    by_key = {item["key"]: item for item in resp.json()}

    dnd5e = by_key["dnd5e"]
    assert dnd5e["name"] == "Dungeons & Dragons 5th Edition"
    assert dnd5e["short_name"] == "D&D 5e"
    assert dnd5e["publisher"] == "Wizards of the Coast"
    assert "5e" in dnd5e["aliases"]

    pf2e = by_key["pf2e"]
    assert pf2e["name"] == "Pathfinder Second Edition"
    assert pf2e["short_name"] == "PF2e"
    assert pf2e["publisher"] == "Paizo"
    assert "pf2e" in pf2e["aliases"]

    generic = by_key["generic"]
    assert generic["name"] == "Generic / System-Agnostic"
    assert generic["short_name"] == "Generic"
    assert generic["publisher"] is None
    assert generic["aliases"] == []

    # Each id matches the fixed ids the seed migration and the service module
    # both mirror (see game_system_service.BUILTIN_SYSTEMS).
    assert dnd5e["id"] == str(game_system_service.DND5E_SYSTEM_ID)
    assert pf2e["id"] == str(game_system_service.PF2E_SYSTEM_ID)
    assert generic["id"] == str(game_system_service.GENERIC_SYSTEM_ID)


async def test_list_game_systems_only_returns_active(gm_client: AsyncClient, db):
    """An inactive built-in system is excluded from the registry listing."""
    systems = await game_system_service.ensure_builtin_systems(db)
    systems["generic"].is_active = False
    await db.flush()

    resp = await gm_client.get("/api/game-systems")
    assert resp.status_code == 200
    keys = {item["key"] for item in resp.json()}
    assert "generic" not in keys
    assert keys == {"dnd5e", "pf2e", "honeyheist"}


async def test_ensure_builtin_systems_is_idempotent(db):
    """Calling ensure_builtin_systems twice does not duplicate rows."""
    first = await game_system_service.ensure_builtin_systems(db)
    second = await game_system_service.ensure_builtin_systems(db)
    assert first["dnd5e"].id == second["dnd5e"].id
    assert first["pf2e"].id == second["pf2e"].id
    assert first["generic"].id == second["generic"].id


async def test_each_system_lists_the_optional_rules_its_sheet_offers(
    gm_client: AsyncClient,
):
    """#1513: the campaign settings read a system's optional sheet rules here."""
    resp = await gm_client.get("/api/game-systems")
    by_key = {item["key"]: item for item in resp.json()}
    hh = {o["key"]: o for o in by_key["honeyheist"]["sheet_options"]}
    assert hh["disguise"]["label"] == "Human Believability Score (disguise)"
    assert hh["disguise"]["default"] is False
    assert by_key["dnd5e"]["sheet_options"] == []


async def test_a_gm_turns_an_optional_rule_on_and_a_bad_key_is_refused(
    gm_client: AsyncClient, campaign
):
    url = f"/api/campaigns/{campaign.id}"
    resp = await gm_client.patch(url, json={"sheet_options": {"disguise": True}})
    assert resp.status_code == 200, resp.text
    assert resp.json()["sheet_options"] == {"disguise": True}
    for bad in ({"Not A Key": True}, None, {"disguise": "maybe"}):
        resp = await gm_client.patch(url, json={"sheet_options": bad})
        assert resp.status_code == 422, bad
