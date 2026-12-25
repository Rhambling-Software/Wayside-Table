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

**A draft is the table's view (lane 8).** The model never sees a block: a
draft is seeded with what everyone at the table reads of the page
(``wiki_text.TABLE_VIEWER``), the model's output is escaped so it can't open
a block, and approving merges the draft back with ``wiki_text.merge_edit``,
which puts every block where it was. The GM approving may add blocks of
their own in the review.
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.enqueue import off_loop
from app.models.lore_entry import LoreEntry
from app.models.lore_entry_draft import LoreDraftMode, LoreDraftStatus, LoreEntryDraft
from app.models.lore_entry_version import LoreEntryVersion
from app.services import wiki_text

log = logging.getLogger(__name__)


def _table_view(entry: LoreEntry | LoreEntryVersion) -> str:
    """What a draft starts from: the page as everyone at the table reads it."""
    return wiki_text.render_for(entry.body, wiki_text.TABLE_VIEWER)


class DraftAlreadyExistsError(Exception):
    """Raised when a draft is requested for an entry that already has one.

    Per design, only one draft may exist per entry at a time.
    """


class DraftNotReadyError(Exception):
    """Raised on operations (approve, iterate) that require status == ready."""


class StatsDontFitError(Exception):
    """A draft that is only a stat block no longer fits the page's sheet. It
    is kept."""

    def __init__(self, names: list[str]) -> None:
        said = ", ".join(names[:6]) + (" and more" if len(names) > 6 else "")
        super().__init__(
            f"This stat block no longer fits the page's sheet: {said}. The draft "
            "is still here. Change or clear those values, then approve it again."
        )


class PageChangedError(Exception):
    """Accepting the draft would put it in place of a change to the page that
    whoever is accepting it hasn't been shown. The message is for them."""

    def __init__(self) -> None:
        super().__init__(
            "Someone changed this page after the draft was written. Read the page "
            "as it is now, then accept the draft again."
        )


def page_changed_since(draft: LoreEntryDraft, entry: LoreEntry) -> bool:
    """Whether the page has been edited since the draft was written from it.
    False for a draft from before that was recorded: nothing says either way."""
    return (
        draft.base_version_id is not None and draft.base_version_id != entry.version_id
    )


async def _kept_since(
    db: AsyncSession, draft: LoreEntryDraft
) -> list[LoreEntryVersion]:
    """The page as it was before each edit made since the draft was started,
    oldest first: so the first is the page the draft was started from."""
    return list(
        await db.scalars(
            select(LoreEntryVersion)
            .where(
                LoreEntryVersion.lore_entry_id == draft.lore_entry_id,
                LoreEntryVersion.created_at >= draft.requested_at,
            )
            .order_by(LoreEntryVersion.created_at, LoreEntryVersion.id)
        )
    )


def _drop_unchanged(
    updates: dict[str, Any], draft: LoreEntryDraft, kept: list[LoreEntryVersion]
) -> None:
    """Take out of *updates* the name and pronouns the draft only copied from
    the page. Writing them back would undo a rename made in the meantime."""
    if any(version.title == draft.current_title for version in kept):
        updates.pop("title")
    if any(
        (version.pronouns or None) == (draft.current_pronouns or None)
        for version in kept
    ):
        updates.pop("pronouns")


async def get_draft_for_entry(
    db: AsyncSession, entry_id: uuid.UUID
) -> LoreEntryDraft | None:
    """Return the active GM draft for a lore entry, or None if there is none.
    A player's suggestion (lane 8 PR 2a) is not the entry's draft."""
    return await db.scalar(
        select(LoreEntryDraft).where(
            LoreEntryDraft.lore_entry_id == entry_id,
            LoreEntryDraft.suggested_by.is_(None),
        )
    )


# ── A player's suggestion (lane 8 PR 2a, IS-054) ─────────────────────────────


async def suggest_edit(
    db: AsyncSession,
    entry: LoreEntry,
    *,
    suggested_by: uuid.UUID,
    title: str,
    pronouns: str | None,
    text: str,
    sidebar_fields: list[dict] | None,
    timeline_events: list[dict] | None,
) -> LoreEntryDraft:
    """Keep a player's edit of *entry* as a suggestion, ready for a GM.

    *text* is the page **as the player reads it**, edited (already checked
    as theirs by the caller). A second suggestion from the same player for
    the same page replaces the first. The caller commits.
    """
    draft = await db.scalar(
        select(LoreEntryDraft).where(
            LoreEntryDraft.lore_entry_id == entry.id,
            LoreEntryDraft.suggested_by == suggested_by,
        )
    )
    if draft is None:
        draft = LoreEntryDraft(
            lore_entry_id=entry.id,
            suggested_by=suggested_by,
            requested_by=suggested_by,
            mode=LoreDraftMode.suggestion,
            status=LoreDraftStatus.ready,
            iteration_count=0,
        )
        db.add(draft)
    draft.current_title = title
    draft.current_pronouns = pronouns
    draft.current_body = text
    draft.current_linked_session_id = entry.linked_session_id
    draft.current_sidebar_fields = _with_chosen_audiences(
        sidebar_fields, entry.sidebar_fields, entry
    )
    draft.current_timeline_events = _with_chosen_audiences(
        timeline_events, entry.timeline_events, entry
    )
    draft.base_version_id = entry.version_id
    draft.last_error = None
    await db.flush()
    return draft


def _with_chosen_audiences(
    staged: list[dict] | None, page: list[dict] | None, entry: LoreEntry
) -> list[dict] | None:
    """*staged* with :data:`_AUDIENCE_CHOSEN` on each row whose audience the
    player chose: one that is new, or that the page gives another audience."""
    from app.services import wiki_audience

    if staged is None:
        return None
    now = {str(item["id"]): item for item in page or [] if item.get("id")}
    out = []
    for item in staged:
        found = now.get(str(item.get("id")))
        chosen = found is None or wiki_audience.item_audience(
            item, entry
        ) != wiki_audience.item_audience(found, entry)
        out.append({**item, _AUDIENCE_CHOSEN: True} if chosen else dict(item))
    return out


async def list_suggestions(
    db: AsyncSession, campaign_id: uuid.UUID
) -> list[tuple[LoreEntryDraft, LoreEntry]]:
    """Every pending suggestion in a campaign, oldest first, with its page."""
    rows = (
        await db.execute(
            select(LoreEntryDraft, LoreEntry)
            .join(LoreEntry, LoreEntry.id == LoreEntryDraft.lore_entry_id)
            .where(
                LoreEntry.campaign_id == campaign_id,
                LoreEntry.deleted_at.is_(None),
                LoreEntryDraft.suggested_by.is_not(None),
            )
            .order_by(LoreEntryDraft.updated_at, LoreEntryDraft.id)
        )
    ).all()
    return [(row[0], row[1]) for row in rows]


def is_suggestion(draft: LoreEntryDraft) -> bool:
    return draft.suggested_by is not None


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
        mode=LoreDraftMode.rephrase,
        current_title=entry.title,
        current_pronouns=entry.pronouns,
        current_body=_table_view(entry),
        current_linked_session_id=entry.linked_session_id,
        last_directive=(directives or None)
        if (directives and directives.strip())
        else None,
        requested_by=requested_by,
        base_version_id=entry.version_id,
    )
    db.add(draft)
    await db.commit()
    await db.refresh(draft)

    await off_loop(_enqueue_llm_task, draft.id)
    return draft


async def start_expand_backstory_draft(
    db: AsyncSession,
    entry: LoreEntry,
    *,
    directives: str | None,
    requested_by: uuid.UUID | None,
) -> LoreEntryDraft:
    """Create an ``expand_backstory`` draft for an NPC/creature entry.

    Seeds from the entry like a rephrase, but sets ``mode=expand_backstory`` so
    the worker runs the backstory-expansion generator (append-only: the LLM
    returns the existing body unchanged plus a clearly-delineated new section).
    The npc/creature gate lives in the router.
    """
    if await get_draft_for_entry(db, entry.id) is not None:
        raise DraftAlreadyExistsError(f"Entry {entry.id} already has a draft")

    draft = LoreEntryDraft(
        lore_entry_id=entry.id,
        source_proposal_id=None,
        status=LoreDraftStatus.generating,
        mode=LoreDraftMode.expand_backstory,
        current_title=entry.title,
        current_pronouns=entry.pronouns,
        current_body=_table_view(entry),
        current_linked_session_id=entry.linked_session_id,
        last_directive=(directives or None)
        if (directives and directives.strip())
        else None,
        requested_by=requested_by,
        base_version_id=entry.version_id,
    )
    db.add(draft)
    await db.commit()
    await db.refresh(draft)

    await off_loop(_enqueue_llm_task, draft.id)
    return draft


async def start_promote_draft(
    db: AsyncSession,
    entry: LoreEntry,
    *,
    source_text: str | None,
    requested_by: uuid.UUID | None,
) -> LoreEntryDraft:
    """Create a ``promote`` draft that cleans a shelf card into this entry (#247).

    Seeds from the entry like a rephrase, but sets ``mode=promote`` so the worker
    runs the promote generator (clean/merge the card's scratch content into a
    polished body). ``source_text`` is the card's derived text — the new material
    captured this session — carried to the worker via ``last_directive`` (empty
    for a pure clean-up pass, e.g. a lore card or a freshly created stub). The
    shelf-card resolution + stub creation live in ``shelf_service.promote_card``.
    """
    if await get_draft_for_entry(db, entry.id) is not None:
        raise DraftAlreadyExistsError(f"Entry {entry.id} already has a draft")

    draft = LoreEntryDraft(
        lore_entry_id=entry.id,
        source_proposal_id=None,
        status=LoreDraftStatus.generating,
        mode=LoreDraftMode.promote,
        current_title=entry.title,
        current_pronouns=entry.pronouns,
        current_body=_table_view(entry),
        current_linked_session_id=entry.linked_session_id,
        last_directive=source_text or None,
        requested_by=requested_by,
        base_version_id=entry.version_id,
    )
    db.add(draft)
    await db.commit()
    await db.refresh(draft)

    await off_loop(_enqueue_llm_task, draft.id)
    return draft


async def start_generate_statblock_draft(
    db: AsyncSession,
    entry: LoreEntry,
    *,
    directives: str | None,
    requested_by: uuid.UUID | None,
) -> LoreEntryDraft:
    """Create a ``generate_statblock`` draft for an NPC/creature entry.

    Seeds from the entry like a rephrase, but sets ``mode=generate_statblock``.
    The worker fills the campaign's creature sheet definition's ``draft_fields``
    (lane 11 PR 7) and stages them in ``current_stats``; approving writes the
    page's **sheet**. With no fields to target it falls back to #130's
    free-form markdown + gm rows. The npc/creature gate lives in the router.
    """
    if await get_draft_for_entry(db, entry.id) is not None:
        raise DraftAlreadyExistsError(f"Entry {entry.id} already has a draft")

    draft = LoreEntryDraft(
        lore_entry_id=entry.id,
        source_proposal_id=None,
        status=LoreDraftStatus.generating,
        mode=LoreDraftMode.generate_statblock,
        current_title=entry.title,
        current_pronouns=entry.pronouns,
        current_body=_table_view(entry),
        current_linked_session_id=entry.linked_session_id,
        last_directive=(directives or None)
        if (directives and directives.strip())
        else None,
        requested_by=requested_by,
        base_version_id=entry.version_id,
    )
    db.add(draft)
    await db.commit()
    await db.refresh(draft)

    await off_loop(_enqueue_llm_task, draft.id)
    return draft


async def start_convert_stats_draft(
    db: AsyncSession,
    entry: LoreEntry,
    *,
    directives: str | None = None,
    requested_by: uuid.UUID | None = None,
) -> LoreEntryDraft:
    """Create a ``convert_stats`` draft for an NPC/creature entry (#145).

    Unlike the other flesh-out flows, this mode does NOT rewrite prose or append
    rows: it maps the entry's EXISTING free-form data (body + loose
    ``sidebar_fields``) into the creature sheet's draft fields for review.
    So the draft is seeded with the entry's current title / pronouns / body
    UNCHANGED, and ``current_sidebar_fields`` stays None (the worker leaves it
    None too). On approve the values go into the page's sheet and
    sidebar_fields are left alone; the name and text change only if the review
    changed them. The npc/creature gate and
    the "campaign's stat block must have draft fields" gate live in the router.
    """
    if await get_draft_for_entry(db, entry.id) is not None:
        raise DraftAlreadyExistsError(f"Entry {entry.id} already has a draft")

    draft = LoreEntryDraft(
        lore_entry_id=entry.id,
        source_proposal_id=None,
        status=LoreDraftStatus.generating,
        mode=LoreDraftMode.convert_stats,
        current_title=entry.title,
        current_pronouns=entry.pronouns,
        # Prose is NOT rewritten by this mode — seed the body unchanged so approve
        # re-writes the identical value (append-only: stats only).
        current_body=_table_view(entry),
        current_linked_session_id=entry.linked_session_id,
        # This mode never proposes loose sidebar rows; it targets the structured
        # `stats` envelope only.
        current_sidebar_fields=None,
        last_directive=(directives or None)
        if (directives and directives.strip())
        else None,
        requested_by=requested_by,
        base_version_id=entry.version_id,
    )
    db.add(draft)
    await db.commit()
    await db.refresh(draft)

    await off_loop(_enqueue_llm_task, draft.id)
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

    from app.services import lore_service

    draft = LoreEntryDraft(
        lore_entry_id=target.id,
        source_proposal_id=proposal.id,
        status=LoreDraftStatus.generating,
        mode=LoreDraftMode.merge,
        # The title an approval writes back: never an unidentified item's
        # player title (#993).
        current_title=lore_service.title_to_write(target, proposal.title),
        current_pronouns=proposal.pronouns or target.pronouns,
        # Seed with target body — the worker will replace this with the merged
        # result, using proposal.body as the new content. If the worker fails
        # the GM still sees the target body unchanged (safe default).
        current_body=_table_view(target),
        current_linked_session_id=proposal.linked_session_id
        or target.linked_session_id,
        requested_by=requested_by,
        base_version_id=target.version_id,
    )
    db.add(draft)
    await db.commit()
    await db.refresh(draft)

    await off_loop(_enqueue_llm_task, draft.id)
    return draft


async def start_append_draft(
    db: AsyncSession,
    entry: LoreEntry,
    *,
    appended_text: str,
    requested_by: uuid.UUID | None,
) -> LoreEntryDraft:
    """Seed a READY draft appending pre-generated text to an entry's body (#141).

    The reusable "land a GM Workbench generator's text into an existing entry as
    a review draft" path. Unlike every other flow here it runs NO LLM call — the
    text is already in hand — so the draft is created directly in ``ready`` state
    with ``current_body = existing body + appended_text`` and lands straight in
    the wiki draft review rail (``WikiDraftReview``). Approve then persists it as
    a new ``LoreEntryVersion`` via the ordinary rephrase write path; the entry is
    NEVER auto-written. One draft per entry (409 via the router otherwise).

    ``mode`` is ``rephrase`` deliberately: it is the existing prose-body mode
    whose approve path writes exactly title/pronouns/body, which is what an
    append needs — and it avoids a new ``LoreDraftMode`` enum value (no
    migration). No worker is enqueued, so the ``rephrase`` generator never runs.
    """
    if await get_draft_for_entry(db, entry.id) is not None:
        raise DraftAlreadyExistsError(f"Entry {entry.id} already has a draft")

    existing = _table_view(entry).rstrip()
    # A generator's text: its ":::" lines are text, not blocks.
    appended = wiki_text.escape_markers(appended_text or "").strip()
    new_body = f"{existing}\n\n{appended}" if existing else appended

    draft = LoreEntryDraft(
        lore_entry_id=entry.id,
        source_proposal_id=None,
        status=LoreDraftStatus.ready,
        mode=LoreDraftMode.rephrase,
        current_title=entry.title,
        current_pronouns=entry.pronouns,
        current_body=new_body,
        current_linked_session_id=entry.linked_session_id,
        requested_by=requested_by,
        base_version_id=entry.version_id,
    )
    db.add(draft)
    await db.commit()
    await db.refresh(draft)
    # No _enqueue_llm_task: the text is pre-generated, so the draft is already
    # `ready` for GM review.
    return draft


async def iterate_draft(
    db: AsyncSession,
    draft: LoreEntryDraft,
    *,
    comments: str,
) -> LoreEntryDraft:
    """Send the current draft body back to the LLM with GM feedback."""
    if draft.status == LoreDraftStatus.generating:
        raise DraftNotReadyError(
            "Wayside Table is still writing this draft. Wait for it to finish."
        )
    if is_suggestion(draft):
        raise ValueError(
            "A player's suggestion isn't sent to the LLM. Change it, accept it, "
            "or discard it."
        )
    if not comments or not comments.strip():
        raise ValueError("Say what the model should change.")

    had_text = draft.status == LoreDraftStatus.ready
    draft.status = LoreDraftStatus.generating
    draft.last_directive = comments.strip()
    draft.last_error = None
    draft.iteration_count = (draft.iteration_count or 0) + 1
    await db.commit()
    await db.refresh(draft)

    await off_loop(_enqueue_llm_task, draft.id, had_text=had_text)
    return draft


async def patch_draft(
    db: AsyncSession,
    draft: LoreEntryDraft,
    updates: dict[str, Any],
) -> LoreEntryDraft:
    """Apply GM-side inline edits to the draft fields. No LLM call.

    Refused while the draft is being written, which would replace the edit
    (#1694).
    """
    if draft.status == LoreDraftStatus.generating:
        raise DraftNotReadyError(
            "Wayside Table is still writing this draft. Wait for it to finish."
        )
    allowed = {"current_title", "current_pronouns", "current_body"}
    for key, value in updates.items():
        if is_suggestion(draft) and key not in allowed:
            # What is published is what the GM chose, so a change that can't
            # be kept is refused rather than answered as if it were.
            if key not in _SUGGESTED_ITEMS:
                raise ValueError("A player's suggestion has no stats to change.")
            setattr(draft, key, _reviewed_items(key, getattr(draft, key), value))
            continue
        if key == "current_sidebar_fields":
            # Re-normalise edited stat-block rows: clamps each row's visibility
            # (defaulting to 'gm') so a GM's per-row player-visibility toggle
            # from the review UI persists safely before approval.
            draft.current_sidebar_fields = _staged_sidebar_rows(value)
            continue
        if key == "current_stats":
            # Inline stat-value editing during review (#213). Only meaningful for
            # the schema-targeted stat drafts; for prose-only drafts (rephrase /
            # merge / expand_backstory) current_stats stays None, so we simply
            # ignore the field rather than 400 — the simplest safe behaviour.
            mode_value = (
                draft.mode.value if hasattr(draft.mode, "value") else str(draft.mode)
            )
            if mode_value not in ("generate_statblock", "convert_stats"):
                continue
            draft.current_stats = await _validate_staged_stats(db, draft, value)
            continue
        if key not in allowed:
            continue
        if key == "current_title" and (not value or not str(value).strip()):
            raise ValueError("A page needs a title.")
        setattr(draft, key, value)
    await db.commit()
    await db.refresh(draft)
    return draft


async def _validate_staged_stats(
    db: AsyncSession, draft: LoreEntryDraft, value: dict | None
) -> dict | None:
    """Validate + normalize a GM-edited stat envelope for a stat draft (#213).

    Loads the draft's lore entry and its campaign (eager-loading the linked game
    system) and validates ``value``'s ``values`` / ``visibility`` against the
    campaign's active schema for the entry type, mirroring the create/approve
    paths. Only ``values`` / ``visibility`` are honoured — ``system`` and
    ``schema_version`` are server-stamped. Raises ``ValueError`` (which the
    router translates to HTTP 400) if the edited values no longer validate.
    """
    from sqlalchemy.orm import selectinload

    from app.models.campaign import Campaign
    from app.services import game_system_service

    entry = await db.get(LoreEntry, draft.lore_entry_id)
    if entry is None:
        raise ValueError("This draft is for a page that no longer exists.")
    campaign = await db.scalar(
        select(Campaign)
        .options(selectinload(Campaign.game_system_ref))
        .where(Campaign.id == entry.campaign_id)
    )
    if campaign is None:
        raise ValueError("This draft's campaign no longer exists")

    from app.services import sheet_drafts

    staged = value or {}
    # Lane 11 PR 7: a draft staged for the page's sheet is checked against the
    # definition it was made for; one staged before the upgrade (legacy keys)
    # keeps the legacy check (the compat shim writes it at approval).
    if sheet_drafts.is_staged(draft.current_stats):
        target = await sheet_drafts.for_staged(db, draft.current_stats)
        if target is None:
            raise ValueError("This draft's stat block no longer exists")
        return sheet_drafts.clean_staged(target, staged)
    return await game_system_service.validate_entry_stats(
        db,
        campaign,
        entry.entry_type,
        {
            "values": staged.get("values") or {},
            "visibility": staged.get("visibility") or "gm",
        },
    )


async def approve_draft(
    db: AsyncSession,
    draft: LoreEntryDraft,
    *,
    editor_id: uuid.UUID | None,
    if_version_id: uuid.UUID | None = None,
    left_out: list[str] | None = None,
) -> LoreEntry:
    """Persist the draft contents to the lore entry and delete the draft.

    *if_version_id* is the page's version the GM had in front of them.
    ``PageChangedError`` is raised when the page has moved on from it, and when
    it isn't given and the draft would replace an edit made since the draft was
    written (#1648).

    Reuses ``update_lore_entry`` so the existing ``LoreEntryVersion`` snapshot
    logic runs unchanged, and commits the page. The draft, and the bot proposal
    it was created from, are deleted in a second commit. If it merges two live
    pages, the text, the merge (the other page is folded in and trashed) and the
    deletion are one commit, or ``wiki_merge.MergeRefused`` is raised and
    nothing has changed.

    The names of the stat block's values that no longer fit the page's sheet
    are added to *left_out*. When the draft holds nothing but the block,
    ``StatsDontFitError`` is raised instead and the draft is kept (#1710).
    """
    if draft.status != LoreDraftStatus.ready:
        raise DraftNotReadyError(
            f"Draft is {draft.status.value} — cannot approve until status is 'ready'"
        )

    from app.services import lore_service

    # Locked, and read past what this session holds: what is compared below is
    # what is written over.
    target = await db.scalar(
        select(LoreEntry)
        .where(LoreEntry.id == draft.lore_entry_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if target is None:
        raise RuntimeError(
            f"The page this draft is for no longer exists: {draft.lore_entry_id}"
        )
    if if_version_id is not None and if_version_id != target.version_id:
        raise PageChangedError
    if is_suggestion(draft):
        return await _accept_suggestion(db, draft, target)

    from app.services import wiki_merge
    from app.services.audience_service import load_roster

    proposal = (
        await db.get(LoreEntry, draft.source_proposal_id)
        if draft.source_proposal_id is not None
        else None
    )
    # IS-060, from Wiki health's "Merge or Keep both": not a bot's duplicate
    # proposal but a GM merging two real pages. Asked before anything is
    # written, so a refusal leaves both pages as they were.
    merging = proposal is not None and not proposal.proposed_by_bot
    if merging:
        refused = await wiki_merge.merge_blocker(db, target=target, source=proposal)
        if refused is not None:
            raise wiki_merge.MergeRefused(refused)

    # The draft is the table's view; every block the table can't read goes
    # back where it was, and a block the GM wrote in the review is checked
    # as the GM's (a WikiTextError is the router's 422).
    roster = await load_roster(db, target.campaign_id)
    kept = await _kept_since(db, draft)
    if any(_table_view(version) == draft.current_body for version in kept):
        # The draft leaves the text alone (a stat block, say): so does accepting it.
        body = target.body
    else:
        body = wiki_text.merge_edit(
            target.body,
            draft.current_body or "",
            wiki_text.TABLE_VIEWER,
            roster,
            writer=wiki_text.GM_VIEWER,
        )
    updates: dict[str, Any] = {
        "title": draft.current_title,
        "pronouns": draft.current_pronouns,
        "body": body,
    }
    _drop_unchanged(updates, draft, kept)
    if if_version_id is None and (
        page_changed_since(draft, target)
        if draft.base_version_id is not None
        else bool(kept)
    ):
        replaces = any(
            (getattr(target, field) or None) != (value or None)
            for field, value in updates.items()
        )
        if replaces:
            raise PageChangedError
    # Only a merge brings a session link of its own; any other draft copied the
    # page's.
    if proposal is not None and proposal.linked_session_id is not None:
        updates["linked_session_id"] = draft.current_linked_session_id

    # Stat-block drafts stage structured rows for the infobox. On approve we
    # APPEND them to the entry's existing sidebar_fields (never dropping the
    # GM's existing rows). Each row's visibility defaults to 'gm' and is clamped
    # to the valid set. Approve is GM-only, so no player-visibility gate applies.
    staged_rows = _staged_sidebar_rows(draft.current_sidebar_fields)
    if staged_rows:
        updates["sidebar_fields"] = list(target.sidebar_fields or []) + staged_rows

    # A draft that is only a stat block: one that no longer fits is refused
    # with the draft still there (#1710).
    only_stats = (
        bool(draft.current_stats)
        and proposal is None
        and all(
            (getattr(target, field) or None) == (value or None)
            for field, value in updates.items()
        )
    )
    # A merge's text and everything it moves are saved together or not at all
    # (#1594), so the text waits for the commit below.
    body_changed = body != target.body
    if only_stats:
        async with db.begin_nested():
            updated = await lore_service.update_lore_entry(
                db, target, updates, editor_id=editor_id, commit=False
            )
            missed = await _write_staged_stats(
                db, updated, draft.current_stats, editor_id, strict=True
            )
            if missed:  # nothing is written
                raise StatsDontFitError(missed)
    else:
        updated = await lore_service.update_lore_entry(
            db, target, updates, editor_id=editor_id, commit=not merging
        )

    # Stat-block drafts (#142, #145) also stage the block's values. Since lane
    # 11 PR 7 they are written into the page's **sheet** (made if there is
    # none), never raw into ``stats``. They are checked again first — the
    # definition may have changed since generation — and the ones that no
    # longer fit are left out and named to the GM; the rest of the draft still
    # applies.
    if draft.current_stats and not only_stats:
        missed = await _write_staged_stats(db, updated, draft.current_stats, editor_id)
        if left_out is not None:
            left_out.extend(missed)

    # Delete the draft and the source proposal (if any) together.
    await db.delete(draft)
    if merging:
        # Everything that points at `proposal` moves onto `updated`, and it is
        # trashed (lane 8 PR 2b).
        await wiki_merge.merge_pages(
            db, target=updated, source=proposal, actor_id=editor_id
        )
    elif proposal is not None:
        await db.delete(proposal)
    await db.commit()
    if merging:
        if body_changed:
            await lore_service.enqueue_lore_entry_summary(updated)
        # What the merge added is not in the lists this page was loaded with.
        db.expire(updated, ["aliases", "owners", "session_appearances"])

    refreshed = await lore_service.get_lore_entry(db, updated.id, updated.campaign_id)
    return refreshed or updated


async def _write_staged_stats(
    db: AsyncSession,
    target: LoreEntry,
    staged: dict,
    editor_id: uuid.UUID | None,
    *,
    strict: bool = False,
) -> list[str]:
    """An approved draft's staged block, into the page's sheet (see
    :func:`approve_draft`). A draft staged before the upgrade holds legacy
    keys and goes through the compat shim. Returns the names of the values
    that don't fit; *strict*, nothing is written when there are any."""
    from sqlalchemy.orm import selectinload

    from app.models.campaign import Campaign
    from app.models.user import User
    from app.services import game_system_service, sheet_drafts, sheet_service

    campaign = await db.scalar(
        select(Campaign)
        .options(selectinload(Campaign.game_system_ref))
        .where(Campaign.id == target.campaign_id)
    )
    user = await db.get(User, editor_id) if editor_id is not None else None
    if campaign is None or user is None:
        log.warning(
            "approve_draft: no campaign or approver for entry %s; skipping stats write",
            target.id,
        )
        return []
    values = staged.get("values") or {}
    labels = staged.get("labels") or {}
    left: list[str] = []
    try:
        if sheet_drafts.is_staged(staged):
            await sheet_service.write_draft_values(
                db,
                campaign,
                target,
                user,
                values,
                visibility=staged.get("visibility") or "gm",
                left_out=None if strict else left,
            )
            return [str(labels.get(path) or path) for path in left]
        envelope = await game_system_service.validate_entry_stats(
            db,
            campaign,
            target.entry_type,
            {
                "values": staged.get("values") or {},
                "visibility": staged.get("visibility") or "gm",
            },
        )
        if envelope is not None:
            await sheet_service.write_legacy_stats(db, campaign, target, user, envelope)
    except (ValueError, sheet_service.SheetError) as exc:
        log.warning(
            "approve_draft: staged stats for entry %s no longer fit, "
            "skipping stats write: %s",
            target.id,
            getattr(exc, "detail", exc),
        )
        bad = [str(e.get("path")) for e in getattr(exc, "errors", None) or []]
        named = [
            v
            for v in values
            if any(p == v or p.startswith((f"{v}.", f"{v}[")) for p in bad)
        ]
        return [str(labels.get(path) or path) for path in named or values]
    return []


async def _accept_suggestion(
    db: AsyncSession, draft: LoreEntryDraft, target: LoreEntry
) -> LoreEntry:
    """A GM accepts a player's suggestion: it is merged into the page **as
    that player**, so every block they couldn't see stays exactly as the page
    has it now — including anything a GM wrote after the suggestion was made.
    A block the GM added while reviewing is checked as the GM's."""
    from app.services import lore_service, wiki_audience
    from app.services.audience_service import load_roster

    roster = await load_roster(db, target.campaign_id)
    writer = roster.viewer(draft.suggested_by)
    if not writer.is_member:
        raise DraftNotReadyError(
            "Whoever suggested this has left the campaign, so it can't be merged "
            "as theirs. Copy what you want into the page, then discard it."
        )
    target = await lore_service.get_lore_entry(db, target.id, target.campaign_id)
    body = wiki_text.merge_edit(
        target.body,
        draft.current_body or "",
        writer,
        roster,
        writer=wiki_text.GM_VIEWER,
    )
    updates: dict[str, Any] = {
        "title": draft.current_title,
        "pronouns": draft.current_pronouns,
        "body": body,
    }
    _drop_unchanged(updates, draft, await _kept_since(db, draft))
    for field, staged in (
        ("sidebar_fields", draft.current_sidebar_fields),
        ("timeline_events", draft.current_timeline_events),
    ):
        if staged is None:
            continue
        hidden = [
            item
            for item in (getattr(target, field) or [])
            if not wiki_audience.item_visible(writer, item, target)
        ]
        # One the GM has hidden from them since they suggested it stays as the
        # page has it: their copy would publish it again.
        hidden_ids = {str(item["id"]) for item in hidden if item.get("id")}
        on_page = {
            str(item["id"]): item
            for item in (getattr(target, field) or [])
            if item.get("id")
        }
        updates[field] = [
            _published_item(item, on_page.get(str(item.get("id"))))
            for item in staged
            if str(item.get("id")) not in hidden_ids
        ] + hidden
    updated = await lore_service.update_lore_entry(
        db, target, updates, editor_id=draft.suggested_by
    )
    await db.delete(draft)
    await db.commit()
    refreshed = await lore_service.get_lore_entry(db, updated.id, updated.campaign_id)
    return refreshed or updated


def _published_item(item: dict, on_page: dict | None) -> dict:
    """A suggested row as the page gets it. Unless the player or the GM chose
    who sees it, that is whoever the page says **now**: it may have been
    narrowed since the suggestion was made."""
    out = {
        k: v
        for k, v in item.items()
        if k not in (_SUGGESTED_AUDIENCE, _AUDIENCE_CHOSEN)
    }
    if on_page is not None and not item.get(_AUDIENCE_CHOSEN):
        for key in ("audience", "visibility"):
            out.pop(key, None)
            if key in on_page:
                out[key] = on_page[key]
    return out


# How long a draft may sit in `generating` before a GM is allowed to declare it
# stuck. Draft generation is a single LLM call, not the multi-pass extraction
# the lore pipeline runs, so a quarter of an hour is already far outside the
# normal range. The hourly watchdog (#398) reaches it eventually regardless;
# this exists so a GM does not have to wait out that window.
DRAFT_STALE_AFTER = timedelta(minutes=15)


class DraftNotStaleError(Exception):
    """Raised when a reset is attempted on a draft that may still be running."""


async def reset_stuck_draft(db: AsyncSession, draft: LoreEntryDraft) -> LoreEntryDraft:
    """Release a draft stranded in `generating`, keeping every edit (#416).

    A worker killed mid-generation left the draft at `generating` forever.
    ``iterate_draft`` refuses to touch a generating draft and only one draft may
    exist per entry, so the single available exit was ``discard_draft`` — which
    deletes the row outright, taking the GM's inline edits, their accumulated
    iterations and the LLM output with it. Trading away a session's worth of
    work to unstick a status field is not a recovery path.

    This moves the draft to `failed` and changes nothing else, which is enough:
    from there the GM can iterate on what is there or discard it, by choice
    rather than by force. Approving takes a draft that is ready.

    Guarded by ``DRAFT_STALE_AFTER`` so a GM cannot derail a run that is merely
    slow. ``updated_at`` is a safe clock here precisely because nothing writes
    to a draft while it generates, so it still holds the moment the run began.
    """
    if draft.status != LoreDraftStatus.generating:
        raise DraftNotReadyError("Only a draft stuck generating can be reset")

    started = draft.updated_at
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - started < DRAFT_STALE_AFTER:
        raise DraftNotStaleError(
            "Wayside Table may still be writing this draft. Give it a few more minutes."
        )

    draft.status = LoreDraftStatus.failed
    draft.last_error = (
        "Generation did not finish — the worker was lost. Your edits are intact; "
        "iterate to try again."
    )
    await db.commit()
    await db.refresh(draft)
    return draft


async def discard_draft(db: AsyncSession, draft: LoreEntryDraft) -> None:
    """Delete a draft without persisting any changes. The source proposal (if any) is preserved."""
    await db.delete(draft)
    await db.commit()


_VALID_STRUCTURED_VISIBILITY = {"public", "gm", "player_private"}


# A suggestion's structured items, each with the text a GM may change in review
# and the longest it may be.
_SUGGESTED_ITEMS: dict[str, dict[str, int]] = {
    "current_sidebar_fields": {"label": 80, "value": 300},
    "current_timeline_events": {},
}
# Kept on a staged item whose audience the GM has changed, so they can put the
# player's own choice back. Never written to the page.
_SUGGESTED_AUDIENCE = "suggested_audience"
# On a staged item whose audience the player or the GM chose, rather than left
# as the page had it. Never written to the page.
_AUDIENCE_CHOSEN = "audience_chosen"


def _reviewed_items(
    key: str, staged: list[dict] | None, rows: list[dict] | None
) -> list[dict] | None:
    """A suggestion's facts or timeline rows as the GM left them in review.

    *rows* is the whole list. A row is matched to the player's by ``id`` and
    keeps everything the review doesn't show; one left out is removed; a fact
    with no ``id`` is the GM's own. A row's ``audience`` is the player's
    choice, sent back unchanged; without it, ``visibility`` is who the GM chose.
    Raises ``ValueError`` for anything that can't be kept as sent.
    """
    if staged is None or rows is None:
        if staged is None and not rows:
            return None
        raise ValueError(
            "This suggestion's facts and timeline have changed. Reload it and try again."
        )
    limits = _SUGGESTED_ITEMS[key]
    theirs = {str(item.get("id")): item for item in staged}
    out: list[dict] = []
    for row in rows:
        words = {name: str(row.get(name) or "").strip() for name in limits}
        row_id = row.get("id")
        if row_id is None:
            if not limits:
                raise ValueError("A review can't add a timeline event.")
            if not any(words.values()):
                continue  # A row added and not filled in yet.
            item: dict[str, Any] = {"id": str(uuid.uuid4())}
        else:
            found = theirs.pop(str(row_id), None)
            if found is None:
                raise ValueError(
                    "This suggestion has changed. Reload it and try again."
                )
            item = dict(found)
        if not all(words.values()):
            raise ValueError("Each fact needs a name and a value.")
        for name, longest in limits.items():
            if len(words[name]) > longest:
                raise ValueError(f"A fact's {name} can be {longest} characters long.")
        item.update(words)
        before = (item.get("audience"), item.get("visibility"))

        chosen = item.get(_SUGGESTED_AUDIENCE) or item.get("audience")
        if row.get("audience") is not None:
            if row["audience"] != chosen:
                raise ValueError("Choose who sees it from the list.")
            item["audience"] = chosen
            item.pop("visibility", None)
            item.pop(_SUGGESTED_AUDIENCE, None)
        else:
            visibility = row.get("visibility")
            if visibility not in _VALID_STRUCTURED_VISIBILITY:
                raise ValueError("Choose who sees it from the list.")
            if chosen is not None:
                item[_SUGGESTED_AUDIENCE] = chosen
            item.pop("audience", None)
            item["visibility"] = visibility
        if row_id is None or before != (item.get("audience"), item.get("visibility")):
            item[_AUDIENCE_CHOSEN] = True
        out.append(item)
    return out


def _staged_sidebar_rows(rows: list[dict] | None) -> list[dict]:
    """Normalise staged stat-block rows into {label, value, visibility} dicts.

    Skips malformed rows. Visibility defaults to 'gm' (generated stat rows are
    hidden from players by default) and is clamped to the valid set.
    """
    cleaned: list[dict] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        label = row.get("label")
        if not isinstance(label, str) or not label.strip():
            continue
        value = row.get("value")
        visibility = row.get("visibility") or "gm"
        if visibility not in _VALID_STRUCTURED_VISIBILITY:
            visibility = "gm"
        cleaned.append(
            {
                "label": label.strip(),
                "value": "" if value is None else str(value),
                "visibility": visibility,
            }
        )
    return cleaned


def _enqueue_llm_task(draft_id: uuid.UUID, *, had_text: bool = False) -> None:
    """Queue the Celery task that runs the LLM and updates the draft.

    *had_text*: the draft was ready before this round, so a round that fails
    leaves it ready with the text it had (#1695).

    Blocking (a Celery publish): from async code, go through ``off_loop``.

    Imported lazily to avoid a circular import at module load time
    (the tasks import services indirectly).
    """
    from app.tasks.wiki_tasks import generate_lore_entry_draft

    if had_text:
        generate_lore_entry_draft.delay(str(draft_id), had_text=True)
    else:
        generate_lore_entry_draft.delay(str(draft_id))
