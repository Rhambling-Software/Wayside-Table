"""A recording is never removed without warning first (#402).

The scenario the issue is built on: a Whisper endpoint is briefly misconfigured,
Friday's session fails transcription, and the GM heads into a week off. Because
transcription never succeeded there is no transcript either — the audio is the
only copy of anything for that session — and retention removes it while nobody
is looking.

#427 already bought time: every mode reaches deletion through the trash, so a
failed session's audio survives its retention window *plus* a floored 7-day
grace. What it did not add is anyone telling the GM. The countdown existed only
on the admin recordings page, which is exactly where a GM on holiday is not.
"""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session import AudioProcessingStatus, Session
from app.retention import permanent_deletion_at
from app.tasks.reminder_tasks import (
    AUDIO_DELETION_WARNING_LEAD_DAYS,
    _warn_before_audio_deletion_async,
)


@asynccontextmanager
async def _same_task_session(db: AsyncSession):
    """The task's own session would not see fixture rows — see #457."""
    yield db


@pytest.fixture
def same_task_session(db: AsyncSession):
    with patch("app.database.task_session", lambda: _same_task_session(db)):
        yield


@pytest.fixture
def captured_events():
    """Collect what would have gone to the bot."""
    events: list[dict] = []

    async def _capture(payload):
        events.append(payload)

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async",
        new=AsyncMock(side_effect=_capture),
    ):
        yield events


async def _trash_audio(db, session, *, days_ago: int, failed: bool = True):
    session.audio_processing_status = AudioProcessingStatus.trashed
    session.audio_trashed_at = datetime.now(timezone.utc) - timedelta(days=days_ago)
    session.audio_file_path = "/tmp/questboard-audio-test/only-copy"
    if failed:
        session.audio_processing_error = "Whisper endpoint unreachable."
    await db.commit()


# ── The warning ───────────────────────────────────────────────────────────────


async def test_a_failed_recording_is_warned_about_before_it_is_deleted(
    db, campaign, confirmed_session, same_task_session, captured_events
):
    """The issue's scenario, at the point where the warning must fire."""
    campaign.guild_id = "guild-1"
    campaign.notification_channel_id = "channel-1"
    # Default grace is 7 days; trashed 5 days ago lands inside the 3-day lead.
    await _trash_audio(db, confirmed_session, days_ago=5)

    sent = await _warn_before_audio_deletion_async()

    assert sent == 1
    assert len(captured_events) == 1
    event = captured_events[0]
    assert event["event_type"] == "audio_deletion_pending"
    assert event["guild_id"] == "guild-1"
    # The GM is told *when*, not merely that something will happen.
    assert event["extra"]["deletion_at"]
    # And that this one has no transcript to fall back on.
    assert event["extra"]["processing_failed"] is True


async def test_a_recording_with_time_left_is_not_warned_about_yet(
    db, campaign, confirmed_session, same_task_session, captured_events
):
    """Warning on day one would make the message background noise."""
    campaign.guild_id = "guild-1"
    campaign.notification_channel_id = "channel-1"
    await _trash_audio(db, confirmed_session, days_ago=0)

    sent = await _warn_before_audio_deletion_async()

    assert sent == 0
    assert captured_events == []


async def test_the_warning_is_sent_once_not_every_day(
    db, campaign, confirmed_session, same_task_session, captured_events
):
    """The task runs daily. A daily warning is one a GM learns to ignore."""
    campaign.guild_id = "guild-1"
    campaign.notification_channel_id = "channel-1"
    await _trash_audio(db, confirmed_session, days_ago=5)

    assert await _warn_before_audio_deletion_async() == 1
    assert await _warn_before_audio_deletion_async() == 0

    assert len(captured_events) == 1
    await db.refresh(confirmed_session)
    assert confirmed_session.audio_deletion_warned_at is not None


async def test_restoring_the_audio_re_arms_the_warning(
    db, campaign, confirmed_session, same_task_session, captured_events, gm_client
):
    """A restored-then-retrashed recording must be warned about again.

    The failure a plain boolean would have: it is marked warned forever, so the
    second trip to the trash is silent — and that trip is the one that ends in
    deletion.
    """
    campaign.guild_id = "guild-1"
    campaign.notification_channel_id = "channel-1"
    await _trash_audio(db, confirmed_session, days_ago=5)
    await _warn_before_audio_deletion_async()

    # Admin restores it, then it is trashed again later.
    confirmed_session.audio_processing_status = AudioProcessingStatus.ready
    confirmed_session.audio_trashed_at = None
    confirmed_session.audio_deletion_warned_at = None
    await db.commit()
    await _trash_audio(db, confirmed_session, days_ago=5)

    sent = await _warn_before_audio_deletion_async()

    assert sent == 1
    assert len(captured_events) == 2


async def test_a_campaign_with_no_discord_still_advances_the_marker(
    db, campaign, confirmed_session, same_task_session, captured_events
):
    """Nowhere to send it is not a reason to retry forever.

    The countdown on the session page is the fallback; re-attempting daily
    against a campaign that cannot be reached would just churn.
    """
    campaign.guild_id = None
    campaign.notification_channel_id = None
    await _trash_audio(db, confirmed_session, days_ago=5)

    sent = await _warn_before_audio_deletion_async()

    assert sent == 1
    assert captured_events == []
    await db.refresh(confirmed_session)
    assert confirmed_session.audio_deletion_warned_at is not None


async def test_audio_that_is_not_in_the_trash_is_never_warned_about(
    db, campaign, confirmed_session, same_task_session, captured_events
):
    """Only a countdown that is actually running has anything to announce."""
    campaign.guild_id = "guild-1"
    campaign.notification_channel_id = "channel-1"
    confirmed_session.audio_processing_status = AudioProcessingStatus.ready
    confirmed_session.audio_file_path = "/tmp/questboard-audio-test/live"
    await db.commit()

    assert await _warn_before_audio_deletion_async() == 0
    assert captured_events == []


# ── The countdown the GM can see ──────────────────────────────────────────────


async def test_the_session_page_shows_when_the_recording_will_be_deleted(
    gm_client, db, confirmed_session
):
    """It existed only on the admin recordings page (#402).

    Noticing therefore required knowing to go and look somewhere a GM has no
    particular reason to visit.
    """
    await _trash_audio(db, confirmed_session, days_ago=1)

    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}")

    assert r.status_code == 200
    assert r.json()["audio_permanent_deletion_at"] is not None


async def test_no_countdown_is_shown_when_nothing_is_pending(
    gm_client, db, confirmed_session
):
    """Null means "no deadline", which must not render as an imminent one."""
    confirmed_session.audio_processing_status = AudioProcessingStatus.ready
    await db.commit()

    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}")

    assert r.status_code == 200
    assert r.json()["audio_permanent_deletion_at"] is None


# ── The shared deadline ───────────────────────────────────────────────────────


def test_the_countdown_and_the_sweep_agree():
    """One helper, because a wrong countdown is worse than none.

    The arithmetic was inline in the admin router and derived from the other
    direction in the sweeper. A third copy in the warning task is how the date
    a GM is shown drifts away from the moment the audio actually goes — and
    that date gets believed.
    """
    trashed_at = datetime(2026, 5, 2, 12, 0, tzinfo=timezone.utc)
    session = Session(
        audio_processing_status=AudioProcessingStatus.trashed,
        audio_trashed_at=trashed_at,
    )

    assert permanent_deletion_at(session, 7) == trashed_at + timedelta(days=7)


def test_an_untrashed_session_has_no_deadline():
    session = Session(audio_processing_status=AudioProcessingStatus.ready)
    assert permanent_deletion_at(session, 7) is None


def test_a_trashed_session_with_no_timestamp_has_no_deadline():
    """An older row. "Unknown" must read as no countdown, never as due now."""
    session = Session(
        audio_processing_status=AudioProcessingStatus.trashed, audio_trashed_at=None
    )
    assert permanent_deletion_at(session, 7) is None


def test_the_lead_time_is_shorter_than_the_grace_it_warns_within():
    """A lead longer than the grace would warn about everything immediately,
    which is the same as not warning at all."""
    from app.services.settings_service import _MIN_AUDIO_TRASH_RETENTION_DAYS

    assert AUDIO_DELETION_WARNING_LEAD_DAYS < _MIN_AUDIO_TRASH_RETENTION_DAYS
