"""How wiki pages are tied together: relationships, names and other names.

Part of what was one file, ``campaigns.py`` (#1669). Mounted under
``/api/campaigns`` with the others.
"""

from datetime import datetime, timezone
from typing import Literal
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select as sel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_campaign_member, require_gm
from app.database import get_db
from app.models.lore_entry import LoreEntry
from app.models.session import Session
from app.models.user import User
from app.routers.lore_common import (
    LoreEntryResponse,
    _PageReader,
    _audience_error,
    _gm_reader,
    _lore_response,
    _page_reader,
    _suggested,
)
from app.services import (
    lore_service,
    relationship_service,
    wiki_audience,
    wiki_edit,
    wiki_links,
)
from app.services.audience_service import (
    AudienceError,
    AudienceIn,
    Roster,
    from_wire,
    load_roster,
    to_wire,
)


# ── Relationship schemas (inline) ─────────────────────────────────────────────


class LoreRelationshipCreate(BaseModel):
    from_entry_id: uuid.UUID
    to_entry_id: uuid.UUID
    relation_label: str = Field(max_length=200)
    inverse_label: str | None = Field(default=None, max_length=200)
    # Lane 8 PR 2a: who sees it (lane 7's picker; the table by default), and
    # the sessions it started and ended in (IS-085).
    audience: AudienceIn | None = None
    start_session_id: uuid.UUID | None = None
    end_session_id: uuid.UUID | None = None

    @field_validator("relation_label")
    @classmethod
    def validate_relation_label(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("relation_label must not be blank")
        return v


class LoreRelationshipUpdate(BaseModel):
    to_entry_id: uuid.UUID | None = None
    relation_label: str | None = Field(default=None, max_length=200)
    inverse_label: str | None = Field(default=None, max_length=200)
    audience: AudienceIn | None = None
    start_session_id: uuid.UUID | None = None
    end_session_id: uuid.UUID | None = None


class LoreRelationshipResponse(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    from_entry_id: uuid.UUID
    to_entry_id: uuid.UUID
    relation_label: str
    inverse_label: str | None = None
    proposed_by_bot: bool = False
    bot_proposed_at: datetime | None = None
    created_by: uuid.UUID | None = None
    created_at: datetime
    audience: dict | None = None
    start_session_id: uuid.UUID | None = None
    end_session_id: uuid.UUID | None = None

    model_config = {"from_attributes": True}


router = APIRouter()


# ── Lore relationships (literal paths — must precede /{entry_id}) ──────────────


def _rel_response(rel, roster: Roster) -> LoreRelationshipResponse:
    return LoreRelationshipResponse(
        id=rel.id,
        campaign_id=rel.campaign_id,
        from_entry_id=rel.from_entry_id,
        to_entry_id=rel.to_entry_id,
        relation_label=rel.relation_label,
        inverse_label=rel.inverse_label,
        proposed_by_bot=rel.proposed_by_bot,
        bot_proposed_at=rel.bot_proposed_at,
        created_by=rel.created_by,
        created_at=rel.created_at,
        audience=to_wire(relationship_service.relationship_audience(rel), roster),
        start_session_id=rel.start_session_id,
        end_session_id=rel.end_session_id,
    )


async def _rel_readable(db: AsyncSession, rel, reader: _PageReader) -> bool:
    """A relationship a reader may know of: inside its own audience, and
    between two pages they can see (a relationship to a page they can't see
    says it exists)."""
    if reader.is_gm:
        return True
    if not reader.viewer.can_see(relationship_service.relationship_audience(rel)):
        return False
    seen = await wiki_audience.visible_page_ids(
        db, reader.viewer, {rel.from_entry_id, rel.to_entry_id}
    )
    return {rel.from_entry_id, rel.to_entry_id} <= seen


async def _check_rel_sessions(
    db: AsyncSession, campaign_id: uuid.UUID, *session_ids: uuid.UUID | None
) -> None:
    ids = {s for s in session_ids if s is not None}
    if not ids:
        return
    found = set(
        (
            await db.execute(
                sel(Session.id).where(
                    Session.campaign_id == campaign_id, Session.id.in_(ids)
                )
            )
        )
        .scalars()
        .all()
    )
    if found != ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A relationship can start and end only in this campaign's sessions.",
        )


def _rel_audience(wire: AudienceIn | None, reader: _PageReader):
    if wire is None:
        return None
    try:
        return from_wire(wire, reader.roster, writer_id=reader.viewer.user_id)
    except AudienceError as exc:
        raise _audience_error(exc) from None


@router.get(
    "/{campaign_id}/lore/relationships", response_model=list[LoreRelationshipResponse]
)
async def list_lore_relationships(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[LoreRelationshipResponse]:
    """Return approved relationships for a campaign, optionally filtered to a single entry.

    Only relationships the reader may see (lane 8): inside the relationship's
    own audience, and between two pages they can see — a relationship to a
    page they can't see would say the page exists.
    """
    reader = await _page_reader(db, campaign_id, current_user.id)
    if entry_id is not None:
        entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
        if entry is None or not wiki_audience.can_see_page(reader.viewer, entry):
            # A pending proposal, a page they can't see, or an id that does
            # not exist at all — the same empty list an unrelated id gets.
            return []
    rels = await relationship_service.list_relationships(
        db, campaign_id, entry_id=entry_id, viewer=reader.viewer
    )
    if not reader.is_gm:
        seen = await wiki_audience.visible_page_ids(
            db,
            reader.viewer,
            {r.from_entry_id for r in rels} | {r.to_entry_id for r in rels},
        )
        rels = [r for r in rels if r.from_entry_id in seen and r.to_entry_id in seen]
    return [_rel_response(r, reader.roster) for r in rels]


@router.get(
    "/{campaign_id}/lore/relationships/proposals",
    response_model=list[LoreRelationshipResponse],
)
async def list_relationship_proposals(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[LoreRelationshipResponse]:
    """Return pending relationship proposals — the bot's, and players' where
    they suggest (GM only)."""
    roster = await load_roster(db, campaign_id)
    return [
        _rel_response(r, roster)
        for r in await relationship_service.list_bot_proposals(db, campaign_id)
    ]


@router.post(
    "/{campaign_id}/lore/relationships",
    response_model=LoreRelationshipResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_lore_relationship(
    campaign_id: uuid.UUID,
    data: LoreRelationshipCreate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreRelationshipResponse:
    """Create a directed relationship between two lore entries.

    Who may is the from-page's Who may edit (lane 8 PR 2a); where players
    suggest, a player's relationship waits in the GMs' queue (202). Its
    audience is lane 7's picker's — a player's includes them — and it may
    start and end in a session (IS-085).
    """
    reader = await _page_reader(db, campaign_id, current_user.id)
    from_entry = await lore_service.get_lore_entry(db, data.from_entry_id, campaign_id)
    to_entry = await lore_service.get_lore_entry(db, data.to_entry_id, campaign_id)
    if (
        from_entry is None
        or to_entry is None
        or not wiki_audience.can_see_page(reader.viewer, from_entry)
        or not wiki_audience.can_see_page(reader.viewer, to_entry)
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find one or both pages in this campaign.",
        )
    if data.from_entry_id == data.to_entry_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A page can't have a relationship with itself.",
        )
    right = reader.right(from_entry)
    if right is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can't edit this page's relationships.",
        )
    audience = _rel_audience(data.audience, reader)
    await _check_rel_sessions(
        db, campaign_id, data.start_session_id, data.end_session_id
    )
    rel = await relationship_service.create_relationship(
        db,
        campaign_id=campaign_id,
        from_entry_id=data.from_entry_id,
        to_entry_id=data.to_entry_id,
        relation_label=data.relation_label,
        inverse_label=data.inverse_label,
        creator_id=current_user.id,
        audience=audience,
        start_session_id=data.start_session_id,
        end_session_id=data.end_session_id,
        suggested=right == wiki_edit.SUGGEST,
    )
    if right == wiki_edit.SUGGEST:
        return _suggested(relationship_id=rel.id).response
    return _rel_response(rel, reader.roster)


async def _rel_for_writer(
    db: AsyncSession, campaign_id: uuid.UUID, relationship_id: uuid.UUID, reader
):
    """The relationship, for someone who may change it: 404 if they may not
    know of it, 403 unless they may edit its from-page directly."""
    rel = await relationship_service.get_relationship(db, relationship_id, campaign_id)
    if (
        rel is None
        or (rel.proposed_by_bot and not reader.is_gm)
        or not await _rel_readable(db, rel, reader)
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that relationship. Check the link and try again.",
        )
    if not reader.is_gm:
        from_entry = await lore_service.get_lore_entry(
            db, rel.from_entry_id, campaign_id
        )
        if from_entry is None or reader.right(from_entry) != wiki_edit.EDIT:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can't edit this page's relationships.",
            )
    return rel


@router.patch(
    "/{campaign_id}/lore/relationships/{relationship_id}",
    response_model=LoreRelationshipResponse,
)
async def update_lore_relationship(
    campaign_id: uuid.UUID,
    relationship_id: uuid.UUID,
    data: LoreRelationshipUpdate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreRelationshipResponse:
    """Update a relationship's labels, target, audience or span."""
    reader = await _page_reader(db, campaign_id, current_user.id)
    rel = await _rel_for_writer(db, campaign_id, relationship_id, reader)
    updates = data.model_dump(exclude_unset=True)
    audience = None
    if "audience" in updates:
        updates.pop("audience")
        audience = _rel_audience(data.audience, reader) or wiki_audience.TABLE
    if not updates and audience is None:
        return _rel_response(rel, reader.roster)
    if "to_entry_id" in updates:
        if updates["to_entry_id"] == rel.from_entry_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A page can't have a relationship with itself.",
            )
        to_entry = (
            await lore_service.get_lore_entry(db, updates["to_entry_id"], campaign_id)
            if updates["to_entry_id"] is not None
            else None
        )
        if to_entry is None or not wiki_audience.can_see_page(reader.viewer, to_entry):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Wayside Table can't find the other page in this campaign.",
            )
    if "relation_label" in updates:
        updates["relation_label"] = (updates["relation_label"] or "").strip()
        if not updates["relation_label"]:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Enter a label for the relationship.",
            )
    if "inverse_label" in updates and updates["inverse_label"]:
        updates["inverse_label"] = updates["inverse_label"].strip() or None
    await _check_rel_sessions(
        db,
        campaign_id,
        updates.get("start_session_id"),
        updates.get("end_session_id"),
    )
    rel = await relationship_service.update_relationship(
        db, rel, updates, audience=audience
    )
    return _rel_response(rel, reader.roster)


@router.delete(
    "/{campaign_id}/lore/relationships/{relationship_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_lore_relationship(
    campaign_id: uuid.UUID,
    relationship_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Delete a relationship."""
    reader = await _page_reader(db, campaign_id, current_user.id)
    if reader.is_gm:
        # A GM deletes proposals too (Discard in the queue).
        rel = await relationship_service.get_relationship(
            db, relationship_id, campaign_id
        )
        if rel is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Wayside Table can't find that relationship. Check the link and try again.",
            )
    else:
        rel = await _rel_for_writer(db, campaign_id, relationship_id, reader)
    await relationship_service.delete_relationship(db, rel)


@router.post(
    "/{campaign_id}/lore/relationships/{relationship_id}/approve",
    response_model=LoreRelationshipResponse,
)
async def approve_relationship_proposal(
    campaign_id: uuid.UUID,
    relationship_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreRelationshipResponse:
    """Approve a proposed relationship (GM only)."""
    rel = await relationship_service.get_relationship(db, relationship_id, campaign_id)
    if rel is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that relationship. Check the link and try again.",
        )
    if not rel.proposed_by_bot:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This relationship isn't a suggestion.",
        )
    rel = await relationship_service.approve_relationship_proposal(db, rel)
    return _rel_response(rel, await load_roster(db, campaign_id))


# ── Names, suggestions and Settings → Wiki (lane 8 PR 2a; literal paths) ─────


class NameTargetIn(BaseModel):
    """D72: point a shared name at one page (or, with ``entry_id`` null,
    back at the disambiguation page)."""

    name: str = Field(min_length=1, max_length=200)
    entry_id: uuid.UUID | None = None


@router.get("/{campaign_id}/lore/by-name/{name:path}")
async def lore_by_name(
    campaign_id: uuid.UUID,
    name: str,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """What a name means to this reader (D72, IS-399): one page to open, or
    several for the disambiguation page, among the pages they can see.
    ``{name, pages: [{id, title, entry_type, summary}]}``; a name that means
    nothing they can see is a 404, the same as a name nobody has written."""
    reader = await _page_reader(db, campaign_id, current_user.id)
    pages = await wiki_links.pages_named(db, campaign_id, name, reader.viewer)
    if not pages:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No page has that name.",
        )
    return {"name": name.strip(), "pages": pages}


@router.get("/{campaign_id}/lore/name-targets")
async def list_lore_name_targets(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    """The names a GM has pointed at one page (GM only)."""
    from app.models.lore_entry import LoreNameTarget

    rows = (
        await db.execute(
            sel(LoreNameTarget)
            .where(LoreNameTarget.campaign_id == campaign_id)
            .order_by(LoreNameTarget.name_key)
        )
    ).scalars()
    return [{"name": t.name, "entry_id": t.lore_entry_id} for t in rows]


@router.put("/{campaign_id}/lore/name-targets")
async def set_lore_name_target(
    campaign_id: uuid.UUID,
    data: NameTargetIn,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """ "Make one of these the page '<name>' opens" (D72, GM only). The page
    must be one the name could mean: its title, another name, or its title
    without the "(kind)"."""
    from sqlalchemy import delete as sa_delete

    from app.models.lore_entry import LoreNameTarget

    name = " ".join(data.name.split())
    name_key = wiki_links.key(name)
    await db.execute(
        sa_delete(LoreNameTarget).where(
            LoreNameTarget.campaign_id == campaign_id,
            LoreNameTarget.name_key == name_key,
        )
    )
    if data.entry_id is not None:
        names = await wiki_links.load_names(db, campaign_id)
        if data.entry_id not in names.candidates(name_key):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"That page isn't one of the pages called {name}.",
            )
        db.add(
            LoreNameTarget(
                campaign_id=campaign_id,
                name=name,
                name_key=name_key,
                lore_entry_id=data.entry_id,
            )
        )
    await db.flush()
    await wiki_links.relink(db, campaign_id)
    await db.commit()
    return {"name": name, "entry_id": data.entry_id}


class LoreAliasUpdate(BaseModel):
    """Change one of a page's other names (#1377). ``audience`` is who may
    read a former name (``null``: the GMs only); leave it out to keep it.
    ``kind`` turns an alias into a former name or back."""

    audience: AudienceIn | None = None
    kind: Literal["alias", "former"] | None = None


async def _alias_or_404(
    db: AsyncSession, campaign_id: uuid.UUID, entry_id: uuid.UUID, alias_id: uuid.UUID
):
    from app.models.lore_entry import LoreEntryAlias

    alias = await db.scalar(
        sel(LoreEntryAlias)
        .join(LoreEntry, LoreEntry.id == LoreEntryAlias.lore_entry_id)
        .where(
            LoreEntryAlias.id == alias_id,
            LoreEntryAlias.lore_entry_id == entry_id,
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.deleted_at.is_(None),
        )
    )
    if alias is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that name. Check the link and try again.",
        )
    return alias


@router.patch("/{campaign_id}/lore/{entry_id}/aliases/{alias_id}")
async def update_lore_alias(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    alias_id: uuid.UUID,
    data: LoreAliasUpdate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Who may read a former name, or whether a name is a former one (#1377).
    GM only. A former name nobody has widened is the GMs' only."""
    alias = await _alias_or_404(db, campaign_id, entry_id, alias_id)
    if data.kind is not None:
        alias.kind = data.kind
    if "audience" in data.model_fields_set:
        stored = None
        if data.audience is not None:
            reader = await _page_reader(db, campaign_id, current_user.id)
            try:
                stored = wiki_audience.item_audience_from_request(
                    {"audience": data.audience.model_dump()},
                    reader.roster,
                    reader.viewer,
                )
            except AudienceError as exc:
                raise _audience_error(exc) from None
        alias.audience = stored
    if alias.kind != "former":
        # Only a former name has an audience: an alias is the page's.
        alias.audience = None
    await db.commit()
    await db.refresh(alias)
    return {
        "id": alias.id,
        "name": alias.alias,
        "kind": alias.kind,
        "audience": alias.audience,
        "start_session_id": alias.start_session_id,
        "end_session_id": alias.end_session_id,
    }


@router.delete(
    "/{campaign_id}/lore/{entry_id}/aliases/{alias_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_lore_alias(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    alias_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Drop one of a page's other names, an alias or a former name (#1377).
    GM only."""
    alias = await _alias_or_404(db, campaign_id, entry_id, alias_id)
    await db.delete(alias)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class LoreIdentityIn(BaseModel):
    """IS-122: the name the party knows an item by, and whether it has been
    identified. ``player_title`` null makes the page an ordinary one."""

    player_title: str | None = Field(default=None, max_length=300)
    identified: bool = False


@router.put("/{campaign_id}/lore/{entry_id}/identity", response_model=LoreEntryResponse)
async def set_lore_identity(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    body: LoreIdentityIn,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreEntryResponse:
    """Make a page an unidentified item, identify it, or take that back (the
    undo, D12). Until it is identified a player reads ``player_title``
    wherever the page's title would be, and can't find it by its own names
    (lane 8 PR 3, IS-122). GM only."""
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )
    known_as = wiki_audience.table_title(entry)
    player_title = " ".join((body.player_title or "").split()) or None
    entry.player_title = player_title
    if player_title is None or not body.identified:
        entry.identified_at = None
    elif entry.identified_at is None:
        entry.identified_at = datetime.now(timezone.utc)
    await db.commit()
    if wiki_audience.table_title(entry) != known_as:
        # The summary used the other name, and went with it (#1646).
        await lore_service.enqueue_lore_entry_summary(entry)
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    return _lore_response(entry, reader=_gm_reader(current_user.id))
