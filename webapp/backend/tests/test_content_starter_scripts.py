"""Tests for the starter-pack build scripts (#553).

The scripts live at the repo root (`scripts/content/`) rather than in the
backend package, so they are loaded here by path. Their fixtures — an Open5e
export and a Foundry pf2e pack tree under
`tests/fixtures/reference/starters/` — are entirely invented, per the fixtures
policy in CLAUDE.md; the licence keys and field names are real because that is
what the scripts filter on, but no published text was copied.

Nothing here touches the network: both scripts take a local `--source`.
"""

import importlib
import json
import sys
import zipfile
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.reference_entry import ReferenceEntry
from app.reference.adapters.open5e import SRD_2024_NOTICE
from app.services import game_system_service
from tests.content_pack_support import AFFIRMED, upload_files
from tests.stat_values import validate_stats_values

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = REPO_ROOT / "scripts" / "content"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

# `import_module` rather than a plain import so the sys.path line above can run
# first without tripping E402.
build_5e_starter = importlib.import_module("build_5e_starter")
build_pf2e_starter = importlib.import_module("build_pf2e_starter")

STARTERS = Path(__file__).parent / "fixtures" / "reference" / "starters"
OPEN5E_SOURCE = STARTERS / "open5e"
PF2E_SOURCE = STARTERS / "pf2e"

#: Markers planted in the pf2e creature's flavour fields. If either reaches a
#: built pack, the reserved-material rule has been broken.
FLAVOUR_SENTINELS = ("PUBLICFLAVOURSENTINEL", "PRIVATEFLAVOURSENTINEL")

#: Markers planted in the character options' setting prose (lane 11, D203).
SETTING_SENTINELS = ("SETTINGPROSESENTINEL", "RESERVEDNOUNSENTINEL")

#: What the pf2e build keeps from the fixture packs.
PF2E_NAMES = {
    "Emberhollow Stalker",
    "Bewildered",
    "Kindle Cairn",
    "Hedge Warden",
    "Reedfolk",
    "Marsh Reedfolk",
    "Ferryhand",
    "Steady Oar",
    "Harbourmaster",
    "Tallowwood Club",
}


def read_pack(path: Path) -> tuple[dict, list[dict]]:
    with zipfile.ZipFile(path) as archive:
        assert sorted(archive.namelist()) == ["manifest.json", "records.jsonl"]
        manifest = json.loads(archive.read("manifest.json"))
        lines = archive.read("records.jsonl").decode("utf-8").splitlines()
    return manifest, [json.loads(line) for line in lines if line.strip()]


def run(module, source: Path, out: Path, *extra: str) -> int:
    return module.main(["--source", str(source), "--out", str(out), *extra])


@pytest.fixture
def out_dir(tmp_path: Path) -> Path:
    target = tmp_path / "dist"
    target.mkdir()
    return target


# ── build_5e_starter ──────────────────────────────────────────────────────────


#: What the 5e build keeps from the fixture export: the SRD 5.2.1 records.
SRD_2024_NAMES = {
    "Quillmoss Strider",
    "Holding Your Breath",
    "Tallowwood Club",
    "Hedgewarden",
    "Reedfolk",
    "Ferryhand",
    "Steady Oar",
    "Mired",
}


def test_5e_starter_keeps_only_the_srd_5_2_1(out_dir: Path):
    """D203: the SRD 5.2.1 (`srd-2024`) only — the SRD 5.1 goes with the
    third-party documents."""
    out = out_dir / "open5e-srd.qbpack"
    assert run(build_5e_starter, OPEN5E_SOURCE, out, "--pin", "v9.9.9") == 0

    manifest, records = read_pack(out)
    documents = {record["extra"]["document_key"] for record in records}
    assert documents == {"srd-2024"}

    names = {record["name"] for record in records}
    assert names == SRD_2024_NAMES
    # The SRD 5.1 golem and club, the two third-party (`tob`) records, and a
    # condition the SRD 5.2.1 has no text for are gone.
    for gone in (
        "Hollow Tallow Golem",
        "Old Tallowwood Club",
        "Saltglass Revenant",
        "Tidewalking",
        "Dazzleblind",
    ):
        assert gone not in names

    assert manifest["counts"]["records"] == 8
    assert manifest["counts"]["by_kind"] == {
        "ancestry": 1,
        "background": 1,
        "class": 1,
        "condition": 1,
        "creature": 1,
        "feat": 1,
        "item": 1,
        "rule": 1,
    }
    assert manifest["withheld"][0]["count"] == 5
    assert manifest["withheld"][0]["documents"] == {
        "core": 1,
        "srd-2014": 2,
        "tob": 2,
    }


def test_5e_starter_slugs_lose_the_document_prefix(out_dir: Path):
    """One document in the pack, so `srd-2024-` says nothing: a sheet row
    resolves `longsword`, not `srd-2024-longsword`."""
    out = out_dir / "open5e-srd.qbpack"
    assert run(build_5e_starter, OPEN5E_SOURCE, out) == 0
    _, records = read_pack(out)
    slugs = {record["slug"] for record in records}
    assert "tallowwood-club" in slugs
    assert "quillmoss-strider" in slugs
    assert not any(slug.startswith("srd-2024") for slug in slugs)


def test_5e_starter_records_carry_their_fields(out_dir: Path):
    out = out_dir / "open5e-srd.qbpack"
    assert run(build_5e_starter, OPEN5E_SOURCE, out) == 0
    _, records = read_pack(out)
    by_name = {record["name"]: record for record in records}

    assert by_name["Tallowwood Club"]["fields"] == {
        "category": "weapon",
        "cost_cp": 10,
        "weight_lb": 2,
        "weapon": {
            "category": "simple_melee",
            "damage": {"dice": "1d4", "type": "Bludgeoning"},
            "properties": ["light"],
            "mastery": "slow",
        },
    }
    hedgewarden = by_name["Hedgewarden"]["fields"]
    assert hedgewarden["hit_die"] == 10
    assert hedgewarden["saves"] == ["str", "wis"]
    assert hedgewarden["skill_choices"] == {
        "choose": 2,
        "from": ["athletics", "nature", "survival"],
    }
    assert hedgewarden["subclass_level"] == 3
    assert by_name["Reedfolk"]["kind"] == "ancestry"
    assert by_name["Reedfolk"]["fields"]["size"] == "Small"
    assert by_name["Ferryhand"]["fields"]["feat"] == "steady-oar"
    assert by_name["Steady Oar"]["fields"]["category"] == "origin"
    # A condition filed under Open5e's own `core` document, as the SRD 5.2.1
    # words it.
    mired = by_name["Mired"]
    assert mired["kind"] == "condition"
    assert mired["body_md"] == "Your Speed is halved while you stand in deep mud."


def test_the_srd_5_2_1_view_of_a_raw_record():
    keep = {"key": "srd-2024_x", "name": "X", "document__key": "srd-2024"}
    assert build_5e_starter.srd_2024_view(keep) is keep
    assert (
        build_5e_starter.srd_2024_view(
            {"key": "srd-2014_x", "name": "X", "document__key": "srd-2014"}
        )
        is None
    )
    condition = {
        "key": "mired",
        "name": "Mired",
        "document": {"key": "core"},
        "descriptions": [
            {"desc": "Old.", "document": "srd-2014"},
            {"desc": "New.", "document": "srd-2024"},
        ],
    }
    assert build_5e_starter.srd_2024_view(condition) == {
        "key": "srd-2024_mired",
        "name": "Mired",
        "desc": "New.",
        "document__key": "srd-2024",
    }
    condition["descriptions"] = [{"desc": "Old.", "document": "srd-2014"}]
    assert build_5e_starter.srd_2024_view(condition) is None


def test_5e_starter_2014_edition_keeps_only_the_srd_5_1(out_dir: Path):
    """D371: ``--edition 2014`` builds the SRD 5.1 starter, never mixed with
    the 2024 rules, under its own key, name and notice."""
    out = out_dir / "open5e-srd-2014.qbpack"
    assert (
        run(
            build_5e_starter, OPEN5E_SOURCE, out, "--pin", "v9.9.9", "--edition", "2014"
        )
        == 0
    )
    manifest, records = read_pack(out)
    assert {record["extra"]["document_key"] for record in records} == {"srd-2014"}
    by_name = {record["name"]: record for record in records}
    assert set(by_name) == {"Hollow Tallow Golem", "Old Tallowwood Club", "Mired"}
    # The condition takes the SRD 5.1's own description, not the 2024 one.
    assert by_name["Mired"]["body_md"] == "The older SRD's mud."
    assert by_name["Old Tallowwood Club"]["slug"] == "tallowwood-club"

    assert manifest["key"] == "open5e-srd-2014"
    assert manifest["name"] == "D&D 5e SRD 5.1 (2014)"
    assert manifest["source"]["documents"] == ["srd-2014"]
    notice = manifest["licence"]["notice"]
    assert "System Reference Document 5.1" in notice
    assert "5.2.1" not in notice
    assert manifest["withheld"][0]["documents"]["srd-2024"] >= 1


def test_the_srd_5_1_view_of_a_condition():
    condition = {
        "key": "mired",
        "name": "Mired",
        "document": {"key": "core"},
        "descriptions": [
            {"desc": "Old.", "document": "srd-2014"},
            {"desc": "New.", "document": "srd-2024"},
        ],
    }
    assert build_5e_starter.srd_view(condition, "srd-2014") == {
        "key": "srd-2014_mired",
        "name": "Mired",
        "desc": "Old.",
        "document__key": "srd-2014",
    }


def test_the_api_itself_is_a_source():
    assert build_5e_starter.is_api_base("https://api.open5e.com/v2/")
    assert build_5e_starter.is_api_base("https://api.open5e.com/v2")
    assert not build_5e_starter.is_api_base("https://example.test/open5e.zip")
    assert not build_5e_starter.is_api_base("/data/open5e")
    # Items carry their weapon and armour inline; fetching the weapons and
    # armour resources as well would import every one twice.
    assert "weapons" not in build_5e_starter.RESOURCES
    assert "armor" not in build_5e_starter.RESOURCES


def test_5e_starter_manifest_carries_the_srd_attribution(out_dir: Path):
    out = out_dir / "open5e-srd.qbpack"
    assert run(build_5e_starter, OPEN5E_SOURCE, out, "--pin", "v9.9.9") == 0
    manifest, _ = read_pack(out)

    assert manifest["format"] == "questboard-pack"
    assert manifest["format_version"] == 1
    assert manifest["system_key"] == "dnd5e"
    assert manifest["version"] == "v9.9.9"
    assert manifest["publisher"] == "Wizards of the Coast LLC"
    assert manifest["source"]["pin"] == "v9.9.9"
    assert manifest["source"]["documents"] == ["srd-2024"]
    assert manifest["key"] == "open5e-srd"
    assert manifest["name"] == "D&D 5e SRD 5.2.1 (2024)"

    licence = manifest["licence"]
    assert licence["id"] == "cc-by-4.0"
    assert licence["redistributable"] is True
    notice = licence["notice"]
    assert notice == SRD_2024_NOTICE
    for fragment in (
        "System Reference Document 5.2.1",
        "Wizards of the Coast LLC",
        "https://www.dndbeyond.com/srd",
        "Creative Commons Attribution 4.0 International License",
    ):
        assert fragment in notice
    assert "5.1" not in notice


def test_5e_starter_writes_sources_md(out_dir: Path):
    out = out_dir / "open5e-srd.qbpack"
    assert run(build_5e_starter, OPEN5E_SOURCE, out, "--pin", "abc1234") == 0

    sources = (out_dir / "SOURCES.md").read_text(encoding="utf-8")
    assert "`srd-2024`" in sources
    assert "`srd-2014`" not in sources
    assert "abc1234" in sources
    assert "| creature | 1 |" in sources
    assert "| class | 1 |" in sources


def test_5e_starter_is_byte_identical_across_runs(out_dir: Path):
    first = out_dir / "first" / "pack.qbpack"
    second = out_dir / "second" / "pack.qbpack"
    assert run(build_5e_starter, OPEN5E_SOURCE, first, "--pin", "v1") == 0
    assert run(build_5e_starter, OPEN5E_SOURCE, second, "--pin", "v1") == 0
    assert first.read_bytes() == second.read_bytes()


def test_5e_starter_limit_truncates_deterministically(out_dir: Path):
    out = out_dir / "pack.qbpack"
    assert run(build_5e_starter, OPEN5E_SOURCE, out, "--limit", "1") == 0
    _, records = read_pack(out)
    assert len(records) == 1
    # Sorted by (kind, slug, name): "ancestry" is the first kind.
    assert records[0]["name"] == "Reedfolk"


def test_5e_starter_dry_run_writes_nothing(out_dir: Path, capsys):
    out = out_dir / "open5e-srd.qbpack"
    assert run(build_5e_starter, OPEN5E_SOURCE, out, "--dry-run") == 0
    assert not out.exists()
    assert not (out_dir / "SOURCES.md").exists()
    assert "8 records" in capsys.readouterr().out


# ── build_pf2e_starter ────────────────────────────────────────────────────────


def test_pf2e_starter_keeps_only_orc_records(out_dir: Path):
    out = out_dir / "pf2e-orc.qbpack"
    assert run(build_pf2e_starter, PF2E_SOURCE, out, "--pin", "v7.7.7") == 0

    manifest, records = read_pack(out)
    names = {record["name"] for record in records}
    assert names == PF2E_NAMES
    # The OGL creature and lantern are dropped, and so is an ORC feat from a
    # book other than the Player Core (D203: the core only).
    assert "Rimebound Howler" not in names
    assert "Legacy Lantern" not in names
    assert "Marsh Sense" not in names

    assert {record["kind"] for record in records} == {
        "creature",
        "condition",
        "spell",
        "class",
        "ancestry",
        "heritage",
        "background",
        "feat",
        "item",
    }
    assert manifest["counts"]["records"] == 10

    reasons = {item["reason"]: item["count"] for item in manifest["withheld"]}
    assert any('not "ORC"' in reason for reason in reasons)
    assert any("Player Core" in reason for reason in reasons)
    assert any("setting prose" in reason for reason in reasons)
    # Two non-ORC records, one from another book, five setting-prose blocks
    # (four character options by kind, one feat that names a place) and one
    # creature's flavour.
    assert sum(reasons.values()) == 9


def test_pf2e_starter_strips_setting_prose_and_keeps_the_mechanics(out_dir: Path):
    out = out_dir / "pf2e-orc.qbpack"
    assert run(build_pf2e_starter, PF2E_SOURCE, out) == 0
    with zipfile.ZipFile(out) as archive:
        blob = archive.read("records.jsonl").decode("utf-8")
    for sentinel in SETTING_SENTINELS:
        assert sentinel not in blob
    assert "Absalom" not in blob

    _, records = read_pack(out)
    by_name = {record["name"]: record for record in records}
    reedfolk = by_name["Reedfolk"]
    assert reedfolk["kind"] == "ancestry"
    assert reedfolk["body_md"] == ""
    # The summary the description would have given, from the mechanics.
    assert reedfolk["summary"] == "Ancestry: 8 HP, Small, Speed 25 feet"
    assert reedfolk["fields"]["boosts"] == ["dex", "wis", "free"]
    assert reedfolk["fields"]["vision"] == "low-light vision"
    assert by_name["Marsh Reedfolk"]["fields"] == {
        "ancestry": "reedfolk",
        "traits": [],
    }
    assert by_name["Ferryhand"]["fields"]["feat"] == "steady-oar"
    assert by_name["Hedge Warden"]["fields"]["hp"] == 10
    assert by_name["Hedge Warden"]["summary"].startswith("Class: 10 HP per level")
    # A feat whose text names nothing reserved keeps it, in its fields too.
    oar = by_name["Steady Oar"]
    assert oar["fields"]["actions"] == "one"
    assert oar["fields"]["description"].startswith("You row a small boat")
    # One that named a place lost the text but not its numbers.
    harbour = by_name["Harbourmaster"]
    assert "description" not in harbour["fields"]
    assert harbour["fields"]["prerequisites"] == ["expert in Society"]
    club = by_name["Tallowwood Club"]["fields"]
    assert club["weapon"]["damage"] == {"dice": 1, "die": "d6", "type": "bludgeoning"}
    assert club["weapon"]["range"] is None  # thrown-10 is a trait, not a range


def test_the_reserved_material_rules():
    assert build_pf2e_starter.names_reserved_material("A shrine of Iomedae.") == (
        "Iomedae"
    )
    assert build_pf2e_starter.names_reserved_material("A plain shrine.") is None
    assert build_pf2e_starter.is_character_product("feats", "Pathfinder Player Core")
    assert not build_pf2e_starter.is_character_product(
        "feats", "Pathfinder Howl of the Wild"
    )
    # Outside the character packs the ORC filter alone decides.
    assert build_pf2e_starter.is_character_product(
        "pathfinder-monster-core", "Pathfinder Monster Core"
    )

    ancestry = {"type": "ancestry", "system": {"description": {"value": "<p>x</p>"}}}
    assert build_pf2e_starter.strip_setting_prose(ancestry) is True
    assert ancestry["system"]["description"]["value"] == ""
    feat = {"type": "feat", "system": {"description": {"value": "<p>Step.</p>"}}}
    assert build_pf2e_starter.strip_setting_prose(feat) is False
    assert feat["system"]["description"]["value"] == "<p>Step.</p>"


def test_pf2e_starter_finds_the_current_repository_layout(tmp_path: Path):
    """The pf2e repository keeps its compendia at `packs/pf2e/<pack>` now."""
    checkout = tmp_path / "pf2e-v14-dev"
    (checkout / "packs" / "pf2e" / "conditions").mkdir(parents=True)
    assert build_pf2e_starter.find_packs_dir(tmp_path) == checkout / "packs" / "pf2e"
    assert build_pf2e_starter.find_packs_dir(checkout) == checkout / "packs" / "pf2e"


def test_pf2e_starter_drops_creature_flavour_text(out_dir: Path):
    out = out_dir / "pf2e-orc.qbpack"
    assert run(build_pf2e_starter, PF2E_SOURCE, out) == 0

    with zipfile.ZipFile(out) as archive:
        blob = archive.read("records.jsonl").decode("utf-8")
        blob += archive.read("manifest.json").decode("utf-8")
    for sentinel in FLAVOUR_SENTINELS:
        assert sentinel not in blob

    _, records = read_pack(out)
    stalker = next(r for r in records if r["name"] == "Emberhollow Stalker")
    body = stalker["body_md"]

    # The whole stat block survives the flavour cull, in the Foundry adapter's
    # rendering: the book's order, statistics and defences before the strikes.
    assert "## Statistics" in body
    assert "**Perception** +18; darkvision, scent 30 feet" in body
    assert "**Languages** Common, Draconic" in body
    assert "**Skills** Acrobatics +16, Stealth +19" in body
    assert "## Defences" in body
    assert "**AC** 27; Fort +19, Ref +15, Will +17" in body
    assert "**HP** 140; Immunities fire; Weaknesses cold 10" in body
    assert "## Strikes" in body
    assert "**Claw** +20, damage 2d10+8 slashing" in body
    assert "## Abilities" in body
    assert "**Ashen Roar** (two actions)" in body

    # Foundry enrichers read as prose, not as the config lines they are.
    assert "@Check[" not in body
    assert "@UUID[" not in body
    assert "@Template[" not in body
    assert "DC 26 basic Fortitude" in body
    assert "30-foot emanation" in body
    assert "4d6 fire" in body
    assert "Frightened" in body

    # The headline the script supplies, because the paragraph the adapter would
    # have summarised is exactly what the reserved-material rule removes.
    assert stalker["summary"] == "Level 8 creature (beast, fire, uncommon)"
    assert stalker["stats"]["values"]["perception"] == 18


def test_pf2e_starter_manifest_carries_the_orc_notice(out_dir: Path):
    out = out_dir / "pf2e-orc.qbpack"
    assert run(build_pf2e_starter, PF2E_SOURCE, out, "--pin", "v7.7.7") == 0
    manifest, _ = read_pack(out)

    assert manifest["system_key"] == "pf2e"
    assert manifest["publisher"] == "Paizo Inc."
    licence = manifest["licence"]
    assert licence["id"] == "orc"
    assert licence["redistributable"] is True

    notice = licence["notice"]
    assert notice.startswith(build_pf2e_starter.ORC_NOTICE)
    assert "TX 9-307-067" in notice
    # The attribution names the licensor and the products actually included.
    assert "Paizo Inc." in notice
    assert "Pathfinder Monster Core" in notice
    assert "Pathfinder Player Core" in notice
    # …and not the OGL books, or the ORC book outside the Player Core, that
    # were filtered out.
    assert "Invented Legacy Bestiary" not in notice
    assert "Invented Legacy Rulebook" not in notice
    assert "Pathfinder Howl of the Wild" not in notice


def test_pf2e_starter_record_licences_match_the_pack(out_dir: Path):
    out = out_dir / "pf2e-orc.qbpack"
    assert run(build_pf2e_starter, PF2E_SOURCE, out) == 0
    manifest, records = read_pack(out)
    for record in records:
        assert record["licence"] == manifest["licence"]


def test_pf2e_starter_is_byte_identical_across_runs(out_dir: Path):
    first = out_dir / "first" / "pack.qbpack"
    second = out_dir / "second" / "pack.qbpack"
    assert run(build_pf2e_starter, PF2E_SOURCE, first, "--pin", "v1") == 0
    assert run(build_pf2e_starter, PF2E_SOURCE, second, "--pin", "v1") == 0
    assert first.read_bytes() == second.read_bytes()


def test_pf2e_starter_writes_sources_md(out_dir: Path):
    out = out_dir / "pf2e-orc.qbpack"
    assert run(build_pf2e_starter, PF2E_SOURCE, out, "--pin", "v7.7.7") == 0

    sources = (out_dir / "SOURCES.md").read_text(encoding="utf-8")
    assert "`pathfinder-monster-core`" in sources
    assert "- Pathfinder Monster Core" in sources
    assert "TX 9-307-067" in sources
    assert "`classes`" in sources
    for sentinel in FLAVOUR_SENTINELS + SETTING_SENTINELS:
        assert sentinel not in sources


def test_pf2e_starter_dry_run_writes_nothing(out_dir: Path, capsys):
    out = out_dir / "pf2e-orc.qbpack"
    assert run(build_pf2e_starter, PF2E_SOURCE, out, "--dry-run") == 0
    assert not out.exists()
    assert not (out_dir / "SOURCES.md").exists()
    assert "[dry-run]" in capsys.readouterr().out


def test_pf2e_starter_accepts_a_zip_of_the_packs(out_dir: Path, tmp_path: Path):
    archive = tmp_path / "pf2e-packs.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        for path in sorted(PF2E_SOURCE.rglob("*.json")):
            handle.write(path, arcname=str(path.relative_to(PF2E_SOURCE.parent)))
    out = out_dir / "pf2e-orc.qbpack"
    assert run(build_pf2e_starter, archive, out) == 0
    _, records = read_pack(out)
    assert len(records) == len(PF2E_NAMES)


async def test_pf2e_creature_stats_validate_against_the_pf2e_schema(
    db: AsyncSession, out_dir: Path
):
    """The mapping has to satisfy the real validator, not just look right."""
    out = out_dir / "pf2e-orc.qbpack"
    assert run(build_pf2e_starter, PF2E_SOURCE, out) == 0
    _, records = read_pack(out)

    schemas = await game_system_service.ensure_builtin_schemas(db)
    definition = schemas["pf2e"].definition

    creatures = [r for r in records if r["kind"] == "creature"]
    assert creatures
    for creature in creatures:
        assert creature["stats"]["system"] == "pf2e"
        validate_stats_values(definition, "creature", creature["stats"]["values"])


def test_pf2e_starter_fails_cleanly_when_no_packs_are_present(
    out_dir: Path, tmp_path: Path
):
    empty = tmp_path / "not-a-checkout"
    (empty / "packs").mkdir(parents=True)
    with pytest.raises(SystemExit) as excinfo:
        run(build_pf2e_starter, empty, out_dir / "pack.qbpack")
    assert "none of the expected packs" in str(excinfo.value)


# ── end to end: a script-built pack imports through the real pipeline ─────────


async def test_a_script_built_5e_pack_imports_end_to_end(
    admin_client: AsyncClient, game_systems, db: AsyncSession, out_dir: Path
):
    """The point of the whole lane: what the script writes, the app can read.

    Not a substitute for the unit tests above — this is the seam where the
    script's manifest meets `questboard.py`'s manifest reader, and neither
    side can check that on its own.
    """
    out = out_dir / "open5e-srd.qbpack"
    assert run(build_5e_starter, OPEN5E_SOURCE, out, "--pin", "v9.9.9") == 0

    resp = await admin_client.post(
        "/api/admin/content-packs",
        files=upload_files(out.read_bytes(), out.name),
        data={"system_key": "dnd5e", **AFFIRMED},
    )
    assert resp.status_code == 201, resp.text
    pack = resp.json()["pack"]

    assert pack["key"] == "open5e-srd"
    assert pack["format"] == "questboard"
    assert pack["status"] == "active"
    assert pack["version"] == "v9.9.9"
    # The manifest's `source` block is dropped by the importer, so the pin has
    # to survive somewhere a person will actually see it.
    assert "v9.9.9" in pack["description"]
    assert "open5e-api" in pack["description"]
    assert pack["counts"]["records"] == 8
    assert pack["counts"]["warnings"] == 0
    assert pack["licence"]["id"] == "cc-by-4.0"
    assert pack["licence"]["redistributable"] is True
    assert "System Reference Document 5.1" not in pack["licence"]["notice"]
    assert "System Reference Document 5.2.1" in pack["licence"]["notice"]

    names = set((await db.execute(select(ReferenceEntry.name))).scalars().all())
    assert names == SRD_2024_NAMES
    strider = (
        await db.execute(
            select(ReferenceEntry).where(ReferenceEntry.slug == "quillmoss-strider")
        )
    ).scalar_one()
    # The stats passed the real validator rather than being demoted to `extra`.
    assert strider.stats is not None
    assert "unvalidated_stats" not in strider.extra
    # …and the character options' fields passed their check (lane 11).
    rows = (await db.execute(select(ReferenceEntry))).scalars().all()
    for row in rows:
        assert "unvalidated_fields" not in row.extra, row.name
    club = next(row for row in rows if row.slug == "tallowwood-club")
    assert club.fields["weapon"]["category"] == "simple_melee"
    species = next(row for row in rows if row.slug == "reedfolk")
    assert species.kind == "ancestry"


async def test_a_script_built_pf2e_pack_imports_end_to_end(
    admin_client: AsyncClient, game_systems, db: AsyncSession, out_dir: Path
):
    out = out_dir / "pf2e-orc.qbpack"
    assert run(build_pf2e_starter, PF2E_SOURCE, out, "--pin", "v7.7.7") == 0

    resp = await admin_client.post(
        "/api/admin/content-packs",
        files=upload_files(out.read_bytes(), out.name),
        data={"system_key": "pf2e", **AFFIRMED},
    )
    assert resp.status_code == 201, resp.text
    pack = resp.json()["pack"]

    assert pack["key"] == "pf2e-orc"
    assert pack["counts"]["records"] == len(PF2E_NAMES)
    assert pack["counts"]["warnings"] == 0
    assert pack["licence"]["id"] == "orc"
    assert "TX 9-307-067" in pack["licence"]["notice"]
    assert "Paizo Inc." in pack["licence"]["notice"]

    rows = (await db.execute(select(ReferenceEntry))).scalars().all()
    assert {row.name for row in rows} == PF2E_NAMES
    # The reserved-material rule holds all the way into the database.
    stored = json.dumps(
        [[row.name, row.summary, row.body_md, row.extra, row.fields] for row in rows]
    )
    for sentinel in FLAVOUR_SENTINELS + SETTING_SENTINELS:
        assert sentinel not in stored
    for row in rows:
        assert "unvalidated_fields" not in row.extra, row.name
    kinds = {row.slug: row.kind for row in rows}
    assert kinds["reedfolk"] == "ancestry"
    assert kinds["marsh-reedfolk"] == "heritage"

    stalker = next(row for row in rows if row.slug == "emberhollow-stalker")
    assert stalker.stats["values"]["armor_class"] == 27
    assert stalker.stats["values"]["creature_level"] == 8
    assert "**AC** 27; Fort +19, Ref +15, Will +17" in stalker.body_md
    assert "**Ashen Roar** (two actions)" in stalker.body_md
    assert stalker.summary == "Level 8 creature (beast, fire, uncommon)"
