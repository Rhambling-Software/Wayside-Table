"""Lane 11 PR 14, the seams (#737; contract §3.8 route #13 and the Members
response's ``sheet_id``).

- **Add to a sheet ▾** on a rules result (IS-433, WIKI-15): route #13 lists
  the sheets the reader may edit that have a list taking the record's kind;
  adding is route #6 with the list the menu named.
- **Members & characters** (CAMP-8): each character whose page has a
  finished sheet carries its ``sheet_id``.

Amberwake as in :mod:`tests.sheets.test_sheets_server`: Dana is a GM, Priya
plays Ossian Vale, Marcus plays Wren, Kit is not a member.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from app.models.lore_entry import LoreType
from tests.sheets.test_sheets_server import (
    _base,
    _make,
    _ossian,
    _pack,
    _page,
    _test_system,
)


async def _editable(api, who: str, **params):
    return await api(
        who, "GET", f"{_base(api.world)}/sheets/editable", params=params or None
    )


# ── Route #13 ────────────────────────────────────────────────────────────────


async def test_the_player_is_offered_their_own_character_only(api, world, db):
    await _test_system(db, world)
    ossian = await _ossian(db, world)
    odile = await _page(db, world, "Odile Marsh", LoreType.npc)
    mine = await _make(api, "priya", ossian)
    await _make(api, "dana", odile)

    r = await _editable(api, "priya", kind="item")
    assert r.status_code == 200, r.text
    assert r.json() == [
        {
            "sheet_id": mine["id"],
            "lore_entry_id": str(ossian.id),
            "title": "Ossian Vale",
            "entity_kind": "character",
            "mine": True,
            "fields": [{"path": "inventory", "label": "Inventory"}],
        }
    ]


async def test_a_gm_is_offered_every_sheet_characters_first(api, world, db):
    await _test_system(db, world)
    ossian = await _ossian(db, world)
    odile = await _page(db, world, "Odile Marsh", LoreType.npc)
    abel = await _page(db, world, "Abel the ferryman", LoreType.npc)
    await _make(api, "priya", ossian)
    await _make(api, "dana", odile)
    await _make(api, "dana", abel)

    r = await _editable(api, "dana", kind="item")
    assert r.status_code == 200, r.text
    assert [(s["title"], s["entity_kind"], s["mine"]) for s in r.json()] == [
        ("Ossian Vale", "character", False),
        ("Abel the ferryman", "creature", False),
        ("Odile Marsh", "creature", False),
    ]


async def test_a_member_with_nothing_to_edit_gets_no_menu(api, world, db):
    await _test_system(db, world)
    ossian = await _ossian(db, world)
    await _make(api, "priya", ossian)
    # Marcus plays Wren, whose page has no sheet; Ossian is not his.
    r = await _editable(api, "marcus", kind="item")
    assert r.status_code == 200
    assert r.json() == []


async def test_only_sheets_with_a_list_taking_the_kind(api, world, db):
    await _test_system(db, world)
    ossian = await _ossian(db, world)
    await _make(api, "priya", ossian)
    # The test definition's only list takes items.
    assert (await _editable(api, "priya", kind="spell")).json() == []
    # No kind: every list.
    everything = (await _editable(api, "priya")).json()
    assert [s["fields"] for s in everything] == [
        [{"path": "inventory", "label": "Inventory"}]
    ]


async def test_the_generic_sheet_has_no_list_to_add_to(api, world, db):
    # No linked system: the generic definition, whose inventory is typed rows.
    ossian = await _ossian(db, world)
    await _make(api, "priya", ossian)
    assert (await _editable(api, "priya", kind="item")).json() == []


async def test_a_trashed_page_and_an_outsider(api, world, db):
    await _test_system(db, world)
    odile = await _page(db, world, "Odile Marsh", LoreType.npc)
    await _make(api, "dana", odile)
    odile.deleted_at = datetime.now(timezone.utc)
    await db.flush()
    assert (await _editable(api, "dana", kind="item")).json() == []
    r = await _editable(api, "kit", kind="item")
    assert r.status_code == 403


async def test_the_menus_choice_adds_the_record_with_its_provenance(api, world, db):
    system = await _test_system(db, world)
    _pack_row, sword = await _pack(db, system)
    ossian = await _ossian(db, world)
    await _make(api, "priya", ossian)

    [choice] = (await _editable(api, "priya", kind="item")).json()
    r = await api(
        "priya",
        "POST",
        f"{_base(world)}/sheets/{choice['sheet_id']}/entries",
        json={"field": choice["fields"][0]["path"], "ref": {"entry_id": str(sword.id)}},
    )
    assert r.status_code == 201, r.text
    row = r.json()["entries"][0]
    assert row["field"] == "inventory"
    assert row["ref"]["slug"] == "longsword"
    assert row["ref"]["pack_name"] == "Test gear"


# ── Members & characters (CAMP-8) ────────────────────────────────────────────


async def test_members_name_each_characters_sheet(api, world, db):
    await _test_system(db, world)
    ossian = await _ossian(db, world)
    sheet = await _make(api, "priya", ossian)
    # Wren has a page but no sheet.
    wren = await _page(db, world, "Wren Halloway", LoreType.player_character)
    world.characters["Wren Halloway"].lore_entry_id = wren.id
    await db.flush()

    r = await api("marcus", "GET", f"{_base(world)}/members")
    assert r.status_code == 200, r.text
    by_name = {c["name"]: c for m in r.json() for c in m["characters"]}
    assert by_name["Ossian Vale"]["sheet_id"] == sheet["id"]
    assert by_name["Wren Halloway"]["sheet_id"] is None
    assert by_name["Bastian Crowe"]["sheet_id"] is None
    assert uuid.UUID(by_name["Ossian Vale"]["sheet_id"])
