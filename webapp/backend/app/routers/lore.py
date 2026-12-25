"""Wiki pages: reading, writing, versions, owners, notes, quests and the trash.

Part of what was one file, ``campaigns.py`` (#1669). Mounted under
``/api/campaigns`` with the others.
"""

from datetime import datetime, timezone
from typing import Literal
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select as sel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_campaign_member, require_gm
from app.database import get_db
from app.models.audience import AUDIENCE_TABLE
from app.models.lore_entry import LoreEntry
from app.models.plot_thread import QuestStatus
from app.models.user import User
from app.pagination import Pagination, pagination
from app.routers.campaign_common import _validate_session_in_campaign
from app.routers.lore_common import (
    LoreArticleResponse,
    LoreEntryCreate,
    LoreEntryResponse,
    LoreEntryUpdate,
    LoreOwnerAssignment,
    LoreOwnerAssignmentResponse,
    LoreRelationshipWithTitles,
    PersonalNoteIn,
    SessionStub,
    _JSONAnswer,
    _NOT_THIS_CAMPAIGNS_MAP,
    _PageReader,
    _as_someone,
    _audience_error,
    _check_infobox_writes,
    _kind_of,
    _legacy_view,
    _lore_owner_role,
    _lore_response,
    _merge_hidden_items,
    _normalise_item_audiences,
    _normalise_sidebar_fields,
    _normalise_timeline_events,
    _page_reader,
    _readable_entry,
    _refuse_edit,
    _refuse_stats,
    _settle_name,
    _suggested,
    _text_error,
    _with_infobox,
    _with_sheets,
)
from app.schemas.checks import never_null
from app.services import (
    image_service,
    lore_service,
    quest_service,
    relationship_service,
    sheet_service,
    trash_service,
    wiki_audience,
    wiki_edit,
    wiki_facts,
    wiki_feed,
    wiki_history,
    wiki_links,
    wiki_notes,
    wiki_text,
)
from app.services.audience_service import (
    Audience,
    AudienceError,
    AudienceIn,
    from_wire,
    load_roster,
    to_wire,
)


router = APIRouter()


# ── NPC tracker ───────────────────────────────────────────────────────────────


# ── Lore entries ───────────────────────────────────────────────────────────────


@router.get("/{campaign_id}/lore", response_model=list[LoreEntryResponse])
async def list_lore_entries(
    campaign_id: uuid.UUID,
    response: Response,
    search: str | None = Query(default=None, max_length=200),
    entry_type: str | None = Query(default=None, max_length=50),
    page: Pagination = Depends(pagination),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[LoreEntryResponse]:
    """Return lore entries for a campaign, paginated (any member).

    Optional ?search= filters by title or body. Optional ?entry_type= filters by type.
    Only the pages the reader may see are listed (lane 8: one query, the page's
    audience in the WHERE), each with its text rendered for them. ``X-Total-Count``
    is the total after search/type filtering. Because ?search= is applied in Python
    (it spans structured fields and aliases), pagination here slices the filtered
    result set. With ?search= the list is best name match first (#1020,
    ``search_rank``), ranked before it is sliced, so the page named by the query
    is on the first page whatever the limit.
    """
    reader = await _page_reader(db, campaign_id, current_user.id)
    entries = await lore_service.list_lore_entries(
        db,
        campaign_id,
        search=search,
        entry_type=entry_type,
        viewer=reader.viewer,
        roster=reader.roster,
    )
    response.headers["X-Total-Count"] = str(len(entries))
    entries = entries[page.offset : page.offset + page.limit]
    # A converted block still holding its old envelope gets its projection
    # now, before anyone reads it (D205, lazy rebuild).
    await sheet_service.refresh_projections(db, entries)
    outs = [_lore_response(e, reader=reader) for e in entries]
    await _with_sheets(db, outs, reader)
    return outs


@router.post(
    "/{campaign_id}/lore",
    response_model=LoreEntryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_lore_entry(
    campaign_id: uuid.UUID,
    data: LoreEntryCreate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreEntryResponse:
    """Create a new lore entry.

    A GM always may; a player as the campaign's Who may edit says (lane 8
    PR 2a): not at all where the GMs write the wiki, and as a **suggestion**
    where players suggest — the page then waits in the GMs' queue, as a
    proposal only they see, and the answer is a 202. Who sees a page is the
    GMs' to set. A name another page has already is a 409 until the writer
    says what to call the two (D72).
    """
    from app.models.lore_entry import LoreType

    _refuse_stats(data)

    try:
        entry_type = LoreType(data.entry_type)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"That isn't a page type. Use one of: {[t.value for t in LoreType]}.",
        )
    reader = await _page_reader(db, campaign_id, current_user.id)
    right = wiki_edit.create_right(reader.edit_mode, reader.viewer)
    if right is None:
        raise _refuse_edit(reader)
    # A player's own handout (IS-099, §3.8, #916) is hers and the GMs' — the
    # one audience a player may give a page, and only a document.
    player_own_handout = (
        not reader.is_gm
        and entry_type == LoreType.document
        and data.audience is not None
        and data.audience.kind == "mine"
    )
    if not reader.is_gm and (
        (data.audience is not None and not player_own_handout)
        or data.session_appearance_ids
        or data.stats is not None
        or data.linked_session_id is not None
        or (data.gm_notes or "").strip()
        or (data.player_private_notes or "").strip()
        or data.image_map_id is not None
        or (data.image_caption or "").strip()
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can't set those fields on a new page.",
        )
    if data.image_map_id is not None and not await wiki_facts.check_map(
        db, campaign_id, data.image_map_id
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=_NOT_THIS_CAMPAIGNS_MAP,
        )
    await _validate_session_in_campaign(
        db,
        campaign_id,
        data.linked_session_id,
        *(data.session_appearance_ids or ()),
    )
    try:
        wiki_text.check_writable(data.body, reader.roster, reader.viewer)
        audience = wiki_audience.audience_from_request(
            data.audience, reader.roster, current_user.id
        )
    except wiki_text.WikiTextError as exc:
        raise _text_error(exc) from None
    except AudienceError as exc:
        raise _audience_error(exc) from None
    title = data.title.strip()
    if not title:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A page needs a name.",
        )
    other = other_title = None
    if right == wiki_edit.EDIT:
        try:
            title, other, other_title = await _settle_name(
                db,
                campaign_id,
                title=title,
                entry_type=entry_type.value,
                reader=reader,
                choice=data.name_clash,
            )
        except _JSONAnswer as exc:
            return exc.response
    sidebar_fields = _normalise_item_audiences(
        await _normalise_sidebar_fields(db, campaign_id, data.sidebar_fields),
        reader,
        owner_role=None,
    )
    timeline_events = _normalise_item_audiences(
        await _normalise_timeline_events(db, campaign_id, data.timeline_events),
        reader,
        owner_role=None,
    )
    if right == wiki_edit.SUGGEST:
        # IS-054: the page waits in Suggested wiki updates, the queue a GM
        # already works through; a GM's approval makes it a page.
        from app.models.lore_entry import LoreEntry

        proposal = LoreEntry(
            campaign_id=campaign_id,
            created_by=current_user.id,
            entry_type=entry_type,
            title=title,
            pronouns=data.pronouns,
            body=wiki_text.normalise(data.body),
            sidebar_fields=sidebar_fields,
            timeline_events=timeline_events,
            facts_dismissed=wiki_facts.clean_dismissed(data.facts_dismissed),
            proposed_by_bot=True,
            bot_proposed_at=datetime.now(timezone.utc),
        )
        db.add(proposal)
        await db.flush()
        # Kept through the approval, which only makes the proposal a page.
        await wiki_audience.set_page_audience(db, proposal, audience)
        await wiki_links.index_page(db, proposal)
        await db.commit()
        return _suggested(entry_id=proposal.id).response
    entry = await lore_service.create_lore_entry(
        db,
        campaign_id=campaign_id,
        creator_id=current_user.id,
        entry_type=entry_type,
        title=title,
        pronouns=data.pronouns,
        body=data.body,
        gm_notes=data.gm_notes,
        player_private_notes=data.player_private_notes,
        sidebar_fields=sidebar_fields,
        timeline_events=timeline_events,
        linked_session_id=data.linked_session_id,
        audience=audience,
        image_caption=(data.image_caption or "").strip() or None,
        image_map_id=data.image_map_id,
        facts_dismissed=wiki_facts.clean_dismissed(data.facts_dismissed),
    )
    if other is not None and other_title:
        # D72: the other page carries its kind too, and its bare name is an
        # alias of neither — it opens the disambiguation page.
        await lore_service.update_lore_entry(
            db,
            other,
            {"title": other_title},
            editor_id=current_user.id,
            keep_old_title=False,
        )
    if data.session_appearance_ids:
        await lore_service.set_session_appearances(
            db, entry.id, data.session_appearance_ids
        )
    entry = await lore_service.get_lore_entry(db, entry.id, campaign_id) or entry
    out = _lore_response(entry, reader=reader)
    await _with_sheets(db, [out], reader)
    await _with_infobox(db, out, entry, reader, current_user)
    return out


# ── Quests as pages (lane 8 PR 4, #734, §3.7) ───────────────────────────────
#
# A quest is a wiki page of kind ``quest`` (app.services.quest_service), not a
# ``plot_threads`` row: its audience does what ``player_visible`` did (D166),
# and its GM-private truth is a ``:::gm`` block rather than a ``notes``
# column. Replaces the removed ``GET/POST/PATCH/DELETE .../planning/threads``
# and ``GET .../quests``. Full editing (objectives, status, the giver, the
# reward) is the wiki lane's own page; this is the quick add the old Quests
# drawer had, and the player-facing list.
#
# Declared here, before ``GET .../lore/{entry_id}``: FastAPI matches routes in
# registration order, and a literal path must come before a parameterised one
# that would otherwise swallow it (this file's own routing-order rule).


class QuestPageCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    notes: str | None = Field(default=None)
    player_summary: str | None = Field(default=None)
    status: QuestStatus = Field(default=QuestStatus.active)
    #: D166: a page written by hand starts at the table; one from a Prep
    #: tool's quick add stays GM-only until the GM says otherwise — the same
    #: default the old Quests drawer's quick add used (``player_visible:
    #: false``).
    audience_kind: Literal["table", "gm"] = "gm"


class QuestPageResponse(BaseModel):
    id: uuid.UUID
    title: str
    status: QuestStatus
    player_summary: str | None
    audience_kind: str
    introduced_session_id: uuid.UUID | None
    resolved_session_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


def _quest_page_response(q) -> QuestPageResponse:
    return QuestPageResponse(
        id=q.id,
        title=q.title,
        status=q.status,
        player_summary=q.summary,
        audience_kind=q.audience_kind,
        introduced_session_id=q.started_session_id,
        resolved_session_id=q.resolved_session_id,
        created_at=q.created_at,
        updated_at=q.updated_at,
    )


@router.get("/{campaign_id}/lore/quests", response_model=list[QuestPageResponse])
async def list_quest_pages(
    campaign_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[QuestPageResponse]:
    """The wiki's quest log: every quest this member's audience lets them see
    (D166/D167) — the player-facing replacement for the old
    ``GET .../quests``. A GM sees every quest, GM-only ones included."""
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(user.id)
    quests = await quest_service.list_quests_for_viewer(db, campaign_id, viewer)
    return [_quest_page_response(q) for q in quests]


@router.post(
    "/{campaign_id}/lore/quests",
    response_model=QuestPageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_quest_page(
    campaign_id: uuid.UUID,
    data: QuestPageCreate,
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> QuestPageResponse:
    """The Quests drawer's quick add (IS-345), or the start of a proper one —
    replaces the old ``POST .../planning/threads``."""
    quest = await quest_service.create_quest(
        db,
        campaign_id,
        title=data.title,
        notes=data.notes,
        player_summary=data.player_summary,
        status=data.status,
        audience_kind=data.audience_kind,
        created_by=user.id,
    )
    await db.commit()
    roster = await load_roster(db, campaign_id)
    quests = await quest_service.list_quests_for_viewer(
        db, campaign_id, roster.viewer(user.id)
    )
    page = next(q for q in quests if q.id == quest.id)
    return _quest_page_response(page)


# ── A quest's facts and objectives (#925, D242; IS-100 to IS-104, IS-155) ──


class QuestObjectiveIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    done_session_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=2000)
    audience: AudienceIn | None = None


class QuestDetailsUpdate(BaseModel):
    """Every field optional; what is sent is changed. ``objectives``, when
    sent, replaces the whole list in order."""

    status: QuestStatus | None = None
    main: bool | None = None
    giver_entry_id: uuid.UUID | None = None
    giver_note: str | None = Field(default=None, max_length=1000)
    reward: str | None = Field(default=None, max_length=2000)
    started_session_id: uuid.UUID | None = None
    ended_session_id: uuid.UUID | None = None
    objectives: list[QuestObjectiveIn] | None = Field(default=None, max_length=50)

    _given = never_null("main")


async def _quest_details_out(db, campaign_id, entry, details, reader) -> dict:
    viewer = reader.viewer
    giver = None
    if details.giver_entry_id is not None:
        page = await lore_service.get_lore_entry(
            db, details.giver_entry_id, campaign_id
        )
        if page is not None and wiki_audience.can_see_page(viewer, page):
            giver = {"id": page.id, "title": wiki_audience.title_for(page, viewer)}
    objectives = [
        {
            "id": o.id,
            "text": o.text,
            "done_session_id": o.done_session_id,
            "note": o.note,
            "audience": to_wire(quest_service.objective_audience(o), reader.roster),
        }
        for o in details.objectives
        if viewer.can_see(quest_service.objective_audience(o))
    ]
    return {
        "lore_entry_id": entry.id,
        "status": details.status,
        "main": details.main,
        "giver": giver,
        "giver_note": details.giver_note,
        "reward": details.reward,
        "started_session_id": details.started_session_id,
        "ended_session_id": details.ended_session_id,
        "objectives": objectives,
    }


async def _quest_page(db, campaign_id, entry_id, reader):
    entry = await _readable_entry(db, campaign_id, entry_id, reader)
    details = await quest_service.get_details(db, entry_id)
    if details is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="That page isn't a quest."
        )
    return entry, details


@router.get("/{campaign_id}/lore/{entry_id}/quest")
async def get_quest_details(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """A quest page's own facts (IS-100 to IS-103): status, main or side,
    who gave it, the reward, the sessions it started and ended in, and the
    objectives this reader may see — a GM-only objective is never sent to a
    player."""
    reader = await _page_reader(db, campaign_id, current_user.id)
    entry, details = await _quest_page(db, campaign_id, entry_id, reader)
    return await _quest_details_out(db, campaign_id, entry, details, reader)


@router.patch("/{campaign_id}/lore/{entry_id}/quest")
async def update_quest_details(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    data: QuestDetailsUpdate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Change a quest (D242, GM only): its status (a line on its timeline
    and in Recent changes, IS-104; confirming a rumour is setting it to
    active, IS-155), its facts, and its objectives, each with its own
    audience. A page, session or giver from another campaign is refused."""
    reader = await _page_reader(db, campaign_id, current_user.id)
    entry, details = await _quest_page(db, campaign_id, entry_id, reader)
    fields = data.model_fields_set

    for key in ("started_session_id", "ended_session_id"):
        if key in fields:
            await _validate_session_in_campaign(db, campaign_id, getattr(data, key))
    if "giver_entry_id" in fields and data.giver_entry_id is not None:
        giver = await lore_service.get_lore_entry(db, data.giver_entry_id, campaign_id)
        if giver is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="That page isn't in this campaign.",
            )

    for key in (
        "main",
        "giver_entry_id",
        "giver_note",
        "reward",
        "started_session_id",
        "ended_session_id",
    ):
        if key in fields:
            setattr(details, key, getattr(data, key))
    if "status" in fields and data.status is not None:
        closing = data.status in quest_service.CLOSED_STATUSES
        await quest_service.set_status(
            db,
            entry,
            details,
            data.status,
            actor_id=current_user.id,
            session_id=details.ended_session_id
            if closing
            else details.started_session_id,
        )
    if "objectives" in fields and data.objectives is not None:
        items = []
        for o in data.objectives:
            try:
                audience = (
                    from_wire(o.audience, reader.roster, writer_id=current_user.id)
                    if o.audience is not None
                    else Audience(AUDIENCE_TABLE)
                )
            except AudienceError as exc:
                raise HTTPException(status_code=exc.status, detail=exc.detail)
            if o.done_session_id is not None:
                await _validate_session_in_campaign(db, campaign_id, o.done_session_id)
            items.append(
                {
                    "text": o.text,
                    "done_session_id": o.done_session_id,
                    "note": o.note,
                    "audience": audience,
                }
            )
        await quest_service.replace_objectives(db, details, items)
    await db.commit()
    details = await quest_service.get_details(db, entry_id)
    return await _quest_details_out(db, campaign_id, entry, details, reader)


@router.get("/{campaign_id}/lore/{entry_id}", response_model=LoreArticleResponse)
async def get_lore_entry(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    as_user: uuid.UUID | None = Query(default=None),
    as_character: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreArticleResponse:
    """Return a single lore entry with relationships (titles included) and session stubs.

    The text is rendered for the reader (lane 8): every block they are
    outside is gone without a trace. A page outside their audience answers
    403 "This page isn't shared with you" and nothing else (D167).

    ``?as_user=`` / ``?as_character=`` (GMs only) answer as that player — or
    whoever plays that character now — would be answered (IS-128), including
    the 403 when the page isn't shared with them.
    """
    from app.models.lore_entry import LoreRelationship
    from app.models.session import Session as SessionModel
    from sqlalchemy import select as sel
    from sqlalchemy.orm import selectinload

    reader = await _page_reader(db, campaign_id, current_user.id)
    reader = await _as_someone(reader, as_user, as_character)
    try:
        entry = await _readable_entry(
            db, campaign_id, entry_id, reader, via_reveal=True
        )
    except HTTPException as exc:
        if reader.as_name and exc.status_code == status.HTTP_403_FORBIDDEN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"This page isn't shared with {reader.as_name}.",
            ) from None
        raise

    # Fetch all approved relationships touching this entry, with both sides eagerly loaded
    rels_result = await db.execute(
        sel(LoreRelationship)
        .options(
            selectinload(LoreRelationship.from_entry),
            selectinload(LoreRelationship.to_entry),
            selectinload(LoreRelationship.audience_people),
        )
        .where(
            LoreRelationship.campaign_id == campaign_id,
            LoreRelationship.proposed_by_bot == False,  # noqa: E712
            (LoreRelationship.from_entry_id == entry_id)
            | (LoreRelationship.to_entry_id == entry_id),
        )
    )
    rels = rels_result.scalars().all()
    if not reader.is_gm:
        # A relationship to a page this reader can't see says it exists; one
        # outside its own audience isn't theirs to know (lane 8 PR 2a).
        rels = [
            r
            for r in rels
            if reader.viewer.can_see(relationship_service.relationship_audience(r))
        ]
        seen = await wiki_audience.visible_page_ids(
            db,
            reader.viewer,
            {r.from_entry_id for r in rels} | {r.to_entry_id for r in rels},
        )
        rels = [r for r in rels if r.from_entry_id in seen and r.to_entry_id in seen]

    rel_stubs = [
        LoreRelationshipWithTitles(
            id=r.id,
            from_entry_id=r.from_entry_id,
            from_entry_title=wiki_audience.title_for(r.from_entry, reader.viewer)
            if r.from_entry
            else str(r.from_entry_id),
            from_entry_type=r.from_entry.entry_type.value
            if r.from_entry and hasattr(r.from_entry.entry_type, "value")
            else str(r.from_entry.entry_type)
            if r.from_entry
            else "concept",
            to_entry_id=r.to_entry_id,
            to_entry_title=wiki_audience.title_for(r.to_entry, reader.viewer)
            if r.to_entry
            else str(r.to_entry_id),
            to_entry_type=r.to_entry.entry_type.value
            if r.to_entry and hasattr(r.to_entry.entry_type, "value")
            else str(r.to_entry.entry_type)
            if r.to_entry
            else "concept",
            relation_label=r.relation_label,
            inverse_label=r.inverse_label,
            audience=to_wire(
                relationship_service.relationship_audience(r), reader.roster
            ),
            start_session_id=r.start_session_id,
            end_session_id=r.end_session_id,
        )
        for r in rels
    ]

    # Fetch session stubs for appearances
    appearance_ids = [a.session_id for a in entry.session_appearances]
    session_stubs: list[SessionStub] = []
    if appearance_ids:
        sessions_result = await db.execute(
            sel(SessionModel).where(
                SessionModel.id.in_(appearance_ids),
                SessionModel.campaign_id == campaign_id,
            )
        )
        session_stubs = [
            SessionStub(
                id=s.id,
                title=s.title,
                canonical_name=getattr(s, "canonical_name", None),
            )
            for s in sessions_result.scalars().all()
        ]

    await sheet_service.refresh_projections(db, [entry])
    entry_out = _lore_response(entry, reader=reader)
    await _with_sheets(db, [entry_out], reader)
    await _with_infobox(db, entry_out, entry, reader, current_user)
    if not wiki_audience.can_see_page(reader.viewer, entry):
        # Opened by a reveal (#916): hers to read, never to write.
        entry_out.can_edit = False
        entry_out.can_edit_relationships = False
        entry_out.edit_as = None
    names = await wiki_links.load_names(db, campaign_id)
    from app.services import draft_service

    has_draft = (
        await draft_service.get_draft_for_entry(db, entry_id) is not None
        if reader.is_gm and not reader.as_name
        else None
    )
    return LoreArticleResponse(
        entry=entry_out,
        has_draft=has_draft,
        relationships=rel_stubs,
        sessions=session_stubs,
        viewing_as=(
            {"user_id": reader.viewer.user_id, "name": reader.as_name}
            if reader.as_name
            else None
        ),
        mentioned_in=await wiki_links.mentioned_in(
            db, entry, reader.viewer, reader.roster
        ),
        # The facts in the margin are read with the body's links (D296): one
        # list, for one reader, of what each name in either means to them.
        links=await _article_links(db, campaign_id, entry_out, reader.viewer, names),
        references=await wiki_links.references_for(
            db, campaign_id, entry_out.text, reader.viewer
        ),
    )


@router.get("/{campaign_id}/lore/{entry_id}/versions")
async def list_lore_versions(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    limit: int | None = Query(None, ge=1, le=100_000),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list:
    """Return edit history for a lore entry, newest first: all of it, or the
    newest ``limit`` versions of what this reader gets.

    Every version's text is rendered for the reader, as the page is: an old
    version never shows a block the reader couldn't read today (lane 8). For a
    player the history starts where the page was last shared with them (D409,
    ``wiki_history``).

    D69: anyone who may edit the page sees its History — not only the GM and
    the primary owner, as it was before wiki_edit_mode existed. A version
    whose name, pronouns, rendered text, facts and timeline, as this reader
    has them, equal the one right after it (or the live page, for the newest)
    is left out: "the change that was only to a GM block is not hers to see"
    (6b's "four of the five").
    """
    reader = await _page_reader(db, campaign_id, current_user.id)
    entry = await _readable_entry(db, campaign_id, entry_id, reader)
    if not reader.is_gm and reader.right(entry) != wiki_edit.EDIT:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can't see this page's history.",
        )
    versions = wiki_history.readable_versions(
        reader.viewer, await lore_service.list_lore_versions(db, entry_id), entry
    )
    newer_view = wiki_feed.reader_view(entry, entry, reader.viewer, reader.roster)
    out = []
    for v in versions:
        if limit is not None and len(out) == limit:
            break
        this_view = wiki_feed.reader_view(v, entry, reader.viewer, reader.roster)
        if this_view == newer_view:
            continue
        newer_view = this_view
        rendered, split = _legacy_view(entry, reader, stored_text=v.body)
        out.append(
            {
                "id": str(v.id),
                "entry_type": v.entry_type,
                "title": wiki_history.version_title(reader.viewer, v, entry),
                # Beside a name kept from a player, the old pronouns say as
                # much as the name would.
                "pronouns": v.pronouns if reader.is_gm else entry.pronouns,
                "body": split.body,
                "gm_notes": split.gm_notes if reader.is_gm else None,
                "player_private_notes": split.private_notes,
                "text": rendered,
                "sidebar_fields": wiki_audience.visible_items(
                    reader.viewer, v.sidebar_fields or [], entry
                ),
                "timeline_events": wiki_audience.visible_items(
                    reader.viewer, v.timeline_events or [], entry
                ),
                "edited_by": str(v.edited_by) if v.edited_by else None,
                "created_at": v.created_at.isoformat(),
            }
        )
    return out


@router.get(
    "/{campaign_id}/lore/{entry_id}/owners",
    response_model=list[LoreOwnerAssignmentResponse],
)
async def list_lore_entry_owners(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[LoreOwnerAssignmentResponse]:
    """Return explicit owners for a player-character lore entry (GM only)."""
    from app.models.campaign import CampaignMember
    from app.models.lore_entry import LoreType
    from app.models.user import User as UserModel

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )
    if entry.entry_type != LoreType.player_character:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only a player character's page can have owners.",
        )

    owners = await lore_service.list_lore_owners(db, entry.id)
    if not owners:
        return []
    owner_ids = [o.user_id for o in owners]
    members_result = await db.execute(
        sel(CampaignMember, UserModel)
        .join(UserModel, UserModel.id == CampaignMember.user_id)
        .where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id.in_(owner_ids),
        )
    )
    name_by_user_id = {
        member.user_id: user_obj.effective_display_name
        for member, user_obj in members_result.all()
    }
    return [
        LoreOwnerAssignmentResponse(
            user_id=owner.user_id,
            display_name=name_by_user_id.get(owner.user_id, str(owner.user_id)),
            owner_role=owner.owner_role.value
            if hasattr(owner.owner_role, "value")
            else str(owner.owner_role),
        )
        for owner in owners
    ]


@router.put(
    "/{campaign_id}/lore/{entry_id}/owners",
    response_model=list[LoreOwnerAssignmentResponse],
)
async def replace_lore_entry_owners(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    assignments: list[LoreOwnerAssignment],
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[LoreOwnerAssignmentResponse]:
    """Replace explicit owners for a player-character lore entry (GM only)."""
    from app.models.campaign import CampaignMember
    from app.models.lore_entry import LoreEntryOwnerRole, LoreType
    from app.models.user import User as UserModel

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )
    if entry.entry_type != LoreType.player_character:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only a player character's page can have owners.",
        )

    seen: set[uuid.UUID] = set()
    normalized: list[tuple[uuid.UUID, LoreEntryOwnerRole]] = []
    for item in assignments:
        if item.user_id in seen:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="The same person is listed twice as an owner.",
            )
        seen.add(item.user_id)
        try:
            owner_role = LoreEntryOwnerRole(item.owner_role)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Wayside Table doesn't recognize that owner role.",
            )
        normalized.append((item.user_id, owner_role))

    if normalized:
        result = await db.execute(
            sel(CampaignMember, UserModel)
            .join(UserModel, UserModel.id == CampaignMember.user_id)
            .where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.user_id.in_([user_id for user_id, _ in normalized]),
            )
        )
        member_rows = result.all()
        found_ids = {member.user_id for member, _user_obj in member_rows}
        missing_ids = [
            str(user_id) for user_id, _ in normalized if user_id not in found_ids
        ]
        if missing_ids:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Every owner must be a member of this campaign. These aren't: {', '.join(missing_ids)}.",
            )
        display_name_by_user_id = {
            member.user_id: user_obj.effective_display_name
            for member, user_obj in member_rows
        }
    else:
        display_name_by_user_id = {}

    owners = await lore_service.replace_lore_owners(db, entry, normalized)
    return [
        LoreOwnerAssignmentResponse(
            user_id=owner.user_id,
            display_name=display_name_by_user_id.get(owner.user_id, str(owner.user_id)),
            owner_role=owner.owner_role.value
            if hasattr(owner.owner_role, "value")
            else str(owner.owner_role),
        )
        for owner in owners
    ]


async def _conflict(
    db: AsyncSession, entry_id: uuid.UUID, campaign_id, reader, user: User
):
    """IS-049's 409: who saved since, and the page as it now is, for this
    reader — "she sees both and chooses". Nothing was saved."""
    from app.models.lore_entry_version import LoreEntryVersion

    latest = await db.scalar(
        sel(LoreEntryVersion.edited_by)
        .where(LoreEntryVersion.lore_entry_id == entry_id)
        .order_by(LoreEntryVersion.created_at.desc())
        .limit(1)
    )
    current = await lore_service.get_lore_entry(db, entry_id, campaign_id, fresh=True)
    name = reader.roster.name(latest) if latest else None
    if current is None:
        detail = "This page was deleted while you were editing. Nothing was saved."
    elif latest == reader.viewer.user_id:
        detail = (
            "You saved this page somewhere else while you were editing. "
            "Wayside Table didn't save over it."
        )
    elif name:
        detail = f"{name} saved this page while you were editing. Wayside Table didn't save over it."
    else:
        detail = "This page changed while you were editing. Wayside Table didn't save over it."
    content: dict = {"detail": detail, "current": None}
    if current is not None and wiki_audience.can_see_page(reader.viewer, current):
        out = _lore_response(current, reader=reader)
        # The editor goes on from this copy, so it is the whole of one.
        await _with_infobox(db, out, current, reader, user)
        content["current"] = out.model_dump(mode="json")
    return JSONResponse(status_code=status.HTTP_409_CONFLICT, content=content)


async def _article_links(db, campaign_id, entry_out, viewer, names) -> list[dict]:
    """What each name in the body and the facts means to this reader (D296),
    then the pages a fact links to by id that they may open, once each."""
    rows = await wiki_links.links_for(
        db,
        campaign_id,
        "\n\n".join(
            [
                entry_out.text or "",
                *(
                    str(f.get("value") or "")
                    for f in entry_out.sidebar_fields or []
                    if isinstance(f, dict)
                ),
            ]
        ),
        viewer,
        names,
    )
    have = {r.get("entry_id") for r in rows if r.get("state") == "page"}
    for row in await wiki_links.fact_links(db, viewer, entry_out.sidebar_fields, names):
        if row["entry_id"] not in have:
            rows.append(row)
    return rows


async def _rewrite_links_to(
    db: AsyncSession,
    entry,
    old_title: str,
    new_title: str,
    reader: _PageReader,
) -> int:
    """IS-037: the pages that link to *entry* by its old name, rewritten to
    the new one — each one the writer may edit, and each as a new version.
    The old name stays as another name, so every other link still works."""
    rewritten = 0
    # In one order, so two renames at once can't each wait for the other's page.
    for page_id in sorted(await wiki_links.pages_linking(db, entry.id, old_title)):
        page = await lore_service.get_lore_entry(
            db, page_id, entry.campaign_id, for_update=True
        )
        if (
            page is None
            or page.proposed_by_bot
            or not wiki_audience.can_see_page(reader.viewer, page)
            or reader.right(page) != wiki_edit.EDIT
        ):
            continue
        before = page.body
        body = wiki_links.rewrite_link_names(before, old_title, new_title)
        if body == wiki_text.normalise(before):
            continue
        await lore_service.update_lore_entry(
            db, page, {"body": body}, editor_id=reader.viewer.user_id
        )
        # Counted only where the writer can see the change: a link inside a
        # block they can't read is renamed too, but they aren't told of it.
        if wiki_text.render_for(
            body, reader.viewer, reader.roster
        ) != wiki_text.render_for(before, reader.viewer, reader.roster):
            rewritten += 1
    return rewritten


@router.patch("/{campaign_id}/lore/{entry_id}", response_model=LoreEntryResponse)
async def update_lore_entry(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    data: LoreEntryUpdate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreEntryResponse:
    """Update a lore entry: lane 6c's one Save.

    The text (lane 8): send ``text`` — the whole page as the writer reads
    it — or one of its sections (``section`` and that section's ``text``,
    IS-048), or the old page's boxes (``body``, ``gm_notes``,
    ``player_private_notes``), which are read out of and written back into
    the text. Either way every block the writer can't see is put back where
    it was (``wiki_text.merge_edit``), and a block they may not write is a
    422 with its line. The facts and the timeline save in the same request; the stat
    block is the sheet's (a ``stats`` here is a 422). ``audience`` is the GM's to set.

    **Who may** is the campaign's Who may edit (lane 8 PR 2a,
    ``wiki_edit``). Where players suggest, a player's save is kept as a
    suggestion for the GMs instead (202), and the page doesn't change.

    **One Save** (IS-049): with ``base_version_id``, a save that started
    from an older version of the page is a 409 carrying the page as it now
    is, and nothing is saved. **A rename** keeps the old name as another
    name (IS-036), offers D72's choice when another page has the new name,
    and with ``rewrite_links`` changes the links on the pages that use the
    old name (IS-037).
    """
    from app.models.lore_entry import LoreEntry, LoreType

    _refuse_stats(data)

    reader = await _page_reader(db, campaign_id, current_user.id)
    entry = await _readable_entry(db, campaign_id, entry_id, reader)
    is_gm = reader.is_gm
    owner_role = _lore_owner_role(entry, current_user.id)
    updates = data.model_dump(exclude_unset=True)
    session_appearance_ids = updates.pop("session_appearance_ids", None)
    audience_wire = updates.pop("audience", None) if "audience" in updates else None
    wants_audience = "audience" in data.model_fields_set
    base_version_id = updates.pop("base_version_id", None)
    section = updates.pop("section", None)
    rewrite_links = bool(updates.pop("rewrite_links", False))
    updates.pop("name_clash", None)
    # Whoever may rename the page chooses what the old name becomes (#1377):
    # a player renaming their own character after a transition needs "a name
    # change" as much as a GM does, and an old name kept as a plain alias would
    # stay public. A former name starts GM-only either way.
    rename_kind = updates.pop("rename_kind", None)
    if updates.get("image_url") is not None and not (
        image_service.is_own_picture_url(updates["image_url"])
        or image_service.is_legacy_url(updates["image_url"])
    ):
        # A picture is an upload (#1138, D297): an address on another server
        # would be fetched by every reader's browser. A web address is
        # fetched and stored by the server, at .../image/from-url.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A page's picture is uploaded, or fetched from a web address.",
        )
    right = None if entry.proposed_by_bot and not is_gm else reader.right(entry)
    if right is None:
        raise _refuse_edit(reader)
    _check_infobox_writes(entry, updates, is_gm)
    if updates.get("image_map_id") is not None and not await wiki_facts.check_map(
        db, campaign_id, updates["image_map_id"]
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=_NOT_THIS_CAMPAIGNS_MAP,
        )
    await _validate_session_in_campaign(
        db,
        campaign_id,
        updates.get("linked_session_id"),
        *(session_appearance_ids or ()),
    )
    if not is_gm:
        allowed_fields = {
            "title",
            "pronouns",
            "body",
            "text",
            "sidebar_fields",
            "timeline_events",
            "facts_dismissed",
        }
        if owner_role == "primary":
            allowed_fields.add("player_private_notes")
        disallowed = set(updates) - allowed_fields
        if disallowed or session_appearance_ids is not None or wants_audience:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can't edit those fields on this page.",
            )
        if "title" in updates and wiki_audience.is_unidentified(entry):
            # IS-122/#912: a player only ever sees the party's name for an
            # item that isn't identified yet, never its real title — so a
            # save can't be trusted to know the real one exists, let alone
            # mean to change it. Sending back what she was shown is a no-op
            # (the editor round-trips it); anything else is refused outright
            # rather than silently discarded, since the request tried to
            # write a title she can't read.
            sent_title = (updates["title"] or "").strip()
            if sent_title == wiki_audience.title_for(entry, reader.viewer):
                updates.pop("title")
            else:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You can't rename this until it's identified.",
                )

    if base_version_id is not None:
        # Held until this request ends, so two saves from the same version
        # can't both pass the check.
        now = await db.scalar(
            sel(LoreEntry.version_id).where(LoreEntry.id == entry.id).with_for_update()
        )
        if now != base_version_id:
            return await _conflict(db, entry.id, campaign_id, reader, current_user)

    legacy_keys = {"body", "gm_notes", "player_private_notes"} & set(updates)
    if "text" in updates and legacy_keys:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Send the page's text, or its old boxes, not both.",
        )
    if section is not None:
        if "text" not in updates:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Send the section's text with it.",
            )
        view = wiki_text.render_for(entry.body, reader.viewer, reader.roster)
        try:
            updates["text"] = wiki_text.replace_section(
                view, section, updates["text"] or ""
            )
        except KeyError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="That section isn't on the page anymore. Reload it.",
            ) from None
    edited: str | None = None
    if "text" in updates or legacy_keys:
        if "text" in updates:
            edited = updates.pop("text") or ""
        else:
            _rendered, split = _legacy_view(entry, reader)
            edited = wiki_text.compose_legacy(
                updates.pop("gm_notes") if "gm_notes" in updates else split.gm_notes,
                (updates.pop("body") or "") if "body" in updates else split.body,
                updates.pop("player_private_notes")
                if "player_private_notes" in updates
                else split.private_notes,
                split.private_header
                or await wiki_audience.private_notes_header(db, entry),
            )
        try:
            updates["body"] = wiki_text.merge_edit(
                entry.body, edited, reader.viewer, reader.roster
            )
        except wiki_text.WikiTextError as exc:
            raise _text_error(exc) from None
        if updates["body"] == entry.body:
            updates.pop("body")

    sidebar_in = timeline_in = None
    if "sidebar_fields" in updates:
        sidebar_in = _normalise_item_audiences(
            await _normalise_sidebar_fields(
                db, campaign_id, data.sidebar_fields, stored=entry.sidebar_fields
            ),
            reader,
            owner_role=owner_role,
            existing=wiki_audience.visible_items(
                reader.viewer, entry.sidebar_fields, entry
            ),
        )
        updates["sidebar_fields"] = _merge_hidden_items(
            entry.sidebar_fields, sidebar_in, entry, reader
        )
    if "timeline_events" in updates:
        timeline_in = _normalise_item_audiences(
            await _normalise_timeline_events(
                db, campaign_id, data.timeline_events, stored=entry.timeline_events
            ),
            reader,
            owner_role=owner_role,
            existing=wiki_audience.visible_items(
                reader.viewer, entry.timeline_events, entry
            ),
        )
        updates["timeline_events"] = _merge_hidden_items(
            entry.timeline_events, timeline_in, entry, reader
        )

    if right == wiki_edit.SUGGEST:
        # IS-054: kept for the GMs as this player's suggestion; the page is
        # as it was. What they wrote is kept as *their* view, and merged as
        # them when a GM accepts it.
        from app.services import draft_service

        view = wiki_text.render_for(entry.body, reader.viewer, reader.roster)
        draft = await draft_service.suggest_edit(
            db,
            entry,
            suggested_by=current_user.id,
            title=(updates.get("title") or entry.title).strip() or entry.title,
            pronouns=updates.get("pronouns", entry.pronouns),
            text=wiki_text.normalise(edited) if edited is not None else view,
            sidebar_fields=sidebar_in,
            timeline_events=timeline_in,
        )
        await db.commit()
        return _suggested(draft_id=draft.id).response

    other = other_title = None
    old_title = entry.title
    if "title" in updates:
        updates["title"] = (updates["title"] or "").strip()
        if not updates["title"]:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A page needs a name.",
            )
        if wiki_links.key(updates["title"]) == wiki_links.key(entry.title):
            if updates["title"] == entry.title:
                updates.pop("title")
        else:
            try:
                updates["title"], other, other_title = await _settle_name(
                    db,
                    campaign_id,
                    title=updates["title"],
                    entry_type=_kind_of(entry),
                    reader=reader,
                    choice=data.name_clash,
                    exclude=entry.id,
                )
            except _JSONAnswer as exc:
                return exc.response
    if "entry_type" in updates:
        try:
            updates["entry_type"] = LoreType(updates["entry_type"])
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"That isn't a page type. Use one of: {[t.value for t in LoreType]}.",
            )
    audience = None
    if wants_audience:
        try:
            audience = wiki_audience.audience_from_request(
                audience_wire, reader.roster, current_user.id
            )
        except AudienceError as exc:
            raise _audience_error(exc) from None
    if updates:
        entry = await lore_service.update_lore_entry(
            db,
            entry,
            updates,
            editor_id=current_user.id,
            rename_kind=rename_kind,
            audience=audience,
        )
    elif audience is not None:
        await wiki_feed.change_audience(db, entry, audience, actor_id=current_user.id)
        await db.commit()
    if other is not None and other_title:
        # D72: the other page carries its kind too; its bare name is an
        # alias of neither, and opens the disambiguation page.
        await lore_service.update_lore_entry(
            db,
            other,
            {"title": other_title},
            editor_id=current_user.id,
            keep_old_title=False,
        )
    rewritten = None
    if rewrite_links and entry.title != old_title:
        rewritten = await _rewrite_links_to(db, entry, old_title, entry.title, reader)
    if session_appearance_ids is not None:
        await lore_service.set_session_appearances(db, entry.id, session_appearance_ids)
    db.expire(entry, ["audience_people"])
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id) or entry
    await sheet_service.refresh_projections(db, [entry])
    out = _lore_response(entry, reader=reader)
    await _with_sheets(db, [out], reader)
    await _with_infobox(db, out, entry, reader, current_user)
    out.links_rewritten = rewritten
    return out


@router.get("/{campaign_id}/lore/{entry_id}/sections/{index}")
async def get_lore_section(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    index: int,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """One section of the page as the reader reads it (IS-048: a phone edits
    one heading's section at a time). Save it back with ``PATCH`` and
    ``section``, sending ``version_id`` as ``base_version_id``."""
    reader = await _page_reader(db, campaign_id, current_user.id)
    entry = await _readable_entry(db, campaign_id, entry_id, reader)
    view = wiki_text.render_for(entry.body, reader.viewer, reader.roster)
    found = [s for s in wiki_text.sections(view) if s.index == index]
    if not found:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That section isn't on this page.",
        )
    return {
        "index": index,
        "level": found[0].level,
        "title": found[0].title,
        "text": wiki_text.section_text(view, index),
        "version_id": entry.version_id,
    }


def _note_out(note) -> dict:
    return {
        "body": note.body if note else "",
        "updated_at": note.updated_at.isoformat() if note else None,
    }


@router.get("/{campaign_id}/lore/{entry_id}/notes")
async def get_lore_personal_note(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """ "Your notes" (IS-105): the caller's own, private notes on this page."""
    reader = await _page_reader(db, campaign_id, current_user.id)
    await _readable_entry(db, campaign_id, entry_id, reader)
    note = await wiki_notes.get_note(db, current_user.id, entry_id)
    return _note_out(note)


@router.put("/{campaign_id}/lore/{entry_id}/notes")
async def set_lore_personal_note(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    data: PersonalNoteIn,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    reader = await _page_reader(db, campaign_id, current_user.id)
    await _readable_entry(db, campaign_id, entry_id, reader)
    note = await wiki_notes.set_note(db, current_user.id, entry_id, data.body)
    return _note_out(note)


@router.get("/{campaign_id}/lore/{entry_id}/notes/{user_id}")
async def get_someone_elses_lore_personal_note(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """D197: a GM may read anyone's notes, the same rule as D97's session
    notes ("Just you and Dana")."""
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )
    note = await wiki_notes.get_note(db, user_id, entry_id)
    return _note_out(note)


@router.post(
    "/{campaign_id}/lore/{entry_id}/versions/{version_id}/restore",
    status_code=status.HTTP_200_OK,
)
async def restore_lore_version(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    version_id: uuid.UUID,
    if_version_id: uuid.UUID | None = None,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Roll a lore entry back to one of its earlier versions (#408).

    ``if_version_id`` (D301, Wiki health's Undo): put it back only if the page
    is still at that version; otherwise 409 and nothing changes.

    The version history has always been visible and never actionable, so
    recovering from a bad edit meant copying an old body out of the history
    view and pasting it back field by field — with the sidebar and timeline
    JSON left to reconstruct by hand, or simply lost.

    Restoring snapshots the current state first, so the restore is itself a
    version and is itself undoable. D69: the GM, and a character's own
    player on their own page, from the versions their History shows (#1644);
    everyone else's write path stays through the ordinary save.
    """
    reader = await _page_reader(db, campaign_id, current_user.id)
    entry = await _readable_entry(db, campaign_id, entry_id, reader)
    if not reader.is_gm and not reader.roster.plays_page(current_user.id, entry.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can't restore an earlier version of this page.",
        )

    from app.models.lore_entry import LoreEntry

    # Held until this request ends, and the page read again under the lock, so
    # the snapshot taken before the restore is the page as it is now.
    await db.execute(
        sel(LoreEntry.version_id).where(LoreEntry.id == entry.id).with_for_update()
    )
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id, fresh=True)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )
    if if_version_id is not None and entry.version_id != if_version_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The page has changed since. See its History.",
        )

    # Scoped to this entry, so a version id belonging to another entry — or
    # another campaign — cannot be written over this one.
    version = await lore_service.get_lore_version(db, version_id, entry_id)
    if version is not None and not reader.is_gm:
        shown = wiki_history.readable_versions(
            reader.viewer, await lore_service.list_lore_versions(db, entry_id), entry
        )
        version = version if version in shown else None
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that version. Check the link and try again.",
        )

    if reader.is_gm:
        entry = await lore_service.restore_lore_version(
            db, entry, version, editor_id=current_user.id
        )
    else:
        # A player's restore is her own save wearing a different hat: it must
        # keep every block she can't see exactly as the live page has it,
        # never the old version's — the same guarantee an ordinary PATCH
        # gives (headline 3). Only the text moves; the facts, timeline and
        # stats she can't fully audit stay as they are.
        try:
            merged_body = wiki_text.merge_edit(
                entry.body,
                wiki_text.render_for(version.body, reader.viewer, reader.roster),
                reader.viewer,
                reader.roster,
                writer=reader.viewer,
            )
        except wiki_text.WikiTextError as exc:
            raise _text_error(exc) from None
        entry = await lore_service.update_lore_entry(
            db, entry, {"body": merged_body}, editor_id=current_user.id
        )

    from app.services import audit_service

    await audit_service.log_event(
        db,
        event="lore.version_restored",
        description=f"Page '{entry.title}' restored to an earlier version",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="lore_entry",
        target_id=str(entry_id),
        context={"version_id": str(version_id)},
    )
    await db.commit()

    # Re-fetch rather than refresh: the commit expires the instance, and
    # _lore_response reads relationships (aliases, owners, appearances) that a
    # refresh does not reload — touching one then raises MissingGreenlet from
    # a lazy load with no greenlet to run in. get_lore_entry eager-loads them.
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id) or entry

    return _lore_response(
        entry, reader=await _page_reader(db, campaign_id, current_user.id)
    )


@router.delete(
    "/{campaign_id}/lore/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_lore_entry(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Move a lore entry to the trash (GM only).

    Recoverable for the grace period (#408); `purge_trashed_lore_entries` does
    the permanent deletion afterwards. Still a 204 — from the caller's side the
    entry is gone, and the frontend does not need to care which kind of gone.
    """
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )
    await lore_service.delete_lore_entry(db, entry, deleted_by=current_user.id)

    from app.services import audit_service

    await audit_service.log_event(
        db,
        event="lore.entry_trashed",
        description=f"Page '{entry.title}' moved to the trash",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="lore_entry",
        target_id=str(entry_id),
    )
    await db.commit()


@router.get("/{campaign_id}/lore-trash")
async def list_lore_trash(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    """Entries waiting to be purged, with when each stops being recoverable.

    The countdown comes from ``retention.trash_purge_at``, the same function
    the purge itself uses, so what a GM is shown and what actually happens
    cannot drift apart.
    """
    from app.retention import trash_purge_at
    from app.services.settings_service import get_trash_retention_days

    retention_days = await get_trash_retention_days(db)
    entries = await lore_service.list_trashed_lore_entries(db, campaign_id)
    return [
        {
            "id": str(e.id),
            "title": e.title,
            "entry_type": (
                e.entry_type.value if hasattr(e.entry_type, "value") else e.entry_type
            ),
            "deleted_at": e.deleted_at.isoformat() if e.deleted_at else None,
            "purge_at": (
                at.isoformat()
                if (at := trash_purge_at(e.deleted_at, retention_days))
                else None
            ),
        }
        for e in entries
    ]


@router.post("/{campaign_id}/lore/{entry_id}/restore", status_code=status.HTTP_200_OK)
async def restore_lore_entry(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Take a lore entry back out of the trash (#408).

    One of only two callers that may look at a trashed entry — this and the
    purge. Everything else gets the live set.
    """
    await trash_service.lock_row(db, LoreEntry, entry_id)
    entry = await lore_service.get_lore_entry(
        db, entry_id, campaign_id, include_deleted=True
    )
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )
    if entry.deleted_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That page isn't in the trash.",
        )

    entry = await lore_service.restore_lore_entry(
        db, entry, restored_by=current_user.id
    )

    from app.services import audit_service

    await audit_service.log_event(
        db,
        event="lore.entry_restored",
        description=f"Page '{entry.title}' restored from the trash",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="lore_entry",
        target_id=str(entry_id),
    )
    await db.commit()

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id) or entry
    return _lore_response(
        entry, reader=await _page_reader(db, campaign_id, current_user.id)
    )


@router.post("/{campaign_id}/lore/{entry_id}/approve", response_model=LoreEntryResponse)
async def approve_lore_entry(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreEntryResponse:
    """Approve a bot-proposed lore entry, making it visible to all members (GM only)."""
    from app.models.lore_entry import LoreEntry
    from app.services import settings_service
    from sqlalchemy import select as sel
    from sqlalchemy.orm import selectinload

    # `deleted_at IS NULL` because this is one of the few proposal paths that
    # does not funnel through `lore_service.get_lore_entry`, which applies it
    # for everyone else (#630). Approving a trashed proposal used to flip
    # `proposed_by_bot` to False while leaving `deleted_at` set, producing an
    # entry that is neither a proposal nor visible anywhere — sitting in the
    # trash, counting down to the purge, with the GM shown a success response.
    # A stale tab or a replayed request is all it takes; the listing itself
    # filters correctly, so the id simply has to be a little out of date.
    entry = await db.scalar(
        sel(LoreEntry)
        .options(selectinload(LoreEntry.session_appearances))
        .where(
            LoreEntry.id == entry_id,
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.proposed_by_bot == True,  # noqa: E712
            LoreEntry.deleted_at.is_(None),
        )
    )
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that suggestion. Check the link and try again.",
        )
    llm_cfg = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    try:
        approved = await lore_service.approve_lore_proposal(db, entry, llm_cfg=llm_cfg)
    except (lore_service.PageChangedError, lore_service.PageInTrashError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except wiki_text.WikiTextError as exc:
        raise _text_error(exc) from None
    if (
        not hasattr(approved, "session_appearances")
        or approved.session_appearances is None
    ):
        approved = (
            await lore_service.get_lore_entry(db, approved.id, campaign_id) or approved
        )
    return _lore_response(approved, reader=await _page_reader(db, campaign_id, _.id))
