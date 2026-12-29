"""The watchdog that releases work a lost worker stranded (#398).

Celery acknowledged tasks on receipt, so a worker killed mid-job took the task
with it — nothing redelivered, nothing logged. The row had already been flipped
to an in-progress state on intake, and every retry path in the product requires
a terminal ``failed`` state and 409s on an in-progress one. A routine
``docker compose up -d --build`` during a long transcription was enough to
strand a session forever, with a manual UPDATE as the only exit.

``task_acks_late`` fixes the common case. These cover the backstop: whatever
redelivery cannot reach still has to become retryable on its own.
"""

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

from sqlalchemy import delete as sa_delete, select, update as sa_update

from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.generation_result import (
    GENERATION_STATUS_FAILED,
    GENERATION_STATUS_PENDING,
    GenerationResult,
)
from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_entry_draft import LoreDraftMode, LoreDraftStatus, LoreEntryDraft
from app.models.session import (
    AudioProcessingStatus,
    LoreGenerationStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.tasks import cleanup_tasks
from app.tasks.cleanup_tasks import _unstick_lost_tasks_async


async def _seed(db, **session_kwargs):
    suffix = uuid.uuid4()
    user = User(
        oidc_sub=f"wd-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="Watchdog GM",
        email=f"wd-{suffix}@test.example",
    )
    db.add(user)
    await db.flush()
    campaign = Campaign(name=f"Watchdog Campaign {suffix}", owner_id=user.id)
    db.add(campaign)
    await db.flush()
    db.add(CampaignMember(campaign_id=campaign.id, user_id=user.id, role=MemberRole.gm))
    session = Session(
        campaign_id=campaign.id,
        title="Stranded",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=user.id,
        **session_kwargs,
    )
    db.add(session)
    await db.commit()
    return user, campaign, session


async def _cleanup(campaign_id, user_id):
    async with AsyncSessionLocal() as db:
        # Children before parents — these tests are the only rows in play, so
        # ordering by hand is clearer than relying on cascade configuration.
        entry_ids = (
            (
                await db.execute(
                    select(LoreEntry.id).where(LoreEntry.campaign_id == campaign_id)
                )
            )
            .scalars()
            .all()
        )
        if entry_ids:
            await db.execute(
                sa_delete(LoreEntryDraft).where(
                    LoreEntryDraft.lore_entry_id.in_(entry_ids)
                )
            )
        await db.execute(
            sa_delete(LoreEntry).where(LoreEntry.campaign_id == campaign_id)
        )
        await db.execute(
            sa_delete(GenerationResult).where(
                GenerationResult.campaign_id == campaign_id
            )
        )
        await db.execute(sa_delete(Session).where(Session.campaign_id == campaign_id))
        await db.execute(
            sa_delete(CampaignMember).where(CampaignMember.campaign_id == campaign_id)
        )
        await db.execute(sa_delete(Campaign).where(Campaign.id == campaign_id))
        await db.execute(sa_delete(User).where(User.id == user_id))
        # The watchdog commits its own audit row, which would outlive the test.
        await db.execute(sa_delete(AuditLog).where(AuditLog.event == "tasks.unstuck"))
        await db.commit()


async def _backdate(session_id, hours):
    """Age a row past the threshold.

    ``updated_at`` is set by the ORM on write, so the only honest way to
    simulate "this has been sitting for hours" is to move it explicitly.
    """
    then = datetime.now(timezone.utc) - timedelta(hours=hours)
    async with AsyncSessionLocal() as db:
        await db.execute(
            sa_update(Session)
            .where(Session.id == session_id)
            .values(updated_at=then, audio_processing_progress_at=then)
        )
        await db.commit()


# ── The worker-loss scenario ──────────────────────────────────────────────────


async def test_a_session_stranded_in_processing_becomes_retryable(engine, monkeypatch):
    """The issue's scenario: a deploy during a three-hour transcription.

    Run against the pre-#398 code and this fails — there was no watchdog, and
    the row sat at ``processing`` until someone ran UPDATE by hand.
    """
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign, session = await _seed(
                db,
                audio_processing_status=AudioProcessingStatus.processing,
                audio_file_path="/tmp/questboard-audio-test/stranded",
            )
            session_id = session.id
        await _backdate(session_id, hours=12)

        told = AsyncMock()
        monkeypatch.setattr(cleanup_tasks, "_notify_gms_processing_failed", told)
        counts = await _unstick_lost_tasks_async()

        assert counts["audio"] == 1
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_processing_status == AudioProcessingStatus.failed
            # `failed` is what the GM and admin retry endpoints require; that is
            # the entire point of moving it there rather than anywhere else.
            assert "worker was lost" in refreshed.audio_processing_error
            # Nothing was destroyed on the way.
            assert refreshed.audio_file_path == "/tmp/questboard-audio-test/stranded"
        # Its GMs hear about it, as after any other failure (#1605).
        assert [call.args[1].id for call in told.await_args_list] == [session_id]
    finally:
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


async def test_a_job_still_within_the_threshold_is_left_alone(engine):
    """A long transcription is not a stuck one. Do not shoot the living."""
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign, session = await _seed(
                db, audio_processing_status=AudioProcessingStatus.processing
            )
            session_id = session.id
        await _backdate(session_id, hours=2)

        counts = await _unstick_lost_tasks_async()

        assert counts["audio"] == 0
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_processing_status == AudioProcessingStatus.processing
    finally:
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


async def test_lore_generation_states_are_covered_too(engine):
    """Four pipelines share the failure; one watchdog covers them."""
    for state in (
        LoreGenerationStatus.pending,
        LoreGenerationStatus.extracting,
        LoreGenerationStatus.matching,
    ):
        user = campaign = None
        try:
            async with AsyncSessionLocal() as db:
                user, campaign, session = await _seed(db, lore_generation_status=state)
                session_id = session.id
            await _backdate(session_id, hours=12)

            counts = await _unstick_lost_tasks_async()

            assert counts["lore"] == 1, f"{state} was not released"
            async with AsyncSessionLocal() as db:
                refreshed = await db.get(Session, session_id)
                assert refreshed.lore_generation_status == LoreGenerationStatus.failed
        finally:
            if campaign is not None:
                await _cleanup(campaign.id, user.id)


async def test_the_watchdog_is_idempotent_and_audits_once(engine):
    """A second pass finds nothing and writes no duplicate audit entry."""
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign, session = await _seed(
                db, audio_processing_status=AudioProcessingStatus.processing
            )
            session_id = session.id
        await _backdate(session_id, hours=12)

        first = await _unstick_lost_tasks_async()
        # Assert the first pass did something, or "the second pass changed
        # nothing" would hold just as well for a watchdog that never ran.
        assert first["audio"] == 1

        async with AsyncSessionLocal() as db:
            after_first = (
                (
                    await db.execute(
                        select(AuditLog).where(AuditLog.event == "tasks.unstuck")
                    )
                )
                .scalars()
                .all()
            )

        second = await _unstick_lost_tasks_async()
        assert sum(second.values()) == 0

        async with AsyncSessionLocal() as db:
            after_second = (
                (
                    await db.execute(
                        select(AuditLog).where(AuditLog.event == "tasks.unstuck")
                    )
                )
                .scalars()
                .all()
            )

        assert len(after_second) == len(after_first)
    finally:
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


async def test_a_terminal_row_is_never_touched(engine):
    """Approved, ready and failed rows are none of the watchdog's business."""
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign, session = await _seed(
                db,
                audio_processing_status=AudioProcessingStatus.approved,
                lore_generation_status=LoreGenerationStatus.ready,
            )
            session_id = session.id
        await _backdate(session_id, hours=24 * 30)

        counts = await _unstick_lost_tasks_async()

        assert counts == {
            "audio": 0,
            "lore": 0,
            "draft": 0,
            "workbench": 0,
            "map": 0,
            "import": 0,
            "backup": 0,
            "recompose": 0,
        }
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_processing_status == AudioProcessingStatus.approved
            assert refreshed.lore_generation_status == LoreGenerationStatus.ready
    finally:
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


async def test_a_wiki_draft_stranded_mid_generation_is_released(engine):
    """The draft branch, exercised for real rather than only queried.

    Without this, the terminal-row test walks the draft query but never the
    assignment beneath it, so a wrong column name here would pass CI and fail
    the first time a worker actually died.
    """
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign, session = await _seed(db)
            entry = LoreEntry(
                campaign_id=campaign.id,
                entry_type=LoreType.npc,
                title="Stranded Draft Subject",
                body="Body as it stood before the worker died.",
            )
            db.add(entry)
            await db.flush()
            draft = LoreEntryDraft(
                lore_entry_id=entry.id,
                status=LoreDraftStatus.generating,
                mode=LoreDraftMode.rephrase,
                current_title="Stranded Draft Subject",
                current_body="Three rounds of GM iteration live in here.",
                iteration_count=3,
            )
            db.add(draft)
            await db.commit()
            draft_id = draft.id
        async with AsyncSessionLocal() as db:
            await db.execute(
                sa_update(LoreEntryDraft)
                .where(LoreEntryDraft.id == draft_id)
                .values(updated_at=datetime.now(timezone.utc) - timedelta(hours=12))
            )
            await db.commit()

        counts = await _unstick_lost_tasks_async()

        assert counts["draft"] == 1
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(LoreEntryDraft, draft_id)
            assert refreshed.status == LoreDraftStatus.failed
            assert "worker was lost" in refreshed.last_error
            # The whole point of failing rather than discarding: the GM's
            # iteration survives, so retrying costs nothing they had done.
            assert (
                refreshed.current_body == "Three rounds of GM iteration live in here."
            )
            assert refreshed.iteration_count == 3
    finally:
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


async def test_a_workbench_generation_stranded_pending_is_released(engine):
    """The workbench branch, likewise exercised rather than only queried."""
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign, session = await _seed(db)
            result = GenerationResult(
                campaign_id=campaign.id,
                tool_id="npc_generator",
                params={"prompt": "a suspicious innkeeper"},
                status=GENERATION_STATUS_PENDING,
            )
            db.add(result)
            await db.commit()
            result_id = result.id
        async with AsyncSessionLocal() as db:
            # This one ages on created_at — a pending row is never rewritten,
            # so it has no later timestamp to age on.
            await db.execute(
                sa_update(GenerationResult)
                .where(GenerationResult.id == result_id)
                .values(created_at=datetime.now(timezone.utc) - timedelta(hours=12))
            )
            await db.commit()

        counts = await _unstick_lost_tasks_async()

        assert counts["workbench"] == 1
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(GenerationResult, result_id)
            assert refreshed.status == GENERATION_STATUS_FAILED
            assert "worker was lost" in refreshed.error
            assert refreshed.params == {"prompt": "a suspicious innkeeper"}
    finally:
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


# ── The Celery settings this backstop exists alongside ────────────────────────


def test_acks_late_is_enabled_with_the_bounds_that_make_it_safe():
    """acks_late alone turns a poison task into an infinite redelivery loop.

    Asserted together because shipping the first without the others would be a
    regression, not a fix: a task that kills its worker would come back and kill
    the next one indefinitely.
    """
    from app.tasks.celery_app import celery_app

    conf = celery_app.conf
    assert conf.task_acks_late is True
    assert conf.task_reject_on_worker_lost is True
    # A time limit converts a poison job into an ordinary failure the existing
    # on_failure paths can record.
    assert conf.task_time_limit is not None
    assert conf.task_soft_time_limit is not None
    assert conf.task_soft_time_limit < conf.task_time_limit
    # Generous enough never to cut off a legitimate full-length recording
    # (max_recording_hours is 6).
    assert conf.task_soft_time_limit >= 6 * 3600
    # One long task in flight per worker, so a loss redelivers one job.
    assert conf.worker_prefetch_multiplier == 1


def test_the_watchdog_is_on_the_beat_schedule():
    """A watchdog nobody runs is not a watchdog."""
    from app.tasks.celery_app import celery_app

    entries = celery_app.conf.beat_schedule
    watchdog = [
        e
        for e in entries.values()
        if e["task"] == "app.tasks.reminder_tasks.unstick_lost_tasks"
    ]
    assert watchdog, "unstick_lost_tasks is not scheduled"
    # Hourly: a GM watching "Processing…" for a day has already filed a ticket.
    assert watchdog[0]["schedule"] <= 3600.0


def test_process_audio_retries_only_transport_errors():
    """A network blip and a malformed input must not share an outcome."""
    from app.tasks.recording_tasks import process_audio

    assert process_audio.max_retries >= 1
    autoretry = getattr(process_audio, "autoretry_for", ())
    assert autoretry, "process_audio should declare which errors are retryable"
    # Permanent failures stay permanent — retrying them just delays the honest
    # error the admin panel is waiting to show.
    assert Exception not in autoretry
    assert BaseException not in autoretry


async def test_a_lost_regenerate_is_released(engine):
    """Its GM waited on "Regenerating…" with nothing running (#1697)."""
    async with AsyncSessionLocal() as db:
        user, campaign, session = await _seed(
            db,
            summary_recompose_status="pending",
            summary_recompose_requested_at=datetime.now(timezone.utc)
            - timedelta(hours=24),
        )
    try:
        assert (await _unstick_lost_tasks_async())["recompose"] == 1
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session.id)
            assert refreshed.summary_recompose_status == "failed"
            assert "worker was lost" in refreshed.summary_recompose_error
    finally:
        await _cleanup(campaign.id, user.id)


async def test_one_sweep_that_fails_leaves_the_others_their_work(engine, monkeypatch):
    """They shared one commit, so any error lost the hour for all (#1697)."""
    from app.services import summary_recompose_service

    def _broken(session, message):
        raise RuntimeError("bad row")

    monkeypatch.setattr(summary_recompose_service, "mark_failed", _broken)
    async with AsyncSessionLocal() as db:
        user, campaign, session = await _seed(
            db,
            lore_generation_status=LoreGenerationStatus.matching,
            summary_recompose_status="pending",
            summary_recompose_requested_at=datetime.now(timezone.utc)
            - timedelta(hours=24),
        )
    try:
        await _backdate(session.id, hours=24)
        counts = await _unstick_lost_tasks_async()
        assert (counts["lore"], counts["recompose"]) == (1, 0)
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session.id)
            assert refreshed.lore_generation_status == LoreGenerationStatus.failed
    finally:
        await _cleanup(campaign.id, user.id)


async def test_a_regenerate_that_may_still_be_running_is_left(engine):
    async with AsyncSessionLocal() as db:
        user, campaign, session = await _seed(
            db,
            summary_recompose_status="pending",
            summary_recompose_requested_at=datetime.now(timezone.utc),
        )
    try:
        assert (await _unstick_lost_tasks_async())["recompose"] == 0
    finally:
        await _cleanup(campaign.id, user.id)
