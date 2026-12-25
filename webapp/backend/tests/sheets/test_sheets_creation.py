"""Start a character (lane 11 PR 15, #737; contract §3.8 routes #22–25;
D202, D85, owner answer Q7).

In the discussions tests' Amberwake (see :mod:`tests.discussions.world`):
Dana and Joss are GMs; Priya plays Ossian Vale (no page yet), Marcus plays
Wren Halloway, Ines and Ade are players, Kit is not a member.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.models.campaign_character import CampaignCharacter
from app.models.content_pack import utcnow
from app.models.reference_entry import ReferenceEntry
from app.models.lore_entry import LoreEntry, LoreEntryOwner, LoreType
from app.models.sheet import CharacterSheet, CharacterSheetVersion
from app.services import game_system_service, sheet_creation, sheet_definitions_service
from tests.sheets.test_sheet_content_packs import _import

ABILITIES = "abilities.*.mod"
SCORES = "abilities.*.score"
KEYS = ["str", "dex", "con", "int", "wis", "cha"]


# ── The world ────────────────────────────────────────────────────────────────


async def _system(db, world, key: str) -> None:
    await sheet_definitions_service.ensure_builtin(db)
    world.campaign.game_system_id = game_system_service.BUILTIN_SYSTEMS[key]["id"]
    await db.flush()


def _base(world) -> str:
    return f"/api/campaigns/{world.campaign.id}"


async def _start(api, who, status=201, **body) -> dict:
    r = await api(who, "POST", f"{_base(api.world)}/sheets/creations", json=body)
    assert r.status_code == status, r.text
    return r.json()


async def _patch(api, who, sheet, status=200, **body) -> dict:
    r = await api(
        who,
        "PATCH",
        f"{_base(api.world)}/sheets/{sheet['id']}",
        json={"expected_version": sheet["version"], **body},
    )
    assert r.status_code == status, r.text
    return r.json()


async def _roll(api, who, sheet, **body):
    return await api(
        who, "POST", f"{_base(api.world)}/sheets/{sheet['id']}/roll", json=body
    )


async def _finish(api, who, sheet, version=None):
    return await api(
        who,
        "POST",
        f"{_base(api.world)}/sheets/{sheet['id']}/finish",
        json={"expected_version": sheet["version"] if version is None else version},
    )


def _step(sheet_or_steps, step_id) -> dict:
    steps = (
        sheet_or_steps["creation"]["steps"]
        if isinstance(sheet_or_steps, dict)
        else sheet_or_steps
    )
    return next(s for s in steps if s["id"] == step_id)


def _scores(values: list[int]) -> dict:
    return {f"abilities.{k}.score": v for k, v in zip(KEYS, values)}


class Dice:
    """An RNG that answers from a list, in order."""

    def __init__(self, values):
        self.values = list(values)

    def randint(self, a, b):
        return self.values.pop(0)


@pytest.fixture
def rng(monkeypatch):
    def use(values):
        monkeypatch.setattr(sheet_creation, "RNG", Dice(values))

    return use


async def _versions(db, sheet_id) -> list[CharacterSheetVersion]:
    return list(
        (
            await db.scalars(
                select(CharacterSheetVersion).where(
                    CharacterSheetVersion.sheet_id == uuid.UUID(str(sheet_id))
                )
            )
        ).all()
    )


# ── Pathfinder 2e: boosts, no dice ───────────────────────────────────────────

DRAWN_BOOSTS = {
    "ancestry": ["str", "int"],
    "background": ["str", "cha"],
    "class": ["dex"],
    "free": ["dex", "con", "wis"],
}


async def test_pf2e_start_by_boosts_to_finished(api, world, db):
    await _system(db, world, "pf2e")
    ids = await _import(db, "pf2e")
    ossian = world.characters["Ossian Vale"]
    started = await _start(api, "priya", character_id=str(ossian.id))
    sheet = started["sheet"]
    assert sheet["status"] == "creating"
    assert sheet["lore_entry_id"] is None
    assert sheet["data"]["name"] == "Ossian Vale"
    assert sheet["data"]["level"] == 1
    assert [s["id"] for s in started["steps"]] == [
        "concept", "ancestry", "background", "class",
        "attributes", "skills", "equipment", "details",
    ]  # fmt: skip
    assert _step(started["steps"], "concept")["done"] is True
    assert _step(started["steps"], "class")["blocking"] == "Class is still empty."
    attributes = _step(started["steps"], "attributes")
    assert attributes["done"] is False
    assert attributes["blocking"] == "Place the ancestry's boosts first."
    ancestry = _step(started["steps"], "ancestry")
    assert ancestry["choose"][0]["chosen"] == 0

    # The picker names ancestries for the ancestry choice (an enum `from`).
    r = await api(
        "priya",
        "GET",
        f"{_base(world)}/sheets/{sheet['id']}/picker?field=ancestry",
    )
    assert r.status_code == 200, r.text
    assert {x["name"] for x in r.json()["results"]} >= {"Dwarf", "Elf", "Human"}
    assert r.json()["accepts"] == ["ancestry"]

    # Choices, and three of the four free boosts.
    partial = dict(DRAWN_BOOSTS)
    sheet = await _patch(
        api,
        "priya",
        sheet,
        data={"ancestry": "Human", "background": "Sailor", "class": "Rogue"},
        creation={
            "boosts": {ABILITIES: partial},
            "picked": {
                "ancestry": {"entry_id": ids["ancestry/human"], "name": "Human"}
            },
        },
    )
    assert _step(sheet, "class")["done"] is True
    assert _step(sheet, "attributes")["blocking"] == "Place the last free boost first."
    assert sheet["data"]["abilities.str.mod"] == 2
    assert sheet["data"]["abilities.dex.mod"] == 2
    assert sheet["data"]["abilities.con.mod"] == 1
    assert sheet["creation"]["methods"][ABILITIES] == "boosts"
    assert sheet["creation"]["picked"]["ancestry"]["name"] == "Human"

    # Pathfinder 2e rolls nothing.
    r = await _roll(api, "priya", sheet, generator=ABILITIES, method="boosts")
    assert r.status_code == 422, r.text

    # A source boosts each attribute once.
    await _patch(
        api,
        "priya",
        sheet,
        status=422,
        creation={"boosts": {ABILITIES: {**partial, "free": ["dex", "dex"]}}},
    )

    # Finishing now names the step still to do.
    r = await _finish(api, "priya", sheet)
    assert r.status_code == 422, r.text
    assert "Attributes" in r.json()["detail"]
    assert r.json()["errors"] == [
        {"path": "attributes", "message": "Place the last free boost first."}
    ]

    sheet = await _patch(
        api,
        "priya",
        sheet,
        creation={
            "boosts": {ABILITIES: {**partial, "free": ["dex", "con", "wis", "int"]}}
        },
    )
    assert all(s["done"] for s in sheet["creation"]["steps"])
    assert [sheet["data"][f"abilities.{k}.mod"] for k in KEYS] == [2, 2, 1, 2, 1, 1]
    assert sheet["data"]["abilities.int.mod"] == 2

    # Nothing is kept as a version while he is being started.
    assert await _versions(db, sheet["id"]) == []

    # A stale finish is the autosave's 409.
    r = await _finish(api, "priya", sheet, version=sheet["version"] - 1)
    assert r.status_code == 409, r.text
    assert r.json()["current"]["id"] == sheet["id"]

    r = await _finish(api, "priya", sheet)
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "active"
    assert done["lore_entry_id"] is not None
    assert "creation" not in done
    page = await db.get(LoreEntry, uuid.UUID(done["lore_entry_id"]))
    assert page.title == "Ossian Vale"
    assert page.entry_type == LoreType.player_character
    assert page.audience_kind == "table"
    assert page.body == "## Appearance\n\n## Backstory\n"
    await db.refresh(ossian)
    assert ossian.lore_entry_id == page.id
    owner = await db.scalar(
        select(LoreEntryOwner).where(LoreEntryOwner.lore_entry_id == page.id)
    )
    assert owner.user_id == world.users["priya"].id
    versions = await _versions(db, done["id"])
    assert [(v.kind, v.number) for v in versions] == [("creation", 1)]
    assert page.stats and page.stats.get("kind") == "sheet"

    # It is the page's sheet now, and Priya's to edit.
    r = await api("priya", "GET", f"{_base(world)}/lore/{page.id}/sheet")
    assert r.status_code == 200, r.text
    assert r.json()["access"]["role"] == "owner"
    # A finished character is finished.
    r = await _finish(api, "priya", done)
    assert r.status_code == 409
    assert r.json() == {"detail": "This character is already finished."}


# ── D&D 5e: the standard array, point buy, 4d6, a fixed value ───────────────


async def test_a_gm_starts_a_5e_character_for_a_player_by_the_standard_array(
    api, world, db
):
    await _system(db, world, "dnd5e")
    started = await _start(
        api, "dana", for_user_id=str(world.id("marcus")), name="Tam Ridley"
    )
    sheet = started["sheet"]
    assert sheet["creation"]["for_user_id"] == str(world.id("marcus"))
    assert _step(sheet, "abilities")["blocking"] == "Choose how to set them first."

    sheet = await _patch(
        api,
        "dana",
        sheet,
        data=_scores([15, 14, 13, 12, 10, None]),
        creation={"methods": {SCORES: "standard_array"}},
    )
    assert _step(sheet, "abilities")["blocking"] == "Place the last number first."
    sheet = await _patch(api, "dana", sheet, data={"abilities.cha.score": 15})
    assert _step(sheet, "abilities")["blocking"] == "Use each number of the array once."
    # Marcus, whose character it is, carries on.
    r = await api("marcus", "GET", f"{_base(world)}/sheets/{sheet['id']}/creation")
    assert r.status_code == 200, r.text
    sheet = r.json()["sheet"]
    assert sheet["access"]["role"] == "owner"
    sheet = await _patch(api, "marcus", sheet, data={"abilities.cha.score": 8})
    assert _step(sheet, "abilities")["done"] is True

    r = await _finish(api, "marcus", sheet)
    assert r.status_code == 200, r.text
    done = r.json()
    character = await db.scalar(
        select(CampaignCharacter).where(CampaignCharacter.name == "Tam Ridley")
    )
    assert character.user_id == world.id("marcus")
    assert str(character.lore_entry_id) == done["lore_entry_id"]
    assert done["character_id"] == str(character.id)
    # Marcus still plays Wren: a second character is not made active by this.
    assert character.is_active is False
    page = await db.get(LoreEntry, character.lore_entry_id)
    # The prose sections the 5e sheet reads, in the order its pages show them.
    assert page.body == "## Appearance\n\n## Backstory\n\n## Notes\n"


async def test_finishing_a_character_named_for_another_s_alias_is_refused(
    api, world, db
):
    """#634: the sheet's "Start a character" makes the character at finish."""
    await _system(db, world, "dnd5e")
    other = world.characters["Wren Halloway"]
    other.heard_as = ["Tam Ridley"]
    await db.flush()
    started = await _start(
        api, "dana", for_user_id=str(world.id("marcus")), name="Tam Ridley"
    )
    sheet = await _patch(
        api,
        "dana",
        started["sheet"],
        data=_scores([15, 14, 13, 12, 10, 8]),
        creation={"methods": {SCORES: "standard_array"}},
    )

    r = await _finish(api, "dana", sheet)

    assert r.status_code == 422, r.text
    assert "Wren Halloway" in r.json()["detail"]


async def test_point_buy_keeps_to_its_budget_and_its_bounds(api, world, db):
    await _system(db, world, "dnd5e")
    sheet = (await _start(api, "priya", name="Brin Ashdown"))["sheet"]
    sheet = await _patch(
        api,
        "priya",
        sheet,
        data=_scores([15, 15, 15, 15, 8, 8]),
        creation={"methods": {SCORES: "point_buy"}},
    )
    assert _step(sheet, "abilities")["blocking"] == "That spends 36 of 27 points."
    r = await _finish(api, "priya", sheet)
    assert r.status_code == 422
    assert {"path": "abilities", "message": "That spends 36 of 27 points."} in r.json()[
        "errors"
    ]
    sheet = await _patch(api, "priya", sheet, data={"abilities.str.score": 16})
    assert _step(sheet, "abilities")["blocking"] == "Keep each score from 8 to 15."
    sheet = await _patch(
        api, "priya", sheet, data=_scores([15, 15, 15, 8, 8, 8])
    )  # 9 × 3 = 27
    assert _step(sheet, "abilities")["done"] is True


async def test_4d6_drops_the_lowest_is_kept_and_allows_one_roll(api, world, db, rng):
    await _system(db, world, "dnd5e")
    sheet = (await _start(api, "priya", name="Brin Ashdown"))["sheet"]
    rng([6, 4, 4, 1, 5, 3, 3, 2, 6, 6, 2, 2, 4, 3, 2, 1, 5, 5, 4, 3, 3, 3, 3, 1])
    r = await _roll(
        api, "priya", sheet, generator=SCORES, method="roll", step="abilities"
    )
    assert r.status_code == 200, r.text
    answer = r.json()
    assert answer["reroll_allowed"] is False
    roll = answer["roll"]
    assert roll["expr"] == "4d6kh3"
    assert roll["method"] == "roll"
    assert roll["step"] == "abilities"
    assert [x["total"] for x in roll["results"]] == [14, 11, 14, 9, 14, 9]
    first = roll["results"][0]["dice"]
    assert first == [
        {"sides": 6, "value": 6, "dropped": False},
        {"sides": 6, "value": 4, "dropped": False},
        {"sides": 6, "value": 4, "dropped": False},
        {"sides": 6, "value": 1, "dropped": True},
    ]
    # One roll: the method allows no re-roll.
    r = await _roll(api, "priya", sheet, generator=SCORES, method="roll")
    assert r.status_code == 409
    assert r.json() == {"detail": "This method allows one roll."}

    # Kept with the sheet; rolling made no version and left the autosave's version.
    r = await api("priya", "GET", f"{_base(world)}/sheets/{sheet['id']}/creation")
    sheet = r.json()["sheet"]
    assert len(sheet["rolls_log"]) == 1
    assert sheet["rolls_log"][0]["id"] == roll["id"]
    assert sheet["creation"]["methods"][SCORES] == "roll"
    assert _step(sheet, "abilities")["blocking"] == "Assign the last 6 rolls first."

    sheet = await _patch(api, "priya", sheet, data=_scores([14, 11, 14, 9, 14, None]))
    assert _step(sheet, "abilities")["blocking"] == "Assign the last roll first."
    sheet = await _patch(api, "priya", sheet, data={"abilities.cha.score": 15})
    assert _step(sheet, "abilities")["blocking"] == "Use each roll once."
    sheet = await _patch(api, "priya", sheet, data={"abilities.cha.score": 9})
    assert _step(sheet, "abilities")["done"] is True

    # Nothing is rolled for an array, or for what the sheet has no generator for.
    r = await _roll(api, "priya", sheet, generator=SCORES, method="standard_array")
    assert r.status_code == 422
    r = await _roll(api, "priya", sheet, generator="speed.base")
    assert r.status_code == 422


async def test_hit_points_roll_per_level_or_take_the_fixed_value(api, world, db, rng):
    await _system(db, world, "dnd5e")
    ids = await _import(db, "dnd5e")
    sheet = (await _start(api, "priya", name="Brin Ashdown"))["sheet"]
    # A row from the content on a sheet being started (route #6): the class.
    r = await api(
        "priya",
        "POST",
        f"{_base(world)}/sheets/{sheet['id']}/entries",
        json={"field": "class", "ref": {"entry_id": ids["class/cleric"]}},
    )
    assert r.status_code == 201, r.text
    assert r.json()["values"]["hit_die"] == 8
    assert await _versions(db, sheet["id"]) == []

    r = await _roll(api, "priya", sheet, generator="hp_levels", method="fixed", level=2)
    assert r.status_code == 200, r.text
    assert r.json()["roll"]["results"] == [{"dice": [], "total": 5}]
    assert r.json()["reroll_allowed"] is True

    rng([7])
    r = await _roll(api, "priya", sheet, generator="hp_levels", method="roll", level=2)
    assert r.status_code == 200, r.text
    assert r.json()["roll"]["results"] == [
        {"dice": [{"sides": 8, "value": 7, "dropped": False}], "total": 7}
    ]
    assert r.json()["roll"]["level"] == 2
    r = await _roll(api, "priya", sheet, generator="hp_levels", method="roll", level=2)
    assert r.status_code == 409


# ── Refusals ─────────────────────────────────────────────────────────────────


async def test_who_may_start_read_and_carry_on(api, world, db):
    await _system(db, world, "pf2e")
    r = await api(
        "kit", "POST", f"{_base(world)}/sheets/creations", json={"name": "Nobody"}
    )
    assert r.status_code == 403
    # A player starts only their own.
    r = await api(
        "ines",
        "POST",
        f"{_base(world)}/sheets/creations",
        json={"for_user_id": str(world.id("priya"))},
    )
    assert r.status_code == 403
    assert r.json() == {"detail": "Only a GM can start a character for someone else."}
    # Or for their own characters only.
    r = await api(
        "ines",
        "POST",
        f"{_base(world)}/sheets/creations",
        json={"character_id": str(world.characters["Ossian Vale"].id)},
    )
    assert r.status_code == 403
    # A GM starts one only for somebody at the table.
    r = await api(
        "dana",
        "POST",
        f"{_base(world)}/sheets/creations",
        json={"for_user_id": str(world.id("kit"))},
    )
    assert r.status_code == 422

    sheet = (await _start(api, "priya", name="Merrow Fenn"))["sheet"]
    base = f"{_base(world)}/sheets/{sheet['id']}"
    # Nobody else knows it is there.
    for who in ("ade", "marcus"):
        r = await api(who, "GET", f"{base}/creation")
        assert r.status_code == 404, who
        r = await api(
            who, "PATCH", base, json={"expected_version": 1, "data": {"deity": "x"}}
        )
        assert r.status_code == 404, who
        r = await api(who, "DELETE", base)
        assert r.status_code == 404, who
    r = await api("kit", "GET", f"{base}/creation")
    assert r.status_code == 403
    r = await api("joss", "GET", f"{base}/creation")
    assert r.status_code == 200
    assert r.json()["sheet"]["access"]["role"] == "gm"

    # Carry on with …: Priya's own; every one for a GM; none for anybody else.
    r = await api("priya", "GET", f"{_base(world)}/sheets/creations")
    assert [(x["name"], x["for_name"]) for x in r.json()] == [("Merrow Fenn", "Priya")]
    r = await api("dana", "GET", f"{_base(world)}/sheets/creations")
    assert [x["sheet_id"] for x in r.json()] == [sheet["id"]]
    r = await api("ade", "GET", f"{_base(world)}/sheets/creations")
    assert r.json() == []


async def test_q7_an_unfinished_character_is_not_listed_after_30_days(api, world, db):
    """The list only reads (#1206): the stale one is left out, not deleted."""
    await _system(db, world, "pf2e")
    sheet = (await _start(api, "priya", name="Merrow Fenn"))["sheet"]
    kept = (await _start(api, "priya", name="Sable Wick"))["sheet"]
    row = await db.get(CharacterSheet, uuid.UUID(sheet["id"]))
    row.updated_at = utcnow() - timedelta(days=31)
    await db.flush()
    r = await api("priya", "GET", f"{_base(world)}/sheets/creations")
    assert [x["sheet_id"] for x in r.json()] == [kept["id"]]
    assert (
        await db.scalar(
            select(func.count())
            .select_from(CharacterSheet)
            .where(CharacterSheet.id == uuid.UUID(sheet["id"]))
        )
        == 1
    )


async def test_q7_the_daily_task_deletes_the_stale_creations(
    api, world, db, same_task_session
):
    from app.tasks.reminder_tasks import _purge_stale_sheet_creations_async

    await _system(db, world, "pf2e")
    stale = (await _start(api, "priya", name="Merrow Fenn"))["sheet"]
    kept = (await _start(api, "priya", name="Sable Wick"))["sheet"]
    # #1600: a finished sheet nobody has edited for as long stays.
    finished = (await _start(api, "priya", name="Tobin Reed"))["sheet"]
    done = await db.get(CharacterSheet, uuid.UUID(finished["id"]))
    done.status, done.lore_entry_id = "active", world.article.id
    done.updated_at = utcnow() - timedelta(days=31)
    row = await db.get(CharacterSheet, uuid.UUID(stale["id"]))
    row.updated_at = utcnow() - timedelta(days=31)
    await db.flush()

    assert await _purge_stale_sheet_creations_async() == 1
    assert await db.get(CharacterSheet, uuid.UUID(finished["id"])) is not None
    assert await db.get(CharacterSheet, uuid.UUID(stale["id"])) is None
    assert await db.get(CharacterSheet, uuid.UUID(kept["id"])) is not None
    # Idempotent.
    assert await _purge_stale_sheet_creations_async() == 0


async def test_delete_only_while_being_started(api, world, db):
    await _system(db, world, "pf2e")
    sheet = (await _start(api, "priya", name="Merrow Fenn"))["sheet"]
    base = f"{_base(world)}/sheets/{sheet['id']}"
    r = await api("priya", "DELETE", base)
    assert r.status_code == 204
    r = await api("priya", "GET", f"{base}/creation")
    assert r.status_code == 404

    # A finished sheet is not thrown away here.
    sheet = (await _start(api, "priya", name="Sable Wick"))["sheet"]
    sheet = await _patch(
        api,
        "priya",
        sheet,
        data={"class": "Rogue"},
        creation={
            "boosts": {
                ABILITIES: {**DRAWN_BOOSTS, "free": ["dex", "con", "wis", "int"]}
            }
        },
    )
    r = await _finish(api, "priya", sheet)
    assert r.status_code == 200, r.text
    r = await api("priya", "DELETE", f"{_base(world)}/sheets/{sheet['id']}")
    assert r.status_code == 409
    # The character was made for her (she already plays Ossian: not active).
    character = await db.scalar(
        select(CampaignCharacter).where(CampaignCharacter.name == "Sable Wick")
    )
    assert character.user_id == world.id("priya")
    # And its choices can't be changed as if it were still being started.
    finished = await api(
        "priya", "GET", f"{_base(world)}/lore/{character.lore_entry_id}/sheet"
    )
    await _patch(
        api,
        "priya",
        finished.json(),
        status=409,
        creation={"methods": {ABILITIES: "boosts"}},
    )


async def test_starting_on_a_page_with_an_empty_sheet(api, world, db):
    await _system(db, world, "pf2e")
    page = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.player_character,
        title="Wren Halloway",
        body="",
    )
    db.add(page)
    await db.flush()
    world.characters["Wren Halloway"].lore_entry_id = page.id
    await db.flush()
    r = await api("marcus", "POST", f"{_base(world)}/lore/{page.id}/sheet", json={})
    assert r.status_code == 201, r.text
    empty = r.json()

    started = await _start(api, "marcus", lore_entry_id=str(page.id))
    sheet = started["sheet"]
    assert sheet["id"] != empty["id"]
    assert sheet["lore_entry_id"] == str(page.id)
    assert sheet["data"]["name"] == "Wren Halloway"
    # Starting again carries on with the same one.
    again = await _start(api, "marcus", status=200, lore_entry_id=str(page.id))
    assert again["sheet"]["id"] == sheet["id"]
    # Another player's reading of the page doesn't see it.
    r = await api("priya", "GET", f"{_base(world)}/lore/{page.id}/sheet")
    assert r.status_code == 404
    # Priya can't start one on Marcus's page.
    r = await api(
        "priya",
        "POST",
        f"{_base(world)}/sheets/creations",
        json={"lore_entry_id": str(page.id)},
    )
    assert r.status_code == 403

    sheet = await _patch(
        api,
        "marcus",
        sheet,
        data={"class": "Druid"},
        creation={
            "boosts": {
                ABILITIES: {**DRAWN_BOOSTS, "free": ["dex", "con", "wis", "int"]}
            }
        },
    )
    r = await _finish(api, "marcus", sheet)
    assert r.status_code == 200, r.text
    assert r.json()["lore_entry_id"] == str(page.id)
    # No second page, no second character.
    assert (
        await db.scalar(
            select(func.count())
            .select_from(LoreEntry)
            .where(LoreEntry.title == "Wren Halloway")
        )
        == 1
    )
    assert (
        await db.scalar(
            select(func.count())
            .select_from(CampaignCharacter)
            .where(CampaignCharacter.name == "Wren Halloway")
        )
        == 1
    )

    # A page whose sheet has been filled in is not started over.
    r = await api(
        "marcus",
        "POST",
        f"{_base(world)}/sheets/creations",
        json={"lore_entry_id": str(page.id)},
    )
    assert r.status_code == 409


# ── Only what belongs to this character (D291, #1121) ────────────────────────


async def _picker(api, who, world, sheet, **params):
    r = await api(
        who, "GET", f"{_base(world)}/sheets/{sheet['id']}/picker", params=params
    )
    assert r.status_code == 200, r.text
    return {x["name"] for x in r.json()["results"]}


async def _ossian_started(api, world):
    ossian = world.characters["Ossian Vale"]
    return (await _start(api, "priya", character_id=str(ossian.id)))["sheet"]


async def test_the_picker_lists_only_what_the_character_can_take(api, world, db):
    await _system(db, world, "pf2e")
    ids = await _import(db, "pf2e")
    sheet = await _ossian_started(api, world)
    dwarf = {"ancestry_id": ids["ancestry/dwarf"]}

    every = await _picker(api, "priya", world, sheet, kind="feat", category="ancestry")
    assert {"Dwarven Lore", "Elven Lore", "Natural Ambition"} <= every
    assert every.isdisjoint({"Fleet", "Gang Up"})

    mine = await _picker(
        api, "priya", world, sheet, kind="feat", category="ancestry", **dwarf
    )
    assert mine == {"Dwarven Lore", "Rock Runner"}
    general = await _picker(
        api, "priya", world, sheet, kind="feat", category="general", **dwarf
    )
    assert {"Fleet", "Toughness"} <= general

    assert await _picker(api, "priya", world, sheet, kind="heritage", **dwarf) == {
        "Rock Dwarf"
    }
    elf = {"ancestry_id": ids["ancestry/elf"]}
    assert await _picker(api, "priya", world, sheet, kind="heritage", **elf) == {
        "Woodland Elf"
    }

    # An ancestry typed by hand (no entry) narrows nothing.
    assert await _picker(api, "priya", world, sheet, kind="heritage") >= {
        "Rock Dwarf",
        "Woodland Elf",
        "Skilled Human",
    }

    capped = await _picker(
        api, "priya", world, sheet, kind="feat", category="class", level_max=1
    )
    assert "Nimble Dodge" in capped and "Quick Draw" not in capped


async def test_an_ancestry_feat_takes_its_slot_and_a_second_is_refused(api, world, db):
    await _system(db, world, "pf2e")
    ids = await _import(db, "pf2e")
    sheet = await _ossian_started(api, world)
    url = f"{_base(world)}/sheets/{sheet['id']}/entries"

    def add(slug):
        return api(
            "priya",
            "POST",
            url,
            json={"field": "feats", "ref": {"entry_id": ids[f"feat/{slug}"]}},
        )

    r = await add("rock-runner")
    assert r.status_code == 201, r.text
    body = r.json()
    row = body["entries"][0]
    assert row["fields"] == {"level": 1, "slot": "ancestry"}
    assert _step(body["creation"]["steps"], "ancestry")["choose"][0]["chosen"] == 1

    assert (await add("dwarven-lore")).status_code == 422

    await _patch(api, "priya", body, entries={"remove": [row["id"]]})
    assert (await add("dwarven-lore")).status_code == 201


async def flood(db, ids, *, traits, category, n=120, level=1, prerequisites=()):
    """More feats than one search page holds, all named to sort before the
    ones under test, so a filter applied after the page would find none."""
    like = await db.get(ReferenceEntry, uuid.UUID(str(ids["feat/rock-runner"])))
    for i in range(n):
        db.add(
            ReferenceEntry(
                pack_id=like.pack_id,
                system_id=like.system_id,
                kind="feat",
                slug=f"aaa-{category}-{traits[0]}-{level}-{i:03}",
                name=f"Aaa {category} {traits[0]} {level} {i:03}",
                level=level,
                traits=traits,
                fields={
                    "category": category,
                    "level": level,
                    "traits": traits,
                    "prerequisites": list(prerequisites),
                },
            )
        )
    await db.flush()


async def test_the_picker_narrows_in_the_search_not_on_one_page_of_it(api, world, db):
    await _system(db, world, "pf2e")
    ids = await _import(db, "pf2e")
    await flood(db, ids, traits=["elf"], category="ancestry")
    sheet = await _ossian_started(api, world)
    mine = await _picker(
        api,
        "priya",
        world,
        sheet,
        kind="feat",
        category="ancestry",
        ancestry_id=ids["ancestry/dwarf"],
    )
    assert mine == {"Dwarven Lore", "Rock Runner"}


def test_a_2014_character_page_has_the_2014_sheet_sections_and_a_2024_one_does_not():
    """The page's empty prose headings follow the campaign's rules edition: the
    2014 sheet's Ideals or Treasure are no heading on a 2024 character (#1513)."""
    from types import SimpleNamespace

    from app.services import sheet_definitions_service
    from app.services.sheet_creation import _page_body

    definition = next(
        f.definition
        for f in sheet_definitions_service.builtin_files()
        if f.system_key == "dnd5e" and f.entity_kind == "character"
    )

    def body(rules):
        ctx = SimpleNamespace(
            definition=definition,
            fields=definition["fields"],
            campaign=SimpleNamespace(dnd5e_rules=rules),
        )
        return _page_body(ctx)

    assert body("2024") == "## Appearance\n\n## Backstory\n\n## Notes\n"
    old = body("2014")
    for section in ("Personality traits", "Ideals", "Bonds", "Flaws", "Treasure"):
        assert f"## {section}\n" in old
    assert old.index("## Personality traits") < old.index("## Notes")


async def test_the_same_request_again_carries_on_the_character_it_made(api, world, db):
    """An answer that was lost is asked for again, and must not start a second
    character (#1753)."""
    await _system(db, world, "dnd5e")
    ask = str(uuid.uuid4())
    first = await _start(api, "marcus", name="Wren", request_id=ask)
    again = await _start(api, "marcus", status=200, name="Wren", request_id=ask)
    assert again["sheet"]["id"] == first["sheet"]["id"]
    # Another request, and the same id from somebody else, are their own.
    other = await _start(api, "marcus", name="Wren", request_id=str(uuid.uuid4()))
    theirs = await _start(api, "tomas", name="Bastian", request_id=ask)
    assert len({first["sheet"]["id"], other["sheet"]["id"], theirs["sheet"]["id"]}) == 3
