"""Tests for admin-only endpoints (users, settings, recordings)."""

import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.app_setting import AppSetting
from app.models.campaign import Campaign
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.services import settings_service


# ── Auth enforcement ───────────────────────────────────────────────────────────


async def test_admin_users_requires_admin(gm_client: AsyncClient):
    resp = await gm_client.get("/api/admin/users")
    assert resp.status_code == 403


async def test_admin_users_requires_auth(anon_client: AsyncClient):
    resp = await anon_client.get("/api/admin/users")
    assert resp.status_code == 401


# ── User management ────────────────────────────────────────────────────────────


async def test_admin_list_users(admin_client: AsyncClient, gm_user: User):
    resp = await admin_client.get("/api/admin/users")
    assert resp.status_code == 200
    users = resp.json()
    assert any(u["id"] == str(gm_user.id) for u in users)


async def test_admin_set_admin_status(
    admin_client: AsyncClient, gm_user: User, admin_user: User
):
    resp = await admin_client.patch(
        f"/api/admin/users/{gm_user.id}/admin",
        params={"is_admin": True},
    )
    assert resp.status_code == 200
    assert resp.json()["is_admin"] is True


async def test_admin_set_admin_user_not_found(admin_client: AsyncClient):
    resp = await admin_client.patch(
        f"/api/admin/users/{uuid.uuid4()}/admin",
        params={"is_admin": True},
    )
    assert resp.status_code == 404


async def test_admin_get_user_detail(admin_client: AsyncClient, gm_user: User):
    resp = await admin_client.get(f"/api/admin/users/{gm_user.id}/details")
    assert resp.status_code == 200
    data = resp.json()
    assert data["user"]["id"] == str(gm_user.id)
    assert "campaigns" in data


async def test_admin_get_user_detail_not_found(admin_client: AsyncClient):
    resp = await admin_client.get(f"/api/admin/users/{uuid.uuid4()}/details")
    assert resp.status_code == 404


# ── Notification settings ──────────────────────────────────────────────────────


async def test_admin_get_notification_settings_defaults(admin_client: AsyncClient):
    resp = await admin_client.get("/api/admin/settings/notifications")
    assert resp.status_code == 200
    data = resp.json()
    assert "smtp" in data
    assert data["smtp"]["configured"] is False


async def test_admin_set_notification_settings(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/settings/notifications",
        json={
            "smtp": {
                "host": "smtp.example.com",
                "port": 587,
                "username": "user@example.com",
                "password": "secret",
                "from_address": "noreply@example.com",
                "use_tls": True,
            }
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["smtp"]["host"] == "smtp.example.com"
    assert data["smtp"]["configured"] is True


async def test_admin_notification_settings_non_admin_forbidden(gm_client: AsyncClient):
    resp = await gm_client.get("/api/admin/settings/notifications")
    assert resp.status_code == 403


# ── Bot settings ───────────────────────────────────────────────────────────────


async def test_admin_get_bot_settings(admin_client: AsyncClient):
    resp = await admin_client.get("/api/admin/settings/bot")
    assert resp.status_code == 200
    data = resp.json()
    assert "bot_token_configured" in data
    assert "api_key_configured" in data


async def test_admin_set_bot_url(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={"bot_url": "http://bot:8080"},
    )
    assert resp.status_code == 200
    assert resp.json()["bot_url"] == "http://bot:8080"


async def test_admin_set_bot_url_rejects_localhost(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={"bot_url": "http://localhost:8080"},
    )
    assert resp.status_code == 400
    assert "not allowed" in resp.json()["detail"]


async def test_admin_set_whisper_url_rejects_private_ip(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={"whisper_endpoint_url": "http://10.0.0.5:9000"},
    )
    assert resp.status_code == 400
    assert "not allowed" in resp.json()["detail"]


async def test_admin_set_whisper_url_allows_private_ip_when_enabled(
    admin_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "allow_private_service_urls", True)
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={"whisper_endpoint_url": "http://10.0.0.5:9000"},
    )
    assert resp.status_code == 200
    assert resp.json()["whisper_endpoint_url"] == "http://10.0.0.5:9000"


async def test_admin_set_llm_url_allows_internal_service_hostname(
    admin_client: AsyncClient,
):
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={"llm_endpoint_url": "http://ollama:11434", "llm_model": "llama3"},
    )
    assert resp.status_code == 200
    assert resp.json()["llm_endpoint_url"] == "http://ollama:11434"


async def test_admin_set_llm_url_allows_configured_trusted_internal_hostname(
    admin_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "trusted_internal_service_hosts", "qwen35")
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={"llm_endpoint_url": "http://qwen35:8000", "llm_model": "qwen3.5"},
    )
    assert resp.status_code == 200
    assert resp.json()["llm_endpoint_url"] == "http://qwen35:8000"


async def test_admin_regenerate_bot_api_key(
    admin_client: AsyncClient, db: AsyncSession
):
    resp = await admin_client.post("/api/admin/settings/bot/regenerate-key")
    assert resp.status_code == 200
    data = resp.json()
    assert "api_key" in data
    assert len(data["api_key"]) == 64  # secrets.token_hex(32) = 64 hex chars


async def test_admin_bot_ping_no_url_configured(admin_client: AsyncClient):
    resp = await admin_client.get("/api/admin/settings/bot/ping")
    assert resp.status_code == 200
    assert resp.json()["reachable"] is False


async def test_admin_bot_ping_with_url(admin_client: AsyncClient, db: AsyncSession):
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(return_value=mock_response)

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/ping")

    assert resp.status_code == 200
    data = resp.json()
    assert data["reachable"] is True


async def test_admin_bot_ping_connect_error(
    admin_client: AsyncClient, db: AsyncSession
):
    import httpx

    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(side_effect=httpx.ConnectError("refused"))

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/ping")

    assert resp.status_code == 200
    assert resp.json()["reachable"] is False
    assert "Connection refused" in resp.json()["error"]


# ── Bot identity (IS-394) ─────────────────────────────────────────────────────
#
# "Connected" from /ping only proves the bot's unauthenticated /health
# answers (headline 3). /identity calls through to the bot's own
# authenticated route and can tell "wrong key" and "an older bot" apart from
# "actually signed in to Discord" — mocked the way the ping tests mock it.


async def test_admin_bot_identity_no_url_configured(admin_client: AsyncClient):
    resp = await admin_client.get("/api/admin/settings/bot/identity")
    assert resp.status_code == 200
    data = resp.json()
    assert data["reachable"] is False
    assert data["key_ok"] is None


async def test_admin_bot_identity_ready(admin_client: AsyncClient, db: AsyncSession):
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "discord": "ready",
        "user": "QuestBoard Dev#0420",
        "user_id": "123456",
        "guild_count": 2,
    }
    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(return_value=mock_response)

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/identity")

    assert resp.status_code == 200
    data = resp.json()
    assert data == {
        "reachable": True,
        "key_ok": True,
        "discord": "ready",
        "user": "QuestBoard Dev#0420",
        "guild_count": 2,
        "detail": None,
    }


async def test_admin_bot_identity_wrong_key(
    admin_client: AsyncClient, db: AsyncSession
):
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_response = MagicMock()
    mock_response.status_code = 401
    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(return_value=mock_response)

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/identity")

    assert resp.status_code == 200
    data = resp.json()
    assert data["reachable"] is True
    assert data["key_ok"] is False
    assert "does not have this server's key" in data["detail"]


async def test_admin_bot_identity_older_bot(
    admin_client: AsyncClient, db: AsyncSession
):
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_response = MagicMock()
    mock_response.status_code = 404
    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(return_value=mock_response)

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/identity")

    assert resp.status_code == 200
    data = resp.json()
    assert data["reachable"] is True
    assert data["key_ok"] is None
    assert "older than the server" in data["detail"]


async def test_admin_bot_identity_connect_error(
    admin_client: AsyncClient, db: AsyncSession
):
    import httpx

    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(side_effect=httpx.ConnectError("refused"))

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/identity")

    assert resp.status_code == 200
    data = resp.json()
    assert data["reachable"] is False
    assert "didn't answer" in data["detail"]


async def test_admin_bot_identity_non_admin_forbidden(gm_client: AsyncClient):
    resp = await gm_client.get("/api/admin/settings/bot/identity")
    assert resp.status_code == 403


# ── Test email ─────────────────────────────────────────────────────────────────


async def test_admin_send_test_email_no_smtp(admin_client: AsyncClient):
    resp = await admin_client.post("/api/admin/settings/notifications/test-email")
    assert resp.status_code == 400


async def test_admin_send_test_email_no_email_address(
    admin_client: AsyncClient, db: AsyncSession, admin_user: User
):
    admin_user.email = None
    await db.flush()

    db.add(
        AppSetting(
            key=settings_service.KEY_SMTP,
            value={
                "host": "smtp.example.com",
                "port": 587,
                "username": "",
                "password": "",
                "from_address": "",
                "use_tls": True,
            },
        )
    )
    await db.flush()

    resp = await admin_client.post("/api/admin/settings/notifications/test-email")
    assert resp.status_code == 400


@patch("app.tasks.reminder_tasks.send_test_email")
async def test_admin_send_test_email_success(
    mock_task, admin_client: AsyncClient, db: AsyncSession
):
    mock_task.delay = lambda *a, **kw: None
    db.add(
        AppSetting(
            key=settings_service.KEY_SMTP,
            value={
                "host": "smtp.example.com",
                "port": 587,
                "username": "",
                "password": "",
                "from_address": "",
                "use_tls": True,
            },
        )
    )
    await db.flush()

    resp = await admin_client.post("/api/admin/settings/notifications/test-email")
    assert resp.status_code == 202


# ── Recordings ─────────────────────────────────────────────────────────────────


async def test_admin_list_recordings_empty(admin_client: AsyncClient):
    resp = await admin_client.get("/api/admin/recordings")
    assert resp.status_code == 200
    assert resp.json() == []


async def test_admin_list_recordings(
    admin_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
):
    resp = await admin_client.get("/api/admin/recordings")
    assert resp.status_code == 200
    recordings = resp.json()
    assert any(r["session_id"] == str(ready_audio_session.id) for r in recordings)


async def test_admin_restore_audio(
    admin_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    s = Session(
        campaign_id=campaign.id,
        title="Trashed",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        audio_file_path="/tmp/questboard-audio-test/t.mp3",
        audio_processing_status=AudioProcessingStatus.trashed,
    )
    db.add(s)
    await db.flush()

    resp = await admin_client.post(f"/api/admin/sessions/{s.id}/audio/restore")
    assert resp.status_code == 200


async def test_admin_restore_audio_wrong_status(
    admin_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
):
    resp = await admin_client.post(
        f"/api/admin/sessions/{ready_audio_session.id}/audio/restore"
    )
    assert resp.status_code == 409


@patch("app.tasks.reminder_tasks.process_audio")
async def test_admin_retry_audio(
    mock_task,
    admin_client: AsyncClient,
    campaign: Campaign,
    failed_audio_session: Session,
    db: AsyncSession,
):
    from datetime import datetime, timedelta, timezone

    mock_task.delay = lambda *a, **kw: None
    audio_dir = Path(settings.audio_temp_dir) / str(failed_audio_session.id)
    audio_dir.mkdir(parents=True, exist_ok=True)
    failed_audio_session.audio_file_path = str(audio_dir)
    # Same as the GM retry: a new run restarts the elapsed timer (#534).
    stale = datetime.now(timezone.utc) - timedelta(days=1)
    failed_audio_session.audio_processing_started_at = stale
    await db.flush()
    resp = await admin_client.post(
        f"/api/admin/sessions/{failed_audio_session.id}/audio/retry"
    )
    assert resp.status_code == 202

    await db.refresh(failed_audio_session)
    assert failed_audio_session.audio_processing_started_at > stale + timedelta(
        hours=23
    )


@patch("app.tasks.reminder_tasks.process_audio")
async def test_admin_retry_audio_rejects_invalid_stored_path(
    mock_task,
    admin_client: AsyncClient,
    failed_audio_session: Session,
    db: AsyncSession,
):
    mock_task.delay = lambda *a, **kw: None
    failed_audio_session.audio_file_path = "/tmp/questboard-audio-test-evil/session-dir"
    await db.flush()

    resp = await admin_client.post(
        f"/api/admin/sessions/{failed_audio_session.id}/audio/retry"
    )
    assert resp.status_code == 409
    assert "Stored audio path is invalid" in resp.json()["detail"]


# ── Audio retention setting ────────────────────────────────────────────────────


async def test_admin_get_audio_retention_default(admin_client: AsyncClient):
    resp = await admin_client.get("/api/admin/settings/audio-retention")
    assert resp.status_code == 200
    assert resp.json()["days"] == 7  # default


async def test_admin_set_audio_retention(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/settings/audio-retention",
        json={"days": 14},
    )
    assert resp.status_code == 200
    assert resp.json()["days"] == 14


async def test_admin_set_audio_retention_non_admin_forbidden(gm_client: AsyncClient):
    resp = await gm_client.put(
        "/api/admin/settings/audio-retention",
        json={"days": 14},
    )
    assert resp.status_code == 403


# ── Backup config ─────────────────────────────────────────────────────────────


async def test_admin_get_backup_config_default(admin_client: AsyncClient):
    """Backups are ON out of the box (#414).

    This asserted ``False`` until #414. That default is why production ran for
    months with an empty ``backup_logs`` and not one scheduled dump — the only
    backups that existed had been taken by hand, mid-incident, by someone who
    already knew the feature was there.
    """
    resp = await admin_client.get("/api/admin/backup/config")
    assert resp.status_code == 200
    assert resp.json()["enabled"] is True
    assert resp.json()["destination_path"] == "."
    assert resp.json()["backup_root"] == "/app/backups"


async def test_admin_set_backup_config_normalizes_relative_path(
    admin_client: AsyncClient,
):
    resp = await admin_client.put(
        "/api/admin/backup/config",
        json={
            "enabled": True,
            "destination_path": "daily\\campaign-a",
            "retention_count": 3,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["enabled"] is True
    assert data["destination_path"] == "daily/campaign-a"
    assert data["retention_count"] == 3
    assert data["backup_root"] == "/app/backups"


async def test_admin_set_backup_config_rejects_absolute_path(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/backup/config",
        json={"enabled": True, "destination_path": "/etc", "retention_count": 3},
    )
    assert resp.status_code == 400
    assert (
        "within /app/backups" in resp.json()["detail"]
        or "relative to /app/backups" in resp.json()["detail"]
    )


async def test_admin_set_backup_config_rejects_traversal(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/backup/config",
        json={"enabled": True, "destination_path": "../secrets", "retention_count": 3},
    )
    assert resp.status_code == 400
    assert "traversal" in resp.json()["detail"]


# ── Backup read-back (#728, IS-252): pg_restore --list, never a restore ───────


async def _make_backup_log(
    db: AsyncSession,
    *,
    destination: str | None,
    remote_destination: str | None = None,
    status=None,
    size_bytes: int = 123,
):
    from app.models.backup_log import BackupLog, BackupStatus

    log = BackupLog(
        status=status or BackupStatus.success,
        destination=destination,
        remote_destination=remote_destination,
        size_bytes=size_bytes,
    )
    db.add(log)
    await db.flush()
    await db.refresh(log)
    return log


async def test_admin_backup_verify_requires_admin(gm_client: AsyncClient):
    resp = await gm_client.post("/api/admin/backup/verify")
    assert resp.status_code == 403


async def test_admin_backup_verify_requires_auth(anon_client: AsyncClient):
    resp = await anon_client.post("/api/admin/backup/verify")
    assert resp.status_code == 401


async def test_admin_backup_verify_no_backups_recorded(admin_client: AsyncClient):
    resp = await admin_client.post("/api/admin/backup/verify")
    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is False
    assert data["path"] is None
    assert "No successful backup" in data["detail"]


async def test_admin_backup_verify_missing_file(
    admin_client: AsyncClient, db: AsyncSession
):
    """The row exists but the archive it points to does not — reported, not raised."""
    from app.services.backup_path_service import get_backup_root

    missing_path = get_backup_root() / "unit-tests-verify" / "does-not-exist.dump"
    await _make_backup_log(db, destination=str(missing_path))

    resp = await admin_client.post("/api/admin/backup/verify")
    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is False
    assert data["path"] is None
    assert "No local copy" in data["detail"]


async def test_admin_backup_verify_a_shipped_row_from_before_753_is_reported(
    admin_client: AsyncClient, db: AsyncSession
):
    """A shipped backup recorded before #753 has only its remote — the local
    path was written over, and the migration moved the remote into its own
    column. Reported as having no local copy recorded, not raised, not guessed."""
    await _make_backup_log(
        db, destination=None, remote_destination="s3-backups:my-bucket/questboard"
    )

    resp = await admin_client.post("/api/admin/backup/verify")
    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is False
    assert data["path"] is None
    assert "No local copy of this backup was recorded" in data["detail"]
    assert "off-host copy was not checked" in data["detail"]
    # The remote is not a path and never reaches the reply as one.
    assert "s3-backups" not in data["detail"]


async def test_admin_backup_verify_a_remote_spec_left_in_destination_is_not_opened(
    admin_client: AsyncClient, db: AsyncSession
):
    """Belt and braces: a row still carrying a remote spec in ``destination``
    (a database restored from before the migration and read before it runs)
    is refused by the containment check rather than treated as a file."""
    await _make_backup_log(db, destination="s3-backups:my-bucket/questboard")

    with patch("subprocess.run") as run:
        resp = await admin_client.post("/api/admin/backup/verify")

    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is False
    assert data["path"] is None
    assert "No local copy" in data["detail"]
    run.assert_not_called()


async def test_admin_backup_verify_reads_a_shipped_backup_from_its_local_path(
    admin_client: AsyncClient, db: AsyncSession
):
    """The case #753 is about: shipped off-host, and still read back locally."""
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify"
    real_dir.mkdir(parents=True, exist_ok=True)
    real_path = real_dir / "shipped.dump"
    real_path.write_bytes(b"shipped-and-kept")
    await _make_backup_log(
        db,
        destination=str(real_path),
        remote_destination="s3-backups:my-bucket/questboard",
    )

    class Result:
        returncode = 0
        stdout = b"111; 1259 24576 TABLE public campaigns postgres\n"
        stderr = b""

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=Result()) as run,
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    data = resp.json()
    assert data["verified"] is True
    assert data["path"] == str(real_path)
    assert run.call_args.args[0] == ["pg_restore", "--list", str(real_path)]


async def test_admin_backup_logs_carry_both_the_local_path_and_the_remote(
    admin_client: AsyncClient, db: AsyncSession
):
    await _make_backup_log(
        db,
        destination="/app/backups/questboard_20260923T030000Z.dump",
        remote_destination="s3-backups:my-bucket/questboard",
    )
    await _make_backup_log(
        db, destination=None, remote_destination="s3-backups:my-bucket/questboard"
    )

    resp = await admin_client.get("/api/admin/backup/logs")
    assert resp.status_code == 200
    pairs = {(r["destination"], r["remote_destination"]) for r in resp.json()}
    assert (
        "/app/backups/questboard_20260923T030000Z.dump",
        "s3-backups:my-bucket/questboard",
    ) in pairs
    assert (None, "s3-backups:my-bucket/questboard") in pairs


async def test_admin_backup_verify_pg_restore_not_installed(
    admin_client: AsyncClient, db: AsyncSession
):
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify"
    real_dir.mkdir(parents=True, exist_ok=True)
    real_path = real_dir / "present.dump"
    real_path.write_bytes(b"not-a-real-archive")
    await _make_backup_log(db, destination=str(real_path))

    with patch("shutil.which", return_value=None):
        resp = await admin_client.post("/api/admin/backup/verify")

    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is False
    assert data["path"] is None
    assert data["size_bytes"] == len(b"not-a-real-archive")
    assert "not installed" in data["detail"]


async def test_admin_backup_verify_reports_truncated_archive(
    admin_client: AsyncClient, db: AsyncSession
):
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify"
    real_dir.mkdir(parents=True, exist_ok=True)
    real_path = real_dir / "truncated.dump"
    real_path.write_bytes(b"truncated-archive-bytes")
    await _make_backup_log(db, destination=str(real_path))

    class Result:
        returncode = 1
        stdout = b""
        stderr = b"pg_restore: error: unexpected end of file"

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=Result()),
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is False
    assert data["path"] is None
    assert "truncated" in data["detail"] or "corrupted" in data["detail"]
    # Never the raw stderr, and never the real path, in the response.
    assert "unexpected end of file" not in data["detail"]
    assert str(real_path) not in (data["detail"] or "")


async def test_admin_backup_verify_reports_unsupported_version(
    admin_client: AsyncClient, db: AsyncSession
):
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify"
    real_dir.mkdir(parents=True, exist_ok=True)
    real_path = real_dir / "future-version.dump"
    real_path.write_bytes(b"archive-from-a-newer-pg-dump")
    await _make_backup_log(db, destination=str(real_path))

    class Result:
        returncode = 1
        stdout = b""
        stderr = b"pg_restore: error: unsupported version (1.16) in file header"

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=Result()),
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    data = resp.json()
    assert data["verified"] is False
    assert "newer pg_dump" in data["detail"]


async def test_admin_backup_verify_success(admin_client: AsyncClient, db: AsyncSession):
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify"
    real_dir.mkdir(parents=True, exist_ok=True)
    real_path = real_dir / "good.dump"
    real_path.write_bytes(b"a-perfectly-good-archive")
    log = await _make_backup_log(db, destination=str(real_path))

    class Result:
        returncode = 0
        stdout = (
            b";\n"
            b"; Archive created at 2026-09-22 14:02:11 UTC\n"
            b";     dbname: questboard\n"
            b";\n"
            b"111; 1259 24576 TABLE public campaigns postgres\n"
            b"112; 1259 24577 TABLE public sessions postgres\n"
        )
        stderr = b""

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=Result()) as mock_run,
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

        # Explicit log_id also resolves to the same row (still patched: this
        # only checks the lookup, not a second real pg_restore call).
        resp2 = await admin_client.post(
            "/api/admin/backup/verify", json={"log_id": str(log.id)}
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is True
    assert data["path"] == str(real_path)
    assert data["size_bytes"] == len(b"a-perfectly-good-archive")
    assert data["entries"] == 2
    assert data["detail"] is None

    # No shell, and pg_restore --list against the exact archive path.
    called_cmd = mock_run.call_args.args[0]
    assert called_cmd == ["pg_restore", "--list", str(real_path)]
    assert mock_run.call_args.kwargs.get("timeout")

    assert resp2.json()["verified"] is True


async def test_admin_backup_verify_unknown_log_id(admin_client: AsyncClient):
    resp = await admin_client.post(
        "/api/admin/backup/verify", json={"log_id": str(uuid.uuid4())}
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is False
    assert "that id" in data["detail"]


# ── Summarisation mode: the one-release rollback lever (#334) ────────────────


async def test_summarisation_mode_defaults_to_the_verified_path(admin_client):
    """An operator must have to choose the unchecked path deliberately."""
    resp = await admin_client.get("/api/admin/settings/summarisation")

    assert resp.status_code == 200
    assert resp.json()["mode"] == "beats"


async def test_summarisation_mode_says_what_choosing_prose_costs(admin_client):
    """A setting that silently disables chronology and attribution checking, with
    no explanation, is a trap rather than a lever."""
    body = (await admin_client.get("/api/admin/settings/summarisation")).json()

    assert "verified rather than" in body["description"]
    assert "neither is checked" in body["description"]


async def test_summarisation_mode_round_trips(admin_client):
    assert (
        await admin_client.put(
            "/api/admin/settings/summarisation", json={"mode": "prose"}
        )
    ).status_code == 200

    assert (await admin_client.get("/api/admin/settings/summarisation")).json()[
        "mode"
    ] == "prose"


async def test_an_unknown_summarisation_mode_is_rejected(admin_client):
    resp = await admin_client.put(
        "/api/admin/settings/summarisation", json={"mode": "whatever"}
    )

    assert resp.status_code == 400


# ── Explicit provider selection (#351) ────────────────────────────────────────
#
# Provider used to be guessed from the endpoint URL, which is right for the
# three obvious hosted URLs and wrong for a self-hoster running a gateway on
# their own domain. These cover the field that lets them say so.


async def test_provider_defaults_to_unset_and_reports_the_guess(
    admin_client: AsyncClient,
):
    """An admin who has configured nothing should still see what will be used."""
    await admin_client.put(
        "/api/admin/settings/bot",
        json={"llm_endpoint_url": "https://api.anthropic.com/v1/messages"},
    )
    data = (await admin_client.get("/api/admin/settings/bot")).json()

    assert data["llm_provider"] == ""
    assert data["llm_provider_resolved"] == "anthropic"


async def test_an_explicit_provider_is_stored_and_reported(admin_client: AsyncClient):
    """The case the field exists for: a gateway on a custom domain, which the
    URL guess reads as llama.cpp no matter what is behind it."""
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "llm_endpoint_url": "https://ai.mycompany.example/v1",
            "llm_provider": "anthropic",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["llm_provider"] == "anthropic"
    assert resp.json()["llm_provider_resolved"] == "anthropic"


async def test_a_blank_provider_preserves_the_stored_one(admin_client: AsyncClient):
    """Blank means "preserve" everywhere on this endpoint, and must here too —
    otherwise saving any other field silently clears the provider."""
    await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "llm_endpoint_url": "https://ai.mycompany.example/v1",
            "llm_provider": "openai",
        },
    )
    await admin_client.put("/api/admin/settings/bot", json={"llm_model": "gpt-4o-mini"})

    data = (await admin_client.get("/api/admin/settings/bot")).json()
    assert data["llm_provider"] == "openai"
    assert data["llm_model"] == "gpt-4o-mini"


async def test_auto_clears_the_selection_back_to_guessing(admin_client: AsyncClient):
    """Without a sentinel a selection could be set but never undone, because
    blank already means preserve."""
    await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "llm_endpoint_url": "https://api.openai.com/v1/chat/completions",
            "llm_provider": "anthropic",
        },
    )
    await admin_client.put("/api/admin/settings/bot", json={"llm_provider": "auto"})

    data = (await admin_client.get("/api/admin/settings/bot")).json()
    assert data["llm_provider"] == ""
    # Back to the URL guess, which for this endpoint is openai — not the
    # anthropic that was previously pinned.
    assert data["llm_provider_resolved"] == "openai"


async def test_an_unknown_provider_is_rejected_at_the_form(admin_client: AsyncClient):
    """Rejected here rather than stored: resolve_llm_provider raises on an
    unknown name at generation time, so a typo would otherwise surface hours
    later as every summary failing, with no obvious cause."""
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "llm_endpoint_url": "https://api.openai.com/v1/chat/completions",
            "llm_provider": "anthropc",
        },
    )
    assert resp.status_code == 400
    assert "anthropc" in resp.json()["detail"]
    # The message has to name the way out, not just the mistake.
    assert "auto" in resp.json()["detail"]


async def test_provider_choices_come_from_the_registry(admin_client: AsyncClient):
    """The front end must not hardcode a provider list — adding an adapter
    should not require a matching change in the UI."""
    data = (await admin_client.get("/api/admin/settings/bot")).json()

    assert data["llm_provider_choices"] == [
        "anthropic",
        "llamacpp",
        "ollama",
        "openai",
    ]
    # Two ASR adapters now: the bundled server, and the OpenAI wire shape that
    # OpenAI, Groq and any compatible server all select (#128).
    assert data["asr_provider_choices"] == ["local_whisper", "openai"]


async def test_an_unknown_asr_provider_is_rejected_too(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "whisper_endpoint_url": "https://whisper.example/v1",
            "asr_provider": "assemblyai",
        },
    )
    assert resp.status_code == 400
    assert "assemblyai" in resp.json()["detail"]


# ── ASR provider and model (#128) ────────────────────────────────────────────


async def test_the_asr_provider_and_model_round_trip(admin_client: AsyncClient):
    """Both stored in the existing ``whisper_config`` JSON — no migration.

    An existing row has neither key and reads back as blank, which is what an
    upgrade produces and what the sniff then interprets.
    """
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "whisper_endpoint_url": "https://api.groq.com/openai/v1",
            "asr_provider": "openai",
            "asr_model": "whisper-large-v3",
        },
    )
    assert resp.status_code == 200

    data = (await admin_client.get("/api/admin/settings/bot")).json()
    assert data["asr_provider"] == "openai"
    assert data["asr_provider_resolved"] == "openai"
    assert data["asr_model"] == "whisper-large-v3"


async def test_a_blank_asr_model_preserves_the_stored_one(admin_client: AsyncClient):
    """Blank means preserve everywhere on this endpoint, and the model is no
    exception — saving an unrelated field must not silently clear it."""
    await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "whisper_endpoint_url": "https://api.groq.com/openai/v1",
            "asr_model": "whisper-large-v3",
        },
    )
    await admin_client.put("/api/admin/settings/bot", json={"bot_url": ""})

    data = (await admin_client.get("/api/admin/settings/bot")).json()
    assert data["asr_model"] == "whisper-large-v3"


async def test_auto_clears_the_asr_selection_back_to_the_host_sniff(
    admin_client: AsyncClient,
):
    await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "whisper_endpoint_url": "https://api.openai.com/v1",
            "asr_provider": "local_whisper",
        },
    )
    await admin_client.put("/api/admin/settings/bot", json={"asr_provider": "auto"})

    data = (await admin_client.get("/api/admin/settings/bot")).json()
    assert data["asr_provider"] == ""
    assert data["asr_provider_resolved"] == "openai"


async def test_an_unset_provider_on_a_self_hosted_url_still_reads_as_bundled(
    admin_client: AsyncClient,
):
    """The upgrade case: every existing deployment has a URL and no provider,
    and must keep resolving to the server it has been using all along."""
    await admin_client.put(
        "/api/admin/settings/bot",
        json={"whisper_endpoint_url": "http://whisper.lan:9000"},
    )

    data = (await admin_client.get("/api/admin/settings/bot")).json()
    assert data["asr_provider"] == ""
    assert data["asr_provider_resolved"] == "local_whisper"


async def test_an_openai_endpoint_with_no_model_and_no_default_is_rejected(
    admin_client: AsyncClient,
):
    """Caught while the operator is looking at the field, not hours later in a
    Celery worker with the recording already made."""
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "whisper_endpoint_url": "https://asr.example.test/v1",
            "asr_provider": "openai",
        },
    )

    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert "Model" in detail
    assert "Bot Settings" in detail


async def test_a_known_host_needs_no_model_because_it_has_a_default(
    admin_client: AsyncClient,
):
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "whisper_endpoint_url": "https://api.openai.com/v1",
            "asr_provider": "openai",
        },
    )

    assert resp.status_code == 200
    assert resp.json()["asr_model"] == ""


async def test_the_test_button_speaks_the_configured_provider_s_dialect(
    admin_client: AsyncClient, db: AsyncSession
):
    """It used to build the bundled server's request by hand.

    That tested a wire format rather than a configuration: on an
    OpenAI-compatible endpoint ``POST /transcribe`` 404s, so the button would
    have reported "unreachable" for a service that works. Same mistake #488
    fixed on the LLM side — a Test button is worth having only if it makes the
    call the product makes.
    """
    from tests.conformance.stubs import OpenAiTranscriptionFake, install_transport

    await settings_service.set_setting(
        db,
        settings_service.KEY_WHISPER,
        {
            "endpoint_url": "https://api.groq.com/openai/v1",
            "api_key": "gsk-test",
            "provider": "openai",
            "model": "",
        },
    )

    fake = OpenAiTranscriptionFake()
    with pytest.MonkeyPatch.context() as monkeypatch:
        install_transport(monkeypatch, fake.handler)
        resp = await admin_client.post("/api/admin/settings/whisper/test")

    body = resp.json()
    assert body["ok"] is True
    assert body["provider"] == "openai"
    # No gaps: this adapter measures word spans and takes vocabulary hints, so
    # the panel has nothing to warn about (#358).
    assert body["gaps"] == []
    assert fake.last_request.url.endswith("/openai/v1/audio/transcriptions")
    # A second of real silence, through the adapter's own submit path.
    assert fake.last_request.files["file"]["size"] > 0
    assert fake.last_request.fields["model"] == "whisper-large-v3-turbo"
