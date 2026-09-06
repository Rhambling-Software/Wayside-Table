"""Archiving a campaign makes it go quiet — and only quiet (#479).

Two halves, and the second is the one that matters.

The first half is the bug: `is_archived` existed only in the model, the schemas
and two guards in `campaign_service`, so every scheduled task treated an
archived campaign as fully live. An archived campaign with an active recurring
series kept materialising confirmed sessions 28 days out, every hour, and the
reminder poller then correctly reminded a group that had stopped playing about
every one of them.

The second half is the failure mode of the obvious fix. `get_live_campaign` is
the resolver eleven scheduled call sites share, and most of them are not
notifications. Folding "archived" into it would silence the pings *and* stop
`process_audio` attributing speakers, stop `generate_journal_entry` ever writing
an entry, and stop `warn_before_audio_deletion` warning — while retention went
on deleting an archived campaign's only copy of a session. That trades an
annoyance for silent data loss, so those three get a test each here, alongside
the five suppressions, and they are the tests to read first if this file ever
goes red.

The recap-email half of the suppression lives in `test_recap_email.py`, with the
SMTP harness it needs.
"""

import ast
import inspect
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.session_at_risk_notified import SessionAtRiskNotified
from app.models.session_note import NoteVisibility, SessionNote
from app.models.session_reminder_sent import SessionReminderSent
from app.models.session_series import SeriesCadence
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.models.user_availability import UserAbsence
from app.providers.llm import LLMConfig
from app.schemas.series import SeriesCreate
from app.services import campaign_service, series_service


# ── Harness ───────────────────────────────────────────────────────────────────


@asynccontextmanager
async def _yield_db(db: AsyncSession):
    """The task's own session would not see this test's rows — see #457."""
    yield db


@pytest.fixture
def same_task_session(db: AsyncSession):
    with patch("app.database.task_session", lambda: _yield_db(db)):
        yield


async def _archive(db: AsyncSession, campaign: Campaign) -> None:
    campaign.is_archived = True
    campaign.archived_at = datetime.now(timezone.utc)
    await db.flush()


async def _member(db: AsyncSession, campaign: Campaign, name: str) -> User:
    user = User(
        oidc_sub=f"{name}-{datetime.now().timestamp()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
        timezone="UTC",
    )
    db.add(user)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=campaign.id, user_id=user.id, role=MemberRole.player)
    )
    await db.flush()
    return user


async def _count_sessions(db: AsyncSession, campaign: Campaign) -> int:
    return await db.scalar(
        select(func.count())
        .select_from(Session)
        .where(Session.campaign_id == campaign.id)
    )


# ── 1. Materialisation: the root of the bug ───────────────────────────────────


async def _weekly_series(db: AsyncSession, campaign: Campaign, gm_user: User):
    today = date.today()
    return await series_service.create_series(
        db,
        campaign.id,
        gm_user,
        SeriesCreate(
            cadence=SeriesCadence.weekly,
            weekday=today.weekday(),
            time_of_day=time(19, 0),
            start_date=today,
            default_duration_minutes=180,
            title_template="Weekly Game",
        ),
    )


async def _materialize(db: AsyncSession) -> None:
    from app.tasks.reminder_tasks import _materialize_session_series_async

    with patch("app.database.task_session", lambda: _yield_db(db)):
        await _materialize_session_series_async()


async def test_an_archived_campaigns_series_stops_materialising(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The hourly Beat task is where the sessions being reminded about came from."""
    await _weekly_series(db, campaign, gm_user)
    await _archive(db, campaign)

    await _materialize(db)

    assert await _count_sessions(db, campaign) == 0


async def test_un_archiving_resumes_materialisation(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Archiving suppresses; it does not deactivate the series.

    Seeded with the archived run first so the second run is the only thing that
    could have created these rows — otherwise the assertion passes whether or
    not restore does anything.
    """
    series = await _weekly_series(db, campaign, gm_user)
    await _archive(db, campaign)
    await _materialize(db)
    assert await _count_sessions(db, campaign) == 0

    await campaign_service.restore_campaign(db, campaign)
    await _materialize(db)

    # Today, +7, +14, +21, +28 all fall inside the 28-day rolling window.
    assert await _count_sessions(db, campaign) == 5
    assert series.active is True


async def test_a_trashed_campaigns_series_stops_materialising_too(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Same query, same argument: a campaign queued for permanent deletion
    (#405) has even less business growing new sessions, and the old code
    materialised into it happily because it only read the campaign for a
    timezone."""
    await _weekly_series(db, campaign, gm_user)
    campaign.deleted_at = datetime.now(timezone.utc)
    await db.flush()

    await _materialize(db)

    assert await _count_sessions(db, campaign) == 0


# ── 2. The five outbound sites go quiet ───────────────────────────────────────


async def test_a_session_reminder_is_not_sent_for_an_archived_campaign(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Sessions already materialised before the archive stop being announced.

    Two campaigns in one poll rather than two polls over one campaign: the
    poller claims each delivery with a unique row, and a second run over an
    already-claimed reminder takes the IntegrityError path, which rolls the
    *test* transaction back and takes the archived campaign's rows with it. The
    live campaign is the control either way — without one, a poller broken in
    any other way would satisfy the archived assertion.
    """
    from app.tasks.reminder_tasks import _poll_session_reminders_async

    now = datetime.now(timezone.utc)
    still_playing = Campaign(
        name="Still Playing",
        discord_webhook_url="https://discord.com/api/webhooks/2/tok",
        reminder_offsets_minutes=[60],
    )
    db.add(still_playing)
    await db.flush()
    campaign.discord_webhook_url = "https://discord.com/api/webhooks/1/tok"
    campaign.reminder_offsets_minutes = [60]
    await _archive(db, campaign)

    for owner, title in ((still_playing, "Announced"), (campaign, "Gone Quiet")):
        db.add(
            Session(
                campaign_id=owner.id,
                title=title,
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.confirmed,
                confirmed_time=now + timedelta(minutes=60, seconds=-10),
                created_by=gm_user.id,
            )
        )
    await db.flush()
    quiet = await db.scalar(select(Session).where(Session.title == "Gone Quiet"))

    backend = MagicMock()
    with patch("app.database.task_session", lambda: _yield_db(db)), patch(
        "app.tasks.reminder_tasks._BACKENDS", [backend]
    ):
        await _poll_session_reminders_async()

    assert backend.send_reminder.call_count == 1, "archived campaign still posted"
    assert backend.send_reminder.call_args.kwargs["session_title"] == "Announced"
    claimed = await db.scalar(
        select(func.count())
        .select_from(SessionReminderSent)
        .where(SessionReminderSent.session_id == quiet.id)
    )
    assert claimed == 0, (
        "the suppression must come before the claim, or un-archiving inside "
        "the window would find the reminder already marked as sent"
    )


async def test_an_at_risk_warning_is_not_sent_for_an_archived_campaign(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.tasks.reminder_tasks import _poll_session_at_risk_async

    when = datetime.now(timezone.utc) + timedelta(days=2)
    campaign.guild_id = "777666555444333222"
    campaign.notification_channel_id = "999888777666555444"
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
    await db.flush()
    absent = await _member(db, campaign, "Absent")
    await _member(db, campaign, "Present")
    db.add(UserAbsence(user_id=absent.id, start_date=when.date(), end_date=when.date()))
    await _archive(db, campaign)

    with patch("app.database.task_session", lambda: _yield_db(db)), patch(
        "app.tasks.reminder_tasks.publish_bot_event"
    ) as mock_publish:
        await _poll_session_at_risk_async()

    mock_publish.assert_not_called()
    markers = await db.scalar(
        select(func.count())
        .select_from(SessionAtRiskNotified)
        .where(SessionAtRiskNotified.session_id == session.id)
    )
    assert markers == 0


async def test_the_vote_nudge_is_not_sent_for_an_archived_campaign(
    db: AsyncSession, campaign_with_player: Campaign, player_user: User
):
    """The three-day nudge at vote-mode non-responders — the one vote
    notification that fires with nobody in the loop."""
    from app.tasks.reminder_tasks import _send_vote_nonresponders_reminder_async

    campaign_with_player.guild_id = "guild-123"
    campaign_with_player.notification_channel_id = "channel-123"
    now = datetime.now(timezone.utc)
    session = Session(
        campaign_id=campaign_with_player.id,
        title="Nobody Voted",
        scheduling_mode=SchedulingMode.vote,
        status=SessionStatus.proposed,
        created_by=player_user.id,
        created_at=now - timedelta(days=4),
    )
    db.add(session)
    await db.flush()
    db.add(TimeSlot(session_id=session.id, proposed_time=now + timedelta(days=7)))
    await db.flush()
    await _archive(db, campaign_with_player)

    with patch("app.database.task_session", lambda: _yield_db(db)), patch(
        "app.tasks.reminder_tasks._post_bot_notification"
    ) as mock_post, patch("app.tasks.reminder_tasks.publish_bot_event") as mock_publish:
        sent = await _send_vote_nonresponders_reminder_async(str(session.id))

    assert sent is False
    mock_post.assert_not_called()
    mock_publish.assert_not_called()
    assert session.vote_reminder_sent_at is None, (
        "the nudge must not be marked as spent, so un-archiving inside the "
        "vote's life leaves it still available to send"
    )


async def test_the_attendance_post_is_not_sent_for_an_archived_campaign(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    """The session still completes — it just completes quietly.

    Auto-complete does two things: advance the status, and post the attendance
    summary. Only the second is a notification, so only the second stops.
    """
    from app.tasks.reminder_tasks import _auto_complete_sessions_async

    campaign.guild_id = "guild-123"
    campaign.notification_channel_id = "channel-123"
    now = datetime.now(timezone.utc)
    session = Session(
        campaign_id=campaign.id,
        title="Finished Quietly",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.in_progress,
        confirmed_time=now - timedelta(hours=4),
        end_time=now - timedelta(minutes=5),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    await _archive(db, campaign)

    with patch("app.tasks.reminder_tasks.send_session_completed") as mock_completed:
        await _auto_complete_sessions_async()

    assert session.status == SessionStatus.completed
    mock_completed.delay.assert_not_called()


# ── 3. What must NOT stop — the failure mode of the obvious fix ───────────────


async def test_audio_processing_still_resolves_an_archived_campaign(
    db: AsyncSession, campaign: Campaign
):
    """`process_audio` needs the campaign for speaker attribution and the
    system-prompt context. A whole recording is needed to run the task, so what
    is asserted is the seam it depends on plus the shape of the mistake: the
    suppression predicate must not appear anywhere in its body."""
    from app.tasks import reminder_tasks

    await _archive(db, campaign)

    resolved = await campaign_service.get_live_campaign(db, campaign.id)
    assert resolved is not None, (
        "suppression folded into get_live_campaign would strip an archived "
        "campaign's transcript of its speaker and campaign context"
    )
    assert resolved.name == campaign.name

    body = ast.dump(ast.parse(inspect.getsource(reminder_tasks.process_audio)))
    assert "_archived_so_stays_quiet" not in body
    assert "campaign_accepts_outbound" not in body


async def test_the_journal_entry_is_still_written_for_an_archived_campaign(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    """The entry is written into the campaign, not sent out of it — an archived
    campaign stays fully readable, so it still gets one."""
    from app.tasks.reminder_tasks import _generate_journal_entry_async

    campaign.journal_entry_enabled = True
    session = Session(
        campaign_id=campaign.id,
        title="Last Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        summary="The party finally crossed the river.",
    )
    db.add(session)
    await db.flush()
    await _archive(db, campaign)

    cfg = LLMConfig(
        endpoint_url="https://api.openai.com/v1/chat/completions",
        api_key="test-key",
        model="gpt-4o-mini",
        context_tokens=128_000,
        provider="",
    )
    with patch(
        "app.services.settings_service.get_llm_config",
        new=AsyncMock(return_value=cfg),
    ), patch(
        "app.services.audio_service.generate_structured_text",
        new=AsyncMock(return_value="They crossed the river at dusk."),
    ):
        await _generate_journal_entry_async(str(session.id))

    note = await db.scalar(
        select(SessionNote).where(
            SessionNote.session_id == session.id,
            SessionNote.visibility == NoteVisibility.public,
        )
    )
    assert note is not None, "an archived campaign silently lost its journal entry"
    assert note.content == "They crossed the river at dusk."


async def test_the_audio_deletion_warning_still_fires_for_an_archived_campaign(
    db: AsyncSession, campaign: Campaign, confirmed_session: Session, same_task_session
):
    """Retention deletes an archived campaign's recordings on the same schedule
    as anyone else's (#402), so the warning matters *more* when nobody is
    looking at the campaign, not less."""
    from app.tasks.reminder_tasks import _warn_before_audio_deletion_async

    campaign.guild_id = "guild-1"
    campaign.notification_channel_id = "channel-1"
    confirmed_session.audio_processing_status = AudioProcessingStatus.trashed
    confirmed_session.audio_trashed_at = datetime.now(timezone.utc) - timedelta(days=5)
    confirmed_session.audio_file_path = "/tmp/questboard-audio-test/only-copy"
    confirmed_session.audio_processing_error = "Whisper endpoint unreachable."
    await _archive(db, campaign)

    events: list[dict] = []

    async def _capture(payload):
        events.append(payload)

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async",
        new=AsyncMock(side_effect=_capture),
    ):
        sent = await _warn_before_audio_deletion_async()

    assert sent == 1
    assert len(events) == 1
    assert events[0]["event_type"] == "audio_deletion_pending"
    assert events[0]["channel_id"] == "channel-1"


# ── 4. The predicate itself ───────────────────────────────────────────────────


async def test_the_predicate_is_separate_from_liveness(
    db: AsyncSession, campaign: Campaign
):
    """Two states, two questions. A trashed campaign is invisible to everyone,
    so a blanket filter is right; an archived one stays fully readable, so only
    its outbound behaviour changes."""
    assert campaign_service.campaign_accepts_outbound(campaign) is True

    await _archive(db, campaign)

    assert campaign_service.campaign_accepts_outbound(campaign) is False
    assert await campaign_service.get_live_campaign(db, campaign.id) is not None


async def test_archiving_reports_how_many_future_sessions_go_quiet(
    db: AsyncSession, campaign: Campaign, gm_user: User, gm_client
):
    """Warn, do not refuse (#479): the sessions survive the archive, and the
    response says how many of them just stopped being announced."""
    now = datetime.now(timezone.utc)
    for offset, status_ in (
        (timedelta(days=3), SessionStatus.confirmed),
        (timedelta(days=10), SessionStatus.confirmed),
        (timedelta(days=-3), SessionStatus.completed),
    ):
        db.add(
            Session(
                campaign_id=campaign.id,
                title=f"Session {offset.days}",
                scheduling_mode=SchedulingMode.direct,
                status=status_,
                confirmed_time=now + offset,
                created_by=gm_user.id,
            )
        )
    await db.flush()

    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/archive")

    assert resp.status_code == 200
    body = resp.json()
    assert body["is_archived"] is True
    assert body["silenced_future_sessions"] == 2
    # Warned about, not deleted.
    assert await _count_sessions(db, campaign) == 3


@patch("app.tasks.reminder_tasks.send_vote_notification")
async def test_a_vote_someone_casts_is_still_announced(
    mock_task,
    db: AsyncSession,
    campaign: Campaign,
    vote_session: Session,
    gm_client,
):
    """The line is *unprompted*, not *Discord-facing*.

    A player casting a vote, a GM revealing a card, a session someone cancels by
    hand — those have a human in the loop and still say what they were asked to
    say, because swallowing a button press is a worse bug than the one #479
    fixes. Recorded as a test so that widening the suppression to every
    Discord-facing path stays a deliberate decision rather than a tidy-up.
    """
    calls: list[dict] = []
    mock_task.delay = lambda *a, **kw: calls.append(kw)
    campaign.vote_notification_mode = "each_vote"
    campaign.discord_webhook_url = "https://discord.com/api/webhooks/1/tok"
    await _archive(db, campaign)
    slot = await db.scalar(
        select(TimeSlot).where(TimeSlot.session_id == vote_session.id)
    )

    resp = await gm_client.put(
        f"/api/sessions/{vote_session.id}/timeslots/{slot.id}/vote",
        json={"availability": "yes"},
    )

    assert resp.status_code == 200
    assert len(calls) == 1
