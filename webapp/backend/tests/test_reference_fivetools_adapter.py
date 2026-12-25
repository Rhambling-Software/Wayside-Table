"""Tests for the 5etools homebrew adapter (#553, lane 3).

The fixture (`tests/fixtures/reference/fivetools/hollow-fen-homebrew.json`) is
invented end to end — invented source, invented authors, invented monster,
spell, item and rule, invented numbers. Nothing in it comes from a published
book or from 5etools' own data. See CLAUDE.md, "What NOT to do".
"""

import json
import logging
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.reference.adapters.base import AdapterError, NormalizedRecord
from app.reference.adapters.fivetools import FiveToolsAdapter, render_tags
from app.reference.adapters.orcbrew import OrcbrewAdapter
from app.services import game_system_service
from tests.stat_values import validate_stats_values

FIXTURES = Path(__file__).parent / "fixtures" / "reference"
HOMEBREW = FIXTURES / "fivetools" / "hollow-fen-homebrew.json"
ORCBREW = FIXTURES / "orcbrew" / "thornhollow-reaches.orcbrew"


@pytest.fixture
def adapter() -> FiveToolsAdapter:
    return FiveToolsAdapter()


@pytest.fixture
def pack(adapter):
    """`(meta, {slug: record})` for the whole fixture, records fully drained."""
    meta, records = adapter.read(HOMEBREW, system_hint=None)
    drained = list(records)
    return meta, {record.slug: record for record in drained}, drained


# ── Sniffing ────────────────────────────────────────────────────────────────


def test_sniff_accepts_the_homebrew_file(adapter):
    head = HOMEBREW.read_bytes()[:4096]
    assert adapter.sniff("hollow-fen-homebrew.json", head) is True


def test_sniff_rejects_an_orcbrew_file(adapter):
    """EDN is not JSON, and the extension alone must not be enough to fool it."""
    head = ORCBREW.read_bytes()[:4096]
    assert adapter.sniff("thornhollow-reaches.orcbrew", head) is False
    # Even renamed to .json, the content has no `_meta` block.
    assert adapter.sniff("thornhollow-reaches.json", head) is False


def test_sniff_rejects_a_qbpack(adapter):
    assert adapter.sniff("starter.qbpack", b"PK\x03\x04\x14\x00\x00\x00") is False


def test_sniff_rejects_plain_json_without_meta(adapter):
    assert (
        adapter.sniff("actors.json", b'{"name": "Something", "type": "npc"}') is False
    )


def test_orcbrew_does_not_claim_the_5etools_file():
    """The mirror of `test_sniff_rejects_an_orcbrew_file`, so neither adapter
    can quietly swallow the other's fixture when the registry tries them in
    order."""
    head = HOMEBREW.read_bytes()[:4096]
    assert OrcbrewAdapter().sniff("hollow-fen-homebrew.json", head) is False


# ── Pack metadata ───────────────────────────────────────────────────────────


def test_pack_meta_comes_from_the_first_source(pack):
    meta, _, _ = pack
    assert meta.key == "hollowfen"
    assert meta.name == "The Hollow Fen Compendium"
    assert meta.version == "1.2.0"
    assert meta.system_key == "dnd5e"
    assert meta.publisher == "Nell Ardwick, Piet Vossberg"
    assert meta.source_format == "fivetools"
    assert meta.extra["url"] == "https://example.invalid/hollow-fen"
    assert meta.extra["abbreviation"] == "HF"


def test_pack_licence_is_unknown_when_meta_states_none(pack):
    """5etools homebrew rarely declares a licence; inventing one would be a lie
    the importer's affirmation flow then relies on."""
    meta, _, _ = pack
    assert meta.licence.id is None
    assert meta.licence.name is None
    assert meta.licence.notice is None
    assert meta.licence.redistributable is None


def test_system_hint_overrides_the_default_system(adapter):
    meta, _ = adapter.read(HOMEBREW, system_hint="generic")
    assert meta.system_key == "generic"


# ── Records ─────────────────────────────────────────────────────────────────


def test_every_array_produces_a_record_of_the_right_kind(pack):
    _, by_slug, drained = pack
    assert len(drained) == 4
    assert all(isinstance(record, NormalizedRecord) for record in drained)
    assert {r.slug: r.kind for r in drained} == {
        "fen-lurker": "creature",
        "marsh-cinder": "spell",
        "bogwright-lantern": "item",
        "sinking-ground": "rule",
    }
    assert by_slug["fen-lurker"].name == "Fen Lurker"


def test_source_ref_points_back_into_the_file(pack):
    _, by_slug, _ = pack
    assert by_slug["fen-lurker"].source_ref == {
        "format": "fivetools",
        "id": "HollowFen|Fen Lurker",
        "path": "monster[0]",
    }


def test_monster_traits_level_and_summary(pack):
    _, by_slug, _ = pack
    monster = by_slug["fen-lurker"]
    assert monster.level == 5.0
    assert monster.traits == ["aberration", "reed-born", "chaotic evil", "swamp"]
    assert "Large aberration" in monster.summary
    assert "CR 5" in monster.summary


def test_monster_body_has_a_section_per_stat_block_array(pack):
    _, by_slug, _ = pack
    body = by_slug["fen-lurker"].body_md
    for heading in (
        "## Traits",
        "## Actions",
        "## Bonus Actions",
        "## Reactions",
        "## Legendary Actions",
    ):
        assert heading in body
    assert "**Reed Shroud.** While the lurker is in reeds" in body
    # The inline tags in the attack are rendered, not carried through raw.
    assert "{@" not in body
    assert (
        "**Drag Under.** Melee Weapon Attack +7 to hit, reach 10 ft., one "
        "target. Hit: 13 (2d8+4) bludgeoning damage" in body
    )
    assert "DC 14 Strength saving throw or be grappled" in body


def test_monster_unmapped_fields_are_kept_for_export(pack):
    _, by_slug, _ = pack
    extra = by_slug["fen-lurker"].extra
    assert extra["source_array"] == "monster"
    # `senses` has nowhere to go in the dnd5e stat schema, so it must survive.
    assert extra["fivetools"]["senses"] == ["tremorsense 30 ft."]


def test_spell_level_traits_and_higher_levels_section(pack):
    _, by_slug, _ = pack
    spell = by_slug["marsh-cinder"]
    assert spell.kind == "spell"
    assert spell.level == 2.0
    assert spell.traits == ["evocation", "1 action", "60 feet", "1 round"]
    assert spell.summary == "level 2 evocation"
    assert "3d6 fire damage" in spell.body_md
    assert "**Damp Ground.** On waterlogged ground the damage is reduced by 1d6" in (
        spell.body_md
    )
    assert "## At Higher Levels" in spell.body_md


def test_item_traits_come_from_type_and_rarity(pack):
    _, by_slug, _ = pack
    item = by_slug["bogwright-lantern"]
    assert item.kind == "item"
    assert item.level is None
    assert item.traits == ["adventuring gear", "uncommon", "attunement"]
    assert "requires attunement" in item.summary
    assert "sheds dim green light" in item.body_md


def test_variant_rule_maps_to_rule_with_a_list_body(pack):
    _, by_slug, _ = pack
    rule = by_slug["sinking-ground"]
    assert rule.kind == "rule"
    assert rule.traits == ["variant rule"]
    assert "Fen ground gives way under weight." in rule.body_md
    assert "- A sinking creature is restrained" in rule.body_md


# ── Stats ───────────────────────────────────────────────────────────────────


async def test_monster_stats_validate_against_the_real_dnd5e_schema(
    db: AsyncSession, pack
):
    """The point of the mapping: every key we emit is a key the schema knows,
    with a value of the type and range it demands."""
    schemas = await game_system_service.ensure_builtin_schemas(db)
    definition = schemas["dnd5e"].definition

    _, by_slug, _ = pack
    stats = by_slug["fen-lurker"].stats
    assert stats["system"] == "dnd5e"
    assert stats["schema_version"] == 1
    assert stats["values"] == {
        "armor_class": 15,
        "hit_points": 76,
        # Rendered in stat-block order (walk, burrow, climb, fly, swim), not in
        # whatever order the JSON object happened to list them.
        "speed": "20 ft., climb 20 ft. (on reed stalks only), swim 40 ft.",
        "challenge_rating": "5",
        "strength": 18,
        "dexterity": 12,
        "constitution": 17,
        "intelligence": 6,
        "wisdom": 13,
        "charisma": 5,
        "size": "Large",
        "creature_type": "aberration",
    }

    validate_stats_values(definition, "creature", stats["values"])


def test_non_creature_records_carry_no_stats(pack):
    _, by_slug, _ = pack
    for slug in ("marsh-cinder", "bogwright-lantern", "sinking-ground"):
        assert by_slug[slug].stats is None


# ── The inline tag renderer ─────────────────────────────────────────────────


def test_render_tags_handles_five_different_tags():
    source = (
        "{@atk mw} {@hit 5} to hit. {@h}7 ({@damage 1d6+3}) piercing damage, and "
        "the target must make a {@dc 13} Wisdom save or be {@condition frightened} "
        "as if by {@spell fireball}."
    )
    assert render_tags(source) == (
        "Melee Weapon Attack +5 to hit. Hit: 7 (1d6+3) piercing damage, and the "
        "target must make a DC 13 Wisdom save or be frightened as if by fireball."
    )


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("{@hit -1} to hit", "-1 to hit"),
        ("{@atk mw,rw}", "Melee or Ranged Weapon Attack"),
        ("{@spell fireball|XPHB|a ball of fire}", "a ball of fire"),
        ("{@damage 2d6|two dice}", "two dice"),
        ("{@recharge 5}", "(Recharge 5–6)"),
        # A tag nobody has taught it keeps its text argument rather than vanishing.
        ("{@bogus wetland lore|SRC}", "wetland lore"),
        # Nested tags resolve innermost-first.
        ("{@damage {@dice 1d6}}", "1d6"),
        ("no tags here", "no tags here"),
    ],
)
def test_render_tags_edge_cases(source, expected):
    assert render_tags(source) == expected


# ── Unknown arrays and malformed files ──────────────────────────────────────


def test_unknown_array_imports_as_other_with_the_raw_object(adapter, tmp_path):
    path = tmp_path / "odd.json"
    path.write_text(
        json.dumps(
            {
                "_meta": {"sources": [{"json": "Odd", "full": "Odd Things"}]},
                "vehicleUpgrade": [
                    {"name": "Silt Skirt", "entries": ["It keeps the mud out."]}
                ],
            }
        ),
        encoding="utf-8",
    )
    meta, records = adapter.read(path, system_hint=None)
    (record,) = list(records)
    assert record.kind == "other"
    assert record.name == "Silt Skirt"
    assert record.extra["source_array"] == "vehicleUpgrade"
    assert record.extra["raw"]["entries"] == ["It keeps the mud out."]
    assert record.body_md == "It keeps the mud out."
    # Warned once for the array, not once per entry, so the importer knows the
    # content arrived as untyped text.
    assert meta.extra["warnings"] == [
        "'vehicleUpgrade' is not a content type this importer knows; it was "
        "imported as 'other' (1 records)."
    ]


def test_a_bad_entity_is_a_warning_not_a_failed_import(adapter, tmp_path):
    path = tmp_path / "mixed.json"
    path.write_text(
        json.dumps(
            {
                "_meta": {"sources": [{"json": "Mixed", "full": "Mixed Bag"}]},
                "monster": ["this should have been an object"],
                "spell": "this should have been an array",
            }
        ),
        encoding="utf-8",
    )
    meta, records = adapter.read(path, system_hint=None)
    assert list(records) == []
    warnings = meta.extra["warnings"]
    assert any("monster[0] is not an object" in w for w in warnings)
    assert any("'spell' is not an array" in w for w in warnings)


@pytest.mark.parametrize(
    ("content", "fragment"),
    [
        (b"{ not json at all", "not valid JSON"),
        (b"[1, 2, 3]", "must be a JSON object"),
        (b'{"monster": []}', "no '_meta' block"),
    ],
)
def test_malformed_files_raise_adapter_error(adapter, tmp_path, content, fragment):
    path = tmp_path / "broken.json"
    path.write_bytes(content)
    with pytest.raises(AdapterError) as excinfo:
        adapter.read(path, system_hint=None)
    assert fragment in str(excinfo.value)


def test_a_missing_file_raises_adapter_error(adapter, tmp_path):
    with pytest.raises(AdapterError):
        adapter.read(tmp_path / "nope.json", system_hint=None)


def test_an_unreadable_file_names_no_library_and_logs_the_cause(
    adapter, tmp_path, caplog
):
    """#781 — `OSError`'s own text (a path, an errno) never reaches the
    message; the exception is logged for whoever has to debug it."""
    path = tmp_path / "nope.json"
    with caplog.at_level(logging.WARNING, logger="app.reference.adapters.fivetools"):
        with pytest.raises(AdapterError) as caught:
            adapter.read(path, system_hint=None)

    message = str(caught.value)
    assert "OSError" not in message
    assert "FileNotFoundError" not in message
    assert "Errno" not in message
    assert path.name in message
    assert any(path.name in r.getMessage() for r in caplog.records)


def test_a_licence_notice_is_kept_whole(adapter, tmp_path):
    """A notice cut short is not the notice the licence asks for (#1741)."""
    notice = "This work is shared under invented terms. " * 12
    data = json.loads(HOMEBREW.read_text(encoding="utf-8"))
    data["_meta"]["sources"][0]["license"] = notice
    path = tmp_path / "h.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    meta, _records = adapter.read(path, system_hint=None)
    assert meta.licence.notice.strip() == notice.strip()


def test_a_record_that_fails_to_map_does_not_quote_the_exception(
    adapter, tmp_path, monkeypatch
):
    def boom(*a, **kw):
        raise KeyError("internal_field")

    monkeypatch.setattr(adapter, "_record", boom)
    path = tmp_path / "one.json"
    path.write_text(
        json.dumps({"_meta": {"sources": []}, "spell": [{"name": "Zap"}]}),
        encoding="utf-8",
    )
    meta, records = adapter.read(path, system_hint=None)
    assert list(records) == []
    assert meta.extra["warnings"] == [
        "spell[0] (Zap) couldn't be read and was skipped."
    ]
