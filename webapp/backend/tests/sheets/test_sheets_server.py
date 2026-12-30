"""Sheets on the server (lane 11 PR 3, #737; contract §3.1, §3.7, §3.8).

The campaign is the discussions tests' Amberwake (see
:mod:`tests.discussions.world`): Dana and Joss are the GMs; Priya plays
Ossian Vale, whose page carries the sheet; Marcus plays Wren (another party
member); Ade plays no one (a member outside the party); Kit is not a member.

Two definitions: the built-in **generic** one (a campaign with no linked
system, owner answer L2), and a small inline **test** system's, which has
the pieces the generic one lacks — a computed field with an override, a
resource and a track (the hot half), an entries list, a reveal group and a
block view. PR 5a/5b's PF2e and 5e files are not needed here.
"""

from __future__ import annotations

import copy
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import delete, func, select, update

from app.models.content_pack import ContentPack
from app.models.game_system import GameSystem
from app.models.lore_entry import LoreEntry, LoreType
from app.models.reference_entry import ReferenceEntry
from app.models.sheet import CharacterSheet, CharacterSheetVersion, SheetDefinition
from app.services import sheet_definitions_service
from app.services.audience_service import (
    Audience,
    audience_from_json,
    audience_to_json,
)
from app.services.sheet_projection import for_viewer
from app.sheets.definition_model import digest
from app.sheets.validator import validate

TEST_CHARACTER = {
    "sheet": {
        "id": "testsys-character",
        "system": "testsys",
        "entity_kind": "character",
        "version": 1,
        "name": "Test character",
        "licence": {
            "id": "cc-by-4.0",
            "name": "CC BY 4.0",
            "url": "https://example.test/licence",
            "notice": "Test rules, CC BY 4.0.",
        },
    },
    "fields": {
        "name": {"type": "str", "label": "Name", "max_length": 200},
        "level": {"type": "int", "label": "Level", "min": 1, "max": 20, "default": 1},
        "dex": {"type": "modifier", "label": "Dex", "min": -5, "max": 7, "default": 0},
        "concept": {"type": "text", "label": "Concept"},
        "ac": {
            "type": "computed",
            "label": "AC",
            "expr": "10 + @dex",
            "overridable": True,
            "derivation": ["10", "Dex"],
        },
        "hp": {"type": "resource", "label": "HP", "max_expr": "8 + @level * 2"},
        "dying": {"type": "track", "label": "Dying", "size": 4},
        "inventory": {
            "type": "entries",
            "label": "Inventory",
            "kinds": ["item"],
            "row": {"qty": {"type": "int", "label": "Qty", "min": 0, "default": 1}},
        },
        # Ranks on a PF2e-style and a 5e-style scale: stored as an ordinal or
        # a name, as the evaluator's rank() reads either.
        "athletics.rank": {"type": "rank", "label": "Athletics", "scale": "pf2e"},
        "athletics.total": {
            "type": "computed",
            "label": "Athletics",
            "expr": "@dex + rank(@athletics.rank)",
        },
        "stealth.prof": {"type": "rank", "label": "Stealth", "scale": "dnd5e"},
        "stealth.total": {
            "type": "computed",
            "label": "Stealth",
            "expr": "@dex + rank(@stealth.prof)",
        },
        "notes": {"type": "richtext", "label": "Notes", "wiki_section": "Notes"},
    },
    "scales": {
        "pf2e": {
            "names": ["untrained", "trained", "expert", "master", "legendary"],
            "bonus": [0, 2, 4, 6, 8],
        },
        "dnd5e": {"names": ["none", "proficient", "expertise"], "bonus": [0, 2, 4]},
    },
    "reveal": [{"id": "identity", "label": "Level & XP", "fields": ["name", "level"]}],
    "views": {
        "sheet": [
            {
                "page": "Sheet",
                "id": "sheet",
                "groups": [{"title": "All", "blocks": [{"field": "name"}]}],
            }
        ],
        "block": [
            {
                "type": "heading",
                "fields": ["name", "level"],
                "label": "Level",
                "group": "identity",
            },
            {"type": "property", "field": "ac", "label": "AC"},
            {
                "type": "property",
                "field": "concept",
                "label": "Concept",
                "conditioned": True,
            },
        ],
    },
    "reminders": [{"title": "AC", "text": "10 + Dex"}],
}
TEST_CREATURE = copy.deepcopy(TEST_CHARACTER)
TEST_CREATURE["sheet"].update(
    id="testsys-creature", entity_kind="creature", name="Test creature"
)


def test_the_inline_definitions_are_valid():
    for document in (TEST_CHARACTER, TEST_CREATURE):
        report = validate(document)
        assert report.ok, report.to_dict()


# ── Helpers ──────────────────────────────────────────────────────────────────


async def _test_system(db, world) -> GameSystem:
    system = GameSystem(
        key=f"testsys-{uuid.uuid4().hex[:6]}",
        name="Test system",
        short_name="Test",
        is_builtin=False,
        is_active=True,
    )
    db.add(system)
    await db.flush()
    for document in (TEST_CHARACTER, TEST_CREATURE):
        db.add(
            SheetDefinition(
                system_id=system.id,
                entity_kind=document["sheet"]["entity_kind"],
                version=1,
                status="active",
                source="pack",
                key=document["sheet"]["id"],
                name=document["sheet"]["name"],
                licence=document["sheet"]["licence"],
                definition=document,
                digest=digest(document),
            )
        )
    world.campaign.game_system_id = system.id
    await db.flush()
    return system


async def _page(db, world, title: str, entry_type: LoreType, **kw) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=entry_type,
        title=title,
        body=kw.pop("body", ""),
        **kw,
    )
    db.add(entry)
    await db.flush()
    return entry


async def _ossian(db, world, **kw) -> LoreEntry:
    """Priya's character's page, linked to her character."""
    page = await _page(db, world, "Ossian Vale", LoreType.player_character, **kw)
    world.characters["Ossian Vale"].lore_entry_id = page.id
    await db.flush()
    return page


def _base(world) -> str:
    return f"/api/campaigns/{world.campaign.id}"


async def _make(api, who: str, page: LoreEntry, **body) -> dict:
    r = await api(who, "POST", f"{_base(api.world)}/lore/{page.id}/sheet", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def _patch(api, who: str, sheet: dict, **body):
    body.setdefault("expected_version", sheet["version"])
    return await api(
        who, "PATCH", f"{_base(api.world)}/sheets/{sheet['id']}", json=body
    )


async def _read(api, who: str, page: LoreEntry):
    return await api(who, "GET", f"{_base(api.world)}/lore/{page.id}/sheet")


# ── Making a sheet ───────────────────────────────────────────────────────────


async def test_the_player_makes_their_characters_sheet_on_the_generic_definition(
    api, world, db
):
    page = await _ossian(db, world)
    sheet = await _make(api, "priya", page)
    assert sheet["entity_kind"] == "character"
    assert sheet["system"]["key"] == "generic"  # no linked system (L2)
    assert sheet["data"]["name"] == "Ossian Vale"  # from the page's title
    assert sheet["version"] == 1
    assert sheet["access"]["role"] == "owner"
    assert sheet["access"]["can_edit"] and not sheet["access"]["can_lock"]
    versions = (
        await db.scalars(
            select(CharacterSheetVersion).where(
                CharacterSheetVersion.sheet_id == uuid.UUID(sheet["id"])
            )
        )
    ).all()
    assert [(v.number, v.kind) for v in versions] == [(1, "creation")]
    # The page now carries the projection and says it has a sheet.
    r = await api("priya", "GET", f"{_base(world)}/lore/{page.id}")
    entry = r.json()["entry"]
    assert entry["sheet"]["id"] == sheet["id"]
    assert entry["sheet"]["can_edit"] is True
    assert entry["sheet"]["system_short_name"] == "Generic"
    assert entry["sheet"]["system_key"] == "generic"
    assert entry["stats"]["kind"] == "sheet"
    assert entry["stats"]["block"][0] == {
        "type": "heading",
        "fields": ["name"],
        "text": "Ossian Vale",
    }


async def test_who_may_make_which_sheet(api, world, db):
    ossian = await _ossian(db, world)
    town = await _page(db, world, "Kettlebridge", LoreType.settlement)
    npc = await _page(db, world, "Odile Marsh", LoreType.npc)

    r = await api("marcus", "POST", f"{_base(world)}/lore/{ossian.id}/sheet", json={})
    assert r.status_code == 403
    r = await api("priya", "POST", f"{_base(world)}/lore/{npc.id}/sheet", json={})
    assert r.status_code == 403
    r = await api("dana", "POST", f"{_base(world)}/lore/{town.id}/sheet", json={})
    assert r.status_code == 422
    assert r.json() == {
        "detail": "A settlement has no sheet: a person or a creature does."
    }
    r = await api("dana", "POST", f"{_base(world)}/lore/{npc.id}/sheet", json={})
    assert r.status_code == 201
    assert r.json()["entity_kind"] == "creature"
    r = await api("dana", "POST", f"{_base(world)}/lore/{npc.id}/sheet", json={})
    assert r.status_code == 409
    assert r.json() == {"detail": "This page already has a sheet."}
    r = await _read(api, "dana", town)
    assert r.status_code == 404
    assert r.json() == {"detail": "This page has no sheet."}


# ── Visibility per role, and the projection per reader ───────────────────────


async def _visible_world(api, world, db):
    """Ossian's generic sheet with a concept only Priya and the GMs read."""
    page = await _ossian(db, world)
    sheet = await _make(api, "priya", page)
    r = await _patch(
        api,
        "priya",
        sheet,
        data={
            "concept": "A thief who owes the Survey Office",
            "attributes": [{"label": "Nerve", "value": "High"}],
        },
        visibility={"concept": {"kind": "mine"}},
    )
    assert r.status_code == 200, r.text
    return page, r.json()


@pytest.mark.parametrize("who", ["dana", "joss", "priya"])
async def test_gms_and_the_characters_player_read_the_whole_sheet(api, world, db, who):
    page, _sheet = await _visible_world(api, world, db)
    r = await _read(api, who, page)
    assert r.status_code == 200
    body = r.json()
    assert body["data"]["concept"] == "A thief who owes the Survey Office"
    assert body["visibility"]["concept"]["kind"] == "mine"
    assert body["locked_paths"] == []
    # Sent everything, so nothing is named as withheld.
    assert body["withheld"] == []
    entry = (await api(who, "GET", f"{_base(world)}/lore/{page.id}")).json()["entry"]
    texts = [line.get("text") for line in entry["stats"]["block"]]
    assert "A thief who owes the Survey Office" in texts
    assert "visibility" in entry["stats"]


async def test_another_party_member_reads_the_partys_fields_only(api, world, db):
    page, _sheet = await _visible_world(api, world, db)
    body = (await _read(api, "marcus", page)).json()
    assert body["data"]["name"] == "Ossian Vale"
    assert body["data"]["attributes"] == [{"label": "Nerve", "value": "High"}]
    assert "concept" not in body["data"]
    # The field left out is named, so "withheld" is not mistaken for "empty".
    assert "concept" in body["withheld"]
    assert "name" not in body["withheld"]
    assert body["visibility"] is None
    assert body["locked_paths"] is None and body["rolls_log"] is None
    assert body["access"] == {
        "role": "member",
        "can_edit": False,
        "can_edit_visibility": False,
        "can_lock": False,
        "can_level": False,
        "can_offer_level": False,
        "can_project": False,
        "can_reveal": False,
        "can_rest": False,
        "can_upgrade": False,
    }
    entry = (await api("marcus", "GET", f"{_base(world)}/lore/{page.id}")).json()[
        "entry"
    ]
    stats = entry["stats"]
    assert "visibility" not in stats
    assert all("owes the Survey Office" not in str(line) for line in stats["block"])
    assert "Survey Office" not in stats["summary"]
    assert entry["sheet"]["can_edit"] is False


async def test_a_member_outside_the_party_reads_none_of_a_characters_fields(
    api, world, db
):
    page, _sheet = await _visible_world(api, world, db)
    body = (await _read(api, "ade", page)).json()
    assert body["data"] == {}
    assert body["values"] == {}
    assert {"name", "concept"} <= set(body["withheld"])
    entry = (await api("ade", "GET", f"{_base(world)}/lore/{page.id}")).json()["entry"]
    assert entry["stats"] is None


async def test_no_one_outside_the_campaign_reads_it(api, world, db):
    page, sheet = await _visible_world(api, world, db)
    r = await _read(api, "kit", page)
    assert r.status_code == 403
    r = await api("kit", "GET", f"{_base(world)}/sheets/{sheet['id']}/export")
    assert r.status_code == 403


async def test_signed_out_is_401(api, world, db):
    from app.auth.dependencies import get_current_user
    from app.main import app

    page, _sheet = await _visible_world(api, world, db)
    app.dependency_overrides.pop(get_current_user, None)
    r = await api.client.get(f"{_base(world)}/lore/{page.id}/sheet")
    assert r.status_code == 401


async def test_a_sheet_on_a_page_the_reader_cant_see_is_not_there(api, world, db):
    npc = await _page(db, world, "The Tidewright", LoreType.npc, audience_kind="gm")
    sheet = await _make(api, "dana", npc)
    r = await _read(api, "marcus", npc)
    assert r.status_code == 404
    r = await api("marcus", "GET", f"{_base(world)}/sheets/{sheet['id']}/resources")
    assert r.status_code == 404


async def test_a_creatures_fields_are_the_gms_until_shown(api, world, db):
    npc = await _page(db, world, "Odile Marsh", LoreType.npc)
    sheet = await _make(api, "dana", npc, data={"concept": "Smuggler"})
    body = (await _read(api, "marcus", npc)).json()
    assert body["data"] == {}
    entry = (await api("marcus", "GET", f"{_base(world)}/lore/{npc.id}")).json()[
        "entry"
    ]
    assert entry["stats"] is None
    assert entry["sheet"]["entity_kind"] == "creature"

    r = await _patch(api, "dana", sheet, visibility={"name": {"kind": "party"}})
    assert r.status_code == 200, r.text
    body = (await _read(api, "marcus", npc)).json()
    assert body["data"] == {"name": "Odile Marsh"}
    stats = (await api("marcus", "GET", f"{_base(world)}/lore/{npc.id}")).json()[
        "entry"
    ]["stats"]
    assert [line["fields"] for line in stats["block"]] == [["name"]]
    # …and still nothing for a member outside the party.
    body = (await _read(api, "ade", npc)).json()
    assert body["data"] == {}


async def test_a_characters_field_cant_be_hidden_from_its_player(api, world, db):
    page = await _ossian(db, world)
    sheet = await _make(api, "priya", page)
    r = await _patch(api, "dana", sheet, visibility={"concept": {"kind": "gm"}})
    assert r.status_code == 422
    assert r.json()["errors"][0]["path"] == "visibility.concept"
    r = await _patch(api, "priya", sheet, visibility={"concept": {"kind": "gm"}})
    assert r.status_code == 422


async def test_the_projection_filter_itself(world):
    """``for_viewer`` on its own: a line shows only when every field in it
    does; the GMs and the character's own player read it whole."""
    stats = {
        "kind": "sheet",
        "entity_kind": "character",
        "summary": "Level 3 · AC 14",
        "block": [
            {
                "type": "heading",
                "fields": ["name", "level"],
                "text": "Ossian",
                "level": "Level 3",
            },
            {"type": "property", "fields": ["ac"], "label": "AC", "text": "14"},
        ],
        "values": {"level": 3, "ac": 14},
        "visibility": {
            "name": {"kind": "table"},
            "level": {"kind": "table"},
            "ac": {"kind": "gm"},
        },
    }
    from app.services.audience_service import Viewer

    player = Viewer(user_id=uuid.uuid4(), is_member=True)
    out = for_viewer(stats, player)
    assert [line["fields"] for line in out["block"]] == [["name", "level"]]
    assert out["values"] == {"level": 3}
    assert out["summary"] == "Level 3"
    assert "visibility" not in out
    assert for_viewer(stats, player, is_owner=True)["values"]["ac"] == 14
    gm = Viewer(user_id=uuid.uuid4(), is_member=True, is_gm=True)
    assert for_viewer(stats, gm) == stats
    assert for_viewer(stats, Viewer(user_id=uuid.uuid4())) is None
    assert for_viewer({"system": "pf2e", "values": {}}, gm) is None


def test_audiences_round_trip_through_json():
    party = uuid.uuid4()
    people = frozenset({uuid.uuid4(), uuid.uuid4()})
    for audience in (
        Audience("table"),
        Audience("party", party_id=party),
        Audience("party"),
        Audience("mine", user_id=uuid.uuid4()),
        Audience("chosen", user_ids=people, character_ids=frozenset({party})),
        Audience("gm"),
    ):
        assert audience_from_json(audience_to_json(audience)) == audience
    with pytest.raises(ValueError):
        audience_from_json({"kind": "everyone"})


# ── Autosave: 409, validation, locks ─────────────────────────────────────────


async def test_a_stale_save_is_a_409_with_the_sheet_as_it_is(api, world, db):
    page = await _ossian(db, world)
    sheet = await _make(api, "priya", page)
    r = await _patch(api, "priya", sheet, data={"concept": "First"})
    assert r.status_code == 200
    assert r.json()["version"] == 2
    r = await _patch(api, "dana", sheet, data={"concept": "Second"})  # version 1
    assert r.status_code == 409
    body = r.json()
    assert body["detail"].startswith("This sheet changed somewhere else")
    assert body["current"]["version"] == 2
    assert body["current"]["data"]["concept"] == "First"


async def test_values_that_dont_fit_are_a_422_naming_the_path(api, world, db):
    await _test_system(db, world)
    page = await _ossian(db, world)
    sheet = await _make(api, "priya", page)
    assert sheet["system"]["short_name"] == "Test"
    r = await _patch(
        api,
        "priya",
        sheet,
        data={"level": 99, "dex": "quick", "ac": 30, "nope": 1, "hp": 5},
    )
    assert r.status_code == 422
    errors = {e["path"]: e["message"] for e in r.json()["errors"]}
    assert errors == {
        "level": "is at most 20",
        "dex": "is a whole number",
        "ac": "is worked out from the rest of the sheet",
        "nope": "is not a field of this sheet",
        "hp": "is changed at the table (resources)",
    }
    r = await _patch(
        api,
        "priya",
        sheet,
        entries={
            "add": [{"field": "inventory", "name": "Rope", "fields": {"qty": -1}}]
        },
    )
    assert r.status_code == 422
    assert r.json()["errors"] == [
        {"path": "entries.add[0].fields.qty", "message": "is at least 0"}
    ]


async def test_a_gm_lock_refuses_the_player(api, world, db):
    await _test_system(db, world)
    page = await _ossian(db, world)
    sheet = await _make(api, "priya", page)
    r = await _patch(api, "priya", sheet, locks={"identity": True})
    assert r.status_code == 403
    r = await _patch(api, "dana", sheet, locks={"identity": True})
    assert r.status_code == 200
    sheet = r.json()
    assert sheet["locked_paths"] == ["identity"]
    r = await _patch(api, "priya", sheet, data={"level": 2})
    assert r.status_code == 403
    assert r.json() == {"detail": "Level & XP are locked by the GM."}
    r = await _patch(api, "priya", sheet, data={"dex": 3})
    assert r.status_code == 200
    r = await _patch(api, "dana", r.json(), data={"level": 2})
    assert r.status_code == 200
    assert r.json()["values"]["hp.max"] == 12


@pytest.mark.parametrize(
    ("path", "name", "total", "unknown", "top", "names"),
    [
        (
            "athletics.rank",
            "expert",
            7,
            "Expert",
            4,
            "untrained, trained, expert, master, legendary",
        ),
        (
            "stealth.prof",
            "proficient",
            5,
            "jack of all trades",
            2,
            "none, proficient, expertise",
        ),
    ],
)
async def test_a_rank_is_an_ordinal_or_a_name_on_its_scale(
    api, world, db, path, name, total, unknown, top, names
):
    await _test_system(db, world)
    page = await _ossian(db, world)
    sheet = await _make(api, "priya", page, data={"dex": 3})
    total_path = path.split(".")[0] + ".total"

    r = await _patch(api, "priya", sheet, data={path: name})
    assert r.status_code == 200, r.text
    sheet = r.json()
    assert sheet["data"][path] == name  # stored as given
    assert sheet["values"][total_path] == total

    r = await _patch(api, "priya", sheet, data={path: 1})
    assert r.status_code == 200, r.text
    sheet = r.json()
    assert sheet["data"][path] == 1
    assert sheet["values"][total_path] == 5

    message = f"is a rank: 0–{top} or one of {names}"
    for bad in (unknown, top + 1, -1, 1.5):
        r = await _patch(api, "priya", sheet, data={path: bad})
        assert r.status_code == 422, bad
        assert r.json()["errors"] == [{"path": path, "message": message}]


async def test_an_override_wins_over_the_worked_out_value(api, world, db):
    await _test_system(db, world)
    page = await _ossian(db, world)
    sheet = await _make(api, "priya", page, data={"dex": 3})
    assert sheet["values"]["ac"] == 13
    r = await _patch(
        api, "priya", sheet, overrides={"ac": {"value": 15, "reason": "Shield"}}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["values"]["ac"] == 15
    assert body["derivations"]["ac"]["override"] == {
        "value": 15,
        "reason": "Shield",
        "computed": 13,
    }


# ── The hot half ─────────────────────────────────────────────────────────────


async def test_hot_writes_make_no_version(api, world, db):
    await _test_system(db, world)
    page = await _ossian(db, world)
    sheet = await _make(api, "priya", page, data={"level": 3})
    assert sheet["values"]["hp.max"] == 14
    url = f"{_base(world)}/sheets/{sheet['id']}/resources"
    r = await api(
        "priya",
        "POST",
        url,
        json={
            "ops": [
                {"path": "hp", "op": "add", "value": -5},
                {"path": "hp", "op": "set", "part": "temp", "value": 3},
                {"path": "dying", "op": "add", "value": 9},
                {"path": "conditions.frightened", "op": "set", "value": {"value": 1}},
            ]
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["resources"] == {
        "hp": {"current": 9, "temp": 3},
        "dying": 4,
        "conditions": {"frightened": {"value": 1}},
    }
    assert body["resources_rev"] == 1
    # No version, no version number.
    after = (await _read(api, "priya", page)).json()
    assert after["version"] == 1
    count = await db.scalar(
        select(func.count())
        .select_from(CharacterSheetVersion)
        .where(CharacterSheetVersion.sheet_id == uuid.UUID(sheet["id"]))
    )
    assert count == 1
    # The table's poll.
    r = await api("marcus", "GET", url, params={"since_rev": 1})
    assert r.status_code == 304
    # Not by way of another campaign, and not for a sheet that isn't there.
    r = await api("marcus", "GET", url.replace(sheet["id"], str(uuid.uuid4())))
    assert r.status_code == 404
    r = await api("marcus", "GET", url, params={"since_rev": 0})
    assert r.status_code == 200
    assert r.json()["resources"]["hp"] == {"current": 9, "temp": 3}
    # Only the character's player and the GMs write it.
    r = await api("marcus", "POST", url, json={"ops": [{"path": "hp", "op": "reset"}]})
    assert r.status_code == 403
    r = await api("dana", "POST", url, json={"ops": [{"path": "hp", "op": "reset"}]})
    assert r.status_code == 200
    assert "hp" not in r.json()["resources"]
    r = await api(
        "dana", "POST", url, json={"ops": [{"path": "level", "op": "set", "value": 1}]}
    )
    assert r.status_code == 422


# ── Versions ─────────────────────────────────────────────────────────────────


async def _versions(api, who, sheet) -> list[dict]:
    r = await api(who, "GET", f"{_base(api.world)}/sheets/{sheet['id']}/versions")
    assert r.status_code == 200, r.text
    return r.json()


async def test_saves_coalesce_per_author_per_ten_minutes(api, world, db):
    page = await _ossian(db, world)
    sheet = await _make(api, "priya", page)
    sheet = (await _patch(api, "priya", sheet, data={"concept": "One"})).json()
    sheet = (await _patch(api, "priya", sheet, data={"concept": "Two"})).json()
    versions = await _versions(api, "priya", sheet)
    assert [(v["number"], v["kind"]) for v in versions] == [
        (2, "save"),
        (1, "creation"),
    ]
    assert sheet["version"] == 3  # every save bumps it, coalesced or not

    # Another author's save is its own; Priya's next one after it is too.
    sheet = (await _patch(api, "dana", sheet, data={"concept": "Three"})).json()
    sheet = (await _patch(api, "priya", sheet, data={"concept": "Four"})).json()
    versions = await _versions(api, "priya", sheet)
    assert [v["author"]["name"] for v in versions] == [
        "Priya",
        "Dana",
        "Priya",
        "Priya",
    ]

    # Ten minutes on, the same author starts a new one.
    await db.execute(
        update(CharacterSheetVersion)
        .where(CharacterSheetVersion.sheet_id == uuid.UUID(sheet["id"]))
        .values(created_at=CharacterSheetVersion.created_at - timedelta(minutes=11))
    )
    sheet = (await _patch(api, "priya", sheet, data={"concept": "Five"})).json()
    versions = await _versions(api, "priya", sheet)
    assert len(versions) == 5
    # Only editors list versions.
    r = await api("marcus", "GET", f"{_base(world)}/sheets/{sheet['id']}/versions")
    assert r.status_code == 403


async def test_put_back_restores_a_version_as_a_new_one(api, world, db):
    page = await _ossian(db, world)
    sheet = await _make(api, "priya", page, data={"concept": "Before"})
    sheet = (await _patch(api, "priya", sheet, data={"concept": "After"})).json()
    first = (await _versions(api, "priya", sheet))[-1]
    assert first["kind"] == "creation"
    url = f"{_base(world)}/sheets/{sheet['id']}/versions/{first['id']}/restore"
    r = await api("priya", "POST", url, json={"expected_version": 1})
    assert r.status_code == 409
    r = await api("priya", "POST", url, json={"expected_version": sheet["version"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["data"]["concept"] == "Before"
    assert body["version"] == sheet["version"] + 1
    top = (await _versions(api, "priya", body))[0]
    assert top["kind"] == "restore"
    assert top["summary"] == "Restored version 1"
    r = await api("marcus", "POST", url, json={"expected_version": body["version"]})
    assert r.status_code == 403


# ── Content rows, the picker, a pack taken down ──────────────────────────────


async def _pack(db, system: GameSystem) -> tuple[ContentPack, ReferenceEntry]:
    pack = ContentPack(
        scope="instance",
        system_id=system.id,
        key=f"test-gear-{uuid.uuid4().hex[:6]}",
        name="Test gear",
        format="questboard",
        status="active",
        licence={"id": "cc-by-4.0", "notice": "Gear, CC BY 4.0."},
    )
    db.add(pack)
    await db.flush()
    sword = ReferenceEntry(
        pack_id=pack.id,
        system_id=system.id,
        kind="item",
        slug="longsword",
        name="Longsword",
        summary="A sword.",
        fields={"category": "weapon", "bulk": 1},
    )
    spell = ReferenceEntry(
        pack_id=pack.id, system_id=system.id, kind="spell", slug="light", name="Light"
    )
    db.add_all([sword, spell])
    await db.flush()
    return pack, sword


async def test_rows_from_content_and_the_picker(api, world, db):
    system = await _test_system(db, world)
    pack, sword = await _pack(db, system)
    page = await _ossian(db, world)
    sheet = await _make(api, "priya", page)

    r = await api(
        "priya",
        "GET",
        f"{_base(world)}/sheets/{sheet['id']}/picker",
        params={"q": "long"},
    )
    assert r.status_code == 200, r.text
    picked = r.json()
    assert picked["accepts"] == ["item"]
    assert [x["name"] for x in picked["results"]] == ["Longsword"]
    assert picked["results"][0]["fields"] == {"category": "weapon", "bulk": 1}
    r = await api(
        "priya",
        "GET",
        f"{_base(world)}/sheets/{sheet['id']}/picker",
        params={"kind": "spell"},
    )
    assert r.status_code == 422

    r = await api(
        "priya",
        "POST",
        f"{_base(world)}/sheets/{sheet['id']}/entries",
        json={"ref": {"entry_id": str(sword.id)}, "fields": {"qty": 2}},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    row = body["entries"][0]
    assert row["field"] == "inventory"
    assert row["ref"]["slug"] == "longsword"
    assert row["snapshot"]["fields"] == {"category": "weapon", "bulk": 1}
    assert row["entry"]["fields"]["bulk"] == 1
    assert row["gone"] is None
    assert {"licence_id": "cc-by-4.0", "text": "Test rules, CC BY 4.0."} in body[
        "notices"
    ]
    assert body["version"] == 2

    # The pack is taken down: the row reads from what it kept (IS-411).
    pack.status = "disabled"
    await db.flush()
    body = (await _read(api, "priya", page)).json()
    row = body["entries"][0]
    assert row["gone"]["reason"] == "disabled"
    assert row["gone"]["pack_name"] == "Test gear"
    assert row["entry"]["name"] == "Longsword"
    assert row["entry"]["fields"]["bulk"] == 1


# ── Export ───────────────────────────────────────────────────────────────────


async def test_export_is_quest_board_json_for_the_reader(api, world, db):
    page, sheet = await _visible_world(api, world, db)
    url = f"{_base(world)}/sheets/{sheet['id']}/export"
    r = await api("priya", "GET", url)
    assert r.status_code == 200
    assert r.headers["content-disposition"] == (
        'attachment; filename="Ossian-Vale.wayside-sheet.json"'
    )
    body = r.json()
    assert set(body) == {
        "format",
        "format_version",
        "system",
        "entity_kind",
        "definition_version",
        "name",
        "data",
        "entries",
        "resources",
        "overrides",
        "rolls_log",
        "exported_at",
    }
    assert body["format"] == "questboard-sheet" and body["format_version"] == 1
    assert body["data"]["concept"].startswith("A thief")
    theirs = (await api("marcus", "GET", url)).json()
    assert "concept" not in theirs["data"] and "rolls_log" not in theirs


# ── Definitions ──────────────────────────────────────────────────────────────


async def test_the_builtin_definitions_heal_themselves(db):
    await sheet_definitions_service.ensure_builtin(db)
    assert await sheet_definitions_service.ensure_builtin(db) == 0
    row = await db.scalar(
        select(SheetDefinition).where(
            SheetDefinition.key == "generic-character",
            SheetDefinition.source == "builtin",
        )
    )
    assert row is not None
    good = row.digest
    row.digest = "stale"
    row.definition = {"sheet": {"id": "stale"}}
    await db.flush()
    assert await sheet_definitions_service.ensure_builtin(db) == 1
    await db.refresh(row)
    assert row.digest == good
    assert row.definition["sheet"]["id"] == "generic-character"


async def test_a_newer_active_version_wins(api, world, db):
    system = await _test_system(db, world)
    newer = copy.deepcopy(TEST_CHARACTER)
    newer["sheet"]["version"] = 2
    db.add(
        SheetDefinition(
            system_id=system.id,
            entity_kind="character",
            version=2,
            status="active",
            source="pack",
            key="testsys-character",
            name="Test character, second printing",
            definition=newer,
            digest=digest(newer),
        )
    )
    await db.flush()
    r = await api("marcus", "GET", f"{_base(world)}/sheet-definitions")
    assert r.status_code == 200
    body = r.json()
    assert body["character"]["version"] == 2
    assert body["creature"]["version"] == 1
    assert body["generic"] is False
    r = await api("marcus", "GET", f"/api/sheet-definitions/{body['character']['id']}")
    assert r.status_code == 200
    assert r.json()["definition"]["sheet"]["version"] == 2
    assert "immutable" in r.headers["cache-control"]
    r2 = await api(
        "marcus",
        "GET",
        f"/api/sheet-definitions/{body['character']['id']}",
        headers={"If-None-Match": r.headers["etag"]},
    )
    assert r2.status_code == 304


async def test_a_campaign_with_no_system_gets_the_generic_sheet(api, world):
    body = (await api("ade", "GET", f"{_base(world)}/sheet-definitions")).json()
    assert body["generic"] is True
    assert body["character"]["system"]["key"] == "generic"


async def test_the_page_prose_is_the_pages_section(api, world, db):
    await _test_system(db, world)
    page = await _ossian(
        db,
        world,
        body="Lead.\n\n## Notes\n\nOwes Hesper a favour.\n\n## Later\n\nMore.",
    )
    sheet = await _make(api, "priya", page)
    assert sheet["prose"] == {"Notes": "Owes Hesper a favour."}


async def test_a_sheet_is_gone_with_its_page(api, world, db):
    page = await _ossian(db, world)
    sheet = await _make(api, "priya", page)
    await db.execute(delete(LoreEntry).where(LoreEntry.id == page.id))
    found = await db.scalar(
        select(func.count())
        .select_from(CharacterSheet)
        .where(CharacterSheet.id == uuid.UUID(sheet["id"]))
    )
    assert found == 0
