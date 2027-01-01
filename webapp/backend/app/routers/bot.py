"""Bot API routes — authenticated via X-Bot-Key header.

All endpoints in this router are intended for use by the Discord bot
(``bot/``).  They accept the shared API key in the
X-Bot-Key header instead of the user-session cookie.
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import ai_use, usage_service
from app.enqueue import enqueue
from app.auth.dependencies import require_bot_auth
from app.database import get_db
from app.limiter import get_discord_sender_key, limiter
from app.pagination import Pagination, pagination
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.platform_link import PlatformLink, PlatformType
from app.models.plot_thread import QuestStatus
from app.models.safety import SAFETY_CONCERN
from app.models.session import Session, SessionStatus
from app.models.session_attendance import RsvpStatus
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.schemas.safety import SAFETY_SUBMISSION_TEXT_MAX, SafetySubmissionSent
from app.services import (
    campaign_access,
    campaign_service,
    recording_runs,
    reprocess_service,
    room_recording,
    attendance_service,
    discord_delivery_service,
    game_system_service,
    notification_settings_service,
    quest_service,
    safety_service,
    session_service,
    shelf_service,
    wiki_links,
)
from app.services.discord_summary import (
    summary_cleared_for_discord,
    summary_cleared_for_discord_sql,
)
from app.version import APP_VERSION, BOT_CONTRACT_VERSION
from app.services.session_label import display_title

logger = logging.getLogger(__name__)

router = APIRouter()

# How many wiki entries /ask loads before ranking them against the question.
# Deliberately far above the number that reaches the prompt: relevance ranking
# needs candidates to choose from, but an unbounded read of a campaign wiki to
# build a single prompt is what #340 is about.
_ASK_LORE_FETCH_LIMIT = 500


# ── Response schemas ──────────────────────────────────────────────────────────


class UpcomingSessionItem(BaseModel):
    session_id: uuid.UUID
    campaign_id: uuid.UUID
    campaign_name: str
    title: str | None
    confirmed_time: datetime
    webhook_url: str | None

    model_config = {"from_attributes": True}


class LinkedUserItem(BaseModel):
    user_id: uuid.UUID
    display_name: str
    discord_user_id: str

    model_config = {"from_attributes": True}


class BotVoteRequest(BaseModel):
    discord_user_id: str
    availability: str  # "yes" | "maybe" | "no"


class BotAttendanceRequest(BaseModel):
    """✅/❌ (as always) or ❔ (EX-023, D50): at least one of the two is sent.

    Both are the player's RSVP: ``attended`` is what a ✅ or ❌ has always been
    sent as, and ``rsvp`` adds "maybe". Neither says who turned up; see
    ``attendance_service.set_rsvp_from_reaction``.
    """

    attended: bool | None = None
    rsvp: Literal["yes", "maybe", "no"] | None = None


async def _get_verified_discord_link(
    db: AsyncSession,
    discord_user_id: str,
) -> PlatformLink | None:
    """Return a verified Discord platform link, or None if unavailable."""
    return await db.scalar(
        select(PlatformLink).where(
            PlatformLink.platform == PlatformType.discord,
            PlatformLink.platform_user_id == discord_user_id,
            PlatformLink.verified_at.is_not(None),
        )
    )


async def _is_member(
    db: AsyncSession, campaign_id: uuid.UUID, user_id: uuid.UUID
) -> bool:
    return (
        await db.scalar(
            select(CampaignMember.user_id).where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.user_id == user_id,
            )
        )
        is not None
    )


async def _live_session(
    db: AsyncSession, session_id: uuid.UUID, *, check: bool = True
) -> Session | None:
    """The session, or None when there is none or its campaign is in the trash.
    With *check*, refuses a change to a read-only campaign.

    The bot has no session cookie, so ``_reject_if_trashed`` never sees it. Every
    route here that takes a session id reads it through this (#1592), except the
    two that must not lose what the bot hands them: ``bot_upload_audio`` and
    ``bot_set_summary_message_id``.
    """
    session = await db.get(Session, session_id)
    if session is None:
        return None
    campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
    if campaign is None:
        return None
    if check:
        campaign_access.check(campaign)
    return session


async def _session_for_member(
    db: AsyncSession, session_id: uuid.UUID, user_id: uuid.UUID
) -> Session:
    """The session, for a person in its campaign: 404, or 403 for anyone else.

    A linked account says who someone is, not which campaigns they are in. A
    channel can hold people from outside the campaign, so everything the bot
    writes for a person goes through this (#1616).
    """
    session = await _live_session(db, session_id, check=False)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that session. Check the link and try again.",
        )
    if not await _is_member(db, session.campaign_id, user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You aren't a member of that campaign.",
        )
    await campaign_access.check_id(db, session.campaign_id)
    return session


def _rsvps_closed_detail(session: Session) -> str:
    """Why a reaction can't be an RSVP now, for the player to read."""
    if session.status == SessionStatus.cancelled:
        return "The GM canceled this session, so RSVPs are closed."
    if session.status == SessionStatus.proposed:
        return "This session has no confirmed time yet, so RSVPs aren't open."
    return "RSVPs on this session are closed."


async def _resolve_guild_campaign(
    db: AsyncSession,
    guild_id: str,
    *,
    channel_id: str | None = None,
    campaign_id: uuid.UUID | None = None,
) -> Campaign | None:
    """Which campaign a guild-scoped command means, in a server that may bind
    more than one (O9, #736).

    Returns ``None`` when no campaign names this guild at all — every caller
    already has its own way of saying that ("no campaign is linked here"), so
    this leaves it alone rather than inventing a shared one. Otherwise:

    1. an explicit *campaign_id* wins, when it names one of this guild's own
       campaigns (a stale one falls through to the rules below rather than
       404ing — that reads as "ambiguous", not as an outage);
    2. a guild with exactly one campaign always means it;
    3. *channel_id* — the channel the command was typed in — narrows it to
       the campaign whose notification channel that is;
    4. failing all of that, the request is genuinely ambiguous: a 409 the bot
       turns into "Which campaign?", with autocomplete from
       ``GET /bot/guilds/{id}/campaigns``.
    """
    campaigns = (
        (
            await db.execute(
                select(Campaign).where(
                    Campaign.guild_id == guild_id,
                    Campaign.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    if not campaigns:
        return None
    if campaign_id is not None:
        for c in campaigns:
            if c.id == campaign_id:
                campaign_access.check(c)
                return c
    if len(campaigns) == 1:
        campaign_access.check(campaigns[0])
        return campaigns[0]
    if channel_id:
        for c in campaigns:
            if c.notification_channel_id == channel_id:
                campaign_access.check(c)
                return c
    names = ", ".join(sorted(c.name for c in campaigns))
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=f"This server holds more than one campaign: {names}. Say which one.",
    )


def _voting_closed_detail(session: Session) -> str:
    """Say why a Discord vote was refused, in a sentence the bot can post (#371).

    The bot shows this to the reacting player verbatim, so it names the outcome
    rather than the rule. The time is written out in UTC rather than as a
    Discord ``<t:…>`` timestamp — which would localise per viewer — because
    this crosses the API as a plain ``detail`` string and parsing a sentence
    back into an epoch at the bot would be worse than a slightly less friendly
    clock.
    """
    if session.status == SessionStatus.cancelled:
        return "Voting is closed. The GM canceled this session."
    if session.confirmed_time:
        when = session.confirmed_time.strftime("%d %b %Y at %H:%M UTC")
        return f"Voting is closed. This session is confirmed for {when}."
    return "Voting on this session is closed."


async def _get_guild_owned_session(
    db: AsyncSession,
    session_id: uuid.UUID,
    guild_id: str,
    *,
    even_in_trash: bool = False,
) -> Session:
    """Load a session and require its campaign to be bound to *guild_id*.

    A session owned by another guild raises the same 404 as a session that does
    not exist — the caller must not be able to probe for foreign session IDs. So
    does one whose campaign is in the trash, unless *even_in_trash*.
    """
    session = await db.get(Session, session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that session. Check the link and try again.",
        )

    campaign = await db.get(Campaign, session.campaign_id)
    if (
        campaign is None
        or campaign.guild_id != guild_id
        or (campaign.deleted_at is not None and not even_in_trash)
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that session. Check the link and try again.",
        )
    return session


# ── Endpoints ─────────────────────────────────────────────────────────────────


class BotMetaResponse(BaseModel):
    app_version: str
    bot_contract_version: int


@router.get("/bot/meta", response_model=BotMetaResponse)
async def bot_meta(
    _: None = Depends(require_bot_auth),
) -> BotMetaResponse:
    """Return the backend version and bot API contract version.

    The bot calls this once at startup to verify it is compatible with the
    backend it is talking to (see the version handshake in the bot's main.py).
    """
    return BotMetaResponse(
        app_version=APP_VERSION,
        bot_contract_version=BOT_CONTRACT_VERSION,
    )


@router.get("/bot/sessions/upcoming", response_model=list[UpcomingSessionItem])
async def bot_upcoming_sessions(
    response: Response,
    page: Pagination = Depends(pagination),
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[UpcomingSessionItem]:
    """Return confirmed sessions in the next 7 days (paginated).

    The bot uses this to schedule voice-channel joins and post vote messages.
    The default limit of 200 keeps the existing bot client working unchanged.
    """
    now = datetime.now(timezone.utc)
    window_end = now + timedelta(days=7)

    window = (
        Session.status == SessionStatus.confirmed,
        Session.confirmed_time >= now,
        Session.confirmed_time <= window_end,
        Campaign.deleted_at.is_(None),
    )
    total = int(
        await db.scalar(
            select(func.count())
            .select_from(Session)
            .join(Campaign, Campaign.id == Session.campaign_id)
            .where(*window)
        )
        or 0
    )
    response.headers["X-Total-Count"] = str(total)

    rows = await db.execute(
        select(Session, Campaign)
        .join(Campaign, Campaign.id == Session.campaign_id)
        .where(*window)
        .order_by(Session.confirmed_time, Session.id)
        .limit(page.limit)
        .offset(page.offset)
    )

    result = []
    for session, campaign in rows:
        result.append(
            UpcomingSessionItem(
                session_id=session.id,
                campaign_id=campaign.id,
                campaign_name=campaign.name,
                title=display_title(session),
                confirmed_time=session.confirmed_time,
                webhook_url=campaign.discord_webhook_url,
            )
        )
    return result


@router.get(
    "/bot/campaigns/{campaign_id}/linked-users",
    response_model=list[LinkedUserItem],
)
async def bot_linked_users(
    campaign_id: uuid.UUID,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[LinkedUserItem]:
    """Return all campaign members who have a Discord platform link."""
    rows = await db.execute(
        select(User, PlatformLink)
        .join(CampaignMember, CampaignMember.user_id == User.id)
        .join(Campaign, Campaign.id == CampaignMember.campaign_id)
        .join(
            PlatformLink,
            (PlatformLink.user_id == User.id)
            & (PlatformLink.platform == PlatformType.discord)
            & (PlatformLink.verified_at.is_not(None)),
        )
        .where(CampaignMember.campaign_id == campaign_id, Campaign.deleted_at.is_(None))
    )
    return [
        LinkedUserItem(
            user_id=user.id,
            display_name=user.effective_display_name,
            discord_user_id=link.platform_user_id,
        )
        for user, link in rows
    ]


class BotDeliveryStatusRequest(BaseModel):
    """What the bot could (or could not) do with a campaign's channel (#369)."""

    state: Literal["ok", "failing"]
    reason: str | None = None
    channel_id: str | None = None
    event_type: str | None = None
    message: str | None = None


@router.post("/bot/campaigns/{campaign_id}/delivery-status")
@limiter.limit("120/minute")
async def bot_report_delivery_status(
    request: Request,
    campaign_id: uuid.UUID,
    data: BotDeliveryStatusRequest,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Record whether the bot could deliver to this campaign's channel (#369).

    Purely additive — a bot that predates this endpoint simply never calls it —
    so the bot API contract version is unchanged.

    A misconfigured ``notification_channel_id`` used to be invisible: the bot
    logged a warning and moved on, the stream consumer acked the entry as
    delivered, and the GM saw nothing ever again. The bot now posts the outcome
    here whenever it differs from what it last reported, and the campaign page
    renders it.

    An unknown campaign is reported back, not raised: the bot cannot act on that
    answer and a 404 would only make it log a second failure about the first.
    """
    campaign = await discord_delivery_service.record_delivery_status(
        db,
        campaign_id,
        state=data.state,
        reason=data.reason,
        channel_id=data.channel_id,
        event_type=data.event_type,
        message=data.message,
    )
    if campaign is None:
        logger.info(
            "Delivery status reported for unknown campaign %s (state=%s reason=%s)",
            campaign_id,
            data.state,
            data.reason,
        )
        return {"detail": "Campaign not found", "recorded": False}
    return {"detail": "Delivery status recorded", "recorded": True}


class BotDmStatusRequest(BaseModel):
    """What happened to the last DM the bot tried to send someone (#736)."""

    status: Literal["ok", "closed", "no_shared_server"]


@router.post("/bot/users/discord/{discord_user_id}/dm-status")
@limiter.limit("120/minute")
async def bot_report_dm_status(
    request: Request,
    discord_user_id: str,
    data: BotDmStatusRequest,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Record whether Discord let the bot DM this person (lane 10, #736).

    Additive: a new route, so the bot contract version is unchanged.

    ``closed`` — they share a server with the bot but do not accept DMs from
    its members; ``no_shared_server`` — they share none, so no bot can DM
    them; ``ok`` — a DM landed, which clears either. The Notifications page
    reads it and says "Discord couldn't deliver your last message" beside the
    DM column, rather than leaving a switch on that Discord is refusing; and a
    GM whose DMs are refused no longer counts as reachable, so the GM's
    warnings go back to the campaign's channel (D151).

    Like the delivery status, an unknown account is reported back rather than
    raised: the bot cannot act on a 404, and it would only log a second
    failure about the first.
    """
    recorded = await notification_settings_service.record_dm_status(
        db, discord_user_id, data.status
    )
    if not recorded:
        return {"detail": "No linked account", "recorded": False}
    return {"detail": "DM status recorded", "recorded": True}


@router.put("/bot/sessions/{session_id}/timeslots/{slot_id}/vote")
@limiter.limit("120/minute")
async def bot_submit_vote(
    request: Request,
    session_id: uuid.UUID,
    slot_id: uuid.UUID,
    data: BotVoteRequest,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Submit a vote on behalf of a Discord user.

    Looks up the Wayside Table user by their Discord ID, then calls the same vote
    service used by the web frontend.

    Two things it did not do, both of which made a Discord vote quietly worth
    less than a web one (#371):

    It had **no status check**, where the web endpoint refuses a session that is
    not proposed. A reaction on a poll for an already-confirmed session upserted
    a vote into a decision that had been made — and the reaction stayed on the
    message, so it looked recorded because it was. It now answers 409 with a
    sentence the bot can post verbatim, which is a distinct code from the 400
    used for a malformed request precisely so the bot can tell "you are too
    late" from "you sent nonsense" and say the right thing.

    And it fired **no notification**, where the web path fired a vote-update
    embed into the very channel this reaction came from. Both call
    ``notify_vote_cast`` now.
    """
    from app.services import vote_service

    link = await _get_verified_discord_link(db, data.discord_user_id)
    if link is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Your Discord account isn't linked to Wayside Table yet. Run /link first.",
        )

    # Validate availability value
    from app.models.vote import Availability

    try:
        availability = Availability(data.availability)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Wayside Table doesn't recognize the availability “{data.availability}”.",
        )

    session = await _session_for_member(db, session_id, link.user_id)
    if session.status != SessionStatus.proposed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=_voting_closed_detail(session),
        )

    slot = await db.get(TimeSlot, slot_id)
    if slot is None or slot.session_id != session_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that time. Check the link and try again.",
        )

    vote = await vote_service.upsert_vote(db, slot, link.user_id, availability)
    # Committed before the notification is queued: the bot reads the tally
    # back from the API when it gets one (#851).
    await db.commit()

    voter = await db.get(User, link.user_id)
    await vote_service.notify_vote_cast(
        db,
        session,
        voter_name=voter.effective_display_name if voter else None,
    )

    # The voter's full current slate (EX-024), keyed by slot id — not only the
    # one that just changed, since an earlier "yes" on another slot still
    # stands. The bot maps slot id to letter itself, from the poll's own
    # ``slot_order``, so the ack can say "A and C work for you" rather than
    # just "recorded".
    your_answers = await vote_service.get_user_votes_for_session(
        db, session_id, link.user_id
    )

    return {
        "detail": "Vote recorded",
        "vote_id": str(vote.id),
        "your_answers": your_answers,
    }


@router.put("/bot/sessions/{session_id}/attendance/{discord_user_id}")
@limiter.limit("120/minute")
async def bot_set_attendance(
    request: Request,
    session_id: uuid.UUID,
    discord_user_id: str,
    data: BotAttendanceRequest,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Record a ✅/❌/❔ reaction on a session_confirmed embed.

    Called by the voting cog when a player reacts. Despite the endpoint's name
    and its ``attended`` field, this is the Discord *RSVP* path: it writes the
    same answer the web RSVP control does and never whether the player turned
    up, which is the GM's and the recording's to say (#1634).

    Purely additive to the request/response shape, so no bot contract bump.
    """
    link = await _get_verified_discord_link(db, discord_user_id)
    if link is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Your Discord account isn't linked to Wayside Table yet. Run /link first.",
        )
    if data.attended is None and data.rsvp is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Send attended or rsvp.",
        )
    session = await _session_for_member(db, session_id, link.user_id)
    if not attendance_service.rsvp_is_open(session):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=_rsvps_closed_detail(session),
        )

    await attendance_service.set_rsvp_from_reaction(
        db,
        session_id,
        link.user_id,
        attended=data.attended,
        rsvp=RsvpStatus(data.rsvp) if data.rsvp else None,
    )
    return {"detail": "Attendance recorded"}


@router.delete("/bot/sessions/{session_id}/attendance/{discord_user_id}")
@limiter.limit("120/minute")
async def bot_withdraw_attendance(
    request: Request,
    session_id: uuid.UUID,
    discord_user_id: str,
    answer: RsvpStatus,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Take back an RSVP when its reaction is removed (#1615).

    ``answer`` is the reaction that went. The RSVP is cleared only if it is
    still that one: the bot clears the old reaction when a player changes their
    answer, and Discord reports that like any other removal.
    """
    link = await _get_verified_discord_link(db, discord_user_id)
    if link is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Your Discord account isn't linked to Wayside Table yet. Run /link first.",
        )
    session = await _live_session(db, session_id)
    if (
        session is None
        or not attendance_service.rsvp_is_open(session)
        or not await _is_member(db, session.campaign_id, link.user_id)
        or await campaign_access.is_read_only(db, session.campaign_id)
    ):
        # Nothing here for them to take back, and nothing worth a complaint:
        # the bot takes reactions off itself.
        return {"withdrawn": False}
    withdrawn = await attendance_service.withdraw_rsvp(
        db, session_id, link.user_id, answer
    )
    return {"withdrawn": withdrawn}


# ── Bot ↔ Wayside Table integration endpoints ────────────────────────────────────


class VoteCounts(BaseModel):
    yes: int = 0
    maybe: int = 0
    no: int = 0


class TimeSlotDetail(BaseModel):
    slot_id: uuid.UUID
    proposed_time: datetime
    vote_counts: VoteCounts


class SessionTimeslotsResponse(BaseModel):
    session_id: uuid.UUID
    campaign_name: str
    game_system: str | None
    title: str | None
    description: str | None
    reminder_offsets_minutes: list[int] | None
    slots: list[TimeSlotDetail]
    # "Session 14" (D86) for the recording posts' titles (lane 10, EXT-2).
    # Additive: no contract bump.
    number: int | None = None
    # The campaign's chime switch (#1502). Additive: no contract bump.
    recording_chime: bool = True


@router.get(
    "/bot/sessions/{session_id}/timeslots", response_model=SessionTimeslotsResponse
)
async def bot_session_timeslots(
    session_id: uuid.UUID,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionTimeslotsResponse:
    """Return time slots with per-slot vote counts and campaign metadata."""
    from sqlalchemy.orm import selectinload

    from app.models.vote import Availability, Vote

    session = await _live_session(db, session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that session. Check the link and try again.",
        )

    campaign = await db.get(
        Campaign,
        session.campaign_id,
        options=[selectinload(Campaign.game_system_ref)],
    )

    slots_result = await db.execute(
        select(TimeSlot)
        .where(TimeSlot.session_id == session_id)
        .order_by(*session_service.slot_order())
    )
    slots = slots_result.scalars().all()

    # One grouped aggregate for all slots (O(1) queries) instead of a vote query
    # per slot (see #96). Assemble the per-slot counts in Python.
    slot_ids = [slot.id for slot in slots]
    counts_by_slot: dict[uuid.UUID, dict[Availability, int]] = {}
    if slot_ids:
        counts_result = await db.execute(
            select(Vote.time_slot_id, Vote.availability, func.count())
            .where(Vote.time_slot_id.in_(slot_ids))
            .group_by(Vote.time_slot_id, Vote.availability)
        )
        for time_slot_id, availability, count in counts_result.all():
            counts_by_slot.setdefault(time_slot_id, {})[availability] = count

    slot_details = []
    for slot in slots:
        by_availability = counts_by_slot.get(slot.id, {})
        counts = VoteCounts(
            yes=by_availability.get(Availability.yes, 0),
            maybe=by_availability.get(Availability.maybe, 0),
            no=by_availability.get(Availability.no, 0),
        )
        slot_details.append(
            TimeSlotDetail(
                slot_id=slot.id, proposed_time=slot.proposed_time, vote_counts=counts
            )
        )

    return SessionTimeslotsResponse(
        session_id=session.id,
        campaign_name=campaign.name if campaign else "",
        game_system=game_system_service.resolve_effective_system_name(campaign)
        if campaign
        else None,
        title=display_title(session),
        description=session.description,
        reminder_offsets_minutes=campaign.reminder_offsets_minutes
        if campaign
        else None,
        slots=slot_details,
        number=session.number,
        recording_chime=bool(campaign.recording_chime) if campaign else True,
    )


class PlatformLinkDetail(BaseModel):
    user_id: uuid.UUID
    display_name: str


@router.get(
    "/bot/platform-links/{platform}/{platform_user_id}",
    response_model=PlatformLinkDetail,
)
async def bot_platform_link(
    platform: str,
    platform_user_id: str,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> PlatformLinkDetail:
    """Look up a Wayside Table user by their platform account ID."""
    try:
        platform_type = PlatformType(platform)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Wayside Table doesn't support the platform “{platform}”.",
        )

    row = await db.execute(
        select(PlatformLink, User)
        .join(User, User.id == PlatformLink.user_id)
        .where(
            PlatformLink.platform == platform_type,
            PlatformLink.platform_user_id == platform_user_id,
            PlatformLink.verified_at.is_not(None),
        )
    )
    result = row.one_or_none()
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No Wayside Table account is linked to that account. Run /link first.",
        )

    link, user = result
    return PlatformLinkDetail(user_id=user.id, display_name=user.effective_display_name)


class LinkStatusResponse(BaseModel):
    linked: bool
    user_id: uuid.UUID | None = None
    #: How this linking attempt is going: pending | linked | expired | conflict
    #: (#392). ``linked`` alone could not distinguish "not clicked yet" from
    #: "refused because that Discord account belongs to somebody else", so the
    #: bot waited out the full ten minutes and then DMed the player that their
    #: link had expired — sending them round a loop `/link` cannot break.
    #: Additive with a default, so an older bot ignores it: no contract bump.
    state: str = "pending"


@router.get("/bot/link-status/{token}", response_model=LinkStatusResponse)
async def bot_link_status(
    token: str,
    _: None = Depends(require_bot_auth),
) -> LinkStatusResponse:
    """Poll how a Discord account linking flow is going."""
    from app.auth.session import (
        consume_discord_link_done,
        consume_discord_link_failure,
        discord_link_token_pending,
    )

    user_id_str = await consume_discord_link_done(token)
    if user_id_str:
        return LinkStatusResponse(
            linked=True, user_id=uuid.UUID(user_id_str), state="linked"
        )

    reason = await consume_discord_link_failure(token)
    if reason:
        return LinkStatusResponse(linked=False, state=reason)

    # No outcome recorded. Either the player has not opened the link yet, or
    # the token is gone — and a token that is gone with nothing to show for it
    # expired.
    if await discord_link_token_pending(token):
        return LinkStatusResponse(linked=False, state="pending")
    return LinkStatusResponse(linked=False, state="expired")


class BotConfigResponse(BaseModel):
    whisper_endpoint_url: str | None = None
    llm_endpoint_url: str | None = None
    llm_model: str | None = None


@router.get("/bot/settings", response_model=BotConfigResponse)
async def bot_get_settings(
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> BotConfigResponse:
    """Return Whisper and LLM configuration for the bot.

    Instance-level by design: this describes the *deployment*, not a campaign.
    The bot asks once at startup, before any campaign is in scope, and it uses
    the answer only to report what is configured — every request that actually
    spends a provider resolves its own campaign's config (#128).
    """
    from app.services.settings_service import get_llm_config, get_whisper_config

    whisper = await get_whisper_config(db)
    llm = await get_llm_config(db)
    return BotConfigResponse(
        whisper_endpoint_url=whisper.endpoint_url if whisper else None,
        llm_endpoint_url=llm.endpoint_url if llm else None,
        llm_model=llm.model if llm else None,
    )


class LinkingTokenRequest(BaseModel):
    token: str
    discord_user_id: str
    #: Their Discord username, shown on the page that asks to confirm the link.
    discord_name: str = Field(default="", max_length=100)


@router.post("/bot/linking-tokens", status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def bot_store_linking_token(
    request: Request,
    data: LinkingTokenRequest,
    _: None = Depends(require_bot_auth),
) -> dict:
    """Store a one-time Discord account linking token generated by the bot."""
    from app.auth.session import store_discord_link_token

    await store_discord_link_token(data.token, data.discord_user_id, data.discord_name)
    return {"detail": "ok"}


# ── Platform link removal ──────────────────────────────────────────────────────


@router.delete("/bot/platform-links/discord/{discord_user_id}")
@limiter.limit("60/minute")
async def bot_unlink_discord(
    request: Request,
    discord_user_id: str,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Delete the Discord platform link for a user (called by /unlink slash command)."""
    link = await _get_verified_discord_link(db, discord_user_id)
    if link is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Your Discord account isn't linked to Wayside Table yet. Run /link first.",
        )
    await db.delete(link)
    await db.commit()
    return {"detail": "unlinked"}


# ── Guild-scoped endpoints ─────────────────────────────────────────────────────


class RsvpCounts(BaseModel):
    yes: int = 0
    maybe: int = 0
    no: int = 0


class NextSessionResponse(BaseModel):
    session_id: uuid.UUID
    campaign_id: uuid.UUID
    campaign_name: str
    game_system: str | None
    # "Session 14" (#760, D86). Additive: no contract bump.
    number: int | None = None
    title: str | None
    confirmed_time: datetime
    # "3 yes · 1 maybe · 1 no" (EX-002, #736). Additive: no contract bump.
    rsvp_counts: RsvpCounts | None = None


@router.get("/bot/guilds/{guild_id}/next-session", response_model=NextSessionResponse)
async def bot_guild_next_session(
    guild_id: str,
    channel_id: str | None = None,
    campaign_id: uuid.UUID | None = None,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> NextSessionResponse:
    """Return the next confirmed session for the Discord guild, or 404.

    *channel_id* and *campaign_id* resolve which campaign is meant when the
    guild binds more than one (O9) — see ``_resolve_guild_campaign``. Both are
    optional and additive: an older bot that omits them still gets the right
    answer for the (overwhelmingly common) single-campaign guild.
    """
    from sqlalchemy.orm import selectinload

    campaign = await _resolve_guild_campaign(
        db, guild_id, channel_id=channel_id, campaign_id=campaign_id
    )
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This Discord server has no confirmed session coming up.",
        )
    campaign = await db.get(
        Campaign, campaign.id, options=[selectinload(Campaign.game_system_ref)]
    )
    now = datetime.now(timezone.utc)
    session = await db.scalar(
        select(Session)
        .where(
            Session.campaign_id == campaign.id,
            Session.status == SessionStatus.confirmed,
            Session.confirmed_time > now,
        )
        .order_by(Session.confirmed_time.asc())
        .limit(1)
    )
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This Discord server has no confirmed session coming up.",
        )
    rsvps = await attendance_service.get_session_rsvps(db, session.id, campaign.id)
    counts = RsvpCounts()
    for entry in rsvps:
        if entry.status == "yes":
            counts.yes += 1
        elif entry.status == "maybe":
            counts.maybe += 1
        elif entry.status == "no":
            counts.no += 1
    return NextSessionResponse(
        session_id=session.id,
        campaign_id=campaign.id,
        campaign_name=campaign.name,
        game_system=game_system_service.resolve_effective_system_name(campaign),
        number=session.number,
        title=display_title(session),
        confirmed_time=session.confirmed_time,
        rsvp_counts=counts,
    )


class GuildCampaignItem(BaseModel):
    """One campaign bound to a Discord guild (#373).

    Exists so the bot can tell "no campaign is linked to this server" apart
    from "nothing is scheduled". Every other guild endpoint answers both with
    the same empty list or 404, so `/next`, `/quests` and `/history` all
    reported an unconfigured server as an idle one and left the GM with
    nothing to fix.
    """

    campaign_id: uuid.UUID
    name: str
    game_system: str | None


@router.get(
    "/bot/guilds/{guild_id}/campaigns",
    response_model=list[GuildCampaignItem],
)
async def bot_guild_campaigns(
    guild_id: str,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[GuildCampaignItem]:
    """Return the campaigns bound to this Discord guild (empty list if none).

    Purely additive — no contract bump. An empty list is the answer the bot
    needs, not a 404: "no campaign is linked here" is an ordinary,
    fully-expected state of a server the bot was just invited to, and the bot
    turns it into an instruction rather than an error.

    Soft-deleted campaigns are excluded, matching ``/bot/guilds/{id}/gms`` —
    the two must agree, or a deleted campaign would authorise a recording the
    diagnostics say cannot exist (#405).
    """
    from sqlalchemy.orm import selectinload

    rows = await db.execute(
        select(Campaign)
        .options(selectinload(Campaign.game_system_ref))
        .where(
            Campaign.guild_id == guild_id,
            Campaign.deleted_at.is_(None),
        )
        .order_by(Campaign.name.asc())
    )
    return [
        GuildCampaignItem(
            campaign_id=campaign.id,
            name=campaign.name,
            game_system=game_system_service.resolve_effective_system_name(campaign),
        )
        for campaign in rows.scalars().all()
    ]


class GuildQuestItem(BaseModel):
    """One active, player-visible quest returned to the bot for /quests (#115)."""

    title: str
    status: QuestStatus
    player_summary: str | None


@router.get(
    "/bot/guilds/{guild_id}/quests",
    response_model=list[GuildQuestItem],
)
async def bot_guild_quests(
    guild_id: str,
    channel_id: str | None = None,
    campaign_id: uuid.UUID | None = None,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[GuildQuestItem]:
    """Return active, table-audience quests for the guild's campaign.

    Quests moved from ``plot_threads`` rows to wiki pages in lane 8 PR 4
    (#734); the response shape is unchanged, so no contract bump. Only
    ``active`` quests whose page the whole table may read are returned —
    GM-only fields (the page's body, its ``:::gm`` block) are never included.
    *channel_id* and *campaign_id* resolve which campaign is meant in a guild
    that binds more than one (O9); an empty list, as before, means no
    campaign names this guild at all.
    """
    campaign = await _resolve_guild_campaign(
        db, guild_id, channel_id=channel_id, campaign_id=campaign_id
    )
    if campaign is None:
        return []
    rows = await quest_service.list_active_table_quests(db, campaign.id)
    return [
        GuildQuestItem(title=q.title, status=q.status, player_summary=q.player_summary)
        for q in rows
    ]


@router.get("/bot/guilds/{guild_id}/gms", response_model=list[LinkedUserItem])
async def bot_guild_gms(
    guild_id: str,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[LinkedUserItem]:
    """Return the GMs of this guild's campaign(s) who have a verified Discord link.

    The bot uses this to authorise /record start|stop.  A guild with no campaign
    bound to it is a 404 rather than an empty list, so the bot can tell "cannot
    establish who the GM is" apart from "you are not the GM" and deny with the
    right message either way.
    """
    campaign_ids = (
        (
            await db.execute(
                select(Campaign.id).where(
                    Campaign.guild_id == guild_id,
                    # The bot authenticates with X-Bot-Key, not a session
                    # cookie, so it never passes the dependency gate. Without
                    # this a GM could still start a recording in Discord for a
                    # campaign they had deleted (#405).
                    Campaign.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    if not campaign_ids:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No campaign is linked to this Discord server. A GM links one in the campaign's Settings → Discord.",
        )

    rows = await db.execute(
        select(User, PlatformLink)
        .join(CampaignMember, CampaignMember.user_id == User.id)
        .join(
            PlatformLink,
            (PlatformLink.user_id == User.id)
            & (PlatformLink.platform == PlatformType.discord)
            & (PlatformLink.verified_at.is_not(None)),
        )
        .where(
            CampaignMember.campaign_id.in_(campaign_ids),
            CampaignMember.role == MemberRole.gm,
        )
    )
    return [
        LinkedUserItem(
            user_id=user.id,
            display_name=user.effective_display_name,
            discord_user_id=link.platform_user_id,
        )
        for user, link in rows
    ]


class SessionHistoryItem(BaseModel):
    session_id: uuid.UUID
    # "Session 14" (#760, D86). Additive: no contract bump.
    number: int | None = None
    title: str | None
    confirmed_time: datetime | None
    summary: str


class SessionListItem(BaseModel):
    """One item in the list returned by GET /api/bot/guilds/{guild_id}/sessions/list."""

    session_id: uuid.UUID
    # "Session 14" (#760, D86). Additive: no contract bump.
    number: int | None = None
    title: str | None
    confirmed_time: datetime | None
    has_summary: bool


@router.get(
    "/bot/guilds/{guild_id}/sessions/list",
    response_model=list[SessionListItem],
)
async def bot_guild_session_list(
    response: Response,
    guild_id: str,
    limit: int = 10,
    channel_id: str | None = None,
    campaign_id: uuid.UUID | None = None,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[SessionListItem]:
    """Return recent completed sessions for the guild (for /history command).

    Unlike /sessions/history, this includes sessions without summaries.
    *channel_id* and *campaign_id* resolve which campaign is meant in a guild
    that binds more than one (O9); an empty list, as before, means no
    campaign names this guild at all. ``X-Total-Count`` carries how many
    completed sessions the campaign has in all, so the drawn "… and six more"
    (EX-005) can say a true number rather than just "more".
    """
    limit = min(limit, 20)
    campaign = await _resolve_guild_campaign(
        db, guild_id, channel_id=channel_id, campaign_id=campaign_id
    )
    if campaign is None:
        response.headers["X-Total-Count"] = "0"
        return []
    total = int(
        await db.scalar(
            select(func.count())
            .select_from(Session)
            .where(
                Session.campaign_id == campaign.id,
                Session.status == SessionStatus.completed,
            )
        )
        or 0
    )
    response.headers["X-Total-Count"] = str(total)
    rows = await db.execute(
        select(Session)
        .where(
            Session.campaign_id == campaign.id,
            Session.status == SessionStatus.completed,
        )
        .order_by(Session.confirmed_time.desc())
        .limit(limit)
    )
    return [
        SessionListItem(
            session_id=s.id,
            number=s.number,
            title=s.title,
            confirmed_time=s.confirmed_time,
            # The ✦ that sends a reader to /recap, which shows a summary
            # cleared for Discord only (D96) — so it marks exactly those.
            has_summary=_summary_for_discord(s)[1] == "approved",
        )
        for s in rows.scalars().all()
    ]


class GuildRecordableSession(BaseModel):
    """One session `/record start` can be pointed at (#393).

    The command took a session UUID that no other bot command could supply:
    `/next` returns one session and omits its id, `/history` lists only
    completed ones, and the only remaining source was copying a UUID out of a
    browser URL. This is what the slash command's autocomplete reads.
    """

    session_id: uuid.UUID
    # "Session 14" (#760, D86). Additive: no contract bump.
    number: int | None = None
    title: str | None
    confirmed_time: datetime | None
    status: SessionStatus


@router.get(
    "/bot/guilds/{guild_id}/sessions/recordable",
    response_model=list[GuildRecordableSession],
)
async def bot_guild_recordable_sessions(
    guild_id: str,
    limit: int = 25,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[GuildRecordableSession]:
    """Return the sessions in this guild that a recording could attach to.

    Confirmed sessions from the recent past onwards, plus anything already
    in progress. The backward window exists because the moment a GM reaches
    for `/record start` is *after* the session's start time, not before it —
    a picker that only showed the future would be empty exactly when it is
    needed. Anything in progress is included regardless of when it was
    scheduled, since that is by definition the session being played.

    Purely additive; the limit is capped at Discord's 25-choice autocomplete
    maximum because that is the only consumer.
    """
    limit = max(1, min(limit, 25))
    cutoff = datetime.now(timezone.utc) - timedelta(hours=12)
    rows = await db.execute(
        select(Session)
        .join(Campaign, Campaign.id == Session.campaign_id)
        .where(
            Campaign.guild_id == guild_id,
            Campaign.deleted_at.is_(None),
            or_(
                Session.status == SessionStatus.in_progress,
                and_(
                    Session.status == SessionStatus.confirmed,
                    Session.confirmed_time >= cutoff,
                ),
            ),
        )
        .order_by(Session.confirmed_time.asc())
        .limit(limit)
    )
    return [
        GuildRecordableSession(
            session_id=s.id,
            number=s.number,
            title=s.title,
            confirmed_time=s.confirmed_time,
            status=s.status,
        )
        for s in rows.scalars().all()
    ]


@router.get(
    "/bot/guilds/{guild_id}/sessions/history",
    response_model=list[SessionHistoryItem],
)
async def bot_guild_session_history(
    guild_id: str,
    limit: int = 10,
    channel_id: str | None = None,
    campaign_id: uuid.UUID | None = None,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[SessionHistoryItem]:
    """Return recent completed sessions with approved summaries.

    Summaries cleared for Discord only (D96, ``app.services.discord_summary``):
    approved by a GM, or already posted before D96. Filtered in the query
    rather than nulled, because ``summary`` is a
    required string in this shape and the bot's model says so too.

    One campaign's, picked as ``/sessions/list`` picks it (O9): a server with
    two campaigns never gets the sessions of both in one list (#1577).
    """
    limit = min(limit, 20)
    campaign = await _resolve_guild_campaign(
        db, guild_id, channel_id=channel_id, campaign_id=campaign_id
    )
    if campaign is None:
        return []
    rows = await db.execute(
        select(Session)
        .where(
            Session.campaign_id == campaign.id,
            Session.status == SessionStatus.completed,
            Session.summary.isnot(None),
            summary_cleared_for_discord_sql(),
        )
        .order_by(Session.confirmed_time.desc())
        .limit(limit)
    )
    return [
        SessionHistoryItem(
            session_id=s.id,
            number=s.number,
            title=s.title,
            confirmed_time=s.confirmed_time,
            summary=wiki_links.plain_text(s.summary),
        )
        for s in rows.scalars().all()
    ]


# ── Session summary + notes ────────────────────────────────────────────────────


class FeedbackCounts(BaseModel):
    accurate: int = 0
    issues: int = 0
    wrong: int = 0


#: Where a session's summary stands, as far as Discord is concerned (D96).
#: "approved" means cleared for Discord — approved by a GM, or already posted
#: to the channel as a draft before D96 (``discord_summary``). The bot only
#: ever tests for "awaiting_approval", so the two need no separate value.
SummaryStatus = Literal["approved", "awaiting_approval"]


def _summary_for_discord(session: Session) -> tuple[str | None, SummaryStatus | None]:
    """The summary text the bot may show, and why it may not when it may not.

    D96: nothing of a summary reaches Discord before it is cleared for it —
    see ``app.services.discord_summary`` for the rule. Every ``/api/bot/*``
    response that carries summary text goes through here or that module's
    SQL form, because everything the bot receives it can post — ``/recap``
    and the session-completed embed both do — and the bot has no way to tell
    a draft from a cleared summary on its own.

    Returns ``(text, "approved")``, ``(None, "awaiting_approval")`` for a
    summary not yet cleared, or ``(None, None)`` when there is none.
    """
    if not session.summary:
        return None, None
    if not summary_cleared_for_discord(session):
        return None, "awaiting_approval"
    # Wiki markup is the web app's, not Discord's (#1135).
    return wiki_links.plain_text(session.summary), "approved"


class SessionSummaryResponse(BaseModel):
    session_id: uuid.UUID
    campaign_name: str
    # "Session 14" (#760, D86). Additive: no contract bump.
    number: int | None = None
    title: str | None
    confirmed_time: datetime | None
    # Null until the summary is cleared for Discord (D96) — approved by a GM,
    # or already posted before D96 — even when one exists. `summary_status`
    # says which of the two a null means.
    summary: str | None
    # The table note (D97), as the old column was named. Same field, same shape.
    session_notes: str | None
    # Always null since D96. The table's accuracy tally is the reviewing GM's,
    # read in Wayside Table; /recap posted it to the channel. Kept, as null, so
    # the shape is unchanged.
    feedback_counts: FeedbackCounts | None = None
    # "approved" (summary is cleared for Discord and carried: approved, or
    # already posted before D96), "awaiting_approval" (there is a summary not
    # yet cleared, so `summary` is null), or null (there is no summary). The
    # reason BOT_CONTRACT_VERSION is 2: a bot that
    # does not read this shows a withheld summary as "nothing was recorded".
    summary_status: SummaryStatus | None = None
    # Which Discord guild owns this session (#399). Additive, and free — the
    # handler already loads the campaign for campaign_name.
    #
    # Needed by the bot's recovery of a recording interrupted mid-session: the
    # raw capture files carry only the session and user ids, and resolving a
    # speaker's *guild nickname* — what people are actually called at that
    # table, and what a player who renamed themselves to their character
    # expects to see (#344) — requires knowing the guild. Without it the
    # recovered transcript would fall back to global Discord names and lose
    # that identity for exactly the sessions that already went wrong.
    guild_id: str | None = None
    # The campaign's notification channel (#399), for the same recovery path.
    # Since D96 process_audio posts nothing to the channel, so the value no
    # longer decides whether anything is said; the field stays because the
    # bot still sends it on, and removing it would be a contract change for
    # no gain.
    notification_channel_id: str | None = None


def _session_summary_response(
    session: Session, campaign: Campaign | None
) -> SessionSummaryResponse:
    """Build the ``/recap`` shape from a loaded session and its campaign.

    Shared by the UUID and by-number lookups so the two commands' replies
    cannot drift apart.
    """
    summary, summary_status = _summary_for_discord(session)
    return SessionSummaryResponse(
        session_id=session.id,
        campaign_name=campaign.name if campaign else "",
        number=session.number,
        title=display_title(session),
        confirmed_time=session.confirmed_time,
        summary=summary,
        session_notes=(
            wiki_links.plain_text(session.session_notes)
            if session.session_notes
            else session.session_notes
        ),
        feedback_counts=None,
        summary_status=summary_status,
        guild_id=campaign.guild_id if campaign else None,
        notification_channel_id=(
            campaign.notification_channel_id if campaign else None
        ),
    )


@router.get("/bot/sessions/{session_id}/summary", response_model=SessionSummaryResponse)
async def bot_session_summary(
    session_id: uuid.UUID,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionSummaryResponse:
    """Return a session's summary, if cleared for Discord, and its table note
    (D97; for /recap, and the session-completed embed).

    The summary is withheld until it is cleared (D96,
    ``app.services.discord_summary``: approved, or already posted before
    D96), and the accuracy
    tally is never sent: both are the reviewing GM's, in Wayside Table, and
    anything returned here can end up in the channel.
    """
    # A full row load, not ``db.get``: the table note is a column_property
    # (D97), and an instance already in the identity map may not carry it,
    # where reading it would lazy-load outside the greenlet.
    session = (
        await db.execute(
            select(Session)
            .where(Session.id == session_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    campaign = (
        await campaign_service.get_live_campaign(db, session.campaign_id)
        if session is not None
        else None
    )
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that session. Check the link and try again.",
        )
    return _session_summary_response(session, campaign)


@router.get(
    "/bot/guilds/{guild_id}/sessions/by-number/{number}",
    response_model=SessionSummaryResponse,
)
async def bot_guild_session_by_number(
    guild_id: str,
    number: int,
    channel_id: str | None = None,
    campaign_id: uuid.UUID | None = None,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SessionSummaryResponse:
    """`/recap 13` (O9, #736): a session named by its number rather than its
    UUID, resolved to the campaign the command means.

    A new route rather than a change to ``/bot/sessions/{id}/summary`` — an
    old bot's ``/recap`` keeps taking a UUID unchanged (the contract table's
    rule against redefining a parameter in place). *channel_id* and
    *campaign_id* are ``_resolve_guild_campaign``'s (O9); a guild with no
    campaign at all is a 404 in the same words as an unknown session, since
    from the caller's side both mean "nothing here answers to that".
    """
    campaign = await _resolve_guild_campaign(
        db, guild_id, channel_id=channel_id, campaign_id=campaign_id
    )
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"There's no Session {number} here. `/history` lists the numbers.",
        )
    session = (
        await db.execute(
            select(Session)
            .where(Session.campaign_id == campaign.id, Session.number == number)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"There's no Session {number} in {campaign.name}. `/history` lists the numbers."
            ),
        )
    return _session_summary_response(session, campaign)


class BotNoteRequest(BaseModel):
    discord_user_id: str = Field(max_length=30)
    note: str = Field(max_length=50000)


@router.post("/bot/sessions/{session_id}/notes", status_code=status.HTTP_201_CREATED)
@limiter.limit("60/minute")
async def bot_create_note(
    request: Request,
    session_id: uuid.UUID,
    data: BotNoteRequest,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Append to a Discord user's own note on a session (the /note command).

    A player's line goes to their "just me and the GM" note (D97) — the note
    the web page calls theirs, which the campaign's GMs can read. A GM has no
    such note, so a GM's line goes to the GMs' note, versioned like any save
    of it. The request and the response are what they were (no contract bump).
    """
    from app.models.session_note import NOTE_GM, NOTE_MINE
    from app.services import session_note_service

    link = await _get_verified_discord_link(db, data.discord_user_id)
    if link is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Your Discord account isn't linked to Wayside Table yet. Run /link first.",
        )

    session = await _session_for_member(db, session_id, link.user_id)

    gm = await session_note_service.is_gm(db, session.campaign_id, link.user_id)
    audience = NOTE_GM if gm else NOTE_MINE
    try:
        await session_note_service.append(
            db, session, audience, data.note, actor_id=link.user_id
        )
    except session_note_service.NoteConflict:
        # Two first lines at the same moment: the other one made the note, so
        # this one is added to it.
        await session_note_service.append(
            db, session, audience, data.note, actor_id=link.user_id
        )
    return {"detail": "Note saved"}


# ── Recording started (D10, D116, #731) ────────────────────────────────────────


class RecordingStartedRequest(BaseModel):
    guild_id: str = Field(max_length=30)


class RecordingStartedResponse(BaseModel):
    session_id: uuid.UUID
    status: SessionStatus
    started_at: datetime | None


@router.post(
    "/bot/sessions/{session_id}/recording-started",
    response_model=RecordingStartedResponse,
)
@limiter.limit("30/minute")
async def bot_recording_started(
    request: Request,
    session_id: uuid.UUID,
    data: RecordingStartedRequest,
    dry_run: bool = False,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> RecordingStartedResponse:
    """Discord's ``/record start`` is about to capture this session.

    The same rules as the web page's Start (``POST /sessions/{id}/record/
    start``): a session that is not confirmed or being played (D10), or a
    confirmed one earlier than the campaign's recording window (D123, "Session
    14 starts at 7:00 PM CDT. Recording opens at 6:30 PM CDT."), is a 409
    whose ``detail`` the bot shows as it is; otherwise a confirmed one becomes
    ``in_progress``, stamped ``started_at`` (D116). A session not bound to
    *guild_id* is the same 404 as one that does not exist.

    ``?dry_run=true`` (#843) runs the same checks and returns the same 409 on
    refusal, but never flips the session. The bot calls it before joining
    voice, then calls this same route again — without ``dry_run`` — only once
    it has actually joined voice and started capture. Before this, the single
    combined call flipped the session the moment D10/D123 passed, so a voice
    join that then failed (nobody left to join, Discord refusing the connect)
    left the session ``in_progress`` with nothing being recorded (D116,
    #843). The response for a dry run reports the session's *current* status
    and start time, unchanged.

    Additive (no contract bump): an older bot that never sends ``dry_run``
    gets today's check-then-flip behaviour, unchanged. A bot that meets an
    older backend gets FastAPI's bare 404 "Not Found" and records as it did
    before.
    """
    session = await _get_guild_owned_session(db, session_id, data.guild_id)
    campaign = await db.get(Campaign, session.campaign_id)
    refusal = session_service.recording_refusal(
        session, campaign, datetime.now(timezone.utc)
    )
    if refusal is not None:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT, content=refusal.body()
        )
    if dry_run:
        # A 409, because that is the refusal the bot stops for.
        await campaign_access.refuse(db, session.campaign_id, status.HTTP_409_CONFLICT)
        # Only here, before capture. The second call comes once the bot is
        # recording, and nothing an add-on says stops that (D420).
        await ai_use.recording_start(db, session.campaign_id, session_id=session_id)
        return RecordingStartedResponse(
            session_id=session_id,
            status=session.status,
            started_at=session.started_at,
        )
    state = await session_service.start_by_recording(db, session_id)
    if state is None:  # pragma: no cover — deleted between the two reads
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that session. Check the link and try again.",
        )
    return RecordingStartedResponse(
        session_id=session_id, status=state[0], started_at=state[1]
    )


# ── Audio upload ───────────────────────────────────────────────────────────────


class AudioUploadRequest(BaseModel):
    session_dir: str  # path to per-session directory on the shared audio_temp volume
    guild_id: str
    channel_id: str
    duration_seconds: int = 0
    # Discord user IDs of members who were in the voice channel but produced no
    # captured audio (#114). Additive: an older bot omits this and the backend
    # simply proposes attendance from captured speakers only.
    uncaptured_member_ids: list[str] = Field(default_factory=list)
    # Replace an existing transcript deliberately (#397). Additive and defaulting
    # to False, so an older bot cannot destroy a transcript by accident — it
    # simply gets a 409 it can report to the GM.
    force: bool = False
    # The recording's t0 on the wall clock, epoch seconds, taken by the bot beside
    # its monotonic t0 (#1382). The Foundry play record's timeline counts from
    # it. Additive and optional: an older bot omits it, and the timeline then
    # counts from the session's ``started_at``.
    t0_utc: float | None = Field(default=None, allow_inf_nan=False)


#: A ``t0_utc`` outside this window is a bot with a broken clock, not a start.
T0_UTC_MIN = 1_577_836_800  # 2020-01-01
T0_UTC_MAX_AHEAD_SECONDS = 24 * 3600


def recording_t0_from(t0_utc: float | None, now: datetime) -> datetime | None:
    """*t0_utc* as a UTC time, or None when absent or not believable."""
    if t0_utc is None:
        return None
    if not T0_UTC_MIN <= t0_utc <= now.timestamp() + T0_UTC_MAX_AHEAD_SECONDS:
        return None
    return datetime.fromtimestamp(t0_utc, tz=timezone.utc)


def _recording_in_the_way(detail: str) -> HTTPException:
    """423: refused for now, not for good.

    Not a 409, which tells the bot the session already has its transcript and
    the audio is finished with. Anything else keeps the recording on the bot's
    list, to be offered again when it next starts.
    """
    return HTTPException(status_code=status.HTTP_423_LOCKED, detail=detail)


@router.post("/bot/sessions/{session_id}/audio", status_code=status.HTTP_202_ACCEPTED)
@limiter.limit("30/minute")
async def bot_upload_audio(
    request: Request,
    session_id: uuid.UUID,
    data: AudioUploadRequest,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Accept a per-session audio directory path and queue transcription.

    The bot writes per-speaker 16 kHz WAV files and a speakers.json to
    *session_dir* on the shared audio_temp volume, then calls this endpoint.
    The Celery worker transcribes each speaker, merges an attributed transcript,
    and summarises.
    """
    from app.services import audio_files
    from app.services.audio_path_service import validate_audio_path

    # Taken even when the campaign went to the trash while it was recording. A
    # refusal would leave the audio on disk with no session pointing at it, where
    # neither retention nor a restored campaign's GM would find it.
    session = await _get_guild_owned_session(
        db, session_id, data.guild_id, even_in_trash=True
    )

    # Path traversal guard at intake — the Celery task re-validates.
    try:
        session_dir = validate_audio_path(data.session_dir)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The session_dir must be inside audio_temp_dir.",
        )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The session_dir isn't a valid path.",
        )

    from app.models.session import AudioProcessingStatus

    # One hand-off at a time (#1608). Two that arrive together would each see a
    # session with nothing running, and transcribe it twice.
    await db.refresh(
        session,
        [
            "audio_processing_status",
            "audio_processing_started_at",
            "audio_file_path",
            "audio_received_at",
            "recording_source",
            "transcript_updated_at",
        ],
        with_for_update=True,
    )
    if session.audio_processing_status == AudioProcessingStatus.processing:
        if session.audio_file_path == str(session_dir):
            # The bot sending again what it already handed over: its first
            # request got here and the answer did not get back.
            return {"detail": "processing queued"}
        raise _recording_in_the_way(
            "Another recording of this session is still being processed. Send "
            "this one again once it has finished."
        )
    if await room_recording.under_way(db, session):
        raise _recording_in_the_way(
            "This session is being recorded in the room. Send this recording "
            "again once that one has been processed or removed."
        )

    # Refuse to overwrite work that already exists for this session (#397).
    #
    # There was no state guard here at all, and `process_audio` unconditionally
    # overwrites transcript and summary and delete-reinserts every highlight.
    # The natural trigger is not exotic: a GM who stops recording at the break
    # and starts again for the second half submits the same session twice, and
    # the second run destroys the first half's transcript, the GM's edits to it,
    # and any curated highlights.
    #
    # `transcript_updated_at` is the marker rather than `transcript` itself,
    # because it is set whenever the transcript is written or edited — so this
    # catches a hand-edited transcript as readily as a generated one.
    if session.transcript_updated_at is not None and not data.force:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This session already has a transcript. Submitting new audio "
                "would replace it, along with the summary and any curated "
                "highlights. Re-send with force=true to replace it deliberately."
            ),
        )

    previous = reprocess_service.snapshot(session)
    session.audio_file_path = str(session_dir)
    # New audio, whatever the old audio's trip through the trash had recorded:
    # left behind, those stamps would have it deleted unwarned later (#1589).
    audio_files.clear_trash_stamps(session)
    if session.recording_source == "room":
        session.recording_source = None
    session.audio_processing_status = AudioProcessingStatus.processing
    session.audio_processing_started_at = datetime.now(timezone.utc)
    # Write-once (#798): a failed run's retention clock starts when its audio
    # first arrived and a re-upload never restarts it.
    if session.audio_received_at is None:
        session.audio_received_at = session.audio_processing_started_at
    session.audio_processing_error = None
    session.audio_processing_from_transcript = False
    # How long it ran (Q-14). The bot has always sent this; it was passed to
    # the task and never kept. Zero is what an older bot's default says, which
    # is "not reported", so it does not overwrite a length already stored.
    if data.duration_seconds > 0:
        session.recorded_seconds = data.duration_seconds
    # Where the recording's clock starts, for the Foundry play record (#1382).
    # Not sent by an older bot, which leaves a stored one alone.
    t0 = recording_t0_from(data.t0_utc, datetime.now(timezone.utc))
    if t0 is not None:
        session.recording_t0 = t0
    await db.commit()

    # Persist the silent (in-channel but uncaptured) member IDs next to
    # speakers.json on the shared volume so the async — and re-runnable —
    # process_audio task reads them from disk like it reads speakers.json. This
    # keeps a manual reprocess correct (it wouldn't carry a Celery arg). #114.
    # Best-effort: a write failure here must not fail the audio hand-off.
    try:
        import json as _json

        (session_dir / "presence.json").write_text(
            _json.dumps(list(data.uncaptured_member_ids))
        )
    except Exception as exc:
        logger.warning(
            "Could not write presence.json for session %s: %s",
            session_id,
            type(exc).__name__,
        )

    from app.tasks.recording_tasks import process_audio

    async def send() -> None:
        await enqueue(
            process_audio,
            str(session_id),
            str(session_dir),
            data.guild_id,
            data.channel_id,
            data.duration_seconds,
            # This endpoint already refused above unless the caller passed force,
            # so reaching here with force set is an explicit decision to replace
            # (#397). The task re-checks rather than trusting that, since it is
            # reachable from three other places.
            data.force,
            run=recording_runs.name_of(session),
        )

    if previous[0] not in (AudioProcessingStatus.ready, AudioProcessingStatus.failed):
        # A first recording has no state to go back to: failed gives the GM
        # Try again, and the bot keeps sending it as well.
        previous = (
            AudioProcessingStatus.failed,
            "The recording arrived, but Wayside Table couldn't start transcribing "
            "it. The recording is safe. Try again in a few minutes.",
            session.audio_processing_started_at,
            False,
        )
    await reprocess_service.publish(
        db, session, previous, send, "start transcribing this recording"
    )

    return {"detail": "processing queued"}


# ── Test the bot: the handoff (D124, #824) ─────────────────────────────────────


class RecordingTestHeard(BaseModel):
    # The tracks the bot wrote: ``{discord_user_id, name, seconds}``.
    speakers: list[dict] = Field(default_factory=list)
    # In the voice channel, never heard: ``{discord_user_id, name}``.
    silent: list[dict] = Field(default_factory=list)
    # Whether the audio decoded (#1492 follow-up): ``{damaged,
    # undecodable_ratio, damaged_speakers}``. Additive; an older bot omits it.
    capture: dict | None = None


class RecordingTestAudioRequest(BaseModel):
    # ``{audio_temp}/tests/{test_id}`` and nowhere else: a test's audio lives
    # apart from every session's, so crash recovery and the orphan sweep
    # never mistake it for one.
    path: str
    guild_id: str
    duration_seconds: int = 0
    # Stopped before its time was up (Discord's /record stop, or the page's
    # Stop early), so nobody having spoken yet is not a failure.
    stopped_early: bool = False
    heard: RecordingTestHeard = Field(default_factory=RecordingTestHeard)


@router.post(
    "/bot/recording-tests/{test_id}/audio", status_code=status.HTTP_202_ACCEPTED
)
@limiter.limit("30/minute")
async def bot_recording_test_audio(
    request: Request,
    test_id: uuid.UUID,
    data: RecordingTestAudioRequest,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Take a test's per-speaker WAVs and queue ``process_recording_test``.

    New and additive (no contract bump): an older bot never calls it. 404 for
    a test that is gone — the GM closed it while it recorded — or that is not
    this server's, and the bot then deletes what it captured. 409 for a test
    already handed over. Nothing here or in the task notifies anyone (D124).
    """
    from app.models.recording_test import (
        TEST_HANDING_OVER,
        TEST_RECORDING,
        RecordingTest,
    )
    from app.services import recording_test_service
    from app.services.audio_path_service import validate_audio_path

    test = await db.get(RecordingTest, test_id)
    campaign = await db.get(Campaign, test.campaign_id) if test is not None else None
    if (
        test is None
        or campaign is None
        or campaign.guild_id != data.guild_id
        or campaign.deleted_at is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that bot test. Check the link and try again.",
        )

    try:
        folder = validate_audio_path(data.path)
    except Exception:
        folder = None
    if folder is None or folder != recording_test_service.audio_dir_for(test.id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The path must be this test's folder under audio_temp/tests.",
        )

    if test.status not in (TEST_RECORDING, TEST_HANDING_OVER):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This test has already been handed over.",
        )

    transcribe = await recording_test_service.accept_handoff(
        db,
        test,
        speakers=list(data.heard.speakers),
        silent=list(data.heard.silent),
        duration_seconds=data.duration_seconds,
        stopped_early=data.stopped_early,
        capture=data.heard.capture,
    )
    await db.commit()

    if transcribe:
        from app.tasks.recording_tasks import process_recording_test

        await enqueue(process_recording_test, str(test.id))
        return {"detail": "processing queued"}
    return {"detail": "nothing to transcribe"}


# ── Summary message ID ────────────────────────────────────────────────────────


class SummaryMessageIdRequest(BaseModel):
    message_id: str


@router.post(
    "/bot/sessions/{session_id}/summary-message-id",
    status_code=status.HTTP_200_OK,
)
@limiter.limit("30/minute")
async def bot_set_summary_message_id(
    request: Request,
    session_id: uuid.UUID,
    data: SummaryMessageIdRequest,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Store the Discord message ID of the session_summarised embed.

    Called by the bot immediately after posting the embed so Wayside Table can
    tell the bot which message to delete when the GM approves the transcript.

    Since D96 the backend no longer asks for that embed, so nothing new
    arrives here; it stays for a bot that is still handling an event queued
    before the upgrade, and the ids already stored are what lets approval
    delete those older drafts.
    """
    # A plain read, even for a campaign in the trash: the post is already up, and
    # after a restore this id is the only way to take it down.
    session = await db.get(Session, session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail="Wayside Table can't find that session. Check the link and try again.",
        )
    session.summary_discord_message_id = data.message_id
    await db.commit()
    return {"detail": "ok"}


# ── Reveal message (O10, lane 10 PR 4b) ────────────────────────────────────────


class RevealMessageRequest(BaseModel):
    channel_id: str
    message_id: str


@router.post(
    "/bot/reveals/{reveal_id}/message",
    status_code=status.HTTP_200_OK,
)
@limiter.limit("60/minute")
async def bot_set_reveal_message(
    request: Request,
    reveal_id: uuid.UUID,
    data: RevealMessageRequest,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Store the Discord message a ``shelf_reveal`` embed was posted as.

    Called by the bot immediately after it posts the embed, so
    ``revoke_reveal`` knows which message to delete when the GM takes the card
    back down (O10) — the same pattern as ``bot_set_summary_message_id``.
    """
    from app.models.shelf_reveal import ShelfReveal

    reveal = await db.get(ShelfReveal, reveal_id)
    if reveal is None:
        raise HTTPException(
            status_code=404,
            detail="Wayside Table can't find that reveal. Check the link and try again.",
        )
    reveal.discord_channel_id = data.channel_id
    reveal.discord_message_id = data.message_id
    await db.commit()
    await shelf_service.delete_late_message(
        db,
        reveal,
        channel_id=data.channel_id,
        message_id=data.message_id,
        dm=False,
    )
    return {"detail": "ok"}


# ── Reveal DM message (lane 8, #896) ─────────────────────────────────────────


class RevealDMMessageRequest(BaseModel):
    channel_id: str
    message_id: str


@router.post(
    "/bot/reveals/{reveal_id}/dm-message",
    status_code=status.HTTP_200_OK,
)
@limiter.limit("120/minute")
async def bot_add_reveal_dm_message(
    request: Request,
    reveal_id: uuid.UUID,
    data: RevealDMMessageRequest,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Record one DM a handout reveal was sent as (D157, #896).

    A handout DMed to a ``chosen`` audience is not the single post
    ``POST /bot/reveals/{id}/message`` assumes — it may be several, one per
    named person, each in their own DM channel — so the bot calls this once
    per successful DM instead, and ``shelf_service.take_back`` walks every
    row it wrote here alongside that single pair. Idempotent: a redelivered
    ``handout_shown`` that reports the same message again adds nothing.
    """
    from app.models.shelf_reveal import ShelfReveal, ShelfRevealMessage

    reveal = await db.get(ShelfReveal, reveal_id)
    if reveal is None:
        raise HTTPException(
            status_code=404,
            detail="Wayside Table can't find that reveal. Check the link and try again.",
        )
    seen = await db.scalar(
        select(ShelfRevealMessage.id).where(
            ShelfRevealMessage.reveal_id == reveal.id,
            ShelfRevealMessage.channel_id == data.channel_id,
            ShelfRevealMessage.message_id == data.message_id,
        )
    )
    if seen is None:
        db.add(
            ShelfRevealMessage(
                reveal_id=reveal.id,
                channel_id=data.channel_id,
                message_id=data.message_id,
            )
        )
        await db.commit()
    await shelf_service.delete_late_message(
        db,
        reveal,
        channel_id=data.channel_id,
        message_id=data.message_id,
        dm=True,
    )
    return {"detail": "ok"}


# ── Transcript feedback ────────────────────────────────────────────────────────


class TranscriptFeedbackRequest(BaseModel):
    discord_user_id: str
    rating: str  # "accurate" | "issues" | "wrong"


@router.put(
    "/bot/sessions/{session_id}/transcript-feedback",
    status_code=status.HTTP_200_OK,
)
@limiter.limit("60/minute")
async def bot_upsert_transcript_feedback(
    request: Request,
    session_id: uuid.UUID,
    data: TranscriptFeedbackRequest,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Upsert a party member's accuracy rating for a session's AI summary."""
    from app.models.transcript_feedback import TranscriptFeedback, TranscriptRating
    from sqlalchemy import select

    link = await _get_verified_discord_link(db, data.discord_user_id)
    if link is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Your Discord account isn't linked to Wayside Table yet. Run /link first.",
        )

    try:
        rating = TranscriptRating(data.rating)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Wayside Table doesn't recognize the rating “{data.rating}”. Use accurate, issues or wrong.",
        )
    await _session_for_member(db, session_id, link.user_id)

    existing = await db.scalar(
        select(TranscriptFeedback).where(
            TranscriptFeedback.session_id == session_id,
            TranscriptFeedback.user_id == link.user_id,
        )
    )
    if existing is None:
        db.add(
            TranscriptFeedback(
                session_id=session_id, user_id=link.user_id, rating=rating
            )
        )
    else:
        existing.rating = rating
        from datetime import datetime, timezone

        existing.created_at = datetime.now(timezone.utc)

    await db.commit()
    return {"detail": "feedback recorded"}


@router.delete(
    "/bot/sessions/{session_id}/transcript-feedback/{discord_user_id}",
    status_code=status.HTTP_200_OK,
)
@limiter.limit("60/minute")
async def bot_delete_transcript_feedback(
    request: Request,
    session_id: uuid.UUID,
    discord_user_id: str,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Remove a party member's accuracy rating (reaction removed)."""
    from app.models.transcript_feedback import TranscriptFeedback
    from sqlalchemy import select

    link = await _get_verified_discord_link(db, discord_user_id)
    if link is None:
        return {"detail": "not linked - nothing to delete"}

    row = await db.scalar(
        select(TranscriptFeedback).where(
            TranscriptFeedback.session_id == session_id,
            TranscriptFeedback.user_id == link.user_id,
        )
    )
    if row is not None and await _live_session(db, session_id) is not None:
        await db.delete(row)
        await db.commit()
    return {"detail": "feedback removed"}


# ── Bot-proposed lore entries ─────────────────────────────────────────────────


class BotLoreProposal(BaseModel):
    entry_type: str = Field(max_length=50)
    title: str = Field(max_length=200)
    body: str = Field(max_length=100000)
    linked_session_id: uuid.UUID | None = None
    proposed_for_entry_id: uuid.UUID | None = None


@router.post(
    "/bot/sessions/{session_id}/lore-proposals", status_code=status.HTTP_201_CREATED
)
async def bot_create_lore_proposals(
    session_id: uuid.UUID,
    proposals: list[BotLoreProposal],
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Create bot-proposed lore entries from a session transcript analysis."""
    from app.models.lore_entry import LoreType
    from app.services import lore_service

    session = await _live_session(db, session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that session. Check the link and try again.",
        )

    for p in proposals:
        try:
            LoreType(p.entry_type)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"“{p.entry_type}” isn't a page type. Use one of: {[t.value for t in LoreType]}.",
            )

    proposal_dicts = [p.model_dump() for p in proposals]
    created = await lore_service.create_bot_lore_proposals(
        db, session.campaign_id, session_id, proposal_dicts
    )
    return {"detail": f"{len(created)} proposal(s) created", "count": len(created)}


# ── Safety: /concern (O13, D160, #736) ──────────────────────────────────────


async def _campaign_for_concern(
    db: AsyncSession,
    user_id: uuid.UUID,
    guild_id: str | None,
    campaign_id: uuid.UUID | None,
) -> Campaign:
    """Which campaign a Discord `/concern` means, and check the sender belongs
    to it — a verified platform link is not itself membership.

    In a server, the same rule as every other guild-scoped command (O9): the
    guild's one campaign, or *campaign_id* from a prior autocomplete pick when
    it has more than one. In a DM there is no guild, so *campaign_id* is
    required unless the linked person happens to belong to exactly one
    campaign, in which case that is the obvious answer.
    """
    campaign: Campaign | None = None
    if guild_id:
        campaign = await _resolve_guild_campaign(db, guild_id, campaign_id=campaign_id)
        if campaign is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No Wayside Table campaign is linked to this Discord server.",
            )
    elif campaign_id is not None:
        campaign = await db.get(Campaign, campaign_id)
        if campaign is None or campaign.deleted_at is not None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Wayside Table can't find that campaign. Check the link and try again.",
            )
    else:
        campaigns = (
            (
                await db.execute(
                    select(Campaign)
                    .join(CampaignMember, CampaignMember.campaign_id == Campaign.id)
                    .where(
                        CampaignMember.user_id == user_id,
                        Campaign.deleted_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        if len(campaigns) == 1:
            campaign = campaigns[0]
        elif not campaigns:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="You aren't a member of any Wayside Table campaign.",
            )
        else:
            names = ", ".join(sorted(c.name for c in campaigns))
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Which campaign? You're in more than one: {names}.",
            )

    is_member = await db.scalar(
        select(CampaignMember.user_id).where(
            CampaignMember.campaign_id == campaign.id,
            CampaignMember.user_id == user_id,
        )
    )
    if is_member is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You aren't a member of that campaign.",
        )
    return campaign


class BotSafetySubmissionRequest(BaseModel):
    """`/concern`'s body. *guild_id* is set when run in a server, *campaign_id*
    when an ambiguous choice (either the server's, or a DM's) has already been
    made; a DM with neither relies on the sender belonging to one campaign."""

    guild_id: str | None = None
    campaign_id: uuid.UUID | None = None
    discord_user_id: str = Field(max_length=30)
    text: str = Field(max_length=SAFETY_SUBMISSION_TEXT_MAX)
    session_number: int | None = None


@router.post(
    "/bot/safety/submissions",
    response_model=SafetySubmissionSent,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("30/hour", key_func=get_discord_sender_key)
async def bot_safety_submission(
    request: Request,
    data: BotSafetySubmissionRequest,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SafetySubmissionSent:
    """`/concern` (O13, D160, IS-211, #736): what a player sends here reaches
    only the GMs, never a channel — the same anonymous queue the web's Table
    rules & safety flag uses (``app.routers.safety``).

    **Anonymous the same way.** The row this writes carries no sender
    (``safety_service.submit``). *discord_user_id* is used only to resolve
    which campaign to write to and to check the sender belongs to it; it is
    never stored, logged, or echoed back — it travels in the body, never the
    path, and this route is kept out of the access log the same way as the
    web one (``app.logging_config.UNLOGGED_PATHS``).
    """
    text = data.text.strip()
    if not text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="What you send can't be empty.",
        )
    if len(text) > SAFETY_SUBMISSION_TEXT_MAX:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"What you send can be at most {SAFETY_SUBMISSION_TEXT_MAX} characters.",
        )

    link = await _get_verified_discord_link(db, data.discord_user_id)
    if link is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "Your Discord account isn't linked to Wayside Table yet. Run /link first."
            ),
        )

    campaign = await _campaign_for_concern(
        db, link.user_id, data.guild_id, data.campaign_id
    )

    session_id: uuid.UUID | None = None
    if data.session_number is not None:
        session_id = await db.scalar(
            select(Session.id).where(
                Session.campaign_id == campaign.id,
                Session.number == data.session_number,
            )
        )
        if session_id is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"There's no Session {data.session_number} in {campaign.name}.",
            )

    await safety_service.submit(
        db, campaign, kind=SAFETY_CONCERN, text=text, session_id=session_id
    )
    await db.commit()
    return SafetySubmissionSent()


# ── /ask endpoint ─────────────────────────────────────────────────────────────


class AskRequest(BaseModel):
    question: str
    # Who is asking, for the daily limit (#1820, D418). Additive: a bot from
    # before 5.6.0 sends nobody, and isn't counted.
    discord_user_id: str | None = Field(default=None, max_length=32)
    # Which channel the question was asked in, and/or an explicit campaign
    # (O9, #736): how ``/ask`` resolves which campaign is meant in a guild
    # that binds more than one — see ``_resolve_guild_campaign``. Both
    # optional and additive: a guild with exactly one campaign resolves the
    # same whether or not an older bot sends either.
    channel_id: str | None = None
    campaign_id: uuid.UUID | None = None


class AskSource(BaseModel):
    """One session an ``/ask`` answer was drawn from (O16, #736)."""

    number: int | None = None
    title: str | None = None


class AskResponse(BaseModel):
    answer: str
    sessions_searched: int
    lore_entries_searched: int = 0
    # The sessions fed to the model as context (O16) — not what the model
    # claims it used, because only Wayside Table can say that reliably; the AI
    # writes no session numbers or times of its own. Additive: an older bot
    # ignores the field and shows the answer without it.
    sources: list[AskSource] = Field(default_factory=list)
    #: True when the model ran out of output budget mid-answer (#426). Prose is
    #: returned rather than raised — half an answer beats none — but that is
    #: only defensible while the reader can *see* it was cut, and unlike the
    #: summary path there is no SummarisationRun to record it on. Additive with
    #: a default, so an older bot ignores it and no contract bump is needed.
    truncated: bool = False
    #: Why there is no real answer, when there is not one (#373). The bot's
    #: "no session recordings yet" branch was dead code: this endpoint returns
    #: prose in that case ("No session summaries are available yet…"), so the
    #: bot's ``if not answer`` test never fired and a brand-new campaign got a
    #: sentence that reads like an answer instead of the instruction to record
    #: a session. ``"no_transcripts"``: nothing has been summarised.
    #: ``"awaiting_approval"`` (D96): summaries exist and no GM has approved
    #: one yet, so there is nothing the bot may answer from. Additive with a
    #: default — an older bot ignores it and shows the prose.
    reason: str | None = None


async def ask_lore_context(db: AsyncSession, campaign_id) -> list[dict]:
    """The wiki as ``/ask`` may use it (lane 8).

    Capped well above what answer_question will actually use so it has
    something to rank (#340) — but capped, because this used to load an
    entire campaign wiki into memory to build one prompt, and a wiki has no
    upper bound.

    An answer is posted to a channel, so only what everyone at the table
    reads goes in: pages whose audience is the table, and of each only the
    table's view of the text, every block removed.
    """
    from sqlalchemy import select

    from app.models.lore_entry import LoreEntry
    from app.services import pronoun_context, wiki_audience

    rows = await db.execute(
        select(LoreEntry)
        .where(
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.proposed_by_bot == False,  # noqa: E712
            # A trashed entry must not answer a player's question (#408).
            LoreEntry.deleted_at.is_(None),
            wiki_audience.sql_table_pages(),
        )
        .order_by(LoreEntry.entry_type, LoreEntry.title)
        .limit(_ASK_LORE_FETCH_LIMIT)
    )
    return [
        {
            "type": e.entry_type,
            "title": wiki_audience.table_title(e),
            "body": wiki_audience.table_text(e),
            # The page's own pronouns, beside its title in the prompt (#999).
            # These are all the table's pages, so each is what any player
            # reads on the page itself.
            **pronoun_context.page_field(e),
        }
        for e in rows.scalars().all()
    ]


@router.post(
    "/bot/guilds/{guild_id}/sessions/ask",
    response_model=AskResponse,
)
async def bot_ask_question(
    guild_id: str,
    data: AskRequest,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AskResponse:
    """Answer a campaign Q&A question using recent session summaries as context.

    *channel_id* and *campaign_id* resolve which campaign is meant when the
    guild binds more than one (O9); the question is answered from that
    campaign's sessions alone, never a union across several.
    """
    from app.services import ask_limit
    from app.services.ask_service import answer_question
    from app.services.settings_service import get_llm_config

    campaign = await _resolve_guild_campaign(
        db, guild_id, channel_id=data.channel_id, campaign_id=data.campaign_id
    )
    if campaign is None:
        return AskResponse(
            answer="No session summaries are available yet for this campaign.",
            sessions_searched=0,
            reason="no_transcripts",
        )

    # Before the answers that need no AI: with it off, there is no /ask (#1857).
    await ai_use.refuse_if_off(db, campaign.id)

    # Fetch up to 10 completed sessions with summaries cleared for Discord
    # (app.services.discord_summary). The answer is posted to the channel, so
    # a summary not yet cleared must not be what it is drawn from (D96) —
    # paraphrased is still published.
    session_objs = list(
        (
            await db.execute(
                select(Session)
                .where(
                    Session.campaign_id == campaign.id,
                    Session.status == SessionStatus.completed,
                    Session.summary.isnot(None),
                    summary_cleared_for_discord_sql(),
                )
                .order_by(Session.confirmed_time.desc())
                .limit(10)
            )
        )
        .scalars()
        .all()
    )
    if not session_objs:
        # Two different empties, and the bot says different things about
        # them: nothing recorded yet ("record a session"), or summaries that
        # exist and are waiting for the GM ("ask your GM").
        awaiting = await db.scalar(
            select(func.count())
            .select_from(Session)
            .where(
                Session.campaign_id == campaign.id,
                Session.status == SessionStatus.completed,
                Session.summary.isnot(None),
                ~summary_cleared_for_discord_sql(),
            )
        )
        if awaiting:
            return AskResponse(
                answer=(
                    "This campaign's session summaries are waiting for the GM "
                    "to approve them."
                ),
                sessions_searched=0,
                reason="awaiting_approval",
            )
        return AskResponse(
            answer="No session summaries are available yet for this campaign.",
            sessions_searched=0,
            reason="no_transcripts",
        )

    # Resolved *after* the campaign is known, not before, because which LLM
    # answers a question now depends on whose campaign is asking (#128). The
    # ordering has one visible consequence: a guild with no summaries and no
    # LLM configured now gets "no session summaries are available yet" instead
    # of "LLM endpoint not configured". That is the more accurate of the two —
    # there is nothing to answer from either way — and the response shape is
    # unchanged, so no bot contract bump.
    llm_cfg = await get_llm_config(db, campaign_id=campaign.id)
    if llm_cfg is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No LLM endpoint is set. An admin sets one in Admin → AI models.",
        )

    await ai_use.ask(db, campaign.id, "ask", llm_cfg)

    # Counted only once there is something to answer from and a model to ask.
    await ask_limit.charge(db, data.discord_user_id)

    campaign_name = campaign.name
    summaries = [
        {"title": display_title(s), "summary": s.summary} for s in session_objs
    ]

    lore_entries = await ask_lore_context(db, campaign.id)

    # The characters' pronouns (#999): the summaries an answer is drawn from
    # are about them. No player's — there is no transcript here, the answer is
    # about the story, and it is posted to a channel. A wiki page's own are on
    # its entry.
    from app.services import pronoun_context

    pronoun_notes = await pronoun_context.notes(
        db, campaign.id, players=False, context=f"ask guild_id={guild_id}"
    )

    try:
        async with usage_service.recorded(campaign.id, "ask", llm_cfg):
            result = await answer_question(
                data.question,
                summaries,
                campaign_name,
                llm_cfg,
                lore_entries=lore_entries or None,
                pronoun_notes=pronoun_notes,
            )
    except Exception:
        # The exception text can carry internal endpoint URLs and config.
        logger.exception("Bot /ask LLM request failed (guild_id=%s)", guild_id)
        await ask_limit.give_back(data.discord_user_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Wayside Table's request to the LLM failed. Try again.",
        )

    return AskResponse(
        answer=result.text,
        sessions_searched=len(summaries),
        lore_entries_searched=len(lore_entries),
        truncated=result.truncated,
        sources=[AskSource(number=s.number, title=s.title) for s in session_objs],
    )


# ── Handouts (lane 8 PR 5, #734, §3.8) ──────────────────────────────────────
#
# Additive: a bot older than this release simply never calls it, and no
# existing shape changes, so BOT_CONTRACT_VERSION stays 2 (headline 15).


@router.get("/bot/files/{file_id}")
async def bot_get_file(
    file_id: uuid.UUID,
    _: None = Depends(require_bot_auth),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The bytes of a handout's attachment, for the bot to post to Discord
    or DM (D61).

    Bot-auth only, like every other ``/api/bot/*`` route — there is no
    per-reader audience check here, because the bot only ever asks for a
    file after the backend itself decided to show it (a live
    ``ShelfReveal``): the check already happened when the reveal was made,
    and revoking it (§2.10) stops the backend from *asking* the bot to post
    it again, rather than gating this read. 404 for an attachment id that
    doesn't exist, or whose file is missing from the shared volume — the bot
    logs neither, since a wrong id here means a bug, not a secret.
    """
    from fastapi.responses import FileResponse

    from app.models.lore_entry import LoreAttachment, LoreEntry
    from app.services import files_service

    attachment = await db.get(LoreAttachment, file_id)
    if attachment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )

    entry = await db.get(LoreEntry, attachment.lore_entry_id)
    if (
        entry is None
        or await campaign_service.get_live_campaign(db, entry.campaign_id) is None
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    path = files_service.absolute_path(entry.campaign_id, attachment.path)
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )

    return FileResponse(path, filename=path.name)
