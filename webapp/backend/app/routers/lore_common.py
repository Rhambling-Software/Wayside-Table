"""What the wiki's routes share: who may see what, and how a page is sent.

Part of what was one file, ``campaigns.py`` (#1669). No routes of its own.
"""

from datetime import datetime
import math
from typing import Annotated, Literal
import uuid

from fastapi import HTTPException, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select as sel
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.user import User
from app.schemas.world_calendar import WorldDate
from app.services import (
    fact_suggestions,
    handout_service,
    image_service,
    lore_service,
    sheet_projection,
    sheet_service,
    wiki_audience,
    wiki_edit,
    wiki_facts,
    wiki_links,
    wiki_text,
)
from app.services.audience_service import (
    AudienceError,
    AudienceIn,
    Roster,
    Viewer,
    load_roster,
)


# ── Lore schemas (inline) ──────────────────────────────────────────────────────


class LoreEntryCreate(BaseModel):
    entry_type: str = Field(max_length=50)
    title: str = Field(max_length=200)
    pronouns: str | None = Field(default=None, max_length=100)
    body: str = Field(max_length=100000)
    # The old page's two boxes (before lane 8). They become blocks in the
    # text: GM notes a ``:::gm`` block at the top, private notes one at the
    # foot (app/services/wiki_text.py's legacy split).
    gm_notes: str | None = Field(default=None, max_length=100000)
    player_private_notes: str | None = Field(default=None, max_length=100000)
    sidebar_fields: list["LoreSidebarFieldInput"] = Field(default_factory=list)
    timeline_events: list["LoreTimelineEventInput"] = Field(default_factory=list)
    stats: "LoreStatsInput | None" = None
    # The infobox (#1279): a caption, a map as the picture, the suggested
    # facts the writer removed.
    image_caption: str | None = Field(default=None, max_length=wiki_facts.MAX_CAPTION)
    image_map_id: uuid.UUID | None = None
    facts_dismissed: list[Annotated[str, Field(max_length=wiki_facts.MAX_LABEL)]] = (
        Field(default_factory=list, max_length=wiki_facts.MAX_DISMISSED)
    )
    linked_session_id: uuid.UUID | None = None
    session_appearance_ids: list[uuid.UUID] | None = None
    # Who sees the page (D166): everyone at the table unless the GM says.
    audience: AudienceIn | None = None
    # D72: what to do when another page already has this name.
    name_clash: "NameClashChoice | None" = None


class NameClashChoice(BaseModel):
    """D72, IS-399: two pages with one name each carry their kind after it.

    ``title`` is what this page becomes (default "<name> (<its kind>)");
    ``other_title`` what the other page becomes (default likewise). The
    other page is renamed only by someone who may edit it; otherwise it
    keeps its name, and only this page is qualified.
    """

    title: str | None = Field(default=None, max_length=200)
    other_title: str | None = Field(default=None, max_length=200)


class LoreEntryUpdate(BaseModel):
    entry_type: str | None = Field(default=None, max_length=50)
    title: str | None = Field(default=None, max_length=200)
    pronouns: str | None = Field(default=None, max_length=100)
    body: str | None = Field(default=None, max_length=100000)
    # The whole text as the writer reads it, blocks and all (lane 8). The
    # server puts back every block the writer can't see. ``body`` is the old
    # page's middle box; send one or the other.
    text: str | None = Field(default=None, max_length=100000)
    gm_notes: str | None = Field(default=None, max_length=100000)
    player_private_notes: str | None = Field(default=None, max_length=100000)
    sidebar_fields: list["LoreSidebarFieldInput"] | None = None
    timeline_events: list["LoreTimelineEventInput"] | None = None
    stats: "LoreStatsInput | None" = None
    image_url: str | None = Field(default=None, max_length=2048)
    # The infobox (#1279). ``image_map_id: null`` clears the map; the
    # picture and the map are independent columns, the editor clears the one
    # it is not using.
    image_caption: str | None = Field(default=None, max_length=wiki_facts.MAX_CAPTION)
    image_map_id: uuid.UUID | None = None
    facts_dismissed: (
        list[Annotated[str, Field(max_length=wiki_facts.MAX_LABEL)]] | None
    ) = Field(default=None, max_length=wiki_facts.MAX_DISMISSED)
    linked_session_id: uuid.UUID | None = None
    session_appearance_ids: list[uuid.UUID] | None = None
    audience: AudienceIn | None = None
    # ── One Save (lane 8 PR 2a) ─────────────────────────────────────────────
    # The page's ``version_id`` this edit started from: if someone saved
    # since, the answer is a 409 with the page as it now is (IS-049).
    base_version_id: uuid.UUID | None = None
    # One heading's section (IS-048): ``text`` is then that section only,
    # as the writer read it (``GET …/sections/{index}``); 0 is the lead.
    section: int | None = Field(default=None, ge=0)
    # On a rename, also change the links to the old name on the pages that
    # use it, where the writer may edit them (IS-037).
    rewrite_links: bool = False
    name_clash: NameClashChoice | None = None
    # What a rename does with the old name (#1377): ``alias`` (another name
    # for the same thing; the default), ``former`` (a name change: kept, the
    # GMs' only until they widen it) or ``none`` (dropped). A GM's choice.
    rename_kind: Literal["alias", "former", "none"] | None = None


class LoreEntryResponse(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    entry_type: str
    title: str
    pronouns: str | None = None
    # The old page's three boxes, read out of the text for this reader: the
    # body without the top GM block and (on a character's page) the foot
    # private block, and those two blocks' contents.
    body: str
    gm_notes: str | None = None
    player_private_notes: str | None = None
    # The whole text as this reader may read it, blocks they are inside
    # included with their markers (lane 8's pages read this).
    text: str = ""
    audience: dict | None = None
    sidebar_fields: list[dict] = Field(default_factory=list)
    timeline_events: list[dict] = Field(default_factory=list)
    # A page with a sheet: its projection, filtered for this reader (lane 11).
    stats: dict | None = None
    # The page's sheet (lane 11, D202): ``{id, entity_kind,
    # system_short_name, status, can_edit}``, or null.
    sheet: dict | None = None
    summary: str | None = None
    image_url: str | None = None
    # The page's infobox (#1279). ``image_map`` and ``facts`` are read for
    # this reader (``_with_infobox``); a list read leaves them empty.
    image_caption: str | None = None
    image_map: dict | None = None
    facts: dict | None = None
    # The GM's: this page's pending fact suggestions (#1280). ``None`` for
    # anyone else, and on a list read.
    fact_suggestions: list[dict] | None = None
    session_appearance_ids: list[uuid.UUID] = Field(default_factory=list)
    linked_session_id: uuid.UUID | None
    proposed_for_entry_id: uuid.UUID | None = None
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    proposed_by_bot: bool = False
    bot_proposed_at: datetime | None = None
    aliases: list[dict] = Field(default_factory=list)
    # Names the page used to have (#1377): ``[{id, name, start_session_id,
    # end_session_id, audience?}]``, only those this reader may see; the
    # ``audience`` (``null`` is the GMs' only) is sent to GMs alone.
    former_names: list[dict] = Field(default_factory=list)
    viewer_owner_role: str | None = None
    can_edit: bool = False
    can_edit_relationships: bool = False
    can_view_private_notes: bool = False
    # Lane 8 PR 2a: what this reader's save does — ``edit``, ``suggest``
    # (it waits for a GM) or null — under the campaign's Who may edit.
    edit_as: str | None = None
    # Send it back as ``base_version_id``.
    version_id: uuid.UUID | None = None
    # The sections of the text as this reader reads it (IS-048):
    # ``[{index, level, title}]``; 0 is the lead.
    sections: list[dict] = Field(default_factory=list)
    # A rename with ``rewrite_links``: how many other pages were changed.
    links_rewritten: int | None = None
    # Lane 8 PR 3 (IS-122): an item the party hasn't named. A player reads
    # ``title`` as the name the party knows it by; a GM gets both.
    unidentified: bool = False
    player_title: str | None = None
    identified_at: datetime | None = None
    # "Make it ours" (IS-068, IS-123): the rules entry this page started
    # from, read again through ``GET /reference/{id}``.
    source_reference_entry_id: uuid.UUID | None = None

    model_config = {"from_attributes": True}


class LoreDraftApproved(LoreEntryResponse):
    """The page an approved draft was written into."""

    # The names of the drafted stat block's values that no longer fit the
    # page's sheet, so were not saved.
    stats_left_out: list[str] = Field(default_factory=list)


class SessionStub(BaseModel):
    id: uuid.UUID
    title: str | None = None
    canonical_name: str | None = None

    model_config = {"from_attributes": True}


class LoreRelationshipWithTitles(BaseModel):
    id: uuid.UUID
    from_entry_id: uuid.UUID
    from_entry_title: str
    from_entry_type: str
    to_entry_id: uuid.UUID
    to_entry_title: str
    to_entry_type: str
    relation_label: str
    inverse_label: str | None = None
    audience: dict | None = None
    start_session_id: uuid.UUID | None = None
    end_session_id: uuid.UUID | None = None

    model_config = {"from_attributes": True}


class LoreArticleResponse(BaseModel):
    """Rich single-entry response for the article view — includes relationships with titles and session stubs."""

    entry: LoreEntryResponse
    relationships: list[LoreRelationshipWithTitles]
    sessions: list[SessionStub]
    # "See it as…" (IS-128): who the page was rendered for, when a GM asked
    # with ?as_user= or ?as_character=.
    viewing_as: dict | None = None
    # Lane 8 PR 2a, all for this reader: the pages whose text links here
    # where they can read the link; what each name linked in the text means
    # to them (``page``, ``name`` for the disambiguation page, ``plain`` or
    # ``wanted``); and the footnotes they may open, numbered for them.
    mentioned_in: list[dict] = Field(default_factory=list)
    links: list[dict] = Field(default_factory=list)
    references: list[dict] = Field(default_factory=list)
    # A GM's: whether the page has a draft waiting. It is what lets the page
    # skip asking (GET /draft is a 404 for "none"); null for anyone else.
    has_draft: bool | None = None


class LoreOwnerAssignment(BaseModel):
    user_id: uuid.UUID
    owner_role: str = Field(max_length=20)


class LoreOwnerAssignmentResponse(BaseModel):
    user_id: uuid.UUID
    display_name: str
    owner_role: str

    model_config = {"from_attributes": True}


class PersonalNoteIn(BaseModel):
    """``PUT /lore/{entry_id}/notes`` (IS-105): the caller's own notes."""

    body: str = Field(default="", max_length=20000)


class LoreSidebarFieldInput(BaseModel):
    id: str | None = Field(default=None, max_length=100)
    label: str = Field(max_length=80)
    value: str = Field(max_length=300)
    visibility: str = Field(default="public", max_length=20)
    # Lane 8: who sees this fact, in lane 7's audience shape. When given it
    # wins over ``visibility``.
    audience: AudienceIn | None = None
    related_entry_id: uuid.UUID | None = None
    start_session_id: uuid.UUID | None = None
    end_session_id: uuid.UUID | None = None

    @field_validator("label", "value")
    @classmethod
    def validate_required_text(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Field must not be blank")
        return v

    @field_validator("visibility")
    @classmethod
    def validate_visibility(cls, v: str) -> str:
        v = v.strip()
        if v not in {"public", "gm", "player_private"}:
            raise ValueError("visibility must be public, gm, or player_private")
        return v


class NamedAgeInput(BaseModel):
    """An age with no year ("the Age of Ash"), placed in order by hand (Q187 b).

    ``label`` is short plain text, never Markdown. ``sort`` is its position on
    the sort-number line the dated items use: the client picks it halfway
    between the neighbours it was placed between (``named_age_between``).
    """

    model_config = ConfigDict(extra="forbid")

    label: str = Field(max_length=200)
    sort: float

    @field_validator("sort")
    @classmethod
    def validate_sort(cls, v: float) -> float:
        if not math.isfinite(v) or abs(v) > 1e12:
            raise ValueError("sort must be a finite number")
        return v


class LoreTimelineEventInput(BaseModel):
    id: str | None = Field(default=None, max_length=100)
    title: str = Field(max_length=120)
    details: str | None = Field(default=None, max_length=2000)
    visibility: str = Field(default="public", max_length=20)
    audience: AudienceIn | None = None
    related_entry_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = None
    milestone_id: uuid.UUID | None = None
    start_session_id: uuid.UUID | None = None
    end_session_id: uuid.UUID | None = None
    # When it happened in the world (#126, C10): a date of the campaign's
    # calendar, at day, month or year precision, or a named age with no year.
    # At most one of the two.
    world_date: WorldDate | None = None
    named_age: NamedAgeInput | None = None

    @model_validator(mode="after")
    def validate_world(self) -> "LoreTimelineEventInput":
        if self.world_date is not None and self.named_age is not None:
            raise ValueError("an event has a date or a named age, not both")
        return self

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("title must not be blank")
        return v

    @field_validator("details")
    @classmethod
    def validate_details(cls, v: str | None) -> str | None:
        return v.strip() if isinstance(v, str) else v

    @field_validator("visibility")
    @classmethod
    def validate_visibility(cls, v: str) -> str:
        v = v.strip()
        if v not in {"public", "gm", "player_private"}:
            raise ValueError("visibility must be public, gm, or player_private")
        return v


class LoreStatsInput(BaseModel):
    """Client-supplied stat-block envelope (#139).

    ``system`` / ``schema_version`` are optional because the server stamps them
    from the campaign's linked active schema (client values are ignored to
    prevent spoofing). ``values`` maps field keys to values; ``visibility``
    defaults to ``gm`` server-side when absent.
    """

    system: str | None = Field(default=None, max_length=50)
    schema_version: int | None = None
    values: dict = Field(default_factory=dict)
    visibility: str | None = Field(default=None, max_length=20)


LoreEntryCreate.model_rebuild()
LoreEntryUpdate.model_rebuild()


def _hide_pending_proposal(entry, is_gm: bool):
    """Treat a still-pending bot proposal as absent for a non-GM reader (#836).

    ``proposed_by_bot`` stays ``True`` until a GM approves or discards it —
    that is the one flag that marks unreviewed wiki content. Every id-keyed
    read path must run its fetched entry through this before deciding whether
    it exists for the caller, or a player who merely knows/guesses an id can
    read a proposal (and confirm it exists) before any GM has seen it.
    """
    if entry is not None and entry.proposed_by_bot and not is_gm:
        return None
    return entry


def _lore_owner_role(entry, user_id: uuid.UUID | None) -> str | None:
    if user_id is None:
        return None
    for owner in getattr(entry, "owners", []):
        if owner.user_id == user_id:
            return (
                owner.owner_role.value
                if hasattr(owner.owner_role, "value")
                else str(owner.owner_role)
            )
    return None


# Who may edit a page is ``wiki_edit``'s (lane 8 PR 2a): the campaign's
# ``wiki_edit_mode``, asked through ``_PageReader.right``.


class _JSONAnswer(Exception):
    """An answer that is more than ``{"detail"}`` — a 409 carrying the page
    as it now is, a name clash with what to call the two pages, or a 202 for
    a suggestion. Raised by a helper, returned by the endpoint."""

    def __init__(self, status_code: int, content: dict):
        super().__init__(content.get("detail"))
        self.response = JSONResponse(
            status_code=status_code, content=jsonable_encoder(content)
        )


def _refuse_edit(reader: "_PageReader") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=wiki_edit.refusal(reader.edit_mode),
    )


def _suggested(**extra) -> _JSONAnswer:
    return _JSONAnswer(
        status.HTTP_202_ACCEPTED,
        {"detail": wiki_edit.SUGGESTED, "suggested": True, **extra},
    )


def _kind_of(entry) -> str:
    value = entry.entry_type
    return value.value if hasattr(value, "value") else str(value)


async def _settle_name(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    title: str,
    entry_type: str,
    reader: "_PageReader",
    choice: "NameClashChoice | None",
    exclude: uuid.UUID | None = None,
):
    """D72: ``(title, other page, its new title)`` for a page about to be
    called *title*. With no other page (that the writer can see) of that
    name, nothing changes. With one, and no *choice*, a 409 that says what
    the two would be called; with a choice, the qualified names — the other
    page renamed only if the writer may edit it."""
    other = await wiki_links.title_clash(
        db, campaign_id, title, reader.viewer, exclude=exclude
    )
    if other is None:
        return title, None, None
    other_kind = _kind_of(other)
    renames_other = reader.right(other) == wiki_edit.EDIT
    new_title = (choice.title if choice else None) or wiki_links.qualified(
        title, entry_type
    )
    other_title = (
        (
            (choice.other_title if choice else None)
            or wiki_links.qualified(other.title, other_kind)
        )
        if renames_other
        else None
    )
    if choice is None:
        raise _JSONAnswer(
            status.HTTP_409_CONFLICT,
            {
                "detail": f"Another page is already called {other.title}.",
                "clash": {
                    "id": other.id,
                    "title": other.title,
                    "entry_type": other_kind,
                    "suggested_title": new_title,
                    "suggested_other_title": other_title,
                },
            },
        )
    new_title = new_title.strip()
    other_title = other_title.strip() if other_title else None
    if not new_title or (renames_other and not other_title):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Both pages need a name.",
        )
    if wiki_links.key(new_title) == wiki_links.key(other_title or other.title):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Both pages would be called {new_title}. Choose different "
                "words after the names."
            ),
        )
    for name, skip in (
        (new_title, {exclude, other.id}),
        (other_title, {other.id, exclude}),
    ):
        if not name:
            continue
        taken = await wiki_links.title_clash(db, campaign_id, name, reader.viewer)
        if taken is not None and taken.id not in skip:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Another page is already called {taken.title}.",
            )
    return new_title, (other if renames_other else None), other_title


def _can_view_private_notes(is_gm: bool, owner_role: str | None) -> bool:
    return is_gm or owner_role == "primary"


def _structured_visibility(item: dict) -> str:
    visibility = item.get("visibility") or "public"
    return visibility if visibility in {"public", "gm", "player_private"} else "public"


def _can_view_structured_item(item: dict, is_gm: bool, owner_role: str | None) -> bool:
    """The stat block's own rule (#139, lane 11's to replace): its envelope
    carries a ``visibility``. Facts and timeline rows read through
    ``wiki_audience`` instead (lane 8)."""
    visibility = _structured_visibility(item)
    if visibility == "public":
        return True
    if visibility == "gm":
        return is_gm
    return _can_view_private_notes(is_gm, owner_role)


# ── Reading a page as someone (lane 8, #734) ────────────────────────────────


class _PageReader:
    """One reader of one campaign's wiki: who they are, and the roster that
    resolves the text's ``:::for`` names. ``as_name`` is set when a GM is
    seeing a page as someone else (IS-128)."""

    def __init__(
        self,
        roster: Roster,
        viewer: Viewer,
        as_name: str | None = None,
        edit_mode: str = wiki_edit.OWN_PAGES,
    ):
        self.roster = roster
        self.viewer = viewer
        self.as_name = as_name
        self.edit_mode = edit_mode
        """The campaign's ``wiki_edit_mode`` (lane 8 PR 2a)."""

    @property
    def is_gm(self) -> bool:
        return self.viewer.is_gm

    def right(self, entry) -> str | None:
        """What this reader may do to *entry*: ``edit``, ``suggest`` or None."""
        return wiki_edit.page_right(self.edit_mode, self.viewer, entry, self.roster)


async def _page_reader(
    db: AsyncSession, campaign_id: uuid.UUID, user_id: uuid.UUID
) -> _PageReader:
    roster = await load_roster(db, campaign_id)
    return _PageReader(
        roster,
        roster.viewer(user_id),
        edit_mode=await wiki_edit.campaign_mode(db, campaign_id),
    )


def _gm_reader(user_id: uuid.UUID | None = None) -> _PageReader:
    """A GM's own path (GM-only endpoints): a GM reads everything, so no
    roster is needed to render."""
    return _PageReader(
        Roster(campaign_id=uuid.UUID(int=0)),
        Viewer(user_id=user_id or uuid.UUID(int=0), is_member=True, is_gm=True),
    )


def _not_shared() -> HTTPException:
    """D167: "This page isn't shared with you", and nothing about the page."""
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN, detail=wiki_audience.NOT_SHARED
    )


def _audience_error(exc: AudienceError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.detail)


def _text_error(exc: wiki_text.WikiTextError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.detail)


def _same_audience(wire: dict, stored: dict | None) -> bool:
    """Whether an incoming item's audience is the one it already had (a
    page sending back what it was given). ``mine`` names no one on the wire,
    so it matches by kind."""
    if not isinstance(stored, dict) or wire.get("kind") != stored.get("kind"):
        return False

    def people(value) -> set:
        return {
            (str(p.get("user_id") or ""), str(p.get("character_id") or ""))
            for p in (value or [])
            if isinstance(p, dict)
        }

    return people(wire.get("people")) == people(stored.get("people"))


def _normalise_item_audiences(
    items: list[dict],
    reader: _PageReader,
    *,
    owner_role: str | None,
    existing: list[dict] | None = None,
) -> list[dict]:
    """Check and store each incoming fact's or timeline row's audience.

    An item with an ``audience`` is checked by lane 7's rule (a player
    chooses only audiences that include them; only a GM chooses GMs only)
    and stored in its wire shape, replacing ``visibility`` — unless it is the
    audience the item already had (*existing*, by id: pass only the items
    the writer can see), which is kept as it was. An item with only a
    ``visibility`` keeps the old page's rule: a player sets ``public``, or
    ``player_private`` on a page they own.
    """
    before = {
        str(item.get("id")): item.get("audience")
        for item in (existing or [])
        if isinstance(item, dict) and item.get("id")
    }
    out = []
    for item in items:
        if item.get("audience") is not None:
            kept = before.get(str(item.get("id")))
            if _same_audience(item["audience"], kept):
                stored = kept
            else:
                try:
                    stored = wiki_audience.item_audience_from_request(
                        item, reader.roster, reader.viewer
                    )
                except AudienceError as exc:
                    raise _audience_error(exc) from None
            item = {k: v for k, v in item.items() if k != "visibility"}
            item["audience"] = stored
        elif not reader.is_gm:
            allowed = {"public"}
            if owner_role == "primary":
                allowed.add("player_private")
            if _structured_visibility(item) not in allowed:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You can't set who sees that structured item.",
                )
        out.append(item)
    return out


def _merge_hidden_items(
    existing_items: list[dict] | None,
    incoming_items: list[dict],
    entry,
    reader: _PageReader,
) -> list[dict]:
    """The writer's items, plus every existing one they couldn't see."""
    if reader.is_gm:
        return incoming_items
    hidden = [
        item
        for item in (existing_items or [])
        if not wiki_audience.item_visible(reader.viewer, item, entry)
    ]
    return incoming_items + hidden


def _filter_stats(
    stats: dict | None,
    is_gm: bool,
    owner_role: str | None,
) -> dict | None:
    """Return the stat envelope only if the viewer may see it (#139).

    The envelope carries its own ``visibility`` (defaulting to ``gm``); reuse
    the structured-item visibility rules so GM-only stat blocks never leak to
    players.
    """
    if not stats:
        return None
    if _can_view_structured_item(stats, is_gm, owner_role):
        return stats
    return None


def _stats_for(entry, reader: _PageReader, owner_role: str | None) -> dict | None:
    """The page's ``stats`` as *reader* may read them: a sheet's projection
    through its one filter (lane 11, ``sheet_projection.for_viewer`` — a
    character's player reads their own whole), a legacy envelope by its own
    visibility (#139)."""
    stats = getattr(entry, "stats", None)
    if sheet_projection.is_projection(stats):
        return sheet_projection.for_viewer(
            stats,
            reader.viewer,
            is_owner=reader.roster.plays_page(reader.viewer.user_id, entry.id),
        )
    return _filter_stats(stats, reader.is_gm, owner_role)


# The page's stat block is edited on its sheet (lane 11 PR 13, D205): a
# ``stats`` on a page save is a 422, not a value to translate.
STATS_ON_THE_SHEET = "Edit stats on the sheet."


def _refuse_stats(data) -> None:
    if data.stats is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=STATS_ON_THE_SHEET,
        )


async def _with_sheets(
    db: AsyncSession, outs: list["LoreEntryResponse"], reader: _PageReader
) -> None:
    """Fill ``LoreEntryResponse.sheet`` for pages that have one (one query)."""
    found = await sheet_service.page_sheets(db, [o.id for o in outs])
    for out in outs:
        out.sheet = sheet_service.page_sheet_out(
            found.get(out.id), out.id, reader.viewer, reader.roster
        )


_NOT_THIS_CAMPAIGNS_MAP = "That map isn't one of this campaign's."


def _check_infobox_writes(entry, updates: dict, is_gm: bool) -> None:
    """Tidy the infobox fields of a save in place (#1279).

    The caption is trimmed (empty clears it); the dismissed labels are
    trimmed and deduplicated, ``null`` meaning none. A player's editor sends
    the whole form, so for them an unchanged caption or map is a no-op rather
    than a refusal; changing either is the GMs' (as the picture is).
    """
    if "image_caption" in updates:
        updates["image_caption"] = (updates["image_caption"] or "").strip() or None
    if "facts_dismissed" in updates:
        updates["facts_dismissed"] = wiki_facts.clean_dismissed(
            updates["facts_dismissed"]
        )
    if is_gm:
        return
    if "image_caption" in updates and updates["image_caption"] == entry.image_caption:
        updates.pop("image_caption")
    if "image_map_id" in updates and updates["image_map_id"] == entry.image_map_id:
        updates.pop("image_map_id")


async def _with_infobox(
    db: AsyncSession,
    out: "LoreEntryResponse",
    entry,
    reader: _PageReader,
    user: User | None,
) -> None:
    """Fill ``image_map`` and ``facts`` for this reader (#1279, D320, D321).

    Known values are computed here, per reader, and never stored: a sheet's
    only if the reader may read that field, a map's only if they may view it.
    """
    out.image_map = await wiki_facts.map_out(db, entry, reader.viewer)
    campaign = await db.get(Campaign, entry.campaign_id)
    out.facts = await wiki_facts.facts_out(
        db,
        campaign=campaign,
        entry_type=wiki_facts.type_value(entry.entry_type),
        entry=entry,
        dismissed=list(getattr(entry, "facts_dismissed", None) or []),
        viewer=reader.viewer,
        roster=reader.roster,
        user=user,
    )
    if reader.is_gm:
        out.fact_suggestions = await fact_suggestions.pending_for_entry(
            db, entry.campaign_id, entry.id
        )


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


def _legacy_view(entry, reader: _PageReader, stored_text: str | None = None):
    """``(text, split)``: the page's text as *reader* reads it, and the old
    page's three boxes read out of it."""
    rendered = wiki_text.render_for(
        entry.body if stored_text is None else stored_text,
        reader.viewer,
        reader.roster,
    )
    split = wiki_text.split_legacy(
        rendered, foot=wiki_audience.is_character_page(entry.entry_type)
    )
    return rendered, split


def _lore_response(
    entry,
    current_user_id: uuid.UUID | None = None,
    is_gm: bool = True,
    *,
    reader: _PageReader | None = None,
) -> "LoreEntryResponse":
    """Build a LoreEntryResponse with viewer-specific visibility and permissions.

    *reader* is who is reading (lane 8); without one, a GM's own path. The
    caller has already checked the reader may see the page at all.
    """
    if reader is None:
        reader = _gm_reader(current_user_id)
    is_gm = reader.is_gm
    current_user_id = reader.viewer.user_id
    appearance_ids = [a.session_id for a in getattr(entry, "session_appearances", [])]
    owner_role = _lore_owner_role(entry, current_user_id)
    rendered, split = _legacy_view(entry, reader)
    # A proposal isn't a page anyone edits in place (a GM approves it).
    right = None if entry.proposed_by_bot and not is_gm else reader.right(entry)
    can_view_private_notes = (
        _can_view_private_notes(is_gm, owner_role) or split.private_notes is not None
    )
    return LoreEntryResponse(
        id=entry.id,
        campaign_id=entry.campaign_id,
        entry_type=entry.entry_type.value
        if hasattr(entry.entry_type, "value")
        else entry.entry_type,
        title=wiki_audience.title_for(entry, reader.viewer),
        pronouns=entry.pronouns,
        body=split.body,
        gm_notes=split.gm_notes if is_gm else None,
        player_private_notes=split.private_notes,
        text=rendered,
        audience=wiki_audience.audience_out(entry, reader.roster),
        sidebar_fields=wiki_audience.visible_items(
            reader.viewer, getattr(entry, "sidebar_fields", []) or [], entry
        ),
        timeline_events=wiki_audience.visible_items(
            reader.viewer, getattr(entry, "timeline_events", []) or [], entry
        ),
        stats=_stats_for(entry, reader, owner_role),
        summary=entry.summary,
        image_url=image_service.present_image_url(
            entry.image_url, entry.campaign_id, entry.id
        ),
        image_caption=getattr(entry, "image_caption", None),
        session_appearance_ids=appearance_ids,
        linked_session_id=entry.linked_session_id,
        proposed_for_entry_id=entry.proposed_for_entry_id,
        created_by=entry.created_by,
        created_at=entry.created_at,
        updated_at=entry.updated_at,
        proposed_by_bot=entry.proposed_by_bot,
        bot_proposed_at=entry.bot_proposed_at,
        aliases=[
            {
                "id": alias.id,
                "alias": alias.alias,
                "start_session_id": alias.start_session_id,
                "end_session_id": alias.end_session_id,
            }
            for alias in getattr(entry, "aliases", [])
            # A former name is listed apart (``former_names``): the editor's
            # autolink suggestions read only these (#1377).
            if alias.kind == "alias"
            # An unidentified item's other names are the GMs' (IS-122).
            and (is_gm or not wiki_audience.is_unidentified(entry))
        ],
        former_names=[
            {
                "id": alias.id,
                "name": alias.alias,
                "start_session_id": alias.start_session_id,
                "end_session_id": alias.end_session_id,
                # What the GMs chose; ``null`` is the GMs' only.
                **({"audience": alias.audience} if is_gm else {}),
            }
            for alias in wiki_audience.visible_aliases(reader.viewer, entry)
            if alias.kind == "former"
            and (is_gm or not wiki_audience.is_unidentified(entry))
        ],
        viewer_owner_role=owner_role,
        can_edit=right == wiki_edit.EDIT,
        can_edit_relationships=right == wiki_edit.EDIT,
        can_view_private_notes=can_view_private_notes,
        edit_as=right,
        version_id=getattr(entry, "version_id", None),
        sections=[
            {"index": s.index, "level": s.level, "title": s.title}
            for s in wiki_text.sections(rendered)
        ],
        unidentified=wiki_audience.is_unidentified(entry),
        # The rules an unidentified item is based on say what it is (#1645).
        source_reference_entry_id=(
            getattr(entry, "source_reference_entry_id", None)
            if is_gm or not wiki_audience.is_unidentified(entry)
            else None
        ),
        player_title=entry.player_title if is_gm else None,
        identified_at=entry.identified_at if is_gm else None,
    )


async def _links_to_drop(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    model,
    keys: tuple[str, ...],
    rows: list,
    stored: list[dict] | None,
    refusal: str,
) -> set[uuid.UUID]:
    """The ids *rows* hold under *keys* that name no *model* of this campaign
    any more, for the caller to leave out (#1596).

    Only an id the page already had (*stored*) is let go like this: what it
    named has been deleted for good since, and the person editing another row
    can neither see that nor mend it. Any other id is a mistake and is refused.
    """
    ids = {getattr(row, key) for row in rows for key in keys} - {None}
    if not ids:
        return set()
    found = await db.scalars(
        sel(model.id).where(model.campaign_id == campaign_id, model.id.in_(ids))
    )
    gone = ids - set(found)
    had = {str(row.get(key)) for row in stored or [] for key in keys}
    if any(str(missing) not in had for missing in gone):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=refusal
        )
    return gone


def _kept_link(value: uuid.UUID | None, gone: set[uuid.UUID]) -> str | None:
    return str(value) if value is not None and value not in gone else None


async def _normalise_sidebar_fields(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    fields: list["LoreSidebarFieldInput"] | None,
    *,
    stored: list[dict] | None = None,
) -> list[dict]:
    """*fields* checked and ready to store. *stored* is what the page holds
    now, when it is an edit (:func:`_links_to_drop`)."""
    from app.models.lore_entry import LoreEntry
    from app.models.session import Session as SessionModel

    if not fields:
        return []
    gone = await _links_to_drop(
        db,
        campaign_id,
        LoreEntry,
        ("related_entry_id",),
        fields,
        stored,
        "A sidebar field can link only to pages in this campaign.",
    ) | await _links_to_drop(
        db,
        campaign_id,
        SessionModel,
        ("start_session_id", "end_session_id"),
        fields,
        stored,
        "A sidebar field can refer only to sessions in this campaign.",
    )
    return [
        {
            "id": field.id or str(uuid.uuid4()),
            "label": field.label.strip(),
            "value": field.value.strip(),
            "visibility": field.visibility,
            "related_entry_id": _kept_link(field.related_entry_id, gone),
            "start_session_id": _kept_link(field.start_session_id, gone),
            "end_session_id": _kept_link(field.end_session_id, gone),
            **(
                {"audience": field.audience.model_dump(mode="json")}
                if field.audience is not None
                else {}
            ),
        }
        for field in fields
    ]


async def _normalise_timeline_events(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    events: list["LoreTimelineEventInput"] | None,
    *,
    stored: list[dict] | None = None,
) -> list[dict]:
    """*events* checked and ready to store. *stored* is what the page holds
    now, when it is an edit (:func:`_links_to_drop`)."""
    from app.models.lore_entry import LoreEntry
    from app.models.milestone import Milestone
    from app.models.session import Session as SessionModel

    if not events:
        return []
    gone: set[uuid.UUID] = set()
    for model, keys, refusal in (
        (
            LoreEntry,
            ("related_entry_id",),
            "A timeline event can link only to pages in this campaign.",
        ),
        (
            SessionModel,
            ("session_id", "start_session_id", "end_session_id"),
            "A timeline event can refer only to sessions in this campaign.",
        ),
        (
            Milestone,
            ("milestone_id",),
            "A timeline event can refer only to milestones in this campaign.",
        ),
    ):
        gone |= await _links_to_drop(
            db, campaign_id, model, keys, events, stored, refusal
        )
    # In-world dates (#126, C10): checked against the campaign's calendar and
    # stored with their sort number. A named age is plain text with a position.
    from app.services import world_calendar_service
    from app.services.world_calendar import CalendarError

    world_defn = None
    if any(event.world_date is not None for event in events):
        world_defn = await world_calendar_service.get_definition(db, campaign_id)
        if world_defn is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="This campaign has no calendar yet. Set one up before dating an event.",
            )
    world_fields: list[dict] = []
    for event in events:
        extra: dict = {}
        try:
            if event.world_date is not None:
                extra["world_date"] = world_calendar_service.event_date(
                    world_defn, event.world_date.model_dump()
                )
            if event.named_age is not None:
                extra["named_age"] = {
                    "label": world_calendar_service.age_label(event.named_age.label),
                    "sort": event.named_age.sort,
                }
        except (CalendarError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            )
        world_fields.append(extra)
    return [
        {
            **world_fields[position],
            "id": event.id or str(uuid.uuid4()),
            "title": event.title.strip(),
            "details": event.details.strip()
            if isinstance(event.details, str) and event.details.strip()
            else None,
            "visibility": event.visibility,
            "related_entry_id": _kept_link(event.related_entry_id, gone),
            "session_id": _kept_link(event.session_id, gone),
            "milestone_id": _kept_link(event.milestone_id, gone),
            "start_session_id": _kept_link(event.start_session_id, gone),
            "end_session_id": _kept_link(event.end_session_id, gone),
            **(
                {"audience": event.audience.model_dump(mode="json")}
                if event.audience is not None
                else {}
            ),
        }
        for position, event in enumerate(events)
    ]


async def _readable_entry(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    reader: _PageReader,
    *,
    via_reveal: bool = False,
):
    """The page, for a reader who may see it: 404 for one that isn't there
    (or a pending proposal, to a player), 403 "This page isn't shared with
    you" for one outside its audience (D167).

    *via_reveal* (#916): a handout shown to this reader — a live reveal whose
    audience covers them — opens the page to read even when the page's own
    audience doesn't. Only the page read and its file list ask for it; every
    write, list, search and feed keeps the page's own audience.
    """
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    entry = _hide_pending_proposal(entry, reader.is_gm)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )
    if not wiki_audience.can_see_page(reader.viewer, entry):
        if via_reveal and await handout_service.revealed_to(db, entry, reader.viewer):
            return entry
        raise _not_shared()
    return entry


async def _as_someone(
    reader: _PageReader,
    as_user: uuid.UUID | None,
    as_character: uuid.UUID | None,
) -> _PageReader:
    """ "See it as…" (IS-128): a GM reading a page as a player reads it —
    the player, or whoever plays the character now."""
    if as_user is None and as_character is None:
        return reader
    if not reader.is_gm:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a GM can see a page as someone else.",
        )
    if as_user is not None and as_character is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="See it as 1 player or 1 character.",
        )
    if as_character is not None:
        character = reader.roster.characters.get(as_character)
        if character is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="That character isn't in this campaign.",
            )
        as_user = character.user_id
    if as_user not in reader.roster.people:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That person isn't at this table.",
        )
    return _PageReader(
        reader.roster, reader.roster.viewer(as_user), reader.roster.name(as_user)
    )
