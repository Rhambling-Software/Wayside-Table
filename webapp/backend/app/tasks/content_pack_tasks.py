"""The out-of-request half of content-pack import (#553 §4).

Only large packs come here. The request has already read the metadata, created
the pack row with ``status = 'importing'`` and staged the file on the volume
the backend and the worker share; this task does the expensive part —
sanitising and writing up to twenty thousand records — and lands the row on
``active`` or ``failed``.

A pack already in use is not touched until its new records are written: it keeps
its status, its version and its records, and ``pending_update`` says that a file
is being read. If that file fails, the pack stays as it was and
``pending_update`` says why (#1740).

``failed`` is a real state with a reason in ``status_detail``, not an absence.
The alternative, deleting the row on failure, would mean an admin who uploaded
a 30 MiB file, went away and came back found nothing at all and no way to learn
why, which is precisely the silent-failure shape #380 was about.

The staged file is deleted on both paths. It is somebody's content, Wayside Table
does not keep a copy of it, and a staging directory that only ever grows is a
disk-full incident waiting for the largest pack anyone ever imports.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from celery.signals import worker_ready

from app.database import task_session
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.content_pack_tasks.refill_facets")
def refill_facets() -> dict:
    """Recompute the browse ``facets`` of any record whose ``_v`` is not its
    game system's browse-definition version (#1242).

    Queued once at worker start (:func:`_on_worker_ready`), so an install fills
    the column by itself after the upgrade and a changed definition reaches
    old rows. Idempotent and cheap when nothing is stale: several workers each
    queuing it cost one scan.
    """
    return asyncio.run(_refill_facets_async())


async def _refill_facets_async() -> dict:
    from app.reference import facet_service

    async with task_session() as db:
        found = await facet_service.refill_facets(db)
        await db.commit()
    if found["refilled"]:
        logger.info("Browse facets: refilled %s record(s)", found["refilled"])
    return found


@worker_ready.connect
def _on_worker_ready(**_kwargs) -> None:
    try:
        refill_facets.delay()
    except Exception:  # a broker hiccup must never stop a worker starting
        logger.warning("Could not queue the browse-facets refill", exc_info=True)


#: An import nobody is working on any more (#1744). Not an hour: a worker busy
#: with a long recording leaves an import waiting for several.
STUCK_AFTER = timedelta(hours=6)

STUCK = "Reading this file stopped before it was finished. Upload it again."


@celery_app.task(name="app.tasks.content_pack_tasks.sweep_stuck_imports")
def sweep_stuck_imports() -> dict:
    """End the imports whose worker died, and delete the files they left."""
    return asyncio.run(_sweep_stuck_imports_async())


async def _sweep_stuck_imports_async() -> dict:
    from sqlalchemy import or_, select

    from app.models.content_pack import ContentPack, utcnow
    from app.reference import import_service, pack_state

    before = utcnow() - STUCK_AFTER
    ended = 0
    async with task_session() as db:
        waiting = await db.scalars(
            select(ContentPack.id).where(
                or_(
                    ContentPack.status == "importing",
                    ContentPack.pending_update["state"].astext == "reading",
                )
            )
        )
        for pack_id in waiting.all():
            pack = await pack_state.locked(db, pack_id)
            if pack is not None and _started(pack) < before:
                await import_service.record_failure(db, pack, STUCK)
                ended += 1
            await db.commit()
    files = await asyncio.to_thread(
        import_service.delete_staged_before, before.timestamp()
    )
    if ended or files:
        logger.warning(
            "Content packs: ended %s stuck import(s), deleted %s file(s)", ended, files
        )
    return {"ended": ended, "files": files}


def _started(pack) -> datetime:
    """When the import *pack* is waiting for began. The end of time when it
    isn't waiting (it finished after it was listed)."""
    if pack.status == "importing":
        return pack.updated_at
    reading = pack.pending_update or {}
    if reading.get("state") != "reading":
        return datetime.max.replace(tzinfo=timezone.utc)
    return datetime.fromisoformat(reading["at"])


@celery_app.task(name="app.tasks.content_pack_tasks.import_content_pack")
def import_content_pack(
    pack_id: str,
    staged_path: str,
    filename: str,
    format_hint: str | None = None,
    default_visibility: str = "members",
    user_id: str | None = None,
    source: dict | None = None,
    system_id: str | None = None,
) -> dict:
    """Finish importing a staged content pack. Returns a small result summary.

    *source* and *system_id* describe the new file. They are not on the pack's
    row when it is a pack already in use. A job queued before they existed has
    neither, and its row has both.
    """
    return asyncio.run(
        _import_content_pack_async(
            pack_id=pack_id,
            staged_path=staged_path,
            filename=filename,
            format_hint=format_hint,
            default_visibility=default_visibility,
            user_id=user_id,
            source=source,
            system_id=system_id,
        )
    )


async def _import_content_pack_async(
    *,
    pack_id: str,
    staged_path: str,
    filename: str,
    format_hint: str | None,
    default_visibility: str,
    user_id: str | None,
    source: dict | None = None,
    system_id: str | None = None,
) -> dict:
    from app.models.content_pack import ContentPack
    from app.models.game_system import GameSystem
    from app.models.user import User
    from app.reference import import_service, pack_state

    try:
        async with task_session() as db:
            pack = await db.get(ContentPack, uuid.UUID(pack_id))
            if pack is None:
                logger.warning("import_content_pack: pack %s no longer exists", pack_id)
                return {"status": "gone", "pack_id": pack_id}

            system = await db.get(
                GameSystem, uuid.UUID(system_id) if system_id else pack.system_id
            )
            user = await db.get(User, uuid.UUID(user_id)) if user_id else None
            path = Path(staged_path)
            if not path.is_file():
                pack = await pack_state.locked(db, pack.id)
                if pack is None:
                    return {"status": "gone", "pack_id": pack_id}
                await import_service.record_failure(
                    db,
                    pack,
                    "The uploaded file was no longer available when the import "
                    "started. Upload it again.",
                )
                await db.commit()
                return {"status": "failed", "pack_id": pack_id}

            try:
                written, warnings = await import_service.import_from_path(
                    db,
                    path,
                    filename=filename,
                    scope=pack.scope,
                    campaign_id=pack.campaign_id,
                    system=system,
                    source=source or pack.source or {},
                    format_hint=format_hint,
                    default_visibility=default_visibility,
                    user=user,
                    pack=pack,
                )
                status = written.status
                await db.commit()
            except import_service.PackGone:
                await db.rollback()
                logger.info("import_content_pack: pack %s was removed", pack_id)
                return {"status": "gone", "pack_id": pack_id}
            except Exception as exc:
                await db.rollback()
                logger.warning("import_content_pack %s failed", pack_id, exc_info=True)
                message = import_service.failure_message(exc)
                # A fresh read of the row: the rollback above discarded the
                # session's copy along with everything the failed import wrote,
                # and the point of this handler is that the failure is recorded.
                pack = await pack_state.locked(db, uuid.UUID(pack_id))
                if pack is not None:
                    await import_service.record_failure(db, pack, message)
                    await db.commit()
                return {"status": "failed", "pack_id": pack_id, "error": message}

            return {
                "status": status,
                "pack_id": pack_id,
                "warnings": len(warnings),
            }
    finally:
        import_service.unstage(staged_path)
