"""What a sheet keeps when part of it is replaced (#1708): what was spent,
cast, rested and hurt at the table, and who may read each field (D408)."""

from __future__ import annotations

import copy
import dataclasses
import json
import random
import uuid
from functools import cache
from pathlib import Path

import pytest

from app.services import sheet_keep
from app.services.audience_service import (
    Audience,
    Character,
    PartyRef,
    Person,
    Roster,
    audience_from_json,
    audience_to_json,
)
from app.services.sheet_projection import GM_ONLY, Visibility, group_specs
from app.services.sheet_service import fields_of
from app.sheets.evaluator import compile_definition
from tests.sheets import test_sheets_levelup as levelup
from tests.sheets.test_sheets_hot_half import _base, _page, _read, _rest, _sheet
from tests.sheets.test_sheets_hot_half import _system, _wren

LIMITED = [
    {"name": "Second Wind", "max": 2, "spent": 0, "recharge": "short"},
    {"name": "Action Surge", "max": 1, "spent": 0, "recharge": "short"},
]


async def _patch(api, who, sheet, **body):
    return await api(
        who,
        "PATCH",
        f"{_base(api.world)}/sheets/{sheet['id']}",
        json={"expected_version": sheet["version"], **body},
    )


async def _hot(api, who, sheet, **op):
    url = f"{_base(api.world)}/sheets/{sheet['id']}/resources"
    return await api(who, "POST", url, json={"ops": [op]})


async def _spend(api, sheet, row, value=1, **op):
    op = {"path": "limited_uses", "column": "spent", "op": "set", **op}
    return await _hot(api, "priya", sheet, row=str(row), value=value, **op)


async def _versions(api, sheet) -> list[dict]:
    r = await api("dana", "GET", f"{_base(api.world)}/sheets/{sheet['id']}/versions")
    assert r.status_code == 200, r.text
    return r.json()


async def _put_back(api, who, sheet, version_id) -> dict:
    r = await api(
        who,
        "POST",
        f"{_base(api.world)}/sheets/{sheet['id']}/versions/{version_id}/restore",
        json={"expected_version": sheet["version"]},
    )
    assert r.status_code == 200, r.text
    return r.json()


async def _tam(api, db, world) -> dict:
    await _system(db, world, "dnd5e")
    page = await _page(db, world, "Ossian Vale")
    data = {"name": "Tam", "level": 3, "limited_uses": LIMITED}
    return await _sheet(api, "priya", page, data=data)


def _spent(sheet) -> dict:
    return {r["name"]: r["spent"] for r in sheet["data"]["limited_uses"]}


# ── A list saved whole ───────────────────────────────────────────────────────


async def test_a_list_saved_from_an_older_read_keeps_what_was_spent(api, world, db):
    sheet = await _tam(api, db, world)
    assert (await _spend(api, sheet, 1)).status_code == 200
    rows = copy.deepcopy(sheet["data"]["limited_uses"])
    rows[0]["name"] = "Second Wind (bonus action)"
    r = await _patch(
        api,
        "dana",
        sheet,
        data={"limited_uses": rows},
        resources_rev=sheet["resources_rev"],
    )
    assert r.status_code == 200, r.text
    assert _spent(r.json()) == {"Second Wind (bonus action)": 0, "Action Surge": 1}


async def test_a_use_typed_on_the_list_as_it_is_now_is_saved(api, world, db):
    sheet = await _tam(api, db, world)
    await _spend(api, sheet, 1)
    now = await _read(api, "priya", sheet)
    rows = copy.deepcopy(now["data"]["limited_uses"])
    rows[1]["spent"] = 0
    r = await _patch(
        api,
        "priya",
        now,
        data={"limited_uses": rows},
        resources_rev=now["resources_rev"],
    )
    assert _spent(r.json()) == {"Second Wind": 0, "Action Surge": 0}


async def test_a_use_is_spent_on_the_row_that_was_named(api, world, db):
    sheet = await _tam(api, db, world)
    first = {"name": "Lay on Hands", "max": 15, "spent": 0, "recharge": "long"}
    r = await _patch(api, "dana", sheet, data={"limited_uses": [first, *LIMITED]})
    assert r.status_code == 200
    # Priya's page still has Action Surge as row 1.
    r = await _spend(api, sheet, 1, name="Action Surge")
    assert r.status_code == 200, r.text
    now = await _read(api, "priya", sheet)
    assert _spent(now) == {"Lay on Hands": 0, "Second Wind": 0, "Action Surge": 1}
    r = await _spend(api, sheet, 1, name="Bardic Inspiration")
    assert r.status_code == 409


@pytest.mark.parametrize(
    ("new", "old", "found"),
    [
        # Moved, one removed, one added.
        (["b", "a"], ["a", "b"], [1, 0]),
        (["c"], ["a", "b", "c"], [2]),
        (["a", "new", "b"], ["a", "b"], [0, None, 1]),
        # Renamed in place; two alike keep their own.
        (["a", "B2"], ["a", "b"], [0, 1]),
        (["a", "a"], ["a", "a"], [0, 1]),
        ([], ["a"], []),
        (["a"], [], [None]),
    ],
)
def test_which_row_is_which(new, old, found):
    rows = [[{"name": n, "spent": i} for i, n in enumerate(x)] for x in (new, old)]
    assert sheet_keep.match_rows(*rows, {"spent"}) == found


def test_a_row_is_known_by_its_name_when_its_other_columns_changed():
    old = [{"name": "Rage", "max": 2, "spent": 2}, {"name": "Ki", "max": 3}]
    new = [{"name": "Ki", "max": 4, "spent": 1}, {"name": "Rage", "max": 3}]
    assert sheet_keep.keep_hot_rows(new, old, {"spent"}) == [
        {"name": "Ki", "max": 4},
        {"name": "Rage", "max": 3, "spent": 2},
    ]


# ── Put back ─────────────────────────────────────────────────────────────────


async def test_put_back_does_not_undo_a_rest(api, world, db):
    sheet = await _wren(api, db, world)  # Lightning Bolt is expended.
    sheet = (await _patch(api, "dana", sheet, data={"level": 7})).json()
    assert (await _rest(api, "marcus", sheet, "daily")).status_code == 200
    now = await _read(api, "marcus", sheet)
    first = (await _versions(api, sheet))[-1]
    out = await _put_back(api, "marcus", now, first["id"])
    assert not any(e["fields"].get("expended") for e in out["entries"])


async def test_put_back_does_not_give_back_a_spent_use(api, world, db):
    sheet = await _tam(api, db, world)
    sheet = (await _patch(api, "dana", sheet, data={"level": 4})).json()
    await _spend(api, sheet, 0, 2)
    first = (await _versions(api, sheet))[-1]
    out = await _put_back(api, "priya", sheet, first["id"])
    assert out["data"]["level"] == 3
    assert _spent(out) == {"Second Wind": 2, "Action Surge": 0}


async def test_levelling_up_and_back_heals_nobody(api, world, db):
    sheet, _ = await levelup._tam(api, world, db)
    await _hot(api, "priya", sheet, path="hp", op="set", value=5)
    seen = []
    for _ in range(3):
        sheet = await _read(api, "dana", sheet)
        up = await levelup._apply(
            api,
            "dana",
            world,
            sheet,
            hp={"method": "fixed"},
            choices={"asi_or_feat": {"mode": "asi", "plus": {"str": 2}}},
        )
        before = next(
            v for v in await _versions(api, up) if v["kind"] == "level_before"
        )
        back = await _put_back(api, "dana", up, before["id"])
        seen.append([s["resources"]["hp"]["current"] for s in (up, back)])
    assert seen[0][0] > 5
    assert seen == [[seen[0][0], 5]] * 3


async def test_hit_points_the_gm_locked_stay_where_they_are(api, world, db):
    """A lock is not got round by a version put back: from 1, down a level and
    up again would otherwise leave more than there was."""
    sheet, _ = await levelup._tam(api, world, db)
    up = await levelup._apply(
        api,
        "dana",
        world,
        sheet,
        hp={"method": "fixed"},
        choices={"asi_or_feat": {"mode": "asi", "plus": {"str": 2}}},
    )
    before = next(v for v in await _versions(api, up) if v["kind"] == "level_before")
    await _hot(api, "dana", up, path="hp", op="set", value=9)
    r = await _patch(api, "dana", up, locks={"hp": True})
    assert r.status_code == 200, r.text
    back = await _put_back(api, "priya", r.json(), before["id"])
    assert back["resources"]["hp"]["current"] == 9


async def test_put_back_does_not_show_what_was_hidden_since(api, world, db):
    sheet = await _tam(api, db, world)
    r = await _patch(api, "priya", sheet, visibility={"level": {"kind": "mine"}})
    first = (await _versions(api, sheet))[-1]
    out = await _put_back(api, "dana", r.json(), first["id"])
    assert out["version"] > r.json()["version"]
    assert "level" not in (await _read(api, "marcus", sheet))["data"]
    assert (await _read(api, "priya", sheet))["data"]["level"] == 3


async def test_put_back_does_not_show_what_was_hidden_then(api, world, db):
    await _system(db, world, "dnd5e")
    page = await _page(db, world, "Ossian Vale")
    sheet = await _sheet(api, "priya", page, data={"name": "Tam", "level": 3})
    r = await _patch(api, "priya", sheet, visibility={"level": {"kind": "mine"}})
    hidden = (await _versions(api, sheet))[0]
    # Past the ten minutes in which one person's saves are one version.
    r = await _patch(api, "dana", r.json(), visibility={"level": {"kind": "table"}})
    assert r.status_code == 200, r.text
    assert (await _read(api, "marcus", sheet))["data"]["level"] == 3
    await _put_back(api, "dana", r.json(), hidden["id"])
    assert "level" not in (await _read(api, "marcus", sheet))["data"]


async def test_a_character_put_back_is_never_for_gms_only(api, world, db):
    """Two audiences with nobody in both leave the sheet to its player (L5)."""
    sheet = await _tam(api, db, world)

    def chosen(who):
        person = {"user_id": str(world.users[who].id)}
        return {"level": {"kind": "chosen", "people": [person]}}

    r = await _patch(api, "dana", sheet, visibility=chosen("marcus"))
    assert r.status_code == 200, r.text
    marcus = (await _versions(api, sheet))[0]
    # Another person's save, so another version.
    r = await _patch(api, "priya", r.json(), data={"name": "Tam Ridley"})
    r = await _patch(api, "joss", r.json(), visibility=chosen("ines"))
    assert r.status_code == 200, r.text
    out = await _put_back(api, "dana", r.json(), marcus["id"])
    assert out["visibility"]["level"]["kind"] == "mine"
    for who, reads in (("priya", True), ("marcus", False), ("ines", False)):
        assert ("level" in (await _read(api, who, sheet))["data"]) is reads


# ── The more private of two audiences ────────────────────────────────────────


def _roster() -> tuple[Roster, list[uuid.UUID]]:
    ids = [uuid.uuid4() for _ in range(6)]
    people = {
        u: Person(user_id=u, name=str(i), pronouns=None, is_gm=i == 0)
        for i, u in enumerate(ids)
    }
    characters, memberships = {}, {}
    main, other = (PartyRef(uuid.uuid4(), n, n == "Main") for n in ("Main", "Other"))
    for i, player in enumerate(ids[1:5]):
        c = Character(uuid.uuid4(), player, f"c{i}", None, is_active=i != 3)
        characters[c.id] = c
        memberships[c.id] = frozenset({(main if i < 2 else other).id})
    roster = Roster(
        campaign_id=uuid.uuid4(),
        people=people,
        characters=characters,
        parties={p.id: p for p in (main, other)},
        memberships=memberships,
        placed=frozenset(memberships),
    )
    return roster, ids


BUILTIN = Path(sheet_keep.__file__).parents[1] / "sheets" / "builtin"


@pytest.mark.parametrize("kind", ["character", "creature"])
@pytest.mark.parametrize("system", ["dnd5e", "pf2e", "generic", "honeyheist"])
def test_every_field_is_as_private_as_the_more_private_of_the_two(system, kind):
    definition = json.loads((BUILTIN / system / f"{kind}.json").read_text())
    fields = fields_of(compile_definition(definition))
    roster, ids = _roster()
    rng = random.Random(f"{system} {kind}")
    columns = sheet_keep.audience_columns(definition, fields)
    groups = [gid for gid, _ in group_specs(definition)]
    outputs = [
        *fields,
        *(f"{path}.max" for path in fields),
        "conditions",
        *(f"{path}[0].{col}" for path, cols in columns.items() for col in cols),
    ]
    keys = ["*", *groups, *rng.sample(list(fields), min(8, len(fields)))]
    keys += [f"{path}[*].{col}" for path, cols in columns.items() for col in cols[:2]]
    audiences = [
        Audience("table"),
        *(Audience("party", party_id=p) for p in roster.parties),
        Audience("mine", user_id=ids[1]),
        Audience("chosen", user_ids=frozenset(ids[1:3])),
        Audience("chosen", user_ids=frozenset(ids[2:5])),
        Audience("chosen", character_ids=frozenset(list(roster.characters)[:2])),
        *([GM_ONLY] if kind == "creature" else []),
    ]

    def visibility(stored):
        return Visibility.for_definition(kind, definition, fields, stored)

    def some():
        return {
            key: audience_to_json(rng.choice(audiences))
            for key in rng.sample(keys, rng.randint(0, min(5, len(keys))))
        }

    @cache
    def reach(audience):
        return roster.members_of(audience)

    for _ in range(15):
        then, now = visibility(some()), visibility(some())
        out = visibility(sheet_keep.narrower_visibility(then, now, columns, roster))
        for key in outputs:
            a, b = (reach(v.audience(key)) for v in (then, now))
            got = reach(out.audience(key))
            assert got <= a & b, (key, then.stored, now.stored, out.stored)
            # Never more private than it has to be, except where a resource's
            # maximum hides its current value with it.
            if not key.endswith(".max") and f"{key}.max" not in outputs:
                assert got == a & b, (key, then.stored, now.stored, out.stored)


def test_nothing_changes_when_nothing_did():
    roster, ids = _roster()
    stored = {"*": audience_to_json(Audience("mine", user_id=ids[1]))}
    v = Visibility("character", {"level": {}}, [], stored)
    assert sheet_keep.narrower_visibility(v, v, {}, roster) == stored
    assert audience_from_json(stored["*"]).user_id == ids[1]


def test_a_party_joined_later_shows_nothing_the_other_audience_kept():
    """Inside it today is not enough: the party can change (D408)."""
    roster, ids = _roster()
    main = next(p.id for p in roster.parties.values() if p.is_main)
    party = Audience("party", party_id=main)
    named = Audience("chosen", user_ids=frozenset(ids[1:4]))
    played = Audience("chosen", character_ids=frozenset(list(roster.characters)[:2]))
    joined = list(roster.characters)[3]
    later = dataclasses.replace(
        roster,
        characters={
            **roster.characters,
            joined: dataclasses.replace(roster.characters[joined], is_active=True),
        },
        memberships={**roster.memberships, joined: frozenset({main})},
    )
    assert later.members_of(party) > roster.members_of(party)
    for other in (named, played):
        for a, b in ((party, other), (other, party)):
            got = sheet_keep.narrower(a, b, roster)
            assert roster.members_of(got) == roster.members_of(a, b)
            assert later.members_of(got) <= later.members_of(other)
    assert sheet_keep.narrower(party, Audience("table"), roster) == party


def test_each_side_is_read_under_its_own_rules():
    """Put back across an update of the rules: a group only the newer rules
    have still hides its fields, whatever the older rules call them."""
    roster, ids = _roster()
    mine = audience_to_json(Audience("mine", user_id=ids[1]))
    fields = {"level": {}, "deity": {}}
    said = {"faith": mine}
    now = Visibility("character", fields, [("faith", ["deity"])], said)
    for groups in ([], [("faith", ["level"])]):
        then = Visibility("character", fields, groups, said if groups else {})
        out = Visibility(
            "character",
            fields,
            groups,
            sheet_keep.narrower_visibility(then, now, {}, roster),
        )
        assert out.audience("deity").kind == "mine"
        assert out.audience("level").kind == then.audience("level").kind
