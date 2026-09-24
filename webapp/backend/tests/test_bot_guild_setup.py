"""Bot-facing endpoints that let the bot diagnose a half-configured server (#373).

The bot could not tell "no campaign is linked to this Discord server" apart
from "nothing is scheduled": every guild endpoint answers both with the same
empty list or 404. `/next`, `/quests` and `/history` therefore reported an
unconfigured server as an idle one, and the GM was given nothing to fix.

Also covers `/ask`'s explicit "there is nothing recorded yet" signal, whose
absence made the bot's own branch for that case dead code.
"""

from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User


# ── GET /api/bot/guilds/{guild_id}/campaigns ──────────────────────────────────


async def test_guild_campaigns_lists_the_bound_campaign(
    bot_client: AsyncClient,
    db: AsyncSession,
    gm_user: User,
):
    c = Campaign(name="Bound Campaign", guild_id="guild-bound-1", owner_id=gm_user.id)
    db.add(c)
    await db.flush()
    db.add(CampaignMember(campaign_id=c.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()

    resp = await bot_client.get("/api/bot/guilds/guild-bound-1/campaigns")

    assert resp.status_code == 200
    body = resp.json()
    assert [item["name"] for item in body] == ["Bound Campaign"]
    assert body[0]["campaign_id"] == str(c.id)


async def test_guild_campaigns_is_empty_not_404_for_an_unlinked_guild(
    bot_client: AsyncClient,
):
    """An empty list, because "nobody has linked a campaign here" is an
    ordinary state of a server the bot was just invited to — the bot turns it
    into an instruction, not an error."""
    resp = await bot_client.get("/api/bot/guilds/guild-nobody-linked/campaigns")

    assert resp.status_code == 200
    assert resp.json() == []


async def test_guild_campaigns_resolves_the_game_system(
    bot_client: AsyncClient,
    db: AsyncSession,
    game_systems: dict,
    gm_user: User,
):
    c = Campaign(
        name="Linked System Campaign",
        owner_id=gm_user.id,
        guild_id="guild-bound-system",
        game_system="freeform",
        game_system_id=game_systems["dnd5e"].id,
    )
    db.add(c)
    await db.flush()

    resp = await bot_client.get("/api/bot/guilds/guild-bound-system/campaigns")

    assert resp.status_code == 200
    assert resp.json()[0]["game_system"] == "D&D 5e"


async def test_guild_campaigns_excludes_a_deleted_campaign(
    bot_client: AsyncClient,
    db: AsyncSession,
    gm_user: User,
):
    """It has to agree with /gms, which excludes them (#405): a deleted campaign
    must not authorise a recording the diagnostics say cannot exist."""
    c = Campaign(
        name="Deleted Campaign",
        owner_id=gm_user.id,
        guild_id="guild-deleted-1",
        deleted_at=datetime.now(timezone.utc),
    )
    db.add(c)
    await db.flush()

    resp = await bot_client.get("/api/bot/guilds/guild-deleted-1/campaigns")

    assert resp.status_code == 200
    assert resp.json() == []


# ── POST /api/bot/guilds/{guild_id}/sessions/ask ──────────────────────────────


async def test_ask_reports_no_transcripts_explicitly(bot_client: AsyncClient):
    """The prose answer stays for older bots; the reason field is what a current
    bot branches on, because "no summaries yet" is advice, not an answer."""
    resp = await bot_client.post(
        "/api/bot/guilds/guild-with-nothing/sessions/ask",
        json={"question": "What happened?"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["reason"] == "no_transcripts"
    assert body["sessions_searched"] == 0
    assert body["answer"]  # still prose, so a pre-#373 bot shows something


async def test_ask_carries_no_reason_when_there_is_something_to_search(
    bot_client: AsyncClient,
    db: AsyncSession,
    gm_user: User,
):
    c = Campaign(
        name="Recorded Campaign", guild_id="guild-has-summaries", owner_id=gm_user.id
    )
    db.add(c)
    await db.flush()
    db.add(
        Session(
            campaign_id=c.id,
            title="Session One",
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.completed,
            confirmed_time=datetime.now(timezone.utc) - timedelta(days=1),
            created_by=gm_user.id,
            summary="The party crossed the river.",
            # /ask answers from approved summaries only (D96).
            content_approved_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()

    resp = await bot_client.post(
        "/api/bot/guilds/guild-has-summaries/sessions/ask",
        json={"question": "What happened?"},
    )

    # No LLM is configured in the test environment, so this stops at the 503
    # that the bot now shows verbatim — the point being that it did NOT take
    # the no_transcripts shortcut.
    assert resp.status_code == 503
    assert "Admin" in resp.json()["detail"]
