"""User-facing API routes."""

import logging
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Cookie,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.cookies import PROOF_COOKIE, SESSION_COOKIE
from app.auth.dependencies import (
    get_current_user,
    require_admin,
    require_recent_proof,
)
from app.config import settings
from app.database import get_db
from app.limiter import limiter
from app.models.campaign import Campaign, CampaignMember
from app.models.platform_link import PlatformType
from app.models.user import User
from app.providers.asr_openai import AsrModelNotConfigured
from app.providers.registry import (
    ASR_PROVIDERS,
    LLM_PROVIDERS,
    resolve_asr_provider,
    sniff_asr_provider,
    sniff_llm_provider,
)
from app.routers.sign_in import typed_address
from app.schemas.attention import AttentionResponse
from app.schemas.calendar import CalendarFeedResponse
from app.schemas.home import HomeResponse
from app.schemas.session_feedback import StarWishResponse
from app.schemas.user import UserResponse, UserUpdate
from app.services.url_policy_service import (
    normalize_service_url,
    same_service_address,
)
from app.services import (
    account_deletion_service,
    admin_service,
    attention_service,
    audit_service,
    availability_service,
    home_service,
    ownership_service,
    platform_link_service,
    session_feedback_service,
    settings_service,
    sign_in_address,
    user_service,
)
from app.schemas.availability import (
    AbsenceCreate,
    AbsenceResponse,
    WeeklyAvailabilityResponse,
    WeeklyAvailabilityUpdate,
)


# ── Admin response schemas (inline — small enough not to warrant a separate file)


class CampaignStatResponse(BaseModel):
    campaign_id: uuid.UUID
    campaign_name: str
    role: str
    joined_at: datetime
    session_count: int
    attended_count: int

    model_config = {"from_attributes": True}


class UserDetailResponse(BaseModel):
    user: UserResponse
    campaigns: list[CampaignStatResponse]

    model_config = {"from_attributes": True}


class SmtpConfigRequest(BaseModel):
    host: str = ""
    port: int = 587
    username: str = ""
    password: str = ""
    from_address: str = ""
    use_tls: bool = True


class NotificationSettingsRequest(BaseModel):
    smtp: SmtpConfigRequest | None = None
    # Sign-in codes the whole server may email in an hour (#1148).
    sign_in_codes_an_hour: int | None = None


class SmtpConfigResponse(BaseModel):
    host: str
    port: int
    username: str
    from_address: str
    use_tls: bool
    configured: bool  # True if host is non-empty; password is never returned
    password_set: bool


class NotificationSettingsResponse(BaseModel):
    smtp: SmtpConfigResponse
    # None on a server that doesn't sign people in with emailed codes.
    sign_in_codes_an_hour: int | None = None
    # Codes go through it, so there only the server's owner can change it (#1148).
    can_change_smtp: bool = True


# ── Platform link schemas ──────────────────────────────────────────────────────


class PlatformLinkResponse(BaseModel):
    platform: str
    platform_user_id: str
    linked_at: datetime
    verified_at: datetime | None

    model_config = {"from_attributes": True}


class PlatformLinkCreate(BaseModel):
    platform: Literal["discord", "matrix"]
    platform_user_id: str


# ── Bot settings schemas ───────────────────────────────────────────────────────


class BotSettingsRequest(BaseModel):
    """One save of the bot and AI settings.

    A field that is not sent is kept. An address or a model that is sent blank
    is cleared (#1679); ``bot_url``, the providers and the keys have their own
    meaning for blank, below.
    """

    # Blank keeps the stored address: the bot cannot work without one.
    bot_url: str = ""
    # A blank key keeps the stored one while its address stays the same.
    # Clearing one is explicit, as it is for a campaign's own keys.
    whisper_endpoint_url: str = ""
    whisper_api_key: str = ""
    llm_endpoint_url: str = ""
    llm_api_key: str = ""
    clear_whisper_key: bool = False
    clear_llm_key: bool = False
    llm_model: str = ""
    # Usable context window in tokens. 0 or None = infer from the model, or fall
    # back to a conservative default. Needed explicitly for self-hosted
    # llama.cpp, whose usable window is --ctx-size divided by --parallel and
    # cannot be inferred from outside the server (#331, #336).
    llm_context_tokens: int | None = None
    # Explicit provider selection (#351). "" keeps whatever is stored; the
    # sentinel "auto" clears it back to guessing from the URL. Without the
    # sentinel there would be no way to undo a selection, because blank already
    # means "preserve" throughout this endpoint.
    llm_provider: str = ""
    # Same three-state convention on the ASR side (#128). Named for the job —
    # the choice is which speech-to-text service, not which Whisper build — and
    # matching ``ASR_PROVIDERS`` / ``resolve_asr_provider`` rather than the
    # ``whisper_*`` spelling of the endpoint fields around it.
    asr_provider: str = ""
    # The transcription model, for a provider that takes one. The bundled server
    # ignores it entirely.
    asr_model: str = ""
    # VAD silence trimming (None = leave existing value untouched).
    vad_trim_enabled: bool | None = None
    vad_min_silence_ms: int | None = None
    vad_noise_floor_db: int | None = None
    # May a GM point their campaign at their own AI providers? (#128) None
    # leaves it alone, like the VAD fields. Off unless an admin says otherwise:
    # it lets a non-admin cause this instance to make outbound requests to a
    # host of their choosing, which is the operator's decision to make.
    allow_campaign_ai_overrides: bool | None = None
    # /ask questions for each person in a day (#1820, D418); 0 is no limit.
    ask_daily_limit: int | None = None
    # The two pipeline modes, so that the page saves in one request and a
    # refusal leaves nothing half saved (#1622). None leaves each alone.
    summarisation_mode: str | None = None
    lore_pipeline_mode: str | None = None


class BotSettingsResponse(BaseModel):
    bot_url: str
    whisper_endpoint_url: str
    whisper_api_key_set: bool
    whisper_configured: bool
    llm_endpoint_url: str
    llm_api_key_set: bool
    llm_model: str
    llm_context_tokens: int
    llm_configured: bool
    # "" means the provider is being guessed from the URL. The *_resolved and
    # *_choices fields let the admin UI show what the guess landed on and offer
    # the alternatives without hardcoding a provider list in the front end —
    # the registry is the single source of truth for what exists (#351).
    llm_provider: str
    llm_provider_resolved: str
    llm_provider_choices: list[str]
    asr_provider: str
    asr_provider_resolved: str
    asr_provider_choices: list[str]
    asr_model: str
    api_key_configured: bool
    vad_trim_enabled: bool
    vad_min_silence_ms: int
    vad_noise_floor_db: int
    allow_campaign_ai_overrides: bool
    ask_daily_limit: int
    summarisation_mode: str
    lore_pipeline_mode: str


logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)) -> User:
    """Return the currently authenticated user's profile."""
    return current_user


@router.get("/me/attention", response_model=AttentionResponse)
async def get_my_attention(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AttentionResponse:
    """Everything currently waiting on the signed-in user, across campaigns (#368).

    An aggregate rather than five client-side calls: the dashboard would
    otherwise fan out one request per campaign per kind before it could decide
    whether to render anything at all.

    An empty ``items`` is the ordinary answer and is not an error — the
    dashboard renders no section rather than an empty box.
    """
    return AttentionResponse(
        items=await attention_service.get_attention_items(db, current_user.id)
    )


@router.get("/me/home", response_model=HomeResponse)
async def get_my_home(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> HomeResponse:
    """Everything Home draws about this person's campaigns (#727, HOME-1/HOME-4).

    A read model shaped to the page rather than to the tables: a card per
    active campaign with what is happening this week and what happened last
    time, the archived ones, and the bin. Home used to build this from the
    campaign list plus one next-session request per campaign plus the trash —
    N+2 round trips that still could not say "being played now" or "voting on a
    time", because next-session only ever answered about confirmed sessions.

    Membership is the whole of the permission: campaigns the caller is in, and
    nothing else. Three empty lists is a perfectly ordinary answer — a person
    with no campaigns is exactly who Home's "You are not in a campaign yet" is
    for — and is not an error.
    """
    return await home_service.get_home(db, current_user.id)


@router.get("/me/star-wish", response_model=StarWishResponse)
async def get_my_star_wish(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> StarWishResponse:
    """The sessions Home should ask about, or nothing (#727, IS-213, #980).

    *"Session 13, last night: one star, one wish?"* — for each campaign the
    signed-in person plays in, its most recently completed session held within
    the last 36 hours that they have not already answered or waved away; all
    of them at once in `prompts`, newest first, so a player in two campaigns
    that both played is asked about both side by side rather than one after
    the other. Never a session they ran: a GM is asked nothing about their
    own game, and a campaign where they are the GM is not asked about at all.

    `prompt` is the first of `prompts`, for a client that reads one. An empty
    list (`prompt: null`) is the ordinary answer and is not an error — Home
    renders nothing at all rather than an empty card. There is no second ask
    and no notification: the prompt is gone tomorrow either way (IS-216),
    which is why nothing here is dismissible-and-remembered beyond the row the
    POST writes.
    """
    prompts = await session_feedback_service.get_prompts(db, current_user.id)
    return StarWishResponse(prompt=prompts[0] if prompts else None, prompts=prompts)


async def _campaign_owner_conflict_response(
    db: AsyncSession, exc: account_deletion_service.CampaignOwnerError
) -> JSONResponse:
    """The 409 body listing every campaign they own, and what the person needs to
    decide about each: who else would lose it, and whether it is in the trash."""
    ids = [cid for cid, _ in exc.campaigns]
    members = dict(
        (
            await db.execute(
                select(CampaignMember.campaign_id, func.count())
                .join(Campaign, Campaign.id == CampaignMember.campaign_id)
                .where(
                    CampaignMember.campaign_id.in_(ids),
                    CampaignMember.user_id != Campaign.owner_id,
                )
                .group_by(CampaignMember.campaign_id)
            )
        ).all()
    )
    trashed = set(
        await db.scalars(
            select(Campaign.id).where(
                Campaign.id.in_(ids), Campaign.deleted_at.is_not(None)
            )
        )
    )
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "detail": (
                "You own one or more campaigns. Transfer ownership of each to "
                "another member first."
            ),
            "campaigns": [
                {
                    "id": str(cid),
                    "name": name,
                    "other_members": members.get(cid, 0),
                    "in_trash": cid in trashed,
                }
                for cid, name in exc.campaigns
            ],
            "trash_days": await settings_service.get_trash_retention_days(db),
        },
    )


@router.delete("/me")
async def delete_my_account(
    delete_campaign: Annotated[
        list[uuid.UUID],
        Query(
            max_length=1000,
            description="A campaign they own, to delete with the account. Repeat it "
            "for each.",
        ),
    ] = [],
    current_user: User = Depends(require_recent_proof),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Delete the caller's own account (self-service).

    Personal data is removed and authored/historical contributions are
    anonymized to the reserved "Deleted user". Refused with 409 while the caller
    owns a campaign (#644) that isn't named in ``delete_campaign`` (#1872), is the only administrator (#835), is the
    server's owner (D68), or has a campaign import in progress (#1054). On success returns 204 — the session cookie is now
    invalid because the user no longer exists.
    """
    try:
        await account_deletion_service.delete_user_account(
            db,
            current_user,
            actor_id=current_user.id,
            delete_campaigns=set(delete_campaign),
        )
    except account_deletion_service.CampaignOwnerError as exc:
        return await _campaign_owner_conflict_response(db, exc)
    except (
        account_deletion_service.LastAdminError,
        account_deletion_service.ServerOwnerError,
        account_deletion_service.ImportUnderWayError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Platform links ────────────────────────────────────────────────────────────


@router.get("/me/platform-links", response_model=list[PlatformLinkResponse])
async def get_platform_links(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[PlatformLinkResponse]:
    """Return all platform links for the current user."""
    links = await platform_link_service.get_links(db, current_user.id)
    return [PlatformLinkResponse.model_validate(link) for link in links]


@router.post(
    "/me/platform-links",
    response_model=PlatformLinkResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_platform_link(
    data: PlatformLinkCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> PlatformLinkResponse:
    """Link (or re-link) a platform account to the current user."""
    platform = PlatformType(data.platform)
    if platform == PlatformType.discord:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Link your Discord account with the bot's /link command, so Wayside Table can verify it."
            ),
        )

    try:
        link = await platform_link_service.upsert_link(
            db, current_user.id, platform, data.platform_user_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return PlatformLinkResponse.model_validate(link)


@router.delete("/me/platform-links/{platform}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_platform_link(
    platform: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Unlink a platform account from the current user."""
    try:
        platform_type = PlatformType(platform)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Wayside Table doesn't support the platform “{platform}”.",
        )
    try:
        await platform_link_service.delete_link(db, current_user.id, platform_type)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.patch("/me", response_model=UserResponse)
@limiter.limit("30/minute")
async def update_me(
    request: Request,
    data: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    """Update the current user's profile (display name override, pronouns, timezone).

    ``recap_email_opt_in`` is the one field that is no longer only a column:
    it is the ``(recaps, email)`` cell of the notification grid under its old
    name (#655, moved there by ``b8c9d0e1f2a3`` when D48 gave recaps their own
    row). Writing it here writes the grid row too, so the two names for one
    fact cannot disagree about the same person. The column stays until nothing
    reads it.
    """
    updated = await user_service.update_user(db, current_user, data)
    if data.recap_email_opt_in is not None:
        from app.services import notification_settings_service

        await notification_settings_service.set_channel(
            db, updated, "recaps", "email", data.recap_email_opt_in
        )
        await db.commit()
    return updated


# ── Calendar feed (issue #107 Phase A) ──────────────────────────────────────────


def _feed_url(token: str) -> str:
    return f"{settings.app_url}/calendar/feed/{token}.ics"


@router.get("/me/calendar-feed", response_model=CalendarFeedResponse)
async def get_my_calendar_feed(
    current_user: User = Depends(get_current_user),
) -> CalendarFeedResponse:
    """Return the caller's current calendar feed token/URL, if generated."""
    if not current_user.calendar_feed_token:
        return CalendarFeedResponse(token=None, feed_url=None)
    return CalendarFeedResponse(
        token=current_user.calendar_feed_token,
        feed_url=_feed_url(current_user.calendar_feed_token),
    )


@router.post("/me/calendar-feed", response_model=CalendarFeedResponse)
async def generate_my_calendar_feed(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CalendarFeedResponse:
    """Generate (or rotate) the caller's calendar feed token.

    Rotating immediately revokes the old feed URL — lookups are by exact
    token match, so the previous token simply stops resolving.
    """
    import secrets

    current_user.calendar_feed_token = secrets.token_urlsafe(24)
    await db.commit()
    return CalendarFeedResponse(
        token=current_user.calendar_feed_token,
        feed_url=_feed_url(current_user.calendar_feed_token),
    )


@router.delete("/me/calendar-feed", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_my_calendar_feed(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Revoke the caller's calendar feed — the subscribed URL stops working."""
    current_user.calendar_feed_token = None
    await db.commit()


# ── Standing availability (interpreted in the caller's own timezone) ────────────


@router.get("/me/availability", response_model=WeeklyAvailabilityResponse)
async def get_my_availability(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> WeeklyAvailabilityResponse:
    """Return the caller's recurring weekly availability windows."""
    rows = await availability_service.get_weekly_availability(db, current_user.id)
    return WeeklyAvailabilityResponse(
        windows=[
            {
                "weekday": r.weekday,
                "start_time": r.start_time,
                "end_time": r.end_time,
            }
            for r in rows
        ]
    )


@router.put("/me/availability", response_model=WeeklyAvailabilityResponse)
async def replace_my_availability(
    data: WeeklyAvailabilityUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> WeeklyAvailabilityResponse:
    """Replace the caller's entire weekly availability set."""
    rows = await availability_service.replace_weekly_availability(
        db,
        current_user.id,
        [(w.weekday, w.start_time, w.end_time) for w in data.windows],
    )
    return WeeklyAvailabilityResponse(
        windows=[
            {
                "weekday": r.weekday,
                "start_time": r.start_time,
                "end_time": r.end_time,
            }
            for r in rows
        ]
    )


@router.get("/me/absences", response_model=list[AbsenceResponse])
async def get_my_absences(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[AbsenceResponse]:
    """Return the caller's recorded absences (earliest first)."""
    rows = await availability_service.list_absences(db, current_user.id)
    return [AbsenceResponse.model_validate(r) for r in rows]


@router.post(
    "/me/absences",
    response_model=AbsenceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_my_absence(
    data: AbsenceCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AbsenceResponse:
    """Record a dated absence for the caller."""
    row = await availability_service.create_absence(
        db, current_user.id, data.start_date, data.end_date, data.note
    )
    return AbsenceResponse.model_validate(row)


@router.delete("/me/absences/{absence_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_absence(
    absence_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Delete one of the caller's absences."""
    deleted = await availability_service.delete_absence(db, current_user.id, absence_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that absence. Check the link and try again.",
        )


# ── Admin endpoints ────────────────────────────────────────────────────────────


@router.get("/admin/users", response_model=list[UserResponse])
async def admin_list_users(
    admins_only: bool = Query(False),
    limit: int | None = Query(None, ge=1, le=100_000),
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[User]:
    """Return all users, or the first ``limit`` of them (admin only)."""
    return await user_service.get_all_users(db, admins_only=admins_only, limit=limit)


@router.patch("/admin/users/{user_id}/admin", response_model=UserResponse)
async def admin_set_admin(
    user_id: uuid.UUID,
    is_admin: bool,
    current_user: User = Depends(require_admin),
    _: User = Depends(require_recent_proof),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    """Grant or revoke admin status for a user (admin only).

    Refused with 409 if this would leave zero administrators (#835) — whether
    the target is the caller or someone else — or if the target is the
    server's owner (D68): the owner cannot stop being an administrator
    without first handing the server on, regardless of how many other
    administrators there are.
    """
    from sqlalchemy import select

    result = await db.execute(select(User).where(User.id == user_id))
    target = result.scalar_one_or_none()
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that person. Check the link and try again.",
        )
    if target.is_system:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You can't change Wayside Table's system user.",
        )
    if not is_admin and target.is_server_owner:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The server's owner can't stop being an administrator. Hand the server on first."
            ),
        )
    if not is_admin and target.is_admin:
        admin_count = await user_service.count_admins(db, lock=True)
        if admin_count <= 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "This is the only administrator. Make someone else an "
                    "administrator first."
                ),
            )
    updated = await user_service.set_admin(db, target, is_admin)
    action = "granted" if is_admin else "revoked"
    await audit_service.log_event(
        db,
        event=f"admin.role.{action}",
        description=f"Admin {action} for user {target.effective_display_name} ({target.id})",
        actor_id=current_user.id,
        context={"target_user_id": str(user_id), "is_admin": is_admin},
    )
    await db.commit()
    return updated


@router.delete("/admin/users/{user_id}")
async def admin_delete_user(
    user_id: uuid.UUID,
    current_user: User = Depends(require_admin),
    _: User = Depends(require_recent_proof),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Delete a user account (admin only), same cascade as self-service.

    404 if unknown, 400 for the reserved system/tombstone user, 409 if the user
    owns any campaign (#644) — the admin can reassign each one with
    ``PUT /api/admin/campaigns/{id}/owner`` first — is the only administrator
    (#835), or is the server's owner (D68) — hand the server on first.
    """
    from sqlalchemy import select

    result = await db.execute(select(User).where(User.id == user_id))
    target = result.scalar_one_or_none()
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that person. Check the link and try again.",
        )
    if target.is_system:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You can't delete Wayside Table's system user.",
        )
    try:
        await account_deletion_service.delete_user_account(
            db, target, actor_id=current_user.id
        )
    except account_deletion_service.CampaignOwnerError as exc:
        return await _campaign_owner_conflict_response(db, exc)
    except (
        account_deletion_service.LastAdminError,
        account_deletion_service.ServerOwnerError,
        account_deletion_service.ImportUnderWayError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class SignInAddressIn(BaseModel):
    email: str = Field(max_length=500)


@router.put("/admin/users/{user_id}/sign-in-address", response_model=UserResponse)
async def admin_set_sign_in_address(
    user_id: uuid.UUID,
    body: SignInAddressIn,
    tell: BackgroundTasks,
    current_user: User = Depends(require_admin),
    _: User = Depends(require_recent_proof),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> UserResponse:
    """Give someone a new sign-in address (#1148, D421), for a person who has
    lost their email and has no other way in. Whoever has the address can open
    the account, so it is recorded, every device is signed out, and the old
    address is told.

    404 if unknown, or this server doesn't email codes. 400 for an address that
    isn't one, or your own account (Profile sends a code first). 403 for the
    server's owner, and unless you are the owner, for an administrator or
    someone who can still sign in with the identity provider. 409 when another account has the address.
    """
    if not settings.signs_in_with_email:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This server doesn't sign people in with emailed codes.",
        )
    target = await db.get(User, user_id)
    if target is None or target.is_system:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that person. Check the link and try again.",
        )
    if target.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Change your own address in Profile → Signing in.",
        )
    if target.is_server_owner:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the server's owner can change the owner's address.",
        )
    has_another_way = target.oidc_sub and settings.signs_in_with_provider
    if (target.is_admin or has_another_way) and not current_user.is_server_owner:
        who = (
            "an administrator"
            if target.is_admin
            else f"someone who can sign in with {settings.oidc_name.strip() or 'the identity provider'}"
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Only the server's owner can set a new address for {who}.",
        )
    address = typed_address(body.email)
    smtp = await settings_service.get_smtp_config(db)
    try:
        notices = await sign_in_address.set_by_administrator(db, target, address)
    except sign_in_address.AddressTaken as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    await audit_service.log_event(
        db,
        event="admin.user.sign_in_address_set",
        description=(
            f"New sign-in address set for user {target.effective_display_name} "
            f"({target.id})"
        ),
        actor_id=current_user.id,
        target_type="user",
        target_id=str(target.id),
    )
    await db.commit()
    await db.refresh(target)
    sign_in_address.send(tell, smtp, notices)
    return UserResponse.model_validate(target)


@router.get("/admin/users/{user_id}/details", response_model=UserDetailResponse)
async def admin_get_user_detail(
    user_id: uuid.UUID,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> UserDetailResponse:
    """Return a user's profile, campaign memberships, and attendance stats (admin only)."""
    detail = await admin_service.get_user_detail(db, user_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that person. Check the link and try again.",
        )
    return UserDetailResponse(
        user=UserResponse.model_validate(detail.user),
        campaigns=[
            CampaignStatResponse(
                campaign_id=c.campaign_id,
                campaign_name=c.campaign_name,
                role=c.role,
                joined_at=c.joined_at,
                session_count=c.session_count,
                attended_count=c.attended_count,
            )
            for c in detail.campaigns
        ],
    )


# ── The server's own owner (D68, IS-397, lane 9 A) ──────────────────────────
#
# Offers go through ``ownership_service``, which never commits: each route
# commits once after its audit entry, exactly as a campaign's ownership offer
# routes do (see ``app.routers.campaigns``).


async def _server_ownership_refusal(
    db: AsyncSession, exc: ownership_service.OwnershipError
) -> HTTPException:
    await db.commit()
    return HTTPException(status_code=exc.status_code, detail=str(exc))


class ServerOwnerOfferCreate(BaseModel):
    to_user_id: uuid.UUID


class ServerOwnerOfferResponse(BaseModel):
    id: uuid.UUID
    from_user_id: uuid.UUID
    to_user_id: uuid.UUID
    created_at: datetime
    expires_at: datetime

    model_config = {"from_attributes": True}


class ServerOwnerResponse(BaseModel):
    owner_id: uuid.UUID | None
    owner_name: str | None
    open_offer: ServerOwnerOfferResponse | None = None


async def _server_owner_response(db: AsyncSession) -> ServerOwnerResponse:
    owner = await ownership_service.get_server_owner(db)
    # A stale offer reads as gone without being resolved: this is a GET, and
    # the Beat task ``expire_ownership_offers`` does the resolving (#1178).
    offer = await ownership_service.get_open_server_offer(db, expire=False)
    return ServerOwnerResponse(
        owner_id=owner.id if owner else None,
        owner_name=owner.effective_display_name if owner else None,
        open_offer=(ServerOwnerOfferResponse.model_validate(offer) if offer else None),
    )


@router.get("/admin/server-owner", response_model=ServerOwnerResponse)
async def get_server_owner(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ServerOwnerResponse:
    """The server's owner, and any open offer to hand it on (admin only)."""
    return await _server_owner_response(db)


@router.post(
    "/admin/server-owner/offers",
    response_model=ServerOwnerOfferResponse,
    status_code=status.HTTP_201_CREATED,
)
async def offer_server_ownership(
    body: ServerOwnerOfferCreate,
    current_user: User = Depends(require_admin),
    _: User = Depends(require_recent_proof),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ServerOwnerOfferResponse:
    """The owner offers the server to another administrator. Owner only."""
    if not current_user.is_server_owner:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the server's owner can hand it on.",
        )
    try:
        offer = await ownership_service.create_server_offer(
            db, current_user, body.to_user_id
        )
    except ownership_service.OwnershipError as exc:
        raise await _server_ownership_refusal(db, exc)
    await audit_service.log_event(
        db,
        event="admin.server_owner.offered",
        description=f"Server ownership offered to user {body.to_user_id}",
        actor_id=current_user.id,
        target_type="user",
        target_id=str(body.to_user_id),
        context={"offer_id": str(offer.id), "expires_at": offer.expires_at.isoformat()},
    )
    await db.commit()
    return ServerOwnerOfferResponse.model_validate(offer)


@router.delete(
    "/admin/server-owner/offers/{offer_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def cancel_server_ownership_offer(
    offer_id: uuid.UUID,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """The owner withdraws the pending offer. Owner only."""
    if not current_user.is_server_owner:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the server's owner can withdraw this offer.",
        )
    try:
        offer = await ownership_service.cancel_server_offer(db, current_user)
    except ownership_service.OwnershipError as exc:
        raise await _server_ownership_refusal(db, exc)
    if offer.id != offer_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="There's no waiting server ownership offer with that ID.",
        )
    await audit_service.log_event(
        db,
        event="admin.server_owner.offer_cancelled",
        description="Server ownership offer canceled",
        actor_id=current_user.id,
        target_type="user",
        target_id=str(offer.to_user_id),
        context={"offer_id": str(offer.id)},
    )
    await db.commit()


@router.post(
    "/admin/server-owner/offers/{offer_id}/accept", response_model=UserResponse
)
async def accept_server_ownership_offer(
    offer_id: uuid.UUID,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    """The recipient accepts, and becomes the owner in the same transaction."""
    previous_owner = await ownership_service.get_server_owner(db)
    try:
        offer = await ownership_service.accept_server_offer(db, current_user)
    except ownership_service.OwnershipError as exc:
        raise await _server_ownership_refusal(db, exc)
    if offer.id != offer_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="There's no waiting server ownership offer with that ID.",
        )
    await audit_service.log_event(
        db,
        event="admin.server_owner.transferred",
        description=(
            f"Server ownership transferred from "
            f"{previous_owner.id if previous_owner else None} to {current_user.id}"
        ),
        actor_id=current_user.id,
        target_type="user",
        target_id=str(current_user.id),
        context={
            "offer_id": str(offer.id),
            "from_user_id": str(previous_owner.id) if previous_owner else None,
            "to_user_id": str(current_user.id),
        },
    )
    await db.commit()
    await db.refresh(current_user)
    return current_user


@router.post(
    "/admin/server-owner/offers/{offer_id}/decline",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def decline_server_ownership_offer(
    offer_id: uuid.UUID,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """The recipient declines. The owner is unchanged."""
    try:
        offer = await ownership_service.decline_server_offer(db, current_user)
    except ownership_service.OwnershipError as exc:
        raise await _server_ownership_refusal(db, exc)
    if offer.id != offer_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="There's no waiting server ownership offer with that ID.",
        )
    await audit_service.log_event(
        db,
        event="admin.server_owner.offer_declined",
        description="Server ownership offer declined",
        actor_id=current_user.id,
        target_type="user",
        target_id=str(current_user.id),
        context={"offer_id": str(offer.id)},
    )
    await db.commit()


# ── About this server (ADMIN-15, IS-389) ────────────────────────────────────


class SiteAboutRequest(BaseModel):
    server_name: str = ""
    operator_name: str = ""
    # The drawing has one "How to reach them" field; the server stores an
    # email and a link separately. Either shape is accepted here and filed
    # into the right storage field — never both from one string.
    contact: str = ""
    blurb: str = ""
    privacy_words: str = ""
    terms_url: str = ""
    privacy_url: str = ""
    show_numbers: bool = True


class SiteAboutResponse(BaseModel):
    server_name: str
    operator_name: str
    contact_email: str
    contact_url: str
    blurb: str
    privacy_words: str
    terms_url: str
    privacy_url: str
    show_numbers: bool


def _split_contact(contact: str) -> tuple[str, str]:
    """A typed contact is either an email or a link, never both.

    Files into ``contact_email`` unless it looks like a URL (has a scheme),
    in which case it goes into ``contact_url``. An empty string clears both.
    """
    value = contact.strip()
    if not value:
        return "", ""
    if "://" in value:
        return "", value
    return value, ""


def _page_address(typed: str, what: str) -> str:
    """The address of a page every visitor can be sent to, or ``""``."""
    value = typed.strip()
    if not value:
        return ""
    try:
        parts = urlsplit(value)
        ok = parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        ok = False
    if not ok or len(value) > 2000 or any(c.isspace() for c in value):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"The address of your {what} must start with https:// or http://.",
        )
    return value


@router.get("/admin/settings/about", response_model=SiteAboutResponse)
async def admin_get_site_about(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SiteAboutResponse:
    about = await settings_service.get_site_about(db)
    return SiteAboutResponse(**about.as_dict())


@router.put("/admin/settings/about", response_model=SiteAboutResponse)
async def admin_set_site_about(
    body: SiteAboutRequest,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SiteAboutResponse:
    """Publish "About this server" (ADMIN-15). Resets the public numbers cache
    so a changed ``show_numbers`` takes effect on the next front-door hit
    rather than waiting out the minute-long TTL."""
    contact_email, contact_url = _split_contact(body.contact)
    about = settings_service.SiteAbout(
        server_name=body.server_name.strip(),
        operator_name=body.operator_name.strip(),
        contact_email=contact_email,
        contact_url=contact_url,
        blurb=body.blurb.strip(),
        privacy_words=body.privacy_words.strip(),
        terms_url=_page_address(body.terms_url, "terms"),
        privacy_url=_page_address(body.privacy_url, "privacy policy"),
        show_numbers=body.show_numbers,
    )
    await settings_service.set_site_about(db, about)
    await audit_service.log_event(
        db,
        event="admin.about.updated",
        description="About this server updated",
        actor_id=current_user.id,
    )
    await db.commit()

    from app.routers.public import reset_site_numbers_cache

    reset_site_numbers_cache()
    return SiteAboutResponse(**about.as_dict())


# ── Who a GM can find by name (D56, IS-382) ─────────────────────────────────


class MemberSearchScopeRequest(BaseModel):
    scope: str


class MemberSearchScopeResponse(BaseModel):
    scope: str


@router.get(
    "/admin/settings/member-search-scope", response_model=MemberSearchScopeResponse
)
async def admin_get_member_search_scope(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MemberSearchScopeResponse:
    """Who a GM's "Add someone" may find by name (D56) — the radio cards'
    current setting. The getter has existed since #855; this is its first
    admin-facing read (lane 9, page 4a)."""
    return MemberSearchScopeResponse(
        scope=await settings_service.get_member_search_scope(db)
    )


@router.put(
    "/admin/settings/member-search-scope", response_model=MemberSearchScopeResponse
)
async def admin_set_member_search_scope(
    body: MemberSearchScopeRequest,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MemberSearchScopeResponse:
    try:
        scope = await settings_service.set_member_search_scope(db, body.scope)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    await audit_service.log_event(
        db,
        event="admin.member_search_scope.updated",
        description=f"Member search scope set to {scope!r}",
        actor_id=current_user.id,
        context={"scope": scope},
    )
    await db.commit()
    return MemberSearchScopeResponse(scope=scope)


# ── Pausing new accounts (#1152) ─────────────────────────────────────────────


class SignUps(BaseModel):
    paused: bool


@router.get("/admin/settings/sign-ups", response_model=SignUps)
async def admin_get_sign_ups(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SignUps:
    """Whether new accounts are paused."""
    return SignUps(paused=await settings_service.sign_ups_are_paused(db))


@router.put("/admin/settings/sign-ups", response_model=SignUps)
async def admin_pause_sign_ups(
    body: SignUps,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SignUps:
    """Pause new accounts, or take them again. People with an account, and
    people a campaign's invite link lets in, are never affected."""
    await settings_service.pause_sign_ups(db, body.paused)
    await audit_service.log_event(
        db,
        event="admin.sign_ups.updated",
        description="New accounts " + ("paused" if body.paused else "taken again"),
        actor_id=current_user.id,
        context={"paused": body.paused},
    )
    await db.commit()
    return body


# ── Audit log ──────────────────────────────────────────────────────────────────


class AuditLogEntryResponse(BaseModel):
    id: uuid.UUID
    created_at: datetime
    actor_id: uuid.UUID | None
    # "The system" when actor_id is null; "Deleted user" when it is set but no
    # longer resolves (actor_id is not a foreign key, on purpose — see the
    # model). Resolved per page, not stored.
    actor_name: str
    event: str
    description: str
    context: dict | None
    campaign_id: uuid.UUID | None
    campaign_name: str | None
    target_type: str | None
    target_id: str | None
    # A user's or campaign's name, when the target is one of those and it
    # still resolves; null otherwise (the client falls back to target_type).
    target_label: str | None

    model_config = {"from_attributes": True}

    @classmethod
    def from_resolved(
        cls, resolved: audit_service.ResolvedAuditEntry
    ) -> "AuditLogEntryResponse":
        e = resolved.entry
        return cls(
            id=e.id,
            created_at=e.created_at,
            actor_id=e.actor_id,
            actor_name=resolved.actor_name,
            event=e.event,
            description=e.description,
            context=e.context,
            campaign_id=e.campaign_id,
            campaign_name=resolved.campaign_name,
            target_type=e.target_type,
            target_id=e.target_id,
            target_label=resolved.target_label,
        )


@router.get("/admin/audit-log", response_model=list[AuditLogEntryResponse])
async def admin_get_audit_log(
    response: Response,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
    limit: int = Query(200, ge=1),
    offset: int = Query(0, ge=0),
    event: str | None = None,
    actor_id: uuid.UUID | None = None,
    campaign_id: uuid.UUID | None = None,
    actor: str | None = None,
    campaign: str | None = None,
    category: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> list[AuditLogEntryResponse]:
    """Return audit log entries (admin only), newest first, paginated.

    Optional filters:
    - event: prefix-match on the event name (e.g. "admin.role")
    - actor_id / campaign_id: filter by exact id, as before
    - actor: case-insensitive contains-match on the actor's current name
      (AD-134) — the id filters stay for anything that already links by id
    - campaign: case-insensitive contains-match on the campaign's current name
    - category: one of ``audit_service.CATEGORY_EVENT_PREFIXES`` ("Anything"
      is simply omitting this)
    - since / until: inclusive ISO-datetime bounds on created_at
    - limit: max entries to return per page (default 200, max 1000)
    - offset: number of entries to skip before returning results

    Reports the total matching count (ignoring limit/offset) in the
    ``X-Total-Count`` response header. ``actor_name``, ``campaign_name`` and
    ``target_label`` are resolved per page (AD-139), not stored.
    """
    limit = min(limit, 1000)
    filters: dict[str, Any] = {
        "event_filter": event,
        "actor_id": actor_id,
        "campaign_id": campaign_id,
        "actor_name": actor,
        "campaign_name": campaign,
        "category": category,
        "since": since,
        "until": until,
    }
    total = await audit_service.count_events(db, **filters)
    response.headers["X-Total-Count"] = str(total)
    entries = await audit_service.get_recent_events(
        db, limit=limit, offset=offset, **filters
    )
    resolved = await audit_service.resolve_names(db, entries)
    return [AuditLogEntryResponse.from_resolved(r) for r in resolved]


async def _can_change_smtp(db: AsyncSession, user: User) -> bool:
    """Whoever runs the mail server can read every sign-in code, so could open
    any account, the owner's included."""
    if not settings.signs_in_with_email or user.is_server_owner:
        return True
    return await ownership_service.get_server_owner(db) is None


async def _notification_settings_response(
    db: AsyncSession, user: User
) -> NotificationSettingsResponse:
    smtp_cfg = await settings_service.get_smtp_config(db)
    return NotificationSettingsResponse(
        smtp=SmtpConfigResponse(
            host=smtp_cfg.host if smtp_cfg else "",
            port=smtp_cfg.port if smtp_cfg else 587,
            username=smtp_cfg.username if smtp_cfg else "",
            from_address=smtp_cfg.from_address if smtp_cfg else "",
            use_tls=smtp_cfg.use_tls if smtp_cfg else True,
            configured=bool(smtp_cfg and smtp_cfg.host),
            password_set=bool(smtp_cfg and smtp_cfg.password),
        ),
        sign_in_codes_an_hour=(
            await settings_service.get_sign_in_codes_an_hour(db)
            if settings.signs_in_with_email
            else None
        ),
        can_change_smtp=await _can_change_smtp(db, user),
    )


@router.get(
    "/admin/settings/notifications", response_model=NotificationSettingsResponse
)
async def admin_get_notification_settings(
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> NotificationSettingsResponse:
    """Return current notification settings (admin only). Password is never returned."""
    return await _notification_settings_response(db, current_user)


def _send_smtp_test_sync(cfg: "settings_service.SmtpConfig", to_address: str) -> None:
    """Blocking SMTP send, run off the event loop via ``asyncio.to_thread``.

    The removed ``EmailNotificationBackend.send_test`` this replaces (A10,
    D147) loaded its config by spinning up a *second* event loop
    (``_load_config``), which was fine from the Celery task it was written
    for — no loop of its own — and would raise ``RuntimeError: Cannot run
    the event loop while another loop is running`` called from inside this
    async router, which already has one. This router already holds the
    config — typed or stored — so it only needs the blocking ``smtplib``
    half.
    """
    import smtplib
    import ssl
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText

    msg = MIMEMultipart("alternative")
    msg["Subject"] = "[Wayside Table] Test Email"
    msg["From"] = cfg.from_address
    msg["To"] = to_address
    msg.attach(
        MIMEText(
            "<h2>Wayside Table Email Test</h2>"
            "<p>SMTP works. Notifications will arrive at this address.</p>",
            "html",
        )
    )
    if cfg.use_tls:
        context = ssl.create_default_context()
        with smtplib.SMTP(cfg.host, cfg.port, timeout=8) as server:
            server.ehlo()
            server.starttls(context=context)
            if cfg.username:
                server.login(cfg.username, cfg.password)
            server.sendmail(cfg.from_address, to_address, msg.as_string())
    else:
        with smtplib.SMTP(cfg.host, cfg.port, timeout=8) as server:
            if cfg.username:
                server.login(cfg.username, cfg.password)
            server.sendmail(cfg.from_address, to_address, msg.as_string())


@router.post("/admin/settings/notifications/test-email", response_model=dict)
async def admin_send_test_email(
    data: SmtpConfigRequest | None = None,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Send a test email to the current admin's own address (admin only).

    With a body, sends through exactly what is typed in the form — saved or
    not (A10, D147). Without one, sends through the stored config, as
    before. Runs inline with a short timeout and returns
    ``{sent, error}`` — the SMTP server's own answer, including its refusal —
    rather than queuing a Celery task whose outcome nobody sees again (#380's
    failure mode, on the button that exists to catch it before a real
    reminder does). A different typed host never borrows the saved password —
    it sends none at all, and probes that, keyless — and the response gains a
    ``detail`` note saying so, on success and on failure alike.
    """
    import asyncio

    if not current_user.email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Your account has no email address. Add one in your Profile.",
        )

    password_withheld = False
    if data is None:
        cfg = await settings_service.get_smtp_config(db)
        if cfg is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="SMTP isn't set up, so Wayside Table can't send email. An admin sets it up in Admin.",
            )
    else:
        stored_raw = await settings_service.get_setting(db, settings_service.KEY_SMTP)
        typed_host = data.host.strip()
        typed_password = data.password.strip()
        if not typed_host:
            return {"sent": False, "error": "No SMTP host was given."}
        # The saved password goes only to the saved host (A10) — the same
        # rule the AI tests apply to their key, applied here to SMTP's. A
        # different host with a blank password sends no password at all —
        # it never falls back to the stored one — and probes exactly that,
        # keyless, the way a self-hosted relay with no auth actually is.
        password, password_withheld = _typed_api_key(
            typed_password,
            typed_host.lower(),
            {
                "endpoint_url": (stored_raw or {}).get("host", "").strip().lower(),
                "api_key": (stored_raw or {}).get("password", ""),
            },
        )
        cfg = settings_service.SmtpConfig(
            host=typed_host,
            port=data.port,
            username=data.username.strip(),
            password=password,
            from_address=data.from_address.strip() or current_user.email,
            use_tls=data.use_tls,
        )

    try:
        await asyncio.wait_for(
            asyncio.to_thread(_send_smtp_test_sync, cfg, current_user.email),
            timeout=10,
        )
    except Exception as exc:
        result = {"sent": False, "error": str(exc)}
        if password_withheld:
            result["detail"] = _NO_KEY_SENT_DETAIL
        return result

    await audit_service.log_event(
        db,
        event="admin.settings.notifications.test_email_sent",
        description="Test email sent from the admin console",
        actor_id=current_user.id,
    )
    await db.commit()
    result = {"sent": True, "error": None}
    if password_withheld:
        result["detail"] = _NO_KEY_SENT_DETAIL
    return result


@router.put(
    "/admin/settings/notifications", response_model=NotificationSettingsResponse
)
async def admin_set_notification_settings(
    data: NotificationSettingsRequest,
    qb_session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    qb_proof: str | None = Cookie(default=None, alias=PROOF_COOKIE),
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> NotificationSettingsResponse:
    """Update notification settings (admin only). Where people sign in with
    emailed codes, only the server's owner can change the mail server, and is
    asked to confirm it's them."""
    if data.smtp is not None:
        # A blank password keeps the stored one while the server is the same: a
        # password belongs to the server it was entered for. A new port on that
        # server is still that server, as it is for the test email.
        existing = (
            await settings_service.get_setting(db, settings_service.KEY_SMTP) or {}
        )
        host = data.smtp.host.strip()
        password = data.smtp.password
        if not password and host.lower() == existing.get("host", "").strip().lower():
            password = existing.get("password", "")
        smtp_dict: dict[str, Any] = {
            "host": host,
            "port": data.smtp.port,
            "username": data.smtp.username,
            "password": password,
            "from_address": data.smtp.from_address,
            "use_tls": data.smtp.use_tls,
        }
        changed = any(existing.get(key) != value for key, value in smtp_dict.items())
        if changed and settings.signs_in_with_email:
            if not await _can_change_smtp(db, current_user):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Only the server's owner can change the mail server, "
                    "because sign-in codes go through it.",
                )
            await require_recent_proof(qb_session, qb_proof, current_user, db)
        await settings_service.set_setting(
            db, settings_service.KEY_SMTP, smtp_dict, commit=False
        )
    if data.sign_in_codes_an_hour is not None:
        codes = _checked_number(
            data.sign_in_codes_an_hour,
            settings_service.SIGN_IN_CODES_AN_HOUR_RANGE,
            "The number of sign-in codes an hour",
        )
        await settings_service.set_setting(
            db,
            settings_service.KEY_SIGN_IN_CODES_AN_HOUR,
            {"codes": codes},
            commit=False,
        )

    await audit_service.log_event(
        db,
        event="admin.settings.notifications.updated",
        description="Notification settings updated",
        actor_id=current_user.id,
    )
    await db.commit()

    return await _notification_settings_response(db, current_user)


# ── Instance capabilities visible to ordinary users ───────────────────────────


class InstanceSettingsResponse(BaseModel):
    """The instance-level switches a non-admin needs to render the right UI.

    Deliberately tiny, and deliberately not the admin settings endpoint with a
    looser guard: everything here is a *capability* — "may this instance do X"
    — and nothing here is a secret, an endpoint URL, or a value only an
    operator should see. New fields belong here only if they pass that test.
    """

    allow_campaign_ai_overrides: bool


@router.get("/settings/instance", response_model=InstanceSettingsResponse)
async def get_instance_settings(
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> InstanceSettingsResponse:
    """Return instance switches any signed-in user may know about (#128).

    A GM's campaign settings page has to know whether bringing your own AI
    providers is allowed here, and the endpoints that manage those overrides
    answer 403 when it is not — which is the correct answer to a request and
    the wrong thing to build a UI out of. This is where the front end asks
    instead of guessing from an error code.
    """
    return InstanceSettingsResponse(
        allow_campaign_ai_overrides=(
            await settings_service.get_allow_campaign_ai_overrides(db)
        ),
    )


# ── Admin: bot settings ────────────────────────────────────────────────────────


#: Clears a provider selection back to guessing from the URL. A sentinel is
#: needed because blank means "preserve existing" everywhere on this endpoint,
#: so without one a selection could be changed but never undone.
_PROVIDER_AUTO = "auto"


def _resolve_provider_choice(
    submitted: str,
    existing: str,
    known: dict,
    label: str,
) -> str:
    """Validate a submitted provider name against the registry.

    Blank preserves what is stored; ``"auto"`` clears it. Anything else must
    name a real adapter — an unknown name is rejected here rather than stored,
    because ``resolve_llm_provider`` raises on it at generation time, which
    would turn a typo in a settings form into every summary failing hours later
    with no obvious cause.
    """
    choice = (submitted or "").strip().lower()
    if not choice:
        return existing or ""
    if choice == _PROVIDER_AUTO:
        return ""
    if choice not in known:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Wayside Table doesn't know the {label} provider “{choice}”. Choose one of: {', '.join(sorted(known))}, or “{_PROVIDER_AUTO}” to detect it from the endpoint URL."
            ),
        )
    return choice


def _reject_unusable_asr_model(
    endpoint_url: str,
    provider: str,
    model: str,
) -> None:
    """400 if the chosen ASR provider needs a model and cannot infer one.

    Caught here rather than at transcription time on purpose. The alternative
    is a settings page that saves happily and a session, recorded hours later,
    that fails in a Celery worker with an error nobody is watching for — and by
    then the recording exists and the evening is over. This is the one moment
    the operator is looking at the field the message names.

    The adapter itself is the authority: it is constructed with exactly what
    would be stored and asked to resolve its model, so the per-host defaults
    and the error text live in one place rather than being restated here.
    """
    if not endpoint_url:
        return
    try:
        adapter = resolve_asr_provider(
            endpoint_url, provider=provider, model=model, api_key=""
        )
    except Exception:
        # An unknown provider name is already rejected above, and anything else
        # going wrong while *constructing* an adapter is not this function's
        # business to turn into a 400 on the model field.
        return
    resolve = getattr(adapter, "resolve_model", None)
    if resolve is None:
        return
    try:
        resolve()
    except AsrModelNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


async def _bot_settings_response(db: AsyncSession) -> BotSettingsResponse:
    """What is stored now, as the settings pages show it. Never a secret."""
    whisper_raw = await settings_service.get_setting(db, settings_service.KEY_WHISPER)
    llm_raw = await settings_service.get_setting(db, settings_service.KEY_LLM)
    api_key_raw = await settings_service.get_setting(
        db, settings_service.KEY_BOT_API_KEY
    )
    # The numbers in effect, which are the defaults when what is stored is out
    # of range.
    vad = await settings_service.get_vad_config(db)
    return BotSettingsResponse(
        bot_url=await settings_service.get_bot_url(db),
        whisper_endpoint_url=(whisper_raw or {}).get("endpoint_url", ""),
        whisper_api_key_set=bool((whisper_raw or {}).get("api_key")),
        whisper_configured=bool(whisper_raw and whisper_raw.get("endpoint_url")),
        llm_endpoint_url=(llm_raw or {}).get("endpoint_url", ""),
        llm_api_key_set=bool((llm_raw or {}).get("api_key")),
        llm_model=(llm_raw or {}).get("model", ""),
        # Report the value actually in effect, not the raw setting — an admin
        # who never set one should still see what the pipeline will budget for.
        llm_context_tokens=settings_service.resolve_context_tokens(
            (llm_raw or {}).get("context_tokens"),
            (llm_raw or {}).get("model", ""),
        ),
        llm_configured=bool(llm_raw and llm_raw.get("endpoint_url")),
        llm_provider=(llm_raw or {}).get("provider", "") or "",
        # What the pipeline will actually use, so an admin who has configured
        # nothing can see the guess rather than having to infer it.
        llm_provider_resolved=sniff_llm_provider(
            (llm_raw or {}).get("endpoint_url", "")
        )
        if not (llm_raw or {}).get("provider")
        else (llm_raw or {}).get("provider", ""),
        llm_provider_choices=sorted(LLM_PROVIDERS),
        asr_provider=(whisper_raw or {}).get("provider", "") or "",
        # What the pipeline will actually use. Unlike the LLM sniff this one
        # matches on the parsed host, so it only ever fires for the two managed
        # services and every other URL still resolves to the bundled server.
        asr_provider_resolved=(whisper_raw or {}).get("provider", "")
        or sniff_asr_provider((whisper_raw or {}).get("endpoint_url", "")),
        asr_provider_choices=sorted(ASR_PROVIDERS),
        asr_model=(whisper_raw or {}).get("model", "") or "",
        api_key_configured=bool(api_key_raw and api_key_raw.get("key")),
        vad_trim_enabled=vad.enabled,
        vad_min_silence_ms=vad.min_silence_ms,
        vad_noise_floor_db=vad.noise_floor_db,
        allow_campaign_ai_overrides=(
            await settings_service.get_allow_campaign_ai_overrides(db)
        ),
        ask_daily_limit=await settings_service.get_ask_daily_limit(db),
        summarisation_mode=await settings_service.get_summarisation_mode(db),
        lore_pipeline_mode=await settings_service.get_lore_pipeline_mode(db),
    )


@router.get("/admin/settings/bot", response_model=BotSettingsResponse)
async def admin_get_bot_settings(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> BotSettingsResponse:
    """Return bot settings (admin only). Secrets are never returned — only presence flags."""
    return await _bot_settings_response(db)


def _checked_service_url(raw: str, internal_hosts: set[str]) -> str:
    """The address as it is stored, or a 400 that says what is wrong with it."""
    try:
        return normalize_service_url(
            raw,
            allowed_internal_hosts=internal_hosts,
            allow_private_ip_targets=settings_service.settings.allow_private_service_urls,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


def _checked_number(value: int, limits: tuple[int, int], label: str) -> int:
    if not limits[0] <= value <= limits[1]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{label} must be between {limits[0]} and {limits[1]}.",
        )
    return value


def _kept_api_key(submitted: str, clear: bool, new_url: str, stored: dict) -> str:
    """The key to store beside *new_url*.

    ``clear`` removes it, a submitted one replaces it, and a blank one keeps
    what is stored only while the address is still the service it was entered
    for. A key belongs to its provider and is never carried to another.
    """
    if clear:
        return ""
    if submitted:
        return submitted
    if same_service_address(new_url, stored.get("endpoint_url", "")):
        return stored.get("api_key", "")
    return ""


@router.put("/admin/settings/bot", response_model=BotSettingsResponse)
async def admin_set_bot_settings(
    data: BotSettingsRequest,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> BotSettingsResponse:
    """Update bot settings (admin only).

    Everything is checked before anything is written, and it is all written in
    one transaction: a refused save changes nothing (#1622). A field that is
    not sent is kept; an address or a model sent blank is cleared (#1679).
    """
    sent = data.model_fields_set
    ai_hosts = settings_service.allowed_ai_internal_hosts()
    writes: dict[str, dict] = {}

    if data.bot_url.strip():
        writes[settings_service.KEY_BOT_URL] = {
            "url": _checked_service_url(
                data.bot_url, settings_service.allowed_bot_internal_hosts()
            )
        }

    whisper = await settings_service.get_setting(db, settings_service.KEY_WHISPER) or {}
    whisper_url = whisper.get("endpoint_url", "")
    if "whisper_endpoint_url" in sent:
        whisper_url = _checked_service_url(data.whisper_endpoint_url, ai_hosts)
    asr_provider = _resolve_provider_choice(
        data.asr_provider, whisper.get("provider", ""), ASR_PROVIDERS, "ASR"
    )
    asr_model = whisper.get("model", "")
    if "asr_model" in sent:
        asr_model = data.asr_model.strip()
    if sent & {"whisper_endpoint_url", "asr_provider", "asr_model"}:
        # Only when this save is about the transcriber: a save of the bot's
        # address is not the moment to refuse a model stored long ago.
        _reject_unusable_asr_model(whisper_url, asr_provider, asr_model)
    writes[settings_service.KEY_WHISPER] = {
        "endpoint_url": whisper_url,
        "api_key": _kept_api_key(
            data.whisper_api_key, data.clear_whisper_key, whisper_url, whisper
        ),
        "provider": asr_provider,
        "model": asr_model,
    }

    llm = await settings_service.get_setting(db, settings_service.KEY_LLM) or {}
    llm_url = llm.get("endpoint_url", "")
    if "llm_endpoint_url" in sent:
        llm_url = _checked_service_url(data.llm_endpoint_url, ai_hosts)
    writes[settings_service.KEY_LLM] = {
        "endpoint_url": llm_url,
        "api_key": _kept_api_key(data.llm_api_key, data.clear_llm_key, llm_url, llm),
        "model": data.llm_model.strip()
        if "llm_model" in sent
        else llm.get("model", ""),
        # None leaves the existing value alone; 0 clears it back to inferred.
        "context_tokens": (
            max(0, data.llm_context_tokens)
            if data.llm_context_tokens is not None
            else llm.get("context_tokens", 0)
        ),
        "provider": _resolve_provider_choice(
            data.llm_provider, llm.get("provider", ""), LLM_PROVIDERS, "LLM"
        ),
    }

    vad = await settings_service.get_vad_config(db)
    if data.vad_trim_enabled is not None:
        vad.enabled = data.vad_trim_enabled
    if data.vad_min_silence_ms is not None:
        vad.min_silence_ms = _checked_number(
            data.vad_min_silence_ms,
            settings_service.VAD_MIN_SILENCE_MS_RANGE,
            "The shortest silence to cut, in milliseconds,",
        )
    if data.vad_noise_floor_db is not None:
        vad.noise_floor_db = _checked_number(
            data.vad_noise_floor_db,
            settings_service.VAD_NOISE_FLOOR_DB_RANGE,
            "The noise floor, in dB,",
        )
    writes[settings_service.KEY_VAD] = {
        "enabled": vad.enabled,
        "min_silence_ms": vad.min_silence_ms,
        "noise_floor_db": vad.noise_floor_db,
    }

    if data.allow_campaign_ai_overrides is not None:
        # Written only when the field is present, like the VAD trio: an older
        # client that does not know about the switch must not turn it off by
        # omission. Turning it off leaves every campaign's stored override in
        # place and makes all of them inert at once (#128).
        writes[settings_service.KEY_ALLOW_CAMPAIGN_AI_OVERRIDES] = {
            "enabled": data.allow_campaign_ai_overrides
        }

    if data.ask_daily_limit is not None:
        writes[settings_service.KEY_ASK_DAILY_LIMIT] = {
            "questions": _checked_number(
                data.ask_daily_limit,
                settings_service.ASK_DAILY_LIMIT_RANGE,
                "The number of questions a day",
            )
        }

    modes: dict[str, str] = {}
    for key, mode, current in (
        (
            settings_service.KEY_SUMMARISATION_MODE,
            data.summarisation_mode,
            settings_service.get_summarisation_mode,
        ),
        (
            settings_service.KEY_LORE_PIPELINE_MODE,
            data.lore_pipeline_mode,
            settings_service.get_lore_pipeline_mode,
        ),
    ):
        if mode is None:
            continue
        if refusal := settings_service.mode_refusal(key, mode):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=refusal)
        if mode != await current(db):
            modes[key] = mode

    # Nothing is written above this line, and nothing is refused below it.
    for key, value in writes.items():
        await settings_service.set_setting(db, key, value, commit=False)
    for key, mode in modes.items():
        await settings_service.save_mode(db, key, mode, current_user.id)
    await audit_service.log_event(
        db,
        event="admin.settings.bot.updated",
        description="Bot integration settings updated",
        actor_id=current_user.id,
    )
    await db.commit()

    # A skipped setup step done here leaves Admin's list (D108): a transcriber
    # is what "the models" step was missing. The "Discord" step no longer
    # settles here (D139/A2) — there is no token to point at any more, and a
    # bot URL alone proves nothing. It settles on a successful identity check
    # instead (`admin_bot_identity`, below).
    if data.whisper_endpoint_url.strip():
        await settings_service.settle_setup_step(db, "ai")

    return await _bot_settings_response(db)


@router.post("/admin/settings/bot/regenerate-key", response_model=dict)
async def admin_regenerate_bot_api_key(
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Generate a new bot API key and return it once (admin only).

    The key is shown only in this response — subsequent GET calls only return
    whether a key is configured, not the key itself.
    """
    import secrets

    new_key = secrets.token_hex(32)
    await settings_service.set_setting(
        db, settings_service.KEY_BOT_API_KEY, {"key": new_key}
    )
    await audit_service.log_event(
        db,
        event="admin.bot_key.regenerated",
        description="Bot API key regenerated",
        actor_id=current_user.id,
    )
    await db.commit()
    return {"api_key": new_key}


@router.get("/admin/settings/bot/ping", response_model=dict)
@limiter.limit("10/minute")
async def admin_bot_ping(
    request: Request,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Ping the configured bot URL and return reachability status (admin only).

    Makes a GET request to {bot_url}/health from the server side and returns
    whether it responded, the HTTP status code, and round-trip latency.
    """
    import time
    import httpx

    bot_url = await settings_service.get_bot_url(db)
    if not bot_url:
        return {"reachable": False, "error": "No bot URL configured"}

    bot_key = await settings_service.get_bot_api_key(db) or ""
    start = time.monotonic()
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{bot_url.rstrip('/')}/health",
                headers={"X-Bot-Key": bot_key},
                timeout=5.0,
            )
        latency_ms = int((time.monotonic() - start) * 1000)
        if resp.status_code == 200:
            return {"reachable": True, "latency_ms": latency_ms}
        return {
            "reachable": False,
            "error": f"HTTP {resp.status_code}",
            "latency_ms": latency_ms,
        }
    except httpx.ConnectError:
        return {"reachable": False, "error": "Connection refused"}
    except httpx.TimeoutException:
        return {"reachable": False, "error": "Timed out after 5 s"}
    except Exception as exc:
        return {"reachable": False, "error": str(exc)}


@router.get("/admin/settings/bot/identity", response_model=dict)
@limiter.limit("10/minute")
async def admin_bot_identity(
    request: Request,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Ask the bot whether it is actually signed in to Discord (IS-394).

    "Connected" from `/admin/settings/bot/ping` only proves the bot's HTTP
    server answers — `/health` is unauthenticated, so it says nothing about
    whether this server's key still works or whether the bot ever logged in
    (headline 3). This calls the bot's own authenticated `/identity` instead.

    Returns ``{reachable, key_ok, discord, user, guild_count, detail, reason}``:
    - unreachable or timed out: ``reachable: false``
    - `401` from the bot (its stored key does not match ours): ``reachable:
      true, key_ok: false``
    - `404` (an older bot with no `/identity` route): ``reachable: true,
      key_ok: null``
    - `200`: ``key_ok: true`` plus whatever the bot reported. When
      ``discord == "disabled"``, ``reason`` passes through the bot's own
      ``"no token"``/``"token refused"`` (#879 item 1) so Admin can tell them
      apart; ``None`` for an older bot whose `/identity` has no `reason` key.
    """
    import httpx

    bot_url = await settings_service.get_bot_url(db)
    if not bot_url:
        return {
            "reachable": False,
            "key_ok": None,
            "discord": None,
            "user": None,
            "guild_count": None,
            "detail": "No bot URL configured",
        }

    bot_key = await settings_service.get_bot_api_key(db) or ""
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{bot_url.rstrip('/')}/identity",
                headers={"X-Bot-Key": bot_key},
                timeout=5.0,
            )
    except (httpx.ConnectError, httpx.TimeoutException, httpx.HTTPError):
        return {
            "reachable": False,
            "key_ok": None,
            "discord": None,
            "user": None,
            "guild_count": None,
            "detail": "The bot didn't answer.",
        }

    if resp.status_code == 401:
        return {
            "reachable": True,
            "key_ok": False,
            "discord": None,
            "user": None,
            "guild_count": None,
            "detail": "The bot answered but does not have this server's key.",
        }
    if resp.status_code == 404:
        return {
            "reachable": True,
            "key_ok": None,
            "discord": None,
            "user": None,
            "guild_count": None,
            "detail": "This bot is older than the server.",
        }
    if resp.status_code != 200:
        return {
            "reachable": False,
            "key_ok": None,
            "discord": None,
            "user": None,
            "guild_count": None,
            "detail": "The bot didn't answer.",
        }

    try:
        body = resp.json()
        discord = body.get("discord")
    except (ValueError, AttributeError):
        logger.warning("The bot's /identity reply wasn't the JSON expected")
        return {
            "reachable": False,
            "key_ok": None,
            "discord": None,
            "user": None,
            "guild_count": None,
            "detail": "The bot didn't answer.",
        }
    if discord == "ready":
        # The setup "Discord" step settles here now, not on a token being
        # typed (D139/A2) — there is no token any more, and this is the one
        # place the server actually knows the bot is signed in.
        await settings_service.settle_setup_step(db, "discord")
    return {
        "reachable": True,
        "key_ok": True,
        "discord": discord,
        "user": body.get("user"),
        "guild_count": body.get("guild_count"),
        "detail": None,
        # The bot's own reason for "disabled" (#879 item 1) — "no token" or
        # "token refused". Optional: an older bot's /identity response has no
        # "reason" key, and .get() then leaves this None, same as "starting".
        "reason": body.get("reason"),
    }


class AiTestRequest(BaseModel):
    """An optional body for a Test button that probes what is *typed*, not
    what is saved (A10, D147). Absent entirely, the endpoint tests the stored
    config, as it always has. The same four fields cover both the LLM and
    the Whisper forms; whichever a given provider ignores is harmless.
    """

    endpoint_url: str = ""
    provider: str = ""
    model: str = ""
    api_key: str = ""


#: The message A10 promises when a typed address cannot borrow the stored
#: secret. See ``_typed_api_key`` for exactly when this applies.
_NO_KEY_SENT_DETAIL = "No key was sent — type it to test this address."


def _typed_api_key(
    typed_key: str, typed_url: str, stored_raw: dict | None
) -> tuple[str, bool]:
    """Resolve the key a *typed* Test should use, and whether one was withheld.

    The saved key goes only to the saved address (A10): a typed key always
    wins; a blank one is filled from storage only when the typed address is
    the same service as the stored one — the rule the save endpoint uses,
    applied to a value that is never written back. With a
    different address a blank field means no key is sent, full stop; it is
    never a request to send the old provider's secret to a new one — the
    probe still runs, keyless, because that is exactly what a self-hosted
    Ollama or Whisper server actually is, and a GM testing a fresh address
    must not be told the test cannot run at all.

    The second element is ``True`` only when there *is* a stored secret this
    could have been, and the typed address is why it wasn't used — the case
    A10's message is for. It is informational, attached to whatever the probe
    actually reports (success or failure), never a reason to skip the probe.
    A server with no stored key at all reports plain "no key", which is the
    ordinary state for a keyless self-hosted endpoint, not a warning.
    """
    stored_url = (stored_raw or {}).get("endpoint_url", "")
    stored_key = (stored_raw or {}).get("api_key", "")
    if typed_key:
        return typed_key, False
    if stored_key and same_service_address(typed_url, stored_url):
        return stored_key, False
    return "", bool(stored_key)


@router.post("/admin/settings/llm/test", response_model=dict)
@limiter.limit("10/minute")
async def admin_test_llm(
    request: Request,
    data: AiTestRequest | None = None,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Probe an LLM and report what it can and cannot do (admin only).

    With a body, probes exactly what is typed in the form — saved or not
    (A10, D147). Without one, probes the stored config, as always. A
    different typed address never borrows the stored key — it probes
    keyless, since that is what a self-hosted Ollama or llama.cpp server
    usually is — and the response gains a ``detail`` note saying so, on
    success and on failure alike.

    Reachability was the whole answer here, and reachability is the easy half.
    An endpoint can answer in 300 ms and still be unable to enforce a JSON
    schema or hold a session in one prompt — the gaps that actually degrade a
    summary (#358). Both are reported now, on success *and* on failure: a
    provider guessed wrongly from the URL is a plausible reason for the failure,
    so hiding the gap list on the error path hides the likeliest explanation.
    """
    import time
    from app.providers.llm import LLMConfig
    from app.services.ask_service import test_llm
    from app.services.capability_service import describe_llm

    # Instance-scoped by design (#128): this button belongs to Admin and probes
    # the instance's own endpoint. A campaign that brought its own provider
    # tests it from its own settings page, against its own config — testing it
    # from here would report on an endpoint the admin cannot fix.
    key_withheld = False
    if data is None:
        llm = await settings_service.get_llm_config(db)
        if not llm:
            return {"ok": False, "error": "LLM endpoint not configured"}
        declared = await describe_llm(db)
    else:
        try:
            typed_url = normalize_service_url(
                data.endpoint_url,
                allowed_internal_hosts=settings_service.allowed_ai_internal_hosts(),
                allow_private_ip_targets=settings_service.settings.allow_private_service_urls,
            )
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        stored_raw = await settings_service.get_setting(db, settings_service.KEY_LLM)
        # `key` is "" when withheld — never the stored one — and the probe
        # still runs with it, keyless, exactly as a self-hosted Ollama or
        # llama.cpp server with no auth in front of it actually is (A10).
        key, key_withheld = _typed_api_key(data.api_key.strip(), typed_url, stored_raw)
        provider = _resolve_provider_choice(
            data.provider, (stored_raw or {}).get("provider", ""), LLM_PROVIDERS, "LLM"
        )
        model = data.model.strip() or (stored_raw or {}).get("model", "")
        llm = LLMConfig(
            endpoint_url=typed_url,
            api_key=key,
            model=model,
            context_tokens=settings_service.resolve_context_tokens(
                (stored_raw or {}).get("context_tokens"), model
            ),
            provider=provider,
        )
        declared = await describe_llm(db, override=llm)

    # Resolved from the config under test, not from the response — this is
    # what the provider *declares*, and it is knowable whether the probe
    # succeeds or not.
    capabilities = {
        "provider": declared.get("provider"),
        "provider_pinned": declared.get("provider_pinned"),
        "gaps": declared.get("gaps", []),
    }
    if key_withheld:
        # Informational, not a refusal: attached to whatever the probe below
        # actually reports, on success and on failure alike.
        capabilities["detail"] = _NO_KEY_SENT_DETAIL

    start = time.monotonic()
    try:
        # The whole resolved config, including the configured provider — the
        # button has to probe what generation will actually use (#484).
        response = await test_llm(llm)
        elapsed_ms = int((time.monotonic() - start) * 1000)
        return {
            "ok": True,
            "response": response,
            "elapsed_ms": elapsed_ms,
            **capabilities,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc), **capabilities}


@router.post("/admin/settings/whisper/test", response_model=dict)
@limiter.limit("10/minute")
async def admin_test_whisper(
    request: Request,
    data: AiTestRequest | None = None,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Send a 1-second silent WAV through an ASR adapter (admin only).

    With a body, probes exactly what is typed in the form — saved or not
    (A10, D147). Without one, probes the stored config, as always. A
    different typed address never borrows the stored key — it probes
    keyless, since that is what a self-hosted transcriber usually is — and
    the response gains a ``detail`` note saying so, on success and on
    failure alike. A successful response (even an empty transcript) confirms
    the service is reachable and accepting audio.

    ## Through the adapter, not around it

    This used to build the bundled server's request by hand — ``POST
    /transcribe`` with an ``audio`` part — which tested a wire format rather
    than the configured provider. On an OpenAI-compatible endpoint (#128) that
    request 404s, so the button would report "unreachable" for a service that
    works perfectly, and it would go on reporting success for the bundled
    server long after the pipeline had been pointed somewhere else. It is the
    same mistake #488 fixed on the LLM side: a Test button is worth having only
    if it makes the call the product makes.

    The probe itself lives in ``ai_probe_service`` because a campaign testing
    its own provider has to make exactly the same call (#128), and a Test
    button that drifts from the path it claims to test is the whole bug above.
    """
    from app.services.ai_probe_service import probe_asr
    from app.services.capability_service import describe_asr

    # Instance-scoped by design (#128) — see the LLM test above.
    key_withheld = False
    if data is None:
        whisper = await settings_service.get_whisper_config(db)
        if not whisper:
            return {"ok": False, "error": "Whisper endpoint not configured"}
        declared = await describe_asr(db)
    else:
        try:
            typed_url = normalize_service_url(
                data.endpoint_url,
                allowed_internal_hosts=settings_service.allowed_ai_internal_hosts(),
                allow_private_ip_targets=settings_service.settings.allow_private_service_urls,
            )
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        stored_raw = await settings_service.get_setting(
            db, settings_service.KEY_WHISPER
        )
        # `key` is "" when withheld — never the stored one — and the probe
        # still runs with it, keyless, exactly as a self-hosted transcriber
        # with no auth in front of it actually is (A10).
        key, key_withheld = _typed_api_key(data.api_key.strip(), typed_url, stored_raw)
        provider = _resolve_provider_choice(
            data.provider, (stored_raw or {}).get("provider", ""), ASR_PROVIDERS, "ASR"
        )
        model = data.model.strip() or (stored_raw or {}).get("model", "")
        whisper = settings_service.WhisperConfig(
            endpoint_url=typed_url,
            api_key=key,
            provider=provider,
            model=model,
        )
        declared = await describe_asr(db, override=whisper)

    # Declared, not measured — see the LLM test above for why it is returned on
    # the failure path too (#358).
    capabilities = {
        "provider": declared.get("provider"),
        "gaps": declared.get("gaps", []),
    }
    if key_withheld:
        # Informational, not a refusal — see the LLM test above.
        capabilities["detail"] = _NO_KEY_SENT_DETAIL
    return {**await probe_asr(whisper), **capabilities}
