"""Tests for backup task path and command hardening."""

from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import delete, select

from app.database import AsyncSessionLocal
from app.metrics import backup_failed_total
from app.models.app_setting import AppSetting
from app.models.backup_log import BackupLog, BackupStatus
from app.tasks.reminder_tasks import _run_backup_async
from app.services.backup_path_service import get_backup_root
from app.services.settings_service import KEY_BACKUP_CONFIG, set_setting


async def _forget_backup_config():
    async with AsyncSessionLocal() as db:
        await db.execute(delete(AppSetting).where(AppSetting.key == KEY_BACKUP_CONFIG))
        await db.commit()


@pytest.fixture(autouse=True)
async def _schema_and_clean_config(engine):
    """Build the schema, and leave no backup config behind.

    These tests go through ``AsyncSessionLocal``, as the Celery task does, so
    they request no fixture that creates the tables. Without ``engine`` here
    the file failed on its own (``relation "app_settings" does not exist``) and
    passed in a full run only because an earlier module had built the schema.

    Their writes are real commits, not the ``db`` fixture's rolled-back ones,
    so the config each test sets is cleared after it rather than left for
    whatever runs next.
    """
    yield
    await _forget_backup_config()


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


# ── #414: enabled by default, and an explicit opt-out is still honoured ────────


async def test_backups_are_enabled_when_nothing_is_configured():
    """A fresh install takes backups without anyone finding the setting.

    Run against the pre-#414 default and this fails: `enabled` was False, which
    is how production reached months of uptime with `backup_logs` empty.
    """
    from sqlalchemy import delete as sa_delete

    from app.models.app_setting import AppSetting
    from app.services.settings_service import KEY_BACKUP_CONFIG, get_backup_config

    async with AsyncSessionLocal() as db:
        # No row at all — the state a brand-new instance is in.
        await db.execute(
            sa_delete(AppSetting).where(AppSetting.key == KEY_BACKUP_CONFIG)
        )
        await db.commit()

    async with AsyncSessionLocal() as db:
        config = await get_backup_config(db)

    assert config.enabled is True
    assert config.destination_path == "."
    assert config.retention_count >= 1


async def test_an_explicit_opt_out_is_still_respected():
    """Changing the default must not override a decision the operator made.

    Someone who deliberately turned backups off — limited disk, their own
    external tooling — keeps that choice.
    """
    from app.services.settings_service import (
        KEY_BACKUP_CONFIG,
        get_backup_config,
        set_setting,
    )

    async with AsyncSessionLocal() as db:
        await set_setting(
            db,
            KEY_BACKUP_CONFIG,
            {"enabled": False, "destination_path": ".", "retention_count": 5},
        )

    async with AsyncSessionLocal() as db:
        assert (await get_backup_config(db)).enabled is False

    # Restore the default state for any test that follows.
    async with AsyncSessionLocal() as db:
        from sqlalchemy import delete as sa_delete

        from app.models.app_setting import AppSetting

        await db.execute(
            sa_delete(AppSetting).where(AppSetting.key == KEY_BACKUP_CONFIG)
        )
        await db.commit()


# ── #753: retention prunes only what this task wrote ──────────────────────────


def _fake_pg_dump_run(command, capture_output=False, env=None, timeout=None):
    class Result:
        returncode = 0
        stderr = b""
        stdout = b""

    if command[:2] == ["pg_dump", "--version"]:
        Result.stdout = b"pg_dump (PostgreSQL) 16.15"
        return Result()
    dest_arg = next(arg for arg in command if arg.startswith("--file="))
    Path(dest_arg.split("=", 1)[1]).write_bytes(b"backup-bytes")
    return Result()


async def test_retention_never_deletes_a_manual_dump_or_the_one_just_taken():
    """`make backup-now` writes `questboard_manual_<ts>.dump` beside these.

    "manual" sorts after every digit, so the old glob counted each manual dump
    as the newest backup of all. With as many of them as the retention count,
    the run deleted the dump it had just written and still recorded success —
    a backup row pointing at nothing, on exactly the instance whose operator
    had been careful to snapshot before every upgrade.
    """
    scoped_dir = get_backup_root() / "retention-753"
    if scoped_dir.exists():
        for leftover in scoped_dir.iterdir():
            leftover.unlink()
    scoped_dir.mkdir(parents=True, exist_ok=True)

    manual = [
        scoped_dir / f"questboard_manual_2026090{i}T120000Z.dump" for i in range(1, 4)
    ]
    older = [scoped_dir / f"questboard_2026080{i}T030000Z.dump" for i in range(1, 4)]
    for path in manual + older:
        path.write_bytes(b"x")

    async with AsyncSessionLocal() as db:
        await set_setting(
            db,
            KEY_BACKUP_CONFIG,
            {
                "enabled": True,
                "destination_path": "retention-753",
                "retention_count": 2,
                # This is about the dumps. The media snapshot is on by default
                # (A6), and whether it is written depends on what earlier tests
                # left in the media root, so leave it out rather than let it
                # decide what this directory holds.
                "include_media": False,
            },
        )

    with patch("subprocess.run", side_effect=_fake_pg_dump_run):
        await _run_backup_async(force=True)

    async with AsyncSessionLocal() as db:
        row = await db.scalar(
            select(BackupLog).order_by(BackupLog.started_at.desc()).limit(1)
        )
    assert row.status == BackupStatus.success
    assert Path(row.destination).is_file(), "the run deleted its own dump"

    remaining = sorted(p.name for p in scoped_dir.iterdir())
    # Every manual dump survives; of the scheduled ones, the newest two do —
    # this run's and the most recent older one.
    for path in manual:
        assert path.name in remaining
    scheduled = [n for n in remaining if not n.startswith("questboard_manual_")]
    assert scheduled == [older[-1].name, Path(row.destination).name]
