"""Celery tasks for the Foundry push (#9).

``expire_foundry_commands`` runs daily from Beat: a command not done within its
lifetime (``foundry_push.COMMAND_LIFETIME``) fails with ``expired``. A holder
also expires its own campaign's commands on every heartbeat, so this sweep is
for the campaigns whose world has been closed the whole time.
"""

import asyncio
import logging
from datetime import datetime, timezone

from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.foundry_tasks.expire_foundry_commands")
def expire_foundry_commands() -> int:
    """Fail every queued or sent command past its ``expires_at``. Idempotent."""
    return asyncio.run(_expire_async(datetime.now(timezone.utc)))


async def _expire_async(now: datetime) -> int:
    from app.database import task_session
    from app.services import foundry_push

    async with task_session() as db:
        count = await foundry_push.expire_commands(db, now)
        await db.commit()
    if count:
        logger.info("Foundry commands expired: %d", count)
    return count


@celery_app.task(name="app.tasks.foundry_tasks.set_character_portrait")
def set_character_portrait(
    campaign_id: str, entry_id: str, url: str, host: str
) -> bool:
    """A linked character's Foundry portrait becomes its wiki page's picture
    when the page has none (#1428, D354). *url* was built by the server from
    the paired world's own origin and *host* is that origin's host: a redirect
    anywhere else is refused. Idempotent; never logs the address."""
    import uuid

    from app.services import foundry_members

    return asyncio.run(
        foundry_members.set_portrait(
            uuid.UUID(entry_id), uuid.UUID(campaign_id), url, host
        )
    )


@celery_app.task(name="app.tasks.foundry_tasks.store_character_portrait")
def store_character_portrait(
    campaign_id: str, entry_id: str, document_id: str, data_b64: str, source_url: str
) -> bool:
    """A portrait the holder's module sent (#1494) becomes the linked
    character's page picture when the page has none. The socket checked who
    sent it and that it was asked for; the bytes are checked here as an upload
    would be. Idempotent; never logs the address or the bytes."""
    import base64
    import uuid

    from app.services import foundry_members

    try:
        data = base64.b64decode(data_b64, validate=True)
    except ValueError:
        return False
    return asyncio.run(
        foundry_members.store_portrait(
            uuid.UUID(entry_id), uuid.UUID(campaign_id), document_id, data, source_url
        )
    )


#: How long a sent-but-unfinished build command is waited for before the next
#: automatic send is tried again, and how many times (#1464).
AUTO_RETRY_SECONDS = 60
AUTO_RETRY_MAX = 10


@celery_app.task(name="app.tasks.foundry_tasks.auto_send_sheet")
def auto_send_sheet(
    sheet_id: str, author_id: str | None, attempt: int = 0, verified: bool = False
) -> str:
    """A new sheet version of a linked character goes to Foundry by itself
    (#1464, D374), unless Foundry has changes nobody has looked at. Never
    raises: an automatic send that can't go leaves Send again to the GM.

    *verified*: a fresh report of Foundry's build has just come in and still
    matches (``foundry_sheets.store_build``), so the send goes without asking
    again. A retry after ``busy`` asks again: by then it may be stale."""
    import uuid

    outcome = asyncio.run(
        _auto_send_async(
            uuid.UUID(sheet_id),
            uuid.UUID(author_id) if author_id else None,
            verified,
        )
    )
    if outcome == "busy" and attempt < AUTO_RETRY_MAX:
        # A send is with Foundry right now: this version goes after it.
        try:
            auto_send_sheet.apply_async(
                (sheet_id, author_id, attempt + 1), countdown=AUTO_RETRY_SECONDS
            )
        except Exception:  # noqa: BLE001 - the next save, or Send again, does it
            logger.warning("Foundry automatic send could not be re-queued")
    return outcome


async def _auto_send_async(sheet_id, author_id, verified: bool = False) -> str:
    from app import redis_pool
    from app.database import task_session
    from app.services import foundry_sheets

    try:
        async with redis_pool.adhoc_client() as redis, task_session() as db:
            return await foundry_sheets.auto_send(
                db, redis, sheet_id, author_id, verified=verified
            )
    except Exception:  # noqa: BLE001 - logged, never raised into the worker loop
        logger.warning("Foundry automatic send failed", exc_info=True)
        return "error"


@celery_app.task(name="app.tasks.foundry_tasks.auto_send_picture")
def auto_send_picture(entry_id: str, author_id: str | None = None) -> str:
    """A linked character's new wiki picture becomes its Foundry portrait and
    token (#1464), when *author_id* (who set it) may edit the character. A
    picture that came from Foundry is never sent back."""
    import uuid

    return asyncio.run(
        _auto_picture_async(
            uuid.UUID(entry_id), uuid.UUID(author_id) if author_id else None
        )
    )


async def _auto_picture_async(entry_id, author_id) -> str:
    from app import redis_pool
    from app.database import task_session
    from app.services import foundry_sheets

    try:
        async with redis_pool.adhoc_client() as redis, task_session() as db:
            return await foundry_sheets.auto_picture(db, redis, entry_id, author_id)
    except Exception:  # noqa: BLE001
        logger.warning("Foundry picture update failed", exc_info=True)
        return "error"


@celery_app.task(name="app.tasks.foundry_tasks.ledger_flush")
def ledger_flush(character_id: str, attempt: int = 0) -> str:
    """A linked character's party ledger changed (#1464, D373): the coins and
    items go to Foundry as changes. Never raises. A command already with
    Foundry flushes again when its answer arrives; this retries a few times
    in case that answer never comes."""
    import uuid

    outcome = asyncio.run(_ledger_flush_async(uuid.UUID(character_id)))
    if outcome == "busy" and attempt < AUTO_RETRY_MAX:
        try:
            ledger_flush.apply_async(
                (character_id, attempt + 1), countdown=AUTO_RETRY_SECONDS
            )
        except Exception:  # noqa: BLE001 - the next report from Foundry flushes
            logger.warning("Foundry ledger sync could not be re-queued")
    return outcome


@celery_app.task(
    name="app.tasks.foundry_tasks.ledger_note",
    bind=True,
    max_retries=AUTO_RETRY_MAX,
    default_retry_delay=AUTO_RETRY_SECONDS,
)
def ledger_note(self, kind: str, subject_id: str, sign: int, key: str, at: str) -> None:
    """A party ledger change that couldn't be noted for Foundry when it was
    made (#1820): note it now, or try again in a minute."""
    import uuid

    try:
        asyncio.run(_ledger_note_async(kind, uuid.UUID(subject_id), sign, key, at))
    except Exception as exc:  # noqa: BLE001 - kept as this task until it works
        logger.warning("Foundry ledger: a late note failed: %s", type(exc).__name__)
        raise self.retry(exc=exc)


async def _ledger_note_async(kind, subject_id, sign, key, at) -> None:
    from app.database import task_session
    from app.services import foundry_ledger

    async with task_session() as db:
        await foundry_ledger.note_late(db, kind, subject_id, sign, key, at)


async def _ledger_flush_async(character_id) -> str:
    from app import redis_pool
    from app.database import task_session
    from app.services import foundry_ledger

    try:
        async with redis_pool.adhoc_client() as redis, task_session() as db:
            return await foundry_ledger.flush(db, redis, character_id)
    except Exception:  # noqa: BLE001 - logged, never raised into the worker loop
        logger.warning("Foundry ledger sync failed", exc_info=True)
        return "error"
