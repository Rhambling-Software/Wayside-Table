"""Milestones, the timeline, the storyline, arcs, beat notes and quotes.

Part of what was one file, ``campaigns.py`` (#1669). Mounted under
``/api/campaigns`` with the others.
"""

from datetime import datetime, timezone
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select as sel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_campaign_member, require_gm
from app.auth.limits import AI
from app.concurrency import require_unmodified_since
from app.database import get_db
from app.enqueue import enqueue, off_loop
from app.models.campaign import Campaign, MemberRole
from app.models.session import Session
from app.models.user import User
from app.pagination import Pagination, pagination
from app.routers.campaign_common import (
    _member_role,
    _validate_session_in_campaign,
    require_llm,
)
from app.schemas.checks import INT_MAX, never_null
from app.schemas.highlight import CampaignQuoteResponse
from app.schemas.planning import ArcOrderBody
from app.schemas.timeline import MILESTONE_MARKS, TIMELINE_KINDS, TimelineEntry
from app.schemas.visible_link import VisibleLink
from app.services import (
    milestone_service,
    planning_service,
    prep_service,
    timeline_service,
    wiki_links,
)


# ── Milestone schemas (inline) ─────────────────────────────────────────────────


def _validate_milestone_icon(value: str | None) -> str | None:
    """Reject a mark the timeline has no glyph for (#729, lane 3).

    A milestone is a line on the timeline (``IS-359``) and its icon is the
    glyph that line is drawn with — one of eight. The column has always been
    free text, so until now a milestone could be written with a mark the page
    cannot draw, and the fault would show up on the timeline rather than on the
    form that caused it. Rows written before this are left alone and read back
    with no mark at all.
    """
    if value is None:
        return None
    icon = value.strip()
    if not icon:
        return None
    if icon not in MILESTONE_MARKS:
        raise ValueError("icon must be one of: " + ", ".join(sorted(MILESTONE_MARKS)))
    return icon


class MilestoneCreate(BaseModel):
    title: str = Field(max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    session_id: uuid.UUID | None = None
    milestone_date: datetime | None = None
    icon: str | None = Field(default=None, max_length=100)

    _check_icon = field_validator("icon")(_validate_milestone_icon)


class MilestoneUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    session_id: uuid.UUID | None = None
    milestone_date: datetime | None = None
    icon: str | None = Field(default=None, max_length=100)

    _given = never_null("title")
    _check_icon = field_validator("icon")(_validate_milestone_icon)


class MilestoneResponse(BaseModel):
    id: uuid.UUID | str
    campaign_id: uuid.UUID
    title: str
    description: str | None
    session_id: uuid.UUID | None
    created_by: uuid.UUID | None
    created_at: datetime
    milestone_date: datetime | None
    icon: str | None = None
    generated: bool = False
    source_npc_id: uuid.UUID | None = None
    model_config = {"from_attributes": True}


router = APIRouter()


# ── Milestones ─────────────────────────────────────────────────────────────────


@router.get("/{campaign_id}/milestones", response_model=list[MilestoneResponse])
async def list_milestones(
    campaign_id: uuid.UUID,
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[MilestoneResponse]:
    """Return all milestones for a campaign (any member)."""
    milestones = await milestone_service.list_milestones(db, campaign_id)
    results: list[MilestoneResponse] = [
        MilestoneResponse.model_validate(m) for m in milestones
    ]

    # Append generated reappearance entries for NPCs that appear in more than
    # one session. The synthesis itself is `milestone_service.list_reappearances`
    # (#729) — the campaign timeline lists the same generated milestones and
    # must not re-derive them.
    #
    # `id` is the *session's* id here, not a primary key, which is why
    # `MilestoneResponse.id` is `UUID | str`. It is kept as it was so this
    # endpoint's answer does not change; the timeline hands back a synthetic id
    # instead, because an id that cannot be written back to should not look
    # like one that can.
    for reappearance in await milestone_service.list_reappearances(db, campaign_id):
        results.append(
            MilestoneResponse(
                id=str(reappearance.session_id),
                campaign_id=campaign_id,
                title=f"{reappearance.npc_name} reappeared",
                description=None,
                session_id=reappearance.session_id,
                created_by=None,
                created_at=datetime.now(timezone.utc),
                milestone_date=None,
                generated=True,
                source_npc_id=reappearance.npc_id,
            )
        )

    return results


@router.post(
    "/{campaign_id}/milestones",
    response_model=MilestoneResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_milestone(
    campaign_id: uuid.UUID,
    data: MilestoneCreate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MilestoneResponse:
    """Create a new milestone (GM only)."""
    await _validate_session_in_campaign(db, campaign_id, data.session_id)
    milestone = await milestone_service.create_milestone(
        db,
        campaign_id=campaign_id,
        creator_id=current_user.id,
        title=data.title,
        description=data.description,
        session_id=data.session_id,
        milestone_date=data.milestone_date,
        icon=data.icon,
    )
    return MilestoneResponse.model_validate(milestone)


@router.patch(
    "/{campaign_id}/milestones/{milestone_id}", response_model=MilestoneResponse
)
async def update_milestone(
    campaign_id: uuid.UUID,
    milestone_id: uuid.UUID,
    data: MilestoneUpdate,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MilestoneResponse:
    """Update a milestone (GM only)."""
    from app.models.milestone import Milestone
    from sqlalchemy import select as sel

    milestone = await db.scalar(
        sel(Milestone).where(
            Milestone.id == milestone_id,
            Milestone.campaign_id == campaign_id,
        )
    )
    if milestone is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that milestone. Check the link and try again.",
        )
    updates = data.model_dump(exclude_unset=True)
    if not updates:
        return MilestoneResponse.model_validate(milestone)
    await _validate_session_in_campaign(db, campaign_id, updates.get("session_id"))
    updated = await milestone_service.update_milestone(db, milestone, updates)
    return MilestoneResponse.model_validate(updated)


@router.delete(
    "/{campaign_id}/milestones/{milestone_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_milestone(
    campaign_id: uuid.UUID,
    milestone_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Delete a milestone (GM only)."""
    from app.models.milestone import Milestone
    from sqlalchemy import select as sel

    milestone = await db.scalar(
        sel(Milestone).where(
            Milestone.id == milestone_id,
            Milestone.campaign_id == campaign_id,
        )
    )
    if milestone is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that milestone. Check the link and try again.",
        )
    await milestone_service.delete_milestone(db, milestone)


# ── The timeline (#729, CAMP-6) ────────────────────────────────────────────────


@router.get("/{campaign_id}/timeline", response_model=list[TimelineEntry])
async def get_timeline(
    campaign_id: uuid.UUID,
    kinds: str | None = Query(
        default=None, description="Comma-separated: session,milestone,wiki"
    ),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[TimelineEntry]:
    """The campaign's sessions, milestones and wiki events as one list (D47).

    Newest first. ``?kinds=`` narrows it, in the same comma-separated shape as
    ``search-all``'s, and rejects an unknown kind the same way rather than
    quietly returning everything — a filter that silently does nothing is worse
    than one that says it cannot.

    Read by every member, which is why the wiki's events are filtered here, by
    the reader: a ``gm`` event must not reach a player. See
    ``timeline_service``.
    """
    wanted = TIMELINE_KINDS
    if kinds:
        asked = {k.strip() for k in kinds.split(",") if k.strip()}
        unknown = asked - set(TIMELINE_KINDS)
        if unknown:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"“{sorted(unknown)[0]}” isn't a kind of thing on the timeline.",
            )
        wanted = tuple(k for k in TIMELINE_KINDS if k in asked)

    role = await _member_role(db, campaign_id, current_user.id)
    return await timeline_service.get_timeline(
        db,
        campaign_id,
        viewer_user_id=current_user.id,
        is_gm=role == MemberRole.gm,
        kinds=wanted,
    )


# ── Campaign storyline ──────────────────────────────────────────────────────────


class StorylineResponse(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    body: str | None
    last_updated_session_id: uuid.UUID | None
    generated_at: datetime | None
    # Non-null once a GM has edited by hand (#400), which pauses the automatic
    # per-session rebuild. Exposed so the UI can say so rather than leaving the
    # GM to wonder why their storyline stopped updating itself.
    manually_edited_at: datetime | None = None
    updated_at: datetime
    # The wiki links in ``body`` that THIS reader may open (D296, #1135).
    body_links: list[VisibleLink] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class StorylineUpdate(BaseModel):
    body: str | None = None


@router.get("/{campaign_id}/storyline", response_model=StorylineResponse)
async def get_storyline(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> StorylineResponse:
    """Return the campaign storyline (all members)."""
    from sqlalchemy import select as sel
    from app.models.campaign_storyline import CampaignStoryline

    storyline = await db.scalar(
        sel(CampaignStoryline).where(CampaignStoryline.campaign_id == campaign_id)
    )
    if storyline is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No storyline yet."
        )
    out = StorylineResponse.model_validate(storyline)
    out.body_links = [
        VisibleLink(**row)
        for row in await wiki_links.visible_links_for_user(
            db, campaign_id, current_user.id, storyline.body
        )
    ]
    return out


@router.patch("/{campaign_id}/storyline", response_model=StorylineResponse)
async def patch_storyline(
    campaign_id: uuid.UUID,
    body: StorylineUpdate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> StorylineResponse:
    """GM manual edit of the storyline body.

    Marks the storyline as hand-authored (#400), which stops the per-session
    rebuild from overwriting it. Before this, the automatic rebuild fired on
    every transcription in the campaign and replaced the body wholesale — with
    no storyline history to recover the GM's writing from.
    """
    from datetime import datetime, timezone

    from sqlalchemy import select as sel
    from app.models.campaign_storyline import CampaignStoryline

    storyline = await db.scalar(
        sel(CampaignStoryline).where(CampaignStoryline.campaign_id == campaign_id)
    )
    if storyline is None:
        storyline = CampaignStoryline(campaign_id=campaign_id)
        db.add(storyline)
        await db.flush()

    if body.body is not None:
        storyline.body = body.body
        storyline.manually_edited_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(storyline)
    out = StorylineResponse.model_validate(storyline)
    out.body_links = [
        VisibleLink(**row)
        for row in await wiki_links.visible_links_for_user(
            db, campaign_id, current_user.id, storyline.body
        )
    ]
    return out


@router.post(
    "/{campaign_id}/storyline/regenerate",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[AI],
)
async def regenerate_storyline(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Trigger a full storyline regeneration from scratch (GM only).

    Finds the most recently completed or confirmed session with a summary and
    queues the task with full_regenerate=True so the task rebuilds the entire
    narrative.
    """
    from sqlalchemy import select as sel
    from app.models.session import Session, SessionStatus

    latest = await db.scalar(
        sel(Session)
        .where(
            Session.campaign_id == campaign_id,
            Session.status.in_([SessionStatus.completed, SessionStatus.confirmed]),
            Session.summary.isnot(None),
        )
        .order_by(Session.confirmed_time.desc().nulls_last(), Session.created_at.desc())
        .limit(1)
    )
    if latest is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No session in this campaign has a summary yet.",
        )

    from app.tasks.wiki_tasks import update_campaign_storyline

    await off_loop(
        update_campaign_storyline.apply_async,
        args=[str(latest.id)],
        kwargs={"full_regenerate": True},
    )
    return {"detail": "Full storyline regeneration queued."}


@router.post(
    "/{campaign_id}/storyline/append",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[AI],
)
async def append_storyline_chapter(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Add a chapter for each session the story doesn't cover yet (GM only).

    A story a GM has edited keeps its text; the chapter goes after it (D406).
    """
    from sqlalchemy import select as sel
    from app.models.session import Session, SessionStatus

    # Find the latest completed or confirmed session with a summary.
    latest = await db.scalar(
        sel(Session)
        .where(
            Session.campaign_id == campaign_id,
            Session.status.in_([SessionStatus.completed, SessionStatus.confirmed]),
            Session.summary.isnot(None),
        )
        .order_by(Session.confirmed_time.desc().nulls_last(), Session.created_at.desc())
        .limit(1)
    )
    if latest is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No session in this campaign has a summary yet.",
        )

    from app.tasks.wiki_tasks import update_campaign_storyline

    await enqueue(update_campaign_storyline, str(latest.id), append=True)
    return {"detail": "Storyline chapter append queued."}


# ── Next-session title suggestions (#23) ──────────────────────────────────────


class SessionTitleSuggestionResponse(BaseModel):
    title: str
    description: str


class SessionTitleSuggestionsResponse(BaseModel):
    suggestions: list[SessionTitleSuggestionResponse]
    generated_at: datetime | None


@router.get(
    "/{campaign_id}/session-title-suggestions",
    response_model=SessionTitleSuggestionsResponse,
)
async def get_session_title_suggestions(
    campaign_id: uuid.UUID,
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionTitleSuggestionsResponse:
    """Return the campaign's pre-generated next-session title suggestions.

    Reads the stored suggestion set only — never calls the LLM, so it
    returns instantly for the session-create form. Empty list if none have
    been generated yet.
    """
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that campaign. Check the link and try again.",
        )
    return SessionTitleSuggestionsResponse(
        suggestions=campaign.next_session_title_suggestions or [],
        generated_at=campaign.next_session_title_suggestions_generated_at,
    )


@router.post(
    "/{campaign_id}/session-title-suggestions/generate",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[AI],
)
async def regenerate_session_title_suggestions(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Manually (re)trigger next-session title suggestion generation (GM only).

    Useful for campaigns with no recordings yet, or when the GM wants a fresh
    set. Generation runs in the background; poll the GET endpoint for results.
    """
    from app.tasks.wiki_tasks import generate_session_title_suggestions

    await require_llm(db, campaign_id, "session.titles", current_user)
    await enqueue(generate_session_title_suggestions, str(campaign_id))
    return {"detail": "Generation queued."}


# ── Arc board ──────────────────────────────────────────────────────────────────


class ArcCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    status: str = Field(default="planned")
    notes: str | None = Field(default=None)


class ArcUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    status: str | None = Field(default=None)
    notes: str | None = Field(default=None)
    sort_order: int | None = Field(default=None, ge=-INT_MAX, le=INT_MAX)
    # The version the editor loaded (#1633), as for a session's beat notes.
    expected_updated_at: datetime | None = None


class ArcResponse(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    title: str
    status: str
    sort_order: int
    notes: str | None
    # Set on a deleted arc (lane 6): what restore's Undo is for.
    deleted_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    model_config = {"from_attributes": True}


@router.get("/{campaign_id}/planning/arcs", response_model=list[ArcResponse])
async def list_arcs(
    campaign_id: uuid.UUID,
    response: Response,
    page: Pagination = Depends(pagination),
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[ArcResponse]:
    """The campaign's arcs in their order. A deleted arc is left out (lane 6:
    Delete is a soft delete, undone with ``…/restore``)."""
    from app.models.campaign_arc import CampaignArc

    live = (CampaignArc.campaign_id == campaign_id) & CampaignArc.deleted_at.is_(None)
    total = int(
        await db.scalar(sel(func.count()).select_from(CampaignArc).where(live)) or 0
    )
    response.headers["X-Total-Count"] = str(total)
    rows = await db.scalars(
        sel(CampaignArc)
        .where(live)
        .order_by(CampaignArc.sort_order, CampaignArc.created_at, CampaignArc.id)
        .limit(page.limit)
        .offset(page.offset)
    )
    return [ArcResponse.model_validate(r) for r in rows]


@router.put("/{campaign_id}/planning/arcs/order", response_model=list[ArcResponse])
async def reorder_arcs(
    campaign_id: uuid.UUID,
    data: ArcOrderBody,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[ArcResponse]:
    """Put the arcs in this order (PR-053: either way, by drag or by Move up
    and Move down). An arc deleted since is skipped; a live arc not named
    keeps its place after the rest. Returns the arcs in their new order."""
    try:
        arcs = await planning_service.reorder_arcs(db, campaign_id, data.ids)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    return [ArcResponse.model_validate(a) for a in arcs]


@router.post(
    "/{campaign_id}/planning/arcs",
    response_model=ArcResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_arc(
    campaign_id: uuid.UUID,
    data: ArcCreate,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ArcResponse:
    from app.models.campaign_arc import CampaignArc, ArcStatus

    try:
        arc_status = ArcStatus(data.status)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Wayside Table doesn't recognize the status “{data.status}”.",
        )
    # Place new arc at end
    max_order = await db.scalar(
        sel(func.max(CampaignArc.sort_order)).where(
            CampaignArc.campaign_id == campaign_id
        )
    )
    arc = CampaignArc(
        campaign_id=campaign_id,
        title=data.title,
        status=arc_status,
        notes=data.notes,
        sort_order=(max_order or 0) + 1,
    )
    db.add(arc)
    await db.commit()
    await db.refresh(arc)
    return ArcResponse.model_validate(arc)


@router.patch("/{campaign_id}/planning/arcs/{arc_id}", response_model=ArcResponse)
async def update_arc(
    campaign_id: uuid.UUID,
    arc_id: uuid.UUID,
    data: ArcUpdate,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ArcResponse:
    from app.models.campaign_arc import CampaignArc, ArcStatus

    arc = await db.scalar(
        sel(CampaignArc).where(
            CampaignArc.id == arc_id,
            CampaignArc.campaign_id == campaign_id,
            CampaignArc.deleted_at.is_(None),
        )
    )
    if arc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that arc. Check the link and try again.",
        )
    require_unmodified_since(arc.updated_at, data.expected_updated_at, what="story arc")
    if data.title is not None:
        arc.title = data.title
    if data.status is not None:
        try:
            arc.status = ArcStatus(data.status)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Wayside Table doesn't recognize the status “{data.status}”.",
            )
    if "notes" in data.model_fields_set:  # null clears them
        arc.notes = data.notes
    if data.sort_order is not None:
        arc.sort_order = data.sort_order
    arc.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(arc)
    return ArcResponse.model_validate(arc)


@router.delete(
    "/{campaign_id}/planning/arcs/{arc_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_arc(
    campaign_id: uuid.UUID,
    arc_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Delete an arc, with an Undo rather than a question first (IS-351,
    PR-019): a soft delete, which ``…/restore`` undoes. Deleting a deleted
    arc changes nothing."""
    arc = await _arc_or_404(db, campaign_id, arc_id)
    if arc.deleted_at is None:
        arc.deleted_at = datetime.now(timezone.utc)
        await db.commit()


@router.post(
    "/{campaign_id}/planning/arcs/{arc_id}/restore", response_model=ArcResponse
)
async def restore_arc(
    campaign_id: uuid.UUID,
    arc_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ArcResponse:
    """Delete's Undo: the arc comes back where it was, with its notes."""
    arc = await _arc_or_404(db, campaign_id, arc_id)
    if arc.deleted_at is not None:
        arc.deleted_at = None
        await db.commit()
        await db.refresh(arc)
    return ArcResponse.model_validate(arc)


async def _arc_or_404(db: AsyncSession, campaign_id: uuid.UUID, arc_id: uuid.UUID):
    """The campaign's arc, deleted or not; else a 404."""
    from app.models.campaign_arc import CampaignArc

    arc = await db.scalar(
        sel(CampaignArc).where(
            CampaignArc.id == arc_id, CampaignArc.campaign_id == campaign_id
        )
    )
    if arc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that arc. Check the link and try again.",
        )
    return arc


# ── Session beat notes ─────────────────────────────────────────────────────────


class BeatNotesUpdate(BaseModel):
    beat_notes: str | None = None
    # The session version the editor loaded (#403). Beat notes are a
    # full-replace write, so two tabs — or two GMs — overwrote each other
    # silently. Optional, as everywhere else; see app/concurrency.py.
    expected_updated_at: datetime | None = None


@router.get("/{campaign_id}/planning/sessions/{session_id}/beat-notes")
async def get_beat_notes(
    campaign_id: uuid.UUID,
    session_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Read a session's beat notes and its concurrency token (GM only, #303).

    The mirror of the PATCH below, and the read Prep uses. Beat notes are also
    on ``SessionResponse`` (GM-gated, #454), but that is a large member-readable
    payload reached by a session-scoped route; this one is campaign-scoped and
    GM-only at the routing layer, exactly like the write it pairs with. A read
    whose only job is to be the *current* value before a full-replace write
    should not be a field on a response that also serves players.

    Returns the same body as the PATCH — ``{beat_notes, updated_at}`` — so a
    caller can read, compose, and write back with the token it just received.
    """
    from app.models.session import Session as SessionModel

    session = await db.scalar(
        sel(SessionModel).where(
            SessionModel.id == session_id,
            SessionModel.campaign_id == campaign_id,
        )
    )
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that session. Check the link and try again.",
        )
    return {"beat_notes": session.beat_notes, "updated_at": session.updated_at}


@router.patch("/{campaign_id}/planning/sessions/{session_id}/beat-notes")
async def update_beat_notes(
    campaign_id: uuid.UUID,
    session_id: uuid.UUID,
    data: BeatNotesUpdate,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    from app.models.session import Session as SessionModel

    session = await db.scalar(
        sel(SessionModel).where(
            SessionModel.id == session_id,
            SessionModel.campaign_id == campaign_id,
        )
    )
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that session. Check the link and try again.",
        )
    require_unmodified_since(
        session.updated_at, data.expected_updated_at, what="session's beat notes"
    )
    session.beat_notes = data.beat_notes
    # Stamped explicitly, not left to the column's onupdate — Postgres `now()`
    # is transaction start time, so it would not move within one transaction
    # and the token would stop distinguishing writes. See app/concurrency.py.
    session.updated_at = datetime.now(timezone.utc)
    # The prep sheet (lane 6) saves the beats under its own version; a save
    # from here moves it, so the sheet's autosave meets it as a conflict.
    await prep_service.beats_changed(db, session, _user.id)
    await db.commit()
    # Commit expires the instance — reload so the caller gets the token its
    # next save will need.
    await db.refresh(session)
    return {"beat_notes": session.beat_notes, "updated_at": session.updated_at}


# ── Campaign quote board (#116) ────────────────────────────────────────────────
#
# The quote board is a campaign-wide, member-readable surface showing every
# APPROVED quote across all sessions, newest first. Moments are intentionally
# excluded — this is the quote board. Optional ?speaker= filter narrows to one
# speaker's lines.


@router.get("/{campaign_id}/highlights", response_model=list[CampaignQuoteResponse])
async def list_campaign_quotes(
    campaign_id: uuid.UUID,
    response: Response,
    speaker: str | None = Query(default=None, max_length=200),
    best_only: bool = Query(default=False),
    page: Pagination = Depends(pagination),
    _user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[CampaignQuoteResponse]:
    from app.models.session_highlight import HighlightKind, SessionHighlight
    from app.services import line_of_the_night as lotn

    conditions = [
        SessionHighlight.campaign_id == campaign_id,
        SessionHighlight.kind == HighlightKind.quote,
        SessionHighlight.approved.is_(True),
    ]
    if speaker is not None:
        conditions.append(SessionHighlight.speaker == speaker)
    if best_only:
        # The lines of the night only (#1191). A vote not yet closed has no
        # stored line, and is not shown.
        conditions.append(SessionHighlight.id == Session.best_highlight_id)

    total = int(
        await db.scalar(
            sel(func.count())
            .select_from(SessionHighlight)
            .join(Session, Session.id == SessionHighlight.session_id)
            .where(*conditions)
        )
        or 0
    )
    response.headers["X-Total-Count"] = str(total)

    rows = await db.execute(
        sel(SessionHighlight, Session)
        .join(Session, Session.id == SessionHighlight.session_id)
        .where(*conditions)
        .order_by(SessionHighlight.created_at.desc(), SessionHighlight.id.desc())
        .limit(page.limit)
        .offset(page.offset)
    )
    campaign = await db.get(Campaign, campaign_id)
    best_by_session: dict[uuid.UUID, uuid.UUID | None] = {}
    out = []
    for h, sess in rows.all():
        if sess.id not in best_by_session:
            best_by_session[sess.id] = (
                None
                if lotn.hidden_while_voting(campaign, sess)
                else await lotn.effective_best_id(db, campaign, sess)
            )
        out.append(
            CampaignQuoteResponse(
                id=h.id,
                session_id=h.session_id,
                session_title=sess.title,
                speaker=h.speaker,
                text=h.text,
                timestamp_ref=h.timestamp_ref,
                created_at=h.created_at,
                is_best=best_by_session[sess.id] == h.id,
            )
        )
    return out
