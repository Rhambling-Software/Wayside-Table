"""Merging two pages into one (lane 8 PR 2b, #734, IS-060).

Reached from Wiki health's "Merge or Keep both" on a possible duplicate.
*target* keeps its id and its title; *source*'s aliases, links, relationships,
references, session appearances, owners, personal notes and lane 7's threads
move onto it, and *source* becomes a trashed page whose title is an alias of
*target* — so an old address, a bookmark or a Discord message naming it still
finds the merged page.

The GM's route is the existing LLM-merge draft
(:func:`app.services.draft_service.start_merge_draft`): the two bodies are
folded together for review like a bot's duplicate proposal, and approving it
(:func:`app.services.draft_service.approve_draft`) calls :func:`merge_pages`
once the reviewed text is written, distinguishing this from a bot's own
duplicate (which is deleted outright, never merged as a page) by
``proposed_by_bot`` on the *source* row.

Nothing here commits — the caller's transaction (``approve_draft``'s) covers
it, so a merge and the draft's own body write land together or not at all.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.discussion import DiscussionThread
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryAlias,
    LoreEntryOwner,
    LoreLink,
    LoreNameTarget,
    LoreReference,
    LoreRelationship,
    LoreSessionAppearance,
)
from app.models.lore_personal_note import LorePersonalNote
from app.services import wiki_feed, wiki_links


async def merge_pages(
    db: AsyncSession,
    *,
    target: LoreEntry,
    source: LoreEntry,
    actor_id: uuid.UUID | None,
) -> None:
    """Fold *source* into *target*. Both must be live pages of the same
    campaign, and *source* must not already be *target*."""
    if source.id == target.id:
        return
    if source.campaign_id != target.campaign_id:
        raise ValueError("Both pages must be in the same campaign.")

    # Its old name still finds it.
    existing_aliases = {
        a.lower()
        for a in (
            await db.execute(
                select(LoreEntryAlias.alias).where(
                    LoreEntryAlias.lore_entry_id == target.id
                )
            )
        )
        .scalars()
        .all()
    }
    if (
        source.title.lower() != target.title.lower()
        and source.title.lower() not in existing_aliases
    ):
        db.add(LoreEntryAlias(lore_entry_id=target.id, alias=source.title))

    # The rest of source's own aliases move over too, minus any that would
    # collide with target's title or one it already has.
    await db.execute(
        delete(LoreEntryAlias).where(
            LoreEntryAlias.lore_entry_id == source.id,
            LoreEntryAlias.alias.ilike(target.title),
        )
    )
    kept_aliases = {a.lower() for a in existing_aliases} | {target.title.lower()}
    for alias in (
        await db.execute(
            select(LoreEntryAlias).where(LoreEntryAlias.lore_entry_id == source.id)
        )
    ).scalars():
        if alias.alias.lower() in kept_aliases:
            await db.delete(alias)
        else:
            alias.lore_entry_id = target.id
            kept_aliases.add(alias.alias.lower())

    # Relationships: repoint, except one that would become a self-loop (the
    # two pages were already related to each other before the merge).
    await db.execute(
        delete(LoreRelationship).where(
            LoreRelationship.from_entry_id == source.id,
            LoreRelationship.to_entry_id == target.id,
        )
    )
    await db.execute(
        delete(LoreRelationship).where(
            LoreRelationship.from_entry_id == target.id,
            LoreRelationship.to_entry_id == source.id,
        )
    )
    await db.execute(
        update(LoreRelationship)
        .where(LoreRelationship.from_entry_id == source.id)
        .values(from_entry_id=target.id)
        .execution_options(synchronize_session=False)
    )
    await db.execute(
        update(LoreRelationship)
        .where(LoreRelationship.to_entry_id == source.id)
        .values(to_entry_id=target.id)
        .execution_options(synchronize_session=False)
    )

    # Links and references: re-pointed now, and re-resolved below so a link
    # to source's old title finds target through the new alias.
    await db.execute(
        update(LoreLink)
        .where(LoreLink.from_entry_id == source.id)
        .values(from_entry_id=target.id)
        .execution_options(synchronize_session=False)
    )
    await db.execute(
        update(LoreLink)
        .where(LoreLink.to_entry_id == source.id)
        .values(to_entry_id=target.id)
        .execution_options(synchronize_session=False)
    )
    await db.execute(
        update(LoreReference)
        .where(LoreReference.lore_entry_id == source.id)
        .values(lore_entry_id=target.id)
        .execution_options(synchronize_session=False)
    )

    # Session appearances: additive (the composite key means a row already
    # there for target must not clash).
    existing_sessions = set(
        (
            await db.execute(
                select(LoreSessionAppearance.session_id).where(
                    LoreSessionAppearance.lore_entry_id == target.id
                )
            )
        )
        .scalars()
        .all()
    )
    for appearance in (
        await db.execute(
            select(LoreSessionAppearance).where(
                LoreSessionAppearance.lore_entry_id == source.id
            )
        )
    ).scalars():
        if appearance.session_id not in existing_sessions:
            db.add(
                LoreSessionAppearance(
                    lore_entry_id=target.id, session_id=appearance.session_id
                )
            )
            existing_sessions.add(appearance.session_id)

    # Owners: additive, same reasoning (a user may already own both).
    existing_owners = set(
        (
            await db.execute(
                select(LoreEntryOwner.user_id).where(
                    LoreEntryOwner.lore_entry_id == target.id
                )
            )
        )
        .scalars()
        .all()
    )
    for owner in (
        await db.execute(
            select(LoreEntryOwner).where(LoreEntryOwner.lore_entry_id == source.id)
        )
    ).scalars():
        if owner.user_id not in existing_owners:
            db.add(
                LoreEntryOwner(
                    lore_entry_id=target.id,
                    user_id=owner.user_id,
                    owner_role=owner.owner_role,
                )
            )
            existing_owners.add(owner.user_id)

    # Personal notes: additive — a note the writer already has on target is
    # kept over source's, rather than choosing which to overwrite for them.
    existing_note_writers = set(
        (
            await db.execute(
                select(LorePersonalNote.user_id).where(
                    LorePersonalNote.lore_entry_id == target.id
                )
            )
        )
        .scalars()
        .all()
    )
    for note in (
        await db.execute(
            select(LorePersonalNote).where(LorePersonalNote.lore_entry_id == source.id)
        )
    ).scalars():
        if note.user_id not in existing_note_writers:
            note.lore_entry_id = target.id

    # A GM's chosen bare-name target (D72): source's page can no longer be
    # the answer, since it no longer exists as its own page.
    await db.execute(
        update(LoreNameTarget)
        .where(LoreNameTarget.lore_entry_id == source.id)
        .values(lore_entry_id=target.id)
        .execution_options(synchronize_session=False)
    )

    # Lane 7's threads (Talk, rumours): about the merged page now.
    await db.execute(
        update(DiscussionThread)
        .where(DiscussionThread.lore_entry_id == source.id)
        .values(lore_entry_id=target.id)
        .execution_options(synchronize_session=False)
    )

    source.deleted_at = datetime.now(timezone.utc)
    source.deleted_by_id = actor_id
    await db.flush()

    await wiki_links.relink(db, target.campaign_id)
    await wiki_feed.record_event(db, target, "merged", actor_id=actor_id)
    await wiki_feed.record_event(db, source, "merged", actor_id=actor_id)


__all__ = ["merge_pages"]
