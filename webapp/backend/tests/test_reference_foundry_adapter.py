"""Tests for the Foundry VTT content-pack adapter (#553).

Every fixture under ``tests/fixtures/reference/foundry/`` is invented — the
creatures, the rules text, the numbers and the book titles are all written for
these tests. Nothing is copied from a published book or from the real Foundry
system packs (see the fixtures policy in CLAUDE.md).

The stat assertions deliberately go through the *real* schema
(``game_system_service.get_active_schema`` on a live database) rather than a
hand-written copy of the field keys. A map that drifts from
``app/game_systems/*/schema_v1.json`` produces a record that imports with
``stats = None`` and a warning, which is exactly the silent degradation these
tests exist to catch.
"""

import json
import logging
import shutil
import zipfile
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.reference.adapters import ADAPTERS, detect, foundry, get_adapter
from app.reference.adapters.base import AdapterError, NormalizedRecord, PackMeta
from app.reference.adapters.foundry import FoundryAdapter
from app.services import game_system_service
from tests.stat_values import validate_stats_values

FIXTURES = Path(__file__).parent / "fixtures" / "reference" / "foundry"
PF2E_PACK = FIXTURES / "pf2e-invented-pack"
DND5E_PACK = FIXTURES / "dnd5e-invented-pack"
MALFORMED_PACK = FIXTURES / "malformed-pack"
UNKNOWN_PACK = FIXTURES / "unknown-system-pack"

adapter = FoundryAdapter()


# ── helpers ─────────────────────────────────────────────────────────────────


def read_all(path: Path, **kwargs) -> tuple[PackMeta, list[NormalizedRecord]]:
    meta, records = adapter.read(path, **kwargs)
    return meta, list(records)


def by_name(records: list[NormalizedRecord]) -> dict[str, NormalizedRecord]:
    return {record.name: record for record in records}


def zip_of(folder: Path, destination: Path) -> Path:
    """Zip *folder* the way a Foundry pack arrives: nested under a directory."""
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for source in sorted(folder.glob("*.json")):
            archive.write(source, arcname=f"packs/invented/{source.name}")
    return destination


def array_of(folder: Path, destination: Path) -> Path:
    documents = [
        json.loads(source.read_text(encoding="utf-8"))
        for source in sorted(folder.glob("*.json"))
    ]
    destination.write_text(json.dumps(documents), encoding="utf-8")
    return destination


def shape(record: NormalizedRecord) -> tuple:
    """Everything about a record except where in the container it came from."""
    return (
        record.kind,
        record.slug,
        record.name,
        record.level,
        record.traits,
        record.summary,
        record.body_md,
        record.stats,
        record.extra,
        record.visibility,
        record.source_ref.get("id"),
        record.licence,
    )


# ── registration ────────────────────────────────────────────────────────────


def test_the_adapter_is_registered():
    assert ADAPTERS["foundry"] is foundry.adapter
    assert get_adapter("foundry").format_id == "foundry"
    assert isinstance(foundry.adapter, FoundryAdapter)


def test_detect_routes_a_foundry_zip_here_not_to_the_native_reader(tmp_path):
    """A zip of documents must not be claimed by the adapter asked first."""
    archive = zip_of(PF2E_PACK, tmp_path / "invented.zip")
    chosen = detect("invented.zip", archive.read_bytes()[:512])
    assert chosen is not None
    assert chosen.format_id == "foundry"


# ── sniff ───────────────────────────────────────────────────────────────────


def test_sniff_accepts_a_foundry_document():
    head = (PF2E_PACK / "bramblewisp-stalker.json").read_bytes()[:2048]
    assert adapter.sniff("bramblewisp-stalker.json", head) is True


def test_sniff_accepts_a_document_from_an_unknown_system():
    head = (UNKNOWN_PACK / "tessellated-adversary.json").read_bytes()
    assert adapter.sniff("tessellated-adversary.json", head) is True


def test_sniff_accepts_a_zip_of_documents(tmp_path):
    archive = zip_of(PF2E_PACK, tmp_path / "invented.zip")
    assert adapter.sniff("invented.zip", archive.read_bytes()) is True


def test_sniff_accepts_a_zip_from_its_head_alone(tmp_path):
    """The central directory lives at the *end*; only the head is available."""
    archive = zip_of(PF2E_PACK, tmp_path / "invented.zip")
    head = archive.read_bytes()[:256]
    assert adapter.sniff("invented.zip", head) is True


def test_sniff_rejects_json_without_a_system_block():
    head = json.dumps(
        {"_meta": {"sources": []}, "monster": [{"name": "Invented Thing"}]}
    ).encode()
    assert adapter.sniff("homebrew.json", head) is False


def test_sniff_rejects_a_non_json_extension():
    head = (PF2E_PACK / "snarl-touched.json").read_bytes()
    assert adapter.sniff("notes.txt", head) is False


@pytest.mark.parametrize(
    "filename, head",
    [
        ("broken.json", b"\xff\xfe\x00not json at all"),
        ("empty.json", b""),
        ("nope.zip", b"PK\x03\x04truncated"),
        ("", b"{}"),
    ],
)
def test_sniff_never_raises(filename, head):
    assert adapter.sniff(filename, head) in (True, False)


# ── pack metadata and system inference ──────────────────────────────────────


def test_pf2e_folder_reads_as_a_pf2e_pack():
    meta, records = read_all(PF2E_PACK)
    assert meta.key == "pf2e-invented-pack"
    assert meta.name == "Pf2e Invented Pack"
    assert meta.system_key == "pf2e"
    assert meta.source_format == "foundry"
    assert meta.language == "en"
    assert meta.extra["container"] == "directory"
    # 4 documents + a two-page journal.
    assert meta.extra["documents"] == 5
    assert len(records) == 6


def test_a_pack_inside_a_hidden_folder_is_read(tmp_path):
    """Only a hidden file or folder inside the pack is skipped."""
    pack = tmp_path / ".cache" / "pack"
    shutil.copytree(PF2E_PACK, pack)
    (pack / ".git").mkdir()
    (pack / ".git" / "broken.json").write_text("not json")
    assert [name for name, _ in foundry._iter_documents(pack)] == sorted(
        p.relative_to(PF2E_PACK).as_posix() for p in PF2E_PACK.rglob("*.json")
    )


def test_pack_licence_is_the_most_common_record_licence():
    meta, _ = read_all(PF2E_PACK)
    assert meta.licence is not None
    assert meta.licence.id == "orc"
    assert meta.licence.name == "ORC License"
    assert meta.licence.redistributable is True
    # Two of the four ORC records name the Bestiary; the vote picks it.
    assert meta.licence.notice == "Invented Bestiary of the Tangle"


def test_dnd5e_folder_reads_as_a_dnd5e_pack():
    meta, records = read_all(DND5E_PACK)
    assert meta.system_key == "dnd5e"
    assert meta.licence is not None
    assert meta.licence.id == "ogl-1.0a"
    assert meta.licence.redistributable is True
    assert len(records) == 2


def test_system_hint_overrides_the_inferred_system():
    """An explicit hint wins: the importer asked, the shapes only guessed."""
    meta, records = read_all(PF2E_PACK, system_hint="dnd5e")
    assert meta.system_key == "dnd5e"
    assert meta.extra["detected_systems"] == {"pf2e": 4}
    creature = by_name(records)["Bramblewisp Stalker"]
    # Read through the wrong map only what the two systems genuinely share
    # survives (AC and HP live at the same path and mean the same thing). The
    # pf2e-shaped fields — modifiers under `.mod`, the creature level, the
    # nested size — are absent rather than silently mis-read as 5e scores.
    assert creature.stats["system"] == "dnd5e"
    assert creature.stats["values"] == {"armor_class": 21, "hit_points": 58}
    assert creature.level is None
    assert creature.traits == []


def test_unknown_system_pack_has_no_system_key():
    meta, _ = read_all(UNKNOWN_PACK)
    assert meta.system_key is None
    # A pack that declares nothing gets licence=None rather than an invented
    # "unknown" Licence — the import pipeline stores it as a null jsonb, so it
    # must not assume the dataclass is always present.
    assert meta.licence is None
    assert meta.extra["detected_systems"] == {}


# ── warnings the pipeline reads after draining ──────────────────────────────


def test_a_clean_pack_warns_about_nothing():
    meta, records = adapter.read(PF2E_PACK)
    list(records)
    assert meta.extra["warnings"] == []


def test_an_unidentifiable_system_is_warned_about():
    meta, _ = read_all(UNKNOWN_PACK)
    assert any(
        "No Foundry game system could be identified" in warning
        for warning in meta.extra["warnings"]
    )


def test_a_hint_that_contradicts_the_documents_is_warned_about():
    meta, _ = read_all(PF2E_PACK, system_hint="dnd5e")
    assert any("look like pf2e" in warning for warning in meta.extra["warnings"])


def test_a_mixed_pack_is_warned_about(tmp_path):
    mixed = tmp_path / "mixed-pack"
    mixed.mkdir()
    for source in list(PF2E_PACK.glob("*.json")) + list(DND5E_PACK.glob("*.json")):
        (mixed / source.name).write_bytes(source.read_bytes())
    meta, _ = read_all(mixed)
    assert meta.system_key == "pf2e"  # 4 documents to 2
    assert any("mixes game systems" in warning for warning in meta.extra["warnings"])


def test_the_iterator_appends_its_own_warnings_to_the_same_list(tmp_path):
    """The list on `meta.extra` is the one the generator holds, so a warning
    raised while mapping the last document is still visible afterwards."""
    path = tmp_path / "nameless.json"
    path.write_text(
        json.dumps(
            [
                {
                    "_id": "invnameless0001",
                    "type": "npc",
                    "system": {"details": {"publication": {"license": "ORC"}}},
                },
                {
                    "_id": "invjournal00001",
                    "name": "Invented Journal",
                    "pages": [{"name": "Page", "type": "text", "text": {}}, 7],
                },
            ]
        ),
        encoding="utf-8",
    )
    meta, records = adapter.read(path)
    assert meta.extra["warnings"] == []  # nothing known until it is drained

    drained = list(records)
    assert [record.name for record in drained] == ["Untitled", "Page"]
    assert meta.extra["warnings"] == [
        "'nameless.json' has no name; imported as 'Untitled'.",
        "'nameless.json' page 2 is not an object; it was skipped.",
    ]


def test_the_warning_list_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(foundry, "MAX_WARNINGS", 3)
    path = tmp_path / "nameless.json"
    path.write_text(
        json.dumps(
            [
                {
                    "_id": f"invnameless{n:04d}",
                    "system": {"details": {"publication": {"license": "ORC"}}},
                }
                for n in range(20)
            ]
        ),
        encoding="utf-8",
    )
    meta, records = adapter.read(path)
    list(records)
    warnings = meta.extra["warnings"]
    assert len(warnings) == 4
    assert warnings[-1] == "More than 3 warnings; the rest were not listed."


# ── pf2e records ────────────────────────────────────────────────────────────


def test_pf2e_creature_maps_to_a_creature_record():
    _, records = read_all(PF2E_PACK)
    creature = by_name(records)["Bramblewisp Stalker"]

    assert creature.kind == "creature"
    assert creature.slug == "bramblewisp-stalker"
    assert creature.level == 4.0
    assert creature.traits == ["fey", "plant", "uncommon"]
    assert creature.visibility == "members"
    assert creature.source_ref == {
        "format": "foundry",
        "id": "invpf2ecreature01",
        "path": "bramblewisp-stalker.json",
    }
    assert creature.licence is not None
    assert creature.licence.id == "orc"
    assert creature.licence.notice == "Invented Bestiary of the Tangle"
    assert creature.summary.startswith("Bramblewisp stalkers grow in the seams")
    assert len(creature.summary) <= 200


def test_pf2e_creature_stats_use_the_schema_field_keys():
    _, records = read_all(PF2E_PACK)
    creature = by_name(records)["Bramblewisp Stalker"]

    assert creature.stats == {
        "system": "pf2e",
        "schema_version": 1,
        "values": {
            "armor_class": 21,
            "hit_points": 58,
            "creature_level": 4,
            "perception": 11,
            "speed": "25 feet, fly 30 feet",
            "size": "Small",
            "strength": 2,
            "dexterity": 5,
            "constitution": 3,
            "intelligence": 0,
            "wisdom": 4,
            "charisma": 1,
        },
    }


def test_pf2e_creature_body_carries_the_embedded_items():
    _, records = read_all(PF2E_PACK)
    body = by_name(records)["Bramblewisp Stalker"].body_md

    assert body.startswith("Bramblewisp stalkers grow in the seams")
    assert "## Strikes" in body
    assert "**Thorn Lash** +13, damage 1d8+6 piercing plus 1d6 bleed" in body
    assert "## Abilities" in body
    assert "**Bramble Veil** (reaction)" in body
    assert "**Trigger** A creature the stalker can see" in body
    assert "## Spells" in body
    assert "**Veil of Brackish Light** (rank 2)" in body
    # A "lore" item is a skill, not a stat-block entry: no section of its own.
    assert "Hedgecraft" not in body


def test_pf2e_creature_body_carries_the_stat_block():
    """Saves, skills, senses, languages and IWR reach the reader.

    They have no schema field, so before this they survived only inside
    `extra["system"]` — which nothing renders — and a GM looking up an
    imported creature saw its strikes but not what it was immune to.
    """
    _, records = read_all(PF2E_PACK)
    body = by_name(records)["Bramblewisp Stalker"].body_md

    assert "## Statistics" in body
    assert "**Perception** +11; low-light vision, scent (imprecise) 30 feet" in body
    assert "**Languages** Sylvan" in body
    assert "**Skills** Acrobatics +12, Nature +8, Stealth +14" in body

    assert "## Defenses" in body
    assert (
        "**AC** 21; Fort +12, Ref +14, Will +9 (+2 against sleep) "
        "(+1 status to all saves against fire)" in body
    )
    assert (
        "**HP** 58; Immunities sleep; Weaknesses fire 5; "
        "Resistances piercing 5 (except cold iron)" in body
    )
    # The stat block comes before the strikes, as it does in the book.
    assert (
        body.index("## Statistics")
        < body.index("## Defenses")
        < body.index("## Strikes")
    )


def test_pf2e_creature_body_is_sanitised_and_de_enriched():
    _, records = read_all(PF2E_PACK)
    body = by_name(records)["Bramblewisp Stalker"].body_md

    assert "<script" not in body
    assert "alert(" not in body
    assert "not a spell component" not in body
    # @UUID[...]{Concealed} keeps the label a reader needs and drops the link.
    assert "Concealed until the start of its next turn" in body
    assert "@UUID" not in body
    assert "Compendium." not in body


def test_pf2e_enrichers_read_as_prose_in_a_real_description():
    _, records = read_all(PF2E_PACK)
    body = by_name(records)["Bramblewisp Stalker"].body_md

    assert "Thorns fill a 30-foot emanation." in body
    assert "attempts a DC 26 basic Fortitude save" in body
    assert "taking 4d6 piercing on a failure" in body
    assert "rolls a DC 11 flat check first" in body
    assert "strike at +17" in body
    assert "@" not in body
    assert "[[" not in body


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("@Check[fortitude|dc:26|basic:true]", "DC 26 basic Fortitude"),
        ("@Check[type:will|dc:22]", "DC 22 Will"),
        ("@Check[flat|dc:11]", "DC 11 flat check"),
        ("@Check[reflex]", "Reflex"),
        ("@Template[emanation|distance:30]", "30-foot emanation"),
        ("@Template[burst]", "burst"),
        ("@Damage[(4d6)[fire]]", "4d6 fire"),
        ("@Damage[2d10+9[slashing]]", "2d10+9 slashing"),
        ("@Healing[2d8]", "2d8"),
        ("@UUID[Compendium.pf2e.conditionitems.Item.Off-Guard]", "Off Guard"),
        ("@UUID[Compendium.pf2e.anything.Item.X]{Dazzled}", "Dazzled"),
        ("[[/r 1d20+17]]{+17}", "+17"),
        ("[[/r 2d6+4]]", "2d6+4"),
        ("[[/br 1d4 #persistent fire]]", "1d4"),
        ("@Unknown[something|else:1]", "something"),
        ("@Check[unterminated", "@Check[unterminated"),
    ],
)
def test_each_enricher_form_reads_as_prose(source, expected):
    """PF2e ability text is mostly enrichers, so rendering them as their own
    arguments — "fortitude, dc:26, basic:true" — turns every stat block into
    something that reads like a config file."""
    assert foundry._strip_enrichers(source) == expected


def test_pf2e_creature_extra_keeps_the_unmapped_source():
    _, records = read_all(PF2E_PACK)
    extra = by_name(records)["Bramblewisp Stalker"].extra

    assert extra["foundry_type"] == "npc"
    assert extra["publication"]["license"] == "ORC"
    assert extra["publication"]["remaster"] is True
    assert extra["traits"]["rarity"] == "uncommon"
    assert extra["img"].endswith("npc.svg")
    # The unmapped sub-blocks survive for export; the description does not get
    # stored twice.
    assert extra["system"]["details"]["languages"] == {"value": ["sylvan"]}
    assert extra["system"]["resources"]["focus"] == {"value": 0, "max": 0}
    assert "publication" not in extra["system"]


def test_pf2e_actor_declares_its_licence_under_details():
    """An actor keeps `publication` at ``system.details.publication``; only an
    item keeps it at the top of ``system``. Reading just the item shape leaves
    every creature in a Monster Core-style pack with no licence, which is the
    one field a content pack cannot afford to lose."""
    _, records = read_all(PF2E_PACK)
    warden = by_name(records)["Cairnlight Warden"]

    assert warden.kind == "creature"
    assert warden.level == 6.0
    assert warden.licence is not None
    assert warden.licence.id == "orc"
    assert warden.licence.name == "ORC License"
    assert warden.licence.redistributable is True
    assert warden.licence.notice == "Invented Codex of Standing Stones"
    assert warden.extra["publication"]["license"] == "ORC"


def test_pf2e_actor_publication_under_details_is_pf2e_evidence(tmp_path):
    """The same block is also what identifies the system, so a bare actor with
    no other pf2e-shaped field is still recognised."""
    path = tmp_path / "bare.json"
    path.write_text(
        json.dumps(
            {
                "_id": "invbareactor001",
                "name": "Bare Warden",
                "type": "npc",
                "system": {
                    "details": {"publication": {"title": "Invented", "license": "ORC"}}
                },
            }
        ),
        encoding="utf-8",
    )
    meta, records = read_all(path)
    assert meta.system_key == "pf2e"
    assert records[0].licence.id == "orc"


def test_pf2e_actor_stats_survive_the_details_shaped_document():
    _, records = read_all(PF2E_PACK)
    warden = by_name(records)["Cairnlight Warden"]

    assert warden.stats["values"]["armor_class"] == 23
    assert warden.stats["values"]["creature_level"] == 6
    assert warden.stats["values"]["size"] == "Medium"
    assert warden.stats["values"]["intelligence"] == -2
    assert warden.stats["values"]["speed"] == "20 feet"
    # No embedded items, so no Strikes — but the stat block is built from the
    # actor itself and does not depend on `items[]` being there.
    assert "## Strikes" not in warden.body_md
    assert "## Statistics" in warden.body_md
    assert "**Perception** +14; tremorsense" in warden.body_md
    # Nothing invented for what the fixture does not carry: no saves, no
    # skills and no languages means no rows for them.
    assert "**Skills**" not in warden.body_md
    assert "**Languages**" not in warden.body_md
    assert "**AC** 23" in warden.body_md


def test_pf2e_condition_maps_to_a_condition_record():
    _, records = read_all(PF2E_PACK)
    condition = by_name(records)["Snarl-Touched"]

    assert condition.kind == "condition"
    assert condition.slug == "snarl-touched"
    assert condition.level is None
    assert condition.stats is None
    # "common" is the unmarked default in PF2e, so it is not indexed as a trait.
    assert condition.traits == ["mental"]
    assert "status penalty" in condition.body_md
    # `*` not `-`: the bullet character is markdownify's default and belongs to
    # `app.reference.sanitize`, which every adapter's text now goes through.
    assert "* The condition ends when you spend a full minute" in condition.body_md


def test_pf2e_spell_maps_to_a_spell_record_with_a_rank():
    _, records = read_all(PF2E_PACK)
    spell = by_name(records)["Veil of Brackish Light"]

    assert spell.kind == "spell"
    assert spell.level == 3.0
    assert spell.traits == ["illusion", "light", "visual", "uncommon"]
    assert spell.stats is None
    # `@Check[type:will|dc:22]` — the pre-remaster spelling, with the statistic
    # written as `type:will`.
    assert "must attempt a DC 22 Will save" in spell.body_md
    assert "@Check" not in spell.body_md
    assert spell.extra["system"]["range"] == {"value": "30 feet"}


def test_journal_yields_one_record_per_page():
    _, records = read_all(PF2E_PACK)
    pages = [record for record in records if record.kind == "rule"]

    assert [page.name for page in pages] == [
        "Bargains and Boons",
        "Tokens of Safe Passage",
    ]
    assert [page.slug for page in pages] == [
        "rules-of-the-tangle-court-bargains-and-boons",
        "rules-of-the-tangle-court-tokens-of-safe-passage",
    ]
    first = pages[0]
    assert first.stats is None
    assert first.level is None
    assert first.extra["journal"] == "Rules of the Tangle Court"
    assert first.source_ref["id"] == "invpf2epage0001"
    assert first.source_ref["parent_id"] == "invpf2ejournal01"
    assert "## Bargains" in first.body_md
    assert "binds until both parties have eaten" in first.body_md


# ── dnd5e records ───────────────────────────────────────────────────────────


def test_dnd5e_creature_maps_to_a_creature_record():
    _, records = read_all(DND5E_PACK)
    creature = by_name(records)["Hollowvane Sentinel"]

    assert creature.kind == "creature"
    assert creature.slug == "hollowvane-sentinel"
    assert creature.level == 5.0
    assert creature.traits == ["construct", "weathervane"]
    assert creature.licence is not None
    assert creature.licence.id == "ogl-1.0a"
    assert creature.licence.notice == "Invented Almanac of Quiet Hours"


def test_dnd5e_creature_stats_use_the_schema_field_keys():
    _, records = read_all(DND5E_PACK)
    creature = by_name(records)["Hollowvane Sentinel"]

    assert creature.stats == {
        "system": "dnd5e",
        "schema_version": 1,
        "values": {
            # `attributes.ac.value` is absent on this actor; `.flat` is the
            # fallback the 5e system writes for a natural-armour NPC.
            "armor_class": 16,
            "hit_points": 97,
            "speed": "30 ft., climb 20 ft.",
            "challenge_rating": "5",
            "size": "Large",
            "creature_type": "Construct",
            "strength": 18,
            "dexterity": 9,
            "constitution": 16,
            "intelligence": 5,
            "wisdom": 12,
            "charisma": 6,
        },
    }


def test_dnd5e_creature_body_carries_the_embedded_items():
    _, records = read_all(DND5E_PACK)
    body = by_name(records)["Hollowvane Sentinel"].body_md

    assert body.startswith("A sentinel is a rooftop weathervane")
    assert "## Attacks" in body
    assert "**Vane Slam** +8, damage 2d8 + 4 bludgeoning plus 1d6 cold" in body
    assert "## Features" in body
    assert "**Rattling Hum** (reaction)" in body
    assert "## Spells" in body
    assert "**Lantern of Quiet Hours** (level 2)" in body


def test_dnd5e_creature_body_carries_the_stat_block():
    _, records = read_all(DND5E_PACK)
    body = by_name(records)["Hollowvane Sentinel"].body_md

    assert "## Statistics" in body
    assert (
        "**Senses** darkvision 60 ft., tremorsense 30 ft., "
        "cannot see through its own vanes" in body
    )
    assert "**Languages** understands the tongue of its builder" in body

    assert "## Defenses" in body
    assert "**Damage Immunities** poison" in body
    assert "**Damage Resistances** bludgeoning (bypassed by adamantine)" in body
    assert "**Damage Vulnerabilities** thunder" in body
    assert "**Condition Immunities** exhaustion, frightened" in body


def test_dnd5e_proficiencies_are_named_as_proficiencies():
    """The 5e system stores `proficient: 1` and a skill's 0/1/2 multiplier, not
    the computed bonus. Printing "Dexterity +5" would mean deriving the
    proficiency bonus from the challenge rating — a number the file does not
    contain — so the rows say what they actually know."""
    _, records = read_all(DND5E_PACK)
    body = by_name(records)["Hollowvane Sentinel"].body_md

    assert "**Save Proficiencies** Constitution, Wisdom" in body
    assert "**Skill Proficiencies** Perception, Stealth (expertise)" in body


def test_dnd5e_spell_maps_to_a_spell_record():
    _, records = read_all(DND5E_PACK)
    spell = by_name(records)["Lantern of Quiet Hours"]

    assert spell.kind == "spell"
    assert spell.traits == ["evocation"]
    # A 5e spell level is not a challenge rating, so it does not fill `level`:
    # the search filter is one number and mixing the two axes makes it lie.
    assert spell.level is None
    assert spell.stats is None
    assert "casts no shadow the caster can see" in spell.body_md


# ── the unknown system ──────────────────────────────────────────────────────


def test_unknown_system_imports_as_text_keeping_the_raw_system_block():
    _, records = read_all(UNKNOWN_PACK)
    assert len(records) == 1
    record = records[0]

    assert record.kind == "other"
    assert record.name == "Tessellated Adversary"
    assert record.slug == "tessellated-adversary"
    assert record.level is None
    assert record.stats is None
    assert record.licence is None
    assert "assembled from the reflections" in record.body_md

    raw = json.loads(
        (UNKNOWN_PACK / "tessellated-adversary.json").read_text(encoding="utf-8")
    )
    assert record.extra["system"] == raw["system"]
    assert record.extra["foundry_type"] == "adversary"


# ── stats validate against the real, active schemas ─────────────────────────


async def test_pf2e_creature_stats_pass_the_active_schema(db: AsyncSession):
    await game_system_service.ensure_builtin_schemas(db)
    schema = await game_system_service.get_active_schema(
        db, game_system_service.PF2E_SYSTEM_ID
    )
    assert schema is not None

    _, records = read_all(PF2E_PACK)
    creature = by_name(records)["Bramblewisp Stalker"]
    assert creature.stats["schema_version"] == schema.version
    validate_stats_values(schema.definition, "creature", creature.stats["values"])


async def test_dnd5e_creature_stats_pass_the_active_schema(db: AsyncSession):
    await game_system_service.ensure_builtin_schemas(db)
    schema = await game_system_service.get_active_schema(
        db, game_system_service.DND5E_SYSTEM_ID
    )
    assert schema is not None

    _, records = read_all(DND5E_PACK)
    creature = by_name(records)["Hollowvane Sentinel"]
    assert creature.stats["schema_version"] == schema.version
    validate_stats_values(schema.definition, "creature", creature.stats["values"])


# ── containers: folder, zip and array agree ─────────────────────────────────


def test_zip_and_array_yield_the_same_records_as_the_folder(tmp_path):
    _, from_folder = read_all(PF2E_PACK)
    _, from_zip = read_all(zip_of(PF2E_PACK, tmp_path / "pf2e-invented-pack.zip"))
    _, from_array = read_all(array_of(PF2E_PACK, tmp_path / "pf2e-invented-pack.json"))

    assert [shape(record) for record in from_zip] == [
        shape(record) for record in from_folder
    ]
    assert [shape(record) for record in from_array] == [
        shape(record) for record in from_folder
    ]


def test_every_container_shape_gives_the_same_pack_key(tmp_path):
    folder_meta, _ = adapter.read(PF2E_PACK)
    zip_meta, _ = adapter.read(zip_of(PF2E_PACK, tmp_path / "pf2e-invented-pack.zip"))
    array_meta, _ = adapter.read(
        array_of(PF2E_PACK, tmp_path / "pf2e-invented-pack.json")
    )

    assert folder_meta.key == zip_meta.key == array_meta.key == "pf2e-invented-pack"
    assert zip_meta.extra["container"] == "zip"
    assert array_meta.extra["container"] == "file"
    assert zip_meta.system_key == array_meta.system_key == "pf2e"


def test_source_ref_path_points_back_into_the_container(tmp_path):
    _, from_zip = read_all(zip_of(PF2E_PACK, tmp_path / "pf2e-invented-pack.zip"))
    creature = by_name(from_zip)["Bramblewisp Stalker"]
    assert creature.source_ref["path"] == "packs/invented/bramblewisp-stalker.json"


def test_a_single_document_file_reads_as_a_one_record_pack():
    meta, records = read_all(PF2E_PACK / "veil-of-brackish-light.json")
    assert meta.key == "veil-of-brackish-light"
    assert meta.system_key == "pf2e"
    assert [record.name for record in records] == ["Veil of Brackish Light"]


def test_records_are_yielded_lazily():
    """The contract says lazily; a materialised list would break large packs."""
    _, records = adapter.read(PF2E_PACK)
    assert not isinstance(records, list)
    assert next(iter(records)).name == "Bramblewisp Stalker"


# ── malformed input ─────────────────────────────────────────────────────────


def test_malformed_document_raises_an_actionable_adapter_error():
    with pytest.raises(AdapterError) as caught:
        read_all(MALFORMED_PACK)
    message = str(caught.value)
    assert "half-a-document.json" in message
    assert "not valid JSON" in message
    assert "line" in message


def test_malformed_document_fails_before_any_record_is_yielded():
    """`read` itself raises, so the pipeline never writes a half pack."""
    with pytest.raises(AdapterError):
        adapter.read(MALFORMED_PACK / "half-a-document.json")


def test_a_folder_without_json_raises(tmp_path):
    (tmp_path / "empty-pack").mkdir()
    (tmp_path / "empty-pack" / "readme.md").write_text("nothing here", encoding="utf-8")
    with pytest.raises(AdapterError) as caught:
        read_all(tmp_path / "empty-pack")
    assert "No .json files" in str(caught.value)


def test_a_json_scalar_is_not_a_document(tmp_path):
    path = tmp_path / "scalar.json"
    path.write_text("42", encoding="utf-8")
    with pytest.raises(AdapterError) as caught:
        read_all(path)
    assert "not a Foundry document" in str(caught.value)


def test_an_array_of_scalars_names_the_offending_entry(tmp_path):
    path = tmp_path / "mixed.json"
    path.write_text(json.dumps([{"name": "ok", "system": {}}, 7]), encoding="utf-8")
    with pytest.raises(AdapterError) as caught:
        read_all(path)
    assert "entry 1" in str(caught.value)


def test_a_file_named_zip_that_is_not_a_zip_raises(tmp_path):
    path = tmp_path / "pack.zip"
    path.write_bytes(b"not really an archive")
    with pytest.raises(AdapterError) as caught:
        read_all(path)
    assert "not a readable zip archive" in str(caught.value)


def test_a_zip_without_json_entries_raises(tmp_path):
    path = tmp_path / "pack.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("readme.md", "nothing here")
    with pytest.raises(AdapterError) as caught:
        read_all(path)
    assert "no .json files" in str(caught.value)


def test_a_missing_path_raises():
    with pytest.raises(AdapterError) as caught:
        read_all(FIXTURES / "no-such-pack")
    assert "does not exist" in str(caught.value)


def test_an_oversized_zip_entry_is_refused_before_it_is_decompressed(
    tmp_path, monkeypatch
):
    """A 50 MiB upload can still expand without bound, so the size the archive
    *declares* is checked before anything is read. The read is bounded too, and
    this passes on either guard: it does not tell them apart."""
    archive_path = zip_of(PF2E_PACK, tmp_path / "pf2e-invented-pack.zip")
    monkeypatch.setattr(foundry, "_MAX_ENTRY_BYTES", 32)
    with pytest.raises(AdapterError) as caught:
        read_all(archive_path)
    assert "limit for a single document file" in str(caught.value)


# ── #781: no library text in the message, the cause is logged ───────────────


def test_a_zip_that_will_not_open_names_no_library_and_logs_the_cause(
    tmp_path, monkeypatch, caplog
):
    """`zipfile.ZipFile()` failing after `is_zipfile()` said yes is rare in
    practice (truncation between the two checks, a damaged central
    directory) but the message still must not be `zipfile`'s own."""
    archive_path = zip_of(PF2E_PACK, tmp_path / "pf2e-invented-pack.zip")

    def _raise(*_args, **_kwargs):
        raise zipfile.BadZipFile("Bad magic number for central directory")

    monkeypatch.setattr(foundry.zipfile, "ZipFile", _raise)
    with caplog.at_level(logging.WARNING, logger="app.reference.adapters.foundry"):
        with pytest.raises(AdapterError) as caught:
            list(foundry._iter_zip_documents(archive_path))

    message = str(caught.value)
    assert "BadZipFile" not in message
    assert "magic number" not in message
    assert archive_path.name in message
    assert any(archive_path.name in r.getMessage() for r in caplog.records)


def test_an_entry_that_will_not_read_names_no_library_and_logs_the_cause(
    tmp_path, monkeypatch, caplog
):
    """A CRC failure or a truncated read on one entry inside an otherwise
    openable zip — `zipfile`/`OSError`/`EOFError`'s own text must not reach
    the importer either."""
    archive_path = zip_of(PF2E_PACK, tmp_path / "pf2e-invented-pack.zip")

    real_zipfile = zipfile.ZipFile

    class _BadEntry:
        def __init__(self, real):
            self._real = real

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

        def read(self, *_args, **_kwargs):
            raise zipfile.BadZipFile("Bad CRC-32 for file 'packs/invented/x.json'")

    class _Archive(real_zipfile):
        def open(self, *args, **kwargs):
            return _BadEntry(self)

    monkeypatch.setattr(foundry.zipfile, "ZipFile", _Archive)
    with caplog.at_level(logging.WARNING, logger="app.reference.adapters.foundry"):
        with pytest.raises(AdapterError) as caught:
            list(foundry._iter_zip_documents(archive_path))

    message = str(caught.value)
    assert "BadZipFile" not in message
    assert "CRC" not in message
    assert any("could not be read" in r.getMessage() for r in caplog.records)


# ── What Foundry shows only to the GM (#1737) ─────────────────────────────────

LEFT_OUT = "Foundry shows only to the GM"


def _read_one(tmp_path, source: Path, change):
    document = json.loads(source.read_text(encoding="utf-8"))
    change(document)
    path = tmp_path / "one.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    meta, (record,) = read_all(path)
    told = [w for w in meta.extra.get("warnings", []) if LEFT_OUT in w]
    return record, told


def _sentinel(tmp_path, biography: str):
    def change(document):
        document["system"]["details"]["biography"]["value"] = biography

    return _read_one(tmp_path, DND5E_PACK / "hollowvane-sentinel.json", change)


def test_an_unrevealed_secret_is_left_out_with_a_warning(tmp_path):
    record, told = _sentinel(
        tmp_path,
        '<p>A quiet weathervane.</p><section class="secret" id="secret-abc">'
        "<p>It is secretly the mayor.</p></section>"
        '<section class="secret"><p>It hates rain.</p></section>',
    )
    assert "A quiet weathervane." in record.body_md
    assert "mayor" not in record.body_md and "rain" not in record.body_md
    assert "mayor" not in (record.summary or "")
    (warning,) = told
    assert warning.startswith("2 blocks")


def test_a_secret_the_gm_has_revealed_is_kept(tmp_path):
    record, told = _sentinel(
        tmp_path, '<section class="secret revealed"><p>It is the mayor.</p></section>'
    )
    assert "It is the mayor." in record.body_md
    assert told == []


def test_marked_text_nested_too_deep_to_read_is_left_out_whole(tmp_path):
    record, told = _sentinel(
        tmp_path,
        "<div>" * 150
        + '<section class="secret">It is the mayor.</section>'
        + "</div>" * 150,
    )
    assert "mayor" not in record.body_md
    assert len(told) == 1


def test_pf2e_gm_only_text_is_left_out(tmp_path):
    def change(document):
        document["system"]["details"]["publicNotes"] = (
            '<p>A light.</p><p data-visibility="gm">It is secretly the mayor.</p>'
            '<p data-visibility="all">It hums.</p>'
        )

    record, told = _read_one(tmp_path, PF2E_PACK / "cairnlight-warden.json", change)
    assert "A light." in record.body_md and "It hums." in record.body_md
    assert "mayor" not in record.body_md
    (warning,) = told
    assert warning.startswith("1 block ")


SECRET = '<p>Seen.</p><section class="secret"><p>It is the mayor.</p></section>'


@pytest.mark.parametrize(
    "source",
    [
        DND5E_PACK / "hollowvane-sentinel.json",
        PF2E_PACK / "cairnlight-warden.json",
        next(UNKNOWN_PACK.glob("*.json")),
    ],
    ids=["dnd5e", "pf2e", "unknown"],
)
def test_gm_only_text_is_left_out_of_what_is_kept_for_export(tmp_path, source):
    def change(document):
        system = document.setdefault("system", {})
        system["odd"] = {"notes": [{"text": SECRET}]}
        system.setdefault("details", {})["privateNotes"] = "<p>It owes the baron.</p>"
        system["quirk"] = {"value": "Plain.", "gm": "It owes the duke."}
        document["items"] = []

    record, told = _read_one(tmp_path, source, change)
    kept = json.dumps([record.extra, record.fields, record.stats, record.body_md])
    assert "Seen." in kept and "Plain." in kept
    for hidden in ("mayor", "baron", "duke"):
        assert hidden not in kept
    (warning,) = told
    assert warning.startswith("3 blocks")


def test_empty_gm_notes_are_not_counted(tmp_path):
    def change(document):
        document["system"]["details"]["privateNotes"] = "<p></p>"

    _record, told = _read_one(tmp_path, PF2E_PACK / "cairnlight-warden.json", change)
    assert told == []


# ── A dnd5e v4 weapon (#1742) ─────────────────────────────────────────────────


def _dice(number, denomination, kind, **extra) -> dict:
    return {
        "number": number,
        "denomination": denomination,
        "bonus": "",
        "types": [kind],
        **extra,
    }


@pytest.mark.parametrize(
    ("base", "attack", "expected"),
    [
        (_dice(2, 8, "bludgeoning"), {"parts": []}, "2d8 bludgeoning"),
        (
            _dice(2, 8, "bludgeoning"),
            {"parts": [_dice(1, 6, "cold")], "includeBase": True},
            "2d8 bludgeoning plus 1d6 cold",
        ),
        (
            _dice(2, 8, "bludgeoning"),
            {"parts": [_dice(1, 6, "cold")], "includeBase": False},
            "damage 1d6 cold",
        ),
        (
            _dice(2, 8, "bludgeoning", custom={"enabled": True, "formula": "3d4 + 2"}),
            {"parts": []},
            "3d4 + 2 bludgeoning",
        ),
    ],
)
def test_a_v4_weapon_says_its_damage(tmp_path, base, attack, expected):
    def change(document):
        document["items"] = [
            {
                "_id": "w1",
                "name": "Vane Slam",
                "type": "weapon",
                "system": {
                    "damage": {"base": base},
                    "activities": {"a1": {"type": "attack", "damage": attack}},
                    "description": {"value": ""},
                },
            }
        ]

    source = DND5E_PACK / "hollowvane-sentinel.json"
    record, _told = _read_one(tmp_path, source, change)
    assert expected in record.body_md.split("Vane Slam")[1]


def test_a_weapon_takes_its_damage_from_its_attack(tmp_path):
    def change(document):
        document["items"] = [
            {
                "_id": "w1",
                "name": "Vane Slam",
                "type": "weapon",
                "system": {
                    "damage": {"base": _dice(2, 8, "bludgeoning")},
                    "activities": {
                        "a0": {
                            "type": "save",
                            "damage": {"parts": [_dice(9, 9, "acid")]},
                        },
                        "a1": {"type": "attack", "damage": {"parts": []}},
                    },
                    "description": {"value": ""},
                },
            }
        ]

    source = DND5E_PACK / "hollowvane-sentinel.json"
    record, _told = _read_one(tmp_path, source, change)
    said = record.body_md.split("Vane Slam")[1]
    assert "2d8 bludgeoning" in said
    assert "9d9" not in said
