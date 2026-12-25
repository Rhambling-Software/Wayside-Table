"""Tests for vote submission, update, removal, and list endpoints."""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.app_setting import AppSetting
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.models.vote import Availability, Vote
from app.services import vote_service


# ── Helpers ────────────────────────────────────────────────────────────────────


async def _first_slot(db: AsyncSession, session_id) -> TimeSlot:
    return await db.scalar(select(TimeSlot).where(TimeSlot.session_id == session_id))


# ── Submit / update vote ───────────────────────────────────────────────────────


@patch("app.tasks.announcement_tasks.send_vote_notification")
async def test_submit_vote(
    mock_task,
    gm_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
):
    mock_task.delay = lambda *a, **kw: None
    slot = await _first_slot(db, vote_session.id)

    resp = await gm_client.put(
        f"/api/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"availability": "yes"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["availability"] == "yes"
    assert str(data["time_slot_id"]) == str(slot.id)


@patch("app.tasks.announcement_tasks.send_vote_notification")
async def test_update_existing_vote(
    mock_task,
    gm_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
):
    mock_task.delay = lambda *a, **kw: None
    slot = await _first_slot(db, vote_session.id)

    await gm_client.put(
        f"/api/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"availability": "yes"},
    )
    resp = await gm_client.put(
        f"/api/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"availability": "no"},
    )
    assert resp.status_code == 200
    assert resp.json()["availability"] == "no"

    # Verify there's still only one vote record
    count_result = await db.execute(select(Vote).where(Vote.time_slot_id == slot.id))
    assert len(count_result.scalars().all()) == 1


async def test_vote_on_non_vote_mode_session_rejected(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
):
    # confirmed_session is direct mode — has no slots, but let's add one
    slot = TimeSlot(
        session_id=confirmed_session.id,
        proposed_time=datetime.now(timezone.utc) + timedelta(days=1),
    )
    db.add(slot)
    await db.flush()

    resp = await gm_client.put(
        f"/api/sessions/{confirmed_session.id}/timeslots/{slot.id}/vote",
        json={"availability": "yes"},
    )
    assert resp.status_code == 400


async def test_vote_on_non_proposed_session_rejected(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
):
    # Switch to vote mode but still confirmed
    confirmed_session.scheduling_mode = SchedulingMode.vote
    await db.flush()

    slot = TimeSlot(
        session_id=confirmed_session.id,
        proposed_time=datetime.now(timezone.utc) + timedelta(days=1),
    )
    db.add(slot)
    await db.flush()

    resp = await gm_client.put(
        f"/api/sessions/{confirmed_session.id}/timeslots/{slot.id}/vote",
        json={"availability": "yes"},
    )
    assert resp.status_code == 400


async def test_vote_on_wrong_slot_rejected(
    gm_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
):
    import uuid

    resp = await gm_client.put(
        f"/api/sessions/{vote_session.id}/timeslots/{uuid.uuid4()}/vote",
        json={"availability": "yes"},
    )
    assert resp.status_code == 404


async def test_vote_non_member_forbidden(
    player_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
):
    # player_user is NOT a member of campaign (only gm_user is)
    slot = await _first_slot(db, vote_session.id)
    resp = await player_client.put(
        f"/api/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"availability": "yes"},
    )
    assert resp.status_code == 403


# ── Remove vote ────────────────────────────────────────────────────────────────


@patch("app.tasks.announcement_tasks.send_vote_notification")
async def test_remove_vote(
    mock_task,
    gm_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    mock_task.delay = lambda *a, **kw: None
    slot = await _first_slot(db, vote_session.id)

    # Submit then delete
    await gm_client.put(
        f"/api/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"availability": "maybe"},
    )
    resp = await gm_client.delete(
        f"/api/sessions/{vote_session.id}/timeslots/{slot.id}/vote"
    )
    assert resp.status_code == 204

    # Verify vote is gone
    vote = await db.scalar(
        select(Vote).where(
            Vote.time_slot_id == slot.id,
            Vote.user_id == gm_user.id,
        )
    )
    assert vote is None


# ── List votes ─────────────────────────────────────────────────────────────────


@patch("app.tasks.announcement_tasks.send_vote_notification")
async def test_list_votes(
    mock_task,
    gm_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
):
    mock_task.delay = lambda *a, **kw: None
    slot = await _first_slot(db, vote_session.id)

    await gm_client.put(
        f"/api/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"availability": "yes"},
    )

    resp = await gm_client.get(f"/api/sessions/{vote_session.id}/votes")
    assert resp.status_code == 200
    votes = resp.json()
    assert len(votes) == 1
    assert votes[0]["availability"] == "yes"


# ── D67: no instance-wide Discord fallback ──────────────────────────────────────


@patch("app.tasks.announcement_tasks.send_vote_notification")
async def test_notify_vote_cast_gets_no_instance_webhook_fallback(
    mock_task,
    campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
):
    """A campaign with its own webhook unset gets no vote-cast post — not even
    with the (pre-D67) stored instance fallback present, and not with a guild
    but no webhook either. `notify_vote_cast` no longer reads the stored
    fallback row at all; this proves it, in case that row somehow survives on
    an unmigrated database.
    """
    db.add(
        AppSetting(
            key="default_discord_webhook",
            value={"url": "https://discord.com/api/webhooks/test/fallback"},
        )
    )
    campaign.vote_notification_mode = "each_vote"
    campaign.discord_webhook_url = None
    campaign.guild_id = None
    await db.flush()

    await vote_service.notify_vote_cast(db, vote_session, voter_name="Ren")

    mock_task.delay.assert_not_called()


@patch("app.tasks.announcement_tasks.send_vote_notification")
async def test_notify_vote_cast_with_guild_but_no_webhook_posts_no_url(
    mock_task,
    campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
):
    """A bot-connected campaign with no webhook of its own still notifies
    (the bot delivers), but the webhook it's handed is `None` — never an
    instance fallback."""
    campaign.vote_notification_mode = "each_vote"
    campaign.discord_webhook_url = None
    campaign.guild_id = "guild-123"
    await db.flush()

    await vote_service.notify_vote_cast(db, vote_session, voter_name="Ren")

    mock_task.delay.assert_called_once()
    assert mock_task.delay.call_args.kwargs["webhook_url"] is None


# ── Timeslot management ────────────────────────────────────────────────────────


async def test_list_timeslots(gm_client: AsyncClient, vote_session: Session):
    resp = await gm_client.get(f"/api/sessions/{vote_session.id}/timeslots")
    assert resp.status_code == 200
    assert len(resp.json()) == 2


async def test_add_timeslot(gm_client: AsyncClient, vote_session: Session):
    future = (datetime.now(timezone.utc) + timedelta(days=9)).isoformat()
    resp = await gm_client.post(
        f"/api/sessions/{vote_session.id}/timeslots",
        json={"proposed_time": future},
    )
    assert resp.status_code == 201
    assert "id" in resp.json()


async def test_delete_timeslot(
    gm_client: AsyncClient, vote_session: Session, db: AsyncSession
):
    slot = await _first_slot(db, vote_session.id)
    resp = await gm_client.delete(
        f"/api/sessions/{vote_session.id}/timeslots/{slot.id}"
    )
    assert resp.status_code == 204


# ── Concurrent votes (#844) ────────────────────────────────────────────────────


async def test_two_concurrent_votes_for_the_same_slot_and_user_both_succeed(engine):
    """Two quick votes on the same slot must not race into a 500 (#844).

    Two separate connections, really committing: the first upsert holds its
    insert uncommitted while the second starts, so the second genuinely blocks
    on the row rather than merely serializing in Python. Before the fix the
    second's own insert raises a real ``IntegrityError`` against
    ``uq_votes_slot_user`` the moment the first commits and its block clears.
    The per-test ``db`` fixture never commits, so this test builds and removes
    its own rows.
    """
    suffix = uuid.uuid4().hex[:10]
    async with AsyncSession(engine, expire_on_commit=False) as setup:
        gm = User(
            oidc_sub=f"vote-race-gm-{suffix}",
            oidc_issuer="vote-race",
            display_name="Race GM",
        )
        setup.add(gm)
        await setup.flush()
        campaign = Campaign(name=f"Vote Race {suffix}", owner_id=gm.id)
        setup.add(campaign)
        await setup.flush()
        setup.add(
            CampaignMember(campaign_id=campaign.id, user_id=gm.id, role=MemberRole.gm)
        )
        session = Session(
            campaign_id=campaign.id,
            title="Vote Race Session",
            scheduling_mode=SchedulingMode.vote,
            status=SessionStatus.proposed,
            created_by=gm.id,
        )
        setup.add(session)
        await setup.flush()
        slot = TimeSlot(
            session_id=session.id,
            proposed_time=datetime.now(timezone.utc) + timedelta(days=7),
        )
        setup.add(slot)
        await setup.commit()
        campaign_id = campaign.id
        slot_id = slot.id
        user_id = gm.id

    try:
        first = AsyncSession(engine, expire_on_commit=False)
        second = AsyncSession(engine, expire_on_commit=False)
        try:
            slot_a = await first.get(TimeSlot, slot_id)
            slot_b = await second.get(TimeSlot, slot_id)

            won = await vote_service.upsert_vote(
                first, slot_a, user_id, Availability.yes
            )

            async def contender():
                result = await vote_service.upsert_vote(
                    second, slot_b, user_id, Availability.maybe
                )
                await second.commit()
                return result.availability

            task = asyncio.create_task(contender())
            # Long enough for the contender to reach the lock; the lock, not
            # this sleep, is what the assertion depends on.
            await asyncio.sleep(0.5)
            await first.commit()
            lost = await asyncio.wait_for(task, timeout=15)
        finally:
            await first.close()
            await second.close()

        assert won.availability == Availability.yes
        assert lost == Availability.maybe

        async with AsyncSession(engine) as check:
            rows = (
                (await check.execute(select(Vote).where(Vote.time_slot_id == slot_id)))
                .scalars()
                .all()
            )
        assert len(rows) == 1
        assert rows[0].availability == Availability.maybe
        assert rows[0].user_id == user_id
    finally:
        async with AsyncSession(engine) as cleanup:
            await cleanup.execute(delete(Campaign).where(Campaign.id == campaign_id))
            await cleanup.execute(delete(User).where(User.id == user_id))
            await cleanup.commit()


async def test_add_timeslot_player_forbidden(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    s = Session(
        campaign_id=campaign_with_player.id,
        title="S",
        scheduling_mode=SchedulingMode.vote,
        status=SessionStatus.proposed,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    future = (datetime.now(timezone.utc) + timedelta(days=9)).isoformat()
    resp = await player_client.post(
        f"/api/sessions/{s.id}/timeslots",
        json={"proposed_time": future},
    )
    assert resp.status_code == 403
