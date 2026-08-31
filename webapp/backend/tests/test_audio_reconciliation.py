"""Orphaned audio directories are reclaimed — carefully (#406).

Neither existing sweep can see them. The backend's retention passes iterate
database rows, so a directory whose row is gone is invisible by construction;
the bot's startup sweep skips anything marked handed-off "regardless of age".
A hard-deleted campaign leaves its recordings on the volume forever.

This task deletes, in the milestone about never losing data, so most of what
follows is about the circumstances in which it must **refuse** to. #399 is the
cautionary case: a sweep whose premise was simply false, destroying real
recordings with complete confidence.
"""

import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.tasks.reminder_tasks import _reconcile_audio_directories_async


@asynccontextmanager
async def _same_task_session(db: AsyncSession):
    """The task's own connection cannot see fixture rows — see #457."""
    yield db


@pytest.fixture
def same_task_session(db: AsyncSession):
    with patch("app.database.task_session", lambda: _same_task_session(db)):
        yield


@pytest.fixture
def audio_root(tmp_path, monkeypatch):
    """Point the audio root at a temp dir so nothing real is ever at risk."""
    root = tmp_path / "audio"
    root.mkdir()
    monkeypatch.setattr("app.services.audio_path_service.get_audio_root", lambda: root)
    return root


def _make_dir(root, name: str, *, age_days: int = 30) -> None:
    d = root / name
    d.mkdir()
    (d / "123.wav").write_bytes(b"\x00" * 32)
    old = (datetime.now(timezone.utc) - timedelta(days=age_days)).timestamp()
    import os

    os.utime(d, (old, old))


# ── The reclaim ───────────────────────────────────────────────────────────────


async def test_a_directory_with_no_session_row_is_removed(
    db, confirmed_session, audio_root, same_task_session
):
    """The issue's scenario: a campaign was hard-deleted months ago."""
    orphan = str(uuid.uuid4())
    _make_dir(audio_root, orphan, age_days=30)

    counts = await _reconcile_audio_directories_async()

    assert counts["removed"] == 1
    assert not (audio_root / orphan).exists()


async def test_a_directory_whose_session_still_exists_is_left_alone(
    db, confirmed_session, audio_root, same_task_session
):
    """The whole point. A live session's recording is not an orphan."""
    _make_dir(audio_root, str(confirmed_session.id), age_days=30)

    counts = await _reconcile_audio_directories_async()

    assert counts["removed"] == 0
    assert (audio_root / str(confirmed_session.id)).exists()


async def test_a_recent_orphan_is_left_alone(
    db, confirmed_session, audio_root, same_task_session
):
    """The bot creates the directory before the backend records the path.

    A directory can legitimately have no row pointing at it for a moment, and
    "a moment" during a long recording is hours. The grace has to clear that
    window, so recent orphans are counted and skipped rather than removed.
    """
    orphan = str(uuid.uuid4())
    _make_dir(audio_root, orphan, age_days=1)

    counts = await _reconcile_audio_directories_async()

    assert counts["orphaned"] == 1
    assert counts["too_new"] == 1
    assert counts["removed"] == 0
    assert (audio_root / orphan).exists()


# ── The circumstances in which it must refuse ────────────────────────────────


async def test_an_empty_sessions_table_deletes_nothing(
    db, audio_root, same_task_session
):
    """The catastrophic case, and the reason this task is shaped this way.

    "Delete everything not in the database" deletes *everything* the instant
    that set comes back empty — a failed query, a half-migrated schema, a
    database pointed at the wrong host. Directories on disk with no sessions at
    all is a database problem, not a pile of orphans, and acting on it
    automatically would destroy every recording on the volume.
    """
    for _ in range(3):
        _make_dir(audio_root, str(uuid.uuid4()), age_days=30)

    counts = await _reconcile_audio_directories_async()

    assert counts["removed"] == 0
    assert len(list(audio_root.iterdir())) == 3


async def test_a_directory_that_is_not_a_session_id_is_never_touched(
    db, confirmed_session, audio_root, same_task_session
):
    """Not created by this pipeline, so not ours to delete.

    Something else sharing the volume — a mount point, a lost+found, an
    operator's scratch copy — must survive a sweep that is only entitled to
    reclaim its own directories.
    """
    (audio_root / "lost+found").mkdir()
    (audio_root / "operator-backup").mkdir()

    counts = await _reconcile_audio_directories_async()

    assert counts["removed"] == 0
    assert (audio_root / "lost+found").exists()
    assert (audio_root / "operator-backup").exists()


async def test_a_missing_audio_root_is_not_an_error(db, tmp_path, monkeypatch):
    """A backend that has never received audio has no root yet."""
    monkeypatch.setattr(
        "app.services.audio_path_service.get_audio_root",
        lambda: tmp_path / "never-created",
    )

    counts = await _reconcile_audio_directories_async()

    assert counts == {"examined": 0, "orphaned": 0, "removed": 0, "too_new": 0}


# ── The record ────────────────────────────────────────────────────────────────


async def test_the_removal_is_audited(
    db, confirmed_session, audio_root, same_task_session
):
    """Deleting a recording without a trace is how nobody finds out."""
    from sqlalchemy import select

    from app.models.audit_log import AuditLog

    orphan = str(uuid.uuid4())
    _make_dir(audio_root, orphan, age_days=30)

    await _reconcile_audio_directories_async()

    row = (
        await db.execute(
            select(AuditLog).where(AuditLog.event == "audio.orphans_reconciled")
        )
    ).scalar_one()
    assert orphan in row.context["session_ids"]


async def test_nothing_is_audited_when_nothing_was_removed(
    db, confirmed_session, audio_root, same_task_session
):
    """An audit entry per idle run buries the ones that mean something."""
    from sqlalchemy import select

    from app.models.audit_log import AuditLog

    _make_dir(audio_root, str(confirmed_session.id), age_days=30)

    await _reconcile_audio_directories_async()

    rows = (
        (
            await db.execute(
                select(AuditLog).where(AuditLog.event == "audio.orphans_reconciled")
            )
        )
        .scalars()
        .all()
    )
    assert rows == []


def test_the_reconciliation_is_scheduled():
    """A reconciler nobody runs reconciles nothing.

    This is also what makes a campaign delete bounded — the issue's fourth
    criterion — without the delete path needing its own cleanup.
    """
    from app.tasks.celery_app import celery_app

    scheduled = [
        e
        for e in celery_app.conf.beat_schedule.values()
        if e["task"] == "app.tasks.reminder_tasks.reconcile_audio_directories"
    ]
    assert scheduled, "reconcile_audio_directories is not on the beat schedule"
