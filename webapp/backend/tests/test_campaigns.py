"""Tests for campaign CRUD, membership management, lore, and milestones."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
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
    gm_client: AsyncClient,
):
    # Generate invite code first
    regen = await gm_client.post(f"/api/campaigns/{campaign.id}/invite/regenerate")
    assert regen.status_code == 200
    invite_code = regen.json()["invite_code"]

    resp = await player_client.post("/api/campaigns/join", json={"invite_code": invite_code})
    assert resp.status_code == 200
    assert resp.json()["id"] == str(campaign.id)


async def test_join_campaign_invalid_code(player_client: AsyncClient):
    resp = await player_client.post("/api/campaigns/join", json={"invite_code": "BADCODE"})
    assert resp.status_code == 400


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


# ── Lore entries ───────────────────────────────────────────────────────────────

async def test_create_lore_entry(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore",
        json={"entry_type": "location", "title": "The Tavern", "body": "A cozy inn."},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["title"] == "The Tavern"
    assert data["entry_type"] == "location"


async def test_create_lore_invalid_type(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore",
        json={"entry_type": "dragon", "title": "Oops", "body": "Bad type."},
    )
    assert resp.status_code == 422


async def test_list_lore_entries(
    gm_client: AsyncClient, campaign_with_player: Campaign, player_client: AsyncClient
):
    await gm_client.post(
        f"/api/campaigns/{campaign_with_player.id}/lore",
        json={"entry_type": "npc", "title": "Elara", "body": "An elf."},
    )
    resp = await player_client.get(f"/api/campaigns/{campaign_with_player.id}/lore")
    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_delete_lore_entry(gm_client: AsyncClient, campaign: Campaign):
    create = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore",
        json={"entry_type": "item", "title": "Sword", "body": "A magic sword."},
    )
    entry_id = create.json()["id"]
    resp = await gm_client.delete(f"/api/campaigns/{campaign.id}/lore/{entry_id}")
    assert resp.status_code == 204


# ── Analytics ──────────────────────────────────────────────────────────────────

async def test_get_analytics(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/analytics")
    assert resp.status_code == 200
    data = resp.json()
    assert "total_sessions" in data
    assert "members" in data
