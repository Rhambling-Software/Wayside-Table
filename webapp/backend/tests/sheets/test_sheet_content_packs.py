"""The mini character packs on a real sheet (lane 11 PR 6, #737).

The other half of ``tests/test_reference_fields.py``: there the pack's fields
are checked against the definitions' fixtures by the evaluator alone; here the
pack goes through the import service, the rows are added to a sheet through
PR 3's routes (``POST …/sheets/{id}/entries``), and the numbers the server
sends back are the fixtures' — Ossian's AC 23 and dagger Strike on the PF2e
sheet, Tam's AC 18 and longsword attack on the 5e one.

The campaign is the discussions tests' Amberwake (see
:mod:`tests.discussions.world`); Priya plays Ossian.
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select

from app.models.lore_entry import LoreEntry, LoreType
from app.models.reference_entry import ReferenceEntry
from app.reference import import_service
from app.reference.affirmation import AFFIRMATION_VERSION
from app.services import game_system_service
from tests.content_pack_support import mini_pack_bytes

FIXTURES = Path(__file__).resolve().parents[2] / "app" / "sheets" / "builtin"


async def _import(db, system_key: str) -> dict[str, str]:
    """Import the mini pack; ``"kind/slug" -> entry id``."""
    data, filename = mini_pack_bytes(system_key)
    pack, warnings, _mode = await import_service.import_pack(
        db,
        data=data,
        filename=filename,
        url=None,
        scope="instance",
        campaign_id=None,
        system_key=system_key,
        format_hint=None,
        default_visibility="members",
        user=None,
        affirmed=True,
        affirmation_version=AFFIRMATION_VERSION,
    )
    assert warnings == []
    rows = (
        await db.execute(
            select(ReferenceEntry.kind, ReferenceEntry.slug, ReferenceEntry.id).where(
                ReferenceEntry.pack_id == pack.id
            )
        )
    ).all()
    return {f"{kind}/{slug}": str(entry_id) for kind, slug, entry_id in rows}


async def _character_sheet(api, world, db, system_key: str, data: dict) -> dict:
    systems = await game_system_service.ensure_builtin_systems(db)
    world.campaign.game_system_id = systems[system_key].id
    page = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.player_character,
        title=data["name"],
        body="",
    )
    db.add(page)
    await db.flush()
    world.characters["Ossian Vale"].lore_entry_id = page.id
    await db.flush()
    r = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{page.id}/sheet",
        json={"data": data},
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _add(api, world, sheet: dict, field: str, entry_id: str, fields: dict):
    r = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/sheets/{sheet['id']}/entries",
        json={"field": field, "ref": {"entry_id": entry_id}, "fields": fields},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


async def test_ossians_armour_and_dagger_from_the_pf2e_pack(api, world, db):
    fixture = _fixture("pf2e/fixtures/ossian-vale-level-6.json")
    ids = await _import(db, "pf2e")
    sheet = await _character_sheet(api, world, db, "pf2e", fixture["data"])
    assert sheet["system"]["key"] == "pf2e"

    await _add(
        api,
        world,
        sheet,
        "inventory",
        ids["item/leather-armor"],
        {"qty": 1, "where": "worn", "invested": True},
    )
    await _add(
        api, world, sheet, "inventory", ids["item/rapier"], {"qty": 1, "where": "held"}
    )
    body = await _add(
        api, world, sheet, "inventory", ids["item/dagger"], {"qty": 1, "where": "held"}
    )

    values = body["values"]
    expect = fixture["expect"]["values"]
    assert values["ac"] == expect["ac"] == 23
    assert values["armor.category"] == "light"
    rapier, dagger = values["strikes"]
    # No runes on the pack's rapier (the fixture's are a row override):
    # Dex 4 + Trained 8 = 12, 1d6+4 with finesse Dex damage.
    assert (rapier["name"], rapier["attack"], rapier["damage"]) == (
        "Rapier",
        12,
        "1d6+4 P",
    )
    want = expect["strikes"][2]
    for key in ("attack", "map2", "map3", "damage", "traits", "kind"):
        assert dagger[key] == want[key], key
    # The rows carry their pack, and a snapshot of the numbers for the day the
    # pack is taken down (IS-411).
    row = next(r for r in body["entries"] if r["name"] == "Dagger")
    assert row["ref"]["licence_id"] == "orc"
    assert row["snapshot"]["fields"]["weapon"]["damage"] == {
        "dice": 1,
        "die": "d4",
        "type": "piercing",
    }
    assert any(n["licence_id"] == "orc" for n in body["notices"])


async def test_tams_armour_and_longsword_from_the_5e_pack(api, world, db):
    fixture = _fixture("dnd5e/fixtures/tam-ridley-level-3.json")
    ids = await _import(db, "dnd5e")
    # The fixture writes skill proficiency by its scale name; the server
    # stores a rank as its index on the scale.
    names = ["none", "proficient", "expertise"]
    data = {
        key: names.index(value) if key.endswith(".prof") else value
        for key, value in fixture["data"].items()
    }
    sheet = await _character_sheet(api, world, db, "dnd5e", data)
    assert sheet["system"]["key"] == "dnd5e"

    await _add(
        api, world, sheet, "class", ids["class/fighter"], {"subclass": "Champion"}
    )
    await _add(
        api, world, sheet, "inventory", ids["item/chain-mail"], {"equipped": True}
    )
    await _add(api, world, sheet, "inventory", ids["item/shield"], {"equipped": True})
    body = await _add(
        api, world, sheet, "inventory", ids["item/longsword"], {"equipped": True}
    )

    values = body["values"]
    expect = fixture["expect"]["values"]
    for path in ("ac", "ac.armor", "ac.dex", "ac.shield", "hit_die", "hp.max"):
        assert values[path] == expect[path], path
    assert values["attacks"][0] == expect["attacks"][0]
    assert values["carrying.weight"] == 55 + 6 + 3
