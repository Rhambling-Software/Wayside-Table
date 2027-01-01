"""Admin API routes — require is_admin=True on the current user.

Covers:
  - Recordings management (audio pipeline: restore from trash, retry, list)
  - Grace period configuration (audio_trash_retention_days)
  - The AI provider queue (#356)
  - The instance-wide campaign inventory, metadata only (#437)
  - Reassigning a campaign's owner, for recovery (#644)
  - Backup config, run, logs, and a read-back with pg_restore --list (#728)

First-run setup's own state (`GET/POST /api/setup/...`) lives in its own
`app/routers/setup.py`, mounted beside this one — the wizard's steps write
through the endpoints here, but the wizard's *progress* is not a backup
concern.
"""

import asyncio
import logging
import uuid
import zlib
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.enqueue import enqueue
from app.auth.dependencies import require_admin, require_recent_proof
from app.database import get_db
from app.retention import audio_expires_at, permanent_deletion_at, trash_purge_at
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_ai_settings import CampaignAiSettings
from app.models.session import AudioProcessingStatus, Session
from app.models.user import User
from app.schemas.campaign import AdminOwnerUpdate
from app.services import support_service
from app.services.settings_service import MAX_RETENTION_DAYS, MAX_RETENTION_MONTHS
from app.services.audio_path_service import validate_audio_path
from app.services.backup_path_service import (
    get_backup_root,
    get_backup_root_display,
    normalize_backup_destination,
)

logger = logging.getLogger(__name__)
router = APIRouter()


# ── Response schemas ──────────────────────────────────────────────────────────


class RecordingListItem(BaseModel):
    session_id: uuid.UUID
    campaign_id: uuid.UUID
    campaign_name: str
    audio_processing_status: str
    audio_processing_error: str | None
    audio_trashed_at: datetime | None
    audio_trashed_by_display_name: str | None
    permanent_deletion_at: datetime | None  # null if not trashed
    audio_file_path: str | None
    # The day the nightly sweep puts this audio in the bin, from the sweep's own
    # arithmetic (``retention.audio_expires_at``, #872). Null when it is kept
    # for good, waiting on an approval, already binned, in flight or absent.
    audio_expires_at: datetime | None = None
    # What the sentence needs to say why: the campaign's *effective* mode and
    # days (after the instance cap), and whose setting that is: "campaign" (its
    # own), "instance" (it uses the instance's) or "cap" (its own was longer
    # than the instance cap and was narrowed to it).
    audio_retention_mode: str | None = None
    audio_retention_days: int | None = None
    audio_retention_source: str | None = None
    # Has a GM approved the session's summary (the "bin once approved" mode
    # reads differently before and after).
    content_approved: bool = False
    session_number: int | None = None
    # What an administrator can do with a session that worked (#1396).
    can_process_again: bool = False
    can_write_summary: bool = False

    model_config = {"from_attributes": True}


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.get("/admin/recordings", response_model=list[RecordingListItem])
async def list_recordings(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[RecordingListItem]:
    """List all sessions that have audio on disk (status: processing/ready/failed/trashed).

    'approved' sessions are excluded — their audio has already been deleted.
    """
    from app.services import reprocess_service
    from app.services.settings_service import (
        effective_retention_from,
        get_audio_trash_retention_days,
        get_retention_defaults,
        normalise_audio_retention_mode,
        resolve_retention_overrides,
    )

    retention_days = await get_audio_trash_retention_days(db)
    defaults = await get_retention_defaults(db)
    policies: dict[uuid.UUID, tuple[dict, str]] = {}

    def policy_for(campaign: Campaign) -> tuple[dict, str]:
        # The sweep's own resolve-then-clamp, once per campaign.
        if campaign.id not in policies:
            args = (
                campaign.audio_retention_mode,
                campaign.audio_retention_days,
                campaign.transcript_retention_mode,
                campaign.transcript_retention_months,
            )
            effective = effective_retention_from(defaults, *args)
            resolved = resolve_retention_overrides(defaults, *args)
            if (effective["audio_mode"], effective["audio_days"]) != (
                resolved["audio_mode"],
                resolved["audio_days"],
            ):
                source = "cap"
            elif normalise_audio_retention_mode(campaign.audio_retention_mode):
                source = "campaign"
            else:
                source = "instance"
            policies[campaign.id] = (effective, source)
        return policies[campaign.id]

    rows = await db.execute(
        select(Session, Campaign)
        .join(Campaign, Campaign.id == Session.campaign_id)
        .where(
            Session.audio_processing_status.in_(
                [
                    AudioProcessingStatus.processing,
                    AudioProcessingStatus.ready,
                    AudioProcessingStatus.failed,
                    AudioProcessingStatus.trashed,
                ]
            )
        )
        .order_by(
            Session.audio_trashed_at.desc().nullslast(), Session.created_at.desc()
        )
    )

    result = []
    for session, campaign in rows:
        trasher_name: str | None = None
        if session.audio_trashed_by_id:
            trasher = await db.get(User, session.audio_trashed_by_id)
            trasher_name = trasher.effective_display_name if trasher else None

        # Shared with the GM-facing countdown and the warning task (#402), so
        # all three agree on when the sweep actually fires.
        # A campaign in the trash keeps its audio, so there is no date (#1591).
        deletion_at = (
            permanent_deletion_at(session, retention_days)
            if campaign.deleted_at is None
            else None
        )
        audio_file_path: str | None = None
        if session.audio_file_path:
            try:
                audio_file_path = str(validate_audio_path(session.audio_file_path))
            except ValueError:
                audio_file_path = None

        policy, source = policy_for(campaign)
        # The sweep never touches a campaign in the bin (#405), so nothing is due.
        expires_at = (
            None
            if campaign.deleted_at is not None
            else audio_expires_at(session, policy)
        )

        result.append(
            RecordingListItem(
                audio_expires_at=expires_at,
                audio_retention_mode=policy["audio_mode"],
                audio_retention_days=policy["audio_days"],
                audio_retention_source=source,
                content_approved=session.content_approved_at is not None,
                session_number=session.number,
                can_process_again=reprocess_service.refusal(session) is None,
                can_write_summary=reprocess_service.summary_refusal(session) is None,
                session_id=session.id,
                campaign_id=campaign.id,
                campaign_name=campaign.name,
                audio_processing_status=session.audio_processing_status.value,
                audio_processing_error=support_service.reason(
                    session.audio_processing_error
                ),
                audio_trashed_at=session.audio_trashed_at,
                audio_trashed_by_display_name=trasher_name,
                permanent_deletion_at=deletion_at,
                audio_file_path=audio_file_path,
            )
        )
    return result


@router.post(
    "/admin/sessions/{session_id}/audio/restore",
    status_code=status.HTTP_200_OK,
)
async def restore_audio(
    session_id: uuid.UUID,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Take a session's audio back out of the trash, to the state it was in.

    ``ready`` when it was transcribed and ``failed`` when it wasn't, so the
    window that applies to it goes on applying (#1589). An in-person recording
    nobody finished goes back to waiting to be finished (#1590).

    **A restore does not change the window.** ``returns_to_bin`` says whether
    the next nightly sweep will put the audio back in the trash, with a fresh
    grace, as it does for a restored transcript.
    """
    from app import retention
    from app.services import (
        audio_files,
        audit_service,
        settings_service,
        trash_service,
    )

    session = await trash_service.lock_row(db, Session, session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that session. Check the link and try again.",
        )

    if session.audio_processing_status != AudioProcessingStatus.trashed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Wayside Table restores only audio that's in the trash. This session's audio is {session.audio_processing_status}."
            ),
        )

    if session.audio_file_path and not audio_files.is_whole(session.audio_file_path):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This recording's files are gone from the server, or were partly "
                "deleted, so there is nothing whole to restore."
            ),
        )

    if retention.never_sent(session):
        session.audio_processing_status = None
        session.audio_file_path = None
        session.recording_source = None
    elif session.audio_processed_at is None and session.transcript is None:
        session.audio_processing_status = AudioProcessingStatus.failed
    else:
        session.audio_processing_status = AudioProcessingStatus.ready
    audio_files.clear_trash_stamps(session)
    await db.flush()
    await db.refresh(session, ["updated_at"])  # the flush expired it

    policy = await settings_service.get_effective_retention(
        db, await db.get(Campaign, session.campaign_id)
    )
    returns_to_bin = await retention.audio_is_caught(
        db, session, policy, retention.retention_now()
    )
    await audit_service.log_event(
        db,
        event="admin.audio.restored",
        description="Audio restored from the trash in the admin console",
        actor_id=current_user.id,
        target_type="session",
        target_id=str(session_id),
        campaign_id=session.campaign_id,
    )
    await db.commit()
    detail = "The audio is out of the trash."
    if returns_to_bin:
        detail += (
            " The campaign keeps audio for less time than this, so it goes back "
            "to the trash tonight."
        )
    return {"detail": detail, "returns_to_bin": returns_to_bin}


async def _session(db: AsyncSession, session_id: uuid.UUID) -> Session:
    """Held until the request is over, so that pressing twice does it once. Not one
    of a campaign in the trash: nothing of it is sent to an AI any more."""
    from app.services import trash_service

    session = await trash_service.lock_row(db, Session, session_id)
    campaign = session and await db.get(Campaign, session.campaign_id)
    if campaign is None or campaign.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that session. Check the link and try again.",
        )
    return session


@router.get("/admin/problems", response_model=list[support_service.Problem])
async def list_problems(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[support_service.Problem]:
    """What failed in the last 30 days, or is stuck, in every campaign (#1396).

    It carries no titles and nothing people wrote. One is left out once the job
    has worked, and so are those of a campaign in the trash.
    """
    return await support_service.problems(db)


@router.post(
    "/admin/sessions/{session_id}/audio/reprocess",
    status_code=status.HTTP_202_ACCEPTED,
)
async def admin_reprocess_audio(
    session_id: uuid.UUID,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Process a session's recording again (admin version, #1491, #1396).

    For a session that worked, one that failed (which goes on from where it got
    to), and one that is stuck. The campaign's GMs are told.
    """
    session = await _session(db, session_id)
    await support_service.process_again(db, session, current_user, enqueue=enqueue)
    return {"detail": "Audio processing re-queued."}


@router.post(
    "/admin/sessions/{session_id}/audio/retry",
    status_code=status.HTTP_202_ACCEPTED,
)
async def admin_retry_audio(
    session_id: uuid.UUID,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Try a failed recording again. ``409`` for one that didn't fail."""
    from app.services import reprocess_service

    session = await _session(db, session_id)
    if session.audio_processing_status != AudioProcessingStatus.failed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=reprocess_service.NOT_FAILED
        )
    await support_service.process_again(db, session, current_user, enqueue=enqueue)
    return {"detail": "Audio processing re-queued."}


@router.post("/admin/sessions/{session_id}/audio/stop", status_code=status.HTTP_200_OK)
async def admin_stop_processing(
    session_id: uuid.UUID,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Stop processing a recording that is stuck. ``409`` for one that isn't.

    The recording is kept, and can be processed again.
    """
    session = await _session(db, session_id)
    await support_service.stop_processing(db, session, current_user)
    return {"detail": "Processing stopped."}


@router.post(
    "/admin/sessions/{session_id}/summary/rewrite",
    status_code=status.HTTP_202_ACCEPTED,
)
async def admin_new_summary(
    session_id: uuid.UUID,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Write a session's summary again from its transcript.

    The current one is kept as a version a GM can restore.
    """
    session = await _session(db, session_id)
    await support_service.new_summary(db, session, current_user)
    return {"detail": "New summary queued."}


@router.post(
    "/admin/sessions/{session_id}/wiki-suggestions",
    status_code=status.HTTP_202_ACCEPTED,
)
async def admin_suggest_again(
    session_id: uuid.UUID,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Suggest wiki updates from a session again."""
    session = await _session(db, session_id)
    await support_service.suggest_again(db, session, current_user, enqueue=enqueue)
    return {"detail": "Wiki suggestions queued."}


# ── AI provider queue ──────────────────────────────────────────────────────────


class ProviderQueueRow(BaseModel):
    """One provider endpoint's share of the concurrency cap (#356)."""

    kind: str  # "asr" | "llm"
    provider: str
    host: str
    limit: int | None  # null = uncapped here; the provider polices itself
    in_use: int
    waiting: int
    estimated_wait_seconds: int
    # Instance health, ADMIN-14 (§3.2). Null until a lease against this
    # endpoint has been released at least once.
    last_finished_at: datetime | None
    # Server-computed so the 40-minute threshold lives in one place rather
    # than being restated on every client that draws this table.
    verdict: str  # "free" | "busy" | "stuck"


@router.get("/admin/ai/queue", response_model=list[ProviderQueueRow])
async def get_ai_queue(
    _: User = Depends(require_admin),
) -> list[ProviderQueueRow]:
    """What is running against each AI endpoint right now, and what is behind it.

    The question this answers is the one an operator actually asks during a
    Saturday-night burst: is anything stuck, or is it just busy? Before #356
    those looked identical from outside — sessions sat on "Processing…" either
    way — and the only way to tell was to read worker logs.

    Empty is a real answer and means "nothing has run against any provider
    recently", not "the queue is fine": rows are written when a slot is taken
    and kept for a day, so a deployment that has never transcribed anything has
    nothing to show. Reads Redis only; it never contacts a provider, so it stays
    honest (and instant) when a provider is exactly what has gone wrong.
    """
    from app.services import provider_slots

    try:
        rows = await provider_slots.queue_snapshot()
    except Exception as exc:
        # The queue view failing is not worth a 500 on the admin console, but
        # it is worth saying so rather than showing a reassuring empty list.
        logger.warning("Could not read the provider queue: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Wayside Table couldn't read the provider queue. Check that Redis "
                "is running, then try again."
            ),
        )
    return [ProviderQueueRow(**row) for row in rows]


# ── Grace period configuration ─────────────────────────────────────────────────


class ServerLoadRow(BaseModel):
    """One part of the server, and how full it is (#1152)."""

    resource: str  # disk | memory | processor | connections | games | waiting
    percent: int
    #: Bytes for the disk and memory, cores for the processor, minutes for the
    #: longest wait, and a count for the rest.
    used: float
    total: float


class ServerLoad(BaseModel):
    #: When the administrators are told, in percent. 0: never.
    alert_at_percent: int
    rows: list[ServerLoadRow]


@router.get("/admin/server-load", response_model=ServerLoad)
async def get_server_load(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ServerLoad:
    """How full the server is now. What can't be measured is left out."""
    from app.config import settings
    from app.services import server_load

    return ServerLoad(
        alert_at_percent=settings.alert_at_percent,
        rows=[
            ServerLoadRow(
                resource=r.resource, percent=r.percent, used=r.used, total=r.total
            )
            for r in await server_load.readings(db)
        ],
    )


class WorkersRunning(BaseModel):
    """Both null when the workers couldn't be asked."""

    everyday: bool | None = None
    recordings: bool | None = None


@router.get("/admin/workers", response_model=WorkersRunning)
async def get_workers(_: User = Depends(require_admin)) -> WorkersRunning:
    """Is the worker for recordings running, and the one for the rest (#1877)?"""
    from app.services import workers

    running = await workers.running()
    if running is None:
        return WorkersRunning()
    return WorkersRunning(everyday=running.everyday, recordings=running.recordings)


class RetentionDaysRequest(BaseModel):
    days: int = Field(le=MAX_RETENTION_DAYS)


@router.get("/admin/settings/secrets-health", status_code=status.HTTP_200_OK)
async def get_secrets_health(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Report which encrypted settings are readable at rest (#428, #430).

    Lets Admin distinguish "never configured" from "configured but
    undecryptable". Those look identical in every settings form — both render an
    empty field — which is how a restore onto a host with a different
    SECRET_KEY produced a system that looked restored and was not.

    Read-only: this never re-encrypts. The startup audit owns that, so hitting
    this endpoint cannot change data.
    """
    from app.services.settings_service import read_encrypted_settings_audit

    audit = await read_encrypted_settings_audit(db)
    return {
        "encrypted": audit.encrypted,
        "plaintext": audit.reencrypted,
        "undecryptable": audit.undecryptable,
        "needs_attention": audit.needs_attention,
        # #879 item 2 — Instance health's "Campaigns' own keys (N)" line.
        "campaign_keys_total": audit.campaign_keys_total,
        "campaign_keys_undecryptable": audit.campaign_keys_undecryptable,
    }


@router.get("/admin/settings/audio-retention", status_code=status.HTTP_200_OK)
async def get_audio_retention(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Return the current audio trash retention period in days."""
    from app.services.settings_service import get_audio_trash_retention_days

    days = await get_audio_trash_retention_days(db)
    return {"days": days}


@router.put("/admin/settings/audio-retention", status_code=status.HTTP_200_OK)
async def set_audio_retention(
    data: RetentionDaysRequest,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Update the audio trash retention period.

    Never under the floor the sweep keeps to (seven days, #427): the number
    stored and answered is the one that will be used.
    """
    from app.services import audit_service
    from app.services.settings_service import (
        _MIN_AUDIO_TRASH_RETENTION_DAYS,
        KEY_AUDIO_TRASH_RETENTION_DAYS,
        set_setting,
    )

    days = max(_MIN_AUDIO_TRASH_RETENTION_DAYS, data.days)
    await set_setting(db, KEY_AUDIO_TRASH_RETENTION_DAYS, {"days": days})
    await audit_service.log_event(
        db,
        event="admin.settings.audio_retention.updated",
        description="Audio trash retention period updated",
        actor_id=current_user.id,
        context={"days": days},
    )
    await db.commit()
    return {"days": days}


# ── The largest campaign import (#991 part 2, D273) ──────────────────────────


class ImportLimitRequest(BaseModel):
    mb: int


def _import_limit_payload(mb: int) -> dict:
    from app.services import settings_service

    return {
        "mb": mb,
        "min_mb": settings_service.MIN_CAMPAIGN_IMPORT_LIMIT_MB,
        "max_mb": settings_service.MAX_CAMPAIGN_IMPORT_LIMIT_MB,
        "default_mb": settings_service.DEFAULT_CAMPAIGN_IMPORT_LIMIT_MB,
    }


@router.get("/admin/settings/import-limit", status_code=status.HTTP_200_OK)
async def get_import_limit(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """The largest export file an import takes, in MB, and the range it may
    be set within."""
    from app.services.settings_service import get_campaign_import_limit_mb

    return _import_limit_payload(await get_campaign_import_limit_mb(db))


@router.put("/admin/settings/import-limit", status_code=status.HTTP_200_OK)
async def set_import_limit(
    data: ImportLimitRequest,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Set the largest export file an import takes. A number outside the
    range is held to it, and the answer says what was stored."""
    from app.services import audit_service
    from app.services.settings_service import (
        KEY_CAMPAIGN_IMPORT_LIMIT,
        clamp_campaign_import_limit_mb,
        set_setting,
    )

    mb = clamp_campaign_import_limit_mb(data.mb)
    await set_setting(db, KEY_CAMPAIGN_IMPORT_LIMIT, {"mb": mb})
    await audit_service.log_event(
        db,
        event="admin.settings.import_limit.updated",
        description="Largest campaign import updated",
        actor_id=current_user.id,
        context={"mb": mb},
    )
    await db.commit()
    return _import_limit_payload(mb)


# ── Foundry worlds on the administrator's own network (#1428) ──────────────────


class FoundryTrustRequest(BaseModel):
    trusted: bool
    origin: str | None = None


def _foundry_world_row(world, campaign_name: str) -> dict:
    from app.services import foundry_members

    bound = foundry_members.socket_origin(world.origin)
    return {
        "id": str(world.id),
        "world_title": world.world_title,
        "campaign_name": campaign_name,
        "origin": world.origin,
        "host": bound[1] if bound else None,
        "trusted": world.local_network_trusted_at is not None
        and world.local_network_trusted_origin == world.origin,
    }


@router.get("/admin/foundry-worlds", status_code=status.HTTP_200_OK)
async def list_foundry_worlds(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Every paired Foundry world: its title, campaign, the host it was paired
    from, and whether an administrator lets portraits be fetched from it on
    the local network."""
    from app.models.foundry import FoundryWorld

    rows = (
        await db.execute(
            select(FoundryWorld, Campaign.name)
            .join(Campaign, Campaign.id == FoundryWorld.campaign_id)
            .where(Campaign.deleted_at.is_(None))
            .order_by(Campaign.name, FoundryWorld.world_title)
        )
    ).all()
    return {"worlds": [_foundry_world_row(w, name) for w, name in rows]}


@router.put("/admin/foundry-worlds/{world_id}/local-trust")
async def set_foundry_world_trust(
    world_id: uuid.UUID,
    data: FoundryTrustRequest,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Trust, or stop trusting, one paired world to be fetched from on a
    private address. Trusting names the origin the administrator was shown and
    applies only if the world still has exactly that origin."""
    from sqlalchemy import update

    from app.models.foundry import FoundryWorld
    from app.services import audit_service, foundry_members

    world = await db.get(FoundryWorld, world_id)
    if world is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that world. Reload the list.",
        )
    if data.trusted:
        if (
            not data.origin
            or foundry_members.socket_origin(data.origin) is None
            or foundry_members.socket_origin(data.origin)[0] != data.origin
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Say which https address you're trusting.",
            )
        result = await db.execute(
            update(FoundryWorld)
            .where(FoundryWorld.id == world_id, FoundryWorld.origin == data.origin)
            .values(
                local_network_trusted_at=datetime.now(timezone.utc),
                local_network_trusted_by_id=current_user.id,
                local_network_trusted_origin=data.origin,
            )
        )
        if result.rowcount == 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="That world was paired again, so its address has changed. "
                "Look at the list again before trusting it.",
            )
        approved = data.origin
    else:
        await db.execute(
            update(FoundryWorld)
            .where(FoundryWorld.id == world_id)
            .values(
                local_network_trusted_at=None,
                local_network_trusted_by_id=None,
                local_network_trusted_origin=None,
            )
        )
        approved = world.origin
    host = foundry_members.socket_origin(approved)
    await audit_service.log_event(
        db,
        event="admin.foundry_world.local_trust",
        description="Foundry world local-network trust "
        + ("granted" if data.trusted else "withdrawn"),
        actor_id=current_user.id,
        campaign_id=world.campaign_id,
        context={
            "world_id": str(world_id),
            "trusted": data.trusted,
            "host": host[1] if host else None,
        },
    )
    await db.commit()
    await db.refresh(world)
    campaign_name = await db.scalar(
        select(Campaign.name).where(Campaign.id == world.campaign_id)
    )
    return _foundry_world_row(world, campaign_name or "")


# ── Data retention policy (#119) ───────────────────────────────────────────────


class RetentionPolicyRequest(BaseModel):
    audio_mode: str
    audio_days: int = Field(le=MAX_RETENTION_DAYS)
    transcript_mode: str
    transcript_months: int = Field(le=MAX_RETENTION_MONTHS)
    # The absolute cap (D24, `IS-311`). Additive and **optional**: a client
    # that predates D24 sends the four fields above, and omitting the cap
    # leaves whatever is configured alone rather than silently clearing an
    # administrator's ceiling — the same rule BackupConfigRequest.remote
    # follows (#414). The limits here are only the longest window there is
    # (#1587): "no longer than the cap" is a runtime setting, so that check
    # belongs in settings_service where the ordering lives.
    max_audio_mode: str | None = None
    max_audio_days: int | None = Field(default=None, le=MAX_RETENTION_DAYS)
    max_transcript_mode: str | None = None
    max_transcript_months: int | None = Field(default=None, le=MAX_RETENTION_MONTHS)


def _retention_payload(policy) -> dict:
    return {
        "audio_mode": policy.audio_mode,
        "audio_days": policy.audio_days,
        "transcript_mode": policy.transcript_mode,
        "transcript_months": policy.transcript_months,
        "max_audio_mode": policy.max_audio_mode,
        "max_audio_days": policy.max_audio_days,
        "max_transcript_mode": policy.max_transcript_mode,
        "max_transcript_months": policy.max_transcript_months,
    }


@router.get("/admin/settings/retention", status_code=status.HTTP_200_OK)
async def get_retention_policy(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Return the instance-default audio & transcript retention policy, and the cap."""
    from app.services.settings_service import get_retention_defaults

    return _retention_payload(await get_retention_defaults(db))


@router.put("/admin/settings/retention", status_code=status.HTTP_200_OK)
async def set_retention_policy(
    data: RetentionPolicyRequest,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Update the instance-default retention policy, and the cap above it (D24).

    Refuses a default that would outlive its own cap, naming both, rather than
    adjusting one of them to fit: this is a decision about how long people's
    recorded voices are kept, and an administrator who typed two numbers should
    be told they disagree rather than shown a third.

    Both sides are validated before either is written — see
    ``settings_service.set_retention_defaults`` for why that matters when the
    two halves are two rows.
    """
    from app.services import audit_service
    from app.services.settings_service import (
        get_retention_defaults,
        set_retention_defaults,
    )

    try:
        await set_retention_defaults(
            db,
            audio_mode=data.audio_mode,
            audio_days=data.audio_days,
            transcript_mode=data.transcript_mode,
            transcript_months=data.transcript_months,
            max_audio_mode=data.max_audio_mode,
            max_audio_days=data.max_audio_days,
            max_transcript_mode=data.max_transcript_mode,
            max_transcript_months=data.max_transcript_months,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )

    payload = _retention_payload(await get_retention_defaults(db))
    await audit_service.log_event(
        db,
        event="admin.settings.retention.updated",
        description="Instance-default retention policy updated",
        actor_id=current_user.id,
        context=payload,
    )
    await db.commit()

    # Saying what is kept is the setup step "what is kept", done (D108).
    from app.services.settings_service import settle_setup_step

    await settle_setup_step(db, "retention")
    return payload


class RetentionCapPreviewItem(BaseModel):
    campaign_id: uuid.UUID
    name: str
    owner_name: str | None
    owner_last_seen_at: datetime | None
    audio_sessions: int
    transcript_sessions: int


@router.get(
    "/admin/settings/retention/preview",
    response_model=list[RetentionCapPreviewItem],
)
async def preview_retention_cap(
    audio_mode: str | None = Query(default=None),
    audio_days: int | None = Query(default=None, ge=1, le=MAX_RETENTION_DAYS),
    transcript_mode: str | None = Query(default=None),
    transcript_months: int | None = Query(default=None, ge=1, le=MAX_RETENTION_MONTHS),
    max_audio_mode: str | None = Query(default=None),
    max_audio_days: int | None = Query(default=None, ge=1, le=MAX_RETENTION_DAYS),
    max_transcript_mode: str | None = Query(default=None),
    max_transcript_months: int | None = Query(
        default=None, ge=1, le=MAX_RETENTION_MONTHS
    ),
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[RetentionCapPreviewItem]:
    """Which campaigns a proposed instance default or cap would cut, before it
    is saved (IS-311's confirm, §3.2; the default since #1591, for the campaigns
    that set nothing of their own).

    Each query parameter left out keeps what is stored for that one field, so a
    caller only has to name what it is actually proposing to change. ``422``
    for a mode that doesn't exist, or one that needs a number and has none.

    Every campaign's own setting is resolved twice — against today's stored
    policy and against the *proposed* one — with
    ``settings_service.effective_retention_from``, the same clamp the sweep
    itself uses. The two results are each run through
    ``retention.select_retention_catch`` (the sweep's own selection), and the
    two selections are diffed: a campaign is only listed when the proposed
    cap catches a session that today's does not. An override already at or
    inside both cap sets is not the confirm's business, and neither is a
    campaign the sweep would not touch either way.

    A campaign in the trash is skipped, the same as the sweep skips it —
    nothing may touch its audio while it can still be restored whole (#405).
    """
    from dataclasses import replace

    from app import retention
    from app.services.settings_service import (
        check_retention_defaults,
        effective_retention_from,
        get_retention_defaults,
    )

    current_defaults = await get_retention_defaults(db)
    proposed = {
        "audio_mode": audio_mode,
        "audio_days": audio_days,
        "transcript_mode": transcript_mode,
        "transcript_months": transcript_months,
        "max_audio_mode": max_audio_mode,
        "max_audio_days": max_audio_days,
        "max_transcript_mode": max_transcript_mode,
        "max_transcript_months": max_transcript_months,
    }
    proposed_defaults = replace(
        current_defaults, **{k: v for k, v in proposed.items() if v is not None}
    )
    try:
        # What saving it asks first: both modes exist, and each has its number.
        check_retention_defaults(proposed_defaults)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    campaigns = (
        (await db.execute(select(Campaign).where(Campaign.deleted_at.is_(None))))
        .scalars()
        .all()
    )

    now = retention.retention_now()
    items: list[RetentionCapPreviewItem] = []
    for campaign in campaigns:
        today_policy = effective_retention_from(
            current_defaults,
            campaign.audio_retention_mode,
            campaign.audio_retention_days,
            campaign.transcript_retention_mode,
            campaign.transcript_retention_months,
        )
        proposed_policy = effective_retention_from(
            proposed_defaults,
            campaign.audio_retention_mode,
            campaign.audio_retention_days,
            campaign.transcript_retention_mode,
            campaign.transcript_retention_months,
        )
        if proposed_policy == today_policy:
            # The proposed cap changes nothing for this campaign's own
            # resolved policy, so it cannot catch anything new either.
            continue

        async def _today(_campaign_id, policy=today_policy):
            return policy

        async def _proposed(_campaign_id, policy=proposed_policy):
            return policy

        today_catch = await retention.select_retention_catch(
            db, now=now, policy_for=_today, campaign_id=campaign.id
        )
        proposed_catch = await retention.select_retention_catch(
            db, now=now, policy_for=_proposed, campaign_id=campaign.id
        )
        today_audio_ids = {s.id for s in today_catch.audio}
        today_transcript_ids = {s.id for s in today_catch.transcripts}
        new_audio = sum(1 for s in proposed_catch.audio if s.id not in today_audio_ids)
        new_transcripts = sum(
            1 for s in proposed_catch.transcripts if s.id not in today_transcript_ids
        )
        if not new_audio and not new_transcripts:
            continue

        owner = await db.get(User, campaign.owner_id)
        items.append(
            RetentionCapPreviewItem(
                campaign_id=campaign.id,
                name=campaign.name,
                owner_name=owner.effective_display_name if owner else None,
                owner_last_seen_at=owner.last_login_at if owner else None,
                audio_sessions=new_audio,
                transcript_sessions=new_transcripts,
            )
        )

    items.sort(key=lambda i: i.name)
    return items


# ── Database backup ────────────────────────────────────────────────────────────


class BackupConfigRequest(BaseModel):
    enabled: bool
    destination_path: str
    retention_count: int
    # Additive (#414): an older admin UI omits both and keeps local-only
    # behaviour rather than silently clearing a configured remote.
    remote: str | None = None
    include_audio: bool | None = None
    # Additive (#795, IS-396, A6): an older client that omits this keeps
    # whatever is stored — defaulting to on (see
    # settings_service.get_backup_config) rather than silently turning off a
    # snapshot of a campaign's uploaded images.
    include_media: bool | None = None


class BackupLogItem(BaseModel):
    id: uuid.UUID
    started_at: datetime
    completed_at: datetime | None
    status: str
    size_bytes: int | None
    # Where the dump is on this server, or None — a failed run, or a shipped
    # backup recorded before #753, when the remote was written over it.
    destination: str | None
    # Where it was shipped, already redacted (#414, #753). Not a path.
    remote_destination: str | None = None
    # Where the audio snapshot is, if this run made one (#795, IS-396). None
    # for a run with no audio archive, and for a row from before this column
    # existed — its path is only derived on demand, by verify.
    audio_archive_path: str | None = None
    # Where the uploaded-media snapshot is, if this run made one (#795,
    # IS-396). None for a run with no media archive, and for a row from
    # before this column existed.
    media_archive_path: str | None = None
    error_message: str | None

    model_config = {"from_attributes": True}


@router.get("/admin/backup/config", status_code=status.HTTP_200_OK)
async def get_backup_config_endpoint(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Return the current database backup configuration.

    ``remote`` is write-only for its credentials (#795), as the per-campaign
    AI keys already are: what comes back has its parameter block redacted by
    ``redact_remote`` (a plain, credential-free remote is returned unchanged,
    since there is nothing in it to hide). ``credentials_set`` says whether
    the configured remote actually carries an inline parameter block that was
    redacted — a remote naming only rclone's own stored config reports
    ``False`` even though a remote *is* configured.
    """
    from app.services.settings_service import get_backup_config

    from app.services.backup_offsite_service import rclone_available, redact_remote

    config = await get_backup_config(db)
    redacted_remote = redact_remote(config.remote)
    return {
        "enabled": config.enabled,
        "destination_path": config.destination_path,
        "retention_count": config.retention_count,
        "backup_root": get_backup_root_display(),
        "remote": redacted_remote,
        "credentials_set": bool(config.remote) and redacted_remote != config.remote,
        "include_audio": config.include_audio,
        "include_media": config.include_media,
        # So the UI can say "configured but this image can't do it" rather than
        # letting the operator find out from a failed backup (#414).
        "rclone_available": rclone_available(),
    }


@router.put("/admin/backup/config", status_code=status.HTTP_200_OK)
async def set_backup_config_endpoint(
    data: BackupConfigRequest,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Update the database backup configuration.

    ``remote`` follows the write-only pattern of #795: a client sends back
    exactly what the GET returned (the redacted form) when the field was left
    untouched, or that form with another folder, and the stored credentials
    are kept in both cases (``restore_remote``, #1604). The redacted form with
    anything else changed is a 400. Anything else typed in that field is
    validated and stored as-is, including an empty string, which clears it.
    """
    from app.services import audit_service
    from app.services.settings_service import (
        KEY_BACKUP_CONFIG,
        get_backup_config,
        set_setting,
    )

    from app.services.backup_offsite_service import (
        redact_remote,
        restore_remote,
        validate_remote,
    )

    try:
        normalized_destination = normalize_backup_destination(data.destination_path)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    existing = await get_backup_config(db)
    try:
        if data.remote is None:
            # The field was omitted altogether — an older client, or a PUT
            # that only touches other settings. Keep what is stored.
            remote = existing.remote
        elif data.remote == redact_remote(existing.remote):
            # The redacted form came back unchanged: the admin didn't touch
            # the field, so keep the real value (credentials included) rather
            # than store the redacted placeholder over it.
            remote = existing.remote
        else:
            remote = validate_remote(restore_remote(data.remote, existing.remote))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    include_audio = (
        existing.include_audio if data.include_audio is None else data.include_audio
    )
    include_media = (
        existing.include_media if data.include_media is None else data.include_media
    )

    retention_count = max(1, data.retention_count)
    await set_setting(
        db,
        KEY_BACKUP_CONFIG,
        {
            "enabled": data.enabled,
            "destination_path": normalized_destination,
            "retention_count": retention_count,
            "remote": remote,
            "include_audio": include_audio,
            "include_media": include_media,
        },
    )
    # Never the remote's value, redacted or not (#795) — only whether it
    # changed. The remote CAN carry secrets: rclone accepts an inline
    # connection string of the form
    # ":s3,access_key_id=…,secret_access_key=…:bucket", which is easy to
    # paste into the field without realising it would land in the audit log,
    # and even the redacted shape names the backend and the path. Named
    # remotes keep their credentials in rclone's own config and are
    # unaffected either way.
    await audit_service.log_event(
        db,
        event="admin.settings.backup.updated",
        description="Database backup settings updated",
        actor_id=current_user.id,
        context={
            "enabled": data.enabled,
            "destination_path": normalized_destination,
            "retention_count": retention_count,
            "remote_changed": remote != existing.remote,
            "remote_cleared": bool(existing.remote) and not remote,
            "include_audio": include_audio,
            "include_media": include_media,
        },
    )
    await db.commit()
    # Backups set up here are the setup step of the same name done (D108).
    from app.services.settings_service import settle_setup_step

    await settle_setup_step(db, "backups")
    return {
        "enabled": data.enabled,
        "destination_path": normalized_destination,
        "retention_count": retention_count,
        "backup_root": get_backup_root_display(),
        "remote": redact_remote(remote),
        "credentials_set": bool(remote) and redact_remote(remote) != remote,
        "include_audio": include_audio,
        "include_media": include_media,
    }


@router.get("/admin/backup/logs", response_model=list[BackupLogItem])
async def list_backup_logs(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[BackupLogItem]:
    """Return the 20 most recent backup log entries, newest first."""
    from sqlalchemy import desc

    from app.models.backup_log import BackupLog

    rows = await db.execute(
        select(BackupLog).order_by(desc(BackupLog.started_at)).limit(20)
    )
    return [
        BackupLogItem(
            id=r.id,
            started_at=r.started_at,
            completed_at=r.completed_at,
            status=r.status.value,
            size_bytes=r.size_bytes,
            destination=r.destination,
            remote_destination=r.remote_destination,
            audio_archive_path=r.audio_archive_path,
            media_archive_path=r.media_archive_path,
            error_message=r.error_message,
        )
        for r in rows.scalars()
    ]


@router.post("/admin/backup/run", status_code=status.HTTP_202_ACCEPTED)
async def trigger_backup(
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Immediately queue a backup run, bypassing the schedule check."""
    from app.services import audit_service
    from app.tasks.cleanup_tasks import run_scheduled_backup

    await enqueue(run_scheduled_backup, force=True)
    await audit_service.log_event(
        db,
        event="admin.backup.run_queued",
        description="Backup run queued manually from the admin console",
        actor_id=current_user.id,
    )
    await db.commit()
    return {"detail": "Backup queued."}


# ── Backup archive read-back (#728, IS-252, D70) ──────────────────────────────
#
# This reads the archive; it does not restore it — a departure from the
# drawing recorded on #728 before building, not a shortcut taken quietly.
# A full restore rehearsal is a much larger and riskier thing to run from a
# web request than reading a TOC, and is not what this PR builds.


class BackupVerifyRequest(BaseModel):
    # None = the newest successful backup. Set to check a specific one instead.
    log_id: uuid.UUID | None = None


class BackupVerifyResponse(BaseModel):
    verified: bool
    path: str | None  # only populated when verified — see the docstring below
    size_bytes: int | None
    entries: int | None
    taken_at: datetime | None
    detail: str | None  # one sentence; never pg_restore's raw stderr
    # The audio snapshot beside the dump, read back the same way (#795,
    # IS-396). All None when the row never had one to find — the common case,
    # since `include_audio` is off by default (#414) — never an error on its
    # own account.
    audio_archive_path: str | None = None
    audio_archive_size_bytes: int | None = None
    audio_archive_files: int | None = None
    audio_archive_detail: str | None = None
    # The uploaded-media snapshot beside the dump, read back the same way
    # (#795, IS-396, A6). All None when the row never had one — the common
    # case for a row from before `include_media` existed, or when a run's
    # `include_media` was off — never an error on its own account.
    media_archive_path: str | None = None
    media_archive_size_bytes: int | None = None
    media_archive_files: int | None = None
    media_archive_detail: str | None = None


_PG_RESTORE_TIMEOUT_SECONDS = 30
# Unpacking the whole archive takes longer than listing it. Under nginx's 300 s
# for an API call, so the answer is this route's and not a gateway's.
_PG_RESTORE_READ_TIMEOUT_SECONDS = 240


def _read_back_side_archive(
    *,
    recorded: str | None,
    destination: str | None,
    derive,
    label: str,
) -> tuple[str | None, int | None, int | None, str | None]:
    """Best-effort read-back of a snapshot beside a backup's dump (#795).

    Shared by the audio and media archives, which are read back identically
    apart from *label* (in the one detail sentence this ever writes) and
    *derive* — audio's older rows can have their name rebuilt from the
    dump's, via ``derive_audio_archive_path``; media has no naming scheme
    predating its own column, so it passes ``None`` and never derives one.

    Silent (all ``None``) when there is nothing to find — the common case,
    since both `include_audio` and this row's `include_media` at the time it
    ran may have been off, or off by default (#414). Reported in the
    returned detail only once a candidate file is actually found and cannot
    be opened, or the row itself recorded a path that is now missing — both
    real gaps, distinct from "this backup never made one".
    """
    import tarfile
    from pathlib import Path

    candidate_str = recorded
    if candidate_str is None and destination and derive is not None:
        derived_path = derive(Path(destination))
        candidate_str = str(derived_path) if derived_path else None

    if not candidate_str:
        return None, None, None, None

    try:
        candidate = Path(candidate_str).resolve()
        candidate.relative_to(get_backup_root())
    except (OSError, ValueError):
        candidate = None

    if candidate is None or not candidate.is_file():
        if recorded:
            return (
                None,
                None,
                None,
                f"The recorded {label} archive was not found — it may have "
                "been pruned, moved, or deleted.",
            )
        return None, None, None, None

    size_bytes = candidate.stat().st_size
    try:
        with tarfile.open(candidate) as tf:
            files = sum(1 for _ in tf.getmembers())
            # To the very end, where gzip keeps its checksum: damage inside a
            # file's bytes is noticed nowhere else.
            while tf.fileobj.read(1 << 20):
                pass
    except (tarfile.TarError, OSError, EOFError, zlib.error):
        # A gzip cut short raises EOFError, a damaged one zlib.error: neither
        # is a TarError.
        return (
            None,
            size_bytes,
            None,
            f"The {label} archive could not be read as a tar file.",
        )

    return str(candidate), size_bytes, files, None


def _side_archive_fields(
    audio: tuple[str | None, int | None, int | None, str | None],
    media: tuple[str | None, int | None, int | None, str | None],
) -> dict:
    """The eight ``*_archive_*`` fields every ``BackupVerifyResponse`` carries."""
    audio_path, audio_size, audio_files, audio_detail = audio
    media_path, media_size, media_files, media_detail = media
    return {
        "audio_archive_path": audio_path,
        "audio_archive_size_bytes": audio_size,
        "audio_archive_files": audio_files,
        "audio_archive_detail": audio_detail,
        "media_archive_path": media_path,
        "media_archive_size_bytes": media_size,
        "media_archive_files": media_files,
        "media_archive_detail": media_detail,
    }


def _pg_restore_unavailable_response(
    *,
    size_bytes: int | None,
    taken_at: datetime | None,
    audio: tuple[str | None, int | None, int | None, str | None],
    media: tuple[str | None, int | None, int | None, str | None],
) -> BackupVerifyResponse:
    return BackupVerifyResponse(
        verified=False,
        path=None,
        size_bytes=size_bytes,
        entries=None,
        taken_at=taken_at,
        detail=(
            "pg_restore is not installed in this image, so the archive's "
            "contents could not be checked."
        ),
        **_side_archive_fields(audio, media),
    )


@router.post("/admin/backup/verify", response_model=BackupVerifyResponse)
async def verify_backup(
    data: BackupVerifyRequest | None = None,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> BackupVerifyResponse:
    """Read back the newest successful backup (or one by id) with `pg_restore`.

    Lists what is in it, then unpacks all of it to nowhere, so that a dump cut
    short after its list is found too.

    Reads only — see the section note above for why this does not restore.
    ``verified: false`` always carries a one-sentence reason in ``detail``:
    the file is missing, unreadable, truncated, or was written by a `pg_dump`
    this server's `pg_restore` refuses (#429's failure, discovered here
    instead of during an actual disaster).

    Neither the archive's real filesystem path nor `pg_restore`'s raw stderr
    is ever put in ``detail`` — both can carry more than an admin needs to
    see, and stderr in particular can echo the path verbatim. `path` is only
    populated in the `verified: true` response, matching what the drawing
    shows on success.
    """
    import shutil
    import subprocess
    from pathlib import Path

    from sqlalchemy import desc

    from app.models.backup_log import BackupLog, BackupStatus
    from app.services import audit_service

    log_id = data.log_id if data is not None else None

    stmt = select(BackupLog).where(BackupLog.status == BackupStatus.success)
    if log_id is not None:
        stmt = stmt.where(BackupLog.id == log_id)
    stmt = stmt.order_by(desc(BackupLog.started_at)).limit(1)
    row = (await db.execute(stmt)).scalar_one_or_none()

    if row is None:
        detail = (
            "No successful backup has been recorded yet."
            if log_id is None
            else "No successful backup was found with that id."
        )
        return BackupVerifyResponse(
            verified=False,
            path=None,
            size_bytes=None,
            entries=None,
            taken_at=None,
            detail=detail,
        )

    taken_at = row.completed_at or row.started_at
    # Independent of whether the dump itself can still be read below — a row
    # can have a fine dump and a missing archive, or vice versa (#795).
    from app.services.backup_offsite_service import derive_audio_archive_path

    audio = await asyncio.to_thread(
        _read_back_side_archive,
        recorded=row.audio_archive_path,
        destination=row.destination,
        derive=derive_audio_archive_path,
        label="audio",
    )
    media = await asyncio.to_thread(
        _read_back_side_archive,
        recorded=row.media_archive_path,
        destination=row.destination,
        # No naming scheme predates this column (unlike audio) — nothing to
        # derive for an older row.
        derive=None,
        label="media",
    )

    # `BackupLog.destination` is the dump's local path, whether or not it was
    # also shipped off-host — the remote has its own column (#753). A row from
    # before #753 that was shipped has no local path at all: the remote spec
    # was written over it, and the migration moved it out rather than leave a
    # non-path here. That row is reported, not guessed at. The containment
    # check stays regardless: this value is opened as a file.
    archive_path: Path | None = None
    if row.destination:
        try:
            candidate = Path(row.destination).resolve()
            candidate.relative_to(get_backup_root())
        except (OSError, ValueError):
            candidate = None
        if candidate is not None and candidate.is_file():
            archive_path = candidate

    if archive_path is None:
        if not row.destination:
            detail = (
                "No local copy of this backup was recorded, so it cannot be "
                "read back here."
            )
        else:
            detail = (
                "No local copy of this backup was found to read back — it may "
                "have been pruned, moved, or deleted."
            )
        if row.remote_destination:
            detail += " Its off-host copy was not checked."
        return BackupVerifyResponse(
            verified=False,
            path=None,
            size_bytes=None,
            entries=None,
            taken_at=taken_at,
            detail=detail,
            **_side_archive_fields(audio, media),
        )

    size_bytes = archive_path.stat().st_size

    if shutil.which("pg_restore") is None:
        return _pg_restore_unavailable_response(
            size_bytes=size_bytes, taken_at=taken_at, audio=audio, media=media
        )

    try:
        listed = await asyncio.to_thread(
            subprocess.run,
            ["pg_restore", "--list", str(archive_path)],
            capture_output=True,
            timeout=_PG_RESTORE_TIMEOUT_SECONDS,
        )
        result = listed
        if listed.returncode == 0:
            # The list is at the front of the file, so it reads well from a
            # dump whose data was cut off. Writing the restore out to nowhere
            # unpacks every table.
            result = await asyncio.to_thread(
                subprocess.run,
                ["pg_restore", "--file=/dev/null", str(archive_path)],
                capture_output=True,
                timeout=_PG_RESTORE_READ_TIMEOUT_SECONDS,
            )
    except subprocess.TimeoutExpired:
        return BackupVerifyResponse(
            verified=False,
            path=None,
            size_bytes=size_bytes,
            entries=None,
            taken_at=taken_at,
            detail="Reading the archive timed out.",
            **_side_archive_fields(audio, media),
        )
    except OSError:
        return _pg_restore_unavailable_response(
            size_bytes=size_bytes, taken_at=taken_at, audio=audio, media=media
        )

    if result.returncode != 0:
        stderr = result.stderr.decode(errors="replace").lower()
        if "unsupported version" in stderr:
            detail = (
                "This archive was written by a newer pg_dump than this "
                "server's pg_restore can read (see #429)."
            )
        elif "unexpected end of file" in stderr or "corrupt" in stderr:
            detail = "The backup archive appears truncated or corrupted."
        elif "no such file" in stderr or "could not open" in stderr:
            detail = "The backup archive could not be opened."
        else:
            detail = "The backup archive could not be read by pg_restore."
        return BackupVerifyResponse(
            verified=False,
            path=None,
            size_bytes=size_bytes,
            entries=None,
            taken_at=taken_at,
            detail=detail,
            **_side_archive_fields(audio, media),
        )

    entries = sum(
        1
        for line in listed.stdout.decode(errors="replace").splitlines()
        if line.strip() and not line.lstrip().startswith(";")
    )

    # Never the path or stderr — see the docstring. Entry count and size only.
    await audit_service.log_event(
        db,
        event="admin.backup.verified",
        description="Backup archive read back with pg_restore",
        actor_id=current_user.id,
        context={"entries": entries, "size_bytes": size_bytes},
    )
    await db.commit()

    return BackupVerifyResponse(
        verified=True,
        path=str(archive_path),
        size_bytes=size_bytes,
        entries=entries,
        taken_at=taken_at,
        detail=None,
        **_side_archive_fields(audio, media),
    )


# ── Lore pipeline mode ─────────────────────────────────────────────────────────


class LorePipelineModeRequest(BaseModel):
    mode: str  # "multi_pass" or "single_pass"


@router.get("/admin/settings/lore-pipeline", status_code=status.HTTP_200_OK)
async def get_lore_pipeline_mode_endpoint(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Return the current lore generation pipeline mode."""
    from app.services.settings_service import get_lore_pipeline_mode

    mode = await get_lore_pipeline_mode(db)
    return {"mode": mode}


@router.put("/admin/settings/lore-pipeline", status_code=status.HTTP_200_OK)
async def set_lore_pipeline_mode_endpoint(
    data: LorePipelineModeRequest,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Set the lore generation pipeline mode ('multi_pass' or 'single_pass')."""
    from app.services import settings_service

    key = settings_service.KEY_LORE_PIPELINE_MODE
    if refusal := settings_service.mode_refusal(key, data.mode):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=refusal)
    await settings_service.save_mode(db, key, data.mode, current_user.id)
    await db.commit()
    return {"mode": data.mode}


# ── Summarisation mode (#334) ──────────────────────────────────────────────────


class SummarisationModeRequest(BaseModel):
    mode: str  # "beats" or "prose"


@router.get("/admin/settings/summarisation", status_code=status.HTTP_200_OK)
async def get_summarisation_mode_endpoint(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Return the current summarisation mode, and what choosing it costs."""
    from app.services.settings_service import get_summarisation_mode

    mode = await get_summarisation_mode(db)
    return {
        "mode": mode,
        "description": (
            "'beats' extracts structured events, checks each one against the "
            "transcript in code, and writes the summary only from those that "
            "pass — so chronology and attribution are verified rather than "
            "trusted. 'prose' is the pre-v4.0.0 path: the transcript goes "
            "straight to prose and neither is checked. Keep 'beats' unless you "
            "are working around a specific problem with it."
        ),
    }


@router.put("/admin/settings/summarisation", status_code=status.HTTP_200_OK)
async def set_summarisation_mode_endpoint(
    data: SummarisationModeRequest,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Set the summarisation mode ('beats' or 'prose').

    A rollback lever kept for one release (#334), distinct from the automatic
    fallback: that already handles a provider which cannot hold a JSON shape,
    whereas this exists so a self-hoster who hits a problem with the verified
    path mid-campaign can get last release's behaviour without editing code.
    """
    from app.services import settings_service

    key = settings_service.KEY_SUMMARISATION_MODE
    if refusal := settings_service.mode_refusal(key, data.mode):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=refusal)
    await settings_service.save_mode(db, key, data.mode, current_user.id)
    await db.commit()
    return {"mode": data.mode}


# ── What the configured AI providers can and cannot do (#358) ────────────────


@router.get("/admin/ai/capabilities", response_model=dict)
async def get_ai_capabilities(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Describe the configured ASR and LLM providers, and the gaps they leave.

    The provider abstraction has declared all of this since #350/#351 and
    nothing read it, so a self-hoster whose endpoint cannot enforce a JSON
    schema or return word timestamps saw only the consequences — approximate
    quote timings, events dropped from a summary — with nothing naming the
    cause. That reads as "Wayside Table is bad at this" rather than "this
    provider cannot do that, and here is the setting that changes it".

    Describes rather than acts, so an unconfigured side is data: it comes back
    with ``configured: false`` and a reason, never a 4xx. Someone opening this
    page to find out what is wrong should not be met with an error.
    """
    from app.services.capability_service import describe_ai_configuration

    return await describe_ai_configuration(db)


# ── How fast the configured hardware actually is (#353, #354) ────────────────


@router.post("/admin/ai/preflight", response_model=dict)
async def run_ai_preflight(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Measure the configured providers and classify the deployment.

    POST because it makes outbound calls and writes a row — this is the only
    endpoint in the AI group that *does* something rather than describing what
    is already known.

    Deliberately not a background task. It is one health round trip and one
    short generation, so it finishes in seconds on any deployment fast
    enough to matter and in a couple of minutes on one that is not — and a
    measurement whose result appears somewhere else, later, is a measurement
    nobody waits for. The request is bounded by the AI timeouts, which on the
    CPU profile are the longer ones, which is the case this exists to serve.

    A provider that is unconfigured or unreachable is *recorded*, not raised:
    "your Whisper endpoint did not answer" is the finding, and an admin who
    opened this page to find out what is wrong should be told, not 500ed.
    """
    from app.services.preflight_service import run_preflight

    return await run_preflight(db)


@router.get("/admin/ai/preflight", response_model=dict)
async def get_ai_preflight(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """The last preflight result, or ``{"ran_at": null}`` if none has run.

    Not a 404. "Nobody has measured this deployment yet" is the normal state of
    a fresh install and is exactly what the panel needs to render its empty
    case; an error would make the front end treat a new deployment as broken.
    """
    from app.services.preflight_service import get_preflight

    return await get_preflight(db) or {"ran_at": None}


# ── What the AI pipeline actually consumed (#357) ────────────────────────────
#
# Admin-only, and not because the numbers are secret: they are the operator's
# own costs, they cover every campaign on the deployment, and a GM has no use
# for another group's token counts.
#
# The window is expressed in days rather than as a date range because every
# question this answers is "recently" — what did last month cost, is this
# campaign more expensive than that one — and a range picker is a second thing
# to get wrong for no extra answer.

#: Two years. Long enough for a year-on-year comparison, short enough that the
#: query stays a bounded read.
_MAX_USAGE_DAYS = 730


@router.get("/admin/ai/usage", response_model=dict)
async def get_ai_usage(
    days: int = Query(30, ge=1, le=_MAX_USAGE_DAYS),
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """What the AI pipeline consumed, per session, per campaign and per month.

    The question this exists for is "what does a customer cost per month", which
    could not be answered at all before #357 — nothing recorded audio hours,
    tokens or provider time, so a hosted price was a projection and a
    self-hoster had no idea what an evening of play cost in GPU minutes.

    Every dollar figure is a **list-rate estimate** (``cost_is_estimate``, with
    the rate table's date in ``pricing_as_of``): no bundled provider reports
    what it actually charged. Rows from a self-hosted stack carry no cost at
    all — ``est_cost_usd`` is null and ``compute_seconds`` is the figure that
    means something, which is why the two travel together rather than the second
    being derived from the first.

    Returns ``{sessions, campaigns, months, pricing_as_of, days}``. An empty
    deployment gets empty lists, not a 404: "nothing has been processed yet" is
    a legitimate answer to this question and the page should render it.
    """
    from app.services.usage_service import usage_report

    return await usage_report(db, days=days)


@router.get("/admin/ai/usage/campaigns/{campaign_id}", response_model=dict)
async def get_campaign_ai_usage(
    campaign_id: uuid.UUID,
    days: int = Query(30, ge=1, le=_MAX_USAGE_DAYS),
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """One campaign's runs and rollup, in the shape of the wider report.

    Deliberately does not 404 on a campaign with no usage rows, only on one that
    does not exist. "This group has recorded nothing in the last 30 days" is an
    answer, and an empty table says it more clearly than an error does.
    """
    from app.services.usage_service import campaign_usage_report

    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that campaign. Check the link and try again.",
        )
    return await campaign_usage_report(db, campaign_id, days=days)


# ── What campaigns exist on this instance (#437) ─────────────────────────────
#
# Campaign visibility is scoped to membership everywhere else, which leaves an
# operator unable to answer the first question a support request raises: what
# is on this box, and who runs it. A restored database once left the operator's
# own login holding no memberships, and the instance read as having no
# campaigns at all.
#
# **Metadata only, deliberately.** This says that a campaign exists and who
# runs it. It returns no campaign *content* — no notes, summaries, wiki,
# transcripts, not even the description — because "the operator can diagnose
# Discord routing" and "the operator can read your table's private notes" are
# different powers, and only the first is being granted here. Drill-through is
# a separate decision and would come with an audit entry; do not quietly widen
# this response into one.


class AdminCampaignGm(BaseModel):
    """One GM of a campaign, in the only terms an operator needs to name them."""

    id: uuid.UUID
    display_name: str


class AdminCampaignListItem(BaseModel):
    """One campaign on the instance — existence, ownership and routing only."""

    id: uuid.UUID
    name: str
    game_system: str | None
    # Who is accountable for it (#644) — the first person a support request
    # about the campaign should reach, and not necessarily one of the GMs.
    owner: AdminCampaignGm
    gms: list[AdminCampaignGm]  # join order; may be empty since #644
    gm_count: int  # >1 is the #411 shape worth spotting
    member_count: int
    session_count: int  # every session, cancelled ones included
    has_guild: bool
    has_notification_channel: bool
    # ``discord_delivery_status["state"] == "failing"`` (#369). False also
    # covers NULL, "nothing has been tried yet" — an untested channel has not
    # failed, it is unknown, and that distinction belongs on the campaign page
    # rather than in a one-line operator inventory.
    discord_delivery_failing: bool
    # When the last failure was recorded (the status blob's own ``at``), so
    # the page can say "Posts failing since Friday" rather than only that they
    # are. Null unless ``discord_delivery_failing`` is true.
    delivery_failing_since: datetime | None
    # The owner's ``users.last_login_at`` — "has not been here for seven
    # months" (IS-397's hand-on dialog). Null if they have never signed in.
    owner_last_seen_at: datetime | None
    # Whether a ``campaign_ai_settings`` row gives this campaign its own LLM or
    # ASR endpoint, independent of the instance-level
    # ``allow_campaign_ai_overrides`` switch — the point is "who is this
    # campaign billing", not whether the override is currently in effect.
    uses_own_ai: bool
    # Only the retention fields this campaign actually overrides (#119, #427);
    # ``{}`` means it inherits the instance default for all four. Unset fields
    # are dropped rather than serialised as null so the object reads as exactly
    # the override set.
    retention_overrides: dict[str, str | int]
    is_archived: bool
    created_at: datetime
    deleted_at: datetime | None  # null unless include_deleted surfaced it
    # When a campaign in the bin goes for good: ``retention.trash_purge_at``,
    # the function the purge itself uses (#872). Null unless it is in the bin.
    purge_at: datetime | None = None


_RETENTION_OVERRIDE_FIELDS = (
    "audio_retention_mode",
    "audio_retention_days",
    "transcript_retention_mode",
    "transcript_retention_months",
)


def _delivery_is_failing(status_blob: dict | None) -> bool:
    """Whether the bot's last word on this campaign's channel was a failure."""
    return isinstance(status_blob, dict) and status_blob.get("state") == "failing"


def _delivery_failing_since(status_blob: dict | None) -> datetime | None:
    """The status blob's own ``at``, parsed, when it is failing — else None."""
    if not _delivery_is_failing(status_blob):
        return None
    at = status_blob.get("at")
    if not at:
        return None
    try:
        return datetime.fromisoformat(at)
    except (TypeError, ValueError):
        return None


@router.get("/admin/campaigns", response_model=list[AdminCampaignListItem])
async def list_all_campaigns(
    include_deleted: bool = Query(False),
    limit: int | None = Query(None, ge=1, le=100_000),
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[AdminCampaignListItem]:
    """Every campaign on the instance, regardless of the caller's membership.

    Metadata only — see the section note above.

    Soft-deleted campaigns (#405) are excluded unless ``include_deleted`` is
    set, in which case they come back with ``deleted_at`` populated so they can
    be told apart at a glance. Archived campaigns are always included: archiving
    is a lifecycle state, not a deletion, and an operator asking what exists here
    wants them.

    Whole unless ``limit`` asks for the first few (#1670): Admin's own list
    reads a hundred at a time, and the pickers that name a campaign need all.

    Two queries regardless of how many campaigns there are — the counts are
    correlated subqueries and the GMs are one keyed fetch — rather than the
    obvious relationship-loading version, which walks the sessions table once
    per campaign.
    """
    member_count = (
        select(func.count())
        .select_from(CampaignMember)
        .where(CampaignMember.campaign_id == Campaign.id)
        .correlate(Campaign)
        .scalar_subquery()
    )
    gm_count = (
        select(func.count())
        .select_from(CampaignMember)
        .where(
            CampaignMember.campaign_id == Campaign.id,
            CampaignMember.role == MemberRole.gm,
        )
        .correlate(Campaign)
        .scalar_subquery()
    )
    session_count = (
        select(func.count())
        .select_from(Session)
        .where(Session.campaign_id == Campaign.id)
        .correlate(Campaign)
        .scalar_subquery()
    )
    uses_own_ai = (
        select(func.count())
        .select_from(CampaignAiSettings)
        .where(
            CampaignAiSettings.campaign_id == Campaign.id,
            (CampaignAiSettings.llm_endpoint_url.is_not(None))
            & (CampaignAiSettings.llm_endpoint_url != "")
            | (CampaignAiSettings.asr_endpoint_url.is_not(None))
            & (CampaignAiSettings.asr_endpoint_url != ""),
        )
        .correlate(Campaign)
        .scalar_subquery()
    )

    stmt = select(
        Campaign,
        member_count.label("member_count"),
        gm_count.label("gm_count"),
        session_count.label("session_count"),
        uses_own_ai.label("uses_own_ai"),
        User,
    ).join(User, User.id == Campaign.owner_id)
    if not include_deleted:
        stmt = stmt.where(Campaign.deleted_at.is_(None))
    # Case-insensitive: an operator scans this list as names, not as bytes, and
    # the C collation would file "aztec" after "Zephyr". Id breaks ties so the
    # order is stable across requests.
    stmt = stmt.order_by(func.lower(Campaign.name), Campaign.id).limit(limit)

    rows = list(await db.execute(stmt))
    if not rows:
        return []

    gm_rows = await db.execute(
        select(CampaignMember.campaign_id, User)
        .join(User, User.id == CampaignMember.user_id)
        .where(
            CampaignMember.role == MemberRole.gm,
            CampaignMember.campaign_id.in_([row[0].id for row in rows]),
        )
        .order_by(CampaignMember.joined_at, User.id)
    )
    gms_by_campaign: dict[uuid.UUID, list[AdminCampaignGm]] = {}
    for campaign_id, user in gm_rows:
        gms_by_campaign.setdefault(campaign_id, []).append(
            AdminCampaignGm(id=user.id, display_name=user.effective_display_name)
        )

    from app.services.settings_service import get_trash_retention_days

    # Read only when a campaign in the bin is listed, so the common case stays
    # at two queries (the bin's days are one more, never one per campaign).
    trash_days = (
        await get_trash_retention_days(db)
        if any(row[0].deleted_at is not None for row in rows)
        else 0
    )

    return [
        AdminCampaignListItem(
            id=campaign.id,
            name=campaign.name,
            game_system=campaign.game_system,
            owner=AdminCampaignGm(
                id=owner.id, display_name=owner.effective_display_name
            ),
            gms=gms_by_campaign.get(campaign.id, []),
            gm_count=n_gms,
            member_count=n_members,
            session_count=n_sessions,
            has_guild=bool(campaign.guild_id),
            has_notification_channel=bool(campaign.notification_channel_id),
            discord_delivery_failing=_delivery_is_failing(
                campaign.discord_delivery_status
            ),
            delivery_failing_since=_delivery_failing_since(
                campaign.discord_delivery_status
            ),
            owner_last_seen_at=owner.last_login_at,
            uses_own_ai=bool(own_ai),
            retention_overrides={
                field: getattr(campaign, field)
                for field in _RETENTION_OVERRIDE_FIELDS
                if getattr(campaign, field) is not None
            },
            is_archived=campaign.is_archived,
            created_at=campaign.created_at,
            deleted_at=campaign.deleted_at,
            purge_at=trash_purge_at(campaign.deleted_at, trash_days),
        )
        for campaign, n_members, n_gms, n_sessions, own_ai, owner in rows
    ]


class AdminCampaignMember(BaseModel):
    """One member, for the hand-on picker (IS-397). Metadata only — see the
    section note above; this is not the campaign's own member list."""

    user_id: uuid.UUID
    display_name: str
    role: str
    joined_at: datetime


@router.get(
    "/admin/campaigns/{campaign_id}/members",
    response_model=list[AdminCampaignMember],
)
async def list_campaign_members_for_admin(
    campaign_id: uuid.UUID,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[AdminCampaignMember]:
    """A campaign's members, metadata only, for the "hand it on" picker.

    404 on an unknown campaign; a campaign with no members yet (or none left)
    returns an empty list rather than erroring, same as the other admin lists.
    """
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that campaign. Check the link and try again.",
        )
    rows = await db.execute(
        select(CampaignMember, User)
        .join(User, User.id == CampaignMember.user_id)
        .where(CampaignMember.campaign_id == campaign_id)
        .order_by(CampaignMember.joined_at, User.id)
    )
    return [
        AdminCampaignMember(
            user_id=user.id,
            display_name=user.effective_display_name,
            role=member.role.value,
            joined_at=member.joined_at,
        )
        for member, user in rows
    ]


class AdminOwnerResponse(BaseModel):
    campaign_id: uuid.UUID
    owner_id: uuid.UUID
    previous_owner_id: uuid.UUID


@router.put("/admin/campaigns/{campaign_id}/owner", response_model=AdminOwnerResponse)
async def reassign_campaign_owner(
    campaign_id: uuid.UUID,
    body: AdminOwnerUpdate,
    current_user: User = Depends(require_admin),
    _: User = Depends(require_recent_proof),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AdminOwnerResponse:
    """Hand a campaign to another of its members, without an offer (#644).

    Recovery for an owner who has disappeared: they can neither transfer nor
    accept, and a campaign with an unreachable owner can never again be
    archived, trashed or have its GMs changed. The target must already be a
    member (400 otherwise) — this recovers a campaign for its group, it does not
    give one away. Written to the audit log, and any open offer is cancelled.

    Reaches trashed campaigns too, deliberately: a trashed campaign whose owner
    has gone is exactly the one nobody else could take back out of the trash.
    """
    from app.services import ownership_service

    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that campaign. Check the link and try again.",
        )
    try:
        previous = await ownership_service.reassign_owner(
            db, campaign, body.user_id, admin=current_user
        )
    except ownership_service.OwnershipError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    await db.commit()
    return AdminOwnerResponse(
        campaign_id=campaign.id, owner_id=body.user_id, previous_owner_id=previous
    )


# ── The index (D21, §2.1, lane 9 A) ──────────────────────────────────────────


class SkippedSetupStepResponse(BaseModel):
    step: str
    section: str


class AdminOverviewResponse(BaseModel):
    """Everything Admin's index shows a status line for, in one request.

    See ``app.services.admin_overview_service`` for what is and is not cheap
    enough to include here.
    """

    user_count: int
    admin_count: int
    owner_name: str | None
    campaign_count: int
    campaign_failing_count: int
    recordings_on_disk: int
    recordings_failed: int
    problem_count: int
    last_backup_status: str | None
    last_backup_at: datetime | None
    pack_count: int
    pack_failed_count: int
    pack_importing_count: int
    open_notices: int
    asr_configured: bool
    llm_configured: bool
    ai_gap_counts: dict[str, int]
    usage_runs_this_month: int
    email_configured: bool
    email_from_address: str | None
    any_secret_unreadable: bool
    ai_queue_backed_up: bool
    audit_total: int
    skipped_setup_steps: list[SkippedSetupStepResponse]
    # None when no bot URL is configured at all — distinct from False, which
    # means one is set and did not answer in time.
    bot_reachable: bool | None
    bot_key_ok: bool | None
    sign_ups_paused: bool


@router.get("/admin/overview", response_model=AdminOverviewResponse)
async def get_admin_overview(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AdminOverviewResponse:
    """The index's status lines, in one request (§2.1) rather than fourteen."""
    from app.services import admin_overview_service

    counts = await admin_overview_service.get_overview(db)
    return AdminOverviewResponse(
        user_count=counts.user_count,
        admin_count=counts.admin_count,
        owner_name=counts.owner_name,
        campaign_count=counts.campaign_count,
        campaign_failing_count=counts.campaign_failing_count,
        recordings_on_disk=counts.recordings_on_disk,
        recordings_failed=counts.recordings_failed,
        problem_count=len(await support_service.problems(db)),
        last_backup_status=counts.last_backup_status,
        last_backup_at=counts.last_backup_at,
        pack_count=counts.pack_count,
        pack_failed_count=counts.pack_failed_count,
        pack_importing_count=counts.pack_importing_count,
        open_notices=counts.open_notices,
        asr_configured=counts.asr_configured,
        llm_configured=counts.llm_configured,
        ai_gap_counts=counts.ai_gap_counts,
        usage_runs_this_month=counts.usage_runs_this_month,
        email_configured=counts.email_configured,
        email_from_address=counts.email_from_address,
        any_secret_unreadable=counts.any_secret_unreadable,
        ai_queue_backed_up=counts.ai_queue_backed_up,
        audit_total=counts.audit_total,
        skipped_setup_steps=[
            SkippedSetupStepResponse(step=s.step, section=s.section)
            for s in counts.skipped_setup_steps
        ],
        bot_reachable=counts.bot_reachable,
        bot_key_ok=counts.bot_key_ok,
        sign_ups_paused=counts.sign_ups_paused,
    )
