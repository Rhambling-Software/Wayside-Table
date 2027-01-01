"""Campaigns: listing, making, importing, changing, and what their home shows.

Routes are matched in order, so a literal path (``/join``, ``/import/jobs``)
comes before one that takes an id (``/{campaign_id}``), here and in the order
``app.main`` mounts the files beside this one (#1669).
"""

import asyncio
from datetime import datetime, timedelta, timezone
import logging
from typing import Literal
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select as sel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import (
    get_current_user,
    is_campaign_owner,
    require_campaign_member,
    require_gm,
    require_owner,
    require_owner_or_admin,
)
from app.auth.limits import SEARCHES
from app.database import get_db
from app.limiter import limiter
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import Session, SessionStatus
from app.models.user import TOMBSTONE_USER_ID, User
from app.routers.campaign_common import _member_role
from app.schemas.availability import AvailabilityGridResponse, MemberAvailability
from app.schemas.campaign import (
    CampaignArchiveResponse,
    CampaignCreate,
    CampaignResponse,
    CampaignSummary,
    CampaignUpdate,
    JoinRequest,
    JoinResponse,
    RetentionPreviewResponse,
    RetentionPreviewSession,
    CampaignLiveRecording,
    CampaignLiveResponse,
    CampaignLiveSession,
)
from app.schemas.campaign_import import ImportJobResponse
from app.schemas.session import CampaignNoteEntry, SessionListItem
from app.schemas.this_week import ThisWeekResponse
from app.services import (
    analytics_service,
    audit_service,
    availability_service,
    campaign_service,
    discord_delivery_service,
    game_system_service,
    invite_service,
    notification_settings_service,
    recording_presence,
    room_recording,
    session_note_service,
    session_service,
    settings_service,
    this_week_service,
    trash_service,
    wiki_links,
)
from app.services.bot_post_facts import display_name
from app.services.settings_service import MAX_RETENTION_DAYS, MAX_RETENTION_MONTHS
from app.services.url_policy_service import is_discord_webhook_url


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


router = APIRouter()


logger = logging.getLogger(__name__)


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
    """Import a campaign from a Wayside Table export zip (any authenticated user or admin).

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
            detail="Wayside Table can't find that import. Check the link and try again.",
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
            detail="Wayside Table can't find that campaign. Check the link and try again.",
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
            detail="Wayside Table can't find that campaign. Check the link and try again.",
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
            detail="Wayside Table can't find that campaign. Check the link and try again.",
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

    A test that fails is still a test that ran, so it answers ``200`` with
    ``{"ok": false, "error": "..."}``. An error status is for a test that could
    not be made at all (#1577).
    """
    import httpx

    campaign = await campaign_service.get_campaign(db, campaign_id)
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that campaign. Check the link and try again.",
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
        # No database connection is held while Discord answers.
        await db.commit()
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.post(
                    webhook_url,
                    json={
                        "content": (
                            f"✅ Wayside Table test message for **{campaign.name}** — "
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
            # The type only: the message can hold the webhook URL, a secret.
            logger.warning(
                "discord-test: webhook for campaign %s unreachable: %s",
                campaign_id,
                type(exc).__name__,
            )
            return {
                "ok": False,
                "error": "Wayside Table couldn't reach Discord. Try again in a minute.",
            }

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
    await db.commit()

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
        logger.warning(
            "discord-test: bot unreachable for campaign %s: %s", campaign_id, exc
        )
        return {
            "ok": False,
            "error": "Wayside Table couldn't reach the Discord bot. Check that the bot is running.",
        }

    if resp.status_code == 404:
        return {
            "ok": False,
            "error": (
                "The running bot is older than this Wayside Table and has no "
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

    message = str(body.get("message") or "The bot couldn't post to that channel.")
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
            detail="No Discord bot URL is set for this instance. An admin sets it in Admin → Discord.",
        )
    bot_key = await settings_service.get_bot_api_key(db) or ""
    await db.commit()

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{bot_url.rstrip('/')}/discord/guilds",
                headers={"X-Bot-Key": bot_key},
                params={"user_id": link.platform_user_id},
                timeout=15.0,
            )
    except Exception as exc:
        logger.warning(
            "Discord picker: bot unreachable for campaign %s: %s", campaign_id, exc
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Wayside Table couldn't reach the Discord bot. Check that the bot is running.",
        ) from exc

    if resp.status_code == 404:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "The bot is older than this Wayside Table instance, and has no server "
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
            detail="No Discord bot URL is set for this instance. An admin sets it in Admin → Discord.",
        )
    bot_key = await settings_service.get_bot_api_key(db) or ""
    await db.commit()

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{bot_url.rstrip('/')}/discord/channels",
                headers={"X-Bot-Key": bot_key},
                params={"user_id": link.platform_user_id, "guild_id": guild_id},
                timeout=15.0,
            )
    except Exception as exc:
        logger.warning(
            "Discord picker: bot unreachable for campaign %s: %s", campaign_id, exc
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Wayside Table couldn't reach the Discord bot. Check that the bot is running.",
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
            detail="Wayside Table can't find that campaign. Check the link and try again.",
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
            detail="Wayside Table can't find that campaign. Check the link and try again.",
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
    if campaign.owner_id == TOMBSTONE_USER_ID:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This campaign's owner deleted their account. Choose a new owner "
                "first, then restore it."
            ),
        )

    restored = await campaign_service.restore_deleted_campaign(
        db, campaign, actor_id=current_user.id
    )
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
            detail="Wayside Table can't find that campaign. Check the link and try again.",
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
            detail="Wayside Table can't find that campaign. Check the link and try again.",
        )
    try:
        restored = await campaign_service.restore_campaign(
            db, campaign, actor_id=current_user.id
        )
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


@router.get(
    "/{campaign_id}/search",
    response_model=list[CampaignSessionSearchResult],
    dependencies=[SEARCHES],
)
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
            detail="Wayside Table checks at most 50 times at once.",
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
    note, in date order. The frontend no longer calls it.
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
            detail="Wayside Table can't find that campaign. Check the link and try again.",
        )

    campaign.analytics_share_token = secrets.token_urlsafe(24)
    await audit_service.log_event(
        db,
        event="campaign.analytics_share.created",
        description=f"Public analytics link created for campaign {campaign_id}",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="campaign",
        target_id=str(campaign_id),
    )
    await db.commit()
    share_url = f"{settings.app_url}/analytics/share/{campaign.analytics_share_token}"
    return {"share_token": campaign.analytics_share_token, "share_url": share_url}


@router.delete(
    "/{campaign_id}/analytics/share-token", status_code=status.HTTP_204_NO_CONTENT
)
async def revoke_share_token(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Revoke the public analytics share token — the link immediately stops working."""
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that campaign. Check the link and try again.",
        )

    campaign.analytics_share_token = None
    await audit_service.log_event(
        db,
        event="campaign.analytics_share.revoked",
        description=f"Public analytics link revoked for campaign {campaign_id}",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="campaign",
        target_id=str(campaign_id),
    )
    await db.commit()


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
            detail="Wayside Table can't find that campaign. Check the link and try again.",
        )
    role = await _member_role(db, campaign_id, current_user.id)
    return await this_week_service.get_this_week(
        db, campaign, is_gm=role == MemberRole.gm
    )
