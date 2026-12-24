"""Pack format v2: sheet definitions in packs (lane 11 PR 8, #737).

A ``.qbpack`` carries ``sheets/<kind>.json`` (listed in the manifest under
``sheet_definitions``) and ``sheets/fixtures/*.json``. An administrator's pack
has each one validated and, if it passes, activated; a broken one is refused
while the pack's content still imports; a GM's campaign pack keeps its
content and has its definitions ignored (owner answer L9). Disabling or
removing a pack deprecates its definitions and never deletes them (D83).

Every definition here is the sheet tests' invented "test system"; nothing is
taken from a published game.
"""

from __future__ import annotations

import copy
import io
import json
import uuid
import zipfile

from httpx import AsyncClient
from sqlalchemy import select

from app.models.content_pack import ContentPack
from app.models.game_system import GameSystem
from app.models.lore_entry import LoreEntry, LoreType
from app.models.reference_entry import ReferenceEntry
from app.models.sheet import CharacterSheet, SheetDefinition
from app.services import game_system_service
from app.services import sheet_definitions_service as defs
from app.sheets.definition_model import digest
from app.sheets.validator import load_builtin
from tests.content_pack_support import (
    AFFIRMED,
    manifest,
    qbpack_bytes,
    upload_files,
)
from tests.sheets.test_sheets_server import TEST_CHARACTER

SYSTEM = "emberhollow-rules"
SYSTEM_JSON = {"key": SYSTEM, "name": "Emberhollow Rules", "short_name": "Emberhollow"}


def definition(*, version: int = 1, system: str = SYSTEM, kind: str = "character"):
    document = copy.deepcopy(TEST_CHARACTER)
    document["sheet"].update(
        id=f"{system}-{kind}", system=system, entity_kind=kind, version=version
    )
    return document


#: dex 2 gives AC 12 (``10 + @dex``).
GOOD_FIXTURE = {
    "name": "AC follows Dex",
    "data": {"name": "Wren", "level": 1, "dex": 2},
    "expect": {"values": {"ac": 12}},
}
BAD_FIXTURE = {
    "name": "AC is wrong on purpose",
    "data": {"name": "Wren", "level": 1, "dex": 2},
    "expect": {"values": {"ac": 99}},
}


def pack(
    *,
    documents: dict[str, dict] | None = None,
    fixtures: dict[str, dict] | None = None,
    system_key: str = SYSTEM,
    system_json: dict | None = SYSTEM_JSON,
    key: str = "emberhollow-rules-pack",
    listed: list | None = None,
) -> bytes:
    documents = (
        documents if documents is not None else {"sheets/character.json": definition()}
    )
    files = dict(documents)
    files.update({f"sheets/fixtures/{n}": d for n, d in (fixtures or {}).items()})
    pack_manifest = manifest(key=key, system_key=system_key)
    pack_manifest["format_version"] = 2
    pack_manifest["sheet_definitions"] = (
        listed if listed is not None else sorted(documents)
    )
    return qbpack_bytes(
        pack_manifest=pack_manifest, system_json=system_json, extra_files=files
    )


async def _upload(client, payload: bytes, *, system_key: str | None = None):
    data = dict(AFFIRMED)
    if system_key:
        data["system_key"] = system_key
    return await client.post(
        "/api/admin/content-packs",
        files=upload_files(payload, "pack.qbpack"),
        data=data,
    )


async def _rows(db, key: str = SYSTEM) -> list[SheetDefinition]:
    return list(
        (
            await db.execute(
                select(SheetDefinition)
                .join(GameSystem, GameSystem.id == SheetDefinition.system_id)
                .where(GameSystem.key == key)
                .order_by(SheetDefinition.entity_kind, SheetDefinition.version)
            )
        ).scalars()
    )


# ── An instance pack's definition ────────────────────────────────────────────


async def test_a_valid_definition_in_an_instance_pack_is_activated(
    admin_client: AsyncClient, game_systems, db
):
    resp = await _upload(
        admin_client, pack(fixtures={"character-ac.json": GOOD_FIXTURE})
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    (report,) = body["sheet_definitions"]
    assert report["file"] == "sheets/character.json"
    assert report["status"] == "activated"
    assert (report["entity_kind"], report["version"]) == ("character", 1)
    assert report["errors"] == []
    assert report["fixtures"] == {"passed": 1, "failed": 0, "failures": []}
    # The upload report says how big the definition is (lane 11 PR 14).
    assert isinstance(report["field_count"], int) and report["field_count"] > 0

    (row,) = await _rows(db)
    assert str(row.id) == report["definition_id"]
    assert (row.source, row.status, row.version) == ("pack", "active", 1)
    assert str(row.pack_id) == body["pack"]["id"]
    assert row.digest == digest(definition())
    assert row.fixtures_report["passed"] == 1
    # The report is kept on the pack, where a queued import is polled.
    assert body["pack"]["counts"]["sheet_definitions"] == body["sheet_definitions"]
    # A system the pack introduced points back at it.
    system = (
        await db.execute(select(GameSystem).where(GameSystem.key == SYSTEM))
    ).scalar_one()
    assert str(system.created_by_pack_id) == body["pack"]["id"]

    # The campaign-side lookup now resolves to it.
    active = await defs.active_definition(db, system.id, "character")
    assert active.id == row.id and active.source == "pack"


async def test_a_pack_with_no_definitions_says_nothing_of_them(
    admin_client: AsyncClient, game_systems
):
    resp = await _upload(admin_client, qbpack_bytes(), system_key="dnd5e")
    assert resp.status_code == 201, resp.text
    assert resp.json()["sheet_definitions"] == []
    assert "sheet_definitions" not in resp.json()["pack"]["counts"]


async def test_a_broken_definition_is_not_activated_but_the_content_imports(
    admin_client: AsyncClient, game_systems, db
):
    broken = definition()
    broken["fields"]["ac"]["expr"] = "10 + @dxe"  # a typo for @dex
    resp = await _upload(
        admin_client, pack(documents={"sheets/character.json": broken})
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    (report,) = body["sheet_definitions"]
    assert report["status"] == "refused"
    assert report["definition_id"] is None
    assert report["errors"]
    suggestions = [e.get("suggestion") for e in report["errors"]]
    assert "dex" in suggestions or any("dex" in (s or "") for s in suggestions), report
    assert any("not activated" in w for w in body["warnings"])

    assert await _rows(db) == []
    # The pack's content came in regardless.
    pack_id = uuid.UUID(body["pack"]["id"])
    entries = (
        (
            await db.execute(
                select(ReferenceEntry).where(ReferenceEntry.pack_id == pack_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(entries) == 1
    assert body["pack"]["status"] == "active"


async def test_a_definition_for_another_system_is_refused(
    admin_client: AsyncClient, game_systems, db
):
    wrong = definition(system="someone-elses")
    resp = await _upload(admin_client, pack(documents={"sheets/character.json": wrong}))
    (report,) = resp.json()["sheet_definitions"]
    assert report["status"] == "refused"
    assert [e["code"] for e in report["errors"]] == ["mismatch"]


async def test_a_failing_fixture_refuses_the_definition(
    admin_client: AsyncClient, game_systems, db
):
    resp = await _upload(
        admin_client,
        pack(
            fixtures={
                "character-good.json": GOOD_FIXTURE,
                "character-bad.json": BAD_FIXTURE,
            }
        ),
    )
    (report,) = resp.json()["sheet_definitions"]
    assert report["status"] == "refused"
    assert report["errors"] == []
    assert report["fixtures"]["passed"] == 1
    assert report["fixtures"]["failed"] == 1
    (failure,) = report["fixtures"]["failures"]
    assert failure["file"] == "sheets/fixtures/character-bad.json"
    assert failure["path"] == "values.ac"
    assert (failure["expected"], failure["got"]) == (99, 12)
    assert await _rows(db) == []


async def test_a_missing_or_unreadable_definition_is_a_report_line(
    admin_client: AsyncClient, game_systems, db
):
    payload = pack(
        listed=["sheets/character.json", "sheets/creature.json", "../evil.json"],
    )
    resp = await _upload(admin_client, payload)
    assert resp.status_code == 201, resp.text
    by_file = {r["file"]: r for r in resp.json()["sheet_definitions"]}
    assert by_file["sheets/character.json"]["status"] == "activated"
    assert by_file["sheets/creature.json"]["status"] == "refused"
    assert "no such file" in by_file["sheets/creature.json"]["errors"][0]["message"]
    assert by_file["../evil.json"]["status"] == "refused"
    assert len(await _rows(db)) == 1


async def test_a_lower_or_equal_version_is_refused_the_same_version_again_is_not(
    admin_client: AsyncClient, game_systems, db
):
    first = await _upload(admin_client, pack())
    assert first.json()["sheet_definitions"][0]["status"] == "activated"

    # The very same pack again: the same document, so the same row.
    again = await _upload(admin_client, pack())
    (report,) = again.json()["sheet_definitions"]
    assert report["status"] == "activated"
    assert (
        report["definition_id"] == first.json()["sheet_definitions"][0]["definition_id"]
    )
    assert len(await _rows(db)) == 1

    # A different document at the same version is not a newer version.
    changed = definition()
    changed["sheet"]["name"] = "Renamed but not versioned"
    resp = await _upload(
        admin_client, pack(documents={"sheets/character.json": changed})
    )
    (report,) = resp.json()["sheet_definitions"]
    assert report["status"] == "refused"
    assert [e["code"] for e in report["errors"]] == ["version"]

    newer = definition(version=2)
    resp = await _upload(admin_client, pack(documents={"sheets/character.json": newer}))
    assert resp.json()["sheet_definitions"][0]["status"] == "activated"
    rows = await _rows(db)
    assert [(r.version, r.status) for r in rows] == [(1, "active"), (2, "active")]
    system = rows[0].system_id
    assert (await defs.active_definition(db, system, "character")).version == 2


async def test_a_newer_pack_version_beats_the_built_in_one(
    admin_client: AsyncClient, game_systems, db
):
    await defs.ensure_builtin(db)
    builtin = await defs.active_definition(
        db, game_system_service.GENERIC_SYSTEM_ID, "character"
    )
    assert builtin.source == "builtin"

    newer = load_builtin("generic/character")
    newer["sheet"]["version"] = builtin.version + 1
    resp = await _upload(
        admin_client,
        pack(
            documents={"sheets/character.json": newer},
            system_key="generic",
            system_json=None,
        ),
    )
    assert resp.status_code == 201, resp.text
    (report,) = resp.json()["sheet_definitions"]
    assert report["status"] == "activated", report

    active = await defs.active_definition(
        db, game_system_service.GENERIC_SYSTEM_ID, "character"
    )
    assert (active.source, active.version) == ("pack", builtin.version + 1)


# ── A campaign pack ──────────────────────────────────────────────────────────


async def test_a_campaign_packs_definitions_are_ignored_with_a_note(
    gm_client: AsyncClient, campaign, game_systems, db
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/content-packs",
        files=upload_files(pack(system_json=None, system_key="dnd5e"), "p.qbpack"),
        data={"system_key": "dnd5e", **AFFIRMED},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    (report,) = body["sheet_definitions"]
    assert report["status"] == "ignored"
    assert "administrator" in report["note"]
    assert any("definitions were ignored" in w for w in body["warnings"])
    # The content is there; no definition was stored.
    assert body["pack"]["counts"]["records"] == 1
    assert (
        await db.execute(
            select(SheetDefinition).where(SheetDefinition.source == "pack")
        )
    ).first() is None


# ── Disable, remove, enable ──────────────────────────────────────────────────


async def _import_and_sheet(admin_client, db, owner):
    resp = await _upload(admin_client, pack())
    pack_id = resp.json()["pack"]["id"]
    (row,) = await _rows(db)
    system = await db.get(GameSystem, row.system_id)
    campaign = await _campaign(db, system, owner)
    page = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.player_character,
        title="Wren",
        body="",
    )
    db.add(page)
    await db.flush()
    sheet = CharacterSheet(
        campaign_id=campaign.id,
        lore_entry_id=page.id,
        definition_id=row.id,
        system_id=system.id,
        entity_kind="character",
        definition_version=row.version,
        data={"name": "Wren", "level": 1},
    )
    db.add(sheet)
    await db.flush()
    return pack_id, row, sheet


async def _campaign(db, system, owner):
    from app.models.campaign import Campaign

    campaign = Campaign(name="Marsh", owner_id=owner.id, game_system_id=system.id)
    db.add(campaign)
    await db.flush()
    return campaign


async def test_disabling_a_pack_deprecates_its_definitions_and_enabling_restores_them(
    admin_client: AsyncClient, game_systems, db, admin_user
):
    pack_id, row, sheet = await _import_and_sheet(admin_client, db, admin_user)

    resp = await admin_client.post(
        f"/api/admin/content-packs/{pack_id}/disable", json={"reason": "testing"}
    )
    assert resp.status_code == 200, resp.text
    await db.refresh(row)
    assert row.status == "deprecated"
    # Never deleted: the sheet still reads its definition (D83) ...
    got = await admin_client.get(f"/api/sheet-definitions/{row.id}")
    assert got.status_code == 200
    assert got.json()["status"] == "deprecated"
    # ... and the admin list says how many sheets are on it.
    listing = await admin_client.get("/api/admin/sheet-definitions")
    mine = next(d for d in listing.json() if d["id"] == str(row.id))
    assert mine["status"] == "deprecated" and mine["sheets_count"] == 1
    assert (await db.get(CharacterSheet, sheet.id)) is not None

    # A new file for a pack that is off brings its sheets in, off like the pack.
    resp = await _upload(admin_client, pack())
    assert resp.json()["pack"]["status"] == "disabled", resp.text
    await db.refresh(row)
    assert row.status == "deprecated"

    resp = await admin_client.post(f"/api/admin/content-packs/{pack_id}/enable")
    assert resp.status_code == 200, resp.text
    await db.refresh(row)
    assert row.status == "active"


async def test_enabling_does_not_restore_a_definition_a_newer_one_has_replaced(
    admin_client: AsyncClient, game_systems, db, admin_user
):
    pack_id, row, _sheet = await _import_and_sheet(admin_client, db, admin_user)
    await admin_client.post(
        f"/api/admin/content-packs/{pack_id}/disable", json={"reason": ""}
    )
    # Another pack brings version 2 while this one is off.
    other = await _upload(
        admin_client,
        pack(
            documents={"sheets/character.json": definition(version=2)},
            system_json=None,
            key="other-pack",
        ),
    )
    assert other.json()["sheet_definitions"][0]["status"] == "activated"

    await admin_client.post(f"/api/admin/content-packs/{pack_id}/enable")
    await db.refresh(row)
    assert row.status == "deprecated"
    assert (await defs.active_definition(db, row.system_id, "character")).version == 2


async def test_removing_a_pack_deprecates_and_keeps_its_definitions(
    admin_client: AsyncClient, game_systems, db, admin_user
):
    pack_id, row, sheet = await _import_and_sheet(admin_client, db, admin_user)
    resp = await admin_client.delete(f"/api/admin/content-packs/{pack_id}")
    assert resp.status_code == 204
    await db.refresh(row)
    assert row.status == "deprecated"
    assert row.pack_id is None  # ON DELETE SET NULL
    assert await db.get(ContentPack, uuid.UUID(pack_id)) is None
    assert (await db.get(CharacterSheet, sheet.id)) is not None
    system = await db.get(GameSystem, row.system_id)
    assert system.created_by_pack_id is None  # the system stays

    # Putting the same pack back finds its old row rather than refusing it.
    back = await _upload(admin_client, pack(system_json=None))
    (report,) = back.json()["sheet_definitions"]
    assert report["status"] == "activated"
    assert report["definition_id"] == str(row.id)
    await db.refresh(row)
    assert row.status == "active" and str(row.pack_id) == back.json()["pack"]["id"]


# ── Export ───────────────────────────────────────────────────────────────────


async def test_export_writes_the_definitions_and_fixtures_back_and_they_round_trip(
    admin_client: AsyncClient, game_systems, db
):
    resp = await _upload(
        admin_client, pack(fixtures={"character-ac.json": GOOD_FIXTURE})
    )
    pack_id = resp.json()["pack"]["id"]
    exported = await admin_client.get(f"/api/admin/content-packs/{pack_id}/export")
    assert exported.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(exported.content))
    names = set(archive.namelist())
    assert {"sheets/character.json", "sheets/fixtures/character-ac.json"} <= names
    written = json.loads(archive.read("manifest.json"))
    assert written["sheet_definitions"] == ["sheets/character.json"]
    assert written["format_version"] == 2
    assert json.loads(archive.read("sheets/character.json")) == definition()
    assert json.loads(archive.read("sheets/fixtures/character-ac.json")) == GOOD_FIXTURE

    # Remove the pack and the system it introduced stays; import the export.
    await admin_client.delete(f"/api/admin/content-packs/{pack_id}")
    back = await _upload(admin_client, exported.content)
    assert back.status_code == 201, back.text
    (report,) = back.json()["sheet_definitions"]
    assert report["status"] == "activated"
    assert report["fixtures"]["passed"] == 1
    (row,) = await _rows(db)
    assert row.status == "active" and row.digest == digest(definition())


async def test_a_pack_without_definitions_still_exports_as_format_one(
    admin_client: AsyncClient, game_systems
):
    resp = await _upload(admin_client, qbpack_bytes(), system_key="dnd5e")
    exported = await admin_client.get(
        f"/api/admin/content-packs/{resp.json()['pack']['id']}/export"
    )
    archive = zipfile.ZipFile(io.BytesIO(exported.content))
    written = json.loads(archive.read("manifest.json"))
    assert written["format_version"] == 1
    assert "sheet_definitions" not in written
    assert not [n for n in archive.namelist() if n.startswith("sheets/")]


# ── system.json ──────────────────────────────────────────────────────────────


async def test_system_json_updates_a_system_its_own_pack_introduced(
    admin_client: AsyncClient, game_systems, db
):
    from app.models.game_system_schema import GameSystemSchema

    first = dict(SYSTEM_JSON, schema={"creature": {"fields": {"hp": {"type": "int"}}}})
    resp = await _upload(admin_client, pack(system_json=first))
    assert any("Added the game system" in w for w in resp.json()["warnings"])

    second = dict(
        SYSTEM_JSON,
        name="Emberhollow Rules, Second Edition",
        aliases=["ember"],
        schema={"creature": {"fields": {"hp": {"type": "int"}, "ac": {"type": "int"}}}},
    )
    resp = await _upload(admin_client, pack(system_json=second))
    assert any("Updated the game system" in w for w in resp.json()["warnings"])
    system = (
        await db.execute(select(GameSystem).where(GameSystem.key == SYSTEM))
    ).scalar_one()
    await db.refresh(system)
    assert system.name == "Emberhollow Rules, Second Edition"
    assert system.aliases == ["ember"]
    schemas = (
        (
            await db.execute(
                select(GameSystemSchema)
                .where(GameSystemSchema.system_id == system.id)
                .order_by(GameSystemSchema.version)
            )
        )
        .scalars()
        .all()
    )
    assert [(s.version, s.status) for s in schemas] == [
        (1, "deprecated"),
        (2, "active"),
    ]

    # The same file again changes nothing more.
    resp = await _upload(admin_client, pack(system_json=second))
    assert (
        len(
            (
                await db.execute(
                    select(GameSystemSchema).where(
                        GameSystemSchema.system_id == system.id
                    )
                )
            )
            .scalars()
            .all()
        )
        == 2
    )


async def test_system_json_from_another_pack_may_not_update_it(
    admin_client: AsyncClient, game_systems, db
):
    await _upload(admin_client, pack())
    hostile = dict(SYSTEM_JSON, name="Taken Over")
    resp = await _upload(
        admin_client,
        pack(documents={}, system_json=hostile, key="a-different-pack"),
    )
    assert resp.status_code == 201, resp.text
    assert any("already exists" in w for w in resp.json()["warnings"])
    system = (
        await db.execute(select(GameSystem).where(GameSystem.key == SYSTEM))
    ).scalar_one()
    assert system.name == "Emberhollow Rules"


async def test_system_json_may_not_update_a_built_in_system(
    admin_client: AsyncClient, game_systems, db
):
    payload = pack(
        documents={},
        system_json={"key": "dnd5e", "name": "Not The Real One", "short_name": "X"},
        system_key="dnd5e",
    )
    resp = await _upload(admin_client, payload)
    assert any("already exists" in w for w in resp.json()["warnings"])
    system = (
        await db.execute(select(GameSystem).where(GameSystem.key == "dnd5e"))
    ).scalar_one()
    assert system.name == "Dungeons & Dragons 5th Edition"
    assert system.created_by_pack_id is None


# ── Route #21 ─────────────────────────────────────────────────────────────────


async def test_the_admin_definitions_list(admin_client: AsyncClient, game_systems, db):
    resp = await _upload(
        admin_client, pack(fixtures={"character-ac.json": GOOD_FIXTURE})
    )
    pack_body = resp.json()["pack"]
    listing = await admin_client.get("/api/admin/sheet-definitions")
    assert listing.status_code == 200
    rows = listing.json()
    mine = next(r for r in rows if r["system_key"] == SYSTEM)
    assert mine == {
        "id": mine["id"],
        "system_key": SYSTEM,
        "entity_kind": "character",
        "version": 1,
        "status": "active",
        "source": "pack",
        "name": "Test character",
        "pack": {"id": pack_body["id"], "name": pack_body["name"]},
        "sheets_count": 0,
        "fixtures": {"passed": 1, "failed": 0, "failures": []},
    }
    # The built-ins are on it too, with no pack.
    builtin = [r for r in rows if r["source"] == "builtin"]
    assert builtin and all(r["pack"] is None for r in builtin)


async def test_the_admin_definitions_list_is_for_administrators(
    gm_client: AsyncClient, game_systems
):
    resp = await gm_client.get("/api/admin/sheet-definitions")
    assert resp.status_code == 403
