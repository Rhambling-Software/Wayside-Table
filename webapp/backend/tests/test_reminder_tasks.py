"""Tests for reminder task delivery safeguards."""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.platform_link import PlatformLink
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.models.vote import Availability, Vote
from app.tasks.celery_app import celery_app
from app.tasks.reminder_tasks import (
    _send_vote_nonresponders_reminder_async,
    send_session_proposed,
    send_session_reminder,
)


def test_celery_redis_visibility_timeout_covers_long_eta_reminders():
    assert celery_app.conf.broker_transport_options["visibility_timeout"] == 8 * 24 * 3600
    assert celery_app.conf.result_backend_transport_options["visibility_timeout"] == 8 * 24 * 3600


@patch("app.tasks.reminder_tasks._claim_reminder_delivery", return_value=False)
@patch("app.tasks.reminder_tasks.discord_backend.send_reminder")
@patch("app.tasks.reminder_tasks.email_backend.send_reminder")
def test_send_session_reminder_skips_duplicate_delivery(
    mock_email_send,
    mock_discord_send,
    mock_claim,
):
    send_session_reminder.run(
        session_id="session-123",
        campaign_name="Campaign",
        session_title="Session",
        confirmed_time_iso="2026-04-07T01:00:00+00:00",
        hours_until=24,
        webhook_url="https://discord.com/api/webhooks/test/reminder",
        guild_id="",
        notification_channel_id="",
        campaign_id="campaign-123",
        bot_url="",
        bot_key="",
    )

    mock_claim.assert_called_once_with(
        "session-123",
        "2026-04-07T01:00:00+00:00",
        24,
    )
    mock_discord_send.assert_not_called()
    mock_email_send.assert_not_called()


@patch("app.tasks.reminder_tasks.publish_bot_event")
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


@patch("app.tasks.reminder_tasks.publish_bot_event")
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


async def test_vote_nonresponder_reminder_mentions_only_nonvoting_linked_players(
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
    discord_link: PlatformLink,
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

    @asynccontextmanager
    async def _same_task_session():
        yield db

    with patch("app.database.task_session", _same_task_session), patch(
        "app.tasks.reminder_tasks._post_bot_notification",
        return_value=True,
    ) as mock_post, patch("app.tasks.reminder_tasks.publish_bot_event") as mock_publish:
        sent = await _send_vote_nonresponders_reminder_async(str(session.id))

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
    assert session.vote_reminder_sent_at is not None


async def test_vote_nonresponder_reminder_skips_confirmed_session(
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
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

    @asynccontextmanager
    async def _same_task_session():
        yield db

    with patch("app.database.task_session", _same_task_session), patch(
        "app.tasks.reminder_tasks._post_bot_notification"
    ) as mock_post, patch("app.tasks.reminder_tasks.publish_bot_event") as mock_publish:
        sent = await _send_vote_nonresponders_reminder_async(str(session.id))

    assert sent is False
    mock_post.assert_not_called()
    mock_publish.assert_not_called()
    assert session.vote_reminder_sent_at is None


async def test_vote_nonresponder_reminder_is_idempotent(
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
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

    @asynccontextmanager
    async def _same_task_session():
        yield db

    with patch("app.database.task_session", _same_task_session), patch(
        "app.tasks.reminder_tasks._post_bot_notification"
    ) as mock_post, patch("app.tasks.reminder_tasks.publish_bot_event") as mock_publish:
        sent = await _send_vote_nonresponders_reminder_async(str(session.id))

    assert sent is False
    mock_post.assert_not_called()
    mock_publish.assert_not_called()
