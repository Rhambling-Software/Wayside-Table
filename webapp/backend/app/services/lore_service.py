"""Campaign lore entry business logic."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.lore_entry import LoreEntry, LoreType


async def list_lore_entries(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    search: str | None = None,
) -> list[LoreEntry]:
    """Return approved (non-proposed) lore entries for a campaign, ordered by type then title.

    When *search* is provided, only entries whose title or body contain the term
    (case-insensitive) are returned.
    """
    from sqlalchemy import or_

    q = (
        select(LoreEntry)
        .where(
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.proposed_by_bot == False,  # noqa: E712
        )
    )
    if search:
        term = f"%{search}%"
        q = q.where(or_(LoreEntry.title.ilike(term), LoreEntry.body.ilike(term)))
    q = q.order_by(LoreEntry.entry_type, LoreEntry.title)
    result = await db.execute(q)
    return list(result.scalars().all())


async def list_bot_proposals(db: AsyncSession, campaign_id: uuid.UUID) -> list[LoreEntry]:
    """Return pending bot-proposed lore entries for a campaign (GM view only)."""
    result = await db.execute(
        select(LoreEntry)
        .where(
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.proposed_by_bot == True,  # noqa: E712
        )
        .order_by(LoreEntry.bot_proposed_at, LoreEntry.title)
    )
    return list(result.scalars().all())


async def create_lore_entry(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    creator_id: uuid.UUID,
    entry_type: LoreType,
    title: str,
    body: str,
    linked_session_id: uuid.UUID | None,
) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=campaign_id,
        created_by=creator_id,
        entry_type=entry_type,
        title=title,
        body=body,
        linked_session_id=linked_session_id,
    )
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return entry


async def create_bot_lore_proposals(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    session_id: uuid.UUID,
    proposals: list[dict],
) -> list[LoreEntry]:
    """Create lore entries proposed by the bot (pending GM approval)."""
    now = datetime.now(timezone.utc)
    entries = []
    for p in proposals:
        entry = LoreEntry(
            campaign_id=campaign_id,
            entry_type=LoreType(p["entry_type"]),
            title=p["title"],
            body=p["body"],
            linked_session_id=p.get("linked_session_id") or session_id,
            proposed_by_bot=True,
            bot_proposed_at=now,
        )
        db.add(entry)
        entries.append(entry)
    await db.commit()
    for e in entries:
        await db.refresh(e)
    return entries


async def approve_lore_proposal(db: AsyncSession, entry: LoreEntry) -> LoreEntry:
    """Approve a bot-proposed lore entry, making it visible to all members."""
    entry.proposed_by_bot = False
    entry.bot_proposed_at = None
    await db.commit()
    await db.refresh(entry)
    return entry


async def list_lore_versions(
    db: AsyncSession, entry_id: uuid.UUID
) -> list:
    """Return version snapshots for a lore entry, newest first."""
    from app.models.lore_entry_version import LoreEntryVersion
    result = await db.execute(
        select(LoreEntryVersion)
        .where(LoreEntryVersion.lore_entry_id == entry_id)
        .order_by(LoreEntryVersion.created_at.desc())
    )
    return list(result.scalars().all())


async def update_lore_entry(
    db: AsyncSession,
    entry: LoreEntry,
    updates: dict,
    editor_id: uuid.UUID | None = None,
) -> LoreEntry:
    """Snapshot current content, then apply a partial update.

    A version is written whenever body, title, or entry_type changes.
    Only keys present in `updates` are written.
    """
    from app.models.lore_entry_version import LoreEntryVersion

    snapshot_fields = {"body", "title", "entry_type"}
    if any(k in updates for k in snapshot_fields):
        entry_type_str = (
            entry.entry_type.value
            if hasattr(entry.entry_type, "value")
            else str(entry.entry_type)
        )
        db.add(LoreEntryVersion(
            lore_entry_id=entry.id,
            entry_type=entry_type_str,
            title=entry.title,
            body=entry.body,
            edited_by=editor_id,
        ))

    for key, value in updates.items():
        setattr(entry, key, value)
    await db.commit()
    await db.refresh(entry)
    return entry


async def delete_lore_entry(db: AsyncSession, entry: LoreEntry) -> None:
    await db.delete(entry)
    await db.commit()
