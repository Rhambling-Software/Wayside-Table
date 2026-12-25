"""Tests for configurable audio & transcript retention policies (#119).

Covers:
  * trash_after_approval: nothing bins on the process_audio success path any
    more (#427, #834); the sweep bins an approved recording at once, leaves an
    unapproved one alone however old (unless the instance sets a limit in
    days: ``test_retention_cap.py``), and gives a failed run its usual debug
    window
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
    AUDIO_RETENTION_TRASH_AFTER_APPROVAL,
    AUDIO_RETENTION_RETAIN_DAYS,
    AUDIO_RETENTION_RETAIN_INDEFINITELY,
    TRANSCRIPT_RETENTION_RETAIN_MONTHS,
    get_effective_retention,
    get_retention_defaults,
)
from app.tasks.cleanup_tasks import _enforce_retention_async
from app.tasks.recording_tasks import apply_post_processing_audio_retention
from tests.retention_defaults import set_audio_retention, set_transcript_retention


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
    campaign = Campaign(
        name=f"Retention Campaign {suffix}", owner_id=user.id, **campaign_kwargs
    )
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
        # The sweep commits its own audit entry, which names no campaign; left
        # behind, it is counted by test_audit_log's whole-table count when that
        # file runs after this one in the same process.
        await db.execute(
            sa_delete(AuditLog).where(AuditLog.event == "retention.enforced")
        )
        await db.commit()


# ── 1. Nothing bins on the success path any more (#427, #834) ──────────────────


async def test_apply_post_processing_audio_retention_is_now_a_no_op(engine):
    """The bytes must still exist when process_audio finishes. Every mode.

    ``apply_post_processing_audio_retention`` no longer moves anything to the
    trash — binning moved to the GM's approval (#834). This is the assertion
    the pre-#427 behaviour could not pass at all (it used to ``shutil.rmtree``
    the directory 27 seconds after the transcript was written, which is how a
    real session was lost) and the assertion the pre-#834 behaviour failed in
    the other direction: it trashed a fresh, unapproved recording the instant
    processing succeeded, under the mode the setup wizard calls "Bin it once
    approved".
    """
    session_dir = _make_audio_dir()
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(
                db, audio_retention_mode=AUDIO_RETENTION_TRASH_AFTER_APPROVAL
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

            trashed = await apply_post_processing_audio_retention(
                db, session, campaign, session_dir
            )
            await db.commit()

        assert trashed is False
        # The whole point: the bytes survive processing, untouched.
        assert session_dir.exists()
        assert list(session_dir.glob("*.wav"))

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_file_path == str(session_dir)
            assert refreshed.audio_processing_status == AudioProcessingStatus.ready
            assert refreshed.audio_trashed_at is None
            assert refreshed.transcript == "The party fought a dragon."
    finally:
        import shutil

        shutil.rmtree(session_dir, ignore_errors=True)
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


# ── 1b. trash_after_approval, per state (#834, A1) ──────────────────────────────
#
# One test per path the mode distinguishes: a session waiting on approval, one
# already approved, and one whose only run failed. All three go through the
# nightly sweep, which is what actually removes anything — the approval
# endpoint itself is covered in ``test_sessions.py``
# (``test_approve_content_trashes_audio_when_ready`` and its retain_days /
# retain_indefinitely counterparts).


async def test_trash_after_approval_leaves_an_unapproved_transcribed_session_ready(
    engine,
):
    """The mode's "until then the audio stays" — however old the transcript is.

    Before #834 the sweep's own "already transcribed goes at once" rule would
    have caught this session regardless of approval. It must not, now: there
    is no day count and no age at which an unapproved recording is caught
    under this mode, only the instance cap can still reach it.
    """
    session_dir = _make_audio_dir()
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(
                db, audio_retention_mode=AUDIO_RETENTION_TRASH_AFTER_APPROVAL
            )
            session = Session(
                campaign_id=campaign.id,
                title="Waiting On Approval",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                audio_file_path=str(session_dir),
                audio_processing_status=AudioProcessingStatus.ready,
                transcript="Ancient history.",
                audio_processed_at=datetime.now(timezone.utc) - timedelta(days=900),
                transcript_updated_at=datetime.now(timezone.utc) - timedelta(days=900),
            )
            db.add(session)
            await db.commit()
            session_id = session.id

        await _enforce_retention_async()

        assert session_dir.exists()
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_processing_status == AudioProcessingStatus.ready
            assert refreshed.audio_trashed_at is None
    finally:
        import shutil

        shutil.rmtree(session_dir, ignore_errors=True)
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


async def test_trash_after_approval_bins_an_approved_session_at_once(engine):
    """The other half: once approved, the sweep catches it with no window."""
    session_dir = _make_audio_dir()
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(
                db, audio_retention_mode=AUDIO_RETENTION_TRASH_AFTER_APPROVAL
            )
            session = Session(
                campaign_id=campaign.id,
                title="Approved Minutes Ago",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                audio_file_path=str(session_dir),
                audio_processing_status=AudioProcessingStatus.ready,
                transcript="Fresh transcript.",
                audio_processed_at=datetime.now(timezone.utc) - timedelta(minutes=5),
                transcript_updated_at=datetime.now(timezone.utc) - timedelta(minutes=5),
                content_approved_at=datetime.now(timezone.utc) - timedelta(minutes=1),
            )
            db.add(session)
            await db.commit()
            session_id = session.id

        await _enforce_retention_async()

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_processing_status == AudioProcessingStatus.trashed
            assert refreshed.audio_trashed_at is not None
        # Never itself destructive (#427): the bytes wait out the trash grace.
        assert session_dir.exists()
    finally:
        import shutil

        shutil.rmtree(session_dir, ignore_errors=True)
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


async def test_trash_after_approval_keeps_a_failed_runs_debug_window(engine):
    """A failed run is never "approved" — it keeps its usual grace instead.

    Nothing will ever approve a run that produced no summary, so the mode's
    "approved goes at once" rule cannot be how a failed run is ever swept.
    It falls through to the ordinary debug window instead, exactly as it did
    before #834: caught once ``audio_days`` has passed since the last update,
    kept before that so it can still be reprocessed.
    """
    session_dir = _make_audio_dir()
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(
                db,
                audio_retention_mode=AUDIO_RETENTION_TRASH_AFTER_APPROVAL,
                audio_retention_days=7,
            )
            session = Session(
                campaign_id=campaign.id,
                title="Failed Two Days Ago",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                audio_file_path=str(session_dir),
                audio_processing_status=AudioProcessingStatus.failed,
                updated_at=datetime.now(timezone.utc) - timedelta(days=2),
            )
            db.add(session)
            await db.commit()
            session_id = session.id

        # Inside the 7-day debug window: kept, so it can still be retried.
        await _enforce_retention_async()
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_processing_status == AudioProcessingStatus.failed
            refreshed.updated_at = datetime.now(timezone.utc) - timedelta(days=30)
            await db.commit()

        # Past it: swept, exactly as a failed run under any other mode is.
        await _enforce_retention_async()
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_processing_status == AudioProcessingStatus.trashed
            assert refreshed.audio_trashed_at is not None
        assert session_dir.exists()
    finally:
        import shutil

        shutil.rmtree(session_dir, ignore_errors=True)
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


async def test_trashed_audio_survives_the_sweeper_until_the_grace_elapses(engine):
    """Pass 2 must not undercut pass 1's grace (#427).

    A session trashed today, whose retention window elapsed long ago, was
    deleted on the very next Beat tick — the policy window and the trash grace
    raced and the shorter one won. That made trash-on-success cosmetic, because
    those sessions are trashed at the exact moment their transcript is written.
    """
    session_dir = _make_audio_dir()
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(
                db,
                audio_retention_mode=AUDIO_RETENTION_RETAIN_DAYS,
                audio_retention_days=1,
            )
            session = Session(
                campaign_id=campaign.id,
                title="Trashed Today, Recorded Long Ago",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                audio_file_path=str(session_dir),
                audio_processing_status=AudioProcessingStatus.trashed,
                transcript="Old session.",
                summary="Old.",
                # Well outside the 1-day retention window...
                transcript_updated_at=datetime.now(timezone.utc) - timedelta(days=90),
                # ...but trashed just now, so the grace has not run.
                audio_trashed_at=datetime.now(timezone.utc),
            )
            db.add(session)
            await db.commit()
            session_id = session.id

        await _enforce_retention_async()

        assert session_dir.exists(), "grace period was not honoured"
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_file_path == str(session_dir)
            assert refreshed.audio_processing_status == AudioProcessingStatus.trashed
    finally:
        import shutil

        shutil.rmtree(session_dir, ignore_errors=True)
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


async def test_trashed_audio_is_deleted_once_the_grace_has_elapsed(engine):
    """The other half: the grace expires and the sweeper does its job."""
    session_dir = _make_audio_dir()
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(
                db, audio_retention_mode=AUDIO_RETENTION_TRASH_AFTER_APPROVAL
            )
            session = Session(
                campaign_id=campaign.id,
                title="Grace Elapsed",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                audio_file_path=str(session_dir),
                audio_processing_status=AudioProcessingStatus.trashed,
                transcript="Done.",
                summary="Done.",
                transcript_updated_at=datetime.now(timezone.utc) - timedelta(days=30),
                audio_trashed_at=datetime.now(timezone.utc) - timedelta(days=30),
                audio_deletion_warned_at=datetime.now(timezone.utc)
                - timedelta(days=26),
            )
            db.add(session)
            await db.commit()
            session_id = session.id

        before = datetime.now(timezone.utc)
        await _enforce_retention_async()

        assert not session_dir.exists()
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_file_path is None
            assert refreshed.audio_processing_status == AudioProcessingStatus.approved
            # And when (SESS-3, #730): the page says "Deleted on 12 June".
            assert refreshed.audio_deleted_at is not None
            assert refreshed.audio_deleted_at >= before
    finally:
        import shutil

        shutil.rmtree(session_dir, ignore_errors=True)
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


# ── 1b. The grace floor and the mode rename (#427) ─────────────────────────────


async def test_trash_grace_is_floored_at_seven_days(engine):
    """A configured grace below the floor is clamped up, not honoured."""
    async with AsyncSessionLocal() as db:
        await settings_service.set_setting(
            db, settings_service.KEY_AUDIO_TRASH_RETENTION_DAYS, {"days": 1}
        )
        await db.commit()
    try:
        async with AsyncSessionLocal() as db:
            assert await settings_service.get_audio_trash_retention_days(db) == 7

        async with AsyncSessionLocal() as db:
            await settings_service.set_setting(
                db, settings_service.KEY_AUDIO_TRASH_RETENTION_DAYS, {"days": 30}
            )
            await db.commit()
        async with AsyncSessionLocal() as db:
            # Above the floor is still honoured — this is a floor, not a pin.
            assert await settings_service.get_audio_trash_retention_days(db) == 30
    finally:
        async with AsyncSessionLocal() as db:
            await settings_service.set_setting(
                db, settings_service.KEY_AUDIO_TRASH_RETENTION_DAYS, {"days": 7}
            )
            await db.commit()


async def test_the_legacy_mode_names_still_resolve(engine):
    """An install predating either rename keeps working, and is normalised.

    ``delete_after_processing`` is written into app_settings and into
    campaigns.audio_retention_mode on every install older than #427;
    ``trash_after_processing`` on every install older than #834. Both must
    resolve to the current canonical name rather than falling through to the
    default.
    """
    assert (
        settings_service.normalise_audio_retention_mode("delete_after_processing")
        == AUDIO_RETENTION_TRASH_AFTER_APPROVAL
    )
    assert (
        settings_service.normalise_audio_retention_mode("trash_after_processing")
        == AUDIO_RETENTION_TRASH_AFTER_APPROVAL
    )
    assert settings_service.normalise_audio_retention_mode("nonsense") is None
    assert settings_service.normalise_audio_retention_mode(None) is None

    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            # A campaign row carrying the pre-#427 value.
            user, campaign = await _seed_campaign(
                db, audio_retention_mode="delete_after_processing"
            )
            effective = await get_effective_retention(db, campaign)
            assert effective["audio_mode"] == AUDIO_RETENTION_TRASH_AFTER_APPROVAL
        await _cleanup(campaign.id, user.id)
        user = campaign = None

        async with AsyncSessionLocal() as db:
            # A campaign row carrying the pre-#834 value.
            user, campaign = await _seed_campaign(
                db, audio_retention_mode="trash_after_processing"
            )
            effective = await get_effective_retention(db, campaign)
            assert effective["audio_mode"] == AUDIO_RETENTION_TRASH_AFTER_APPROVAL
    finally:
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

        # Stage one: the window has elapsed, so the audio is TRASHED, not
        # deleted (#427). Expiry is never itself destructive — every mode now
        # reaches deletion through the trash and its grace.
        await _enforce_retention_async()

        assert session_dir.exists(), "an expiring window must not delete inline"
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_file_path == str(session_dir)
            assert refreshed.audio_processing_status == AudioProcessingStatus.trashed
            assert refreshed.audio_trashed_at is not None
            # Transcript untouched (default transcript mode = retain_indefinitely).
            assert refreshed.transcript == "Session transcript."

            # Stage two: age the trash stamp past the grace and sweep again.
            refreshed.audio_trashed_at = datetime.now(timezone.utc) - timedelta(days=30)
            refreshed.audio_deletion_warned_at = refreshed.audio_trashed_at
            await db.commit()

        await _enforce_retention_async()

        assert not session_dir.exists()
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_file_path is None
            assert refreshed.audio_processing_status == AudioProcessingStatus.approved
            assert refreshed.transcript == "Session transcript."
    finally:
        import shutil

        shutil.rmtree(session_dir, ignore_errors=True)
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


# ── 3. retain_months: the bin first (#680), then transcript + FTS cleared, ────
#       cache purged, summary kept


async def _age_the_transcript_bin(session_id, *, days: int) -> None:
    """Move a binned transcript's stamp back, as if it was binned *days* ago."""
    async with AsyncSessionLocal() as db:
        session = await db.get(Session, session_id)
        assert session.transcript_trashed_at is not None
        session.transcript_trashed_at = datetime.now(timezone.utc) - timedelta(
            days=days
        )
        # Nothing is destroyed before its warning has gone out (#1589).
        session.transcript_deletion_warned_at = session.transcript_trashed_at
        await db.commit()


async def test_retain_months_clears_transcript_fts_and_cache_keeps_summary(engine):
    """An expired transcript is binned, and destroyed only after the grace (#680).

    The first sweep after the window elapses destroys nothing: the words, the
    FTS index and the lore-extract cache are all as they were, and the row is
    stamped. Only a sweep that runs after the bin's grace clears them.
    """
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

        # Binned, not destroyed: every word and every derived row is still there.
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.transcript == (
                f"The bard sang about the {fts_word} at length."
            )
            assert refreshed.transcript_trashed_at is not None
            cache = await db.execute(
                select(func.count())
                .select_from(LoreExtractCache)
                .where(LoreExtractCache.session_id == session_id)
            )
            assert cache.scalar_one() == 1
            binned_at = refreshed.transcript_trashed_at

        # The next night, still inside the grace: nothing moves, and the
        # grace is not restarted.
        await _enforce_retention_async()
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.transcript is not None
            assert refreshed.transcript_trashed_at == binned_at

        # Past the grace (7 days, floored): now it goes.
        await _age_the_transcript_bin(session_id, days=8)
        await _enforce_retention_async()

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.transcript is None
            assert refreshed.transcript_trashed_at is None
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

        # In the bin, the rows are kept with the text (#680): a restore has
        # to bring back the structure too.
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.transcript is not None
            rows = await db.execute(
                select(func.count())
                .select_from(TranscriptSegment)
                .where(TranscriptSegment.session_id == session_id)
            )
            assert rows.scalar_one() == 1

        await _age_the_transcript_bin(session_id, days=8)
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

        # First run trashes (the window has elapsed); age it past the grace so
        # the second run is the one that deletes.
        await _enforce_retention_async()
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_processing_status == AudioProcessingStatus.trashed
            refreshed.audio_trashed_at = datetime.now(timezone.utc) - timedelta(days=30)
            refreshed.audio_deletion_warned_at = refreshed.audio_trashed_at
            await db.commit()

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

        # Third run: nothing left to do, no new retention.enforced entry.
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
    await set_audio_retention(db, AUDIO_RETENTION_RETAIN_DAYS, 5)
    await set_transcript_retention(db, TRANSCRIPT_RETENTION_RETAIN_MONTHS, 3)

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
    await set_audio_retention(db, AUDIO_RETENTION_RETAIN_DAYS, 14)
    await set_transcript_retention(db, TRANSCRIPT_RETENTION_RETAIN_MONTHS, 8)
    policy = await get_retention_defaults(db)
    assert policy.audio_mode == AUDIO_RETENTION_RETAIN_DAYS
    assert policy.audio_days == 14
    assert policy.transcript_mode == TRANSCRIPT_RETENTION_RETAIN_MONTHS
    assert policy.transcript_months == 8

    # Built-in default is the recommended transcript-only posture.
    settings_service_defaults = settings_service._DEFAULT_AUDIO_RETENTION_MODE
    assert settings_service_defaults == AUDIO_RETENTION_TRASH_AFTER_APPROVAL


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


async def test_campaign_response_roundtrip_new_fields(db, gm_user):
    from app.services.campaign_service import (
        get_campaign as campaign_service_get_campaign,
        to_campaign_response,
    )

    # Flush + refresh so server-default columns are populated before validation.
    campaign = Campaign(
        name="Response",
        owner_id=gm_user.id,
        audio_retention_mode=AUDIO_RETENTION_RETAIN_DAYS,
        audio_retention_days=10,
        transcript_retention_mode=TRANSCRIPT_RETENTION_RETAIN_MONTHS,
        transcript_retention_months=12,
    )
    db.add(campaign)
    await db.flush()
    await db.refresh(campaign)

    # Built the way every route builds it: the owner (#644) is not a column the
    # ORM object carries, so a bare model_validate cannot produce one any more.
    loaded = await campaign_service_get_campaign(db, campaign.id)
    resp = await to_campaign_response(db, loaded)
    assert isinstance(resp, CampaignResponse)
    assert resp.audio_retention_mode == AUDIO_RETENTION_RETAIN_DAYS
    assert resp.audio_retention_days == 10
    assert resp.transcript_retention_mode == TRANSCRIPT_RETENTION_RETAIN_MONTHS
    assert resp.transcript_retention_months == 12


# ── Trashed campaigns are exempt from the sweep (#405) ────────────────────────


async def test_retention_does_not_expire_a_trashed_campaigns_transcript(engine):
    """A campaign in the trash must be restorable *intact*.

    The sweep and the campaign trash are two independent clocks, and the
    campaign's is the longer one. Without this exemption a campaign deleted on
    Monday could be restored on Friday with its transcripts already NULLed by a
    retention window that expired in between — a restore that returns a hollow
    campaign and reports success.

    Note this is deliberately not done by dropping trashed campaigns from the
    policy map: `get_effective_retention(db, None)` falls back to the *instance
    defaults*, which can be shorter than the campaign's own override, so
    excluding them there would delete sooner rather than not at all.
    """
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(
                db,
                transcript_retention_mode=TRANSCRIPT_RETENTION_RETAIN_MONTHS,
                transcript_retention_months=6,
            )
            # In the trash, and well past the transcript window.
            campaign.deleted_at = datetime.now(timezone.utc) - timedelta(days=2)
            session = Session(
                campaign_id=campaign.id,
                title="Deleted Campaign's Transcript",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                transcript="Everything the party said, still recoverable.",
                transcript_updated_at=datetime.now(timezone.utc) - timedelta(days=400),
            )
            db.add(session)
            await db.commit()
            session_id = session.id

        await _enforce_retention_async()

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.transcript == (
                "Everything the party said, still recoverable."
            )
            # Not even binned: the campaign comes back as it was (#680).
            assert refreshed.transcript_trashed_at is None
    finally:
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


async def test_retention_does_not_trash_a_trashed_campaigns_audio(engine):
    """Same clock argument for the audio half of the sweep."""
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(
                db,
                audio_retention_mode=AUDIO_RETENTION_RETAIN_DAYS,
                audio_retention_days=1,
            )
            campaign.deleted_at = datetime.now(timezone.utc) - timedelta(days=2)
            audio_dir = _make_audio_dir()
            session = Session(
                campaign_id=campaign.id,
                title="Deleted Campaign's Audio",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                audio_file_path=str(audio_dir),
                audio_processing_status=AudioProcessingStatus.ready,
                transcript_updated_at=datetime.now(timezone.utc) - timedelta(days=30),
            )
            db.add(session)
            await db.commit()
            session_id = session.id

        await _enforce_retention_async()

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_processing_status != AudioProcessingStatus.trashed
            assert refreshed.audio_file_path is not None
    finally:
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


async def test_retention_does_not_delete_a_trashed_campaigns_trashed_audio(engine):
    """Pass 1 exemption: audio already in the *audio* trash, campaign in the
    *campaign* trash.

    Two independent graces, and the campaign's is the one that must win. A GM
    who trashed a recording and then deleted the campaign has a single undo to
    perform — restoring the campaign — and it has to bring the recording back
    with it. Without this the audio grace expires first and the bytes go while
    the campaign is still sitting restorable in the trash.
    """
    session_dir = _make_audio_dir()
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(db)
            campaign.deleted_at = datetime.now(timezone.utc) - timedelta(days=1)
            session = Session(
                campaign_id=campaign.id,
                title="Trashed Audio In A Trashed Campaign",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                audio_file_path=str(session_dir),
                audio_processing_status=AudioProcessingStatus.trashed,
                # Well past the audio trash grace, so pass 1 would sweep it.
                audio_trashed_at=datetime.now(timezone.utc) - timedelta(days=90),
                audio_deletion_warned_at=datetime.now(timezone.utc)
                - timedelta(days=86),
            )
            db.add(session)
            await db.commit()

        await _enforce_retention_async()

        assert session_dir.exists()
        assert list(session_dir.glob("*.wav"))
    finally:
        import shutil

        shutil.rmtree(session_dir, ignore_errors=True)
        if campaign is not None:
            await _cleanup(campaign.id, user.id)
