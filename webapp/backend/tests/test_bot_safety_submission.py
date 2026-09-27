"""`/concern` (O13, D160, IS-211, #736): the bot's route into the same
anonymous queue as the web's Table rules & safety flag.

Anonymity is proven the same way ``test_safety_anonymity.py`` proves it for
the web route: no column of the row could name the sender, and the access log
never carries the Discord id. What is specific to this route is *resolving*
which campaign a Discord message means, and checking the sender actually
belongs to it — a verified platform link is not membership.
"""

from datetime import datetime, timezone

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.logging_config import UNLOGGED_PATHS
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.platform_link import PlatformLink, PlatformType
from app.models.safety import SafetySubmission
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User

URL = "/api/bot/safety/submissions"


async def _link(db: AsyncSession, user: User, discord_id: str = "discord-concern-1"):
    db.add(
        PlatformLink(
            user_id=user.id,
            platform=PlatformType.discord,
            platform_user_id=discord_id,
            verified_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()
    return discord_id


# ── The unverified/unlinked door ────────────────────────────────────────────────


async def test_concern_requires_a_verified_link(bot_client: AsyncClient):
    resp = await bot_client.post(
        URL, json={"discord_user_id": "nobody", "text": "Something happened"}
    )
    assert resp.status_code == 404
    assert "/link" in resp.json()["detail"]


async def test_concern_rejects_empty_text(
    bot_client: AsyncClient, db: AsyncSession, player_user: User, campaign: Campaign
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    discord_id = await _link(db, player_user)

    resp = await bot_client.post(
        URL, json={"discord_user_id": discord_id, "text": "   "}
    )
    assert resp.status_code == 422


# ── In a server ──────────────────────────────────────────────────────────────────


async def test_concern_in_a_server_resolves_the_one_campaign(
    bot_client: AsyncClient, db: AsyncSession, player_user: User, campaign: Campaign
):
    campaign.guild_id = "guild-concern-1"
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    discord_id = await _link(db, player_user)
    await db.flush()

    resp = await bot_client.post(
        URL,
        json={
            "discord_user_id": discord_id,
            "text": "I'm not sure about tonight's scene.",
            "guild_id": "guild-concern-1",
        },
    )

    assert resp.status_code == 201
    assert resp.json() == {"sent": True}
    row = await db.scalar(
        select(SafetySubmission).where(SafetySubmission.campaign_id == campaign.id)
    )
    assert row is not None
    assert row.kind == "concern"


async def test_concern_in_an_ambiguous_server_asks_which_campaign(
    bot_client: AsyncClient, db: AsyncSession, player_user: User, gm_user: User
):
    a = Campaign(
        name="The Amberwake Accord", guild_id="guild-concern-2", owner_id=gm_user.id
    )
    b = Campaign(name="Hollow & Ash", guild_id="guild-concern-2", owner_id=gm_user.id)
    db.add_all([a, b])
    await db.flush()
    db.add(
        CampaignMember(campaign_id=a.id, user_id=player_user.id, role=MemberRole.player)
    )
    db.add(
        CampaignMember(campaign_id=b.id, user_id=player_user.id, role=MemberRole.player)
    )
    discord_id = await _link(db, player_user)
    await db.flush()

    resp = await bot_client.post(
        URL,
        json={
            "discord_user_id": discord_id,
            "text": "Something happened",
            "guild_id": "guild-concern-2",
        },
    )

    assert resp.status_code == 409


async def test_concern_from_someone_not_in_the_campaign_is_refused(
    bot_client: AsyncClient, db: AsyncSession, player_user: User, campaign: Campaign
):
    """A verified Discord link is not membership: linking an account does not
    let someone flag a concern into a campaign they are not part of."""
    campaign.guild_id = "guild-concern-3"
    discord_id = await _link(db, player_user)
    await db.flush()

    resp = await bot_client.post(
        URL,
        json={
            "discord_user_id": discord_id,
            "text": "Something happened",
            "guild_id": "guild-concern-3",
        },
    )

    assert resp.status_code == 403


# ── In a DM ──────────────────────────────────────────────────────────────────────


async def test_concern_in_a_dm_resolves_the_players_one_campaign(
    bot_client: AsyncClient, db: AsyncSession, player_user: User, campaign: Campaign
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    discord_id = await _link(db, player_user)
    await db.flush()

    resp = await bot_client.post(
        URL, json={"discord_user_id": discord_id, "text": "Something happened"}
    )

    assert resp.status_code == 201


async def test_concern_in_a_dm_with_no_campaigns_is_refused(
    bot_client: AsyncClient, db: AsyncSession, player_user: User
):
    discord_id = await _link(db, player_user)

    resp = await bot_client.post(
        URL, json={"discord_user_id": discord_id, "text": "Something happened"}
    )

    assert resp.status_code == 404


async def test_concern_in_a_dm_with_two_campaigns_asks_which_one(
    bot_client: AsyncClient, db: AsyncSession, player_user: User, gm_user: User
):
    a = Campaign(name="The Amberwake Accord", owner_id=gm_user.id)
    b = Campaign(name="Hollow & Ash", owner_id=gm_user.id)
    db.add_all([a, b])
    await db.flush()
    db.add(
        CampaignMember(campaign_id=a.id, user_id=player_user.id, role=MemberRole.player)
    )
    db.add(
        CampaignMember(campaign_id=b.id, user_id=player_user.id, role=MemberRole.player)
    )
    discord_id = await _link(db, player_user)
    await db.flush()

    resp = await bot_client.post(
        URL, json={"discord_user_id": discord_id, "text": "Something happened"}
    )

    assert resp.status_code == 409


async def test_concern_in_a_dm_with_an_explicit_campaign_id(
    bot_client: AsyncClient, db: AsyncSession, player_user: User, gm_user: User
):
    a = Campaign(name="The Amberwake Accord", owner_id=gm_user.id)
    b = Campaign(name="Hollow & Ash", owner_id=gm_user.id)
    db.add_all([a, b])
    await db.flush()
    db.add(
        CampaignMember(campaign_id=a.id, user_id=player_user.id, role=MemberRole.player)
    )
    db.add(
        CampaignMember(campaign_id=b.id, user_id=player_user.id, role=MemberRole.player)
    )
    discord_id = await _link(db, player_user)
    await db.flush()

    resp = await bot_client.post(
        URL,
        json={
            "discord_user_id": discord_id,
            "text": "Something happened",
            "campaign_id": str(b.id),
        },
    )

    assert resp.status_code == 201
    row = await db.scalar(
        select(SafetySubmission).where(SafetySubmission.campaign_id == b.id)
    )
    assert row is not None


# ── A concern about a session ────────────────────────────────────────────────────


async def test_concern_about_a_session_by_number(
    bot_client: AsyncClient,
    db: AsyncSession,
    player_user: User,
    campaign: Campaign,
    gm_user: User,
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    s = Session(
        campaign_id=campaign.id,
        title="Session One",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime.now(timezone.utc),
        created_by=gm_user.id,
    )
    db.add(s)
    discord_id = await _link(db, player_user)
    await db.flush()

    resp = await bot_client.post(
        URL,
        json={
            "discord_user_id": discord_id,
            "text": "About that scene",
            "campaign_id": str(campaign.id),
            "session_number": s.number,
        },
    )

    assert resp.status_code == 201
    row = await db.scalar(
        select(SafetySubmission).where(SafetySubmission.campaign_id == campaign.id)
    )
    assert row.session_id == s.id


async def test_concern_about_a_nonexistent_session_number(
    bot_client: AsyncClient, db: AsyncSession, player_user: User, campaign: Campaign
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    discord_id = await _link(db, player_user)
    await db.flush()

    resp = await bot_client.post(
        URL,
        json={
            "discord_user_id": discord_id,
            "text": "About that scene",
            "campaign_id": str(campaign.id),
            "session_number": 999,
        },
    )

    assert resp.status_code == 404


# ── Anonymity (mirrors test_safety_anonymity.py) ────────────────────────────────


async def test_the_row_carries_no_sender(
    bot_client: AsyncClient, db: AsyncSession, player_user: User, campaign: Campaign
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    discord_id = await _link(db, player_user)
    await db.flush()

    await bot_client.post(
        URL, json={"discord_user_id": discord_id, "text": "Something happened"}
    )

    row = await db.scalar(
        select(SafetySubmission).where(SafetySubmission.campaign_id == campaign.id)
    )
    assert set(SafetySubmission.__table__.columns.keys()) == {
        "id",
        "campaign_id",
        "kind",
        "text",
        "session_id",
        "submitted_on",
    }
    assert row is not None


def test_the_route_is_kept_out_of_the_access_log():
    """The path itself carries no id — the Discord id travels in the body —
    but it gets the same UNLOGGED_PATHS treatment as the web route (#736)."""
    assert UNLOGGED_PATHS.match("/api/bot/safety/submissions")
    assert UNLOGGED_PATHS.match("/api/bot/safety/submissions/")
    assert not UNLOGGED_PATHS.match("/api/bot/safety/submissions/extra")
