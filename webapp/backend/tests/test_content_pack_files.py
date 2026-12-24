"""Pack files that are damaged, odd or badly named, and imports that stop (#1744).

Every text here is invented, like the rest of the content-pack fixtures.
"""
# ruff: noqa: F811

from __future__ import annotations

import io
import json
import os
import zipfile
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.content_pack import ContentPack, utcnow
from app.models.lore_entry import LoreEntry
from app.models.reference_entry import ReferenceEntry
from app.reference import clean, import_service, make_ours
from app.reference.adapters.base import AdapterError
from app.reference.adapters.foundry_maps.pf2e import _condition_modifiers
from app.reference.adapters.orcbrew import OrcbrewAdapter
from app.tasks import content_pack_tasks
from tests.content_pack_support import (
    AFFIRMED,
    creature,
    json_array_bytes,
    manifest,
    qbpack_bytes,
    upload_files,
)
from tests.test_content_pack_task import _importing_pack, task_db  # noqa: F401
from tests.test_reference_search import make_entry, make_pack

ADMIN = "/api/admin/content-packs"
ORCBREW = (
    Path(__file__).parent / "fixtures/reference/orcbrew/thornhollow-reaches.orcbrew"
)


async def upload(client, payload, name="x.qbpack", **data):
    return await client.post(
        ADMIN,
        files=upload_files(payload, name),
        data={**AFFIRMED, "system_key": "dnd5e", **data},
    )


async def from_url(client, **body):
    return await client.post(
        ADMIN,
        json={
            "affirmed": True,
            "affirmation_version": AFFIRMED["affirmation_version"],
            **body,
        },
    )


def _zip(records: str) -> bytes:
    """A pack whose records are *records* exactly, valid or not."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest()))
        archive.writestr("records.jsonl", records)
    return buffer.getvalue()


def _corrupt() -> bytes:
    data = bytearray(_zip(json.dumps(creature(body_md="fen " * 500))))
    start = data.find(b"records.jsonl") + 20
    for index in range(start, start + 40):
        data[index] ^= 0xFF
    return bytes(data)


def _encrypted() -> bytes:
    """A zip whose headers all say that its files need a password."""
    data = bytearray(_zip(json.dumps(creature())))
    for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        at = data.find(signature)
        while at != -1:
            data[at + offset] |= 1
            at = data.find(signature, at + 4)
    return bytes(data)


def _nested(levels: int) -> str:
    return (
        '{"kind": "creature", "name": "Moth", "extra": '
        + '{"a":' * levels
        + "1"
        + "}" * (levels + 1)
    )


_CSV = b"kind,name,level,traits,summary,body\n"


@pytest.mark.parametrize(
    "payload, name, says",
    [
        (_corrupt(), "x.qbpack", clean.DAMAGED),
        (_encrypted(), "x.qbpack", clean.LOCKED),
        (_zip(_nested(60_000)), "x.qbpack", clean.TOO_DEEP),
        (_zip(_nested(300)), "x.qbpack", clean.TOO_DEEP),
        (
            _CSV + b"creature,Moth,1,a,b," + b"x" * 140_000 + b"\n",
            "x.csv",
            clean.LONG_CELL,
        ),
    ],
    ids=["corrupt", "encrypted", "very_deep", "deep", "long_cell"],
)
async def test_a_file_that_cannot_be_read_says_why(
    admin_client, game_systems, payload, name, says
):
    response = await upload(admin_client, payload, name)
    assert response.status_code == 400, response.text
    assert response.json()["detail"] == says


async def test_what_the_database_refuses_is_taken_out(admin_client, game_systems, db):
    record = creature(name="Fen \ud800Moth", body_md="It wa\x00its.")
    record["extra"] = {"wing\x00s": ["tw\x00o", float("nan")]}
    response = await upload(admin_client, _zip(json.dumps(record)))
    assert response.status_code == 201, response.text
    row = (await db.scalars(select(ReferenceEntry))).one()
    assert (row.name, row.body_md) == ("Fen Moth", "It waits.")
    assert "\\u0000" not in json.dumps(row.extra)


def test_cleaning_goes_into_everything_an_adapter_returns():
    @dataclass(frozen=True)
    class Held:
        text: str
        more: dict

    found = clean.cleaned(
        Held("a\x00", {"b\x00": ("c\x00", float("inf"), 1.5, 7, True, None)})
    )
    assert found == Held("a", {"b": ("c", None, 1.5, 7, True, None)})


def test_a_fault_of_our_own_is_not_called_a_damaged_file():
    with pytest.raises(AttributeError):
        with clean.readable("x"):
            raise AttributeError("ours")
    with pytest.raises(AdapterError, match="^said already$"):
        with clean.readable("x"):
            raise AdapterError("said already")


@pytest.mark.parametrize(
    "fault",
    [
        EOFError(),
        OverflowError("cannot convert float infinity to integer"),
        zipfile.BadZipFile("Bad CRC-32 for file 'records.jsonl'"),
    ],
    ids=["cut_short", "too_large", "bad_checksum"],
)
def test_a_readers_own_error_is_called_a_damaged_file(fault):
    with pytest.raises(AdapterError) as told:
        with clean.readable("x"):
            raise fault
    assert str(told.value) == clean.DAMAGED


async def test_the_packs_own_details_are_cleaned_too(admin_client, game_systems, db):
    payload = qbpack_bytes(pack_manifest=manifest(name="Ember\x00hol\ud800low"))
    response = await upload(admin_client, payload)
    assert response.status_code == 201, response.text
    pack = (await db.scalars(select(ContentPack))).one()
    assert pack.name == "Emberhollow"


def test_a_warning_from_an_adapter_is_cleaned():
    meta = SimpleNamespace(extra={"warnings": ["Moth\x00 has no level.", "\x00"]})
    outcome = import_service.NormalisedPack(meta=meta)
    import_service._collect_adapter_warnings(outcome, meta)
    assert outcome.warnings == ["Moth has no level."]


@pytest.mark.parametrize(
    "given, kept",
    [
        ("bestiary.qbpack", "bestiary.qbpack"),
        ("../../etc/moths.json", "moths.json"),
        ("C:\\packs\\moths.json", "moths.json"),
        ("mo\x00ths.json", "moths.json"),
        ("a" * 300 + ".json", "a" * 195 + ".json"),
        ("é" * 300 + ".json", "é" * 97 + ".json"),
        ("..", "content-pack"),
        ("", "content-pack"),
        (None, "content-pack"),
    ],
)
def test_a_file_name_is_made_safe(given, kept):
    assert clean.filename(given) == kept


async def test_a_very_long_file_name_is_accepted(admin_client, game_systems, db):
    response = await upload(admin_client, qbpack_bytes(), "a" * 300 + ".qbpack")
    assert response.status_code == 201, response.text
    pack = (await db.scalars(select(ContentPack))).one()
    assert len(pack.source["filename"]) == clean.MAX_FILENAME_BYTES


async def test_a_large_upload_is_named_after_its_file(
    admin_client, game_systems, monkeypatch, tmp_path
):
    """A bare list of records has only the file's name to be called by."""
    monkeypatch.setattr(import_service, "SYNC_IMPORT_BYTES", 10)
    monkeypatch.setattr(import_service, "staging_root", lambda: tmp_path)
    monkeypatch.setattr(
        content_pack_tasks.import_content_pack, "delay", lambda **kwargs: None
    )
    response = await upload(admin_client, json_array_bytes(), "fen-moths.json")
    assert response.status_code == 201, response.text
    assert response.json()["mode"] == "queued"
    assert response.json()["pack"]["key"] == "fen-moths"


def test_unstaging_takes_the_folder_too(monkeypatch, tmp_path):
    monkeypatch.setattr(import_service, "staging_root", lambda: tmp_path)
    path = import_service.stage(b"x", "moths.json")
    import_service.unstage(path)
    assert list(tmp_path.iterdir()) == []


# ── Addresses and fields ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "url",
    ["http://[::1", "https://x.invalid:99999/a", "https://x.invalid:port/a"],
)
async def test_an_address_that_is_not_one_is_refused(admin_client, game_systems, url):
    response = await from_url(admin_client, url=url)
    assert response.status_code == 400, response.text
    assert "isn't a web address" in response.json()["detail"]


async def test_an_address_only_the_client_refuses_is_refused(monkeypatch):
    monkeypatch.setattr(import_service, "_is_private_host", lambda host: False)
    with pytest.raises(import_service.PackFetchError, match="isn't a web address"):
        await import_service.fetch_pack("https://x.invalid/a\x07.json")


def test_a_host_name_that_cannot_be_looked_up_is_refused(monkeypatch):
    def getaddrinfo(*args, **kwargs):
        raise UnicodeError("label too long")

    monkeypatch.setattr(import_service.socket, "getaddrinfo", getaddrinfo)
    with pytest.raises(import_service.PackFetchError, match="Could not resolve"):
        import_service._is_private_host("a" * 70 + ".invalid")


@pytest.mark.parametrize(
    "field",
    ["url", "format", "system_key", "affirmation_version", "default_visibility"],
)
async def test_a_field_that_is_not_text_is_refused(admin_client, game_systems, field):
    body = {"url": "https://x.invalid/a.json", field: 7}
    response = await from_url(admin_client, **body)
    assert response.status_code == 400, response.text
    assert response.json()["detail"] == f"The {field} must be text."


# ── Two first imports ────────────────────────────────────────────────────────


@pytest.mark.parametrize("sync_bytes", [10_000_000, 10], ids=["direct", "queued"])
async def test_the_second_of_two_first_imports_is_told(
    admin_client, game_systems, db, monkeypatch, tmp_path, sync_bytes
):
    await make_pack(db, key="emberhollow-bestiary")
    await db.commit()

    async def nothing_yet(*args, **kwargs):
        return None

    monkeypatch.setattr(import_service, "find_pack", nothing_yet)
    monkeypatch.setattr(import_service, "SYNC_IMPORT_BYTES", sync_bytes)
    monkeypatch.setattr(import_service, "staging_root", lambda: tmp_path)
    response = await upload(admin_client, qbpack_bytes())
    assert response.status_code == 409, response.text
    assert "already being added" in response.json()["detail"]
    assert list(tmp_path.iterdir()) == []


def test_another_broken_constraint_is_not_called_a_clash():
    with pytest.raises(IntegrityError):
        with import_service.first_import_alone():
            raise IntegrityError("INSERT", {}, Exception("fk_something_else"))


# ── The hourly sweep ─────────────────────────────────────────────────────────


@pytest.fixture
def staging(monkeypatch, tmp_path):
    monkeypatch.setattr(import_service, "staging_root", lambda: tmp_path)
    return tmp_path


def _aged(path: Path, hours: float) -> Path:
    when = (utcnow() - timedelta(hours=hours)).timestamp()
    os.utime(path, (when, when))
    return path


async def test_an_import_nobody_finished_is_ended(task_db, game_systems, staging):
    stuck = await _importing_pack(task_db, game_systems, key="stuck")
    stuck.updated_at = utcnow() - timedelta(hours=7)
    working = await _importing_pack(task_db, game_systems, key="working")
    working.updated_at = utcnow() - timedelta(hours=5)
    await task_db.flush()

    result = await content_pack_tasks._sweep_stuck_imports_async()

    assert result["ended"] == 1
    assert (stuck.status, stuck.status_detail) == ("failed", content_pack_tasks.STUCK)
    assert working.status == "importing"


async def test_an_update_nobody_finished_leaves_the_pack_in_use(task_db, staging):
    packs = {}
    for key, hours in (("stuck", 7), ("working", 5)):
        packs[key] = await make_pack(task_db, key=key)
        packs[key].pending_update = {
            "state": "reading",
            "version": "2.0",
            "at": (utcnow() - timedelta(hours=hours)).isoformat(),
        }
    await task_db.flush()

    result = await content_pack_tasks._sweep_stuck_imports_async()

    assert result["ended"] == 1
    assert packs["stuck"].status == "active"
    assert packs["stuck"].pending_update["state"] == "failed"
    assert packs["stuck"].pending_update["detail"] == content_pack_tasks.STUCK
    assert packs["working"].pending_update["state"] == "reading"


def test_an_import_that_finished_after_it_was_listed_is_left_alone():
    long_ago = (utcnow() - timedelta(days=9)).isoformat()
    for pending in (None, {"state": "ready", "at": long_ago}):
        pack = SimpleNamespace(status="active", pending_update=pending)
        assert content_pack_tasks._started(pack) > utcnow()


async def test_files_left_behind_are_deleted(task_db, staging):
    old = _aged(import_service.stage(b"x", "old.json"), 7)
    new = _aged(import_service.stage(b"x", "new.json"), 5)
    flat = staging / "from-an-earlier-version.json"
    flat.write_bytes(b"x")
    _aged(flat, 7)

    result = await content_pack_tasks._sweep_stuck_imports_async()

    assert result["files"] == 2
    assert not old.parent.exists() and not flat.exists()
    assert new.exists()


# ── What the adapters read ───────────────────────────────────────────────────


async def test_a_pack_keeps_the_line_separators_in_its_text(
    admin_client, game_systems, db
):
    text = "One\u2028two\u0085three"
    first = await upload(admin_client, qbpack_bytes([creature(body_md=text)]))
    assert first.status_code == 201, first.text
    out = await admin_client.get(f"{ADMIN}/{first.json()['pack']['id']}/export")
    again = await upload(admin_client, out.content)
    assert again.status_code == 201, again.text
    assert again.json()["pack"]["counts"]["records"] == 1


def _orcbrew(path: Path):
    meta, records = OrcbrewAdapter().read(path, system_hint=None)
    return meta, list(records)


def test_an_orcbrew_export_of_everything_reads_each_source(tmp_path):
    one = ORCBREW.read_text()
    _meta, alone = _orcbrew(ORCBREW)
    path = tmp_path / "all.orcbrew"
    path.write_text(f'{{"First Book" {one} "Second Book" {one}}}')
    _meta, records = _orcbrew(path)
    assert [(r.kind, r.name) for r in records] == [(r.kind, r.name) for r in alone] * 2
    assert {r.source_ref["source"] for r in records} == {"First Book", "Second Book"}


def test_an_orcbrew_switch_is_not_a_record(tmp_path):
    meta, alone = _orcbrew(ORCBREW)
    path = tmp_path / "off.orcbrew"
    path.write_text(ORCBREW.read_text().replace("{", "{:disabled? true ", 1))
    switched, records = _orcbrew(path)
    assert len(records) == len(alone)
    assert switched.extra.get("warnings") == meta.extra.get("warnings")


def test_an_orcbrew_entry_with_no_pack_goes_by_its_source(tmp_path):
    path = tmp_path / "all.orcbrew"
    path.write_text(
        '{"First Book" {:orcpub.dnd.e5/spells {:fen-light {:name "Fen Light"}}}}'
    )
    meta, _records = _orcbrew(path)
    assert meta.name == "First Book"


@pytest.mark.parametrize(
    "selector, targets",
    [
        (["cha-based", "int-based", "wis-based"], ["attr.mental"]),
        (["wis-based"], ["attr.wis"]),
        (["int-based", "cha-based"], ["attr.int", "attr.cha"]),
        (["cha-based", "int-based", "wis-based", "dex-based"], None),
    ],
)
def test_a_condition_lowers_what_uses_a_mental_attribute(selector, targets):
    rule = {"key": "FlatModifier", "selector": selector, "value": "-@item.badge.value"}
    found = _condition_modifiers({"system": {"rules": [rule]}})
    expected = targets or ["attr.mental", "attr.dex"]
    assert [modifier["target"] for modifier in found] == expected


# ── Make it ours ─────────────────────────────────────────────────────────────


async def _make_ours(client, db, campaign, *, title="Marsh viper", **entry):
    pack = await make_pack(db, key="emberhollow-bestiary")
    made = await make_entry(db, pack, slug="marsh-viper", name="Marsh viper", **entry)
    await db.commit()
    return await client.post(
        f"/api/reference/{made.id}/make-ours",
        json={"campaign_id": str(campaign.id), "title": title},
    )


@pytest.mark.parametrize(
    "kind, page",
    [("creature", "creature"), ("item", "artifact"), ("spell", "concept")],
)
async def test_the_page_is_of_the_right_kind_and_has_the_text(
    gm_client, campaign, db, kind, page
):
    response = await _make_ours(
        gm_client, db, campaign, title="  Our viper ", kind=kind, body_md="It waits."
    )
    assert response.status_code == 201, response.text
    made = (await db.scalars(select(LoreEntry))).one()
    source = (await db.scalars(select(ReferenceEntry))).one()
    assert made.source_reference_entry_id == source.id
    assert made.title == "Our viper"
    assert made.entry_type.value == page
    assert made.body.startswith("It waits.\n\nFrom ")
    assert made.audience_kind == "gm"


async def test_a_blank_name_is_refused(gm_client, campaign, db):
    response = await _make_ours(gm_client, db, campaign, title="   ")
    assert response.status_code == 400
    assert response.json()["detail"] == "Give the page a name."
    assert (await db.scalars(select(LoreEntry))).all() == []


def test_the_credit_names_the_pack_and_its_license():
    entry = {
        "body_md": "It waits.",
        "source": {"pack_name": "Emberhollow", "publisher": "Fen Press"},
        "licence": {"name": "Open Terms", "url": "https://x.invalid/t", "notice": "N."},
    }
    assert make_ours.page_body(entry) == (
        "It waits.\n\nFrom Emberhollow, Fen Press. "
        "License: Open Terms (https://x.invalid/t). N."
    )
    entry["licence"]["notice"] = "N" * 501
    assert "NNN" not in make_ours.page_body(entry)
    assert make_ours.page_body({**entry, "body_md": ""}) == ""
