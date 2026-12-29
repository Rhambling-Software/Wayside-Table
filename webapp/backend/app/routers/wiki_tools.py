"""The wiki's settings, templates, suggestions and upkeep.

Part of what was one file, ``campaigns.py`` (#1669). Mounted under
``/api/campaigns`` with the others.
"""

from typing import Literal
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_campaign_member, require_gm
from app.auth.limits import FETCHES
from app.database import get_db
from app.limiter import limiter
from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry
from app.models.user import User
from app.pagination import Pagination, pagination
from app.routers.lore import _conflict
from app.routers.lore_common import (
    LoreEntryResponse,
    LoreTimelineEventInput,
    _NOT_THIS_CAMPAIGNS_MAP,
    _PageReader,
    _audience_error,
    _kind_of,
    _lore_response,
    _normalise_item_audiences,
    _normalise_timeline_events,
    _page_reader,
    _readable_entry,
    _refuse_edit,
    _text_error,
    _with_infobox,
    _with_sheets,
)
from app.routers.lore_drafts import _draft_response
from app.schemas.fill import FillCompanyIn, FillPageIn, FillRollIn, FillSaveIn
from app.services import (
    audit_service,
    fact_suggestions,
    fill_service,
    lore_service,
    media_limits,
    sheet_service,
    wiki_audience,
    wiki_edit,
    wiki_facts,
    wiki_feed,
    wiki_health,
    wiki_settings_service,
    wiki_text,
)
from app.services.audience_service import AudienceError, load_roster


router = APIRouter()


@router.get("/{campaign_id}/lore/suggestions")
async def list_lore_suggestions(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    """Players' suggested edits waiting for a GM (IS-054, GM only), oldest
    first. A suggested *new* page waits with the proposals
    (``GET /lore/proposals``); each of these is a draft, reviewed, accepted
    and discarded through the page's ``/drafts/{draft_id}`` routes."""
    from app.services import draft_service

    roster = await load_roster(db, campaign_id)
    out = []
    for draft, entry in await draft_service.list_suggestions(db, campaign_id):
        response = _draft_response(draft, entry).model_dump(mode="json")
        response.update(
            entry_title=entry.title,
            entry_type=_kind_of(entry),
            suggested_by={
                "user_id": draft.suggested_by,
                "name": roster.name(draft.suggested_by) or "Deleted user",
            },
        )
        out.append(response)
    return out


# ── Settings → Wiki (CAMP-14, #779) ──────────────────────────────────────────


class ReputationLevelIn(BaseModel):
    id: uuid.UUID | None = None
    name: str = Field(max_length=200)


class WikiSettingsUpdate(BaseModel):
    """``PATCH /campaigns/{id}/wiki/settings`` (GM only). ``reputation_levels``
    null goes back to Pathfinder's seven."""

    edit_mode: Literal["gm_only", "own_pages", "everyone", "suggest"] | None = None
    #: "Who can add pictures and files" (#1181): ``editors`` (everyone who can
    #: edit the page, the default) or ``gm_only``.
    media_add_mode: Literal["editors", "gm_only"] | None = None
    reputation_levels: list[ReputationLevelIn] | None = None


class WikiTemplateIn(BaseModel):
    text: str = Field(max_length=20000)


async def _wiki_settings_out(
    db: AsyncSession, campaign_id: uuid.UUID, reader: _PageReader
) -> dict:
    levels = await wiki_settings_service.reputation_levels(db, campaign_id)
    return {
        "edit_mode": reader.edit_mode,
        "media_add_mode": await media_limits.media_add_mode(db, campaign_id),
        "reputation_levels": [
            {"id": level.id, "position": level.position, "name": level.name}
            for level in levels
        ]
        or [
            {"id": None, "position": i, "name": name}
            for i, name in enumerate(
                wiki_settings_service.DEFAULT_REPUTATION_LEVELS, start=1
            )
        ],
        "reputation_levels_are_default": not levels,
        # What a new page from this reader does: "edit", "suggest" or null.
        "viewer_may_create": wiki_edit.create_right(reader.edit_mode, reader.viewer),
    }


@router.get("/{campaign_id}/wiki/settings")
async def get_wiki_settings(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Settings → Wiki: who may edit, and the reputation levels (any member:
    the pages read both)."""
    reader = await _page_reader(db, campaign_id, current_user.id)
    return await _wiki_settings_out(db, campaign_id, reader)


@router.patch("/{campaign_id}/wiki/settings")
async def update_wiki_settings(
    campaign_id: uuid.UUID,
    data: WikiSettingsUpdate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Change who may edit the wiki, or the reputation levels (GM only)."""
    fields = data.model_fields_set
    if "edit_mode" in fields and data.edit_mode is not None:
        campaign = await db.get(Campaign, campaign_id)
        if campaign.wiki_edit_mode != data.edit_mode:
            before = campaign.wiki_edit_mode
            campaign.wiki_edit_mode = data.edit_mode
            await audit_service.log_event(
                db,
                event="campaign.wiki_edit_mode_changed",
                description=(
                    f"Who may edit the wiki changed from {before} to {data.edit_mode}"
                ),
                actor_id=current_user.id,
                campaign_id=campaign_id,
                target_type="campaign",
                target_id=str(campaign_id),
                context={"from": before, "to": data.edit_mode},
            )
    if "media_add_mode" in fields and data.media_add_mode is not None:
        campaign = await db.get(Campaign, campaign_id)
        if campaign.media_add_mode != data.media_add_mode:
            before = campaign.media_add_mode
            campaign.media_add_mode = data.media_add_mode
            await audit_service.log_event(
                db,
                event="campaign.media_add_mode_changed",
                description=(
                    "Who can add pictures and files changed from "
                    f"{before} to {data.media_add_mode}"
                ),
                actor_id=current_user.id,
                campaign_id=campaign_id,
                target_type="campaign",
                target_id=str(campaign_id),
                context={"from": before, "to": data.media_add_mode},
            )
    if "reputation_levels" in fields:
        if data.reputation_levels is None:
            await wiki_settings_service.set_reputation_levels(db, campaign_id, None)
        else:
            try:
                levels = wiki_settings_service.clean_levels(
                    [level.model_dump() for level in data.reputation_levels]
                )
            except wiki_settings_service.LevelsError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
                ) from None
            await wiki_settings_service.set_reputation_levels(db, campaign_id, levels)
    await db.commit()
    reader = await _page_reader(db, campaign_id, current_user.id)
    return await _wiki_settings_out(db, campaign_id, reader)


@router.get("/{campaign_id}/wiki/recent")
async def get_wiki_recent(
    campaign_id: uuid.UUID,
    filter: str | None = Query(default=None),
    cursor: str | None = Query(default=None, max_length=200),
    limit: int = Query(
        default=wiki_feed.DEFAULT_LIMIT, ge=1, le=wiki_feed.DEFAULT_LIMIT
    ),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Recent changes (IS-051, D60): one feed, filtered per reader. Nobody
    learns that something they cannot see has changed."""
    if filter is not None and filter not in wiki_feed.FILTER_KINDS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Wayside Table doesn't recognize that filter.",
        )
    reader = await _page_reader(db, campaign_id, current_user.id)
    try:
        changes, next_cursor = await wiki_feed.list_recent(
            db,
            campaign_id,
            reader.viewer,
            reader.roster,
            filter=filter,
            cursor=cursor,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from None
    return {
        "items": [
            {
                "id": str(c.id),
                "kind": c.kind,
                "lore_entry_id": str(c.lore_entry_id),
                "title": c.title,
                "actor_id": str(c.actor_id) if c.actor_id else None,
                "session_id": str(c.session_id) if c.session_id else None,
                "created_at": c.created_at.isoformat(),
                "is_gm_only": c.is_gm_only,
            }
            for c in changes
        ],
        "next_cursor": next_cursor,
    }


@router.get("/{campaign_id}/wiki/suggested-facts")
async def get_suggested_facts(
    campaign_id: uuid.UUID,
    type: str = Query(max_length=50),
    entry_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """The facts a page of this type starts with in this campaign's system
    (#1279, D319): the editor reads it when the type changes.

    With ``entry_id`` (a page this reader may read) each fact carries the
    value Wayside Table already knows for that page, for this reader; the
    page's removed facts are left out. Without it, nothing is known.
    """
    from app.models.lore_entry import LoreType

    try:
        entry_type = LoreType(type)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"That isn't a page type. Use one of: {[t.value for t in LoreType]}.",
        ) from None
    reader = await _page_reader(db, campaign_id, current_user.id)
    entry = None
    if entry_id is not None:
        entry = await _readable_entry(db, campaign_id, entry_id, reader)
    campaign = await db.get(Campaign, campaign_id)
    out = await wiki_facts.facts_out(
        db,
        campaign=campaign,
        entry_type=entry_type.value,
        entry=entry,
        dismissed=list(entry.facts_dismissed or []) if entry is not None else [],
        viewer=reader.viewer,
        roster=reader.roster,
        user=current_user,
    )
    out.pop("dismissed")
    return out


# ── Fill it in (#1328, docs/design/fill-it-in.md) ────────────────────────────
#
# Who may call: the people who may make pages (``wiki_edit.create_right``). A
# GM always; a player where the campaign lets players write or suggest, and
# under "players suggest" Save makes proposals, as a hand-made page does.


async def _fill_reader(
    db: AsyncSession, campaign_id: uuid.UUID, current_user: User
) -> tuple[_PageReader, str]:
    reader = await _page_reader(db, campaign_id, current_user.id)
    right = wiki_edit.create_right(reader.edit_mode, reader.viewer)
    if right is None:
        raise _refuse_edit(reader)
    return reader, right


@router.post("/{campaign_id}/wiki/fill/roll")
@limiter.limit("60/minute")
async def fill_roll(
    request: Request,
    campaign_id: uuid.UUID,
    data: FillRollIn,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """One suggested fact rolled, or the rest of the page. Stateless: nothing
    is written."""
    reader, _right = await _fill_reader(db, campaign_id, current_user)
    return await fill_service.roll(db, campaign_id, reader, data)


@router.post("/{campaign_id}/wiki/fill/company")
@limiter.limit("60/minute")
async def fill_company(
    request: Request,
    campaign_id: uuid.UUID,
    data: FillCompanyIn,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """The company template's draft: a business and its people. Stateless."""
    reader, _right = await _fill_reader(db, campaign_id, current_user)
    return await fill_service.roll_company(db, campaign_id, reader, data)


async def _fill_extras(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    page: "FillPageIn",
    reader: _PageReader,
    entry_type_value: str,
) -> dict:
    """What the editor's new page takes besides text and facts (audience,
    pronouns, timeline, caption, picture, removed suggestions), checked the way
    ``POST /lore`` checks a hand-made page, before anything is written."""
    from app.models.lore_entry import LoreType
    from pydantic import ValidationError

    present = bool(
        page.audience is not None
        or (page.pronouns or "").strip()
        or page.timeline_events
        or (page.image_caption or "").strip()
        or page.image_map_id is not None
        or page.facts_dismissed
    )
    if page.id is not None:
        if present:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Only a new page takes those fields here.",
            )
        return {}
    own_handout = (
        not reader.is_gm
        and entry_type_value == LoreType.document.value
        and page.audience is not None
        and page.audience.kind == "mine"
    )
    if not reader.is_gm and (
        (page.audience is not None and not own_handout)
        or page.image_map_id is not None
        or (page.image_caption or "").strip()
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can't set those fields on a new page.",
        )
    if page.image_map_id is not None and not await wiki_facts.check_map(
        db, campaign_id, page.image_map_id
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=_NOT_THIS_CAMPAIGNS_MAP,
        )
    try:
        audience = wiki_audience.audience_from_request(
            page.audience, reader.roster, reader.viewer.user_id
        )
    except AudienceError as exc:
        raise _audience_error(exc) from None
    try:
        events = [
            LoreTimelineEventInput.model_validate(e) for e in page.timeline_events
        ]
    except ValidationError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A timeline event isn't valid.",
        ) from None
    timeline = _normalise_item_audiences(
        await _normalise_timeline_events(db, campaign_id, events),
        reader,
        owner_role=None,
    )
    return {
        "audience": audience,
        "pronouns": (page.pronouns or "").strip() or None,
        "timeline_events": timeline,
        "image_caption": (page.image_caption or "").strip() or None,
        "image_map_id": page.image_map_id,
        "facts_dismissed": wiki_facts.clean_dismissed(page.facts_dismissed),
    }


@router.post("/{campaign_id}/wiki/fill/save", status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def fill_save(
    request: Request,
    campaign_id: uuid.UUID,
    data: FillSaveIn,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Save a draft bundle: the editor's page and the pages it points at, in
    one transaction. A name another page has is a 409 naming the clashing keys;
    nothing is renamed (D72)."""
    reader, right = await _fill_reader(db, campaign_id, current_user)
    extras = await _fill_extras(
        db, campaign_id, data.page, reader, data.page.entry_type.strip()
    )
    try:
        result = await fill_service.save(
            db,
            campaign_id=campaign_id,
            user_id=current_user.id,
            reader=reader,
            right=right,
            data=data,
            extras=extras,
        )
    except fill_service.FillStale:
        return await _conflict(db, data.page.id, campaign_id, reader, current_user)
    except fill_service.FillClash as exc:
        only = exc.clashes[0]["title"] if len(exc.clashes) == 1 else None
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=jsonable_encoder(
                {
                    "detail": (
                        f"{only} is already a page."
                        if only
                        else "Some of those names are already pages."
                    ),
                    "clashes": exc.clashes,
                }
            ),
        )
    await db.commit()
    made = [{"key": k, "id": e.id, "title": e.title} for k, e in result.made]
    if result.suggested:
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content=jsonable_encoder(
                {
                    "detail": wiki_edit.SUGGESTED,
                    "suggested": True,
                    "page_id": result.page.id if result.page else None,
                    "made": made,
                }
            ),
        )
    for entry in result.summarise:
        await lore_service.enqueue_lore_entry_summary(entry)
    entry = await lore_service.get_lore_entry(
        db, result.page.id, campaign_id, fresh=True
    )
    out = _lore_response(entry, reader=reader)
    await _with_sheets(db, [out], reader)
    await _with_infobox(db, out, entry, reader, current_user)
    return {"page": out, "made": made}


class FactSuggestionUse(BaseModel):
    value: str | None = Field(default=None, max_length=1000)


def _fact_error(exc: fact_suggestions.FactSuggestionError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.detail)


async def _fact_result(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    s,
    entry,
    made: dict,
    user: User,
) -> dict:
    """The suggestion as it stands, with the page's new sidebar rows and
    version (the editor sets its row and its base version from these)."""
    from app.models.session import Session as SessionModel

    session = await db.get(SessionModel, s.session_id)
    await sheet_service.refresh_projections(db, [entry])
    reader = await _page_reader(db, campaign_id, user.id)
    return {
        "suggestion": fact_suggestions.suggestion_out(s, session=session, entry=entry),
        "sidebar_fields": wiki_audience.visible_items(
            reader.viewer, entry.sidebar_fields or [], entry
        ),
        "version_id": made.get("version_id") or entry.version_id,
    }


@router.get("/{campaign_id}/wiki/fact-suggestions")
async def list_fact_suggestions(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Facts the sessions may have changed, waiting for a GM (#1280, D323):
    pending only, newest session first, then the page's name."""
    return {"suggestions": await fact_suggestions.list_pending(db, campaign_id)}


@router.post("/{campaign_id}/wiki/fact-suggestions/{suggestion_id}/use")
async def use_fact_suggestion(
    campaign_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    data: FactSuggestionUse | None = None,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """*Use it* / *Change it...*: write the fact as this GM's own, through the
    page's ordinary update (so its history records it), with the suggested
    value or the one sent."""
    try:
        s = await fact_suggestions.get_suggestion(db, campaign_id, suggestion_id)
        entry, made = await fact_suggestions.use(
            db,
            s,
            value=data.value if data else None,
            user_id=current_user.id,
        )
    except fact_suggestions.FactSuggestionError as exc:
        raise _fact_error(exc) from None
    return await _fact_result(db, campaign_id, s, entry, made, current_user)


@router.post("/{campaign_id}/wiki/fact-suggestions/{suggestion_id}/undo")
async def undo_fact_suggestion(
    campaign_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Put the fact back as it was; 409 if it was edited since."""
    try:
        s = await fact_suggestions.get_suggestion(db, campaign_id, suggestion_id)
        entry, made = await fact_suggestions.undo(db, s, user_id=current_user.id)
    except fact_suggestions.FactSuggestionError as exc:
        raise _fact_error(exc) from None
    return await _fact_result(db, campaign_id, s, entry, made, current_user)


@router.post("/{campaign_id}/wiki/fact-suggestions/{suggestion_id}/dismiss")
async def dismiss_fact_suggestion(
    campaign_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """*Not this one*."""
    from app.models.session import Session as SessionModel

    try:
        s = await fact_suggestions.get_suggestion(db, campaign_id, suggestion_id)
        await fact_suggestions.dismiss(db, s, user_id=current_user.id)
    except fact_suggestions.FactSuggestionError as exc:
        raise _fact_error(exc) from None
    session = await db.get(SessionModel, s.session_id)
    entry = await db.get(LoreEntry, s.lore_entry_id)
    return {
        "suggestion": fact_suggestions.suggestion_out(s, session=session, entry=entry)
    }


class LinkMentionIn(BaseModel):
    to: uuid.UUID


@router.post("/{campaign_id}/lore/{entry_id}/link-mention")
async def link_wiki_mention(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    data: LinkMentionIn,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Wiki health's "Link it" (D301): link the first bare mention of page
    ``to`` in this page's text, as this GM's ordinary edit. 409 when the
    mention is no longer there; nothing changes then. ``undo_version_id`` is
    the version to put back (``.../versions/{id}/restore?if_version_id=...``)."""
    try:
        done = await wiki_health.link_mention(
            db, campaign_id, entry_id, data.to, editor_id=current_user.id
        )
    except wiki_health.LinkMentionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from None
    from app.services import audit_service

    await audit_service.log_event(
        db,
        event="lore.mention_linked",
        description="A mention was linked from Wiki health",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="lore_entry",
        target_id=str(entry_id),
        context={
            "to": str(done.target.id),
            "version_id": str(done.version_id),
            "undo_version_id": str(done.undo_version_id),
        },
    )
    await db.commit()
    return {
        "from": {"id": str(done.mentioner.id), "title": done.mentioner.title},
        "to": {"id": str(done.target.id), "title": done.target.title},
        "written": done.written,
        "version_id": str(done.version_id),
        "undo_version_id": str(done.undo_version_id),
    }


class BringPicturesIn(BaseModel):
    #: One picture's address; omitted, every outside picture on the page
    #: (at most ten) is brought in.
    url: str | None = Field(default=None, max_length=2000)


@router.post("/{campaign_id}/lore/{entry_id}/bring-pictures-in", dependencies=[FETCHES])
async def bring_wiki_pictures_in(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    data: BringPicturesIn,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Wiki health's "Bring it in" for "Pictures still on other sites" (#1181):
    download the page's outside pictures once, store them as the page's files,
    and rewrite the text to the stored addresses as this GM's ordinary edit
    (shown in History; ``undo_version_id`` puts it back, as for "Link it").

    ``failed`` lists any picture that could not be fetched, with the reason; it
    stays a link. 409 when the pictures are no longer in the text, 422 when
    none could be brought in (the reason), 429 over the fetch limit (30 a
    person, 60 a campaign, in ten minutes). Nothing changes on an error."""
    try:
        done = await wiki_health.bring_pictures_in(
            db, campaign_id, entry_id, editor_id=current_user.id, url=data.url
        )
    except wiki_health.LinkMentionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from None
    from app.services import audit_service

    await audit_service.log_event(
        db,
        event="lore.pictures_brought_in",
        description="Pictures were brought in from Wiki health",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="lore_entry",
        target_id=str(entry_id),
        context={
            "count": len(done.brought_in),
            "failed": len(done.failed),
            "version_id": str(done.version_id),
            "undo_version_id": str(done.undo_version_id),
        },
    )
    await db.commit()
    return {
        "page": {"id": str(done.page.id), "title": done.page.title},
        "brought_in": done.brought_in,
        "failed": done.failed,
        "remaining": done.remaining,
        "version_id": str(done.version_id),
        "undo_version_id": str(done.undo_version_id),
    }


@router.get("/{campaign_id}/wiki/health")
async def get_wiki_health(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Wiki health (IS-055 to IS-060): five lists, GM-only."""
    report = await wiki_health.report(db, campaign_id)
    return {
        "wanted": report.wanted,
        "unlinked_mentions": report.unlinked_mentions,
        "possible_duplicates": report.possible_duplicates,
        "orphans": report.orphans,
        "stale": report.stale,
        # Pages whose text links a picture on another site (#1181).
        "outside_pictures": report.outside_pictures,
    }


def _template_kind(entry_type: str) -> str:
    if not wiki_settings_service.known_kind(entry_type):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That isn't a kind of page Wayside Table has.",
        )
    return entry_type


@router.get("/{campaign_id}/wiki/templates")
async def list_wiki_templates(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    """What a new page of each kind starts with (IS-046), as this reader
    reads it: a player starting a page gets the template without its GM
    blocks. ``is_default`` is Wayside Table's own."""
    from app.models.lore_entry import LoreType

    reader = await _page_reader(db, campaign_id, current_user.id)
    own = await wiki_settings_service.templates(db, campaign_id)
    out = []
    for kind in LoreType:
        text = own.get(kind.value)
        stored = (
            text
            if text is not None
            else wiki_settings_service.default_template(kind.value)
        )
        out.append(
            {
                "entry_type": kind.value,
                "text": wiki_text.render_for(stored, reader.viewer, reader.roster),
                "is_default": text is None,
            }
        )
    return out


@router.put("/{campaign_id}/wiki/templates/{entry_type}")
async def set_wiki_template(
    campaign_id: uuid.UUID,
    entry_type: str,
    data: WikiTemplateIn,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Change what a new page of this kind starts with (GM only). Its blocks
    are checked like any page's."""
    kind = _template_kind(entry_type)
    reader = await _page_reader(db, campaign_id, current_user.id)
    text = wiki_text.normalise(data.text)
    try:
        wiki_text.check_writable(text, reader.roster, reader.viewer)
    except wiki_text.WikiTextError as exc:
        raise _text_error(exc) from None
    await wiki_settings_service.set_template(db, campaign_id, kind, text)
    await db.commit()
    return {"entry_type": kind, "text": text, "is_default": False}


@router.delete("/{campaign_id}/wiki/templates/{entry_type}")
async def reset_wiki_template(
    campaign_id: uuid.UUID,
    entry_type: str,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """ "Back to Wayside Table's" (GM only)."""
    kind = _template_kind(entry_type)
    await wiki_settings_service.set_template(db, campaign_id, kind, None)
    await db.commit()
    return {
        "entry_type": kind,
        "text": wiki_settings_service.default_template(kind),
        "is_default": True,
    }


# ── Lore entry proposals and parameterised routes ──────────────────────────────


@router.get("/{campaign_id}/lore/proposals", response_model=list[LoreEntryResponse])
async def list_lore_proposals(
    campaign_id: uuid.UUID,
    response: Response,
    page: Pagination = Depends(pagination),
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[LoreEntryResponse]:
    """Return pending bot-proposed lore entries (GM only, paginated)."""
    total = await lore_service.count_bot_proposals(db, campaign_id)
    response.headers["X-Total-Count"] = str(total)
    entries = await lore_service.list_bot_proposals(
        db, campaign_id, limit=page.limit, offset=page.offset
    )
    reader = await _page_reader(db, campaign_id, _.id)
    return [_lore_response(e, reader=reader) for e in entries]
