"""A player's own notes on a wiki page (lane 8 PR 2b, IS-105, D197).

Kept in their own table (:class:`app.models.lore_personal_note.LorePersonalNote`)
rather than as a block in the page's text, so nobody's save can clash with
anyone else's, and a handout taken back leaves whatever its reader wrote about
it exactly as it was.

**Never AI context** (D197, the same rule as D97's session notes): nothing
that builds a prompt reads this table. ``tests/test_discussions_no_ai.py``'s
pattern — a held list of the modules allowed to import a table — is extended
to this one in ``tests/wiki/test_personal_notes_no_ai.py``.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.lore_personal_note import LorePersonalNote


async def get_note(
    db: AsyncSession, user_id: uuid.UUID, lore_entry_id: uuid.UUID
) -> LorePersonalNote | None:
    return await db.scalar(
        select(LorePersonalNote).where(
            LorePersonalNote.user_id == user_id,
            LorePersonalNote.lore_entry_id == lore_entry_id,
        )
    )


async def set_note(
    db: AsyncSession, user_id: uuid.UUID, lore_entry_id: uuid.UUID, body: str
) -> LorePersonalNote:
    note = await get_note(db, user_id, lore_entry_id)
    if note is None:
        note = LorePersonalNote(user_id=user_id, lore_entry_id=lore_entry_id, body=body)
        db.add(note)
    else:
        note.body = body
        note.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(note)
    return note


__all__ = ["get_note", "set_note"]
