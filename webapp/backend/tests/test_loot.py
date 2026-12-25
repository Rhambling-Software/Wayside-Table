"""Tests for the party loot ledger, XP, and gold tracking (#112)."""

import io
import json
import uuid
import zipfile
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.loot import GoldLedgerEntry, LootEntry, XpAward, XpAwardScope
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session import Session
from app.models.user import User
from tests.import_answer import import_answer


# ── Loot CRUD ──────────────────────────────────────────────────────────────────


async def test_create_and_list_loot(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/loot",
        json={
            "name": "Flametongue Sword",
            "qty": 1,
            "est_value": "5000",
            "currency": "gp",
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "Flametongue Sword"
    assert body["holder_user_id"] is None  # party pool by default

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/loot")
    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_update_loot(gm_client: AsyncClient, campaign: Campaign):
    created = (
        await gm_client.post(
            f"/api/campaigns/{campaign.id}/loot", json={"name": "Rope", "qty": 1}
        )
    ).json()
    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}/loot/{created['id']}",
        json={"qty": 3, "notes": "Silk"},
    )
    assert resp.status_code == 200
    assert resp.json()["qty"] == 3
    assert resp.json()["notes"] == "Silk"


async def test_soft_delete_loot_hides_from_list(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    created = (
        await gm_client.post(
            f"/api/campaigns/{campaign.id}/loot", json={"name": "Torch", "qty": 5}
        )
    ).json()
    resp = await gm_client.delete(f"/api/campaigns/{campaign.id}/loot/{created['id']}")
    assert resp.status_code == 204

    listed = (await gm_client.get(f"/api/campaigns/{campaign.id}/loot")).json()
    assert listed == []

    # Row still exists in the DB with deleted_at set (recoverable).
    row = await db.get(LootEntry, uuid.UUID(created["id"]))
    assert row is not None
    assert row.deleted_at is not None


async def test_qty_must_be_positive(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/loot", json={"name": "Bad", "qty": 0}
    )
    assert resp.status_code == 422


# ── XP CRUD ────────────────────────────────────────────────────────────────────


async def test_create_party_xp(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/xp",
        json={"amount": 500, "scope": "party", "note": "Cleared the dungeon"},
    )
    assert resp.status_code == 201
    assert resp.json()["scope"] == "party"


async def test_member_xp_requires_member_user_id(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/xp",
        json={"amount": 100, "scope": "member"},
    )
    assert resp.status_code == 422


async def test_create_member_xp_and_delete(
    gm_client: AsyncClient, campaign_with_player: Campaign, player_user: User
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign_with_player.id}/xp",
        json={
            "amount": 250,
            "scope": "member",
            "member_user_id": str(player_user.id),
        },
    )
    assert resp.status_code == 201
    xp_id = resp.json()["id"]

    resp = await gm_client.delete(
        f"/api/campaigns/{campaign_with_player.id}/xp/{xp_id}"
    )
    assert resp.status_code == 204
    listed = (
        await gm_client.get(f"/api/campaigns/{campaign_with_player.id}/xp")
    ).json()
    assert listed == []


# ── Gold CRUD ──────────────────────────────────────────────────────────────────


async def test_create_and_list_gold(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/gold",
        json={"amount": 150, "currency": "gp", "description": "Sold gems"},
    )
    assert resp.status_code == 201
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/gold",
        json={"amount": -30, "description": "Bought rations"},
    )
    assert resp.status_code == 201

    listed = (await gm_client.get(f"/api/campaigns/{campaign.id}/gold")).json()
    assert len(listed) == 2


async def test_delete_gold(gm_client: AsyncClient, campaign: Campaign):
    created = (
        await gm_client.post(f"/api/campaigns/{campaign.id}/gold", json={"amount": 10})
    ).json()
    resp = await gm_client.delete(f"/api/campaigns/{campaign.id}/gold/{created['id']}")
    assert resp.status_code == 204


# ── Transfer (acceptance) ──────────────────────────────────────────────────────


async def test_loot_transfer_member_a_to_pool_to_member_b(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    """An item moves member A → party pool (NULL) → member B; totals follow."""
    cid = campaign_with_player.id
    created = (
        await gm_client.post(
            f"/api/campaigns/{cid}/loot",
            json={"name": "Amulet", "qty": 1, "holder_user_id": str(player_user.id)},
        )
    ).json()
    loot_id = created["id"]
    assert created["holder_user_id"] == str(player_user.id)

    def per_holder(totals):
        return totals["loot"]["per_holder"]

    # Held by player_user (member A).
    totals = (await gm_client.get(f"/api/campaigns/{cid}/loot-totals")).json()
    assert per_holder(totals)[str(player_user.id)] == {"count": 1, "qty": 1}
    assert totals["loot"]["party_pool"] == {"count": 0, "qty": 0}

    # → party pool (NULL).
    resp = await gm_client.post(
        f"/api/campaigns/{cid}/loot/{loot_id}/transfer",
        json={"holder_user_id": None},
    )
    assert resp.status_code == 200
    assert resp.json()["holder_user_id"] is None
    totals = (await gm_client.get(f"/api/campaigns/{cid}/loot-totals")).json()
    assert totals["loot"]["party_pool"] == {"count": 1, "qty": 1}
    assert per_holder(totals) == {}

    # → gm_user (member B).
    resp = await gm_client.post(
        f"/api/campaigns/{cid}/loot/{loot_id}/transfer",
        json={"holder_user_id": str(gm_user.id)},
    )
    assert resp.status_code == 200
    totals = (await gm_client.get(f"/api/campaigns/{cid}/loot-totals")).json()
    assert per_holder(totals)[str(gm_user.id)] == {"count": 1, "qty": 1}
    assert totals["loot"]["party_pool"] == {"count": 0, "qty": 0}


# ── Totals ─────────────────────────────────────────────────────────────────────


async def test_totals_xp_and_gold(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
):
    cid = campaign_with_player.id
    await gm_client.post(
        f"/api/campaigns/{cid}/xp", json={"amount": 300, "scope": "party"}
    )
    await gm_client.post(
        f"/api/campaigns/{cid}/xp",
        json={"amount": 120, "scope": "member", "member_user_id": str(player_user.id)},
    )
    await gm_client.post(f"/api/campaigns/{cid}/gold", json={"amount": 200})
    await gm_client.post(
        f"/api/campaigns/{cid}/gold",
        json={"amount": -50, "member_user_id": str(player_user.id)},
    )

    totals = (await gm_client.get(f"/api/campaigns/{cid}/loot-totals")).json()
    assert totals["xp"]["party_xp"] == 300
    assert totals["xp"]["per_member"][str(player_user.id)] == 120
    # Gold amounts serialize as strings (Decimal → JSON string preserves precision).
    assert Decimal(totals["gold"]["total"]) == 150
    assert Decimal(totals["gold"]["party_fund"]) == 200
    assert Decimal(totals["gold"]["per_member"][str(player_user.id)]) == -50


# ── Permission matrix (acceptance) ─────────────────────────────────────────────


async def test_player_cannot_create_with_setting_off(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/loot",
        json={"name": "Sneaky Loot"},
    )
    assert resp.status_code == 403


async def test_player_can_create_with_setting_on(
    player_client: AsyncClient, campaign_with_player: Campaign, db: AsyncSession
):
    campaign_with_player.players_can_add_loot = True
    await db.flush()
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/loot",
        json={"name": "Player Loot"},
    )
    assert resp.status_code == 201


async def test_player_cannot_update_gms_entry(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    campaign_with_player.players_can_add_loot = True
    entry = LootEntry(
        campaign_id=campaign_with_player.id,
        name="GM Loot",
        created_by_id=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    resp = await player_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/loot/{entry.id}",
        json={"qty": 99},
    )
    assert resp.status_code == 403
    resp = await player_client.delete(
        f"/api/campaigns/{campaign_with_player.id}/loot/{entry.id}"
    )
    assert resp.status_code == 403


async def test_player_can_modify_own_entry(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    db: AsyncSession,
):
    campaign_with_player.players_can_add_loot = True
    entry = LootEntry(
        campaign_id=campaign_with_player.id,
        name="Player Own Loot",
        created_by_id=player_user.id,
    )
    db.add(entry)
    await db.flush()

    resp = await player_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/loot/{entry.id}",
        json={"qty": 2},
    )
    assert resp.status_code == 200


async def test_gm_can_delete_players_entry(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    db: AsyncSession,
):
    entry = LootEntry(
        campaign_id=campaign_with_player.id,
        name="Player Loot",
        created_by_id=player_user.id,
    )
    db.add(entry)
    await db.flush()

    resp = await gm_client.delete(
        f"/api/campaigns/{campaign_with_player.id}/loot/{entry.id}"
    )
    assert resp.status_code == 204


async def test_non_member_cannot_read_loot(
    player_client: AsyncClient, campaign: Campaign
):
    # player_user is NOT a member of `campaign` (only gm_user is).
    resp = await player_client.get(f"/api/campaigns/{campaign.id}/loot")
    assert resp.status_code == 403


# ── Session-scoped listing ─────────────────────────────────────────────────────


async def test_session_scoped_loot_filters_by_session(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
):
    # One entry tied to the session, one campaign-wide.
    await gm_client.post(
        f"/api/campaigns/{campaign.id}/loot",
        json={"name": "Session Drop", "session_id": str(confirmed_session.id)},
    )
    await gm_client.post(
        f"/api/campaigns/{campaign.id}/loot", json={"name": "Unrelated"}
    )

    resp = await gm_client.get(f"/api/sessions/{confirmed_session.id}/loot")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0]["name"] == "Session Drop"


async def test_create_loot_rejects_foreign_session(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/loot",
        json={"name": "Bad", "session_id": str(uuid.uuid4())},
    )
    assert resp.status_code == 400


# ── Export / import round-trip (acceptance) ────────────────────────────────────


async def _export_zip(client: AsyncClient, campaign: Campaign) -> bytes:
    resp = await client.get(f"/api/campaigns/{campaign.id}/export")
    assert resp.status_code == 200
    return resp.content


async def test_export_import_round_trip_preserves_ledgers(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    db: AsyncSession,
):
    cid = campaign_with_player.id
    await gm_client.post(
        f"/api/campaigns/{cid}/loot",
        json={"name": "Golden Idol", "qty": 2, "holder_user_id": str(player_user.id)},
    )
    await gm_client.post(
        f"/api/campaigns/{cid}/xp", json={"amount": 400, "scope": "party"}
    )
    await gm_client.post(
        f"/api/campaigns/{cid}/gold", json={"amount": 175, "currency": "gp"}
    )

    zip_bytes = await _export_zip(gm_client, campaign_with_player)
    # Schema version bumped to 11 (D97 notes; 10 was #580's per-character
    # heard_as, 9 #330's per-member characters).
    data = json.loads(zipfile.ZipFile(io.BytesIO(zip_bytes)).read("data.json"))
    assert data["schema_version"] == "21"
    assert len(data["loot_entries"]) == 1
    assert len(data["xp_awards"]) == 1
    assert len(data["gold_entries"]) == 1

    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", zip_bytes, "application/zip")},
        )
    )
    assert resp.status_code == 201
    new_id = uuid.UUID(resp.json()["id"])

    loot = (
        (await db.execute(select(LootEntry).where(LootEntry.campaign_id == new_id)))
        .scalars()
        .all()
    )
    assert len(loot) == 1
    assert loot[0].name == "Golden Idol"
    assert loot[0].qty == 2
    # Holder can't be resolved to a real user on import → party pool.
    assert loot[0].holder_user_id is None

    xp = (
        (await db.execute(select(XpAward).where(XpAward.campaign_id == new_id)))
        .scalars()
        .all()
    )
    assert len(xp) == 1
    assert xp[0].amount == 400
    assert xp[0].scope == XpAwardScope.party

    gold = (
        (
            await db.execute(
                select(GoldLedgerEntry).where(GoldLedgerEntry.campaign_id == new_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(gold) == 1
    assert int(gold[0].amount) == 175


async def test_import_v7_zip_yields_empty_ledgers(
    gm_client: AsyncClient, db: AsyncSession
):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "data.json",
            json.dumps(
                {
                    "schema_version": "7",
                    "campaign": {"name": "Pre-loot Campaign"},
                    "members": [],
                    "sessions": [],
                    "milestones": [],
                    "lore_entries": [],
                    "lore_relationships": [],
                    "npcs": [],
                }
            ),
        )
    buf.seek(0)

    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("v7.zip", buf.read(), "application/zip")},
        )
    )
    assert resp.status_code == 201
    new_id = uuid.UUID(resp.json()["id"])

    loot = (
        (await db.execute(select(LootEntry).where(LootEntry.campaign_id == new_id)))
        .scalars()
        .all()
    )
    assert loot == []


async def test_xp_is_the_gms_alone_even_with_loot_open_to_players(
    player_client: AsyncClient, campaign_with_player: Campaign, db: AsyncSession
):
    """D241: players may add items and gold where the campaign lets them,
    but never award XP."""
    campaign_with_player.players_can_add_loot = True
    await db.flush()
    base = f"/api/campaigns/{campaign_with_player.id}"

    xp = await player_client.post(f"{base}/xp", json={"amount": 50, "scope": "party"})
    assert xp.status_code == 403
    gold = await player_client.post(
        f"{base}/gold", json={"amount": 5, "currency": "gp", "description": "Found"}
    )
    assert gold.status_code == 201
    loot = await player_client.post(f"{base}/loot", json={"name": "A lantern"})
    assert loot.status_code == 201


async def test_a_player_cannot_remove_or_restore_xp(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    # One client per test: the conftest's clients override the current user
    # globally, so the GM's award is made through the service.
    from app.schemas.loot import XpCreate
    from app.services import loot_service

    campaign_with_player.players_can_add_loot = True
    award = await loot_service.create_xp(
        db, campaign_with_player.id, gm_user, XpCreate(amount=80, scope="party")
    )
    await db.flush()
    base = f"/api/campaigns/{campaign_with_player.id}"

    assert (await player_client.delete(f"{base}/xp/{award.id}")).status_code == 403
    assert (
        await player_client.post(f"{base}/xp/{award.id}/restore")
    ).status_code == 403


@pytest.mark.parametrize(
    "kind, row",
    [
        ("loot", lambda **kw: LootEntry(name="Lantern", **kw)),
        ("gold", lambda **kw: GoldLedgerEntry(amount=Decimal("5"), **kw)),
    ],
)
async def test_a_player_cannot_restore_what_the_gm_removed(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    db: AsyncSession,
    kind,
    row,
):
    """#1600: restoring is for whoever may remove: the GM or its author."""
    campaign_with_player.players_can_add_loot = True
    entry = row(
        campaign_id=campaign_with_player.id,
        created_by_id=gm_user.id,
        deleted_at=datetime.now(timezone.utc),
    )
    db.add(entry)
    await db.flush()

    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/{kind}/{entry.id}/restore"
    )

    assert resp.status_code == 403, resp.text
    assert entry.deleted_at is not None


async def test_removed_loot_leaves_the_totals(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """#1600: a deleted line must stop counting."""
    base = f"/api/campaigns/{campaign.id}"
    made = await gm_client.post(f"{base}/loot", json={"name": "Lantern", "qty": 3})
    await gm_client.post(f"{base}/loot", json={"name": "Rope", "qty": 1})
    assert (
        await gm_client.delete(f"{base}/loot/{made.json()['id']}")
    ).status_code == 204

    totals = (await gm_client.get(f"{base}/loot-totals")).json()

    assert totals["loot"]["party_pool"]["qty"] == 1


async def test_loot_cannot_be_linked_to_a_page_in_the_trash(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """#1600: a link to a binned page would point nowhere."""
    page = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Lantern",
        body="Brass.",
        deleted_at=datetime.now(timezone.utc),
    )
    db.add(page)
    await db.flush()

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/loot",
        json={"name": "Lantern", "lore_entry_id": str(page.id)},
    )

    assert resp.status_code == 422, resp.text
    assert "wiki" in resp.json()["detail"]


async def test_xp_and_gold_name_whose_they_are(
    gm_client: AsyncClient, campaign: Campaign, gm_user: User, db: AsyncSession
):
    """So a line for somebody who has left still says who it was (#1725)."""
    from app.models.campaign_character import CampaignCharacter

    character = CampaignCharacter(
        campaign_id=campaign.id, user_id=gm_user.id, name="Corin Vale"
    )
    db.add(character)
    await db.flush()
    db.add_all(
        [
            XpAward(
                campaign_id=campaign.id,
                amount=50,
                scope=XpAwardScope.member,
                character_id=character.id,
            ),
            GoldLedgerEntry(
                campaign_id=campaign.id, amount=7, character_id=character.id
            ),
            GoldLedgerEntry(campaign_id=campaign.id, amount=9),
        ]
    )
    await db.commit()
    xp = (await gm_client.get(f"/api/campaigns/{campaign.id}/xp")).json()
    gold = (await gm_client.get(f"/api/campaigns/{campaign.id}/gold")).json()
    assert [x["character_name"] for x in xp] == ["Corin Vale"]
    assert {(float(g["amount"]), g["character_name"]) for g in gold} == {
        (7, "Corin Vale"),
        (9, None),
    }
