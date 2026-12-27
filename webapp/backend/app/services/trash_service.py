"""Emptying the trash without taking something that was just restored (#1588).

Every nightly clean-up reads what is due and then destroys it, and a person can
restore something in between. The row's own ``deleted_at`` is the only thing
that says which of the two wins, so both sides take the row's lock before they
look at it:

- a clean-up locks each row just before destroying it, and reads it again. A
  restore that was saved in the meantime is seen, and the row is left alone.
- a restore locks the row before its checks. If a clean-up holds the lock the
  restore waits, and then finds the row gone: the person gets a plain "can't
  find that" and not a success for something that no longer exists.
"""

import uuid
from datetime import datetime
from typing import TypeVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.retention import trash_purge_at

Row = TypeVar("Row")


async def lock_row(db: AsyncSession, model: type[Row], row_id: uuid.UUID) -> Row | None:
    """Lock one row until the transaction ends, and read it as it is now.

    ``None`` when it no longer exists. Changes this session has not flushed yet
    are flushed first, so they are not lost to the fresh read.
    """
    return await db.scalar(
        select(model)
        .where(model.id == row_id)
        .with_for_update(of=model)
        .execution_options(populate_existing=True)
    )


def is_due(row, retention_days: int, now: datetime) -> bool:
    """Is *row* in the trash, with its grace over?

    From ``retention.trash_purge_at``, which the trash's own countdown uses, so
    the date a GM is shown and the moment it happens cannot drift apart.
    """
    at = trash_purge_at(row.deleted_at, retention_days)
    return at is not None and at <= now


async def due_ids(
    db: AsyncSession, model, retention_days: int, now: datetime
) -> tuple[list[uuid.UUID], int]:
    """The ids of *model* rows whose grace is over, and how many are in the
    trash in all.

    What a campaign holds is left alone while the campaign is in the trash
    itself (#1592): nobody can open it to rescue anything, and it is either
    restored whole or purged whole. It is left alone too while the campaign is
    read-only (#1143), when nothing can be restored.
    """
    query = select(model.id, model.deleted_at).where(model.deleted_at.is_not(None))
    if model is not Campaign:
        query = query.join(Campaign, Campaign.id == model.campaign_id).where(
            Campaign.deleted_at.is_(None), Campaign.read_only_since.is_(None)
        )
    trashed = (await db.execute(query.order_by(model.deleted_at))).all()
    return [row.id for row in trashed if is_due(row, retention_days, now)], len(trashed)


async def lock_if_due(
    db: AsyncSession,
    model: type[Row],
    row_id: uuid.UUID,
    retention_days: int,
    now: datetime,
) -> Row | None:
    """The locked row, if it is still in the trash and still due. Otherwise
    ``None``: it was restored (or destroyed) since it was selected."""
    row = await lock_row(db, model, row_id)
    if row is None or not is_due(row, retention_days, now):
        return None
    return row
