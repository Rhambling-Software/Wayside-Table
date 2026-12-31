"""Admin's index, in one request (D21, §2.1, lane 9 A).

Fourteen sections each used to need their own round trip to show a status
line. This is the one cheap read that answers all of them at once: counts and
the most recent row of each kind, never a fresh probe of anything external
except the bot, which is cached (see below) so opening the index is never the
thing that waits on a dead bot.

**Cheap reads only.** Every number here is a ``COUNT``/``MAX`` against an
already-indexed column, or a read of settings already in ``app_settings``.
Nothing here re-derives AI capabilities from a live probe —
``capability_service.describe_ai_configuration`` reads capabilities already
cached per endpoint (see its own docstring), which is what makes it safe to
call from a page load rather than only from the AI models section itself.

**The bot's status is the one external call, and it is bounded twice over:**
a 2-second timeout (shorter than the Discord section's own 5-second check,
because this one runs on every visit to the index rather than on demand), and
a 60-second cache shared by every request — module-level, like
``app.routers.public``'s site-numbers cache, and reset the same way for tests.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.backup_log import BackupLog
from app.models.campaign import Campaign
from app.models.content_notice import ContentNotice
from app.models.content_pack import ContentPack
from app.models.session import AudioProcessingStatus, Session
from app.models.session_usage import SessionUsage
from app.models.user import User
from app.services import ownership_service, settings_service

#: A skipped setup step's section, for the leftovers box (A5, D141). Kept here
#: rather than in the frontend's eventual ``adminSections.js`` so the API can
#: answer with something concrete before that file exists; page 4a section
#: addresses are drawn from this same vocabulary and may refine it.
_SETUP_STEP_SECTIONS: dict[str, str] = {
    "you": "users",
    "backups": "backup",
    "key": "discord",
    "retention": "recording",
    "ai": "ai",
    "discord": "discord",
}

_OPEN_NOTICE_STATUSES = ("received", "reviewing")
_PACK_SCOPE_INSTANCE = "instance"

#: Bounded well below the Discord section's own 5 s check (used on demand,
#: not on every page load) — the index must never wait long on a dead bot.
_BOT_STATUS_TIMEOUT_SECONDS = 2.0
_BOT_STATUS_CACHE_TTL_SECONDS = 60.0

_bot_status_cache: dict | None = None
_bot_status_cache_at: float = 0.0


def reset_bot_status_cache() -> None:
    """Forget the cached bot status. For tests, and for nothing else — see
    ``app.routers.public.reset_site_numbers_cache`` for the same pattern."""
    global _bot_status_cache, _bot_status_cache_at
    _bot_status_cache = None
    _bot_status_cache_at = 0.0


@dataclass
class SkippedSetupStep:
    step: str
    section: str


@dataclass
class OverviewCounts:
    user_count: int
    admin_count: int
    owner_name: str | None
    campaign_count: int
    campaign_failing_count: int
    recordings_on_disk: int
    recordings_failed: int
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
    skipped_setup_steps: list[SkippedSetupStep] = field(default_factory=list)
    bot_reachable: bool | None = None
    bot_key_ok: bool | None = None
    sign_ups_paused: bool = False


async def _bot_status(db: AsyncSession) -> dict:
    """``{reachable, key_ok}``, cached for 60 s behind a 2 s timeout.

    Mirrors ``GET /admin/settings/bot/identity`` (IS-394) but never blocks the
    index on a slow or dead bot, and is shared across every admin who opens it
    within the same minute rather than re-checked per request.
    """
    global _bot_status_cache, _bot_status_cache_at
    now = time.monotonic()
    if (
        _bot_status_cache is not None
        and (now - _bot_status_cache_at) < _BOT_STATUS_CACHE_TTL_SECONDS
    ):
        return _bot_status_cache

    bot_url = await settings_service.get_bot_url(db)
    if not bot_url:
        result = {"reachable": None, "key_ok": None}
    else:
        bot_key = await settings_service.get_bot_api_key(db) or ""
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.get(
                    f"{bot_url.rstrip('/')}/identity",
                    headers={"X-Bot-Key": bot_key},
                    timeout=_BOT_STATUS_TIMEOUT_SECONDS,
                )
            if resp.status_code == 200:
                result = {"reachable": True, "key_ok": True}
            elif resp.status_code == 401:
                result = {"reachable": True, "key_ok": False}
            else:
                result = {"reachable": True, "key_ok": None}
        except (httpx.ConnectError, httpx.TimeoutException, httpx.HTTPError):
            result = {"reachable": False, "key_ok": None}

    _bot_status_cache = result
    _bot_status_cache_at = now
    return result


async def get_overview(db: AsyncSession) -> OverviewCounts:
    """Everything Admin's index shows a status line for, in one call."""
    user_count = int(await db.scalar(select(func.count()).select_from(User)) or 0)
    admin_count = int(
        await db.scalar(
            select(func.count()).select_from(User).where(User.is_admin.is_(True))
        )
        or 0
    )
    owner = await ownership_service.get_server_owner(db)

    campaign_count = int(
        await db.scalar(
            select(func.count())
            .select_from(Campaign)
            .where(Campaign.deleted_at.is_(None))
        )
        or 0
    )
    # Same rule as the campaign list's own column (admin.py's
    # ``_delivery_is_failing``): the JSON blob's ``state`` field.
    campaign_failing_count = int(
        await db.scalar(
            select(func.count())
            .select_from(Campaign)
            .where(
                Campaign.deleted_at.is_(None),
                Campaign.discord_delivery_status["state"].astext == "failing",
            )
        )
        or 0
    )

    on_disk_states = (
        AudioProcessingStatus.ready,
        AudioProcessingStatus.failed,
        AudioProcessingStatus.trashed,
    )
    recordings_on_disk = int(
        await db.scalar(
            select(func.count())
            .select_from(Session)
            .where(Session.audio_processing_status.in_(on_disk_states))
        )
        or 0
    )
    recordings_failed = int(
        await db.scalar(
            select(func.count())
            .select_from(Session)
            .where(Session.audio_processing_status == AudioProcessingStatus.failed)
        )
        or 0
    )

    last_backup = await db.scalar(
        select(BackupLog).order_by(BackupLog.started_at.desc()).limit(1)
    )

    pack_rows = list(
        await db.execute(
            select(ContentPack.status, func.count())
            .where(ContentPack.scope == _PACK_SCOPE_INSTANCE)
            .group_by(ContentPack.status)
        )
    )
    pack_counts = {status: count for status, count in pack_rows}
    pack_count = sum(pack_counts.values())
    pack_failed_count = pack_counts.get("failed", 0)
    pack_importing_count = pack_counts.get("importing", 0)

    open_notices = int(
        await db.scalar(
            select(func.count())
            .select_from(ContentNotice)
            .where(ContentNotice.status.in_(_OPEN_NOTICE_STATUSES))
        )
        or 0
    )

    from app.services.capability_service import describe_ai_configuration

    ai = await describe_ai_configuration(db)
    ai_gap_counts: dict[str, int] = {}
    for gap in ai["gaps"]:
        severity = gap.get("severity", "unknown")
        ai_gap_counts[severity] = ai_gap_counts.get(severity, 0) + 1

    month_start = datetime.now(timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    usage_runs_this_month = int(
        await db.scalar(
            select(func.count())
            .select_from(SessionUsage)
            .where(SessionUsage.created_at >= month_start)
        )
        or 0
    )

    smtp = await settings_service.get_smtp_config(db)

    from app.services.settings_service import read_encrypted_settings_audit

    secrets_audit = await read_encrypted_settings_audit(db)
    # #879 item 2: a campaign's own key that this SECRET_KEY can no longer
    # read is exactly the same failure as an instance secret being unreadable
    # — the dashboard banner should say so either way.
    any_secret_unreadable = secrets_audit.needs_attention

    from app.services import provider_slots

    try:
        queue_rows = await provider_slots.queue_snapshot()
        ai_queue_backed_up = any(row.get("waiting", 0) > 0 for row in queue_rows)
    except Exception:
        # Redis being unreachable is not this endpoint's problem to report —
        # the dedicated queue view (GET /admin/ai/queue) already 503s on it.
        ai_queue_backed_up = False

    audit_total = int(await db.scalar(select(func.count()).select_from(AuditLog)) or 0)

    setup_state = await settings_service.get_setup_state(db)
    skipped = [
        SkippedSetupStep(step=step, section=_SETUP_STEP_SECTIONS.get(step, step))
        for step in setup_state.skipped
    ]

    bot_status = await _bot_status(db)

    return OverviewCounts(
        user_count=user_count,
        sign_ups_paused=await settings_service.sign_ups_are_paused(db),
        admin_count=admin_count,
        owner_name=owner.effective_display_name if owner else None,
        campaign_count=campaign_count,
        campaign_failing_count=campaign_failing_count,
        recordings_on_disk=recordings_on_disk,
        recordings_failed=recordings_failed,
        last_backup_status=last_backup.status.value if last_backup else None,
        last_backup_at=last_backup.started_at if last_backup else None,
        pack_count=pack_count,
        pack_failed_count=pack_failed_count,
        pack_importing_count=pack_importing_count,
        open_notices=open_notices,
        asr_configured=bool(ai["asr"]["configured"]),
        llm_configured=bool(ai["llm"]["configured"]),
        ai_gap_counts=ai_gap_counts,
        usage_runs_this_month=usage_runs_this_month,
        email_configured=smtp is not None,
        email_from_address=smtp.from_address if smtp else None,
        any_secret_unreadable=any_secret_unreadable,
        ai_queue_backed_up=ai_queue_backed_up,
        audit_total=audit_total,
        skipped_setup_steps=skipped,
        bot_reachable=bot_status["reachable"],
        bot_key_ok=bot_status["key_ok"],
    )
