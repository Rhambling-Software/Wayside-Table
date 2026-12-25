"""The out-of-request half of a large import (#553 §4).

The worker runs against its own session in production, so these tests point
``task_session`` at the test session. One place needs a note: the failure path
calls ``db.rollback()`` to discard whatever the failed import wrote, which is
correct in production — the pack row was committed by the request before the
task started, so the rollback cannot reach it — but the test harness runs the
whole test inside one connection transaction, where a rollback *would* take the
pack row with it. The test that checks "the failure is recorded on the row"
therefore neutralises that one call and says so. With it neutralised that test
does not show the rollback; the test of a failure part-way does, by putting a
savepoint's rollback in its place.
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.models.content_pack import ContentPack
from app.models.reference_entry import ReferenceEntry
from app.reference import import_service
from app.tasks import content_pack_tasks
from app.tasks.content_pack_tasks import _import_content_pack_async
from tests.content_pack_support import creature, json_array_bytes, qbpack_bytes


@pytest_asyncio.fixture
async def task_db(db, monkeypatch):
    """Make the worker's ``task_session()`` yield the test session."""

    @asynccontextmanager
    async def _session():
        yield db

    monkeypatch.setattr(content_pack_tasks, "task_session", _session)
    return db


async def _importing_pack(db, game_systems, *, key="emberhollow-bestiary"):
    pack = ContentPack(
        scope="instance",
        campaign_id=None,
        system_id=game_systems["dnd5e"].id,
        key=key,
        name="Emberhollow Bestiary",
        format="questboard",
        status="importing",
        status_detail="Reading the pack…",
        source={"filename": "emberhollow.qbpack", "sha256": "0" * 64, "bytes": 1},
    )
    db.add(pack)
    await db.flush()
    return pack


async def test_the_task_writes_the_records_and_lands_on_active(
    task_db, game_systems, tmp_path
):
    pack = await _importing_pack(task_db, game_systems)
    staged = tmp_path / "pack.qbpack"
    staged.write_bytes(
        qbpack_bytes(
            records=[
                creature(),
                creature(slug="cinder-moth", name="Cinder Moth", level=0.25),
            ]
        )
    )

    result = await _import_content_pack_async(
        pack_id=str(pack.id),
        staged_path=str(staged),
        filename="emberhollow.qbpack",
        format_hint=None,
        default_visibility="members",
        user_id=None,
    )
    assert result["status"] == "active"
    assert pack.status == "active"
    assert pack.counts["records"] == 2

    names = set((await task_db.execute(select(ReferenceEntry.name))).scalars().all())
    assert names == {"Gloomfen Warden", "Cinder Moth"}

    # Wayside Table does not keep a copy of what was uploaded.
    assert not staged.exists()


async def test_a_missing_staged_file_is_recorded_as_a_failure(
    task_db, game_systems, tmp_path
):
    pack = await _importing_pack(task_db, game_systems)
    result = await _import_content_pack_async(
        pack_id=str(pack.id),
        staged_path=str(tmp_path / "gone.qbpack"),
        filename="emberhollow.qbpack",
        format_hint=None,
        default_visibility="members",
        user_id=None,
    )
    assert result["status"] == "failed"
    assert pack.status == "failed"
    assert "Upload it again" in pack.status_detail


async def test_a_malformed_pack_leaves_the_row_failed_with_its_reason(
    task_db, game_systems, tmp_path, monkeypatch
):
    pack = await _importing_pack(task_db, game_systems)
    staged = tmp_path / "pack.json"
    # `kind` leads, so detection recognises the file as ours and the failure
    # under test is the *parse*. Without it the array is nobody's format since
    # a14783a closed that rule, and the row would fail with "could not tell what
    # format this is" — a different failure, and one the test above covers.
    staged.write_bytes(b'[{"kind": "creature", "name": "Truncated"')

    # See the module docstring: in production the pack row was committed before
    # the task started, so the rollback cannot reach it. Here it would.
    async def _no_rollback():
        return None

    monkeypatch.setattr(task_db, "rollback", _no_rollback)

    result = await _import_content_pack_async(
        pack_id=str(pack.id),
        staged_path=str(staged),
        filename="pack.json",
        format_hint=None,
        default_visibility="members",
        user_id=None,
    )
    assert result["status"] == "failed"
    assert pack.status == "failed"
    assert "not valid JSON" in pack.status_detail
    assert pack.counts == {"records": 0, "by_kind": {}, "warnings": 0}
    # Never a half-imported pack.
    assert (await task_db.execute(select(ReferenceEntry))).scalars().first() is None
    assert not staged.exists()


async def test_a_pack_removed_while_it_was_queued_is_not_an_error(task_db, tmp_path):
    staged = tmp_path / "pack.json"
    staged.write_bytes(json_array_bytes())

    result = await _import_content_pack_async(
        pack_id=str(uuid.uuid4()),
        staged_path=str(staged),
        filename="pack.json",
        format_hint=None,
        default_visibility="members",
        user_id=None,
    )
    assert result["status"] == "gone"
    assert not staged.exists()


async def test_unstage_tolerates_a_file_that_is_already_gone(tmp_path):
    from app.reference import import_service

    import_service.unstage(str(tmp_path / "never-existed"))
    import_service.unstage(None)


async def test_the_staging_directory_is_outside_the_orphan_sweeps_reach(
    monkeypatch, tmp_path
):
    """#406's sweep ignores any directory whose name is not a session uuid."""
    from app.reference import import_service

    monkeypatch.setattr(import_service.settings, "audio_temp_dir", str(tmp_path))
    root = import_service.staging_root()
    assert root.parent == Path(str(tmp_path))
    with pytest.raises(ValueError):
        uuid.UUID(root.name)


async def test_a_failure_part_way_leaves_the_old_records(
    task_db, game_systems, tmp_path, monkeypatch
):
    """The records of a pack in use are replaced whole or not at all (#1739)."""
    pack = await _importing_pack(task_db, game_systems)
    pack.status = "active"
    entry = ReferenceEntry(
        pack_id=pack.id,
        system_id=pack.system_id,
        kind="creature",
        slug="old-wren",
        name="Old Wren",
        body_md="",
    )
    task_db.add(entry)
    await task_db.flush()
    pack_id, entry_id = pack.id, entry.id
    staged = tmp_path / "pack.qbpack"
    staged.write_bytes(qbpack_bytes([creature()]))
    write = import_service.write_records

    async def _write_then_fail(*args, **kwargs):
        await write(*args, **kwargs)
        raise RuntimeError("the database went away")

    monkeypatch.setattr(import_service, "write_records", _write_then_fail)
    # As in production, where the rollback goes back to before the import.
    point = await task_db.begin_nested()
    monkeypatch.setattr(task_db, "rollback", point.rollback)

    result = await _import_content_pack_async(
        pack_id=str(pack_id),
        staged_path=str(staged),
        filename="x.qbpack",
        format_hint=None,
        default_visibility="members",
        user_id=None,
    )
    assert result["status"] == "failed"
    assert "database" not in result["error"]
    left = (await task_db.execute(select(ReferenceEntry.id, ReferenceEntry.name))).all()
    assert [tuple(row) for row in left] == [(entry_id, "Old Wren")]
    row = await task_db.get(ContentPack, pack_id, populate_existing=True)
    assert row.status == "active"


async def test_a_pack_removed_while_it_was_read_stays_removed(
    task_db, game_systems, tmp_path, monkeypatch
):
    pack = await _importing_pack(task_db, game_systems)
    pack_id = pack.id
    staged = tmp_path / "pack.qbpack"
    staged.write_bytes(qbpack_bytes([creature()]))

    async def _removed(*_args, **_kwargs):
        raise import_service.PackGone()

    async def _no_rollback():
        return None

    monkeypatch.setattr(import_service, "import_from_path", _removed)
    monkeypatch.setattr(task_db, "rollback", _no_rollback)
    result = await _import_content_pack_async(
        pack_id=str(pack_id),
        staged_path=str(staged),
        filename="x.qbpack",
        format_hint=None,
        default_visibility="members",
        user_id=None,
    )
    assert result == {"status": "gone", "pack_id": str(pack_id)}
    assert not staged.exists()
