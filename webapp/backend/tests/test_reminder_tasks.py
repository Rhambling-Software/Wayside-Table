"""Tests for reminder task delivery safeguards.

`same_task_session` (patches `app.database.task_session`) is shared via
conftest.py — see #457.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.platform_link import PlatformLink
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_reminder_sent import SessionReminderSent
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.models.vote import Availability, Vote
from app.tasks.celery_app import celery_app
from app.tasks.announcement_tasks import send_session_proposed
from app.tasks.reminder_tasks import _send_vote_nonresponders_reminder_async


def test_celery_redis_visibility_timeout_covers_long_eta_tasks():
    assert (
        celery_app.conf.broker_transport_options["visibility_timeout"] == 8 * 24 * 3600
    )
    assert (
        celery_app.conf.result_backend_transport_options["visibility_timeout"]
        == 8 * 24 * 3600
    )


def test_legacy_eta_reminder_task_is_retired():
    """Reminders are delivered solely by poll_session_reminders."""
    from app.tasks.celery_app import celery_app

    celery_app.loader.import_default_modules()
    assert "app.tasks.reminder_tasks.poll_session_reminders" in celery_app.tasks
    assert "app.tasks.reminder_tasks.send_session_reminder" not in celery_app.tasks


async def test_rescheduled_session_delivers_each_reminder_offset_once(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    same_task_session,
):
    """The poller is the only delivery path: no duplicate reminder on reschedule."""
    from app.schemas.session import SessionUpdate
    from app.services import session_service
    from app.tasks.reminder_tasks import _poll_session_reminders_async

    campaign.discord_webhook_url = "https://discord.com/api/webhooks/1/tok"
    campaign.reminder_offsets_minutes = [60]
    now = datetime.now(timezone.utc)
    session = Session(
        campaign_id=campaign.id,
        title="Reschedule Me",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=now + timedelta(minutes=60, seconds=-10),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()

    backend = MagicMock()

    async def _poll():
        with patch("app.tasks.reminder_tasks._BACKENDS", [backend]):
            await _poll_session_reminders_async()

    await _poll()
    assert backend.send_reminder.call_count == 1
    sent = (
        (
            await db.execute(
                select(SessionReminderSent).where(
                    SessionReminderSent.session_id == session.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert [row.offset_minutes for row in sent] == [60]

    with patch("app.tasks.announcement_tasks.send_session_confirmed") as mock_confirmed:
        mock_confirmed.delay = lambda *a, **kw: None
        await session_service.update_session_with_plan(
            db,
            session,
            SessionUpdate(reschedule_time=now + timedelta(minutes=60, seconds=10)),
        )

    assert session.celery_task_ids is None

    await _poll()
    assert backend.send_reminder.call_count == 2

    # A second poll inside the same window must not re-deliver.
    await _poll()
    assert backend.send_reminder.call_count == 2


@pytest.mark.parametrize(
    "status, reminded",
    [
        (SessionStatus.confirmed, 1),
        (SessionStatus.in_progress, 1),
        (SessionStatus.proposed, 0),
        (SessionStatus.completed, 0),
        (SessionStatus.cancelled, 0),
    ],
)
async def test_only_a_session_that_is_still_on_is_reminded(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    same_task_session,
    status: SessionStatus,
    reminded: int,
):
    """#1642: a time left on a called-off or unsettled session must remind nobody."""
    from app.tasks.reminder_tasks import _poll_session_reminders_async

    campaign.discord_webhook_url = "https://discord.com/api/webhooks/1/tok"
    campaign.reminder_offsets_minutes = [60]
    db.add(
        Session(
            campaign_id=campaign.id,
            title="Due Now",
            scheduling_mode=SchedulingMode.direct,
            status=status,
            confirmed_time=datetime.now(timezone.utc)
            + timedelta(minutes=60, seconds=-10),
            created_by=gm_user.id,
        )
    )
    await db.flush()

    backend = MagicMock()
    with patch("app.tasks.reminder_tasks._BACKENDS", [backend]):
        await _poll_session_reminders_async()

    assert backend.send_reminder.call_count == reminded


@patch("app.tasks.announcement_tasks.publish_bot_event")
@patch("httpx.post")
def test_send_session_proposed_posts_directly_to_bot_when_configured(
    mock_post,
    mock_publish,
):
    response = MagicMock()
    response.raise_for_status = MagicMock()
    mock_post.return_value = response

    send_session_proposed.run(
        session_id="session-123",
        campaign_id="campaign-123",
        campaign_name="Campaign",
        session_title="Vote Night",
        guild_id="guild-123",
        notification_channel_id="channel-123",
        slot_ids=["slot-a", "slot-b"],
        bot_url="http://bot:8080",
        bot_key="secret",
    )

    mock_post.assert_called_once()
    assert mock_post.call_args.args[0] == "http://bot:8080/notify"
    assert mock_post.call_args.kwargs["headers"] == {"X-Bot-Key": "secret"}
    payload = mock_post.call_args.kwargs["json"]
    assert payload["event_type"] == "session_proposed"
    assert payload["extra"]["slot_ids"] == ["slot-a", "slot-b"]
    mock_publish.assert_not_called()


@patch("app.tasks.announcement_tasks.publish_bot_event")
@patch("httpx.post", side_effect=RuntimeError("bot unavailable"))
def test_send_session_proposed_falls_back_to_redis_when_http_fails(
    mock_post,
    mock_publish,
):
    send_session_proposed.run(
        session_id="session-123",
        campaign_id="campaign-123",
        campaign_name="Campaign",
        session_title="Vote Night",
        guild_id="guild-123",
        notification_channel_id="channel-123",
        slot_ids=["slot-a"],
        bot_url="http://bot:8080",
        bot_key="secret",
    )

    mock_post.assert_called_once()
    mock_publish.assert_called_once()
    assert mock_publish.call_args.args[0]["event_type"] == "session_proposed"


@patch(
    "app.tasks.announcement_tasks.publish_bot_event",
    side_effect=RuntimeError("redis stream down"),
)
@patch("httpx.post", side_effect=RuntimeError("bot unavailable"))
def test_send_session_proposed_total_delivery_failure_increments_counter(
    mock_post,
    mock_publish,
    worker_metrics,
):
    """Both the HTTP fast path and the Redis stream fallback fail: the task
    retries (re-raising the triggering exception, per Celery's `self.retry(exc=exc)`
    semantics) AND the failure is now observable via the counter."""

    with pytest.raises(RuntimeError, match="redis stream down"):
        send_session_proposed.run(
            session_id="session-123",
            campaign_id="campaign-123",
            campaign_name="Campaign",
            session_title="Vote Night",
            guild_id="guild-123",
            notification_channel_id="channel-123",
            slot_ids=["slot-a"],
            bot_url="http://bot:8080",
            bot_key="secret",
        )

    assert worker_metrics == {"bot_event_delivery_failed_total|": 1}


async def test_vote_nonresponder_reminder_mentions_only_nonvoting_linked_players(
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
    discord_link: PlatformLink,
    same_task_session,
):
    campaign_with_player.guild_id = "guild-123"
    campaign_with_player.notification_channel_id = "channel-123"
    now = datetime.now(timezone.utc)

    voter = User(
        oidc_sub="voter-user",
        oidc_issuer="http://test-issuer",
        display_name="Already Voted",
        email="voter@test.example",
    )
    unlinked = User(
        oidc_sub="unlinked-user",
        oidc_issuer="http://test-issuer",
        display_name="No Discord",
        email="unlinked@test.example",
    )
    db.add_all([voter, unlinked])
    await db.flush()
    db.add_all(
        [
            CampaignMember(
                campaign_id=campaign_with_player.id,
                user_id=voter.id,
                role=MemberRole.player,
            ),
            CampaignMember(
                campaign_id=campaign_with_player.id,
                user_id=unlinked.id,
                role=MemberRole.player,
            ),
        ]
    )
    session = Session(
        campaign_id=campaign_with_player.id,
        title="Vote Night",
        scheduling_mode=SchedulingMode.vote,
        status=SessionStatus.proposed,
        created_by=voter.id,
        created_at=now - timedelta(days=4),
    )
    db.add(session)
    await db.flush()
    slot_one = TimeSlot(session_id=session.id, proposed_time=now + timedelta(days=7))
    slot_two = TimeSlot(session_id=session.id, proposed_time=now + timedelta(days=8))
    db.add_all([slot_one, slot_two])
    await db.flush()
    db.add(
        Vote(
            time_slot_id=slot_one.id,
            user_id=voter.id,
            availability=Availability.yes,
        )
    )
    await db.flush()

    with patch(
        "app.tasks.reminder_tasks._post_bot_notification",
        return_value=True,
    ) as mock_post, patch("app.tasks.reminder_tasks.publish_bot_event") as mock_publish:
        sent = await _send_vote_nonresponders_reminder_async(session.id)

    assert sent is True
    mock_post.assert_called_once()
    mock_publish.assert_not_called()
    payload = mock_post.call_args.args[2]
    assert payload["event_type"] == "session_vote_reminder"
    assert payload["session_id"] == str(session.id)
    extra = payload["extra"]
    assert extra["discord_user_ids"] == [discord_link.platform_user_id]
    assert extra["unlinked_names"] == ["No Discord"]
    assert extra["nonresponder_count"] == 2
    assert str(session.id) in extra["session_url"]
    # The reminder pings, so it carries no person-written title (#1184).
    assert "title" not in extra
    assert session.vote_reminder_sent_at is not None


async def test_vote_nonresponder_reminder_skips_confirmed_session(
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
    same_task_session,
):
    campaign_with_player.guild_id = "guild-123"
    campaign_with_player.notification_channel_id = "channel-123"
    session = Session(
        campaign_id=campaign_with_player.id,
        title="Already Confirmed",
        scheduling_mode=SchedulingMode.vote,
        status=SessionStatus.confirmed,
        created_by=player_user.id,
        created_at=datetime.now(timezone.utc) - timedelta(days=4),
    )
    db.add(session)
    await db.flush()

    with patch("app.tasks.reminder_tasks._post_bot_notification") as mock_post, patch(
        "app.tasks.reminder_tasks.publish_bot_event"
    ) as mock_publish:
        sent = await _send_vote_nonresponders_reminder_async(session.id)

    assert sent is False
    mock_post.assert_not_called()
    mock_publish.assert_not_called()
    assert session.vote_reminder_sent_at is None


async def test_vote_nonresponder_reminder_is_idempotent(
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
    same_task_session,
):
    campaign_with_player.guild_id = "guild-123"
    campaign_with_player.notification_channel_id = "channel-123"
    now = datetime.now(timezone.utc)
    session = Session(
        campaign_id=campaign_with_player.id,
        title="Already Nudged",
        scheduling_mode=SchedulingMode.vote,
        status=SessionStatus.proposed,
        created_by=player_user.id,
        created_at=now - timedelta(days=4),
        vote_reminder_sent_at=now - timedelta(hours=1),
    )
    db.add(session)
    await db.flush()

    with patch("app.tasks.reminder_tasks._post_bot_notification") as mock_post, patch(
        "app.tasks.reminder_tasks.publish_bot_event"
    ) as mock_publish:
        sent = await _send_vote_nonresponders_reminder_async(session.id)

    assert sent is False
    mock_post.assert_not_called()
    mock_publish.assert_not_called()
