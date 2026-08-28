"""Tests for configurable audio & transcript retention policies (#119).

Covers:
  * inline delete_after_processing on the process_audio success path
  * the enforce_retention Beat task: retain_days audio expiry (incl. the
    never-approved case), retain_months transcript expiry + FTS clearing +
    LoreExtractCache purge, and idempotency (no duplicate audit entry)
  * the get_effective_retention resolution helper (override beats default,
    null inherits)
  * settings + campaign schema round-trips for the new fields

Task-style tests use real commits against the test Postgres (like
test_audio_tasks / test_lore_pipeline_tasks), because the enforce task opens its
own task_session() connection that cannot see the per-test rolled-back
transaction. Rows and on-disk dirs are cleaned up in a finally block.
"""

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import delete as sa_delete, func, select

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.lore_extract_cache import LoreExtractCache
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from app.schemas.campaign import CampaignResponse, CampaignUpdate
from app.services import settings_service
from app.services.settings_service import (
    AUDIO_RETENTION_DELETE_AFTER_PROCESSING,
    AUDIO_RETENTION_RETAIN_DAYS,
    AUDIO_RETENTION_RETAIN_INDEFINITELY,
    TRANSCRIPT_RETENTION_RETAIN_MONTHS,
    get_effective_retention,
    get_retention_defaults,
    set_audio_retention_policy,
    set_transcript_retention_policy,
)
from app.tasks.reminder_tasks import (
    _enforce_retention_async,
    apply_post_processing_audio_retention,
)


# ── Helpers ────────────────────────────────────────────────────────────────────


def _make_audio_dir() -> Path:
    """Create a per-session dir with a dummy WAV under the audio_temp root."""
    root = Path(settings.audio_temp_dir)
    root.mkdir(parents=True, exist_ok=True)
    session_dir = root / f"retention-{uuid.uuid4()}"
    session_dir.mkdir(parents=True, exist_ok=True)
    (session_dir / "123.wav").write_bytes(b"RIFF....WAVEfake")
    (session_dir / "speakers.json").write_text('{"123": "Alice"}')
    return session_dir


async def _seed_campaign(db, **campaign_kwargs):
    """Commit a user + campaign (with the given retention overrides) + GM link."""
    suffix = uuid.uuid4()
    user = User(
        oidc_sub=f"ret-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="Retention GM",
        email=f"ret-{suffix}@test.example",
    )
    db.add(user)
    await db.flush()
    campaign = Campaign(name=f"Retention Campaign {suffix}", **campaign_kwargs)
    db.add(campaign)
    await db.flush()
    db.add(CampaignMember(campaign_id=campaign.id, user_id=user.id, role=MemberRole.gm))
    await db.flush()
    return user, campaign


async def _cleanup(campaign_id, user_id):
    async with AsyncSessionLocal() as db:
        await db.execute(
            sa_delete(LoreExtractCache).where(
                LoreExtractCache.session_id.in_(
                    select(Session.id).where(Session.campaign_id == campaign_id)
                )
            )
        )
        await db.execute(sa_delete(Session).where(Session.campaign_id == campaign_id))
        await db.execute(
            sa_delete(CampaignMember).where(CampaignMember.campaign_id == campaign_id)
        )
        await db.execute(sa_delete(Campaign).where(Campaign.id == campaign_id))
        await db.execute(sa_delete(User).where(User.id == user_id))
        await db.commit()


# ── 1. Inline delete_after_processing on the success path ──────────────────────


async def test_delete_after_processing_removes_audio_immediately(engine):
    session_dir = _make_audio_dir()
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(
                db, audio_retention_mode=AUDIO_RETENTION_DELETE_AFTER_PROCESSING
            )
            session = Session(
                campaign_id=campaign.id,
                title="Processed Session",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                audio_file_path=str(session_dir),
                audio_processing_status=AudioProcessingStatus.ready,
                transcript="The party fought a dragon.",
                summary="Dragon fight.",
                transcript_updated_at=datetime.now(timezone.utc),
            )
            db.add(session)
            await db.commit()
            session_id = session.id

            deleted = await apply_post_processing_audio_retention(
                db, session, campaign, session_dir
            )
            await db.commit()

        assert deleted is True
        assert not session_dir.exists()

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_file_path is None
            assert refreshed.audio_processing_status == AudioProcessingStatus.approved
            # Transcript is retained — only the raw audio was deleted.
            assert refreshed.transcript == "The party fought a dragon."
    finally:
        import shutil

        shutil.rmtree(session_dir, ignore_errors=True)
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


# ── 2. retain_days: expiry even for a never-approved session ───────────────────


async def test_retain_days_deletes_unapproved_audio_past_window(engine):
    session_dir = _make_audio_dir()
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(
                db,
                audio_retention_mode=AUDIO_RETENTION_RETAIN_DAYS,
                audio_retention_days=7,
            )
            session = Session(
                campaign_id=campaign.id,
                title="Never Approved",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                audio_file_path=str(session_dir),
                # 'ready' = processed but the GM has NOT approved/trashed it.
                audio_processing_status=AudioProcessingStatus.ready,
                transcript="Session transcript.",
                transcript_updated_at=datetime.now(timezone.utc) - timedelta(days=10),
            )
            db.add(session)
            await db.commit()
            session_id = session.id

        await _enforce_retention_async()

        assert not session_dir.exists()
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_file_path is None
            assert refreshed.audio_processing_status == AudioProcessingStatus.approved
            # Transcript untouched (default transcript mode = retain_indefinitely).
            assert refreshed.transcript == "Session transcript."
    finally:
        import shutil

        shutil.rmtree(session_dir, ignore_errors=True)
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


# ── 3. retain_months: transcript + FTS cleared, cache purged, summary kept ─────


async def test_retain_months_clears_transcript_fts_and_cache_keeps_summary(engine):
    user = campaign = None
    fts_word = "zzqxdragonword"
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(
                db,
                transcript_retention_mode=TRANSCRIPT_RETENTION_RETAIN_MONTHS,
                transcript_retention_months=6,
            )
            session = Session(
                campaign_id=campaign.id,
                title="Old Transcript",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                transcript=f"The bard sang about the {fts_word} at length.",
                summary="A memorable summary that must survive.",
                transcript_updated_at=datetime.now(timezone.utc) - timedelta(days=400),
            )
            db.add(session)
            await db.flush()
            db.add(
                LoreExtractCache(
                    session_id=session.id,
                    chunk_index=0,
                    extracts=[{"title": "X", "entry_type": "npc"}],
                )
            )
            await db.commit()
            session_id = session.id

            # Sanity: the transcript is FTS-indexed before expiry.
            pre = await db.execute(
                select(func.count())
                .select_from(Session)
                .where(
                    Session.id == session_id,
                    Session.transcript_search_vector.op("@@")(
                        func.plainto_tsquery("english", fts_word)
                    ),
                )
            )
            assert pre.scalar_one() == 1

        await _enforce_retention_async()

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.transcript is None
            # Summary and other content are untouched.
            assert refreshed.summary == "A memorable summary that must survive."

            post = await db.execute(
                select(func.count())
                .select_from(Session)
                .where(
                    Session.id == session_id,
                    Session.transcript_search_vector.op("@@")(
                        func.plainto_tsquery("english", fts_word)
                    ),
                )
            )
            assert post.scalar_one() == 0

            cache = await db.execute(
                select(func.count())
                .select_from(LoreExtractCache)
                .where(LoreExtractCache.session_id == session_id)
            )
            assert cache.scalar_one() == 0
    finally:
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


async def test_retain_months_also_deletes_the_transcript_rows(engine):
    """Expiring a transcript must expire the rows that hold the same words.

    #335 moved the transcript's structure into ``transcript_segments``. Clearing
    only ``sessions.transcript`` would have left the full text sitting in the
    place the pipeline reads from — a retention policy that quietly retained
    everything.
    """
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(
                db,
                transcript_retention_mode=TRANSCRIPT_RETENTION_RETAIN_MONTHS,
                transcript_retention_months=6,
            )
            session = Session(
                campaign_id=campaign.id,
                title="Old Transcript With Rows",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                transcript="[00:00:01] Alice: the bard sang at length.",
                transcript_updated_at=datetime.now(timezone.utc) - timedelta(days=400),
            )
            db.add(session)
            await db.flush()
            db.add(
                TranscriptSegment(
                    session_id=session.id,
                    seq=0,
                    track_owner_id="retention-track-1",
                    speaker_label="Alice",
                    start_seconds=1.0,
                    end_seconds=2.0,
                    text="the bard sang at length.",
                )
            )
            await db.commit()
            session_id = session.id

        await _enforce_retention_async()

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.transcript is None
            rows = await db.execute(
                select(func.count())
                .select_from(TranscriptSegment)
                .where(TranscriptSegment.session_id == session_id)
            )
            assert rows.scalar_one() == 0
    finally:
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


# ── 4. Idempotency: second run deletes nothing and writes no duplicate audit ───


async def test_enforce_retention_is_idempotent(engine):
    session_dir = _make_audio_dir()
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(
                db,
                audio_retention_mode=AUDIO_RETENTION_RETAIN_DAYS,
                audio_retention_days=7,
            )
            session = Session(
                campaign_id=campaign.id,
                title="Idempotent",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                audio_file_path=str(session_dir),
                audio_processing_status=AudioProcessingStatus.ready,
                transcript="Transcript.",
                transcript_updated_at=datetime.now(timezone.utc) - timedelta(days=30),
            )
            db.add(session)
            await db.commit()
            session_id = session.id

        await _enforce_retention_async()

        async with AsyncSessionLocal() as db:
            after_first = (
                await db.execute(
                    select(func.count())
                    .select_from(AuditLog)
                    .where(AuditLog.event == "retention.enforced")
                )
            ).scalar_one()
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_file_path is None
        assert not session_dir.exists()

        # Second run: nothing left to delete, no new retention.enforced entry.
        await _enforce_retention_async()

        async with AsyncSessionLocal() as db:
            after_second = (
                await db.execute(
                    select(func.count())
                    .select_from(AuditLog)
                    .where(AuditLog.event == "retention.enforced")
                )
            ).scalar_one()
        assert after_second == after_first
    finally:
        import shutil

        shutil.rmtree(session_dir, ignore_errors=True)
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


# ── 5. Resolution helper: override beats default, null inherits ────────────────


async def test_get_effective_retention_override_and_inherit(db):
    # Instance defaults.
    await set_audio_retention_policy(db, AUDIO_RETENTION_RETAIN_DAYS, 5)
    await set_transcript_retention_policy(db, TRANSCRIPT_RETENTION_RETAIN_MONTHS, 3)

    # Campaign that overrides some fields and leaves others null (= inherit).
    override = Campaign(
        name="Override",
        audio_retention_mode=AUDIO_RETENTION_RETAIN_INDEFINITELY,
        audio_retention_days=None,
        transcript_retention_mode=None,
        transcript_retention_months=9,
    )
    resolved = await get_effective_retention(db, override)
    assert resolved["audio_mode"] == AUDIO_RETENTION_RETAIN_INDEFINITELY  # override
    assert resolved["audio_days"] == 5  # inherited default
    assert resolved["transcript_mode"] == TRANSCRIPT_RETENTION_RETAIN_MONTHS  # inherit
    assert resolved["transcript_months"] == 9  # override

    # Campaign with no overrides inherits every default.
    plain = Campaign(name="Plain")
    inherited = await get_effective_retention(db, plain)
    assert inherited["audio_mode"] == AUDIO_RETENTION_RETAIN_DAYS
    assert inherited["audio_days"] == 5
    assert inherited["transcript_mode"] == TRANSCRIPT_RETENTION_RETAIN_MONTHS
    assert inherited["transcript_months"] == 3

    # None campaign resolves to instance defaults verbatim.
    none_resolved = await get_effective_retention(db, None)
    assert none_resolved["audio_mode"] == AUDIO_RETENTION_RETAIN_DAYS
    assert none_resolved["transcript_months"] == 3


# ── 6. Settings + campaign schema round-trips ──────────────────────────────────


async def test_settings_retention_roundtrip(db):
    await set_audio_retention_policy(db, AUDIO_RETENTION_RETAIN_DAYS, 14)
    await set_transcript_retention_policy(db, TRANSCRIPT_RETENTION_RETAIN_MONTHS, 8)
    policy = await get_retention_defaults(db)
    assert policy.audio_mode == AUDIO_RETENTION_RETAIN_DAYS
    assert policy.audio_days == 14
    assert policy.transcript_mode == TRANSCRIPT_RETENTION_RETAIN_MONTHS
    assert policy.transcript_months == 8

    # Built-in default is the recommended transcript-only posture.
    settings_service_defaults = settings_service._DEFAULT_AUDIO_RETENTION_MODE
    assert settings_service_defaults == AUDIO_RETENTION_DELETE_AFTER_PROCESSING


def test_invalid_retention_mode_rejected():
    with pytest.raises(ValueError):
        CampaignUpdate(audio_retention_mode="nope")
    with pytest.raises(ValueError):
        CampaignUpdate(transcript_retention_mode="forever")
    with pytest.raises(ValueError):
        CampaignUpdate(audio_retention_days=0)  # ge=1


def test_campaign_update_dumps_new_fields():
    payload = CampaignUpdate(
        audio_retention_mode=AUDIO_RETENTION_RETAIN_DAYS,
        audio_retention_days=10,
        transcript_retention_mode=TRANSCRIPT_RETENTION_RETAIN_MONTHS,
        transcript_retention_months=12,
    )
    dumped = payload.model_dump(exclude_unset=True)
    assert dumped == {
        "audio_retention_mode": AUDIO_RETENTION_RETAIN_DAYS,
        "audio_retention_days": 10,
        "transcript_retention_mode": TRANSCRIPT_RETENTION_RETAIN_MONTHS,
        "transcript_retention_months": 12,
    }


async def test_campaign_response_roundtrip_new_fields(db):
    # Flush + refresh so server-default columns are populated before validation.
    campaign = Campaign(
        name="Response",
        audio_retention_mode=AUDIO_RETENTION_RETAIN_DAYS,
        audio_retention_days=10,
        transcript_retention_mode=TRANSCRIPT_RETENTION_RETAIN_MONTHS,
        transcript_retention_months=12,
    )
    db.add(campaign)
    await db.flush()
    await db.refresh(campaign)

    resp = CampaignResponse.model_validate(campaign)
    assert resp.audio_retention_mode == AUDIO_RETENTION_RETAIN_DAYS
    assert resp.audio_retention_days == 10
    assert resp.transcript_retention_mode == TRANSCRIPT_RETENTION_RETAIN_MONTHS
    assert resp.transcript_retention_months == 12
