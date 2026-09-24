"""Tests for the Dungeon Master's Vault `.orcbrew` adapter (#553, lane 3).

The fixture (`tests/fixtures/reference/orcbrew/thornhollow-reaches.orcbrew`) is
EDN written by hand for this test: invented pack, invented monster, spell,
magic item, feat and race, invented numbers. Nothing in it is taken from a real
`.orcbrew` export or from a published book. See CLAUDE.md, "What NOT to do".
"""

import logging
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.reference.adapters.base import AdapterError, NormalizedRecord
from app.reference.adapters.fivetools import FiveToolsAdapter
from app.reference.adapters.orcbrew import OrcbrewAdapter
from app.services import game_system_service
from app.services.game_system_service import validate_stats_values

FIXTURES = Path(__file__).parent / "fixtures" / "reference"
ORCBREW = FIXTURES / "orcbrew" / "thornhollow-reaches.orcbrew"
HOMEBREW = FIXTURES / "fivetools" / "hollow-fen-homebrew.json"


@pytest.fixture
def adapter() -> OrcbrewAdapter:
    return OrcbrewAdapter()


@pytest.fixture
def pack(adapter):
    """`(meta, {slug: record}, [record])` for the whole fixture."""
    meta, records = adapter.read(ORCBREW, system_hint=None)
    drained = list(records)
    return meta, {record.slug: record for record in drained}, drained


# ── Sniffing ────────────────────────────────────────────────────────────────


def test_sniff_accepts_the_orcbrew_file(adapter):
    head = ORCBREW.read_bytes()[:4096]
    assert adapter.sniff("thornhollow-reaches.orcbrew", head) is True


def test_sniff_accepts_an_edn_export_by_its_namespace(adapter):
    """Some people rename the download; the `:orcpub` namespace still names it."""
    head = ORCBREW.read_bytes()[:4096]
    assert adapter.sniff("thornhollow-reaches.edn", head) is True


def test_sniff_rejects_a_5etools_homebrew_file(adapter):
    head = HOMEBREW.read_bytes()[:4096]
    assert adapter.sniff("hollow-fen-homebrew.json", head) is False


def test_sniff_rejects_a_qbpack(adapter):
    assert adapter.sniff("starter.qbpack", b"PK\x03\x04\x14\x00\x00\x00") is False


def test_sniff_rejects_an_orcbrew_extension_over_binary(adapter):
    """The extension is a hint, not a promise — a zip renamed `.orcbrew` is not EDN."""
    assert adapter.sniff("pack.orcbrew", b"PK\x03\x04\x14\x00\x00\x00") is False


def test_fivetools_does_not_claim_the_orcbrew_file():
    head = ORCBREW.read_bytes()[:4096]
    assert FiveToolsAdapter().sniff("thornhollow-reaches.orcbrew", head) is False


# ── Pack metadata ───────────────────────────────────────────────────────────


def test_pack_meta_is_named_from_the_option_pack(pack):
    """`.orcbrew` has no header block; the pack's identity is the modal
    `:option-pack` across its entities."""
    meta, _, _ = pack
    assert meta.name == "Thornhollow Reaches"
    assert meta.key == "thornhollow-reaches"
    assert meta.system_key == "dnd5e"
    assert meta.source_format == "orcbrew"
    assert meta.version is None
    assert meta.extra["option_packs"] == {"Thornhollow Reaches": 5}
    assert meta.extra["filename"] == "thornhollow-reaches.orcbrew"


def test_pack_licence_is_unknown(pack):
    meta, _, _ = pack
    assert meta.licence.id is None
    assert meta.licence.name is None
    assert meta.licence.redistributable is None


def test_pack_name_falls_back_to_the_filename(adapter, tmp_path):
    path = tmp_path / "unnamed-brew.orcbrew"
    path.write_text(
        '{:orcpub.dnd.e5/feats {:quiet-step {:name "Quiet Step"}}}', encoding="utf-8"
    )
    meta, records = adapter.read(path, system_hint=None)
    assert meta.name == "unnamed-brew"
    assert meta.key == "unnamed-brew"
    assert [r.kind for r in records] == ["feat"]


# ── Records ─────────────────────────────────────────────────────────────────


def test_each_content_type_maps_to_its_kind(pack):
    _, _, drained = pack
    assert all(isinstance(record, NormalizedRecord) for record in drained)
    assert {r.slug: r.kind for r in drained} == {
        "mire-warden": "creature",
        "lantern-of-silt": "spell",
        "silt-warded-buckler": "item",
        "fen-footed": "feat",
        "thornhollow-kesh": "other",
    }


def test_source_ref_names_the_content_type_and_entity_id(pack):
    _, by_slug, _ = pack
    assert by_slug["mire-warden"].source_ref == {
        "format": "orcbrew",
        "id": "monsters/mire-warden",
        "path": "orcpub.dnd.e5/monsters",
    }


def test_monster_name_traits_level_and_summary(pack):
    _, by_slug, _ = pack
    monster = by_slug["mire-warden"]
    assert monster.name == "Mire Warden"
    assert monster.level == 6.0
    assert monster.traits == ["plant", "neutral"]
    assert monster.summary == "Large plant, neutral, CR 6"


def test_monster_body_has_description_details_and_sections(pack):
    _, by_slug, _ = pack
    body = by_slug["mire-warden"].body_md
    assert body.startswith("A knot of black roots")
    assert "- **Senses:** darkvision 60 ft., passive Perception 15" in body
    assert "## Traits" in body
    assert (
        "**Rooted Stance.** The warden cannot be knocked prone while it stands in "
        "mud or shallow water." in body
    )
    assert "## Actions" in body
    assert "**Bough Sweep.** Melee Weapon Attack: +7 to hit" in body
    assert "## Legendary Actions" in body
    # The legendary block is a map with its own lead paragraph plus `:actions`.
    assert "The warden can take 2 legendary actions" in body
    assert "**Creep.** The warden moves up to half its speed" in body


def test_spell_level_traits_and_components(pack):
    _, by_slug, _ = pack
    spell = by_slug["lantern-of-silt"]
    assert spell.level == 3.0
    assert spell.summary == "level 3 conjuration"
    assert spell.traits == [
        "conjuration",
        "1 action",
        "90 feet",
        "Concentration, up to 1 minute",
        "V, S, M (a thimble of river silt)",
    ]
    assert spell.body_md.startswith("A cold green light gathers")


def test_magic_item_traits_and_attunement(pack):
    _, by_slug, _ = pack
    item = by_slug["silt-warded-buckler"]
    assert item.kind == "item"
    assert item.traits == ["Shield", "rare", "attunement"]
    assert item.summary == "Shield, rare (requires attunement)"
    assert "breathe silted water" in item.body_md


def test_feat_and_race_import_as_text(pack):
    _, by_slug, _ = pack
    feat = by_slug["fen-footed"]
    assert feat.kind == "feat"
    assert feat.stats is None
    assert feat.body_md.startswith("You ignore difficult terrain")

    race = by_slug["thornhollow-kesh"]
    assert race.kind == "other"
    assert race.extra["orcbrew_type"] == "races"
    # A race's size and speed have no home on an `other` record, so they are
    # kept verbatim for export rather than dropped.
    assert race.extra["orcbrew"] == {"size": "medium", "speed": 30}


# ── Stats ───────────────────────────────────────────────────────────────────


async def test_monster_stats_validate_against_the_real_dnd5e_schema(
    db: AsyncSession, pack
):
    schemas = await game_system_service.ensure_builtin_schemas(db)
    definition = schemas["dnd5e"].definition

    _, by_slug, _ = pack
    stats = by_slug["mire-warden"].stats
    assert stats["system"] == "dnd5e"
    assert stats["schema_version"] == 1
    assert stats["values"] == {
        "armor_class": 16,
        "hit_points": 93,
        "speed": "20 ft., swim 30 ft.",
        "challenge_rating": "6",
        "strength": 19,
        "dexterity": 9,
        "constitution": 17,
        "intelligence": 5,
        "wisdom": 14,
        "charisma": 6,
        "size": "Large",
        "creature_type": "plant",
    }

    validate_stats_values(definition, "creature", stats["values"])


def test_hit_points_are_computed_from_the_dice_when_mean_is_absent(adapter, tmp_path):
    """`:mean` is what the site shows, but plenty of hand-edited packs omit it."""
    path = tmp_path / "dice.orcbrew"
    path.write_text(
        '{:orcpub.dnd.e5/monsters {:reed-hound {:name "Reed Hound" '
        ':option-pack "Odds" :hit-points {:die-count 4 :die 8 :modifier 8}}}}',
        encoding="utf-8",
    )
    _, records = adapter.read(path, system_hint=None)
    (record,) = list(records)
    assert record.stats["values"]["hit_points"] == 26  # 4 × 4.5 = 18, + 8


@pytest.mark.parametrize(
    ("challenge", "expected"),
    [("1/4", "1/4"), ("1/2", "1/2"), ("0", "0"), ("3", "3")],
)
def test_fractional_challenge_ratings_survive_as_text(
    adapter, tmp_path, challenge, expected
):
    path = tmp_path / "cr.orcbrew"
    path.write_text(
        '{:orcpub.dnd.e5/monsters {:thing {:name "Thing" :challenge '
        + challenge
        + "}}}",
        encoding="utf-8",
    )
    _, records = adapter.read(path, system_hint=None)
    (record,) = list(records)
    assert record.stats["values"]["challenge_rating"] == expected


# ── Defensiveness ───────────────────────────────────────────────────────────


def test_a_weird_value_inside_an_entity_warns_rather_than_raising(adapter, tmp_path):
    """The contract that makes this format usable: one bad field costs one
    field and one warning, not the import."""
    path = tmp_path / "weird.orcbrew"
    path.write_text(
        """{:orcpub.dnd.e5/monsters
 {:door-thing {:name "Door Thing"
               :option-pack "Odds and Ends"
               :size :medium
               :type :construct
               :armor-class "as tough as a door"
               :hit-points 40
               :challenge :quite-hard}}}""",
        encoding="utf-8",
    )
    meta, records = adapter.read(path, system_hint=None)
    (record,) = list(records)

    assert record.kind == "creature"
    assert record.name == "Door Thing"
    # The fields it could read are still there...
    assert record.stats["values"]["hit_points"] == 40
    assert record.stats["values"]["size"] == "Medium"
    # ...and the ones it could not are absent rather than guessed at.
    assert "armor_class" not in record.stats["values"]
    assert "challenge_rating" not in record.stats["values"]
    assert record.level is None

    warnings = meta.extra["warnings"]
    assert any("':armor-class' is not a number" in w for w in warnings)
    assert any("':challenge' is not a number" in w for w in warnings)


def test_windows_line_endings_parse(adapter, tmp_path):
    """A carriage return is legal EDN whitespace but `edn_format`'s lexer
    rejects it, so a file that has been opened and saved on Windows would fail
    as "not EDN" for a reason that has nothing to do with its contents."""
    path = tmp_path / "crlf.orcbrew"
    path.write_bytes(
        b'{:orcpub.dnd.e5/feats\r\n {:quiet-step {:name "Quiet Step"\r\n'
        b'               :option-pack "Odds"}}}\r\n'
    )
    meta, records = adapter.read(path, system_hint=None)
    (record,) = list(records)
    assert record.name == "Quiet Step"
    assert meta.name == "Odds"


def test_an_entity_that_is_not_a_map_is_skipped_with_a_warning(adapter, tmp_path):
    path = tmp_path / "notamap.orcbrew"
    path.write_text(
        '{:orcpub.dnd.e5/monsters {:a "just a string" :b {:name "Fine"}}}',
        encoding="utf-8",
    )
    meta, records = adapter.read(path, system_hint=None)
    drained = list(records)
    assert [r.name for r in drained] == ["Fine"]
    assert any("monsters/a is not a map of fields" in w for w in meta.extra["warnings"])


def test_an_unknown_content_type_becomes_other_records_with_a_warning(
    adapter, tmp_path
):
    path = tmp_path / "unknown.orcbrew"
    path.write_text(
        '{:orcpub.dnd.e5/vehicles {:silt-barge {:name "Silt Barge" '
        ':description "A flat-bottomed hauler."}}}',
        encoding="utf-8",
    )
    meta, records = adapter.read(path, system_hint=None)
    (record,) = list(records)
    assert record.kind == "other"
    assert record.extra["orcbrew_type"] == "vehicles"
    assert record.extra["raw"]["description"] == "A flat-bottomed hauler."
    assert any("is not a content type" in w for w in meta.extra["warnings"])


def test_more_than_one_option_pack_is_merged_with_a_warning(adapter, tmp_path):
    path = tmp_path / "two.orcbrew"
    path.write_text(
        '{:orcpub.dnd.e5/feats {:a {:name "A" :option-pack "First"} '
        ':b {:name "B" :option-pack "Second"} '
        ':c {:name "C" :option-pack "Second"}}}',
        encoding="utf-8",
    )
    meta, _ = adapter.read(path, system_hint=None)
    assert meta.name == "Second"
    assert any("more than one homebrew pack" in w for w in meta.extra["warnings"])


@pytest.mark.parametrize(
    ("content", "fragment"),
    [
        (b"{:orcpub.dnd.e5/monsters {:a 1", "not readable as EDN"),
        (b"this is not edn ]]", "not readable as EDN"),
        (b"[1 2 3]", "must be a map of content types"),
        (b"   ", "This file is empty."),
    ],
)
def test_malformed_files_raise_adapter_error(adapter, tmp_path, content, fragment):
    path = tmp_path / "broken.orcbrew"
    path.write_bytes(content)
    with pytest.raises(AdapterError) as excinfo:
        adapter.read(path, system_hint=None)
    assert fragment in str(excinfo.value)


def test_a_missing_file_raises_adapter_error(adapter, tmp_path):
    with pytest.raises(AdapterError):
        adapter.read(tmp_path / "nope.orcbrew", system_hint=None)


# ── #781: no library text in the message, the cause is logged ───────────────


def test_an_unreadable_file_names_no_library_and_logs_the_cause(
    adapter, tmp_path, caplog
):
    """`OSError` (here: the file does not exist) never reaches the message —
    it is filesystem-shaped text, not something written for the importer."""
    path = tmp_path / "nope.orcbrew"
    with caplog.at_level(logging.WARNING, logger="app.reference.adapters.orcbrew"):
        with pytest.raises(AdapterError) as caught:
            adapter.read(path, system_hint=None)

    message = str(caught.value)
    assert "OSError" not in message
    assert "FileNotFoundError" not in message
    assert "Errno" not in message
    assert path.name in message
    assert any(path.name in r.getMessage() for r in caplog.records)


def test_unreadable_edn_names_no_library_and_logs_the_cause(adapter, tmp_path, caplog):
    """`edn_format` can raise several exception types (`# noqa: BLE001`); none
    of their text should reach the message."""
    path = tmp_path / "broken.orcbrew"
    path.write_bytes(b"this is not edn ]]")
    with caplog.at_level(logging.WARNING, logger="app.reference.adapters.orcbrew"):
        with pytest.raises(AdapterError) as caught:
            adapter.read(path, system_hint=None)

    message = str(caught.value)
    assert "Exception" not in message
    assert "not readable as EDN" in message
    assert any("not readable EDN" in r.getMessage() for r in caplog.records)
