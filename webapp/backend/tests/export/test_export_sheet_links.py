"""A sheet's rows find their content pack again after an import, and a sheet
holds no id that a file gave it (#1095; export schema 20).

A row of a character sheet that came from a pack (Ossian's dagger), a
condition, and the choices creation and a level-up kept each held the pack's
id and the record's. An export wrote those ids and an import stored them, so
on another server they pointed at nothing, and on any server they were ids a
file had chosen.

These tests move Ossian Vale, a PF2e Rogue 6 under the built-in definition,
with a dagger from the sample pack, and look: at the file, which has no such
id in it; at the sheet on a server with the same pack, another version of it
with and without the dagger, no such pack, and a disabled one; at a file made
by hand that names another campaign's record by its id; and at a file from
before schema 20. Everywhere the sheet must still work out, and with the same
pack every number must be the one it was.

One database is both servers. "Another server" is made by loading the pack
again after the export, the way an administrator does, which gives every
record a new id.
"""

from __future__ import annotations

import copy
import json
import re
import uuid

import pytest
from sqlalchemy import delete, select

from app.models.content_pack import ContentPack
from app.models.reference_entry import ReferenceEntry
from app.models.sheet import CharacterSheet, CharacterSheetVersion
from app.services import rules_archive, sheet_archive
from tests.export.test_export_bin import _export, _ok, _zip
from tests.export.test_export_quests_sheets import (
    _base,
    _claim,
    _file_page,
    _pages,
    _seed_character,
    _sheet_as,
)
from tests.sheets.test_sheet_content_packs import _import as _load_pack
from tests.test_reference_search import make_entry, make_pack
from tests.import_answer import import_answer

PACK_KEY = "qb-pf2e-characters"
A_UUID = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE
)

NOTHING = {
    "relinked": 0,
    "other_version": 0,
    "left_alone": 0,
    "no_pack": 0,
    "no_entry": 0,
}


# ── Helpers ──────────────────────────────────────────────────────────────────


async def _pack(db) -> ContentPack:
    return await db.scalar(select(ContentPack).where(ContentPack.key == PACK_KEY))


async def _load_with_new_ids(db) -> None:
    """The pack as another server has it: the same records, under other ids. A
    record keeps its id when its pack is only loaded again (#1739)."""
    pack = await _pack(db)
    await db.execute(delete(ReferenceEntry).where(ReferenceEntry.pack_id == pack.id))
    await _load_pack(db, "pf2e")


async def _ids(db) -> dict[str, uuid.UUID]:
    pack = await _pack(db)
    rows = await db.execute(
        select(ReferenceEntry.kind, ReferenceEntry.slug, ReferenceEntry.id).where(
            ReferenceEntry.pack_id == pack.id
        )
    )
    return {f"{kind}/{slug}": entry_id for kind, slug, entry_id in rows}


async def _seed(api, world, db) -> dict:
    """Ossian with his dagger, sickened by the pack's condition, and with a
    record kept in each of the places a sheet keeps one."""
    sheet = await _seed_character(api, world, db)
    ids = await _ids(db)
    pack = await _pack(db)
    url = f"{_base(world.campaign.id)}/sheets/{sheet['id']}"
    await _ok(
        await api(
            "priya",
            "POST",
            f"{url}/resources",
            json={
                "ops": [
                    {
                        "path": "conditions.sickened",
                        "op": "set",
                        "value": {
                            "value": 1,
                            "ref": {"entry_id": str(ids["condition/sickened"])},
                        },
                    }
                ]
            },
        )
    )
    row = await db.get(CharacterSheet, uuid.UUID(sheet["id"]))
    dagger = str(ids["item/dagger"])
    # What creation and a level-up keep: the client's own choices, as sent.
    row.source_ref = {
        **(row.source_ref or {}),
        "creation": {
            **((row.source_ref or {}).get("creation") or {}),
            "picked": {"class": {"entry_id": str(ids["class/rogue"]), "name": "Rogue"}},
        },
        "levels": {
            "6": {
                "at": "2026-09-01T10:00:00+00:00",
                "by": str(world.id("priya")),
                "choices": {"feat": {"entry_id": dagger}},
                "hp": None,
            }
        },
    }
    await db.flush()
    return {
        "sheet": sheet,
        "pack_id": pack.id,
        "ids": ids,
        "page": uuid.UUID(sheet["lore_entry_id"]),
    }


async def _import(api, content: bytes) -> tuple[uuid.UUID, dict]:
    response = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={"file": ("export.zip", content, "application/zip")},
        )
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["sheets_left_out"] == []
    return uuid.UUID(body["id"]), body["rule_links"]


async def _stored(db, campaign_id) -> CharacterSheet:
    """Ossian's sheet in *campaign_id*, as the database has it."""
    await db.flush()
    page = (await _pages(db, campaign_id))["Ossian Vale"]
    return await db.scalar(
        select(CharacterSheet)
        .where(CharacterSheet.lore_entry_id == page.id)
        .execution_options(populate_existing=True)
    )


async def _read(api, db, campaign_id) -> dict:
    """Ossian's sheet in *campaign_id*, as its GM reads it."""
    page = (await _pages(db, campaign_id))["Ossian Vale"]
    return await _sheet_as(api, "dana", campaign_id, page.id)


def _worked_out(body: dict) -> dict:
    """Everything a sheet works out, and nothing that is one server's own."""
    return {
        "values": body["values"],
        "derivations": body["derivations"],
        "absent": body["absent"],
        "data": body["data"],
        "overrides": body["overrides"],
        "rows": [(r["name"], r["field"], r["fields"]) for r in body["entries"]],
    }


def _uuids(value) -> set[str]:
    return {found.lower() for found in A_UUID.findall(json.dumps(value))}


def _whole(sheet: CharacterSheet) -> list:
    return [sheet.data, sheet.entries, sheet.resources, sheet.source_ref]


def _dagger(body_or_sheet) -> dict:
    rows = (
        body_or_sheet["entries"]
        if isinstance(body_or_sheet, dict)
        else body_or_sheet.entries
    )
    return next(r for r in rows if r["name"] == "Dagger")


async def _no_foreign_id(db, campaign_id, old_ids: set[str]) -> CharacterSheet:
    """Nothing the sheet stores, in itself or its one version, is an id of
    the old server's packs or records."""
    sheet = await _stored(db, campaign_id)
    assert not _uuids(_whole(sheet)) & old_ids
    assert sheet_archive.RULE_REF not in json.dumps(_whole(sheet))
    versions = (
        await db.scalars(
            select(CharacterSheetVersion)
            .where(CharacterSheetVersion.sheet_id == sheet.id)
            .execution_options(populate_existing=True)
        )
    ).all()
    assert [v.kind for v in versions] == ["import"]
    kept = [versions[0].data, versions[0].entries, versions[0].overrides]
    assert not _uuids(kept) & old_ids
    assert sheet_archive.RULE_REF not in json.dumps(kept)
    # The version is the sheet: the same rows, with the same ids or none.
    assert versions[0].entries == sheet.entries
    return sheet


def _old_ids(seeded: dict, *, pack: bool = True) -> set[str]:
    """The ids the old server's pack and records had. Without *pack* for a
    test that loads the pack again: that keeps the pack's row, so its id is
    this server's too, and only the records' are new."""
    records = {str(i) for i in seeded["ids"].values()}
    return {str(seeded["pack_id"]), *records} if pack else records


# ── What the file says ───────────────────────────────────────────────────────


async def test_a_schema_20_file_has_no_pack_or_record_id_in_a_sheet(api, world, db):
    seeded = await _seed(api, world, db)
    content, _archive, data = await _export(api, world)

    assert data["schema_version"] == "21"
    written = _file_page(data, "Ossian Vale")["sheet"]
    wanted = {
        "pack": {
            "key": PACK_KEY,
            "scope": "instance",
            "system_key": "pf2e",
            "version": "1",
            "sha256": written["entries"][0]["ref"]["rule_ref"]["pack"]["sha256"],
        },
        "kind": "item",
        "slug": "dagger",
    }
    row = _dagger(written)
    # The row keeps what it reads from, and names its record in words.
    assert row["ref"] == {
        "slug": "dagger",
        "name": "Dagger",
        "kind": "item",
        "pack_name": row["ref"]["pack_name"],
        "licence_id": "orc",
        "rule_ref": wanted,
    }
    assert len(wanted["pack"]["sha256"]) == 64
    assert row["snapshot"]["fields"]["weapon"]["damage"]["die"] == "d4"
    # The condition, and what creation and the level-up kept, the same way.
    sickened = written["resources"]["conditions"]["sickened"]
    assert sickened["value"] == 1
    assert sickened["ref"] == {
        "slug": "sickened",
        "name": "Sickened",
        "rule_ref": {**wanted, "kind": "condition", "slug": "sickened"},
    }
    assert written["source_ref"]["creation"]["picked"]["class"] == {
        "name": "Rogue",
        "rule_ref": {**wanted, "kind": "class", "slug": "rogue"},
    }
    assert written["source_ref"]["levels"]["6"]["choices"] == {
        "feat": {"rule_ref": wanted}
    }
    # No id of the pack or of any record in it is anywhere in the file.
    assert not _uuids(data) & _old_ids(seeded)
    for key in ("entry_id", "pack_id"):
        assert f'"{key}"' not in json.dumps(written)


async def test_a_record_whose_id_is_stale_is_named_by_its_pack_kind_and_slug(
    api, world, db
):
    """A record taken away and loaded again has a new id, and a sheet nobody has
    saved since still holds the old one. It reads (``resolve_entries`` finds
    the record by its pack, kind and slug), and so the file names it."""
    seeded = await _seed(api, world, db)
    await _load_with_new_ids(db)
    assert (await _ids(db))["item/dagger"] != seeded["ids"]["item/dagger"]
    before = await _read(api, db, world.campaign.id)
    assert _dagger(before)["gone"] is None

    _content, _archive, data = await _export(api, world)

    row = _dagger(_file_page(data, "Ossian Vale")["sheet"])
    assert row["ref"]["rule_ref"]["slug"] == "dagger"
    assert row["ref"]["rule_ref"]["kind"] == "item"
    assert row["ref"]["rule_ref"]["pack"]["key"] == PACK_KEY
    assert not _uuids(data) & _old_ids(seeded)


async def test_another_campaigns_pack_is_never_named_by_an_export(api, world, db):
    """A sheet's ids are JSON, and an older import stored whatever a file
    gave. One that names another campaign's record tells the export nothing
    about it."""
    seeded = await _seed(api, world, db)
    theirs = await make_pack(
        db, key="their-secrets", scope="campaign", campaign_id=world.other_campaign.id
    )
    secret = await make_entry(db, theirs, slug="hidden-blade", name="Hidden Blade")
    row = await db.get(CharacterSheet, uuid.UUID(seeded["sheet"]["id"]))
    row.entries = [
        {
            **entry,
            "ref": {
                **entry["ref"],
                "entry_id": str(secret.id),
                "pack_id": str(theirs.id),
                "slug": "hidden-blade",
                "kind": "creature",
            },
        }
        if entry.get("name") == "Dagger"
        else entry
        for entry in row.entries
    ]
    await db.flush()

    _content, _archive, data = await _export(api, world)

    written = _dagger(_file_page(data, "Ossian Vale")["sheet"])
    assert "rule_ref" not in written["ref"]
    assert "their-secrets" not in json.dumps(data)
    assert not _uuids(data) & {str(secret.id), str(theirs.id)}


# ── The cases ────────────────────────────────────────────────────────────────


async def test_the_same_pack_links_every_row_and_every_number_is_what_it_was(
    api, world, db
):
    seeded = await _seed(api, world, db)
    before = await _read(api, db, world.campaign.id)
    assert _dagger(before)["gone"] is None
    content, _archive, _data = await _export(api, world)

    # The same server, the pack untouched: the row is its record's again.
    same_id, report = await _import(api, content)
    after = await _read(api, db, same_id)
    assert _worked_out(after) == _worked_out(before)
    assert _dagger(after)["gone"] is None
    assert _dagger(after)["entry"]["entry_id"] == str(seeded["ids"]["item/dagger"])
    assert report == {**NOTHING, "relinked": 1}

    # Another server's copy of the pack: the same records, other ids. The
    # same file, so the same hash (the test's pack is zipped afresh at each
    # load, which stamps the time into it and would make it another file).
    the_file = dict((await _pack(db)).source)
    await _load_with_new_ids(db)
    (await _pack(db)).source = the_file
    await db.flush()
    here = await _ids(db)
    assert not set(here.values()) & set(seeded["ids"].values())
    new_id, report = await _import(api, content)

    after = await _read(api, db, new_id)
    assert _worked_out(after) == _worked_out(before)
    assert _dagger(after)["gone"] is None
    assert _dagger(after)["entry"]["entry_id"] == str(here["item/dagger"])
    # One row, counted once: the condition and the kept choices name records
    # too and are linked, and are not rows.
    assert report == {**NOTHING, "relinked": 1}
    sheet = await _no_foreign_id(db, new_id, _old_ids(seeded, pack=False))
    pack = await _pack(db)
    assert _dagger(sheet)["ref"] == {
        "pack_id": str(pack.id),
        "entry_id": str(here["item/dagger"]),
        "slug": "dagger",
        "name": "Dagger",
        "kind": "item",
        "pack_name": pack.name,
        "licence_id": "orc",
    }
    assert sheet.resources["conditions"]["sickened"]["ref"] == {
        "slug": "sickened",
        "name": "Sickened",
        "entry_id": str(here["condition/sickened"]),
        "pack_id": str(pack.id),
    }
    assert sheet.source_ref["creation"]["picked"]["class"] == {
        "name": "Rogue",
        "entry_id": str(here["class/rogue"]),
        "pack_id": str(pack.id),
    }
    assert sheet.source_ref["levels"]["6"]["choices"]["feat"] == {
        "entry_id": str(here["item/dagger"]),
        "pack_id": str(pack.id),
    }
    # The player it belongs to reads it too, and can save it.
    await _claim(api, world, new_id, "priya")
    page = (await _pages(db, new_id))["Ossian Vale"]
    mine = await _sheet_as(api, "priya", new_id, page.id)
    assert mine["values"]["ac"] == before["values"]["ac"]


async def test_another_version_with_the_record_links_and_says_so(api, world, db):
    seeded = await _seed(api, world, db)
    before = await _read(api, db, world.campaign.id)
    content, _archive, _data = await _export(api, world)
    await _load_with_new_ids(db)
    pack = await _pack(db)
    pack.version = "2"
    pack.source = {**pack.source, "sha256": "c3" * 32}
    await db.flush()

    new_id, report = await _import(api, content)

    after = await _read(api, db, new_id)
    assert _dagger(after)["gone"] is None
    assert _worked_out(after) == _worked_out(before)
    assert report == {**NOTHING, "relinked": 1, "other_version": 1}
    await _no_foreign_id(db, new_id, _old_ids(seeded, pack=False))


async def _stands_alone(
    api, db, new_id, seeded, before, *, pack: bool = True
) -> CharacterSheet:
    """The dagger reads from what it kept, the sheet still works out, and
    nothing stored is an id from the file."""
    after = await _read(api, db, new_id)
    row = _dagger(after)
    assert row["gone"] is not None
    assert row["entry"]["name"] == "Dagger"
    assert row["entry"]["fields"]["weapon"]["damage"]["die"] == "d4"
    # The row's own copy is the record as it was, so the numbers are too.
    assert _worked_out(after) == _worked_out(before)
    sheet = await _no_foreign_id(db, new_id, _old_ids(seeded, pack=pack))
    ref = _dagger(sheet)["ref"]
    assert (ref["pack_id"], ref["entry_id"]) == (None, None)
    assert (ref["slug"], ref["name"], ref["kind"]) == ("dagger", "Dagger", "item")
    return sheet


async def test_another_version_without_the_record_leaves_the_row_alone(api, world, db):
    seeded = await _seed(api, world, db)
    before = await _read(api, db, world.campaign.id)
    content, _archive, _data = await _export(api, world)
    await _load_with_new_ids(db)
    here = await _ids(db)
    await db.execute(
        delete(ReferenceEntry).where(ReferenceEntry.id == here["item/dagger"])
    )
    await db.flush()

    new_id, report = await _import(api, content)

    assert report == {**NOTHING, "left_alone": 1, "no_entry": 1}
    sheet = await _stands_alone(api, db, new_id, seeded, before, pack=False)
    # What the pack still has is linked, in the places that are not rows.
    assert sheet.resources["conditions"]["sickened"]["ref"]["entry_id"] == str(
        here["condition/sickened"]
    )
    assert sheet.source_ref["levels"]["6"]["choices"]["feat"] == {}


async def test_a_pack_this_server_does_not_have_leaves_every_row_alone(api, world, db):
    seeded = await _seed(api, world, db)
    before = await _read(api, db, world.campaign.id)
    content, _archive, _data = await _export(api, world)
    await db.execute(delete(ContentPack).where(ContentPack.id == seeded["pack_id"]))
    await db.flush()

    new_id, report = await _import(api, content)

    assert report == {**NOTHING, "left_alone": 1, "no_pack": 1}
    sheet = await _stands_alone(api, db, new_id, seeded, before)
    assert sheet.resources["conditions"]["sickened"]["ref"] == {
        "slug": "sickened",
        "name": "Sickened",
    }
    assert sheet.source_ref["creation"]["picked"]["class"] == {"name": "Rogue"}


async def test_a_disabled_pack_is_not_linked_to(api, world, db):
    seeded = await _seed(api, world, db)
    before = await _read(api, db, world.campaign.id)
    content, _archive, _data = await _export(api, world)
    await _load_with_new_ids(db)
    pack = await _pack(db)
    pack.status = "disabled"
    await db.flush()

    new_id, report = await _import(api, content)

    # A pack taken down reads as one that is not here.
    assert report == {**NOTHING, "left_alone": 1, "no_pack": 1}
    await _stands_alone(api, db, new_id, seeded, before)


# ── An id in a file ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("version", ["19", "20"])
async def test_an_id_a_file_gives_is_never_stored_or_resolved(api, world, db, version):
    """A file made by hand names a record of another campaign's pack, and
    one of the instance's, by their ids, everywhere a sheet keeps one."""
    seeded = await _seed(api, world, db)
    _content, _archive, data = await _export(api, world)
    theirs = await make_pack(
        db, key="their-secrets", scope="campaign", campaign_id=world.other_campaign.id
    )
    secret = await make_entry(db, theirs, slug="hidden-blade", name="Hidden Blade")
    named = {"entry_id": str(secret.id), "pack_id": str(theirs.id)}
    ours = {
        "entry_id": str(seeded["ids"]["item/rapier"]),
        "pack_id": str(seeded["pack_id"]),
    }
    data["schema_version"] = version
    sheet = _file_page(data, "Ossian Vale")["sheet"]
    row = _dagger(sheet)
    row["ref"] = {
        key: value for key, value in row["ref"].items() if key != "rule_ref"
    } | named
    sheet["resources"]["conditions"]["sickened"]["ref"] = {"name": "Sickened", **ours}
    sheet["source_ref"]["creation"]["picked"]["class"] = {"name": "Rogue", **named}
    sheet["source_ref"]["levels"]["6"]["choices"] = {"feat": dict(ours)}
    sheet["data"]["notes_from_file"] = {"deep": [{"name": "Hidden", **named}]}

    new_id, report = await _import(api, _zip(data))

    stored = await _stored(db, new_id)
    given = {*named.values(), *ours.values()}
    assert not _uuids(_whole(stored)) & given
    assert _dagger(stored)["ref"]["pack_id"] is None
    assert _dagger(stored)["ref"]["entry_id"] is None
    assert stored.resources["conditions"]["sickened"]["ref"] == {"name": "Sickened"}
    assert stored.source_ref["creation"]["picked"]["class"] == {"name": "Rogue"}
    assert stored.source_ref["levels"]["6"]["choices"] == {"feat": {}}
    assert stored.data["notes_from_file"] == {"deep": [{"name": "Hidden"}]}
    assert report == NOTHING
    # The row reads as its own copy, and never as the other campaign's record.
    read = await _read(api, db, new_id)
    assert _dagger(read)["gone"] is not None
    assert _dagger(read)["entry"]["name"] == "Dagger"
    assert "Hidden Blade" not in json.dumps(read)


async def test_a_stored_id_of_another_campaigns_record_does_not_resolve(api, world, db):
    """The reader's own guard (``sheet_service._usable``), whatever put the
    id there: a sheet imported before #1095 may still hold one."""
    seeded = await _seed(api, world, db)
    theirs = await make_pack(
        db, key="their-secrets", scope="campaign", campaign_id=world.other_campaign.id
    )
    secret = await make_entry(db, theirs, slug="hidden-blade", name="Hidden Blade")
    row = await db.get(CharacterSheet, uuid.UUID(seeded["sheet"]["id"]))
    row.entries = [
        {
            **entry,
            "ref": {
                **entry["ref"],
                "entry_id": str(secret.id),
                "pack_id": str(theirs.id),
            },
        }
        if entry.get("name") == "Dagger"
        else entry
        for entry in row.entries
    ]
    await db.flush()

    read = await _read(api, db, world.campaign.id)

    assert _dagger(read)["gone"] is not None
    assert _dagger(read)["entry"]["name"] == "Dagger"
    assert "Hidden Blade" not in json.dumps(read)


async def test_a_reference_that_is_not_one_leaves_the_row_alone(api, world, db):
    seeded = await _seed(api, world, db)
    before = await _read(api, db, world.campaign.id)
    _content, _archive, data = await _export(api, world)
    sheet = _file_page(data, "Ossian Vale")["sheet"]
    good = copy.deepcopy(_dagger(sheet)["ref"]["rule_ref"])
    for bad in (
        # Four, and no more: the route takes five imports a minute.
        "dagger",
        {"entry_id": str(seeded["ids"]["item/dagger"])},
        {**good, "slug": "x" * (rules_archive.SLUG_MAX + 1)},
        {**good, "pack": {**good["pack"], "scope": "campaign"}},
    ):
        file = copy.deepcopy(data)
        _dagger(_file_page(file, "Ossian Vale")["sheet"])["ref"]["rule_ref"] = bad
        new_id, report = await _import(api, _zip(file))
        stored = await _stored(db, new_id)
        assert _dagger(stored)["ref"]["entry_id"] is None, bad
        assert sheet_archive.RULE_REF not in json.dumps(_whole(stored)), bad
        read = await _read(api, db, new_id)
        assert _worked_out(read) == _worked_out(before), bad
        assert report["relinked"] == 0, bad


# ── Older files ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("version", ["17", "18", "19"])
async def test_an_older_files_sheet_comes_in_with_no_id_and_reads_as_it_did(
    api, world, db, version
):
    """A file from before schema 20 holds the old server's ids. They are
    dropped; the row keeps its name, kind, slug and its copy, and reads as
    such a row always has on a server that is not the one it came from. A
    ``rule_ref`` in such a file is not read."""
    seeded = await _seed(api, world, db)
    before = await _read(api, db, world.campaign.id)
    _content, _archive, data = await _export(api, world)
    # As the old export wrote it: the ids where they were.
    data["schema_version"] = version
    sheet = _file_page(data, "Ossian Vale")["sheet"]
    dagger = {
        "entry_id": str(seeded["ids"]["item/dagger"]),
        "pack_id": str(seeded["pack_id"]),
    }
    _dagger(sheet)["ref"].update(dagger)
    sheet["resources"]["conditions"]["sickened"]["ref"].update(
        entry_id=str(seeded["ids"]["condition/sickened"]),
        pack_id=str(seeded["pack_id"]),
    )
    sheet["source_ref"]["creation"]["picked"]["class"]["entry_id"] = str(
        seeded["ids"]["class/rogue"]
    )
    sheet["source_ref"]["levels"]["6"]["choices"]["feat"].update(dagger)

    new_id, report = await _import(api, _zip(data))

    # The pack is here, at the same version, and still nothing is linked.
    assert report == NOTHING
    stored = await _stands_alone(api, db, new_id, seeded, before)
    assert stored.resources["conditions"]["sickened"]["ref"] == {
        "slug": "sickened",
        "name": "Sickened",
    }
    assert stored.source_ref["creation"]["picked"]["class"] == {"name": "Rogue"}
    assert stored.source_ref["levels"]["6"]["choices"] == {"feat": {}}


# ── One look for the whole file ──────────────────────────────────────────────


async def test_a_sheets_rows_and_the_shelfs_rules_share_one_bound(
    api, world, db, monkeypatch
):
    """The shelf's rules are looked for first, so with room for one record a
    rule card keeps its link and the sheet's row stands alone."""
    seeded = await _seed(api, world, db)
    before = await _read(api, db, world.campaign.id)
    card = await api(
        "dana",
        "POST",
        f"/api/sessions/{world.played.id}/shelf",
        json={
            "card_kind": "rule",
            "reference_entry_id": str(seeded["ids"]["item/rapier"]),
        },
    )
    assert card.status_code == 201, card.text
    content, _archive, _data = await _export(api, world)

    new_id, report = await _import(api, content)
    assert report == {**NOTHING, "relinked": 2}

    monkeypatch.setattr(rules_archive, "REFS_MAX", 1)
    new_id, report = await _import(api, content)
    assert report["relinked"] == 1 and report["left_alone"] == 1
    read = await _read(api, db, new_id)
    assert _dagger(read)["gone"] is not None
    assert _worked_out(read) == _worked_out(before)


def test_ids_are_taken_out_and_put_back_wherever_a_sheet_keeps_one():
    """The values' own shape (a choice from content), which no fixture sets:
    ``{"name", "entry_id", "pack_id", "slug"}``."""
    entry, pack = uuid.uuid4(), uuid.uuid4()
    named = {
        "pack": {"key": "k", "scope": "instance", "system_key": "pf2e"},
        "kind": "class",
        "slug": "rogue",
    }
    data = {
        "class": {
            "name": "Rogue",
            "entry_id": str(entry),
            "pack_id": str(pack),
            "slug": "rogue",
        },
        "hp.max": 52,
        "languages": ["Common", {"name": "Elven", "entry_id": str(uuid.uuid4())}],
        # Not an id, so not ours to take.
        "odd": {"entry_id": 7, "pack_id": "the red one"},
    }
    out = sheet_archive._ids_out(data, {entry: named}, {})
    assert out == {
        "class": {"name": "Rogue", "slug": "rogue", "rule_ref": named},
        "hp.max": 52,
        "languages": ["Common", {"name": "Elven"}],
        "odd": {"entry_id": 7, "pack_id": "the red one"},
    }
    assert data["class"]["entry_id"] == str(entry)

    ref = rules_archive.read(named)
    here = rules_archive.Found(
        entry_id=uuid.uuid4(), pack_id=uuid.uuid4(), other_version=False
    )
    links = rules_archive.Links(reads=True, _found={ref: here})
    back = sheet_archive._ids_here(out, links)
    assert back["class"] == {
        "name": "Rogue",
        "slug": "rogue",
        "entry_id": str(here.entry_id),
        "pack_id": str(here.pack_id),
    }
    assert links.report() == NOTHING
    # A file older than 20 is read with links that find nothing.
    assert sheet_archive._ids_here(out, rules_archive.Links())["class"] == {
        "name": "Rogue",
        "slug": "rogue",
    }
    # A pack's part alone names a record whose id is stale.
    stale = sheet_archive._ids_out(
        {
            "entry_id": str(uuid.uuid4()),
            "pack_id": str(pack),
            "kind": "item",
            "slug": "x",
        },
        {},
        {pack: named["pack"]},
    )
    assert stale == {
        "kind": "item",
        "slug": "x",
        "rule_ref": {"pack": named["pack"], "kind": "item", "slug": "x"},
    }
