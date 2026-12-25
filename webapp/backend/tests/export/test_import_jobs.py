"""A campaign import as a job the worker reads (#1054, D281).

The backend takes the upload and answers 202 with a job; the worker reads
the file; the page follows the job. These are the job's own tests: its
states and what each answers, who may read it, the limits counted from the
table, what a second delivery and a dead worker leave behind, the sweep, and
the pending upload, which is gone after every outcome.

What an import refuses and brings is tested where it always was (the rest of
``tests/export``), through ``import_answer``.
"""

from __future__ import annotations

import errno
import io
import json
import os
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import select, update

from app.models.campaign import Campaign
from app.models.import_job import ImportJob
from app.models.lore_entry import LoreAttachment
from app.models.user import User
from app.services import archive_zip, files_service, import_jobs, import_service
from app.tasks import import_jobs as import_tasks
from app.tasks import cleanup_tasks, map_tiles
from app.tasks.map_tiles import MapLockBusy

URL = "/api/campaigns/import"
MB = 1024 * 1024


# ── Builders and fixtures ────────────────────────────────────────────────────


def _data(name: str = "The Salt Crown", **more) -> dict:
    return {
        "schema_version": "18",
        "campaign": {"name": name},
        "members": [{"key": "m1", "display_name": "Ossian", "role": "player"}],
        "sessions": [],
        "milestones": [],
        "lore_entries": [],
        "lore_relationships": [],
        "npcs": [],
        **more,
    }


def _zip(data: dict | bytes | None = None, **files: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        if data is not None:
            raw = data if isinstance(data, bytes) else json.dumps(data).encode()
            zf.writestr("data.json", raw)
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _with_a_file() -> bytes:
    """An export whose one page has one attachment: an import that stores
    something on disk before it is done."""
    data = _data(
        lore_entries=[
            {
                "key": "p",
                "title": "A page",
                "entry_type": "document",
                "body": "",
                "attachments": [{"asset_path": "media/files/a.txt"}],
            }
        ]
    )
    return _zip(data, **{"media/files/a.txt": b"a handout\n"})


@pytest.fixture
def left_waiting(monkeypatch):
    """Queue nothing: the job stays as the route left it. The ids asked for."""
    asked: list[uuid.UUID] = []

    async def note(job_id) -> None:
        asked.append(job_id)

    monkeypatch.setattr(import_jobs, "queue", note)
    return asked


@pytest.fixture
def read(same_task_session):
    """One delivery of the worker's task, in the test's session."""

    async def deliver(job_id) -> dict:
        return await import_tasks._read_import_async(str(job_id))

    return deliver


async def _post(api, content: bytes, who: str = "dana", filename: str = "export.zip"):
    return await api(
        who, "POST", URL, files={"file": (filename, content, "application/zip")}
    )


async def _jobs(db) -> list[ImportJob]:
    return list(
        (
            await db.execute(
                select(ImportJob)
                .order_by(ImportJob.created_at)
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )


async def _campaign_names(db) -> set[str]:
    return set((await db.execute(select(Campaign.name))).scalars())


def _pending(media_root) -> list[str]:
    directory = media_root / "private" / ".imports"
    return sorted(os.listdir(directory)) if directory.exists() else []


def _stored(media_root) -> list:
    root = media_root / "private" / "campaigns"
    return sorted(p for p in root.rglob("*") if p.is_file()) if root.exists() else []


async def _make_job(db, user_id, status: str, **values) -> ImportJob:
    job = ImportJob(id=uuid.uuid4(), user_id=user_id, status=status, **values)
    db.add(job)
    await db.flush()
    return job


def _ago(**kw) -> datetime:
    return datetime.now(timezone.utc) - timedelta(**kw)


# ── The route answers with a job, at once ────────────────────────────────────


async def test_an_import_answers_202_with_a_job_that_is_waiting(
    api, world, db, media_root, left_waiting
):
    response = await _post(api, _zip(_data()))
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "waiting"
    assert (body["result"], body["detail"], body["status_code"]) == (None, None, None)
    assert left_waiting == [uuid.UUID(body["id"])]

    # Nothing was read: there is no campaign, and the upload is kept for the
    # worker under the job's id and nothing else.
    assert "The Salt Crown" not in await _campaign_names(db)
    assert _pending(media_root) == [f"{body['id']}.zip"]
    [job] = await _jobs(db)
    assert (job.status, job.user_id) == ("waiting", world.id("dana"))
    assert job.limit_bytes == 1024 * MB


async def test_the_job_is_followed_from_waiting_to_working_to_done(
    api, world, db, media_root, left_waiting, read
):
    job_id = (await _post(api, _zip(_data()))).json()["id"]
    url = f"{URL}/jobs/{job_id}"

    assert (await api("dana", "GET", url)).json()["status"] == "waiting"

    await db.execute(
        update(ImportJob)
        .where(ImportJob.id == uuid.UUID(job_id))
        .values(status="working")
    )
    working = (await api("dana", "GET", url)).json()
    assert working["status"] == "working"
    assert working["result"] is None

    await db.execute(
        update(ImportJob)
        .where(ImportJob.id == uuid.UUID(job_id))
        .values(status="waiting")
    )
    assert (await read(job_id))["status"] == "done"
    done = (await api("dana", "GET", url)).json()
    assert done["status"] == "done"
    # The body the import answered when it was one request.
    assert set(done["result"]) == {
        "id",
        "name",
        "unlinked_member_count",
        "sheets_left_out",
        "rule_links",
        "files_left_out",
        "clone",
    }
    assert done["result"]["clone"] is None
    assert done["result"]["name"] == "The Salt Crown"
    assert done["result"]["unlinked_member_count"] == 1
    campaign = await db.get(Campaign, uuid.UUID(done["result"]["id"]))
    assert campaign.owner_id == world.id("dana")
    [job] = await _jobs(db)
    assert job.campaign_id == campaign.id == job.planned_campaign_id
    assert _pending(media_root) == []


async def test_a_file_the_worker_refuses_ends_the_job_with_the_sentence_and_422(
    api, world, db, media_root, left_waiting, read
):
    before = await _campaign_names(db)
    job_id = (await _post(api, _zip(b'["a list, not an export"]'))).json()["id"]
    assert (await read(job_id))["status"] == "failed"

    body = (await api("dana", "GET", f"{URL}/jobs/{job_id}")).json()
    assert body["status"] == "failed"
    assert body["status_code"] == 422
    assert body["detail"] == (
        "data.json is not a Wayside Table export: it must hold one object."
    )
    assert body["result"] is None
    assert await _campaign_names(db) == before
    assert _pending(media_root) == []


@pytest.mark.parametrize(
    "content, said",
    [
        (b"not a zip", archive_zip.NOT_A_ZIP),
        (_zip(None, **{"README.md": b"# old"}), import_service.NO_DATA_JSON),
    ],
    ids=["not a zip", "no data.json"],
)
async def test_a_file_that_is_not_an_export_is_refused_at_once_and_leaves_no_job(
    api, world, db, media_root, left_waiting, content, said
):
    """What needs no reading is said by the request, as it always was."""
    response = await _post(api, content)
    assert response.status_code == 422
    assert response.json() == {"detail": said}
    assert left_waiting == []
    assert await _jobs(db) == []
    assert _pending(media_root) == []


async def test_a_file_over_the_limit_is_a_413_and_leaves_no_job(
    api, world, db, media_root, left_waiting, limit
):
    limit(1000)
    response = await _post(api, _zip(_data(), pad=b"x" * 5000))
    assert response.status_code == 413
    assert await _jobs(db) == []
    assert _pending(media_root) == []


async def test_an_import_that_cannot_be_queued_is_a_503_and_keeps_nothing(
    api, world, db, media_root, monkeypatch
):
    async def broker_down(job_id) -> None:
        raise ConnectionError("redis is away")

    monkeypatch.setattr(import_jobs, "queue", broker_down)
    response = await _post(api, _zip(_data()))
    assert response.status_code == 503
    assert response.json() == {"detail": import_jobs.NOT_QUEUED[1]}
    [job] = await _jobs(db)
    assert (job.status, job.status_code) == ("failed", 503)
    assert _pending(media_root) == []
    # And it holds no place: the person can try again.
    monkeypatch.setattr(import_jobs, "queue", lambda job_id: _nothing())
    assert (await _post(api, _zip(_data()))).status_code == 202


async def _nothing() -> None:
    return None


async def test_nothing_is_stored_and_no_job_is_made_before_the_person_is_known(
    db, media_root, world
):
    from httpx import ASGITransport, AsyncClient

    from app.auth.dependencies import get_current_user
    from app.database import get_db
    from app.main import app

    async def _get_db():
        yield db

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides.pop(get_current_user, None)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as anon:
            response = await anon.post(
                URL, files={"file": ("export.zip", _zip(_data()), "application/zip")}
            )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 401
    assert await _jobs(db) == []
    assert _pending(media_root) == []


# ── Who may read a job ───────────────────────────────────────────────────────


async def test_a_job_is_its_starters_and_an_administrators_and_no_one_elses(
    api, world, db, media_root, left_waiting, read
):
    job_id = (await _post(api, _zip(b"{not json"))).json()["id"]
    await read(job_id)
    url = f"{URL}/jobs/{job_id}"

    mine = await api("dana", "GET", url)
    assert mine.status_code == 200
    assert "not valid JSON" in mine.json()["detail"]

    # Another GM of the same campaign, a player, a stranger: the same 404 a
    # job that does not exist gets, and not a word of the refusal.
    missing = await api("dana", "GET", f"{URL}/jobs/{uuid.uuid4()}")
    assert missing.status_code == 404
    for who in ("joss", "priya", "kit"):
        theirs = await api(who, "GET", url)
        assert theirs.status_code == 404, who
        assert theirs.json() == missing.json()
        assert "JSON" not in theirs.text

    world.users["kit"].is_admin = True
    await db.flush()
    assert (await api("kit", "GET", url)).status_code == 200


async def test_a_job_whose_file_is_still_arriving_is_not_read_by_anyone(api, world, db):
    job = await _make_job(db, world.id("dana"), "receiving")
    assert (await api("dana", "GET", f"{URL}/jobs/{job.id}")).status_code == 404


async def test_a_job_id_that_is_not_one_is_a_422_not_a_campaign(api, world):
    response = await api("dana", "GET", f"{URL}/jobs/not-an-id")
    assert response.status_code == 422


# ── Coming back to the page: my latest import ────────────────────────────────


async def test_my_latest_import_is_null_when_there_is_none(api, world):
    response = await api("dana", "GET", f"{URL}/jobs/latest")
    assert response.status_code == 200
    assert response.json() is None


async def test_my_latest_import_is_the_one_under_way(
    api, world, db, media_root, left_waiting
):
    job_id = (await _post(api, _zip(_data()))).json()["id"]
    latest = (await api("dana", "GET", f"{URL}/jobs/latest")).json()
    assert (latest["id"], latest["status"]) == (job_id, "waiting")


async def test_my_latest_import_is_mine_alone_even_for_an_administrator(
    api, world, db, media_root, left_waiting
):
    await _post(api, _zip(_data()))
    world.users["kit"].is_admin = True
    await db.flush()
    assert (await api("kit", "GET", f"{URL}/jobs/latest")).json() is None
    assert (await api("joss", "GET", f"{URL}/jobs/latest")).json() is None


async def test_my_latest_import_is_one_that_ended_today_and_not_an_older_one(
    api, world, db
):
    old = await _make_job(
        db,
        world.id("dana"),
        "done",
        created_at=_ago(days=2),
        finished_at=_ago(days=2),
        result={"id": str(uuid.uuid4()), "name": "Old", "unlinked_member_count": 0},
    )
    assert (await api("dana", "GET", f"{URL}/jobs/latest")).json() is None

    recent = await _make_job(
        db,
        world.id("dana"),
        "failed",
        created_at=_ago(hours=2),
        finished_at=_ago(hours=2),
        status_code=422,
        detail="data.json is not valid JSON",
    )
    latest = (await api("dana", "GET", f"{URL}/jobs/latest")).json()
    assert latest["id"] == str(recent.id) != str(old.id)
    assert (latest["status"], latest["status_code"]) == ("failed", 422)


async def test_an_upload_still_arriving_is_not_my_latest_import(api, world, db):
    await _make_job(db, world.id("dana"), "receiving")
    assert (await api("dana", "GET", f"{URL}/jobs/latest")).json() is None


# ── The limits, counted from the table ───────────────────────────────────────


@pytest.mark.parametrize("state", ["receiving", "waiting", "working"])
async def test_two_imports_under_way_on_the_server_refuse_a_third_before_its_body(
    api, world, db, media_root, left_waiting, monkeypatch, state
):
    """Whatever process took them, and whether they are arriving, waiting
    for the worker or being read: the count is the table's."""
    await _make_job(db, world.id("joss"), state)
    await _make_job(db, world.id("priya"), "waiting")
    monkeypatch.setattr(
        import_jobs, "open_receiving", lambda job_id: pytest.fail("a file was made")
    )
    assert archive_zip.MAX_CONCURRENT_IMPORTS == 2
    response = await _post(api, _zip(_data()))
    assert response.status_code == 503
    assert response.headers["retry-after"]
    assert "Another import is in progress" in response.json()["detail"]
    assert len(await _jobs(db)) == 2


@pytest.mark.parametrize("state", ["receiving", "waiting", "working"])
async def test_a_person_with_an_import_under_way_cannot_start_another(
    api, world, db, media_root, left_waiting, monkeypatch, state
):
    await _make_job(db, world.id("dana"), state)
    monkeypatch.setattr(
        import_jobs, "open_receiving", lambda job_id: pytest.fail("a file was made")
    )
    response = await _post(api, _zip(_data()))
    assert response.status_code == 429
    assert "already have an import" in response.json()["detail"]
    assert len(await _jobs(db)) == 1


async def test_one_person_cannot_queue_a_second_import_behind_their_first(
    api, world, db, media_root, left_waiting
):
    """The limit is on the job, not only on the upload: the first request
    has answered, and its job still holds the person's place."""
    assert (await _post(api, _zip(_data()))).status_code == 202
    again = await _post(api, _zip(_data("Another")))
    assert again.status_code == 429
    assert len(_pending(media_root)) == 1
    # Someone else still can: one place is left.
    assert (await _post(api, _zip(_data()), who="joss")).status_code == 202
    assert (await _post(api, _zip(_data()), who="priya")).status_code == 503


async def test_the_person_being_refused_for_their_own_is_told_so_on_a_full_server(
    api, world, db, media_root, left_waiting
):
    await _make_job(db, world.id("dana"), "working")
    await _make_job(db, world.id("joss"), "waiting")
    assert (await _post(api, _zip(_data()))).status_code == 429


async def test_ended_jobs_and_dead_uploads_hold_no_place(
    api, world, db, media_root, left_waiting
):
    await _make_job(db, world.id("dana"), "done", finished_at=_ago(minutes=1))
    await _make_job(db, world.id("dana"), "failed", finished_at=_ago(minutes=1))
    # An upload not heard from for longer than a live one can be quiet.
    await _make_job(
        db,
        world.id("dana"),
        "receiving",
        heartbeat_at=_ago(seconds=import_jobs.RECEIVING_DEAD_SECONDS + 5),
    )
    await _make_job(
        db,
        world.id("joss"),
        "receiving",
        heartbeat_at=_ago(seconds=import_jobs.RECEIVING_DEAD_SECONDS + 5),
    )
    await _make_job(db, world.id("priya"), "waiting")
    assert (await _post(api, _zip(_data()))).status_code == 202


async def test_a_place_is_free_again_once_the_job_ends(
    api, world, db, media_root, left_waiting, read
):
    job_id = (await _post(api, _zip(_data()))).json()["id"]
    assert (await _post(api, _zip(_data()))).status_code == 429
    await read(job_id)
    assert (await _post(api, _zip(_data("Second")))).status_code == 202


async def test_an_upload_says_it_is_alive_as_it_arrives(db, world, monkeypatch):
    job = await _make_job(db, world.id("dana"), "receiving", heartbeat_at=_ago(hours=1))
    beat = import_jobs.Heartbeat(db, job.id)
    await beat()  # too soon after it was made: nothing is written
    [same] = await _jobs(db)
    assert same.heartbeat_at < _ago(minutes=30)
    monkeypatch.setattr(import_jobs, "HEARTBEAT_SECONDS", 0)
    await beat()
    [beaten] = await _jobs(db)
    assert beaten.heartbeat_at > _ago(minutes=30)


async def test_an_upload_the_sweep_took_for_dead_is_refused_and_removed(
    api, world, db, media_root, left_waiting, monkeypatch
):
    real = import_jobs.keep_upload

    def taken_for_dead(job_id):
        real(job_id)
        # As the sweep does to an upload it has not heard from.
        return None

    async def not_arriving(db, job_id, limit_bytes):
        return False

    monkeypatch.setattr(import_jobs, "keep_upload", taken_for_dead)
    monkeypatch.setattr(import_jobs, "set_waiting", not_arriving)
    response = await _post(api, _zip(_data()))
    assert response.status_code == 408
    assert left_waiting == []
    assert await _jobs(db) == []
    assert _pending(media_root) == []


# ── The task: one transaction, and nothing left behind ───────────────────────


async def test_an_import_that_fails_part_way_leaves_no_campaign_and_no_file(
    api, world, db, media_root, left_waiting, read, monkeypatch
):
    """The page and its attachment were written, and then the import broke.
    The campaign, the page and the file all go; the job says so in words of
    ours, never the exception's."""
    real = import_service.import_campaign
    seen = {}

    async def breaks(archive, user, session, report, **kwargs):
        campaign = await real(archive, user, session, report, **kwargs)
        await session.flush()
        seen["stored"] = len(_stored(media_root))
        seen["attachments"] = len(
            (await session.execute(select(LoreAttachment))).scalars().all()
        )
        seen["campaign"] = campaign.id
        raise RuntimeError("/app/secret/path went away")

    monkeypatch.setattr(import_service, "import_campaign", breaks)
    before = await _campaign_names(db)
    attachments_before = len((await db.execute(select(LoreAttachment))).scalars().all())
    job_id = (await _post(api, _with_a_file())).json()["id"]
    assert (await read(job_id))["status"] == "failed"

    assert seen["stored"] == 1 and seen["attachments"] == attachments_before + 1
    [job] = await _jobs(db)
    assert (job.status, job.status_code, job.detail) == ("failed", *import_jobs.OURS)
    assert "secret" not in job.detail
    assert job.campaign_id is None and job.result is None
    assert await _campaign_names(db) == before
    assert (
        len((await db.execute(select(LoreAttachment))).scalars().all())
        == attachments_before
    )
    assert _stored(media_root) == []
    assert _pending(media_root) == []


async def test_a_full_disk_while_storing_files_is_the_507_sentence(
    api, world, db, media_root, left_waiting, read, monkeypatch
):
    async def full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(import_service, "import_campaign", full)
    job_id = (await _post(api, _zip(_data()))).json()["id"]
    await read(job_id)
    [job] = await _jobs(db)
    assert (job.status, job.status_code) == ("failed", 507)
    assert job.detail == (
        "This server ran out of room while storing the campaign's files. "
        "Nothing was imported."
    )


async def test_an_import_stopped_for_taking_too_long_says_so(
    api, world, db, media_root, left_waiting, read, monkeypatch
):
    async def slow(*args, **kwargs):
        raise SoftTimeLimitExceeded()

    monkeypatch.setattr(import_service, "import_campaign", slow)
    job_id = (await _post(api, _zip(_data()))).json()["id"]
    await read(job_id)
    [job] = await _jobs(db)
    assert (job.status, job.status_code, job.detail) == (
        "failed",
        *import_jobs.TOOK_TOO_LONG,
    )


def _grow_after(monkeypatch, looks: int) -> None:
    """Have the process read as within bounds for *looks* looks, then as
    having grown by more than an import may."""
    seen = {"n": 0}
    real = import_tasks._resident_bytes()

    def resident() -> int:
        seen["n"] += 1
        grown = import_tasks.IMPORT_MEMORY_BYTES + 1 if seen["n"] > looks else 0
        return real + grown

    monkeypatch.setattr(import_tasks, "_resident_bytes", resident)
    monkeypatch.setattr(import_tasks, "MEMORY_CHECK_SECONDS", 0.01)


async def test_an_import_that_outgrows_the_workers_memory_is_stopped_and_says_so(
    api, world, db, media_root, left_waiting, read, monkeypatch
):
    """A file inside both caps on ``data.json`` can still be nothing but
    rows, each an object held until the commit, built in loops that never
    wait. The process is watched from a thread and stopped by a signal,
    wherever it is, in words, before the kernel would stop it without any.
    And the stop passes through the places an import turns any
    ``Exception`` into a refusal of its own."""
    import time

    real = import_service.import_campaign
    seen = {}

    async def all_rows(archive, user, session, report, **kwargs):
        await real(archive, user, session, report, **kwargs)
        await session.flush()
        seen["stored"] = len(_stored(media_root))
        _grow_after(monkeypatch, looks=1)
        rows = []
        try:
            until = time.monotonic() + 20
            while time.monotonic() < until:  # row after row, and not one await
                rows.append(object())
        except Exception as exc:  # noqa: BLE001 — as sheet_archive does
            raise import_service.ImportError("a sheet could not be read") from exc
        pytest.fail("the import was not stopped")

    monkeypatch.setattr(import_service, "import_campaign", all_rows)
    before = await _campaign_names(db)
    job_id = (await _post(api, _with_a_file())).json()["id"]
    started = time.monotonic()
    assert (await read(job_id))["status"] == "failed"
    assert time.monotonic() - started < 10  # stopped, not run out

    assert seen["stored"] == 1
    [job] = await _jobs(db)
    assert (job.status, job.status_code, job.detail) == (
        "failed",
        *import_jobs.TOO_MUCH,
    )
    assert job.status_code == 422
    assert await _campaign_names(db) == before
    assert _stored(media_root) == []
    assert _pending(media_root) == []


async def test_the_memory_bound_leaves_an_import_within_it_alone_and_cleans_up(
    monkeypatch,
):
    import asyncio
    import signal
    import threading

    monkeypatch.setattr(import_tasks, "MEMORY_CHECK_SECONDS", 0.01)
    before = signal.getsignal(import_tasks._MEMORY_SIGNAL)
    threads = threading.active_count()

    async def work():
        await asyncio.sleep(0.05)
        return "made"

    assert await import_tasks._within_memory(work()) == "made"

    async def refuses():
        raise import_service.ImportError("not an export")

    with pytest.raises(import_service.ImportError):
        await import_tasks._within_memory(refuses())

    # The thread is gone, and the signal is never left at "end the process".
    assert threading.active_count() == threads
    after = signal.getsignal(import_tasks._MEMORY_SIGNAL)
    assert after == (signal.SIG_IGN if before in (None, signal.SIG_DFL) else before)


def test_the_memory_bound_does_nothing_off_the_main_thread(monkeypatch):
    import signal
    import threading

    monkeypatch.setattr(import_tasks, "_resident_bytes", lambda: 1 << 60)
    before = signal.getsignal(import_tasks._MEMORY_SIGNAL)
    seen = {}

    def elsewhere():
        with import_tasks._MemoryBound() as bound:
            seen["thread"] = bound._thread
            seen["stopped_at"] = bound.stopped_at

    thread = threading.Thread(target=elsewhere)
    thread.start()
    thread.join()
    assert seen == {"thread": None, "stopped_at": None}
    assert signal.getsignal(import_tasks._MEMORY_SIGNAL) == before


def test_a_worker_process_that_has_been_large_is_replaced_after_its_task():
    """What a large import leaves in its process is not handed back, and the
    bound on the next one is on growth: so the next one starts in a fresh
    process."""
    conf = cleanup_tasks.celery_app.conf
    assert conf.worker_max_memory_per_child == 300_000  # KiB, of its peak
    assert conf.worker_max_memory_per_child * 1024 < import_tasks.IMPORT_MEMORY_BYTES


def test_the_memory_bound_leaves_room_in_the_workers_gigabyte():
    assert import_tasks.IMPORT_MEMORY_BYTES == 400 * MB
    assert import_tasks._resident_bytes() > 10 * MB  # it can be read here
    assert not issubclass(import_tasks._TooMuch, Exception)


def test_a_delivery_stopped_for_memory_outside_the_import_ends_the_job(monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def free():
        yield

    async def stopped(job_id, planned=None):
        raise import_tasks._TooMuch()

    ended = []

    async def end(job_id, words, planned=None):
        ended.append(words)
        return {"status": "failed"}

    monkeypatch.setattr(import_tasks, "_read_import_async", stopped)
    monkeypatch.setattr(import_tasks, "_end_unfinished", end)
    result, asked = _deliver(monkeypatch, retries=0, body=free)
    assert result == {"status": "failed"}
    assert asked == {}
    assert ended == [import_jobs.TOO_MUCH]


async def test_a_job_whose_upload_is_gone_fails_in_words(
    api, world, db, media_root, left_waiting, read
):
    job_id = (await _post(api, _zip(_data()))).json()["id"]
    import_jobs.pending_path(uuid.UUID(job_id)).unlink()
    assert (await read(job_id))["status"] == "failed"
    [job] = await _jobs(db)
    assert (job.status, job.status_code, job.detail) == (
        "failed",
        *import_jobs.UPLOAD_GONE,
    )


async def test_the_worker_reads_under_the_limit_the_file_was_taken_under(
    api, world, db, media_root, left_waiting, read, limit
):
    limit(100_000)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("data.json", b" " * 200_000 + json.dumps(_data()).encode())
    content = buf.getvalue()
    assert len(content) < 100_000
    job_id = (await _post(api, content)).json()["id"]
    # An administrator raises the limit while it waits: the job keeps its own.
    limit(10 * MB)
    await read(job_id)
    [job] = await _jobs(db)
    assert job.status_code == 422
    assert "unpacks to more than" in job.detail


async def test_the_imports_maps_are_asked_for_once_it_has_committed(
    api, world, db, media_root, left_waiting, read, walks
):
    """One walker for the import's maps (#1077), queued by the task after
    its commit, as the route did: not when the upload is taken."""
    from tests.export.test_export_files_maps import _file, _png

    data = _file()
    data["atlas"]["maps"][0]["image_asset_path"] = "media/maps/m.png"
    job_id = (await _post(api, _zip(data, **{"media/maps/m.png": _png()}))).json()["id"]
    assert walks == []
    assert (await read(job_id))["status"] == "done"
    [job] = await _jobs(db)
    assert walks == [str(job.campaign_id)]
    waiting = [p for p in _stored(media_root) if "imported" in p.name]
    assert len(waiting) == 1  # the picture, left for the walker to check


async def test_maps_that_cannot_be_queued_say_so_and_the_import_still_lands(
    api, world, db, media_root, left_waiting, read, monkeypatch
):
    from app.models.map import Map
    from tests.export.test_export_files_maps import _file, _png

    def broker_down(campaign_id):
        raise ConnectionError("redis is away")

    monkeypatch.setattr(map_tiles.restore_imported_maps, "delay", broker_down)
    data = _file()
    data["atlas"]["maps"][0]["image_asset_path"] = "media/maps/m.png"
    job_id = (await _post(api, _zip(data, **{"media/maps/m.png": _png()}))).json()["id"]
    assert (await read(job_id))["status"] == "done"
    [job] = await _jobs(db)
    [m] = (
        await db.execute(select(Map).where(Map.campaign_id == job.campaign_id))
    ).scalars()
    assert (m.tiles_status, m.tiles_failure_reason) == (
        "failed",
        map_tiles.IMPORTED_CHECK_DIED,
    )


# ── A second delivery, and a worker that died ────────────────────────────────


async def test_a_second_delivery_of_a_finished_job_does_nothing(
    api, world, db, media_root, left_waiting, read
):
    job_id = (await _post(api, _zip(_data()))).json()["id"]
    assert (await read(job_id))["status"] == "done"
    [done] = await _jobs(db)
    names = await _campaign_names(db)
    answer = dict(done.result)

    again = await read(job_id)
    assert again["status"] == "nothing"
    [same] = await _jobs(db)
    assert (same.status, same.result, same.campaign_id) == (
        "done",
        answer,
        done.campaign_id,
    )
    assert await _campaign_names(db) == names
    assert len([n for n in names if n == "The Salt Crown"]) == 1


async def test_a_second_delivery_of_a_refused_job_does_nothing(
    api, world, db, media_root, left_waiting, read
):
    job_id = (await _post(api, _zip(b"{not json"))).json()["id"]
    await read(job_id)
    [first] = await _jobs(db)
    said = first.detail
    assert (await read(job_id))["status"] == "nothing"
    [same] = await _jobs(db)
    assert (same.status, same.status_code, same.detail) == ("failed", 422, said)


async def test_a_job_found_working_on_redelivery_is_failed_and_cleared_not_read_again(
    api, world, db, media_root, left_waiting, read, monkeypatch
):
    """The worker died while it read the file (out of memory, say), and
    Celery delivered the task again. The file is not opened a second time:
    a file that killed one worker would kill the next."""
    job_id = uuid.UUID((await _post(api, _with_a_file())).json()["id"])
    planned = uuid.uuid4()
    # As the dead delivery left things: the job taken up, a file stored
    # under the id the campaign was to have, no campaign, the upload there.
    await db.execute(
        update(ImportJob)
        .where(ImportJob.id == job_id)
        .values(
            status="working", started_at=_ago(minutes=1), planned_campaign_id=planned
        )
    )
    orphan = media_root / "private" / "campaigns" / str(planned) / "files" / "a.txt"
    orphan.parent.mkdir(parents=True)
    orphan.write_bytes(b"a handout\n")
    monkeypatch.setattr(
        import_service,
        "import_campaign",
        lambda *a, **k: pytest.fail("the file was read again"),
    )
    before = await _campaign_names(db)

    assert (await read(job_id))["status"] == "failed"
    [job] = await _jobs(db)
    assert (job.status, job.status_code, job.detail) == ("failed", *import_jobs.DIED)
    assert await _campaign_names(db) == before
    assert _stored(media_root) == []
    assert not orphan.parent.parent.exists()
    assert _pending(media_root) == []
    # And a third delivery finds it ended.
    assert (await read(job_id))["status"] == "nothing"


async def test_a_job_the_sweep_gave_up_on_does_not_land_afterwards(
    api, world, db, media_root, left_waiting, read, monkeypatch
):
    """The sweep ended the job while the worker was still reading it. What
    the worker then finished is not kept: the job's word is "failed", and a
    campaign beside it would be one nobody was told of."""
    real = import_service.import_campaign

    async def overtaken(archive, user, session, report, **kwargs):
        campaign = await real(archive, user, session, report, **kwargs)
        await import_jobs.fail(session, job_id, import_jobs.DIED)
        return campaign

    monkeypatch.setattr(import_service, "import_campaign", overtaken)
    before = await _campaign_names(db)
    job_id = uuid.UUID((await _post(api, _with_a_file())).json()["id"])
    await read(job_id)
    [job] = await _jobs(db)
    assert job.status == "failed"
    assert job.campaign_id is None
    assert await _campaign_names(db) == before
    assert _stored(media_root) == []
    assert _pending(media_root) == []


async def test_a_delivery_for_a_job_that_is_gone_removes_its_upload(
    db, world, media_root, read
):
    job_id = uuid.uuid4()
    import_jobs.pending_dir().mkdir(parents=True)
    import_jobs.pending_path(job_id).write_bytes(b"PK")
    assert (await read(job_id))["status"] == "gone"
    assert _pending(media_root) == []


# ── The Celery task around it: the lock, and giving the slot back ────────────


class _Retried(Exception):
    pass


def _deliver(monkeypatch, *, retries: int, body):
    """Call the Celery task as a worker would, with ``retry`` recorded."""
    asked = {}

    def retry(**kwargs):
        asked.update(kwargs)
        raise _Retried()

    task = import_tasks.read_import
    monkeypatch.setattr(task, "retry", retry)
    monkeypatch.setattr(import_tasks, "one_map_at_a_time", body)
    task.push_request(retries=retries)
    try:
        return task.run("7f3c1d1e-0000-4000-8000-000000000001"), asked
    except _Retried:
        return None, asked
    finally:
        task.pop_request()


def test_the_task_takes_the_lock_a_maps_picture_takes(monkeypatch):
    """One import at a time, and never beside a map's decode: the same lock."""
    assert import_tasks.one_map_at_a_time is map_tiles.one_map_at_a_time


def test_an_import_that_finds_the_lock_held_gives_its_slot_back(monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def busy():
        raise MapLockBusy()
        yield

    read_called = []
    monkeypatch.setattr(
        import_tasks,
        "_read_import_async",
        lambda job_id, planned=None: read_called.append(job_id),
    )
    result, asked = _deliver(monkeypatch, retries=3, body=busy)
    assert result is None
    assert read_called == []  # nothing was taken up: the job is still waiting
    assert 0 < asked["countdown"] <= map_tiles.BUSY_RETRY_CAP_SECONDS * 1.25
    assert asked["max_retries"] is None


def test_an_import_that_never_gets_the_lock_is_failed_in_words(monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def busy():
        raise MapLockBusy()
        yield

    ended = []

    async def end(job_id, words, planned=None):
        ended.append(words)
        return {"status": "failed"}

    monkeypatch.setattr(import_tasks, "_end_waiting", end)
    result, asked = _deliver(
        monkeypatch, retries=import_tasks.BUSY_MAX_RETRIES, body=busy
    )
    assert result == {"status": "failed"}
    assert asked == {}
    assert ended == [import_jobs.BUSY_TOO_LONG]


def test_a_delivery_that_raises_before_taking_the_job_up_comes_again(monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def free():
        yield

    async def database_away(job_id, planned=None):
        raise ConnectionError("the database is away")

    async def still_waiting(job_id, words, planned=None):
        return {"status": "waiting"}

    monkeypatch.setattr(import_tasks, "_read_import_async", database_away)
    monkeypatch.setattr(import_tasks, "_end_unfinished", still_waiting)
    result, asked = _deliver(monkeypatch, retries=0, body=free)
    assert result is None
    assert asked["countdown"] == import_tasks.ERROR_RETRY_SECONDS


def test_a_delivery_that_raises_after_taking_the_job_up_ends_it(monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def free():
        yield

    async def breaks(job_id, planned=None):
        raise RuntimeError("something else")

    ended = []

    async def end(job_id, words, planned=None):
        ended.append(words)
        return {"status": "failed"}

    monkeypatch.setattr(import_tasks, "_read_import_async", breaks)
    monkeypatch.setattr(import_tasks, "_end_unfinished", end)
    result, asked = _deliver(monkeypatch, retries=0, body=free)
    assert result == {"status": "failed"}
    assert asked == {}
    assert ended == [import_jobs.OURS]


def test_the_task_is_stopped_before_the_sweep_would_call_it_dead():
    task = import_tasks.read_import
    assert task.soft_time_limit == import_jobs.WORKING_MAX_SECONDS
    assert task.soft_time_limit < task.time_limit < import_jobs.WORKING_DEAD_SECONDS
    assert task.name in cleanup_tasks.celery_app.tasks


# ── The sweep ────────────────────────────────────────────────────────────────


@pytest.fixture
def requeued(monkeypatch):
    asked: list[str] = []
    monkeypatch.setattr(import_tasks.read_import, "delay", asked.append)
    return asked


def _upload(job_id, part: bool = False):
    import_jobs.pending_dir().mkdir(parents=True, exist_ok=True)
    path = (import_jobs.receiving_path if part else import_jobs.pending_path)(job_id)
    path.write_bytes(b"PK\x05\x06" + b"\0" * 18)
    return path


async def test_the_sweep_ends_what_nothing_will_finish(db, world, media_root, requeued):
    dana, joss, priya, kit = (world.id(n) for n in ("dana", "joss", "priya", "kit"))
    dead_upload = await _make_job(
        db,
        dana,
        "receiving",
        heartbeat_at=_ago(seconds=import_jobs.RECEIVING_DEAD_SECONDS + 60),
    )
    live_upload = await _make_job(db, joss, "receiving", heartbeat_at=_ago(seconds=20))
    fresh = await _make_job(db, priya, "waiting", heartbeat_at=_ago(minutes=2))
    slow = await _make_job(db, kit, "waiting", heartbeat_at=_ago(minutes=40))
    lost = await _make_job(
        db,
        dana,
        "waiting",
        heartbeat_at=_ago(seconds=import_jobs.WAITING_MAX_SECONDS + 60),
    )
    planned = uuid.uuid4()
    died = await _make_job(
        db,
        joss,
        "working",
        started_at=_ago(seconds=import_jobs.WORKING_DEAD_SECONDS + 60),
        planned_campaign_id=planned,
    )
    reading = await _make_job(db, priya, "working", started_at=_ago(minutes=10))
    for job in (live_upload, dead_upload):
        _upload(job.id, part=True)
    for job in (fresh, slow, lost, died, reading):
        _upload(job.id)
    stored = media_root / "private" / "campaigns" / str(planned) / "files" / "a.txt"
    stored.parent.mkdir(parents=True)
    stored.write_bytes(b"left by the dead worker\n")

    counts = await import_jobs.sweep(db)

    assert counts["failed"] == 2
    assert requeued == [str(slow.id)]
    states = {job.id: job for job in await _jobs(db)}
    assert dead_upload.id not in states
    assert states[live_upload.id].status == "receiving"
    assert states[fresh.id].status == "waiting"
    assert states[slow.id].status == "waiting"
    assert (
        states[lost.id].status,
        states[lost.id].status_code,
        states[lost.id].detail,
    ) == (
        "failed",
        *import_jobs.NEVER_READ,
    )
    assert (
        states[died.id].status,
        states[died.id].status_code,
        states[died.id].detail,
    ) == (
        "failed",
        *import_jobs.DIED,
    )
    assert states[reading.id].status == "working"
    # The uploads of the ended ones are gone, and only theirs.
    assert _pending(media_root) == sorted(
        [
            f"{live_upload.id}.part",
            f"{fresh.id}.zip",
            f"{slow.id}.zip",
            f"{reading.id}.zip",
        ]
    )
    assert _stored(media_root) == []


async def test_the_sweep_forgets_jobs_that_ended_long_ago(db, world, media_root):
    old = await _make_job(db, world.id("dana"), "done", finished_at=_ago(days=8))
    recent = await _make_job(db, world.id("dana"), "failed", finished_at=_ago(days=1))
    await import_jobs.sweep(db)
    assert [job.id for job in await _jobs(db)] == [recent.id]
    assert old.id != recent.id


async def test_an_upload_whose_job_is_gone_is_found_on_disk_and_removed(
    db, world, media_root
):
    """No row answers for it: the job was removed, or never committed. It is
    found by listing the directory, and goes once it is an hour old."""
    old, new = uuid.uuid4(), uuid.uuid4()
    old_zip, old_part, new_zip = _upload(old), _upload(old, part=True), _upload(new)
    stale = (datetime.now(timezone.utc) - timedelta(hours=2)).timestamp()
    os.utime(old_zip, (stale, stale))
    os.utime(old_part, (stale, stale))
    ended = await _make_job(db, world.id("dana"), "failed", finished_at=_ago(minutes=1))
    ended_zip = _upload(ended.id)
    live = await _make_job(db, world.id("joss"), "waiting")
    live_zip = _upload(live.id)
    os.utime(live_zip, (stale, stale))

    assert await import_jobs.sweep_pending_files(db) == 3
    assert not old_zip.exists() and not old_part.exists()
    assert not ended_zip.exists()  # ended: at once, whatever its age
    assert new_zip.exists()  # no row, but too new to be sure of
    assert live_zip.exists()  # its job is waiting, however old the file


async def test_the_sweep_touches_only_real_uploads_in_the_pending_directory(
    db, world, media_root, tmp_path
):
    directory = import_jobs.pending_dir()
    directory.mkdir(parents=True)
    stale = (datetime.now(timezone.utc) - timedelta(hours=5)).timestamp()
    outside = tmp_path / "someone-elses.zip"
    outside.write_bytes(b"not ours to remove")
    link = directory / f"{uuid.uuid4()}.zip"
    link.symlink_to(outside)
    os.utime(link, (stale, stale), follow_symlinks=False)
    other = directory / "notes.txt"
    other.write_bytes(b"x")
    named = directory / "not-an-id.zip"
    named.write_bytes(b"x")
    for path in (other, named):
        os.utime(path, (stale, stale))

    assert await import_jobs.sweep_pending_files(db) == 0
    assert outside.read_bytes() == b"not ours to remove"
    assert link.is_symlink() and other.exists() and named.exists()


async def test_a_pending_directory_that_is_a_link_is_never_swept(
    db, world, media_root, tmp_path
):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    victim = elsewhere / f"{uuid.uuid4()}.zip"
    victim.write_bytes(b"x")
    stale = (datetime.now(timezone.utc) - timedelta(hours=5)).timestamp()
    os.utime(victim, (stale, stale))
    (media_root / "private").mkdir(parents=True, exist_ok=True)
    import_jobs.pending_dir().symlink_to(elsewhere, target_is_directory=True)

    assert await import_jobs.sweep_pending_files(db) == 0
    assert victim.exists()
    with pytest.raises(ValueError):
        import_jobs.remove_pending_file(import_jobs.pending_dir() / victim.name)
    with pytest.raises(ValueError):
        import_jobs.open_receiving(uuid.uuid4())


def test_only_a_real_file_in_the_pending_directory_is_ever_removed(
    media_root, tmp_path
):
    directory = import_jobs.pending_dir()
    directory.mkdir(parents=True)
    outside = tmp_path / "x.zip"
    outside.write_bytes(b"x")
    with pytest.raises(ValueError):
        import_jobs.remove_pending_file(outside)
    with pytest.raises(ValueError):
        import_jobs.remove_pending_file(directory / ".." / "campaigns" / "x.zip")
    link = directory / "link.zip"
    link.symlink_to(outside)
    with pytest.raises(ValueError):
        import_jobs.remove_pending_file(link)
    assert outside.exists()
    assert import_jobs.remove_pending_file(directory / "missing.zip") is False
    real = directory / "real.zip"
    real.write_bytes(b"x")
    assert import_jobs.remove_pending_file(real) is True


def test_an_upload_is_made_new_and_private(media_root):
    job_id = uuid.uuid4()
    with import_jobs.open_receiving(job_id) as upload:
        upload.write(b"PK")
    path = import_jobs.receiving_path(job_id)
    assert path.parent == media_root / "private" / ".imports"
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700
    # A second of the same name is refused, never written over.
    with pytest.raises(FileExistsError):
        import_jobs.open_receiving(job_id)


async def test_the_hourly_watchdog_runs_the_import_sweep(
    db, world, media_root, same_task_session, requeued
):
    died = await _make_job(
        db,
        world.id("dana"),
        "working",
        started_at=_ago(seconds=import_jobs.WORKING_DEAD_SECONDS + 60),
    )
    upload = _upload(died.id)
    counts = await cleanup_tasks._unstick_lost_tasks_async()
    assert counts["import"] == 1
    assert not upload.exists()
    [job] = await _jobs(db)
    assert job.status == "failed"


# ── After review (PR 1104) ───────────────────────────────────────────────────
#
# What an independent review of the branch found, each with the test that
# holds it.


# 1. The memory stop is not lost where the signal lands outside the import.


async def test_a_stop_that_lands_in_another_callback_of_the_loop_still_stops_the_import(
    monkeypatch, caplog
):
    """The signal handler used to raise wherever the main thread was. In a
    callback of the event loop's that is not the import's own step (the
    transport handing the database's answer on, say), the loop catches
    whatever a callback raises, logs "Exception in callback" and goes on:
    the import carried on with no bound. The handler now asks the loop to
    cancel the import instead, and the import hears it where it next waits."""
    import asyncio
    import time

    landed_in = []
    real = import_tasks._MemoryBound._stop

    def spy(self, signum, frame):
        try:
            landed_in.append(asyncio.current_task())
        except RuntimeError:
            landed_in.append("no loop")
        return real(self, signum, frame)

    monkeypatch.setattr(import_tasks._MemoryBound, "_stop", spy)
    _grow_after(monkeypatch, looks=1)

    def someone_elses_callback():
        until = time.monotonic() + 0.4
        while time.monotonic() < until:  # the signal arrives in here
            pass

    async def the_import():
        asyncio.get_running_loop().call_soon(someone_elses_callback)
        await asyncio.sleep(20)
        pytest.fail("the import carried on")

    started = time.monotonic()
    with caplog.at_level("ERROR", logger="asyncio"):
        with pytest.raises(import_tasks._TooMuch):
            await import_tasks._within_memory(the_import())
    assert time.monotonic() - started < 5
    assert landed_in and landed_in[0] is None  # not in any task's step
    assert "Exception in callback" not in caplog.text


async def test_a_refusal_after_a_stop_that_did_not_take_keeps_its_own_sentence(
    monkeypatch,
):
    """A stop can be lost (its cancel caught and passed over). If the import
    then goes on and refuses the file for a reason of its own, that reason
    is the job's: it is not rewritten as "too much" because a stop was once
    sent."""
    import asyncio

    over = {"now": True}
    real = import_tasks._resident_bytes()
    looks = {"n": 0}

    def resident() -> int:
        looks["n"] += 1
        grown = looks["n"] > 1 and over["now"]
        return real + (import_tasks.IMPORT_MEMORY_BYTES + 1 if grown else 0)

    monkeypatch.setattr(import_tasks, "_resident_bytes", resident)
    monkeypatch.setattr(import_tasks, "MEMORY_CHECK_SECONDS", 0.01)

    async def the_import():
        try:
            await asyncio.sleep(20)
        except asyncio.CancelledError:
            pass  # lost
        over["now"] = False  # and the memory is handed back
        await asyncio.sleep(0.05)
        raise import_service.ImportError("data.json is not a Wayside Table export.")

    with pytest.raises(import_service.ImportError, match="not a Wayside Table export"):
        await import_tasks._within_memory(the_import())


async def test_a_stop_that_was_lost_is_sent_again_while_memory_is_still_over(
    monkeypatch,
):
    import asyncio
    import time

    _grow_after(monkeypatch, looks=1)
    monkeypatch.setattr(import_tasks, "MEMORY_RESEND_SECONDS", 0.2)
    lost = []

    async def the_import():
        try:
            await asyncio.sleep(20)
        except asyncio.CancelledError:
            lost.append(time.monotonic())  # the first is passed over
        await asyncio.sleep(20)
        pytest.fail("the import carried on unbounded")

    started = time.monotonic()
    with pytest.raises(import_tasks._TooMuch):
        await import_tasks._within_memory(the_import())
    assert len(lost) == 1
    assert 0.15 < time.monotonic() - lost[0] < 5
    assert time.monotonic() - started < 6


async def test_something_else_raised_long_after_a_stop_is_not_called_too_much(
    monkeypatch,
):
    import asyncio
    import time

    bound_seen = {}
    real_enter = import_tasks._MemoryBound.__enter__

    def enter(self):
        bound_seen["bound"] = self
        return real_enter(self)

    monkeypatch.setattr(import_tasks._MemoryBound, "__enter__", enter)
    monkeypatch.setattr(import_tasks, "STOP_UNWIND_SECONDS", 0.05)

    async def the_import():
        bound_seen["bound"].stopped_at = time.monotonic()  # a stop, once
        await asyncio.sleep(0.2)
        raise OSError(errno.ENOSPC, "No space left on device")

    with pytest.raises(OSError):
        await import_tasks._within_memory(the_import())


# 2. The archive thread is done before files are discarded or the lock goes.


async def test_a_read_still_running_when_the_import_stops_cannot_leave_a_file_behind(
    api, world, db, media_root, left_waiting, read, discarded, monkeypatch
):
    """The import stopped waiting for a read (a limit fired, it was
    cancelled); the read runs on to its end on the archive thread and writes
    its file. The files are removed on that thread, behind it, so the file
    it wrote goes with the rest."""
    import threading

    from app.services import archive_zip as zips

    gate, wrote = threading.Event(), threading.Event()

    async def stops_mid_read(archive, user, session, report, campaign_id=None):
        report["campaign_id"] = campaign_id
        late = media_root / "private" / "campaigns" / str(campaign_id) / "files"

        def slow_write():
            gate.wait(10)
            late.mkdir(parents=True, exist_ok=True)
            (late / "late.txt").write_bytes(b"written after the import stopped\n")
            wrote.set()

        zips.after_reads(slow_write)  # queued, and not waited for
        threading.Timer(0.3, gate.set).start()
        raise RuntimeError("stopped while it waited for a read")

    monkeypatch.setattr(import_service, "import_campaign", stops_mid_read)
    job_id = (await _post(api, _zip(_data()))).json()["id"]
    assert (await read(job_id))["status"] == "failed"

    assert wrote.is_set()  # the read did finish, and did write
    assert discarded == [1]  # and the file was there when the files went
    assert _stored(media_root) == []


def test_the_lock_is_not_let_go_while_the_archive_thread_is_still_reading(monkeypatch):
    """Up to a parse's memory is still held by that thread: a map's picture
    let in beside it is the sum the lock exists to prevent."""
    import time
    from contextlib import contextmanager

    from app.services import archive_zip as zips

    order = []

    @contextmanager
    def lock():
        try:
            yield
        finally:
            order.append("lock released")

    async def stops_mid_read(job_id, planned=None):
        def still_reading():
            time.sleep(0.3)
            order.append("read ended")

        zips.after_reads(still_reading)
        raise RuntimeError("a limit fired while it waited")

    async def end(job_id, words, planned=None):
        order.append("files discarded")
        return {"status": "failed"}

    monkeypatch.setattr(import_tasks, "_read_import_async", stops_mid_read)
    monkeypatch.setattr(import_tasks, "_end_unfinished", end)
    result, _asked = _deliver(monkeypatch, retries=0, body=lock)
    assert result == {"status": "failed"}
    assert order == ["read ended", "lock released", "files discarded"]


# 3. An account is not deleted from under its own import.


@pytest.mark.parametrize("state", ["waiting", "working"])
async def test_an_account_with_an_import_under_way_cannot_be_deleted(
    api, world, db, state
):
    from app.services import account_deletion_service

    kit = world.users["priya"]  # a player: owns nothing
    await _make_job(db, kit.id, state)
    with pytest.raises(account_deletion_service.ImportUnderWayError) as refused:
        await account_deletion_service.delete_user_account(db, kit, actor_id=kit.id)
    assert str(refused.value) == (
        "This account has a campaign import in progress. Wait for it to "
        "finish before deleting the account."
    )
    assert await db.get(User, kit.id) is not None

    response = await api("priya", "DELETE", "/api/me")
    assert response.status_code == 409
    assert response.json() == {"detail": str(refused.value)}


async def test_an_account_whose_imports_have_ended_can_be_deleted(api, world, db):
    kit = world.users["priya"]  # a player: owns nothing
    await _make_job(db, kit.id, "failed", finished_at=_ago(minutes=1))
    await _make_job(db, kit.id, "receiving")
    response = await api("priya", "DELETE", "/api/me")
    assert response.status_code == 204, response.text
    assert await _jobs(db) == []  # its jobs go with it


async def test_files_are_removed_for_a_job_whose_row_is_gone(
    db, world, media_root, same_task_session
):
    """The account that started the import was deleted as it began: the row
    went with it, and the id the campaign was to have was only ever on the
    row and in the delivery's own hand."""
    planned = uuid.uuid4()
    stored = media_root / "private" / "campaigns" / str(planned) / "files" / "a.txt"
    stored.parent.mkdir(parents=True)
    stored.write_bytes(b"a handout\n")
    gone = uuid.uuid4()
    _upload(gone)

    ended = await import_tasks._end_unfinished(str(gone), import_jobs.OURS, planned)
    assert ended["status"] == "gone"
    assert _stored(media_root) == []
    assert _pending(media_root) == []


async def test_files_under_an_id_a_campaign_has_are_never_removed(
    db, world, media_root, same_task_session
):
    theirs = (
        media_root
        / "private"
        / "campaigns"
        / str(world.campaign.id)
        / "files"
        / "m.txt"
    )
    theirs.parent.mkdir(parents=True)
    theirs.write_bytes(b"a live campaign's handout\n")

    assert await import_jobs.discard_unowned_media(db, world.campaign.id) is False
    await import_tasks._end_unfinished(
        str(uuid.uuid4()), import_jobs.OURS, world.campaign.id
    )
    assert theirs.read_bytes() == b"a live campaign's handout\n"
    assert await import_jobs.discard_unowned_media(db, None) is False


# 4. A failure in the import sweep does not cost the rest of the watchdog.


async def test_the_watchdog_goes_on_when_the_import_sweep_fails(
    db, world, media_root, same_task_session, monkeypatch, caplog
):
    from app.models.generation_result import GenerationResult

    async def broken(db_):
        raise ConnectionError("the database dropped the connection")

    monkeypatch.setattr(import_jobs, "sweep", broken)
    stuck = GenerationResult(
        campaign_id=world.campaign.id,
        tool_id="npc",
        params={},
        status="pending",
        created_at=_ago(hours=30),
    )
    db.add(stuck)
    await db.flush()

    with caplog.at_level("ERROR"):
        counts = await cleanup_tasks._unstick_lost_tasks_async()
    assert counts["import"] == 0
    assert counts["workbench"] == 1  # the rest was still looked at
    assert "the import sweep failed" in caplog.text
    await db.refresh(stuck)
    assert stuck.status == "failed"


# 5. The sweep removes a lost job's files after its commit, and only unowned ones.


async def test_the_sweep_removes_a_lost_jobs_files_only_after_it_has_committed(
    db, world, media_root, requeued, monkeypatch
):
    order = []
    real_commit = db.commit
    real_discard = files_service.discard_campaign_media

    async def commit():
        await real_commit()
        order.append("commit")

    def discard(campaign_id):
        order.append("discard")
        return real_discard(campaign_id)

    monkeypatch.setattr(db, "commit", commit)
    monkeypatch.setattr(files_service, "discard_campaign_media", discard)
    planned = uuid.uuid4()
    await _make_job(
        db,
        world.id("dana"),
        "working",
        started_at=_ago(seconds=import_jobs.WORKING_DEAD_SECONDS + 60),
        planned_campaign_id=planned,
    )
    stored = media_root / "private" / "campaigns" / str(planned) / "files" / "a.txt"
    stored.parent.mkdir(parents=True)
    stored.write_bytes(b"x")

    assert (await import_jobs.sweep(db))["failed"] == 1
    assert order.index("commit") < order.index("discard")
    assert _stored(media_root) == []


async def test_the_sweep_keeps_files_under_an_id_a_campaign_has(
    db, world, media_root, requeued
):
    """It cannot happen (a job that reads "working" has no campaign), and
    the look is made all the same, as the task makes it."""
    await _make_job(
        db,
        world.id("dana"),
        "working",
        started_at=_ago(seconds=import_jobs.WORKING_DEAD_SECONDS + 60),
        planned_campaign_id=world.campaign.id,
    )
    theirs = (
        media_root
        / "private"
        / "campaigns"
        / str(world.campaign.id)
        / "files"
        / "m.txt"
    )
    theirs.parent.mkdir(parents=True)
    theirs.write_bytes(b"kept")
    assert (await import_jobs.sweep(db))["failed"] == 1
    assert theirs.read_bytes() == b"kept"


# 7. Smaller things.


async def test_the_soft_time_limit_keeps_its_words_through_a_broad_except(
    api, world, db, media_root, left_waiting, read, monkeypatch
):
    """Celery raises ``SoftTimeLimitExceeded`` wherever the main thread is,
    and it is an ``Exception``. Inside ``sheet_archive``'s read-back, which
    turns whatever it trips on into "The sheet of page X could not be
    read", the job ended with those words. The clock says what ended it."""

    async def as_sheet_archive_does(*args, **kwargs):
        try:
            raise SoftTimeLimitExceeded()
        except Exception as exc:  # noqa: BLE001
            raise import_service.ImportError(
                "The sheet of page 'Mira' could not be read."
            ) from exc

    monkeypatch.setattr(import_service, "import_campaign", as_sheet_archive_does)
    # As if 45 minutes had gone by when it was raised.
    monkeypatch.setattr(import_jobs, "WORKING_MAX_SECONDS", 5)
    job_id = (await _post(api, _zip(_data()))).json()["id"]
    await read(job_id)
    [job] = await _jobs(db)
    assert (job.status, job.status_code, job.detail) == (
        "failed",
        *import_jobs.TOOK_TOO_LONG,
    )


async def test_a_refusal_well_inside_the_time_limit_is_still_the_refusal(
    api, world, db, media_root, left_waiting, read
):
    assert import_jobs.WORKING_MAX_SECONDS > 60 * import_tasks.SOFT_LIMIT_SLACK_SECONDS
    job_id = (await _post(api, _zip(b'["a list"]'))).json()["id"]
    await read(job_id)
    [job] = await _jobs(db)
    assert job.status_code == 422 and "must hold one object" in job.detail


async def test_a_delivery_that_finds_its_job_done_asks_for_the_maps(
    api, world, db, media_root, left_waiting, read, walks
):
    """The soft limit fired as the commit returned, somewhere the import
    could not catch it: the job is done, the campaign is there, and nobody
    had asked for its maps. Whoever finds the job done does."""
    from tests.export.test_export_files_maps import _file, _png

    data = _file()
    data["atlas"]["maps"][0]["image_asset_path"] = "media/maps/m.png"
    job_id = (await _post(api, _zip(data, **{"media/maps/m.png": _png()}))).json()["id"]
    await read(job_id)
    [job] = await _jobs(db)
    assert walks == [str(job.campaign_id)]
    walks.clear()

    ended = await import_tasks._end_unfinished(job_id, import_jobs.TOOK_TOO_LONG)
    assert ended["status"] == "done"
    assert walks == [str(job.campaign_id)]  # asked again; a second finds nothing
    [same] = await _jobs(db)
    assert same.status == "done"


async def test_a_done_job_with_no_maps_waiting_asks_for_none(
    api, world, db, media_root, left_waiting, read, walks
):
    job_id = (await _post(api, _zip(_data()))).json()["id"]
    await read(job_id)
    await import_tasks._end_unfinished(job_id, import_jobs.OURS)
    assert walks == []


async def test_a_waiting_commit_that_landed_unanswered_keeps_the_file_and_goes_on(
    api, world, db, media_root, left_waiting, same_task_session, monkeypatch
):
    """ "Waiting" was committed and the wait for it raised. The job is
    waiting and holds the person's place: removing its file would leave it
    for the sweep to fail, for an upload that was never missing."""
    real = db.commit

    async def lost_reply():
        await real()
        jobs = await _jobs(db)
        if jobs and jobs[0].status == "waiting" and not left_waiting:
            raise ConnectionError("the connection dropped as the commit returned")

    monkeypatch.setattr(db, "commit", lost_reply)
    response = await _post(api, _zip(_data()))
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    assert left_waiting == [uuid.UUID(job_id)]
    assert _pending(media_root) == [f"{job_id}.zip"]


async def test_a_waiting_commit_that_did_not_land_removes_the_file(
    api, world, db, media_root, left_waiting, monkeypatch
):
    real = db.commit
    seen = []

    async def failed_commit():
        await real()
        jobs = await _jobs(db)
        if jobs and jobs[0].status == "waiting" and not seen:
            seen.append(1)
            raise ConnectionError("the commit did not go through")

    async def not_waiting(job_id):
        return False  # a fresh look finds it is not

    monkeypatch.setattr(db, "commit", failed_commit)
    monkeypatch.setattr(import_jobs, "is_waiting", not_waiting)
    with pytest.raises(ConnectionError):
        await _post(api, _zip(_data()))
    assert left_waiting == []
    assert _pending(media_root) == []


# 8. What the hard time limit does to the task (seen on a real worker).


def test_a_task_the_hard_limit_killed_is_handed_back_not_acknowledged():
    """Celery acknowledges a task on a timeout unless told not to, and then
    nothing delivers it again: the job said "working" until the sweep. With
    this off it requeues a task the hard limit killed, as it does one whose
    process died."""
    task = import_tasks.read_import
    assert task.acks_on_failure_or_timeout is False
    assert task.acks_late is True and task.reject_on_worker_lost is True
    assert task.time_limit == import_jobs.WORKING_MAX_SECONDS + 120


async def test_a_job_found_working_long_after_it_began_says_it_took_too_long(
    api, world, db, media_root, left_waiting, read
):
    """The delivery after a hard-limit kill: the job began more than the
    limit ago, so it was time that ended it, not a death."""
    job_id = uuid.UUID((await _post(api, _with_a_file())).json()["id"])
    planned = uuid.uuid4()
    await db.execute(
        update(ImportJob)
        .where(ImportJob.id == job_id)
        .values(
            status="working",
            started_at=_ago(seconds=import_jobs.WORKING_MAX_SECONDS + 125),
            planned_campaign_id=planned,
        )
    )
    stored = media_root / "private" / "campaigns" / str(planned) / "files" / "a.txt"
    stored.parent.mkdir(parents=True)
    stored.write_bytes(b"stored before the limit\n")

    assert (await read(job_id))["status"] == "failed"
    [job] = await _jobs(db)
    assert (job.status, job.status_code, job.detail) == (
        "failed",
        *import_jobs.TOOK_TOO_LONG,
    )
    assert _stored(media_root) == []
    assert _pending(media_root) == []
    assert (await read(job_id))["status"] == "nothing"  # and once only


# ── A clone is a job of its own kind (#125) ──────────────────────────────────


async def test_the_sweep_queues_a_slow_clone_with_the_clone_task_and_its_choices(
    db, world, media_root, requeued, monkeypatch
):
    """``read_import`` would find no upload for a clone and end it with
    "uploaded file no longer on server": the sweep asks for the clone's own
    task, with the choices the job kept."""
    clones: list[tuple] = []
    monkeypatch.setattr(
        import_tasks.clone_campaign, "delay", lambda *a: clones.append(a)
    )
    choices = {"source_id": str(uuid.uuid4()), "name": "Next season", "pages": []}
    clone = await _make_job(
        db,
        world.id("dana"),
        "waiting",
        heartbeat_at=_ago(minutes=40),
        kind="clone",
        clone_args=choices,
    )
    posted = await _make_job(
        db, world.id("joss"), "waiting", heartbeat_at=_ago(minutes=40)
    )
    _upload(posted.id)

    counts = await import_jobs.sweep(db)

    assert counts["requeued"] == 2
    assert clones == [(str(clone.id), choices)]
    assert requeued == [str(posted.id)]


async def test_a_job_says_whether_it_is_an_import_or_a_clone(db, world):
    posted = await _make_job(db, world.id("dana"), "waiting", kind="import")
    cloned = await _make_job(
        db, world.id("joss"), "waiting", kind="clone", clone_args={}
    )
    assert import_jobs.view(posted)["kind"] == "import"
    assert import_jobs.view(cloned)["kind"] == "clone"


async def test_my_latest_import_says_it_is_an_import(
    api, world, db, media_root, left_waiting
):
    await _post(api, _zip(_data()))
    latest = (await api("dana", "GET", f"{URL}/jobs/latest")).json()
    assert latest["kind"] == "import"
