"""Pathbuilder import (#958, IS-429, D82): the reader, then the routes.

The fixtures are the owner's own invented character, a level 8 Skeleton
Investigator, "Skell Eton": ``tests/fixtures/pathbuilder/skell-eton.json`` is
Pathbuilder's build JSON, and ``skell-eton-sheet-fields.json`` the filled form
fields of Pathbuilder's fill of the official sheet (the PDF itself is Paizo's
and is not committed). The PDF reader is exercised end to end on a tiny
synthetic AcroForm built here with pypdf.

In the discussions tests' Amberwake (:mod:`tests.discussions.world`): Dana and
Joss are GMs; Priya plays Ossian Vale (whose page the sheet goes on); Marcus
plays another character; Kit is not a member.
"""

from __future__ import annotations

import copy
import io
import json
import uuid
from pathlib import Path

import pytest
from pypdf import PdfWriter
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    FloatObject,
    NameObject,
    TextStringObject,
)
from sqlalchemy import func, select

from app.models.campaign_character import CampaignCharacter
from app.models.content_pack import ContentPack
from app.models.lore_entry import LoreEntry, LoreType
from app.models.reference_entry import ReferenceEntry
from app.models.sheet import CharacterSheet, CharacterSheetVersion
from app.services import (
    campaign_character_service,
    game_system_service,
    sheet_definitions_service,
    sheet_import,
)
from app.services.sheet_service import fields_of
from app.sheets.evaluator import compile_definition, evaluate
from app.sheets.importers import ImportRefused, fit, pathbuilder

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "pathbuilder"
BUILD = json.loads((FIXTURES / "skell-eton.json").read_text(encoding="utf-8"))
PDF_FIELDS = json.loads(
    (FIXTURES / "skell-eton-sheet-fields.json").read_text(encoding="utf-8")
)
DEFINITION = json.loads(
    (
        Path(pathbuilder.__file__).resolve().parents[2]
        / "sheets"
        / "builtin"
        / "pf2e"
        / "character.json"
    ).read_text(encoding="utf-8")
)
SKILLS = [
    "acrobatics", "arcana", "athletics", "crafting", "deception", "diplomacy",
    "intimidation", "medicine", "nature", "occultism", "performance",
    "religion", "society", "stealth", "survival", "thievery",
]  # fmt: skip


def _build(**changes) -> dict:
    doc = copy.deepcopy(BUILD)
    doc["build"].update(changes)
    return doc


# ── The build JSON, read ─────────────────────────────────────────────────────


def test_the_build_maps_onto_the_sheet():
    r = pathbuilder.from_json(BUILD, code="484225")
    d = r.data
    assert d["name"] == "Skell Eton"
    assert (d["class"], d["ancestry"], d["heritage"], d["background"]) == (
        "Investigator", "Skeleton", "Sturdy Skeleton", "Reborn Soul",
    )  # fmt: skip
    assert d["level"] == 8
    assert d["size"] == "Medium"
    assert d["class.key_attribute"] == "int"
    assert d["speed.base"] == 25
    # Scores 10/12/16/18/14/16 are modifiers on the sheet.
    assert [d[f"abilities.{k}.mod"] for k in "str dex con int wis cha".split()] == [
        0, 1, 3, 4, 2, 3,
    ]  # fmt: skip
    # Pathbuilder's 0/2/4/6/8 are ranks 0 to 4.
    assert d["perception.rank"] == 3
    assert [d[f"saves.{k}.rank"] for k in ("fortitude", "reflex", "will")] == [1, 2, 2]
    assert d["class_dc.rank"] == 1
    assert d["proficiency.light.rank"] == 1 and d["proficiency.martial.rank"] == 2
    expected = {
        "acrobatics": 0, "arcana": 0, "athletics": 0, "crafting": 1, "deception": 3,
        "diplomacy": 3, "intimidation": 1, "medicine": 2, "nature": 1,
        "occultism": 0, "performance": 1, "religion": 1, "society": 1, "stealth": 2,
        "survival": 1, "thievery": 1,
    }  # fmt: skip
    assert {s: d[f"skills.{s}.rank"] for s in SKILLS} == expected
    assert d["wealth.gp"] == 15 and d["wealth.pp"] == 0
    # All four Lores, where the PDF has room for two.
    assert [row["name"] for row in d["lores"]] == [
        "Farming", "Blood Investigator", "Soil composition", "Forensics",
    ]  # fmt: skip
    assert all(row["rank"] == 3 for row in d["lores"])
    # "None selected" is not a language.
    assert "languages" not in d
    assert r.source_ref == {
        "kind": "pathbuilder",
        "id": "484225",
        "name": "Skell Eton",
        "format": "json",
    }


def test_bonus_hit_points_are_folded_so_the_total_is_pathbuilders():
    r = pathbuilder.from_json(BUILD)
    # 6 + 4 flat; 8 + 1 per level.
    assert (r.data["ancestry.hp"], r.data["class.hp"]) == (10, 9)
    assert any("Bonus hit points" in w for w in r.report.warnings)
    assert ("hp.max", 106) in [(c.path, c.theirs) for c in r.checks]


def test_the_sheet_works_out_what_pathbuilder_did():
    r = pathbuilder.from_json(BUILD)
    values = evaluate(
        compile_definition(DEFINITION),
        {"data": r.data, "entries": [], "resources": {}, "overrides": {}},
        {},
        {},
    )["values"]
    assert values["hp.max"] == 106
    assert values["perception.total"] == 16
    assert values["saves.fortitude.total"] == 13
    assert values["class_dc.total"] == 24
    assert values["skills.deception.total"] == 17
    # Without the armor's rules the sheet has no armor bonus: 21, not 23.
    assert values["ac"] == 21


def test_feats_items_and_weapons_become_rows_by_name():
    r = pathbuilder.from_json(BUILD)
    by_field: dict[str, list] = {}
    for e in r.entries:
        by_field.setdefault(e.field, []).append(e)
    feats = {e.name: e for e in by_field["feats"]}
    assert feats["Toughness"].fields == {"level": 7, "slot": "general"}
    assert feats["Diehard"].fields["slot"] == "bonus"
    # The heritage is the Heritage field, not a feat row.
    assert "Sturdy Skeleton" not in feats
    assert [e.name for e in by_field["feats"]].count("Additional Lore") == 4
    features = [e.name for e in by_field["class_features"]]
    assert "Pursue a Lead" in features and "Sturdy Skeleton" in features
    inventory = {e.name: e for e in by_field["inventory"]}
    assert len(inventory) == 15
    assert inventory["Dueling Pistol"].fields["where"] == "held"
    assert inventory["Armored Coat"].fields == {
        "qty": 1, "where": "worn", "invested": True,
    }  # fmt: skip
    assert inventory["Bullets (10 rounds)"].fields["qty"] == 40


def test_what_was_not_read_is_said():
    r = pathbuilder.from_json(BUILD)
    assert [(n["source"], n["value"]) for n in r.report.not_read] == [
        ("alignment", "N")
    ]


def test_runes_and_extra_casting_are_read():
    doc = _build(
        weapons=[
            {
                "name": "Longsword",
                "qty": 1,
                "pot": 2,
                "str": "Greater Striking",
                "runes": ["Flaming"],
                "die": "d8",
                "damageType": "S",
                "attack": 20,
            }
        ],
        armor=[
            {
                "name": "Chain Shirt",
                "qty": 1,
                "pot": 1,
                "res": "Resilient",
                "worn": True,
            }
        ],
        spellCasters=[
            {
                "name": "Wizard",
                "magicTradition": "arcane",
                "spellcastingType": "prepared",
                "ability": "int",
                "proficiency": 4,
                "spells": [
                    {"spellLevel": 0, "list": ["Daze"]},
                    {"spellLevel": 1, "list": ["Magic Missile"]},
                ],
            },
            {"name": "Second", "magicTradition": "divine"},
        ],
        focusPoints=1,
    )
    r = pathbuilder.from_json(doc)
    inv = {e.name: e for e in r.entries if e.field == "inventory"}
    assert inv["Longsword"].overrides == {"runes": {"potency": 2, "striking": 2}}
    assert "Flaming" in inv["Longsword"].fields["notes"]
    assert inv["Chain Shirt"].overrides == {"runes": {"potency": 1, "resilient": 1}}
    assert r.data["spellcasting.tradition"] == "arcane"
    assert r.data["spellcasting.rank"] == 2
    assert r.data["focus.max_points"] == 1
    assert [e.name for e in r.entries if e.field == "cantrips"] == ["Daze"]
    spell = next(e for e in r.entries if e.field == "spells")
    assert spell.fields == {"rank": 1}
    assert any(n["source"] == "spellCasters[1]" for n in r.report.not_read)


def test_fit_moves_what_the_sheet_refuses_to_not_read():
    doc = _build(abilities={**BUILD["build"]["abilities"], "str": 40})
    r = pathbuilder.from_json(doc)
    cd = compile_definition(DEFINITION)
    fit(r, fields_of(cd), cd.scales)
    assert "abilities.str.mod" not in r.data
    assert any(
        n["source"].startswith("abilities.str") and "Doesn't fit" in n["reason"]
        for n in r.report.not_read
    )


@pytest.mark.parametrize(
    ("doc", "message"),
    [
        ("not json {", "isn't JSON"),
        ([1, 2], "Pathbuilder 2e build"),
        ({"success": False}, "no such build"),
        ({"success": True, "build": "x"}, "should be an object"),
        ({"hello": "world"}, "has no name, class"),
        # Another tool's character: a 5e export has no proficiencies.
        (
            {"name": "A", "class": "Fighter", "level": 3, "abilities": {}, "race": "x"},
            "Pathbuilder 2e build",
        ),
        (_build(level=21), "level should be a whole number"),
        (_build(abilities={"str": 10}), "abilities should give"),
        (_build(feats="Toughness"), "feats should be a list"),
        (_build(feats=[["x", None, "Class Feat", 1]] * 601), "more than 600 rows"),
    ],
)
def test_a_document_that_is_not_a_build_is_refused(doc, message):
    with pytest.raises(ImportRefused) as caught:
        pathbuilder.from_json(doc)
    assert message in caught.value.detail


def test_a_huge_json_text_is_refused():
    with pytest.raises(ImportRefused) as caught:
        pathbuilder.parse_build(" " * (pathbuilder.MAX_JSON_BYTES + 1))
    assert caught.value.status == 413


def test_a_code_is_a_short_code():
    assert pathbuilder.clean_code(" 484225 ") == "484225"
    assert pathbuilder.clean_code("") is None
    with pytest.raises(ImportRefused):
        pathbuilder.clean_code("https://pathbuilder2e.com/json.php?id=1")


def test_the_map_names_only_paths_the_definition_has():
    cd = compile_definition(DEFINITION)
    fields = fields_of(cd)
    pb = DEFINITION["imports"]["pathbuilder"]
    paths: set[str] = set()
    for section in (pb["build"], pb["sheet"]):
        for key in ("text", "numbers", "scores", "ranks", "money", "modifiers"):
            paths |= set(section.get(key, {}).values())
        paths |= set(section.get("totals", {}).values())
    paths |= set(pb["build"]["spellcasting"].values())
    paths |= set(pb["build"]["lists"].values())
    paths |= {pb["build"]["hp"]["ancestry_path"], pb["build"]["hp"]["class_path"]}
    paths |= {pb["sheet"]["hp"]["ancestry_path"], pb["sheet"]["hp"]["class_path"]}
    paths.add(pb["sheet"]["key_attribute"]["path"])
    paths |= {"lores", "languages", "senses"}
    missing = sorted(p for p in paths if p not in fields)
    # ``hp.max`` is the resource's maximum: a check, not a field.
    assert missing == ["hp.max"]


# ── The sheet PDF, read ──────────────────────────────────────────────────────


def test_the_sheet_fields_map_onto_the_sheet():
    r = pathbuilder.from_sheet_pdf(PDF_FIELDS)
    d = r.data
    assert (d["name"], d["class"], d["ancestry"], d["level"]) == (
        "Skell Eton", "Investigator", "Skeleton", 8,
    )  # fmt: skip
    assert [d[f"abilities.{k}.mod"] for k in "str dex con int wis cha".split()] == [
        0, 1, 3, 4, 2, 3,
    ]  # fmt: skip
    assert d["perception.rank"] == 3
    assert d["saves.reflex.rank"] == 2 and d["saves.fortitude.rank"] == 1
    assert d["skills.deception.rank"] == 3 and d["skills.acrobatics.rank"] == 0
    assert d["skills.stealth.rank"] == 2
    assert d["class_dc.rank"] == 1  # from its proficiency bonus, no box ticked
    assert d["proficiency.martial.rank"] == 2
    assert d["speed.base"] == 25 and d["wealth.gp"] == 15
    assert d["class.key_attribute"] == "int"
    # The two Lore slots the sheet has.
    assert [row["name"] for row in d["lores"]] == ["Farming", "Blood Investigator"]
    assert d["senses"] == ["Low-Light Vision"]
    # Hit points are worked back from the maximum and the class's per level.
    assert (d["class.hp"], d["ancestry.hp"]) == (8, 18)
    paths = {c.path: c.theirs for c in r.checks}
    assert paths["ac"] == 23 and paths["hp.max"] == 106
    assert paths["skills.acrobatics.total"] == 9
    names = {e.name for e in r.entries}
    assert {"Corset Knife", "Dueling Pistol", "Armored Coat", "Toughness"} <= names
    assert any("two Lore" in w for w in r.report.warnings)
    # The actions' text is one line of the report, not twenty.
    assert len([n for n in r.report.not_read if "Actions" in n["reason"]]) == 1


def test_the_pdf_values_check_against_the_sheet():
    r = pathbuilder.from_sheet_pdf(PDF_FIELDS)
    cd = compile_definition(DEFINITION)
    fit(r, fields_of(cd), cd.scales)
    values = evaluate(
        cd, {"data": r.data, "entries": [], "resources": {}, "overrides": {}}, {}, {}
    )["values"]
    for path, theirs in [(c.path, c.theirs) for c in r.checks]:
        if path in ("ac", "skills.acrobatics.total"):
            continue  # armor and Untrained Improvisation: not in the rules here
        if path.startswith("skills.") and path.split(".")[1] in (
            "arcana", "athletics", "occultism", "acrobatics", "stealth", "thievery",
        ):  # fmt: skip
            continue  # Untrained Improvisation, and the coat's check penalty
        assert values.get(path) == theirs, path


def test_a_pdf_that_is_not_the_sheet_is_refused():
    with pytest.raises(ImportRefused) as caught:
        pathbuilder.from_sheet_pdf({"Name": "Bob", "Notes": "hello"})
    assert caught.value.detail == pathbuilder.NOT_THE_SHEET


def _pdf(values: dict[str, str], *, password: str | None = None) -> bytes:
    """A one-page PDF with a text form field for each of *values*."""
    writer = PdfWriter()
    page = writer.add_blank_page(612, 792)
    fields = ArrayObject()
    for i, (name, value) in enumerate(values.items()):
        widget = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Annot"),
                NameObject("/Subtype"): NameObject("/Widget"),
                NameObject("/FT"): NameObject("/Tx"),
                NameObject("/T"): TextStringObject(name),
                NameObject("/V"): TextStringObject(value),
                NameObject("/Rect"): ArrayObject(
                    [
                        FloatObject(10),
                        FloatObject(10 + i),
                        FloatObject(60),
                        FloatObject(20 + i),
                    ]
                ),
                NameObject("/P"): page.indirect_reference,
            }
        )
        fields.append(writer._add_object(widget))
    page[NameObject("/Annots")] = fields
    writer._root_object[NameObject("/AcroForm")] = DictionaryObject(
        {NameObject("/Fields"): fields}
    )
    if password:
        writer.encrypt(password)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _sheet_values() -> dict[str, str]:
    values = {
        "Character Name": "Tiny Tam",
        "Ancestry": "Gnome",
        "Class": "Wizard",
        "Background": "Scholar",
        "LEVEL": "3",
        "MAXIMUM HIT POINTS": "28",
        "PERCEPTION": "7",
        "SPEED": "25",
        "GOLD": "12",
    }
    for key, mod in zip(
        ("STRENGTH", "DEXTERITY", "CONSTITUTION", "INTELLIGENCE", "WISDOM", "CHARISMA"),
        (-1, 2, 1, 4, 1, 0),
        strict=True,
    ):
        values[f"{key} STAT"] = str(mod)
    values["MELEE STRIKE 1"] = "Dagger"
    values["LANGUAGES"] = "Common, Gnomish"
    return values


def test_the_pdf_reader_reads_only_the_form_fields():
    fields = pathbuilder.read_sheet_fields(_pdf(_sheet_values()))
    assert fields["Character Name"] == "Tiny Tam"
    assert fields["INTELLIGENCE STAT"] == "4"
    r = pathbuilder.from_sheet_pdf(fields)
    assert r.data["name"] == "Tiny Tam" and r.data["level"] == 3
    assert r.data["abilities.int.mod"] == 4
    assert r.data["languages"] == ["Common", "Gnomish"]
    # Wizard: 6 per level, + Con 1 = 7 x 3 = 21; the rest is 28 - 21.
    assert (r.data["class.hp"], r.data["ancestry.hp"]) == (6, 7)
    assert [e.name for e in r.entries] == ["Dagger"]


def test_the_pdf_reader_refuses_what_it_cannot_trust():
    with pytest.raises(ImportRefused, match="isn't a PDF"):
        pathbuilder.read_sheet_fields(b"hello there")
    with pytest.raises(ImportRefused, match="encrypted"):
        pathbuilder.read_sheet_fields(_pdf(_sheet_values(), password="secret"))
    with pytest.raises(ImportRefused, match="could not be read"):
        pathbuilder.read_sheet_fields(b"%PDF-1.7\nnot really a pdf at all\n")
    with pytest.raises(ImportRefused) as caught:
        pathbuilder.read_sheet_fields(b"%PDF-" + b"0" * (pathbuilder.MAX_PDF_BYTES + 1))
    assert caught.value.status == 413


def test_a_pdf_with_no_form_is_not_the_sheet():
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    out = io.BytesIO()
    writer.write(out)
    fields = pathbuilder.read_sheet_fields(out.getvalue())
    assert fields == {}
    with pytest.raises(ImportRefused, match="filled-in Pathfinder"):
        pathbuilder.from_sheet_pdf(fields)


# ── The routes ───────────────────────────────────────────────────────────────


async def _world(db, world, *, system="pf2e"):
    systems = await game_system_service.ensure_builtin_systems(db)
    await sheet_definitions_service.ensure_builtin(db)
    world.campaign.game_system_id = systems[system].id
    page = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.player_character,
        title="Skell Eton",
        body="",
    )
    db.add(page)
    await db.flush()
    world.characters["Ossian Vale"].lore_entry_id = page.id
    pack = ContentPack(
        scope="instance",
        system_id=systems[system].id,
        key="pb-test-rules",
        name="Test rules",
        format="questboard",
        status="active",
        licence={"id": "orc", "notice": "Test."},
    )
    db.add(pack)
    await db.flush()
    for kind, name in [
        ("feat", "Toughness"),
        ("feat", "Diehard"),
        ("feat", "Pursue a Lead"),
        ("item", "Corset Knife"),
        ("item", "Bow Staff"),
    ]:
        db.add(
            ReferenceEntry(
                pack_id=pack.id,
                system_id=systems[system].id,
                kind=kind,
                slug=name.lower().replace(" ", "-"),
                name=name,
                fields={},
            )
        )
    await db.flush()
    return page


def _url(world, page, tail="") -> str:
    return (
        f"/api/campaigns/{world.campaign.id}/lore/{page.id}/sheet/import/pathbuilder"
        + tail
    )


async def _post(api, who, page, doc=None, tail="", **kw):
    body = {"json": BUILD if doc is None else doc, **kw}
    return await api(who, "POST", _url(api.world, page, tail), json=body)


async def _sheet_row(db, page):
    return await db.scalar(
        select(CharacterSheet).where(CharacterSheet.lore_entry_id == page.id)
    )


async def test_a_preview_changes_nothing(api, world, db):
    page = await _world(db, world)
    r = await _post(api, "priya", page, code="484225")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["mode"] == "create" and out["committed"] is False
    assert out["sheet_id"] is None
    assert await _sheet_row(db, page) is None
    assert out["data"]["name"] == "Skell Eton" and out["data"]["level"] == 8
    report = out["report"]
    assert {e["name"] for e in report["entries"] if e["status"] == "matched"} >= {
        "Toughness", "Diehard", "Corset Knife", "Pursue a Lead",
    }  # fmt: skip
    text = {e["name"] for e in report["entries"] if e["status"] == "text"}
    assert "Dueling Pistol" in text and "Armored Coat" in text
    # The variant "Bow Staff - Melee" matches the base item.
    assert any(
        e["name"] == "Bow Staff - Melee" and e["status"] == "matched"
        for e in report["entries"]
    )
    assert report["counts"]["read"] == len(out["data"])
    assert [n["source"] for n in report["not_read"]] == ["alignment"]
    checks = {c["path"]: c for c in report["checks"]}
    assert checks["hp.max"]["ok"] and checks["hp.max"]["ours"] == 106
    assert checks["ac"]["theirs"] == 23 and not checks["ac"]["ok"]
    assert any("differ" in w for w in report["warnings"])
    assert {r_["path"] for r_ in report["read"]} == set(out["data"])
    assert all(r_["label"] for r_ in report["read"])


async def test_confirming_makes_the_sheet_with_its_provenance(api, world, db):
    page = await _world(db, world)
    r = await _post(api, "priya", page, tail="?commit=1", code="484225")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["committed"] is True and out["mode"] == "create"
    sheet = await _sheet_row(db, page)
    assert sheet is not None and str(sheet.id) == out["sheet_id"]
    assert sheet.data["name"] == "Skell Eton" and sheet.data["level"] == 8
    assert sheet.source_ref["kind"] == "pathbuilder"
    assert sheet.source_ref["id"] == "484225"
    assert sheet.source_ref["name"] == "Skell Eton"
    assert out["sheet"]["values"]["hp.max"] == 106
    by_name = {e["name"]: e for e in sheet.entries}
    assert by_name["Toughness"]["ref"]["name"] == "Toughness"
    assert by_name["Toughness"]["fields"] == {"level": 7, "slot": "general"}
    assert by_name["Toughness"]["source"] == "pathbuilder"
    assert by_name["Dueling Pistol"]["ref"] is None
    assert len(sheet.entries) == out["report"]["counts"]["entries"]
    versions = (
        await db.scalars(
            select(CharacterSheetVersion).where(
                CharacterSheetVersion.sheet_id == sheet.id
            )
        )
    ).all()
    assert [v.kind for v in versions] == ["import"]


async def test_importing_again_updates_the_same_sheet(api, world, db):
    page = await _world(db, world)
    first = (await _post(api, "priya", page, tail="?commit=1", code="484225")).json()
    sheet_id = first["sheet_id"]
    # A row somebody added by hand since.
    added = await api(
        "priya",
        "PATCH",
        f"/api/campaigns/{world.campaign.id}/sheets/{sheet_id}",
        json={
            "expected_version": first["version"],
            "entries": {
                "add": [{"field": "inventory", "name": "A lucky coin", "kind": "item"}]
            },
        },
    )
    assert added.status_code == 200, added.text
    version = added.json()["version"]
    doc = _build(level=9)
    # The version being replaced must be named, and must be current.
    r = await _post(api, "priya", page, doc, tail="?commit=1", code="484225")
    assert r.status_code == 422
    r = await _post(
        api, "priya", page, doc, tail=f"?commit=1&expected_version={version - 1}"
    )
    assert r.status_code == 409 and r.json()["current"]["version"] == version
    preview = (await _post(api, "priya", page, doc, code="484225")).json()
    assert preview["mode"] == "update" and preview["sheet_id"] == sheet_id
    assert preview["version"] == version
    assert {
        "path": "level", "label": "Level", "from": 8, "to": 9,
    } in preview["changes"]  # fmt: skip
    r = await _post(
        api,
        "priya",
        page,
        doc,
        tail=f"?commit=1&expected_version={version}",
        code="484225",
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["mode"] == "update" and out["sheet_id"] == sheet_id
    rows = (await db.scalars(select(CharacterSheet))).all()
    assert len([s for s in rows if s.lore_entry_id == page.id]) == 1
    sheet = await _sheet_row(db, page)
    await db.refresh(sheet)
    assert sheet.data["level"] == 9
    names = [e["name"] for e in sheet.entries]
    # No duplicates of the imported rows; the hand-made row stays.
    assert names.count("Toughness") == 1
    assert names.count("A lucky coin") == 1
    assert len(names) == first["report"]["counts"]["entries"] + 1
    kinds = (
        await db.scalars(
            select(CharacterSheetVersion.kind).where(
                CharacterSheetVersion.sheet_id == sheet.id
            )
        )
    ).all()
    assert "import" in kinds


async def test_another_builds_sheet_is_replaced_only_when_confirmed(api, world, db):
    page = await _world(db, world)
    made = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{page.id}/sheet",
        json={"data": {"name": "Handmade", "level": 2}},
    )
    assert made.status_code == 201, made.text
    version = made.json()["version"]
    preview = (await _post(api, "priya", page)).json()
    assert preview["mode"] == "replace" and preview["needs_confirmation"] is True
    tail = f"?commit=1&expected_version={version}"
    r = await _post(api, "priya", page, tail=tail)
    assert r.status_code == 409 and "Confirm" in r.json()["detail"]
    r = await _post(api, "priya", page, tail=tail + "&replace=1")
    assert r.status_code == 200, r.text
    assert r.json()["sheet_id"] == made.json()["id"]
    sheet = await _sheet_row(db, page)
    await db.refresh(sheet)
    assert sheet.data["name"] == "Skell Eton" and sheet.data["level"] == 8
    # The earlier sheet is still in its history.
    old = (
        await db.scalars(
            select(CharacterSheetVersion).where(
                CharacterSheetVersion.sheet_id == sheet.id,
                CharacterSheetVersion.kind == "creation",
            )
        )
    ).one()
    assert old.data["name"] == "Handmade"


async def test_a_player_cannot_import_onto_anothers_character(api, world, db):
    page = await _world(db, world)
    for who in ("marcus", "ade"):
        r = await _post(api, who, page)
        assert r.status_code == 403, (who, r.text)
        r = await _post(api, who, page, tail="?commit=1")
        assert r.status_code == 403
    assert await _sheet_row(db, page) is None
    r = await _post(api, "kit", page)
    assert r.status_code in (403, 404)
    # A GM may.
    r = await _post(api, "dana", page, tail="?commit=1")
    assert r.status_code == 200, r.text
    assert (await _sheet_row(db, page)) is not None


async def test_the_gms_locks_hold_on_values(api, world, db):
    page = await _world(db, world)
    first = (await _post(api, "dana", page, tail="?commit=1")).json()
    locked = await api(
        "dana",
        "PATCH",
        f"/api/campaigns/{world.campaign.id}/sheets/{first['sheet_id']}",
        json={"expected_version": first["version"], "locks": {"level": True}},
    )
    assert locked.status_code == 200, locked.text
    doc = _build(level=12)
    r = await _post(
        api,
        "priya",
        page,
        doc,
        tail=f"?commit=1&expected_version={locked.json()['version']}",
    )
    assert r.status_code == 200, r.text
    assert r.json()["sheet"]["data"]["level"] == 8
    assert any(
        n["source"] == "level" and "locked" in n["reason"]
        for n in r.json()["report"]["not_read"]
    )


async def test_only_a_pf2e_campaign_takes_a_pathbuilder_build(api, world, db):
    page = await _world(db, world, system="dnd5e")
    r = await _post(api, "priya", page)
    assert r.status_code == 422
    assert "Pathfinder 2e" in r.json()["detail"] and "5e" in r.json()["detail"]
    assert await _sheet_row(db, page) is None


async def test_only_a_player_characters_page_takes_one(api, world, db):
    await _world(db, world)
    npc = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.npc,
        title="Some cook",
        body="",
    )
    db.add(npc)
    await db.flush()
    r = await _post(api, "dana", npc)
    assert r.status_code == 422 and "player character" in r.json()["detail"]


@pytest.mark.parametrize(
    ("doc", "status", "message"),
    [
        ({"hello": "world"}, 422, "isn't a Pathbuilder 2e build"),
        ("{ nope", 422, "isn't JSON"),
        ({"success": False}, 422, "no such build"),
        (
            {"name": "Z", "class": "Fighter", "level": 1, "abilities": {}},
            422,
            "Pathbuilder 2e build",
        ),
    ],
)
async def test_a_bad_build_is_a_clear_422(api, world, db, doc, status, message):
    page = await _world(db, world)
    r = await _post(api, "priya", page, doc)
    assert r.status_code == status, r.text
    assert message in r.json()["detail"]


async def test_the_json_body_has_limits_and_a_shape(api, world, db):
    page = await _world(db, world)
    url = _url(world, page)
    r = await api("priya", "POST", url, content=b"not json at all")
    assert r.status_code == 422 and r.json()["detail"] == "That isn't JSON."
    r = await api("priya", "POST", url, json={"code": "1"})
    assert r.status_code == 422 and r.json()["errors"][0]["path"] == "json"
    r = await api(
        "priya", "POST", url, json={"json": BUILD, "code": "http://elsewhere/x"}
    )
    assert r.status_code == 422
    big = json.dumps({"json": "x" * (pathbuilder.MAX_JSON_BYTES + 10_000)})
    r = await api(
        "priya", "POST", url, content=big, headers={"content-type": "application/json"}
    )
    assert r.status_code == 413
    # The build as text is read as well as the object.
    r = await _post(api, "priya", page, json.dumps(BUILD))
    assert r.status_code == 200 and r.json()["data"]["name"] == "Skell Eton"
    # No fetch of Pathbuilder: the importer takes what the browser posted.
    assert "pathbuilder2e.com" not in json.dumps(r.json())


async def test_the_pdf_route_previews_and_confirms(api, world, db):
    page = await _world(db, world)
    url = _url(world, page, "/pdf")
    files = {"file": ("sheet.pdf", _pdf(_sheet_values()), "application/pdf")}
    r = await api("priya", "POST", url, files=files)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["format"] == "sheet" and out["committed"] is False
    assert out["data"]["name"] == "Tiny Tam"
    assert await _sheet_row(db, page) is None
    r = await api("priya", "POST", url + "?commit=1", files=files)
    assert r.status_code == 200, r.text
    sheet = await _sheet_row(db, page)
    assert sheet.data["abilities.int.mod"] == 4
    assert (
        sheet.source_ref["format"] == "sheet" and sheet.source_ref["name"] == "Tiny Tam"
    )
    # The same character from the JSON export is the same sheet's update.
    again = _build()
    again["build"]["name"] = "Tiny Tam"
    r = await _post(api, "priya", page, again)
    assert r.json()["mode"] == "update"


async def test_the_pdf_route_refuses_what_is_not_the_sheet(api, world, db):
    page = await _world(db, world)
    url = _url(world, page, "/pdf")

    async def send(data: bytes):
        return await api(
            "priya", "POST", url, files={"file": ("x.pdf", data, "application/pdf")}
        )

    r = await send(b"just text")
    assert r.status_code == 422 and "isn't a PDF" in r.json()["detail"]
    r = await send(_pdf(_sheet_values(), password="secret"))
    assert r.status_code == 422 and "encrypted" in r.json()["detail"]
    r = await send(_pdf({"Name": "Bob", "Notes": "hi"}))
    assert r.status_code == 422
    assert (
        r.json()["detail"] == "This PDF isn't a filled-in Pathfinder character sheet."
    )
    r = await send(b"%PDF-" + b"0" * (pathbuilder.MAX_PDF_BYTES + 1))
    assert r.status_code == 413
    assert await _sheet_row(db, page) is None
    r = await api(
        "marcus",
        "POST",
        url,
        files={"file": ("x.pdf", _pdf(_sheet_values()), "application/pdf")},
    )
    assert r.status_code == 403


async def _locked_inventory(api, world, db, page):
    first = (await _post(api, "dana", page, tail="?commit=1")).json()
    locked = await api(
        "dana",
        "PATCH",
        f"/api/campaigns/{world.campaign.id}/sheets/{first['sheet_id']}",
        json={"expected_version": first["version"], "locks": {"inventory": True}},
    )
    assert locked.status_code == 200, locked.text
    return locked.json()


def _gear(sheet) -> list[str]:
    return sorted(e["name"] for e in sheet.entries if e["field"] == "inventory")


def _without_gear(**changes) -> dict:
    return _build(equipment=[["Rope", 1, "Invested"]], weapons=[], armor=[], **changes)


async def test_a_player_cannot_wipe_a_list_the_gm_locked(api, world, db):
    page = await _world(db, world)
    locked = await _locked_inventory(api, world, db, page)
    sheet = await _sheet_row(db, page)
    await db.refresh(sheet)
    before = _gear(sheet)
    assert "Dueling Pistol" in before
    r = await _post(
        api,
        "priya",
        page,
        _without_gear(),
        tail=f"?commit=1&expected_version={locked['version']}",
        code="484225",
    )
    assert r.status_code == 200, r.text
    await db.refresh(sheet)
    # The locked list's rows are neither wiped nor added to.
    assert _gear(sheet) == before
    reasons = [n["reason"] for n in r.json()["report"]["not_read"]]
    assert any("locked" in why for why in reasons)
    # The rest of the import went through.
    assert sheet.data["level"] == 8


async def test_a_lock_the_definition_declares_holds_too(api, world, db, monkeypatch):
    page = await _world(db, world)
    first = (await _post(api, "dana", page, tail="?commit=1")).json()
    sheet = await _sheet_row(db, page)
    await db.refresh(sheet)
    before = _gear(sheet)
    ref = await sheet_definitions_service.get_ref(db, sheet.definition_id)
    cd = await sheet_definitions_service.compiled(db, ref)
    monkeypatch.setitem(fields_of(cd)["inventory"], "locked", True)
    monkeypatch.setitem(fields_of(cd)["level"], "locked", True)
    r = await _post(
        api,
        "priya",
        page,
        _without_gear(level=12),
        tail=f"?commit=1&expected_version={first['version']}",
    )
    assert r.status_code == 200, r.text
    await db.refresh(sheet)
    assert sheet.data["level"] == 8
    assert _gear(sheet) == before
    assert "level" in {n["source"] for n in r.json()["report"]["not_read"]}


async def test_a_gm_can_import_over_a_locked_list(api, world, db):
    page = await _world(db, world)
    locked = await _locked_inventory(api, world, db, page)
    r = await _post(
        api,
        "dana",
        page,
        _without_gear(),
        tail=f"?commit=1&expected_version={locked['version']}",
        code="484225",
    )
    assert r.status_code == 200, r.text
    sheet = await _sheet_row(db, page)
    await db.refresh(sheet)
    assert _gear(sheet) == ["Rope"]


async def test_a_full_gate_says_try_again(api, world, db, monkeypatch):
    page = await _world(db, world)
    monkeypatch.setattr(sheet_import, "MAX_READS", 0)
    r = await _post(api, "priya", page)
    assert r.status_code == 503 and "busy" in r.json()["detail"]
    r = await api(
        "priya",
        "POST",
        _url(world, page, "/pdf"),
        files={"file": ("x.pdf", _pdf(_sheet_values()), "application/pdf")},
    )
    assert r.status_code == 503
    assert sheet_import._reads == 0
    assert await _sheet_row(db, page) is None


async def test_a_read_that_runs_long_keeps_its_place_until_it_ends(
    api, world, db, monkeypatch
):
    import threading
    import time

    page = await _world(db, world)
    release = threading.Event()
    real = pathbuilder.from_json

    def slow(*args, **kwargs):
        release.wait(5)
        return real(*args, **kwargs)

    monkeypatch.setattr(pathbuilder, "from_json", slow)
    monkeypatch.setattr(sheet_import, "READ_TIMEOUT", 0.05)
    r = await _post(api, "priya", page)
    assert r.status_code == 422 and "too long" in r.json()["detail"]
    # The request is over; the thread is not, and still counts.
    assert sheet_import._reads == 1
    release.set()
    for _ in range(100):
        if sheet_import._reads == 0:
            break
        time.sleep(0.02)
    assert sheet_import._reads == 0


async def test_the_pdf_size_is_judged_before_the_file_is_held(api, world, db):
    page = await _world(db, world)
    url = _url(world, page, "/pdf")
    big = b"%PDF-" + b"0" * (pathbuilder.MAX_PDF_BYTES + 1)
    r = await api(
        "priya", "POST", url, files={"file": ("x.pdf", big, "application/pdf")}
    )
    assert r.status_code == 413 and "10 MB" in r.json()["detail"]
    # Far over: refused on its Content-Length, with no body read at all.
    huge = b"0" * (pathbuilder.MAX_PDF_BYTES * 2)
    r = await api(
        "priya", "POST", url, files={"file": ("x.pdf", huge, "application/pdf")}
    )
    assert r.status_code == 413
    # Not a .pdf by name, or not multipart: a plain 422.
    r = await api("priya", "POST", url, files={"file": ("x.txt", b"hi", "text/plain")})
    assert r.status_code == 422
    r = await api("priya", "POST", url, json={"file": "x"})
    assert r.status_code == 422


async def test_a_value_that_reads_the_same_is_not_listed_as_a_change(api, world, db):
    """Re-importing the same build lists nothing that a person would see as
    unchanged ("Rogue → Rogue"), while a real change still shows."""
    page = await _world(db, world)
    first = (await _post(api, "priya", page, tail="?commit=1", code="484225")).json()
    assert first["committed"]
    same = (await _post(api, "priya", page, code="484225")).json()
    assert same["mode"] == "update"
    assert [c for c in same["changes"] if str(c["from"]) == str(c["to"])] == []
    moved = (await _post(api, "priya", page, _build(level=9), code="484225")).json()
    assert {"path": "level", "label": "Level", "from": 8, "to": 9} in moved["changes"]


def test_shown_reads_numbers_and_blanks_as_a_person_would():
    from app.services.sheet_import import _shown

    assert _shown(5) == _shown("5")
    assert _shown(None) == _shown("") == ""
    assert _shown("Rogue") == _shown(" Rogue ")
    assert _shown(8) != _shown(9)
    assert _shown(["a" * 130, "b"]) != _shown(["a" * 130, "c"])
    assert _shown(["Common", "Elven"]) == "Common, Elven"
    assert (
        _shown([{"id": "r1", "name": "Sailing", "rank": 1}]) == "name: Sailing, rank: 1"
    )


# ── A new character from a build (#1388) ─────────────────────────────────────


def _new_url(world, tail="") -> str:
    return f"/api/campaigns/{world.campaign.id}/characters/import/pathbuilder{tail}"


async def _post_new(api, who, tail="", doc=None, **kw):
    body = {"json": BUILD if doc is None else doc, **kw}
    return await api(who, "POST", _new_url(api.world, tail), json=body)


async def _pages_titled(db, world, title):
    return (
        await db.scalars(
            select(LoreEntry).where(
                LoreEntry.campaign_id == world.campaign.id, LoreEntry.title == title
            )
        )
    ).all()


async def test_a_new_characters_preview_makes_nothing(api, world, db):
    await _world(db, world)
    before = len(await _pages_titled(db, world, "Skell Eton"))
    r = await _post_new(api, "marcus", code="484225")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["mode"] == "create" and out["new_page"] is True
    assert out["committed"] is False and out["sheet_id"] is None
    assert out["data"]["name"] == "Skell Eton"
    assert out["report"]["counts"]["read"] == len(out["data"])
    assert len(await _pages_titled(db, world, "Skell Eton")) == before


async def test_confirming_makes_the_page_the_character_and_the_sheet(api, world, db):
    await _world(db, world)
    r = await _post_new(api, "marcus", "?commit=1", code="484225")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["committed"] is True
    page = await db.get(LoreEntry, uuid.UUID(out["lore_entry_id"]))
    assert page.title == "Skell Eton"
    assert page.entry_type == LoreType.player_character
    character = await db.get(CampaignCharacter, uuid.UUID(out["character_id"]))
    assert character.user_id == world.id("marcus")
    assert character.lore_entry_id == page.id and character.name == "Skell Eton"
    sheet = await _sheet_row(db, page)
    assert str(sheet.id) == out["sheet_id"] and sheet.status == "active"
    assert sheet.data["level"] == 8 and sheet.source_ref["id"] == "484225"
    kinds = (
        await db.scalars(
            select(CharacterSheetVersion.kind).where(
                CharacterSheetVersion.sheet_id == sheet.id
            )
        )
    ).all()
    assert kinds == ["import"]
    # The player can open what they made.
    r = await api("marcus", "GET", f"/api/campaigns/{world.campaign.id}/lore/{page.id}")
    assert r.status_code == 200 and r.json()["entry"]["sheet"]["can_edit"] is True


async def test_the_same_import_again_answers_with_the_character_it_made(api, world, db):
    """An answer that was lost is asked for again (#1753), for a character with
    no page yet as well: the first request gave it one."""
    await _world(db, world)
    wren = world.characters["Wren Halloway"]
    tail = f"?commit=1&character_id={wren.id}&request_id={uuid.uuid4()}"
    before = len(await _pages_titled(db, world, "Skell Eton"))
    first = await _post_new(api, "marcus", tail)
    again = await _post_new(api, "marcus", tail)
    assert first.status_code == again.status_code == 200, again.text
    for key in ("sheet_id", "lore_entry_id", "character_id"):
        assert again.json()[key] == first.json()[key] is not None
    assert again.json()["committed"] is True
    assert len(await _pages_titled(db, world, "Skell Eton")) == before + 1
    # A new request is a new import: the character has its page now.
    r = await _post_new(api, "marcus", f"?commit=1&character_id={wren.id}")
    assert r.status_code == 409


async def test_a_gm_makes_one_for_a_player(api, world, db):
    await _world(db, world)
    r = await _post_new(api, "dana", f"?commit=1&for_user_id={world.id('tomas')}")
    assert r.status_code == 200, r.text
    character = await db.get(CampaignCharacter, uuid.UUID(r.json()["character_id"]))
    assert character.user_id == world.id("tomas")


async def test_a_player_cannot_make_one_for_someone_else(api, world, db):
    await _world(db, world)
    r = await _post_new(api, "marcus", f"?commit=1&for_user_id={world.id('tomas')}")
    assert r.status_code == 403
    # Only the page _world made: nothing new.
    assert len(await _pages_titled(db, world, "Skell Eton")) == 1


async def test_a_named_character_with_no_page_gets_this_one(api, world, db):
    await _world(db, world)
    wren = world.characters["Wren Halloway"]
    r = await _post_new(api, "marcus", f"?commit=1&character_id={wren.id}")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["character_id"] == str(wren.id)
    await db.refresh(wren)
    assert str(wren.lore_entry_id) == out["lore_entry_id"]
    count = await db.scalar(
        select(func.count())
        .select_from(CampaignCharacter)
        .where(CampaignCharacter.user_id == world.id("marcus"))
    )
    assert count == 1


async def test_a_character_that_has_a_page_imports_on_it_instead(api, world, db):
    await _world(db, world)
    ossian = world.characters["Ossian Vale"]
    r = await _post_new(api, "priya", f"?character_id={ossian.id}")
    assert r.status_code == 409 and "already has a page" in r.json()["detail"]


async def test_a_new_character_needs_a_pf2e_campaign(api, world, db):
    await _world(db, world, system="dnd5e")
    r = await _post_new(api, "marcus", "?commit=1")
    assert r.status_code == 422 and "Pathfinder 2e" in r.json()["detail"]
    assert len(await _pages_titled(db, world, "Skell Eton")) == 1


async def test_someone_outside_the_campaign_cannot(api, world, db):
    await _world(db, world)
    r = await _post_new(api, "kit", "?commit=1")
    assert r.status_code == 403


async def test_a_refused_new_character_leaves_no_page_behind(api, world, db):
    """A name the player already has is refused part-way, after the page was
    made: the page goes back with it (the review of #1390)."""
    await _world(db, world)
    await campaign_character_service.create_character(
        db, world.campaign.id, world.id("marcus"), name="Skell Eton"
    )
    await db.flush()
    before = len(await _pages_titled(db, world, "Skell Eton"))
    r = await _post_new(api, "marcus", "?commit=1")
    assert r.status_code == 422, r.text
    assert len(await _pages_titled(db, world, "Skell Eton")) == before
