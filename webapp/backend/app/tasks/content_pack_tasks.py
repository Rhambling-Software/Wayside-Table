"""The out-of-request half of content-pack import (#553 §4).

Only large packs come here. The request has already read the metadata, created
the pack row with ``status = 'importing'`` and staged the file on the volume
the backend and the worker share; this task does the expensive part —
sanitising and writing up to twenty thousand records — and lands the row on
``active`` or ``failed``.

``failed`` is a real state with a reason in ``status_detail``, not an absence.
The alternative, deleting the row on failure, would mean an admin who uploaded
a 30 MiB file, went away and came back found nothing at all and no way to learn
why, which is precisely the silent-failure shape #380 was about.

The staged file is deleted on both paths. It is somebody's content, Quest Board
does not keep a copy of it, and a staging directory that only ever grows is a
disk-full incident waiting for the largest pack anyone ever imports.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from pathlib import Path

from app.database import task_session
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.content_pack_tasks.import_content_pack")
def import_content_pack(
    pack_id: str,
    staged_path: str,
    filename: str,
    format_hint: str | None = None,
    default_visibility: str = "members",
    user_id: str | None = None,
) -> dict:
    """Finish importing a staged content pack. Returns a small result summary."""
    return asyncio.run(
        _import_content_pack_async(
            pack_id=pack_id,
            staged_path=staged_path,
            filename=filename,
            format_hint=format_hint,
            default_visibility=default_visibility,
            user_id=user_id,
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
) -> dict:
    from app.models.content_pack import ContentPack
    from app.models.game_system import GameSystem
    from app.models.user import User
    from app.reference import import_service

    try:
        async with task_session() as db:
            pack = await db.get(ContentPack, uuid.UUID(pack_id))
            if pack is None:
                logger.warning("import_content_pack: pack %s no longer exists", pack_id)
                return {"status": "gone", "pack_id": pack_id}

            system = await db.get(GameSystem, pack.system_id)
            user = await db.get(User, uuid.UUID(user_id)) if user_id else None
            path = Path(staged_path)
            if not path.is_file():
                pack.status = "failed"
                pack.status_detail = (
                    "The uploaded file was no longer available when the import "
                    "started. Upload it again."
                )
                await db.commit()
                return {"status": "failed", "pack_id": pack_id}

            try:
                _written, warnings = await import_service.import_from_path(
                    db,
                    path,
                    filename=filename,
                    scope=pack.scope,
                    campaign_id=pack.campaign_id,
                    system=system,
                    source=pack.source or {},
                    format_hint=format_hint,
                    default_visibility=default_visibility,
                    user=user,
                    pack=pack,
                )
                await db.commit()
            except Exception as exc:
                await db.rollback()
                # A fresh read of the row: the rollback above discarded the
                # session's copy along with everything the failed import wrote,
                # and the point of this handler is that the failure is recorded.
                pack = await db.get(ContentPack, uuid.UUID(pack_id))
                if pack is not None:
                    pack.status = "failed"
                    pack.status_detail = str(exc)[:2000]
                    pack.counts = {"records": 0, "by_kind": {}, "warnings": 0}
                    await db.commit()
                logger.warning("import_content_pack %s failed: %s", pack_id, exc)
                return {"status": "failed", "pack_id": pack_id, "error": str(exc)}

            return {
                "status": "active",
                "pack_id": pack_id,
                "warnings": len(warnings),
            }
    finally:
        import_service.unstage(staged_path)
