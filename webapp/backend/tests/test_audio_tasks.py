"""Tests for audio path validation in background tasks."""

import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete as sa_delete

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.campaign import Campaign
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.tasks.reminder_tasks import _enforce_retention_async


async def _cleanup(session_id, campaign_id, user_id):
    async with AsyncSessionLocal() as db:
        await db.execute(sa_delete(Session).where(Session.id == session_id))
        await db.execute(sa_delete(Campaign).where(Campaign.id == campaign_id))
        await db.execute(sa_delete(User).where(User.id == user_id))
        await db.commit()


async def test_the_sweep_quarantines_invalid_paths(engine):
    # `engine` builds the schema. This test writes through `AsyncSessionLocal`,
    # which no fixture sets up, so without it the file only passed when an
    # earlier module had happened to create the tables first.
    invalid_root = Path(f"{settings.audio_temp_dir}-evil")
    invalid_path = invalid_root / str(uuid.uuid4())
    invalid_path.mkdir(parents=True, exist_ok=True)

    async with AsyncSessionLocal() as db:
        gm_user = User(
            oidc_sub=f"cleanup-gm-{uuid.uuid4()}",
            oidc_issuer="http://test-issuer",
            display_name="Cleanup GM",
            email=f"cleanup-{uuid.uuid4()}@test.example",
            is_admin=False,
        )
        db.add(gm_user)
        await db.flush()

        campaign = Campaign(
            name=f"Cleanup Campaign {uuid.uuid4()}", owner_id=gm_user.id
        )
        db.add(campaign)
        await db.flush()

        session = Session(
            campaign_id=campaign.id,
            title="Invalid Audio Path",
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.completed,
            created_by=gm_user.id,
            audio_file_path=str(invalid_path),
            audio_processing_status=AudioProcessingStatus.trashed,
            audio_trashed_at=datetime.now(timezone.utc) - timedelta(days=30),
            audio_deletion_warned_at=datetime.now(timezone.utc) - timedelta(days=5),
        )
        db.add(session)
        await db.commit()
        session_id = session.id
        campaign_id = campaign.id
        user_id = gm_user.id

    try:
        await _enforce_retention_async()

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed is not None
            assert refreshed.audio_processing_status == AudioProcessingStatus.failed
            assert refreshed.audio_file_path is None
            assert refreshed.audio_trashed_at is None
            assert "Invalid audio path quarantined" in (
                refreshed.audio_processing_error or ""
            )
        assert invalid_path.exists()
    finally:
        shutil.rmtree(invalid_root, ignore_errors=True)
        # This test commits for real (the task under test opens its own
        # task_session(), which cannot see the per-test rolled-back `db`
        # fixture — same reasoning as test_retention.py) — so unlike the rest
        # of the suite, cleanup here has to be explicit or the campaign and
        # its completed session outlive the test and inflate every later
        # test's unfiltered counts (#728 caught this: the row was silently
        # counted by GET /public/site's campaigns_running/sessions_played).
        await _cleanup(session_id, campaign_id, user_id)


async def test_the_sweep_says_when_the_recording_went(engine):
    """The trash sweep stamps ``audio_deleted_at`` as it deletes (SESS-3, #730).

    The session page says "Deleted on 12 June"; the terminal ``approved``
    state alone never said when.
    """
    root = Path(settings.audio_temp_dir)
    root.mkdir(parents=True, exist_ok=True)
    session_dir = root / f"cleanup-{uuid.uuid4()}"
    session_dir.mkdir(parents=True, exist_ok=True)
    (session_dir / "123.wav").write_bytes(b"RIFF....WAVEfake")

    async with AsyncSessionLocal() as db:
        gm_user = User(
            oidc_sub=f"cleanup-gm-{uuid.uuid4()}",
            oidc_issuer="http://test-issuer",
            display_name="Cleanup GM",
            email=f"cleanup-{uuid.uuid4()}@test.example",
            is_admin=False,
        )
        db.add(gm_user)
        await db.flush()
        campaign = Campaign(
            name=f"Cleanup Campaign {uuid.uuid4()}", owner_id=gm_user.id
        )
        db.add(campaign)
        await db.flush()
        session = Session(
            campaign_id=campaign.id,
            title="The Drowned Halls",
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.completed,
            created_by=gm_user.id,
            audio_file_path=str(session_dir),
            audio_processing_status=AudioProcessingStatus.trashed,
            audio_trashed_at=datetime.now(timezone.utc) - timedelta(days=30),
            audio_deletion_warned_at=datetime.now(timezone.utc) - timedelta(days=5),
        )
        db.add(session)
        await db.commit()
        session_id, campaign_id, user_id = session.id, campaign.id, gm_user.id

    before = datetime.now(timezone.utc)
    try:
        await _enforce_retention_async()

        assert not session_dir.exists()
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_processing_status == AudioProcessingStatus.approved
            assert refreshed.audio_deleted_at is not None
            assert refreshed.audio_deleted_at >= before
    finally:
        shutil.rmtree(session_dir, ignore_errors=True)
        await _cleanup(session_id, campaign_id, user_id)
