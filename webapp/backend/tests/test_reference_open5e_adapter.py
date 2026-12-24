"""Tests for the Open5e content-pack adapter (#553).

Every fixture under `tests/fixtures/reference/open5e/` is invented — invented
creatures, invented spells, invented rules — per the fixtures policy in
CLAUDE.md. No SRD text, no third-party text. The document *keys* are real
(`srd-2014`, `srd-2024`, `tob`) because the licence lookup is keyed on them,
but nothing behind those keys was copied.

The mixed zip and the mixed directory are assembled at test time from the
committed pages rather than committed as binaries, so a reviewer reads the
JSON and the archive shape is not something anyone has to trust.
"""

import json
import zipfile
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.reference.adapters import ADAPTERS, detect
from app.reference.adapters.base import AdapterError
from app.reference.adapters.open5e import (
    adapter as open5e_adapter,
)
from app.reference.adapters.open5e import (
    SRD_2014_NOTICE,
    SRD_2024_NOTICE,
    Open5eAdapter,
    cr_to_float,
    detect_resource,
    licence_for_document,
)
from app.services import game_system_service

FIXTURES = Path(__file__).parent / "fixtures" / "reference" / "open5e"

PAGES = {
    "creatures.json": "creatures_page.json",
    "spells.json": "spells_page.json",
    "conditions.json": "conditions_page.json",
    "rules.json": "rules_page.json",
}


def read_records(path: Path):
    meta, stream = Open5eAdapter().read(path, system_hint=None)
    return meta, list(stream)


def by_slug(records):
    return {record.slug: record for record in records}


@pytest.fixture
def mixed_dir(tmp_path: Path) -> Path:
    """A folder of one file per resource, the shape a data export has."""
    target = tmp_path / "open5e-export"
    target.mkdir()
    for name, fixture in PAGES.items():
        (target / name).write_bytes((FIXTURES / fixture).read_bytes())
    return target


@pytest.fixture
def mixed_zip(tmp_path: Path, mixed_dir: Path) -> Path:
    archive = tmp_path / "open5e-export.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        for child in sorted(mixed_dir.iterdir()):
            handle.write(child, arcname=f"open5e-export/{child.name}")
    return archive


# ── registry ──────────────────────────────────────────────────────────────────


def test_the_adapter_is_registered_and_wins_detection_for_open5e_json():
    assert ADAPTERS["open5e"] is open5e_adapter
    head = (FIXTURES / "creatures_page.json").read_bytes()[:1024]
    # questboard is asked first and declines a JSON object, so open5e gets it.
    assert detect("creatures.json", head) is open5e_adapter

    # The rest of the ordering contract lives in `tests/test_reference_detect.py`,
    # which pins every format's boundary in one place.


# ── sniff ─────────────────────────────────────────────────────────────────────


def test_sniff_accepts_a_saved_v2_page():
    head = (FIXTURES / "creatures_page.json").read_bytes()[:1024]
    assert Open5eAdapter().sniff("creatures.json", head) is True


def test_sniff_accepts_a_data_export_without_the_api_url():
    head = json.dumps(
        {"results": [{"document__key": "srd-2024", "name": "X"}]}
    ).encode()
    assert Open5eAdapter().sniff("creatures.json", head) is True


def test_sniff_rejects_a_foundry_document():
    head = (FIXTURES / "not_open5e.json").read_bytes()[:1024]
    assert Open5eAdapter().sniff("aboleth.json", head) is False


def test_sniff_rejects_a_non_json_extension_and_binary_head():
    adapter = Open5eAdapter()
    assert adapter.sniff("bestiary.db", b"\x00\x01\x02\xff") is False
    assert adapter.sniff("notes.txt", b"api.open5e.com") is False


def test_sniff_uses_the_name_for_zips_and_never_raises():
    adapter = Open5eAdapter()
    assert adapter.sniff("open5e-export.zip", b"PK\x03\x04") is True
    assert adapter.sniff("foundry-pf2e.zip", b"PK\x03\x04") is False
    # A head that is not decodable, and a missing filename, must not explode.
    assert adapter.sniff("", b"\xff\xfe\x00") is False


# ── resource detection ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "record,expected",
    [
        (
            {
                "challenge_rating": "1",
                "ability_scores": {},
                "armor_class": 12,
                "hit_points": 10,
            },
            "creatures",
        ),
        ({"level": 3, "school": "evocation"}, "spells"),
        ({"ruleset": "Movement", "initialHeaderLevel": 2, "desc": "x"}, "rules"),
        ({"desc": "x"}, "conditions"),
        ({"category": "Weapon", "desc": "x"}, "items"),
        ({"prerequisite": "Str 13", "desc": "x"}, "feats"),
        ({"benefits": [], "desc": "x"}, "backgrounds"),
        ({"is_subrace": False, "desc": "x"}, "species"),
        ({"hit_dice": "1d8", "caster_type": "full", "desc": "x"}, "classes"),
        ({"name": "mystery"}, None),
    ],
)
def test_detect_resource(record, expected):
    assert detect_resource(record) == expected


# ── reading ───────────────────────────────────────────────────────────────────


def test_reads_a_creature_page():
    meta, records = read_records(FIXTURES / "creatures_page.json")

    assert meta.system_key == "dnd5e"
    assert meta.source_format == "open5e"
    assert meta.key == "open5e-srd-2024-tob"
    assert meta.extra["documents"] == ["srd-2024", "tob"]
    # Two documents under two different licences: the pack itself claims none.
    assert meta.licence.id is None
    assert meta.licence.redistributable is None

    slugs = by_slug(records)
    assert set(slugs) == {"srd-2024-gloamfen-lurker", "tob-cinderquill-drakeling"}

    lurker = slugs["srd-2024-gloamfen-lurker"]
    assert lurker.kind == "creature"
    assert lurker.name == "Gloamfen Lurker"
    assert lurker.level == 4.0
    assert lurker.traits == [
        "aberration",
        "bog dweller",
        "chaotic neutral",
        "swamp",
        "underdark",
    ]
    assert lurker.summary == "Large aberration, chaotic neutral (CR 4)"
    assert lurker.visibility == "members"
    assert lurker.source_ref == {
        "format": "open5e",
        "id": "srd-2024_gloamfen-lurker",
        "path": "creatures_page.json",
    }
    # Unmapped source fields survive for export / round-trip.
    assert lurker.extra["hit_dice"] == "9d10+27"
    assert lurker.extra["document_key"] == "srd-2024"


def test_creature_body_has_the_expected_sections():
    _, records = read_records(FIXTURES / "creatures_page.json")
    body = by_slug(records)["srd-2024-gloamfen-lurker"].body_md

    assert "**Saving Throws** CON +5, WIS +3" in body
    assert "**Skills** Perception +5, Stealth +6" in body
    assert "**Senses** darkvision 60 ft., passive Perception 15" in body
    assert "**Languages** Deep Speech" in body
    assert "## Traits" in body
    assert "### Murk Cloak" in body
    assert "## Actions" in body
    assert "### Tendril" in body
    assert "### Silt Spray" in body


def test_creature_stats_are_mapped_onto_the_dnd5e_field_keys():
    _, records = read_records(FIXTURES / "creatures_page.json")
    stats = by_slug(records)["srd-2024-gloamfen-lurker"].stats

    assert stats["system"] == "dnd5e"
    assert stats["schema_version"] == 1
    assert stats["values"] == {
        "armor_class": 15,
        "hit_points": 76,
        "speed": "walk 20 ft., swim 40 ft.",
        "challenge_rating": "4",
        "strength": 18,
        "dexterity": 12,
        "constitution": 16,
        "intelligence": 7,
        "wisdom": 13,
        "charisma": 6,
        "size": "Large",
        "creature_type": "aberration",
    }


def test_expanded_document_and_size_objects_are_read_by_key_not_title():
    _, records = read_records(FIXTURES / "creatures_page.json")
    drakeling = by_slug(records)["tob-cinderquill-drakeling"]

    # `document` here is {"key": "tob", "name": "Invented Third-Party
    # Bestiary"} — the key is what the licence table is keyed on.
    assert drakeling.extra["document_key"] == "tob"
    assert drakeling.licence.id == "ogl-1.0a"
    assert drakeling.stats["values"]["size"] == "Small"
    assert drakeling.level == 0.25
    assert drakeling.stats["values"]["challenge_rating"] == "1/4"


def test_reads_a_spell_page():
    meta, records = read_records(FIXTURES / "spells_page.json")
    spell = records[0]

    assert meta.key == "open5e-srd-2014"
    assert meta.licence.id == "cc-by-4.0"
    assert meta.licence.notice == SRD_2014_NOTICE
    assert spell.kind == "spell"
    assert spell.slug == "srd-2014-whisper-of-ash"
    assert spell.level == 2.0
    assert spell.traits == ["evocation"]
    assert spell.body_md.startswith("You breathe a cinder")
    assert spell.extra["duration"] == "1 minute"


def test_reads_a_condition_page():
    meta, records = read_records(FIXTURES / "conditions_page.json")
    condition = records[0]

    assert meta.key == "open5e-srd-2024"
    assert meta.name == "Open5e: System Reference Document 5.2.1"
    assert meta.publisher == "Wizards of the Coast LLC"
    assert meta.licence.notice == SRD_2024_NOTICE
    assert condition.kind == "condition"
    assert condition.level is None
    assert condition.summary.startswith("A bewildered creature cannot take")


def test_reads_a_rules_page():
    _, records = read_records(FIXTURES / "rules_page.json")
    rule = records[0]

    assert rule.kind == "rule"
    assert rule.slug == "srd-2024-scrambling-and-wading"
    assert rule.traits == ["movement"]
    # `desc` is Markdown already and is passed through unchanged.
    assert rule.body_md.startswith("## Scrambling")
    assert "## Wading" in rule.body_md


def test_reads_a_folder_of_resource_files(mixed_dir: Path):
    meta, records = read_records(mixed_dir)

    assert {record.kind for record in records} == {
        "creature",
        "spell",
        "condition",
        "rule",
    }
    assert meta.key == "open5e-srd-2014-srd-2024-tob"
    assert meta.licence.id is None


def test_reads_a_mixed_zip(mixed_zip: Path):
    _, records = read_records(mixed_zip)

    assert len(records) == 5
    assert {record.kind for record in records} == {
        "creature",
        "spell",
        "condition",
        "rule",
    }
    paths = {record.source_ref["path"] for record in records}
    assert paths == {f"open5e-export/{name}" for name in PAGES}


# ── licences ──────────────────────────────────────────────────────────────────


def test_licence_table_covers_the_documents_we_know():
    srd_2014 = licence_for_document("srd-2014")
    assert srd_2014.id == "cc-by-4.0"
    assert srd_2014.redistributable is True
    assert "System Reference Document 5.1" in srd_2014.notice
    assert "https://www.dndbeyond.com/srd" in srd_2014.notice

    assert licence_for_document("srd-2024").notice == SRD_2024_NOTICE
    assert licence_for_document("bfrd").id == "cc-by-4.0"

    for key in ("tob", "tob2", "tob3", "ccdx", "kp", "deepm", "vom", "toh"):
        licence = licence_for_document(key)
        assert licence.id == "ogl-1.0a", key
        assert licence.redistributable is True, key
        assert "Kobold Press" in licence.notice, key

    for key in ("wz", "tdcs", "a5e-mm"):
        assert licence_for_document(key).id == "ogl-1.0a", key


def test_adapter_warnings_are_handed_to_the_pipeline_via_meta_extra():
    """A mixed-licence page is imported, and says why it is odd, not refused."""
    meta, _ = read_records(FIXTURES / "creatures_page.json")
    warnings = meta.extra["warnings"]
    assert any("mixes more than one licence" in w for w in warnings)
    assert any("cc-by-4.0" in w and "ogl-1.0a" in w for w in warnings)


def test_an_unrecognised_document_warns_rather_than_guessing(tmp_path: Path):
    page = tmp_path / "creatures.json"
    page.write_text(
        json.dumps(
            {
                "results": [
                    {
                        "key": "invented-zine_thing",
                        "name": "Thing",
                        "document__key": "invented-zine",
                        "desc": "An invented condition from an unknown source.",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    meta, records = read_records(page)

    assert meta.licence.id is None
    assert records[0].licence is None
    assert any(
        "invented-zine" in w and "no licence record" in w
        for w in meta.extra["warnings"]
    )


def test_a_record_with_no_name_is_skipped_and_counted(tmp_path: Path):
    page = tmp_path / "creatures.json"
    page.write_text(
        json.dumps(
            {
                "results": [
                    {"key": "srd-2024_nameless", "document__key": "srd-2024"},
                    {
                        "key": "srd-2024_named",
                        "name": "Named",
                        "document__key": "srd-2024",
                        "desc": "An invented condition.",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    meta, records = read_records(page)

    assert [record.name for record in records] == ["Named"]
    assert any("no usable name" in w for w in meta.extra["warnings"])


def test_html_in_a_description_becomes_markdown_and_loses_the_script(
    tmp_path: Path,
):
    """Open5e is mostly Markdown, but some documents carry HTML."""
    page = tmp_path / "conditions.json"
    page.write_text(
        json.dumps(
            {
                "results": [
                    {
                        "key": "srd-2024_scorched",
                        "name": "Scorched",
                        "document__key": "srd-2024",
                        "desc": (
                            "<p>A scorched creature takes <strong>1d4</strong> "
                            "fire damage.</p><script>alert(1)</script>"
                        ),
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    _, records = read_records(page)
    body = records[0].body_md

    assert "**1d4**" in body
    assert "<p>" not in body
    assert "script" not in body
    assert "alert" not in body


def test_unknown_and_missing_documents_get_no_licence():
    assert licence_for_document("invented-homebrew-zine") is None
    assert licence_for_document(None) is None
    assert licence_for_document("") is None


@pytest.mark.parametrize(
    "value,expected",
    [("1/8", 0.125), ("1/4", 0.25), ("10", 10.0), (3, 3.0), ("", None), ("x", None)],
)
def test_cr_to_float(value, expected):
    assert cr_to_float(value) == expected


# ── stats validate against the real schema ────────────────────────────────────


async def test_creature_stats_validate_against_the_dnd5e_schema(db: AsyncSession):
    """The point of the mapping: a mapped creature passes the real validator."""
    schemas = await game_system_service.ensure_builtin_schemas(db)
    definition = schemas["dnd5e"].definition

    _, records = read_records(FIXTURES / "creatures_page.json")
    creatures = [record for record in records if record.kind == "creature"]
    assert creatures

    for creature in creatures:
        assert creature.stats is not None, creature.slug
        game_system_service.validate_stats_values(
            definition, "creature", creature.stats["values"]
        )
        game_system_service.validate_stats_values(
            definition, "npc", creature.stats["values"]
        )


# ── malformed input ───────────────────────────────────────────────────────────


def test_malformed_json_raises_adapter_error_with_a_usable_message():
    with pytest.raises(AdapterError) as excinfo:
        read_records(FIXTURES / "malformed.json")
    message = str(excinfo.value)
    assert "malformed.json" in message
    assert "not valid JSON" in message
    assert "line" in message


def test_a_page_with_no_records_raises_adapter_error():
    with pytest.raises(AdapterError) as excinfo:
        read_records(FIXTURES / "empty_page.json")
    assert "No Open5e records were found" in str(excinfo.value)


def test_a_missing_path_raises_adapter_error(tmp_path: Path):
    with pytest.raises(AdapterError) as excinfo:
        read_records(tmp_path / "nope.json")
    assert "No such file or directory" in str(excinfo.value)


def test_a_folder_without_json_raises_adapter_error(tmp_path: Path):
    (tmp_path / "readme.txt").write_text("nothing here", encoding="utf-8")
    with pytest.raises(AdapterError) as excinfo:
        read_records(tmp_path)
    assert "no .json files" in str(excinfo.value)


# ── What v2 says beside the text (#1742) ──────────────────────────────────────


def _one(tmp_path: Path, fixture: str, **changes):
    page = json.loads((FIXTURES / fixture).read_text(encoding="utf-8"))
    page["results"] = [{**page["results"][0], **changes}]
    page["count"] = 1
    path = tmp_path / fixture
    path.write_text(json.dumps(page), encoding="utf-8")
    _meta, (record,) = read_records(path)
    return record


def test_a_spells_higher_level_text_is_in_the_body(tmp_path: Path):
    text = "The damage increases by 1d4 for each slot level above 1st."
    spell = _one(tmp_path, "spells_page.json", level=1, higher_level=text)
    assert f"**At Higher Levels.** {text}" in spell.body_md
    cantrip = _one(tmp_path, "spells_page.json", level=0, higher_level=text)
    assert f"**Cantrip Upgrade.** {text}" in cantrip.body_md


def test_each_action_is_under_its_own_heading_with_its_limit(tmp_path: Path):
    def action(name, kind="ACTION", **extra):
        return {"name": name, "desc": "Some text.", "action_type": kind, **extra}

    def limit(kind, number):
        return {"usage_limits": {"type": kind, "param": number}}

    record = _one(
        tmp_path,
        "creatures_page.json",
        actions=[
            action("Silt Breath", **limit("RECHARGE_ON_ROLL", 5)),
            action("Mud Gaze", **limit("RECHARGE_ON_ROLL", 6)),
            action("Sink", **limit("PER_DAY", 3)),
            action("Roar (Recharge 5-6)", **limit("RECHARGE_ON_ROLL", 5)),
            action("Tail Swat", "LEGENDARY_ACTION", legendary_action_cost=2),
            action("Drift", "LEGENDARY_ACTION", legendary_action_cost=1),
            action("Parry", "REACTION"),
        ],
    )
    body = record.body_md
    for name in (
        "Silt Breath (Recharge 5–6)",
        "Mud Gaze (Recharge 6)",
        "Sink (3/Day)",
        "Tail Swat (Costs 2 Actions)",
    ):
        assert name in body
    assert "Roar (Recharge 5-6)" in body
    assert body.count("Recharge") == 3
    assert body.count("Costs") == 1
    legendary = body.index("Legendary Actions")
    reactions = body.index("Reactions")
    for name, start in (("Tail Swat", legendary), ("Parry", reactions)):
        assert start < body.index(name)
        assert "\n## " not in body[start:].split(name)[0]
    assert body.index("Sink") < min(legendary, reactions)


def test_actions_follow_the_order_of_the_stat_block(tmp_path: Path):
    record = _one(
        tmp_path,
        "creatures_page.json",
        actions=[
            {"name": "Second", "desc": "Two.", "order_in_statblock": 1},
            {"name": "First", "desc": "One.", "order_in_statblock": 0},
        ],
    )
    assert record.body_md.index("First") < record.body_md.index("Second")


def test_a_v2_language_line_is_read_as_printed(tmp_path: Path):
    line = "understands Common but can't speak"
    record = _one(
        tmp_path,
        "creatures_page.json",
        languages={"as_string": line, "data": [{"name": "Common"}]},
    )
    assert line in record.body_md + json.dumps(record.stats or {})
