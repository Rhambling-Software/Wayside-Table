"""Tests for campaign CRUD, membership management, lore, and milestones."""

import io
import zipfile
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_entry_version import LoreEntryVersion
from app.models.session import Session
from app.models.user import User


# ── List campaigns ─────────────────────────────────────────────────────────────

async def test_list_campaigns_empty(gm_client: AsyncClient, gm_user: User, db: AsyncSession):
    resp = await gm_client.get("/api/campaigns")
    assert resp.status_code == 200
    assert resp.json() == []


async def test_list_campaigns_returns_members_campaigns(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.get("/api/campaigns")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["name"] == "Test Campaign"


async def test_list_campaigns_requires_auth(anon_client: AsyncClient):
    resp = await anon_client.get("/api/campaigns")
    assert resp.status_code == 401


# ── Create campaign ────────────────────────────────────────────────────────────

async def test_create_campaign(gm_client: AsyncClient):
    resp = await gm_client.post(
        "/api/campaigns",
        json={"name": "New Campaign", "game_system": "Pathfinder"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "New Campaign"
    assert data["game_system"] == "Pathfinder"


async def test_create_campaign_creator_becomes_gm(
    gm_client: AsyncClient, gm_user: User, db: AsyncSession
):
    resp = await gm_client.post("/api/campaigns", json={"name": "GM Test"})
    assert resp.status_code == 201
    campaign_id = resp.json()["id"]

    from sqlalchemy import select
    member = await db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == gm_user.id,
        )
    )
    assert member is not None
    assert member.role == MemberRole.gm


async def test_create_campaign_requires_auth(anon_client: AsyncClient):
    resp = await anon_client.post("/api/campaigns", json={"name": "Nope"})
    assert resp.status_code == 401


# ── Get campaign ───────────────────────────────────────────────────────────────

async def test_get_campaign(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}")
    assert resp.status_code == 200
    assert resp.json()["id"] == str(campaign.id)


async def test_get_campaign_404(gm_client: AsyncClient):
    import uuid
    resp = await gm_client.get(f"/api/campaigns/{uuid.uuid4()}")
    assert resp.status_code == 403  # not a member → 403 before 404


async def test_get_campaign_non_member_forbidden(
    player_client: AsyncClient, campaign: Campaign
):
    resp = await player_client.get(f"/api/campaigns/{campaign.id}")
    assert resp.status_code == 403


# ── Update campaign ────────────────────────────────────────────────────────────

async def test_update_campaign(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"name": "Renamed Campaign", "game_system": "Call of Cthulhu"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["name"] == "Renamed Campaign"
    assert data["game_system"] == "Call of Cthulhu"


async def test_update_campaign_player_forbidden(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
):
    resp = await player_client.patch(
        f"/api/campaigns/{campaign_with_player.id}",
        json={"name": "Hacked"},
    )
    assert resp.status_code == 403


async def test_archive_campaign_marks_campaign_archived(
    gm_client: AsyncClient,
    campaign: Campaign,
):
    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/archive")
    assert resp.status_code == 200
    data = resp.json()
    assert data["is_archived"] is True
    assert data["archived_at"] is not None


async def test_restore_campaign_requires_admin(
    gm_client: AsyncClient,
    campaign: Campaign,
):
    await gm_client.post(f"/api/campaigns/{campaign.id}/archive")
    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/restore")
    assert resp.status_code == 403


async def test_admin_can_restore_archived_campaign(
    admin_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
):
    campaign.is_archived = True
    campaign.archived_at = datetime.now(timezone.utc)
    await db.flush()

    resp = await admin_client.post(f"/api/campaigns/{campaign.id}/restore")
    assert resp.status_code == 200
    data = resp.json()
    assert data["is_archived"] is False
    assert data["archived_at"] is None


# ── Delete campaign ────────────────────────────────────────────────────────────

async def test_delete_campaign(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.delete(f"/api/campaigns/{campaign.id}")
    assert resp.status_code == 204


async def test_delete_campaign_player_forbidden(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
):
    resp = await player_client.delete(f"/api/campaigns/{campaign_with_player.id}")
    assert resp.status_code == 403


# ── Join campaign ──────────────────────────────────────────────────────────────

async def test_join_campaign_by_invite_code(
    player_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
):
    # Set invite code directly to avoid multi-client auth override conflict
    campaign.invite_code = "TESTJOIN8"
    await db.flush()

    resp = await player_client.post("/api/campaigns/join", json={"invite_code": "TESTJOIN8"})
    assert resp.status_code == 200
    assert resp.json()["id"] == str(campaign.id)


async def test_join_campaign_invalid_code(player_client: AsyncClient):
    resp = await player_client.post("/api/campaigns/join", json={"invite_code": "BADCODE"})
    assert resp.status_code == 400


async def test_join_campaign_rejects_archived_campaign(
    player_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
):
    campaign.invite_code = "ARCHIVE01"
    campaign.is_archived = True
    await db.flush()

    resp = await player_client.post("/api/campaigns/join", json={"invite_code": "ARCHIVE01"})
    assert resp.status_code == 400
    assert "archived" in resp.json()["detail"]


# ── Members ────────────────────────────────────────────────────────────────────

async def test_list_members(
    gm_client: AsyncClient, campaign_with_player: Campaign, player_user: User
):
    resp = await gm_client.get(f"/api/campaigns/{campaign_with_player.id}/members")
    assert resp.status_code == 200
    members = resp.json()
    assert len(members) == 2
    roles = {m["role"] for m in members}
    assert roles == {"gm", "player"}


async def test_remove_member(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
):
    resp = await gm_client.delete(
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}"
    )
    assert resp.status_code == 204


async def test_remove_member_player_forbidden(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
):
    resp = await player_client.delete(
        f"/api/campaigns/{campaign_with_player.id}/members/{gm_user.id}"
    )
    assert resp.status_code == 403


async def test_leave_campaign(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.delete(
        f"/api/campaigns/{campaign_with_player.id}/members/me"
    )
    assert resp.status_code == 204


# ── Invite code ────────────────────────────────────────────────────────────────

async def test_regenerate_invite_code(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/invite/regenerate")
    assert resp.status_code == 200
    assert resp.json()["invite_code"] is not None


# ── Milestones ─────────────────────────────────────────────────────────────────

async def test_create_milestone(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/milestones",
        json={"title": "First Session", "description": "We started!"},
    )
    assert resp.status_code == 201
    assert resp.json()["title"] == "First Session"


async def test_create_milestone_player_forbidden(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/milestones",
        json={"title": "Nope"},
    )
    assert resp.status_code == 403


async def test_list_milestones(gm_client: AsyncClient, campaign: Campaign):
    await gm_client.post(
        f"/api/campaigns/{campaign.id}/milestones",
        json={"title": "Milestone 1"},
    )
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/milestones")
    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_delete_milestone(gm_client: AsyncClient, campaign: Campaign):
    create = await gm_client.post(
        f"/api/campaigns/{campaign.id}/milestones",
        json={"title": "To Delete"},
    )
    milestone_id = create.json()["id"]
    resp = await gm_client.delete(f"/api/campaigns/{campaign.id}/milestones/{milestone_id}")
    assert resp.status_code == 204


async def test_list_milestones_includes_generated_recurring_npc_entry(
    gm_client: AsyncClient, campaign: Campaign, confirmed_session: Session, db: AsyncSession, gm_user: User
):
    from app.models.npc import NPC, NPCAppearance
    from app.models.session import Session, SchedulingMode, SessionStatus
    from datetime import datetime, timedelta, timezone

    second_session = Session(
        campaign_id=campaign.id,
        title="Later Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=10),
        created_by=gm_user.id,
    )
    db.add(second_session)
    await db.flush()

    npc = NPC(campaign_id=campaign.id, created_by=gm_user.id, name="Captain Mire", tags=["ally"])
    db.add(npc)
    await db.flush()
    db.add(NPCAppearance(npc_id=npc.id, session_id=confirmed_session.id))
    db.add(NPCAppearance(npc_id=npc.id, session_id=second_session.id))
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/milestones")
    assert resp.status_code == 200
    data = resp.json()
    generated = [m for m in data if m.get("generated")]
    assert len(generated) == 1
    assert generated[0]["title"] == "Captain Mire reappeared"
    assert generated[0]["source_npc_id"] == str(npc.id)


async def test_list_milestones_emits_each_reappearance(
    gm_client: AsyncClient, campaign: Campaign, confirmed_session: Session, db: AsyncSession, gm_user: User
):
    from app.models.npc import NPC, NPCAppearance
    from app.models.session import Session, SchedulingMode, SessionStatus
    from datetime import datetime, timedelta, timezone

    second_session = Session(
        campaign_id=campaign.id,
        title="Second Return",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=10),
        created_by=gm_user.id,
    )
    third_session = Session(
        campaign_id=campaign.id,
        title="Third Return",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=15),
        created_by=gm_user.id,
    )
    db.add(second_session)
    db.add(third_session)
    await db.flush()

    npc = NPC(campaign_id=campaign.id, created_by=gm_user.id, name="Captain Mire", tags=["ally"])
    db.add(npc)
    await db.flush()
    db.add(NPCAppearance(npc_id=npc.id, session_id=confirmed_session.id))
    db.add(NPCAppearance(npc_id=npc.id, session_id=second_session.id))
    db.add(NPCAppearance(npc_id=npc.id, session_id=third_session.id))
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/milestones")
    assert resp.status_code == 200
    generated = [m for m in resp.json() if m.get("generated")]
    assert len(generated) == 2
    assert {m["session_id"] for m in generated} == {str(second_session.id), str(third_session.id)}


# ── Lore entries ───────────────────────────────────────────────────────────────

async def test_create_lore_entry(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore",
        json={"entry_type": "settlement", "title": "The Tavern", "body": "A cozy inn."},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["title"] == "The Tavern"
    assert data["entry_type"] == "settlement"


async def test_create_lore_invalid_type(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore",
        json={"entry_type": "dragon", "title": "Oops", "body": "Bad type."},
    )
    assert resp.status_code == 422


async def test_list_lore_entries(
    campaign_with_player: Campaign, player_client: AsyncClient, db: AsyncSession
):
    from app.models.lore_entry import LoreEntry, LoreType
    db.add(LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.npc,
        title="Elara",
        body="An elf.",
    ))
    await db.flush()

    resp = await player_client.get(f"/api/campaigns/{campaign_with_player.id}/lore")
    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_delete_lore_entry(gm_client: AsyncClient, campaign: Campaign):
    create = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore",
        json={"entry_type": "artifact", "title": "Sword", "body": "A magic sword."},
    )
    entry_id = create.json()["id"]
    resp = await gm_client.delete(f"/api/campaigns/{campaign.id}/lore/{entry_id}")
    assert resp.status_code == 204


async def test_approve_lore_update_proposal_updates_existing_entry(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
):
    target = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Archivist Pell",
        body="A careful city archivist.",
    )
    db.add(target)
    await db.flush()

    proposal = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Archivist Pell",
        body="Archivist Pell secretly serves the Ashen Circle.",
        linked_session_id=confirmed_session.id,
        proposed_by_bot=True,
        proposed_for_entry_id=target.id,
    )
    db.add(proposal)
    await db.flush()

    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/lore/{proposal.id}/approve")

    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == str(target.id)
    assert data["body"] == "Archivist Pell secretly serves the Ashen Circle."
    assert data["proposed_by_bot"] is False

    await db.refresh(target)
    assert target.body == "Archivist Pell secretly serves the Ashen Circle."

    deleted_proposal = await db.get(LoreEntry, proposal.id)
    assert deleted_proposal is None

    versions = (
        await db.execute(
            select(LoreEntryVersion).where(LoreEntryVersion.lore_entry_id == target.id)
        )
    ).scalars().all()
    assert len(versions) == 1
    assert versions[0].body == "A careful city archivist."


async def test_create_npc(gm_client: AsyncClient, confirmed_session: Session):
    resp = await gm_client.post(
        f"/api/campaigns/{confirmed_session.campaign_id}/npcs",
        json={
            "name": "Archivist Pell",
            "description": "Knows too much.",
            "tags": ["scholar", "ally"],
            "session_ids": [str(confirmed_session.id)],
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Archivist Pell"
    assert data["appearance_count"] == 1
    assert data["session_ids"] == [str(confirmed_session.id)]


async def test_create_npc_rejects_blank_name(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/npcs",
        json={"name": "   ", "description": "Blank name should fail."},
    )
    assert resp.status_code == 422


async def test_list_npcs_player_can_view(
    player_client: AsyncClient, campaign_with_player: Campaign, db: AsyncSession, gm_user: User
):
    from app.models.npc import NPC
    npc = NPC(campaign_id=campaign_with_player.id, created_by=gm_user.id, name="Elowen", tags=["npc"])
    db.add(npc)
    await db.flush()

    resp = await player_client.get(f"/api/campaigns/{campaign_with_player.id}/npcs")
    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_update_npc(gm_client: AsyncClient, campaign: Campaign, confirmed_session: Session, db: AsyncSession, gm_user: User):
    from app.models.npc import NPC
    npc = NPC(campaign_id=campaign.id, created_by=gm_user.id, name="Old Name", tags=[])
    db.add(npc)
    await db.flush()

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}/npcs/{npc.id}",
        json={"name": "New Name", "tags": ["villain"], "session_ids": [str(confirmed_session.id)]},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["name"] == "New Name"
    assert data["tags"] == ["villain"]
    assert data["appearance_count"] == 1


async def test_delete_npc(gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User):
    from app.models.npc import NPC
    npc = NPC(campaign_id=campaign.id, created_by=gm_user.id, name="Temp NPC", tags=[])
    db.add(npc)
    await db.flush()

    resp = await gm_client.delete(f"/api/campaigns/{campaign.id}/npcs/{npc.id}")
    assert resp.status_code == 204


async def test_export_campaign_includes_npcs_md(
    gm_client: AsyncClient, campaign: Campaign, confirmed_session: Session, db: AsyncSession, gm_user: User
):
    from app.models.npc import NPC, NPCAppearance

    npc = NPC(
        campaign_id=campaign.id,
        created_by=gm_user.id,
        name="Archivist Pell",
        description="Keeps the vault ledgers.",
        tags=["ally", "scholar"],
    )
    db.add(npc)
    await db.flush()
    db.add(NPCAppearance(npc_id=npc.id, session_id=confirmed_session.id))
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    assert resp.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    assert "npcs.md" in zf.namelist()
    text = zf.read("npcs.md").decode()
    assert "Archivist Pell" in text
    assert "Confirmed Session" in text


# ── Analytics ──────────────────────────────────────────────────────────────────

async def test_get_analytics(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/analytics")
    assert resp.status_code == 200
    data = resp.json()
    assert "total_sessions" in data
    assert "members" in data
