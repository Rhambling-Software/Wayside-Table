"""Tests for backup task path and command hardening."""

from pathlib import Path
from unittest.mock import patch

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.metrics import backup_failed_total
from app.models.backup_log import BackupLog, BackupStatus
from app.tasks.reminder_tasks import _run_backup_async
from app.services.backup_path_service import get_backup_root
from app.services.settings_service import KEY_BACKUP_CONFIG, set_setting


async def test_run_backup_uses_scoped_destination_and_safe_pg_dump_args():
    backup_root = get_backup_root()
    scoped_dir = backup_root / "unit-tests"
    scoped_dir.mkdir(parents=True, exist_ok=True)

    async with AsyncSessionLocal() as db:
        await set_setting(
            db,
            KEY_BACKUP_CONFIG,
            {
                "enabled": True,
                "destination_path": "unit-tests",
                "retention_count": 2,
            },
        )

    calls = []

    def fake_run(command, capture_output=False, env=None, timeout=None):
        calls.append(list(command))

        class Result:
            returncode = 0
            stderr = b""
            stdout = b""

        # The version probe that guards against writing an unrestorable dump
        # (#429). It runs BEFORE the dump, so the ordering assertion below is
        # meaningful: a check that ran afterwards would not prevent anything.
        if command[:2] == ["pg_dump", "--version"]:
            Result.stdout = b"pg_dump (PostgreSQL) 16.15 (Debian 16.15-1.pgdg13+2)"
            return Result()

        dest_arg = next(arg for arg in command if arg.startswith("--file="))
        dest_path = Path(dest_arg.split("=", 1)[1])
        dest_path.write_bytes(b"backup-bytes")

        assert command[0] == "pg_dump"
        assert "--host" in command
        assert "--username" in command
        assert "postgresql://" not in " ".join(command)
        assert env["PGPASSWORD"]
        return Result()

    with patch("subprocess.run", side_effect=fake_run):
        await _run_backup_async(force=True)

    assert calls[0][:2] == ["pg_dump", "--version"], (
        "the client/server version check must run before the dump is written, "
        "or it cannot prevent an unrestorable backup (#429)"
    )
    assert any("--file=" in arg for arg in calls[1])

    async with AsyncSessionLocal() as db:
        row = await db.scalar(
            select(BackupLog).order_by(BackupLog.started_at.desc()).limit(1)
        )
        assert row is not None
        assert row.status == BackupStatus.success
        assert str(row.destination).startswith(str(scoped_dir))


async def test_run_backup_logs_invalid_destination_failure():
    before = backup_failed_total._value.get()

    async with AsyncSessionLocal() as db:
        await set_setting(
            db,
            KEY_BACKUP_CONFIG,
            {
                "enabled": True,
                "destination_path": "/etc",
                "retention_count": 2,
            },
        )

    await _run_backup_async(force=True)

    async with AsyncSessionLocal() as db:
        row = await db.scalar(
            select(BackupLog).order_by(BackupLog.started_at.desc()).limit(1)
        )
        assert row is not None
        assert row.status == BackupStatus.failed
        assert "within /app/backups" in (row.error_message or "")

    assert backup_failed_total._value.get() == before + 1
