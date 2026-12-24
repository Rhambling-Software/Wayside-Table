"""One campaign can't stop the retention sweep for the others (#1587)."""

import shutil
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete as sa_delete, select

from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.services import settings_service
from app.services.settings_service import MAX_RETENTION_DAYS, MAX_RETENTION_MONTHS
from app.tasks import reminder_tasks
from app.tasks.reminder_tasks import _enforce_retention_async
from tests.test_retention import _cleanup, _make_audio_dir, _seed_campaign

HUGE = 3_000_000

NOW = datetime.now(timezone.utc)


def _session(campaign, user, **fields):
    return Session(
        campaign_id=campaign.id,
        title="Retention limits",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=user.id,
        **fields,
    )


@pytest.fixture
async def two_campaigns(engine):
    """A campaign with something to sweep on each side of one that may break.

    The sweep takes campaigns in no set order, so the healthy ones are two:
    whichever way round they come, one of them is after the broken one or both
    are before it, and the test asserts both.
    """
    made = []
    folders = []
    async with AsyncSessionLocal() as db:
        for days, months in ((30, 1), (None, None), (30, 1)):
            user, campaign = await _seed_campaign(
                db,
                audio_retention_mode="retain_days" if days else None,
                audio_retention_days=days,
                transcript_retention_mode="retain_months" if months else None,
                transcript_retention_months=months,
            )
            made.append((campaign.id, user.id))
            folder = _make_audio_dir()
            folders.append(folder)
            db.add(
                _session(
                    campaign,
                    user,
                    audio_file_path=str(folder),
                    audio_processing_status=AudioProcessingStatus.trashed,
                    audio_trashed_at=NOW - timedelta(days=60),
                    audio_deletion_warned_at=NOW - timedelta(days=56),
                )
            )
            db.add(
                _session(
                    campaign,
                    user,
                    transcript="[00:00:01] Mara: The old words.",
                    audio_processed_at=NOW - timedelta(days=400),
                    transcript_updated_at=NOW - timedelta(days=400),
                )
            )
        await db.commit()
    healthy = [made[0][0], made[2][0]]
    yield {
        "healthy": healthy,
        "other": made[1][0],
        "folders": folders,
    }
    for folder in folders:
        shutil.rmtree(folder, ignore_errors=True)
    for campaign_id, user_id in made:
        await _cleanup(campaign_id, user_id)


async def _state(campaign_id):
    async with AsyncSessionLocal() as db:
        rows = (
            (
                await db.execute(
                    select(Session).where(Session.campaign_id == campaign_id)
                )
            )
            .scalars()
            .all()
        )
        return {
            "audio": next(
                r.audio_processing_status for r in rows if r.transcript is None
            ),
            "binned": next(
                r.transcript_trashed_at is not None
                for r in rows
                if r.transcript is not None
            ),
        }


SWEPT = {"audio": AudioProcessingStatus.approved, "binned": True}


@pytest.mark.parametrize(
    "stored",
    [
        {"audio_retention_mode": "retain_days", "audio_retention_days": HUGE},
        {
            "transcript_retention_mode": "retain_months",
            "transcript_retention_months": HUGE,
        },
    ],
)
async def test_a_huge_number_already_stored_stops_nobody(two_campaigns, stored):
    async with AsyncSessionLocal() as db:
        campaign = await db.get(Campaign, two_campaigns["other"])
        for key, value in stored.items():
            setattr(campaign, key, value)
        # Something for the window to be measured against.
        db.add(
            Session(
                campaign_id=campaign.id,
                title="Kept",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=campaign.owner_id,
                audio_file_path=str(two_campaigns["folders"][1]) + "-kept",
                audio_processing_status=AudioProcessingStatus.ready,
                audio_processed_at=NOW - timedelta(days=400),
            )
        )
        await db.commit()

    await _enforce_retention_async()

    for campaign_id in two_campaigns["healthy"]:
        assert await _state(campaign_id) == SWEPT
    async with AsyncSessionLocal() as db:
        kept = await db.scalar(
            select(Session.audio_processing_status).where(
                Session.campaign_id == two_campaigns["other"], Session.title == "Kept"
            )
        )
    assert kept == AudioProcessingStatus.ready


async def test_a_campaign_that_fails_is_left_for_the_next_run(
    two_campaigns, monkeypatch
):
    """The others are finished, and its deleted files are recorded as deleted."""
    real = settings_service.get_effective_retention
    broken = two_campaigns["other"]

    async def sometimes(db, campaign):
        if campaign is not None and campaign.id == broken:
            raise OverflowError("date value out of range")
        return await real(db, campaign)

    monkeypatch.setattr(settings_service, "get_effective_retention", sometimes)
    started = datetime.now(timezone.utc)
    await _enforce_retention_async()

    for campaign_id in two_campaigns["healthy"]:
        assert await _state(campaign_id) == SWEPT
    # Its files went, and the row says so: they are saved before the windows.
    assert not two_campaigns["folders"][1].exists()
    assert await _state(broken) == {
        "audio": AudioProcessingStatus.approved,
        "binned": False,
    }
    async with AsyncSessionLocal() as db:
        entry = await db.scalar(
            select(AuditLog)
            .where(
                AuditLog.event == "retention.enforced", AuditLog.created_at >= started
            )
            .order_by(AuditLog.created_at.desc())
        )
        assert entry.context["campaigns_failed"] == 1
        assert "1 campaign(s) could not be swept" in entry.description
        await db.execute(sa_delete(AuditLog).where(AuditLog.id == entry.id))
        await db.commit()


async def test_a_window_half_done_when_it_fails_is_undone(two_campaigns, monkeypatch):
    """A campaign is swept whole or not at all, and counts only what was kept."""
    real = reminder_tasks._sweep_retention_windows
    broken = two_campaigns["healthy"][0]

    async def fails_at_the_end(db, campaign_id, *rest):
        done = await real(db, campaign_id, *rest)
        await db.flush()
        if campaign_id == broken:
            raise RuntimeError("no")
        return done

    monkeypatch.setattr(reminder_tasks, "_sweep_retention_windows", fails_at_the_end)
    await _enforce_retention_async()

    assert (await _state(broken))["binned"] is False
    assert await _state(two_campaigns["healthy"][1]) == SWEPT


async def _gm_campaign(db, gm_user):
    campaign = Campaign(name=f"Limits {uuid.uuid4()}", owner_id=gm_user.id)
    db.add(campaign)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=campaign.id, user_id=gm_user.id, role=MemberRole.gm)
    )
    await db.commit()
    return campaign


@pytest.mark.parametrize(
    "mode_key,mode,key,most",
    [
        (
            "audio_retention_mode",
            "retain_days",
            "audio_retention_days",
            MAX_RETENTION_DAYS,
        ),
        (
            "transcript_retention_mode",
            "retain_months",
            "transcript_retention_months",
            MAX_RETENTION_MONTHS,
        ),
    ],
)
async def test_a_campaign_cannot_be_given_more_than_the_most(
    gm_client, db, gm_user, mode_key, mode, key, most
):
    campaign = await _gm_campaign(db, gm_user)
    url = f"/api/campaigns/{campaign.id}"
    over = await gm_client.patch(url, json={mode_key: mode, key: most + 1})
    assert over.status_code == 422, over.text
    assert (
        await gm_client.patch(url, json={mode_key: mode, key: most})
    ).status_code == 200

    short = {"audio_retention_days": "audio", "transcript_retention_months": "tr"}[key]
    query = (
        {"audio_mode": mode, "audio_days": most + 1}
        if short == "audio"
        else {"transcript_mode": mode, "transcript_months": most + 1}
    )
    preview = await gm_client.get(f"{url}/retention-preview", params=query)
    assert preview.status_code == 422, preview.text


POLICY = {
    "audio_mode": "retain_days",
    "audio_days": 30,
    "transcript_mode": "retain_months",
    "transcript_months": 6,
    "max_audio_mode": "retain_days",
    "max_audio_days": 60,
    "max_transcript_mode": "retain_months",
    "max_transcript_months": 12,
}


async def test_the_instance_cannot_be_given_more_than_the_most(admin_client):
    for key, most in (
        ("audio_days", MAX_RETENTION_DAYS),
        ("max_audio_days", MAX_RETENTION_DAYS),
        ("transcript_months", MAX_RETENTION_MONTHS),
        ("max_transcript_months", MAX_RETENTION_MONTHS),
    ):
        answer = await admin_client.put(
            "/api/admin/settings/retention", json={**POLICY, key: most + 1}
        )
        assert answer.status_code == 422, (key, answer.text)
        if key.startswith("max_"):
            mode = key.replace("days", "mode").replace("months", "mode")
            preview = await admin_client.get(
                "/api/admin/settings/retention/preview",
                params={mode: POLICY[mode], key: most + 1},
            )
            assert preview.status_code == 422, (key, preview.text)
    trash = await admin_client.put(
        "/api/admin/settings/audio-retention", json={"days": MAX_RETENTION_DAYS + 1}
    )
    assert trash.status_code == 422


async def test_the_recordings_list_opens_over_a_huge_stored_number(
    admin_client, db, admin_user
):
    campaign = await _gm_campaign(db, admin_user)
    campaign.audio_retention_mode = "retain_days"
    campaign.audio_retention_days = HUGE
    db.add(
        _session(
            campaign,
            admin_user,
            audio_file_path="/tmp/audio/limits",
            audio_processing_status=AudioProcessingStatus.ready,
            audio_processed_at=NOW,
        )
    )
    await db.commit()
    answer = await admin_client.get("/api/admin/recordings")
    assert answer.status_code == 200, answer.text


async def test_huge_instance_settings_already_stored_are_read_as_the_most(db):
    await settings_service.set_setting(
        db,
        settings_service.KEY_AUDIO_RETENTION_POLICY,
        {
            "mode": "retain_days",
            "days": HUGE,
            "max_mode": "retain_days",
            "max_days": HUGE,
        },
    )
    await settings_service.set_setting(
        db,
        settings_service.KEY_TRANSCRIPT_RETENTION_POLICY,
        {
            "mode": "retain_months",
            "months": HUGE,
            "max_mode": "retain_months",
            "max_months": HUGE,
        },
    )
    for key in (
        settings_service.KEY_AUDIO_TRASH_RETENTION_DAYS,
        settings_service.KEY_TRASH_RETENTION_DAYS,
    ):
        await settings_service.set_setting(db, key, {"days": HUGE})
    policy = await settings_service.get_retention_defaults(db)
    assert (policy.audio_days, policy.max_audio_days) == (MAX_RETENTION_DAYS,) * 2
    assert (policy.transcript_months, policy.max_transcript_months) == (
        MAX_RETENTION_MONTHS,
    ) * 2
    assert (
        await settings_service.get_audio_trash_retention_days(db) == MAX_RETENTION_DAYS
    )
    assert await settings_service.get_trash_retention_days(db) == MAX_RETENTION_DAYS
