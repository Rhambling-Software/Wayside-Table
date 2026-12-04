"""GET /api/bot/guilds/{guild_id}/sessions/recordable (#393).

`/record start` took a session UUID that no other bot command could supply:
`/next` returns one session and omits its id, `/history` lists only completed
ones, and what was left was copying a UUID out of a browser's address bar. This
is what the slash command's autocomplete reads.
"""

from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User

GUILD = "guild-recordable"


async def _session(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    *,
    title: str,
    status: SessionStatus,
    offset_hours: float,
) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=status,
        confirmed_time=datetime.now(timezone.utc) + timedelta(hours=offset_hours),
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    return s


async def _campaign(db: AsyncSession, owner: User, guild_id: str = GUILD) -> Campaign:
    c = Campaign(name="Recordable Campaign", guild_id=guild_id, owner_id=owner.id)
    db.add(c)
    await db.flush()
    return c


async def test_it_offers_an_upcoming_confirmed_session(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    c = await _campaign(db, gm_user)
    s = await _session(
        db, c, gm_user, title="Tonight", status=SessionStatus.confirmed, offset_hours=3
    )

    resp = await bot_client.get(f"/api/bot/guilds/{GUILD}/sessions/recordable")

    assert resp.status_code == 200
    body = resp.json()
    assert [item["session_id"] for item in body] == [str(s.id)]
    assert body[0]["title"] == "Tonight"
    assert body[0]["status"] == "confirmed"


async def test_it_offers_a_session_already_in_progress(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """The one being played is the one most likely to be recorded."""
    c = await _campaign(db, gm_user)
    s = await _session(
        db,
        c,
        gm_user,
        title="Playing now",
        status=SessionStatus.in_progress,
        offset_hours=-30,  # started well before the backward window
    )

    resp = await bot_client.get(f"/api/bot/guilds/{GUILD}/sessions/recordable")

    assert [item["session_id"] for item in resp.json()] == [str(s.id)]


async def test_it_still_offers_a_session_that_started_an_hour_ago(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """A GM reaches for /record start *after* the start time, not before it."""
    c = await _campaign(db, gm_user)
    s = await _session(
        db,
        c,
        gm_user,
        title="Started already",
        status=SessionStatus.confirmed,
        offset_hours=-1,
    )

    resp = await bot_client.get(f"/api/bot/guilds/{GUILD}/sessions/recordable")

    assert [item["session_id"] for item in resp.json()] == [str(s.id)]


async def test_it_excludes_finished_and_unscheduled_sessions(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    c = await _campaign(db, gm_user)
    await _session(
        db, c, gm_user, title="Done", status=SessionStatus.completed, offset_hours=-48
    )
    await _session(
        db, c, gm_user, title="Maybe", status=SessionStatus.proposed, offset_hours=48
    )
    await _session(
        db, c, gm_user, title="Off", status=SessionStatus.cancelled, offset_hours=48
    )
    await _session(
        db, c, gm_user, title="Old", status=SessionStatus.confirmed, offset_hours=-72
    )

    resp = await bot_client.get(f"/api/bot/guilds/{GUILD}/sessions/recordable")

    assert resp.json() == []


async def test_it_ignores_another_guilds_sessions(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    other = await _campaign(db, gm_user, guild_id="guild-somebody-else")
    await _session(
        db,
        other,
        gm_user,
        title="Theirs",
        status=SessionStatus.confirmed,
        offset_hours=2,
    )

    resp = await bot_client.get(f"/api/bot/guilds/{GUILD}/sessions/recordable")

    assert resp.json() == []


async def test_the_limit_is_capped_at_discords_autocomplete_maximum(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    c = await _campaign(db, gm_user)
    for i in range(30):
        await _session(
            db,
            c,
            gm_user,
            title=f"Session {i}",
            status=SessionStatus.confirmed,
            offset_hours=i + 1,
        )

    resp = await bot_client.get(
        f"/api/bot/guilds/{GUILD}/sessions/recordable", params={"limit": 100}
    )

    assert len(resp.json()) == 25


# ── The chime switch (#1502) ─────────────────────────────────────────────────


async def test_the_timeslots_response_carries_the_chime_switch(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    c = await _campaign(db, gm_user)
    s = await _session(
        db, c, gm_user, title="Tonight", status=SessionStatus.confirmed, offset_hours=3
    )
    assert c.recording_chime is True

    resp = await bot_client.get(f"/api/bot/sessions/{s.id}/timeslots")
    assert resp.status_code == 200
    assert resp.json()["recording_chime"] is True

    c.recording_chime = False
    await db.flush()
    resp = await bot_client.get(f"/api/bot/sessions/{s.id}/timeslots")
    assert resp.json()["recording_chime"] is False
