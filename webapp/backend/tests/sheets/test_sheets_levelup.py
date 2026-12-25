"""Level up (lane 11 PR 16, #737; contract §3.8 routes #26–28; D78, D85,
D204, D210; IS-418, IS-437, IS-461, IS-462).

In the discussions tests' Amberwake (see :mod:`tests.discussions.world`):
Dana and Joss are GMs; Priya plays Ossian Vale, whose page the sheet is made
on; Marcus plays Wren Halloway. Ossian is a PF2e Rogue 6 (the drawing's);
on a 5e campaign the same page carries Tam Ridley, Fighter 3 (the drawing's,
with the kept rolls 8 and 7).
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models.content_pack import utcnow
from app.models.loot import XpAward, XpAwardScope
from app.models.milestone import Milestone
from app.models.session import SessionStatus
from app.models.sheet import CharacterSheetVersion
from app.services import sheet_creation, sheet_levelup
from tests.sheets.test_sheet_content_packs import (
    FIXTURES,
    _add,
    _character_sheet,
    _import,
)


def _base(world) -> str:
    return f"/api/campaigns/{world.campaign.id}"


def _data(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))["data"]


async def _ossian(api, world, db) -> tuple[dict, dict]:
    ids = await _import(db, "pf2e")
    sheet = await _character_sheet(
        api, world, db, "pf2e", _data("pf2e/fixtures/ossian-vale-level-6.json")
    )
    return sheet, ids


async def _tam(api, world, db) -> tuple[dict, dict]:
    ids = await _import(db, "dnd5e")
    sheet = await _character_sheet(
        api, world, db, "dnd5e", _data("dnd5e/fixtures/tam-ridley-level-3.json")
    )
    sheet = await _add(api, world, sheet, "class", ids["class/fighter"], {})
    return sheet, ids


async def _award(db, world, amount, *, character=None, when=None, **kw) -> XpAward:
    award = XpAward(
        campaign_id=world.campaign.id,
        amount=amount,
        scope=XpAwardScope.member if character else XpAwardScope.party,
        character_id=character.id if character else None,
        created_at=when or utcnow() + timedelta(seconds=5),
        **kw,
    )
    db.add(award)
    await db.flush()
    return award


async def _read(api, who, world, sheet) -> dict:
    page = sheet["lore_entry_id"]
    r = await api(who, "GET", f"{_base(world)}/lore/{page}/sheet")
    assert r.status_code == 200, r.text
    return r.json()


async def _preview(api, who, world, sheet, status=200, **body):
    r = await api(
        who,
        "POST",
        f"{_base(world)}/sheets/{sheet['id']}/level-up/preview",
        json=body,
    )
    assert r.status_code == status, r.text
    return r.json()


async def _apply(api, who, world, sheet, status=200, **body):
    r = await api(
        who,
        "POST",
        f"{_base(world)}/sheets/{sheet['id']}/level-up/apply",
        json={"expected_version": sheet["version"], **body},
    )
    assert r.status_code == status, r.text
    return r.json()


async def _options(api, who, world, sheet, status=200, **params):
    r = await api(
        who, "GET", f"{_base(world)}/sheets/{sheet['id']}/options", params=params
    )
    assert r.status_code == status, r.text
    body = r.json()
    # The list is `results` since #1243 (beside fits, filters and total).
    return body["results"] if status == 200 else body


def _step(preview: dict, step_id: str) -> dict:
    return next(s for s in preview["steps"] if s["id"] == step_id)


def _change(preview: dict, label: str) -> dict:
    return next(c for c in preview["changes"] if c["label"] == label)


class Dice:
    def __init__(self, values):
        self.values = list(values)

    def randint(self, a, b):
        return self.values.pop(0)


@pytest.fixture
def rng(monkeypatch):
    def use(values):
        monkeypatch.setattr(sheet_creation, "RNG", Dice(values))

    return use


# ── XP from the ledger (D204) ────────────────────────────────────────────────


async def test_the_ledgers_awards_since_the_sheet_was_made_are_its_xp(api, world, db):
    sheet, _ids = await _ossian(api, world, db)
    ossian = world.characters["Ossian Vale"]
    wren = world.characters["Wren Halloway"]
    # Not these: before the sheet, taken back, someone else's.
    await _award(db, world, 500, when=utcnow() - timedelta(days=3))
    await _award(db, world, 300, deleted_at=utcnow())
    await _award(db, world, 900, character=wren)

    body = await _read(api, "priya", world, sheet)
    assert body["values"]["xp.current"] == 0
    assert body["advancement"]["level_waiting"] is False
    assert body["advancement"]["next_level"] == 7
    assert body["advancement"]["level_why"] == sheet_levelup.NOT_YET
    assert body["access"]["can_level"] is False

    # The party's award (no party named: the main one) and Ossian's own.
    await _award(db, world, 600)
    await _award(db, world, 400, character=ossian)
    body = await _read(api, "priya", world, sheet)
    assert body["values"]["xp.current"] == 1000
    assert body["advancement"] == {
        "mode": "xp",
        "xp_current": 1000,
        "xp_next": 1000,
        "level": 6,
        "next_level": 7,
        "max_level": 20,
        "level_waiting": True,
        "level_why": None,
    }
    assert body["access"]["can_level"] is True
    # Another player reads that Ossian is waiting, and can't level him.
    marcus = await _read(api, "marcus", world, sheet)
    assert marcus["access"]["can_level"] is False
    assert marcus["advancement"]["level_why"] == "You can't edit this sheet."
    await _preview(api, "marcus", world, sheet, status=403)


async def test_a_party_award_counts_for_the_party_the_character_is_in(api, world, db):
    from app.models.party import Party, PartyMember

    sheet, _ids = await _ossian(api, world, db)
    main = Party(campaign_id=world.campaign.id, name="The party", is_main=True)
    other = Party(campaign_id=world.campaign.id, name="The other lot")
    db.add_all([main, other])
    await db.flush()
    db.add(
        PartyMember(party_id=other.id, character_id=world.characters["Ossian Vale"].id)
    )
    await db.flush()
    await _award(db, world, 200)  # the main party's: not Ossian's any more
    await _award(db, world, 700, party_id=other.id)
    body = await _read(api, "priya", world, sheet)
    assert body["values"]["xp.current"] == 700


async def test_a_character_who_has_left_the_party_gets_no_more_of_its_awards(
    api, world, db
):
    """Found by the demo seed (lane 11 PR 17): a retired character, in no
    party any more, was treated as one who had never been placed in any, and
    went on collecting the main party's XP — "Level 5 is waiting" on a sheet
    nobody plays. Their own awards are still theirs."""
    from app.models.party import Party, PartyMember

    sheet, _ids = await _ossian(api, world, db)
    ossian = world.characters["Ossian Vale"]
    main = Party(campaign_id=world.campaign.id, name="The party", is_main=True)
    db.add(main)
    await db.flush()
    db.add(
        PartyMember(
            party_id=main.id,
            character_id=ossian.id,
            left_at=utcnow(),
            left_reason="retired",
        )
    )
    await db.flush()
    await _award(db, world, 1000)  # the party's, after he left it
    await _award(db, world, 1000, party_id=main.id)
    await _award(db, world, 40, character=ossian)
    body = await _read(api, "priya", world, sheet)
    assert body["values"]["xp.current"] == 40
    assert body["advancement"]["level_waiting"] is False


async def test_a_player_levels_only_when_it_is_waiting_and_a_gm_always(api, world, db):
    sheet, _ids = await _ossian(api, world, db)
    r = await _preview(api, "priya", world, sheet, status=403)
    assert r == {"detail": sheet_levelup.NOT_YET}
    assert (await _preview(api, "dana", world, sheet))["to_level"] == 7
    # Only one level at a time.
    await _preview(api, "dana", world, sheet, status=409, to_level=8)
    # A roll for a level is levelling's (D85): not for another level.
    r = await api(
        "dana",
        "POST",
        f"{_base(world)}/sheets/{sheet['id']}/roll",
        json={"generator": "abilities.*.mod", "method": "boosts", "level": 7},
    )
    assert r.status_code == 422, r.text


async def test_a_milestone_campaign_has_no_xp_waiting_and_the_gm_says_when(
    api, world, db
):
    sheet, _ids = await _ossian(api, world, db)
    await _award(db, world, 1000)
    r = await api("dana", "PATCH", _base(world), json={"advancement": "milestone"})
    assert r.status_code == 200, r.text
    assert r.json()["advancement"] == "milestone"
    body = await _read(api, "priya", world, sheet)
    assert body["advancement"]["mode"] == "milestone"
    assert body["advancement"]["level_waiting"] is False
    assert body["access"]["can_level"] is False
    # The page is told why before it asks (it does not ask); a GM is named by
    # no name (D174). Asking all the same is still refused.
    assert body["advancement"]["level_why"] == sheet_levelup.BY_MILESTONE
    assert body["advancement"]["level_why"] == (
        "In this campaign the GM says when a character reaches a level."
    )
    r = await _preview(api, "priya", world, sheet, status=403)
    assert r["detail"] == sheet_levelup.BY_MILESTONE
    gm = await _read(api, "dana", world, sheet)
    assert gm["access"]["can_level"] is True
    assert gm["advancement"]["level_why"] is None
    await _preview(api, "dana", world, sheet)


async def test_settings_general_says_xp_or_milestone(api, world, db):
    r = await api("priya", "PATCH", _base(world), json={"advancement": "milestone"})
    assert r.status_code == 403, r.text
    for bad in (None, "weekly"):
        r = await api("dana", "PATCH", _base(world), json={"advancement": bad})
        assert r.status_code == 422, r.text
    r = await api("dana", "GET", _base(world))
    assert r.json()["advancement"] == "xp"
    r = await api("dana", "PATCH", _base(world), json={"advancement": "milestone"})
    assert r.json()["advancement"] == "milestone"
    r = await api("dana", "PATCH", _base(world), json={"advancement": "xp"})
    assert r.json()["advancement"] == "xp"


async def test_a_level_the_gm_locked_is_the_gms_to_raise(api, world, db):
    sheet, _ids = await _ossian(api, world, db)
    await _award(db, world, 1000)
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/sheets/{sheet['id']}",
        json={"expected_version": sheet["version"], "locks": {"level": True}},
    )
    assert r.status_code == 200, r.text
    body = await _read(api, "priya", world, sheet)
    assert body["advancement"]["level_waiting"] is True
    assert body["access"]["can_level"] is False
    assert body["advancement"]["level_why"] == "Level is locked by the GM."
    r = await _preview(api, "priya", world, sheet, status=403)
    assert r["detail"] == "Level is locked by the GM."


# ── Pathfinder 2e: Ossian reaches level 7 ────────────────────────────────────


async def test_pf2e_level_7_walks_the_rogues_level_in_order(api, world, db):
    sheet, ids = await _ossian(api, world, db)
    await _award(db, world, 1000)
    p = await _preview(api, "priya", world, sheet)
    assert (p["from_level"], p["to_level"]) == (6, 7)
    assert [s["id"] for s in p["steps"]] == [
        "hp", "features", "feat_skill", "feat_general", "skill_increase", "review",
    ]  # fmt: skip
    assert [s["label"] for s in p["steps"]] == [
        "Hit points", "Class features", "Skill feat", "General feat",
        "Skill increase", "What changes",
    ]  # fmt: skip
    # Nothing to choose: the formula's hit points and the Rogue's own. The
    # sum is worded as the sheet words it (D253).
    hp = _step(p, "hp")
    assert (hp["mode"], hp["done"]) == ("formula", True)
    assert (hp["before"], hp["after"], hp["gain"]) == (68, 78, 10)
    assert hp["why"] == "Ancestry 8 + 7 levels 70 (Class 8 + Con 2 each)"
    features = _step(p, "features")
    assert features["done"] is True
    assert [g["name"] for g in features["grants"]] == [
        "Evasive Reflexes", "Perception Mastery", "Weapon Specialization",
    ]  # fmt: skip
    assert p["valid"] is False
    assert p["missing"] == ["feat_skill", "feat_general", "skill_increase"]
    assert _step(p, "feat_general")["blocking"] == "Choose a feat first."

    # One rank, within what level 7 allows (master; legendary from 15).
    skills = {o["key"]: o for o in _step(p, "skill_increase")["options"]}
    assert _step(p, "skill_increase")["max_rank"] == "Master"
    assert skills["deception"] == {
        "key": "deception", "label": "Deception", "from": "Expert", "to": "Master",
        "eligible": True,
    }  # fmt: skip
    assert skills["stealth"]["eligible"] is False
    assert skills["stealth"]["why"] == "at level 15"
    assert skills["arcana"]["to"] == "Trained" and skills["arcana"]["eligible"]

    p = await _preview(
        api,
        "priya",
        world,
        sheet,
        choices={
            "feat_skill": {"entry_id": ids["feat/cat-fall"]},
            "feat_general": {"entry_id": ids["feat/fleet"]},
            "skill_increase": "deception",
        },
    )
    assert p["valid"] is True and p["missing"] == []
    assert _change(p, "Hit Points") == {
        "path": "hp.max", "label": "Hit Points", "before": "68", "after": "78",
        "why": "Class 8 + Con 2",
    }  # fmt: skip
    deception = _change(p, "Deception")
    assert (deception["before"], deception["after"]) == ("+11", "+14")
    assert deception["why"] == "the level; skill increase: master"
    # Only the trained skills rise with the level, so the row counts them
    # rather than saying "every other skill".
    others = next(c for c in p["changes"] if c.get("count"))
    assert others["label"] == "8 other skills"
    assert (others["after"], others["why"]) == ("+1", "the level")
    assert _change(p, "New")["after"] == (
        "Evasive Reflexes · Perception Mastery · Weapon Specialization"
        " · Cat Fall · Fleet"
    )
    assert _change(p, "New")["why"] == "level 7"


async def test_pf2e_feats_the_step_may_take_and_why_not(api, world, db):
    sheet, ids = await _ossian(api, world, db)
    await _award(db, world, 1000)
    general = await _options(api, "priya", world, sheet, step="feat_general")
    by_name = {o["name"]: o for o in general}
    # A general slot takes a skill feat too; a class feat is not offered.
    assert {"Fleet", "Toughness", "Cat Fall"} <= set(by_name)
    assert "Gang Up" not in by_name
    assert by_name["Fleet"]["eligible"] is True
    # Only what can be taken now is listed (D291, Q167): not Wall Jump, whose
    # prerequisite is unmet.
    assert "Wall Jump" not in by_name
    assert all(o["eligible"] for o in general)
    skill = await _options(api, "priya", world, sheet, step="feat_skill")
    assert {o["fields"]["category"] for o in skill} == {"skill"}
    # A player who can't level has no options to read either.
    await _options(api, "marcus", world, sheet, step="feat_general", status=403)

    # Choosing one it can't take holds the step, and says why.
    p = await _preview(
        api,
        "priya",
        world,
        sheet,
        choices={"feat_general": {"entry_id": ids["feat/wall-jump"]}},
    )
    assert _step(p, "feat_general")["blocking"] == "Needs master in Athletics."
    # A feat typed by name, when the content hasn't it (owner answer Q8).
    p = await _preview(
        api, "priya", world, sheet, choices={"feat_general": {"name": "Hefty Hauler"}}
    )
    assert _step(p, "feat_general")["done"] is True


async def _class_sheet(api, world, db, *, class_name: str, level: int = 6):
    ids = await _import(db, "pf2e")
    data = _data("pf2e/fixtures/ossian-vale-level-6.json")
    data["class"] = class_name
    data["level"] = level
    sheet = await _character_sheet(api, world, db, "pf2e", data)
    return sheet, ids


async def test_a_class_feat_step_omits_another_classes_feat(api, world, db):
    """D291 (D261 before it): the feats carry their class as a trait, not a
    prerequisite, so a Rogue was offered a Fighter's feat. Now it isn't listed."""
    sheet, _ids = await _class_sheet(api, world, db, class_name="Rogue")
    out = await _options(api, "dana", world, sheet, category="class")
    by_name = {o["name"]: o for o in out}
    assert "Sudden Charge" not in by_name
    assert "Reactive Shield" not in by_name
    # Their own class's, and one that names no class at all, are as before.
    assert by_name["Gang Up"]["eligible"] is True
    assert "why" not in by_name["Gang Up"]

    # A Fighter sees it the other way round.
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/sheets/{sheet['id']}",
        json={"expected_version": sheet["version"], "data": {"class": "Fighter"}},
    )
    assert r.status_code == 200, r.text
    fighter = r.json()
    out = await _options(api, "dana", world, fighter, category="class")
    by_name = {o["name"]: o for o in out}
    assert by_name["Sudden Charge"]["eligible"] is True
    assert "why" not in by_name["Sudden Charge"]
    assert "Skirmish Strike" not in by_name
    assert "Gang Up" not in by_name
    # Only a class feat step minds: a general slot has no class feats at all,
    # and a skill feat carries no class trait.
    skill = await _options(api, "dana", world, fighter, category="skill")
    assert all(o["eligible"] for o in skill)


async def test_an_ancestry_feat_step_omits_another_ancestrys_feat(api, world, db):
    """D291: a human is offered human ancestry feats, not a dwarf's."""
    sheet, ids = await _class_sheet(api, world, db, class_name="Rogue", level=4)
    out = await _options(api, "dana", world, sheet, category="ancestry")
    names = {o["name"] for o in out}
    assert "Cooperative Nature" in names
    assert names.isdisjoint({"Dwarven Lore", "Rock Runner", "Elven Lore", "Nimble Elf"})
    # Still refused at the apply, were it forced through.
    p = await _preview(
        api,
        "dana",
        world,
        sheet,
        choices={"feat_ancestry": {"entry_id": ids["feat/rock-runner"]}},
    )
    step = _step(p, "feat_ancestry")
    assert step["done"] is False
    assert step["blocking"] == "A dwarf feat."


async def test_a_class_feat_chosen_for_another_class_holds_the_step_and_the_apply(
    api, world, db
):
    sheet, ids = await _class_sheet(api, world, db, class_name="Rogue", level=7)
    p = await _preview(
        api,
        "dana",
        world,
        sheet,
        choices={"feat_class": {"entry_id": ids["feat/sudden-charge"]}},
    )
    step = _step(p, "feat_class")
    assert step["done"] is False
    assert step["blocking"] == "A fighter feat."
    r = await _apply(
        api,
        "dana",
        world,
        sheet,
        status=422,
        choices={"feat_class": {"entry_id": ids["feat/sudden-charge"]}},
    )
    assert r["detail"].startswith("Some steps aren't finished yet:")
    assert "feat_class" in {e["path"] for e in r["errors"]}

    # A feat typed by name is kept as a name (D250), whatever class it is.
    p = await _preview(
        api, "dana", world, sheet, choices={"feat_class": {"name": "Sudden Charge"}}
    )
    assert _step(p, "feat_class")["done"] is True


async def test_no_class_record_means_no_class_grounds_for_refusing(api, world, db):
    """A class typed by hand that the content doesn't have: nothing is another
    class's feat to a character who has none."""
    sheet, ids = await _class_sheet(api, world, db, class_name="Gunslinger", level=7)
    out = await _options(api, "dana", world, sheet, category="class")
    assert out
    assert not [o for o in out if str(o.get("why", "")).endswith(" feat.")]
    p = await _preview(
        api,
        "dana",
        world,
        sheet,
        choices={"feat_class": {"entry_id": ids["feat/sudden-charge"]}},
    )
    assert _step(p, "feat_class")["done"] is True


def test_the_reason_takes_an_article_and_every_class_a_feat_names():
    rule = {
        "own": {"fighter"},
        "all": {
            "fighter": "fighter",
            "rogue": "rogue",
            "alchemist": "alchemist",
            "ranger": "ranger",
        },
    }

    def why(traits):
        return sheet_levelup._other_class_why(rule, {"traits": traits})

    assert why(["alchemist", "uncommon"]) == "An alchemist feat."
    assert why(["rogue"]) == "A rogue feat."
    assert why(["rogue", "ranger"]) == "A rogue or ranger feat."
    # Available when any of the classes is the character's; or none is named.
    assert why(["rogue", "fighter"]) is None
    assert why(["flourish", "open"]) is None
    assert why([]) is None
    assert sheet_levelup._other_class_why(None, {"traits": ["rogue"]}) is None


async def test_pf2e_reach_level_7_keeps_a_version_first_and_adds_a_milestone(
    api, world, db
):
    sheet, ids = await _ossian(api, world, db)
    await _award(db, world, 1000)
    r = await api(
        "priya",
        "POST",
        f"{_base(world)}/sheets/{sheet['id']}/resources",
        json={"ops": [{"path": "hp", "op": "set", "value": 51}]},
    )
    assert r.status_code == 200, r.text
    sheet = await _read(api, "priya", world, sheet)
    choices = {
        "feat_skill": {"entry_id": ids["feat/cat-fall"]},
        "feat_general": {"entry_id": ids["feat/fleet"]},
        "skill_increase": "deception",
    }
    # Not every step done: nothing changes.
    r = await _apply(api, "priya", world, sheet, status=422, choices={})
    assert r["detail"].startswith("Some steps aren't finished yet:")
    assert {e["path"] for e in r["errors"]} == {
        "feat_skill",
        "feat_general",
        "skill_increase",
    }
    # On a version the sheet moved on from: 409 with the sheet as it is.
    stale = {**sheet, "version": sheet["version"] - 1}
    r = await _apply(api, "priya", world, stale, status=409, choices=choices)
    assert r["current"]["version"] == sheet["version"]

    out = await _apply(api, "priya", world, sheet, choices=choices)
    assert out["data"]["level"] == 7
    assert out["data"]["xp.spent"] == 1000
    assert out["values"]["xp.current"] == 0
    assert out["values"]["hp.max"] == 78
    assert out["resources"]["hp"]["current"] == 61
    assert out["data"]["skills.deception.rank"] == 3
    assert out["advancement"]["level_waiting"] is False
    feats = [e for e in out["entries"] if e["field"] == "feats"]
    fleet = next(e for e in feats if e["name"] == "Fleet")
    assert fleet["ref"]["entry_id"] == ids["feat/fleet"]
    assert fleet["fields"] == {"level": 7, "slot": "general"}
    features = [e["name"] for e in out["entries"] if e["field"] == "class_features"]
    assert features == [
        "Evasive Reflexes",
        "Perception Mastery",
        "Weapon Specialization",
    ]

    versions = (
        await db.scalars(
            select(CharacterSheetVersion)
            .where(CharacterSheetVersion.sheet_id == uuid.UUID(sheet["id"]))
            .order_by(CharacterSheetVersion.number)
        )
    ).all()
    assert [v.kind for v in versions][-2:] == ["level_before", "level_up"]
    before, after = versions[-2], versions[-1]
    assert before.data["level"] == 6 and after.data["level"] == 7
    assert before.summary == "Level 6, before reaching level 7"
    assert after.summary.startswith("Reached level 7: ")

    # D210: a milestone, on the last played session.
    assert out["milestone"]["title"] == "Ossian Vale reached level 7"
    assert out["milestone"]["session_id"] == str(world.played.id)
    row = await db.get(Milestone, uuid.UUID(out["milestone"]["id"]))
    assert row.session_id == world.played.id

    # A level taken early can be put back.
    r = await api(
        "priya",
        "POST",
        f"{_base(world)}/sheets/{sheet['id']}/versions/{before.id}/restore",
        json={"expected_version": out["version"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["level"] == 6
    assert r.json()["advancement"]["level_waiting"] is True


async def test_a_level_reached_with_no_session_played_yet(api, world, db):
    sheet, _ids = await _ossian(api, world, db)
    world.played.status = SessionStatus.cancelled
    await db.flush()
    out = await _apply(
        api,
        "dana",
        world,
        sheet,
        choices={
            "feat_skill": {"name": "Terrain Expertise"},
            "feat_general": {"name": "Incredible Initiative"},
            "skill_increase": "diplomacy",
        },
    )
    assert out["milestone"]["session_id"] is None
    assert out["milestone"]["title"] == "Ossian Vale reached level 7"


async def test_the_last_level_is_the_last(api, world, db):
    sheet, _ids = await _ossian(api, world, db)
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/sheets/{sheet['id']}",
        json={"expected_version": sheet["version"], "data": {"level": 20}},
    )
    assert r.status_code == 200, r.text
    body = await _read(api, "dana", world, sheet)
    assert body["advancement"]["next_level"] is None
    assert body["access"]["can_level"] is False
    r = await _preview(api, "dana", world, sheet, status=409)
    assert r["detail"] == sheet_levelup.LAST_LEVEL


async def test_pf2e_attribute_boosts_at_level_5_are_partial_above_4(api, world, db):
    ids = await _import(db, "pf2e")
    data = {
        **_data("pf2e/fixtures/ossian-vale-level-6.json"),
        "level": 4,
    }
    sheet = await _character_sheet(api, world, db, "pf2e", data)
    p = await _preview(api, "dana", world, sheet)
    assert [s["id"] for s in p["steps"]][-2:] == ["boost", "review"]
    boost = _step(p, "boost")
    options = {o["key"]: o for o in boost["options"]}
    assert boost["count"] == 4
    assert options["dex"] == {
        "key": "dex", "label": "Dexterity", "from": 4, "to": 4, "partial": True,
        "eligible": True,
    }  # fmt: skip
    assert options["con"]["to"] == 3 and options["con"]["partial"] is False
    # Before any boost: the level's own ten.
    hp = _step(p, "hp")
    assert (hp["before"], hp["after"], hp["gain"]) == (48, 58, 10)
    assert hp["why"] == "Ancestry 8 + 5 levels 50 (Class 8 + Con 2 each)"
    p = await _preview(
        api, "dana", world, sheet, choices={"boost": ["dex", "con", "con"]}
    )
    assert _step(p, "boost")["blocking"] == "Boost a different attribute each time."
    p = await _preview(api, "dana", world, sheet, choices={"boost": ["dex", "con"]})
    assert _step(p, "boost")["blocking"] == "Choose 2 more boosts first."
    choices = {
        "boost": ["dex", "con", "wis", "str"],
        "feat_ancestry": {"entry_id": ids["feat/cooperative-nature"]},
        "feat_skill": {"entry_id": ids["feat/cat-fall"]},
        "skill_increase": "arcana",
    }
    p = await _preview(api, "dana", world, sheet, choices=choices)
    assert p["valid"] is True, p["missing"]
    # A boost to Constitution at this level counts for every level: the Hit
    # points step says what What changes says, not the level's formula alone.
    hp = _step(p, "hp")
    assert (hp["before"], hp["after"], hp["gain"]) == (48, 63, 15)
    assert hp["why"] == "Ancestry 8 + 5 levels 55 (Class 8 + Con 3 each)"
    row = _change(p, "Hit Points")
    assert (row["before"], row["after"]) == ("48", "63")
    assert row["why"] == "Class 8 + Con 2; attribute boosts"
    # Four of the six attributes moving alike is one row that names the four;
    # "every" is kept for when every one of the kind moved.
    four = await _preview(
        api,
        "dana",
        world,
        sheet,
        choices={**choices, "boost": ["int", "con", "wis", "str"]},
    )
    assert not [c for c in four["changes"] if c["label"] == "Every attribute"]
    named = next(c for c in four["changes"] if c.get("count") == 4)
    assert named["label"].count(" · ") == 3 and "Every" not in named["label"]
    assert (named["before"], named["after"]) == ("", "+1")
    out = await _apply(api, "dana", world, sheet, choices=choices)
    assert out["values"]["hp.max"] == 63
    assert out["data"]["abilities.dex.mod"] == 4
    assert out["data"]["abilities.dex.partial"] is True
    assert out["data"]["abilities.con.mod"] == 3
    assert out["data"]["abilities.str.mod"] == 1


# ── D&D 5e: Tam reaches level 4 ──────────────────────────────────────────────


async def test_5e_hit_points_roll_the_die_and_the_roll_stands(api, world, db, rng):
    sheet, _ids = await _tam(api, world, db)
    await _award(db, world, 2700)
    r = await api(
        "priya",
        "POST",
        f"{_base(world)}/sheets/{sheet['id']}/resources",
        json={"ops": [{"path": "hp", "op": "set", "value": 24}]},
    )
    assert r.status_code == 200, r.text
    body = await _read(api, "priya", world, sheet)
    assert body["values"]["hp.max"] == 31
    assert body["advancement"]["level_waiting"] is True
    p = await _preview(api, "priya", world, sheet)
    assert [s["id"] for s in p["steps"]] == ["hp", "features", "asi_or_feat", "review"]
    hp = _step(p, "hp")
    assert hp["mode"] == "generator" and hp["done"] is False
    assert hp["methods"] == [
        {"id": "roll", "kind": "roll", "label": "Roll the hit die", "expr": "1d@hit_die", "die": 10},
        {"id": "fixed", "kind": "fixed", "label": "Take the fixed value", "value": 6},
    ]  # fmt: skip

    # The server rolls, for the level being reached only, once.
    roll = f"{_base(world)}/sheets/{sheet['id']}/roll"
    rng([7])
    r = await api(
        "priya",
        "POST",
        roll,
        json={"generator": "hp_levels", "method": "roll", "level": 5},
    )
    assert r.status_code == 409, r.text
    r = await api(
        "marcus",
        "POST",
        roll,
        json={"generator": "hp_levels", "method": "roll", "level": 4},
    )
    assert r.status_code == 403, r.text
    r = await api(
        "priya",
        "POST",
        roll,
        json={"generator": "hp_levels", "method": "roll", "level": 4, "step": "hp"},
    )
    assert r.status_code == 200, r.text
    rolled = r.json()["roll"]
    assert rolled["results"] == [
        {"dice": [{"sides": 10, "value": 7, "dropped": False}], "total": 7}
    ]
    assert r.json()["reroll_allowed"] is False
    r = await api(
        "priya",
        "POST",
        roll,
        json={"generator": "hp_levels", "method": "roll", "level": 4},
    )
    assert r.status_code == 409, r.text

    # Rolled, the roll stands: taking the fixed value instead is refused.
    p = await _preview(api, "priya", world, sheet, hp={"method": "fixed"})
    assert p["valid"] is False
    assert p["problems"] == [
        {"path": "hp.method", "message": sheet_levelup.ROLL_STANDS}
    ]
    p = await _preview(
        api,
        "priya",
        world,
        sheet,
        hp={"method": "roll", "roll_id": rolled["id"]},
        choices={"asi_or_feat": {"mode": "asi", "plus": {"str": 2}}},
    )
    hp = _step(p, "hp")
    assert (hp["done"], hp["value"], hp["why"]) == (True, 7, "Rolled 7 + Con 2")
    assert (hp["before"], hp["after"], hp["gain"]) == (31, 40, 9)
    assert hp["rolled"]["id"] == rolled["id"]
    assert _change(p, "Hit Points")["before"] == "31"
    assert _change(p, "Hit Points")["after"] == "40"
    assert _change(p, "Hit Points")["why"] == "Rolled 7 + Con 2"
    assert _change(p, "Strength")["before"] == "16"
    assert _change(p, "Strength")["after"] == "18"
    athletics = _change(p, "Athletics")
    assert (athletics["before"], athletics["after"]) == ("+5", "+6")
    assert athletics["why"] == "improvement: +2 Strength"
    assert p["valid"] is True

    out = await _apply(
        api,
        "priya",
        world,
        sheet,
        hp={"method": "roll", "roll_id": rolled["id"]},
        choices={"asi_or_feat": {"mode": "asi", "plus": {"str": 2}}},
    )
    assert out["data"]["level"] == 4
    assert out["data"]["hp_levels"][-1] == {"level": 4, "method": "roll", "value": 7}
    assert out["values"]["hp.max"] == 40
    assert out["resources"]["hp"]["current"] == 33
    assert out["data"]["abilities.str.score"] == 18
    assert out["data"]["features"][-1]["name"] == "Ability Score Improvement"
    assert out["milestone"]["title"] == "Tam Ridley reached level 4"


async def test_5e_take_the_fixed_value(api, world, db):
    sheet, _ids = await _tam(api, world, db)
    p = await _preview(api, "dana", world, sheet, hp={"method": "fixed"})
    hp = _step(p, "hp")
    assert (hp["done"], hp["value"], hp["why"]) == (True, 6, "Fixed 6 + Con 2")
    assert _change(p, "Hit Points")["after"] == "39"


async def test_5e_improvement_rules_and_a_feat_instead(api, world, db):
    sheet, ids = await _tam(api, world, db)
    fixed = {"method": "fixed"}

    async def asi(value):
        p = await _preview(
            api, "dana", world, sheet, hp=fixed, choices={"asi_or_feat": value}
        )
        return _step(p, "asi_or_feat")

    assert (await asi(None))["blocking"] == "Choose an improvement or a feat first."
    assert (await asi({"mode": "asi", "plus": {}}))["blocking"] == (
        "Place +2 to one score, or +1 to two."
    )
    assert (await asi({"mode": "asi", "plus": {"str": 1}}))["blocking"] == (
        "Place the last +1 first."
    )
    assert (await asi({"mode": "asi", "plus": {"str": 3}}))["blocking"] == (
        "+2 to one score, or +1 to two."
    )
    assert (await asi({"mode": "asi", "plus": {"str": 1, "dex": 1}}))["done"] is True
    step = await asi({"mode": "asi", "plus": {"str": 1, "dex": 1}})
    assert {o["key"]: o["score"] for o in step["options"]}["str"] == 16

    # No score may pass 20.
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/sheets/{sheet['id']}",
        json={
            "expected_version": sheet["version"],
            "data": {"abilities.str.score": 19},
        },
    )
    assert r.status_code == 200, r.text
    assert (await asi({"mode": "asi", "plus": {"str": 2}}))["blocking"] == (
        "No score may pass 20: Strength is 19."
    )

    # A feat from the loaded content instead.
    options = await _options(api, "dana", world, sheet, step="asi_or_feat")
    names = [o["name"] for o in options]
    assert "Grappler" in names
    assert "Ability Score Improvement" not in names
    assert all(o["fields"]["category"] == "general" for o in options)
    step = await asi({"mode": "feat", "entry_id": ids["feat/grappler"]})
    assert step["done"] is True
    assert step["chosen"] == {"entry_id": ids["feat/grappler"], "name": "Grappler"}
    step = await asi({"mode": "feat", "entry_id": ids["feat/boon-of-fortitude"]})
    assert step["blocking"] == "It is an epic boon feat."
    fresh = await _read(api, "dana", world, sheet)
    out = await _apply(
        api,
        "dana",
        world,
        fresh,
        hp=fixed,
        choices={"asi_or_feat": {"mode": "feat", "entry_id": ids["feat/grappler"]}},
    )
    grappler = next(e for e in out["entries"] if e["name"] == "Grappler")
    assert grappler["field"] == "feats"
    assert grappler["fields"] == {"level": 4}


async def test_the_options_are_not_crowded_out_by_other_ancestrys_feats(api, world, db):
    from tests.sheets.test_sheets_creation import flood

    sheet, ids = await _class_sheet(api, world, db, class_name="Rogue", level=4)
    await flood(db, ids, traits=["dwarf"], category="ancestry")
    await flood(db, ids, traits=["fighter"], category="class")
    ancestry = await _options(api, "dana", world, sheet, category="ancestry")
    assert "Cooperative Nature" in {o["name"] for o in ancestry}
    klass = await _options(api, "dana", world, sheet, category="class")
    assert "Gang Up" in {o["name"] for o in klass}


async def test_above_level_feats_are_left_out_by_the_query(api, world, db, monkeypatch):
    """Level is in the query: 120 feats above the character's level, sorting
    first, do not crowd out a takeable one even when one page is all it reads."""
    from tests.sheets.test_sheets_creation import flood

    sheet, ids = await _class_sheet(api, world, db, class_name="Rogue", level=4)
    await flood(db, ids, traits=["general"], category="general", level=20)
    monkeypatch.setattr(sheet_levelup, "OPTIONS_SCAN", sheet_levelup.OPTIONS_PAGE)
    out = await _options(api, "dana", world, sheet, category="general")
    assert "Fleet" in {o["name"] for o in out}
    assert not [o for o in out if o["name"].startswith("Aaa")]


def test_an_unreadable_entry_id_is_left_out_of_the_query():
    """A NULL in NOT IN would leave no feat to choose."""
    row = {"kind": sheet_levelup.FEAT, "ref": {"entry_id": "not-an-id"}}
    assert len(sheet_levelup._cheap_refusals(1, [row])) == 1


async def test_the_options_scan_stops_at_its_bound(api, world, db, monkeypatch):
    from app.services import sheet_service
    from tests.sheets.test_sheets_creation import flood

    sheet, ids = await _class_sheet(api, world, db, class_name="Rogue", level=4)
    await flood(
        db,
        ids,
        traits=["general"],
        category="general",
        n=350,
        prerequisites=["Level 20"],
    )
    calls = []
    real = sheet_service.picker

    async def counting(*a, **kw):
        calls.append(kw.get("offset", 0))
        return await real(*a, **kw)

    monkeypatch.setattr(sheet_service, "picker", counting)
    monkeypatch.setattr(sheet_levelup, "OPTIONS_PAGE", 100)
    monkeypatch.setattr(sheet_levelup, "OPTIONS_SCAN", 200)
    out = await _options(api, "dana", world, sheet, category="general")
    assert calls == [0, 100]
    assert not [o for o in out if o["name"].startswith("Aaa")]
    # A search term reads the ranked candidates once, never page by page.
    calls.clear()
    await _options(api, "dana", world, sheet, category="general", q="Aaa")
    assert calls == [0]
