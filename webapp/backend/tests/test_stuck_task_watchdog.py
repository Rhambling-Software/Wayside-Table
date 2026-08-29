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

from sqlalchemy import delete as sa_delete, select, update as sa_update

from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import (
    AudioProcessingStatus,
    LoreGenerationStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.tasks.reminder_tasks import _unstick_lost_tasks_async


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
    campaign = Campaign(name=f"Watchdog Campaign {suffix}")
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
        await db.execute(sa_delete(Session).where(Session.campaign_id == campaign_id))
        await db.execute(
            sa_delete(CampaignMember).where(CampaignMember.campaign_id == campaign_id)
        )
        await db.execute(sa_delete(Campaign).where(Campaign.id == campaign_id))
        await db.execute(sa_delete(User).where(User.id == user_id))
        await db.commit()


async def _backdate(session_id, hours):
    """Age a row past the threshold.

    ``updated_at`` is set by the ORM on write, so the only honest way to
    simulate "this has been sitting for hours" is to move it explicitly.
    """
    async with AsyncSessionLocal() as db:
        await db.execute(
            sa_update(Session)
            .where(Session.id == session_id)
            .values(updated_at=datetime.now(timezone.utc) - timedelta(hours=hours))
        )
        await db.commit()


# ── The worker-loss scenario ──────────────────────────────────────────────────


async def test_a_session_stranded_in_processing_becomes_retryable(engine):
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

        assert counts == {"audio": 0, "lore": 0, "draft": 0, "workbench": 0}
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_processing_status == AudioProcessingStatus.approved
            assert refreshed.lore_generation_status == LoreGenerationStatus.ready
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
    from app.tasks.reminder_tasks import process_audio

    assert process_audio.max_retries >= 1
    autoretry = getattr(process_audio, "autoretry_for", ())
    assert autoretry, "process_audio should declare which errors are retryable"
    # Permanent failures stay permanent — retrying them just delays the honest
    # error the admin panel is waiting to show.
    assert Exception not in autoretry
    assert BaseException not in autoretry
