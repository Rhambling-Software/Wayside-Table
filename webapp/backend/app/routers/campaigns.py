"""Campaign API routes.

Route ordering matters: literal paths (/join, /me) must come before
parameterised paths (/{campaign_id}) so FastAPI matches them first.
"""

import asyncio
import logging
import math
import re
import uuid
import zipfile
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from sqlalchemy import func, select as sel
from sqlalchemy.ext.asyncio import AsyncSession

from app.enqueue import enqueue, off_loop
from app.auth.dependencies import (
    get_current_user,
    is_campaign_owner,
    require_campaign_member,
    require_gm,
    require_membership_manager,
    require_owner,
    require_owner_or_admin,
)
from app.concurrency import require_unmodified_since
from app.database import get_db
from app.limiter import limiter
from app.pagination import Pagination, pagination
from app.retention import readable_transcript
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.lore_entry import LoreAttachment, LoreEntry
from app.models.notification import NotificationKind
from app.models.plot_thread import QuestStatus
from app.models.shelf_reveal import ShelfReveal
from app.models.session import Session, SessionStatus
from app.models.user import User
from app.schemas.fill import FillCompanyIn, FillPageIn, FillRollIn, FillSaveIn
from app.schemas.campaign import (
    CampaignArchiveResponse,
    CampaignCreate,
    CampaignResponse,
    CampaignSummary,
    AddMemberRequest,
    AssignUnlinkedMemberRequest,
    CampaignUpdate,
    CharacterCreate,
    CharacterResponse,
    CharacterUpdate,
    InviteCreate,
    InviteResponse,
    JoinApprovalUpdate,
    JoinRequest,
    JoinRequestResponse,
    JoinResponse,
    MemberResponse,
    MemberRoleUpdate,
    MemberRecordingsCount,
    MemberUpdate,
    RetentionPreviewResponse,
    RetentionPreviewSession,
    CampaignLiveRecording,
    CampaignLiveResponse,
    CampaignLiveSession,
    OwnershipOfferCreate,
    OwnershipOfferResponse,
)
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.checks import INT_MAX, never_null
from app.schemas.world_calendar import WorldDate
from app.schemas.planning import ArcOrderBody
from app.schemas.session import CampaignNoteEntry, SessionListItem
from app.schemas.visible_link import VisibleLink
from app.services import (
    analytics_service,
    audit_service,
    availability_service,
    campaign_character_service,
    campaign_service,
    discord_delivery_service,
    fact_suggestions,
    files_service,
    fill_service,
    game_system_service,
    handout_service,
    image_service,
    invite_service,
    loot_service,
    lore_service,
    media_limits,
    milestone_service,
    notification_service,
    notification_settings_service,
    npc_service,
    ownership_service,
    picture_import,
    planning_service,
    prep_service,
    quest_service,
    recording_presence,
    relationship_service,
    room_recording,
    session_note_service,
    session_service,
    settings_service,
    setup_archive,
    sheet_definitions_service,
    sheet_projection,
    sheet_service,
    this_week_service,
    timeline_service,
    trash_service,
    wiki_audience,
    wiki_edit,
    wiki_facts,
    wiki_feed,
    wiki_health,
    wiki_history,
    wiki_links,
    wiki_notes,
    wiki_settings_service,
    wiki_text,
)
from app.models.audience import AUDIENCE_TABLE
from app.services.audience_service import (
    Audience,
    AudienceError,
    AudienceIn,
    Roster,
    Viewer,
    from_wire,
    load_roster,
    to_wire,
)
from app.services.bot_post_facts import display_name
from app.services.url_policy_service import is_discord_webhook_url
from app.services.session_label import display_title
from app.services.settings_service import MAX_RETENTION_DAYS, MAX_RETENTION_MONTHS
from app.services.generation_service import NameStyleRef
from app.schemas.campaign_import import (
    ImportJobResponse,
)
from app.schemas.loot import (
    CustodyIn,
    CustodyOut,
    GoldCreate,
    GoldResponse,
    LedgerTotals,
    LootCreate,
    LootResponse,
    LootTransfer,
    LootUpdate,
    XpCreate,
    XpResponse,
)
from app.schemas.availability import AvailabilityGridResponse, MemberAvailability
from app.schemas.highlight import CampaignQuoteResponse
from app.schemas.prep import GenerationResultResponse
from app.schemas.this_week import ThisWeekResponse
from app.schemas.timeline import MILESTONE_MARKS, TIMELINE_KINDS, TimelineEntry


# ── Analytics schemas (inline) ─────────────────────────────────────────────────


class MemberAnalyticsResponse(BaseModel):
    user_id: uuid.UUID
    display_name: str
    role: str
    sessions_eligible: int
    sessions_attended: int
    attendance_rate: float | None
    vote_sessions_eligible: int
    vote_sessions_participated: int
    vote_participation_rate: float | None


class CampaignAnalyticsResponse(BaseModel):
    total_sessions: int
    proposed_sessions: int
    confirmed_sessions: int
    completed_sessions: int
    cancelled_sessions: int
    average_gap_days: float | None
    sessions_last_30_days: int
    # The drawn sentence reads over the last 12 months (D89, #728). The public
    # share page got it in lane 2 and this one was left behind, so the two
    # pages said different things about the same campaign — and this is the one
    # the GM actually reads. Beside the 30-day figure, not instead of it.
    sessions_last_12_months: int
    members: list[MemberAnalyticsResponse]


class CampaignSessionSearchResult(BaseModel):
    session_id: uuid.UUID
    session_number: int | None = None
    session_title: str | None = None
    occurred_at: datetime | None = None
    snippet: str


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


class UnlinkedLoreOwnerResponse(BaseModel):
    lore_entry_id: uuid.UUID
    lore_entry_title: str
    owner_role: str


class UnlinkedMemberResponse(BaseModel):
    id: uuid.UUID
    display_name: str
    role: str
    character_name: str | None = None
    character_pronouns: str | None = None
    character_lore_entry_id: uuid.UUID | None = None
    owner_assignments: list[UnlinkedLoreOwnerResponse] = Field(default_factory=list)

    model_config = {"from_attributes": True}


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


class NPCCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    tags: list[str] = Field(default_factory=list)
    session_ids: list[uuid.UUID] = Field(default_factory=list)


class NPCUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    tags: list[str] | None = None
    session_ids: list[uuid.UUID] | None = None

    _given = never_null("name")


class NPCResponse(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    name: str
    pronouns: str | None
    description: str | None
    tags: list[str]
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    appearance_count: int
    session_ids: list[uuid.UUID]
    model_config = {"from_attributes": True}


router = APIRouter()
logger = logging.getLogger(__name__)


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


# ── Collection endpoints ───────────────────────────────────────────────────────


@router.get("/transcription-languages")
async def list_transcription_languages(
    current_user: User = Depends(get_current_user),
) -> dict:
    """Languages a campaign may pin its transcription to (#419).

    Static, but served rather than hardcoded in the frontend so the allow-list
    has exactly one definition. It is a safety list, not a preference list: a
    language outside it makes the transcription service raise on every span, so
    the UI must not offer one the backend would reject.
    """
    from app.services import language_service

    return {
        "detect": {
            "value": None,
            "label": "Detect automatically",
            "description": (
                "Established once per session from the longest stretch of "
                "speech. Reliable when someone talks for a while; set a "
                "language explicitly if your group is often brief."
            ),
        },
        "languages": [
            {"code": code, "name": name}
            for code, name in sorted(
                language_service.ALIGNABLE_LANGUAGES.items(), key=lambda kv: kv[1]
            )
        ],
    }


@router.get("", response_model=list[CampaignSummary])
async def list_campaigns(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[CampaignSummary]:
    """List all campaigns the authenticated user belongs to."""
    return await campaign_service.list_user_campaigns(db, current_user.id)


@router.post("", response_model=CampaignResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("20/hour")
async def create_campaign(
    request: Request,
    data: CampaignCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CampaignResponse:
    """Create a new campaign. The creator becomes its owner and its GM (#644).

    Optionally from a template or the one-shot preset (#727, IS-222/IS-223/
    IS-356) — see `campaign_service.create_campaign` for what each one sets.
    """
    try:
        campaign = await campaign_service.create_campaign(db, current_user, data)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return await campaign_service.to_campaign_response(db, campaign, current_user)


# ── Import (literal path — must precede /{campaign_id}) ───────────────────────


@router.post(
    "/import",
    response_model=ImportJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    # The body is read as it arrives (see below), so FastAPI is not told of a
    # ``File`` parameter and would document no body at all.
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {"file": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
)
@limiter.limit("5/minute")
async def import_campaign_endpoint(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ImportJobResponse:
    """Import a campaign from a Quest Board export zip (any authenticated user or admin).

    Always creates a brand-new campaign; never overwrites existing data.
    The importing user becomes the owner and the GM (#644).  Existing campaign members are
    imported as unlinked stubs pending GM assignment.

    **The file is received here and read by the worker** (#1054, D281). The
    answer is a 202 with the import's job, which ``GET /import/jobs/{id}``
    follows to ``done`` (with what this route answered before: the new
    campaign and what did not come with it) or ``failed`` (with the sentence
    and the status the import would have been refused with).

    The file (multipart field ``file``) is received onto disk as it arrives
    (#991 part 2, ``archive_zip``), into a place the worker shares
    (``import_jobs``). One larger than the import limit (Admin → Import a
    campaign) is a 413, refused on its ``Content-Length`` or, without one, the
    moment it goes over. A file that is not a zip an export could have made
    is a 422 here and now: that takes no reading. Everything that does (what
    ``data.json`` says, each file in it) is the worker's, and its refusals
    are the job's.

    A person with an import already under way is a 429, and a server with
    two under way a 503, before a byte of the body is read; "under way" is
    arriving, waiting for the worker or being read.
    """
    from app.services import archive_zip, import_jobs
    from app.services.import_service import ImportError as ImportErr

    # A place in the limits, taken before a byte of the body is read
    # (reviewer finding 3) and held by the job's row until the job ends. The
    # 5/minute limiter above still applies; this bounds what one burst can
    # hold open and queue, which that does not.
    job_id = (await import_jobs.open_job(db, current_user.id)).id
    waiting_sent = False
    try:
        limit = await settings_service.get_campaign_import_limit_bytes(db)
        # Reading the limit opened a transaction. An upload can take many
        # minutes, and a connection held idle in a transaction for all of them
        # is one the pool does not have: end it here. Nothing has been written.
        await db.commit()

        upload = await archive_zip.spool_upload(
            request,
            limit,
            spool=lambda: import_jobs.open_receiving(job_id),
            arriving=import_jobs.Heartbeat(db, job_id),
        )
        try:
            # What can be told without reading anything: it is a zip, with
            # an end record, no more entries than an export has, none
            # encrypted or oddly compressed or named twice, and a data.json.
            await archive_zip.off_loop(_check_import_container, upload.file, limit)
        except ImportErr as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            )
        finally:
            upload.file.close()
        import_jobs.keep_upload(job_id)
        if not await import_jobs.set_waiting(db, job_id, limit):
            # The job was taken for dead while its file arrived.
            raise archive_zip.stalled_upload()
        waiting_sent = True
        await db.commit()
    except Exception:
        # One case is not known to have failed: "waiting" was committed and
        # the wait for it raised. If it landed, the job holds the person's
        # place and the worker will be asked for a file: removing the file
        # here would leave it waiting for the sweep and then fail it for an
        # upload that was never missing. So the job is looked up afresh, and
        # if it is waiting the import goes on from here.
        if not (waiting_sent and await import_jobs.is_waiting(job_id)):
            # Refused, or failed: the answer is this request's, so there is
            # no job to follow and no file to keep.
            import_jobs.remove_upload(job_id)
            try:
                await import_jobs.drop_job(db, job_id)
                await db.commit()
            except Exception:  # noqa: BLE001 — the sweep removes a row left behind
                logger.warning("import %s: could not forget its job", job_id)
            raise
        logger.warning("import %s: its commit landed unanswered; going on", job_id)
    except BaseException:
        # The client went away, or the request was cancelled. The row is
        # forgotten in a session of its own, which this request's teardown
        # cannot close under it; if that fails, a job that has stopped
        # arriving holds no place after five minutes and the sweep removes it.
        import_jobs.remove_upload(job_id)
        forgetting = asyncio.ensure_future(_forget_import_job(job_id))
        _forgetting.add(forgetting)
        forgetting.add_done_callback(_forgetting.discard)
        raise

    # Committed, then queued (#850). If it cannot be queued the person is
    # told now, and nothing is left waiting for a worker that was never asked.
    try:
        await import_jobs.queue(job_id)
    except Exception:  # noqa: BLE001 — the broker is away
        logger.warning("import %s: could not be queued", job_id)
        await import_jobs.fail(
            db, job_id, import_jobs.NOT_QUEUED, only_from=("waiting",)
        )
        await db.commit()
        import_jobs.remove_upload(job_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=import_jobs.NOT_QUEUED[1],
        )
    job = await import_jobs.get_job(db, job_id)
    return ImportJobResponse(**import_jobs.view(job))


#: The clean-ups of cancelled imports that are still running, held so they
#: are not collected half-way.
_forgetting: set = set()


def _check_import_container(fileobj, limit: int) -> None:
    """Open the upload as an archive and let it go: every check
    ``archive_zip.Archive`` makes on opening, and that there is a
    ``data.json`` in it. Nothing is decompressed. Blocking."""
    from app.services import archive_zip
    from app.services.import_service import NO_DATA_JSON, ImportError as ImportErr

    archive = archive_zip.Archive(fileobj, limit)
    try:
        if not archive.has("data.json"):
            raise ImportErr(NO_DATA_JSON)
    finally:
        archive.close()


async def _forget_import_job(job_id: uuid.UUID) -> None:
    """Remove the row of an import whose request was cancelled while its
    file arrived."""
    from app.database import task_session
    from app.services import import_jobs

    try:
        # The only session helper allowed outside database.py (#814).
        async with task_session() as fresh:
            await import_jobs.drop_job(fresh, job_id)
            await fresh.commit()
    except Exception:  # noqa: BLE001 — the sweep removes a row left behind
        logger.warning("import %s: could not forget its job", job_id)


@router.get("/import/jobs/latest", response_model=ImportJobResponse | None)
async def get_my_latest_import(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ImportJobResponse | None:
    """The caller's own newest import (#1054): one waiting or being read, or
    one that ended in the last day. ``null`` when there is none.

    For the page that started an import and was left: it asks on the way
    back in. Only ever the caller's own, an administrator's included.
    """
    from app.services import import_jobs

    job = await import_jobs.latest_job(db, current_user.id)
    return None if job is None else ImportJobResponse(**import_jobs.view(job))


@router.get("/import/jobs/{job_id}", response_model=ImportJobResponse)
async def get_import_job(
    job_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ImportJobResponse:
    """Where an import has got to (#1054).

    ``waiting`` for the worker, ``working`` while it is read, ``done`` with
    ``result`` (the new campaign and what did not come with it), or
    ``failed`` with ``detail`` and ``status_code``: the sentence and the
    status the import would have been refused with.

    For the person who started it, and an instance administrator. To anyone
    else it is a 404, the same as a job that does not exist: a refusal's
    sentence can name what is in the file.
    """
    from app.services import import_jobs

    job = await import_jobs.readable_job(
        db, job_id, current_user.id, bool(current_user.is_admin)
    )
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that import. Check the link and try again.",
        )
    return ImportJobResponse(**import_jobs.view(job))


# ── Join (literal path — must precede /{campaign_id}) ─────────────────────────


@router.post("/join", response_model=JoinResponse)
@limiter.limit("20/minute")
async def join_campaign(
    request: Request,
    body: JoinRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> JoinResponse:
    """Redeem an invite code (#643).

    Used by the dashboard Join box and the `/join/<code>` landing page alike.
    ``outcome`` is ``joined`` (now a player), ``requested`` (waiting for the
    GM's approval — not a member, so no campaign details are returned) or
    ``already_member`` (nothing happened and no use was consumed). Every dead
    invite is the same 400 with the same message.
    """
    try:
        redemption = await invite_service.redeem_invite(
            db, body.invite_code.strip(), current_user
        )
    except invite_service.InviteRefused as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    await db.commit()
    return JoinResponse(
        outcome=redemption.outcome,
        campaign_id=redemption.campaign.id,
        campaign_name=redemption.campaign.name,
    )


# ── Single-campaign endpoints ──────────────────────────────────────────────────


@router.get("/{campaign_id}", response_model=CampaignResponse)
async def get_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CampaignResponse:
    campaign = await campaign_service.get_campaign(db, campaign_id)
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that campaign. Check the link and try again.",
        )
    out = await campaign_service.to_campaign_response(db, campaign, current_user)
    from app.services import world_calendar_service

    out.world_today = await world_calendar_service.today(db, campaign_id)
    return out


@router.patch("/{campaign_id}", response_model=CampaignResponse)
async def update_campaign(
    campaign_id: uuid.UUID,
    data: CampaignUpdate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CampaignResponse:
    campaign = await campaign_service.get_campaign(db, campaign_id)
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that campaign. Check the link and try again.",
        )
    try:
        campaign = await campaign_service.update_campaign(db, campaign, data)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return await campaign_service.to_campaign_response(db, campaign, current_user)


def _preview_session(session: Session) -> RetentionPreviewSession:
    return RetentionPreviewSession(
        id=session.id,
        title=session.title,
        date=session.confirmed_time or session.created_at,
    )


@router.get("/{campaign_id}/retention-preview", response_model=RetentionPreviewResponse)
async def retention_preview(
    campaign_id: uuid.UUID,
    audio_mode: Literal[
        "trash_after_approval",
        "trash_after_processing",  # legacy spelling (#427, #834); normalised on read
        "retain_days",
        "retain_indefinitely",
    ]
    | None = Query(default=None),
    audio_days: int | None = Query(default=None, ge=1, le=MAX_RETENTION_DAYS),
    transcript_mode: Literal["retain_months", "retain_indefinitely"] | None = Query(
        default=None
    ),
    transcript_months: int | None = Query(default=None, ge=1, le=MAX_RETENTION_MONTHS),
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> RetentionPreviewResponse:
    """What a retention pair the GM has typed would take, before saving (#778).

    The four parameters are the four retention fields the settings page would
    PATCH; one left out is "the instance's", as a null is on the campaign. The
    answer is the nightly sweep's own selection (``retention.
    select_retention_catch``) run with that pair: the sessions whose audio would
    go to the bin, and those whose transcript would (#680) — with how many
    days the bin keeps either before it is deleted for good.

    An over-cap pair is refused with the same 400 and the same sentence
    ``PATCH /api/campaigns/{id}`` gives, so the page can say so before anyone
    saves. Nothing is written.
    """
    campaign = await campaign_service.get_campaign(db, campaign_id)
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that campaign. Check the link and try again.",
        )
    try:
        catch = await campaign_service.preview_retention(
            db,
            campaign,
            audio_mode=audio_mode,
            audio_days=audio_days,
            transcript_mode=transcript_mode,
            transcript_months=transcript_months,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    def newest_first(sessions):
        items = [_preview_session(s) for s in sessions]
        return sorted(items, key=lambda s: (s.date, str(s.id)), reverse=True)

    return RetentionPreviewResponse(
        audio=newest_first(catch.audio),
        transcripts=newest_first(catch.transcripts),
        bin_days=await settings_service.get_audio_trash_retention_days(db),
    )


class DiscordTestRequest(BaseModel):
    """Which half of a campaign's Discord wiring to test, and with what (#369)."""

    target: Literal["channel", "webhook"]
    # Values from the still-unsaved edit form, so a GM can check an ID before
    # committing it. Absent means "use what is stored on the campaign".
    guild_id: str | None = Field(default=None, max_length=30)
    channel_id: str | None = Field(default=None, max_length=30)
    webhook_url: str | None = Field(default=None, max_length=500)


@router.post("/{campaign_id}/discord-test", response_model=dict)
@limiter.limit("10/minute")
async def campaign_discord_test(
    request: Request,
    campaign_id: uuid.UUID,
    data: DiscordTestRequest,
    gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Test one side of a campaign's Discord wiring and report what happened (#369).

    Three things are deliberately different from the button this replaces:

    It is **per field**. The channel ID and the webhook URL are independent
    routes to Discord that fail for unrelated reasons, and testing them together
    made the working one alibi the broken one.

    It is **GM-authorised**, not admin-only. The old button called
    ``/api/admin/settings/bot/test-notify`` from a page any GM can open, so for
    every self-hoster who is not their own site admin it answered 403.

    And it is **synchronous**. The old path published to Redis and reported
    success on the publish — the same lie as the silent black hole this issue is
    about, since a bad channel ID fails well after that point. The bot resolves
    the channel and posts before answering, so "sent" means sent.

    The result for the campaign's saved channel is also written to
    ``discord_delivery_status``: a passing test is the cheapest way to clear a
    stale warning, and a failing one puts the banner up immediately rather than
    waiting for the next real notification. A channel that is only typed in the
    form says nothing about where the campaign's posts go.
    """
    import httpx

    campaign = await campaign_service.get_campaign(db, campaign_id)
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that campaign. Check the link and try again.",
        )

    if data.target == "webhook":
        webhook_url = (data.webhook_url or campaign.discord_webhook_url or "").strip()
        if not webhook_url:
            return {"ok": False, "error": "No Discord webhook URL to test."}
        # Same guard the send path applies (#SSRF): this endpoint would
        # otherwise let any GM make the server POST to an arbitrary host.
        if not is_discord_webhook_url(webhook_url):
            return {
                "ok": False,
                "error": "That is not a Discord webhook URL.",
            }
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.post(
                    webhook_url,
                    json={
                        "content": (
                            f"✅ Quest Board test message for **{campaign.name}** — "
                            "this webhook is working."
                        )
                    },
                    timeout=10.0,
                )
            if resp.status_code >= 400:
                return {
                    "ok": False,
                    "error": f"Discord rejected the webhook (HTTP {resp.status_code}).",
                }
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": f"Could not reach Discord: {exc}"}

    # ── target == "channel" ───────────────────────────────────────────────────
    channel_id = (data.channel_id or campaign.notification_channel_id or "").strip()
    guild_id = (data.guild_id or campaign.guild_id or "").strip()
    if not channel_id:
        return {"ok": False, "error": "No notification channel ID to test."}

    async def record(**outcome) -> None:
        if channel_id != (campaign.notification_channel_id or "").strip():
            return
        await discord_delivery_service.record_delivery_status(
            db, campaign_id, channel_id=channel_id, event_type="test", **outcome
        )

    if not channel_id.isdigit():
        message = (
            "That notification channel ID isn't a Discord channel ID — it must "
            "be digits only. Turn on Developer Mode in Discord, then right-click "
            "the channel and choose Copy Channel ID."
        )
        await record(state="failing", reason="invalid_id", message=message)
        return {"ok": False, "error": message}

    bot_url = await settings_service.get_bot_url(db)
    if not bot_url:
        return {
            "ok": False,
            "error": "No Discord bot URL is configured for this instance.",
        }
    bot_key = await settings_service.get_bot_api_key(db) or ""

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{bot_url.rstrip('/')}/test-channel",
                headers={"X-Bot-Key": bot_key},
                json={
                    "guild_id": guild_id,
                    "channel_id": channel_id,
                    "campaign_id": str(campaign_id),
                    # "Dana sent this test. Posts for The Amberwake Accord
                    # will arrive in this channel." (lane 10, EX-036). The
                    # bot's internal HTTP; an older bot ignores both.
                    "sent_by": display_name(gm) or "",
                    "campaign_name": campaign.name,
                },
                timeout=15.0,
            )
    except Exception as exc:
        # The bot being unreachable says nothing about the channel, so the
        # stored status is left alone rather than blamed on the GM's ID.
        return {"ok": False, "error": f"Could not reach the Discord bot: {exc}"}

    if resp.status_code == 404:
        return {
            "ok": False,
            "error": (
                "The running bot is older than this Quest Board and has no "
                "channel test. Upgrade the bot image, or send a real "
                "notification to check the channel."
            ),
        }
    if resp.status_code != 200:
        return {"ok": False, "error": f"The bot returned HTTP {resp.status_code}."}

    try:
        body = resp.json()
    except Exception:
        return {"ok": False, "error": "The bot returned an unreadable response."}

    if body.get("ok"):
        await record(
            state="ok",
            message="A test message was posted to this channel successfully.",
        )
        return {"ok": True}

    message = str(body.get("message") or "The bot could not post to that channel.")
    await record(state="failing", reason=body.get("reason"), message=message)
    return {"ok": False, "error": message}


class DiscordGuildOut(BaseModel):
    """One guild the bot shares with a linked Discord account (D226)."""

    id: str
    name: str
    member_count: int | None = None


class DiscordGuildsOut(BaseModel):
    linked: bool
    guilds: list[DiscordGuildOut] = Field(default_factory=list)


class DiscordChannelOut(BaseModel):
    id: str
    name: str


class DiscordChannelsOut(BaseModel):
    linked: bool
    text_channels: list[DiscordChannelOut] = Field(default_factory=list)
    voice_channels: list[DiscordChannelOut] = Field(default_factory=list)


@router.get("/{campaign_id}/discord-guilds", response_model=DiscordGuildsOut)
async def campaign_discord_guilds(
    campaign_id: uuid.UUID,
    gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> DiscordGuildsOut:
    """The Discord servers this GM can pick from, for D226's server picker.

    ``campaign_id`` exists only to authorise the caller through ``require_gm``
    — a player, or a GM of some other campaign, is refused before this body
    ever runs. What comes back never depends on which of a GM's campaigns
    asked, because it never depends on the campaign at all: it depends on
    *this signed-in user's own verified Discord link*, resolved here from
    ``platform_links`` and never taken from anything the client sent. A GM
    with no verified link gets ``linked: false`` and an empty list — Settings
    → Discord falls back to the typed ID, exactly as before this picker.
    """
    import httpx

    link = await notification_settings_service.verified_discord_link(db, gm.id)
    if link is None:
        return DiscordGuildsOut(linked=False, guilds=[])

    bot_url = await settings_service.get_bot_url(db)
    if not bot_url:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="No Discord bot URL is set for this instance. An admin sets it in Admin → Bot Settings.",
        )
    bot_key = await settings_service.get_bot_api_key(db) or ""

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{bot_url.rstrip('/')}/discord/guilds",
                headers={"X-Bot-Key": bot_key},
                params={"user_id": link.platform_user_id},
                timeout=15.0,
            )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Quest Board couldn't reach the Discord bot. Check that the bot is running. Details: {exc}",
        ) from exc

    if resp.status_code == 404:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "The bot is older than this Quest Board instance, and has no server "
                "picker. Upgrade it, or manually specify the server ID."
            ),
        )
    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"The bot answered with an error. Try again. Details: HTTP {resp.status_code}",
        )

    body = resp.json()
    return DiscordGuildsOut(linked=True, guilds=body.get("guilds", []))


@router.get(
    "/{campaign_id}/discord-guilds/{guild_id}/channels",
    response_model=DiscordChannelsOut,
)
async def campaign_discord_channels(
    campaign_id: uuid.UUID,
    guild_id: str,
    gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> DiscordChannelsOut:
    """The text and voice channels the bot can see in one of this GM's own
    servers, for D226's channel and voice-channel pickers.

    ``guild_id`` comes from the client — it is whichever row of
    ``discord-guilds`` the GM picked — but it never becomes a security
    decision here: the bot is asked with *this GM's own linked Discord
    account* and re-checks that account is actually a member of that guild,
    answering 404 for any guild it isn't. Typing an arbitrary id, or one
    belonging to a server this GM only *thinks* looks familiar, gets exactly
    the same refusal as a guild the bot has never heard of.
    """
    import httpx

    link = await notification_settings_service.verified_discord_link(db, gm.id)
    if link is None:
        return DiscordChannelsOut(linked=False)

    bot_url = await settings_service.get_bot_url(db)
    if not bot_url:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="No Discord bot URL is set for this instance. An admin sets it in Admin → Bot Settings.",
        )
    bot_key = await settings_service.get_bot_api_key(db) or ""

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{bot_url.rstrip('/')}/discord/channels",
                headers={"X-Bot-Key": bot_key},
                params={"user_id": link.platform_user_id, "guild_id": guild_id},
                timeout=15.0,
            )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Quest Board couldn't reach the Discord bot. Check that the bot is running. Details: {exc}",
        ) from exc

    if resp.status_code == 404:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That server isn't one the bot can see you in.",
        )
    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"The bot answered with an error. Try again. Details: HTTP {resp.status_code}",
        )

    body = resp.json()
    return DiscordChannelsOut(
        linked=True,
        text_channels=body.get("text_channels", []),
        voice_channels=body.get("voice_channels", []),
    )


@router.delete("/{campaign_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_campaign(
    campaign_id: uuid.UUID,
    confirm_name: str = Query(
        ...,
        description="The campaign's exact name, typed by the owner to confirm.",
    ),
    current_user: User = Depends(require_owner),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Move a campaign to the trash (#405). Owner only (#644).

    Any GM could do this until #644, which made the most destructive action in
    the app available to everyone who runs the game rather than to the one
    person accountable for the campaign.

    Two deliberate pieces of friction, because this is the most destructive
    action in the app and used to be one reflexive `confirm()` click:

    `confirm_name` must match the campaign's name exactly. It is checked here
    and not only in the browser — the frontend dialog is the ergonomics, the
    server-side check is the guarantee, and a typed name cannot be dismissed
    by muscle memory the way a native confirm can.

    And it is a trash, not a delete: recoverable until
    `purge_trashed_campaigns` decides the grace has elapsed. Still a 204 —
    from the caller's side the campaign is gone.
    """
    campaign = await campaign_service.get_campaign(db, campaign_id)
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that campaign. Check the link and try again.",
        )
    # Exact match, only outer whitespace forgiven — a name differing by case or
    # inner spacing means the GM is looking at a different campaign than the one
    # this request would delete, which is the mistake being guarded against.
    if confirm_name.strip() != campaign.name.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Type the campaign's name exactly to delete it.",
        )
    campaign_name = campaign.name
    await campaign_service.delete_campaign(db, campaign, deleted_by=current_user.id)
    await audit_service.log_event(
        db,
        event="campaign.trashed",
        description=f"Campaign {campaign_name!r} ({campaign_id}) moved to the trash",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="campaign",
        target_id=str(campaign_id),
        context={"campaign_name": campaign_name},
    )
    await db.commit()


@router.get("/trash/mine")
async def list_campaign_trash(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    """Campaigns this GM has deleted, with when each stops being recoverable.

    Not under `/{campaign_id}` on purpose: every path in that shape resolves
    through `require_gm`, which 404s a trashed campaign by design (#405). The
    trash has to live outside the gate it exists to see behind.

    The countdown comes from `retention.trash_purge_at`, the same function the
    purge itself uses, so what a GM is shown and what actually happens cannot
    drift apart.
    """
    from app.retention import trash_purge_at
    from app.services.settings_service import get_trash_retention_days

    retention_days = await get_trash_retention_days(db)
    campaigns = await campaign_service.list_trashed_campaigns(db, current_user.id)
    return [
        {
            "id": str(c.id),
            "name": c.name,
            "game_system": game_system_service.resolve_effective_system_name(c),
            "deleted_at": c.deleted_at.isoformat() if c.deleted_at else None,
            "purge_at": (
                at.isoformat()
                if (at := trash_purge_at(c.deleted_at, retention_days))
                else None
            ),
        }
        for c in campaigns
    ]


@router.post("/{campaign_id}/undelete", response_model=CampaignResponse)
async def undelete_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CampaignResponse:
    """Take a campaign back out of the trash (#405).

    `/undelete` rather than `/restore` because `/restore` already means
    un-archive, and it cannot use `require_owner` because every campaign
    dependency 404s trashed campaigns — so the check is made here, directly,
    against the trashed row.

    The owner or an instance admin (#644). It was any GM before; since only the
    owner can trash a campaign, only the owner takes it back out, and an admin
    can for a campaign whose owner has disappeared.
    """
    await trash_service.lock_row(db, Campaign, campaign_id)
    campaign = await campaign_service.get_campaign(
        db, campaign_id, include_deleted=True
    )
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that campaign. Check the link and try again.",
        )
    if not (current_user.is_admin or is_campaign_owner(campaign, current_user)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the campaign's owner or an instance admin can do this.",
        )
    if campaign.deleted_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That campaign isn't in the trash.",
        )

    restored = await campaign_service.restore_deleted_campaign(db, campaign)
    await audit_service.log_event(
        db,
        event="campaign.untrashed",
        description=f"Campaign {restored.name!r} ({campaign_id}) restored from trash",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="campaign",
        target_id=str(campaign_id),
        context={"campaign_name": restored.name},
    )
    await db.commit()
    return await campaign_service.to_campaign_response(db, restored, current_user)


@router.post("/{campaign_id}/archive", response_model=CampaignArchiveResponse)
async def archive_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_owner),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CampaignArchiveResponse:
    """Archive a campaign, and say how many future sessions just went quiet.

    Owner only (#644): archiving decides the campaign's lifecycle, which is the
    owner's call, not every GM's.

    Archiving warns rather than refuses (#479): future sessions already
    materialised by a recurring series are kept and simply stop being announced,
    so the count comes back with the campaign for the archived banner to show.
    """
    campaign = await campaign_service.get_campaign(db, campaign_id)
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that campaign. Check the link and try again.",
        )
    silenced = await campaign_service.count_future_sessions(db, campaign_id)
    try:
        archived = await campaign_service.archive_campaign(db, campaign)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    await audit_service.log_event(
        db,
        event="campaign.archived",
        description=f"Campaign {campaign_id} archived",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="campaign",
        target_id=str(campaign_id),
        context={"campaign_id": str(campaign_id), "silenced_future_sessions": silenced},
    )
    await db.commit()
    return CampaignArchiveResponse(
        **(
            await campaign_service.to_campaign_response(db, archived, current_user)
        ).model_dump(),
        silenced_future_sessions=silenced,
    )


@router.post("/{campaign_id}/restore", response_model=CampaignResponse)
async def restore_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_owner_or_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CampaignResponse:
    """Un-archive. The owner, or an instance admin (#644).

    Admin-only before #644, which left a GM who archived by mistake asking
    whoever runs the instance (#382). The owner now archives and un-archives
    their own campaign; admins keep this for a campaign with no reachable owner.
    """
    campaign = await campaign_service.get_campaign(db, campaign_id)
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that campaign. Check the link and try again.",
        )
    try:
        restored = await campaign_service.restore_campaign(db, campaign)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    await audit_service.log_event(
        db,
        event="campaign.restored",
        description=f"Campaign {campaign_id} restored",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="campaign",
        target_id=str(campaign_id),
        context={"campaign_id": str(campaign_id)},
    )
    await db.commit()
    return await campaign_service.to_campaign_response(db, restored, current_user)


# ── Invites and join approval (#643) ───────────────────────────────────────────
#
# Every route here authorises through `require_membership_manager`, i.e.
# `invite_service.can_manage_membership` — "GM or owner", with the owner half
# arriving in #644. Do not swap one of them to `require_gm`.


def _invite_response(invite) -> InviteResponse:
    return InviteResponse(
        id=invite.id,
        code=invite.code,
        label=invite.label,
        created_at=invite.created_at,
        expires_at=invite.expires_at,
        max_uses=invite.max_uses,
        use_count=invite.use_count,
        is_live=invite_service.invite_is_live(invite),
        invited_role=invite.invited_role,
    )


@router.get("/{campaign_id}/invites", response_model=list[InviteResponse])
async def list_invites(
    campaign_id: uuid.UUID,
    campaign: Campaign = Depends(require_membership_manager),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[InviteResponse]:
    """Every invite not revoked, newest first, with whether each still works."""
    invites = await invite_service.list_invites(db, campaign.id)
    return [_invite_response(invite) for invite in invites]


@router.post(
    "/{campaign_id}/invites",
    response_model=InviteResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("60/hour")
async def create_invite(
    request: Request,
    campaign_id: uuid.UUID,
    body: InviteCreate,
    campaign: Campaign = Depends(require_membership_manager),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> InviteResponse:
    """Issue a new invite link — expires in N days, or never (D92) — and,
    optionally, runs out after a number of uses."""
    invite = await invite_service.create_invite(
        db,
        campaign,
        current_user,
        expires_in_days=body.expires_in_days,
        max_uses=body.max_uses,
        label=body.label,
    )
    await audit_service.log_event(
        db,
        event="campaign.invite.created",
        description=f"Invite link created for campaign {campaign.id}",
        actor_id=current_user.id,
        campaign_id=campaign.id,
        target_type="invite",
        target_id=str(invite.id),
        context={
            "expires_in_days": body.expires_in_days,
            "max_uses": body.max_uses,
        },
    )
    await db.commit()
    return _invite_response(invite)


@router.delete(
    "/{campaign_id}/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def revoke_invite(
    campaign_id: uuid.UUID,
    invite_id: uuid.UUID,
    campaign: Campaign = Depends(require_membership_manager),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Revoke an invite. It stops working at once and leaves the GM's list."""
    invite = await invite_service.get_invite(db, campaign.id, invite_id)
    if invite is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that invite. Check the link and try again.",
        )
    await invite_service.revoke_invite(db, invite)
    await audit_service.log_event(
        db,
        event="campaign.invite.revoked",
        description=f"Invite link revoked for campaign {campaign.id}",
        actor_id=current_user.id,
        campaign_id=campaign.id,
        target_type="invite",
        target_id=str(invite.id),
    )
    await db.commit()


@router.put("/{campaign_id}/join-approval", response_model=CampaignResponse)
async def set_join_approval(
    campaign_id: uuid.UUID,
    body: JoinApprovalUpdate,
    campaign: Campaign = Depends(require_membership_manager),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CampaignResponse:
    """The "New members need my approval" toggle.

    Its own endpoint rather than a field on the campaign PATCH, because that
    PATCH is GM-only and this setting is "GM or owner" (#644). Turning it off
    leaves requests already waiting where they are: they were made under the
    rule the GM had then, and approving them is still one click.
    """
    campaign.join_requires_approval = body.join_requires_approval
    await audit_service.log_event(
        db,
        event="campaign.join_approval.updated",
        description=(
            f"Join approval {'required' if body.join_requires_approval else 'not required'}"
            f" for campaign {campaign.id}"
        ),
        actor_id=current_user.id,
        campaign_id=campaign.id,
        target_type="campaign",
        target_id=str(campaign.id),
        context={"join_requires_approval": body.join_requires_approval},
    )
    await db.commit()
    refreshed = await campaign_service.get_campaign(db, campaign.id)
    return await campaign_service.to_campaign_response(db, refreshed, current_user)


@router.get("/{campaign_id}/join-requests", response_model=list[JoinRequestResponse])
async def list_join_requests(
    campaign_id: uuid.UUID,
    campaign: Campaign = Depends(require_membership_manager),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[JoinRequestResponse]:
    """People waiting for approval, oldest first."""
    rows = await invite_service.list_join_requests(db, campaign.id)
    return [
        JoinRequestResponse(
            id=join_request.id,
            user_id=user.id,
            display_name=user.effective_display_name,
            avatar_url=user.avatar_url,
            requested_at=join_request.created_at,
            invite_label=invite.label if invite is not None else None,
        )
        for join_request, user, invite in rows
    ]


async def _get_join_request_or_404(db, campaign_id, request_id):
    join_request = await invite_service.get_join_request(db, campaign_id, request_id)
    if join_request is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that join request. Check the link and try again.",
        )
    return join_request


@router.post(
    "/{campaign_id}/join-requests/{request_id}/approve",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def approve_join_request(
    campaign_id: uuid.UUID,
    request_id: uuid.UUID,
    campaign: Campaign = Depends(require_membership_manager),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Let a waiting person in as a player."""
    join_request = await _get_join_request_or_404(db, campaign.id, request_id)
    user_id = join_request.user_id
    await invite_service.approve_join_request(
        db, join_request, actor_id=current_user.id
    )
    await audit_service.log_event(
        db,
        event="campaign.join_request.approved",
        description=f"Join request from {user_id} approved for campaign {campaign.id}",
        actor_id=current_user.id,
        campaign_id=campaign.id,
        target_type="member",
        target_id=str(user_id),
    )
    await db.commit()


@router.post(
    "/{campaign_id}/join-requests/{request_id}/decline",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def decline_join_request(
    campaign_id: uuid.UUID,
    request_id: uuid.UUID,
    campaign: Campaign = Depends(require_membership_manager),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Turn a waiting person away. They are not told; they simply never get in."""
    join_request = await _get_join_request_or_404(db, campaign.id, request_id)
    user_id = join_request.user_id
    await invite_service.decline_join_request(db, join_request)
    await audit_service.log_event(
        db,
        event="campaign.join_request.declined",
        description=f"Join request from {user_id} declined for campaign {campaign.id}",
        actor_id=current_user.id,
        campaign_id=campaign.id,
        target_type="user",
        target_id=str(user_id),
    )
    await db.commit()


# ── Ownership (#644) ───────────────────────────────────────────────────────────
#
# The owner is a property of the campaign, not a role. Offers go through
# `ownership_service`, which never commits: each route commits once after its
# audit entry. A refusal that resolved an offer on the way (an expired or stale
# one) is committed before the error is raised, so the resolution sticks.


async def _ownership_refusal(db: AsyncSession, exc: ownership_service.OwnershipError):
    await db.commit()
    return HTTPException(status_code=exc.status_code, detail=str(exc))


async def _offer_response(db: AsyncSession, offer) -> OwnershipOfferResponse:
    from app.schemas.campaign import CampaignOwnerRef

    people = {
        user.id: user
        for user in (
            await db.execute(
                sel(User).where(User.id.in_([offer.from_user_id, offer.to_user_id]))
            )
        ).scalars()
    }

    def ref(user_id):
        user = people.get(user_id)
        return CampaignOwnerRef(
            id=user_id,
            display_name=user.effective_display_name if user else "Unknown",
        )

    return OwnershipOfferResponse(
        id=offer.id,
        campaign_id=offer.campaign_id,
        from_user=ref(offer.from_user_id),
        to_user=ref(offer.to_user_id),
        created_at=offer.created_at,
        expires_at=offer.expires_at,
    )


@router.get(
    "/{campaign_id}/ownership/offer", response_model=OwnershipOfferResponse | None
)
async def get_ownership_offer(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> OwnershipOfferResponse | None:
    """The pending ownership offer, for its two parties; null for everyone else.

    Null rather than 403 for other members, so the campaign page can ask on
    every load without special-casing who is looking. An offer past its expiry
    is treated as expired by this read, in memory, and comes back null; the
    Beat task ``expire_ownership_offers`` resolves it (#1178).
    """
    campaign = await db.get(Campaign, campaign_id)
    offer = await ownership_service.get_open_offer(db, campaign_id, expire=False)
    if offer is None or current_user.id not in (campaign.owner_id, offer.to_user_id):
        return None
    return await _offer_response(db, offer)


@router.post(
    "/{campaign_id}/ownership/offer",
    response_model=OwnershipOfferResponse,
    status_code=status.HTTP_201_CREATED,
)
async def offer_ownership(
    campaign_id: uuid.UUID,
    body: OwnershipOfferCreate,
    current_user: User = Depends(require_owner),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> OwnershipOfferResponse:
    """Offer ownership to another member. Nothing changes until they accept."""
    campaign = await db.get(Campaign, campaign_id)
    try:
        offer = await ownership_service.create_offer(
            db, campaign, current_user, body.user_id
        )
    except ownership_service.OwnershipError as exc:
        raise await _ownership_refusal(db, exc)
    await audit_service.log_event(
        db,
        event="campaign.ownership.offered",
        description=f"Ownership of campaign {campaign_id} offered to {body.user_id}",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="user",
        target_id=str(body.user_id),
        context={"offer_id": str(offer.id), "expires_at": offer.expires_at.isoformat()},
    )
    await db.commit()
    return await _offer_response(db, offer)


@router.delete("/{campaign_id}/ownership/offer", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_ownership_offer(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_owner),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """The owner withdraws a pending offer."""
    campaign = await db.get(Campaign, campaign_id)
    try:
        offer = await ownership_service.cancel_offer(db, campaign)
    except ownership_service.OwnershipError as exc:
        raise await _ownership_refusal(db, exc)
    await audit_service.log_event(
        db,
        event="campaign.ownership.offer_cancelled",
        description=f"Ownership offer for campaign {campaign_id} cancelled",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="user",
        target_id=str(offer.to_user_id),
        context={"offer_id": str(offer.id)},
    )
    await db.commit()


@router.post("/{campaign_id}/ownership/accept", response_model=CampaignResponse)
async def accept_ownership_offer(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CampaignResponse:
    """The recipient accepts, and becomes the owner in the same transaction.

    Membership is the only dependency: who may accept is "the person the offer
    names", which only the offer row can say. Returns the campaign, so the page
    can redraw the owner-only controls at once.
    """
    campaign = await db.get(Campaign, campaign_id)
    previous_owner = campaign.owner_id
    try:
        offer = await ownership_service.accept_offer(db, campaign, current_user)
    except ownership_service.OwnershipError as exc:
        raise await _ownership_refusal(db, exc)
    await audit_service.log_event(
        db,
        event="campaign.ownership.transferred",
        description=(
            f"Ownership of campaign {campaign_id} transferred from "
            f"{previous_owner} to {current_user.id}"
        ),
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="campaign",
        target_id=str(campaign_id),
        context={
            "offer_id": str(offer.id),
            "from_user_id": str(previous_owner),
            "to_user_id": str(current_user.id),
        },
    )
    await db.commit()
    refreshed = await campaign_service.get_campaign(db, campaign_id)
    return await campaign_service.to_campaign_response(db, refreshed, current_user)


@router.post("/{campaign_id}/ownership/decline", status_code=status.HTTP_204_NO_CONTENT)
async def decline_ownership_offer(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """The recipient declines. The owner stays the owner."""
    campaign = await db.get(Campaign, campaign_id)
    try:
        offer = await ownership_service.decline_offer(db, campaign, current_user)
    except ownership_service.OwnershipError as exc:
        raise await _ownership_refusal(db, exc)
    await audit_service.log_event(
        db,
        event="campaign.ownership.offer_declined",
        description=f"Ownership offer for campaign {campaign_id} declined",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="user",
        target_id=str(current_user.id),
        context={"offer_id": str(offer.id)},
    )
    await db.commit()


# ── Members ────────────────────────────────────────────────────────────────────


@router.delete("/{campaign_id}/members/me", status_code=status.HTTP_204_NO_CONTENT)
async def leave_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Leave a campaign voluntarily.

    The owner cannot leave while they own it (#644); anyone else can, including
    the last GM.
    """
    try:
        await campaign_service.leave_campaign(db, campaign_id, current_user.id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.put("/{campaign_id}/members/{user_id}/role", response_model=MemberResponse)
async def set_member_role(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    body: MemberRoleUpdate,
    current_user: User = Depends(require_owner),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MemberResponse:
    """Make a member a GM, or remove the GM role. Owner only (#644).

    Before #644 nothing could make anyone a GM: only creating or importing a
    campaign did. The owner may change their own role too, and may remove the
    last GM — the campaign then has no GM until they assign one.
    """
    campaign = await db.get(Campaign, campaign_id)
    try:
        await ownership_service.set_member_role(
            db, campaign, user_id, body.role, actor=current_user
        )
    except ownership_service.OwnershipError as exc:
        raise await _ownership_refusal(db, exc)
    await db.commit()
    for member in await campaign_service.list_members(
        db, campaign_id, viewer_id=current_user.id
    ):
        if member.user_id == user_id:
            return member
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Quest Board can't find that member. Check the link and try again.",
    )


@router.get("/{campaign_id}/members/search", response_model=list[dict])
async def search_non_members(
    campaign_id: uuid.UUID,
    q: str = Query(default="", max_length=200),
    _: Campaign = Depends(require_membership_manager),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    """Search for users not yet in this campaign (GM or owner). Used by both
    the add-member UI and the unlinked-member "Attach to an account" search
    (D56, #729) — both follow the same instance-configured scope, since this
    is the one endpoint each calls.

    *current_user* is the searcher, whose own campaigns decide the
    `played_with` scope and each result's `shared_campaign`.

    Fewer than two characters (after trimming) finds nobody (#702): a letter
    would otherwise list a slice of every account on the instance. It answers
    ``[]`` rather than 422, as the session search does for a blank query, so a
    client that asks early is never shown an error.
    """
    q = q.strip()
    if len(q) < 2:
        return []
    results = await campaign_service.search_non_members(
        db, campaign_id, q, current_user.id
    )
    return [
        {
            "user_id": str(r.user.id),
            "display_name": r.user.effective_display_name,
            "avatar_url": r.user.avatar_url,
            "shared_campaign": (
                {
                    "id": str(r.shared_campaign.id),
                    "name": r.shared_campaign.name,
                    "is_one_shot": r.shared_campaign.is_one_shot,
                    "is_archived": r.shared_campaign.is_archived,
                }
                if r.shared_campaign is not None
                else None
            ),
            "shared_campaigns": [
                {
                    "id": str(c.id),
                    "name": c.name,
                    "is_one_shot": c.is_one_shot,
                    "is_archived": c.is_archived,
                }
                for c in r.shared_campaigns
            ],
        }
        for r in results
    ]


@router.get("/{campaign_id}/search", response_model=list[CampaignSessionSearchResult])
async def search_session_memory(
    campaign_id: uuid.UUID,
    q: str = Query(min_length=2, max_length=200),
    include_transcripts: bool = Query(default=False),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[CampaignSessionSearchResult]:
    """Search session summaries for members, and transcripts for GMs."""
    query_text = q.strip()
    if not query_text:
        return []

    membership = await db.scalar(
        sel(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == current_user.id,
        )
    )
    is_gm = membership is not None and membership.role == MemberRole.gm
    search_transcripts = include_transcripts and is_gm

    ts_query = func.websearch_to_tsquery("english", query_text)
    headline_options = (
        "StartSel=@@QB_HIT_START@@, StopSel=@@QB_HIT_END@@, "
        "MaxWords=32, MinWords=8, ShortWord=3"
    )
    occurred_at = func.coalesce(Session.confirmed_time, Session.created_at)
    results_by_session: dict[uuid.UUID, CampaignSessionSearchResult] = {}

    summary_rows = (
        await db.execute(
            sel(
                Session.id,
                Session.number,
                Session.title,
                occurred_at.label("occurred_at"),
                func.ts_headline(
                    "english",
                    func.coalesce(Session.summary, ""),
                    ts_query,
                    headline_options,
                ).label("snippet"),
            )
            .where(
                Session.campaign_id == campaign_id,
                Session.summary.is_not(None),
                Session.summary_search_vector.op("@@")(ts_query),
            )
            .order_by(occurred_at.desc())
            .limit(20)
        )
    ).all()

    for row in summary_rows:
        results_by_session[row.id] = CampaignSessionSearchResult(
            session_id=row.id,
            session_number=row.number,
            session_title=row.title,
            occurred_at=row.occurred_at,
            snippet=wiki_links.plain_fragment(row.snippet),
        )

    if search_transcripts:
        transcript_rows = (
            await db.execute(
                sel(
                    Session.id,
                    Session.number,
                    Session.title,
                    occurred_at.label("occurred_at"),
                    func.ts_headline(
                        "english",
                        func.coalesce(Session.transcript, ""),
                        ts_query,
                        headline_options,
                    ).label("snippet"),
                )
                .where(
                    Session.campaign_id == campaign_id,
                    Session.transcript.is_not(None),
                    # Not one in the bin (#680): it is still stored, and
                    # still indexed, until the sweep destroys it.
                    Session.transcript_trashed_at.is_(None),
                    Session.transcript_search_vector.op("@@")(ts_query),
                )
                .order_by(occurred_at.desc())
                .limit(20)
            )
        ).all()

        for row in transcript_rows:
            results_by_session.setdefault(
                row.id,
                CampaignSessionSearchResult(
                    session_id=row.id,
                    session_number=row.number,
                    session_title=row.title,
                    occurred_at=row.occurred_at,
                    snippet=row.snippet,
                ),
            )

    return sorted(
        results_by_session.values(),
        key=lambda result: result.occurred_at
        or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )[:20]


@router.post("/{campaign_id}/members", response_model=MemberResponse, status_code=201)
async def add_member(
    campaign_id: uuid.UUID,
    body: AddMemberRequest,
    _: Campaign = Depends(require_membership_manager),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MemberResponse:
    """Add a user directly to this campaign as a player (GM or owner).

    "GM or owner" since #644, like invites and join requests: adding someone by
    name is the same decision as approving their request, and an owner who can
    do one but not the other would only be sent round to the invite link.
    """
    person = await db.get(User, body.user_id)
    if person is None or person.is_system:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that person. Search for them again.",
        )
    try:
        await campaign_service.add_member(
            db, campaign_id, body.user_id, actor_id=current_user.id
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    members = await campaign_service.list_members(
        db, campaign_id, viewer_id=current_user.id
    )
    for m in members:
        if m.user_id == body.user_id:
            return m
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Quest Board added the member but can't load them. Reload the page.",
    )


@router.get("/{campaign_id}/members", response_model=list[MemberResponse])
async def list_members(
    campaign_id: uuid.UUID,
    response: Response,
    page: Pagination = Depends(pagination),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[MemberResponse]:
    """Members of the campaign. Another member's email is the GM's to read (#677)."""
    total = await campaign_service.count_members(db, campaign_id)
    response.headers["X-Total-Count"] = str(total)
    return await campaign_service.list_members(
        db,
        campaign_id,
        viewer_id=current_user.id,
        limit=page.limit,
        offset=page.offset,
    )


@router.get(
    "/{campaign_id}/unlinked-members", response_model=list[UnlinkedMemberResponse]
)
async def list_unlinked_members(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[UnlinkedMemberResponse]:
    """Return imported member stubs for a campaign (GM only)."""
    stubs = await campaign_service.list_unlinked_members(db, campaign_id)
    return [
        UnlinkedMemberResponse(
            id=stub.id,
            display_name=stub.display_name,
            role=stub.role.value if hasattr(stub.role, "value") else str(stub.role),
            character_name=stub.character_name,
            character_pronouns=stub.character_pronouns,
            character_lore_entry_id=stub.character_lore_entry_id,
            owner_assignments=[
                UnlinkedLoreOwnerResponse(
                    lore_entry_id=assignment.lore_entry_id,
                    lore_entry_title=assignment.lore_entry.title
                    if assignment.lore_entry
                    else "Unknown entry",
                    owner_role=assignment.owner_role.value
                    if hasattr(assignment.owner_role, "value")
                    else str(assignment.owner_role),
                )
                for assignment in sorted(
                    stub.lore_entry_owners,
                    key=lambda owner: (
                        owner.lore_entry.title if owner.lore_entry else "",
                        owner.owner_role.value
                        if hasattr(owner.owner_role, "value")
                        else str(owner.owner_role),
                    ),
                )
            ],
        )
        for stub in stubs
    ]


@router.post(
    "/{campaign_id}/unlinked-members/{unlinked_member_id}/assign",
    response_model=MemberResponse,
    status_code=201,
)
async def assign_unlinked_member(
    campaign_id: uuid.UUID,
    unlinked_member_id: uuid.UUID,
    body: AssignUnlinkedMemberRequest,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MemberResponse:
    """Assign an imported member stub to a real user account (GM only).

    An imported GM comes back as a GM only when the owner assigns them; roles
    are the owner's to give (#644)."""
    try:
        member = await campaign_service.assign_unlinked_member(
            db,
            campaign_id=campaign_id,
            unlinked_member_id=unlinked_member_id,
            user_id=body.user_id,
            actor_id=current_user.id,
        )
    except ValueError as exc:
        detail = str(exc)
        status_code = (
            status.HTTP_404_NOT_FOUND
            if "not found" in detail.lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=status_code, detail=detail)
    await audit_service.log_event(
        db,
        event="campaign.member.assigned",
        description=(
            f"Imported member {unlinked_member_id} assigned to {body.user_id} "
            f"in campaign {campaign_id}"
        ),
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="member",
        target_id=str(body.user_id),
        context={
            "unlinked_member_id": str(unlinked_member_id),
            "role": member.role.value,
        },
    )
    await db.commit()
    members = await campaign_service.list_members(
        db, campaign_id, viewer_id=current_user.id
    )
    for item in members:
        if item.user_id == member.user_id:
            return item
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Quest Board assigned the member but can't load them. Reload the page.",
    )


@router.patch("/{campaign_id}/members/{user_id}", response_model=MemberResponse)
async def update_member(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    data: MemberUpdate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MemberResponse:
    """Update a member's character info.

    Members can update their own record. GMs can update character assignment
    fields for any member (sheet URL and notes remain self-service only).
    """
    if current_user.id != user_id:
        # Check if the current user is the GM of this campaign.
        from sqlalchemy import select as _sel
        from app.models.campaign import CampaignMember as _CM, MemberRole as _MR

        gm_check = await db.execute(
            _sel(_CM).where(
                _CM.campaign_id == campaign_id,
                _CM.user_id == current_user.id,
                _CM.role == _MR.gm,
            )
        )
        if gm_check.scalar_one_or_none() is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can change only your own member record.",
            )
        # GMs may only set character assignment fields on behalf of other members.
        incoming = data.model_dump(exclude_unset=True)
        data = MemberUpdate(
            **{
                key: incoming[key]
                for key in (
                    "character_name",
                    "character_pronouns",
                    "character_lore_entry_id",
                )
                if key in incoming
            }
        )
    else:
        # Self-service updates do not allow arbitrary lore linking.
        incoming = data.model_dump(exclude_unset=True)
        data = MemberUpdate(
            **{
                key: incoming[key]
                for key in (
                    "character_name",
                    "character_pronouns",
                    "character_sheet_url",
                    "character_sheet_notes",
                )
                if key in incoming
            }
        )
    try:
        member = await campaign_service.update_member(
            db, campaign_id, user_id, data, actor_id=current_user.id
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that member. Check the link and try again.",
        )
    # Re-fetch with user info to build MemberResponse
    members = await campaign_service.list_members(
        db, campaign_id, viewer_id=current_user.id
    )
    for m in members:
        if m.user_id == user_id:
            return m
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Quest Board can't find that member. Check the link and try again.",
    )


@router.delete(
    "/{campaign_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_member(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Remove a member from a campaign.

    A GM removes players; the owner removes anyone but themselves; nobody
    removes the owner (#644). See `campaign_service.remove_member` for why a GM
    may not remove another GM. Membership is the dependency because the rule
    depends on who the target is, which a dependency cannot see.
    """
    try:
        await campaign_service.remove_member(db, campaign_id, user_id, current_user.id)
    except campaign_service.MemberRemovalForbidden as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    await audit_service.log_event(
        db,
        event="campaign.member.removed",
        description=f"Member {user_id} removed from campaign {campaign_id}",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="member",
        target_id=str(user_id),
        context={"campaign_id": str(campaign_id), "removed_user_id": str(user_id)},
    )
    await db.commit()


# ── Characters (#330) ──────────────────────────────────────────────────────────


async def _authorise_character_action(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: User,
    db: AsyncSession,
) -> bool:
    """Authorise the GM of *campaign_id*, or *user_id* acting for themselves.

    Mirrors the rule the legacy member PATCH endpoint already uses: acting on
    someone else's characters requires the GM role; acting on your own does
    not, even if you happen to be the GM. Returns True in the former case —
    the caller uses that to decide whether GM-only fields (``lore_entry_id``)
    may be set — and raises 403 if neither applies.
    """
    if current_user.id == user_id:
        return False
    gm_check = await db.scalar(
        sel(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == current_user.id,
            CampaignMember.role == MemberRole.gm,
        )
    )
    if gm_check is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can manage only your own characters.",
        )
    return True


def _strip_fields_the_actor_may_not_set(
    fields: dict, acting_as_gm_for_other: bool
) -> dict:
    """Drop character fields this actor is not allowed to write.

    #330 moved characters onto their own endpoints, and the split the legacy
    member PATCH enforced has to survive that move intact — it runs in *both*
    directions and it is easy to carry only half across:

    * **Only a GM may set ``lore_entry_id``.** A player must not be able to
      point their character row at an arbitrary wiki page.
    * **Only the player may set ``sheet_url`` and ``sheet_notes``.** Those are
      the player's own record of their character. A GM assigning who someone
      plays is a table decision; a GM editing their sheet notes is not.
    """
    fields = dict(fields)
    if acting_as_gm_for_other:
        fields.pop("sheet_url", None)
        fields.pop("sheet_notes", None)
    else:
        fields.pop("lore_entry_id", None)
    return fields


async def _get_owned_character(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    character_id: uuid.UUID,
):
    """Fetch a character, 404ing unless it belongs to this campaign + member."""
    character = await campaign_character_service.get_character(db, character_id)
    if (
        character is None
        or character.campaign_id != campaign_id
        or character.user_id != user_id
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that character. Check the link and try again.",
        )
    return character


@router.get(
    "/{campaign_id}/members/{user_id}/characters",
    response_model=list[CharacterResponse],
)
async def list_member_characters(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[CharacterResponse]:
    """List every character a member runs (any campaign member may read)."""
    return await campaign_character_service.list_characters(db, campaign_id, user_id)


@router.post(
    "/{campaign_id}/members/{user_id}/characters",
    response_model=CharacterResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_member_character(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    data: CharacterCreate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CharacterResponse:
    """Add a character to a membership (GM, or the member themselves).

    A GM adding a character for someone else sets who they play, not their
    sheet — see ``_strip_fields_the_actor_may_not_set``.
    """
    acting_as_gm_for_other = await _authorise_character_action(
        campaign_id, user_id, current_user, db
    )
    fields = _strip_fields_the_actor_may_not_set(
        {"sheet_url": data.sheet_url, "sheet_notes": data.sheet_notes},
        acting_as_gm_for_other,
    )
    try:
        character = await campaign_character_service.create_character(
            db,
            campaign_id,
            user_id,
            name=data.name,
            pronouns=data.pronouns,
            sheet_url=fields.get("sheet_url"),
            sheet_notes=fields.get("sheet_notes"),
            # Not stripped from a GM acting on someone else, unlike the sheet
            # fields: what the transcriber mishears a character's name as is a
            # property of the recording, and the GM is who reads the transcript
            # and notices (#579).
            heard_as=data.heard_as,
            make_active=data.make_active,
            actor_id=current_user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    await db.commit()
    await db.refresh(character)
    return character


@router.patch(
    "/{campaign_id}/members/{user_id}/characters/{character_id}",
    response_model=CharacterResponse,
)
async def update_member_character(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    character_id: uuid.UUID,
    data: CharacterUpdate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CharacterResponse:
    """Update a character (GM, or the member themselves).

    Both directions of the pre-#330 boundary are preserved (see
    ``_strip_fields_the_actor_may_not_set``): only a GM may set
    ``lore_entry_id``, and only the player themselves may set their sheet URL
    and sheet notes.
    """
    acting_as_gm_for_other = await _authorise_character_action(
        campaign_id, user_id, current_user, db
    )
    character = await _get_owned_character(db, campaign_id, user_id, character_id)

    fields = _strip_fields_the_actor_may_not_set(
        data.model_dump(exclude_unset=True), acting_as_gm_for_other
    )

    try:
        character = await campaign_character_service.update_character(
            db, character, fields=fields, actor_id=current_user.id
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    await db.commit()
    await db.refresh(character)
    return character


@router.delete(
    "/{campaign_id}/members/{user_id}/characters/{character_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_member_character(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    character_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Delete a character, promoting another to active if needed (GM, or the member themselves)."""
    await _authorise_character_action(campaign_id, user_id, current_user, db)
    character = await _get_owned_character(db, campaign_id, user_id, character_id)
    await campaign_character_service.delete_character(db, character)
    await db.commit()


@router.post(
    "/{campaign_id}/members/{user_id}/characters/{character_id}/activate",
    response_model=CharacterResponse,
)
async def activate_member_character(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    character_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CharacterResponse:
    """Make one character the active one (GM, or the member themselves)."""
    await _authorise_character_action(campaign_id, user_id, current_user, db)
    await _get_owned_character(db, campaign_id, user_id, character_id)
    try:
        character = await campaign_character_service.set_active(
            db, campaign_id, user_id, character_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    await db.commit()
    await db.refresh(character)
    return character


async def _authorise_member_erasure(
    db: AsyncSession, campaign_id: uuid.UUID, member_id: uuid.UUID, user: User
) -> None:
    """The erase's gate, and its count's: this campaign's GM or an admin (#118).

    One check for both, so whoever may see what an erase would take is exactly
    whoever may run it.
    """
    is_gm = await db.scalar(
        sel(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user.id,
            CampaignMember.role == MemberRole.gm,
        )
    )
    if not user.is_admin and is_gm is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a GM of this campaign or an admin can do this.",
        )

    target = await db.scalar(
        sel(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == member_id,
        )
    )
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That person isn't a member of this campaign.",
        )


@router.get(
    "/{campaign_id}/members/{member_id}/recordings",
    response_model=MemberRecordingsCount,
)
async def member_recordings_count(
    campaign_id: uuid.UUID,
    member_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MemberRecordingsCount:
    """What erasing this member's recordings would remove, counted (#778).

    For the erase confirmation (CA-203): "Ade's audio from 11 sessions". The
    count is the erase's own plan (``reminder_tasks.plan_member_erasure``), not
    a second reading of the data, so it is what the erase will do if it runs
    now. Counts only — no names, no text.
    """
    await _authorise_member_erasure(db, campaign_id, member_id, current_user)

    from app.tasks.reminder_tasks import count_member_erasure

    return MemberRecordingsCount(
        **await count_member_erasure(db, campaign_id, member_id)
    )


@router.post(
    "/{campaign_id}/members/{member_id}/erase-recordings",
    status_code=status.HTTP_202_ACCEPTED,
)
async def erase_member_recordings_endpoint(
    campaign_id: uuid.UUID,
    member_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Scrub a member's contributions from the campaign's recorded material.

    Authorised for the GM of *this* campaign or an instance admin. Validates the
    target member exists in the campaign, then enqueues the erasure task and
    returns 202. ``member_id`` is the member's ``user_id`` (CampaignMember PK).

    Takes no body: erasure never regenerates summaries (D94, #797), so there is
    nothing left to configure. Undeclared here, FastAPI never parses the
    request body, so an older client still sending
    ``{"regenerate_summaries": false}`` is simply ignored rather than
    rejected.
    """
    await _authorise_member_erasure(db, campaign_id, member_id, current_user)

    from app.tasks.reminder_tasks import (
        erase_member_recordings,
        member_foundry_actor_ids,
        member_speaker_identity,
    )
    from app.services.foundry_members import member_foundry_user_ids

    # Read now: a member removed before the task runs takes their characters,
    # and so the link to what they typed in Foundry, with them (#1382).
    actor_ids = await member_foundry_actor_ids(db, campaign_id, member_id)
    user_ids = await member_foundry_user_ids(db, campaign_id, member_id)
    # The names they spoke under go the same way (#1582).
    names, discord_user_id = await member_speaker_identity(db, campaign_id, member_id)
    await enqueue(
        erase_member_recordings,
        str(campaign_id),
        str(member_id),
        actor_id=str(current_user.id),
        foundry_actor_ids=actor_ids or None,
        foundry_user_ids=user_ids or None,
        speaker_names=sorted(names) or None,
        discord_user_id=discord_user_id,
    )
    return {"detail": "Recording erasure has been queued."}


@router.get("/{campaign_id}/next-session", response_model=SessionListItem | None)
async def get_next_session(
    campaign_id: uuid.UUID,
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionListItem | None:
    """Return the next upcoming confirmed session for this campaign, or null."""
    return await session_service.get_next_confirmed_session(db, campaign_id)


#: How old the bot's last word may be before the live bar stops believing it
#: (SH-6). Generous next to the bot's two-second publish interval on purpose:
#: the bar should not flicker because one tick was late.
LIVE_STALE_AFTER_SECONDS = 90


def _since(last_heard: datetime, payload: dict) -> datetime | None:
    """When the recording started, from how long it had been running."""
    elapsed = payload.get("elapsed_seconds")
    if not isinstance(elapsed, (int, float)):
        return None
    return last_heard - timedelta(seconds=int(elapsed))


async def _live_recording(
    guild_id: str, session_id: uuid.UUID
) -> CampaignLiveRecording:
    """Whether the bot is recording *session_id*, as far as the backend has heard
    (SH-6).

    The bot's status belongs to its Discord server, and two campaigns can share
    one. A recording of another campaign's session is not this one's, so it reads
    as ``none`` here (#1661).

    Two sources, in this order:

    1. **The bot's own status key**, which lives 15 seconds and is republished
       every two. Present and active means it is recording — or, if the payload
       is somehow older than 90 seconds, that it has gone quiet with the key
       still alive. Present and *inactive* means it said it had stopped, which
       is the end of the question.
    2. **The backend's memo** (``bot:recording:last_active``), when the key is
       gone entirely. A bot that dies mid-recording stops republishing, its key
       expires fifteen seconds later, and without the memo the live bar would
       say "not being recorded" — the one answer IS-001 forbids when we do not
       know. The memo says we saw a recording within the last ten minutes and
       never saw it end, which is exactly ``stale``.

    The memo is deleted the moment an inactive payload is seen, so a clean stop
    does not read as a crash. See ``bot_pubsub.remember_recording_status`` for
    the residual gap and why it errs the way it does.
    """
    from app.services.bot_pubsub import (
        RECORDING_LAST_ACTIVE_TTL_SECONDS,
        get_cached_recording_status_with_age,
        get_last_active_recording,
    )

    now = datetime.now(timezone.utc)
    try:
        cached, age = await get_cached_recording_status_with_age(guild_id)
    except Exception:
        # Redis being unreachable is not a reason to fail the page; "we do not
        # know" and "it is not recording" look the same to a reader.
        return CampaignLiveRecording(state="none")

    if cached is not None:
        # A test of the bot (D124) is not the table being recorded for play:
        # it never reads as live, and a crashed one never reads as stale.
        if not cached.get("active") or cached.get("test_id"):
            return CampaignLiveRecording(state="none")
        if recording_presence.is_other_session(cached, session_id):
            return CampaignLiveRecording(state="none")
        last_heard = now - timedelta(seconds=age or 0.0)
        return CampaignLiveRecording(
            state="recording" if (age or 0.0) <= LIVE_STALE_AFTER_SECONDS else "stale",
            since=_since(last_heard, cached),
            last_heard_at=last_heard,
        )

    try:
        payload, seen_at = await get_last_active_recording(guild_id)
    except Exception:
        return CampaignLiveRecording(state="none")
    if payload is None or seen_at is None:
        return CampaignLiveRecording(state="none")
    if payload.get("test_id") or recording_presence.is_other_session(
        payload, session_id
    ):
        return CampaignLiveRecording(state="none")
    if (now - seen_at).total_seconds() > RECORDING_LAST_ACTIVE_TTL_SECONDS:
        # Belt and braces: the key expires on its own, so this only catches a
        # memo whose TTL was raised under a running process.
        return CampaignLiveRecording(state="none")
    return CampaignLiveRecording(
        state="stale",
        since=_since(seen_at, payload),
        last_heard_at=seen_at,
    )


@router.get("/{campaign_id}/live", response_model=CampaignLiveResponse)
async def get_campaign_live(
    campaign_id: uuid.UUID,
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CampaignLiveResponse:
    """What is happening in this campaign right now (SH-6).

    Two facts the live bar needs and nothing else: the session being played, if
    one is, and whether the bot is recording.

    **Cache only.** The recording state comes from the status the bot publishes
    into Redis, never from a call to the bot — this endpoint is polled by every
    member's browser, and a proxied HTTP request per poll would turn the live
    bar into a load test. The GM-only
    ``GET /api/sessions/{id}/record/live`` is the one that may fall back to the
    bot itself.

    The states:

    * ``recording`` — the bot said it was recording, within the last 90
      seconds.
    * ``stale`` — it said so, but not recently enough to believe, or it stopped
      saying anything at all while a recording was running.
    * ``mic`` — the bot is not recording the session, and a microphone in the
      room is (#1757). Every member is told, not only the GM.
    * ``none`` — nothing is being recorded, or nothing is known.

    ``stale`` is the state that matters, and it is the reason for the memo in
    ``bot_pubsub``: the bot's own status key lives 15 seconds, so a bot that
    dies mid-recording would otherwise be indistinguishable from one that
    stopped cleanly, and the bar would say "not being recorded" over a session
    nobody is capturing. See ``_live_recording``.
    """
    session = await db.scalar(
        sel(Session)
        .where(
            Session.campaign_id == campaign_id,
            Session.status == SessionStatus.in_progress,
        )
        .order_by(Session.confirmed_time.desc())
        .limit(1)
    )
    live_session = (
        CampaignLiveSession(
            id=session.id,
            number=session.number,
            title=session.title,
            status=session.status.value,
            # When it began (D116): stamped by the recording's start or by the
            # poller at the confirmed time. The confirmed time is the fallback
            # for a row the stamp never reached, which is what it was before.
            started_at=session.started_at or session.confirmed_time,
        )
        if session is not None
        else None
    )

    recording = CampaignLiveRecording(state="none")
    if session is not None:
        campaign = await db.get(Campaign, campaign_id)
        if campaign is not None and campaign.guild_id:
            recording = await _live_recording(campaign.guild_id, session.id)
        if recording.state == "none":
            part = await room_recording.live_part(db, session.id)
            if part is not None:
                recording = CampaignLiveRecording(
                    state="mic",
                    since=part.created_at,
                    last_heard_at=room_recording.fed_to(part),
                )
    return CampaignLiveResponse(session=live_session, recording=recording)


@router.get(
    "/{campaign_id}/availability",
    response_model=AvailabilityGridResponse,
)
async def get_campaign_availability(
    campaign_id: uuid.UUID,
    times: list[datetime] = Query(default_factory=list),
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AvailabilityGridResponse:
    """Per-member availability verdicts for candidate session times (any member).

    Each ``times`` value is an absolute instant (ISO-8601); verdicts are computed
    in each member's own timezone. Used by the session-create form and the
    voting grid. Verdict per member/time is one of: available, absent,
    unavailable, unknown.
    """
    if not times:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Send at least 1 time.",
        )
    if len(times) > 50:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Quest Board checks at most 50 times at once.",
        )
    verdicts = await availability_service.availability_for_times(db, campaign_id, times)
    return AvailabilityGridResponse(
        times=times,
        members=[
            MemberAvailability(
                user_id=v.user_id,
                display_name=v.display_name,
                verdicts=v.verdicts,
            )
            for v in verdicts
        ],
    )


@router.get(
    "/{campaign_id}/my-notes",
    response_model=list[CampaignNoteEntry],
)
async def get_campaign_notes(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[CampaignNoteEntry]:
    """The old campaign journal, which D47 retired, answered from D97's notes.

    Per session, the reader's own "just me and the GM" note and the table
    note, in date order. Kept until the old campaign page stops asking.
    """
    return await session_note_service.get_campaign_notes(
        db, current_user.id, campaign_id
    )


# ── Analytics ──────────────────────────────────────────────────────────────────


@router.get("/{campaign_id}/analytics", response_model=CampaignAnalyticsResponse)
async def get_analytics(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CampaignAnalyticsResponse:
    """Return aggregated analytics for a campaign.

    The campaign-wide figures are every member's; **the table of who turns up
    is the GM's** (D14). A player gets their own row and nobody else's.

    That filtering is here rather than in the page. CAMP-7 draws a player only
    their own row, and lane 3 built it that way — but a page that hides a row
    the server sent is not a rule, it is a decoration, and the whole league
    table would have been one look at the network tab away. D14's words are
    that a league table of who turns up is not a player's business; the
    endpoint has to be what makes that true.
    """
    data = await analytics_service.get_campaign_analytics(db, campaign_id)
    if not await campaign_service.viewer_holds_gm_role(db, campaign_id, current_user):
        data.members = [m for m in data.members if m.user_id == current_user.id]
    return CampaignAnalyticsResponse(
        total_sessions=data.total_sessions,
        proposed_sessions=data.proposed_sessions,
        confirmed_sessions=data.confirmed_sessions,
        completed_sessions=data.completed_sessions,
        cancelled_sessions=data.cancelled_sessions,
        average_gap_days=data.average_gap_days,
        sessions_last_30_days=data.sessions_last_30_days,
        sessions_last_12_months=data.sessions_last_12_months,
        members=[
            MemberAnalyticsResponse(
                user_id=m.user_id,
                display_name=m.display_name,
                role=m.role,
                sessions_eligible=m.sessions_eligible,
                sessions_attended=m.sessions_attended,
                attendance_rate=m.attendance_rate,
                vote_sessions_eligible=m.vote_sessions_eligible,
                vote_sessions_participated=m.vote_sessions_participated,
                vote_participation_rate=m.vote_participation_rate,
            )
            for m in data.members
        ],
    )


# ── Analytics share token ──────────────────────────────────────────────────────


@router.post("/{campaign_id}/analytics/share-token", status_code=status.HTTP_200_OK)
async def generate_share_token(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Generate (or regenerate) a public analytics share token for this campaign.

    Only the GM can create or rotate the token.  Returns the token and the
    full public share URL so the frontend can display it immediately.
    """
    import secrets
    from app.config import settings

    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that campaign. Check the link and try again.",
        )

    campaign.analytics_share_token = secrets.token_urlsafe(24)
    await db.commit()
    share_url = f"{settings.app_url}/analytics/share/{campaign.analytics_share_token}"
    return {"share_token": campaign.analytics_share_token, "share_url": share_url}


@router.delete(
    "/{campaign_id}/analytics/share-token", status_code=status.HTTP_204_NO_CONTENT
)
async def revoke_share_token(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Revoke the public analytics share token — the link immediately stops working."""
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that campaign. Check the link and try again.",
        )

    campaign.analytics_share_token = None
    await db.commit()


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
            detail="Quest Board can't find that milestone. Check the link and try again.",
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
            detail="Quest Board can't find that milestone. Check the link and try again.",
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


# ── This week (#729, CAMP-1) ───────────────────────────────────────────────────


@router.get("/{campaign_id}/this-week", response_model=ThisWeekResponse)
async def get_this_week(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ThisWeekResponse:
    """Everything the campaign's front page draws, in one read (CAMP-1).

    When, who is coming, and what still needs doing — the three questions the
    page answers, in that order. It had no endpoint of its own and would
    otherwise be five or six requests; Home was given the same treatment in
    lane 1, so this is the house pattern.

    Composed entirely out of what a member of this campaign can already read.
    The GM's parts — the prep sheet, the ideas waiting behind Name it — are in
    ``gm``, which is null for everybody else.
    """
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that campaign. Check the link and try again.",
        )
    role = await _member_role(db, campaign_id, current_user.id)
    return await this_week_service.get_this_week(
        db, campaign, is_gm=role == MemberRole.gm
    )


# ── NPC tracker ───────────────────────────────────────────────────────────────


def _npc_response(npc) -> NPCResponse:
    return NPCResponse(
        id=npc.id,
        campaign_id=npc.campaign_id,
        name=npc.name,
        pronouns=npc.pronouns,
        description=npc.description,
        tags=npc.tags or [],
        created_by=npc.created_by,
        created_at=npc.created_at,
        updated_at=npc.updated_at,
        appearance_count=len(npc.appearances),
        session_ids=[a.session_id for a in npc.appearances],
    )


@router.get("/{campaign_id}/npcs", response_model=list[NPCResponse])
async def list_npcs(
    campaign_id: uuid.UUID,
    response: Response,
    page: Pagination = Depends(pagination),
    _: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[NPCResponse]:
    """Return NPCs for a campaign, ordered by name (any member, paginated)."""
    total = await npc_service.count_npcs(db, campaign_id)
    response.headers["X-Total-Count"] = str(total)
    npcs = await npc_service.list_npcs(
        db, campaign_id, limit=page.limit, offset=page.offset
    )
    return [_npc_response(n) for n in npcs]


@router.post(
    "/{campaign_id}/npcs",
    response_model=NPCResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_npc(
    campaign_id: uuid.UUID,
    data: NPCCreate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> NPCResponse:
    """Create a new NPC (GM only)."""
    name = data.name.strip()
    if not name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Enter a name.",
        )
    npc = await npc_service.create_npc(
        db,
        campaign_id=campaign_id,
        creator_id=current_user.id,
        name=name,
        description=data.description,
        tags=data.tags,
        session_ids=data.session_ids or [],
    )
    return _npc_response(npc)


@router.patch("/{campaign_id}/npcs/{npc_id}", response_model=NPCResponse)
async def update_npc(
    campaign_id: uuid.UUID,
    npc_id: uuid.UUID,
    data: NPCUpdate,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> NPCResponse:
    """Update an NPC (GM only)."""
    from app.models.npc import NPC
    from sqlalchemy import select as sel

    npc = await db.scalar(
        sel(NPC).where(NPC.id == npc_id, NPC.campaign_id == campaign_id)
    )
    if npc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that NPC. Check the link and try again.",
        )
    updates = data.model_dump(exclude_unset=True)
    npc = await npc_service.update_npc(db, npc, campaign_id, updates)
    return _npc_response(npc)


@router.delete("/{campaign_id}/npcs/{npc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_npc(
    campaign_id: uuid.UUID,
    npc_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Delete an NPC (GM only)."""
    from app.models.npc import NPC
    from sqlalchemy import select as sel

    npc = await db.scalar(
        sel(NPC).where(NPC.id == npc_id, NPC.campaign_id == campaign_id)
    )
    if npc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that NPC. Check the link and try again.",
        )
    await npc_service.delete_npc(db, npc)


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
            detail="Quest Board can't find one or both pages in this campaign.",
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
            detail="Quest Board can't find that relationship. Check the link and try again.",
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
                detail="Quest Board can't find the other page in this campaign.",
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
                detail="Quest Board can't find that relationship. Check the link and try again.",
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
            detail="Quest Board can't find that relationship. Check the link and try again.",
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
            detail="Quest Board doesn't recognize that filter.",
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
    value Quest Board already knows for that page, for this reader; the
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


@router.post("/{campaign_id}/lore/{entry_id}/bring-pictures-in")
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
            detail="That isn't a kind of page Quest Board has.",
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
    blocks. ``is_default`` is Quest Board's own."""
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
    """ "Back to Quest Board's" (GM only)."""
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
            detail="Quest Board can't find that page. Check the link and try again.",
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
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list:
    """Return edit history for a lore entry, newest first.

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
            detail="Quest Board can't find that page. Check the link and try again.",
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
            detail="Quest Board can't find that page. Check the link and try again.",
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
                detail="Quest Board doesn't recognize that owner role.",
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
            "Nothing was saved over it."
        )
    elif name:
        detail = (
            f"{name} saved this page while you were editing. Nothing was saved over it."
        )
    else:
        detail = "This page changed while you were editing. Nothing was saved over it."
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
        await wiki_audience.set_page_audience(db, entry, audience)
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
            detail="Quest Board can't find that page. Check the link and try again.",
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
            detail="Quest Board can't find that page. Check the link and try again.",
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
            detail="Quest Board can't find that version. Check the link and try again.",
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
        description=f"Lore entry '{entry.title}' restored to an earlier version",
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
            detail="Quest Board can't find that page. Check the link and try again.",
        )
    await lore_service.delete_lore_entry(db, entry, deleted_by=current_user.id)

    from app.services import audit_service

    await audit_service.log_event(
        db,
        event="lore.entry_trashed",
        description=f"Lore entry '{entry.title}' moved to the trash",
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
            detail="Quest Board can't find that page. Check the link and try again.",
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
        description=f"Lore entry '{entry.title}' restored from the trash",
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


async def _picture_page(
    db: AsyncSession, campaign_id: uuid.UUID, entry_id: uuid.UUID, user: User
):
    """The page whose picture *user* may upload or remove (D234, W16):
    anyone who may edit it directly under the campaign's Who may edit
    (``wiki_edit``). A save that would only be a suggestion can't carry a
    picture, so under "suggest" a player gets none — D233's rule."""
    reader = await _page_reader(db, campaign_id, user.id)
    entry = await _readable_entry(db, campaign_id, entry_id, reader)
    right = None if entry.proposed_by_bot and not reader.is_gm else reader.right(entry)
    if right != wiki_edit.EDIT:
        raise _refuse_edit(reader)
    return entry


@router.post(
    "/{campaign_id}/lore/{entry_id}/image",
    status_code=status.HTTP_200_OK,
)
async def upload_lore_image(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    file: UploadFile = File(...),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Upload an image file for a lore entry: anyone who may edit the page
    directly (D234).

    Validates MIME type via file header, re-encodes through Pillow to strip
    EXIF and neutralise polyglot files, then saves to the media volume.
    Returns the public URL stored on the entry.
    """
    from app.services import image_service
    from app.services.image_service import ImageError, save_uploaded_image

    entry = await _picture_page(db, campaign_id, entry_id, current_user)
    await media_limits.require_may_add(db, campaign_id, current_user.id)

    from app.config import settings

    try:
        data = await files_service.read_upload(
            file, settings.media_max_upload_bytes, "Image"
        )
        # Off the event loop: the decode blocks and waits on a lock (#1078).
        image_url = await image_service.run_off_loop(
            save_uploaded_image, data, campaign_id, entry_id
        )
    except (ImageError, files_service.AttachmentError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )

    entry.image_url = image_url
    _note_page_picture(entry, current_user.id)
    await db.commit()
    return {"image_url": image_url}


@router.get("/{campaign_id}/lore/{entry_id}/image", response_model=None)
async def download_lore_image(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """A page's picture (#894), for a reader who may read the page, the way
    its attachments are served (W7): ``X-Accel-Redirect`` to nginx's
    ``internal`` location, decided on every request. A page the reader
    can't see is the same 404 as one with no picture. A picture stored
    publicly before #894 is served from where it is until the daily sweep
    moves it (a GET never writes)."""
    reader = await _page_reader(db, campaign_id, current_user.id)
    try:
        entry = await _readable_entry(
            db, campaign_id, entry_id, reader, via_reveal=True
        )
    except HTTPException:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that. Check the link and try again.",
        )
    relative = image_service.private_image_relative(campaign_id, entry_id)
    if relative is not None:
        resp: Response = Response(status_code=status.HTTP_200_OK)
        resp.headers["X-Accel-Redirect"] = files_service.internal_redirect_path(
            relative
        )
    else:
        # Not swept into the private store yet: serve it where it is. This is
        # a read; the daily sweep does the move (#1206).
        legacy = image_service.legacy_image_path(campaign_id, entry_id)
        if legacy is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Quest Board can't find that. Check the link and try again.",
            )
        resp = FileResponse(legacy)
    narrower_than_table = entry.audience_kind != "table"
    resp.headers["Cache-Control"] = (
        "private, no-store" if narrower_than_table else "private, max-age=3600"
    )
    return resp


def _note_page_picture(
    entry: LoreEntry, user_id: uuid.UUID, source_url: str | None = None
) -> None:
    """Record who set a page's picture and when, and (for one brought in from
    a web address) where from and when it was fetched (#1181)."""
    now = datetime.now(timezone.utc)
    entry.image_added_by_id = user_id
    entry.image_added_at = now
    entry.image_source_url = source_url
    entry.image_fetched_at = now if source_url else None


class _ImageFromUrlRequest(BaseModel):
    url: str


@router.post(
    "/{campaign_id}/lore/{entry_id}/image/from-url",
    status_code=status.HTTP_200_OK,
)
async def import_lore_image_from_url(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    body: _ImageFromUrlRequest,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Fetch a remote image by URL and store it for a lore entry (GM only,
    in every edit mode: it makes the server fetch something — D234).

    Only https:// URLs are accepted. The resolved IP is checked against an
    SSRF blocklist (RFC 1918, loopback, link-local) both before and after
    the request to guard against DNS rebinding. The downloaded bytes go
    through the same Pillow re-encode pipeline as file uploads.
    Returns the public URL stored on the entry.
    """
    from app.services.image_service import ImageError, import_image_from_url

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that page. Check the link and try again.",
        )

    await media_limits.charge_fetch(campaign_id, current_user.id)
    try:
        image_url = await import_image_from_url(body.url, campaign_id, entry_id)
    except ImageError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )

    entry.image_url = image_url
    _note_page_picture(entry, current_user.id, body.url.strip())
    await db.commit()
    return {"image_url": image_url}


@router.delete(
    "/{campaign_id}/lore/{entry_id}/image",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_lore_image(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Remove the stored image for a lore entry: anyone who may edit the page
    directly (D234)."""
    from app.services.image_service import delete_image

    entry = await _picture_page(db, campaign_id, entry_id, current_user)

    entry.image_url = None
    entry.image_source_url = None
    entry.image_fetched_at = None
    entry.image_added_by_id = None
    entry.image_added_at = None
    await db.commit()
    # Only now: a commit that fails must not have cost the page its picture.
    delete_image(campaign_id, entry_id)
    files_service.drop_small_copies(campaign_id, f"p-{entry_id}")


# ── Attachments and private files (lane 8 PR 5, #734, §3.8, W7) ────────────
#
# An attachment is a file on a page — a handout's PDF, or any other document.
# It is never served at a public URL: GET .../files/{attachment_id} answers
# with X-Accel-Redirect to nginx's `internal` location (nginx.conf), and only
# after this route has decided, on this request, that this caller may have
# it. See app.services.files_service and app.services.handout_service.


class AttachmentResponse(BaseModel):
    id: uuid.UUID
    lore_entry_id: uuid.UUID
    kind: str
    bytes: int
    pages: int | None
    created_at: datetime


def _attachment_response(a: LoreAttachment) -> AttachmentResponse:
    return AttachmentResponse(
        id=a.id,
        lore_entry_id=a.lore_entry_id,
        kind=a.kind,
        bytes=a.bytes,
        pages=a.pages,
        created_at=a.created_at,
    )


@router.post(
    "/{campaign_id}/lore/{entry_id}/attachments",
    response_model=AttachmentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_lore_attachment(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    file: UploadFile = File(...),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AttachmentResponse:
    """Attach a file (an image, a PDF or plain text) to a page: anyone who
    may edit it directly (the same rule as a page's picture, D234).

    A handout is a ``document`` page with an attachment — no new kind. PDFs
    are validated by magic bytes and their page count is read; nothing here
    executes anything inside the file.
    """
    from app.config import settings

    entry = await _picture_page(db, campaign_id, entry_id, current_user)
    await media_limits.require_may_add(db, campaign_id, current_user.id)
    try:
        data = await files_service.read_upload(file, settings.media_max_upload_bytes)
        attachment = await handout_service.add_attachment(
            db, entry, data, created_by=current_user.id
        )
    except files_service.AttachmentError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    await db.commit()
    return _attachment_response(attachment)


class PictureFromUrlRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2000)


class BroughtInPicture(AttachmentResponse):
    #: The stored address to write into the page's text instead of the outside
    #: one: ``/api/campaigns/{cid}/files/{id}``.
    url: str


@router.post(
    "/{campaign_id}/lore/{entry_id}/attachments/from-url",
    response_model=BroughtInPicture,
    status_code=status.HTTP_201_CREATED,
)
async def bring_picture_in_from_url(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    body: PictureFromUrlRequest,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> BroughtInPicture:
    """Bring a picture in from a web address (#1181): the server downloads it
    once and stores it as a picture attached to this page; the editor then
    writes ``url`` into the text in place of the outside address.

    Anyone who may edit the page directly may (the same rule as uploading a
    picture to it), and the campaign's "Who can add pictures and files" is
    asked as for any upload. A suggestion fetches nothing: this runs only when
    someone who may edit asks, so accepting a suggestion is where its outside
    pictures can be brought in (Wiki health lists them).

    The fetch is the page-picture fetcher: https, public addresses only, every
    redirect checked, size-capped, sniffed as JPEG, PNG, WebP or GIF (never
    SVG or HTML), re-encoded with metadata stripped. At most 30 a person and
    60 a campaign in ten minutes (429). The address and the time are kept on
    the file, for GMs and admins."""
    entry = await _picture_page(db, campaign_id, entry_id, current_user)
    await media_limits.require_may_add(db, campaign_id, current_user.id)
    try:
        attachment = await picture_import.fetch_and_attach(
            db, entry, body.url, current_user.id
        )
    except picture_import.BringInError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from None
    await db.commit()
    out = _attachment_response(attachment)
    return BroughtInPicture(
        **out.model_dump(), url=f"/api/campaigns/{campaign_id}/files/{attachment.id}"
    )


@router.get(
    "/{campaign_id}/lore/{entry_id}/attachments",
    response_model=list[AttachmentResponse],
)
async def list_lore_attachments(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[AttachmentResponse]:
    """A page's attachments — metadata only, never a download address: a
    file is fetched one at a time through ``GET .../files/{attachment_id}``,
    which checks the caller against the page's audience and any reveal."""
    reader = await _page_reader(db, campaign_id, current_user.id)
    await _readable_entry(db, campaign_id, entry_id, reader, via_reveal=True)
    attachments = await handout_service.list_attachments(db, entry_id)
    return [_attachment_response(a) for a in attachments]


@router.get("/{campaign_id}/files/{attachment_id}")
async def download_lore_attachment(
    campaign_id: uuid.UUID,
    attachment_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """The private files route (W7).

    Authorisation is decided here, on every request: the page's own audience,
    or — for a handout narrower than that — any of its **live** reveals. A
    revoked reveal stops granting access on the very next request. Answers
    with ``X-Accel-Redirect`` so nginx serves the bytes from its `internal`
    location (unreachable directly — see the nginx proof in this PR's
    description); the backend process itself never streams the file.
    """
    attachment = await db.get(LoreAttachment, attachment_id)
    if attachment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that. Check the link and try again.",
        )
    entry = await lore_service.get_lore_entry(db, attachment.lore_entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that. Check the link and try again.",
        )

    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    if not await handout_service.may_download(db, entry, viewer):
        # 404, not 403 — the same reasoning as a reference entry (D167):
        # confirming a file exists to someone outside its audience is itself
        # a leak.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that. Check the link and try again.",
        )

    resp = Response(status_code=status.HTTP_200_OK)
    resp.headers["X-Accel-Redirect"] = files_service.internal_redirect_path(
        attachment.path
    )
    # nginx fills in Content-Type from the file's extension; this only says
    # how a client may cache what it gets.
    narrower_than_table = entry.audience_kind != "table"
    resp.headers["Cache-Control"] = (
        "private, no-store" if narrower_than_table else "private, max-age=3600"
    )
    return resp


# ── Reveals (lane 8 PR 5, #734, §3.8, W8) ───────────────────────────────────


class HandoutRevealCreate(BaseModel):
    audience: AudienceIn
    discord: bool = False
    piece_label: str | None = Field(default=None, max_length=200)
    session_id: uuid.UUID | None = None
    attachment_id: uuid.UUID | None = None


class HandoutRevealResponse(BaseModel):
    id: uuid.UUID
    lore_entry_id: uuid.UUID
    piece_label: str | None
    audience: dict
    session_id: uuid.UUID | None
    revealed_at: datetime


def _reveal_response(reveal: ShelfReveal, roster: Roster) -> HandoutRevealResponse:
    from app.services.audience_service import audience_of

    audience = audience_of(
        reveal.audience_kind,
        reveal.audience_user_id,
        reveal.audience_people,
        party_id=reveal.audience_party_id,
    )
    return HandoutRevealResponse(
        id=reveal.id,
        lore_entry_id=reveal.lore_entry_id,
        piece_label=reveal.piece_label,
        audience=to_wire(audience, roster),
        session_id=reveal.session_id,
        revealed_at=reveal.revealed_at,
    )


@router.post(
    "/{campaign_id}/lore/{entry_id}/reveals",
    response_model=HandoutRevealResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_handout_reveal(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    body: HandoutRevealCreate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> HandoutRevealResponse:
    """Show a handout to *audience* (GM only). "Post it in the campaign's
    Discord channel" is checked by default in the drawing; here it is
    ``discord``, and a chosen audience is DMed instead of posted (6d:644)."""
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that. Check the link and try again.",
        )
    if body.session_id is not None:
        # The reveal is listed on that session's page for its audience, so it
        # has to be one of this campaign's sessions — never another's.
        shown_in = await db.get(Session, body.session_id)
        if shown_in is None or shown_in.campaign_id != campaign_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="That session isn't one of this campaign's.",
            )

    roster = await load_roster(db, campaign_id)
    try:
        audience = from_wire(body.audience, roster, writer_id=current_user.id)
    except AudienceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)

    campaign = await db.get(Campaign, campaign_id)
    try:
        await handout_service.check_can_show(
            db,
            campaign,
            entry,
            audience,
            discord=body.discord,
            attachment_id=body.attachment_id,
        )
    except handout_service.HandoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )

    reveal = await handout_service.create_reveal(
        db,
        entry,
        audience,
        revealed_by=current_user.id,
        session_id=body.session_id,
        piece_label=body.piece_label,
    )

    # Committed before the bot hears of it: the bot reports the message id it
    # posted as back against this reveal (``POST /api/bot/reveals/{id}/message``
    # or ``.../dm-message``), which is how taking it back later knows what to
    # delete (D157, #896) — a report that beat the commit would 404 and be lost.
    await db.commit()

    if body.discord:
        try:
            await handout_service.dispatch_discord(
                db,
                campaign,
                entry,
                reveal,
                roster,
                attachment_id=body.attachment_id,
            )
        except handout_service.NotSent as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
            )

    # Last, so nobody is told of a handout that was taken back again.
    await notification_service.notify_campaign(
        db,
        kind=NotificationKind.handout_shown,
        campaign_id=campaign_id,
        subject_type="lore_entry",
        subject_id=entry.id,
        actor_id=current_user.id,
        recipients=roster.members_of(audience) - roster.gm_ids,
    )
    await db.commit()

    return _reveal_response(reveal, roster)


@router.get(
    "/{campaign_id}/lore/{entry_id}/reveals",
    response_model=list[HandoutRevealResponse],
)
async def list_handout_reveals(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[HandoutRevealResponse]:
    """Who this handout has been shown to (GM only): the GM's own "who has
    this" list, per session and between."""
    if await lore_service.get_lore_entry(db, entry_id, campaign_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that. Check the link and try again.",
        )
    roster = await load_roster(db, campaign_id)
    reveals = await handout_service.list_handout_reveals(db, entry_id)
    return [_reveal_response(r, roster) for r in reveals]


@router.post(
    "/{campaign_id}/reveals/{reveal_id}/revoke",
    response_model=HandoutRevealResponse,
)
async def revoke_handout_reveal(
    campaign_id: uuid.UUID,
    reveal_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> HandoutRevealResponse:
    """Take a handout reveal back down (the Undo, §2.10): "Bastian stops
    seeing it. Anything he wrote about it stays his."."""
    reveal = await handout_service.revoke_reveal(
        db, campaign_id, reveal_id, revoked_by=current_user.id
    )
    if reveal is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that. Check the link and try again.",
        )
    await db.commit()
    roster = await load_roster(db, campaign_id)
    return _reveal_response(reveal, roster)


# ── The handouts shown to me (#916, §3.8, IS-097) ──────────────────────────


class HandoutFileOut(BaseModel):
    id: uuid.UUID
    kind: str
    pages: int | None


class ShownHandout(BaseModel):
    reveal_id: uuid.UUID
    lore_entry_id: uuid.UUID
    title: str
    piece_label: str | None
    audience: dict
    revealed_at: datetime
    files: list[HandoutFileOut]


class HandoutGroup(BaseModel):
    # Null: shown between sessions (W8).
    session_id: uuid.UUID | None
    session_number: int | None = None
    session_title: str | None = None
    handouts: list[ShownHandout]


@router.get("/{campaign_id}/handouts", response_model=list[HandoutGroup])
async def list_my_handouts(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[HandoutGroup]:
    """The handouts shown to the reader (IS-097): every live reveal whose
    audience covers them, grouped by the session it was shown in — a null
    session is "between sessions" (W8) — groups newest first, and a torn
    letter's pieces each on their own line. A GM gets every live reveal.

    Titles only: the page itself is read through ``GET /lore/{id}``, which a
    live reveal opens to her (and rendered for her, so no GM block is ever
    sent)."""
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    shown = await handout_service.list_revealed_to(db, campaign_id, viewer)
    files = await handout_service.attachments_by_entry(db, {e.id for _, e in shown})

    session_ids = {r.session_id for r, _ in shown if r.session_id is not None}
    sessions: dict = {}
    if session_ids:
        rows = await db.execute(sel(Session).where(Session.id.in_(session_ids)))
        sessions = {s.id: s for s in rows.scalars().all()}

    groups: dict = {}
    for reveal, entry in shown:  # newest first, so groups come out newest first
        group = groups.get(reveal.session_id)
        if group is None:
            s = sessions.get(reveal.session_id)
            group = HandoutGroup(
                session_id=reveal.session_id,
                session_number=getattr(s, "number", None),
                session_title=getattr(s, "title", None),
                handouts=[],
            )
            groups[reveal.session_id] = group
        group.handouts.append(
            ShownHandout(
                reveal_id=reveal.id,
                lore_entry_id=entry.id,
                title=wiki_audience.title_for(entry, viewer),
                piece_label=reveal.piece_label,
                audience=to_wire(handout_service._reveal_audience(reveal), roster),
                revealed_at=reveal.revealed_at,
                files=[
                    HandoutFileOut(id=a.id, kind=a.kind, pages=a.pages)
                    for a in files.get(entry.id, [])
                ],
            )
        )
    return list(groups.values())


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
            detail="Quest Board can't find that suggestion. Check the link and try again.",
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
            detail="Quest Board can't find that page. Check the link and try again.",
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
            detail="Quest Board can't find that page. Check the link and try again.",
        )
    refused = await wiki_merge.merge_blocker(db, target=entry, source=other)
    if refused is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=refused
        )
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
            detail="Quest Board can't find that page. Check the link and try again.",
        )
    if entry.proposed_by_bot:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This page is itself a waiting suggestion. Approve or discard it first.",
        )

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
                    detail="Quest Board can't find that suggestion. Check the link and try again.",
                )
            if not proposal.proposed_by_bot:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="The source_proposal_id must be a waiting bot suggestion.",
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
            detail="Quest Board can't find that page. Check the link and try again.",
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
            detail="Quest Board can't find that page. Check the link and try again.",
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
            detail="Quest Board can't find that page. Check the link and try again.",
        )

    draft = await draft_service.get_draft(db, draft_id, entry_id)
    if draft is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that draft. Check the link and try again.",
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
)
async def iterate_lore_draft(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    draft_id: uuid.UUID,
    payload: LoreDraftIterate,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LoreDraftResponse:
    """Send the current draft back to the LLM with GM feedback. Returns the draft in 'generating' state."""
    from app.services import draft_service

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that page. Check the link and try again.",
        )

    draft = await draft_service.get_draft(db, draft_id, entry_id)
    if draft is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that draft. Check the link and try again.",
        )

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
            detail="Quest Board can't find that page. Check the link and try again.",
        )

    draft = await draft_service.get_draft(db, draft_id, entry_id)
    if draft is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that draft. Check the link and try again.",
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
            detail="Quest Board can't find that page. Check the link and try again.",
        )

    draft = await draft_service.get_draft(db, draft_id, entry_id)
    if draft is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that draft. Check the link and try again.",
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
            detail="Quest Board can't find that page. Check the link and try again.",
        )

    draft = await draft_service.get_draft(db, draft_id, entry_id)
    if draft is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that draft. Check the link and try again.",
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
            detail="Quest Board can't find that page. Check the link and try again.",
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
)
async def regenerate_lore_summary(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Trigger an LLM summary regeneration for a lore entry (GM only)."""
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that page. Check the link and try again.",
        )
    from app.tasks.reminder_tasks import generate_lore_entry_summary

    await enqueue(generate_lore_entry_summary, str(entry_id))
    return {"status": "queued"}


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
    "/{campaign_id}/storyline/regenerate", status_code=status.HTTP_202_ACCEPTED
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

    from app.tasks.reminder_tasks import update_campaign_storyline

    await off_loop(
        update_campaign_storyline.apply_async,
        args=[str(latest.id)],
        kwargs={"full_regenerate": True},
    )
    return {"detail": "Full storyline regeneration queued."}


@router.post("/{campaign_id}/storyline/append", status_code=status.HTTP_202_ACCEPTED)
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

    from app.tasks.reminder_tasks import update_campaign_storyline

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
            detail="Quest Board can't find that campaign. Check the link and try again.",
        )
    return SessionTitleSuggestionsResponse(
        suggestions=campaign.next_session_title_suggestions or [],
        generated_at=campaign.next_session_title_suggestions_generated_at,
    )


@router.post(
    "/{campaign_id}/session-title-suggestions/generate",
    status_code=status.HTTP_202_ACCEPTED,
)
async def regenerate_session_title_suggestions(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Manually (re)trigger next-session title suggestion generation (GM only).

    Useful for campaigns with no recordings yet, or when the GM wants a fresh
    set. Generation runs in the background; poll the GET endpoint for results.
    """
    from app.tasks.reminder_tasks import generate_session_title_suggestions

    await enqueue(generate_session_title_suggestions, str(campaign_id))
    return {"detail": "Generation queued."}


# ── Campaign export ─────────────────────────────────────────────────────────────

# 11 (D97): a session's notes carry their audience — ``mine``, ``table`` or
# ``gm`` — in ``visibility``, and the session has no ``session_notes`` any more;
# its text is the ``table`` note. An older Quest Board would read the new values
# as private notes, so the version says so rather than letting it guess. The
# import still takes 2–10's private/public notes and ``session_notes``.
#
# 12 (#121): ``table_rules``, the campaign's lines and veils. Additive — an
# older Quest Board ignores the key — but it is bumped so an archive says it
# carries them. Nothing waiting in the anonymous queue is ever exported.
#
# 13 (#654, lane 7): ``discussions``, the campaign's threads and posts with
# their audiences and canon references. Additive; an import narrows every
# audience but the table's and the party's to the GMs, since nobody it names
# has an account in the new campaign.
#
# 14 (lane 8, #734): a wiki page's ``body`` holds its GM notes and private
# notes as blocks (``:::gm``, ``:::for``), ``gm_notes`` and
# ``player_private_notes`` are empty, and each page carries its ``audience``.
# Not additive: an older Quest Board would show the blocks to everyone as
# text, so it must refuse the archive. The import still takes 2–13's notes,
# and escapes their bodies' ``:::`` lines so nothing old becomes a block.
#
# 15 (#830): ``story_arcs``, ``prep`` (each session's sheet, its beats and its
# items) and ``shelf`` (scenes, pins, cards and reveals). Additive — an older
# Quest Board ignores the keys — and each section says it is the GMs'. A
# reveal carries the audience it was shown to and whether it was taken back;
# nothing of Discord's, and no Workbench run. See ``prep_shelf_archive``.
#
# 16 (#1009, D262): ``wiki_bin``, the wiki pages in the bin, each with the
# time it was binned; an import puts them straight back in the bin. Not
# additive: 15 said "nothing in the bin is in the file", and keys all over
# the file now name pages that only this section holds. See ``archive_bin``.
#
# 17 (#991): a page carries its ``quest`` (the quest's details and objectives)
# and its ``sheet`` (the character sheet or stat block, with the definition it
# was made under by name), each on the page's own object, so both go into the
# bin with a binned page. ``sheet_definitions`` lists the definitions the
# sheets use, a story arc has a ``key``, and the campaign says which game
# system it is linked to and how its characters level. A sheet's printed block
# (``stats``) names the people a line is for by member key, where 16 wrote the
# old server's account ids. An older Quest Board would show nothing wider for
# any of it, but it would bring the pages in without their quests and sheets
# and say nothing, so the version says the file carries them and an older
# one refuses it. See ``quest_archive`` and ``sheet_archive``.
#
# 18 (#991 part 2, D273): the files. A page carries its ``attachments``, each
# with the archive entry that holds it (``media/files/``, or
# ``media/bin/files/`` for a page in the bin), and ``atlas`` holds the map:
# atlases, maps, markers, links and the parties' trails, with each map's
# original image under ``media/maps/``. Tiles do not travel. A file that would
# take the archive past this server's import limit is left out: its object
# keeps its place with no path and ``left_out`` (``image_left_out`` for a
# picture), and the README lists it. An older Quest Board would bring the
# pages in without their files and the campaign without its map and say
# nothing, so the version says the file carries them and an older one refuses
# it. See ``files_archive`` and ``atlas_archive``.
#
# 19 (#1070): a rule keeps its link to its rules pack. A shelf card, a pin and
# a prep item of a rule carry ``rule_ref``, and a page made from a pack's
# record carries ``based_on_rule``: the pack by its key and the record by its
# kind and slug, never an id. An import makes the link again where this
# server has the pack and the record, and says how many it made. An older
# Quest Board would bring every one of them in standing alone and say
# nothing, so the version says the file carries them and an older one refuses
# it. See ``rules_archive``.
#
# 20 (#1095): a sheet holds no id of a pack or a record. A row from content,
# a condition, a choice made from content and what creation and a level-up
# kept each carry ``rule_ref`` where the two ids were, in the same words as
# 19's. Not additive: an older Quest Board would store a row with no ids and
# no link and say nothing, where this one links it. See ``sheet_archive``.
#
# 21 (#126): the in-world calendar. ``world_calendar`` (name, source and the
# definition) at the top level; on each session ``world_start``,
# ``world_span_amount``, ``world_span_unit`` and ``world_past_midnight``; on
# each wiki timeline event ``world_date`` and ``named_age``. No sort number
# travels: an import works them out from the calendar it carries. Not
# additive: an older Quest Board would import the campaign with no calendar and
# no dates and say nothing, so the version says the file carries them and an
# older one refuses it.
#
# Still 21, additively (#1491, Q286): each session's ``summary_versions`` and
# ``transcript_versions``, every version oldest first (``text``, ``source``,
# ``created_at``, ``author_member_key``). An older Quest Board ignores them and
# imports the texts showing, as it always did. A version that is the text
# showing carries ``current: true`` in place of ``text`` (#1652), which an older
# Quest Board leaves unread: it records the text showing itself.
#
# Still 21, additively (#1653): ``campaign.setup_settings`` (every setting a
# copy takes; a setup file always had it), ``is_one_shot``,
# ``join_requires_approval`` and ``media_add_mode``; on a loot entry
# ``holder_kind``, ``holder_entry_key``, ``holder_character``, ``party_key``
# and ``entry_key``; on a gold entry ``party_key`` and ``character``. An older
# Quest Board ignores them and imports what it always did.
EXPORT_SCHEMA_VERSION = "21"


def _safe_filename(text: str, max_len: int = 60) -> str:
    """Sanitise a string for use as a filename component."""
    text = re.sub(r"[^\w\s\-]", "", text, flags=re.UNICODE).strip()
    text = re.sub(r"[\s]+", "_", text)
    return text[:max_len] or "untitled"


def _entry_namer():
    """A namer for one archive's Markdown files: the name asked for, or that
    name with a number when another file has it (#1652). Two pages may share a
    title, and two titles may differ only in what a filename cannot hold. Case
    is no difference, as it is none on the disks most of these are unpacked on.
    """
    taken: set[str] = set()

    def name(stem: str) -> str:
        candidate, n = stem, 1
        while candidate.casefold() in taken:
            n += 1
            candidate = f"{stem}_{n}"
        taken.add(candidate.casefold())
        return f"{candidate}.md"

    return name


def _iso(dt) -> str | None:
    return dt.isoformat() if dt is not None else None


def _export_kind(row, main_party: uuid.UUID | None) -> str:
    """A row's audience kind as an export writes it: a party other than the
    main one is the GMs' (lane 8 PR 3, D168)."""
    kind = row.audience_kind
    party_id = getattr(row, "audience_party_id", None)
    if kind == "party" and party_id is not None and party_id != main_party:
        return "gm"
    return kind


def _export_item_kind(audience: dict, main_party: uuid.UUID | None) -> str:
    """The same for an audience kept as a fact's is."""
    kind, party_id = audience.get("kind"), audience.get("party_id")
    if kind == "party" and party_id and str(party_id) != str(main_party):
        return "gm"
    return str(kind or "gm")


@router.get("/{campaign_id}/export")
async def export_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> StreamingResponse:
    """Download a zip archive of all campaign data (GM only).

    The body is :func:`build_campaign_export`, which the setup flavour (#125,
    ``POST /{campaign_id}/setup-file``) and the clone job share.
    """
    from app.services import archive_zip

    spool, size, filename = await build_campaign_export(db, campaign_id)
    # The response closes the file when it has been sent, or has failed.
    return archive_zip.SpoolResponse(spool, size, filename=filename)


async def build_campaign_export(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    setup: setup_archive.SetupOptions | None = None,
):
    """Build the export zip of a campaign: ``(spool file, its length, a name)``.

    The caller owns the spool and closes it (closing removes it).

    With *setup*, the **setup flavour** (#125): the same ``data.json`` cut down
    to the settings, the calendar, the chosen wiki pages and (if asked) the maps
    (``setup_archive.reduce``), marked ``"setup_only": true``, with a README that
    says so and none of the Markdown a person reads. Nothing in it comes from a
    session, a person or the GMs' prep.

    Full-export description:

    Built in a temp file and streamed from it, with its length
    (``archive_zip``, #991 part 2).

    The archive contains:
    - data.json  — everything the import endpoint restores, the GMs' prep,
      story arcs and shelf included (``prep_shelf_archive``), the wiki's
      bin (``wiki_bin``), and each page's quest details and sheet
      (``quest_archive``, ``sheet_archive``)
    - README.md  — human-readable campaign overview
    - sessions/  — one Markdown file per non-cancelled session
    - wiki/      — one Markdown file per approved lore entry
    - npcs.md    — NPC roster
    - milestones.md
    - members.md
    - media/     — each page's picture and attachments, and each map's
      original image (``files_archive``, ``atlas_archive``). A file that
      would take the archive past this server's import limit is left out,
      and the README lists it with its page or its map.

    Nothing in a bin is in any of them (#990): a soft-deleted row, and what
    hangs off it, stays behind. The one exception is a wiki page (#1009,
    D262): it travels in ``data.json`` only, with the time it was binned, and
    an import puts it back in the bin. It is in none of the files a person
    reads. ``archive_bin`` has the rule, table by table.
    """
    from sqlalchemy import select as sel
    from app.models.campaign import Campaign, CampaignMember
    from app.models.session import Session
    from app.models.session_note import SessionNote
    from app.models.session_attendance import SessionAttendance
    from app.models.milestone import Milestone
    from app.models.lore_entry import (
        LoreEntry,
        LoreEntryAlias,
        LoreEntryOwner,
        LoreNameTarget,
        LoreRelationship,
        LoreSessionAppearance,
    )
    from app.models.npc import NPC, NPCAppearance
    from app.models.campaign_storyline import CampaignStoryline
    from app.models.loot import GoldLedgerEntry, LootEntry, XpAward
    from app.models.user import User as UserModel
    from app.models.game_system import GameSystem
    from app.services import (
        archive_zip,
        atlas_archive,
        discussion_archive,
        files_archive,
        party_archive,
        prep_shelf_archive,
        rules_archive,
        quest_archive,
        safety_service,
        sheet_archive,
        versions_archive,
    )
    from app.services.image_service import get_entry_image_path

    campaign = await db.scalar(sel(Campaign).where(Campaign.id == campaign_id))
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that campaign. Check the link and try again.",
        )

    # ── Fetch all data ────────────────────────────────────────────────────────

    sessions = list(
        (
            await db.execute(
                sel(Session)
                .where(Session.campaign_id == campaign_id)
                .order_by(Session.confirmed_time.nulls_last(), Session.created_at)
            )
        )
        .scalars()
        .all()
    )
    all_session_ids = [s.id for s in sessions]
    # Stable string keys for cross-referencing within the export (index-based).
    session_key: dict[uuid.UUID, str] = {s.id: str(i) for i, s in enumerate(sessions)}

    notes_by_session: dict[uuid.UUID, list[SessionNote]] = {}
    attendance_by_session: dict[uuid.UUID, list] = {}
    if all_session_ids:
        for note in (
            (
                await db.execute(
                    sel(SessionNote)
                    .join(Session, Session.id == SessionNote.session_id)
                    .where(Session.campaign_id == campaign_id)
                    .order_by(SessionNote.created_at, SessionNote.id)
                )
            )
            .scalars()
            .all()
        ):
            notes_by_session.setdefault(note.session_id, []).append(note)
        for att in (
            (
                await db.execute(
                    sel(SessionAttendance)
                    .join(Session, Session.id == SessionAttendance.session_id)
                    .where(Session.campaign_id == campaign_id)
                    .order_by(SessionAttendance.noted_at, SessionAttendance.id)
                )
            )
            .scalars()
            .all()
        ):
            attendance_by_session.setdefault(att.session_id, []).append(att)

    # Every version of both texts (Q286, #1491), oldest first, so a moved
    # campaign keeps the history its GMs can put back. Authors travel as member
    # keys; ``restored_from_id`` does not (an id means nothing elsewhere).
    from app.models.session_summary_version import (
        SessionSummaryVersion as _SummaryVersion,
    )
    from app.models.session_transcript_version import (
        SessionTranscriptVersion as _TranscriptVersion,
    )

    summary_versions_by_session: dict[uuid.UUID, list] = {}
    transcript_versions_by_session: dict[uuid.UUID, list] = {}
    if all_session_ids:
        for model, into in (
            (_SummaryVersion, summary_versions_by_session),
            (_TranscriptVersion, transcript_versions_by_session),
        ):
            for version in (
                await db.scalars(
                    sel(model)
                    .join(Session, Session.id == model.session_id)
                    .where(Session.campaign_id == campaign_id)
                    .order_by(model.created_at, model.id)
                )
            ).all():
                into.setdefault(version.session_id, []).append(version)

    # Each session's line of the night (#1191), by what it says: a highlight's
    # id means nothing on another server. Only the stored pick; a vote not yet
    # closed has none.
    from app.models.session_highlight import SessionHighlight as _Highlight

    line_by_session: dict[uuid.UUID, dict] = {}
    if all_session_ids:
        for sess_id, h in (
            await db.execute(
                sel(Session.id, _Highlight)
                .join(_Highlight, _Highlight.id == Session.best_highlight_id)
                .where(Session.campaign_id == campaign_id)
            )
        ).all():
            line_by_session[sess_id] = {
                "kind": h.kind.value,
                "speaker": h.speaker,
                "text": h.text,
                "timestamp_ref": h.timestamp_ref,
            }

    milestones = list(
        (
            await db.execute(
                sel(Milestone)
                .where(Milestone.campaign_id == campaign_id)
                .order_by(Milestone.milestone_date.nulls_last(), Milestone.created_at)
            )
        )
        .scalars()
        .all()
    )
    milestone_key: dict[uuid.UUID, str] = {
        m.id: str(i) for i, m in enumerate(milestones)
    }

    lore_entries = list(
        (
            await db.execute(
                sel(LoreEntry)
                .where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.proposed_by_bot == False,  # noqa: E712
                    # The live pages: the only ones in ``lore_entries``, in
                    # ``wiki/*.md`` and in the counts. See ``archive_bin``.
                    LoreEntry.deleted_at.is_(None),
                )
                .order_by(LoreEntry.entry_type, LoreEntry.title)
            )
        )
        .scalars()
        .all()
    )
    # The pages in the bin (#1009, D262). They travel, in ``wiki_bin`` and in
    # nothing a person reads, and an import puts them back in the bin with
    # the time they went in. A proposal a GM threw away is not a page, and
    # stays behind as every proposal does.
    binned_pages = list(
        (
            await db.execute(
                sel(LoreEntry)
                .where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.proposed_by_bot == False,  # noqa: E712
                    LoreEntry.deleted_at.is_not(None),
                )
                .order_by(LoreEntry.deleted_at, LoreEntry.id)
            )
        )
        .scalars()
        .all()
    )
    # Live pages first, so their keys are what they always were. What hangs
    # off a page (below, and in ``discussion_archive`` and
    # ``prep_shelf_archive``) is keyed on both, as it is in the campaign.
    all_pages = [*lore_entries, *binned_pages]
    # The rules-pack record each page was made from (v19, #1070), named the
    # way another server can find it. See ``rules_archive``.
    page_rule_refs = await rules_archive.refs_out(
        db, [e.source_reference_entry_id for e in all_pages]
    )
    lore_key: dict[uuid.UUID, str] = {e.id: str(i) for i, e in enumerate(all_pages)}
    # What is in the bin and does not travel (a binned proposal), for the
    # rows that would otherwise carry a copy of one: a wiki card's snapshot
    # is its page's title, text and stat block.
    binned_lore_ids: set[uuid.UUID] = set(
        (
            await db.execute(
                sel(LoreEntry.id).where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.deleted_at.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    ) - set(lore_key)

    lore_ids = [e.id for e in all_pages]
    relationships: list[LoreRelationship] = []
    lore_owners: dict[uuid.UUID, list[dict]] = {}
    from app.models.party import Party as _Party

    main_party = await db.scalar(
        sel(_Party.id).where(_Party.campaign_id == campaign_id, _Party.is_main)
    )
    lore_aliases: dict[uuid.UUID, list[dict]] = {}
    lore_appearances: dict[uuid.UUID, list[str]] = {}  # lore_id → [session_key]
    if lore_ids:
        relationships = list(
            (
                await db.execute(
                    sel(LoreRelationship)
                    .join(LoreEntry, LoreEntry.id == LoreRelationship.from_entry_id)
                    .where(
                        LoreRelationship.campaign_id == campaign_id,
                        # ``all_pages``, as a join: a list of their ids would
                        # carry an argument a page (#1113).
                        LoreEntry.campaign_id == campaign_id,
                        LoreEntry.proposed_by_bot == False,  # noqa: E712
                        LoreRelationship.proposed_by_bot == False,  # noqa: E712
                    )
                    .order_by(LoreRelationship.created_at, LoreRelationship.id)
                )
            )
            .scalars()
            .all()
        )
        for app_ in (
            (
                await db.execute(
                    sel(LoreSessionAppearance)
                    .join(
                        LoreEntry, LoreEntry.id == LoreSessionAppearance.lore_entry_id
                    )
                    .where(
                        LoreEntry.campaign_id == campaign_id,
                        LoreEntry.proposed_by_bot == False,  # noqa: E712
                    )
                    .order_by(
                        LoreSessionAppearance.created_at,
                        LoreSessionAppearance.lore_entry_id,
                        LoreSessionAppearance.session_id,
                    )
                )
            )
            .scalars()
            .all()
        ):
            sk = session_key.get(app_.session_id)
            if sk is not None:
                lore_appearances.setdefault(app_.lore_entry_id, []).append(sk)
        for owner in (
            (
                await db.execute(
                    sel(LoreEntryOwner)
                    .join(LoreEntry, LoreEntry.id == LoreEntryOwner.lore_entry_id)
                    .where(
                        LoreEntry.campaign_id == campaign_id,
                        LoreEntry.proposed_by_bot == False,  # noqa: E712
                    )
                    .order_by(
                        LoreEntryOwner.created_at,
                        LoreEntryOwner.lore_entry_id,
                        LoreEntryOwner.user_id,
                        LoreEntryOwner.owner_role,
                    )
                )
            )
            .scalars()
            .all()
        ):
            lore_owners.setdefault(owner.lore_entry_id, []).append(
                {
                    "user_id": owner.user_id,
                    "owner_role": owner.owner_role.value
                    if hasattr(owner.owner_role, "value")
                    else str(owner.owner_role),
                }
            )
        for alias in (
            (
                await db.execute(
                    sel(LoreEntryAlias)
                    .join(LoreEntry, LoreEntry.id == LoreEntryAlias.lore_entry_id)
                    .where(
                        LoreEntry.campaign_id == campaign_id,
                        LoreEntry.proposed_by_bot == False,  # noqa: E712
                    )
                    .order_by(LoreEntryAlias.created_at, LoreEntryAlias.id)
                )
            )
            .scalars()
            .all()
        ):
            lore_aliases.setdefault(alias.lore_entry_id, []).append(
                {
                    "alias": alias.alias,
                    "kind": alias.kind,
                    # Never who: an account's id means nobody, or the wrong
                    # person, in another campaign (#1657).
                    "audience": {"kind": _export_item_kind(alias.audience, main_party)}
                    if alias.audience
                    else None,
                    "start_session_key": session_key.get(alias.start_session_id)
                    if alias.start_session_id
                    else None,
                    "end_session_key": session_key.get(alias.end_session_id)
                    if alias.end_session_id
                    else None,
                }
            )

    npcs = list(
        (
            await db.execute(
                sel(NPC).where(NPC.campaign_id == campaign_id).order_by(NPC.name)
            )
        )
        .scalars()
        .all()
    )
    npc_key: dict[uuid.UUID, str] = {n.id: str(i) for i, n in enumerate(npcs)}
    npc_ids = [n.id for n in npcs]
    npc_appearances: dict[uuid.UUID, list[str]] = {}  # npc_id → [session_key]
    if npc_ids:
        for app_ in (
            (
                await db.execute(
                    sel(NPCAppearance)
                    .join(NPC, NPC.id == NPCAppearance.npc_id)
                    .where(NPC.campaign_id == campaign_id)
                    .order_by(
                        NPCAppearance.created_at,
                        NPCAppearance.npc_id,
                        NPCAppearance.session_id,
                    )
                )
            )
            .scalars()
            .all()
        ):
            sk = session_key.get(app_.session_id)
            if sk is not None:
                npc_appearances.setdefault(app_.npc_id, []).append(sk)

    storyline = await db.scalar(
        sel(CampaignStoryline).where(CampaignStoryline.campaign_id == campaign_id)
    )

    # ── Loot ledger, XP, gold (#112) ──────────────────────────────────────────
    # A party other than the main one goes out as the GMs' (lane 8 PR 3): an
    # import has one party to give it, and must never widen.

    loot_entries_data = list(
        (
            await db.execute(
                sel(LootEntry)
                .where(
                    LootEntry.campaign_id == campaign_id,
                    LootEntry.deleted_at.is_(None),
                )
                .order_by(LootEntry.created_at)
            )
        )
        .scalars()
        .all()
    )
    xp_awards_data = list(
        (
            await db.execute(
                sel(XpAward)
                .where(
                    XpAward.campaign_id == campaign_id,
                    XpAward.deleted_at.is_(None),
                )
                .order_by(XpAward.created_at)
            )
        )
        .scalars()
        .all()
    )
    gold_entries_data = list(
        (
            await db.execute(
                sel(GoldLedgerEntry)
                .where(
                    GoldLedgerEntry.campaign_id == campaign_id,
                    GoldLedgerEntry.deleted_at.is_(None),
                )
                .order_by(GoldLedgerEntry.created_at)
            )
        )
        .scalars()
        .all()
    )

    members_rows = list(
        (
            await db.execute(
                sel(CampaignMember, UserModel)
                .join(UserModel, UserModel.id == CampaignMember.user_id)
                .where(CampaignMember.campaign_id == campaign_id)
                .order_by(CampaignMember.role, UserModel.display_name)
            )
        ).all()
    )
    # member key by user_id for attendance cross-referencing
    member_key: dict[uuid.UUID, str] = {
        member.user_id: str(i) for i, (member, _) in enumerate(members_rows)
    }

    # What hangs off a page and is written on the page's own object (v17,
    # #991): a quest's details and a sheet, for the live pages and the binned
    # ones alike. See ``quest_archive`` and ``sheet_archive``.
    arc_key: dict[uuid.UUID, str] = {
        arc.id: str(i)
        for i, arc in enumerate(await prep_shelf_archive.live_arcs(db, campaign_id))
    }
    quests_out, quest_markdown = await quest_archive.export_quests(
        db,
        campaign_id,
        sessions=sessions,
        lore_key=lore_key,
        session_key=session_key,
        member_key=member_key,
        arc_key=arc_key,
    )
    sheets_out, sheet_definitions, sheet_people = await sheet_archive.export_sheets(
        db,
        campaign_id,
        lore_key=lore_key,
        member_key=member_key,
        main_party=main_party,
    )
    # The parties and who was in them (v17, #991): what a sheet's XP is worked
    # out from, so an award below can say which party or character it was
    # for. See ``party_archive``.
    parties_out, party_key, character_out = await party_archive.export_parties(
        db,
        campaign_id,
        lore_key=lore_key,
        session_key=session_key,
        member_key=member_key,
    )
    # The registry system the campaign is linked to (#133), by its key: an
    # id means nothing on another server.
    game_system_key = (
        await db.scalar(
            sel(GameSystem.key).where(GameSystem.id == campaign.game_system_id)
        )
        if campaign.game_system_id is not None
        else None
    )

    # The in-world calendar (v21, #126), written as the GM keeps it.
    from app.services import world_calendar_service

    world_cal = await world_calendar_service.get_calendar(db, campaign_id)

    # ── Build data.json ───────────────────────────────────────────────────────

    data: dict = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "campaign": {
            "name": campaign.name,
            "game_system": campaign.game_system,
            # v17 (#991): the linked system and how characters level (D204).
            # A sheet reads both: which rules a new row is picked from, and
            # whether a level waits on XP.
            "game_system_key": game_system_key,
            "advancement": campaign.advancement,
            # Which D&D 5e rules the game uses (D371). A file without the key
            # (an older export) imports as the 2024 rules.
            "dnd5e_rules": campaign.dnd5e_rules,
            # The pronoun mix for generated people (#1376); null is the default.
            "pronoun_mix": campaign.pronoun_mix,
            "description": campaign.description,
            "timezone": campaign.timezone,
            "reminder_offsets_minutes": campaign.reminder_offsets_minutes,
            # Minutes before a confirmed session the "who hasn't answered"
            # nudge goes (#1158); null is off, and is not the default. A file
            # without the key (an older export) imports with the default.
            "rsvp_nudge_minutes": campaign.rsvp_nudge_minutes,
            "vote_notification_mode": campaign.vote_notification_mode,
            "vote_auto_close_hours": campaign.vote_auto_close_hours,
            "recap_email_enabled": campaign.recap_email_enabled,
            "journal_entry_enabled": campaign.journal_entry_enabled,
            "narrative_style": campaign.narrative_style,
            # Who picks a session's line of the night (#1191): "gm" or "vote".
            # A file without the key (an older export) imports as "gm".
            "line_of_the_night_mode": campaign.line_of_the_night_mode,
            # The bot's chimes (#1502). A file without the key (an older
            # export) imports as on.
            "recording_chime": campaign.recording_chime,
            "is_one_shot": campaign.is_one_shot,
            "join_requires_approval": campaign.join_requires_approval,
            "media_add_mode": campaign.media_add_mode,
            # Every setting a copy takes (#1653): retention, the quorum, the
            # language, the sheet rules. The keys above stay, and win on the way in.
            "setup_settings": setup_archive.settings_of(campaign),
        },
        "members": [
            {
                "key": member_key[member.user_id],
                "display_name": user_obj.effective_display_name,
                "role": member.role.value,
                "character_name": member.character_name,
                "character_pronouns": member.character_pronouns,
                "character_lore_entry_key": lore_key.get(member.character_lore_entry_id)
                if member.character_lore_entry_id
                else None,
                "character_sheet_url": member.character_sheet_url,
                "character_sheet_notes": member.character_sheet_notes,
                # Every character this member runs (#330). The flat
                # character_* keys above stay populated from the active one so
                # a v9 export still restores into an older Quest Board.
                "characters": [
                    {
                        "name": c.name,
                        "pronouns": c.pronouns,
                        "lore_entry_key": lore_key.get(c.lore_entry_id)
                        if c.lore_entry_id
                        else None,
                        "sheet_url": c.sheet_url,
                        "sheet_notes": c.sheet_notes,
                        # What the transcriber actually writes for this name
                        # (#579). New in v10 — without it an imported campaign
                        # spells the character the way the ASR mishears it,
                        # with nothing to say why (#580).
                        "heard_as": list(c.heard_as or []),
                        "is_active": c.is_active,
                        "position": c.position,
                    }
                    for c in member.characters
                ],
                "joined_at": _iso(member.joined_at),
            }
            for member, user_obj in members_rows
        ],
        "world_calendar": (
            {
                "name": world_cal.name,
                "source": world_cal.source,
                "definition": world_cal.definition,
            }
            if world_cal is not None
            else None
        ),
        "sessions": [
            {
                "key": session_key[s.id],
                # What a page's footnotes call it (#1657), and only that.
                "id": str(s.id),
                # "Session 14" (#760). Kept on import when it is free, so a
                # restored campaign cites its sessions the way the old one did.
                "number": s.number,
                # In the story (v21, #126). Sort numbers are not exported.
                "world_start": s.world_start,
                "world_span_amount": s.world_span_amount,
                "world_span_unit": s.world_span_unit,
                "world_past_midnight": bool(s.world_past_midnight),
                "title": s.title,
                "description": s.description,
                "scheduling_mode": s.scheduling_mode.value,
                "status": s.status.value,
                "confirmed_time": _iso(s.confirmed_time),
                "end_time": _iso(s.end_time),
                "recording_url": s.recording_url,
                # What is in the bin does not travel (#680): a binned
                # transcript is left out, so an import cannot bring back
                # as live what the retention window had already taken.
                "transcript": readable_transcript(s),
                "summary": s.summary,
                "canonical_names": s.canonical_names or [],
                "transcript_updated_at": _iso(s.transcript_updated_at),
                # The retention clock (#791), so a restored campaign's words
                # keep their original age rather than starting again.
                "audio_processed_at": _iso(s.audio_processed_at),
                # A failed run's clock (#798), carried the same way.
                "audio_received_at": _iso(s.audio_received_at),
                "created_at": _iso(s.created_at),
                # The line of the night (#1191): the highlight's own words,
                # or null. Additive; an older file has no such key.
                "line_of_the_night": line_by_session.get(s.id),
                # Every version of the summary and the transcript (Q286,
                # #1491), oldest first. Additive; an older file has neither
                # key. A binned transcript's versions stay with it.
                "summary_versions": versions_archive.as_dicts(
                    summary_versions_by_session.get(s.id, []),
                    s.summary,
                    member_key,
                ),
                "transcript_versions": versions_archive.as_dicts(
                    transcript_versions_by_session.get(s.id, []),
                    readable_transcript(s),
                    member_key,
                )
                if readable_transcript(s) is not None
                else [],
                # D97's audiences (v11). ``author_member_key`` is a ``mine``
                # note's author, or who created a shared one;
                # ``updated_by_member_key`` who saved it last.
                "notes": [
                    {
                        "author_member_key": member_key.get(n.user_id),
                        "updated_by_member_key": member_key.get(n.updated_by_id)
                        if n.updated_by_id
                        else None,
                        "content": n.content,
                        "visibility": n.visibility,
                        "created_at": _iso(n.created_at),
                        "updated_at": _iso(n.updated_at),
                    }
                    for n in notes_by_session.get(s.id, [])
                ],
                "attendance": [
                    {
                        "member_key": member_key.get(a.user_id),
                        "attended": a.attended,
                        "noted_at": _iso(a.noted_at),
                    }
                    for a in attendance_by_session.get(s.id, [])
                    if member_key.get(a.user_id) is not None
                ],
            }
            for s in sessions
        ],
        "milestones": [
            {
                "key": milestone_key[m.id],
                "title": m.title,
                "description": m.description,
                "icon": m.icon,
                "milestone_date": _iso(m.milestone_date),
                "session_key": session_key.get(m.session_id) if m.session_id else None,
                "created_at": _iso(m.created_at),
            }
            for m in milestones
        ],
        "lore_entries": [
            {
                "key": lore_key[e.id],
                # Set on a page in the bin only, and such a page is moved to
                # ``wiki_bin`` below: nothing in ``lore_entries`` has either.
                "deleted_at": _iso(e.deleted_at),
                "deleted_by_member_key": member_key.get(e.deleted_by_id),
                "entry_type": e.entry_type.value,
                "title": e.title,
                "pronouns": e.pronouns,
                # An unidentified item (lane 8 PR 3, IS-122) keeps the name the
                # party knows it by, so an import never shows players its true one.
                "player_title": e.player_title,
                "identified_at": _iso(e.identified_at),
                # The whole text, blocks and all (lane 8): the notes are in it,
                # so the two old keys are empty. An importer that predates
                # blocks would show the blocks as text — to the GM who
                # imports, since the import is theirs to review.
                "body": e.body,
                "gm_notes": None,
                "player_private_notes": None,
                "audience": {"kind": _export_kind(e, main_party)},
                "summary": e.summary,
                "image_url": e.image_url,
                # The infobox (#1279): the caption and the removed facts. The
                # page's map travels in the ``atlas`` section (``page_maps``),
                # where the maps do.
                "image_caption": e.image_caption,
                "facts_dismissed": list(e.facts_dismissed or []),
                # Set below, with the page's other files (``files_archive``).
                "image_asset_path": None,
                "created_at": _iso(e.created_at),
                "updated_at": _iso(e.updated_at),
                "session_appearances": lore_appearances.get(e.id, []),
                "aliases": lore_aliases.get(e.id, []),
                "sidebar_fields": [
                    {
                        "id": field.get("id"),
                        "label": field.get("label"),
                        "value": field.get("value"),
                        "visibility": wiki_audience.legacy_visibility(field),
                        "related_entry_key": lore_key.get(
                            uuid.UUID(field["related_entry_id"])
                        )
                        if field.get("related_entry_id")
                        else None,
                        "start_session_key": session_key.get(
                            uuid.UUID(field["start_session_id"])
                        )
                        if field.get("start_session_id")
                        else None,
                        "end_session_key": session_key.get(
                            uuid.UUID(field["end_session_id"])
                        )
                        if field.get("end_session_id")
                        else None,
                    }
                    for field in (e.sidebar_fields or [])
                    if field.get("label") and field.get("value")
                ],
                "timeline_events": [
                    {
                        "id": event.get("id"),
                        "title": event.get("title"),
                        "details": event.get("details"),
                        "visibility": wiki_audience.legacy_visibility(event),
                        "related_entry_key": lore_key.get(
                            uuid.UUID(event["related_entry_id"])
                        )
                        if event.get("related_entry_id")
                        else None,
                        "session_key": session_key.get(uuid.UUID(event["session_id"]))
                        if event.get("session_id")
                        else None,
                        "milestone_key": milestone_key.get(
                            uuid.UUID(event["milestone_id"])
                        )
                        if event.get("milestone_id")
                        else None,
                        "start_session_key": session_key.get(
                            uuid.UUID(event["start_session_id"])
                        )
                        if event.get("start_session_id")
                        else None,
                        "end_session_key": session_key.get(
                            uuid.UUID(event["end_session_id"])
                        )
                        if event.get("end_session_id")
                        else None,
                        # v21 (#126): when it happened in the world.
                        "world_date": {
                            k: v for k, v in event["world_date"].items() if k != "sort"
                        }
                        if isinstance(event.get("world_date"), dict)
                        else None,
                        "named_age": event.get("named_age")
                        if isinstance(event.get("named_age"), dict)
                        else None,
                    }
                    for event in (e.timeline_events or [])
                    if event.get("title")
                ],
                # #139 structured stat envelope ({system, schema_version, values,
                # visibility}). Exported verbatim — it self-describes its system
                # key + schema version, so import restores it as-is without
                # re-validating against the destination campaign's linked system
                # (a mismatch is handled by the dormant-state stat-block UI).
                # A sheet's printed block (lane 11) is here too, with the
                # people each line is for written by member key (v17).
                "stats": sheet_archive.projection_out(e.stats, **sheet_people),
                # v17 (#991): the page's quest details and its sheet, when it
                # has them. On the page's own object, so they go where it
                # goes: into ``wiki_bin`` with a binned page.
                "quest": quests_out.get(e.id),
                "sheet": sheets_out.get(e.id),
                # v19 (#1070): "Based on Marsh viper", for a page made from
                # a rules pack's record. None for every other page.
                rules_archive.PAGE_REF: page_rule_refs.get(e.source_reference_entry_id),
                "owners": [
                    {
                        "member_key": member_key.get(owner["user_id"]),
                        "owner_role": owner["owner_role"],
                    }
                    for owner in lore_owners.get(e.id, [])
                    if member_key.get(owner["user_id"]) is not None
                ],
            }
            for e in all_pages
        ],
        "lore_relationships": [
            {
                "from_key": lore_key.get(r.from_entry_id),
                "to_key": lore_key.get(r.to_entry_id),
                "relation_label": r.relation_label,
                "inverse_label": r.inverse_label,
                # Lane 8 PR 2a: who sees it (by kind; a chosen one comes back
                # as the GMs', like a page's), and its span (IS-085).
                "audience": {"kind": _export_kind(r, main_party)},
                "start_session_key": session_key.get(r.start_session_id),
                "end_session_key": session_key.get(r.end_session_id),
            }
            for r in relationships
            if lore_key.get(r.from_entry_id) is not None
            and lore_key.get(r.to_entry_id) is not None
        ],
        "npcs": [
            {
                "key": npc_key[n.id],
                "name": n.name,
                "pronouns": n.pronouns,
                "description": n.description,
                "tags": n.tags or [],
                "created_at": _iso(n.created_at),
                "session_appearances": npc_appearances.get(n.id, []),
            }
            for n in npcs
        ],
        "storyline": {
            "body": storyline.body,
            "generated_at": _iso(storyline.generated_at),
        }
        if storyline and storyline.body
        else None,
        # Settings → Wiki (lane 8 PR 2a). Links and footnotes aren't here:
        # they are read back out of each page's text on import.
        "wiki": {
            "edit_mode": campaign.wiki_edit_mode,
            "templates": [
                {"entry_type": kind, "text": text}
                for kind, text in sorted(
                    (await wiki_settings_service.templates(db, campaign_id)).items()
                )
            ],
            "reputation_levels": [
                level.name
                for level in await wiki_settings_service.reputation_levels(
                    db, campaign_id
                )
            ]
            or None,
            "name_targets": [
                {"name": t.name, "entry_key": lore_key[t.lore_entry_id]}
                for t in (
                    await db.execute(
                        sel(LoreNameTarget).where(
                            LoreNameTarget.campaign_id == campaign_id
                        )
                    )
                ).scalars()
                if t.lore_entry_id in lore_key
            ],
        },
        "loot_entries": [
            {
                "name": entry.name,
                "qty": entry.qty,
                "est_value": entry.est_value,
                "currency": entry.currency,
                "notes": entry.notes,
                "session_key": session_key.get(entry.session_id)
                if entry.session_id
                else None,
                "holder_member_key": member_key.get(entry.holder_user_id)
                if entry.holder_user_id
                else None,
                "holder_kind": entry.holder_kind,
                "holder_entry_key": lore_key.get(entry.holder_entry_id),
                "holder_character": character_out.get(entry.holder_character_id),
                "party_key": party_key.get(entry.party_id),
                "entry_key": lore_key.get(entry.lore_entry_id),
                "created_at": _iso(entry.created_at),
            }
            for entry in loot_entries_data
        ],
        "xp_awards": [
            {
                "amount": award.amount,
                "scope": award.scope.value,
                "note": award.note,
                "session_key": session_key.get(award.session_id)
                if award.session_id
                else None,
                "member_key": member_key.get(award.member_user_id)
                if award.member_user_id
                else None,
                # v17 (#991): the party it was for (none: no party's), and
                # the character a ``member`` award was for. An import keeps
                # each what it was; it used to make them all the party's.
                "party_key": party_key.get(award.party_id),
                "character": character_out.get(award.character_id),
                "created_at": _iso(award.created_at),
            }
            for award in xp_awards_data
        ],
        "gold_entries": [
            {
                "amount": str(entry.amount),
                "currency": entry.currency,
                "description": entry.description,
                "session_key": session_key.get(entry.session_id)
                if entry.session_id
                else None,
                "member_key": member_key.get(entry.member_user_id)
                if entry.member_user_id
                else None,
                "party_key": party_key.get(entry.party_id),
                "character": character_out.get(entry.character_id),
                "created_at": _iso(entry.created_at),
            }
            for entry in gold_entries_data
        ],
        # The table's lines and veils (#121, v12), in their order. Standing
        # entries only: a removed one is an undo, not a rule. What is waiting
        # in the queue is never exported — it is anonymous and transient, and
        # an archive is exactly the kind of copy nobody can take back.
        "table_rules": [
            {"kind": entry.kind, "text": entry.text, "sort": entry.sort}
            for entry in await safety_service.list_entries(db, campaign_id)
        ],
        # Discussions (v13, #654): threads, posts, audiences and canon
        # references. Not follows or reads (one person's), nor a deleted
        # thread. A thread about a binned page still names it (#1009), and
        # reads as about nothing while the page is in the bin, there as
        # here. See ``discussion_archive``.
        "discussions": await discussion_archive.export_threads(
            db,
            campaign_id,
            member_key=member_key,
            session_key=session_key,
            lore_key=lore_key,
        ),
    }
    # The wiki's bin (v16, #1009, D262). Every page was written above the
    # same way; the binned ones are moved out of ``lore_entries`` here, so the
    # list a reader takes for "the wiki" holds no page a GM threw away, and a
    # live page carries neither mark. The GMs', and marked so, like the
    # sections below: only a GM reads a bin.
    written_pages = data["lore_entries"]
    data["lore_entries"] = [
        {
            name: value
            for name, value in page.items()
            if name not in ("deleted_at", "deleted_by_member_key")
        }
        for page in written_pages[: len(lore_entries)]
    ]
    data["wiki_bin"] = {
        "audience": {"kind": "gm"},
        "pages": written_pages[len(lore_entries) :],
    }
    # The definitions the sheets were made under (v17, #991), each once. An
    # import matches a sheet to this server's own copy and installs nothing;
    # a definition that is not built in carries its document, so the file
    # still says what its sheets mean. See ``sheet_archive``.
    data["sheet_definitions"] = sheet_definitions
    data["parties"] = parties_out
    # The files (v18, #991 part 2): each page's picture and attachments, on
    # the page's own object so a binned page's go into the bin with it, and
    # the map with each map's original image. Which of them the archive has
    # room for is settled as it is written, below. See ``files_archive`` and
    # ``atlas_archive``.
    page_objects = [
        (e.id, page, e.deleted_at is not None)
        for e, page in zip(
            all_pages,
            [*data["lore_entries"], *data["wiki_bin"]["pages"]],
            strict=True,
        )
    ]
    export_files: list[files_archive.ExportFile] = [
        picture
        for page_id, page, binned in page_objects
        if (
            picture := files_archive.picture_file(
                page,
                lore_key[page_id],
                get_entry_image_path(campaign.id, page_id),
                binned=binned,
            )
        )
        is not None
    ]
    export_files += await files_archive.export_attachments(
        db, campaign_id, page_objects, lore_key
    )
    data["atlas"], map_files = await atlas_archive.export_atlas(
        db,
        campaign_id,
        lore_key=lore_key,
        session_key=session_key,
        party_key=party_key,
        main_party=main_party,
        image_maps={e.id: e.image_map_id for e in all_pages if e.image_map_id},
    )
    export_files += map_files
    # The archive is made to fit what this server would take back (D273).
    import_limit = await settings_service.get_campaign_import_limit_bytes(db)
    # Story arcs, prep sheets and the shelf (v15, #830): the GMs', and marked
    # so. See ``prep_shelf_archive`` for what travels and what does not.
    if setup is None:
        data.update(
            await prep_shelf_archive.export_sections(
                db,
                campaign_id,
                sessions=sessions,
                lore_entries=lore_entries,
                member_key=member_key,
                session_key=session_key,
                lore_key=lore_key,
                main_party=main_party,
                binned_lore_ids=binned_lore_ids,
            )
        )
    else:
        # The setup flavour (#125): cut down to an allowlist. The pages edited
        # in place keep naming their files, so the files to carry are the ones
        # whose holder is still in the result.
        data = setup_archive.reduce(
            data,
            options=setup,
            lore_key=lore_key,
            source_name=campaign.name,
            campaign_settings=setup_archive.settings_of(campaign),
            sheet_definitions=sheet_definitions,
        )
        kept_holders = setup_archive.retained_holders(data)
        export_files = [f for f in export_files if id(f.holder) in kept_holders]

    # ── Build the zip on disk ─────────────────────────────────────────────────
    # In a temp file and on a thread (#991 part 2): the zip, the text of
    # data.json and the pictures were all held in memory at once, and written
    # on the event loop. Everything ``_write_export_entries`` reads was loaded above;
    # it awaits nothing and touches the database not at all.

    non_cancelled = [s for s in sessions if s.status.value != "cancelled"]
    approved_lore = lore_entries  # already filtered above

    def _write_setup_entries(zf: zipfile.ZipFile) -> None:
        # A setup file (#125): the data, the files it names, a README that says
        # what it is. None of the Markdown a person reads of a campaign.
        readme_lines = setup_archive.readme(
            campaign.name,
            len(data["lore_entries"]),
            "atlas" in data,
            bool(data["table_rules"]),
        )
        left_out = files_archive.settle(zf, data, export_files, import_limit)
        archive_zip.write_json(zf, "data.json", data)
        files_archive.write_files(zf, export_files)
        readme_lines.extend(files_archive.readme_left_out(left_out, import_limit))
        zf.writestr("README.md", "\n".join(readme_lines))

    def _write_export_entries(zf: zipfile.ZipFile) -> None:
        # README.md: put together here, and written last, when it is known
        # which files the archive had room for.
        readme_lines = [f"# {campaign.name}", ""]
        if campaign.game_system:
            readme_lines.append(f"**System:** {campaign.game_system}  ")
        if campaign.description:
            readme_lines += ["", campaign.description, ""]
        readme_lines += [
            "",
            f"Exported from Quest Board — {len(non_cancelled)} session(s), "
            f"{len(approved_lore)} wiki entry/entries, {len(milestones)} milestone(s), "
            f"{len(npcs)} NPC(s).",
        ]
        # Before anything is written: what is left out is left out of the
        # import's own limit on ``data.json`` (#1652).
        old_versions = versions_archive.fit(data)
        warning = versions_archive.readme_too_large(data)
        readme_lines += warning or [
            "",
            "_This archive contains a `data.json` file that can be imported back into Quest Board._",
        ]
        entry_name = _entry_namer()
        if binned_pages:
            # Said, not shown: a page in the bin has no file under wiki/ and
            # is in no count above.
            readme_lines += [
                "",
                f"_{len(binned_pages)} wiki page(s) were in the bin when this "
                "was exported. They are in `data.json` only, and an import puts "
                "them back in the bin, with the time left that they had._",
            ]
        readme_lines += [
            "",
            "_An import does not bring back who answered for a session, "
            "proposed times and their votes, how a standing changed over time, "
            "or who held an item before the person who has it now._",
        ]

        # sessions/<date>_<title>.md
        # The table note: what everyone at the table could read (D97). The
        # other two audiences stay in data.json, as private notes always did.
        table_note_by_session: dict[uuid.UUID, SessionNote] = {
            n.session_id: n
            for notes in notes_by_session.values()
            for n in notes
            if n.visibility == "table" and n.content.strip()
        }
        for s in non_cancelled:
            date_prefix = (
                s.confirmed_time.strftime("%Y-%m-%d") if s.confirmed_time else "undated"
            )
            fname = entry_name(
                f"sessions/{date_prefix}_{_safe_filename(s.title or 'untitled')}"
            )
            lines = [f"# {display_title(s)}"]
            if s.confirmed_time:
                lines.append(
                    f"\n**Date:** {s.confirmed_time.strftime('%Y-%m-%d %H:%M UTC')}"
                )
            lines.append(f"**Status:** {s.status.value}")
            if s.description:
                lines += ["", s.description]
            if s.summary:
                lines += ["", "## Summary", "", s.summary]
            if readable_transcript(s):
                lines += ["", "## Transcript", "", readable_transcript(s)]
            table_note = table_note_by_session.get(s.id)
            if table_note is not None:
                lines += ["", "## Notes", "", table_note.content]
            zf.writestr(fname, "\n".join(lines))

        # wiki/<type>_<title>.md
        for entry in approved_lore:
            fname = entry_name(
                f"wiki/{entry.entry_type.value}_{_safe_filename(entry.title)}"
            )
            lines = [
                f"# {entry.title}",
                f"\n**Type:** {entry.entry_type.value}",
            ]
            if entry.pronouns:
                lines.append(f"**Pronouns:** {entry.pronouns}")
            # A former name is not an "Also known as" (#1377).
            aliases = [
                a for a in lore_aliases.get(entry.id, []) if a["kind"] == "alias"
            ]
            if aliases:
                lines.append(
                    f"**Also known as:** {', '.join(alias['alias'] for alias in aliases)}"
                )
            # The GM's own export: the whole text, its blocks (the notes since
            # lane 8) marked where they are.
            lines += ["", entry.body or ""]
            if entry.sidebar_fields:
                lines += ["", "## Sidebar Fields", ""]
                for field in entry.sidebar_fields:
                    label = field.get("label")
                    value = field.get("value")
                    if not label or not value:
                        continue
                    lines.append(f"- **{label}:** {value}")
                    if readers := wiki_audience.readers_in_words(field):
                        lines.append(f"  - Visibility: {readers}")
            if entry.timeline_events:
                lines += ["", "## Character Timeline", ""]
                for event in entry.timeline_events:
                    title = event.get("title")
                    if not title:
                        continue
                    details = event.get("details")
                    lines.append(f"- **{title}**")
                    if details:
                        lines.append(f"  - {details}")
                    if readers := wiki_audience.readers_in_words(event):
                        lines.append(f"  - Visibility: {readers}")
            # A quest's facts and objectives, and a sheet's printed block
            # (#991): the GM's own view, with what the table cannot read
            # marked, as a fact's is above.
            lines += quest_markdown.get(entry.id, [])
            lines += sheet_archive.readable(entry.stats)
            if entry.summary:
                lines += ["", "## Summary", "", entry.summary]
            zf.writestr(fname, "\n".join(lines))

        # npcs.md
        if npcs:
            lines = ["# NPCs", ""]
            for n in npcs:
                pronouns = f" ({n.pronouns})" if n.pronouns else ""
                lines.append(f"## {n.name}{pronouns}")
                if n.tags:
                    lines.append(f"**Tags:** {', '.join(n.tags)}")
                if n.description:
                    lines += ["", n.description]
                appeared_in = npc_appearances.get(n.id, [])
                if appeared_in:
                    session_titles = []
                    for sk in appeared_in:
                        idx = int(sk)
                        if 0 <= idx < len(sessions):
                            session_titles.append(
                                sessions[idx].title or "Untitled session"
                            )
                    if session_titles:
                        lines.append(f"**Appeared in:** {', '.join(session_titles)}")
                lines.append("")
            zf.writestr("npcs.md", "\n".join(lines))

        # milestones.md
        if milestones:
            lines = ["# Milestones", ""]
            for m in milestones:
                icon = f"{m.icon} " if m.icon else ""
                date_str = (
                    f" — {m.milestone_date.strftime('%Y-%m-%d')}"
                    if m.milestone_date
                    else ""
                )
                lines.append(f"## {icon}{m.title}{date_str}")
                if m.description:
                    lines += ["", m.description]
                lines.append("")
            zf.writestr("milestones.md", "\n".join(lines))

        # members.md
        if members_rows:
            lines = ["# Campaign Members", ""]
            for member, user_obj in members_rows:
                role_label = "GM" if member.role.value == "gm" else "Player"
                lines.append(f"- **{user_obj.effective_display_name}** ({role_label})")
                # The character on a line of its own, with its pronouns said
                # to be the character's (#991): beside the player's name they
                # read as the player's, and a player's own never travel
                # (``tests/export/test_export_pronouns.py``).
                if member.character_name or member.character_pronouns:
                    character = f"*{member.character_name or 'Unnamed'}*"
                    if member.character_pronouns:
                        character += (
                            f" (the character's pronouns: {member.character_pronouns})"
                        )
                    lines.append(f"  - Character: {character}")
                if member.character_sheet_url:
                    lines.append(f"  - Sheet: {member.character_sheet_url}")
                if member.character_sheet_notes:
                    lines.append(f"  - Notes: {member.character_sheet_notes}")
            zf.writestr("members.md", "\n".join(lines))

        # The files, and what names them. Everything a person reads is in
        # the zip by now, so what is left of the limit is known: a file with
        # no room is left out and marked so in ``data``, which is why
        # data.json is written only here (machine-readable, used by import;
        # encoded as it is written, never held whole as text). Each file
        # goes from its own file to the zip's, never through memory.
        left_out = files_archive.settle(zf, data, export_files, import_limit)
        archive_zip.write_json(zf, "data.json", data)
        files_archive.write_files(zf, export_files)
        readme_lines.extend(versions_archive.readme_left_out(old_versions))
        readme_lines.extend(files_archive.readme_left_out(left_out, import_limit))
        zf.writestr("README.md", "\n".join(readme_lines))

    safe_name = _safe_filename(campaign.name)
    filename = f"{safe_name}_{'setup' if setup is not None else 'export'}.zip"
    spool = archive_zip.new_spool()
    try:
        size = await asyncio.to_thread(
            archive_zip.write_zip,
            spool,
            _write_setup_entries if setup is not None else _write_export_entries,
        )
    except BaseException:
        # Closing it is removing it: the file never had a name.
        spool.close()
        raise
    return spool, size, filename


# ── GM Planning Workspace ──────────────────────────────────────────────────────


async def _run_session_or_404(
    db: AsyncSession, campaign_id: uuid.UUID, session_id: uuid.UUID | None
) -> uuid.UUID | None:
    """A run's optional session, which must be this campaign's."""
    if session_id is None:
        return None
    from app.models.session import Session as SessionModel

    owner = await db.scalar(
        sel(SessionModel.campaign_id).where(SessionModel.id == session_id)
    )
    if owner != campaign_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that session in this campaign.",
        )
    return session_id


# ── Names (#1257, D330, D331) ──────────────────────────────────────────────────
#
# A set of names is drawn by the built-in generator and recorded as a ``names``
# run by the workbench route (``POST …/workbench/names/generate``) or the
# session route. Nothing here calls a model except Describe, and only when the
# campaign has one.


@router.get("/{campaign_id}/names/styles")
async def list_name_styles(
    campaign_id: uuid.UUID,
    kind: str = Query(min_length=1, max_length=50),
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """The styles a kind of page offers, in order, for this campaign's game
    system (GM only), and whether the campaign has an AI to describe names."""
    from app.services import generation_service, name_service, settings_service

    campaign = await generation_service.load_campaign(db, campaign_id)
    system_key = generation_service._campaign_system_key(campaign)
    rows = name_service.style_rows(kind.strip().lower(), system_key)
    if rows is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Quest Board doesn't recognize the kind “{kind}”.",
        )
    llm_cfg = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    return {
        "kind": kind.strip().lower(),
        "styles": rows,
        "ai_configured": llm_cfg is not None,
    }


class NameDescribeRequest(NameStyleRef):
    name: str = Field(min_length=1, max_length=200)
    # The pronouns the roll chose for this person (#1378), so the line is
    # written with them.
    pronouns: str | None = Field(default=None, max_length=120)


@router.post("/{campaign_id}/names/describe")
async def describe_name(
    campaign_id: uuid.UUID,
    data: NameDescribeRequest,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """One line about a name, written by the campaign's own AI (GM only).

    409 when the campaign has no AI: names come without a description then.
    """
    from app.services import generation_service, name_service, settings_service

    llm_cfg = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    if llm_cfg is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=name_service.NO_AI_DETAIL
        )
    campaign = await generation_service.load_campaign(db, campaign_id)
    system_context = await game_system_service.resolve_system_prompt_context(
        db, campaign
    )
    try:
        description = await name_service.describe(
            llm_cfg=llm_cfg,
            kind=data.kind,
            style=data.style,
            name=data.name.strip(),
            campaign_name=campaign.name if campaign is not None else "Quest Board",
            system=system_context,
            pronouns=data.pronouns,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The AI couldn't write a description. Try again.",
        ) from exc
    return {"description": description}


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
            detail=f"Quest Board doesn't recognize the status “{data.status}”.",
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
            detail="Quest Board can't find that arc. Check the link and try again.",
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
                detail=f"Quest Board doesn't recognize the status “{data.status}”.",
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
            detail="Quest Board can't find that arc. Check the link and try again.",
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
            detail="Quest Board can't find that session. Check the link and try again.",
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
            detail="Quest Board can't find that session. Check the link and try again.",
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


# ── Party loot ledger, XP, and gold (#112) ─────────────────────────────────────
#
# Campaign-scoped CRUD, inline per the issue. Permission matrix:
#   * GM (member.role == gm): unrestricted create / update / delete.
#   * Player: read-only by default. Create is allowed only when the campaign's
#     ``players_can_add_loot`` flag is on. A player may only update / delete
#     (and transfer) entries they created themselves — never a GM's or another
#     player's entries.


async def _member_role(
    db: AsyncSession, campaign_id: uuid.UUID, user_id: uuid.UUID
) -> MemberRole | None:
    """Return the caller's role in the campaign, or None if not a member."""
    return await db.scalar(
        sel(CampaignMember.role).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user_id,
        )
    )


async def _require_can_add_ledger(
    db: AsyncSession, campaign_id: uuid.UUID, user: User
) -> bool:
    """Authorise a ledger create. Returns True if the caller is the GM.

    GMs may always add. Players may add only when ``players_can_add_loot`` is on.
    Raises 403 otherwise.
    """
    role = await _member_role(db, campaign_id, user.id)
    if role == MemberRole.gm:
        return True
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None or not campaign.players_can_add_loot:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="In this campaign, only GMs add ledger entries.",
        )
    return False


async def _require_can_modify_ledger(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user: User,
    created_by_id: uuid.UUID | None,
) -> None:
    """Authorise an update/delete/transfer. GM always; otherwise creator only."""
    role = await _member_role(db, campaign_id, user.id)
    if role == MemberRole.gm:
        return
    if created_by_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can change only the ledger entries you added.",
        )


async def _validate_session_in_campaign(
    db: AsyncSession, campaign_id: uuid.UUID, *session_ids: uuid.UUID | None
) -> None:
    """Refuse a write that names a session this campaign doesn't have. A None
    is a session left out, and passes."""
    wanted = {session_id for session_id in session_ids if session_id is not None}
    if not wanted:
        return
    found = await db.scalars(
        sel(Session.id).where(
            Session.id.in_(wanted), Session.campaign_id == campaign_id
        )
    )
    if set(found) != wanted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That session isn't in this campaign.",
        )


# ── Loot ──
#
# Lane 8 PR 3 (D198, IS-119 to IS-121): a line's holder is a character, the
# pool, an NPC or a place; every response is read for its reader (a holder or
# a page they can't see is nobody), and removing is undone (D12).


def _loot_error(exc: loot_service.LootError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.detail)


async def _loot_or_404(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    loot_id: uuid.UUID,
    *,
    deleted: bool = False,
):
    entry = await loot_service.get_loot(db, loot_id)
    if (
        entry is None
        or entry.campaign_id != campaign_id
        or (entry.deleted_at is not None) != deleted
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that loot entry. Check the link and try again.",
        )
    return entry


async def _loot_out(db: AsyncSession, entry, user: User) -> LootResponse:
    views = await loot_service.loot_views(db, entry.campaign_id, user.id, [entry])
    return LootResponse.model_validate(views[0])


@router.get("/{campaign_id}/loot", response_model=list[LootResponse])
async def list_loot(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[LootResponse]:
    entries = await loot_service.list_loot(db, campaign_id)
    views = await loot_service.loot_views(db, campaign_id, current_user.id, entries)
    return [LootResponse.model_validate(v) for v in views]


@router.post(
    "/{campaign_id}/loot",
    response_model=LootResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_loot(
    campaign_id: uuid.UUID,
    data: LootCreate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LootResponse:
    await _require_can_add_ledger(db, campaign_id, current_user)
    await _validate_session_in_campaign(db, campaign_id, data.session_id)
    try:
        entry = await loot_service.create_loot(db, campaign_id, current_user, data)
    except loot_service.LootError as exc:
        raise _loot_error(exc) from None
    return await _loot_out(db, entry, current_user)


@router.patch("/{campaign_id}/loot/{loot_id}", response_model=LootResponse)
async def update_loot(
    campaign_id: uuid.UUID,
    loot_id: uuid.UUID,
    data: LootUpdate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LootResponse:
    entry = await _loot_or_404(db, campaign_id, loot_id)
    await _require_can_modify_ledger(db, campaign_id, current_user, entry.created_by_id)
    await _validate_session_in_campaign(db, campaign_id, data.session_id)
    try:
        updated = await loot_service.update_loot(db, entry, data)
    except loot_service.LootError as exc:
        raise _loot_error(exc) from None
    return await _loot_out(db, updated, current_user)


@router.post("/{campaign_id}/loot/{loot_id}/transfer", response_model=LootResponse)
async def transfer_loot(
    campaign_id: uuid.UUID,
    loot_id: uuid.UUID,
    data: LootTransfer,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LootResponse:
    entry = await _loot_or_404(db, campaign_id, loot_id)
    await _require_can_modify_ledger(db, campaign_id, current_user, entry.created_by_id)
    await _validate_session_in_campaign(db, campaign_id, data.session_id)
    try:
        updated = await loot_service.transfer_loot(
            db, entry, data, actor_id=current_user.id
        )
    except loot_service.LootError as exc:
        raise _loot_error(exc) from None
    return await _loot_out(db, updated, current_user)


@router.delete("/{campaign_id}/loot/{loot_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_loot(
    campaign_id: uuid.UUID,
    loot_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    entry = await _loot_or_404(db, campaign_id, loot_id)
    await _require_can_modify_ledger(db, campaign_id, current_user, entry.created_by_id)
    await loot_service.soft_delete_loot(db, entry)


@router.post("/{campaign_id}/loot/{loot_id}/restore", response_model=LootResponse)
async def restore_loot(
    campaign_id: uuid.UUID,
    loot_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LootResponse:
    """The undo of removing a line (D12): whoever may remove it."""
    entry = await _loot_or_404(db, campaign_id, loot_id, deleted=True)
    await _require_can_modify_ledger(db, campaign_id, current_user, entry.created_by_id)
    return await _loot_out(db, await loot_service.restore_loot(db, entry), current_user)


@router.get("/{campaign_id}/loot/{loot_id}/custody", response_model=list[CustodyOut])
async def list_loot_custody(
    campaign_id: uuid.UUID,
    loot_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[CustodyOut]:
    """ "Who has had it" (IS-121), oldest first."""
    await _loot_or_404(db, campaign_id, loot_id)
    rows = await loot_service.custody_for(
        db, campaign_id, current_user.id, loot_entry_id=loot_id
    )
    return [CustodyOut.model_validate(r) for r in rows]


@router.post(
    "/{campaign_id}/loot/{loot_id}/custody",
    response_model=CustodyOut,
    status_code=status.HTTP_201_CREATED,
)
async def record_loot_custody(
    campaign_id: uuid.UUID,
    loot_id: uuid.UUID,
    data: CustodyIn,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CustodyOut:
    """A GM records something that happened to an item: taken, sold, lost."""
    entry = await _loot_or_404(db, campaign_id, loot_id)
    await _validate_session_in_campaign(db, campaign_id, data.session_id)
    try:
        row = await loot_service.record_custody(
            db, entry, data, actor_id=current_user.id
        )
    except loot_service.LootError as exc:
        raise _loot_error(exc) from None
    rows = await loot_service.custody_for(
        db, campaign_id, current_user.id, loot_entry_id=loot_id
    )
    return CustodyOut.model_validate(next(r for r in rows if r["id"] == row.id))


@router.get("/{campaign_id}/lore/{entry_id}/custody", response_model=list[CustodyOut])
async def list_item_page_custody(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[CustodyOut]:
    """An item page's "Who has had it": its lines' records (IS-121)."""
    reader = await _page_reader(db, campaign_id, current_user.id)
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that page. Check the link and try again.",
        )
    if not wiki_audience.can_see_page(reader.viewer, entry):
        raise _not_shared()
    rows = await loot_service.custody_for(
        db, campaign_id, current_user.id, lore_entry_id=entry_id
    )
    return [CustodyOut.model_validate(r) for r in rows]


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
            detail="Quest Board can't find that name. Check the link and try again.",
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
            detail="Quest Board can't find that page. Check the link and try again.",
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


# ── XP ──


async def _xp_or_404(db, campaign_id, xp_id, *, deleted: bool = False):
    award = await loot_service.get_xp(db, xp_id)
    if (
        award is None
        or award.campaign_id != campaign_id
        or (award.deleted_at is not None) != deleted
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that XP award. Check the link and try again.",
        )
    return award


@router.get("/{campaign_id}/xp", response_model=list[XpResponse])
async def list_xp(
    campaign_id: uuid.UUID,
    _user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[XpResponse]:
    awards = await loot_service.list_xp(db, campaign_id)
    return [XpResponse.model_validate(a) for a in awards]


@router.post(
    "/{campaign_id}/xp",
    response_model=XpResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_xp(
    campaign_id: uuid.UUID,
    data: XpCreate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> XpResponse:
    """Award XP: the GMs' alone (D241), whatever ``players_can_add_loot``
    says. That setting covers items and gold only; so do removing and
    restoring an award."""
    await _validate_session_in_campaign(db, campaign_id, data.session_id)
    try:
        award = await loot_service.create_xp(db, campaign_id, current_user, data)
    except loot_service.LootError as exc:
        raise _loot_error(exc) from None
    return XpResponse.model_validate(award)


@router.delete("/{campaign_id}/xp/{xp_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_xp(
    campaign_id: uuid.UUID,
    xp_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    award = await _xp_or_404(db, campaign_id, xp_id)
    await loot_service.delete_xp(db, award)


@router.post("/{campaign_id}/xp/{xp_id}/restore", response_model=XpResponse)
async def restore_xp(
    campaign_id: uuid.UUID,
    xp_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> XpResponse:
    """The undo of removing an award (D12)."""
    award = await _xp_or_404(db, campaign_id, xp_id, deleted=True)
    return XpResponse.model_validate(await loot_service.restore_xp(db, award))


# ── Gold ──


async def _gold_or_404(db, campaign_id, gold_id, *, deleted: bool = False):
    entry = await loot_service.get_gold(db, gold_id)
    if (
        entry is None
        or entry.campaign_id != campaign_id
        or (entry.deleted_at is not None) != deleted
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that gold entry. Check the link and try again.",
        )
    return entry


@router.get("/{campaign_id}/gold", response_model=list[GoldResponse])
async def list_gold(
    campaign_id: uuid.UUID,
    _user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[GoldResponse]:
    entries = await loot_service.list_gold(db, campaign_id)
    return [GoldResponse.model_validate(e) for e in entries]


@router.post(
    "/{campaign_id}/gold",
    response_model=GoldResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_gold(
    campaign_id: uuid.UUID,
    data: GoldCreate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> GoldResponse:
    await _require_can_add_ledger(db, campaign_id, current_user)
    await _validate_session_in_campaign(db, campaign_id, data.session_id)
    try:
        entry = await loot_service.create_gold(db, campaign_id, current_user, data)
    except loot_service.LootError as exc:
        raise _loot_error(exc) from None
    return GoldResponse.model_validate(entry)


@router.delete("/{campaign_id}/gold/{gold_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_gold(
    campaign_id: uuid.UUID,
    gold_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    entry = await _gold_or_404(db, campaign_id, gold_id)
    await _require_can_modify_ledger(db, campaign_id, current_user, entry.created_by_id)
    await loot_service.delete_gold(db, entry)


@router.post("/{campaign_id}/gold/{gold_id}/restore", response_model=GoldResponse)
async def restore_gold(
    campaign_id: uuid.UUID,
    gold_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> GoldResponse:
    """The undo of removing a movement (D12)."""
    entry = await _gold_or_404(db, campaign_id, gold_id, deleted=True)
    await _require_can_modify_ledger(db, campaign_id, current_user, entry.created_by_id)
    return GoldResponse.model_validate(await loot_service.restore_gold(db, entry))


# ── Combined totals ──


@router.get("/{campaign_id}/loot-totals", response_model=LedgerTotals)
async def get_ledger_totals(
    campaign_id: uuid.UUID,
    _user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LedgerTotals:
    totals = await loot_service.compute_totals(db, campaign_id)
    return LedgerTotals.model_validate(totals)


# ── GM Workbench generation history (#138) ─────────────────────────────────────
#
# The persistence + async-status layer the GM Workbench polls. Workbench tools
# (#136) write generation runs here (pending → ready/failed); this router exposes
# the history surface: list/filter, and delete with an undo. What keeps a run
# from the daily sweep is a prep sheet (D39); History's old pin/unpin is gone
# (P12). All GM-only and campaign-scoped; a result that belongs to another
# campaign 404s rather than leaking across campaigns.


# ``GenerationResultResponse`` lives in ``app.schemas.prep`` since lane 6, which
# reads the same rows as a sheet's History section.


async def _get_owned_generation_result(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    result_id: uuid.UUID,
    *,
    include_deleted: bool = False,
):
    """Fetch a generation result, 404ing unless it belongs to *campaign_id*
    (and, unless *include_deleted*, hasn't been deleted from History)."""
    from app.services import generation_result_service

    result = await generation_result_service.get_result(db, result_id)
    if (
        result is None
        or result.campaign_id != campaign_id
        or (result.deleted_at is not None and not include_deleted)
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quest Board can't find that result. Check the link and try again.",
        )
    return result


async def _history_row(db: AsyncSession, result) -> GenerationResultResponse:
    from app.services import history_service

    (view,) = await history_service.run_views(db, [result])
    return GenerationResultResponse(**view)


@router.get(
    "/{campaign_id}/workbench/history",
    response_model=list[GenerationResultResponse],
)
async def list_workbench_history(
    campaign_id: uuid.UUID,
    tool_id: list[str] | None = Query(default=None),
    session_id: uuid.UUID | None = Query(default=None),
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[GenerationResultResponse]:
    """History, newest first. ``tool_id`` may repeat (History's groups,
    PR-149); ``session_id`` narrows to one session's runs. Each row says where
    the run lives and when it clears (PR-150)."""
    from app.services import generation_result_service, history_service

    rows = await generation_result_service.list_results(
        db, campaign_id, tool_id=tool_id, session_id=session_id
    )
    return [
        GenerationResultResponse(**view)
        for view in await history_service.run_views(db, rows)
    ]


@router.get(
    "/{campaign_id}/workbench/history/{result_id}",
    response_model=GenerationResultResponse,
)
async def get_workbench_result(
    campaign_id: uuid.UUID,
    result_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> GenerationResultResponse:
    """Fetch one generation result (GM only), 404 unless it belongs to the campaign.

    The polling primitive for async tools (#158): the frontend POSTs a tool,
    gets a ``pending`` row, then polls this until it flips to ``ready``/``failed``.
    """
    result = await _get_owned_generation_result(db, campaign_id, result_id)
    return await _history_row(db, result)


@router.delete(
    "/{campaign_id}/workbench/history/{result_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_workbench_result(
    campaign_id: uuid.UUID,
    result_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Delete from History (IS-344): soft, with ``…/restore`` as its undo; the
    sweep purges it a day later. A run a prep sheet keeps (an item, For later,
    or its plan) is removed from the sheet instead: 409."""
    from app.services import generation_result_service, history_service

    result = await _get_owned_generation_result(db, campaign_id, result_id)
    if await history_service.is_kept(db, result):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This is kept in a prep sheet. Remove it from the sheet instead.",
        )
    await generation_result_service.soft_delete(db, result)


@router.post(
    "/{campaign_id}/workbench/history/{result_id}/restore",
    response_model=GenerationResultResponse,
)
async def restore_workbench_result(
    campaign_id: uuid.UUID,
    result_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> GenerationResultResponse:
    """Delete's undo, within the day before the sweep purges it."""
    from app.services import generation_result_service

    result = await _get_owned_generation_result(
        db, campaign_id, result_id, include_deleted=True
    )
    await generation_result_service.restore(db, result)
    return await _history_row(db, result)


# ── GM Workbench generation endpoint (#136) ────────────────────────────────────
#
# The single generalized entry point for every workbench tool. The tool is
# resolved from the registry by `tool_id`; the endpoint never grows a branch per
# tool — adding a tool is a registry entry (see services/generation_service.py).
# Declared AFTER the literal `/workbench/history…` routes so those win their
# exact paths (route-ordering convention).


def _format_param_errors(exc) -> str:
    """Render a Pydantic ValidationError into a compact human-readable detail."""
    parts = []
    for err in exc.errors():
        loc = ".".join(str(item) for item in err.get("loc", ())) or "body"
        parts.append(f"{loc}: {err.get('msg', 'invalid')}")
    return "; ".join(parts) or "Invalid parameters."


@router.post(
    "/{campaign_id}/workbench/{tool_id}/generate",
    response_model=GenerationResultResponse,
)
async def run_workbench_tool(
    campaign_id: uuid.UUID,
    tool_id: str,
    params: dict | None = Body(default=None),
    session_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> GenerationResultResponse:
    """Run a GM Workbench tool (GM only).

    Validates the body against the tool's ``input_model`` (422 on failure; 404
    for an unknown ``tool_id``). Sync-allowed tools run inline and return a
    ``ready`` (or ``failed``) GenerationResult; async tools return a ``pending``
    result and enqueue a Celery task, which the frontend polls for via
    ``GET …/workbench/history``. ``session_id`` is optional metadata linking the
    run to a session — it must belong to this campaign when supplied.
    """
    from pydantic import ValidationError

    from app.services import (
        generation_result_service,
        generation_service,
        settings_service,
    )

    tool = generation_service.get_tool(tool_id)
    if tool is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Quest Board has no workbench tool “{tool_id}”.",
        )

    try:
        validated = tool.input_model(**(params or {}))
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=_format_param_errors(exc),
        )
    tool_params = validated.model_dump()

    if session_id is not None:
        session = await db.get(Session, session_id)
        if session is None or session.campaign_id != campaign_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Quest Board can't find that session in this campaign.",
            )

    llm_cfg = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    if llm_cfg is None and tool.needs_llm:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No LLM endpoint is set. An admin sets one in Admin → Bot Settings.",
        )

    if tool.sync_allowed:
        # Fast, small-JSON tools run inline: create the row, execute, then flip
        # it to ready/failed. The transient pending state is never observed.
        campaign = await generation_service.load_campaign(db, campaign_id)
        row = await generation_result_service.run_and_record(
            db,
            campaign=campaign,
            tool=tool,
            params=tool_params,
            llm_cfg=llm_cfg,
            session_id=session_id,
            created_by=user.id,
        )
        return GenerationResultResponse.model_validate(row)

    # Async tools are queued; the frontend polls the history surface.
    row = await generation_result_service.create_result(
        db,
        campaign_id=campaign_id,
        tool_id=tool_id,
        params=tool_params,
        session_id=session_id,
        created_by=user.id,
    )
    from app.tasks.reminder_tasks import run_workbench_generation

    try:
        await enqueue(run_workbench_generation, str(row.id))
    except Exception as exc:
        # Nobody will ever run it: say so now, not when the clean-up finds it.
        detail = "Quest Board couldn't start this. Try again in a minute."
        await generation_result_service.mark_failed(db, row.id, error=detail)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail
        ) from exc
    return GenerationResultResponse.model_validate(row)


# ── Prefetch draw pool for "instant" tools (#155) ──────────────────────────────


class WorkbenchDrawResponse(BaseModel):
    item: dict | None
    cached: bool
    # The one-item run the drawn item is (#693, lane 6), so it can be inserted
    # into a sheet, pinned and found in History. Null when nothing was drawn.
    result_id: uuid.UUID | None = None


def _require_prefetchable_tool(tool_id: str):
    """Resolve a prefetchable+poolable tool or 404."""
    from app.services import generation_service

    tool = generation_service.get_tool(tool_id)
    if tool is None or not tool.prefetchable or not tool.pool_field:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"The tool “{tool_id}” has nothing to draw from.",
        )
    return tool


@router.post(
    "/{campaign_id}/workbench/{tool_id}/prefetch",
    status_code=status.HTTP_202_ACCEPTED,
)
async def trigger_workbench_prefetch(
    campaign_id: uuid.UUID,
    tool_id: str,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Warm the draw pool for a prefetchable workbench tool in the background (GM only)."""
    from app.services import settings_service

    _require_prefetchable_tool(tool_id)
    llm_cfg = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    if llm_cfg is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No LLM endpoint is set. An admin sets one in Admin → Bot Settings.",
        )
    from app.tasks.planning_tasks import prefetch_workbench_pool

    await enqueue(prefetch_workbench_pool, str(campaign_id), tool_id)
    return {"detail": "Pool warm-up queued."}


@router.post(
    "/{campaign_id}/workbench/{tool_id}/draw",
    response_model=WorkbenchDrawResponse,
)
async def draw_workbench_item(
    campaign_id: uuid.UUID,
    tool_id: str,
    session_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> WorkbenchDrawResponse:
    """Draw one pre-generated item from a prefetchable tool's pool (GM only, #155).

    Pops the next buffered item with no LLM wait; when the pool runs low it
    queues a background refill. If the pool is cold, it generates a batch inline,
    returns one, buffers the rest, and kicks off a refill.

    Every draw leaves a one-item run (#693, lane 6), with no tokens spent, named
    by ``result_id``; ``session_id`` is the sheet it was drawn for. A cold draw's
    batch stays recorded too, as the run that spent the tokens.
    """
    from app.models.generation_result import GENERATION_STATUS_READY
    from app.services import (
        generation_result_service,
        generation_service,
        settings_service,
        workbench_pool_service,
    )
    from app.tasks.planning_tasks import prefetch_workbench_pool

    tool = _require_prefetchable_tool(tool_id)
    session_id = await _run_session_or_404(db, campaign_id, session_id)
    cid = str(campaign_id)

    async def _served(drawn: dict) -> uuid.UUID:
        row = await generation_result_service.create_result(
            db,
            campaign_id=campaign_id,
            tool_id=tool_id,
            params=tool.input_model(count=1).model_dump()
            if "count" in tool.input_model.model_fields
            else {},
            status=GENERATION_STATUS_READY,
            output={tool.pool_field: [drawn]},
            session_id=session_id,
            created_by=user.id,
        )
        return row.id

    campaign = await generation_service.load_campaign(db, campaign_id)
    pool = workbench_pool_service.pool_owner(campaign)
    item = await workbench_pool_service.draw_from_pool(pool, tool_id)
    if item is not None:
        try:
            result_id = await _served(item)
        except Exception:
            # Paid for, and nobody got it.
            await workbench_pool_service.put_back(pool, tool_id, item)
            raise
        remaining = await workbench_pool_service.pool_size(pool, tool_id)
        if remaining <= workbench_pool_service.REFILL_THRESHOLD:
            await enqueue(prefetch_workbench_pool, cid, tool_id)
        return WorkbenchDrawResponse(item=item, cached=True, result_id=result_id)

    # Cold pool — generate a batch inline, return one, buffer the rest, refill.
    llm_cfg = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    if llm_cfg is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No LLM endpoint is set. An admin sets one in Admin → Bot Settings.",
        )
    params = tool.input_model().model_dump()
    # Recorded like every other inline tool run (#288). A cold-pool draw
    # generates a whole batch and buffers the remainder in Redis; without this
    # the batch — and its token cost — never appeared in Workbench history.
    row = await generation_result_service.run_and_record(
        db,
        campaign=campaign,
        tool=tool,
        params=params,
        llm_cfg=llm_cfg,
        created_by=user.id,
    )
    if row.status != GENERATION_STATUS_READY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(row.error or "Generation failed.")[:200],
        )
    items = (row.output or {}).get(tool.pool_field) or []
    if not items:
        return WorkbenchDrawResponse(item=None, cached=False)
    if len(items) > 1:
        await workbench_pool_service.fill_pool(pool, tool_id, items[1:])
    await enqueue(prefetch_workbench_pool, cid, tool_id)
    return WorkbenchDrawResponse(
        item=items[0], cached=False, result_id=await _served(items[0])
    )


# ── Per-campaign AI providers (bring your own) ────────────────────────────────
#
# One instance, several groups, each able to bring their own API key and pay
# their own transcription and summarisation bill (#128). These endpoints manage
# one campaign's overrides; the *resolution* of campaign-vs-instance lives in
# ``settings_service``, once per side, and nothing here re-implements it.
#
# Three things are load-bearing about this surface and easy to get wrong:
#
# 1. **The admin still holds the switch.** Every route below refuses with 403
#    when ``allow_campaign_ai_overrides`` is off, including the read. A GM
#    cannot make this instance call an arbitrary host because they found the
#    URL of an endpoint.
# 2. **A key goes in and never comes out.** The response carries
#    ``*_api_key_set`` booleans and no ciphertext, no plaintext, no prefix, no
#    length. Blank on write preserves what is stored; clearing is an explicit
#    flag, because "I did not retype my key" and "delete my key" must not be
#    the same request.
# 3. **URLs go through the same SSRF policy as the instance's**, with the same
#    internal-host allowance. That guard is the reason this feature can be
#    handed to a non-admin at all.


class CampaignAiSettingsRequest(BaseModel):
    """A whole-form PUT of one campaign's AI overrides.

    The endpoint URLs, models, providers and window are **replaced** by what is
    sent — deliberately unlike the admin bot-settings endpoint, where blank
    means "preserve". Here the endpoint URL *is* the on/off switch for its
    side, so blank has to mean "go back to the instance default" or a GM could
    turn an override on and never off.

    The two keys are the exception, and keep the familiar convention: blank
    preserves, and ``clear_llm_key`` / ``clear_asr_key`` delete. A form that
    cannot show you your key cannot ask you to retype it on every save.
    """

    llm_endpoint_url: str = ""
    llm_api_key: str = ""
    clear_llm_key: bool = False
    llm_model: str = ""
    #: "" means sniff it from the URL, exactly as an unset instance provider does.
    llm_provider: str = ""
    #: None or 0 resolves through the same known-model table the instance uses.
    llm_context_tokens: int | None = None

    asr_endpoint_url: str = ""
    asr_api_key: str = ""
    clear_asr_key: bool = False
    asr_provider: str = ""
    asr_model: str = ""


class CampaignAiSettingsResponse(BaseModel):
    """What a GM may see. Never a key, in any form."""

    llm_endpoint_url: str
    llm_api_key_set: bool
    llm_model: str
    llm_provider: str
    llm_provider_choices: list[str]
    llm_context_tokens: int | None
    #: True when this side has no override and the instance's LLM is in use.
    #: The UI says so per side, because "my own LLM, the instance's Whisper" is
    #: an ordinary configuration and a single "using defaults" flag would lie
    #: about half of it.
    llm_using_instance_default: bool

    asr_endpoint_url: str
    asr_api_key_set: bool
    asr_provider: str
    asr_provider_choices: list[str]
    asr_model: str
    asr_using_instance_default: bool

    updated_at: datetime | None

    #: Whether this instance currently allows per-campaign AI overrides.
    #: False here does not mean "nothing is stored" — see #777: a campaign can
    #: have overrides from when the switch was on, and this field is how the
    #: GM's page tells "never set up" apart from "set up, then switched off".
    overrides_allowed: bool


async def _require_campaign_ai_overrides_enabled(db: AsyncSession) -> None:
    """403 unless an admin has turned the feature on for this instance.

    403 rather than 404: the route exists, and telling a GM it does not would
    send them looking for a bug instead of an admin. The detail names what has
    to happen and who has to do it.
    """
    from app.services import settings_service

    if not await settings_service.get_allow_campaign_ai_overrides(db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Per-campaign AI providers are turned off on this instance. An "
                "admin must enable them in Admin → Bot Settings."
            ),
        )


def _campaign_ai_response(row, overrides_allowed: bool) -> CampaignAiSettingsResponse:
    """Build the masked response from a row (or ``None`` for "nothing set")."""
    from app.providers.registry import ASR_PROVIDERS, LLM_PROVIDERS

    llm_url = (getattr(row, "llm_endpoint_url", "") or "") if row else ""
    asr_url = (getattr(row, "asr_endpoint_url", "") or "") if row else ""
    return CampaignAiSettingsResponse(
        llm_endpoint_url=llm_url,
        # The only thing ever said about a key.
        llm_api_key_set=bool(row and (row.llm_api_key or "")),
        llm_model=(getattr(row, "llm_model", "") or "") if row else "",
        llm_provider=(getattr(row, "llm_provider", "") or "") if row else "",
        llm_provider_choices=sorted(LLM_PROVIDERS),
        llm_context_tokens=getattr(row, "llm_context_tokens", None) if row else None,
        llm_using_instance_default=not llm_url.strip(),
        asr_endpoint_url=asr_url,
        asr_api_key_set=bool(row and (row.asr_api_key or "")),
        asr_provider=(getattr(row, "asr_provider", "") or "") if row else "",
        asr_provider_choices=sorted(ASR_PROVIDERS),
        asr_model=(getattr(row, "asr_model", "") or "") if row else "",
        asr_using_instance_default=not asr_url.strip(),
        updated_at=getattr(row, "updated_at", None) if row else None,
        overrides_allowed=overrides_allowed,
    )


def _validated_ai_provider(submitted: str, known: dict, label: str) -> str:
    """Return a provider name from the registry, or "" for "detect from URL".

    Rejected here rather than stored, for the reason the admin endpoint gives:
    ``resolve_llm_provider`` raises on an unknown name at generation time, so a
    typo in a settings form would become every summary failing hours later with
    no obvious cause.
    """
    choice = (submitted or "").strip().lower()
    if not choice:
        return ""
    if choice not in known:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Quest Board doesn't know the {label} provider “{choice}”. Choose one of: {', '.join(sorted(known))}, or leave it blank to detect it from the endpoint URL."
            ),
        )
    return choice


def _validated_ai_url(raw: str, field: str) -> str:
    """Normalise a GM-supplied AI endpoint through the instance's URL policy.

    The same function, the same allowed internal hosts and the same
    private-range rule the admin's own endpoints go through. This is the SSRF
    guard, and it is what makes handing this form to a non-admin defensible:
    without it, "endpoint URL" is a free request to any address the container
    can route to.
    """
    from app.services import settings_service
    from app.services.url_policy_service import normalize_service_url

    value = (raw or "").strip()
    if not value:
        return ""
    try:
        return normalize_service_url(
            value,
            allowed_internal_hosts=settings_service.allowed_ai_internal_hosts(),
            allow_private_ip_targets=settings_service.settings.allow_private_service_urls,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{field}: {exc}",
        )


@router.get("/{campaign_id}/ai-settings", response_model=CampaignAiSettingsResponse)
async def get_campaign_ai_settings(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CampaignAiSettingsResponse:
    """Return this campaign's AI provider overrides (GM only, #128).

    A campaign that has never set any gets the same shape with everything blank
    and both ``*_using_instance_default`` true, rather than a 404 — "no
    overrides" is a state, not a missing resource, and the form has to render
    either way.

    Unlike the write endpoints, this one answers even while the instance
    switch is off (#777, by owner decision): a GM who set up per-campaign AI
    before an admin turned the feature off still needs to see what is stored,
    and the page needs ``overrides_allowed`` to tell "never set up" apart from
    "set up, then switched off" — a distinction the response shape (blank
    fields either way) cannot make on its own. The response never contains a
    key, so there is nothing here a switched-off instance needed to hide.
    """
    from app.services import campaign_ai_service, settings_service

    overrides_allowed = await settings_service.get_allow_campaign_ai_overrides(db)
    row = await campaign_ai_service.get_row(db, campaign_id)
    return _campaign_ai_response(row, overrides_allowed)


@router.put("/{campaign_id}/ai-settings", response_model=CampaignAiSettingsResponse)
async def set_campaign_ai_settings(
    campaign_id: uuid.UUID,
    data: CampaignAiSettingsRequest,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CampaignAiSettingsResponse:
    """Replace this campaign's AI provider overrides (GM only, #128).

    Both sides are written every time, independently: clearing the LLM endpoint
    returns *that* side to the instance default and leaves the ASR side alone.
    Keys are encrypted before they reach the row and are never logged — the
    audit entry records that the settings changed, not what they changed to.
    """
    await _require_campaign_ai_overrides_enabled(db)

    from app.services import audit_service, campaign_ai_service
    from app.services.url_policy_service import same_service_address
    from app.providers.registry import ASR_PROVIDERS, LLM_PROVIDERS

    llm_url = _validated_ai_url(data.llm_endpoint_url, "LLM endpoint URL")
    asr_url = _validated_ai_url(data.asr_endpoint_url, "Transcription endpoint URL")
    llm_provider = _validated_ai_provider(data.llm_provider, LLM_PROVIDERS, "LLM")
    asr_provider = _validated_ai_provider(data.asr_provider, ASR_PROVIDERS, "ASR")
    asr_model = (data.asr_model or "").strip()

    # The same 400 an admin gets for the same mistake, from the same rule
    # (#128). Caught at save time rather than at transcription time: the
    # alternative is a form that saves happily and a session, recorded hours
    # later, that fails in a worker nobody is watching — by which point the
    # recording exists and the evening is over. Imported from the admin router
    # rather than restated, because two copies of "which model does this
    # gateway serve" is how they stop agreeing.
    from app.routers.users import _reject_unusable_asr_model

    _reject_unusable_asr_model(asr_url, asr_provider, asr_model)

    existing = await campaign_ai_service.get_row(db, campaign_id)

    def _resolve_key(side: str, submitted: str, clear: bool, url: str) -> str | None:
        """Blank preserves, ``clear`` deletes, anything else replaces.

        A blank key is only preserved while the address is the one it was
        entered for: a key belongs to its provider.
        """
        if clear:
            return None
        if submitted:
            return campaign_ai_service.encode_api_key(submitted)
        stored_url = getattr(existing, f"{side}_endpoint_url", None)
        if not same_service_address(url, stored_url):
            return None
        return getattr(existing, f"{side}_api_key", None)

    row = await campaign_ai_service.upsert_row(
        db,
        campaign_id,
        updated_by_id=current_user.id,
        values={
            "llm_endpoint_url": llm_url or None,
            "llm_api_key": _resolve_key(
                "llm", data.llm_api_key, data.clear_llm_key, llm_url
            ),
            "llm_model": (data.llm_model or "").strip() or None,
            "llm_provider": llm_provider or None,
            # 0 and None both mean "resolve it from the model", which is what
            # the instance setting means too — see resolve_context_tokens.
            "llm_context_tokens": (
                max(0, int(data.llm_context_tokens))
                if data.llm_context_tokens
                else None
            ),
            "asr_endpoint_url": asr_url or None,
            "asr_api_key": _resolve_key(
                "asr", data.asr_api_key, data.clear_asr_key, asr_url
            ),
            "asr_provider": asr_provider or None,
            "asr_model": asr_model or None,
        },
    )

    # No endpoint, no provider, no key — nothing here is a value worth leaking
    # into an audit trail that admins can read across campaigns.
    await audit_service.log_event(
        db,
        event="campaign.ai_settings.updated",
        description="Campaign AI provider settings updated",
        actor_id=current_user.id,
        campaign_id=campaign_id,
    )
    await db.commit()
    # Always True here: the guard above already raised if it were not.
    return _campaign_ai_response(row, overrides_allowed=True)


@router.delete("/{campaign_id}/ai-settings", status_code=status.HTTP_204_NO_CONTENT)
async def delete_campaign_ai_settings(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Remove this campaign's overrides entirely, both sides (GM only, #128).

    Distinct from clearing the fields one at a time: this deletes the row, so
    the stored keys go with it. That is the action a GM wants when they are
    leaving a provider, and it is idempotent — deleting nothing succeeds.
    """
    await _require_campaign_ai_overrides_enabled(db)

    from app.services import audit_service, campaign_ai_service

    existed = await campaign_ai_service.delete_row(db, campaign_id)
    if existed:
        await audit_service.log_event(
            db,
            event="campaign.ai_settings.deleted",
            description="Campaign AI provider settings removed",
            actor_id=current_user.id,
            campaign_id=campaign_id,
        )
        await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _require_campaign_side_override(db: AsyncSession, campaign_id, side: str):
    """400 unless this campaign actually overrides *side*.

    The Test buttons probe the campaign's **own** endpoint and only ever that.
    Falling back to the instance's would put its reachability, its latency and —
    through a transport error string — its URL in front of a non-admin who has
    no business with any of it. It would also make the button mean two
    different things depending on state, which is the worst property a
    diagnostic can have.
    """
    from app.services import campaign_ai_service

    row = await campaign_ai_service.get_row(db, campaign_id)
    if row is None or not (getattr(row, f"{side}_endpoint_url", "") or "").strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "This campaign has no endpoint of its own, and it uses the "
                "instance default. An admin can test the endpoint in Admin → Bot Settings."
            ),
        )
    return row


@router.post("/{campaign_id}/ai-settings/test-llm", response_model=dict)
@limiter.limit("10/minute")
async def test_campaign_llm(
    request: Request,
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Probe this campaign's own LLM endpoint (GM only, #128).

    The same probe the admin button makes — ``audio_service.test_llm`` against
    a resolved config, through the real adapter and the real concurrency slot —
    so it reports on the request generation would actually make. Capability
    gaps come back on the failure path too, because a wrongly-guessed provider
    is a plausible reason for the failure and hiding the gaps would hide the
    likeliest explanation (#358).
    """
    await _require_campaign_ai_overrides_enabled(db)
    await _require_campaign_side_override(db, campaign_id, "llm")

    import time

    from app.services import settings_service
    from app.services.audio_service import test_llm
    from app.services.capability_service import describe_llm

    llm = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    if llm is None:
        return {
            "ok": False,
            "error": "This campaign's LLM endpoint was rejected — check the URL.",
            "gaps": [],
        }

    declared = await describe_llm(db, campaign_id=campaign_id)
    capabilities = {
        "provider": declared.get("provider"),
        "provider_pinned": declared.get("provider_pinned"),
        "gaps": declared.get("gaps", []),
    }

    start = time.monotonic()
    try:
        response = await test_llm(llm)
        return {
            "ok": True,
            "response": (response or "").strip()[:200],
            "elapsed_ms": int((time.monotonic() - start) * 1000),
            **capabilities,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300], **capabilities}


@router.post("/{campaign_id}/ai-settings/test-asr", response_model=dict)
@limiter.limit("10/minute")
async def test_campaign_asr(
    request: Request,
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Probe this campaign's own transcription endpoint (GM only, #128).

    One second of silence through the configured adapter — the same
    ``ai_probe_service.probe_asr`` the admin button uses, so the two cannot
    drift into testing different things.
    """
    await _require_campaign_ai_overrides_enabled(db)
    await _require_campaign_side_override(db, campaign_id, "asr")

    from app.services import settings_service
    from app.services.ai_probe_service import probe_asr
    from app.services.capability_service import describe_asr

    whisper = await settings_service.get_whisper_config(db, campaign_id=campaign_id)
    if whisper is None:
        return {
            "ok": False,
            "error": (
                "This campaign's transcription endpoint was rejected — check "
                "the URL."
            ),
            "gaps": [],
        }

    declared = await describe_asr(db, campaign_id=campaign_id)
    capabilities = {
        "provider": declared.get("provider"),
        "gaps": declared.get("gaps", []),
    }
    return {**await probe_asr(whisper), **capabilities}
