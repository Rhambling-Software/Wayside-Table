"""Rightsholder notices, and what acting on one actually does (#555).

The notice, the reporter, the claim and every pack below are invented for this
file. "Vaultward Press" is not a publisher and "The Hollowmere Compendium" is
not a book; they exist so the tests can say who complained about what without
naming anyone real, which for a takedown fixture matters rather more than
usual.

What is being pinned here is mostly behaviour the software must *not* have.
Filing a notice changes nothing. Applying actions does not close the notice.
A batch that fails part-way applies none of itself. Nothing in the suite
asserts that a claim was judged, because nothing in the code judges one.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest_asyncio
from alembic.config import Config
from alembic.script import ScriptDirectory
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.content_notice import NOTICE_STATUSES, ContentNotice
from app.models.content_pack import ContentPack
from app.models.reference_entry import ReferenceEntry
from app.reference.affirmation import AFFIRMATION_VERSION
from app.services import game_system_service, settings_service
from tests.test_reference_search import make_entry, make_pack

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = BACKEND_ROOT / "alembic" / "versions" / "2d3e4f5a6b7c_content_notices.py"

#: The letter, as an operator would type it in.
NOTICE = {
    "reporter_name": "Imogen Roth",
    "reporter_organisation": "Vaultward Press",
    "reporter_contact": "rights@vaultward.invalid",
    "claim": (
        "The Hollowmere Compendium is our book. The pack named below reproduces "
        "its bestiary chapter without a licence to do so."
    ),
}


async def _file_notice(client: AsyncClient, **overrides) -> dict:
    resp = await client.post("/api/admin/content-notices", json={**NOTICE, **overrides})
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _act(client: AsyncClient, notice_id, actions: list[dict]):
    return await client.post(
        f"/api/admin/content-notices/{notice_id}/actions", json={"actions": actions}
    )


@pytest_asyncio.fixture
async def admin_campaign(db: AsyncSession, admin_user) -> Campaign:
    """A campaign the admin is in, so one client can both act and search.

    The admin's authority over a campaign pack has nothing to do with being a
    member — that is what ``test_the_notice_routes_reject_a_non_admin`` and the
    instance/campaign batch below establish. Membership here only lets the same
    client see the campaign's search results, because a search is scoped by
    membership and swapping clients mid-test swaps the auth override with it.
    """
    await game_system_service.ensure_builtin_systems(db)
    campaign = Campaign(
        name="Nights at Hollowmere",
        owner_id=admin_user.id,
        game_system="D&D 5e",
        game_system_id=game_system_service.DND5E_SYSTEM_ID,
    )
    db.add(campaign)
    await db.flush()
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=admin_user.id, role=MemberRole.gm
        )
    )
    await db.flush()
    return campaign


# ── The notice file ───────────────────────────────────────────────────────────


async def test_a_notice_is_filed_reviewed_and_answered(admin_client: AsyncClient):
    """The whole lifecycle through the API, with nothing decided for us."""
    filed = await _file_notice(
        admin_client,
        received_at="2026-09-01T09:00:00",
        targets={"text": "The bestiary pack loaded on 12 August.", "pack_ids": []},
        notes="Arrived by email; original kept in the ticket system.",
    )
    assert filed["status"] == "received"
    assert filed["actions_taken"] == []
    assert filed["actioned_at"] is None
    assert filed["reviewer_id"] is None
    assert filed["targets"]["text"] == "The bestiary pack loaded on 12 August."
    assert filed["received_at"].startswith("2026-09-01T09:00:00")

    listed = await admin_client.get("/api/admin/content-notices")
    assert [row["id"] for row in listed.json()] == [filed["id"]]

    one = await admin_client.get(f"/api/admin/content-notices/{filed['id']}")
    assert one.json()["claim"] == NOTICE["claim"]

    reviewing = await admin_client.patch(
        f"/api/admin/content-notices/{filed['id']}", json={"status": "reviewing"}
    )
    assert reviewing.status_code == 200
    assert reviewing.json()["status"] == "reviewing"

    answered = await admin_client.patch(
        f"/api/admin/content-notices/{filed['id']}",
        json={
            "status": "counter-noticed",
            "counter_notice": {
                "received_at": "2026-09-05T11:00:00Z",
                "from": "The importer",
                "body": "I wrote these myself; the names are a coincidence.",
            },
            "notes": "Held pending the publisher's reply.",
        },
    )
    assert answered.status_code == 200
    body = answered.json()
    assert body["status"] == "counter-noticed"
    assert body["counter_notice"]["from"] == "The importer"
    assert body["notes"] == "Held pending the publisher's reply."

    filtered = await admin_client.get(
        "/api/admin/content-notices", params={"status": "counter-noticed"}
    )
    assert len(filtered.json()) == 1
    empty = await admin_client.get(
        "/api/admin/content-notices", params={"status": "rejected"}
    )
    assert empty.json() == []


async def test_a_missing_notice_is_a_404(admin_client: AsyncClient):
    missing = uuid.uuid4()
    assert (
        await admin_client.get(f"/api/admin/content-notices/{missing}")
    ).status_code == 404
    assert (
        await admin_client.patch(
            f"/api/admin/content-notices/{missing}", json={"status": "reviewing"}
        )
    ).status_code == 404


async def test_a_status_outside_the_enumeration_is_refused(admin_client: AsyncClient):
    filed = await _file_notice(admin_client)
    bad = await admin_client.patch(
        f"/api/admin/content-notices/{filed['id']}", json={"status": "upheld"}
    )
    assert bad.status_code == 400
    assert "received" in bad.json()["detail"]
    assert (
        await admin_client.get(
            "/api/admin/content-notices", params={"status": "upheld"}
        )
    ).status_code == 400


async def test_filing_a_notice_changes_no_content(admin_client: AsyncClient, db):
    """Recording a claim commits the operator to nothing at all."""
    pack = await make_pack(db, key="hollowmere-bestiary")
    await make_entry(db, pack, slug="mire-hound", name="Mire Hound")

    await _file_notice(admin_client, targets={"pack_ids": [str(pack.id)]})

    await db.refresh(pack)
    assert pack.status == "active"
    assert pack.status_detail is None
    found = await admin_client.get(
        "/api/game-systems/dnd5e/reference", params={"q": "mire"}
    )
    assert len(found.json()) == 1


# ── Acting on a notice, across every scope ────────────────────────────────────


async def test_one_notice_takes_down_a_pack_in_every_scope(
    admin_client: AsyncClient, db, admin_campaign
):
    """An instance pack and someone else's campaign pack, from one notice."""
    instance_pack = await make_pack(db, key="hollowmere-bestiary")
    await make_entry(db, instance_pack, slug="mire-hound", name="Mire Hound")
    campaign_pack = await make_pack(
        db,
        key="our-hollowmere",
        scope="campaign",
        campaign_id=admin_campaign.id,
    )
    await make_entry(db, campaign_pack, slug="mire-hound", name="Mire Hound (ours)")

    before = await admin_client.get(
        "/api/game-systems/dnd5e/reference",
        params={"q": "mire", "campaign_id": str(admin_campaign.id)},
    )
    assert len(before.json()) == 2

    filed = await _file_notice(
        admin_client,
        targets={"pack_ids": [str(instance_pack.id), str(campaign_pack.id)]},
    )
    acted = await _act(
        admin_client,
        filed["id"],
        [
            {"op": "disable", "pack_id": str(instance_pack.id)},
            {"op": "disable", "pack_id": str(campaign_pack.id)},
        ],
    )
    assert acted.status_code == 200, acted.text
    results = acted.json()["results"]
    assert [row["scope"] for row in results] == ["instance", "campaign"]
    assert all(row["op"] == "disable" for row in results)

    after = await admin_client.get(
        "/api/game-systems/dnd5e/reference",
        params={"q": "mire", "campaign_id": str(admin_campaign.id)},
    )
    assert after.json() == []

    for pack in (instance_pack, campaign_pack):
        await db.refresh(pack)
        assert pack.status == "disabled"
        assert pack.disabled_at is not None
        assert str(filed["id"]) in pack.status_detail


async def test_acting_records_the_actions_but_does_not_close_the_notice(
    admin_client: AsyncClient, db
):
    """``actioned_at`` is a fact; ``status`` is a judgement, so it is untouched."""
    pack = await make_pack(db, key="hollowmere-bestiary")
    filed = await _file_notice(admin_client)

    acted = await _act(
        admin_client, filed["id"], [{"op": "disable", "pack_id": str(pack.id)}]
    )
    notice = acted.json()["notice"]
    assert notice["status"] == "received"
    assert notice["actioned_at"] is not None
    assert len(notice["actions_taken"]) == 1
    entry = notice["actions_taken"][0]
    assert entry["op"] == "disable"
    assert entry["notice_id"] == filed["id"]
    assert entry["pack_id"] == str(pack.id)

    # A second batch appends rather than replacing.
    again = await _act(
        admin_client, filed["id"], [{"op": "enable", "pack_id": str(pack.id)}]
    )
    assert [row["op"] for row in again.json()["notice"]["actions_taken"]] == [
        "disable",
        "enable",
    ]


async def test_disabling_is_reversible_and_the_pack_comes_back(
    admin_client: AsyncClient, db
):
    pack = await make_pack(db, key="hollowmere-bestiary")
    await make_entry(db, pack, slug="mire-hound", name="Mire Hound")
    filed = await _file_notice(admin_client)

    await _act(admin_client, filed["id"], [{"op": "disable", "pack_id": str(pack.id)}])
    assert (
        await admin_client.get(
            "/api/game-systems/dnd5e/reference", params={"q": "mire"}
        )
    ).json() == []

    await _act(admin_client, filed["id"], [{"op": "enable", "pack_id": str(pack.id)}])
    back = await admin_client.get(
        "/api/game-systems/dnd5e/reference", params={"q": "mire"}
    )
    assert len(back.json()) == 1

    await db.refresh(pack)
    assert pack.status == "active"
    assert pack.disabled_at is None
    assert pack.status_detail.startswith("Re-enabled on ")
    assert str(filed["id"]) in pack.status_detail


async def test_removing_records_recounts_the_pack(admin_client: AsyncClient, db):
    pack = await make_pack(db, key="hollowmere-bestiary")
    pack.counts = {
        "records": 3,
        "by_kind": {"creature": 2, "spell": 1},
        "warnings": 4,
    }
    hound = await make_entry(db, pack, slug="mire-hound", name="Mire Hound")
    heron = await make_entry(db, pack, slug="fen-heron", name="Fen Heron")
    await make_entry(db, pack, slug="lantern-hour", name="Lantern Hour", kind="spell")
    await db.flush()

    filed = await _file_notice(
        admin_client, targets={"record_ids": [str(hound.id), str(heron.id)]}
    )
    acted = await _act(
        admin_client,
        filed["id"],
        [
            {
                "op": "remove_records",
                "pack_id": str(pack.id),
                "record_ids": [str(hound.id), str(heron.id)],
            }
        ],
    )
    assert acted.status_code == 200, acted.text
    assert acted.json()["results"][0]["records_removed"] == 2

    await db.refresh(pack)
    assert pack.counts["records"] == 1
    assert pack.counts["by_kind"] == {"spell": 1}
    # The warning count describes the import, which removing records does not
    # make any cleaner.
    assert pack.counts["warnings"] == 4
    assert (
        await db.scalar(
            select(func.count())
            .select_from(ReferenceEntry)
            .where(ReferenceEntry.pack_id == pack.id)
        )
        == 1
    )
    assert (await admin_client.get(f"/api/reference/{hound.id}")).status_code == 404


async def test_removing_a_pack_is_final(admin_client: AsyncClient, db):
    pack = await make_pack(db, key="hollowmere-bestiary")
    await make_entry(db, pack, slug="mire-hound", name="Mire Hound")
    pack_id = pack.id
    filed = await _file_notice(admin_client)

    acted = await _act(
        admin_client, filed["id"], [{"op": "remove_pack", "pack_id": str(pack_id)}]
    )
    assert acted.status_code == 200, acted.text

    assert await db.scalar(select(func.count()).select_from(ContentPack)) == 0
    assert await db.scalar(select(func.count()).select_from(ReferenceEntry)) == 0
    assert (
        await admin_client.get(f"/api/admin/content-packs/{pack_id}")
    ).status_code == 404
    # And it cannot be acted on again — there is nothing left to act on.
    repeat = await _act(
        admin_client, filed["id"], [{"op": "disable", "pack_id": str(pack_id)}]
    )
    assert repeat.status_code == 404


async def test_every_action_is_audited_with_the_notice_id(
    admin_client: AsyncClient, db, gm_user
):
    pack = await make_pack(db, key="hollowmere-bestiary")
    pack.imported_by = gm_user.id
    entry = await make_entry(db, pack, slug="mire-hound", name="Mire Hound")
    await make_entry(db, pack, slug="fen-heron", name="Fen Heron")
    await db.flush()

    filed = await _file_notice(admin_client)
    await _act(admin_client, filed["id"], [{"op": "disable", "pack_id": str(pack.id)}])
    await _act(admin_client, filed["id"], [{"op": "enable", "pack_id": str(pack.id)}])
    await _act(
        admin_client,
        filed["id"],
        [
            {
                "op": "remove_records",
                "pack_id": str(pack.id),
                "record_ids": [str(entry.id)],
            }
        ],
    )
    await _act(
        admin_client, filed["id"], [{"op": "remove_pack", "pack_id": str(pack.id)}]
    )

    rows = (
        (
            await db.execute(
                select(AuditLog)
                .where(AuditLog.event.like("content_notice.%"))
                .order_by(AuditLog.created_at, AuditLog.event)
            )
        )
        .scalars()
        .all()
    )
    events = [row.event for row in rows]
    assert events == [
        "content_notice.create",
        "content_notice.pack_disabled",
        "content_notice.pack_enabled",
        "content_notice.records_removed",
        "content_notice.pack_removed",
    ]
    # Every one of them says which notice it was, so the audit log answers
    # "why did this go?" without the pack still existing to be asked.
    assert {row.context["notice_id"] for row in rows} == {filed["id"]}
    for row in rows[1:]:
        assert row.target_type == "content_pack"
        assert row.target_id == str(pack.id)
        assert row.context["imported_by"] == str(gm_user.id)
        assert row.context["affirmation_version"] == AFFIRMATION_VERSION


async def test_the_importer_is_told_which_affirmation_they_made(
    admin_client: AsyncClient, db
):
    """The message quotes the version on *their* pack, not today's wording."""
    pack = await make_pack(db, key="hollowmere-bestiary")
    pack.affirmation = {
        "version": "2024-02",
        "accepted_at": "2024-02-11T00:00:00+00:00",
        "user_id": None,
        "text_sha256": "0" * 64,
    }
    await db.flush()

    filed = await _file_notice(admin_client)
    await _act(admin_client, filed["id"], [{"op": "disable", "pack_id": str(pack.id)}])

    shown = await admin_client.get(f"/api/admin/content-packs/{pack.id}")
    detail = shown.json()["status_detail"]
    assert detail.startswith("Disabled on ")
    assert f"rightsholder notice {filed['id']}" in detail
    assert "The affirmation you made at import (version 2024-02)" in detail
    assert "the operator may remove content on such a request" in detail
    # Not ``AFFIRMATION_VERSION not in detail``: the current version is a date
    # string and so is the date the message opens with, which on the day this
    # was written matched.
    assert f"(version {AFFIRMATION_VERSION})" not in detail


async def test_a_pack_with_no_recorded_affirmation_gets_the_current_version(
    admin_client: AsyncClient, db
):
    pack = await make_pack(db, key="hollowmere-bestiary")
    filed = await _file_notice(admin_client)
    await _act(admin_client, filed["id"], [{"op": "disable", "pack_id": str(pack.id)}])

    await db.refresh(pack)
    assert f"(version {AFFIRMATION_VERSION})" in pack.status_detail


async def test_removing_records_tells_the_importer_too(admin_client: AsyncClient, db):
    pack = await make_pack(db, key="hollowmere-bestiary")
    entry = await make_entry(db, pack, slug="mire-hound", name="Mire Hound")
    await make_entry(db, pack, slug="fen-heron", name="Fen Heron")
    await db.flush()

    filed = await _file_notice(admin_client)
    await _act(
        admin_client,
        filed["id"],
        [{"op": "remove_records", "record_ids": [str(entry.id)]}],
    )

    await db.refresh(pack)
    assert pack.status_detail.startswith("1 record removed on ")
    assert f"rightsholder notice {filed['id']}" in pack.status_detail
    assert f"(version {AFFIRMATION_VERSION})" in pack.status_detail


# ── What the action endpoint refuses ──────────────────────────────────────────


async def test_a_batch_is_all_or_nothing(admin_client: AsyncClient, db):
    """A takedown half-applied is the state nobody can reason about."""
    pack = await make_pack(db, key="hollowmere-bestiary")
    # Held as a plain value: rolling back to the SAVEPOINT expires every row
    # the batch touched, so ``pack.id`` afterwards is a lazy load, and a lazy
    # load from test code — outside the greenlet an async session runs its IO
    # in — is a ``MissingGreenlet``, not a query.
    pack_id = pack.id
    filed = await _file_notice(admin_client)

    failed = await _act(
        admin_client,
        filed["id"],
        [
            {"op": "disable", "pack_id": str(pack_id)},
            {"op": "disable", "pack_id": str(uuid.uuid4())},
        ],
    )
    assert failed.status_code == 404

    still_there = await admin_client.get(f"/api/admin/content-packs/{pack_id}")
    assert still_there.json()["status"] == "active"
    assert still_there.json()["status_detail"] is None
    unchanged = await admin_client.get(f"/api/admin/content-notices/{filed['id']}")
    assert unchanged.json()["actions_taken"] == []
    assert unchanged.json()["actioned_at"] is None


async def test_an_unknown_operation_is_refused(admin_client: AsyncClient, db):
    pack = await make_pack(db, key="hollowmere-bestiary")
    filed = await _file_notice(admin_client)
    bad = await _act(
        admin_client, filed["id"], [{"op": "purge", "pack_id": str(pack.id)}]
    )
    assert bad.status_code == 400
    assert "remove_records" in bad.json()["detail"]

    assert (await _act(admin_client, filed["id"], [])).status_code == 422


async def test_records_from_another_pack_are_not_removed_quietly(
    admin_client: AsyncClient, db
):
    theirs = await make_pack(db, key="hollowmere-bestiary")
    ours = await make_pack(db, key="our-notes")
    mine = await make_entry(db, ours, slug="mire-hound", name="Mire Hound")
    filed = await _file_notice(admin_client)

    mismatched = await _act(
        admin_client,
        filed["id"],
        [
            {
                "op": "remove_records",
                "pack_id": str(theirs.id),
                "record_ids": [str(mine.id)],
            }
        ],
    )
    assert mismatched.status_code == 400
    assert await db.scalar(select(func.count()).select_from(ReferenceEntry)) == 1


async def test_a_record_action_with_nothing_to_act_on_is_refused(
    admin_client: AsyncClient, db
):
    filed = await _file_notice(admin_client)
    assert (
        await _act(admin_client, filed["id"], [{"op": "remove_records"}])
    ).status_code == 400
    gone = await _act(
        admin_client,
        filed["id"],
        [{"op": "remove_records", "record_ids": [str(uuid.uuid4())]}],
    )
    assert gone.status_code == 404


async def test_disabling_without_a_pack_id_is_refused(admin_client: AsyncClient):
    filed = await _file_notice(admin_client)
    refused = await _act(admin_client, filed["id"], [{"op": "disable"}])
    assert refused.status_code == 400
    assert "pack_id" in refused.json()["detail"]


# ── The published contact ─────────────────────────────────────────────────────


async def test_the_notice_contact_is_empty_until_it_is_published(
    admin_client: AsyncClient,
):
    unset = await admin_client.get("/api/content-packs/notice-contact")
    assert unset.status_code == 200
    assert unset.json() == {
        "name": "",
        "email": "",
        "url": "",
        "postal_address": "",
        "instructions": "",
        "is_set": False,
        "published": True,
    }

    published = await admin_client.put(
        "/api/admin/content-notices/contact",
        json={
            "name": "The operator of this Wayside Table",
            "email": " notices@example.invalid ",
            "instructions": "Say which pack, and how we can check.",
        },
    )
    assert published.status_code == 200
    assert published.json()["email"] == "notices@example.invalid"
    assert published.json()["is_set"] is True
    assert published.json()["published"] is True

    read_back = await admin_client.get("/api/content-packs/notice-contact")
    assert read_back.json()["name"] == "The operator of this Wayside Table"
    assert read_back.json()["instructions"] == "Say which pack, and how we can check."
    assert read_back.json()["is_set"] is True

    withdrawn = await admin_client.put("/api/admin/content-notices/contact", json={})
    assert withdrawn.json()["is_set"] is False


async def test_published_false_hides_the_address_from_the_public_read(
    admin_client: AsyncClient,
):
    """§3.2: an operator may keep the address stored while hiding it — the
    public route answers as fully withdrawn, and the admin routes still see
    the real values."""
    saved = await admin_client.put(
        "/api/admin/content-notices/contact",
        json={
            "name": "The operator of this Wayside Table",
            "email": "notices@example.invalid",
            "published": False,
        },
    )
    assert saved.status_code == 200
    assert saved.json()["published"] is False
    assert saved.json()["email"] == "notices@example.invalid"

    public = await admin_client.get("/api/content-packs/notice-contact")
    assert public.json() == {
        "name": "",
        "email": "",
        "url": "",
        "postal_address": "",
        "instructions": "",
        "is_set": False,
        "published": False,
    }

    admin_read = await admin_client.get("/api/admin/content-notices/contact")
    assert admin_read.status_code == 200
    assert admin_read.json()["name"] == "The operator of this Wayside Table"
    assert admin_read.json()["email"] == "notices@example.invalid"
    assert admin_read.json()["is_set"] is True
    assert admin_read.json()["published"] is False


async def test_admin_get_notice_contact_is_admin_only(gm_client: AsyncClient):
    resp = await gm_client.get("/api/admin/content-notices/contact")
    assert resp.status_code == 403


async def test_any_signed_in_user_can_read_the_notice_contact(
    gm_client: AsyncClient, db
):
    """A licences page is for everyone, so the address it prints must be too."""
    await settings_service.set_content_notice_contact(
        db,
        settings_service.ContentNoticeContact(
            name="The operator", email="notices@example.invalid"
        ),
    )
    resp = await gm_client.get("/api/content-packs/notice-contact")
    assert resp.status_code == 200
    assert resp.json()["email"] == "notices@example.invalid"


async def test_the_notice_contact_is_not_readable_without_signing_in(
    anon_client: AsyncClient,
):
    resp = await anon_client.get("/api/content-packs/notice-contact")
    assert resp.status_code == 401


# ── Who may do any of this ────────────────────────────────────────────────────


async def test_the_notice_routes_reject_a_non_admin(gm_client: AsyncClient, db):
    """A GM may own their own packs; the claim file is not theirs to read."""
    pack = await make_pack(db, key="hollowmere-bestiary")
    notice_id = uuid.uuid4()

    assert (
        await gm_client.post("/api/admin/content-notices", json=NOTICE)
    ).status_code == 403
    assert (await gm_client.get("/api/admin/content-notices")).status_code == 403
    assert (
        await gm_client.get(f"/api/admin/content-notices/{notice_id}")
    ).status_code == 403
    assert (
        await gm_client.patch(
            f"/api/admin/content-notices/{notice_id}", json={"status": "reviewing"}
        )
    ).status_code == 403
    assert (
        await _act(gm_client, notice_id, [{"op": "disable", "pack_id": str(pack.id)}])
    ).status_code == 403
    assert (
        await gm_client.put(
            "/api/admin/content-notices/contact", json={"email": "me@example.invalid"}
        )
    ).status_code == 403

    # …and none of it happened.
    await db.refresh(pack)
    assert pack.status == "active"


# ── The migration ─────────────────────────────────────────────────────────────


def _scripts() -> ScriptDirectory:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    return ScriptDirectory.from_config(config)


def test_the_notices_migration_is_on_the_one_chain():
    """It was the head; #569 chained ``3e4f5a6b7c8d`` onto it.

    So what this asserts is what stays true as migrations land: there is exactly
    one head, and this migration is still on the way to it. The current tip is
    pinned by ``tests/test_name_snapping.py``.
    """
    scripts = _scripts()
    heads = list(scripts.get_heads())
    assert len(heads) == 1, heads
    chain = {rev.revision for rev in scripts.iterate_revisions(heads[0], "base")}
    assert "2d3e4f5a6b7c" in chain


def test_the_notices_migration_chains_on_the_content_packs_migration():
    revision = _scripts().get_revision("2d3e4f5a6b7c")
    assert revision.down_revision == "1c2d3e4f5a6b"


def test_the_status_check_matches_the_model():
    """The CHECK is the only thing that constrains the column.

    A model that believes in a status the database refuses is not a validation
    bug, it is a 500 the first time an operator picks it.
    """
    source = MIGRATION.read_text(encoding="utf-8")
    match = re.search(r'STATUSES_SQL = "(.*)"', source)
    assert match, "the migration no longer defines STATUSES_SQL"
    migrated = tuple(value.strip().strip("'") for value in match.group(1).split(","))
    assert migrated == NOTICE_STATUSES
    # The DDL interpolates that same constant, so the two cannot drift.
    assert "CHECK (status IN ({STATUSES_SQL}))" in source


def test_the_status_enumeration_is_a_check_constraint_not_a_pg_enum():
    """The house rule: TEXT + CHECK, never ``sa.Enum`` (CLAUDE.md)."""
    source = MIGRATION.read_text(encoding="utf-8")
    assert "sa.Enum(" not in source
    assert "postgresql.ENUM" not in source
    assert "CREATE TABLE content_notices" in source
    for index in ("ix_content_notices_status", "ix_content_notices_received_at"):
        assert index in source, index


async def test_the_database_refuses_a_status_the_model_does_not_know(db):
    """The CHECK is real, not decorative — asserted against Postgres itself."""
    from sqlalchemy.exc import IntegrityError

    db.add(
        ContentNotice(
            reporter_name="Imogen Roth",
            reporter_contact="rights@vaultward.invalid",
            claim="…",
            status="upheld",
            received_at=datetime(2026, 9, 1, tzinfo=timezone.utc),
        )
    )
    try:
        await db.flush()
    except IntegrityError as exc:
        assert "ck_content_notices_status" in str(exc)
    else:  # pragma: no cover - only reached if the constraint went missing
        raise AssertionError("the status CHECK constraint is not enforced")
