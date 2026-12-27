"""What goes to Foundry by itself, once a change is committed (#1464, D374).

Two triggers, both noted during the transaction and acted on only after its
commit, by a worker task, so a save can never fail because of Foundry:

- **A new sheet version** (``sheet_service.record_version``) of a build kind:
  the character's build is sent as Send to Foundry would send it
  (``foundry_sheets.auto_send``). A version Foundry itself caused (Update from
  Foundry, kind ``foundry``) never sends: in that commit the sheet is skipped.
- **A wiki page's picture changing** (``LoreEntry.image_url``): a linked
  character's actor gets the new portrait (``foundry_sheets.auto_picture``),
  only when the person who set it (``image_added_by_id``) may edit the
  character.

A rollback forgets what was noted. Only a character linked to a Foundry actor
is noted at all, so an ordinary save (and the demo seed, which may not publish
anything) queues nothing. Enqueueing is best effort and never runs on the event
loop (#841): under an event loop the publish goes to ``app.enqueue``'s broker
thread and is not awaited; a broker that is down costs the automatic send,
never the save, and Send again still works.
"""

from __future__ import annotations

import logging
import uuid

from sqlalchemy import event
from sqlalchemy.orm import Session as OrmSession

logger = logging.getLogger(__name__)

#: The version kinds that are a build change made in Wayside Table.
SENDING_KINDS = frozenset({"save", "level_up", "restore", "import", "conversion"})
#: A version Foundry caused: the sheet is left alone for that commit.
FOUNDRY_KINDS = frozenset({"foundry"})

_SHEETS = "qb_foundry_auto_sheets"
_PICTURES = "qb_foundry_auto_pictures"
_VERIFIED = "qb_foundry_auto_verified"


def note_verified(db, sheet_id, author_id) -> None:
    """A fresh report of Foundry's build came in for a waiting automatic send,
    and it still matches (``foundry_sheets.store_build``): the send goes after
    this commit, without asking again."""
    if not sheet_id:
        return
    session = getattr(db, "sync_session", db)
    session.info.setdefault(_VERIFIED, {})[str(sheet_id)] = author_id


def note_followup(db, sheet_id, author_id) -> None:
    """A character command finished (``foundry_sheets.on_result``): check once
    more after this commit that Foundry has the sheet as it is now. The send
    it makes, if any, goes through the usual automatic path."""
    session = getattr(db, "sync_session", db)
    noted: dict = session.info.setdefault(_SHEETS, {})
    prior = noted.get(sheet_id)
    if prior is not None:
        return  # already noted in this transaction: that one decides
    noted[sheet_id] = (True, False, author_id)


async def note_version(
    db, sheet_id: uuid.UUID, lore_entry_id, kind: str, author_id
) -> None:
    """Called by ``record_version``: remember the sheet for after the commit,
    when its character is linked to a Foundry actor. *db* is the AsyncSession."""
    if lore_entry_id is None or not await _is_linked(db, lore_entry_id):
        return
    session = getattr(db, "sync_session", db)
    noted: dict = session.info.setdefault(_SHEETS, {})
    prior = noted.get(sheet_id)
    blocked = kind in FOUNDRY_KINDS or (prior is not None and prior[1])
    sends = kind in SENDING_KINDS or (prior is not None and prior[0])
    noted[sheet_id] = (sends, blocked, author_id or (prior[2] if prior else None))


def _linked_query(lore_entry_id):
    from sqlalchemy import select

    from app.models.campaign_character import CampaignCharacter

    return (
        select(CampaignCharacter.id)
        .where(
            CampaignCharacter.lore_entry_id == lore_entry_id,
            CampaignCharacter.foundry_document_id.is_not(None),
        )
        .limit(1)
    )


async def _is_linked(db, lore_entry_id) -> bool:
    return (await db.scalar(_linked_query(lore_entry_id))) is not None


@event.listens_for(OrmSession, "before_flush")
def _note_pictures(session, _flush_context, _instances) -> None:
    from app.models.lore_entry import LoreEntry

    for obj in session.dirty:
        if not isinstance(obj, LoreEntry):
            continue
        history = _history(obj, "image_url")
        if (
            history is not None
            and history.has_changes()
            and session.scalar(_linked_query(obj.id)) is not None
        ):
            # Who set it (the picture routes record it, #1181): the send is
            # gated on that person being allowed to edit the character.
            session.info.setdefault(_PICTURES, {})[obj.id] = getattr(
                obj, "image_added_by_id", None
            )


def _history(obj, attr: str):
    from sqlalchemy import inspect

    try:
        return inspect(obj).attrs[attr].history
    except Exception:  # noqa: BLE001 - an object without the attribute
        return None


@event.listens_for(OrmSession, "after_commit")
def _after_commit(session) -> None:
    # A released SAVEPOINT calls this too, before the change is saved (#1820).
    if session.in_nested_transaction():
        return
    sheets = session.info.pop(_SHEETS, None) or {}
    pictures = session.info.pop(_PICTURES, None) or {}
    verified = session.info.pop(_VERIFIED, None) or {}
    if not sheets and not pictures and not verified:
        return
    try:
        from app.tasks import foundry_tasks
    except Exception:  # noqa: BLE001 - never let this reach the caller
        logger.warning("Foundry automatic send: the task module could not load")
        return
    for sheet_id, (sends, blocked, author_id) in sheets.items():
        if not sends or blocked:
            continue
        queue_autosend_task(
            foundry_tasks.auto_send_sheet,
            str(sheet_id),
            str(author_id) if author_id else None,
        )
    for entry_id, author_id in pictures.items():
        if author_id is None:
            continue  # nobody known to have set it: nothing goes
        queue_autosend_task(
            foundry_tasks.auto_send_picture, str(entry_id), str(author_id)
        )
    for sheet_id, author_id in verified.items():
        queue_autosend_task(
            foundry_tasks.auto_send_sheet,
            sheet_id,
            str(author_id) if author_id else None,
            0,
            True,
        )


def queue_autosend_task(task, *args) -> None:
    """``task.delay(*args)`` without blocking an event loop (#841): under a
    running loop it goes to the broker thread and is not awaited; in a worker
    (no loop) it is published directly. A failure is logged, never raised."""
    import asyncio

    def _deliver_autosend() -> None:
        try:
            task.delay(*args)
        except Exception:  # noqa: BLE001 - a broker hiccup costs the auto send only
            logger.warning("Foundry automatic send could not be queued")

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        _deliver_autosend()
        return
    from app.enqueue import _pool

    loop.run_in_executor(_pool(), _deliver_autosend)


@event.listens_for(OrmSession, "after_soft_rollback")
def _after_rollback(session, previous_transaction=None) -> None:
    # Only the outermost transaction's rollback forgets what was noted: a
    # SAVEPOINT rolled back inside it (begin_nested) leaves the rest of the
    # transaction, and what it noted, to commit.
    if previous_transaction is not None and previous_transaction.parent is not None:
        return
    session.info.pop(_SHEETS, None)
    session.info.pop(_PICTURES, None)
    session.info.pop(_VERIFIED, None)
