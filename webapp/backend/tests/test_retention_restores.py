"""What was restored stays, what is deleted was warned about, and nothing is
left behind (#1588, #1589, #1590).

Every nightly clean-up selects and then destroys, so "restored in between" is
simulated by saving the restore at the moment the clean-up asks for the row's
lock: :func:`restored_at_the_last_moment`.
"""

import os
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError

from app import retention
from app.config import settings
from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.map import Atlas
from app.models.notification import Notification, NotificationKind
from app.models.room_recording import RoomRecordingPart
from app.models.session import AudioProcessingStatus, Session
from app.services import audio_files, campaign_service, settings_service, trash_service
from app.tasks.reminder_tasks import (
    _enforce_retention_async,
    _purge_trashed_campaigns_async,
    _purge_trashed_lore_entries_async,
    _purge_trashed_maps_async,
    _reconcile_audio_directories_async,
    _warn_before_audio_deletion_async,
)
from tests.test_retention import _cleanup, _seed_campaign

NOW = datetime.now(timezone.utc)


def ago(days: float) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


@pytest.fixture(autouse=True)
def audio_root(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "audio_temp_dir", str(tmp_path))
    return tmp_path


@pytest.fixture(autouse=True)
def bot_events(monkeypatch):
    sent = AsyncMock()
    monkeypatch.setattr("app.services.bot_pubsub.publish_bot_event_async", sent)
    return sent


@pytest.fixture
def restored_at_the_last_moment(monkeypatch):
    """Save *values* to the row just before the clean-up locks it."""

    def arrange(model, **values):
        real = trash_service.lock_row

        async def lock_row(db, locked_model, row_id):
            if locked_model is model:
                await db.execute(
                    update(model)
                    .where(model.id == row_id)
                    .values(**values)
                    .execution_options(synchronize_session=False)
                )
            return await real(db, locked_model, row_id)

        monkeypatch.setattr(trash_service, "lock_row", lock_row)

    return arrange


def record(root, name, *, age_days: float = 30):
    """A recording directory whose file was last written *age_days* ago."""
    directory = root / name
    directory.mkdir(parents=True)
    wav = directory / "123.wav"
    wav.write_bytes(b"\x00" * 32)
    then = ago(age_days).timestamp()
    os.utime(wav, (then, then))
    os.utime(directory, (then, then))
    return directory


async def trash(db, session, root, *, days_ago=30, warned_days_ago=5, **values):
    """Put *session*'s audio in the trash, on disk as well."""
    directory = root / str(session.id)
    if not directory.exists():
        record(root, str(session.id), age_days=days_ago + 1)
    session.audio_file_path = str(directory)
    session.audio_processing_status = AudioProcessingStatus.trashed
    session.audio_trashed_at = ago(days_ago)
    session.audio_deletion_warned_at = (
        None if warned_days_ago is None else ago(warned_days_ago)
    )
    for key, value in values.items():
        setattr(session, key, value)
    await db.flush()
    return directory


async def part(db, session, *, days_ago: float, seq=1, closed=True, **values):
    fields = {
        "kind": "mic",
        "content_type": "audio/webm",
        "created_at": ago(days_ago),
        "closed_at": ago(days_ago) if closed else None,
        **values,
    }
    row = RoomRecordingPart(session_id=session.id, seq=seq, **fields)
    db.add(row)
    await db.flush()
    return row


async def parts_left(db, session) -> int:
    return await db.scalar(
        select(func.count())
        .select_from(RoomRecordingPart)
        .where(RoomRecordingPart.session_id == session.id)
    )


async def warnings(db) -> int:
    return await db.scalar(
        select(func.count())
        .select_from(Notification)
        .where(Notification.kind == NotificationKind.audio_deletion_pending)
    )


# ── A restore wins (#1588) ────────────────────────────────────────────────────


async def test_the_lock_is_a_real_one(engine):
    async with AsyncSessionLocal() as db:
        user, campaign = await _seed_campaign(db)
        await db.commit()
    try:
        async with AsyncSessionLocal() as first, AsyncSessionLocal() as second:
            assert await trash_service.lock_row(first, Campaign, campaign.id)
            with pytest.raises(DBAPIError):
                await second.execute(
                    select(Campaign.id)
                    .where(Campaign.id == campaign.id)
                    .with_for_update(nowait=True)
                )
    finally:
        await _cleanup(campaign.id, user.id)


async def test_a_campaign_restored_at_the_last_moment_is_kept(
    db, campaign, same_task_session, restored_at_the_last_moment, monkeypatch
):
    # The task ends its transaction here, which would undo this test's rows.
    monkeypatch.setattr(db, "rollback", AsyncMock())
    campaign.deleted_at = ago(90)
    await db.flush()
    restored_at_the_last_moment(Campaign, deleted_at=None)

    counts = await _purge_trashed_campaigns_async()

    assert counts["purged"] == 0
    assert await db.scalar(select(Campaign.id).where(Campaign.id == campaign.id))


async def test_a_page_restored_at_the_last_moment_is_kept(
    db, campaign, same_task_session, restored_at_the_last_moment
):
    page = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Marek",
        body="Guards the gate.",
        deleted_at=ago(90),
    )
    db.add(page)
    await db.flush()
    restored_at_the_last_moment(LoreEntry, deleted_at=None)

    counts = await _purge_trashed_lore_entries_async()

    assert counts == {"considered": 1, "purged": 0}
    assert await db.scalar(select(LoreEntry.id).where(LoreEntry.id == page.id))


async def test_an_atlas_restored_at_the_last_moment_is_kept(
    db, campaign, same_task_session, restored_at_the_last_moment
):
    atlas = Atlas(campaign_id=campaign.id, name="The Reach", deleted_at=ago(90))
    db.add(atlas)
    await db.flush()
    restored_at_the_last_moment(Atlas, deleted_at=None)

    assert (await _purge_trashed_maps_async())["atlases"] == 0
    assert await db.scalar(select(Atlas.id).where(Atlas.id == atlas.id))


async def test_audio_restored_at_the_last_moment_keeps_its_files(
    db, confirmed_session, audio_root, same_task_session, restored_at_the_last_moment
):
    directory = await trash(db, confirmed_session, audio_root)
    restored_at_the_last_moment(
        Session,
        audio_processing_status=AudioProcessingStatus.failed,
        audio_received_at=ago(0),
        audio_trashed_at=None,
    )

    await _enforce_retention_async()

    assert directory.exists()
    await db.refresh(confirmed_session, ["audio_processing_status"])
    assert confirmed_session.audio_processing_status == AudioProcessingStatus.failed


async def test_a_transcript_restored_at_the_last_moment_is_kept(
    db, campaign, confirmed_session, same_task_session, restored_at_the_last_moment
):
    campaign.transcript_retention_mode = "retain_months"
    campaign.transcript_retention_months = 1
    confirmed_session.transcript = "The party fought a dragon."
    confirmed_session.transcript_updated_at = ago(200)
    confirmed_session.transcript_trashed_at = ago(60)
    confirmed_session.transcript_deletion_warned_at = ago(10)
    await db.flush()
    restored_at_the_last_moment(Session, transcript_trashed_at=None)

    await _enforce_retention_async()

    await db.refresh(confirmed_session, ["transcript"])
    assert confirmed_session.transcript == "The party fought a dragon."


async def test_one_campaign_that_cannot_be_purged_does_not_stop_the_others(
    db, campaign, gm_user, same_task_session, monkeypatch
):
    other = Campaign(name="Other", owner_id=gm_user.id, deleted_at=ago(80))
    db.add(other)
    campaign.deleted_at = ago(90)
    await db.flush()
    stuck, other_id = campaign.id, other.id
    real = campaign_service.purge_campaign

    async def purge(session, row, *args, **kwargs):
        if row.id == stuck:
            raise RuntimeError("no")
        return await real(session, row, *args, **kwargs)

    monkeypatch.setattr(campaign_service, "purge_campaign", purge)
    monkeypatch.setattr(db, "rollback", AsyncMock())

    counts = await _purge_trashed_campaigns_async()

    assert counts["purged"] == 1
    left = set((await db.execute(select(Campaign.id))).scalars())
    assert stuck in left and other_id not in left


async def test_what_a_trashed_campaign_holds_waits_with_it(
    db, campaign, same_task_session
):
    """Nobody can open the campaign to rescue a page from its bin (#1592)."""
    page = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Marek",
        body="Guards the gate.",
        deleted_at=ago(90),
    )
    atlas = Atlas(campaign_id=campaign.id, name="The Reach", deleted_at=ago(90))
    db.add_all([page, atlas])
    campaign.deleted_at = ago(1)
    await db.flush()

    assert (await _purge_trashed_lore_entries_async())["purged"] == 0
    assert (await _purge_trashed_maps_async())["atlases"] == 0

    campaign.deleted_at = None
    await db.flush()

    assert (await _purge_trashed_lore_entries_async())["purged"] == 1
    assert (await _purge_trashed_maps_async())["atlases"] == 1


# ── Nothing goes without its warning (#1589) ──────────────────────────────────


async def test_the_warning_is_kept_for_after_the_campaign_is_restored(
    db, campaign, confirmed_session, audio_root, same_task_session
):
    directory = await trash(
        db, confirmed_session, audio_root, days_ago=30, warned_days_ago=None
    )
    campaign.deleted_at = ago(1)
    await db.flush()

    assert await _warn_before_audio_deletion_async() == 0
    assert confirmed_session.audio_deletion_warned_at is None

    campaign.deleted_at = None
    await db.flush()
    await _enforce_retention_async()  # before anybody was told
    assert directory.exists()

    assert await _warn_before_audio_deletion_async() == 1
    assert await warnings(db) == 1
    await _enforce_retention_async()  # told a moment ago
    assert directory.exists()


async def test_a_shorter_grace_deletes_nothing_until_three_days_after_a_warning(
    db, confirmed_session, audio_root, same_task_session, monkeypatch
):
    directory = await trash(
        db, confirmed_session, audio_root, days_ago=10, warned_days_ago=None
    )
    await settings_service.set_setting(
        db, settings_service.KEY_AUDIO_TRASH_RETENTION_DAYS, {"days": 7}
    )

    await _enforce_retention_async()
    assert directory.exists()

    assert await _warn_before_audio_deletion_async() == 1
    promised = retention.permanent_deletion_at(confirmed_session, 7)
    assert promised == confirmed_session.audio_deletion_warned_at + timedelta(days=3)

    monkeypatch.setattr(
        retention, "retention_now", lambda: promised - timedelta(minutes=1)
    )
    await _enforce_retention_async()
    assert directory.exists()

    monkeypatch.setattr(
        retention, "retention_now", lambda: promised + timedelta(minutes=1)
    )
    await _enforce_retention_async()
    assert not directory.exists()


async def test_a_warning_on_time_moves_nothing():
    session = Session(
        audio_processing_status=AudioProcessingStatus.trashed,
        audio_trashed_at=NOW - timedelta(days=5),
        # A day into its window, the latest a daily task gets to it.
        audio_deletion_warned_at=NOW,
    )
    assert retention.permanent_deletion_at(session, 7) == NOW + timedelta(days=2)


async def test_one_failed_warning_does_not_stop_the_others(
    db, campaign, confirmed_session, gm_user, audio_root, same_task_session, monkeypatch
):
    from app.services import notification_service

    second = Session(
        campaign_id=campaign.id,
        title="Second",
        scheduling_mode=confirmed_session.scheduling_mode,
        status=confirmed_session.status,
        created_by=gm_user.id,
    )
    db.add(second)
    await db.flush()
    await trash(db, confirmed_session, audio_root, warned_days_ago=None)
    await trash(db, second, audio_root, warned_days_ago=None)
    stuck = confirmed_session.id
    real = notification_service.notify_campaign

    async def notify(session, **kwargs):
        if kwargs["subject_id"] == stuck:
            raise RuntimeError("no")
        return await real(session, **kwargs)

    monkeypatch.setattr(notification_service, "notify_campaign", notify)
    monkeypatch.setattr(db, "rollback", AsyncMock())

    assert await _warn_before_audio_deletion_async() == 1

    rows = await db.execute(select(Session.id, Session.audio_deletion_warned_at))
    warned = {row.id: row.audio_deletion_warned_at for row in rows}
    assert warned[stuck] is None
    assert warned[second.id] is not None


# ── What a restore puts back (#1589) ──────────────────────────────────────────


async def restore(client, session) -> dict:
    response = await client.post(f"/api/admin/sessions/{session.id}/audio/restore")
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_restored_failed_run_is_failed_and_still_has_an_end(
    db, campaign, confirmed_session, audio_root, admin_client, same_task_session
):
    campaign.audio_retention_mode = "retain_days"
    campaign.audio_retention_days = 30
    await trash(
        db,
        confirmed_session,
        audio_root,
        audio_received_at=ago(5),
        audio_processing_error="Whisper endpoint unreachable.",
    )

    body = await restore(admin_client, confirmed_session)

    assert body["returns_to_bin"] is False
    assert confirmed_session.audio_processing_status == AudioProcessingStatus.failed
    assert confirmed_session.audio_deletion_warned_at is None

    confirmed_session.audio_received_at = ago(31)
    await db.flush()
    await _enforce_retention_async()
    assert confirmed_session.audio_processing_status == AudioProcessingStatus.trashed


async def test_a_restore_that_lasts_one_night_says_so(
    db, campaign, confirmed_session, audio_root, admin_client
):
    campaign.audio_retention_mode = "trash_after_approval"
    await trash(
        db,
        confirmed_session,
        audio_root,
        transcript="The party fought a dragon.",
        audio_processed_at=ago(40),
        transcript_updated_at=ago(40),
        content_approved_at=ago(35),
    )

    body = await restore(admin_client, confirmed_session)

    assert confirmed_session.audio_processing_status == AudioProcessingStatus.ready
    assert body["returns_to_bin"] is True
    assert "goes back to the trash tonight" in body["detail"]


# ── Everything a session holds goes (#1590) ───────────────────────────────────


async def test_every_take_goes_but_not_one_recorded_since(
    db, confirmed_session, audio_root, same_task_session
):
    sid = confirmed_session.id
    first = record(audio_root, str(sid), age_days=60)
    second = record(audio_root, f"{sid}-take2", age_days=40)
    newer = record(audio_root, f"{sid}-take3", age_days=2)
    test_run = record(audio_root / "tests", str(sid), age_days=60)
    await trash(db, confirmed_session, audio_root)
    confirmed_session.audio_file_path = str(second)
    await db.flush()

    await _enforce_retention_async()

    assert not first.exists() and not second.exists()
    assert newer.exists() and test_run.exists()
    assert confirmed_session.audio_file_path is None
    assert confirmed_session.audio_deleted_at is not None


@pytest.mark.parametrize("where", ["", "tests", "tests/one"])
async def test_the_audio_folder_and_test_runs_are_never_a_sessions_audio(
    db, confirmed_session, audio_root, same_task_session, where
):
    kept = record(audio_root, "tests/one")
    await trash(db, confirmed_session, audio_root)
    confirmed_session.audio_file_path = str(audio_root / where)
    await db.flush()

    await _enforce_retention_async()

    assert kept.exists()
    assert confirmed_session.audio_file_path is None
    assert confirmed_session.audio_processing_status == AudioProcessingStatus.failed


async def test_the_sweep_waits_out_the_configured_grace(
    db, confirmed_session, audio_root, same_task_session
):
    """#1600: an administrator's 30-day grace, not the 7-day default."""
    await settings_service.set_setting(
        db, settings_service.KEY_AUDIO_TRASH_RETENTION_DAYS, {"days": 30}
    )
    directory = await trash(db, confirmed_session, audio_root, days_ago=10)

    await _enforce_retention_async()

    assert directory.exists()
    assert confirmed_session.audio_processing_status == AudioProcessingStatus.trashed


async def test_a_path_outside_the_audio_folder_is_never_deleted(
    db, confirmed_session, audio_root, same_task_session, tmp_path_factory
):
    """#1600: a bad path in the row must not delete somebody else's files."""
    outside = record(tmp_path_factory.mktemp("elsewhere"), "keep")
    await trash(db, confirmed_session, audio_root)
    confirmed_session.audio_file_path = str(outside)
    await db.flush()

    await _enforce_retention_async()

    assert (outside / "123.wav").exists()
    assert confirmed_session.audio_file_path is None
    assert confirmed_session.audio_deleted_at is None


async def test_a_set_aside_path_is_saved_and_counted(
    db, confirmed_session, audio_root, same_task_session
):
    await trash(db, confirmed_session, audio_root)
    confirmed_session.audio_file_path = "/etc/passwd"
    await db.flush()

    await _enforce_retention_async()

    entry = await db.scalar(
        select(AuditLog)
        .where(AuditLog.event == "retention.enforced")
        .order_by(AuditLog.created_at.desc())
    )
    assert entry.context["audio_quarantined"] == 1
    assert confirmed_session.audio_processing_error.startswith("Invalid audio path")


async def test_trashed_with_no_files_leaves_the_trash(
    db, confirmed_session, audio_root, same_task_session
):
    await trash(db, confirmed_session, audio_root, warned_days_ago=None)
    confirmed_session.audio_file_path = None
    await db.flush()

    assert await _warn_before_audio_deletion_async() == 0
    await _enforce_retention_async()

    assert confirmed_session.audio_processing_status == AudioProcessingStatus.approved
    assert confirmed_session.audio_trashed_at is None


async def test_trashed_with_no_date_starts_its_grace_now(
    db, confirmed_session, audio_root, same_task_session
):
    directory = await trash(db, confirmed_session, audio_root)
    confirmed_session.audio_trashed_at = None
    await db.flush()

    await _enforce_retention_async()

    assert directory.exists()
    assert confirmed_session.audio_trashed_at is not None


async def test_a_failed_uploads_file_names_go_with_its_audio(
    db, confirmed_session, audio_root, same_task_session
):
    await part(db, confirmed_session, days_ago=40, kind="file", filename="Mum.m4a")
    await trash(
        db,
        confirmed_session,
        audio_root,
        recording_source="room",
        audio_received_at=ago(40),
    )

    await _enforce_retention_async()

    assert confirmed_session.audio_processing_status == AudioProcessingStatus.approved
    assert await parts_left(db, confirmed_session) == 0


async def test_the_nightly_disk_check_finds_takes_and_leftovers(
    db, confirmed_session, audio_root, same_task_session
):
    sid = confirmed_session.id
    leftover = record(audio_root, str(sid), age_days=60)
    since = record(audio_root, f"{sid}-take2", age_days=8)
    orphan = record(audio_root, f"{uuid.uuid4()}-take2", age_days=60)
    unknown = record(audio_root, f"{uuid.uuid4()}-other", age_days=60)
    test_run = record(audio_root / "tests", str(uuid.uuid4()), age_days=60)
    confirmed_session.audio_processing_status = AudioProcessingStatus.approved
    confirmed_session.audio_deleted_at = ago(10)
    await db.flush()

    counts = await _reconcile_audio_directories_async()

    assert counts["removed"] == 2
    assert not leftover.exists() and not orphan.exists()
    assert since.exists() and unknown.exists() and test_run.exists()


def test_a_file_still_being_written_makes_a_directory_recent(audio_root):
    directory = record(audio_root, str(uuid.uuid4()), age_days=60)
    written = ago(0.01).timestamp()
    os.utime(directory / "123.wav", (written, written))
    old = ago(60).timestamp()
    os.utime(directory, (old, old))

    assert audio_files.last_written(directory) > ago(1)


# ── An in-person recording nobody finished (#1590) ────────────────────────────


@pytest.fixture
async def unfinished(db, campaign, confirmed_session, audio_root):
    """Parts on disk from forty days ago, and no Finish."""
    from app.services import room_recording

    campaign.audio_retention_mode = "retain_days"
    campaign.audio_retention_days = 30
    await part(db, confirmed_session, days_ago=40)
    directory = room_recording.session_dir(confirmed_session.id)
    record(directory.parent, directory.name, age_days=40)
    return directory


async def test_an_unfinished_recording_is_trashed_warned_about_and_deleted(
    db, confirmed_session, unfinished, same_task_session, monkeypatch
):
    await _enforce_retention_async()

    assert confirmed_session.audio_processing_status == AudioProcessingStatus.trashed
    assert confirmed_session.audio_file_path == str(unfinished)
    assert unfinished.exists()

    confirmed_session.audio_trashed_at = ago(30)
    await db.flush()
    assert await _warn_before_audio_deletion_async() == 1
    later = datetime.now(timezone.utc) + timedelta(days=3, minutes=1)
    monkeypatch.setattr(retention, "retention_now", lambda: later)
    await _enforce_retention_async()

    assert not unfinished.exists()
    # As if it had never been started, so the session can be recorded.
    assert confirmed_session.audio_processing_status is None
    assert confirmed_session.audio_file_path is None
    assert confirmed_session.recording_source is None
    assert confirmed_session.audio_deleted_at is None
    assert await parts_left(db, confirmed_session) == 0


@pytest.mark.parametrize(
    "mode, days_ago", [("retain_indefinitely", 400), ("retain_days", 10)]
)
async def test_an_unfinished_recording_inside_its_window_is_kept(
    db, campaign, confirmed_session, same_task_session, mode, days_ago
):
    campaign.audio_retention_mode = mode
    campaign.audio_retention_days = 30
    await part(db, confirmed_session, days_ago=60)
    await part(db, confirmed_session, days_ago=days_ago, seq=2, closed=False)

    await _enforce_retention_async()

    assert confirmed_session.audio_processing_status is None


async def test_a_restored_unfinished_recording_can_be_finished_again(
    db, confirmed_session, unfinished, same_task_session, admin_client
):
    await _enforce_retention_async()

    body = await restore(admin_client, confirmed_session)

    assert body["returns_to_bin"] is True
    assert confirmed_session.audio_processing_status is None
    assert confirmed_session.audio_file_path is None
    assert await parts_left(db, confirmed_session) == 1


async def test_a_recording_in_the_trash_cannot_be_finished(
    db, confirmed_session, unfinished, same_task_session, gm_client
):
    await _enforce_retention_async()

    response = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/room-recording/finish", json={}
    )

    assert response.status_code == 409
    assert "in the trash" in response.text
