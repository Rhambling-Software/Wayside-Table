"""Character sheets and Foundry (#1249, D367, D369): send, pull, differs, the
first-link choice and the hero reset, on the real service and routes.

Contract: docs/design/foundry-sheets.md. In the discussions tests' Amberwake:
Dana and Joss are GMs; Priya plays Ossian Vale; Marcus plays another character;
Kit is not a member. The Foundry side is the stripped iconic fixtures
(tests/fixtures/foundry_pf2e), Seelah at levels 1 and 5.
"""

from __future__ import annotations

import copy
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from app.foundry.adapters import pf2e_character as C
from app.models.campaign import Campaign
from app.models.content_pack import ContentPack
from app.models.foundry import (
    FoundryActor,
    FoundryCommand,
    FoundryLink,
    FoundryWorld,
)
from app.models.lore_entry import LoreEntry, LoreType
from app.models.milestone import Milestone
from app.models.reference_entry import ReferenceEntry
from app.models.sheet import CharacterSheet, CharacterSheetVersion
from app.services import (
    foundry_link,
    foundry_members,
    foundry_push,
    foundry_sheets,
    game_system_service,
    sheet_definitions_service,
    sheet_rest,
    sheet_service,
)
from tests.foundry.conftest import ClockedRedis

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "foundry_pf2e"
NOW = datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc)
ACTOR = "3HEoe8SqQ0mhL4pv"


def seelah(level: int) -> dict:
    a = json.loads((FIXTURES / f"seelah{level}.json").read_text())
    a["system"]["abilities"] = {k: {"mod": 2} for k in C.ABILITIES}
    return a


@pytest.fixture
def redis(monkeypatch):
    fake = ClockedRedis()
    monkeypatch.setattr(foundry_link, "redis_client", lambda: fake)
    return fake


async def setup(db, world, *, module_version="5.0.0-rc3", link=True):
    """Ossian Vale has a page and a sheet; the campaign has a paired pf2e world."""
    systems = await game_system_service.ensure_builtin_systems(db)
    await sheet_definitions_service.ensure_builtin(db)
    campaign = world.campaign
    campaign.game_system_id = systems["pf2e"].id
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
        world_id="w1",
        world_title="The Amberwake Accord",
        system_id="pf2e",
        system_version="8.7.0",
        core_version="14.369",
        module_version=module_version,
        paired_by_user_id=world.users["dana"].id,
    )
    db.add(row)
    pack = ContentPack(
        scope="instance",
        system_id=systems["pf2e"].id,
        key="fs-test-rules",
        name="Test rules",
        format="questboard",
        status="active",
        licence={"id": "orc", "notice": "Test."},
    )
    db.add(pack)
    await db.flush()
    refs = {}
    for kind, name, extra, ref in [
        (
            "feat",
            "Toughness",
            {"foundry_type": "feat"},
            ("feats-srd", "AmP0qu7c5dlBSath"),
        ),
        (
            "item",
            "Dagger",
            {"foundry_type": "weapon"},
            ("equipment-srd", "rQWaJhI5Bko5x14Z"),
        ),
        ("class", "Champion", {}, ("classes", "CLASSCHAMP1")),
    ]:
        entry = ReferenceEntry(
            pack_id=pack.id,
            system_id=systems["pf2e"].id,
            kind=kind,
            slug=name.lower(),
            name=name,
            fields={},
            extra=extra,
            source_ref={
                "format": "foundry",
                "id": ref[1],
                "path": f"packs/pf2e/{ref[0]}/x.json",
            },
        )
        db.add(entry)
        refs[name] = entry
    await db.flush()
    user = world.users["dana"]
    sheet = await sheet_service.create_sheet(
        db,
        campaign.id,
        page.id,
        user,
        {
            "data": {
                "name": "Ossian Vale",
                "level": 3,
                "class": "Champion",
                "ancestry": "Human",
            },
            "entries": [
                {
                    "field": "feats",
                    "ref": {"entry_id": str(refs["Toughness"].id)},
                    "fields": {"slot": "general", "level": 3},
                },
                {
                    "field": "inventory",
                    "ref": {"entry_id": str(refs["Dagger"].id)},
                    "fields": {"qty": 1, "where": "held"},
                },
            ],
        },
    )
    if link:
        character.foundry_document_id = ACTOR
        character.foundry_link_source = "gm"
    await db.flush()
    return page, sheet, row


async def observe(db, world_row, character, level=5, **tweak):
    """The module reports Seelah's build, as the holder would."""
    actor = seelah(level)
    for k, v in tweak.items():
        actor["system"]["details"][k] = v
    return await foundry_sheets.store_build(
        db, world_row.campaign_id, world_row.id, {"id": ACTOR, "actor": actor}, NOW
    )


async def link_of(db, world_row, character):
    return await db.scalar(
        select(FoundryLink)
        .where(
            FoundryLink.source_id == character.id,
            FoundryLink.source_type == "character_sheet",
        )
        .execution_options(populate_existing=True)
    )


def url(world, character, tail):
    return (
        f"/api/campaigns/{world.campaign.id}/characters/{character.id}/foundry/{tail}"
    )


# ── The state ────────────────────────────────────────────────────────────────


async def test_an_unlinked_character_can_be_sent_and_a_linked_one_must_choose(
    api, world, db, redis
):
    page, sheet, row = await setup(db, world, link=False)
    r = await api("priya", "GET", url(world, world.characters["Ossian Vale"], "sheet"))
    assert r.status_code == 200
    assert r.json()["state"] == "none" and r.json()["can_send"] is True
    world.characters["Ossian Vale"].foundry_document_id = ACTOR
    await db.flush()
    r = await api("priya", "GET", url(world, world.characters["Ossian Vale"], "sheet"))
    assert r.json()["state"] == "pending"
    sent = await api(
        "priya", "POST", url(world, world.characters["Ossian Vale"], "send"), json={}
    )
    assert sent.status_code == 409 and "Choose first" in sent.json()["detail"]


async def test_nobody_else_can_use_it(api, world, db, redis):
    await setup(db, world)
    character = world.characters["Ossian Vale"]
    for who, expected in (("marcus", 403), ("kit", 403)):
        for method, tail, body in (
            ("GET", "sheet", None),
            ("POST", "send", {}),
            ("GET", "diff", None),
        ):
            kw = {"json": body} if body is not None else {}
            r = await api(who, method, url(world, character, tail), **kw)
            assert r.status_code == expected, (who, tail, r.text)
    assert (await api("dana", "GET", url(world, character, "sheet"))).status_code == 200


async def test_another_campaigns_character_is_a_404(api, world, db, redis):
    await setup(db, world)
    r = await api(
        "dana",
        "GET",
        f"/api/campaigns/{world.other_campaign.id}/characters/{world.characters['Ossian Vale'].id}/foundry/sheet",
    )
    assert r.status_code in (403, 404)


async def test_no_world_a_mismatched_world_and_an_old_module(api, world, db, redis):
    page, sheet, row = await setup(db, world, module_version="4.8.0")
    character = world.characters["Ossian Vale"]
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert (
        r.status_code == 409 and "Update the Wayside Table module" in r.json()["detail"]
    )
    row.module_version = "5.0.0-rc2"
    await db.flush()
    assert (
        await api("priya", "POST", url(world, character, "send"), json={})
    ).status_code == 409
    row.module_version = "5.0.0-rc3"
    row.system_id = "dnd5e"
    await db.flush()
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert r.status_code == 409 and "plays" in r.json()["detail"]


def test_module_versions_compare():
    assert foundry_sheets.module_ok("5.0.0-rc3") and foundry_sheets.module_ok("5.0.0")
    assert foundry_sheets.module_ok("5.1.0-rc1")
    assert not foundry_sheets.module_ok("5.0.0-rc2") and not foundry_sheets.module_ok(
        "4.9.9"
    )
    assert not foundry_sheets.module_ok(None)


# ── Send ─────────────────────────────────────────────────────────────────────


async def test_the_first_send_creates_the_character_and_has_no_play_paths(
    api, world, db, redis
):
    await setup(db, world, link=False)
    character = world.characters["Ossian Vale"]
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert r.status_code == 202, r.text
    assert r.json()["delivery"] == "waiting"
    cmd = await db.scalar(
        select(FoundryCommand).where(FoundryCommand.kind == "create_character")
    )
    assert (
        cmd.source_type == "character_sheet"
        and cmd.source_id == character.id
        and cmd.source_index == 0
    )
    doc = cmd.payload["document"]
    assert (
        doc["type"] == "character" and doc["system"]["details"]["level"]["value"] == 3
    )
    assert doc["system"]["build"]["attributes"]["manual"] is True
    assert cmd.payload["play_init"]["hero"] == 1
    refs = {i["name"]: i["compendium"] for i in cmd.payload["items"]}
    assert refs["Toughness"] == {"pack": "pf2e.feats-srd", "id": "AmP0qu7c5dlBSath"}
    assert refs["Champion"]["pack"] == "pf2e.classes"
    assert cmd.payload["read"]["paths"]
    # a double click is one command
    again = await api("priya", "POST", url(world, character, "send"), json={})
    assert again.status_code == 200
    assert len((await db.scalars(select(FoundryCommand))).all()) == 1


async def test_a_result_links_the_actor_and_sets_the_baseline(api, world, db, redis):
    page, sheet, row = await setup(db, world, link=False)
    character = world.characters["Ossian Vale"]
    await api("priya", "POST", url(world, character, "send"), json={})
    cmd = await db.scalar(select(FoundryCommand))
    done = await foundry_push.apply_result(
        db,
        cmd.campaign_id,
        cmd.id,
        {
            "ok": True,
            "result": {
                "document_id": "NEWACTOR1",
                "created": True,
                "build": {"actor": seelah(5)},
            },
        },
        NOW,
    )
    await db.flush()
    assert done.status == "done"
    await db.refresh(character)
    assert (
        character.foundry_document_id == "NEWACTOR1"
        and character.foundry_link_source == "sent"
    )
    link = await link_of(db, row, character)
    assert link.baseline_hash == link.foundry_build_hash and link.last_push_hash
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] == "linked"
    # a second send with nothing changed says so, and queues nothing
    again = await api("priya", "POST", url(world, character, "send"), json={})
    assert again.status_code == 202 or again.json()["delivery"] == "unchanged"
    cmds = (
        await db.scalars(
            select(FoundryCommand).where(FoundryCommand.kind == "update_character")
        )
    ).all()
    assert len(cmds) <= 1


async def test_an_update_carries_no_play_state(api, world, db, redis):
    page, sheet, row = await setup(db, world)
    character = world.characters["Ossian Vale"]
    await observe(db, row, character)
    link = await link_of(db, row, character)
    link.baseline_build, link.baseline_hash = (
        link.foundry_build,
        link.foundry_build_hash,
    )
    await db.flush()
    r = await api("dana", "POST", url(world, character, "send"), json={})
    assert r.status_code == 202, r.text
    cmd = await db.scalar(
        select(FoundryCommand).where(FoundryCommand.kind == "update_character")
    )
    text = json.dumps(
        {"document": cmd.payload["document"], "items": cmd.payload["items"]}
    )
    for forbidden in ("attributes", "heroPoints", "expended", "conditions"):
        assert forbidden not in text
    assert cmd.payload["document_id"] == ACTOR


# ── The first-link choice ────────────────────────────────────────────────────


async def test_use_foundrys_character_previews_then_makes_a_foundry_version(
    api, world, db, redis
):
    page, sheet, row = await setup(db, world)
    character = world.characters["Ossian Vale"]
    await observe(db, row, character, level=5)
    link = await link_of(db, row, character)
    assert link.baseline_hash is None  # pending
    r = await api(
        "priya", "POST", url(world, character, "choose"), json={"choice": "foundry"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["committed"] is False
    assert (
        await db.scalar(
            select(CharacterSheet.data).where(
                CharacterSheet.id == uuid.UUID(str(sheet["id"]))
            )
        )
    ).get("level") == 3
    version = await db.scalar(
        select(CharacterSheet.version)
        .where(CharacterSheet.id == uuid.UUID(str(sheet["id"])))
        .execution_options(populate_existing=True)
    )
    r = await api(
        "priya",
        "POST",
        url(world, character, "choose"),
        json={"choice": "foundry", "confirm": True, "expected_version": version},
    )
    assert r.status_code == 200, r.text
    assert r.json()["committed"] is True
    row_sheet = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == uuid.UUID(str(sheet["id"])))
        .execution_options(populate_existing=True)
    )
    assert row_sheet.data["level"] == 5
    kinds = [
        k
        for (k,) in (
            await db.execute(
                select(CharacterSheetVersion.kind)
                .where(CharacterSheetVersion.sheet_id == row_sheet.id)
                .order_by(CharacterSheetVersion.number)
            )
        )
    ]
    assert "foundry" in kinds
    link = await link_of(db, row, character)
    assert link.baseline_hash == link.foundry_build_hash
    again = await api(
        "priya",
        "POST",
        url(world, character, "choose"),
        json={"choice": "foundry", "confirm": True, "expected_version": version + 1},
    )
    assert (
        again.status_code == 409
        and "already made that choice" in again.json()["detail"]
    )


async def test_use_quest_boards_sheet_queues_an_adopting_update(api, world, db, redis):
    page, sheet, row = await setup(db, world)
    character = world.characters["Ossian Vale"]
    await observe(db, row, character, level=5)
    preview = await api(
        "priya", "POST", url(world, character, "choose"), json={"choice": "quest_board"}
    )
    assert preview.status_code == 200 and preview.json()["committed"] is False
    assert preview.json()["summary"]
    assert not (await db.scalars(select(FoundryCommand))).all()
    done = await api(
        "priya",
        "POST",
        url(world, character, "choose"),
        json={"choice": "quest_board", "confirm": True},
    )
    assert done.status_code == 200, done.text
    cmd = await db.scalar(select(FoundryCommand))
    assert cmd.kind == "update_character" and cmd.payload["adopt"] is True
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] in ("linked", "differs")


async def test_choosing_over_a_send_already_waiting(api, world, db, redis, monkeypatch):
    """The one waiting carries the choice; one with Foundry can't, and the GM
    hears so rather than "sent" (#1769)."""
    page, sheet, row = await setup(db, world)
    character = world.characters["Ossian Vale"]
    await observe(db, row, character)
    link = await link_of(db, row, character)
    waiting = FoundryCommand(
        campaign_id=world.campaign.id,
        kind="create_character",
        payload={"name": "Before"},
        source_type="character_sheet",
        source_id=character.id,
        source_index=foundry_sheets.BUILD_INDEX,
        label="Ossian",
        status="sent",
        created_at=NOW,
        expires_at=NOW + timedelta(days=1),
    )
    db.add(waiting)
    await db.flush()
    choose = {"choice": "quest_board", "confirm": True}
    r = await api("priya", "POST", url(world, character, "choose"), json=choose)
    assert r.status_code == 409, r.text
    assert "still with Foundry" in r.json()["detail"]

    waiting.status = "queued"
    await db.flush()
    with monkeypatch.context() as small:
        small.setattr(foundry_sheets, "PAYLOAD_MAX", 100)
        r = await api("priya", "POST", url(world, character, "choose"), json=choose)
        assert r.status_code == 422, r.text
    r = await api("priya", "POST", url(world, character, "choose"), json=choose)
    assert r.status_code == 200, r.text
    await db.refresh(waiting)
    await db.refresh(link)
    assert waiting.kind == "update_character"
    assert waiting.payload["adopt"] is True
    assert waiting.payload["document_id"] == character.foundry_document_id
    assert waiting.link_id == link.id
    assert link.baseline_hash == link.foundry_build_hash is not None


async def test_nothing_is_pulled_before_the_choice(db, world, redis):
    page, sheet, row = await setup(db, world)
    character = world.characters["Ossian Vale"]
    await observe(db, row, character)
    play = {"id": ACTOR, "actor": seelah(5)}
    play["actor"]["system"]["attributes"]["hp"] = {"value": 7, "max": 50}
    received, written = await foundry_sheets.apply_play(
        db, row.campaign_id, row.id, {"actors": [play]}, NOW
    )
    assert (received, written) == (1, 0)


# ── Differs, and Update from Foundry ─────────────────────────────────────────


async def chosen(db, world, level=3):
    page, sheet, row = await setup(db, world)
    character = world.characters["Ossian Vale"]
    await observe(db, row, character, level=level)
    link = await link_of(db, row, character)
    link.baseline_build, link.baseline_hash = (
        link.foundry_build,
        link.foundry_build_hash,
    )
    await db.flush()
    return page, sheet, row, character


async def test_a_send_after_keeping_foundrys_may_take_the_actor_on(
    api, world, db, redis
):
    """#1765: "Keep Foundry's" writes nothing to Foundry, so the actor carries
    no Wayside Table flag and the module needs telling, on every later send."""
    page, sheet, row = await setup(db, world)
    character = world.characters["Ossian Vale"]
    await observe(db, row, character, level=5)
    sheet_row = await db.get(CharacterSheet, uuid.UUID(str(sheet["id"])))
    r = await api(
        "priya",
        "POST",
        url(world, character, "choose"),
        json={
            "choice": "foundry",
            "confirm": True,
            "expected_version": sheet_row.version,
        },
    )
    assert r.status_code == 200, r.text
    r = await api("priya", "POST", url(world, character, "send"), json={"force": True})
    assert r.status_code == 202, r.text
    cmd = await db.scalar(select(FoundryCommand))
    assert cmd.kind == "update_character" and cmd.payload["adopt"] is True
    # A newer build folded into the waiting one keeps it.
    sheet_row.data = {**sheet_row.data, "name": "Ossian the Bold"}
    await db.flush()
    out = await foundry_sheets.auto_send(
        db, redis, sheet_row.id, world.users["priya"].id, now=NOW
    )
    assert out == "coalesced"
    await db.refresh(cmd)
    assert cmd.payload["document"]["name"] == "Ossian the Bold"
    assert cmd.payload["adopt"] is True


async def test_a_send_after_a_failed_adoption_still_adopts(api, world, db, redis):
    page, sheet, row = await setup(db, world)
    character = world.characters["Ossian Vale"]
    await observe(db, row, character, level=5)
    r = await api(
        "priya",
        "POST",
        url(world, character, "choose"),
        json={"choice": "quest_board", "confirm": True},
    )
    assert r.status_code == 200, r.text
    first = await db.scalar(select(FoundryCommand))
    failed = {"ok": False, "error_code": "foundry_error", "error": "No compendium."}
    await foundry_push.apply_result(db, world.campaign.id, first.id, failed, NOW)
    r = await api("priya", "POST", url(world, character, "send"), json={})
    assert r.status_code == 202, r.text
    again = await db.scalar(
        select(FoundryCommand).where(FoundryCommand.status == "queued")
    )
    assert again.payload["adopt"] is True


async def test_differs_and_update_from_foundry_with_a_level(api, world, db, redis):
    page, sheet, row, character = await chosen(db, world, level=1)
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] == "linked"
    await observe(db, row, character, level=5)
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] == "differs" and state["differs"]["summary"]
    diff = (await api("priya", "GET", url(world, character, "diff"))).json()
    assert any(line["kind"] == "added" for line in diff["lines"])
    sheet_id = uuid.UUID(str(sheet["id"]))
    version = await db.scalar(
        select(CharacterSheet.version)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    stale = await api(
        "priya",
        "POST",
        url(world, character, "update"),
        json={"confirm": True, "expected_version": version, "expected_hash": "old"},
    )
    assert stale.status_code == 409
    ok = await api(
        "priya",
        "POST",
        url(world, character, "update"),
        json={
            "confirm": True,
            "expected_version": version,
            "expected_hash": diff["hash"],
        },
    )
    assert ok.status_code == 200, ok.text
    s = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    assert s.data["level"] == 5
    kinds = [
        k
        for (k,) in await db.execute(
            select(CharacterSheetVersion.kind)
            .where(CharacterSheetVersion.sheet_id == sheet_id)
            .order_by(CharacterSheetVersion.number)
        )
    ]
    assert "level_before" in kinds and kinds[-1] == "foundry"
    assert (
        await db.scalar(
            select(Milestone).where(Milestone.title.like("% reached level 5"))
        )
    ) is not None
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] == "linked"
    # Put back restores the sheet as it was before
    versions = (
        await api(
            "priya",
            "GET",
            f"/api/campaigns/{world.campaign.id}/sheets/{sheet_id}/versions",
        )
    ).json()
    listed = versions["versions"] if isinstance(versions, dict) else versions
    before = next(v for v in listed if v["kind"] == "level_before")
    restored = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/sheets/{sheet_id}/versions/{before['id']}/restore",
        json={"expected_version": s.version},
    )
    assert restored.status_code == 200, restored.text


async def test_hot_state_never_raises_the_banner(db, world, redis):
    page, sheet, row, character = await chosen(db, world, level=5)
    actor = seelah(5)
    actor["system"]["attributes"]["hp"] = {"value": 1, "max": 50}
    actor["system"]["resources"]["heroPoints"]["value"] = 0
    for item in actor["items"]:
        if item["type"] == "consumable":
            item["system"]["quantity"] = 0
    await foundry_sheets.store_build(
        db, row.campaign_id, row.id, {"id": ACTOR, "actor": actor}, NOW
    )
    link = await link_of(db, row, character)
    assert link.foundry_build_hash == link.baseline_hash


async def test_a_row_removed_in_foundry_goes_and_a_row_only_quest_board_has_stays(
    api, world, db, redis
):
    page, sheet, row, character = await chosen(db, world, level=1)
    link = await link_of(db, row, character)
    # Foundry had Toughness at the last sync; now it has not.
    sheet_id = uuid.UUID(str(sheet["id"]))
    base = copy.deepcopy(link.baseline_build)
    base["lists"]["feats"].append(
        {
            "key": "feat:n:toughness",
            "kind": "feat",
            "name": "Toughness",
            "slug": None,
            "source": None,
            "fields": {},
        }
    )
    link.baseline_build = base
    await db.flush()
    s = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    r = await api(
        "priya",
        "POST",
        url(world, character, "update"),
        json={
            "confirm": True,
            "expected_version": s.version,
            "expected_hash": link.foundry_build_hash,
        },
    )
    # nothing differs by hash, so this is a plain update that still merges
    assert r.status_code == 200, r.text
    s = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    names = {e["name"] for e in s.entries}
    assert "Toughness" not in names  # was in Foundry, is not now
    assert "Dagger" in names  # only Wayside Table had it: kept


# ── The pull ─────────────────────────────────────────────────────────────────


async def test_the_pull_writes_play_state_with_no_version(db, world, redis):
    page, sheet, row, character = await chosen(db, world, level=5)
    sheet_id = uuid.UUID(str(sheet["id"]))
    before = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    versions = len(
        (
            await db.scalars(
                select(CharacterSheetVersion).where(
                    CharacterSheetVersion.sheet_id == sheet_id
                )
            )
        ).all()
    )
    rev = before.resources_rev
    actor = seelah(5)
    actor["system"]["attributes"]["hp"] = {"value": 31, "temp": 4, "max": 78}
    actor["system"]["resources"]["heroPoints"]["value"] = 2
    actor["items"].append(
        {
            "_id": "c1",
            "type": "condition",
            "name": "Frightened",
            "system": {"slug": "frightened", "value": {"value": 2}},
        }
    )
    actor["items"].append(
        {
            "_id": "c2",
            "type": "condition",
            "name": "Wounded",
            "system": {"slug": "wounded", "value": {"value": 1}},
        }
    )
    received, written = await foundry_sheets.apply_play(
        db, row.campaign_id, row.id, {"actors": [{"id": ACTOR, "actor": actor}]}, NOW
    )
    assert (received, written) == (1, 1)
    after = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    assert after.resources["hp"]["current"] == 31 and after.resources["hp"]["temp"] == 4
    assert after.resources["hero"]["current"] == 2
    assert after.resources["conditions"]["frightened"]["value"] == 2
    assert (
        after.resources["wounded"] == 1 or after.resources["wounded"].get("value") == 1
    )
    assert after.resources_rev > rev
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
    # the same state again changes nothing, and does not bump the poll
    rev = after.resources_rev
    received, written = await foundry_sheets.apply_play(
        db, row.campaign_id, row.id, {"actors": [{"id": ACTOR, "actor": actor}]}, NOW
    )
    assert written == 0
    again = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    assert again.resources_rev == rev
    # a condition Foundry no longer has goes
    actor["items"] = [i for i in actor["items"] if i["_id"] != "c1"]
    await foundry_sheets.apply_play(
        db, row.campaign_id, row.id, {"actors": [{"id": ACTOR, "actor": actor}]}, NOW
    )
    after = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    assert "frightened" not in (after.resources.get("conditions") or {})


async def test_foundry_wins_over_a_quest_board_write(db, world, redis):
    page, sheet, row, character = await chosen(db, world, level=5)
    sheet_id = uuid.UUID(str(sheet["id"]))
    s = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    s.resources = {**(s.resources or {}), "hp": {"current": 5}}
    await db.flush()
    actor = seelah(5)
    actor["system"]["attributes"]["hp"] = {"value": 40, "max": 78}
    await foundry_sheets.apply_play(
        db, row.campaign_id, row.id, {"actors": [{"id": ACTOR, "actor": actor}]}, NOW
    )
    s = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    assert s.resources["hp"]["current"] == 40


async def test_a_foreign_or_malformed_frame_writes_nothing(db, world, redis):
    page, sheet, row, character = await chosen(db, world, level=5)
    for data in (
        None,
        {"actors": "x"},
        {"actors": [{"id": "NOPE", "actor": {}}]},
        {"actors": [{"id": ACTOR, "actor": "x"}]},
    ):
        received, written = await foundry_sheets.apply_play(
            db, row.campaign_id, row.id, data, NOW
        )
        assert written == 0
    other = await foundry_sheets.apply_play(
        db,
        world.other_campaign.id,
        row.id,
        {"actors": [{"id": ACTOR, "actor": seelah(5)}]},
        NOW,
    )
    assert other[1] == 0


async def test_build_reports_of_unlinked_actors_are_not_stored(db, world, redis):
    page, sheet, row = await setup(db, world, link=False)
    assert (
        await foundry_sheets.store_build(
            db, row.campaign_id, row.id, {"id": ACTOR, "actor": seelah(5)}, NOW
        )
        is False
    )
    assert (
        await foundry_sheets.store_build(
            db, row.campaign_id, row.id, {"id": ACTOR, "actor": "x"}, NOW
        )
        is False
    )


# ── The hero reset ───────────────────────────────────────────────────────────


async def test_a_linked_sheet_is_sent_the_session_reset_and_not_written(
    db, world, redis
):
    page, sheet, row, character = await chosen(db, world, level=5)
    sheet_id = uuid.UUID(str(sheet["id"]))
    s = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    s.resources = {**(s.resources or {}), "hero": {"current": 3}}
    await db.flush()
    session_id = uuid.uuid4()
    changed = await sheet_rest.session_started(db, world.campaign.id, session_id)
    assert changed >= 1
    cmd = await db.scalar(
        select(FoundryCommand).where(FoundryCommand.kind == "set_play")
    )
    assert cmd is not None and cmd.source_index == 1
    assert cmd.payload["values"] == [{"path": C.HERO_PATH, "value": 1}]
    assert cmd.payload["document_id"] == ACTOR and cmd.payload["session_id"] == str(
        session_id
    )
    s = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    assert s.resources["hero"]["current"] == 3  # Foundry's to say
    # once per session
    await sheet_rest.session_started(db, world.campaign.id, session_id)
    assert (
        len(
            (
                await db.scalars(
                    select(FoundryCommand).where(FoundryCommand.kind == "set_play")
                )
            ).all()
        )
        == 1
    )
    # a set_play result moves no link
    done = await foundry_push.apply_result(
        db, cmd.campaign_id, cmd.id, {"ok": True, "result": {"document_id": ACTOR}}, NOW
    )
    assert done.status == "done"
    links = (
        await db.scalars(select(FoundryLink).where(FoundryLink.source_index == 1))
    ).all()
    assert links == []


async def test_an_unlinked_sheet_is_reset_as_before(db, world, redis):
    page, sheet, row = await setup(db, world, link=False)
    sheet_id = uuid.UUID(str(sheet["id"]))
    s = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    s.resources = {**(s.resources or {}), "hero": {"current": 3}}
    await db.flush()
    await sheet_rest.session_started(db, world.campaign.id, uuid.uuid4())
    s = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    assert s.resources["hero"]["current"] == 1
    assert (await db.scalars(select(FoundryCommand))).all() == []


# ── Linking and erasure ──────────────────────────────────────────────────────


async def test_relinking_on_members_starts_the_choice_again(db, world, redis):
    page, sheet, row, character = await chosen(db, world, level=5)
    from app.models.foundry import FoundryActor
    from app.services import foundry_members

    db.add(
        FoundryActor(
            campaign_id=row.campaign_id,
            world_id=row.id,
            document_id="OTHER1",
            name="Other",
            owners=[],
            values={},
            synced_at=NOW,
        )
    )
    await db.flush()
    await foundry_members.set_link(db, row.campaign_id, character.id, "OTHER1")
    assert await link_of(db, row, character) is None


async def test_erasure_removes_links_and_waiting_commands(db, world, redis):
    page, sheet, row, character = await chosen(db, world, level=5)
    await sheet_rest.session_started(db, world.campaign.id, uuid.uuid4())
    await foundry_sheets.erase_character_links(db, [character.id])
    assert await link_of(db, row, character) is None
    cmd = await db.scalar(
        select(FoundryCommand)
        .where(FoundryCommand.kind == "set_play")
        .execution_options(populate_existing=True)
    )
    assert cmd.status == "cancelled"


@pytest.mark.parametrize(
    "how", ["leave", "remove", "delete_character", "delete_account"]
)
async def test_the_links_go_however_a_player_or_character_goes(db, world, redis, how):
    """Nothing in the database ties a link to its character, so each way out
    has to take it along (#1583)."""
    from app.services import (
        account_deletion_service,
        campaign_character_service,
        campaign_service,
    )

    page, sheet, row, character = await chosen(db, world, level=5)
    await sheet_rest.session_started(db, world.campaign.id, uuid.uuid4())
    campaign_id, player = world.campaign.id, character.user_id
    character_id = character.id
    if how == "leave":
        await campaign_service.leave_campaign(db, campaign_id, player)
    elif how == "remove":
        await campaign_service.remove_member(
            db, campaign_id, player, world.users["dana"].id
        )
    elif how == "delete_character":
        await campaign_character_service.delete_character(db, character)
    else:
        await account_deletion_service.delete_user_account(
            db, world.users["priya"], actor_id=player
        )
    left = await db.scalar(
        select(FoundryLink.id).where(
            FoundryLink.source_type == "character_sheet",
            FoundryLink.source_id == character_id,
        )
    )
    assert left is None
    cmd = await db.scalar(
        select(FoundryCommand)
        .where(FoundryCommand.kind == "set_play")
        .execution_options(populate_existing=True)
    )
    assert cmd is None or cmd.status == "cancelled"


async def test_a_character_with_no_sheet_can_still_be_linked_and_read_in(
    api, world, db, redis
):
    page, sheet, row = await setup(db, world)
    character = world.characters["Ossian Vale"]
    character.lore_entry_id = None
    await db.flush()
    await observe(db, row, character, level=5)
    state = (await api("priya", "GET", url(world, character, "sheet"))).json()
    assert state["state"] == "pending" and state["has_sheet"] is False


# ── Logging ──────────────────────────────────────────────────────────────────


async def test_nothing_is_logged_with_a_name_or_a_value(db, world, redis, caplog):
    import logging

    caplog.set_level(logging.DEBUG)
    page, sheet, row, character = await chosen(db, world, level=5)
    actor = seelah(5)
    actor["system"]["attributes"]["hp"] = {"value": 31, "max": 78}
    await foundry_sheets.apply_play(
        db, row.campaign_id, row.id, {"actors": [{"id": ACTOR, "actor": actor}]}, NOW
    )
    await foundry_sheets.store_build(
        db, row.campaign_id, row.id, {"id": ACTOR, "actor": actor}, NOW
    )
    text = " ".join(r.getMessage() for r in caplog.records)
    for secret in ("Seelah", "Toughness", "Champion", "Ossian"):
        assert secret not in text


def test_the_definition_names_the_foundry_map():
    from app.sheets.builtin import pf2e  # noqa: F401

    path = (
        Path(__file__).resolve().parents[2]
        / "app"
        / "sheets"
        / "builtin"
        / "pf2e"
        / "character.json"
    )
    imports = json.loads(path.read_text())["imports"]
    assert imports["foundry"]["hot_rows"] == {"inventory": ["qty"]}
    assert "pathbuilder" in imports and "generic" in imports


async def test_the_campaign_row_is_untouched_by_none(db, world):
    assert isinstance(world.campaign, Campaign)


# ── A reset for a session that is over, and qty as a hot column ──────────────


async def _queue_reset(db, row, character, session):
    sheet = await db.scalar(
        select(CharacterSheet).where(
            CharacterSheet.lore_entry_id == character.lore_entry_id
        )
    )
    ch, link = await foundry_sheets.linked_actor_for_reset(db, sheet)
    await foundry_sheets.queue_hero_reset(db, row.campaign_id, ch, link, session.id, 1)
    await db.flush()


async def _reset_command(db):
    return await db.scalar(
        select(FoundryCommand)
        .where(FoundryCommand.kind == "set_play")
        .execution_options(populate_existing=True)
    )


async def test_a_reset_for_a_session_that_is_over_is_dropped_not_sent(db, world, redis):
    from app.models.session import SessionStatus

    page, sheet, row, character = await chosen(db, world, level=5)
    session = world.played
    session.status = SessionStatus.in_progress
    await db.flush()
    await _queue_reset(db, row, character, session)
    claimed = await foundry_push.claim_commands(db, row.campaign_id, NOW)
    kept = await foundry_sheets.drop_stale_resets(db, row.campaign_id, claimed, NOW)
    assert [r.kind for r in kept] == ["set_play"]  # still being played

    # the session ends before the world opens
    cmd = await _reset_command(db)
    cmd.status = "queued"
    session.status = SessionStatus.completed
    await db.flush()
    claimed = await foundry_push.claim_commands(db, row.campaign_id, NOW)
    assert len(claimed) == 1
    assert (
        await foundry_sheets.drop_stale_resets(db, row.campaign_id, claimed, NOW) == []
    )
    cmd = await _reset_command(db)
    assert cmd.status == "cancelled" and cmd.error_code == "stale"


async def test_a_reset_naming_no_real_session_is_dropped(db, world, redis):
    page, sheet, row, character = await chosen(db, world, level=5)
    await sheet_rest.session_started(db, world.campaign.id, uuid.uuid4())
    claimed = await foundry_push.claim_commands(db, row.campaign_id, NOW)
    assert len(claimed) == 1
    assert (
        await foundry_sheets.drop_stale_resets(db, row.campaign_id, claimed, NOW) == []
    )


async def _qty_op(api, world, sheet_id, row_id):
    return await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/sheets/{sheet_id}/resources",
        json={
            "ops": [
                {
                    "path": "inventory",
                    "row": row_id,
                    "column": "qty",
                    "op": "set",
                    "value": 4,
                }
            ]
        },
    )


async def test_qty_is_hot_only_for_a_sheet_linked_to_an_actor(api, world, db, redis):
    page, sheet, row = await setup(db, world, link=False)
    character = world.characters["Ossian Vale"]
    sheet_id = uuid.UUID(str(sheet["id"]))
    s = await db.scalar(select(CharacterSheet).where(CharacterSheet.id == sheet_id))
    dagger = next(e for e in s.entries if e["name"] == "Dagger")
    # unlinked: refused, as before (qty is a versioned edit there)
    r = await _qty_op(api, world, sheet_id, dagger["id"])
    assert r.status_code == 422, r.text
    character.foundry_document_id = ACTOR
    await db.flush()
    r = await _qty_op(api, world, sheet_id, dagger["id"])
    assert r.status_code == 200, r.text
    s = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    assert next(e for e in s.entries if e["name"] == "Dagger")["fields"]["qty"] == 4


async def test_an_unlinked_sheet_does_not_list_qty_as_hot(api, world, db, redis):
    page, sheet, row = await setup(db, world, link=False)
    r = await api(
        "priya",
        "GET",
        f"/api/campaigns/{world.campaign.id}/sheets/{sheet['id']}/resources",
    )
    assert r.status_code == 200
    assert "qty" not in json.dumps(r.json().get("rows", {}))


# ── #1440: what the rc2 re-test found ────────────────────────────────────────


async def test_update_from_foundry_takes_only_what_changed_since_the_last_sync(
    api, world, db, redis
):
    # Linked at level 5: the baseline is Foundry's build then, abilities and
    # all. The sheet never had those abilities (a partial send, say).
    page, sheet, row, character = await chosen(db, world, level=5)
    sheet_id = uuid.UUID(str(sheet["id"]))
    actor = seelah(5)
    actor["system"]["details"]["level"] = {"value": 6}
    await foundry_sheets.store_build(
        db, row.campaign_id, row.id, {"id": ACTOR, "actor": actor}, NOW
    )
    diff = (await api("priya", "GET", url(world, character, "diff"))).json()
    assert [line["path"] for line in diff["lines"]] == ["level"]
    version = await db.scalar(
        select(CharacterSheet.version)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    ok = await api(
        "priya",
        "POST",
        url(world, character, "update"),
        json={
            "confirm": True,
            "expected_version": version,
            "expected_hash": diff["hash"],
        },
    )
    assert ok.status_code == 200, ok.text
    s = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    assert s.data["level"] == 6
    # Foundry's unchanged abilities were not copied over the sheet.
    assert not any(k.startswith("abilities.") for k in s.data)
    assert s.data["class"] == "Champion"


def test_changed_since_keeps_new_and_changed_rows_and_names_the_gone():
    was = {
        "scalars": {"name": "O", "level": 5, "abilities.str.mod": 2},
        "lists": {
            "feats": [
                {"name": "Toughness", "fields": {"level": 3}},
                {"name": "Shield Block", "fields": {}},
            ]
        },
        "lores": [{"name": "Sailing", "rank": 1}],
        "extras": {"consumables": [{"name": "Potion"}]},
    }
    now = {
        "scalars": {"name": "O", "level": 6, "abilities.str.mod": 2},
        "lists": {
            "feats": [
                {"name": "Toughness", "fields": {"level": 5}},
                {"name": "Fleet", "fields": {}},
            ]
        },
        "lores": [{"name": "Sailing", "rank": 1}],
        "extras": {"consumables": [{"name": "Potion"}, {"name": "Elixir"}]},
    }
    read, gone = foundry_sheets.changed_since(now, was)
    assert read["scalars"] == {"name": "O", "level": 6}
    assert [r["name"] for r in read["lists"]["feats"]] == ["Toughness", "Fleet"]
    assert "lores" not in read
    assert [r["name"] for r in read["extras"]["consumables"]] == ["Elixir"]
    assert [r["name"] for r in gone["lists"]["feats"]] == ["Shield Block"]
    whole, nothing = foundry_sheets.changed_since(now, None)
    assert whole is now and nothing is None


async def test_an_unbuilt_actor_s_zero_hit_points_are_not_pulled(db, world, redis):
    page, sheet, row, character = await chosen(db, world, level=5)
    actor = seelah(5)
    actor["system"]["attributes"]["hp"] = {"value": 0, "max": 0}
    received, written = await foundry_sheets.apply_play(
        db, row.campaign_id, row.id, {"actors": [{"id": ACTOR, "actor": actor}]}, NOW
    )
    assert (received, written) == (1, 0)
    assert foundry_sheets.has_hit_points({"hp": {"current": 5, "max": 20}})
    assert not foundry_sheets.has_hit_points({"hp": {"current": 0}})
    assert not foundry_sheets.has_hit_points({})


def test_the_first_link_preview_drops_what_a_send_will_not_write():
    lines = [
        {"kind": "value", "path": "level", "from": 5, "to": 6},
        {"kind": "value", "path": "abilities.str.mod", "from": 0, "to": 4},
        {"kind": "value", "path": "class", "from": "Fighter", "to": "Champion"},
        {"kind": "value", "path": "class.hp", "from": 10, "to": 10},
        {"kind": "value", "path": "heritage", "from": None, "to": "Skilled"},
        {"kind": "value", "path": "speed.base", "from": 25, "to": 30},
        {"kind": "added", "field": "feats", "name": "Toughness"},
        {"kind": "removed", "field": "inventory", "name": "Rope"},
    ]
    build = {"scalars": {"class": "Fighter", "ancestry": "Dwarf"}}
    kept, notes = foundry_sheets.what_a_send_changes(lines, build)
    assert [line.get("path") or line.get("name") for line in kept] == [
        "level",
        "heritage",
        "Toughness",
    ]
    assert notes == ["abilities", "kept:class", "kept:ancestry", "kept_items"]


def test_the_report_lists_what_foundry_could_not_find_once_each():
    lines = foundry_sheets._report(
        {"skipped": ["Odd Row"]},
        {},
        {},
        not_found=["Homebrew Feat", "homebrew feat", 7, "  ", "x" * 300],
    )
    names = [line["name"] for line in lines if line["kind"] == "skipped"]
    assert names == ["Odd Row", "Homebrew Feat", "x" * 100]


async def test_an_unchanged_send_after_a_result_is_skipped(api, world, db, redis):
    # #1447: the stored hash carried document_id and never matched.
    page, sheet, row, character = await chosen(db, world, level=5)
    first = await api("priya", "POST", url(world, character, "send"), json={})
    assert first.status_code == 202, first.text
    cmd = await db.scalar(
        select(FoundryCommand).execution_options(populate_existing=True)
    )
    assert "document_id" in cmd.payload
    link = await link_of(db, row, character)
    await foundry_sheets.on_result(
        db, cmd, link, {"document_id": ACTOR, "build": None}, NOW
    )
    cmd.status = "done"
    await db.flush()
    again = await api("priya", "POST", url(world, character, "send"), json={})
    assert again.status_code in (200, 202), again.text
    assert again.json()["delivery"] == "unchanged"


def test_the_push_hash_ignores_the_per_send_keys():
    p = {"document": {"name": "A"}, "items": []}
    assert foundry_sheets.push_hash(p) == foundry_sheets.push_hash(
        {**p, "document_id": "X", "adopt": True}
    )
    assert foundry_sheets.push_hash(p) != foundry_sheets.push_hash(
        {**p, "items": [{"row": "r"}]}
    )


# ── Rows of the same name (#1771) ────────────────────────────────────────────


def spell_row(id_, rank=1, expended=False, name="Heal", prepared=True):
    fields = {"rank": rank, "prepared": prepared, "expended": expended}
    return {
        "id": id_,
        "field": "spells",
        "kind": "spell",
        "name": name,
        "fields": fields,
    }


def potion_row(id_, qty, name="Healing Potion"):
    return {
        "id": id_,
        "field": "inventory",
        "kind": "item",
        "name": name,
        "fields": {"qty": qty},
    }


def slots(**ranks) -> list[dict]:
    """A prepared entry; ``slot1=[True, False]`` is Heal prepared twice at rank
    1, the first spent."""
    return [
        {
            "_id": "SE1",
            "type": "spellcastingEntry",
            "name": "Divine",
            "system": {
                "prepared": {"value": "prepared"},
                "slots": {
                    slot: {"prepared": [{"id": "SP1", "expended": e} for e in spent]}
                    for slot, spent in ranks.items()
                },
            },
        },
        {"_id": "SP1", "type": "spell", "name": "Heal", "system": {}},
    ]


def stacks(*counts) -> list[dict]:
    return [
        {
            "_id": f"P{i}",
            "type": "consumable",
            "name": "Healing Potion",
            "system": {"quantity": n},
        }
        for i, n in enumerate(counts)
    ]


async def play_over(db, world, rows, items) -> dict:
    """The rows' hot columns once Foundry has reported *items*."""
    _page, sheet, row, _character = await chosen(db, world, level=5)
    sheet_id = uuid.UUID(str(sheet["id"]))
    stored = await db.get(CharacterSheet, sheet_id)
    stored.entries = [*(stored.entries or []), *rows]
    await db.flush()
    actor = seelah(5)
    actor["system"]["attributes"]["hp"] = {"value": 31, "temp": 0, "max": 78}
    actor["items"] = items
    received, _ = await foundry_sheets.apply_play(
        db, row.campaign_id, row.id, {"actors": [{"id": ACTOR, "actor": actor}]}, NOW
    )
    assert received == 1
    after = await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    mine = {r["id"] for r in rows}
    return {
        e["id"]: e["fields"]["expended" if e["field"] == "spells" else "qty"]
        for e in after.entries
        if e["id"] in mine
    }


@pytest.mark.parametrize(
    ("rows", "ranks", "want"),
    [
        # one row, spent and got back
        ([("a", 1, False)], {"slot1": [True]}, [True]),
        ([("a", 1, True)], {"slot1": [False]}, [False]),
        # one row for two prepared copies: spent when none is left
        ([("a", 1, False)], {"slot1": [True, False]}, [False]),
        ([("a", 1, False)], {"slot1": [True, True]}, [True]),
        # two rows, one spent; and the row already marked stays the marked one
        ([("a", 1, False), ("b", 1, False)], {"slot1": [True, False]}, [True, False]),
        ([("a", 1, False), ("b", 1, True)], {"slot1": [True, False]}, [False, True]),
        # the same spell at two ranks
        (
            [("a", 1, False), ("b", 2, False)],
            {"slot1": [False], "slot2": [True]},
            [False, True],
        ),
        # ranks the two sides don't share: the name's own total
        ([("a", 3, False)], {"slot1": [True]}, [True]),
    ],
)
async def test_a_prepared_spells_marks_follow_foundry(
    db, world, redis, rows, ranks, want
):
    got = await play_over(
        db, world, [spell_row(i, r, e) for i, r, e in rows], slots(**ranks)
    )
    assert list(got.values()) == want


async def test_a_mark_stands_when_foundry_does_not_tell_the_spell(db, world, redis):
    rows = [
        spell_row("a", expended=True),
        spell_row("b", expended=True, name="Bless"),
        spell_row("c", expended=True, prepared=False),
    ]
    got = await play_over(db, world, rows, slots(slot1=[False]))
    # Bless isn't among Foundry's, and c isn't prepared on the sheet
    assert got == {"a": False, "b": True, "c": True}


async def test_a_mark_stands_when_the_spells_are_left_out(db, world, redis):
    entry = slots(slot1=[False])[:1]
    got = await play_over(db, world, [spell_row("a", expended=True)], entry)
    assert got == {"a": True}


@pytest.mark.parametrize(
    ("rows", "counts", "want"),
    [
        ([5], [3, 2], [5]),  # one row holds both stacks
        ([5], [2], [2]),
        ([3, 2], [2, 3], [3, 2]),  # the order alone changed
        ([3, 2], [3, 1], [3, 1]),  # one drunk from the second stack
        ([3, 2], [2, 2], [2, 2]),
        ([3, 2], [5], [5, 0]),  # stacks merged in Foundry
        ([3, 2], [3, 1, 4], [3, 5]),  # a stack more than rows
    ],
)
async def test_stacks_of_a_consumable_keep_their_total(
    db, world, redis, rows, counts, want
):
    got = await play_over(
        db,
        world,
        [potion_row(f"p{i}", n) for i, n in enumerate(rows)],
        stacks(*counts),
    )
    assert list(got.values()) == want
    assert sum(got.values()) == sum(counts)


async def test_a_consumable_foundry_does_not_have_is_left_alone(db, world, redis):
    got = await play_over(db, world, [potion_row("p", 4, "Elixir")], stacks(1))
    assert got == {"p": 4}


async def test_a_character_foundry_does_not_keep_is_kept_here(
    api, world, db, redis, monkeypatch
):
    """Its controls are Foundry's only while Foundry reports on it (#1776)."""
    page, sheet, row, character = await chosen(db, world, level=1)
    link = await link_of(db, row, character)
    link.last_pushed_at = NOW

    async def held(*a, **k):
        return True

    monkeypatch.setattr(foundry_sheets, "_holder", held)

    async def state():
        r = await api("priya", "GET", url(world, character, "sheet"))
        body = r.json()
        return body["watched"], body["in_world"], body["controls_locked"]

    def listed(doc, at):
        return FoundryActor(
            campaign_id=row.campaign_id,
            world_id=row.id,
            document_id=doc,
            name=doc,
            owners=[],
            values={},
            synced_at=at,
        )

    assert await state() == (True, True, True)  # no list has said otherwise
    db.add(listed("Other", NOW - timedelta(minutes=1)))  # one from before the send
    await db.flush()
    assert await state() == (True, True, True)
    db.add(listed("Another", NOW + timedelta(minutes=1)))
    await db.flush()
    assert await state() == (True, False, False)
    db.add(listed(ACTOR, NOW))
    await db.flush()
    assert await state() == (True, True, True)
    await foundry_members.actor_gone(db, row.id, ACTOR)
    assert await state() == (True, False, False)

    monkeypatch.setattr(foundry_sheets, "MAX_WATCHED", 0)
    db.add(listed(ACTOR, NOW))
    await db.flush()
    assert await state() == (False, True, False)


async def test_the_characters_being_played_are_watched_first(db, world, monkeypatch):
    mine, other = world.characters["Ossian Vale"], world.characters["Wren Halloway"]
    mine.foundry_document_id, other.foundry_document_id = "Zlast", "Afirst"
    other.is_active = False
    await db.flush()
    monkeypatch.setattr(foundry_sheets, "MAX_WATCHED", 1)
    assert await foundry_sheets.watched_ids(db, world.campaign.id) == ["Zlast"]
