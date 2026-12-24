"""Which audiences a conversion carries to the new sheet (#1704).

``carry`` alone, over the real built-in definitions: no database and no model.
The routes are in ``test_sheet_convert.py``.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.services.audience_service import Character, PartyRef, Person, Roster
from app.services.sheet_convert_audiences import carry
from app.services.sheet_service import Ctx

from app.sheets.evaluator import compile_definition
from app.sheets.validator import load_builtin

GM, PRIYA, MARCUS = (uuid.uuid4() for _ in range(3))
MINE = {"kind": "mine", "user_id": str(PRIYA)}
PARTY = {"kind": "party"}


def _ctx(system: str, visibility=None, data=None, kind="character") -> Ctx:
    party = PartyRef(uuid.uuid4(), "Main", True)
    ossian, wren = (
        Character(uuid.uuid4(), who, name, None, True)
        for who, name in ((PRIYA, "Ossian"), (MARCUS, "Wren"))
    )
    roster = Roster(
        campaign_id=uuid.uuid4(),
        people={
            GM: Person(GM, "Dana", None, True),
            PRIYA: Person(PRIYA, "Priya", None, False),
            MARCUS: Person(MARCUS, "Marcus", None, False),
        },
        characters={c.id: c for c in (ossian, wren)},
        parties={party.id: party},
        memberships={c.id: frozenset({party.id}) for c in (ossian, wren)},
        placed=frozenset({ossian.id, wren.id}),
    )
    sheet = SimpleNamespace(
        entity_kind=kind, field_visibility=visibility or {}, data=data or {}
    )
    return Ctx(
        sheet=sheet,
        entry=None,
        campaign=None,
        roster=roster,
        viewer=None,
        user=None,
        is_owner=False,
        access=None,
        ref=None,
        cd=compile_definition(load_builtin(f"{system}/{kind}")),
    )


def _kinds(found) -> dict[str, str]:
    return {k: v["kind"] for k, v in found.items()}


def test_what_the_definition_hides_counts_when_the_source_is_unknown():
    """Nobody chose an audience: Pathfinder keeps its private notes to the GM."""
    old = _ctx("pf2e", data={"notes.private": "The heir is an impostor"})
    found = carry(old, _ctx("dnd5e"), {}, {"backstory": [[]], "level": [["level"]]})
    assert _kinds(found) == {"backstory": "gm"}


def test_private_notes_nobody_wrote_hide_nothing():
    old = _ctx("pf2e", data={"notes.private": ""})
    assert carry(old, _ctx("dnd5e"), {}, {"backstory": [[]]}) == {}


def test_a_creature_is_the_gms_apart_from_what_was_opened():
    opened = {"name": PARTY}
    old, target = (_ctx(s, opened, kind="creature") for s in ("dnd5e", "pf2e"))
    assert carry(old, target, opened, {"name": [["name"]]}) == {}
    assert _kinds(carry(old, target, opened, {"name": [[]]})) == {"name": "gm"}


def test_a_field_opened_by_hand_stays_open_only_for_its_own_value():
    """The whole sheet is private and one field isn't; what comes from who
    knows where may be from the rest of it."""
    stored = {"*": MINE, "backstory": PARTY}
    old = _ctx("dnd5e", stored, {"backstory": "A clerk", "alignment": "Evil"})
    target = _ctx("pf2e")
    kept = {"*": MINE, "origin.age": PARTY}
    assert carry(old, target, kept, {"origin.age": [["backstory"]]}) == {}
    assert _kinds(carry(old, target, kept, {"origin.age": [[]]})) == {
        "origin.age": "mine"
    }


@pytest.mark.parametrize(
    "system, field, derived",
    [
        ("pf2e", "class_features", {"features_list", "actions_from.features"}),
        ("pf2e", "feats", {"actions_from.feats"}),
        ("pf2e", "inventory", {"strikes", "armor.worn", "actions_from.items"}),
        ("pf2e", "lores", {"lore_list"}),
        # Its attacks are made from its weapons, which are from the inventory.
        ("dnd5e", "inventory", {"weapons", "attacks", "armor_worn", "shields_held"}),
    ],
)
def test_lists_made_from_a_hidden_list_are_hidden_with_it(system, field, derived):
    other = "dnd5e" if system == "pf2e" else "pf2e"
    old = _ctx(other, {"feats": MINE})
    found = carry(old, _ctx(system), {}, {field: [["feats"]]})
    assert _kinds(found) == dict.fromkeys({field, *derived}, "mine")


def test_so_are_those_of_a_list_hidden_under_the_same_name():
    kept = {"inventory": MINE}
    found = carry(_ctx("dnd5e", kept), _ctx("pf2e"), kept, {})
    assert _kinds(found) == dict.fromkeys(
        ("strikes", "armor.worn", "actions_from.items"), "mine"
    )


def test_a_hidden_column_hides_the_list_made_from_it():
    kept = {"lores[*].name": MINE}
    found = carry(_ctx("pf2e", kept), _ctx("pf2e"), kept, {})
    assert _kinds(found) == {"lore_list": "mine"}
