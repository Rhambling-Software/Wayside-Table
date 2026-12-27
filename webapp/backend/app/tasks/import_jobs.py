"""Reading a campaign import in the worker (#1054, D281).

The import route takes the upload, checks that it is a zip an export could
have made, and queues ``read_import`` for it (``app.services.import_jobs``
has the job and the file). Everything from "read ``data.json``" onward is
here, because parsing is what costs memory: the backend has 512 MB and the
worker 1 GB.

**One transaction.** The new campaign, everything in it, and the job's
"done" with its answer are committed together. A worker killed at any point
before that commit leaves no campaign, and a job that reads "working"
therefore has none: that is what lets a later delivery, and the hourly
sweep, remove the files it had stored without asking whether a campaign
owns them.

**Tried once.** Tasks are redelivered when their worker dies
(``task_acks_late``), and a file that takes more memory than the worker has
would be redelivered to kill the next one. So a delivery that finds its job
already "working" knows an earlier one died on it: the job is failed, in
words, its files and its upload removed, and the file is not opened again.
A job already done or failed is left exactly as it is.

**One import at a time, and never beside a map's picture.** It takes the
lock a map's check takes (``map_tiles.one_map_at_a_time``). A map's decode
peaks at about 700 MB of the worker's 1 GB (#1078, #1088), so the two
together would not fit whatever ``data.json`` was capped at; under one lock
the worker's peak is the larger of the two, not their sum, and the caps in
``archive_zip`` are set against the whole of what is left. Like a map's
task it does not wait in its slot for the lock: it gives the slot back and
comes again (``busy_countdown``), up to :data:`BUSY_MAX_RETRIES` times, and
the job stays "waiting" meanwhile.
"""

from __future__ import annotations

import asyncio
import errno
import logging
import os
import signal
import threading
import time
import uuid

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import func, select, update

from app import database
from app.addons import policy
from app.models.import_job import (
    IMPORT_DONE,
    IMPORT_FAILED,
    IMPORT_WAITING,
    IMPORT_WORKING,
    ImportJob,
)
from app.services import import_jobs
from app.tasks.celery_app import celery_app
from app.tasks.map_tiles import MapLockBusy, busy_countdown, one_map_at_a_time

logger = logging.getLogger(__name__)

#: How many times a job gives its slot back because a map's picture (or
#: another import) has the lock, or because a delivery raised before it took
#: the job up. At ``busy_countdown``'s 30 seconds that is about an hour of
#: asking; a walk of 200 maps lets a waiter in between any two of them, so a
#: turn comes in seconds or a minute. Past it the job says the server was
#: busy.
BUSY_MAX_RETRIES = 120

#: A delivery that raised before it had taken the job up (the database is
#: away, say) comes again after this long.
ERROR_RETRY_SECONDS = 60.0


class _Overtaken(Exception):
    """The job was ended by someone else (the sweep) while it was being
    read. What was read is not kept."""


#: How much the process reading an import may grow by while it reads.
#:
#: The caps on ``data.json`` (``archive_zip``) bound what *parsing* costs.
#: They do not bound what the import then builds: every row is an object the
#: database session keeps until the commit, and a file of nothing but tiny
#: rows inside both caps makes hundreds of megabytes of them. Measured at the
#: caps as they stood before #1054 (8 MB, 400,000 values), in a process that
#: starts at 100 MB: 57,000 members took it to 423 MB, 44,000 pages to
#: 536 MB, and 80,000 sessions of two fields (2.2 MB of ``data.json``) took
#: its container to 946 MB of 1 GB. Those files were in bounds for the
#: backend too, which has half as much. No count of values tells a genuine
#: campaign from one of them, so the bound is on the thing itself: past it
#: the import is stopped, undone, and the job says the file is more than
#: this server can read. Without it the kernel kills the process, and the
#: job can say only that the server stopped.
#:
#: 400 MB, of the worker's 1 GB. A warm worker stands at about 280 MB across
#: its three processes, so an import stopped here has taken the worker to
#: about 700 MB: what a map's picture takes, which is never in the other
#: slot while an import is read (the lock). The dearest parse inside the
#: caps grows the process by about 310 MB, so a file is never stopped here
#: for its ``data.json`` alone. Growth, not size: a process that has cut a
#: map's tiles keeps some of that memory, and a small import read by it is
#: not the cause.
IMPORT_MEMORY_BYTES = 400 * 1024 * 1024

#: How often that is looked at.
MEMORY_CHECK_SECONDS = 0.1

#: How often the stop is sent again while the process is still over the mark
#: and the import has not ended.
MEMORY_RESEND_SECONDS = 1.0

#: For this long after a stop took hold, something the import raises that is
#: not a refusal is taken for the stop cutting it off (a statement, a
#: rollback of a hundred thousand rows). A refusal never is.
STOP_UNWIND_SECONDS = 60.0

#: A failure this close to the soft time limit is the limit's. Celery raises
#: ``SoftTimeLimitExceeded`` wherever the main thread is, and it is an
#: ``Exception``: the import has places that turn any ``Exception`` into a
#: refusal of their own (``sheet_archive``: "The sheet of page X could not
#: be read"), so the job would end with those words. The clock says which.
SOFT_LIMIT_SLACK_SECONDS = 10.0

#: The signal the look stops the import with. Celery's own soft time limit
#: is ``SIGUSR1``; this is its neighbour, and works the same way.
_MEMORY_SIGNAL = signal.SIGUSR2


class _TooMuch(BaseException):
    """Reading the file grew the process by more than ``IMPORT_MEMORY_BYTES``.

    Not an ``Exception``: it is raised from a signal handler, wherever in the
    import the main thread happens to be, and the import has places that
    turn any ``Exception`` into a refusal of their own (a sheet that could
    not be read back). This one has to arrive as itself.
    """


def _resident_bytes() -> int:
    """This process's resident memory, or 0 where it cannot be read."""
    try:
        with open("/proc/self/statm") as statm:
            return int(statm.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return 0


class _MemoryBound:
    """While entered, stops the import with :class:`_TooMuch` if the process
    grows by more than ``IMPORT_MEMORY_BYTES``. Entered inside the task
    (the coroutine) that is the import.

    **A thread looks, and a signal stops.** Most of an import is loops that
    build rows without once waiting, so nothing that needs the event loop,
    and nothing that waits for a row to be handed to the session, gets a
    look in before the memory is spent: with a timer on the loop and a count
    of rows added, 133,000 pages still ended the process (measured). A
    thread can always look; it cannot stop the main thread, but a signal
    can, between any two bytecodes. This is how Celery stops a task at its
    soft time limit, with the signal next to this one.

    **Where the signal lands decides what it does.** Raising is only heard
    where the import itself is running. If the handler raised while the main
    thread was in some other callback of the event loop (the transport
    handing the database's answer to its protocol, say), the loop would
    catch it, log "Exception in callback" and carry on, and the import with
    it (reviewed and reproduced, #1054). So the handler looks first:

    * in the import's own step (its loops, its flushes): it raises
      :class:`_TooMuch` there, which nothing between it and
      :func:`_within_memory` swallows;
    * anywhere else (another callback, or the loop waiting): it asks the
      loop to cancel the import's task, which the import hears where it
      next waits.

    **And it is sent again**, every ``MEMORY_RESEND_SECONDS`` while the
    process is still over the mark and the import has not ended, unless it
    was raised in the import's own step (which is certain). A cancel can be
    lost; a stop that is lost must not leave the import unbounded.

    It cannot stop the parse, which runs to its end on the archive thread;
    that is what the caps are for. And it does nothing off the main thread,
    where a signal handler cannot be set: a Celery task is always on it.

    ``stopped_at`` is when the stop last took hold of the import (raised
    into it, or asked for its cancel), by ``time.monotonic``; ``None`` if it
    never did.
    """

    def __init__(self) -> None:
        self.stopped_at: float | None = None
        self._raised = False
        self._done = threading.Event()
        self._thread: threading.Thread | None = None
        self._previous = None
        self._task: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def stopped_lately(self) -> bool:
        """Whether a stop took hold within ``STOP_UNWIND_SECONDS``: what the
        import raises now may be the stop's own doing."""
        return (
            self.stopped_at is not None
            and time.monotonic() - self.stopped_at < STOP_UNWIND_SECONDS
        )

    def _stop(self, signum, frame) -> None:
        if self._done.is_set():
            return
        try:
            current = asyncio.current_task()
        except RuntimeError:  # no loop is running: nothing here to hear it
            current = None
        self.stopped_at = time.monotonic()
        if current is self._task:
            self._raised = True
            raise _TooMuch()
        # Not the import's own step. From the loop's own turn, and so that a
        # loop that is waiting wakes for it.
        self._loop.call_soon_threadsafe(self._task.cancel)

    def _watch(self, main_thread: int, ceiling: int) -> None:
        sent_at: float | None = None
        while not self._done.wait(MEMORY_CHECK_SECONDS):
            if self._raised:
                return  # heard in the import's own step: it is on its way out
            if _resident_bytes() <= ceiling:
                continue
            now = time.monotonic()
            if sent_at is None or now - sent_at >= MEMORY_RESEND_SECONDS:
                sent_at = now
                signal.pthread_kill(main_thread, _MEMORY_SIGNAL)

    def __enter__(self) -> "_MemoryBound":
        if threading.current_thread() is not threading.main_thread():
            return self
        self._loop = asyncio.get_running_loop()
        self._task = asyncio.current_task()
        self._previous = signal.signal(_MEMORY_SIGNAL, self._stop)
        self._thread = threading.Thread(
            target=self._watch,
            args=(threading.get_ident(), _resident_bytes() + IMPORT_MEMORY_BYTES),
            name="qb-import-memory",
            daemon=True,
        )
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        if self._thread is None:
            return
        # The thread is gone before the handler is: a signal it has sent is
        # delivered while there is still a handler to take it. And the
        # handler that is put back is never "end the process", which is what
        # this signal does where nobody has asked for it.
        self._done.set()
        self._thread.join()
        previous = self._previous
        if previous in (None, signal.SIG_DFL):
            previous = signal.SIG_IGN
        signal.signal(_MEMORY_SIGNAL, previous)


async def _within_memory(work):
    """Await *work* (the import) under :class:`_MemoryBound`: if the process
    outgrows the bound, :class:`_TooMuch`, once *work* has unwound.

    Only when the stop is what ended it. A refusal is always itself: it is a
    sentence the import chose, and unwinding from a stop does not write one,
    so a file refused after a stop that did not take (memory fell back, the
    import went on) keeps its own words. Anything else *work* raises within
    ``STOP_UNWIND_SECONDS`` of a stop is the stop cutting something off
    mid-flight (a statement, a rollback), and the reason is still the stop.
    """
    from app.services.import_service import ImportError as Refusal

    with _MemoryBound() as bound:
        try:
            return await work
        except asyncio.CancelledError:
            if bound.stopped_at is not None:
                raise _TooMuch() from None
            raise
        except Refusal:
            raise
        except Exception:
            if bound.stopped_lately():
                raise _TooMuch() from None
            raise


@celery_app.task(
    name="app.tasks.import_jobs.read_import",
    bind=True,
    max_retries=None,
    soft_time_limit=import_jobs.WORKING_MAX_SECONDS,
    time_limit=import_jobs.WORKING_MAX_SECONDS + 120,
    # What the hard limit does. With the default (acknowledge on a failure or
    # a timeout) a task whose process the hard limit kills is acknowledged
    # and gone: nothing is delivered again, the job says "working" with its
    # upload and its files in place, and only the hourly sweep ends it, up
    # to an hour after that (seen on a real worker, #1054: "Hard time limit
    # (20s) exceeded", and one delivery). With this off, Celery hands a task
    # the hard limit killed back to the queue, exactly as it does one whose
    # process died (``task_reject_on_worker_lost``), and the delivery that
    # follows finds the job "working" and ends it there and then. A task
    # that merely raises is not delivered again either way.
    acks_on_failure_or_timeout=False,
)
def read_import(self, job_id: str) -> dict:
    """Read the upload of import job *job_id* and make its campaign.

    ``max_retries=None``: giving the slot back is not a failure, and what
    bounds it is :data:`BUSY_MAX_RETRIES`, counted here.
    """
    return _drive(self, job_id)


def _drive(self, job_id: str, *, build=None, finish=None) -> dict:
    """The body of :func:`read_import`, which :func:`clone_campaign` shares.

    *build*, for a clone, is a coroutine function that makes the job's upload
    (the setup export of the campaign being copied) and answers whether it did;
    *finish*, called with the campaign's id once the import has landed, does
    what a file cannot carry (``clone_service.finish``) and never raises.
    """
    from app.services import archive_zip

    retries = self.request.retries or 0
    # The id the campaign is to have, chosen here so that every way out of
    # this function knows whose files to remove, whatever became of the job.
    planned = uuid.uuid4()
    try:
        with one_map_at_a_time():
            try:
                if build is not None and not asyncio.run(build()):
                    return {"status": "failed", "job_id": job_id}
                answer = asyncio.run(_read_import_async(job_id, planned))
                if finish is not None and answer.get("status") == "done":
                    asyncio.run(finish(planned))
                return answer
            finally:
                # Before the lock goes, and before anything below discards:
                # a read the import stopped waiting for (it was cancelled,
                # or a limit fired) runs on to its end on the archive
                # thread, with up to the parse's memory and perhaps a file
                # still to write. Nothing follows until it has.
                archive_zip.wait_for_reads()
    except MapLockBusy:
        countdown = busy_countdown(retries)
    except _TooMuch:
        # The bound stopped it somewhere the import could not catch it.
        return asyncio.run(_end_unfinished(job_id, import_jobs.TOO_MUCH, planned))
    except SoftTimeLimitExceeded:
        return asyncio.run(_end_unfinished(job_id, import_jobs.TOOK_TOO_LONG, planned))
    except Exception as exc:  # noqa: BLE001 — told on the job, the log has it
        logger.exception("read_import %s: %r", job_id, exc)
        ended = asyncio.run(_end_unfinished(job_id, import_jobs.OURS, planned))
        if ended["status"] != IMPORT_WAITING:
            return ended
        # It raised before the job was taken up: nothing was read. Come again.
        countdown = ERROR_RETRY_SECONDS
    if retries >= BUSY_MAX_RETRIES:
        return asyncio.run(_end_waiting(job_id, import_jobs.BUSY_TOO_LONG))
    raise self.retry(countdown=countdown, max_retries=None)


#: The job as the database has it now, not as this session last saw it.
_job = import_jobs.get_job


def _open_upload(job_id: uuid.UUID):
    """The job's upload, opened for reading and never through a link."""
    handle = os.open(import_jobs.pending_path(job_id), os.O_RDONLY | os.O_NOFOLLOW)
    return os.fdopen(handle, "rb")


async def _read_import_async(job_id: str, planned: uuid.UUID | None = None) -> dict:
    """One delivery. Its answer's ``status``: ``done``; ``failed`` (the job
    says why); ``nothing`` (the job had already ended, or is not one to
    read); ``gone`` (no such job). *planned* is the id the campaign is to
    have (the Celery task chooses it; a fresh one otherwise)."""
    from app.models.unlinked_member import UnlinkedMember
    from app.models.user import User
    from app.schemas.campaign_import import ImportResponse
    from app.services import archive_zip
    from app.services.import_service import ImportError as ImportErr, import_campaign

    jid = uuid.UUID(job_id)
    planned = planned or uuid.uuid4()
    began = time.monotonic()

    def answer(status: str, **more) -> dict:
        return {"status": status, "job_id": job_id, **more}

    def its_own(found: tuple[int, str]) -> tuple[int, str]:
        """*found*, unless the soft time limit is what really ended it."""
        ran = time.monotonic() - began
        if ran >= import_jobs.WORKING_MAX_SECONDS - SOFT_LIMIT_SLACK_SECONDS:
            return import_jobs.TOOK_TOO_LONG
        return found

    report: dict = {}
    words: tuple[int, str] | None = None
    landed: bool | None = False
    try:
        async with database.task_session() as db:
            # Take the job up: one delivery can, and only from "waiting". The id
            # the campaign is to have goes down with it, before any file does.
            claimed = (
                await db.execute(
                    update(ImportJob)
                    .where(ImportJob.id == jid, ImportJob.status == IMPORT_WAITING)
                    .values(
                        status=IMPORT_WORKING,
                        started_at=func.now(),
                        planned_campaign_id=planned,
                    )
                    .returning(ImportJob.user_id, ImportJob.limit_bytes)
                )
            ).first()
            await db.commit()
            if claimed is None:
                job = await _job(db, jid)
                if job is None:
                    import_jobs.remove_upload(jid)
                    return answer("gone")
                if job.status == IMPORT_WORKING:
                    # An earlier delivery took it up and never said how it
                    # ended: its process died, or the hard time limit ended
                    # it (the soft one was not heard). How long ago it began
                    # says which.
                    return await _end_unfinished(job_id, _what_ended(job))
                if job.status in (IMPORT_DONE, IMPORT_FAILED):
                    import_jobs.remove_upload(jid)
                return answer("nothing", job=job.status)
            user_id, limit_bytes = claimed

            user = await db.get(User, user_id)
            try:
                upload = _open_upload(jid)
            except OSError as exc:
                logger.warning("read_import %s: no upload to read: %s", job_id, exc)
                upload = None
            if user is None or upload is None:
                if upload is not None:
                    upload.close()
                await import_jobs.fail(
                    db, jid, import_jobs.UPLOAD_GONE, only_from=(IMPORT_WORKING,)
                )
                await db.commit()
                import_jobs.remove_upload(jid)
                return answer("failed", error="no upload")

            async def make() -> None:
                # A savepoint, so that a refusal undoes the import and leaves
                # the transaction fit to write the job's failure in.
                async with db.begin_nested():
                    archive = await archive_zip.off_loop(
                        archive_zip.Archive, upload, limit_bytes
                    )
                    campaign = await import_campaign(
                        archive, user, db, report, campaign_id=planned
                    )
                    await db.flush()
                    stubs = (
                        await db.scalar(
                            select(func.count())
                            .select_from(UnlinkedMember)
                            .where(UnlinkedMember.campaign_id == campaign.id)
                        )
                    ) or 0
                    result = ImportResponse(
                        id=campaign.id,
                        name=campaign.name,
                        unlinked_member_count=stubs,
                        sheets_left_out=report.get("sheets_left_out") or [],
                        rule_links=report.get("rule_links") or {},
                        files_left_out=report.get("files_left_out") or [],
                    ).model_dump(mode="json")
                    # "Done" in the import's own transaction, and only if the
                    # job is still this delivery's: the sweep may have given
                    # it up, and then its files are already gone.
                    marked = await db.execute(
                        update(ImportJob)
                        .where(ImportJob.id == jid, ImportJob.status == IMPORT_WORKING)
                        .values(
                            status=IMPORT_DONE,
                            campaign_id=campaign.id,
                            result=result,
                            finished_at=func.now(),
                        )
                    )
                    if marked.rowcount != 1:
                        raise _Overtaken()

            try:
                try:
                    await _within_memory(make())
                except ImportErr as exc:
                    words = its_own((422, str(exc)))
                except policy.AddonRefused as exc:
                    words = (409, str(exc))
                except policy.AddonUnavailable as exc:
                    words = (503, str(exc))
                except _TooMuch:
                    words = import_jobs.TOO_MUCH
                except _Overtaken:
                    # The job has the words it was ended with; these are not
                    # written. What this delivery stored is removed below.
                    words = import_jobs.DIED
                except OSError as exc:
                    if exc.errno not in (errno.ENOSPC, errno.EDQUOT):
                        logger.exception("read_import %s failed", job_id)
                    # The media volume filled up as a file was stored.
                    words = (
                        import_jobs.OUT_OF_ROOM
                        if exc.errno in (errno.ENOSPC, errno.EDQUOT)
                        else import_jobs.OURS
                    )
                except SoftTimeLimitExceeded:
                    words = import_jobs.TOOK_TOO_LONG
                except Exception:  # noqa: BLE001 — told on the job, the log has it
                    logger.exception("read_import %s failed", job_id)
                    words = its_own(import_jobs.OURS)
                else:
                    # The one case that is not known to have failed: the commit
                    # was sent and the wait for it raised. It may have landed,
                    # and then the files are a live campaign's. The job's own row
                    # says which, because "done" is in that same commit.
                    landed = None
                    try:
                        await db.commit()
                        landed = True
                    except Exception:  # noqa: BLE001 — looked up afresh below
                        logger.exception("read_import %s: its commit raised", job_id)
            finally:
                upload.close()

            if landed:
                import_jobs.remove_upload(jid)
                await _check_imported_maps(
                    db, report.get("campaign_id"), report.get("maps_to_check") or []
                )
                return answer("done", campaign_id=str(planned))
    except Exception:
        # Letting go of the session raised (its connection was stopped
        # mid-statement, say). If the import's own end is known it stands;
        # otherwise this is the failure.
        if words is None and landed is False:
            raise
        logger.exception("read_import %s: closing its session raised", job_id)
        if landed:
            return answer("done", campaign_id=str(planned))

    if landed is None:
        # If it landed after all, ``_end_unfinished`` asks for its maps.
        logger.warning("read_import %s: its commit did not answer", job_id)
        return await _end_unfinished(job_id, import_jobs.OURS, planned)
    return await _end_unfinished(job_id, words or import_jobs.OURS, planned)


def _what_ended(job: ImportJob) -> tuple[int, str]:
    """The words for a job found "working" by a later delivery."""
    from datetime import datetime, timezone

    began = job.started_at
    if began is not None:
        ran = (datetime.now(timezone.utc) - began).total_seconds()
        if ran >= import_jobs.WORKING_MAX_SECONDS:
            return import_jobs.TOOK_TOO_LONG
    return import_jobs.DIED


async def _end_unfinished(
    job_id: str, words: tuple[int, str], planned: uuid.UUID | None = None
) -> dict:
    """End a job that was taken up and did not finish: fail it with *words*,
    remove the files it stored and its upload. In a session of its own, so
    it works whatever became of the one the import ran in.

    Only a job that reads "working" is touched, and for the same reason its
    files can go: "done" and the campaign are one commit, so "working" means
    no campaign. A job that reads "done" landed after all (a commit whose
    answer was lost, or a limit that fired as it returned) and is left
    alone, its files with it, **and its maps are asked for**: whichever way
    a delivery finds the job done, the walk is queued (a second one finds
    nothing to do). If the look cannot be had this raises, nothing is
    removed, and the sweep comes to the job later. (Files left with no
    campaign are a waste of disk. Files removed from under a campaign are
    its handouts and maps.)

    *planned* is the id this delivery chose for the campaign. The job's row
    has it too, but the row can be gone (the account that started the import
    was deleted): then this is the only place the id still is, and what was
    stored under it goes all the same.

    The files are removed on the archive thread, behind whatever it is still
    doing (``import_jobs.discard_unowned_media``).
    """
    jid = uuid.UUID(job_id)
    async with database.task_session() as db:
        job = await _job(db, jid)
        if job is not None and job.status == IMPORT_WORKING:
            if await import_jobs.fail(db, jid, words, only_from=(IMPORT_WORKING,)):
                logger.warning("read_import %s: failed: %s", job_id, words[1])
            await db.commit()
            job = await _job(db, jid)
        if job is None:
            await import_jobs.discard_unowned_media(db, planned)
            import_jobs.remove_upload(jid)
            return {"status": "gone", "job_id": job_id}
        if job.status == IMPORT_FAILED:
            # Failed here, or by the sweep while this delivery was still
            # storing files: either way there is no campaign to own them.
            for campaign_id in {job.planned_campaign_id, planned} - {None}:
                await import_jobs.discard_unowned_media(db, campaign_id)
        if job.status in (IMPORT_DONE, IMPORT_FAILED):
            import_jobs.remove_upload(jid)
        if job.status == IMPORT_DONE:
            await _ask_for_maps(db, job.campaign_id)
        return {"status": job.status, "job_id": job_id, "error": job.detail}


async def _ask_for_maps(db, campaign_id) -> None:
    """Queue the walk of a campaign's imported maps from what the database
    says is waiting: for a delivery that finds its job done without having
    the import's own report in hand."""
    if campaign_id is None:
        return
    from app.models.map import Map

    waiting = (
        await db.execute(
            select(Map.id).where(
                Map.campaign_id == campaign_id,
                Map.tiles_status == "cutting",
                Map.image_path.is_(None),
            )
        )
    ).scalars()
    await _check_imported_maps(db, campaign_id, list(waiting))


async def _end_waiting(job_id: str, words: tuple[int, str]) -> dict:
    """End a job that never got its turn: fail it with *words* and remove
    its upload. Does nothing to a job that is no longer waiting."""
    jid = uuid.UUID(job_id)
    async with database.task_session() as db:
        failed = await import_jobs.fail(db, jid, words, only_from=(IMPORT_WAITING,))
        await db.commit()
        if failed:
            import_jobs.remove_upload(jid)
            logger.warning("read_import %s: failed: %s", job_id, words[1])
            return {"status": IMPORT_FAILED, "job_id": job_id, "error": words[1]}
        return {"status": "nothing", "job_id": job_id}


async def _check_imported_maps(db, campaign_id, map_ids: list) -> None:
    """Ask for the imported maps' pictures to be checked and their tiles
    cut, now that the import has committed (#991 part 2). **One task for
    the import**, which takes its maps in turn (#1077): a task per map held
    both of the worker's slots until the last map was done. If it could not
    be queued, each map says so on its page and its unchecked file is
    removed: an import that worked is not failed for it."""
    if not map_ids or campaign_id is None:
        return
    from app.enqueue import enqueue
    from app.models.map import Map
    from app.services import files_service
    from app.tasks.map_tiles import IMPORTED_CHECK_DIED, restore_imported_maps

    try:
        await enqueue(restore_imported_maps, str(campaign_id))
        return
    except Exception:  # noqa: BLE001 — the broker is down; told on the maps
        logger.warning(
            "Could not queue the check of campaign %s's %d imported map(s)",
            campaign_id,
            len(map_ids),
        )
    for map_id in map_ids:
        m = await db.get(Map, map_id)
        if m is None:
            continue
        m.tiles_status = "failed"
        m.tiles_failure_reason = IMPORTED_CHECK_DIED
        files_service.imported_map_path(m.campaign_id, m.id).unlink(missing_ok=True)
    await db.commit()


# ── A campaign started from another (#125) ───────────────────────────────────


@celery_app.task(
    name="app.tasks.import_jobs.clone_campaign",
    bind=True,
    max_retries=None,
    soft_time_limit=import_jobs.WORKING_MAX_SECONDS,
    time_limit=import_jobs.WORKING_MAX_SECONDS + 120,
    acks_on_failure_or_timeout=False,
)
def clone_campaign(self, job_id: str, clone: dict) -> dict:
    """Make the setup export of the source campaign the job's upload, read it
    as any import (:func:`read_import`'s machinery, unchanged), and then do the
    parts a file cannot carry (``clone_service.finish``).

    The export is built here, in the worker, from the database: the request
    carried only the choices. It is written straight into the job's pending
    upload (the file a posted import arrives in), so the read below is the
    ordinary one and the job's limits, bound and lock all apply.
    """
    from app.services import clone_service

    job = clone_service.CloneJob.from_args(clone)

    async def build() -> bool:
        return await _build_setup_upload(job_id, job)

    async def finish(new_id: uuid.UUID) -> None:
        await _finish_clone(job_id, job, new_id)

    return _drive(self, job_id, build=build, finish=finish)


async def _finish_clone(job_id: str, job, new_id: uuid.UUID) -> None:
    """Do what the file could not carry, then put on the job what did not come
    (#1655). Never raises: the campaign exists.

    The outcome is written however the finishing ended: until it is, the job
    answers "working" (``import_jobs.view``).
    """
    from app.services import clone_service

    outcome = clone_service.CloneOutcome()
    try:
        async with database.task_session() as db:
            await clone_service.finish(job, new_id, db, outcome)
    except Exception:  # noqa: BLE001 — the campaign exists; the log has it
        logger.exception("clone_campaign %s: finishing raised", job_id)
    try:
        async with database.task_session() as db:
            await import_jobs.set_clone_outcome(
                db,
                uuid.UUID(job_id),
                packs_left_out=outcome.packs_left_out,
                invitations_failed=outcome.invitations_failed,
            )
            await db.commit()
    except Exception:  # noqa: BLE001 — as above
        logger.exception("clone_campaign %s: could not write its outcome", job_id)


async def _build_setup_upload(job_id: str, job) -> bool:
    """Write the setup export of *job*'s source into the job's upload.
    ``False`` if it could not be made, in which case the job is failed in
    words and nothing is left behind."""
    import shutil

    from app.routers.campaign_export import build_campaign_export
    from app.services import archive_zip

    jid = uuid.UUID(job_id)
    # A redelivery starts again: whatever an earlier try left is not trusted.
    import_jobs.remove_upload(jid)
    spool = None
    try:
        async with database.task_session() as db:
            ours = await db.scalar(
                select(ImportJob.id).where(
                    ImportJob.id == jid, ImportJob.status == IMPORT_WAITING
                )
            )
            if ours is None:
                return True  # taken up, or ended, by someone else: the read decides
            spool, _size, _name = await build_campaign_export(
                db, uuid.UUID(job.source_id), job.setup_options()
            )
            target = import_jobs.open_receiving(jid)

            def copy() -> None:
                spool.seek(0)
                with target:
                    shutil.copyfileobj(spool, target, 1024 * 1024)

            await archive_zip.off_loop(copy)
            import_jobs.keep_upload(jid)
        return True
    except Exception as exc:  # noqa: BLE001 — told on the job
        logger.exception("clone_campaign %s: could not build the setup file", job_id)
        import_jobs.remove_upload(jid)
        async with database.task_session() as db:
            await import_jobs.fail(
                db,
                jid,
                import_jobs.OUT_OF_ROOM
                if isinstance(exc, OSError)
                and exc.errno in (errno.ENOSPC, errno.EDQUOT)
                else import_jobs.OURS,
                only_from=(IMPORT_WAITING,),
            )
            await db.commit()
        return False
    finally:
        if spool is not None:
            spool.close()
