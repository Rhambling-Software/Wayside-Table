"""A pack that is off, failed or half read, and who is told what (#1737 to #1742).

Turning a pack off is an administrator's decision about its content. These
tests hold it against everything else that touches the same row: a notice, a
new upload, an import already running, and the campaign that uses the pack.
"""
# ruff: noqa: F811

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import DataError

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.content_pack import ContentPack
from app.models.lore_entry import LoreEntry
from app.models.reference_entry import ReferenceEntry
from app.reference import import_service
from app.services import wiki_facts
from app.tasks.content_pack_tasks import _import_content_pack_async
from tests.content_pack_support import (
    AFFIRMED,
    creature,
    manifest,
    qbpack_bytes,
    upload_files,
)
from tests.test_content_notices import (  # noqa: F401
    _act,
    _file_notice,
    admin_campaign,
)
from tests.test_content_pack_sheet_definitions import _rows, _upload, pack
from tests.test_content_pack_task import _importing_pack, task_db  # noqa: F401
from tests.test_reference_search import make_entry, make_pack

ADMIN = "/api/admin/content-packs"
PAGE = "/api/game-systems/dnd5e/reference/page"


async def up(client, payload, *, url=ADMIN, system_key="dnd5e"):
    return await client.post(
        url,
        files=upload_files(payload, "x.qbpack"),
        data={**AFFIRMED, "system_key": system_key},
    )


async def found(client, q, **params) -> int:
    resp = await client.get(PAGE, params={"q": q, **params})
    assert resp.status_code == 200, resp.text
    return resp.json()["total"]


async def run_task(pack_id, path, **extra) -> dict:
    return await _import_content_pack_async(
        pack_id=str(pack_id),
        staged_path=str(path),
        filename="x.qbpack",
        format_hint=None,
        default_visibility="members",
        user_id=None,
        **extra,
    )


@pytest.fixture
def kept_on_rollback(task_db, monkeypatch):
    """The worker's rollback reaches back to its last commit. Here that is the
    whole test, so it goes back to a savepoint taken before the import."""
    state = {}

    async def _begin():
        state["point"] = await task_db.begin_nested()

    async def _rollback():
        if state["point"].is_active:
            await state["point"].rollback()

    monkeypatch.setattr(task_db, "rollback", _rollback)
    return _begin


async def statuses(db) -> list[str]:
    rows = await _rows(db)
    for row in rows:
        await db.refresh(row)
    return [row.status for row in rows]


# ── Off means off ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("op", ["disable", "remove_pack"])
async def test_a_notice_takes_the_packs_sheet_definitions_with_it(
    admin_client, game_systems, db, op
):
    pack_id = (await _upload(admin_client, pack())).json()["pack"]["id"]
    notice = await _file_notice(admin_client)
    resp = await _act(admin_client, notice["id"], [{"op": op, "pack_id": pack_id}])
    assert resp.status_code == 200, resp.text
    assert await statuses(db) == ["deprecated"]


async def test_a_notice_turning_a_pack_on_again_brings_its_definitions_back(
    admin_client, game_systems, db
):
    pack_id = (await _upload(admin_client, pack())).json()["pack"]["id"]
    notice = await _file_notice(admin_client)
    for op in ("disable", "enable"):
        resp = await _act(admin_client, notice["id"], [{"op": op, "pack_id": pack_id}])
        assert resp.status_code == 200, resp.text
    assert await statuses(db) == ["active"]


async def test_removing_a_record_leaves_the_pack_off_with_its_reason(
    admin_client, game_systems, db
):
    row = await make_pack(db, key="p1")
    alder = await make_entry(db, row, slug="a", name="Alder")
    await make_entry(db, row, slug="b", name="Birch")
    notice = await _file_notice(admin_client)
    target = {"pack_id": str(row.id)}
    resp = await _act(admin_client, notice["id"], [{"op": "disable", **target}])
    assert resp.status_code == 200, resp.text
    await db.refresh(row)
    reason = row.status_detail
    assert reason
    resp = await _act(
        admin_client,
        notice["id"],
        [{"op": "remove_records", "record_ids": [str(alder.id)], **target}],
    )
    assert resp.status_code == 200, resp.text
    await db.refresh(row)
    assert row.status == "disabled"
    assert row.status_detail.startswith(f"{reason} 1 record removed on ")


async def test_a_gm_cannot_undo_an_administrators_decision(
    gm_client, dnd5e_campaign, db
):
    url = f"/api/campaigns/{dnd5e_campaign.id}/content-packs"
    resp = await up(gm_client, qbpack_bytes(), url=url)
    assert resp.status_code == 201, resp.text
    row = await db.get(ContentPack, uuid.UUID(resp.json()["pack"]["id"]))
    row.status = "disabled"
    row.status_detail = "Off after a notice"
    await db.flush()

    again = await up(gm_client, qbpack_bytes(), url=url)
    assert 400 <= again.status_code < 500
    assert "An administrator turned this pack off" in again.json()["detail"]
    for resp in (
        await gm_client.get(f"{url}/{row.id}/export"),
        await gm_client.delete(f"{url}/{row.id}"),
    ):
        assert resp.status_code == 409, resp.text
        assert "An administrator turned this pack off" in resp.json()["detail"]
    await db.refresh(row)
    assert (row.status, row.status_detail) == ("disabled", "Off after a notice")


async def test_an_administrators_new_file_does_not_turn_the_pack_on(
    admin_client, game_systems, db
):
    resp = await up(admin_client, qbpack_bytes())
    pack_id = resp.json()["pack"]["id"]
    resp = await admin_client.post(
        f"{ADMIN}/{pack_id}/disable", json={"reason": "Off for now"}
    )
    assert resp.status_code == 200, resp.text
    newer = qbpack_bytes(
        [creature(slug="cinder-moth", name="Cinder Moth")],
        pack_manifest=manifest(version="2.0"),
    )
    resp = await up(admin_client, newer)
    assert resp.status_code == 201, resp.text
    row = await db.get(ContentPack, uuid.UUID(pack_id))
    await db.refresh(row)
    assert (row.status, row.version) == ("disabled", "2.0")
    names = (await db.execute(select(ReferenceEntry.name))).scalars().all()
    assert names == ["Cinder Moth"]
    assert await found(admin_client, "Cinder") == 0


async def test_a_pack_turned_off_while_it_loads_stays_off(
    admin_client, game_systems, task_db, tmp_path
):
    row = await _importing_pack(task_db, game_systems)
    resp = await admin_client.post(f"{ADMIN}/{row.id}/disable", json={"reason": "no"})
    assert resp.status_code == 200, resp.text
    path = tmp_path / "p.qbpack"
    path.write_bytes(qbpack_bytes())
    result = await run_task(row.id, path)
    await task_db.refresh(row)
    assert (result["status"], row.status) == ("disabled", "disabled")


@pytest.mark.parametrize(
    ("status", "said"),
    [
        ("failed", "nothing to turn on"),
        ("active", "already on"),
        ("importing", "still loading"),
    ],
)
async def test_only_a_pack_that_is_off_can_be_turned_on(
    admin_client, game_systems, db, status, said
):
    row = await make_pack(db, key="broken", status=status)
    resp = await admin_client.post(f"{ADMIN}/{row.id}/enable")
    assert resp.status_code == 409, resp.text
    assert said in resp.json()["detail"]
    await db.refresh(row)
    assert row.status == status


async def test_a_page_takes_no_facts_from_a_pack_it_cannot_use(
    db, game_systems, campaign, gm_user
):
    row = await make_pack(db, key="p1")
    entry = await make_entry(db, row, slug="a", name="Alder Blade")
    entry.fields = {"price": "35 gp"}
    await db.flush()
    page = SimpleNamespace(source_reference_entry_id=entry.id, campaign_id=campaign.id)

    async def facts():
        return await wiki_facts._rules(
            db, page, SimpleNamespace(is_gm=False), {"price"}
        )

    assert await facts()
    row.status = "disabled"
    await db.flush()
    assert await facts() == {}

    other = Campaign(name="Elsewhere", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    row.status, row.scope, row.campaign_id = "active", "campaign", other.id
    await db.flush()
    assert await facts() == {}


async def test_a_pack_removed_while_its_file_is_read_stays_removed(
    game_systems, task_db, monkeypatch, tmp_path, kept_on_rollback
):
    row = await _importing_pack(task_db, game_systems)
    pack_id = row.id
    await kept_on_rollback()
    read = import_service.normalise

    async def _and_then_removed(*args, **kwargs):
        outcome = await read(*args, **kwargs)
        await task_db.execute(delete(ContentPack).where(ContentPack.id == pack_id))
        return outcome

    monkeypatch.setattr(import_service, "normalise", _and_then_removed)
    path = tmp_path / "p.qbpack"
    path.write_bytes(qbpack_bytes())

    assert (await run_task(pack_id, path))["status"] == "gone"


# ── A newer file for a pack in use ───────────────────────────────────────────


async def test_a_pack_in_use_keeps_working_until_its_new_file_is_read(
    admin_client, game_systems, task_db, monkeypatch, tmp_path, kept_on_rollback
):
    resp = await up(admin_client, qbpack_bytes())
    pack_id = uuid.UUID(resp.json()["pack"]["id"])
    queued = []

    async def _enqueue(*args, **kwargs):
        queued.append((args, kwargs))

    monkeypatch.setattr(import_service, "SYNC_IMPORT_BYTES", 10)
    monkeypatch.setattr(import_service, "enqueue", _enqueue)
    bad = qbpack_bytes(
        [creature(), {"kind": "creature"}],
        pack_manifest=manifest(version="2.0", name="Version Two"),
    )
    resp = await up(admin_client, bad)
    assert resp.status_code in (201, 202), resp.text
    ((args, kwargs),) = queued
    assert "source" in str((args, kwargs)) and "system_id" in str((args, kwargs))

    row = await task_db.get(ContentPack, pack_id)
    await task_db.refresh(row)
    assert (row.status, row.version) == ("active", "1.0")
    assert row.pending_update["state"] == "reading"
    assert await found(admin_client, "Gloomfen") == 1

    await kept_on_rollback()
    path = tmp_path / "p.qbpack"
    path.write_bytes(bad)
    assert (await run_task(pack_id, path))["status"] == "failed"
    row = await task_db.get(ContentPack, pack_id, populate_existing=True)
    assert (row.status, row.version) == ("active", "1.0")
    assert row.pending_update["state"] == "failed"
    assert row.pending_update["detail"]
    assert await found(admin_client, "Gloomfen") == 1

    # Said at once when the file could not even be handed over to be read.
    async def _refuses(*args, **kwargs):
        raise ConnectionError("broker")

    with monkeypatch.context() as patch:
        patch.setattr(import_service, "enqueue", _refuses)
        resp = await up(admin_client, bad)
    assert resp.status_code == 400
    assert resp.json()["detail"] == import_service.NOT_QUEUED
    await task_db.refresh(row)
    assert (row.status, row.version) == ("active", "1.0")
    assert row.pending_update["detail"] == import_service.NOT_QUEUED

    # A file that loads clears what was said about the one that did not.
    path.write_bytes(qbpack_bytes(pack_manifest=manifest(version="3.0")))
    assert (await run_task(pack_id, path))["status"] == "active"
    await task_db.refresh(row)
    assert (row.version, row.pending_update) == ("3.0", None)


async def test_a_new_file_keeps_the_link_from_a_page_made_from_the_old_one(
    admin_client, admin_campaign, db
):
    assert (await up(admin_client, qbpack_bytes())).status_code == 201
    entry = (await db.execute(select(ReferenceEntry))).scalar_one()
    old = entry.id
    resp = await admin_client.post(
        f"/api/reference/{old}/make-ours",
        json={"campaign_id": str(admin_campaign.id), "title": "Our warden"},
    )
    assert resp.status_code == 201, resp.text
    page = await db.get(LoreEntry, uuid.UUID(resp.json()["lore_entry_id"]))
    db.expunge(entry)
    newer = qbpack_bytes(
        [creature(summary="Rewritten.")], pack_manifest=manifest(version="1.1")
    )
    assert (await up(admin_client, newer)).status_code == 201
    await db.refresh(page)
    assert page.source_reference_entry_id == old
    entry = await db.get(ReferenceEntry, old, populate_existing=True)
    assert entry.summary == "Rewritten."


async def test_a_definition_the_new_file_leaves_out_is_retired(
    admin_client, game_systems, db
):
    assert (await _upload(admin_client, pack())).status_code == 201
    resp = await _upload(admin_client, pack(documents={}))
    assert resp.status_code == 201, resp.text
    assert await statuses(db) == ["deprecated"]
    # Off and on again does not bring back what the file no longer carries.
    pack_id = resp.json()["pack"]["id"]
    await admin_client.post(f"{ADMIN}/{pack_id}/disable", json={"reason": "x"})
    assert (await admin_client.post(f"{ADMIN}/{pack_id}/enable")).status_code == 200
    assert await statuses(db) == ["deprecated"]


async def test_moving_a_pack_to_another_system_is_said(admin_client, game_systems, db):
    assert (await up(admin_client, qbpack_bytes())).status_code == 201
    moved = qbpack_bytes(pack_manifest=manifest(system_key="pf2e"))
    resp = await up(admin_client, moved, system_key="pf2e")
    assert resp.status_code == 201, resp.text
    assert resp.json()["pack"]["system_key"] == "pf2e"
    assert "is now for" in " ".join(map(str, resp.json()["warnings"]))


# ── Who is told what ─────────────────────────────────────────────────────────


async def test_an_unexpected_failure_keeps_the_error_out_of_the_page(
    task_db, game_systems, monkeypatch, tmp_path, kept_on_rollback
):
    async def _boom(*args, **kwargs):
        raise DataError("INSERT INTO x", {"name": "Secret Twist"}, Exception("byte"))

    monkeypatch.setattr(import_service, "write_records", _boom)
    row = await _importing_pack(task_db, game_systems)
    pack_id = row.id
    await kept_on_rollback()
    path = tmp_path / "p.qbpack"
    path.write_bytes(qbpack_bytes())
    assert (await run_task(pack_id, path))["status"] == "failed"
    row = await task_db.get(ContentPack, pack_id, populate_existing=True)
    assert (row.status, row.status_detail) == ("failed", import_service.UNEXPECTED)


async def _listing(client, campaign_id):
    resp = await client.get(
        "/api/content-packs",
        params={"scope": "campaign", "campaign_id": str(campaign_id)},
    )
    assert resp.status_code == 200, resp.text
    return resp.text


async def _private_pack(db, campaign_id, gm_user):
    row = await make_pack(
        db,
        key="secretpack",
        status="failed",
        scope="campaign",
        campaign_id=campaign_id,
    )
    row.status_detail = "Detail for the GM"
    row.affirmation = {"user_id": str(gm_user.id), "version": 1}
    row.imported_by = gm_user.id
    url = "https://files.example/key-1234"
    row.source = import_service.source_record(
        filename=import_service._filename_from_url(url), url=url, data=b"{}"
    )
    await db.flush()
    return row


async def test_a_player_is_not_shown_how_a_pack_was_loaded(
    player_client, campaign_with_player, gm_user, game_systems, db
):
    await _private_pack(db, campaign_with_player.id, gm_user)
    text = await _listing(player_client, campaign_with_player.id)
    assert "secretpack" in text
    for hidden in ("Detail for the GM", str(gm_user.id), "key-1234", "sha256"):
        assert hidden not in text


async def test_a_player_is_shown_the_name_of_an_uploaded_file(
    player_client, campaign_with_player, gm_user, game_systems, db
):
    row = await _private_pack(db, campaign_with_player.id, gm_user)
    row.source = import_service.source_record(
        filename="marsh.json", url=None, data=b"{}"
    )
    await db.flush()
    text = await _listing(player_client, campaign_with_player.id)
    assert "marsh.json" in text and "sha256" not in text


async def _record_ref(client, db, campaign_id):
    pack = await make_pack(db, key="fetched", scope="campaign", campaign_id=campaign_id)
    entry = await make_entry(db, pack, slug="marsh-crab", name="Marsh Crab")
    entry.source_ref = {"id": "marsh-crab", "path": "key-1234", "page": 12}
    await db.flush()
    resp = await client.get(f"/api/reference/{entry.id}")
    assert resp.status_code == 200, resp.text
    return resp.json()["source_ref"]


async def test_a_player_is_not_shown_which_file_a_record_came_from(
    player_client, campaign_with_player, game_systems, db
):
    ref = await _record_ref(player_client, db, campaign_with_player.id)
    assert ref == {"id": "marsh-crab", "page": 12}


async def test_the_gm_is_shown_which_file_a_record_came_from(
    gm_client, campaign_with_player, game_systems, db
):
    ref = await _record_ref(gm_client, db, campaign_with_player.id)
    assert ref["path"] == "key-1234"


async def test_whoever_runs_the_pack_is_shown_it(
    gm_client, campaign_with_player, gm_user, game_systems, db
):
    await _private_pack(db, campaign_with_player.id, gm_user)
    text = await _listing(gm_client, campaign_with_player.id)
    for shown in ("Detail for the GM", str(gm_user.id), "key-1234"):
        assert shown in text


async def test_running_a_campaign_opens_gm_records_for_its_own_system_only(
    gm_client, gm_user, game_systems, db
):
    campaign = Campaign(
        name="Another system",
        owner_id=gm_user.id,
        game_system="PF2e",
        game_system_id=game_systems["pf2e"].id,
    )
    db.add(campaign)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=campaign.id, user_id=gm_user.id, role=MemberRole.gm)
    )
    server = await make_pack(db, key="adventure")
    theirs = await make_entry(
        db, server, slug="twist", name="Secret Twist", visibility="gm"
    )
    own = await make_pack(db, key="ours", scope="campaign", campaign_id=campaign.id)
    await make_entry(db, own, slug="mine", name="Secret Mine", visibility="gm")
    where = {"campaign_id": str(campaign.id)}

    url = f"/api/reference/{theirs.id}"
    assert (await gm_client.get(url)).status_code == 404
    assert (await gm_client.get(url, params=where)).status_code == 404
    resp = await gm_client.get(PAGE, params={"q": "Secret", **where})
    assert [item["name"] for item in resp.json()["items"]] == ["Secret Mine"]

    campaign.game_system_id = game_systems["dnd5e"].id
    await db.flush()
    assert (await gm_client.get(url, params=where)).status_code == 200
    assert await found(gm_client, "Secret", **where) == 2


async def test_a_records_own_licence_is_the_one_shown(admin_client, game_systems, db):
    licence = {
        "id": "x-1",
        "name": "Marsh Licence",
        "url": None,
        "notice": "By Nell Ardwick.",
        "redistributable": True,
    }
    described = manifest()
    described["licence"] = {}
    records = [
        creature(licence=licence),
        creature(slug="cinder-moth", name="Cinder Moth", licence=licence),
    ]
    resp = await up(admin_client, qbpack_bytes(records, pack_manifest=described))
    assert resp.status_code == 201, resp.text
    resp = await admin_client.get(PAGE, params={"q": "Gloomfen"})
    assert resp.json()["items"][0]["source"]["licence"]["name"] == "Marsh Licence"
    (listed,) = (
        await admin_client.get("/api/content-packs", params={"scope": "instance"})
    ).json()
    assert [one["notice"] for one in listed["record_licences"]] == ["By Nell Ardwick."]
