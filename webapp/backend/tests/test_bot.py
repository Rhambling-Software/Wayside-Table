"""Tests for bot-authenticated endpoints (X-Bot-Key).

``bot_client`` bypasses ``require_bot_auth`` via dependency override.
Tests that validate the key itself use the real ``require_bot_auth``
dependency with an unauthenticated client.
"""

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.app_setting import AppSetting
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.timeslot import TimeSlot
from app.models.user import User


# ── Auth enforcement ───────────────────────────────────────────────────────────


async def test_bot_endpoint_rejects_missing_key(anon_client: AsyncClient):
    resp = await anon_client.get("/api/bot/sessions/upcoming")
    assert resp.status_code == 422  # missing required header → validation error


@pytest.mark.parametrize("key", ["wrong-key", b"caf\xe9"])
async def test_bot_endpoint_rejects_wrong_key(
    anon_client: AsyncClient, bot_api_key_setting: str, db: AsyncSession, key
):
    # anon_client does NOT override require_bot_auth, so the real check runs
    resp = await anon_client.get(
        "/api/bot/sessions/upcoming",
        headers={"X-Bot-Key": key},
    )
    assert resp.status_code == 401


# ── Upcoming sessions ──────────────────────────────────────────────────────────


async def test_bot_upcoming_sessions_empty(bot_client: AsyncClient):
    resp = await bot_client.get("/api/bot/sessions/upcoming")
    assert resp.status_code == 200
    assert resp.json() == []


async def test_bot_upcoming_sessions_returns_confirmed(
    bot_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    s = Session(
        campaign_id=campaign.id,
        title="Upcoming",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=2),
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    resp = await bot_client.get("/api/bot/sessions/upcoming")
    assert resp.status_code == 200
    sessions = resp.json()
    assert any(str(item["session_id"]) == str(s.id) for item in sessions)


async def test_bot_upcoming_excludes_past(
    bot_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    s = Session(
        campaign_id=campaign.id,
        title="Past",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) - timedelta(days=1),
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    resp = await bot_client.get("/api/bot/sessions/upcoming")
    assert all(str(item["session_id"]) != str(s.id) for item in resp.json())


# ── Linked users ───────────────────────────────────────────────────────────────


async def test_bot_linked_users(
    bot_client: AsyncClient,
    campaign_with_player: Campaign,
    discord_link: PlatformLink,
):
    resp = await bot_client.get(
        f"/api/bot/campaigns/{campaign_with_player.id}/linked-users"
    )
    assert resp.status_code == 200
    users = resp.json()
    assert any(u["discord_user_id"] == discord_link.platform_user_id for u in users)


async def test_bot_linked_users_empty_without_links(
    bot_client: AsyncClient, campaign: Campaign
):
    resp = await bot_client.get(f"/api/bot/campaigns/{campaign.id}/linked-users")
    assert resp.status_code == 200
    assert resp.json() == []


# ── Platform link lookup ───────────────────────────────────────────────────────


async def test_bot_platform_link_found(
    bot_client: AsyncClient,
    discord_link: PlatformLink,
    player_user: User,
):
    resp = await bot_client.get(
        f"/api/bot/platform-links/discord/{discord_link.platform_user_id}"
    )
    assert resp.status_code == 200
    data = resp.json()
    assert str(data["user_id"]) == str(player_user.id)
    assert data["display_name"] == player_user.display_name


async def test_bot_platform_link_not_found(bot_client: AsyncClient):
    resp = await bot_client.get("/api/bot/platform-links/discord/nonexistent-uid")
    assert resp.status_code == 404


async def test_bot_platform_link_requires_verified_link(
    bot_client: AsyncClient,
    unverified_discord_link: PlatformLink,
):
    resp = await bot_client.get(
        f"/api/bot/platform-links/discord/{unverified_discord_link.platform_user_id}"
    )
    assert resp.status_code == 404


async def test_bot_platform_link_unknown_platform(bot_client: AsyncClient):
    resp = await bot_client.get("/api/bot/platform-links/telegram/uid")
    assert resp.status_code == 400


# ── Bot vote submission ────────────────────────────────────────────────────────


async def test_bot_submit_vote(
    bot_client: AsyncClient,
    campaign_with_player: Campaign,
    vote_session: Session,
    discord_link: PlatformLink,
    db: AsyncSession,
):
    from sqlalchemy import select

    slot = await db.scalar(
        select(TimeSlot).where(TimeSlot.session_id == vote_session.id)
    )

    resp = await bot_client.put(
        f"/api/bot/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"discord_user_id": discord_link.platform_user_id, "availability": "yes"},
    )
    assert resp.status_code == 200
    assert resp.json()["detail"] == "Vote recorded"


async def test_bot_submit_vote_unlinked_user(
    bot_client: AsyncClient, vote_session: Session, db: AsyncSession
):
    from sqlalchemy import select

    slot = await db.scalar(
        select(TimeSlot).where(TimeSlot.session_id == vote_session.id)
    )
    resp = await bot_client.put(
        f"/api/bot/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"discord_user_id": "ghost-user", "availability": "yes"},
    )
    assert resp.status_code == 404


async def test_bot_submit_vote_requires_verified_link(
    bot_client: AsyncClient,
    vote_session: Session,
    unverified_discord_link: PlatformLink,
    db: AsyncSession,
):
    from sqlalchemy import select

    slot = await db.scalar(
        select(TimeSlot).where(TimeSlot.session_id == vote_session.id)
    )
    resp = await bot_client.put(
        f"/api/bot/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={
            "discord_user_id": unverified_discord_link.platform_user_id,
            "availability": "yes",
        },
    )
    assert resp.status_code == 404


async def test_bot_submit_vote_invalid_availability(
    bot_client: AsyncClient,
    vote_session: Session,
    discord_link: PlatformLink,
    db: AsyncSession,
):
    from sqlalchemy import select

    slot = await db.scalar(
        select(TimeSlot).where(TimeSlot.session_id == vote_session.id)
    )
    resp = await bot_client.put(
        f"/api/bot/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={
            "discord_user_id": discord_link.platform_user_id,
            "availability": "definitely",
        },
    )
    assert resp.status_code == 400


# ── Bot attendance ─────────────────────────────────────────────────────────────


async def test_bot_set_attendance(
    bot_client: AsyncClient,
    confirmed_session: Session,
    discord_link: PlatformLink,
    campaign_with_player: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    # confirmed_session belongs to `campaign`, not `campaign_with_player`
    # Create a confirmed session on campaign_with_player so the discord-linked player is a member
    s = Session(
        campaign_id=campaign_with_player.id,
        title="Attend",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=1),
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    resp = await bot_client.put(
        f"/api/bot/sessions/{s.id}/attendance/{discord_link.platform_user_id}",
        json={"attended": True},
    )
    assert resp.status_code == 200
    assert resp.json()["detail"] == "Attendance recorded"


async def test_bot_set_attendance_unlinked_user(
    bot_client: AsyncClient, confirmed_session: Session
):
    resp = await bot_client.put(
        f"/api/bot/sessions/{confirmed_session.id}/attendance/ghost-uid",
        json={"attended": True},
    )
    assert resp.status_code == 404


async def test_bot_set_attendance_requires_verified_link(
    bot_client: AsyncClient,
    confirmed_session: Session,
    unverified_discord_link: PlatformLink,
):
    resp = await bot_client.put(
        f"/api/bot/sessions/{confirmed_session.id}/attendance/{unverified_discord_link.platform_user_id}",
        json={"attended": True},
    )
    assert resp.status_code == 404


# ── Session timeslots (bot) ────────────────────────────────────────────────────


async def test_bot_session_timeslots(bot_client: AsyncClient, vote_session: Session):
    resp = await bot_client.get(f"/api/bot/sessions/{vote_session.id}/timeslots")
    assert resp.status_code == 200
    data = resp.json()
    assert data["session_id"] == str(vote_session.id)
    assert len(data["slots"]) == 2
    for slot in data["slots"]:
        assert slot["vote_counts"]["yes"] == 0


async def test_bot_session_timeslots_not_found(bot_client: AsyncClient):
    resp = await bot_client.get(f"/api/bot/sessions/{uuid.uuid4()}/timeslots")
    assert resp.status_code == 404


async def test_bot_session_timeslots_game_system_free_text(
    bot_client: AsyncClient, vote_session: Session
):
    """The `campaign` fixture has a free-text game_system and no linked system
    (#133) — the bot response falls back to the free text unchanged."""
    resp = await bot_client.get(f"/api/bot/sessions/{vote_session.id}/timeslots")
    assert resp.status_code == 200
    assert resp.json()["game_system"] == "D&D 5e"


async def test_bot_session_timeslots_game_system_resolved_from_link(
    bot_client: AsyncClient,
    db: AsyncSession,
    gm_user: User,
    game_systems: dict,
):
    """A linked campaign's resolved game_system is the registry short_name,
    even when its free-text column disagrees (#133)."""
    c = Campaign(
        name="Linked Campaign",
        owner_id=gm_user.id,
        game_system="some old freeform text",
        game_system_id=game_systems["pf2e"].id,
    )
    db.add(c)
    await db.flush()
    db.add(CampaignMember(campaign_id=c.id, user_id=gm_user.id, role=MemberRole.gm))
    s = Session(
        campaign_id=c.id,
        title="Linked Session",
        scheduling_mode=SchedulingMode.vote,
        status=SessionStatus.proposed,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    resp = await bot_client.get(f"/api/bot/sessions/{s.id}/timeslots")
    assert resp.status_code == 200
    assert resp.json()["game_system"] == "PF2e"


async def test_bot_session_timeslots_vote_aggregation(
    bot_client: AsyncClient, vote_session: Session, db: AsyncSession
):
    """The grouped vote aggregate returns the same per-slot counts as counting
    rows individually would, across a multi-slot / multi-vote fixture (#96)."""
    from sqlalchemy import select

    from app.models.vote import Availability, Vote

    slots = (
        (
            await db.execute(
                select(TimeSlot)
                .where(TimeSlot.session_id == vote_session.id)
                .order_by(TimeSlot.created_at)
            )
        )
        .scalars()
        .all()
    )
    assert len(slots) == 2
    slot_a, slot_b = slots

    # Distinct voters (unique constraint is per slot+user).
    voters = []
    for i in range(4):
        u = User(
            oidc_sub=f"voter-{i}-{uuid.uuid4()}",
            oidc_issuer="http://test-issuer",
            display_name=f"Voter {i}",
            email=f"voter{i}@test.example",
            is_admin=False,
        )
        db.add(u)
        voters.append(u)
    await db.flush()

    # slot_a: 2 yes, 1 maybe, 1 no ; slot_b: 1 yes, 0 maybe, 0 no
    plan = {
        slot_a.id: [
            Availability.yes,
            Availability.yes,
            Availability.maybe,
            Availability.no,
        ],
        slot_b.id: [Availability.yes],
    }
    for slot_id, avails in plan.items():
        for voter, avail in zip(voters, avails):
            db.add(Vote(time_slot_id=slot_id, user_id=voter.id, availability=avail))
    await db.flush()

    resp = await bot_client.get(f"/api/bot/sessions/{vote_session.id}/timeslots")
    assert resp.status_code == 200
    by_slot = {s["slot_id"]: s["vote_counts"] for s in resp.json()["slots"]}
    assert by_slot[str(slot_a.id)] == {"yes": 2, "maybe": 1, "no": 1}
    assert by_slot[str(slot_b.id)] == {"yes": 1, "maybe": 0, "no": 0}


# ── Guild endpoints ────────────────────────────────────────────────────────────


async def test_bot_guild_next_session_found(
    bot_client: AsyncClient,
    db: AsyncSession,
    gm_user: User,
):
    # Create campaign with guild_id and a confirmed session
    c = Campaign(name="Guild Campaign", guild_id="guild-abc-123", owner_id=gm_user.id)
    db.add(c)
    await db.flush()
    db.add(CampaignMember(campaign_id=c.id, user_id=gm_user.id, role=MemberRole.gm))
    s = Session(
        campaign_id=c.id,
        title="Next",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=1),
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    resp = await bot_client.get("/api/bot/guilds/guild-abc-123/next-session")
    assert resp.status_code == 200
    assert str(resp.json()["session_id"]) == str(s.id)


async def test_bot_guild_next_session_not_found(bot_client: AsyncClient):
    resp = await bot_client.get("/api/bot/guilds/nonexistent-guild/next-session")
    assert resp.status_code == 404


async def test_bot_guild_next_session_game_system_free_text(
    bot_client: AsyncClient,
    db: AsyncSession,
    gm_user: User,
):
    """No free text and no link resolves to null, not an error (#133)."""
    c = Campaign(
        name="Guild Campaign 2", guild_id="guild-freetext-1", owner_id=gm_user.id
    )
    db.add(c)
    await db.flush()
    db.add(CampaignMember(campaign_id=c.id, user_id=gm_user.id, role=MemberRole.gm))
    s = Session(
        campaign_id=c.id,
        title="Next",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=1),
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    resp = await bot_client.get("/api/bot/guilds/guild-freetext-1/next-session")
    assert resp.status_code == 200
    assert resp.json()["game_system"] is None


async def test_bot_guild_next_session_game_system_resolved_from_link(
    bot_client: AsyncClient,
    db: AsyncSession,
    gm_user: User,
    game_systems: dict,
):
    """The resolved effective name (registry short_name) is sent to the bot,
    overriding a stale free-text value (#133)."""
    c = Campaign(
        name="Guild Linked Campaign",
        owner_id=gm_user.id,
        guild_id="guild-linked-1",
        game_system="freeform",
        game_system_id=game_systems["dnd5e"].id,
    )
    db.add(c)
    await db.flush()
    db.add(CampaignMember(campaign_id=c.id, user_id=gm_user.id, role=MemberRole.gm))
    s = Session(
        campaign_id=c.id,
        title="Next Linked",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=1),
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    resp = await bot_client.get("/api/bot/guilds/guild-linked-1/next-session")
    assert resp.status_code == 200
    assert resp.json()["game_system"] == "D&D 5e"


async def test_bot_guild_session_history(
    bot_client: AsyncClient,
    db: AsyncSession,
    gm_user: User,
):
    c = Campaign(
        name="History Campaign", guild_id="guild-hist-456", owner_id=gm_user.id
    )
    db.add(c)
    await db.flush()
    db.add(CampaignMember(campaign_id=c.id, user_id=gm_user.id, role=MemberRole.gm))
    s = Session(
        campaign_id=c.id,
        title="Old Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime.now(timezone.utc) - timedelta(days=7),
        created_by=gm_user.id,
        summary="It was a dark and stormy night.",
        content_approved_at=datetime.now(timezone.utc),
    )
    db.add(s)
    await db.flush()

    resp = await bot_client.get("/api/bot/guilds/guild-hist-456/sessions/history")
    assert resp.status_code == 200
    items = resp.json()
    assert len(items) == 1
    assert items[0]["summary"] == "It was a dark and stormy night."


# ── Campaign resolution on a guild that binds more than one (O9, #736) ─────────


async def _two_campaigns(db: AsyncSession, gm_user: User, guild_id: str):
    a = Campaign(name="The Amberwake Accord", guild_id=guild_id, owner_id=gm_user.id)
    b = Campaign(name="Hollow & Ash", guild_id=guild_id, owner_id=gm_user.id)
    db.add_all([a, b])
    await db.flush()
    db.add(CampaignMember(campaign_id=a.id, user_id=gm_user.id, role=MemberRole.gm))
    db.add(CampaignMember(campaign_id=b.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()
    return a, b


async def test_the_history_is_one_campaigns(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """Never the sessions of two campaigns in one list (#1577)."""
    a, b = await _two_campaigns(db, gm_user, "guild-two-histories")
    now = datetime.now(timezone.utc)
    for campaign, words in ((a, "The accord held."), (b, "The ash fell.")):
        db.add(
            Session(
                campaign_id=campaign.id,
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                confirmed_time=now - timedelta(days=7),
                created_by=gm_user.id,
                summary=words,
                content_approved_at=now,
            )
        )
    await db.flush()
    url = "/api/bot/guilds/guild-two-histories/sessions/history"
    assert (await bot_client.get(url)).status_code == 409
    one = await bot_client.get(url, params={"campaign_id": str(b.id)})
    assert [i["summary"] for i in one.json()] == ["The ash fell."]


async def test_next_session_is_ambiguous_across_two_campaigns(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    a, b = await _two_campaigns(db, gm_user, "guild-two-1")
    for c in (a, b):
        db.add(
            Session(
                campaign_id=c.id,
                title="Next",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.confirmed,
                confirmed_time=datetime.now(timezone.utc) + timedelta(days=1),
                created_by=gm_user.id,
            )
        )
    await db.flush()

    resp = await bot_client.get("/api/bot/guilds/guild-two-1/next-session")
    assert resp.status_code == 409
    assert "Amberwake" in resp.json()["detail"]
    assert "Hollow" in resp.json()["detail"]


async def test_next_session_resolves_by_channel(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    a, b = await _two_campaigns(db, gm_user, "guild-two-2")
    a.notification_channel_id = "chan-a"
    s = Session(
        campaign_id=a.id,
        title="Next",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=1),
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    resp = await bot_client.get(
        "/api/bot/guilds/guild-two-2/next-session", params={"channel_id": "chan-a"}
    )
    assert resp.status_code == 200
    assert resp.json()["campaign_id"] == str(a.id)


async def test_next_session_resolves_by_explicit_campaign_id(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    a, b = await _two_campaigns(db, gm_user, "guild-two-3")
    for c in (a, b):
        db.add(
            Session(
                campaign_id=c.id,
                title="Next",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.confirmed,
                confirmed_time=datetime.now(timezone.utc) + timedelta(days=1),
                created_by=gm_user.id,
            )
        )
    await db.flush()

    resp = await bot_client.get(
        "/api/bot/guilds/guild-two-3/next-session", params={"campaign_id": str(b.id)}
    )
    assert resp.status_code == 200
    assert resp.json()["campaign_id"] == str(b.id)


async def test_next_session_carries_rsvp_counts(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    player_user: User,
):
    from app.models.session_attendance import RsvpStatus, SessionAttendance

    campaign.guild_id = "guild-rsvp-1"
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    s = Session(
        campaign_id=campaign.id,
        title="Next",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=1),
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    db.add(
        SessionAttendance(
            session_id=s.id, user_id=gm_user.id, rsvp_status=RsvpStatus.yes
        )
    )
    db.add(
        SessionAttendance(
            session_id=s.id, user_id=player_user.id, rsvp_status=RsvpStatus.maybe
        )
    )
    await db.flush()

    resp = await bot_client.get("/api/bot/guilds/guild-rsvp-1/next-session")
    assert resp.status_code == 200
    counts = resp.json()["rsvp_counts"]
    assert counts == {"yes": 1, "maybe": 1, "no": 0}


async def test_quests_is_ambiguous_across_two_campaigns(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    await _two_campaigns(db, gm_user, "guild-two-4")

    resp = await bot_client.get("/api/bot/guilds/guild-two-4/quests")
    assert resp.status_code == 409


async def test_session_list_is_ambiguous_across_two_campaigns(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    await _two_campaigns(db, gm_user, "guild-two-5")

    resp = await bot_client.get("/api/bot/guilds/guild-two-5/sessions/list")
    assert resp.status_code == 409


async def test_session_list_reports_the_total_count(
    bot_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    campaign.guild_id = "guild-hist-total"
    for i in range(3):
        db.add(
            Session(
                campaign_id=campaign.id,
                title=f"Old {i}",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                confirmed_time=datetime.now(timezone.utc) - timedelta(days=i + 1),
                created_by=gm_user.id,
            )
        )
    await db.flush()

    resp = await bot_client.get(
        "/api/bot/guilds/guild-hist-total/sessions/list", params={"limit": 2}
    )
    assert resp.status_code == 200
    assert len(resp.json()) == 2
    assert resp.headers["X-Total-Count"] == "3"


# ── /recap by number (O9, #736) ─────────────────────────────────────────────────


async def test_session_by_number(
    bot_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    s = Session(
        campaign_id=campaign.id,
        title="The Drowned Halls",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime.now(timezone.utc) - timedelta(days=1),
        created_by=gm_user.id,
        session_notes="Bring the ledger.",
    )
    db.add(s)
    await db.flush()
    campaign.guild_id = "guild-bynum-1"
    await db.flush()

    resp = await bot_client.get(
        f"/api/bot/guilds/guild-bynum-1/sessions/by-number/{s.number}"
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["session_id"] == str(s.id)
    assert body["number"] == s.number
    assert body["title"] == "The Drowned Halls"


async def test_session_by_number_names_the_campaign_when_not_found(
    bot_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    campaign.guild_id = "guild-bynum-2"
    await db.flush()

    resp = await bot_client.get("/api/bot/guilds/guild-bynum-2/sessions/by-number/41")
    assert resp.status_code == 404
    assert "There's no Session 41 in Test Campaign" in resp.json()["detail"]


async def test_session_by_number_is_ambiguous_across_two_campaigns(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    await _two_campaigns(db, gm_user, "guild-two-6")

    resp = await bot_client.get("/api/bot/guilds/guild-two-6/sessions/by-number/1")
    assert resp.status_code == 409


# ── Session summary ────────────────────────────────────────────────────────────


async def test_bot_session_summary(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    ready_audio_session: Session,
):
    ready_audio_session.content_approved_at = datetime.now(timezone.utc)
    await db.flush()

    resp = await bot_client.get(f"/api/bot/sessions/{ready_audio_session.id}/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert data["summary"] == "AI-generated summary."
    assert data["summary_status"] == "approved"


async def test_bot_session_summary_carries_guild_and_channel(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    ready_audio_session: Session,
):
    """The bot's crash-recovery path has no other way to learn these (#399).

    Raw capture tracks left by a bot that died mid-session are named only for
    the session and the speaker. Recovering one needs the guild (POST /audio
    matches the session against it, and a *nickname* is only resolvable within
    a guild — #344) and the notification channel (process_audio passes it
    straight to session_summarised, and the bot drops an event with an empty
    channel, so the recovered session would say nothing in Discord).
    """
    campaign.guild_id = "700000000000000001"
    campaign.notification_channel_id = "700000000000000002"
    await db.flush()

    resp = await bot_client.get(f"/api/bot/sessions/{ready_audio_session.id}/summary")

    assert resp.status_code == 200
    data = resp.json()
    assert data["guild_id"] == "700000000000000001"
    assert data["notification_channel_id"] == "700000000000000002"


async def test_bot_session_summary_guild_is_null_when_unset(
    bot_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
):
    """A campaign with no Discord link reports null, not an empty string.

    Recovery treats a falsy guild as "leave the audio alone"; a placeholder
    that reads as a real value would send a handoff guaranteed to be rejected.
    """
    resp = await bot_client.get(f"/api/bot/sessions/{ready_audio_session.id}/summary")

    assert resp.status_code == 200
    assert resp.json()["guild_id"] is None
    assert resp.json()["notification_channel_id"] is None


# ── Bot unlink Discord ─────────────────────────────────────────────────────────


async def test_bot_unlink_discord(bot_client: AsyncClient, discord_link: PlatformLink):
    resp = await bot_client.delete(
        f"/api/bot/platform-links/discord/{discord_link.platform_user_id}"
    )
    assert resp.status_code == 200
    assert resp.json()["detail"] == "unlinked"


async def test_bot_unlink_discord_not_found(bot_client: AsyncClient):
    resp = await bot_client.delete("/api/bot/platform-links/discord/ghost-uid")
    assert resp.status_code == 404


async def test_bot_unlink_discord_requires_verified_link(
    bot_client: AsyncClient,
    unverified_discord_link: PlatformLink,
):
    resp = await bot_client.delete(
        f"/api/bot/platform-links/discord/{unverified_discord_link.platform_user_id}"
    )
    assert resp.status_code == 404


# ── Audio upload ───────────────────────────────────────────────────────────────


@patch("app.tasks.recording_tasks.process_audio")
async def test_bot_upload_audio(
    mock_task,
    bot_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    mock_task.delay = lambda *a, **kw: None
    campaign.guild_id = "g1"
    await db.flush()
    # Create a completed session so audio upload makes sense
    s = Session(
        campaign_id=campaign.id,
        title="Recording Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    resp = await bot_client.post(
        f"/api/bot/sessions/{s.id}/audio",
        json={
            "session_dir": f"{settings.audio_temp_dir}/{s.id}",
            "guild_id": "g1",
            "channel_id": "c1",
            "duration_seconds": 3600,
        },
    )
    assert resp.status_code == 202
    assert resp.json()["detail"] == "processing queued"

    # The hand-off is where the session page's elapsed timer starts (#534).
    from datetime import datetime, timedelta, timezone

    await db.refresh(s)
    started = s.audio_processing_started_at
    assert started is not None
    assert datetime.now(timezone.utc) - started < timedelta(minutes=1)


@patch("app.tasks.recording_tasks.process_audio")
async def test_bot_upload_audio_stamps_audio_received_at_once(
    mock_task,
    bot_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """#798: the first accepted hand-off starts a failed run's retention clock
    and a re-upload (force) never moves it."""
    from datetime import datetime, timedelta, timezone

    mock_task.delay = lambda *a, **kw: None
    campaign.guild_id = "g1"
    await db.flush()
    s = Session(
        campaign_id=campaign.id,
        title="Recorded twice",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    assert s.audio_received_at is None
    body = {
        "session_dir": f"{settings.audio_temp_dir}/{s.id}",
        "guild_id": "g1",
        "channel_id": "c1",
        "duration_seconds": 60,
    }

    resp = await bot_client.post(f"/api/bot/sessions/{s.id}/audio", json=body)
    assert resp.status_code == 202
    await db.refresh(s)
    first = s.audio_received_at
    assert first is not None
    assert datetime.now(timezone.utc) - first < timedelta(minutes=1)
    s.audio_processing_status = AudioProcessingStatus.ready
    await db.flush()

    resp = await bot_client.post(
        f"/api/bot/sessions/{s.id}/audio", json={**body, "force": True}
    )
    assert resp.status_code == 202
    await db.refresh(s)
    assert s.audio_received_at == first
    # The re-upload did restart the run's own timer; only the clock is fixed.
    assert s.audio_processing_started_at >= first


@patch("app.tasks.recording_tasks.process_audio")
async def test_new_audio_does_not_inherit_the_old_audios_trip_through_the_trash(
    mock_task,
    bot_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
):
    """Left behind, the warning stamp would have the new recording deleted later
    with nobody told (#1589)."""
    campaign.guild_id = "g1"
    confirmed_session.audio_trashed_at = datetime.now(timezone.utc)
    confirmed_session.audio_deletion_warned_at = datetime.now(timezone.utc)
    await db.flush()

    resp = await bot_client.post(
        f"/api/bot/sessions/{confirmed_session.id}/audio",
        json={
            "session_dir": f"{settings.audio_temp_dir}/{confirmed_session.id}",
            "guild_id": "g1",
            "channel_id": "c1",
            "duration_seconds": 60,
        },
    )

    assert resp.status_code == 202
    assert confirmed_session.audio_trashed_at is None
    assert confirmed_session.audio_deletion_warned_at is None


@patch("app.tasks.recording_tasks.process_audio")
async def test_bot_upload_audio_refuses_to_replace_an_existing_transcript(
    mock_task,
    bot_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """A second submission must not silently destroy the first one's work (#397).

    The natural trigger is not exotic: a GM who stops recording at the break and
    starts again for the second half submits the same session twice. Before this
    guard, the second run overwrote the transcript, the summary, and every
    curated highlight — with no way to get them back.
    """
    from datetime import datetime, timezone

    mock_task.delay = lambda *a, **kw: None
    campaign.guild_id = "g1"
    await db.flush()
    s = Session(
        campaign_id=campaign.id,
        title="Already Transcribed",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        transcript="An existing transcript the GM has been editing.",
        transcript_updated_at=datetime.now(timezone.utc),
    )
    db.add(s)
    await db.flush()

    body = {
        "session_dir": f"{settings.audio_temp_dir}/{s.id}",
        "guild_id": "g1",
        "channel_id": "c1",
        "duration_seconds": 3600,
    }

    resp = await bot_client.post(f"/api/bot/sessions/{s.id}/audio", json=body)
    assert resp.status_code == 409
    assert "already has a transcript" in resp.json()["detail"]

    # The refusal must not have touched the session.
    await db.refresh(s)
    assert s.transcript == "An existing transcript the GM has been editing."

    # An explicit force replaces it deliberately.
    resp = await bot_client.post(
        f"/api/bot/sessions/{s.id}/audio", json={**body, "force": True}
    )
    assert resp.status_code == 202


@patch("app.tasks.recording_tasks.process_audio")
async def test_bot_upload_audio_path_traversal_rejected(
    mock_task,
    bot_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    mock_task.delay = lambda *a, **kw: None
    campaign.guild_id = "g1"
    await db.flush()
    s = Session(
        campaign_id=campaign.id,
        title="S",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    resp = await bot_client.post(
        f"/api/bot/sessions/{s.id}/audio",
        json={
            "session_dir": "/etc/passwd",
            "guild_id": "g1",
            "channel_id": "c1",
        },
    )
    assert resp.status_code == 400


@patch("app.tasks.recording_tasks.process_audio")
async def test_bot_upload_audio_wrong_guild_rejected(
    mock_task,
    bot_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """Audio for a session whose campaign belongs to another guild is a 404,
    and no processing task is queued (cross-guild attach prevention, #100)."""
    mock_task.delay = MagicMock()
    campaign.guild_id = "guild-owner"
    await db.flush()
    s = Session(
        campaign_id=campaign.id,
        title="Recording Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    resp = await bot_client.post(
        f"/api/bot/sessions/{s.id}/audio",
        json={
            "session_dir": f"{settings.audio_temp_dir}/{s.id}",
            "guild_id": "guild-attacker",
            "channel_id": "c1",
            "duration_seconds": 3600,
        },
    )
    assert resp.status_code == 404
    mock_task.delay.assert_not_called()


async def test_bot_guild_gms_returns_verified_linked_gms(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    """The GM lookup returns only GMs with a verified Discord link."""
    campaign.guild_id = "guild-gms"
    db.add(
        PlatformLink(
            user_id=gm_user.id,
            platform=PlatformType.discord,
            platform_user_id="discord-gm-1",
            verified_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()

    resp = await bot_client.get("/api/bot/guilds/guild-gms/gms")
    assert resp.status_code == 200
    body = resp.json()
    assert [u["discord_user_id"] for u in body] == ["discord-gm-1"]


async def test_bot_guild_gms_404_when_no_campaign(bot_client: AsyncClient):
    """A guild with no linked campaign is a 404, so the bot can distinguish
    'cannot establish GM' from 'you are not the GM'."""
    resp = await bot_client.get("/api/bot/guilds/unlinked-guild/gms")
    assert resp.status_code == 404


# ── Transcript feedback ────────────────────────────────────────────────────────


async def test_bot_upsert_transcript_feedback(
    bot_client: AsyncClient,
    campaign_with_player: Campaign,
    ready_audio_session: Session,
    discord_link: PlatformLink,
    db: AsyncSession,
    gm_user: User,
):
    # ready_audio_session belongs to `campaign`, not `campaign_with_player`
    # Create a session on campaign_with_player where discord_link.player_user is a member
    s = Session(
        campaign_id=campaign_with_player.id,
        title="Feedback Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        summary="Some summary.",
        audio_processing_status="ready",
    )
    db.add(s)
    await db.flush()

    resp = await bot_client.put(
        f"/api/bot/sessions/{s.id}/transcript-feedback",
        json={"discord_user_id": discord_link.platform_user_id, "rating": "accurate"},
    )
    assert resp.status_code == 200
    assert resp.json()["detail"] == "feedback recorded"


async def test_bot_transcript_feedback_invalid_rating(
    bot_client: AsyncClient,
    ready_audio_session: Session,
    discord_link: PlatformLink,
):
    resp = await bot_client.put(
        f"/api/bot/sessions/{ready_audio_session.id}/transcript-feedback",
        json={"discord_user_id": discord_link.platform_user_id, "rating": "meh"},
    )
    assert resp.status_code == 400


async def test_bot_delete_transcript_feedback(
    bot_client: AsyncClient,
    campaign_with_player: Campaign,
    discord_link: PlatformLink,
    db: AsyncSession,
    gm_user: User,
):
    from app.models.transcript_feedback import TranscriptFeedback, TranscriptRating

    s = Session(
        campaign_id=campaign_with_player.id,
        title="Del Feedback",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    db.add(
        TranscriptFeedback(
            session_id=s.id,
            user_id=discord_link.user_id,
            rating=TranscriptRating.accurate,
        )
    )
    await db.flush()

    resp = await bot_client.delete(
        f"/api/bot/sessions/{s.id}/transcript-feedback/{discord_link.platform_user_id}"
    )
    assert resp.status_code == 200


async def test_bot_delete_transcript_feedback_unlinked_noop(
    bot_client: AsyncClient,
    ready_audio_session: Session,
):
    resp = await bot_client.delete(
        f"/api/bot/sessions/{ready_audio_session.id}/transcript-feedback/ghost-uid"
    )
    assert resp.status_code == 200
    assert "not linked" in resp.json()["detail"]


async def test_bot_upsert_transcript_feedback_requires_verified_link(
    bot_client: AsyncClient,
    ready_audio_session: Session,
    unverified_discord_link: PlatformLink,
):
    resp = await bot_client.put(
        f"/api/bot/sessions/{ready_audio_session.id}/transcript-feedback",
        json={
            "discord_user_id": unverified_discord_link.platform_user_id,
            "rating": "accurate",
        },
    )
    assert resp.status_code == 404


# ── Bot note creation ──────────────────────────────────────────────────────────


async def test_bot_create_note(
    bot_client: AsyncClient,
    campaign_with_player: Campaign,
    discord_link: PlatformLink,
    db: AsyncSession,
    gm_user: User,
):
    s = Session(
        campaign_id=campaign_with_player.id,
        title="Note Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    resp = await bot_client.post(
        f"/api/bot/sessions/{s.id}/notes",
        json={
            "discord_user_id": discord_link.platform_user_id,
            "note": "Fought a dragon.",
        },
    )
    assert resp.status_code == 201
    assert resp.json()["detail"] == "Note saved"


async def test_bot_create_note_appends_to_existing(
    bot_client: AsyncClient,
    campaign_with_player: Campaign,
    discord_link: PlatformLink,
    db: AsyncSession,
    gm_user: User,
):
    s = Session(
        campaign_id=campaign_with_player.id,
        title="Append Note Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    await bot_client.post(
        f"/api/bot/sessions/{s.id}/notes",
        json={"discord_user_id": discord_link.platform_user_id, "note": "Line one."},
    )
    resp = await bot_client.post(
        f"/api/bot/sessions/{s.id}/notes",
        json={"discord_user_id": discord_link.platform_user_id, "note": "Line two."},
    )
    assert resp.status_code == 201

    from sqlalchemy import select
    from app.models.session_note import SessionNote

    note = await db.scalar(
        select(SessionNote).where(
            SessionNote.session_id == s.id,
            SessionNote.user_id == discord_link.user_id,
        )
    )
    assert "Line one." in note.content
    assert "Line two." in note.content


async def test_bot_create_note_requires_verified_link(
    bot_client: AsyncClient,
    ready_audio_session: Session,
    unverified_discord_link: PlatformLink,
):
    resp = await bot_client.post(
        f"/api/bot/sessions/{ready_audio_session.id}/notes",
        json={
            "discord_user_id": unverified_discord_link.platform_user_id,
            "note": "Hidden lore.",
        },
    )
    assert resp.status_code == 404


# ── Bot settings ───────────────────────────────────────────────────────────────


async def test_bot_get_settings_no_config(bot_client: AsyncClient):
    resp = await bot_client.get("/api/bot/settings")
    assert resp.status_code == 200
    data = resp.json()
    assert data["whisper_endpoint_url"] is None
    assert data["llm_endpoint_url"] is None


async def test_bot_get_settings_omits_raw_api_keys(
    bot_client: AsyncClient,
    db: AsyncSession,
):
    db.add(
        AppSetting(
            key="whisper_config",
            value={"endpoint_url": "http://whisper:9000", "api_key": "secret-whisper"},
        )
    )
    db.add(
        AppSetting(
            key="llm_config",
            value={
                "endpoint_url": "http://ollama:11434",
                "api_key": "secret-llm",
                "model": "llama3",
            },
        )
    )
    await db.flush()

    resp = await bot_client.get("/api/bot/settings")
    assert resp.status_code == 200
    data = resp.json()
    assert data["whisper_endpoint_url"] == "http://whisper:9000"
    assert data["llm_endpoint_url"] == "http://ollama:11434"
    assert data["llm_model"] == "llama3"
    assert "whisper_api_key" not in data
    assert "llm_api_key" not in data


# ── Reveal DM messages (lane 8, #896) ───────────────────────────────────────


async def test_bot_records_a_reveal_dm_message(
    bot_client: AsyncClient, db: AsyncSession
):
    from app.models.shelf_reveal import ShelfReveal, ShelfRevealMessage

    reveal = ShelfReveal(
        session_id=None,
        title="A torn letter",
        player_text="",
        targets=[],
        audience_kind="mine",
    )
    db.add(reveal)
    await db.flush()
    reveal_id = reveal.id
    await db.commit()

    resp = await bot_client.post(
        f"/api/bot/reveals/{reveal_id}/dm-message",
        json={"channel_id": "111", "message_id": "222"},
    )
    assert resp.status_code == 200, resp.text

    rows = (
        (
            await db.execute(
                select(ShelfRevealMessage).where(
                    ShelfRevealMessage.reveal_id == reveal_id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].channel_id == "111"
    assert rows[0].message_id == "222"

    # A redelivered handout_shown reports the same DM again: still one row.
    again = await bot_client.post(
        f"/api/bot/reveals/{reveal_id}/dm-message",
        json={"channel_id": "111", "message_id": "222"},
    )
    assert again.status_code == 200, again.text
    count = (
        await db.execute(
            select(func.count())
            .select_from(ShelfRevealMessage)
            .where(ShelfRevealMessage.reveal_id == reveal_id)
        )
    ).scalar_one()
    assert count == 1


async def test_bot_reveal_dm_message_unknown_reveal_is_404(bot_client: AsyncClient):
    resp = await bot_client.post(
        f"/api/bot/reveals/{uuid.uuid4()}/dm-message",
        json={"channel_id": "111", "message_id": "222"},
    )
    assert resp.status_code == 404


# ── The recording's t0 on the wall clock (#1382) ──────────────────────────────


async def _handoff_session(db, campaign, gm_user):
    campaign.guild_id = "g1"
    s = Session(
        campaign_id=campaign.id,
        title="Recording Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.in_progress,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    return s


@patch("app.tasks.recording_tasks.process_audio")
async def test_audio_handoff_stores_t0_utc(
    mock_task, bot_client: AsyncClient, campaign: Campaign, db, gm_user: User
):
    mock_task.delay = lambda *a, **kw: None
    s = await _handoff_session(db, campaign, gm_user)
    t0 = datetime.now(timezone.utc).timestamp() - 3600.25
    resp = await bot_client.post(
        f"/api/bot/sessions/{s.id}/audio",
        json={
            "session_dir": f"{settings.audio_temp_dir}/{s.id}",
            "guild_id": "g1",
            "channel_id": "c1",
            "duration_seconds": 3600,
            "t0_utc": t0,
        },
    )
    assert resp.status_code == 202
    await db.refresh(s)
    assert s.recording_t0.timestamp() == pytest.approx(t0, abs=0.001)


@patch("app.tasks.recording_tasks.process_audio")
async def test_audio_handoff_without_t0_utc_leaves_it_null(
    mock_task, bot_client: AsyncClient, campaign: Campaign, db, gm_user: User
):
    mock_task.delay = lambda *a, **kw: None
    s = await _handoff_session(db, campaign, gm_user)
    resp = await bot_client.post(
        f"/api/bot/sessions/{s.id}/audio",
        json={
            "session_dir": f"{settings.audio_temp_dir}/{s.id}",
            "guild_id": "g1",
            "channel_id": "c1",
        },
    )
    assert resp.status_code == 202
    await db.refresh(s)
    assert s.recording_t0 is None


@pytest.mark.parametrize("bad", [0, 5, 1e18, -1.0])
@patch("app.tasks.recording_tasks.process_audio")
async def test_audio_handoff_ignores_an_unbelievable_t0_utc(
    mock_task, bad, bot_client: AsyncClient, campaign: Campaign, db, gm_user: User
):
    mock_task.delay = lambda *a, **kw: None
    s = await _handoff_session(db, campaign, gm_user)
    resp = await bot_client.post(
        f"/api/bot/sessions/{s.id}/audio",
        json={
            "session_dir": f"{settings.audio_temp_dir}/{s.id}",
            "guild_id": "g1",
            "channel_id": "c1",
            "t0_utc": bad,
        },
    )
    assert resp.status_code == 202
    await db.refresh(s)
    assert s.recording_t0 is None


# ── Undo pressed while the bot was still posting (#1618) ──────────────────────

_PUBLISH_BOT_EVENT = "app.services.bot_pubsub.publish_bot_event_async"


async def _session_reveal(db, session, *, taken_back: bool):
    from app.models.shelf_reveal import ShelfReveal

    reveal = ShelfReveal(
        session_id=session.id,
        title="A torn letter",
        player_text="",
        targets=[],
        audience_kind="table",
        revoked_at=datetime.now(timezone.utc) if taken_back else None,
    )
    db.add(reveal)
    await db.flush()
    return reveal


@pytest.mark.parametrize("route", ["message", "dm-message"])
async def test_a_post_reported_after_undo_is_deleted(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
    route: str,
):
    campaign.guild_id = "g1"
    reveal = await _session_reveal(db, confirmed_session, taken_back=True)

    with patch(_PUBLISH_BOT_EVENT, new=AsyncMock()) as publish:
        resp = await bot_client.post(
            f"/api/bot/reveals/{reveal.id}/{route}",
            json={"channel_id": "111", "message_id": "222"},
        )

    assert resp.status_code == 200, resp.text
    publish.assert_awaited_once()
    event = publish.await_args.args[0]
    assert event["event_type"] == "reveal_taken_back"
    assert event["campaign_id"] == str(campaign.id)
    assert event["guild_id"] == "g1"
    assert event["extra"]["messages"] == [{"channel_id": "111", "message_id": "222"}]
    # Only a channel post has the single-post shape an older bot reads.
    assert event["channel_id"] == ("111" if route == "message" else "")


@pytest.mark.parametrize("route", ["message", "dm-message"])
async def test_a_post_of_a_standing_reveal_is_left_alone(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
    route: str,
):
    campaign.guild_id = "g1"
    reveal = await _session_reveal(db, confirmed_session, taken_back=False)

    with patch(_PUBLISH_BOT_EVENT, new=AsyncMock()) as publish:
        resp = await bot_client.post(
            f"/api/bot/reveals/{reveal.id}/{route}",
            json={"channel_id": "111", "message_id": "222"},
        )

    assert resp.status_code == 200, resp.text
    publish.assert_not_awaited()


# ── Who the bot may write for (#1616) ─────────────────────────────────────────


@pytest.mark.parametrize("what", ["vote", "attendance", "note", "feedback"])
async def test_the_bot_writes_nothing_for_someone_outside_the_campaign(
    bot_client: AsyncClient,
    db: AsyncSession,
    vote_session: Session,
    confirmed_session: Session,
    discord_link: PlatformLink,
    what: str,
):
    """``discord_link`` is a linked account with no membership here."""
    uid = discord_link.platform_user_id
    if what == "vote":
        slot = await db.scalar(
            select(TimeSlot).where(TimeSlot.session_id == vote_session.id)
        )
        resp = await bot_client.put(
            f"/api/bot/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
            json={"discord_user_id": uid, "availability": "yes"},
        )
    elif what == "attendance":
        resp = await bot_client.put(
            f"/api/bot/sessions/{confirmed_session.id}/attendance/{uid}",
            json={"rsvp": "yes"},
        )
    elif what == "note":
        resp = await bot_client.post(
            f"/api/bot/sessions/{confirmed_session.id}/notes",
            json={"discord_user_id": uid, "note": "We met the baron."},
        )
    else:
        resp = await bot_client.put(
            f"/api/bot/sessions/{confirmed_session.id}/transcript-feedback",
            json={"discord_user_id": uid, "rating": "accurate"},
        )

    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"] == "You aren't a member of that campaign."


@pytest.mark.parametrize(
    ("status", "said"),
    [
        (SessionStatus.cancelled, "The GM canceled this session"),
        (SessionStatus.proposed, "no confirmed time yet"),
        (SessionStatus.completed, "RSVPs on this session are closed."),
    ],
)
async def test_a_reaction_is_no_rsvp_once_rsvps_are_closed(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    vote_session: Session,
    discord_link: PlatformLink,
    status: SessionStatus,
    said: str,
):
    vote_session.status = status
    await db.flush()
    url = f"/api/bot/sessions/{vote_session.id}/attendance/{discord_link.platform_user_id}"

    resp = await bot_client.put(url, json={"rsvp": "yes"})
    assert resp.status_code == 409, resp.text
    assert said in resp.json()["detail"]

    # Taking the reaction off again is quiet.
    resp = await bot_client.delete(url, params={"answer": "yes"})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"withdrawn": False}


@patch("app.tasks.recording_tasks.process_audio")
async def test_a_presence_file_that_cannot_be_written_is_logged(
    mock_task,
    bot_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    caplog,
):
    mock_task.delay = lambda *a, **kw: None
    campaign.guild_id = "g1"
    s = Session(
        campaign_id=campaign.id,
        title="Presence",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    session_dir = Path(settings.audio_temp_dir) / str(s.id)
    (session_dir / "presence.json").mkdir(parents=True)

    resp = await bot_client.post(
        f"/api/bot/sessions/{s.id}/audio",
        json={
            "session_dir": str(session_dir),
            "guild_id": "g1",
            "channel_id": "c1",
            "duration_seconds": 60,
        },
    )
    assert resp.status_code == 202
    assert "Could not write presence.json" in caplog.text
