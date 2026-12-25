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

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app.models.session import AudioProcessingStatus, Session
from app.retention import permanent_deletion_at
from app.services import settings_service
from app.tasks.cleanup_tasks import (
    AUDIO_DELETION_WARNING_LEAD_DAYS,
    _warn_before_audio_deletion_async,
)

# `same_task_session` (patches `app.database.task_session`) is shared via
# conftest.py — see #457.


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


@pytest.mark.parametrize("trashed_days_ago, warned", [(5, 0), (28, 1)])
async def test_the_warning_counts_from_the_configured_grace(
    db,
    campaign,
    confirmed_session,
    same_task_session,
    captured_events,
    trashed_days_ago,
    warned,
):
    """#1600: an administrator's 30-day grace, not the 7-day default."""
    await settings_service.set_setting(
        db, settings_service.KEY_AUDIO_TRASH_RETENTION_DAYS, {"days": 30}
    )
    await _trash_audio(db, confirmed_session, days_ago=trashed_days_ago)

    assert await _warn_before_audio_deletion_async() == warned


async def test_only_gms_are_told_a_recording_is_about_to_go(
    db,
    campaign_with_player,
    gm_user,
    confirmed_session,
    same_task_session,
    captured_events,
):
    """#1600: only a GM can keep it, so players are not told."""
    await _trash_audio(db, confirmed_session, days_ago=5)

    assert await _warn_before_audio_deletion_async() == 1

    assert [r.user_id for r in await _warnings(db)] == [gm_user.id]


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
    db,
    campaign,
    confirmed_session,
    same_task_session,
    captured_events,
    admin_client,
    tmp_path,
    monkeypatch,
):
    """A restored-then-retrashed recording must be warned about again.

    The failure a plain boolean would have: it is marked warned forever, so the
    second trip to the trash is silent — and that trip is the one that ends in
    deletion.
    """
    campaign.guild_id = "guild-1"
    campaign.notification_channel_id = "channel-1"
    await _trash_audio(db, confirmed_session, days_ago=5)
    monkeypatch.setattr("app.config.settings.audio_temp_dir", str(tmp_path))
    folder = tmp_path / str(confirmed_session.id)
    folder.mkdir()
    (folder / "1.wav").write_bytes(b"RIFF")
    confirmed_session.audio_file_path = str(folder)
    await db.commit()
    await _warn_before_audio_deletion_async()

    # Admin restores it, then it is trashed again later.
    restored = await admin_client.post(
        f"/api/admin/sessions/{confirmed_session.id}/audio/restore"
    )
    assert restored.status_code == 200, restored.text
    await db.refresh(confirmed_session)
    assert confirmed_session.audio_trashed_at is None
    assert confirmed_session.audio_deletion_warned_at is None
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


# ── A transcript in the bin is warned about too (#680) ───────────────────────
#
# Same task, same lead, same people. The differences are the two the issue's
# fix asked for: nothing new goes to Discord for a transcript, and a session
# whose recording and transcript are both due gets one warning naming both.


async def _bin_transcript(db, campaign, session, *, days_ago: int):
    """An old transcript, in the bin since *days_ago*, under a one-month window."""
    now = datetime.now(timezone.utc)
    campaign.transcript_retention_mode = "retain_months"
    campaign.transcript_retention_months = 1
    session.transcript = "[00:00:01] Dana: The lantern gutters."
    session.audio_processed_at = now - timedelta(days=100)
    session.transcript_updated_at = now - timedelta(days=100)
    session.transcript_trashed_at = now - timedelta(days=days_ago)
    await db.commit()


async def _warnings(db):
    from sqlalchemy import select

    from app.models.notification import Notification, NotificationKind

    rows = await db.execute(
        select(Notification).where(
            Notification.kind == NotificationKind.audio_deletion_pending.value
        )
    )
    return list(rows.scalars().all())


async def _sentence(db, row, reader):
    from app.services import notification_service

    return (await notification_service.render(db, row, reader)).what


async def test_a_binned_transcript_is_warned_about_once_and_to_the_gms_only(
    db,
    campaign_with_player,
    gm_user,
    player_user,
    confirmed_session,
    same_task_session,
    captured_events,
):
    campaign = campaign_with_player
    # Discord is wired, and still nothing goes there: the channel post is the
    # recording's alone.
    campaign.guild_id = "guild-1"
    campaign.notification_channel_id = "channel-1"
    confirmed_session.number = 12
    await _bin_transcript(db, campaign, confirmed_session, days_ago=5)

    assert await _warn_before_audio_deletion_async() == 1
    assert await _warn_before_audio_deletion_async() == 0

    rows = await _warnings(db)
    assert [r.user_id for r in rows] == [gm_user.id]  # never the player
    assert rows[0].subject_id == confirmed_session.id
    assert captured_events == []
    await db.refresh(confirmed_session)
    assert confirmed_session.transcript_deletion_warned_at is not None
    # The recording was not warned about: there is none in the bin.
    assert confirmed_session.audio_deletion_warned_at is None
    assert (
        await _sentence(db, rows[0], gm_user)
        == "Wayside Table will delete Session 12's transcript soon"
    )


async def test_a_binned_transcript_with_time_left_is_not_warned_about_yet(
    db, campaign, confirmed_session, same_task_session, captured_events
):
    await _bin_transcript(db, campaign, confirmed_session, days_ago=0)

    assert await _warn_before_audio_deletion_async() == 0
    assert await _warnings(db) == []
    await db.refresh(confirmed_session)
    assert confirmed_session.transcript_deletion_warned_at is None


async def test_a_recording_and_a_transcript_due_together_are_one_warning(
    db, campaign, gm_user, confirmed_session, same_task_session, captured_events
):
    confirmed_session.number = 12
    await _trash_audio(db, confirmed_session, days_ago=5, failed=False)
    await _bin_transcript(db, campaign, confirmed_session, days_ago=5)

    assert await _warn_before_audio_deletion_async() == 1

    rows = await _warnings(db)
    assert len(rows) == 1
    assert (
        await _sentence(db, rows[0], gm_user)
        == "Wayside Table will delete Session 12's recording and transcript soon"
    )
    await db.refresh(confirmed_session)
    assert confirmed_session.audio_deletion_warned_at is not None
    assert confirmed_session.transcript_deletion_warned_at is not None
    # Neither is announced again tomorrow.
    assert await _warn_before_audio_deletion_async() == 0
    assert len(await _warnings(db)) == 1


async def test_a_recording_alone_still_reads_as_it_always_did(
    db, campaign, gm_user, confirmed_session, same_task_session, captured_events
):
    confirmed_session.number = 12
    await _trash_audio(db, confirmed_session, days_ago=5)

    assert await _warn_before_audio_deletion_async() == 1

    (row,) = await _warnings(db)
    assert (
        await _sentence(db, row, gm_user)
        == "Wayside Table will delete Session 12's recording soon"
    )


async def test_a_transcript_the_window_no_longer_reaches_is_not_warned_about(
    db, campaign, confirmed_session, same_task_session, captured_events
):
    """The GM put the window back. The sweep will let this one out of the bin,
    so "will be deleted soon" would be untrue — and the marker stays unset."""
    await _bin_transcript(db, campaign, confirmed_session, days_ago=5)
    campaign.transcript_retention_mode = "retain_indefinitely"
    await db.commit()

    assert await _warn_before_audio_deletion_async() == 0
    assert await _warnings(db) == []
    await db.refresh(confirmed_session)
    assert confirmed_session.transcript_deletion_warned_at is None


async def test_a_binned_transcript_in_a_trashed_campaign_is_not_warned_about(
    db, campaign, confirmed_session, same_task_session, captured_events
):
    """The sweep leaves a trashed campaign's transcripts alone (#405), so
    nothing is about to be deleted — and the marker is left for the day the
    campaign is restored."""
    await _bin_transcript(db, campaign, confirmed_session, days_ago=5)
    campaign.deleted_at = datetime.now(timezone.utc)
    await db.commit()

    assert await _warn_before_audio_deletion_async() == 0
    await db.refresh(confirmed_session)
    assert confirmed_session.transcript_deletion_warned_at is None


async def test_restoring_the_transcript_re_arms_its_warning(
    db, campaign, confirmed_session, same_task_session, captured_events, gm_client
):
    await _bin_transcript(db, campaign, confirmed_session, days_ago=5)
    assert await _warn_before_audio_deletion_async() == 1

    restored = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/transcript/restore"
    )
    assert restored.status_code == 200
    # ...and the window, unchanged, bins it again later.
    await _bin_transcript(db, campaign, confirmed_session, days_ago=5)

    assert await _warn_before_audio_deletion_async() == 1
    assert len(await _warnings(db)) == 2


def test_the_transcripts_countdown_and_the_sweep_agree():
    """The same one-helper rule as the recording's, on the same grace."""
    from app.retention import transcript_permanent_deletion_at

    binned_at = datetime(2026, 5, 2, 12, 0, tzinfo=timezone.utc)
    session = Session(transcript="words", transcript_trashed_at=binned_at)

    assert transcript_permanent_deletion_at(session, 7) == binned_at + timedelta(days=7)
    assert transcript_permanent_deletion_at(Session(transcript="words"), 7) is None
