"""What the language model drafts for a wiki page, and merging pages.

Part of what was one file, ``campaigns.py`` (#1669). Mounted under
``/api/campaigns`` with the others.
"""

from datetime import datetime
from typing import Literal
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select as sel
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import ai_use
from app.auth.dependencies import require_gm
from app.auth.limits import AI
from app.database import get_db
from app.enqueue import enqueue
from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry
from app.models.user import User
from app.routers.campaign_common import require_llm
from app.routers.lore_common import (
    LoreDraftApproved,
    _lore_response,
    _page_reader,
    _text_error,
)
from app.services import lore_service, sheet_definitions_service, wiki_text


router = APIRouter()


# ── Wiki LLM drafts (rephrase / merge review pipeline) ─────────────────────────


class LoreDraftCreate(BaseModel):
    """Body for ``POST /lore/{entry_id}/drafts``.

    ``directives`` is the GM's optional one-shot intent for the rephrase pass
    (or, for the #130 flows, a level/role/tone cue).
    ``source_proposal_id`` is set by the proposal-merge flow only — when present,
    the draft seeds the LLM with the target's body + the proposal's body and
    runs the merge prompt instead of the rephrase prompt.
    ``mode`` selects the generation flow. ``expand_backstory``,
    ``generate_statblock`` and ``convert_stats`` are the one-click NPC/creature
    actions and are only valid on ``npc``/``creature`` entries. ``convert_stats``
    (#145) additionally requires the campaign to link a game system whose active
    schema covers the entry type.
    """

    directives: str | None = Field(default=None, max_length=2000)
    source_proposal_id: uuid.UUID | None = None
    mode: Literal[
        "rephrase",
        "merge",
        "expand_backstory",
        "generate_statblock",
        "convert_stats",
    ] = "rephrase"


class LoreDraftPatch(BaseModel):
    """Body for ``PATCH /lore/{entry_id}/drafts/{draft_id}`` — GM inline edits."""

    current_title: str | None = Field(default=None, max_length=200)
    current_pronouns: str | None = Field(default=None, max_length=100)
    current_body: str | None = Field(default=None, max_length=100000)
    # Edited staged stat-block rows (generate_statblock drafts) — lets the GM
    # tweak values and, crucially, flip each row's player-visibility in the
    # review UI before approving. Rows are re-normalised (visibility clamped,
    # defaulting to 'gm') by the service.
    #
    # For a player's suggestion the rows are matched to theirs by ``id``.
    current_sidebar_fields: list[dict] | None = None
    # A player's suggestion only: who sees each timeline row, and which stay.
    current_timeline_events: list[dict] | None = None
    # Edited staged stat envelope (#213) — lets the GM correct a proposed stat
    # VALUE before approving a generate_statblock / convert_stats draft. Only
    # ``values`` and ``visibility`` are honoured; ``system`` / ``schema_version``
    # are server-stamped by validation against the campaign's active schema. The
    # service ignores this for prose-only drafts (whose current_stats stays None).
    current_stats: dict | None = None


class LoreDraftIterate(BaseModel):
    """Body for ``POST /lore/.../drafts/{draft_id}/iterate``."""

    comments: str = Field(min_length=1, max_length=2000)


class LoreDraftResponse(BaseModel):
    id: uuid.UUID
    lore_entry_id: uuid.UUID
    source_proposal_id: uuid.UUID | None = None
    status: str
    mode: str
    current_title: str
    current_pronouns: str | None = None
    current_body: str
    current_linked_session_id: uuid.UUID | None = None
    # Proposed structured stat-block rows staged for review (generate_statblock
    # only; null for other modes). Each row carries its own per-row visibility.
    current_sidebar_fields: list[dict] | None = None
    # A player's suggestion only: the timeline rows as they wrote them.
    current_timeline_events: list[dict] | None = None
    # Proposed structured stat envelope staged for review (#142) — the
    # schema-targeted generate_statblock path; null for free-form / other modes.
    current_stats: dict | None = None
    # Review-only per-field provenance for the convert_stats flow (#145): a list
    # of {key, confidence, source}. Null for every other mode; NEVER persisted to
    # LoreEntry.stats.
    current_stats_notes: list[dict] | None = None
    iteration_count: int
    last_directive: str | None = None
    last_error: str | None = None
    requested_by: uuid.UUID | None = None
    requested_at: datetime
    updated_at: datetime
    # The page has been edited since the draft was written from it (#1648).
    page_changed_since: bool = False


def _draft_response(draft, entry: LoreEntry) -> LoreDraftResponse:
    from app.services import draft_service

    status_value = (
        draft.status.value if hasattr(draft.status, "value") else str(draft.status)
    )
    mode_value = draft.mode.value if hasattr(draft.mode, "value") else str(draft.mode)
    return LoreDraftResponse(
        id=draft.id,
        lore_entry_id=draft.lore_entry_id,
        source_proposal_id=draft.source_proposal_id,
        status=status_value,
        mode=mode_value,
        current_title=draft.current_title,
        current_pronouns=draft.current_pronouns,
        current_body=draft.current_body or "",
        current_linked_session_id=draft.current_linked_session_id,
        current_sidebar_fields=draft.current_sidebar_fields,
        current_timeline_events=draft.current_timeline_events,
        current_stats=draft.current_stats,
        current_stats_notes=draft.current_stats_notes,
        iteration_count=draft.iteration_count or 0,
        last_directive=draft.last_directive,
        last_error=draft.last_error,
        requested_by=draft.requested_by,
        requested_at=draft.requested_at,
        updated_at=draft.updated_at,
        page_changed_since=draft_service.page_changed_since(draft, entry),
    )


class LoreMergeCreate(BaseModel):
    """``POST /lore/{entry_id}/merge`` (IS-060)."""

    from_entry_id: uuid.UUID


@router.post(
    "/{campaign_id}/lore/{entry_id}/merge",
    response_model=LoreDraftResponse,
    status_code=status.HTTP_201_CREATED,
)
async def start_lore_merge(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    payload: LoreMergeCreate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreDraftResponse:
    """IS-060: "Merge or Keep both", from Wiki health. Starts a review draft
    that folds *from_entry_id*'s body into this page's; approving it
    (``POST .../drafts/{id}/approve``) also moves everything that points at
    it onto this page, and trashes it. 422 when the two can't be merged as
    they are (:func:`app.services.wiki_merge.merge_blocker`)."""
    from app.services import draft_service, wiki_merge

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )
    if payload.from_entry_id == entry_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A page can't be merged into itself.",
        )
    other = await lore_service.get_lore_entry(db, payload.from_entry_id, campaign_id)
    if other is None or other.proposed_by_bot:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )
    refused = await wiki_merge.merge_blocker(db, target=entry, source=other)
    if refused is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=refused
        )
    await ai_use.button(db, campaign_id, "wiki.draft", actor_id=current_user.id)
    try:
        draft = await draft_service.start_merge_draft(
            db, entry, other, requested_by=current_user.id
        )
    except draft_service.DraftAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return _draft_response(draft, entry)


class ConvertStatsQueueItem(BaseModel):
    """A lore entry eligible for the stat-conversion wizard (#145)."""

    id: uuid.UUID
    title: str
    entry_type: str


@router.get(
    "/{campaign_id}/wiki/convert-stats/queue",
    response_model=list[ConvertStatsQueueItem],
)
async def list_convert_stats_queue(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[ConvertStatsQueueItem]:
    """List NPC/creature entries eligible for LLM stat conversion (GM only, #145).

    An entry is eligible when: the campaign's creature sheet definition names
    draft fields (lane 11 PR 7: a linked system with a stat block of its own),
    and the entry has no block yet — no ``stats`` and no sheet (not already
    converted). Pending bot proposals and pages in the bin are excluded. Returns a light list
    (id, title, entry_type) ordered by title. Returns [] when there is nothing
    to convert into.
    """
    from app.models.lore_entry import LoreEntry, LoreType
    from app.models.sheet import CharacterSheet
    from app.services import sheet_drafts

    campaign = await db.get(Campaign, campaign_id)
    if await sheet_drafts.for_campaign(db, campaign) is None:
        return []
    covered = ["npc", "creature"]

    result = await db.execute(
        sel(LoreEntry)
        .where(
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.entry_type.in_([LoreType(t) for t in covered]),
            LoreEntry.stats.is_(None),
            LoreEntry.proposed_by_bot.is_(False),
            LoreEntry.deleted_at.is_(None),
            ~sel(CharacterSheet.id)
            .where(CharacterSheet.lore_entry_id == LoreEntry.id)
            .exists(),
        )
        .order_by(LoreEntry.title)
    )
    return [
        ConvertStatsQueueItem(
            id=e.id,
            title=e.title,
            entry_type=(
                e.entry_type.value
                if hasattr(e.entry_type, "value")
                else str(e.entry_type)
            ),
        )
        for e in result.scalars().all()
    ]


@router.post(
    "/{campaign_id}/lore/{entry_id}/drafts",
    response_model=LoreDraftResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[AI],
)
async def create_lore_draft(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    payload: LoreDraftCreate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreDraftResponse:
    """Start an LLM rephrase or merge draft for a lore entry (GM only).

    409 if a draft already exists for the entry — only one draft per entry.
    """
    from app.services import draft_service

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )
    if entry.proposed_by_bot:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This page is itself a waiting suggestion. Approve or discard it first.",
        )

    await ai_use.button(db, campaign_id, "wiki.draft", actor_id=current_user.id)
    try:
        if payload.mode in ("expand_backstory", "generate_statblock", "convert_stats"):
            # One-click NPC/creature flesh-out flows are gated to those types.
            entry_type_str = (
                entry.entry_type.value
                if hasattr(entry.entry_type, "value")
                else str(entry.entry_type)
            )
            if entry_type_str not in ("npc", "creature"):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        "Only NPC and creature pages have a backstory, stat block and stat conversion."
                    ),
                )
            if payload.mode == "expand_backstory":
                draft = await draft_service.start_expand_backstory_draft(
                    db,
                    entry,
                    directives=payload.directives,
                    requested_by=current_user.id,
                )
            elif payload.mode == "convert_stats":
                # The conversion wizard maps INTO the campaign's creature sheet
                # (lane 11 PR 7), so its definition must name draft fields.
                from app.services import sheet_drafts

                campaign = await db.get(Campaign, campaign_id)
                if await sheet_drafts.for_campaign(db, campaign) is None:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=(
                            f"Stat conversion needs this campaign to be linked to a game system with a stat block for “{entry_type_str}” pages."
                        ),
                    )
                draft = await draft_service.start_convert_stats_draft(
                    db,
                    entry,
                    directives=payload.directives,
                    requested_by=current_user.id,
                )
            else:
                draft = await draft_service.start_generate_statblock_draft(
                    db,
                    entry,
                    directives=payload.directives,
                    requested_by=current_user.id,
                )
        elif payload.source_proposal_id is not None:
            proposal = await lore_service.get_lore_entry(
                db, payload.source_proposal_id, campaign_id
            )
            if proposal is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Wayside Table can't find that suggestion. Check the link and try again.",
                )
            if not proposal.proposed_by_bot:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="That suggestion isn't one of the model's that is waiting for a GM.",
                )
            if proposal.proposed_for_entry_id != entry.id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="That suggestion isn't for this page.",
                )
            draft = await draft_service.start_merge_draft(
                db, entry, proposal, requested_by=current_user.id
            )
        else:
            draft = await draft_service.start_rephrase_draft(
                db, entry, directives=payload.directives, requested_by=current_user.id
            )
    except draft_service.DraftAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))

    return _draft_response(draft, entry)


class SheetDraftCreate(BaseModel):
    """Route #20's body (lane 11, §3.8)."""

    mode: Literal["generate_statblock"] = "generate_statblock"
    note: str | None = Field(default=None, max_length=2000)


@router.post(
    "/{campaign_id}/lore/{entry_id}/sheet/draft",
    response_model=LoreDraftResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[AI],
)
async def create_sheet_draft(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    payload: SheetDraftCreate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreDraftResponse:
    """Route #20 (IS-432; lane 11 PR 7): draft a person's or a creature's
    stat block with the campaign's model. The existing draft pipeline: the
    draft fills the creature definition's ``draft_fields``, waits in
    Suggested wiki updates, and approving it writes the page's **sheet**.
    422 for a page that has no creature sheet, or a campaign whose game has
    no stat block to draft (no linked system, or the generic sheet); 409 if
    the page already has a draft."""
    from app.services import draft_service, sheet_drafts

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None or entry.proposed_by_bot:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )
    entry_type = str(getattr(entry.entry_type, "value", entry.entry_type))
    if sheet_definitions_service.PAGE_KINDS.get(entry_type) != "creature":
        label = entry_type.replace("_", " ")
        article = "An" if label[:1] in "aeiou" else "A"
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{article} {label}'s stat block isn't drafted: "
            "a person or a creature's is.",
        )
    campaign = await db.get(Campaign, campaign_id)
    if await sheet_drafts.for_campaign(db, campaign) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="This campaign's game has no stat block to draft.",
        )
    await ai_use.button(db, campaign_id, "wiki.draft", actor_id=current_user.id)
    try:
        draft = await draft_service.start_generate_statblock_draft(
            db, entry, directives=payload.note, requested_by=current_user.id
        )
    except draft_service.DraftAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return _draft_response(draft, entry)


@router.get(
    "/{campaign_id}/lore/{entry_id}/draft",
    response_model=LoreDraftResponse,
)
async def get_lore_draft(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreDraftResponse:
    """Return the current draft for a lore entry, or 404 if there is none (GM only)."""
    from app.services import draft_service

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )

    draft = await draft_service.get_draft_for_entry(db, entry_id)
    if draft is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="This page has no draft."
        )
    return _draft_response(draft, entry)


@router.patch(
    "/{campaign_id}/lore/{entry_id}/drafts/{draft_id}",
    response_model=LoreDraftResponse,
)
async def patch_lore_draft(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    draft_id: uuid.UUID,
    payload: LoreDraftPatch,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreDraftResponse:
    """Apply GM inline edits to the draft (no LLM call)."""
    from app.services import draft_service

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )

    draft = await draft_service.get_draft(db, draft_id, entry_id)
    if draft is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that draft. Check the link and try again.",
        )

    updates = payload.model_dump(exclude_unset=True)
    try:
        updated = await draft_service.patch_draft(db, draft, updates)
    except draft_service.DraftNotReadyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return _draft_response(updated, entry)


@router.post(
    "/{campaign_id}/lore/{entry_id}/drafts/{draft_id}/iterate",
    response_model=LoreDraftResponse,
    dependencies=[AI],
)
async def iterate_lore_draft(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    draft_id: uuid.UUID,
    payload: LoreDraftIterate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreDraftResponse:
    """Send the current draft back to the LLM with GM feedback. Returns the draft in 'generating' state."""
    from app.services import draft_service

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )

    draft = await draft_service.get_draft(db, draft_id, entry_id)
    if draft is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that draft. Check the link and try again.",
        )

    await ai_use.button(db, campaign_id, "wiki.draft", actor_id=current_user.id)
    try:
        updated = await draft_service.iterate_draft(
            db, draft, comments=payload.comments
        )
    except draft_service.DraftNotReadyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return _draft_response(updated, entry)


@router.post(
    "/{campaign_id}/lore/{entry_id}/drafts/{draft_id}/approve",
    response_model=LoreDraftApproved,
)
async def approve_lore_draft(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    draft_id: uuid.UUID,
    if_version_id: uuid.UUID | None = None,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreDraftApproved:
    """Persist the draft to the lore entry as a new version, then delete the draft.

    ``if_version_id`` is the page's ``version_id`` as the GM reviewed it: 409 if
    the page has changed since then. Without it, 409 if the page has changed
    since the draft was written and accepting would replace that change.

    If the draft was created from a bot proposal, the proposal is also deleted
    in the same transaction. A draft that merges two pages is a 422 if they
    can't be merged as they are now; nothing is changed.
    """
    from app.services import draft_service, wiki_merge

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )

    draft = await draft_service.get_draft(db, draft_id, entry_id)
    if draft is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that draft. Check the link and try again.",
        )

    left_out: list[str] = []
    try:
        updated_entry = await draft_service.approve_draft(
            db,
            draft,
            editor_id=current_user.id,
            if_version_id=if_version_id,
            left_out=left_out,
        )
    except draft_service.StatsDontFitError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    except (draft_service.DraftNotReadyError, draft_service.PageChangedError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except wiki_merge.MergeRefused as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    except wiki_text.WikiTextError as exc:
        raise _text_error(exc) from None
    page = _lore_response(
        updated_entry, reader=await _page_reader(db, campaign_id, current_user.id)
    )
    return LoreDraftApproved(**page.model_dump(), stats_left_out=left_out)


@router.post(
    "/{campaign_id}/lore/{entry_id}/drafts/{draft_id}/reset",
    response_model=LoreDraftResponse,
)
async def reset_lore_draft(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    draft_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreDraftResponse:
    """Release a draft stuck generating, keeping the GM's work (#416).

    409 while the draft could still plausibly be running; the message says to
    wait. Discarding was previously the only exit and it deleted everything.
    """
    from app.services import draft_service

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )

    draft = await draft_service.get_draft(db, draft_id, entry_id)
    if draft is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that draft. Check the link and try again.",
        )

    try:
        updated = await draft_service.reset_stuck_draft(db, draft)
    except (draft_service.DraftNotReadyError, draft_service.DraftNotStaleError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return _draft_response(updated, entry)


@router.delete(
    "/{campaign_id}/lore/{entry_id}/drafts/{draft_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def discard_lore_draft(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    draft_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Discard a draft without persisting any changes."""
    from app.services import draft_service

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )

    draft = await draft_service.get_draft(db, draft_id, entry_id)
    if draft is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that draft. Check the link and try again.",
        )

    await draft_service.discard_draft(db, draft)


class LoreAppendDraftCreate(BaseModel):
    """Body for ``POST /lore/{entry_id}/append-draft`` (#141).

    The reusable "land a GM Workbench generator's text into an existing entry"
    action. ``text`` is pre-generated prose (e.g. a read-aloud description); the
    endpoint seeds a READY review draft whose body is the entry's current body
    plus this text, so it lands in the wiki draft review rail for GM approval —
    never auto-written to the entry.
    """

    text: str = Field(min_length=1, max_length=100000)


@router.post(
    "/{campaign_id}/lore/{entry_id}/append-draft",
    response_model=LoreDraftResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[AI],
)
async def create_lore_append_draft(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    payload: LoreAppendDraftCreate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreDraftResponse:
    """Append pre-generated text to a lore entry as a review draft (GM only, #141).

    Generic across GM Workbench generators: any tool's output text can be landed
    into an existing entry this way. Creates a ``ready`` draft (no LLM call)
    seeded with the entry's body + ``text``, reviewable/editable/approvable in
    ``WikiDraftReview``. 409 if a draft already exists for the entry.
    """
    from app.services import draft_service

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )
    if entry.proposed_by_bot:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This page is itself a waiting suggestion. Approve or discard it first.",
        )

    try:
        draft = await draft_service.start_append_draft(
            db, entry, appended_text=payload.text, requested_by=current_user.id
        )
    except draft_service.DraftAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))

    return _draft_response(draft, entry)


@router.post(
    "/{campaign_id}/lore/{entry_id}/regenerate-summary",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[AI],
)
async def regenerate_lore_summary(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Trigger an LLM summary regeneration for a lore entry (GM only)."""
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )
    from app.tasks.wiki_tasks import generate_lore_entry_summary

    await require_llm(db, campaign_id, "wiki.summary", current_user)
    await enqueue(generate_lore_entry_summary, str(entry_id))
    return {"status": "queued"}
