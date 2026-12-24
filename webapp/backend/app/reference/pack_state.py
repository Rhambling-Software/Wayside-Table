"""Turning a content pack off, on, and removing it (#1739, #1740).

An administrator does this from the packs page and by answering a rightsholder
notice. Both come here, so the pack's sheet definitions always go the same way
as its records: a pack that is off, or gone, offers neither.

Each function expects the row from :func:`locked`. An import holds the same
lock while it writes, so a pack turned off during an import stays off, whichever
of the two finishes first.

Nothing here commits, and nothing here writes the audit row: the callers say
different things about why.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.content_pack import ContentPack
from app.models.user import User
from app.reference import pack_sheets


class PackStateError(Exception):
    """The pack is not in a state this can be done from; shown to the person."""


async def locked(db: AsyncSession, pack_id: uuid.UUID) -> ContentPack | None:
    """The pack as it is now, held until the transaction ends. ``None`` if it
    has gone."""
    return (
        await db.execute(
            select(ContentPack)
            .where(ContentPack.id == pack_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


def is_blocked_for(pack: ContentPack, user: User | None) -> bool:
    """A pack an administrator turned off is not its GM's to replace, export or
    remove: any of those would undo the decision."""
    return pack.status == "disabled" and not (user is not None and user.is_admin)


async def turn_off(
    db: AsyncSession,
    pack: ContentPack,
    *,
    detail: str | None,
    by: uuid.UUID | None,
    when: datetime,
) -> None:
    pack.status = "disabled"
    pack.status_detail = detail
    pack.disabled_at = when
    pack.disabled_by = by
    pack.updated_at = when
    await pack_sheets.deprecate_for_pack(db, pack)


async def turn_on(
    db: AsyncSession, pack: ContentPack, *, detail: str | None, when: datetime
) -> None:
    if pack.status != "disabled":
        raise PackStateError(
            {
                "active": "This pack is already on.",
                "importing": "This pack is still loading. Wait for it to finish.",
            }.get(
                pack.status,
                "This pack didn't load, so there is nothing to turn on. "
                "Load the file again.",
            )
        )
    pack.status = "active"
    pack.status_detail = detail
    pack.disabled_at = None
    pack.disabled_by = None
    pack.updated_at = when
    await pack_sheets.restore_for_pack(db, pack)


async def remove(db: AsyncSession, pack: ContentPack) -> None:
    """Delete the pack and its records. Its sheet definitions stay for the
    sheets made under them, but no new sheet can use one (D83)."""
    await pack_sheets.deprecate_for_pack(db, pack)
    await db.delete(pack)
    await db.flush()
