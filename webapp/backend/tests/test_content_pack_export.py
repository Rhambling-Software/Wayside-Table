"""Exporting a pack, and what it refuses to carry (#553 §6).

Export is the one operation that hands content to somebody else, so its default
is to withhold. The tests below pin the three answers: a record whose own
licence permits redistribution goes; a record in a native pack whose manifest
permits it goes; anything else is named in ``withheld`` with a reason, so the
person exporting can see exactly what did not come with them.
"""

from __future__ import annotations

import io
import json
import zipfile

from httpx import AsyncClient
from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.models.content_pack import ContentPack
from tests.content_pack_support import (
    AFFIRMED,
    CLOSED_LICENCE,
    ORC_LIKE_LICENCE,
    creature,
    qbpack_bytes,
    upload_files,
)
from tests.test_content_pack_sheet_definitions import _upload, pack as sheet_pack
from tests.test_reference_search import make_entry, make_pack


def read_export(payload: bytes) -> tuple[dict, list[dict]]:
    archive = zipfile.ZipFile(io.BytesIO(payload))
    manifest = json.loads(archive.read("manifest.json"))
    lines = archive.read("records.jsonl").decode("utf-8").splitlines()
    return manifest, [json.loads(line) for line in lines if line.strip()]


async def test_a_native_redistributable_pack_exports_its_records(
    admin_client: AsyncClient, db
):
    pack = await make_pack(
        db, key="emberhollow-bestiary", licence=dict(ORC_LIKE_LICENCE)
    )
    await make_entry(
        db,
        pack,
        slug="fen-drake",
        name="Fen Drake",
        summary="A drake that nests in peat.",
        body_md="It smells of wet smoke.",
    )

    resp = await admin_client.get(f"/api/admin/content-packs/{pack.id}/export")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    assert "emberhollow-bestiary.qbpack" in resp.headers["content-disposition"]

    manifest, records = read_export(resp.content)
    assert manifest["format"] == "questboard-pack"
    assert manifest["system_key"] == "dnd5e"
    assert manifest["counts"]["records"] == 1
    assert manifest["withheld"] == []
    assert [record["name"] for record in records] == ["Fen Drake"]
    # The licence notice travels with what it covers.
    assert any(
        notice["notice"] == ORC_LIKE_LICENCE["notice"] for notice in manifest["notices"]
    )


async def test_export_withholds_non_redistributable_records_and_lists_them(
    admin_client: AsyncClient, db
):
    pack = await make_pack(db, key="mixed-pack", licence=dict(ORC_LIKE_LICENCE))
    await make_entry(db, pack, slug="fen-drake", name="Fen Drake")
    await make_entry(
        db,
        pack,
        slug="hollow-king",
        name="Hollow King",
        licence=dict(CLOSED_LICENCE),
    )

    resp = await admin_client.get(f"/api/admin/content-packs/{pack.id}/export")
    assert resp.status_code == 200
    assert resp.headers["x-content-pack-withheld"] == "1"

    manifest, records = read_export(resp.content)
    assert [record["name"] for record in records] == ["Fen Drake"]
    assert manifest["withheld"] == [
        {
            "kind": "creature",
            "slug": "hollow-king",
            "name": "Hollow King",
            "reason": "its licence does not permit redistribution",
        }
    ]


async def test_a_pack_with_no_licence_exports_nothing_and_says_why(
    admin_client: AsyncClient, db
):
    """The default is to withhold — an unknown licence is not a permission."""
    pack = await make_pack(db, key="unknown-licence", licence={})
    await make_entry(db, pack, slug="fen-drake", name="Fen Drake")

    resp = await admin_client.get(f"/api/admin/content-packs/{pack.id}/export")
    manifest, records = read_export(resp.content)
    assert records == []
    assert manifest["counts"]["records"] == 0
    assert "no basis" in manifest["withheld"][0]["reason"]


async def test_a_record_carrying_its_own_permission_survives_a_closed_pack(
    admin_client: AsyncClient, db
):
    pack = await make_pack(db, key="closed-pack", licence=dict(CLOSED_LICENCE))
    await make_entry(db, pack, slug="fen-drake", name="Fen Drake")
    await make_entry(
        db,
        pack,
        slug="cinder-moth",
        name="Cinder Moth",
        licence=dict(ORC_LIKE_LICENCE),
    )

    resp = await admin_client.get(f"/api/admin/content-packs/{pack.id}/export")
    manifest, records = read_export(resp.content)
    assert [record["name"] for record in records] == ["Cinder Moth"]
    assert [row["name"] for row in manifest["withheld"]] == ["Fen Drake"]


async def test_a_redistributable_non_native_pack_still_withholds_its_records(
    admin_client: AsyncClient, db
):
    """A pack's own word does not extend to records extracted from elsewhere."""
    pack = await make_pack(db, key="foundry-import", licence=dict(ORC_LIKE_LICENCE))
    pack.format = "foundry"
    await db.flush()
    await make_entry(db, pack, slug="fen-drake", name="Fen Drake")

    resp = await admin_client.get(f"/api/admin/content-packs/{pack.id}/export")
    manifest, records = read_export(resp.content)
    assert records == []
    assert "does not say" in manifest["withheld"][0]["reason"]


async def test_exporting_is_audited(admin_client: AsyncClient, db):
    pack = await make_pack(
        db, key="emberhollow-bestiary", licence=dict(ORC_LIKE_LICENCE)
    )
    await make_entry(db, pack, slug="fen-drake", name="Fen Drake")
    await admin_client.get(f"/api/admin/content-packs/{pack.id}/export")

    row = (
        await db.execute(
            select(AuditLog).where(AuditLog.event == "content_pack.export")
        )
    ).scalar_one()
    assert row.context["included"] == 1
    assert row.context["withheld"] == 0


async def test_a_gm_can_export_their_own_campaign_pack(
    gm_client: AsyncClient, campaign, game_systems, db
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/content-packs",
        files=upload_files(qbpack_bytes(), "emberhollow.qbpack"),
        data={"system_key": "dnd5e", **AFFIRMED},
    )
    assert resp.status_code == 201, resp.text
    pack_id = resp.json()["pack"]["id"]

    exported = await gm_client.get(
        f"/api/campaigns/{campaign.id}/content-packs/{pack_id}/export"
    )
    assert exported.status_code == 200
    manifest, records = read_export(exported.content)
    assert [record["name"] for record in records] == ["Gloomfen Warden"]
    # Visibility round-trips, so a GM-only record stays GM-only on re-import.
    assert records[0]["visibility"] == "gm"


async def test_an_exported_pack_can_be_imported_again(
    admin_client: AsyncClient, game_systems, db
):
    """The native format is a round trip, not just an output format."""
    first = await admin_client.post(
        "/api/admin/content-packs",
        files=upload_files(qbpack_bytes(), "emberhollow.qbpack"),
        data={"system_key": "dnd5e", **AFFIRMED},
    )
    assert first.status_code == 201, first.text
    pack_id = first.json()["pack"]["id"]

    exported = await admin_client.get(f"/api/admin/content-packs/{pack_id}/export")
    assert exported.status_code == 200

    again = await admin_client.post(
        "/api/admin/content-packs",
        files=upload_files(exported.content, "emberhollow-bestiary.qbpack"),
        data={"system_key": "dnd5e", **AFFIRMED},
    )
    assert again.status_code == 201, again.text
    assert again.json()["pack"]["id"] == pack_id
    assert again.json()["pack"]["counts"]["records"] == 1


async def test_a_records_own_notice_leaves_with_it(
    admin_client: AsyncClient, game_systems
):
    """A licence that asks for its notice to be kept is broken by a copy
    without it, whoever's licence the pack itself carries (#1741)."""
    own = {
        "id": "x-1",
        "name": "Marsh Licence",
        "url": None,
        "notice": "Words by Nell Ardwick.",
        "redistributable": True,
    }
    resp = await admin_client.post(
        "/api/admin/content-packs",
        files=upload_files(qbpack_bytes([creature(licence=own)]), "x.qbpack"),
        data={"system_key": "dnd5e", **AFFIRMED},
    )
    pack_id = resp.json()["pack"]["id"]
    resp = await admin_client.get(f"/api/admin/content-packs/{pack_id}/export")
    described, _records = read_export(resp.content)
    assert "Words by Nell Ardwick." in [one["notice"] for one in described["notices"]]


async def test_the_sheets_of_a_pack_with_no_licence_are_withheld(
    admin_client: AsyncClient, game_systems, db
):
    async def _sheets() -> list[str]:
        resp = await admin_client.get(f"/api/admin/content-packs/{pack_id}/export")
        names = zipfile.ZipFile(io.BytesIO(resp.content)).namelist()
        return [name for name in names if name.startswith("sheets/")]

    pack_id = (await _upload(admin_client, sheet_pack())).json()["pack"]["id"]
    assert await _sheets()
    row = await db.scalar(select(ContentPack))
    row.licence = {}
    await db.flush()
    assert await _sheets() == []
