"""LLM draft pipeline for wiki entries.

A draft sits between the LLM and the persisted lore entry. Two creation paths
both land here:

1. **Rephrase** — GM presses "Rephrase" on an existing article. The current
   body is run through the LLM with optional directives.
2. **Merge** — GM approves a bot proposal that targets an existing entry.
   The proposal's content is merged into the target via LLM. (Wired up by
   the proposal-migration roadmap item; this module exposes the entry point.)

In both cases the GM lands on a review surface before anything is persisted.
The GM may iterate (send back to LLM with feedback), edit inline, then
approve — at which point ``update_lore_entry`` is called (which snapshots a
``LoreEntryVersion``) and the draft row is deleted.
"""

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.lore_entry import LoreEntry
from app.models.lore_entry_draft import LoreDraftStatus, LoreEntryDraft

log = logging.getLogger(__name__)


class DraftAlreadyExistsError(Exception):
    """Raised when a draft is requested for an entry that already has one.

    Per design (see docs/ENHANCEMENTS.md → Wiki LLM Drafts — Foundation),
    only one draft may exist per entry at a time.
    """


class DraftNotReadyError(Exception):
    """Raised on operations (approve, iterate) that require status == ready."""


async def get_draft_for_entry(
    db: AsyncSession, entry_id: uuid.UUID
) -> LoreEntryDraft | None:
    """Return the active draft for a lore entry, or None if there is no draft."""
    return await db.scalar(
        select(LoreEntryDraft).where(LoreEntryDraft.lore_entry_id == entry_id)
    )


async def get_draft(
    db: AsyncSession, draft_id: uuid.UUID, entry_id: uuid.UUID
) -> LoreEntryDraft | None:
    """Return the draft if it exists and belongs to *entry_id*, else None."""
    return await db.scalar(
        select(LoreEntryDraft).where(
            LoreEntryDraft.id == draft_id,
            LoreEntryDraft.lore_entry_id == entry_id,
        )
    )


async def start_rephrase_draft(
    db: AsyncSession,
    entry: LoreEntry,
    *,
    directives: str | None,
    requested_by: uuid.UUID | None,
) -> LoreEntryDraft:
    """Create a draft seeded with the entry's current content and queue the LLM call."""
    if await get_draft_for_entry(db, entry.id) is not None:
        raise DraftAlreadyExistsError(f"Entry {entry.id} already has a draft")

    draft = LoreEntryDraft(
        lore_entry_id=entry.id,
        source_proposal_id=None,
        status=LoreDraftStatus.generating,
        current_title=entry.title,
        current_pronouns=entry.pronouns,
        current_body=entry.body or "",
        current_linked_session_id=entry.linked_session_id,
        last_directive=(directives or None) if (directives and directives.strip()) else None,
        requested_by=requested_by,
    )
    db.add(draft)
    await db.commit()
    await db.refresh(draft)

    _enqueue_llm_task(draft.id)
    return draft


async def start_merge_draft(
    db: AsyncSession,
    target: LoreEntry,
    proposal: LoreEntry,
    *,
    requested_by: uuid.UUID | None,
) -> LoreEntryDraft:
    """Create a draft that will run the proposal's body through the merge LLM.

    The draft is seeded with the target's current title / pronouns / body and
    its `source_proposal_id` points at the proposal row, which is preserved
    until the draft is approved or discarded. The Celery task picks up the
    seeded body + proposal body and produces the merged result.
    """
    if await get_draft_for_entry(db, target.id) is not None:
        raise DraftAlreadyExistsError(f"Entry {target.id} already has a draft")

    draft = LoreEntryDraft(
        lore_entry_id=target.id,
        source_proposal_id=proposal.id,
        status=LoreDraftStatus.generating,
        current_title=proposal.title or target.title,
        current_pronouns=proposal.pronouns or target.pronouns,
        # Seed with target body — the worker will replace this with the merged
        # result, using proposal.body as the new content. If the worker fails
        # the GM still sees the target body unchanged (safe default).
        current_body=target.body or "",
        current_linked_session_id=proposal.linked_session_id or target.linked_session_id,
        requested_by=requested_by,
    )
    db.add(draft)
    await db.commit()
    await db.refresh(draft)

    _enqueue_llm_task(draft.id)
    return draft


async def iterate_draft(
    db: AsyncSession,
    draft: LoreEntryDraft,
    *,
    comments: str,
) -> LoreEntryDraft:
    """Send the current draft body back to the LLM with GM feedback."""
    if draft.status == LoreDraftStatus.generating:
        raise DraftNotReadyError("Draft is still generating — wait for it to finish")
    if not comments or not comments.strip():
        raise ValueError("Iteration requires non-empty comments")

    draft.status = LoreDraftStatus.generating
    draft.last_directive = comments.strip()
    draft.last_error = None
    draft.iteration_count = (draft.iteration_count or 0) + 1
    await db.commit()
    await db.refresh(draft)

    _enqueue_llm_task(draft.id)
    return draft


async def patch_draft(
    db: AsyncSession,
    draft: LoreEntryDraft,
    updates: dict[str, Any],
) -> LoreEntryDraft:
    """Apply GM-side inline edits to the draft fields. No LLM call."""
    allowed = {"current_title", "current_pronouns", "current_body"}
    for key, value in updates.items():
        if key not in allowed:
            continue
        if key == "current_title" and (not value or not str(value).strip()):
            raise ValueError("current_title cannot be empty")
        setattr(draft, key, value)
    await db.commit()
    await db.refresh(draft)
    return draft


async def approve_draft(
    db: AsyncSession,
    draft: LoreEntryDraft,
    *,
    editor_id: uuid.UUID | None,
) -> LoreEntry:
    """Persist the draft contents to the lore entry and delete the draft.

    Reuses ``update_lore_entry`` so the existing ``LoreEntryVersion`` snapshot
    logic runs unchanged. If the draft was created by approving a bot
    proposal, the proposal row is deleted in the same commit.
    """
    if draft.status != LoreDraftStatus.ready:
        raise DraftNotReadyError(
            f"Draft is {draft.status.value} — cannot approve until status is 'ready'"
        )

    from app.services import lore_service

    target = await db.get(LoreEntry, draft.lore_entry_id)
    if target is None:
        raise RuntimeError(f"Draft references missing lore entry {draft.lore_entry_id}")

    proposal_id = draft.source_proposal_id
    updates: dict[str, Any] = {
        "title": draft.current_title,
        "pronouns": draft.current_pronouns,
        "body": draft.current_body or "",
    }
    if draft.current_linked_session_id is not None:
        updates["linked_session_id"] = draft.current_linked_session_id

    updated = await lore_service.update_lore_entry(db, target, updates, editor_id=editor_id)

    # Delete the draft and the source proposal (if any) in the same transaction.
    await db.delete(draft)
    if proposal_id is not None:
        proposal = await db.get(LoreEntry, proposal_id)
        if proposal is not None and proposal.proposed_by_bot:
            await db.delete(proposal)
    await db.commit()

    refreshed = await lore_service.get_lore_entry(db, updated.id, updated.campaign_id)
    return refreshed or updated


async def discard_draft(db: AsyncSession, draft: LoreEntryDraft) -> None:
    """Delete a draft without persisting any changes. The source proposal (if any) is preserved."""
    await db.delete(draft)
    await db.commit()


def _enqueue_llm_task(draft_id: uuid.UUID) -> None:
    """Queue the Celery task that runs the LLM and updates the draft.

    Imported lazily to avoid a circular import at module load time
    (reminder_tasks imports services indirectly).
    """
    from app.tasks.reminder_tasks import generate_lore_entry_draft

    generate_lore_entry_draft.delay(str(draft_id))
