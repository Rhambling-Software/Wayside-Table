"""Campaign ownership (#644).

"GM" used to mean both *runs the game* and *is responsible for the campaign*.
Ownership split the second meaning off into ``campaigns.owner_id``. These tests
cover, in the order of the issue's checklist:

* what only the owner may do (roles, archive, un-archive, trash, untrash,
  transfer), refused to a GM who is not the owner;
* that an owner who is a **player** can do all of it and still reads nothing a
  player cannot;
* the no-GM state: the last GM leaves, GM actions are refused, the owner
  appoints a GM and they work again;
* who may leave and who may remove whom;
* transfer offers — acceptance, decline, cancel, lazy expiry, one open offer,
  the row lock that makes a double accept a single transfer;
* admin recovery, audit entries, the "GM or owner" membership helper;
* the migration: head pin, raw SQL, and the backfill against a real database,
  including the upgrade refusing a campaign with no GM.

**One client per test.** Dependency overrides are process-global, so a test
that needs a second actor sets that actor's state up through the services and
the ``db`` session, and only ever speaks HTTP as one user.
"""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_invite import CampaignJoinRequest
from app.models.campaign_ownership_offer import (
    OFFER_OUTCOMES,
    CampaignOwnershipOffer,
)
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session import Session
from app.models.user import User
from app.services import campaign_service, invite_service, ownership_service, wiki_text
from tests.import_answer import import_answer


# ── Helpers and fixtures ──────────────────────────────────────────────────────


async def _user(db: AsyncSession, name: str) -> User:
    user = User(
        oidc_sub=f"{name}-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
    )
    db.add(user)
    await db.flush()
    return user


async def _join(db, campaign, user, role=MemberRole.player) -> CampaignMember:
    member = CampaignMember(campaign_id=campaign.id, user_id=user.id, role=role)
    db.add(member)
    await db.flush()
    return member


async def _events(db, campaign_id, event: str) -> list[AuditLog]:
    result = await db.execute(
        select(AuditLog)
        .where(AuditLog.campaign_id == campaign_id, AuditLog.event == event)
        .order_by(AuditLog.created_at)
    )
    return list(result.scalars().all())


async def _offer(db, campaign, to_user, **fields) -> CampaignOwnershipOffer:
    now = datetime.now(timezone.utc)
    offer = CampaignOwnershipOffer(
        campaign_id=campaign.id,
        from_user_id=campaign.owner_id,
        to_user_id=to_user.id,
        created_at=fields.pop("created_at", now),
        expires_at=fields.pop("expires_at", now + timedelta(days=7)),
        **fields,
    )
    db.add(offer)
    await db.flush()
    return offer


@pytest_asyncio.fixture
async def player_owned(db, campaign_with_player, player_user) -> Campaign:
    """`gm_user` runs it as its only GM; `player_user` owns it as a player.

    The shape #644 exists for: a player paying for the group's campaign. From
    `gm_client` this is a GM who is not the owner; from `player_client`, an
    owner who is not a GM.
    """
    campaign_with_player.owner_id = player_user.id
    await db.flush()
    return campaign_with_player


# ── A GM who is not the owner ─────────────────────────────────────────────────


async def test_the_non_owner_gm_is_refused_every_owner_action(
    gm_client: AsyncClient, db, player_owned, gm_user, player_user
):
    cid = player_owned.id

    archive = await gm_client.post(f"/api/campaigns/{cid}/archive")
    trash = await gm_client.delete(
        f"/api/campaigns/{cid}", params={"confirm_name": player_owned.name}
    )
    role = await gm_client.put(
        f"/api/campaigns/{cid}/members/{player_user.id}/role", json={"role": "gm"}
    )
    offer = await gm_client.post(
        f"/api/campaigns/{cid}/ownership/offer", json={"user_id": str(gm_user.id)}
    )
    cancel = await gm_client.delete(f"/api/campaigns/{cid}/ownership/offer")

    player_owned.is_archived = True
    await db.flush()
    unarchive = await gm_client.post(f"/api/campaigns/{cid}/restore")

    player_owned.is_archived = False
    player_owned.deleted_at = datetime.now(timezone.utc)
    await db.flush()
    untrash = await gm_client.post(f"/api/campaigns/{cid}/undelete")

    statuses = {
        "archive": archive.status_code,
        "un-archive": unarchive.status_code,
        "trash": trash.status_code,
        "untrash": untrash.status_code,
        "role": role.status_code,
        "offer": offer.status_code,
        "cancel": cancel.status_code,
    }
    assert statuses == dict.fromkeys(statuses, 403)
    # And nothing moved.
    await db.refresh(player_owned)
    assert player_owned.owner_id == player_user.id
    member = await db.get(CampaignMember, (cid, player_user.id))
    assert member.role == MemberRole.player


async def test_the_non_owner_gm_keeps_running_the_game(
    gm_client: AsyncClient, player_owned
):
    """GMs keep everything that is not an owner action (#644)."""
    edit = await gm_client.patch(
        f"/api/campaigns/{player_owned.id}", json={"description": "Still mine to run"}
    )
    invites = await gm_client.get(f"/api/campaigns/{player_owned.id}/invites")

    assert edit.status_code == 200
    assert invites.status_code == 200


# ── An owner who is a player ──────────────────────────────────────────────────


async def test_an_owner_who_is_a_player_can_archive_unarchive_and_trash(
    player_client: AsyncClient, db, player_owned
):
    cid = player_owned.id

    archived = await player_client.post(f"/api/campaigns/{cid}/archive")
    assert archived.status_code == 200
    assert archived.json()["is_archived"] is True

    restored = await player_client.post(f"/api/campaigns/{cid}/restore")
    assert restored.status_code == 200
    assert restored.json()["is_archived"] is False

    trashed = await player_client.delete(
        f"/api/campaigns/{cid}", params={"confirm_name": player_owned.name}
    )
    assert trashed.status_code == 204
    await db.refresh(player_owned)
    assert player_owned.deleted_at is not None

    trash = await player_client.get("/api/campaigns/trash/mine")
    assert [row["id"] for row in trash.json()] == [str(cid)]

    untrashed = await player_client.post(f"/api/campaigns/{cid}/undelete")
    assert untrashed.status_code == 200
    await db.refresh(player_owned)
    assert player_owned.deleted_at is None


async def test_an_owner_who_is_a_player_can_set_roles_and_offer_ownership(
    player_client: AsyncClient, db, player_owned, gm_user, player_user
):
    cid = player_owned.id

    demoted = await player_client.put(
        f"/api/campaigns/{cid}/members/{gm_user.id}/role", json={"role": "player"}
    )
    assert demoted.status_code == 200
    assert demoted.json()["role"] == "player"

    offered = await player_client.post(
        f"/api/campaigns/{cid}/ownership/offer", json={"user_id": str(gm_user.id)}
    )
    assert offered.status_code == 201
    body = offered.json()
    assert body["to_user"]["id"] == str(gm_user.id)
    assert body["from_user"]["id"] == str(player_user.id)


async def test_owning_grants_no_gm_content(
    player_client: AsyncClient, db, player_owned, confirmed_session, gm_user
):
    """Paying for the group must not expose the GM's prep (#644).

    Beat notes, a wiki entry's GM notes, and the GM-only transcript views all
    stay closed to an owner who is a player.
    """
    await db.execute(
        Session.__table__.update()
        .where(Session.id == confirmed_session.id)
        .values(beat_notes="The innkeeper is the lich.")
    )
    entry = LoreEntry(
        campaign_id=player_owned.id,
        entry_type=LoreType.npc,
        title="Innkeeper",
        body=wiki_text.compose_legacy("Actually the lich.", "Friendly."),
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    beat_notes = await player_client.get(
        f"/api/campaigns/{player_owned.id}/planning/sessions/"
        f"{confirmed_session.id}/beat-notes"
    )
    runs = await player_client.get(
        f"/api/sessions/{confirmed_session.id}/summarisation-runs"
    )
    transcript_qa = await player_client.get(
        f"/api/sessions/{confirmed_session.id}/transcript-qa/speakers"
    )
    wiki = await player_client.get(f"/api/campaigns/{player_owned.id}/lore/{entry.id}")

    assert beat_notes.status_code == 403
    assert runs.status_code == 403
    assert transcript_qa.status_code == 403
    assert wiki.status_code == 200
    assert wiki.json().get("gm_notes") is None
    assert "lich" not in wiki.text


# ── The campaign response ─────────────────────────────────────────────────────


async def test_the_campaign_says_who_owns_it_and_whether_it_has_a_gm(
    player_client: AsyncClient, player_owned, player_user
):
    body = (await player_client.get(f"/api/campaigns/{player_owned.id}")).json()

    assert body["owner"] == {"id": str(player_user.id), "display_name": "Test Player"}
    assert body["is_owner"] is True
    assert body["has_gm"] is True


async def test_is_owner_is_false_for_a_member_who_is_not(
    gm_client: AsyncClient, player_owned
):
    body = (await gm_client.get(f"/api/campaigns/{player_owned.id}")).json()
    assert body["is_owner"] is False


async def test_creating_a_campaign_makes_the_creator_owner_and_gm(
    gm_client: AsyncClient, db, gm_user
):
    resp = await gm_client.post("/api/campaigns", json={"name": "Brand New"})

    assert resp.status_code == 201
    body = resp.json()
    assert body["owner"]["id"] == str(gm_user.id)
    assert body["is_owner"] is True
    member = await db.get(CampaignMember, (uuid.UUID(body["id"]), gm_user.id))
    assert member.role == MemberRole.gm


async def test_importing_a_campaign_makes_the_importer_owner_and_gm(
    player_client: AsyncClient, db, player_user
):
    """The bundle's owner is an account on another instance, so it is ignored."""
    import io
    import json
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "data.json",
            json.dumps(
                {
                    "schema_version": "8",
                    "campaign": {
                        "name": "Imported",
                        "owner_id": str(uuid.uuid4()),
                    },
                    "members": [],
                    "sessions": [],
                    "milestones": [],
                    "lore_entries": [],
                    "lore_relationships": [],
                    "npcs": [],
                }
            ),
        )

    resp = import_answer(
        await player_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", buf.getvalue(), "application/zip")},
        )
    )

    assert resp.status_code == 201
    campaign = await db.get(Campaign, uuid.UUID(resp.json()["id"]))
    assert campaign.owner_id == player_user.id
    member = await db.get(CampaignMember, (campaign.id, player_user.id))
    assert member.role == MemberRole.gm


# ── No GM ─────────────────────────────────────────────────────────────────────


async def test_the_last_gm_can_leave_and_the_owner_can_appoint_another(
    player_client: AsyncClient, db, player_owned, gm_user, player_user
):
    """The dead end #644 removed, end to end, from the owner's chair."""
    # The sole GM steps down by leaving. This refused before #644.
    await campaign_service.leave_campaign(db, player_owned.id, gm_user.id)

    body = (await player_client.get(f"/api/campaigns/{player_owned.id}")).json()
    assert body["has_gm"] is False

    # GM-only actions are simply unavailable — to the owner as to anyone.
    refused = await player_client.patch(
        f"/api/campaigns/{player_owned.id}", json={"description": "x"}
    )
    assert refused.status_code == 403

    # The owner may make themselves GM.
    appointed = await player_client.put(
        f"/api/campaigns/{player_owned.id}/members/{player_user.id}/role",
        json={"role": "gm"},
    )
    assert appointed.status_code == 200

    works = await player_client.patch(
        f"/api/campaigns/{player_owned.id}", json={"description": "Running it now"}
    )
    assert works.status_code == 200
    body = (await player_client.get(f"/api/campaigns/{player_owned.id}")).json()
    assert body["has_gm"] is True


async def test_the_last_gm_can_be_demoted_by_someone_else(
    player_client: AsyncClient, db, player_owned, gm_user
):
    """#644's rule, unchanged by D57: demoting *someone else* still allows a
    campaign to end up with no GM — the owner just cannot do it to *themselves*
    solo (see the "Stepping down as GM" section below)."""
    resp = await player_client.put(
        f"/api/campaigns/{player_owned.id}/members/{gm_user.id}/role",
        json={"role": "player"},
    )

    assert resp.status_code == 200
    assert await ownership_service.campaign_has_gm(db, player_owned.id) is False


# ── Stepping down as GM (D57, #729, `IS-383`) ───────────────────────────────────
#
# The owner may step down as GM and keep the campaign, but only while another
# member is GM. This guards exactly one path — the owner changing their own
# role, away from GM, with no other GM — and #644's wider point still stands
# everywhere else: a campaign with no GM is a legitimate state. Each of the
# three behaviours #644 introduced is still exercised elsewhere in this file
# and must keep passing unchanged:
#   * the last GM can leave — test_the_last_gm_can_leave_and_the_owner_can_appoint_another
#   * the owner may remove the last GM — test_the_owner_can_remove_a_gm_even_the_last_one
#   * demoting someone else is unguarded — test_the_last_gm_can_be_demoted_by_someone_else
#     and test_an_owner_who_is_a_player_can_set_roles_and_offer_ownership


async def test_the_owner_cannot_step_down_as_the_only_gm(
    gm_client: AsyncClient, db, campaign, gm_user
):
    resp = await gm_client.put(
        f"/api/campaigns/{campaign.id}/members/{gm_user.id}/role",
        json={"role": "player"},
    )

    assert resp.status_code == 400
    assert "GM" in resp.json()["detail"]
    member = await db.get(CampaignMember, (campaign.id, gm_user.id))
    assert member.role == MemberRole.gm
    assert await ownership_service.campaign_has_gm(db, campaign.id) is True


async def test_the_owner_can_step_down_while_another_gm_exists(
    player_client: AsyncClient, db, player_owned, gm_user, player_user
):
    """`player_owned`'s owner (`player_user`) is a plain player; `gm_user` is
    its only GM. Making the owner a co-GM first, then stepping back down,
    leaves `gm_user` still running the table — the case D57 exists for."""
    promoted = await player_client.put(
        f"/api/campaigns/{player_owned.id}/members/{player_user.id}/role",
        json={"role": "gm"},
    )
    assert promoted.status_code == 200

    stepped_down = await player_client.put(
        f"/api/campaigns/{player_owned.id}/members/{player_user.id}/role",
        json={"role": "player"},
    )

    assert stepped_down.status_code == 200
    member = await db.get(CampaignMember, (player_owned.id, player_user.id))
    assert member.role == MemberRole.player
    assert await ownership_service.campaign_has_gm(db, player_owned.id) is True
    other_gm = await db.get(CampaignMember, (player_owned.id, gm_user.id))
    assert other_gm.role == MemberRole.gm


# ── Leaving and removing ──────────────────────────────────────────────────────


async def test_the_owner_cannot_leave(player_client: AsyncClient, db, player_owned):
    resp = await player_client.delete(f"/api/campaigns/{player_owned.id}/members/me")

    assert resp.status_code == 400
    assert "Transfer ownership" in resp.json()["detail"]


async def test_a_gm_cannot_remove_the_owner(
    gm_client: AsyncClient, db, player_owned, player_user
):
    resp = await gm_client.delete(
        f"/api/campaigns/{player_owned.id}/members/{player_user.id}"
    )

    assert resp.status_code == 400
    assert await db.get(CampaignMember, (player_owned.id, player_user.id)) is not None


async def test_a_gm_cannot_remove_another_gm(gm_client: AsyncClient, db, player_owned):
    """That takes their role away as well as their seat, and roles are the owner's."""
    other_gm = await _user(db, "Co-GM")
    await _join(db, player_owned, other_gm, MemberRole.gm)

    resp = await gm_client.delete(
        f"/api/campaigns/{player_owned.id}/members/{other_gm.id}"
    )

    assert resp.status_code == 403
    assert await db.get(CampaignMember, (player_owned.id, other_gm.id)) is not None


async def test_a_gm_can_remove_a_player(gm_client: AsyncClient, db, player_owned):
    someone = await _user(db, "Someone")
    await _join(db, player_owned, someone)

    resp = await gm_client.delete(
        f"/api/campaigns/{player_owned.id}/members/{someone.id}"
    )

    assert resp.status_code == 204
    assert await db.get(CampaignMember, (player_owned.id, someone.id)) is None


async def test_the_owner_can_remove_a_gm_even_the_last_one(
    player_client: AsyncClient, db, player_owned, gm_user
):
    resp = await player_client.delete(
        f"/api/campaigns/{player_owned.id}/members/{gm_user.id}"
    )

    assert resp.status_code == 204
    assert await ownership_service.campaign_has_gm(db, player_owned.id) is False


async def test_a_player_who_is_not_the_owner_cannot_remove_anyone(
    player_client: AsyncClient, db, campaign_with_player
):
    someone = await _user(db, "Someone")
    await _join(db, campaign_with_player, someone)

    resp = await player_client.delete(
        f"/api/campaigns/{campaign_with_player.id}/members/{someone.id}"
    )

    assert resp.status_code == 403


async def test_removing_a_member_cancels_an_offer_to_them(
    gm_client: AsyncClient, db, campaign, player_user
):
    await _join(db, campaign, player_user)
    offer = await _offer(db, campaign, player_user)

    resp = await gm_client.delete(
        f"/api/campaigns/{campaign.id}/members/{player_user.id}"
    )

    assert resp.status_code == 204
    await db.refresh(offer)
    assert offer.outcome == "cancelled"


# ── Roles ─────────────────────────────────────────────────────────────────────


async def test_every_role_change_is_audited_and_an_unchanged_one_is_not(
    gm_client: AsyncClient, db, campaign_with_player, player_user, gm_user
):
    url = f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}/role"

    promoted = await gm_client.put(url, json={"role": "gm"})
    again = await gm_client.put(url, json={"role": "gm"})
    demoted = await gm_client.put(url, json={"role": "player"})

    assert [promoted.status_code, again.status_code, demoted.status_code] == [200] * 3
    entries = await _events(db, campaign_with_player.id, "campaign.member.role_changed")
    assert [(e.context["from"], e.context["to"]) for e in entries] == [
        ("player", "gm"),
        ("gm", "player"),
    ]
    assert all(e.actor_id == gm_user.id for e in entries)
    assert {e.target_id for e in entries} == {str(player_user.id)}


async def test_a_role_cannot_be_set_on_someone_who_is_not_a_member(
    gm_client: AsyncClient, db, campaign
):
    stranger = await _user(db, "Stranger")

    resp = await gm_client.put(
        f"/api/campaigns/{campaign.id}/members/{stranger.id}/role", json={"role": "gm"}
    )

    assert resp.status_code == 404
    assert await db.get(CampaignMember, (campaign.id, stranger.id)) is None


# ── Membership management: the owner half of "GM or owner" ────────────────────


async def test_an_owner_who_is_a_player_manages_invites_and_join_requests(
    player_client: AsyncClient, db, player_owned
):
    """The half #643 left for #644 (`invite_service.can_manage_membership`)."""
    newcomer = await _user(db, "Newcomer")
    request = CampaignJoinRequest(campaign_id=player_owned.id, user_id=newcomer.id)
    db.add(request)
    await db.flush()

    created = await player_client.post(
        f"/api/campaigns/{player_owned.id}/invites", json={"expires_in_days": 7}
    )
    toggled = await player_client.put(
        f"/api/campaigns/{player_owned.id}/join-approval",
        json={"join_requires_approval": True},
    )
    listed = await player_client.get(f"/api/campaigns/{player_owned.id}/join-requests")
    approved = await player_client.post(
        f"/api/campaigns/{player_owned.id}/join-requests/{request.id}/approve"
    )

    assert created.status_code == 201
    assert toggled.status_code == 200
    assert [row["user_id"] for row in listed.json()] == [str(newcomer.id)]
    assert approved.status_code == 204
    assert await db.get(CampaignMember, (player_owned.id, newcomer.id)) is not None


async def test_a_player_who_is_not_the_owner_cannot_manage_membership(
    player_client: AsyncClient, db, campaign_with_player
):
    invites = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/invites"
    )
    create = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/invites", json={}
    )
    requests = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/join-requests"
    )

    assert [invites.status_code, create.status_code, requests.status_code] == [403] * 3


async def test_can_manage_membership_is_gm_or_owner_and_nobody_else(
    db, player_owned, gm_user, player_user
):
    bystander = await _user(db, "Bystander")
    await _join(db, player_owned, bystander)

    assert await invite_service.can_manage_membership(db, player_owned, player_user)
    assert await invite_service.can_manage_membership(db, player_owned, gm_user)
    assert not await invite_service.can_manage_membership(db, player_owned, bystander)


# ── Transfer offers ───────────────────────────────────────────────────────────


async def test_offering_changes_nothing_until_it_is_accepted(
    gm_client: AsyncClient, db, campaign_with_player, gm_user, player_user
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign_with_player.id}/ownership/offer",
        json={"user_id": str(player_user.id)},
    )

    assert resp.status_code == 201
    assert resp.json()["expires_at"] > resp.json()["created_at"]
    await db.refresh(campaign_with_player)
    assert campaign_with_player.owner_id == gm_user.id
    [entry] = await _events(db, campaign_with_player.id, "campaign.ownership.offered")
    assert entry.target_id == str(player_user.id)


async def test_the_offer_lasts_seven_days(
    db, campaign_with_player, gm_user, player_user
):
    before = datetime.now(timezone.utc)
    offer = await ownership_service.create_offer(
        db, campaign_with_player, gm_user, player_user.id
    )
    assert offer.expires_at - before >= timedelta(days=7) - timedelta(seconds=5)
    assert offer.expires_at - before <= timedelta(days=7) + timedelta(seconds=5)


async def test_accepting_moves_ownership_and_is_audited(
    player_client: AsyncClient, db, campaign_with_player, gm_user, player_user
):
    offer = await _offer(db, campaign_with_player, player_user)

    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/ownership/accept"
    )

    assert resp.status_code == 200
    assert resp.json()["is_owner"] is True
    await db.refresh(campaign_with_player)
    await db.refresh(offer)
    assert campaign_with_player.owner_id == player_user.id
    assert (offer.outcome, offer.resolved_at is not None) == ("accepted", True)
    [entry] = await _events(
        db, campaign_with_player.id, "campaign.ownership.transferred"
    )
    assert entry.context["from_user_id"] == str(gm_user.id)
    assert entry.context["to_user_id"] == str(player_user.id)
    # Roles are untouched by a transfer: the new owner is still a player and
    # the old owner is still the GM.
    assert (
        await db.get(CampaignMember, (campaign_with_player.id, player_user.id))
    ).role == MemberRole.player
    assert (
        await db.get(CampaignMember, (campaign_with_player.id, gm_user.id))
    ).role == MemberRole.gm


async def test_declining_leaves_the_owner_and_is_audited(
    player_client: AsyncClient, db, campaign_with_player, gm_user, player_user
):
    offer = await _offer(db, campaign_with_player, player_user)

    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/ownership/decline"
    )

    assert resp.status_code == 204
    await db.refresh(campaign_with_player)
    await db.refresh(offer)
    assert campaign_with_player.owner_id == gm_user.id
    assert offer.outcome == "declined"
    assert await _events(
        db, campaign_with_player.id, "campaign.ownership.offer_declined"
    )


async def test_cancelling_leaves_the_owner_and_is_audited(
    gm_client: AsyncClient, db, campaign_with_player, gm_user, player_user
):
    offer = await _offer(db, campaign_with_player, player_user)

    resp = await gm_client.delete(
        f"/api/campaigns/{campaign_with_player.id}/ownership/offer"
    )

    assert resp.status_code == 204
    await db.refresh(campaign_with_player)
    await db.refresh(offer)
    assert campaign_with_player.owner_id == gm_user.id
    assert offer.outcome == "cancelled"
    assert await _events(
        db, campaign_with_player.id, "campaign.ownership.offer_cancelled"
    )


async def test_an_expired_offer_cannot_be_accepted_and_reads_as_expired(
    player_client: AsyncClient, db, campaign_with_player, gm_user, player_user
):
    """Lazy expiry: nothing swept it, and it still cannot be used."""
    past = datetime.now(timezone.utc) - timedelta(days=8)
    offer = await _offer(
        db,
        campaign_with_player,
        player_user,
        created_at=past,
        expires_at=past + timedelta(days=7),
    )

    accept = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/ownership/accept"
    )
    assert accept.status_code == 409
    assert "expired" in accept.json()["detail"]

    await db.refresh(campaign_with_player)
    await db.refresh(offer)
    assert campaign_with_player.owner_id == gm_user.id
    assert offer.outcome == "expired"
    pending = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/ownership/offer"
    )
    assert pending.json() is None


async def test_reading_a_stale_offer_resolves_it_as_expired(
    db, campaign_with_player, player_user
):
    past = datetime.now(timezone.utc) - timedelta(days=8)
    offer = await _offer(
        db, campaign_with_player, player_user, created_at=past, expires_at=past
    )

    assert await ownership_service.get_open_offer(db, campaign_with_player.id) is None
    assert (offer.outcome, offer.resolved_at is not None) == ("expired", True)


async def test_the_offer_get_reads_a_stale_offer_as_gone_without_writing(
    gm_client: AsyncClient, db, campaign_with_player, player_user
):
    """#1178: the GET treats a stale offer as expired in memory; the Beat task
    resolves it."""
    past = datetime.now(timezone.utc) - timedelta(days=8)
    offer = await _offer(
        db, campaign_with_player, player_user, created_at=past, expires_at=past
    )

    resp = await gm_client.get(
        f"/api/campaigns/{campaign_with_player.id}/ownership/offer"
    )

    assert resp.status_code == 200
    assert resp.json() is None
    await db.refresh(offer)
    assert offer.resolved_at is None, "a GET must not resolve the offer"

    assert await ownership_service.expire_due_offers(db) == 1
    await db.refresh(offer)
    assert offer.outcome == "expired"
    assert await ownership_service.expire_due_offers(db) == 0, "idempotent"


async def test_a_second_open_offer_is_refused(
    gm_client: AsyncClient, db, campaign_with_player, player_user
):
    other = await _user(db, "Other Member")
    await _join(db, campaign_with_player, other)
    await _offer(db, campaign_with_player, player_user)

    resp = await gm_client.post(
        f"/api/campaigns/{campaign_with_player.id}/ownership/offer",
        json={"user_id": str(other.id)},
    )

    assert resp.status_code == 409
    open_count = await db.scalar(
        select(func.count())
        .select_from(CampaignOwnershipOffer)
        .where(
            CampaignOwnershipOffer.campaign_id == campaign_with_player.id,
            CampaignOwnershipOffer.resolved_at.is_(None),
        )
    )
    assert open_count == 1


async def test_an_expired_offer_does_not_block_a_new_one(
    gm_client: AsyncClient, db, campaign_with_player, player_user
):
    past = datetime.now(timezone.utc) - timedelta(days=8)
    await _offer(
        db, campaign_with_player, player_user, created_at=past, expires_at=past
    )

    resp = await gm_client.post(
        f"/api/campaigns/{campaign_with_player.id}/ownership/offer",
        json={"user_id": str(player_user.id)},
    )

    assert resp.status_code == 201


async def test_the_database_allows_only_one_open_offer_per_campaign(
    db, campaign_with_player, player_user
):
    """The partial unique index, which is what holds when two requests race."""
    await _offer(db, campaign_with_player, player_user)
    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            await _offer(db, campaign_with_player, player_user)


async def test_offering_to_a_non_member_is_refused(
    gm_client: AsyncClient, db, campaign
):
    stranger = await _user(db, "Stranger")

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/ownership/offer",
        json={"user_id": str(stranger.id)},
    )

    assert resp.status_code == 400
    assert (
        await db.scalar(
            select(func.count())
            .select_from(CampaignOwnershipOffer)
            .where(CampaignOwnershipOffer.campaign_id == campaign.id)
        )
        == 0
    )


async def test_the_owner_cannot_offer_to_themselves(
    gm_client: AsyncClient, campaign, gm_user
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/ownership/offer",
        json={"user_id": str(gm_user.id)},
    )
    assert resp.status_code == 400


async def test_only_the_recipient_can_accept_or_decline(
    player_client: AsyncClient, db, campaign_with_player
):
    other = await _user(db, "Intended Recipient")
    await _join(db, campaign_with_player, other)
    offer = await _offer(db, campaign_with_player, other)

    accept = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/ownership/accept"
    )
    decline = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/ownership/decline"
    )

    assert [accept.status_code, decline.status_code] == [404, 404]
    await db.refresh(offer)
    assert offer.resolved_at is None


async def test_a_double_accept_transfers_once(
    player_client: AsyncClient, db, campaign_with_player, player_user
):
    await _offer(db, campaign_with_player, player_user)
    url = f"/api/campaigns/{campaign_with_player.id}/ownership/accept"

    first = await player_client.post(url)
    second = await player_client.post(url)

    assert first.status_code == 200
    assert second.status_code == 404
    assert (
        len(
            await _events(db, campaign_with_player.id, "campaign.ownership.transferred")
        )
        == 1
    )


async def test_an_offer_from_a_former_owner_cannot_be_accepted(
    player_client: AsyncClient, db, campaign_with_player, player_user
):
    """An admin reassigned ownership after the offer was made."""
    offer = await _offer(db, campaign_with_player, player_user)
    newcomer = await _user(db, "Admin's Pick")
    await _join(db, campaign_with_player, newcomer)
    campaign_with_player.owner_id = newcomer.id
    await db.flush()

    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/ownership/accept"
    )

    assert resp.status_code == 409
    await db.refresh(offer)
    await db.refresh(campaign_with_player)
    assert offer.outcome == "cancelled"
    assert campaign_with_player.owner_id == newcomer.id


async def test_a_recipient_who_is_no_longer_a_member_cannot_accept(
    db, campaign_with_player, gm_user, player_user
):
    """Defence in depth under the HTTP gate, which already needs membership.

    Leaving cancels an offer, but a membership row can go by other routes (an
    account deletion, a direct removal racing the accept), so accepting checks
    for itself rather than trusting that every exit tidied up.
    """
    offer = await _offer(db, campaign_with_player, player_user)
    await db.delete(
        await db.get(CampaignMember, (campaign_with_player.id, player_user.id))
    )
    await db.flush()

    with pytest.raises(ownership_service.OwnershipError) as refused:
        await ownership_service.accept_offer(db, campaign_with_player, player_user)

    assert refused.value.status_code == 409
    assert offer.outcome == "cancelled"
    assert campaign_with_player.owner_id == gm_user.id


async def test_leaving_cancels_an_offer_to_the_leaver(
    db, campaign_with_player, player_user
):
    offer = await _offer(db, campaign_with_player, player_user)

    await campaign_service.leave_campaign(db, campaign_with_player.id, player_user.id)

    await db.refresh(offer)
    assert offer.outcome == "cancelled"


async def test_the_pending_offer_is_shown_to_its_two_parties_only(
    player_client: AsyncClient, db, campaign_with_player, player_user
):
    bystander = await _user(db, "Bystander")
    await _join(db, campaign_with_player, bystander)
    to_player = await _offer(db, campaign_with_player, player_user)

    as_recipient = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/ownership/offer"
    )
    assert as_recipient.status_code == 200
    assert as_recipient.json()["id"] == str(to_player.id)

    # Same client, different offer: now the player is neither party.
    to_player.resolved_at = datetime.now(timezone.utc)
    to_player.outcome = "cancelled"
    await db.flush()
    await _offer(db, campaign_with_player, bystander)

    as_bystander = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/ownership/offer"
    )
    assert as_bystander.status_code == 200
    assert as_bystander.json() is None


async def test_the_owner_sees_their_pending_offer(
    gm_client: AsyncClient, db, campaign_with_player, player_user
):
    await _offer(db, campaign_with_player, player_user)

    resp = await gm_client.get(
        f"/api/campaigns/{campaign_with_player.id}/ownership/offer"
    )

    assert resp.json()["to_user"] == {
        "id": str(player_user.id),
        "display_name": "Test Player",
    }


async def test_two_concurrent_accepts_transfer_exactly_once(engine):
    """The row lock (#644). Two separate connections, really committing.

    The first accept holds its lock uncommitted while the second starts, so the
    second must wait and then find the offer resolved. Without ``FOR UPDATE``
    both read it open under READ COMMITTED and both "accept". The per-test
    ``db`` fixture never commits, so this test builds and removes its own rows.
    """
    suffix = uuid.uuid4().hex[:10]
    async with AsyncSession(engine, expire_on_commit=False) as setup:
        owner, recipient = (
            User(oidc_sub=f"race-{who}-{suffix}", oidc_issuer="race", display_name=who)
            for who in ("owner", "recipient")
        )
        setup.add_all([owner, recipient])
        await setup.flush()
        campaign = Campaign(name=f"Race {suffix}", owner_id=owner.id)
        setup.add(campaign)
        await setup.flush()
        setup.add_all(
            [
                CampaignMember(
                    campaign_id=campaign.id, user_id=owner.id, role=MemberRole.gm
                ),
                CampaignMember(
                    campaign_id=campaign.id,
                    user_id=recipient.id,
                    role=MemberRole.player,
                ),
                CampaignOwnershipOffer(
                    campaign_id=campaign.id,
                    from_user_id=owner.id,
                    to_user_id=recipient.id,
                    expires_at=datetime.now(timezone.utc) + timedelta(days=7),
                ),
            ]
        )
        await setup.commit()
        campaign_id, owner_id, recipient_id = campaign.id, owner.id, recipient.id

    try:
        first = AsyncSession(engine, expire_on_commit=False)
        second = AsyncSession(engine, expire_on_commit=False)
        try:
            user_a = await first.get(User, recipient_id)
            user_b = await second.get(User, recipient_id)
            campaign_a = await first.get(Campaign, campaign_id)
            campaign_b = await second.get(Campaign, campaign_id)

            await ownership_service.accept_offer(first, campaign_a, user_a)

            async with asyncio.timeout(15):

                async def contender() -> str:
                    try:
                        await ownership_service.accept_offer(second, campaign_b, user_b)
                        await second.commit()
                        return "accepted"
                    except ownership_service.OwnershipError:
                        await second.rollback()
                        return "refused"

                task = asyncio.create_task(contender())
                # Long enough for the contender to reach the lock; the lock, not
                # this sleep, is what the assertion depends on.
                await asyncio.sleep(0.5)
                await first.commit()
                lost = await task
        finally:
            await first.close()
            await second.close()

        async with AsyncSession(engine) as check:
            outcomes = (
                (
                    await check.execute(
                        select(CampaignOwnershipOffer.outcome).where(
                            CampaignOwnershipOffer.campaign_id == campaign_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            final_owner = await check.scalar(
                select(Campaign.owner_id).where(Campaign.id == campaign_id)
            )
        assert lost == "refused"
        assert outcomes == ["accepted"]
        assert final_owner == recipient_id
    finally:
        async with AsyncSession(engine) as cleanup:
            await cleanup.execute(delete(Campaign).where(Campaign.id == campaign_id))
            await cleanup.execute(
                delete(User).where(User.id.in_([owner_id, recipient_id]))
            )
            await cleanup.commit()


# ── Admin recovery ────────────────────────────────────────────────────────────


async def test_an_admin_can_reassign_ownership_to_a_member(
    admin_client: AsyncClient,
    db,
    campaign_with_player,
    gm_user,
    player_user,
    admin_user,
):
    stale = await _offer(db, campaign_with_player, player_user)

    resp = await admin_client.put(
        f"/api/admin/campaigns/{campaign_with_player.id}/owner",
        json={"user_id": str(player_user.id)},
    )

    assert resp.status_code == 200
    assert resp.json()["previous_owner_id"] == str(gm_user.id)
    await db.refresh(campaign_with_player)
    await db.refresh(stale)
    assert campaign_with_player.owner_id == player_user.id
    # The old owner's offer must not be acceptable after the admin decided.
    assert stale.outcome == "cancelled"
    [entry] = await _events(db, campaign_with_player.id, "campaign.owner.reassigned")
    assert entry.actor_id == admin_user.id
    assert entry.context == {
        "from_user_id": str(gm_user.id),
        "to_user_id": str(player_user.id),
    }


async def test_admin_reassignment_requires_the_target_to_be_a_member(
    admin_client: AsyncClient, db, campaign, gm_user, admin_user
):
    resp = await admin_client.put(
        f"/api/admin/campaigns/{campaign.id}/owner",
        json={"user_id": str(admin_user.id)},
    )

    assert resp.status_code == 400
    await db.refresh(campaign)
    assert campaign.owner_id == gm_user.id


async def test_admin_reassignment_is_admin_only(
    gm_client: AsyncClient, campaign, gm_user
):
    resp = await gm_client.put(
        f"/api/admin/campaigns/{campaign.id}/owner", json={"user_id": str(gm_user.id)}
    )
    assert resp.status_code == 403


async def test_an_admin_can_still_unarchive_and_untrash(
    admin_client: AsyncClient, db, campaign
):
    campaign.is_archived = True
    await db.flush()
    unarchive = await admin_client.post(f"/api/campaigns/{campaign.id}/restore")

    campaign.deleted_at = datetime.now(timezone.utc)
    await db.flush()
    untrash = await admin_client.post(f"/api/campaigns/{campaign.id}/undelete")

    assert [unarchive.status_code, untrash.status_code] == [200, 200]


async def test_the_trash_lists_what_you_own_not_what_you_gm(
    gm_client: AsyncClient, db, player_owned
):
    player_owned.deleted_at = datetime.now(timezone.utc)
    await db.flush()

    resp = await gm_client.get("/api/campaigns/trash/mine")

    assert resp.json() == []


# ── Migration e4f5a6b7c8da ────────────────────────────────────────────────────

_MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "e4f5a6b7c8da_campaign_ownership.py"
)


def _alembic_scripts():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend_root = Path(__file__).resolve().parent.parent
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    return ScriptDirectory.from_config(config)


def _migration_module():
    from importlib import util

    spec = util.spec_from_file_location("e4f5a6b7c8da", _MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_campaign_ownership_migration_sits_where_it_was_put():
    """Its place in the chain, pinned.

    Not ``e4f5a6b7c8d9``, the id the chain's naming pattern suggests: that one
    already exists (lore proposal targets, #21 in the chain), and a duplicate
    revision id makes Alembic silently see two heads.

    This was "…is the one head" until the notifications migration landed on top
    of it (#655). The single-head guarantee itself did not move — it lives with
    whichever migration is currently the tip, now
    ``test_notifications.test_there_is_exactly_one_head``.
    """
    scripts = _alembic_scripts()
    assert scripts.get_revision("e4f5a6b7c8da").down_revision == "d3e4f5a6b7c8"
    assert "e4f5a6b7c8da" in {
        revision.revision for revision in scripts.walk_revisions()
    }


def test_the_campaign_ownership_migration_is_raw_sql_and_fails_loudly():
    """Raw SQL per CLAUDE.md; the backfill and its guard are the behaviour.

    Earliest-joined GM with ``user_id`` as the tiebreak; a campaign left NULL
    raises before NOT NULL is set, rather than being papered over.
    """
    source = _MIGRATION.read_text(encoding="utf-8")

    assert "ALTER TABLE campaigns ADD COLUMN owner_id UUID" in source
    assert "SELECT DISTINCT ON (campaign_id) campaign_id, user_id" in source
    assert "ORDER BY campaign_id, joined_at, user_id" in source
    assert "RAISE EXCEPTION" in source
    assert "WHERE owner_id IS NULL" in source
    assert "ON DELETE RESTRICT" in source
    assert "CREATE TABLE campaign_ownership_offers" in source
    assert "WHERE resolved_at IS NULL" in source
    # Order matters: backfill, then the guard, then NOT NULL.
    assert (
        source.index("DISTINCT ON")
        < source.index("RAISE EXCEPTION")
        < source.index("SET NOT NULL")
    )
    assert "op.create_table(" not in source
    assert "op.add_column(" not in source
    assert "sa.Enum(" not in source


def test_the_offer_outcome_check_matches_the_model():
    assert _migration_module().OUTCOMES_SQL == ", ".join(
        f"'{o}'" for o in OFFER_OUTCOMES
    )


async def _upgrade_a_seeded_pre_644_schema(engine, seed) -> dict:
    """Run this migration's real ``upgrade()`` against seeded pre-#644 tables.

    In a scratch schema inside one transaction that is always rolled back, so
    the shared test schema (built by ``create_all``, already post-#644) is never
    touched. The tables carry only the columns the migration reads or writes.
    Returns ``{campaign_id: owner_id}`` after the upgrade.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _migration_module()
    schema = f"mig644_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(text("CREATE TABLE users (id UUID PRIMARY KEY)"))
            await conn.execute(
                text("CREATE TABLE campaigns (id UUID PRIMARY KEY, name TEXT)")
            )
            await conn.execute(
                text(
                    "CREATE TABLE campaign_members ("
                    " campaign_id UUID REFERENCES campaigns (id),"
                    " user_id UUID REFERENCES users (id),"
                    " role TEXT NOT NULL,"
                    " joined_at TIMESTAMPTZ NOT NULL,"
                    " PRIMARY KEY (campaign_id, user_id))"
                )
            )
            await seed(conn)

            def upgrade(sync_conn):
                context = MigrationContext.configure(sync_conn)
                with Operations.context(context):
                    module.upgrade()

            await conn.run_sync(upgrade)
            rows = await conn.execute(text("SELECT id, owner_id FROM campaigns"))
            return {campaign_id: owner_id for campaign_id, owner_id in rows.all()}
        finally:
            await transaction.rollback()


async def _seed_users(conn, *user_ids):
    for user_id in user_ids:
        await conn.execute(text("INSERT INTO users (id) VALUES (:id)"), {"id": user_id})


async def _seed_campaign(conn, campaign_id, members):
    await conn.execute(
        text("INSERT INTO campaigns (id, name) VALUES (:id, 'c')"), {"id": campaign_id}
    )
    for user_id, role, joined_at in members:
        await conn.execute(
            text(
                "INSERT INTO campaign_members (campaign_id, user_id, role, joined_at) "
                "VALUES (:c, :u, :r, :j)"
            ),
            {"c": campaign_id, "u": user_id, "r": role, "j": joined_at},
        )


async def test_the_backfill_picks_the_earliest_joined_gm(engine):
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    early_gm, late_gm, early_player, solo_gm = (uuid.uuid4() for _ in range(4))
    # Tiebreak: two GMs joining at the same instant resolve by user_id.
    tie_low, tie_high = sorted([uuid.uuid4(), uuid.uuid4()])
    co_gm, single_gm, tied = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    async def seed(conn):
        await _seed_users(
            conn, early_gm, late_gm, early_player, solo_gm, tie_low, tie_high
        )
        await _seed_campaign(
            conn,
            co_gm,
            [
                # A player who joined first must not become the owner.
                (early_player, "player", t0 - timedelta(days=30)),
                (late_gm, "gm", t0 + timedelta(days=3)),
                (early_gm, "gm", t0),
            ],
        )
        await _seed_campaign(conn, single_gm, [(solo_gm, "gm", t0)])
        await _seed_campaign(conn, tied, [(tie_high, "gm", t0), (tie_low, "gm", t0)])

    owners = await _upgrade_a_seeded_pre_644_schema(engine, seed)

    assert owners == {co_gm: early_gm, single_gm: solo_gm, tied: tie_low}


async def test_a_campaign_with_no_gm_makes_the_upgrade_raise(engine):
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    gm, player = uuid.uuid4(), uuid.uuid4()
    fine, orphan = uuid.uuid4(), uuid.uuid4()

    async def seed(conn):
        await _seed_users(conn, gm, player)
        await _seed_campaign(conn, fine, [(gm, "gm", t0)])
        await _seed_campaign(conn, orphan, [(player, "player", t0)])

    with pytest.raises(DBAPIError) as raised:
        await _upgrade_a_seeded_pre_644_schema(engine, seed)

    message = str(raised.value)
    assert "have no GM to become the owner" in message
    assert "1 campaign(s)" in message
    assert str(orphan) in message
    assert str(fine) not in message
