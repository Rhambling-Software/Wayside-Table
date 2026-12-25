"""Notifications out: DMs, the GM's warnings, email that reaches people (lane 10 PR 2, #736).

What these hold, decision by decision:

* **The DM path** (D152, §3.2): a ``notification_dm`` event on the durable
  stream, claimed before it is published, carrying the bell's line, the link,
  the time for session news and nothing else — and only to a bot that says it
  can DM. Discord refusing it is recorded against the person and shown beside
  the column.
* **The GM's warnings** (D151): "session at risk" and "audio about to be
  deleted" are GM-only bell rows first, DM'd per the GM's settings (GM tasks ×
  DM on by default), and posted to the channel only when no GM can get a DM.
* **A group without Discord** (D153): its session news is emailed to every
  member unless they have turned Sessions email off, and the old from-address
  "email" is gone. Reminders are notifications; only the last is in the bell.
* **The reader's time**: their zone, else the campaign's, else UTC, with the
  abbreviation.
* **One star, one wish** (D161): written when a session completes, for the
  players Home asks, never in the bell.
* **The voice channel** (D159): stored and shown to the GM.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.notification import (
    Notification,
    NotificationDelivery,
    NotificationKind,
)
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import RsvpStatus, SessionAttendance
from app.models.session_feedback import SessionFeedback
from app.models.user import User
from app.services import (
    bot_features,
    notification_service,
    notification_settings_service,
    reader_time,
)

BELL = "/api/me/notifications"
SETTINGS = "/api/me/notification-settings"


# ── Helpers ───────────────────────────────────────────────────────────────────


async def _smtp(db: AsyncSession) -> None:
    from app.services import settings_service

    await settings_service.set_setting(
        db,
        settings_service.KEY_SMTP,
        {
            "host": "smtp.test.example",
            "port": 587,
            "username": "",
            "password": "",
            "from_address": "noreply@test.example",
            "use_tls": False,
        },
    )
    await db.flush()


async def _bot(db: AsyncSession) -> None:
    from app.services import settings_service

    await settings_service.set_setting(
        db, settings_service.KEY_BOT_URL, {"url": "http://bot:8080"}
    )
    await settings_service.set_setting(
        db, settings_service.KEY_BOT_API_KEY, {"key": "bot-key-for-tests"}
    )
    await db.flush()


@pytest.fixture
def bot_can_dm(monkeypatch):
    """A bot whose ``/identity`` lists ``dm``."""

    async def _can_dm(*_args, **_kwargs):
        return frozenset({"dm"})

    bot_features.reset_cache()
    monkeypatch.setattr(bot_features, "_fetch", _can_dm)


async def _link(db: AsyncSession, user: User, discord_id: str) -> PlatformLink:
    link = PlatformLink(
        user_id=user.id,
        platform=PlatformType.discord,
        platform_user_id=discord_id,
        verified_at=datetime.now(timezone.utc),
    )
    db.add(link)
    await db.flush()
    return link


async def _row(
    db: AsyncSession,
    user: User,
    campaign: Campaign,
    subject: Session,
    kind: NotificationKind = NotificationKind.session_confirmed,
) -> Notification:
    notification = Notification(
        user_id=user.id,
        campaign_id=campaign.id,
        kind=kind.value,
        subject_type="session",
        subject_id=subject.id,
    )
    db.add(notification)
    await db.flush()
    return notification


class _Sent:
    """What one run of the delivery task would have sent."""

    def __init__(self) -> None:
        self.emails: list[dict] = []
        self.events: list[dict] = []


async def _deliver(notification_id: uuid.UUID) -> _Sent:
    from app.tasks.notifications import _deliver as deliver

    sent = _Sent()

    async def _publish(payload):
        sent.events.append(payload)

    with (
        patch(
            "app.notifications.email.email_backend.send_notification",
            side_effect=lambda **kwargs: sent.emails.append(kwargs),
        ),
        patch(
            "app.services.bot_pubsub.publish_bot_event_async",
            new=AsyncMock(side_effect=_publish),
        ),
    ):
        await deliver(str(notification_id))
    return sent


async def _claims(db: AsyncSession, notification: Notification) -> set[str]:
    rows = await db.execute(
        select(NotificationDelivery.channel).where(
            NotificationDelivery.notification_id == notification.id
        )
    )
    return set(rows.scalars().all())


# ── The DM path (D152) ────────────────────────────────────────────────────────


async def test_a_dm_is_one_event_with_the_bells_line_and_nothing_else(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
    discord_link: PlatformLink,
    bot_can_dm,
):
    await _bot(db)
    campaign_with_player.guild_id = "777666555444333222"
    campaign_with_player.notification_channel_id = "999888777666555444"
    confirmed_session.number = 14
    campaign_with_player.timezone = "Europe/Berlin"
    await notification_settings_service.set_channel(
        db, player_user, "sessions", "discord_dm", True
    )
    notification = await _row(db, player_user, campaign_with_player, confirmed_session)

    sent = await _deliver(notification.id)

    assert sent.emails == []
    assert len(sent.events) == 1
    event = sent.events[0]
    assert event["event_type"] == "notification_dm"
    assert event["event_id"] == f"notification_dm:{notification.id}"
    # Never empty when the campaign has one: an older bot checks it first.
    assert event["channel_id"] == "999888777666555444"
    extra = event["extra"]
    assert extra["discord_user_id"] == discord_link.platform_user_id
    assert extra["kind"] == "session_confirmed"
    assert extra["line"].startswith("Session 14 is confirmed")
    assert extra["url"].endswith(f"/sessions/{confirmed_session.id}")
    assert extra["when"] == confirmed_session.confirmed_time.isoformat()
    assert extra["number"] == 14
    assert extra["campaign_name"] == campaign_with_player.name
    # The campaign's zone, for "8:00 pm CEST" beside the reader's own time (#1167).
    assert extra["timezone"] == "Europe/Berlin"
    assert set(extra) == {
        "discord_user_id",
        "kind",
        "line",
        "url",
        "when",
        "number",
        "campaign_name",
        "timezone",
    }

    # Claimed before it was published, so a retry sends nothing.
    assert await _claims(db, notification) == {"discord_dm"}
    assert (await _deliver(notification.id)).events == []


async def test_a_campaign_with_no_channel_sends_an_empty_channel_id(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
    discord_link: PlatformLink,
    bot_can_dm,
):
    """Only a bot that lists ``dm`` is sent one, and that bot does not check
    the channel for a DM — so an empty one is fine here."""
    await _bot(db)
    await notification_settings_service.set_channel(
        db, player_user, "sessions", "discord_dm", True
    )
    notification = await _row(db, player_user, campaign_with_player, confirmed_session)

    sent = await _deliver(notification.id)

    assert sent.events[0]["channel_id"] == ""
    assert sent.events[0]["guild_id"] == ""


async def test_no_dm_without_the_switch(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
    discord_link: PlatformLink,
    bot_can_dm,
):
    """Sessions × DM is off by default, like every cell but GM tasks × DM."""
    await _bot(db)
    notification = await _row(db, player_user, campaign_with_player, confirmed_session)

    assert (await _deliver(notification.id)).events == []
    assert await _claims(db, notification) == set()


async def test_an_older_bot_is_sent_no_dm_and_nothing_is_claimed(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
    discord_link: PlatformLink,
    monkeypatch,
):
    async def _old(*_a, **_k):
        return frozenset()

    monkeypatch.setattr(bot_features, "_fetch", _old)
    await _bot(db)
    await notification_settings_service.set_channel(
        db, player_user, "sessions", "discord_dm", True
    )
    notification = await _row(db, player_user, campaign_with_player, confirmed_session)

    assert (await _deliver(notification.id)).events == []
    assert await _claims(db, notification) == set()


async def test_a_gm_gets_gm_tasks_by_dm_by_default(
    db: AsyncSession,
    same_task_session,
    campaign: Campaign,
    gm_user: User,
    confirmed_session: Session,
    bot_can_dm,
):
    """D151: GM tasks × Discord DM is on once a GM links Discord."""
    await _bot(db)
    await _link(db, gm_user, "333444555666777888")
    notification = await _row(
        db, gm_user, campaign, confirmed_session, NotificationKind.transcript_failed
    )

    sent = await _deliver(notification.id)

    assert [e["extra"]["kind"] for e in sent.events] == ["transcript_failed"]
    assert (await notification_settings_service.get_grid(db, gm_user.id))["gm_tasks"][
        "discord_dm"
    ] is True


async def test_turning_gm_tasks_dm_off_is_honoured(
    db: AsyncSession,
    same_task_session,
    campaign: Campaign,
    gm_user: User,
    confirmed_session: Session,
    bot_can_dm,
):
    await _bot(db)
    await _link(db, gm_user, "333444555666777888")
    await notification_settings_service.set_channel(
        db, gm_user, "gm_tasks", "discord_dm", False
    )
    notification = await _row(
        db, gm_user, campaign, confirmed_session, NotificationKind.transcript_failed
    )

    assert (await _deliver(notification.id)).events == []


# ── Discord refusing a DM ─────────────────────────────────────────────────────


async def test_the_bot_records_closed_dms_and_the_next_dm_clears_it(
    db: AsyncSession, bot_client: AsyncClient, discord_link: PlatformLink
):
    url = f"/api/bot/users/discord/{discord_link.platform_user_id}/dm-status"

    response = await bot_client.post(url, json={"status": "closed"})
    assert response.status_code == 200
    assert response.json()["recorded"] is True
    await db.refresh(discord_link)
    assert discord_link.dm_failed_at is not None
    assert discord_link.dm_failed_reason == "closed"

    assert (await bot_client.post(url, json={"status": "ok"})).status_code == 200
    await db.refresh(discord_link)
    assert discord_link.dm_failed_at is None
    assert discord_link.dm_failed_reason is None


async def test_an_unknown_discord_account_is_reported_back(bot_client: AsyncClient):
    response = await bot_client.post(
        "/api/bot/users/discord/123456789/dm-status", json={"status": "closed"}
    )
    assert response.status_code == 200
    assert response.json()["recorded"] is False


async def test_a_status_that_is_not_one_of_the_three_is_refused(
    bot_client: AsyncClient, discord_link: PlatformLink
):
    response = await bot_client.post(
        f"/api/bot/users/discord/{discord_link.platform_user_id}/dm-status",
        json={"status": "maybe"},
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    "reason, kind, sentence",
    [
        ("closed", "closed", notification_settings_service.DM_CLOSED_WARNING),
        (
            "no_shared_server",
            "no_shared_server",
            notification_settings_service.DM_NO_SERVER_WARNING,
        ),
        (None, "unknown", notification_settings_service.DM_FAILED_WARNING),
        ("something_new", "unknown", notification_settings_service.DM_FAILED_WARNING),
    ],
)
async def test_the_column_stays_and_says_which_refusal_it_was(
    db: AsyncSession,
    player_client: AsyncClient,
    discord_link: PlatformLink,
    bot_can_dm,
    reason,
    kind,
    sentence,
):
    await _bot(db)
    failed_at = datetime.now(timezone.utc)
    discord_link.dm_failed_at = failed_at
    discord_link.dm_failed_reason = reason
    await db.flush()

    channels = {
        c["id"]: c for c in (await player_client.get(SETTINGS)).json()["channels"]
    }
    assert channels["discord_dm"]["available"] is True
    assert channels["discord_dm"]["warning"] == sentence
    assert channels["discord_dm"]["warning_kind"] == kind
    assert datetime.fromisoformat(channels["discord_dm"]["warning_at"]) == failed_at
    assert channels["email"]["warning"] is None
    assert channels["email"]["warning_kind"] is None
    assert channels["email"]["warning_at"] is None


async def test_the_dm_column_has_no_warning_once_a_dm_lands(
    db: AsyncSession,
    player_client: AsyncClient,
    discord_link: PlatformLink,
    bot_can_dm,
):
    await _bot(db)
    discord_link.dm_failed_at = None
    discord_link.dm_failed_reason = None
    await db.flush()

    channels = {
        c["id"]: c for c in (await player_client.get(SETTINGS)).json()["channels"]
    }
    assert channels["discord_dm"]["warning"] is None
    assert channels["discord_dm"]["warning_kind"] is None
    assert channels["discord_dm"]["warning_at"] is None


# ── Who counts as reachable (D151) ────────────────────────────────────────────


async def test_a_gm_with_a_working_dm_is_reachable(
    db: AsyncSession, campaign: Campaign, gm_user: User, bot_can_dm
):
    await _bot(db)
    link = await _link(db, gm_user, "333444555666777888")
    assert await notification_settings_service.gms_reachable_by_dm(db, campaign.id)

    # Closed DMs are not a reason to stay out of the channel.
    link.dm_failed_at = datetime.now(timezone.utc)
    await db.flush()
    assert not await notification_settings_service.gms_reachable_by_dm(db, campaign.id)


async def test_a_player_with_a_working_dm_is_not_a_gm(
    db: AsyncSession, campaign_with_player: Campaign, discord_link, bot_can_dm
):
    await _bot(db)
    assert not await notification_settings_service.gms_reachable_by_dm(
        db, campaign_with_player.id
    )


async def test_a_gm_who_turned_it_off_or_muted_is_not_reachable(
    db: AsyncSession, campaign: Campaign, gm_user: User, bot_can_dm
):
    from app.models.notification import CampaignMute

    await _bot(db)
    await _link(db, gm_user, "333444555666777888")
    db.add(CampaignMute(user_id=gm_user.id, campaign_id=campaign.id))
    await db.flush()
    assert not await notification_settings_service.gms_reachable_by_dm(db, campaign.id)


async def test_no_bot_that_can_dm_means_nobody_is_reachable(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _bot(db)
    await _link(db, gm_user, "333444555666777888")
    assert not await notification_settings_service.gms_reachable_by_dm(db, campaign.id)


# ── The GM's warnings (D151) ──────────────────────────────────────────────────


async def _at_risk(db: AsyncSession, campaign: Campaign, gm_user: User) -> Session:
    """Quorum 3 with two members expected (the GM and one other)."""
    from app.models.user_availability import UserAbsence

    when = datetime.now(timezone.utc) + timedelta(days=2)
    campaign.quorum_min_players = 3
    session = Session(
        campaign_id=campaign.id,
        title="At Risk",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=when,
        created_by=gm_user.id,
    )
    db.add(session)
    for name in ("Priya Raghunathan", "Tomás"):
        member = User(
            oidc_sub=f"sub-{uuid.uuid4()}",
            oidc_issuer="http://test-issuer",
            email=f"{uuid.uuid4().hex[:8]}@example.com",
            display_name=name,
            timezone="UTC",
        )
        db.add(member)
        await db.flush()
        db.add(
            CampaignMember(
                campaign_id=campaign.id, user_id=member.id, role=MemberRole.player
            )
        )
        if name == "Tomás":
            db.add(
                UserAbsence(
                    user_id=member.id, start_date=when.date(), end_date=when.date()
                )
            )
    await db.flush()
    return session


async def _bell_rows(db: AsyncSession, kind: NotificationKind) -> list[Notification]:
    rows = await db.execute(select(Notification).where(Notification.kind == kind.value))
    return list(rows.scalars().all())


async def test_at_risk_without_discord_reaches_the_gm_in_the_bell(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    """It used to need a guild, so a campaign without Discord never warned."""
    from app.tasks.reminder_tasks import _poll_session_at_risk_async

    session = await _at_risk(db, campaign, gm_user)
    with patch("app.tasks.reminder_tasks.publish_bot_event") as publish:
        await _poll_session_at_risk_async()

    publish.assert_not_called()
    rows = await _bell_rows(db, NotificationKind.session_at_risk)
    assert [(r.user_id, r.subject_id, r.in_bell) for r in rows] == [
        (gm_user.id, session.id, True)
    ]


async def test_at_risk_goes_to_the_channel_only_when_no_gm_can_get_a_dm(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    from app.tasks.reminder_tasks import _poll_session_at_risk_async

    campaign.guild_id = "777666555444333222"
    campaign.notification_channel_id = "999888777666555444"
    await _at_risk(db, campaign, gm_user)
    with patch("app.tasks.reminder_tasks.publish_bot_event") as publish:
        await _poll_session_at_risk_async()

    assert publish.call_count == 1
    assert publish.call_args.args[0]["event_type"] == "session_at_risk"
    assert len(await _bell_rows(db, NotificationKind.session_at_risk)) == 1


async def test_at_risk_stays_out_of_the_channel_when_a_gm_can_get_a_dm(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session, bot_can_dm
):
    from app.tasks.reminder_tasks import _poll_session_at_risk_async

    await _bot(db)
    await _link(db, gm_user, "333444555666777888")
    campaign.guild_id = "777666555444333222"
    campaign.notification_channel_id = "999888777666555444"
    await _at_risk(db, campaign, gm_user)
    with patch("app.tasks.reminder_tasks.publish_bot_event") as publish:
        await _poll_session_at_risk_async()

    publish.assert_not_called()
    assert len(await _bell_rows(db, NotificationKind.session_at_risk)) == 1


async def _trash(db: AsyncSession, session: Session) -> None:
    from app.models.session import AudioProcessingStatus

    session.audio_processing_status = AudioProcessingStatus.trashed
    session.audio_trashed_at = datetime.now(timezone.utc) - timedelta(days=365)
    session.audio_file_path = "/tmp/questboard-audio-test/only-copy"
    await db.flush()


@pytest.fixture
def captured_events():
    events: list[dict] = []

    async def _capture(payload):
        events.append(payload)

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async",
        new=AsyncMock(side_effect=_capture),
    ):
        yield events


async def test_audio_deletion_is_a_gm_bell_row_with_or_without_discord(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    confirmed_session: Session,
    same_task_session,
    captured_events,
):
    from app.tasks.cleanup_tasks import _warn_before_audio_deletion_async

    await _trash(db, confirmed_session)
    assert await _warn_before_audio_deletion_async() == 1

    rows = await _bell_rows(db, NotificationKind.audio_deletion_pending)
    assert [r.user_id for r in rows] == [gm_user.id]  # never the player
    assert captured_events == []  # no Discord at all


async def test_audio_deletion_skips_the_channel_when_a_gm_can_get_a_dm(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    confirmed_session: Session,
    same_task_session,
    captured_events,
    bot_can_dm,
):
    from app.tasks.cleanup_tasks import _warn_before_audio_deletion_async

    await _bot(db)
    await _link(db, gm_user, "333444555666777888")
    campaign.guild_id = "777666555444333222"
    campaign.notification_channel_id = "999888777666555444"
    await _trash(db, confirmed_session)

    assert await _warn_before_audio_deletion_async() == 1
    assert captured_events == []
    assert len(await _bell_rows(db, NotificationKind.audio_deletion_pending)) == 1


async def test_the_gm_warnings_render_for_a_gm_and_not_for_a_player(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    confirmed_session: Session,
):
    confirmed_session.number = 12
    for kind in (
        NotificationKind.session_at_risk,
        NotificationKind.audio_deletion_pending,
    ):
        gm_row = await _row(db, gm_user, campaign_with_player, confirmed_session, kind)
        player_row = await _row(
            db, player_user, campaign_with_player, confirmed_session, kind
        )
        gm_seen = await notification_service.render(db, gm_row, gm_user)
        assert gm_seen.unavailable is False
        assert "Session 12" in gm_seen.what
        player_seen = await notification_service.render(db, player_row, player_user)
        assert player_seen.unavailable is True


# ── A group without Discord (D153) ────────────────────────────────────────────


async def test_session_news_is_emailed_to_members_of_a_campaign_without_discord(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    """No settings row at all, and it still reaches the player's own address —
    not the server's, which is where the old fallback sent it."""
    await _smtp(db)
    for kind in (
        NotificationKind.session_confirmed,
        NotificationKind.vote_opened,
        NotificationKind.session_cancelled,
        NotificationKind.session_reminder,
    ):
        notification = await _row(
            db, player_user, campaign_with_player, confirmed_session, kind
        )
        sent = await _deliver(notification.id)
        assert [e["to_address"] for e in sent.emails] == [player_user.email], kind


async def test_the_email_reaches_smtp_from_inside_the_delivery_tasks_loop(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    """The real backend, only the socket faked (#865).

    Every other delivery test patches ``send_notification`` away, and that is
    how this went unseen: the task body runs inside ``asyncio.run``, and the
    backend used to read its SMTP config on an event loop of its own, which
    cannot start inside a running one. It raised, was logged as "Failed to load
    SMTP config", and the email was dropped with the claim already written —
    so J2's group without Discord was never emailed that its session was on.
    This test's own loop is running, which is the task's situation exactly.
    """
    from app.tasks.notifications import _deliver as deliver

    await _smtp(db)
    notification = await _row(db, player_user, campaign_with_player, confirmed_session)

    smtp = MagicMock()
    with patch("app.notifications.email.smtplib.SMTP", return_value=smtp) as opened:
        await deliver(str(notification.id))

    opened.assert_called_once_with("smtp.test.example", 587, timeout=15)
    server = smtp.__enter__.return_value
    server.sendmail.assert_called_once()
    from_address, to_address, message = server.sendmail.call_args.args
    assert from_address == "noreply@test.example"
    assert to_address == player_user.email
    assert "Subject: [Wayside Table] " in message
    assert " is confirmed: " in message
    assert await _claims(db, notification) == {"email"}


async def test_only_the_four_kinds_of_session_news(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    await _smtp(db)
    for kind in (
        NotificationKind.session_scheduled,
        NotificationKind.feedback_requested,
    ):
        notification = await _row(
            db, player_user, campaign_with_player, confirmed_session, kind
        )
        assert (await _deliver(notification.id)).emails == [], kind


async def test_turning_sessions_email_off_is_honoured(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    await _smtp(db)
    await notification_settings_service.set_channel(
        db, player_user, "sessions", "email", False
    )
    notification = await _row(db, player_user, campaign_with_player, confirmed_session)
    assert (await _deliver(notification.id)).emails == []


@pytest.mark.parametrize(
    "wiring",
    [
        {"guild_id": "777666555444333222", "notification_channel_id": "99988877"},
        {"discord_webhook_url": "https://discord.com/api/webhooks/1/tok"},
    ],
)
async def test_a_campaign_with_a_discord_channel_follows_each_persons_settings(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
    wiring: dict,
):
    await _smtp(db)
    for field, value in wiring.items():
        setattr(campaign_with_player, field, value)
    await db.flush()
    notification = await _row(db, player_user, campaign_with_player, confirmed_session)
    assert (await _deliver(notification.id)).emails == []


async def test_a_guild_with_no_channel_is_not_a_discord_channel(
    campaign: Campaign,
):
    campaign.guild_id = "777666555444333222"
    assert not notification_settings_service.campaign_has_discord_channel(campaign)


async def test_saving_the_whole_grid_back_does_not_turn_defaults_into_choices(
    db: AsyncSession, player_client: AsyncClient, player_user: User
):
    """The Notifications page echoes its whole grid on every save. An echoed
    "off" must not become an explicit row, or D153's default would be lost
    the first time somebody saved the page for any other reason."""
    from app.models.notification import NotificationSetting

    await _smtp(db)
    grid = (await player_client.get(SETTINGS)).json()["grid"]
    grid["wiki"]["email"] = True
    response = await player_client.put(SETTINGS, json={"grid": grid})
    assert response.status_code == 200

    rows = await db.execute(
        select(NotificationSetting.category, NotificationSetting.channel).where(
            NotificationSetting.user_id == player_user.id
        )
    )
    assert set(rows.all()) == {("wiki", "email")}


def test_the_old_from_address_senders_are_gone():
    from app.notifications.email import email_backend
    from app.tasks import announcement_tasks

    assert not hasattr(email_backend, "send_confirmation")
    assert not hasattr(email_backend, "send_reminder")
    assert email_backend not in announcement_tasks._BACKENDS


def test_a_confirmation_with_no_webhook_posts_nothing():
    """The email leg that ran here with no webhook, mailing the server's own
    address, is gone; with no webhook and no guild there is nothing to do but
    the calendar invites."""
    from app.tasks.announcement_tasks import send_session_confirmed

    backend = MagicMock()
    with (
        patch("app.tasks.announcement_tasks._BACKENDS", [backend]),
        patch("app.tasks.announcement_tasks._send_calendar_invites") as invites,
    ):
        send_session_confirmed.run(
            str(uuid.uuid4()),
            "The Amberwake Accord",
            "Session",
            datetime.now(timezone.utc).isoformat(),
            "",
        )
    backend.send_confirmation.assert_not_called()
    invites.assert_called_once()


# ── Reminders are notifications (D153) ────────────────────────────────────────


async def _reminding(
    db: AsyncSession, campaign: Campaign, gm_user: User, *, minutes_ahead: int
) -> Session:
    campaign.reminder_offsets_minutes = [24 * 60, 60]
    session = Session(
        campaign_id=campaign.id,
        title="Soon",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc)
        + timedelta(minutes=minutes_ahead, seconds=-10),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    return session


async def test_every_member_gets_a_reminder_and_only_the_last_is_in_the_bell(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    player_client: AsyncClient,
    same_task_session,
):
    from app.tasks.reminder_tasks import _poll_session_reminders_async

    early = await _reminding(db, campaign_with_player, gm_user, minutes_ahead=24 * 60)
    last = await _reminding(db, campaign_with_player, gm_user, minutes_ahead=60)
    await _poll_session_reminders_async()

    rows = await _bell_rows(db, NotificationKind.session_reminder)
    by_session = {(r.subject_id, r.user_id): r.in_bell for r in rows}
    assert by_session == {
        (early.id, gm_user.id): False,
        (early.id, player_user.id): False,
        (last.id, gm_user.id): True,
        (last.id, player_user.id): True,
    }

    # The bell and its badge show only the last one.
    body = (await player_client.get(BELL)).json()
    assert [i["kind"] for i in body["items"]] == ["session_reminder"]
    assert body["unread"] == 1
    assert (await player_client.get(f"{BELL}/unread")).json()["unread"] == 1


async def test_a_reminder_says_what_you_answered_and_asks_only_if_you_have_not(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    player_user.timezone = "UTC"
    session = Session(
        campaign_id=campaign_with_player.id,
        title="Soon",
        number=14,
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc).replace(
            hour=20, minute=0, second=0, microsecond=0
        )
        + timedelta(days=1),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    row = await _row(
        db,
        player_user,
        campaign_with_player,
        session,
        NotificationKind.session_reminder,
    )

    unanswered = await notification_service.render(db, row, player_user)
    assert unanswered.what == "Tomorrow: Session 14 at 8:00 PM UTC · Are you in?"
    assert unanswered.href.endswith("#rsvp")

    db.add(
        SessionAttendance(
            session_id=session.id, user_id=player_user.id, rsvp_status=RsvpStatus.yes
        )
    )
    await db.flush()
    answered = await notification_service.render(db, row, player_user)
    assert answered.what == "Tomorrow: Session 14 at 8:00 PM UTC · You said you're in"
    assert not answered.href.endswith("#rsvp")


# ── The reader's time ─────────────────────────────────────────────────────────


def test_the_readers_zone_then_the_campaigns_then_utc_with_the_abbreviation():
    moment = datetime(2026, 7, 6, 19, 0, tzinfo=timezone.utc)
    reader = MagicMock(timezone="Europe/London")
    campaign = MagicMock(timezone="America/New_York")
    nobody = MagicMock(timezone=None)
    no_zone = MagicMock(timezone=None)

    assert reader_time.format_for_reader(moment, reader, campaign) == (
        "Mon 6 Jul, 8:00 PM BST"
    )
    assert reader_time.format_for_reader(moment, nobody, campaign) == (
        "Mon 6 Jul, 3:00 PM EDT"
    )
    assert reader_time.format_for_reader(moment, nobody, no_zone) == (
        "Mon 6 Jul, 7:00 PM UTC"
    )


def test_a_zone_that_does_not_exist_falls_through():
    moment = datetime(2026, 1, 5, 19, 0, tzinfo=timezone.utc)
    reader = MagicMock(timezone="Mars/Olympus_Mons")
    assert reader_time.format_for_reader(moment, reader, None).endswith("UTC")


async def test_an_email_says_when_in_the_readers_zone(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    """A player with no zone of their own reads the campaign's."""
    await _smtp(db)
    player_user.timezone = None
    campaign_with_player.timezone = "America/New_York"
    confirmed_session.confirmed_time = datetime(2030, 7, 8, 0, 0, tzinfo=timezone.utc)
    await db.flush()
    notification = await _row(db, player_user, campaign_with_player, confirmed_session)

    sent = await _deliver(notification.id)

    assert sent.emails[0]["when"] == "Sun 7 Jul, 8:00 PM EDT"
    assert "Sun 7 Jul, 8:00 PM" in sent.emails[0]["line"]


def test_the_email_body_carries_the_when_line():
    from app.notifications.email import EmailNotificationBackend

    backend = EmailNotificationBackend()
    cfg = MagicMock(from_address="noreply@test.example")
    with (
        patch.object(backend, "_load_config", return_value=cfg),
        patch.object(backend, "_send") as send,
    ):
        backend.send_notification(
            to_address="priya@example.com",
            subject="[Wayside Table] Session 14 is on",
            line="Session 14 is on",
            url="https://quest.example/sessions/x",
            when="Mon 6 Jul, 8:00 PM BST",
        )
    body = send.call_args.args[2]
    assert "When: Mon 6 Jul, 8:00 PM BST" in body
    assert send.call_args.kwargs["to_override"] == "priya@example.com"


# ── One star, one wish (D161) ─────────────────────────────────────────────────


async def test_completing_a_session_asks_the_players_who_have_not_answered(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    player_client: AsyncClient,
):
    from app.services import session_feedback_service

    answered = User(
        oidc_sub=f"sub-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        email="ines@example.com",
        display_name="Ines",
    )
    db.add(answered)
    await db.flush()
    db.add(
        CampaignMember(
            campaign_id=campaign_with_player.id,
            user_id=answered.id,
            role=MemberRole.player,
        )
    )
    session = Session(
        campaign_id=campaign_with_player.id,
        title="Played",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime.now(timezone.utc) - timedelta(hours=3),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    db.add(
        SessionFeedback(
            session_id=session.id,
            user_id=answered.id,
            dismissed=True,
            signed=False,
        )
    )
    await db.flush()

    rows = await session_feedback_service.notify_asked(db, session)

    # Not the GM (asked nothing about their own game), not Ines (answered).
    assert [(r.user_id, r.kind, r.in_bell) for r in rows] == [
        (player_user.id, "feedback_requested", False)
    ]
    # Home asks; the bell does not.
    body = (await player_client.get(BELL)).json()
    assert body["items"] == []
    assert body["unread"] == 0


async def test_a_session_outside_the_window_asks_nobody(
    db: AsyncSession, campaign_with_player: Campaign, gm_user: User
):
    from app.services import session_feedback_service

    session = Session(
        campaign_id=campaign_with_player.id,
        title="Long ago",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime.now(timezone.utc) - timedelta(days=3),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    assert await session_feedback_service.notify_asked(db, session) == []


async def test_the_gm_marking_it_played_writes_the_ask(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    from app.services import session_service

    session = Session(
        campaign_id=campaign_with_player.id,
        title="Tonight",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.in_progress,
        confirmed_time=datetime.now(timezone.utc) - timedelta(hours=2),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()

    await session_service.complete_session(db, session)

    rows = await _bell_rows(db, NotificationKind.feedback_requested)
    assert [r.user_id for r in rows] == [player_user.id]


async def test_the_ask_goes_by_email_only_to_someone_who_turned_it_on(
    db: AsyncSession,
    same_task_session,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    """Its own sub-row under Sessions, the player's own choice (D161, D232)."""
    await _smtp(db)
    notification = await _row(
        db,
        player_user,
        campaign_with_player,
        confirmed_session,
        NotificationKind.feedback_requested,
    )
    assert (await _deliver(notification.id)).emails == []

    other = await _row(
        db,
        player_user,
        campaign_with_player,
        confirmed_session,
        NotificationKind.feedback_requested,
    )
    # Its own row (D232), not "sessions" — turning session mail on says
    # nothing about the star-and-wish ask any more.
    await notification_settings_service.set_channel(
        db, player_user, "session_feedback", "email", True
    )
    sent = await _deliver(other.id)
    assert sent.emails[0]["line"].endswith("what went well, and what would you change?")
    assert sent.emails[0]["url"].endswith("/dashboard")


# ── The voice channel (D159) ──────────────────────────────────────────────────


async def test_the_gm_sets_the_voice_channel_and_a_player_never_sees_it(
    db: AsyncSession, gm_client: AsyncClient, campaign: Campaign
):
    url = f"/api/campaigns/{campaign.id}"
    response = await gm_client.patch(url, json={"voice_channel_id": "123456789012"})
    assert response.status_code == 200
    assert response.json()["voice_channel_id"] == "123456789012"
    await db.refresh(campaign)
    assert campaign.voice_channel_id == "123456789012"

    assert (
        await gm_client.patch(url, json={"voice_channel_id": "#the-accord"})
    ).status_code == 422

    cleared = await gm_client.patch(url, json={"voice_channel_id": None})
    assert cleared.json()["voice_channel_id"] is None


async def test_a_player_reads_no_voice_channel(
    db: AsyncSession, player_client: AsyncClient, campaign_with_player: Campaign
):
    campaign_with_player.voice_channel_id = "123456789012"
    await db.flush()
    body = (await player_client.get(f"/api/campaigns/{campaign_with_player.id}")).json()
    assert body["voice_channel_id"] is None


# ── What the bot can do ───────────────────────────────────────────────────────

# Captured before the autouse ``quiet_bot_features`` stub replaces it.
_real_fetch = bot_features._fetch


class _Response:
    def __init__(self, status: int, body: dict | None = None) -> None:
        self.status_code = status
        self._body = body or {}

    def json(self):
        return self._body


def _client_answering(response=None, error: Exception | None = None):
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    client.get = AsyncMock(return_value=response, side_effect=error)
    return client


async def test_the_bots_features_are_read_from_identity():
    with patch(
        "httpx.AsyncClient",
        return_value=_client_answering(_Response(200, {"features": ["dm"]})),
    ):
        assert await _real_fetch("http://bot:8080", "k") == frozenset({"dm"})


async def test_an_older_bot_has_no_features():
    with patch("httpx.AsyncClient", return_value=_client_answering(_Response(404))):
        assert await _real_fetch("http://bot:8080", "k") == frozenset()
    with patch(
        "httpx.AsyncClient",
        return_value=_client_answering(_Response(200, {"discord": "ready"})),
    ):
        assert await _real_fetch("http://bot:8080", "k") == frozenset()


async def test_a_bot_that_cannot_be_asked_is_unknown():
    import httpx

    with patch(
        "httpx.AsyncClient",
        return_value=_client_answering(error=httpx.ConnectError("refused")),
    ):
        assert await _real_fetch("http://bot:8080", "k") is None
    with patch("httpx.AsyncClient", return_value=_client_answering(_Response(401))):
        assert await _real_fetch("http://bot:8080", "k") is None


async def test_a_bot_going_away_keeps_what_it_last_said(db: AsyncSession, monkeypatch):
    answers = [frozenset({"dm"}), None]

    async def _then_gone(*_a, **_k):
        return answers.pop(0)

    monkeypatch.setattr(bot_features, "_fetch", _then_gone)
    await _bot(db)
    assert await bot_features.bot_features(db) == frozenset({"dm"})
    # Expire the answer so the bot is asked again, and does not answer.
    for url, (features, _until) in list(bot_features._cache.items()):
        bot_features._cache[url] = (features, 0.0)
    assert await bot_features.bot_features(db) == frozenset({"dm"})


async def test_no_bot_configured_has_no_features(db: AsyncSession):
    assert await bot_features.bot_features(db) == frozenset()
