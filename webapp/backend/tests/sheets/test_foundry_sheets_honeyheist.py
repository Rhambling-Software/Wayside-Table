"""Character sheets and Foundry for Honey Heist (#1528,
docs/design/foundry-honeyheist.md), on the real service and routes.

The discussions tests' Amberwake, made a Honey Heist campaign with a paired
honey-heist world: Priya plays Ossian Vale as a bear. The Foundry side is the
hand-built Boris fixture (tests/fixtures/foundry_honeyheist).
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models.foundry import FoundryCommand, FoundryLink, FoundryWorld
from app.models.lore_entry import LoreEntry, LoreType
from app.models.sheet import CharacterSheet
from app.services import (
    foundry_link,
    foundry_push,
    foundry_sheets,
    game_system_service,
    sheet_definitions_service,
    sheet_service,
)
from tests.foundry.conftest import ClockedRedis

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "foundry_honeyheist"
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
ACTOR = "BORIS00000000001"


def boris() -> dict:
    return json.loads((FIXTURES / "boris.json").read_text())


@pytest.fixture
def redis(monkeypatch):
    fake = ClockedRedis()
    monkeypatch.setattr(foundry_link, "redis_client", lambda: fake)
    return fake


async def setup(db, world, *, module_version="5.3.0-rc1", system_id="honey-heist"):
    systems = await game_system_service.ensure_builtin_systems(db)
    await sheet_definitions_service.ensure_builtin(db)
    campaign = world.campaign
    campaign.game_system_id = systems["honeyheist"].id
    page = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.player_character,
        title="Ossian Vale",
        body="",
    )
    db.add(page)
    await db.flush()
    character = world.characters["Ossian Vale"]
    character.lore_entry_id = page.id
    row = FoundryWorld(
        campaign_id=campaign.id,
        world_id="whh",
        world_title="[test] Honey Heist",
        system_id=system_id,
        system_version="1.80",
        core_version="14.369",
        module_version=module_version,
        paired_by_user_id=world.users["dana"].id,
    )
    db.add(row)
    await db.flush()
    sheet = await sheet_service.create_sheet(
        db,
        campaign.id,
        page.id,
        world.users["dana"],
        {
            "data": {
                "name": "Ossian Vale",
                "descriptor": "Slick",
                "kind": "Honey badger",
                "role": "Face",
                "hat": "Trilby",
                "bear": 2,
                "relationships": [{"name": "Ursula", "relationship": "Cousin"}],
            },
            "entries": [],
        },
    )
    await db.flush()
    return page, sheet, row, character


def url(world, character, tail):
    return (
        f"/api/campaigns/{world.campaign.id}/characters/{character.id}/foundry/{tail}"
    )


async def link_of(db, character):
    return await db.scalar(
        select(FoundryLink)
        .where(
            FoundryLink.source_id == character.id,
            FoundryLink.source_type == "character_sheet",
        )
        .execution_options(populate_existing=True)
    )


async def _sheet_row(db, sheet):
    return await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == uuid.UUID(str(sheet["id"])))
        .execution_options(populate_existing=True)
    )


async def _sent(api, world, db, redis, actor=None):
    """Sent, and Foundry's answer stored: a linked, chosen character."""
    page, sheet, row, character = await setup(db, world)
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert r.status_code == 202, r.text
    cmd = await db.scalar(select(FoundryCommand))
    await foundry_push.apply_result(
        db,
        cmd.campaign_id,
        cmd.id,
        {
            "ok": True,
            "result": {
                "document_id": ACTOR,
                "created": True,
                "build": {"actor": actor or boris()},
            },
        },
        NOW,
    )
    await db.flush()
    return page, sheet, row, character, cmd


async def test_a_send_carries_the_keys_the_stats_and_the_section(api, world, db, redis):
    page, sheet, row, character = await setup(db, world)
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["available"] is True and state["state"] == "none"
    assert state["old_module"] is False
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert r.status_code == 202, r.text
    cmd = await db.scalar(select(FoundryCommand))
    p = cmd.payload
    assert cmd.kind == "create_character" and p["system"] == "honeyheist"
    s = p["document"]["system"]
    assert s["stats"] == {"bear": 2, "criminal": 4}
    assert (s["descriptor"], s["bear-type"], s["role"], s["hat"]) == (
        "slick",
        "honey-badger",
        "face",
        "tribly",
    )
    assert "disguise" not in s
    assert p["biography"]["relationships"].startswith("<h2>Relationships</h2>")
    assert "Ursula" in p["biography"]["relationships"]
    assert any(f["path"] == "system.bear-type" for f in p["read"]["paths"])


async def test_a_send_needs_the_53_module(api, world, db, redis):
    page, sheet, row, character = await setup(db, world, module_version="5.2.0")
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["old_module"] is True
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert (
        r.status_code == 409 and "Update the Quest Board module" in r.json()["detail"]
    )
    assert foundry_sheets.module_ok("5.2.0", "pf2e")
    assert not foundry_sheets.module_ok("5.2.0", "honeyheist")
    assert foundry_sheets.module_ok("5.3.0-rc1", "honeyheist")


async def test_a_result_links_reports_the_hat_and_a_pull_is_a_no_op(
    api, world, db, redis
):
    page, sheet, row, character = await setup(db, world)
    data = (await _sheet_row(db, sheet)).data
    assert data["hat"] == "Trilby"
    # A hat Foundry has no key for.
    sheet_row = await _sheet_row(db, sheet)
    sheet_row.data = {**sheet_row.data, "hat": "A flat cap"}
    await db.flush()
    await api("priya", "POST", url(world, character, "send"), json={})
    cmd = await db.scalar(select(FoundryCommand))
    assert cmd.payload["document"]["system"]["hat"] == ""
    done = await foundry_push.apply_result(
        db,
        cmd.campaign_id,
        cmd.id,
        {
            "ok": True,
            "result": {
                "document_id": ACTOR,
                "created": True,
                "build": {"actor": boris()},
            },
        },
        NOW,
    )
    await db.flush()
    assert done.status == "done"
    await db.refresh(character)
    assert character.foundry_document_id == ACTOR
    link = await link_of(db, character)
    assert link.baseline_hash == link.foundry_build_hash
    assert link.foundry_build["system"] == "honeyheist"
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] == "linked"
    assert {"kind": "hat_not_sent", "text": "A flat cap"} in state["report"]

    # The watch frame names the paths and no play paths.
    frame = foundry_sheets.watch_frame(True, [ACTOR], "honeyheist")
    assert frame["play"]["paths"] == []
    assert any(f["path"] == "system.stats.bear" for f in frame["build"]["paths"])

    # A play report changes nothing: there is no play state.
    received, written = await foundry_sheets.apply_play(
        db,
        row.campaign_id,
        row.id,
        {"actors": [{"id": ACTOR, "actor": boris()}]},
        NOW,
        system_key="honeyheist",
    )
    assert (received, written) == (1, 0)


async def test_a_second_send_with_nothing_new_is_unchanged(api, world, db, redis):
    page, sheet, row, character, cmd = await _sent(api, world, db, redis)
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert r.status_code in (200, 202), r.text
    assert r.json().get("delivery") == "unchanged" or r.json().get("created") is False


async def test_a_gm_edit_in_foundry_shows_as_a_difference_and_reads_in(
    api, world, db, redis
):
    page, sheet, row, character, cmd = await _sent(api, world, db, redis)
    actor = boris()
    actor["system"]["stats"] = {"bear": 5, "criminal": 1}
    actor["system"]["role"] = "thief"
    actor["system"]["biography"] = "<p>Edited above.</p>"
    stored = await foundry_sheets.store_build(
        db, row.campaign_id, row.id, {"id": ACTOR, "actor": actor}, NOW, "honeyheist"
    )
    assert stored
    await db.flush()
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] == "differs"
    diff = (await api("priya", "GET", url(world, character, "diff"))).json()
    version = (await _sheet_row(db, sheet)).version
    from unittest.mock import patch

    from app.tasks import foundry_tasks

    with patch.object(foundry_tasks.auto_send_sheet, "delay"):
        r = await api(
            "priya",
            "POST",
            url(world, character, "update"),
            json={
                "confirm": True,
                "expected_version": version,
                "expected_hash": diff["hash"],
            },
        )
    assert r.status_code == 200, r.text
    after = await _sheet_row(db, sheet)
    assert after.data["bear"] == 5 and after.data["role"] == "Thief"
    assert after.data["relationships"] == [{"name": "Ursula", "relationship": "Cousin"}]


async def test_a_first_link_can_keep_foundrys_bear(api, world, db, redis):
    page, sheet, row, character = await setup(db, world)
    character.foundry_document_id = ACTOR
    character.foundry_link_source = "gm"
    await db.flush()
    assert await foundry_sheets.store_build(
        db, row.campaign_id, row.id, {"id": ACTOR, "actor": boris()}, NOW, "honeyheist"
    )
    r = await api(
        "priya", "POST", url(world, character, "choose"), json={"choice": "foundry"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["committed"] is False
    version = (await _sheet_row(db, sheet)).version
    r = await api(
        "priya",
        "POST",
        url(world, character, "choose"),
        json={"choice": "foundry", "confirm": True, "expected_version": version},
    )
    assert r.status_code == 200, r.text
    after = await _sheet_row(db, sheet)
    assert after.data["bear"] == 4 and after.data["kind"] == "Grizzly"
    assert after.data["hat"] == "Fez and Crown"
    assert after.data["disguise.top"] == "Trench Coat"
    link = await link_of(db, character)
    assert link.baseline_hash == link.foundry_build_hash


async def test_a_first_link_can_keep_quest_boards(api, world, db, redis):
    page, sheet, row, character = await setup(db, world)
    character.foundry_document_id = ACTOR
    character.foundry_link_source = "gm"
    await db.flush()
    assert await foundry_sheets.store_build(
        db, row.campaign_id, row.id, {"id": ACTOR, "actor": boris()}, NOW, "honeyheist"
    )
    r = await api(
        "priya", "POST", url(world, character, "choose"), json={"choice": "quest_board"}
    )
    assert r.status_code == 200, r.text
    paths = {line["path"] for line in r.json()["lines"] if line["kind"] == "value"}
    assert {"bear", "role", "descriptor"} <= paths
    r = await api(
        "priya",
        "POST",
        url(world, character, "choose"),
        json={"choice": "quest_board", "confirm": True},
    )
    assert r.status_code == 200, r.text
    cmd = await db.scalar(select(FoundryCommand))
    assert cmd.kind == "update_character" and cmd.payload["adopt"] is True
    assert cmd.payload["document"]["system"]["stats"] == {"bear": 2, "criminal": 4}


async def test_another_world_never_takes_a_honey_heist_campaigns_characters(
    api, world, db, redis
):
    page, sheet, row, character = await setup(db, world, system_id="pf2e")
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert r.status_code == 409
    assert "Honey Heist" in r.json()["detail"] and "pf2e" in r.json()["detail"]
    assert (
        await foundry_sheets.store_build(
            db,
            row.campaign_id,
            row.id,
            {"id": "X", "actor": boris()},
            NOW,
            system_key="swade",
        )
        is False
    )


async def test_the_member_summary_for_a_linked_bear(api, world, db, redis):
    """Members shows Bear and Criminal from the two member fields."""
    from app.foundry.adapters import adapter_for
    from app.services import foundry_members

    a = adapter_for("honeyheist")
    assert foundry_members.supports_members(a)
    assert [f.key for f in foundry_members.fields_for(a)] == ["bear", "criminal"]
