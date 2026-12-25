"""Character sheets and Foundry for D&D 5e (#1399, docs/design/foundry-dnd5e.md
§5-§7), on the real service and routes.

The discussions tests' Amberwake, made a 5e campaign with a paired dnd5e
world: Priya plays Ossian Vale. The Foundry side is the stripped Wren fixture
(tests/fixtures/foundry_dnd5e).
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
from app.models.sheet import CharacterSheet, CharacterSheetVersion
from app.services import (
    foundry_link,
    foundry_push,
    foundry_sheets,
    game_system_service,
    sheet_definitions_service,
    sheet_service,
)
from tests.foundry.conftest import ClockedRedis

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "foundry_dnd5e"
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def wren() -> dict:
    return json.loads((FIXTURES / "wren3.json").read_text())


@pytest.fixture
def redis(monkeypatch):
    fake = ClockedRedis()
    monkeypatch.setattr(foundry_link, "redis_client", lambda: fake)
    return fake


async def setup(db, world, *, module_version="5.1.0-rc1"):
    systems = await game_system_service.ensure_builtin_systems(db)
    await sheet_definitions_service.ensure_builtin(db)
    campaign = world.campaign
    campaign.game_system_id = systems["dnd5e"].id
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
        world_id="w5e",
        world_title="[test] 5e",
        system_id="dnd5e",
        system_version="6.0.6",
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
                "level": 3,
                "abilities.dex.score": 16,
                "abilities.dex.save_prof": True,
                "skills.stealth.prof": "proficient",
                "spellcasting.ability": "wis",
                "spellcasting.progression": "half",
                "hp_levels": [{"level": 2, "method": "roll", "value": 7}],
            },
            "entries": [
                {
                    "field": "class",
                    "kind": "class",
                    "name": "Ranger",
                    "fields": {"subclass": "Hunter"},
                    # No rules record: the hit die the sheet's maximum needs.
                    "overrides": {"hit_die": 10},
                },
                {"field": "species", "kind": "ancestry", "name": "Human"},
                {
                    "field": "inventory",
                    "kind": "item",
                    "name": "Longbow",
                    "fields": {"qty": 1, "equipped": True},
                },
                {
                    "field": "spells",
                    "kind": "spell",
                    "name": "Cure Wounds",
                    "fields": {"prepared": True},
                },
            ],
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


async def test_a_5e_send_carries_the_class_its_hit_points_and_the_rules(
    api, world, db, redis
):
    page, sheet, row, character = await setup(db, world)
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["available"] is True and state["state"] == "none"
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert r.status_code == 202, r.text
    cmd = await db.scalar(select(FoundryCommand))
    p = cmd.payload
    assert cmd.kind == "create_character"
    assert p["system"] == "dnd5e" and p["rules"] == "2024"
    assert p["class"]["name"] == "Ranger" and p["class"]["subclass"] == "Hunter"
    assert p["class"]["hp"] == {"1": "max", "2": 7, "3": "avg"}
    assert p["report_notes"] == [{"kind": "hp_average", "levels": [3]}]
    assert p["document"]["system"]["abilities"]["dex"] == {"value": 16, "proficient": 1}
    assert {i["name"]: i["type"] for i in p["items"]} == {
        "Human": "race",
        "Longbow": "item",
        "Cure Wounds": "spell",
    }
    # The module reads back the 5e paths.
    assert any(f["path"] == "system.abilities.dex.value" for f in p["read"]["paths"])


async def test_the_campaigns_rules_edition_goes_with_the_send(api, world, db, redis):
    page, sheet, row, character = await setup(db, world)
    # Set by the campaign's settings (D371); read here as it would be.
    world.campaign.dnd5e_rules = "2014"
    assert foundry_sheets.rules_edition(world.campaign) == "2014"
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert r.status_code == 202, r.text
    cmd = await db.scalar(select(FoundryCommand))
    assert cmd.payload["rules"] == "2014"


async def test_a_5e_send_needs_the_51_module(api, world, db, redis):
    page, sheet, row, character = await setup(db, world, module_version="5.0.1")
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["old_module"] is True
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert (
        r.status_code == 409 and "Update the Wayside Table module" in r.json()["detail"]
    )
    assert foundry_sheets.module_ok("5.0.1", "pf2e")
    assert not foundry_sheets.module_ok("5.0.1", "dnd5e")
    assert foundry_sheets.module_ok("5.1.0-rc1", "dnd5e")


async def test_a_result_links_reports_and_the_pull_writes_play_state(
    api, world, db, redis
):
    page, sheet, row, character = await setup(db, world)
    await api("priya", "POST", url(world, character, "send"), json={})
    cmd = await db.scalar(select(FoundryCommand))
    done = await foundry_push.apply_result(
        db,
        cmd.campaign_id,
        cmd.id,
        {
            "ok": True,
            "result": {
                "document_id": "WREN5E00000001",
                "created": True,
                "build": {"actor": wren()},
                "missing": ["Invented Feat"],
                "other_edition": ["Longbow"],
            },
        },
        NOW,
    )
    await db.flush()
    assert done.status == "done"
    await db.refresh(character)
    assert character.foundry_document_id == "WREN5E00000001"
    link = await link_of(db, character)
    assert link.baseline_hash == link.foundry_build_hash
    assert link.foundry_build["system"] == "dnd5e"
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] == "linked"
    kinds = {line["kind"]: line for line in state["report"]}
    assert kinds["skipped"]["name"] == "Invented Feat"
    assert kinds["other_edition"] == {
        "kind": "other_edition",
        "rules": "2014",
        "names": ["Longbow"],
    }
    assert kinds["hp_average"]["levels"] == [3]
    assert "multiclass" not in kinds

    # The watch frame names the 5e paths.
    frame = foundry_sheets.watch_frame(True, ["WREN5E00000001"], "dnd5e")
    assert any(f["path"] == "statuses" for f in frame["play"]["paths"])

    # The pull: hit points, a condition and a death save, no version.
    sheet_id = uuid.UUID(str(sheet["id"]))
    versions = len(
        (
            await db.scalars(
                select(CharacterSheetVersion).where(
                    CharacterSheetVersion.sheet_id == sheet_id
                )
            )
        ).all()
    )
    actor = wren()
    actor["system"]["attributes"]["hp"] = {"value": 12, "temp": 3, "max": 28}
    actor["system"]["attributes"]["death"] = {"success": 1, "failure": 0}
    actor["statuses"] = ["poisoned"]
    received, written = await foundry_sheets.apply_play(
        db,
        row.campaign_id,
        row.id,
        {"actors": [{"id": "WREN5E00000001", "actor": actor}]},
        NOW,
        system_key="dnd5e",
    )
    assert (received, written) == (1, 1)
    after = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    assert after.resources["hp"]["current"] == 12 and after.resources["hp"]["temp"] == 3
    assert after.resources["conditions"]["poisoned"]["value"] == 1
    track = after.resources["death_saves.successes"]
    assert track == 1 or track.get("value") == 1
    assert (
        len(
            (
                await db.scalars(
                    select(CharacterSheetVersion).where(
                        CharacterSheetVersion.sheet_id == sheet_id
                    )
                )
            ).all()
        )
        == versions
    )


async def test_a_pf2e_world_never_takes_a_5e_campaigns_characters(
    api, world, db, redis
):
    page, sheet, row, character = await setup(db, world)
    row.system_id = "pf2e"
    await db.flush()
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert r.status_code == 409
    assert (
        await foundry_sheets.store_build(
            db,
            row.campaign_id,
            row.id,
            {"id": "X", "actor": wren()},
            NOW,
            system_key="swade",
        )
        is False
    )


# ── The rc1 live check: reading a 5e build back into the sheet ───────────────


ACTOR5E = "WREN5E00000001"


async def _sheet_row(db, sheet):
    return await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == uuid.UUID(str(sheet["id"])))
        .execution_options(populate_existing=True)
    )


async def _observe5e(db, row, actor):
    stored = await foundry_sheets.store_build(
        db, row.campaign_id, row.id, {"id": ACTOR5E, "actor": actor}, NOW, "dnd5e"
    )
    await db.flush()
    return stored


def _wren_at(level: int) -> dict:
    actor = wren()
    for item in actor["items"]:
        if item["type"] == "class":
            item["system"]["levels"] = level
    return actor


async def _linked5e(api, world, db, redis):
    """Sent, and Foundry's answer stored: a linked, chosen 5e character."""
    page, sheet, row, character = await setup(db, world)
    await api("priya", "POST", url(world, character, "send"), json={})
    cmd = await db.scalar(select(FoundryCommand))
    await foundry_push.apply_result(
        db,
        cmd.campaign_id,
        cmd.id,
        {
            "ok": True,
            "result": {
                "document_id": ACTOR5E,
                "created": True,
                "build": {"actor": wren()},
            },
        },
        NOW,
    )
    await db.flush()
    return page, sheet, row, character


async def test_a_5e_first_link_can_keep_foundrys_character(api, world, db, redis):
    page, sheet, row, character = await setup(db, world)
    character.foundry_document_id = ACTOR5E
    character.foundry_link_source = "gm"
    await db.flush()
    assert await _observe5e(db, row, _wren_at(4))
    r = await api(
        "priya", "POST", url(world, character, "choose"), json={"choice": "foundry"}
    )
    assert r.status_code == 200, r.text  # was 422: "Pathbuilder builds are for…"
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
    assert after.data["level"] == 4
    names = {(e.get("field"), e.get("name")) for e in after.entries}
    assert ("class", "Ranger") in names
    link = await link_of(db, character)
    assert link.baseline_hash == link.foundry_build_hash


async def test_5e_update_from_foundry_reads_a_level_in_and_releases_a_held_send(
    api, world, db, redis
):
    from unittest.mock import patch

    from app.tasks import foundry_tasks

    page, sheet, row, character = await _linked5e(api, world, db, redis)
    assert await _observe5e(db, row, _wren_at(4))
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] == "differs"
    # A change made in Wayside Table now waits for Foundry's (D374).
    out = await foundry_sheets.auto_send(
        db, redis, uuid.UUID(str(sheet["id"])), world.users["priya"].id, now=NOW
    )
    assert out == "held"
    diff = (await api("priya", "GET", url(world, character, "diff"))).json()
    version = (await _sheet_row(db, sheet)).version
    with patch.object(foundry_tasks.auto_send_sheet, "delay") as delay:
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
    assert r.status_code == 200, r.text  # was 422
    assert (await _sheet_row(db, sheet)).data["level"] == 4
    delay.assert_called_once()  # the held change goes now
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] == "linked" and not state["held"]


async def test_a_consumable_deleted_in_foundry_is_a_build_change(api, world, db, redis):
    page, sheet, row, character = await _linked5e(api, world, db, redis)
    actor = wren()
    actor["items"] = [i for i in actor["items"] if i["name"] != "Arrows"]
    assert await _observe5e(db, row, actor)
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] == "differs"  # the next automatic send must wait
    diff = (await api("priya", "GET", url(world, character, "diff"))).json()
    assert {"kind": "removed", "field": "inventory", "name": "Arrows"} in diff["lines"]
    out = await foundry_sheets.auto_send(
        db, redis, uuid.UUID(str(sheet["id"])), world.users["priya"].id, now=NOW
    )
    assert out == "held"


async def _pull_hp(db, row, actor, sheet):
    await foundry_sheets.apply_play(
        db,
        row.campaign_id,
        row.id,
        {"actors": [{"id": ACTOR5E, "actor": actor}]},
        NOW,
        system_key="dnd5e",
    )
    await db.flush()
    return (await _sheet_row(db, sheet)).resources["hp"]["current"]


async def test_in_step_foundrys_maximum_bounds_the_pulled_hit_points(
    api, world, db, redis
):
    page, sheet, row, character = await _linked5e(api, world, db, redis)
    actor = wren()
    actor["system"]["attributes"]["hp"] = {"value": 35, "temp": 0, "max": 40}
    # Above the sheet's own maximum (no rules pack here): Foundry's is the bound.
    assert await _pull_hp(db, row, actor, sheet) == 35


async def test_out_of_step_the_sheets_maximum_still_bounds_them(api, world, db, redis):
    page, sheet, row, character = await _linked5e(api, world, db, redis)
    actor = _wren_at(4)  # a level-up not brought in yet (#1443)
    actor["system"]["attributes"]["hp"] = {"value": 99, "temp": 0, "max": 99}
    assert await _observe5e(db, row, actor)
    current = await _pull_hp(db, row, actor, sheet)
    assert current < 99


async def test_a_page_with_no_sheet_has_no_sheet_and_cannot_be_sent(
    api, world, db, redis
):
    page, sheet, row, character = await setup(db, world)
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["has_sheet"] is True and state["can_send"] is True
    await db.delete(await _sheet_row(db, sheet))
    await db.flush()
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    # The page is there; the sheet is not (was True: it meant "has a page").
    assert state["has_sheet"] is False and state["can_send"] is False


async def test_a_consumables_count_alone_is_not_a_build_change(api, world, db, redis):
    page, sheet, row, character = await _linked5e(api, world, db, redis)
    actor = wren()
    for item in actor["items"]:
        if item["name"] == "Arrows":
            item["system"]["quantity"] = 3
    assert await _observe5e(db, row, actor)
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] == "linked"


# ── The rc4 live check: suggested updates for a 5e character ────────────────


SPOON = {
    "_id": "SPOON00000001",
    "name": "[test] Tin Spoon",
    "type": "loot",
    "system": {"quantity": 1},
}


async def _gained(db, character):
    from app.models.foundry import FoundrySuggestion

    return (
        await db.scalars(
            select(FoundrySuggestion)
            .where(
                FoundrySuggestion.character_id == character.id,
                FoundrySuggestion.status == "pending",
                FoundrySuggestion.kind == "gained",
            )
            .execution_options(populate_existing=True)
        )
    ).all()


def _with(*extra) -> dict:
    actor = wren()
    actor["items"] = actor["items"] + [dict(i) for i in extra]
    return actor


async def test_a_5e_item_picked_up_in_foundry_is_suggested_once_and_stays(
    api, world, db, redis
):
    page, sheet, row, character = await _linked5e(api, world, db, redis)
    assert await _observe5e(db, row, _with(SPOON))
    spoons = [s for s in await _gained(db, character) if s.name == "[test] Tin Spoon"]
    assert len(spoons) == 1
    first = spoons[0].id
    # The automatic send that the picked-up item holds (or sends) changes
    # nothing about the suggestion...
    await foundry_sheets.auto_send(
        db, redis, uuid.UUID(str(sheet["id"])), world.users["priya"].id, now=NOW
    )
    assert await _observe5e(db, row, _with(SPOON))
    # ...nor does a send's result, nor the follow-up it notes.
    await api("priya", "POST", url(world, character, "send"), json={})
    cmd = await db.scalar(
        select(FoundryCommand)
        .where(FoundryCommand.status == "queued")
        .order_by(FoundryCommand.created_at.desc())
        .limit(1)
    )
    if cmd is not None:
        await foundry_push.apply_result(
            db,
            cmd.campaign_id,
            cmd.id,
            {
                "ok": True,
                "result": {
                    "document_id": ACTOR5E,
                    "created": False,
                    "build": {"actor": _with(SPOON)},
                },
            },
            NOW,
        )
        await db.flush()
    assert await _observe5e(db, row, _with(SPOON))
    spoons = [s for s in await _gained(db, character) if s.name == "[test] Tin Spoon"]
    assert [s.id for s in spoons] == [first]


async def test_a_5e_build_row_is_never_suggested_flagged_or_not(api, world, db, redis):
    page, sheet, row, character = await _linked5e(api, world, db, redis)
    flagged = {
        "_id": "FLAG00000001",
        "name": "Ours by flag",
        "type": "equipment",
        "system": {"quantity": 1},
        "flags": {"quest-board": {"row": "some-row"}},
    }
    assert await _observe5e(db, row, _with(flagged))
    names = {s.name for s in await _gained(db, character)}
    # The sheet's Longbow is unflagged in Foundry (read in, not sent): gear.
    assert "Longbow" not in names
    assert "Ours by flag" not in names
    # Gear that is not on the sheet is still Foundry's to offer.
    assert "Shortsword" in names


async def test_a_5e_first_link_with_foundrys_character_suggests_no_build_gear(
    api, world, db, redis
):
    page, sheet, row, character = await setup(db, world)
    character.foundry_document_id = ACTOR5E
    character.foundry_link_source = "gm"
    await db.flush()
    assert await _observe5e(db, row, _wren_at(4))
    version = (await _sheet_row(db, sheet)).version
    r = await api(
        "priya",
        "POST",
        url(world, character, "choose"),
        json={"choice": "foundry", "confirm": True, "expected_version": version},
    )
    assert r.status_code == 200, r.text
    assert await _observe5e(db, row, _wren_at(4))
    assert {s.name for s in await _gained(db, character)} == set()
    # A thing picked up afterwards is treasure to offer.
    actor = _wren_at(4)
    actor["items"].append(dict(SPOON))
    assert await _observe5e(db, row, actor)
    assert {s.name for s in await _gained(db, character)} == {"[test] Tin Spoon"}


async def test_a_stale_suggestion_for_a_build_row_is_cleared(api, world, db, redis):
    from app.models.foundry import FoundrySuggestion

    page, sheet, row, character = await _linked5e(api, world, db, redis)
    longbow = next(i for i in wren()["items"] if i["name"] == "Longbow")
    db.add(
        FoundrySuggestion(
            id=uuid.uuid4(),
            campaign_id=character.campaign_id,
            character_id=character.id,
            kind="gained",
            item_key=longbow["_id"],
            foundry_item_id=longbow["_id"],
            name="Longbow",
            qty=1,
            created_at=NOW,
        )
    )
    await db.flush()
    assert await _observe5e(db, row, wren())
    assert "Longbow" not in {s.name for s in await _gained(db, character)}


@pytest.mark.parametrize(
    ("said", "kinds"),
    [
        # Foundry had its own roll for level 3: no average was used (#1770).
        ({"hp_kept": [3]}, []),
        ({"hp_kept": [2]}, ["hp_average"]),
        ({"hp_kept": "3"}, ["hp_average"]),
        # Two classes there: their levels and hit points were left alone.
        ({"multiclass": True}, ["multiclass"]),
        ({"multiclass": "yes"}, ["hp_average"]),
    ],
)
def test_the_report_says_what_foundry_kept(said, kinds):
    sent = {"report_notes": [{"kind": "hp_average", "levels": [3]}]}
    lines = foundry_sheets._report(
        sent, {}, {}, not_found=None, other_edition=None, **said
    )
    assert [line["kind"] for line in lines] == kinds


async def test_what_foundry_kept_reaches_the_page(api, world, db, redis):
    page, sheet, row, character = await setup(db, world)
    await api("priya", "POST", url(world, character, "send"), json={})
    cmd = await db.scalar(select(FoundryCommand))
    result = {
        "document_id": "WREN5E00000001",
        "created": False,
        "build": {"actor": wren()},
        "hp_kept": [3],
        "multiclass": True,
    }
    answer = {"ok": True, "result": result}
    await foundry_push.apply_result(db, cmd.campaign_id, cmd.id, answer, NOW)
    await db.flush()
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    kinds = [line["kind"] for line in state["report"]]
    assert "multiclass" in kinds
    assert "hp_average" not in kinds


async def test_sending_again_rewrites_the_send_still_waiting(api, world, db, redis):
    """A closed world's queue holds one build, and it is the latest (#1769)."""
    page, sheet, row, character = await setup(db, world)
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert r.status_code == 202, r.text
    first = await db.scalar(select(FoundryCommand))
    first.payload = {"old": True}
    await db.flush()
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert r.status_code == 200, r.text
    rows = (await db.scalars(select(FoundryCommand))).all()
    assert [c.id for c in rows] == [first.id]
    await db.refresh(first)
    assert first.status == "queued"
    assert "old" not in first.payload and first.payload["document"]


async def test_a_build_that_is_too_large_is_not_written_over_the_one_waiting(
    api, world, db, redis, monkeypatch
):
    page, sheet, row, character = await setup(db, world)
    await api("priya", "POST", url(world, character, "send"), json={})
    first = await db.scalar(select(FoundryCommand))
    first.payload = {"old": True}
    await db.flush()
    monkeypatch.setattr(foundry_sheets, "PAYLOAD_MAX", 100)
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert r.status_code == 422, r.text
    await db.refresh(first)
    assert first.payload == {"old": True}


async def test_a_create_that_may_have_landed_goes_again_as_it_was(
    api, world, db, redis
):
    """Foundry answers a create it has done by the command's id, writing
    nothing, so newer content put on it would be taken as sent (#1769)."""
    page, sheet, row, character = await setup(db, world)
    await api("priya", "POST", url(world, character, "send"), json={})
    first = await db.scalar(select(FoundryCommand))
    assert first.kind == "create_character"
    first.payload, first.attempts = {"old": True}, 1
    await db.flush()
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert r.status_code == 200, r.text
    rows = (await db.scalars(select(FoundryCommand))).all()
    assert [c.id for c in rows] == [first.id]
    await db.refresh(first)
    assert (first.status, first.payload) == ("queued", {"old": True})
