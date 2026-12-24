"""Tests for backup task path and command hardening."""

import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import delete, select

from app.cli import _backup_now
from app.database import AsyncSessionLocal
from app.models.app_setting import AppSetting
from app.models.audit_log import AuditLog
from app.models.backup_log import BackupLog, BackupStatus
from app.models.notification import Notification
from app.models.user import User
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


async def test_a_dump_this_server_could_not_restore_is_never_written(capsys):
    """#1675: the rule had tests, but nothing noticed if a backup skipped it."""
    scoped_dir = get_backup_root() / "unit-tests"
    before = set(scoped_dir.glob("*")) if scoped_dir.exists() else set()
    async with AsyncSessionLocal() as db:
        await set_setting(
            db,
            KEY_BACKUP_CONFIG,
            {"enabled": True, "destination_path": "unit-tests", "retention_count": 2},
        )

    with (
        patch("app.services.backup_dump_service.local_pg_dump_major", return_value=99),
        patch("subprocess.run") as run,
    ):
        await _run_backup_async(force=True)
        with pytest.raises(SystemExit) as stopped:
            await _backup_now("unit-tests")

    run.assert_not_called()
    assert stopped.value.code == 1
    assert "pg_dump" in capsys.readouterr().err
    assert (set(scoped_dir.glob("*")) if scoped_dir.exists() else set()) == before
    async with AsyncSessionLocal() as db:
        row = await db.scalar(
            select(BackupLog).order_by(BackupLog.started_at.desc()).limit(1)
        )
        assert row is not None
        assert row.status == BackupStatus.failed
        assert "99" in (row.error_message or "")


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


# ── #1602, #1603: the nightly run happens, and says so when it does not ───────


@pytest.fixture
async def no_backup_logs():
    """These tests read the whole log, so nothing else may be in it."""

    async def clear():
        async with AsyncSessionLocal() as db:
            await db.execute(
                delete(Notification).where(Notification.subject_type == "backup_log")
            )
            await db.execute(delete(BackupLog))
            await db.commit()

    await clear()
    yield
    await clear()


@pytest.fixture
async def an_admin():
    async with AsyncSessionLocal() as db:
        admin = User(
            oidc_sub="backup-admin",
            oidc_issuer="http://test-issuer",
            display_name="Backup Admin",
            email="backup-admin@test.example",
            is_admin=True,
        )
        db.add(admin)
        await db.commit()
    yield admin
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Notification).where(Notification.user_id == admin.id))
        await db.execute(delete(User).where(User.id == admin.id))
        await db.commit()


async def _logs() -> list[BackupLog]:
    async with AsyncSessionLocal() as db:
        return list(await db.scalars(select(BackupLog).order_by(BackupLog.started_at)))


async def _told(user_id) -> list[Notification]:
    async with AsyncSessionLocal() as db:
        return list(
            await db.scalars(
                select(Notification).where(
                    Notification.user_id == user_id,
                    Notification.subject_type == "backup_log",
                )
            )
        )


async def _use_folder(name: str, keep: int) -> Path:
    folder = get_backup_root() / name
    folder.mkdir(parents=True, exist_ok=True)
    for leftover in folder.iterdir():
        leftover.unlink()
    async with AsyncSessionLocal() as db:
        await set_setting(
            db,
            KEY_BACKUP_CONFIG,
            {
                "enabled": True,
                "destination_path": name,
                "retention_count": keep,
                "include_media": False,
            },
        )
    return folder


def _dump_that(outcome):
    """A pg_dump that writes half its file, then does *outcome*."""

    def run(command, capture_output=False, env=None, timeout=None):
        if command[:2] == ["pg_dump", "--version"]:
            return _fake_pg_dump_run(command)
        target = next(arg for arg in command if arg.startswith("--file="))
        Path(target.split("=", 1)[1]).write_bytes(b"half")
        return outcome(command, timeout)

    return run


def _times_out(command, timeout):
    raise subprocess.TimeoutExpired(command, timeout)


def _runs_out_of_disk(command, _timeout):
    return subprocess.CompletedProcess(command, 1, b"", b"No space left on device")


async def test_the_nightly_run_backs_up_an_instance_nobody_has_configured(
    no_backup_logs,
):
    """The page said backups were on; the task read the missing row as off."""
    with patch("subprocess.run", side_effect=_fake_pg_dump_run):
        await _run_backup_async()

    [row] = await _logs()
    assert row.status == BackupStatus.success


async def test_a_nightly_run_that_cannot_read_its_settings_leaves_a_row(
    no_backup_logs,
):
    async with AsyncSessionLocal() as db:
        await set_setting(
            db, KEY_BACKUP_CONFIG, {"enabled": True, "destination_path": "/etc"}
        )

    await _run_backup_async()

    [row] = await _logs()
    assert row.status == BackupStatus.failed


async def test_the_nightly_run_respects_backups_being_turned_off(no_backup_logs):
    async with AsyncSessionLocal() as db:
        await set_setting(db, KEY_BACKUP_CONFIG, {"enabled": False})

    with patch("subprocess.run", side_effect=_fake_pg_dump_run):
        await _run_backup_async()

    assert await _logs() == []


@pytest.mark.parametrize(
    ("outcome", "said"),
    [
        (_times_out, "BACKUP_DUMP_TIMEOUT_SECONDS"),
        (_runs_out_of_disk, "No space left on device"),
    ],
)
async def test_an_unfinished_dump_is_not_left_looking_like_a_backup(
    no_backup_logs, outcome, said
):
    """Under its final name it counted as the newest backup, so a few bad nights
    pushed every good one out through retention."""
    folder = await _use_folder("unfinished-1602", keep=1)
    good = folder / "questboard_20260801T030000Z.dump"
    good.write_bytes(b"good")

    with patch("subprocess.run", side_effect=_dump_that(outcome)):
        await _run_backup_async()

    [row] = await _logs()
    assert row.status == BackupStatus.failed
    assert said in row.error_message
    assert [p.name for p in folder.iterdir()] == [good.name]


async def test_a_run_that_is_killed_leaves_a_row(no_backup_logs):
    """The row was only flushed, so a killed worker rolled it away and the night
    left no trace."""
    await _use_folder("killed-1602", keep=1)

    class Killed(BaseException):
        pass

    def killed(_command, _timeout):
        raise Killed

    with patch("subprocess.run", side_effect=_dump_that(killed)):
        with pytest.raises(Killed):
            await _run_backup_async()

    [row] = await _logs()
    assert row.status == BackupStatus.pending


async def test_what_a_killed_run_left_is_cleared_once_it_is_old(no_backup_logs):
    import os

    folder = await _use_folder("abandoned-1602", keep=5)
    old = folder / "questboard_20260801T030000Z.dump.partial"
    recent = folder / "questboard_20260802T030000Z.dump.partial"
    for path in (old, recent):
        path.write_bytes(b"half")
    two_days_ago = datetime.now(timezone.utc).timestamp() - 2 * 86400
    os.utime(old, (two_days_ago, two_days_ago))

    with patch("subprocess.run", side_effect=_fake_pg_dump_run):
        await _run_backup_async()

    # The recent one may be another run's, still being written.
    assert not old.exists()
    assert recent.exists()


async def test_administrators_are_told_when_the_nightly_run_fails(
    no_backup_logs, an_admin
):
    await _use_folder("told-1602", keep=1)

    with patch("subprocess.run", side_effect=_dump_that(_runs_out_of_disk)):
        await _run_backup_async()

    [row] = await _logs()
    [told] = await _told(an_admin.id)
    assert (told.kind, told.subject_id) == ("backup_failed", row.id)


async def test_back_up_now_failing_tells_nobody(no_backup_logs, an_admin):
    """Whoever pressed it is looking at the page that shows it."""
    await _use_folder("forced-1602", keep=1)

    with patch("subprocess.run", side_effect=_dump_that(_runs_out_of_disk)):
        await _run_backup_async(force=True)

    [row] = await _logs()
    assert row.status == BackupStatus.failed
    assert await _told(an_admin.id) == []


async def test_the_watchdog_fails_a_backup_whose_worker_was_lost(
    no_backup_logs, an_admin
):
    from app.tasks.reminder_tasks import _unstick_lost_tasks_async

    now = datetime.now(timezone.utc)
    async with AsyncSessionLocal() as db:
        lost = BackupLog(started_at=now - timedelta(days=2))
        running = BackupLog(started_at=now)
        db.add_all([lost, running])
        await db.commit()

    counts = await _unstick_lost_tasks_async()
    # Committed, so later tests that read the whole audit log would see it.
    async with AsyncSessionLocal() as db:
        await db.execute(delete(AuditLog).where(AuditLog.event == "tasks.unstuck"))
        await db.commit()

    assert counts["backup"] == 1
    by_id = {row.id: row for row in await _logs()}
    assert by_id[lost.id].status == BackupStatus.failed
    assert "did not finish" in by_id[lost.id].error_message
    assert by_id[running.id].status == BackupStatus.pending
    assert [n.subject_id for n in await _told(an_admin.id)] == [lost.id]


async def test_the_bell_links_a_failed_backup_to_the_backup_page(
    admin_client, admin_user, db
):
    """It belongs to no campaign, which is what the bell's rules are written
    around."""
    from app.models.notification import NotificationKind
    from app.services.notification_service import notify

    log = BackupLog(status=BackupStatus.failed)
    db.add(log)
    await db.flush()
    await notify(
        db,
        kind=NotificationKind.backup_failed,
        subject_type="backup_log",
        subject_id=log.id,
        recipients=[admin_user.id],
        campaign_id=None,
        actor_id=None,
    )
    await db.flush()

    listed = (await admin_client.get("/api/me/notifications")).json()
    [item] = [i for i in listed["items"] if i["kind"] == "backup_failed"]
    assert item["what"] == "A scheduled backup failed"
    assert item["href"] == "/admin/backup"


async def test_the_log_shows_where_the_uploaded_files_went(admin_client, db):
    row = BackupLog(
        status=BackupStatus.success,
        destination="/b/questboard.dump",
        media_archive_path="/b/questboard_media.tar.gz",
    )
    db.add(row)
    await db.flush()

    listed = (await admin_client.get("/api/admin/backup/logs")).json()
    [item] = [i for i in listed if i["id"] == str(row.id)]
    assert item["media_archive_path"] == "/b/questboard_media.tar.gz"
