"""A campaign import as a job the worker reads (#1054, D281).

The backend takes the upload and the worker reads it, because reading is
what costs memory and the worker is the one with room. Three things join the
two, and they live here:

* **The job** (``app.models.import_job``): a row made before a byte of the
  body is read, which is also the import's place in the limits.
* **The pending upload**: the file itself, in ``media_root/private/.imports``
  on the volume the backend and the worker share, named by the job's id and
  nothing else. nginx answers 404 for everything under ``/media/private/``
  and no route serves this directory.
* **The sweep** (:func:`sweep`, run hourly by
  ``cleanup_tasks.unstick_lost_tasks``) that ends a job nothing will finish
  and removes an upload nothing will read.

**The limits are counted from the table** (:func:`open_job`): two imports on
a server, one for a person, counting a file that is arriving, one waiting for
the worker and one being read. Before #1054 they were counted in each backend
process, of an upload in flight only. An upload that has sent nothing for
:data:`RECEIVING_DEAD_SECONDS` holds no place: its request is gone (the
stall bound ends a live one after 120 seconds of nothing).

**A pending upload is removed on every outcome.** The request removes it
when it refuses the file or cannot queue the job; the task removes it when
the import is done, refused or failed; and the sweep removes whatever is
left: the upload of a job it has just ended, of a job already ended, and a
file whose job is gone (:func:`sweep_pending_files`).
"""

from __future__ import annotations

import errno
import logging
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import IO

from fastapi import HTTPException
from sqlalchemy import and_, delete, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons import policy
from app.config import settings
from app.models.import_job import (
    CLONE_KIND,
    IMPORT_DONE,
    IMPORT_FAILED,
    IMPORT_LIVE,
    IMPORT_RECEIVING,
    IMPORT_WAITING,
    IMPORT_WORKING,
    ImportJob,
)
from app.services import archive_zip

logger = logging.getLogger(__name__)

#: An upload says it is alive this often while it arrives (``beat``).
HEARTBEAT_SECONDS = 30.0

#: An upload that has not said so for this long is dead and holds no place in
#: the limits. A live one is never quiet for longer than the stall bound and
#: a heartbeat (150 seconds); this is twice that.
RECEIVING_DEAD_SECONDS = 300

#: A job still waiting after this long is queued again by the sweep: its
#: message may have been lost (a worker killed outright keeps what it held
#: until the broker's visibility timeout, days). A second delivery of a job
#: that has been taken up, or has ended, does nothing.
WAITING_REQUEUE_SECONDS = 15 * 60

#: A job still waiting after this long is ended: nothing is going to read
#: it. The hourly sweep's own threshold (``STUCK_TASK_THRESHOLD_HOURS``): the
#: worker's two slots can both be taken by recordings for hours, and a file
#: waiting behind them is not lost.
WAITING_MAX_SECONDS = 8 * 3600

#: The longest an import is read for. The task is stopped at this
#: (``soft_time_limit``) and says so on the job. A gigabyte of files and five
#: thousand attachments is minutes.
WORKING_MAX_SECONDS = 45 * 60

#: A job that has been "working" for this long is not being worked on: the
#: task would have been stopped a quarter of an hour ago. The sweep ends it.
WORKING_DEAD_SECONDS = 60 * 60

#: A file in the pending directory that no job row answers for is removed
#: once it is this old. The row is made before the file, so there is no
#: moment when a live upload has none; the age is for a database restored to
#: a time before the upload, where removing at once would be acting on a
#: table that cannot be believed.
ORPHAN_FILE_SECONDS = 60 * 60

#: An ended job's row is kept this long (the page can still show how it
#: ended), then removed by the sweep.
KEEP_ENDED_DAYS = 7

#: How long an import that has ended is still "my latest import": the answer
#: to someone who left the page and came back. After that the page starts
#: clean.
LATEST_ENDED_SECONDS = 24 * 3600

#: How long a clone whose campaign is made may go on copying its packs and
#: making its invitations before its job reads as done without word of them.
CLONE_FINISHING_SECONDS = 10 * 60

#: The key of the advisory lock that makes "count, then take a place" one
#: step across the backend's processes. Any constant no one else uses.
_SLOT_LOCK_KEY = 1054_0001

# ── What a job that did not finish says ──────────────────────────────────────
# Each with the HTTP status the import would have answered had it still been
# one request.

NOT_QUEUED = (
    503,
    "This server could not start reading the file. Nothing was imported. "
    "Try again in a few minutes.",
)
NEVER_READ = (
    503,
    "This server did not get to the file in time. Nothing was imported. " "Try again.",
)
BUSY_TOO_LONG = (
    503,
    "This server was busy for too long to read the file. Nothing was "
    "imported. Try again.",
)
DIED = (
    500,
    "The server stopped while it was reading this file. Nothing was "
    "imported. Try again; if it stops again, the file holds more than this "
    "server can read.",
)
TOOK_TOO_LONG = (
    500,
    "Reading this file took longer than this server allows an import. "
    "Nothing was imported.",
)
UPLOAD_GONE = (
    500,
    "The uploaded file was no longer on this server when it came to be "
    "read. Nothing was imported. Try again.",
)
OUT_OF_ROOM = (
    507,
    "This server ran out of room while storing the campaign's files. "
    "Nothing was imported.",
)
TOO_MUCH = (
    422,
    "This file holds more than this server can read in one import. Nothing "
    "was imported.",
)
OURS = (
    500,
    "Something went wrong on this server while it was reading the file. "
    "Nothing was imported. Try again.",
)


# ── The pending upload ───────────────────────────────────────────────────────


def pending_dir() -> Path:
    """Where uploads wait for the worker: under ``private/``, which nginx
    never serves, and beside the campaigns' own directories rather than in
    one."""
    return Path(settings.media_root) / "private" / ".imports"


def receiving_path(job_id: uuid.UUID) -> Path:
    """The upload while it arrives."""
    return pending_dir() / f"{job_id}.part"


def pending_path(job_id: uuid.UUID) -> Path:
    """The upload once it is whole and has passed the container checks."""
    return pending_dir() / f"{job_id}.zip"


def _checked_dir() -> Path:
    """The pending directory, if it is a real directory inside the media
    root. ``ValueError`` if it is a link or resolves elsewhere: nothing is
    written to or removed from such a place."""
    directory = pending_dir()
    if directory.is_symlink():
        raise ValueError(f"{directory} is a link")
    root = Path(settings.media_root).resolve()
    if root not in directory.resolve().parents:
        raise ValueError(f"{directory} is outside the media root")
    return directory


def open_receiving(job_id: uuid.UUID) -> IO[bytes]:
    """Create the file a job's upload arrives into, and open it.

    Made new and never through a link (``O_EXCL``, ``O_NOFOLLOW``), readable
    by the server's own user only. A full disk is the upload's 507.
    """
    try:
        pending_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
        _checked_dir()
        handle = os.open(
            receiving_path(job_id),
            os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
        )
    except OSError as exc:
        if exc.errno in (errno.ENOSPC, errno.EDQUOT):
            raise HTTPException(
                status_code=507,
                detail=(
                    "This server ran out of room while receiving the file. "
                    "Nothing was imported."
                ),
            ) from None
        raise
    return os.fdopen(handle, "w+b")


def keep_upload(job_id: uuid.UUID) -> None:
    """The upload is whole: give it the name the worker reads."""
    receiving_path(job_id).replace(pending_path(job_id))


def remove_pending_file(path: Path) -> bool:
    """Remove one file from the pending directory. ``True`` if it was there.

    The guards of ``files_service.remove_campaign_dir``: only a real file
    directly inside the pending directory, which must itself be a real
    directory inside the media root. A link is refused, never followed
    (``ValueError``); a failed removal is ``OSError``.
    """
    directory = _checked_dir()
    if path.parent != directory:
        raise ValueError(f"{path} is not in the pending directory")
    if path.is_symlink():
        raise ValueError(f"{path} is a link")
    if not path.exists():
        return False
    if not path.is_file():
        raise ValueError(f"{path} is not a file")
    path.unlink()
    return True


def remove_upload(job_id: uuid.UUID) -> None:
    """Remove a job's upload, arriving or whole. Never raises: a file that
    cannot be removed is logged and left for the sweep."""
    for path in (receiving_path(job_id), pending_path(job_id)):
        try:
            remove_pending_file(path)
        except (OSError, ValueError) as exc:
            logger.warning("import %s: could not remove %s: %s", job_id, path, exc)


# ── A place in the limits ────────────────────────────────────────────────────


def _holds_a_place():
    """The jobs that count against the limits: waiting, being read, or
    arriving and heard from lately."""
    alive_since = func.now() - timedelta(seconds=RECEIVING_DEAD_SECONDS)
    return or_(
        ImportJob.status.in_((IMPORT_WAITING, IMPORT_WORKING)),
        and_(
            ImportJob.status == IMPORT_RECEIVING,
            ImportJob.heartbeat_at > alive_since,
        ),
    )


async def open_job(db: AsyncSession, user_id: uuid.UUID) -> ImportJob:
    """Take a place for one import, before a byte of its body is read, and
    commit the row that holds it.

    A person who already has an import under way is refused with a 429, and
    a server with :data:`archive_zip.MAX_CONCURRENT_IMPORTS` under way with a
    503 and ``Retry-After``. Counting and taking are one step: a
    transaction-scoped advisory lock holds every other backend process out
    for the moment between them.

    The add-on is asked first, so a person who may not have another campaign
    hears it before they send a file. It is asked again as the campaign is made.
    """
    await policy.require(
        policy.Question("campaign.activate", owner_id=user_id, actor_id=user_id)
    )
    await db.execute(
        text("SELECT pg_advisory_xact_lock(:key)"), {"key": _SLOT_LOCK_KEY}
    )
    rows = (
        await db.execute(select(ImportJob.user_id).where(_holds_a_place()))
    ).scalars()
    holders = list(rows)
    refusal = None
    # The person's own second import is the more specific refusal, so it is
    # looked for first: it is a 429, not "the server is busy".
    if user_id in holders:
        refusal = archive_zip.already_importing()
    elif len(holders) >= archive_zip.MAX_CONCURRENT_IMPORTS:
        refusal = archive_zip.too_many_in_flight()
    if refusal is not None:
        await db.commit()  # nothing was written; this lets the lock go
        raise refusal
    job = ImportJob(id=uuid.uuid4(), user_id=user_id, status=IMPORT_RECEIVING)
    db.add(job)
    await db.commit()
    return job


class Heartbeat:
    """Says, now and then, that a job's upload is still arriving."""

    def __init__(self, db: AsyncSession, job_id: uuid.UUID) -> None:
        self._db = db
        self._job_id = job_id
        self._last = time.monotonic()

    async def __call__(self) -> None:
        if time.monotonic() - self._last < HEARTBEAT_SECONDS:
            return
        self._last = time.monotonic()
        try:
            await self._db.execute(
                update(ImportJob)
                .where(
                    ImportJob.id == self._job_id, ImportJob.status == IMPORT_RECEIVING
                )
                .values(heartbeat_at=func.now())
            )
            await self._db.commit()
        except Exception:  # noqa: BLE001 — a missed beat is not a failed upload
            # The next one says it again. Five minutes of none and the job
            # is taken for dead, which the end of the upload then finds.
            logger.warning("import %s: could not say it is arriving", self._job_id)
            try:
                await self._db.rollback()
            except Exception:  # noqa: BLE001
                pass


async def drop_job(db: AsyncSession, job_id: uuid.UUID) -> None:
    """Forget a job whose upload was refused in its own request: the request
    has given the answer, and there is nothing to follow. Caller commits."""
    await db.execute(
        delete(ImportJob).where(
            ImportJob.id == job_id, ImportJob.status == IMPORT_RECEIVING
        )
    )


async def set_waiting(
    db: AsyncSession,
    job_id: uuid.UUID,
    limit_bytes: int,
    *,
    clone: dict | None = None,
) -> bool:
    """The upload is whole: the job waits for the worker. ``False`` if the
    job is no longer arriving (the sweep took it for dead). Caller commits.

    *clone* is a clone's choices (``CloneJob.as_args()``): the job is then a
    clone, and keeps them so the sweep can queue it again."""
    values: dict = {
        "status": IMPORT_WAITING,
        "limit_bytes": limit_bytes,
        "heartbeat_at": func.now(),
    }
    if clone is not None:
        values.update(kind=CLONE_KIND, clone_args=clone)
    result = await db.execute(
        update(ImportJob)
        .where(ImportJob.id == job_id, ImportJob.status == IMPORT_RECEIVING)
        .values(**values)
    )
    return result.rowcount == 1


async def fail(
    db: AsyncSession,
    job_id: uuid.UUID,
    words: tuple[int, str],
    *,
    only_from: tuple[str, ...] = IMPORT_LIVE,
) -> bool:
    """End a job as failed with *words* (a status and a sentence), if it is
    still in one of *only_from*. ``False`` if it was not: someone else ended
    it, and theirs is the word that stands. Caller commits."""
    status_code, detail = words
    result = await db.execute(
        update(ImportJob)
        .where(ImportJob.id == job_id, ImportJob.status.in_(only_from))
        .values(
            status=IMPORT_FAILED,
            status_code=status_code,
            detail=detail,
            finished_at=func.now(),
        )
    )
    return result.rowcount == 1


async def discard_unowned_media(
    db: AsyncSession, campaign_id: uuid.UUID | None
) -> bool:
    """Remove what an import stored under the id its campaign was to have,
    **if no campaign has that id**. ``True`` if it was removed.

    The one place an import's files are removed after it has ended, for the
    task and the sweep alike. A job that did not reach "done" has no
    campaign (they are one commit), so the look should always find none; it
    is made all the same, because the other mistake is a live campaign's
    handouts and maps.

    The removal runs on the archive thread, behind whatever that thread is
    still doing: a read the import stopped waiting for may yet write a file,
    and one written after the removal would be left with no owner.
    """
    from app.models.campaign import Campaign
    from app.services import files_service

    if campaign_id is None:
        return False
    if await db.scalar(select(Campaign.id).where(Campaign.id == campaign_id)):
        logger.warning("import: campaign %s exists; its files are kept", campaign_id)
        return False
    await archive_zip.off_loop(files_service.discard_campaign_media, campaign_id)
    return True


async def is_waiting(job_id: uuid.UUID) -> bool:
    """Whether the job is known to be waiting for the worker: asked in a
    session of its own, after a commit that did not return. True only for a
    look that worked and found it so."""
    from app.database import task_session

    try:
        # The only session helper allowed outside database.py (#814).
        async with task_session() as fresh:
            job = await get_job(fresh, job_id)
    except Exception:  # noqa: BLE001 — not known, so not assumed
        logger.warning("import %s: could not tell whether it is waiting", job_id)
        return False
    return job is not None and job.status == IMPORT_WAITING


async def live_job_of(db: AsyncSession, user_id: uuid.UUID) -> ImportJob | None:
    """An import of this person's that the worker has yet to finish
    (waiting or being read), or ``None``."""
    return (
        await db.execute(
            select(ImportJob)
            .where(
                ImportJob.user_id == user_id,
                ImportJob.status.in_((IMPORT_WAITING, IMPORT_WORKING)),
            )
            .limit(1)
        )
    ).scalar_one_or_none()


async def queue(job_id: uuid.UUID) -> None:
    """Ask the worker to read a job's upload. Raises what the publish
    raises; the caller says so on the job."""
    from app.enqueue import enqueue
    from app.tasks.import_jobs import read_import

    await enqueue(read_import, str(job_id))


async def queue_clone(job_id: uuid.UUID, clone: dict) -> None:
    """Ask the worker to build a setup file and read it (#125). The job is
    ``waiting`` and has no upload yet: the task makes it. Raises what the
    publish raises; the caller says so on the job."""
    from app.enqueue import enqueue
    from app.tasks.import_jobs import clone_campaign

    await enqueue(clone_campaign, str(job_id), clone)


# ── Reading a job ────────────────────────────────────────────────────────────


async def get_job(db: AsyncSession, job_id: uuid.UUID) -> ImportJob | None:
    """The job as the database has it now. Not ``db.get``: the states are
    moved by plain UPDATEs, and a session that has seen the row before
    would answer from what it remembers."""
    return (
        await db.execute(
            select(ImportJob)
            .where(ImportJob.id == job_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def set_clone_outcome(
    db: AsyncSession,
    job_id: uuid.UUID,
    *,
    packs_left_out: list[str],
    invitations_failed: bool,
) -> None:
    """Put on a clone's result what did not come with it (#1655). Until this is
    there, the job answers "working" (:func:`view`). The caller commits."""
    job = await get_job(db, job_id)
    if job is None or job.status != IMPORT_DONE:
        return
    job.result = {
        **(job.result or {}),
        "clone": {
            "packs_left_out": packs_left_out,
            "invitations_failed": invitations_failed,
        },
    }


def _still_finishing(job: ImportJob) -> bool:
    """Whether a clone's campaign is made and its packs and invitations are
    still being seen to. Bounded, since a worker that died there never says
    so: after :data:`CLONE_FINISHING_SECONDS` the job reads as done."""
    if job.kind != CLONE_KIND or job.status != IMPORT_DONE:
        return False
    if "clone" in (job.result or {}) or job.finished_at is None:
        return False
    age = datetime.now(timezone.utc) - job.finished_at
    return age < timedelta(seconds=CLONE_FINISHING_SECONDS)


def view(job: ImportJob) -> dict:
    """A job as the route answers it (``ImportJobResponse``). A clone is
    "done" once its packs and its invitations have been seen to, and not when
    its campaign was made (#1655)."""
    status = IMPORT_WORKING if _still_finishing(job) else job.status
    return {
        "id": job.id,
        "kind": job.kind,
        "status": status,
        "created_at": job.created_at,
        "result": job.result if status == IMPORT_DONE else None,
        "status_code": job.status_code if job.status == IMPORT_FAILED else None,
        "detail": job.detail if job.status == IMPORT_FAILED else None,
    }


async def readable_job(
    db: AsyncSession, job_id: uuid.UUID, user_id: uuid.UUID, is_admin: bool
) -> ImportJob | None:
    """The job, for the person who started it or an administrator; ``None``
    for anyone else, and for one whose upload has not yet arrived (it has no
    answer to give, and its request is still open)."""
    job = await get_job(db, job_id)
    if job is None or job.status == IMPORT_RECEIVING:
        return None
    if job.user_id != user_id and not is_admin:
        return None
    return job


async def latest_job(db: AsyncSession, user_id: uuid.UUID) -> ImportJob | None:
    """The person's own newest import: one waiting or being read, or one
    that ended within :data:`LATEST_ENDED_SECONDS`. Their own only, whoever
    asks."""
    ended_since = func.now() - timedelta(seconds=LATEST_ENDED_SECONDS)
    return (
        await db.execute(
            select(ImportJob)
            .where(
                ImportJob.user_id == user_id,
                or_(
                    ImportJob.status.in_((IMPORT_WAITING, IMPORT_WORKING)),
                    and_(
                        ImportJob.status.in_((IMPORT_DONE, IMPORT_FAILED)),
                        ImportJob.finished_at > ended_since,
                    ),
                ),
            )
            .order_by(ImportJob.created_at.desc(), ImportJob.id)
            .limit(1)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


# ── The sweep ────────────────────────────────────────────────────────────────


async def sweep(db: AsyncSession, *, now: datetime | None = None) -> dict[str, int]:
    """End the jobs nothing will finish, queue again the ones whose message
    may be lost, and remove the uploads nothing will read. Commits.

    * An upload not heard from for :data:`RECEIVING_DEAD_SECONDS`: its
      request is gone. The row is removed (no one was given its id).
    * A job waiting for :data:`WAITING_MAX_SECONDS`: failed, in words.
    * A job waiting for :data:`WAITING_REQUEUE_SECONDS`: queued again.
    * A job being read for :data:`WORKING_DEAD_SECONDS`: failed, in words,
      and the files it had stored removed, once that is committed and only
      if no campaign has the id (:func:`discard_unowned_media`). It did not
      commit: the campaign and "done" are written in one transaction, so a
      job that reads "working" has no campaign.
    * Rows ended more than :data:`KEEP_ENDED_DAYS` ago: removed.
    * Then the files (:func:`sweep_pending_files`).

    Returns ``failed``, ``requeued``, ``files`` and ``rows``.
    """
    from app.enqueue import enqueue
    from app.tasks.import_jobs import read_import

    now = now or datetime.now(timezone.utc)
    counts = {"failed": 0, "requeued": 0, "files": 0, "rows": 0}

    def before(seconds: float) -> datetime:
        return now - timedelta(seconds=seconds)

    dead_uploads = (
        await db.execute(
            delete(ImportJob)
            .where(
                ImportJob.status == IMPORT_RECEIVING,
                ImportJob.heartbeat_at < before(RECEIVING_DEAD_SECONDS),
            )
            .returning(ImportJob.id)
        )
    ).scalars()
    dead = list(dead_uploads)
    for job_id in dead:
        counts["rows"] += 1
        logger.warning("import %s: its upload stopped arriving; removed", job_id)

    jobs = (
        (
            await db.execute(
                select(ImportJob)
                .where(ImportJob.status.in_((IMPORT_WAITING, IMPORT_WORKING)))
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    requeue: list[tuple[uuid.UUID, str, dict | None]] = []
    lost: list[uuid.UUID] = []
    for job in jobs:
        if job.status == IMPORT_WAITING:
            # ``heartbeat_at`` is when the upload was whole: when the wait began.
            if job.heartbeat_at < before(WAITING_MAX_SECONDS):
                if await fail(db, job.id, NEVER_READ, only_from=(IMPORT_WAITING,)):
                    counts["failed"] += 1
                    logger.warning("import %s: never read; failed", job.id)
            elif job.heartbeat_at < before(WAITING_REQUEUE_SECONDS):
                requeue.append((job.id, job.kind, job.clone_args))
        elif job.started_at is None or job.started_at < before(WORKING_DEAD_SECONDS):
            if await fail(db, job.id, DIED, only_from=(IMPORT_WORKING,)):
                counts["failed"] += 1
                if job.planned_campaign_id is not None:
                    lost.append(job.planned_campaign_id)
                logger.warning("import %s: its worker was lost; failed", job.id)

    pruned = await db.execute(
        delete(ImportJob).where(
            ImportJob.status.in_((IMPORT_DONE, IMPORT_FAILED)),
            ImportJob.finished_at < now - timedelta(days=KEEP_ENDED_DAYS),
        )
    )
    counts["rows"] += pruned.rowcount or 0
    await db.commit()
    for job_id in dead:
        remove_upload(job_id)
    # After the commit: the jobs are failed for good before a file of theirs
    # goes.
    for campaign_id in lost:
        await discard_unowned_media(db, campaign_id)

    for job_id, kind, clone_args in requeue:
        try:
            if kind == CLONE_KIND and clone_args is not None:
                await queue_clone(job_id, clone_args)
            else:
                await enqueue(read_import, str(job_id))
            counts["requeued"] += 1
            logger.warning("import %s: still waiting; queued again", job_id)
        except Exception:  # noqa: BLE001 — the next sweep asks again
            logger.warning("import %s: could not be queued again", job_id)

    counts["files"] = await sweep_pending_files(db, now=now)
    return counts


async def sweep_pending_files(db: AsyncSession, *, now: datetime | None = None) -> int:
    """Remove the uploads in the pending directory that nothing will read,
    and return how many.

    Found from the disk: every file there is named by a job's id, so each is
    looked up. It goes if its job has ended (done or failed: the task
    removes it itself, and this is for the one it could not), or if **no row
    answers for it** and it is older than :data:`ORPHAN_FILE_SECONDS`: the
    job was removed (a dead upload, a deleted account, a row past its keep)
    or never committed. A file whose job is arriving, waiting or being read
    is left alone, whatever its age: the job's own bounds end it first, and
    then this finds it ended.

    Anything in the directory that is not a file named by an id (and
    anything that is a link) is not this function's and is left where it is.
    """
    now = now or datetime.now(timezone.utc)
    try:
        directory = _checked_dir()
        entries = list(directory.iterdir())
    except (OSError, ValueError):
        return 0  # no such directory yet, or not one to touch
    found: dict[uuid.UUID, list[Path]] = {}
    for entry in entries:
        if entry.suffix not in (".zip", ".part") or entry.is_symlink():
            continue
        try:
            found.setdefault(uuid.UUID(entry.stem), []).append(entry)
        except ValueError:
            continue
    if not found:
        return 0
    states = dict(
        (
            await db.execute(
                select(ImportJob.id, ImportJob.status).where(
                    ImportJob.id.in_(list(found))
                )
            )
        ).all()
    )
    removed = 0
    orphan_before = now.timestamp() - ORPHAN_FILE_SECONDS
    for job_id, paths in found.items():
        state = states.get(job_id)
        for path in paths:
            try:
                if state in IMPORT_LIVE:
                    continue
                if state is None and path.stat().st_mtime > orphan_before:
                    continue
                if remove_pending_file(path):
                    removed += 1
                    logger.info(
                        "import %s: removed its upload %s (%s)",
                        job_id,
                        path.name,
                        "no job" if state is None else state,
                    )
            except (OSError, ValueError) as exc:
                logger.warning("import %s: could not remove %s: %s", job_id, path, exc)
    return removed
