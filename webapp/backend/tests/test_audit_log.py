"""Tests for the audit log: model columns, service filters/pagination,
the admin endpoint, coverage sites, and pruning (#120).
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.campaign import Campaign
from app.models.user import User
from app.services import audit_service


# ── Model / column persistence ──────────────────────────────────────────────


async def test_new_columns_persist(db: AsyncSession):
    campaign_id = uuid.uuid4()
    entry = AuditLog(
        actor_id=None,
        event="test.event",
        description="test",
        campaign_id=campaign_id,
        target_type="campaign",
        target_id=str(campaign_id),
    )
    db.add(entry)
    await db.flush()
    await db.refresh(entry)

    assert entry.campaign_id == campaign_id
    assert entry.target_type == "campaign"
    assert entry.target_id == str(campaign_id)


async def test_log_event_populates_campaign_and_target(db: AsyncSession):
    campaign_id = uuid.uuid4()
    entry = await audit_service.log_event(
        db,
        event="campaign.deleted",
        description="Campaign deleted",
        campaign_id=campaign_id,
        target_type="campaign",
        target_id=str(campaign_id),
        context={"campaign_name": "Foo"},
    )
    assert entry.campaign_id == campaign_id
    assert entry.target_type == "campaign"
    assert entry.target_id == str(campaign_id)
    assert entry.context == {"campaign_name": "Foo"}


async def test_log_event_new_kwargs_default_to_none(db: AsyncSession):
    """Old-style calls (positional event/description, no new kwargs) still work
    and leave the new columns null — backward compatibility for the 7
    pre-existing call sites."""
    entry = await audit_service.log_event(
        db,
        "admin.role.granted",
        "Admin granted for user X",
        actor_id=None,
        context={"target_user_id": "abc"},
    )
    assert entry.campaign_id is None
    assert entry.target_type is None
    assert entry.target_id is None
    assert entry.event == "admin.role.granted"


# ── Existing call sites (representative smoke tests) ────────────────────────


async def test_role_grant_still_logs_audit_event(
    admin_client: AsyncClient, player_user: User, db: AsyncSession
):
    resp = await admin_client.patch(
        f"/api/admin/users/{player_user.id}/admin?is_admin=true",
    )
    assert resp.status_code == 200

    rows = (
        (
            await db.execute(
                select(AuditLog).where(AuditLog.event == "admin.role.granted")
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].campaign_id is None  # not a campaign-scoped event


async def test_campaign_archive_still_logs_and_now_sets_campaign_id(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/archive")
    assert resp.status_code == 200

    rows = (
        (
            await db.execute(
                select(AuditLog).where(AuditLog.event == "campaign.archived")
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].campaign_id == campaign.id


# ── Headline 10 (#795): admin writes that recorded nothing until now ─────────
#
# The audit log's lead says changes to this server "are recorded here and
# nowhere else" — these were the exceptions. One event, the right actor, per
# endpoint.


async def _one_event(db: AsyncSession, event: str) -> AuditLog:
    rows = (
        (await db.execute(select(AuditLog).where(AuditLog.event == event)))
        .scalars()
        .all()
    )
    assert len(rows) == 1, f"expected exactly one {event!r}, found {len(rows)}"
    return rows[0]


async def test_audio_retention_put_is_audited(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    resp = await admin_client.put(
        "/api/admin/settings/audio-retention", json={"days": 14}
    )
    assert resp.status_code == 200

    row = await _one_event(db, "admin.settings.audio_retention.updated")
    assert row.actor_id == admin_user.id


async def test_retention_policy_put_is_audited(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    resp = await admin_client.put(
        "/api/admin/settings/retention",
        json={
            "audio_mode": "retain_days",
            "audio_days": 30,
            "transcript_mode": "retain_indefinitely",
            "transcript_months": 0,
        },
    )
    assert resp.status_code == 200

    row = await _one_event(db, "admin.settings.retention.updated")
    assert row.actor_id == admin_user.id


async def test_audio_restore_is_audited(
    admin_client: AsyncClient, admin_user: User, campaign: Campaign, db: AsyncSession
):
    from pathlib import Path

    from app.config import settings
    from app.models.session import (
        AudioProcessingStatus,
        SchedulingMode,
        Session,
        SessionStatus,
    )

    # Its audio has to be there to come back (#1591).
    audio = Path(settings.audio_temp_dir) / str(uuid.uuid4())
    audio.mkdir(parents=True)
    (audio / "1.wav").write_bytes(b"RIFF")
    s = Session(
        campaign_id=campaign.id,
        title="Trashed",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=admin_user.id,
        audio_file_path=str(audio),
        audio_processing_status=AudioProcessingStatus.trashed,
    )
    db.add(s)
    await db.flush()

    resp = await admin_client.post(f"/api/admin/sessions/{s.id}/audio/restore")
    assert resp.status_code == 200

    row = await _one_event(db, "admin.audio.restored")
    assert row.actor_id == admin_user.id
    assert row.target_type == "session"
    assert row.target_id == str(s.id)


async def test_audio_retry_is_audited(
    admin_client: AsyncClient,
    admin_user: User,
    failed_audio_session,
    db: AsyncSession,
):
    from pathlib import Path
    from unittest.mock import patch

    from app.config import settings

    audio_dir = Path(settings.audio_temp_dir) / str(failed_audio_session.id)
    audio_dir.mkdir(parents=True, exist_ok=True)
    failed_audio_session.audio_file_path = str(audio_dir)
    await db.flush()

    with patch("app.tasks.recording_tasks.process_audio") as mock_task:
        mock_task.delay = lambda *a, **kw: None
        resp = await admin_client.post(
            f"/api/admin/sessions/{failed_audio_session.id}/audio/retry"
        )
    assert resp.status_code == 202

    row = await _one_event(db, "admin.audio.reprocess_queued")
    assert row.actor_id == admin_user.id
    assert row.target_id == str(failed_audio_session.id)


async def test_lore_pipeline_mode_put_is_audited(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    resp = await admin_client.put(
        "/api/admin/settings/lore-pipeline", json={"mode": "single_pass"}
    )
    assert resp.status_code == 200

    row = await _one_event(db, "admin.settings.lore_pipeline.updated")
    assert row.actor_id == admin_user.id


async def test_summarisation_mode_put_is_audited(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    resp = await admin_client.put(
        "/api/admin/settings/summarisation", json={"mode": "prose"}
    )
    assert resp.status_code == 200

    row = await _one_event(db, "admin.settings.summarisation.updated")
    assert row.actor_id == admin_user.id


async def test_backup_run_is_audited(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    from unittest.mock import patch

    with patch("app.tasks.cleanup_tasks.run_scheduled_backup") as mock_task:
        mock_task.delay = lambda *a, **kw: None
        resp = await admin_client.post("/api/admin/backup/run")
    assert resp.status_code == 202

    row = await _one_event(db, "admin.backup.run_queued")
    assert row.actor_id == admin_user.id


async def test_test_email_is_audited(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    from unittest.mock import MagicMock, patch

    from app.models.app_setting import AppSetting
    from app.services import settings_service

    db.add(
        AppSetting(
            key=settings_service.KEY_SMTP,
            value={
                "host": "smtp.example.com",
                "port": 587,
                "username": "",
                "password": "",
                "from_address": "sender@example.com",
                "use_tls": False,
            },
        )
    )
    await db.flush()

    mock_smtp = MagicMock()
    mock_smtp.__enter__ = MagicMock(return_value=mock_smtp)
    mock_smtp.__exit__ = MagicMock(return_value=None)

    with patch("smtplib.SMTP", return_value=mock_smtp):
        resp = await admin_client.post("/api/admin/settings/notifications/test-email")
    assert resp.status_code == 200
    assert resp.json() == {"sent": True, "error": None}

    row = await _one_event(db, "admin.settings.notifications.test_email_sent")
    assert row.actor_id == admin_user.id


# ── Service: filters + pagination ───────────────────────────────────────────


async def _seed_events(db: AsyncSession, campaign_a_id, campaign_b_id):
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    events = []
    for i in range(5):
        e = AuditLog(
            event=f"admin.thing.{i}",
            description=f"event {i}",
            created_at=base + timedelta(minutes=i),
            campaign_id=campaign_a_id if i % 2 == 0 else campaign_b_id,
        )
        db.add(e)
        events.append(e)
    await db.flush()
    return events


async def test_get_recent_events_filters_by_campaign_id(db: AsyncSession):
    campaign_a = uuid.uuid4()
    campaign_b = uuid.uuid4()
    await _seed_events(db, campaign_a, campaign_b)

    rows = await audit_service.get_recent_events(db, campaign_id=campaign_a, limit=100)
    assert len(rows) == 3
    assert all(r.campaign_id == campaign_a for r in rows)


async def test_get_recent_events_filters_by_since_until(db: AsyncSession):
    campaign_a = uuid.uuid4()
    campaign_b = uuid.uuid4()
    events = await _seed_events(db, campaign_a, campaign_b)

    since = events[1].created_at
    until = events[3].created_at
    rows = await audit_service.get_recent_events(
        db, since=since, until=until, limit=100
    )
    assert len(rows) == 3  # events[1], events[2], events[3]


async def test_get_recent_events_offset_pagination_and_count(db: AsyncSession):
    # The retention sweep's tests commit rows of their own. Undone with the test.
    await db.execute(delete(AuditLog))
    campaign_a = uuid.uuid4()
    campaign_b = uuid.uuid4()
    await _seed_events(db, campaign_a, campaign_b)

    total = await audit_service.count_events(db)
    assert total == 5

    page1 = await audit_service.get_recent_events(db, limit=2, offset=0)
    page2 = await audit_service.get_recent_events(db, limit=2, offset=2)
    assert len(page1) == 2
    assert len(page2) == 2
    ids1 = {e.id for e in page1}
    ids2 = {e.id for e in page2}
    assert ids1.isdisjoint(ids2)

    # Newest first: event 4 (latest created_at) comes first.
    assert page1[0].description == "event 4"


# ── Endpoint ─────────────────────────────────────────────────────────────────


async def test_admin_audit_log_requires_admin(player_client: AsyncClient):
    resp = await player_client.get("/api/admin/audit-log")
    assert resp.status_code == 403


async def test_admin_audit_log_filters_pagination_total_count(
    admin_client: AsyncClient, db: AsyncSession
):
    campaign_a = uuid.uuid4()
    campaign_b = uuid.uuid4()
    await _seed_events(db, campaign_a, campaign_b)

    resp = await admin_client.get(
        f"/api/admin/audit-log?campaign_id={campaign_a}&limit=2&offset=0"
    )
    assert resp.status_code == 200
    assert resp.headers["X-Total-Count"] == "3"
    body = resp.json()
    assert len(body) == 2
    for entry in body:
        assert entry["campaign_id"] == str(campaign_a)
        assert "target_type" in entry
        assert "target_id" in entry

    resp2 = await admin_client.get(
        f"/api/admin/audit-log?campaign_id={campaign_a}&limit=2&offset=2"
    )
    assert resp2.status_code == 200
    assert resp2.headers["X-Total-Count"] == "3"
    assert len(resp2.json()) == 1


@pytest.mark.parametrize("query", ["limit=-1", "limit=0", "offset=-1"])
async def test_audit_paging_below_the_start_is_refused(
    admin_client: AsyncClient, query: str
):
    resp = await admin_client.get(f"/api/admin/audit-log?{query}")
    assert resp.status_code == 422


@pytest.mark.parametrize(
    ("category", "event"),
    [
        ("retention_and_backup", "admin.backup.run_queued"),
        ("retention_and_backup", "audio.orphans_reconciled"),
        ("retention_and_backup", "member.recordings_erased"),
        ("settings", "admin.bot_key.regenerated"),
        ("ai", "ai.request_failed"),
        ("settings", "admin.foundry_world.local_trust"),
    ],
)
async def test_an_event_is_under_its_heading(
    admin_client: AsyncClient, db: AsyncSession, category: str, event: str
):
    await audit_service.log_event(db, event=event, description="x")
    resp = await admin_client.get(f"/api/admin/audit-log?category={category}")
    assert event in {row["event"] for row in resp.json()}


def test_every_admin_event_is_under_some_heading():
    """An event no heading covers shows only under "Anything" (#1632)."""
    import re
    from pathlib import Path

    from app.services.audit_service import CATEGORY_EVENT_PREFIXES

    prefixes = tuple(p for group in CATEGORY_EVENT_PREFIXES.values() for p in group)
    source = Path(__file__).resolve().parents[1] / "app"
    names = {
        name
        for path in source.rglob("*.py")
        for name in re.findall(r'event=f?"(admin\.[a-z_.]+)', path.read_text("utf-8"))
    }
    assert "admin.bot_key.regenerated" in names
    assert not {n for n in names if not n.startswith(prefixes)}


async def test_percent_and_underscore_are_letters_in_the_audit_filters(
    admin_client: AsyncClient, admin_user: User, campaign: Campaign, db: AsyncSession
):
    await audit_service.log_event(
        db,
        event="admin.role.granted",
        description="x",
        actor_id=admin_user.id,
        campaign_id=campaign.id,
    )
    for query in ("event=admin%25", "event=admin_role", "actor=%25", "campaign=%25"):
        resp = await admin_client.get(f"/api/admin/audit-log?{query}")
        assert resp.status_code == 200
        assert resp.json() == [], query


# ── Coverage: newly-wired sites ─────────────────────────────────────────────


async def test_campaign_delete_logs_exactly_one_entry(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """Deleting a campaign is now a trash, and audits as `campaign.trashed` (#405).

    Renamed from ...hard_delete... deliberately: the event name is the audit
    log's answer to "did we still have this the next day", and calling a
    recoverable trash a hard delete is exactly the conflation #405 removed.
    """
    campaign_id = campaign.id
    resp = await gm_client.delete(
        f"/api/campaigns/{campaign_id}", params={"confirm_name": campaign.name}
    )
    assert resp.status_code == 204

    rows = (
        (await db.execute(select(AuditLog).where(AuditLog.event == "campaign.trashed")))
        .scalars()
        .all()
    )
    assert len(rows) == 1
    entry = rows[0]
    assert entry.campaign_id == campaign_id
    assert entry.target_type == "campaign"
    assert entry.target_id == str(campaign_id)


async def test_restoring_a_campaign_from_the_trash_is_logged(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """#1600: the record of who brought a deleted campaign back."""
    campaign.deleted_at = datetime.now(timezone.utc)
    await db.flush()

    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/undelete")
    assert resp.status_code == 200

    entry = await db.scalar(
        select(AuditLog).where(AuditLog.event == "campaign.untrashed")
    )
    assert entry is not None
    assert entry.campaign_id == campaign.id
    assert entry.actor_id == gm_user.id
    assert entry.target_id == str(campaign.id)


async def test_backup_settings_update_logs_entry_without_secrets(
    admin_client: AsyncClient, db: AsyncSession
):
    resp = await admin_client.put(
        "/api/admin/backup/config",
        json={
            "enabled": True,
            "destination_path": "backups/test-audit",
            "retention_count": 3,
        },
    )
    assert resp.status_code == 200

    rows = (
        (
            await db.execute(
                select(AuditLog).where(
                    AuditLog.event == "admin.settings.backup.updated"
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    entry = rows[0]
    # Backup config carries no secrets, but assert the context doesn't leak
    # anything resembling key material regardless.
    assert "api_key" not in (entry.context or {})
    assert "password" not in (entry.context or {})
    assert entry.context["retention_count"] == 3


# ── Pruning task ─────────────────────────────────────────────────────────────


async def test_prune_audit_log_deletes_only_old_rows_and_is_idempotent():
    from app.tasks.cleanup_tasks import _prune_audit_log_async

    now = datetime.now(timezone.utc)
    old_id = uuid.uuid4()
    recent_id = uuid.uuid4()
    # Just inside the default two-year window (#1600).
    inside_id = uuid.uuid4()

    async with AsyncSessionLocal() as db:
        db.add(
            AuditLog(
                id=inside_id,
                event="test.inside",
                description="nearly two years old",
                created_at=now - timedelta(days=365 * 2 - 10),
            )
        )
        db.add(
            AuditLog(
                id=old_id,
                event="test.old",
                description="old entry",
                created_at=now - timedelta(days=365 * 3),  # 3 years old
            )
        )
        db.add(
            AuditLog(
                id=recent_id,
                event="test.recent",
                description="recent entry",
                created_at=now - timedelta(days=1),
            )
        )
        await db.commit()

    try:
        await _prune_audit_log_async()

        async with AsyncSessionLocal() as db:
            remaining_ids = set((await db.execute(select(AuditLog.id))).scalars().all())
            assert old_id not in remaining_ids
            assert recent_id in remaining_ids
            assert inside_id in remaining_ids

            # The pruning run itself must not write an audit entry.
            prune_events = (
                (
                    await db.execute(
                        select(AuditLog).where(AuditLog.event.like("%prune%"))
                    )
                )
                .scalars()
                .all()
            )
            assert prune_events == []

        # Second run is idempotent: nothing left to delete for old_id, and the
        # recent row is untouched.
        await _prune_audit_log_async()
        async with AsyncSessionLocal() as db:
            remaining_ids = set((await db.execute(select(AuditLog.id))).scalars().all())
            assert recent_id in remaining_ids
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(
                AuditLog.__table__.delete().where(
                    AuditLog.id.in_([old_id, recent_id, inside_id])
                )
            )
            await db.commit()
