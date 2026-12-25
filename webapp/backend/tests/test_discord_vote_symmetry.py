"""A vote cast in Discord is worth the same as one cast in the web app (#371).

It was not. Voting through the web app fired a "🗳️ Vote Update" embed into the
campaign's Discord channel; reacting to the poll *in that channel* fired nothing
back, so the channel's own running tally silently went stale and the people
watching it were the ones being misled. And ``bot_submit_vote`` had no status
check at all, where the web endpoint refuses a session that is not proposed — so
a reaction on the poll for an already-confirmed session upserted a vote into a
decision that had been made, and the reaction stayed on the message looking
exactly like one that counted.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.platform_link import PlatformLink
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.timeslot import TimeSlot
from app.models.user import User

pytestmark = pytest.mark.asyncio


async def _first_slot(db: AsyncSession, session_id) -> TimeSlot:
    return await db.scalar(select(TimeSlot).where(TimeSlot.session_id == session_id))


@pytest.fixture(autouse=True)
async def _the_voter_is_in_the_campaign(campaign_with_player: Campaign) -> None:
    """A Discord vote counts only for a member of the campaign (#1616)."""


@pytest.fixture
async def notifying_campaign(db: AsyncSession, campaign: Campaign) -> Campaign:
    """A campaign wired to a Discord channel, with per-vote notifications on."""
    campaign.guild_id = "777666555444333222"
    campaign.notification_channel_id = "999888777666555444"
    campaign.vote_notification_mode = "each_vote"
    await db.flush()
    return campaign


# ── Symmetry ──────────────────────────────────────────────────────────────────


@patch("app.tasks.announcement_tasks.send_vote_notification")
async def test_a_discord_vote_fires_the_vote_update(
    mock_task,
    bot_client: AsyncClient,
    notifying_campaign: Campaign,
    vote_session: Session,
    discord_link: PlatformLink,
    db: AsyncSession,
):
    """The asymmetry this issue is named for."""
    slot = await _first_slot(db, vote_session.id)

    resp = await bot_client.put(
        f"/api/bot/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"discord_user_id": discord_link.platform_user_id, "availability": "yes"},
    )

    assert resp.status_code == 200
    mock_task.delay.assert_called_once()
    kwargs = mock_task.delay.call_args.kwargs
    assert kwargs["mode"] == "each_vote"
    assert kwargs["guild_id"] == notifying_campaign.guild_id
    # Named, exactly as a web vote is — an anonymous "someone voted" would be a
    # different notification, not the same one.
    assert kwargs["voter_name"]


@patch("app.tasks.announcement_tasks.send_vote_notification")
async def test_a_web_vote_still_fires_the_same_one(
    mock_task,
    gm_client: AsyncClient,
    notifying_campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
):
    """Regression on the extraction: the web path used to own this inline."""
    slot = await _first_slot(db, vote_session.id)

    resp = await gm_client.put(
        f"/api/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"availability": "yes"},
    )

    assert resp.status_code == 200
    mock_task.delay.assert_called_once()
    assert mock_task.delay.call_args.kwargs["mode"] == "each_vote"


# ── The notification is best-effort; the vote is not (#851) ───────────────────
#
# The broker fails fast by design (two-second socket timeouts), on the promise
# that a request-path enqueue is non-fatal. This one raised, so a broker slow
# for a few seconds made a player's vote a 500 and rolled it back — and the
# vote grid put their earlier answer back (lane 6's J2, #732).


@patch("app.tasks.announcement_tasks.send_vote_notification")
async def test_a_web_vote_stands_when_its_notification_cannot_be_queued(
    mock_task,
    gm_client: AsyncClient,
    notifying_campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
    caplog,
):
    from app.models.vote import Vote

    mock_task.delay.side_effect = TimeoutError("Timeout reading from socket")
    slot = await _first_slot(db, vote_session.id)

    resp = await gm_client.put(
        f"/api/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"availability": "maybe"},
    )

    assert resp.status_code == 200, resp.text
    assert resp.json()["availability"] == "maybe"
    mock_task.delay.assert_called_once()
    saved = await db.scalar(select(Vote).where(Vote.time_slot_id == slot.id))
    assert saved is not None
    assert getattr(saved.availability, "value", saved.availability) == "maybe"
    assert "Vote notification not queued" in caplog.text


def _record_commit_and_queue(db: AsyncSession, mock_task) -> list[str]:
    """Log, in order, the session's commits and the notification's enqueue."""
    order: list[str] = []
    flush = db.commit  # the harness's commit, which is a flush

    async def commit():
        order.append("commit")
        await flush()

    db.commit = commit  # type: ignore[method-assign]
    mock_task.delay.side_effect = lambda **_: order.append("queued")
    return order


# The bot answers a vote_update by reading the tally back from the API, so a
# notification queued ahead of the commit could be answered with a tally that
# does not have this vote in it yet (#851).


@patch("app.tasks.announcement_tasks.send_vote_notification")
async def test_a_web_vote_is_committed_before_its_notification_is_queued(
    mock_task,
    gm_client: AsyncClient,
    notifying_campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
):
    order = _record_commit_and_queue(db, mock_task)
    slot = await _first_slot(db, vote_session.id)

    resp = await gm_client.put(
        f"/api/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"availability": "yes"},
    )

    assert resp.status_code == 200, resp.text
    assert order[:2] == ["commit", "queued"], order


@patch("app.tasks.announcement_tasks.send_vote_notification")
async def test_a_discord_vote_is_committed_before_its_notification_is_queued(
    mock_task,
    bot_client: AsyncClient,
    notifying_campaign: Campaign,
    vote_session: Session,
    discord_link: PlatformLink,
    db: AsyncSession,
):
    order = _record_commit_and_queue(db, mock_task)
    slot = await _first_slot(db, vote_session.id)

    resp = await bot_client.put(
        f"/api/bot/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"discord_user_id": discord_link.platform_user_id, "availability": "yes"},
    )

    assert resp.status_code == 200, resp.text
    assert order[:2] == ["commit", "queued"], order


@patch("app.tasks.announcement_tasks.send_vote_notification")
async def test_a_discord_vote_stands_when_its_notification_cannot_be_queued(
    mock_task,
    bot_client: AsyncClient,
    notifying_campaign: Campaign,
    vote_session: Session,
    discord_link: PlatformLink,
    db: AsyncSession,
):
    from app.models.vote import Vote

    mock_task.delay.side_effect = ConnectionError("Error 111 connecting to redis")
    slot = await _first_slot(db, vote_session.id)

    resp = await bot_client.put(
        f"/api/bot/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"discord_user_id": discord_link.platform_user_id, "availability": "no"},
    )

    assert resp.status_code == 200, resp.text
    mock_task.delay.assert_called_once()
    saved = await db.scalar(
        select(Vote).where(
            Vote.time_slot_id == slot.id, Vote.user_id == discord_link.user_id
        )
    )
    assert saved is not None
    assert getattr(saved.availability, "value", saved.availability) == "no"


@patch("app.tasks.announcement_tasks.send_vote_notification")
async def test_a_campaign_with_notifications_off_stays_quiet_either_way(
    mock_task,
    bot_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
    discord_link: PlatformLink,
    db: AsyncSession,
):
    slot = await _first_slot(db, vote_session.id)

    await bot_client.put(
        f"/api/bot/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"discord_user_id": discord_link.platform_user_id, "availability": "yes"},
    )

    mock_task.delay.assert_not_called()


# ── A closed poll refuses the vote ────────────────────────────────────────────


@patch("app.tasks.announcement_tasks.send_vote_notification")
async def test_a_vote_on_a_confirmed_session_is_refused_with_the_time(
    mock_task,
    bot_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
    discord_link: PlatformLink,
    db: AsyncSession,
):
    slot = await _first_slot(db, vote_session.id)
    vote_session.status = SessionStatus.confirmed
    vote_session.confirmed_time = datetime(2026, 4, 1, 19, 0, tzinfo=timezone.utc)
    await db.flush()

    resp = await bot_client.put(
        f"/api/bot/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"discord_user_id": discord_link.platform_user_id, "availability": "yes"},
    )

    # 409 rather than the web path's 400, so the bot can tell "too late" from
    # "malformed request" and say the right thing to the player.
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert "closed" in detail
    assert "01 Apr 2026" in detail
    # And nothing was written.
    from app.models.vote import Vote

    assert await db.scalar(select(Vote).where(Vote.time_slot_id == slot.id)) is None


async def test_a_vote_on_a_cancelled_session_says_cancelled(
    bot_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
    discord_link: PlatformLink,
    db: AsyncSession,
):
    slot = await _first_slot(db, vote_session.id)
    vote_session.status = SessionStatus.cancelled
    await db.flush()

    resp = await bot_client.put(
        f"/api/bot/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"discord_user_id": discord_link.platform_user_id, "availability": "yes"},
    )

    assert resp.status_code == 409
    assert "canceled" in resp.json()["detail"]


async def test_a_vote_on_a_missing_session_is_still_a_404(
    bot_client: AsyncClient, discord_link: PlatformLink, vote_session: Session, db
):
    """Not found and not open are different answers."""
    import uuid

    slot = await _first_slot(db, vote_session.id)
    resp = await bot_client.put(
        f"/api/bot/sessions/{uuid.uuid4()}/timeslots/{slot.id}/vote",
        json={"discord_user_id": discord_link.platform_user_id, "availability": "yes"},
    )
    assert resp.status_code == 404


# ── A slate edit reaches Discord ──────────────────────────────────────────────


async def test_adding_a_slot_tells_the_bot_to_rebuild_the_poll(
    gm_client: AsyncClient,
    notifying_campaign: Campaign,
    vote_session: Session,
):
    """The Discord poll's reaction→slot mapping is positional.

    An edit that does not reach Discord leaves 🇧 pointing at whatever now sits
    second — a vote recorded against a time the voter did not pick.
    """
    future = (datetime.now(timezone.utc) + timedelta(days=9)).isoformat()

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as publish:
        resp = await gm_client.post(
            f"/api/sessions/{vote_session.id}/timeslots",
            json={"proposed_time": future},
        )

    assert resp.status_code == 201
    publish.assert_awaited_once()
    event = publish.await_args.args[0]
    assert event["event_type"] == "session_slate_changed"
    assert event["session_id"] == str(vote_session.id)
    assert event["channel_id"] == notifying_campaign.notification_channel_id
    # Lane 10 (EX-020): what moved, so the bot can post "A time was added ·
    # Session 14" beside the rebuilt poll. Additive keys.
    extra = event["extra"]
    assert extra["change"] == "added"
    assert extra["added_slot_id"] == resp.json()["id"]
    assert extra["added_by"]
    assert extra["number"] == vote_session.number


async def test_removing_a_slot_says_so_and_posts_nothing_of_its_own(
    gm_client: AsyncClient,
    notifying_campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
):
    slot = await _first_slot(db, vote_session.id)
    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as publish:
        resp = await gm_client.delete(
            f"/api/sessions/{vote_session.id}/timeslots/{slot.id}"
        )
    assert resp.status_code == 204
    extra = publish.await_args.args[0]["extra"]
    assert extra["change"] == "removed"
    assert "added_slot_id" not in extra


async def test_removing_a_slot_tells_the_bot_too(
    gm_client: AsyncClient,
    notifying_campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
):
    slot = await _first_slot(db, vote_session.id)

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as publish:
        resp = await gm_client.delete(
            f"/api/sessions/{vote_session.id}/timeslots/{slot.id}"
        )

    assert resp.status_code == 204
    publish.assert_awaited_once()
    assert publish.await_args.args[0]["event_type"] == "session_slate_changed"


async def test_a_campaign_with_no_guild_publishes_nothing(
    gm_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
):
    """No bot, no poll, nothing to rebuild."""
    future = (datetime.now(timezone.utc) + timedelta(days=9)).isoformat()

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as publish:
        resp = await gm_client.post(
            f"/api/sessions/{vote_session.id}/timeslots",
            json={"proposed_time": future},
        )

    assert resp.status_code == 201
    publish.assert_not_awaited()


async def test_a_broken_event_bus_does_not_fail_the_edit(
    gm_client: AsyncClient,
    notifying_campaign: Campaign,
    vote_session: Session,
):
    """The slot change is committed; a Redis hiccup must not report it failed."""
    future = (datetime.now(timezone.utc) + timedelta(days=9)).isoformat()

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async",
        new_callable=AsyncMock,
        side_effect=RuntimeError("redis down"),
    ):
        resp = await gm_client.post(
            f"/api/sessions/{vote_session.id}/timeslots",
            json={"proposed_time": future},
        )

    assert resp.status_code == 201


# ── Keeping the votes is the point of a single-slot edit ──────────────────────


@patch("app.tasks.announcement_tasks.send_vote_notification")
async def test_adding_a_slot_keeps_the_votes_already_cast(
    mock_task,
    gm_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
):
    """The alternative was "Reopen for voting", which discards the slate."""
    from app.models.vote import Vote

    slot = await _first_slot(db, vote_session.id)
    await gm_client.put(
        f"/api/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"availability": "yes"},
    )

    future = (datetime.now(timezone.utc) + timedelta(days=9)).isoformat()
    resp = await gm_client.post(
        f"/api/sessions/{vote_session.id}/timeslots",
        json={"proposed_time": future},
    )

    assert resp.status_code == 201
    surviving = (
        (await db.execute(select(Vote).where(Vote.time_slot_id == slot.id)))
        .scalars()
        .all()
    )
    assert len(surviving) == 1


async def test_a_slot_cannot_be_added_to_a_session_that_is_not_proposed(
    gm_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    """Pre-existing guard, asserted here because the new UI leans on it."""
    vote_session.status = SessionStatus.confirmed
    vote_session.scheduling_mode = SchedulingMode.vote
    await db.flush()

    resp = await gm_client.post(
        f"/api/sessions/{vote_session.id}/timeslots",
        json={
            "proposed_time": (
                datetime.now(timezone.utc) + timedelta(days=9)
            ).isoformat()
        },
    )
    assert resp.status_code == 400
