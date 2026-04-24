"""Celery reminder tasks for Quest Board sessions."""

from datetime import datetime, timezone
import logging

from app.notifications.discord import discord_backend
from app.notifications.email import email_backend
from app.tasks.celery_app import celery_app

# All active notification backends — add new ones here as they are implemented.
_BACKENDS = [discord_backend, email_backend]
logger = logging.getLogger(__name__)

_REMINDER_DEDUP_TTL_SECONDS = 14 * 24 * 3600


def _claim_reminder_delivery(
    session_id: str,
    confirmed_time_iso: str,
    hours_until: int,
) -> bool:
    """Return True only for the first delivery attempt of a reminder payload.

    Long-delay ETA tasks on Redis can be re-delivered if the broker visibility
    timeout expires before the task becomes due. This guard makes reminder
    delivery idempotent even if the broker hands the same reminder to the
    worker more than once.
    """
    import redis.asyncio as aioredis

    from app.config import settings

    key = f"qb:reminder-sent:{session_id}:{confirmed_time_iso}:{hours_until}"

    async def _claim() -> bool:
        async with aioredis.from_url(settings.redis_url, decode_responses=True) as r:
            return bool(await r.set(key, "1", ex=_REMINDER_DEDUP_TTL_SECONDS, nx=True))

    try:
        import asyncio

        return asyncio.run(_claim())
    except Exception as exc:
        logger.warning(
            "Reminder dedupe unavailable; proceeding without lock (session_id=%s hours_until=%s): %s",
            session_id,
            hours_until,
            exc,
        )
        return True


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.send_session_reminder",
)
def send_session_reminder(
    self,
    session_id: str,
    campaign_name: str,
    session_title: str,
    confirmed_time_iso: str,
    hours_until: int,
    webhook_url: str,
    *,
    guild_id: str = "",
    notification_channel_id: str = "",
    campaign_id: str = "",
    bot_url: str = "",
    bot_key: str = "",
) -> None:
    """Send a reminder notification before a confirmed session.

    Scheduled with ETAs of 7 days / 24 hours / 1 hour before the session.
    All data is passed as arguments so no DB access is needed in the task.
    If the campaign has a guild_id and bot_url is set, the notification is
    routed to the bot instead of the webhook.
    """
    try:
        if not _claim_reminder_delivery(session_id, confirmed_time_iso, hours_until):
            logger.info(
                "Skipped duplicate session_reminder delivery (session_id=%s hours_until=%s)",
                session_id,
                hours_until,
            )
            return

        confirmed_time = datetime.fromisoformat(confirmed_time_iso).replace(
            tzinfo=timezone.utc
        )
        title = session_title or "Untitled Session"

        if guild_id and bot_url:
            import httpx as _httpx
            try:
                _httpx.post(
                    f"{bot_url}/notify",
                    json={
                        "event_type": "session_reminder",
                        "session_id": session_id,
                        "campaign_id": campaign_id,
                        "guild_id": guild_id,
                        "channel_id": notification_channel_id,
                        "extra": {
                            "confirmed_time": confirmed_time_iso,
                            "hours_until": hours_until,
                            "title": title,
                            "campaign_name": campaign_name,
                        },
                    },
                    headers={"X-Bot-Key": bot_key},
                    timeout=10,
                )
                return  # bot reachable — skip webhook to avoid double-posting
            except Exception as exc:
                logger.warning(
                    "Bot notify (session_reminder) failed, falling back to webhook: %s", exc
                )

        for backend in _BACKENDS:
            backend.send_reminder(
                campaign_name=campaign_name,
                session_title=title,
                confirmed_time=confirmed_time,
                hours_until=hours_until,
                webhook_url=webhook_url,
            )
    except Exception as exc:
        raise self.retry(exc=exc, countdown=self.default_retry_delay * (2 ** self.request.retries))


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.send_session_confirmed",
)
def send_session_confirmed(
    self,
    session_id: str,
    campaign_name: str,
    session_title: str,
    confirmed_time_iso: str,
    webhook_url: str,
    *,
    guild_id: str = "",
    notification_channel_id: str = "",
    campaign_id: str = "",
    bot_url: str = "",
    bot_key: str = "",
) -> None:
    """Notify members immediately when a session is confirmed.

    If the campaign has a guild_id and bot_url is set, the notification is
    routed to the bot instead of the webhook.
    """
    try:
        confirmed_time = datetime.fromisoformat(confirmed_time_iso).replace(
            tzinfo=timezone.utc
        )
        title = session_title or "Untitled Session"

        if guild_id and bot_url:
            import httpx as _httpx
            try:
                _httpx.post(
                    f"{bot_url}/notify",
                    json={
                        "event_type": "session_confirmed",
                        "session_id": session_id,
                        "campaign_id": campaign_id,
                        "guild_id": guild_id,
                        "channel_id": notification_channel_id,
                        "extra": {
                            "confirmed_time": confirmed_time_iso,
                            "title": title,
                            "campaign_name": campaign_name,
                        },
                    },
                    headers={"X-Bot-Key": bot_key},
                    timeout=10,
                )
                return  # bot reachable — skip webhook to avoid double-posting
            except Exception as exc:
                import logging
                logging.getLogger(__name__).warning(
                    "Bot notify (session_confirmed) failed, falling back to webhook: %s", exc
                )

        for backend in _BACKENDS:
            backend.send_confirmation(
                campaign_name=campaign_name,
                session_title=title,
                confirmed_time=confirmed_time,
                webhook_url=webhook_url,
            )
    except Exception as exc:
        raise self.retry(exc=exc, countdown=self.default_retry_delay * (2 ** self.request.retries))


@celery_app.task(
    bind=True,
    max_retries=1,
    default_retry_delay=5,
    name="app.tasks.reminder_tasks.send_test_email",
)
def send_test_email(self, to_address: str) -> None:
    """Send a test email to verify SMTP configuration (triggered from admin UI)."""
    try:
        email_backend.send_test(to_address=to_address)
    except Exception as exc:
        raise self.retry(exc=exc, countdown=self.default_retry_delay * (2 ** self.request.retries))


@celery_app.task(
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.send_recap_email",
)
def send_recap_email(self, session_id: str) -> None:
    """Send a post-session recap email to opted-in attendees.

    Fired after the bot uploads a transcript via POST /api/bot/sessions/{id}/transcript.
    Only sends if:
      - The campaign has recap_email_enabled = True
      - The recipient user has recap_email_opt_in = True and has an email address
      - SMTP is configured
    """
    import asyncio
    import logging

    logger = logging.getLogger(__name__)

    try:
        from app.database import AsyncSessionLocal
        from app.models.campaign import Campaign
        from app.models.session import Session
        from app.models.session_attendance import SessionAttendance
        from app.models.user import User
        from app.services.settings_service import get_smtp_config
        from sqlalchemy import select

        loop = asyncio.new_event_loop()
        try:
            async def _fetch():
                async with AsyncSessionLocal() as db:
                    session = await db.get(Session, session_id)
                    if session is None:
                        return None
                    campaign = await db.get(Campaign, session.campaign_id)
                    if campaign is None or not campaign.recap_email_enabled:
                        return None
                    smtp_cfg = await get_smtp_config(db)
                    if smtp_cfg is None:
                        return None
                    # Attendees who opted in and have an email address
                    att_result = await db.execute(
                        select(SessionAttendance, User)
                        .join(User, User.id == SessionAttendance.user_id)
                        .where(
                            SessionAttendance.session_id == session.id,
                            SessionAttendance.attended == True,  # noqa: E712
                            User.recap_email_opt_in == True,  # noqa: E712
                            User.email.isnot(None),
                        )
                    )
                    recipients = [(row.User.email, row.User.effective_display_name) for row in att_result]
                    return {
                        "session_title": session.title or "Untitled Session",
                        "campaign_name": campaign.name,
                        "summary": session.summary or "",
                        "smtp_cfg": smtp_cfg,
                        "recipients": recipients,
                    }

            data = loop.run_until_complete(_fetch())
        finally:
            loop.close()

        if not data or not data["recipients"]:
            return

        from app.notifications.email import email_backend as _email
        import smtplib, ssl
        from email.mime.multipart import MIMEMultipart
        from email.mime.text import MIMEText

        cfg = data["smtp_cfg"]
        subject = f"[Quest Board] Session Recap — {data['session_title']}"

        for to_email, display_name in data["recipients"]:
            html_body = (
                f"<h2>Session Recap: {data['session_title']}</h2>"
                f"<p><strong>Campaign:</strong> {data['campaign_name']}</p>"
                f"<hr>"
                f"<h3>Summary</h3>"
                f"<p>{data['summary'].replace(chr(10), '<br>')}</p>"
                f"<hr><p style='color:#888;font-size:12px;'>Sent by Quest Board · "
                f"To unsubscribe, uncheck <em>Recap emails</em> in your Profile settings.</p>"
            )
            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"] = cfg.from_address
            msg["To"] = to_email
            msg.attach(MIMEText(html_body, "html"))
            try:
                if cfg.use_tls:
                    context = ssl.create_default_context()
                    with smtplib.SMTP(cfg.host, cfg.port, timeout=15) as server:
                        server.ehlo()
                        server.starttls(context=context)
                        if cfg.username:
                            server.login(cfg.username, cfg.password)
                        server.sendmail(cfg.from_address, to_email, msg.as_string())
                else:
                    with smtplib.SMTP(cfg.host, cfg.port, timeout=15) as server:
                        if cfg.username:
                            server.login(cfg.username, cfg.password)
                        server.sendmail(cfg.from_address, to_email, msg.as_string())
            except Exception as exc:
                logger.warning("Recap email to %s failed: %s", to_email, exc)

    except Exception as exc:
        raise self.retry(exc=exc, countdown=self.default_retry_delay * (2 ** self.request.retries))


@celery_app.task(
    bind=True,
    max_retries=1,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.generate_lore_proposals",
)
def generate_lore_proposals(self, session_id: str) -> None:
    """Generate bot lore proposals from a session summary/transcript.

    Routes to multi-pass (default) or single-pass based on the admin setting.
    Fired automatically after process_audio completes summarisation, and can
    also be triggered manually via POST /api/sessions/{id}/lore-proposals/generate.
    Stores status on the session so the frontend can poll without blocking.
    """
    import asyncio
    import logging

    logger = logging.getLogger(__name__)

    try:
        from app.database import AsyncSessionLocal
        from app.models.session import LoreGenerationStatus, Session
        from app.services import lore_service, settings_service
        from app.services.settings_service import LORE_PIPELINE_SINGLE_PASS

        loop = asyncio.new_event_loop()
        try:
            async def _run():
                import uuid as _uuid
                async with AsyncSessionLocal() as db:
                    session = await db.get(Session, _uuid.UUID(session_id))
                    if session is None:
                        logger.warning("generate_lore_proposals: session %s not found", session_id)
                        return

                    if not (session.summary or session.transcript):
                        session.lore_generation_status = LoreGenerationStatus.failed
                        session.lore_generation_error = "No summary or transcript available."
                        await db.commit()
                        return

                    pipeline_mode = await settings_service.get_lore_pipeline_mode(db)

                    if pipeline_mode == LORE_PIPELINE_SINGLE_PASS:
                        # ── Single-pass (legacy) ──────────────────────────
                        try:
                            await lore_service.generate_session_lore_proposals(db, session)
                            session.lore_generation_status = LoreGenerationStatus.ready
                            session.lore_generation_error = None
                            await db.commit()
                            propose_lore_relationships.delay(session_id)
                        except Exception as exc:
                            logger.error(
                                "generate_lore_proposals (single-pass) failed: session=%s error=%s",
                                session_id, exc,
                            )
                            session.lore_generation_status = LoreGenerationStatus.failed
                            session.lore_generation_error = str(exc)
                            await db.commit()
                    else:
                        # ── Multi-pass ────────────────────────────────────
                        # Clear any previous cache rows for this session.
                        from sqlalchemy import delete as _delete
                        from app.models.lore_extract_cache import LoreExtractCache
                        await db.execute(
                            _delete(LoreExtractCache).where(
                                LoreExtractCache.session_id == _uuid.UUID(session_id)
                            )
                        )
                        session.lore_generation_status = LoreGenerationStatus.extracting
                        session.lore_generation_error = None
                        await db.commit()

                        # Chunk the source text (prefer summary + transcript).
                        source = ""
                        if session.summary:
                            source += session.summary.strip() + "\n\n"
                        if session.transcript:
                            source += session.transcript.strip()
                        chunks = lore_service.chunk_text(source)

                        if not chunks:
                            session.lore_generation_status = LoreGenerationStatus.failed
                            session.lore_generation_error = "No text to extract from."
                            await db.commit()
                            return

                        # Fire one extract task per chunk, then deduplicate.
                        from celery import group, chain
                        extract_group = group(
                            lore_chunk_extract.s(session_id, i, chunk)
                            for i, chunk in enumerate(chunks)
                        )
                        # Chain: all extracts → deduplicate (which fans out match tasks).
                        workflow = chain(
                            extract_group,
                            lore_deduplicate_extracts.si(session_id),
                        )
                        workflow.delay()
                        logger.info(
                            "generate_lore_proposals (multi-pass): session=%s queued %d chunk(s)",
                            session_id, len(chunks),
                        )

            loop.run_until_complete(_run())
        finally:
            loop.close()

    except Exception as exc:
        raise self.retry(exc=exc, countdown=self.default_retry_delay * (2 ** self.request.retries))


# ── Multi-pass lore pipeline tasks ────────────────────────────────────────────

@celery_app.task(
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.lore_chunk_extract",
)
def lore_chunk_extract(self, session_id: str, chunk_index: int, chunk_text: str) -> None:
    """Phase 2 — extract candidate lore entities from one transcript chunk.

    Saves results to lore_extract_cache so they survive worker restarts.
    """
    import asyncio
    import logging as _logging

    _logger = _logging.getLogger(__name__)

    try:
        from app.database import AsyncSessionLocal
        from app.models.lore_extract_cache import LoreExtractCache
        from app.services import audio_service, settings_service

        loop = asyncio.new_event_loop()
        try:
            async def _run():
                async with AsyncSessionLocal() as db:
                    llm_cfg = await settings_service.get_llm_config(db)
                    if llm_cfg is None:
                        raise RuntimeError("LLM endpoint not configured.")
                    extracts = await audio_service.extract_lore_from_chunk(
                        chunk_text,
                        llm_cfg.endpoint_url,
                        llm_cfg.api_key,
                        llm_cfg.model,
                    )
                    import uuid as _uuid
                    cache_row = LoreExtractCache(
                        session_id=_uuid.UUID(session_id),
                        chunk_index=chunk_index,
                        extracts=extracts,
                    )
                    db.add(cache_row)
                    await db.commit()
                    _logger.info(
                        "lore_chunk_extract: session=%s chunk=%d extracted %d candidates",
                        session_id, chunk_index, len(extracts),
                    )

            loop.run_until_complete(_run())
        finally:
            loop.close()

    except Exception as exc:
        raise self.retry(exc=exc, countdown=self.default_retry_delay * (2 ** self.request.retries))


@celery_app.task(
    bind=True,
    max_retries=1,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.lore_deduplicate_extracts",
)
def lore_deduplicate_extracts(self, session_id: str) -> None:
    """Phase 3 — merge duplicate extracts, then fan out per-category match tasks.

    Reads all rows from lore_extract_cache for this session, deduplicates via
    LLM, groups by entry_type, and fires one lore_match_category task per type.
    """
    import asyncio
    import logging as _logging

    _logger = _logging.getLogger(__name__)

    try:
        from sqlalchemy import select as _select
        from app.database import AsyncSessionLocal
        from app.models.lore_extract_cache import LoreExtractCache
        from app.models.session import LoreGenerationStatus, Session
        from app.services import audio_service, settings_service

        loop = asyncio.new_event_loop()
        try:
            async def _run():
                import uuid as _uuid
                async with AsyncSessionLocal() as db:
                    # Load all cached extracts for this session.
                    rows = await db.execute(
                        _select(LoreExtractCache)
                        .where(LoreExtractCache.session_id == _uuid.UUID(session_id))
                        .order_by(LoreExtractCache.chunk_index)
                    )
                    all_extracts: list[dict] = []
                    for row in rows.scalars():
                        all_extracts.extend(row.extracts or [])

                    if not all_extracts:
                        _logger.warning(
                            "lore_deduplicate_extracts: no extracts found for session=%s", session_id
                        )
                        session = await db.get(Session, _uuid.UUID(session_id))
                        if session:
                            session.lore_generation_status = LoreGenerationStatus.failed
                            session.lore_generation_error = "No lore candidates extracted from transcript."
                            await db.commit()
                        return

                    llm_cfg = await settings_service.get_llm_config(db)
                    if llm_cfg is None:
                        raise RuntimeError("LLM endpoint not configured.")

                    deduped = await audio_service.deduplicate_extracts(
                        all_extracts,
                        llm_cfg.endpoint_url,
                        llm_cfg.api_key,
                        llm_cfg.model,
                    )
                    _logger.info(
                        "lore_deduplicate_extracts: session=%s %d→%d after dedup",
                        session_id, len(all_extracts), len(deduped),
                    )

                    # Group by entry_type and fire one match task per category.
                    from collections import defaultdict
                    by_type: dict[str, list[dict]] = defaultdict(list)
                    for item in deduped:
                        by_type[item.get("entry_type", "concept")].append(item)

                    session = await db.get(Session, _uuid.UUID(session_id))
                    if session:
                        session.lore_generation_status = LoreGenerationStatus.matching
                        await db.commit()

                    for entry_type, candidates in by_type.items():
                        lore_match_category.delay(session_id, entry_type, candidates)

                    # Fire consolidation after all match tasks — use a chord
                    # callback via a short-delay consolidate task. We can't use
                    # Celery chord easily without a result backend group; instead
                    # consolidate polls until all match tasks are done.
                    lore_consolidate_proposals.apply_async(
                        args=[session_id, list(by_type.keys())],
                        countdown=60,  # give match tasks time to complete
                    )

            loop.run_until_complete(_run())
        finally:
            loop.close()

    except Exception as exc:
        raise self.retry(exc=exc, countdown=self.default_retry_delay * (2 ** self.request.retries))


@celery_app.task(
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.lore_match_category",
)
def lore_match_category(self, session_id: str, entry_type: str, candidates: list[dict]) -> None:
    """Phase 4 — match candidates for one entry_type against existing approved lore.

    Writes matched proposals to lore_extract_cache (chunk_index=-1 per type)
    so consolidate can collect them in one query.
    """
    import asyncio
    import logging as _logging

    _logger = _logging.getLogger(__name__)

    try:
        from app.database import AsyncSessionLocal
        from app.models.lore_entry import LoreEntry, LoreType
        from app.models.lore_extract_cache import LoreExtractCache
        from app.services import audio_service, lore_service, settings_service
        from sqlalchemy import select as _select

        loop = asyncio.new_event_loop()
        try:
            async def _run():
                import uuid as _uuid
                async with AsyncSessionLocal() as db:
                    # Validate entry_type; fall back to concept if unknown.
                    try:
                        lore_type = LoreType(entry_type)
                    except ValueError:
                        lore_type = LoreType.concept

                    session = await db.get(
                        __import__("app.models.session", fromlist=["Session"]).Session,
                        _uuid.UUID(session_id),
                    )
                    if session is None:
                        return

                    # Fetch existing approved entries of this type.
                    approved = await lore_service.list_lore_entries(db, session.campaign_id)
                    same_type = [e for e in approved if e.entry_type == lore_type]
                    existing_for_prompt = [
                        {"id": str(e.id), "title": e.title, "body": (e.body or "")[:800]}
                        for e in same_type
                    ]

                    llm_cfg = await settings_service.get_llm_config(db)
                    if llm_cfg is None:
                        raise RuntimeError("LLM endpoint not configured.")

                    proposals = await audio_service.match_extracts_to_lore(
                        candidates,
                        existing_for_prompt,
                        llm_cfg.endpoint_url,
                        llm_cfg.api_key,
                        llm_cfg.model,
                    )
                    _logger.info(
                        "lore_match_category: session=%s type=%s %d candidates→%d proposals",
                        session_id, entry_type, len(candidates), len(proposals),
                    )

                    # Store results using chunk_index = -(type_ordinal) to distinguish
                    # from chunk extract rows (chunk_index >= 0).
                    # Use a stable negative index based on type name hash so
                    # consolidate can find them without collisions.
                    type_index = -(abs(hash(entry_type)) % 10_000 + 1)
                    # Delete any previous match result for this type (idempotent retry).
                    from sqlalchemy import delete as _delete
                    await db.execute(
                        _delete(LoreExtractCache).where(
                            LoreExtractCache.session_id == _uuid.UUID(session_id),
                            LoreExtractCache.chunk_index == type_index,
                        )
                    )
                    db.add(LoreExtractCache(
                        session_id=_uuid.UUID(session_id),
                        chunk_index=type_index,
                        extracts=proposals,
                    ))
                    await db.commit()

            loop.run_until_complete(_run())
        finally:
            loop.close()

    except Exception as exc:
        raise self.retry(exc=exc, countdown=self.default_retry_delay * (2 ** self.request.retries))


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.lore_consolidate_proposals",
)
def lore_consolidate_proposals(self, session_id: str, expected_types: list[str]) -> None:
    """Phase 5 — collect match results, write final proposals, update session status.

    Retries up to 3 times (with backoff) if not all match tasks have finished yet.
    """
    import asyncio
    import logging as _logging

    _logger = _logging.getLogger(__name__)

    try:
        from sqlalchemy import select as _select, delete as _delete
        from app.database import AsyncSessionLocal
        from app.models.lore_extract_cache import LoreExtractCache
        from app.models.session import LoreGenerationStatus, Session
        from app.services import lore_service

        loop = asyncio.new_event_loop()
        try:
            async def _run():
                import uuid as _uuid
                async with AsyncSessionLocal() as db:
                    session = await db.get(Session, _uuid.UUID(session_id))
                    if session is None:
                        return

                    # Load all negative-index rows (match results).
                    rows = await db.execute(
                        _select(LoreExtractCache).where(
                            LoreExtractCache.session_id == _uuid.UUID(session_id),
                            LoreExtractCache.chunk_index < 0,
                        )
                    )
                    match_rows = list(rows.scalars())
                    completed_types = {
                        r.chunk_index for r in match_rows
                    }
                    expected_indices = {
                        -(abs(hash(t)) % 10_000 + 1) for t in expected_types
                    }
                    missing = expected_indices - completed_types
                    if missing:
                        # Not all match tasks done yet — retry after backoff.
                        _logger.info(
                            "lore_consolidate_proposals: session=%s waiting for %d more match task(s)",
                            session_id, len(missing),
                        )
                        raise self.retry(
                            countdown=30 * (2 ** self.request.retries),
                            exc=RuntimeError("Waiting for match tasks"),
                        )

                    # Collect all proposals from match rows.
                    all_proposals: list[dict] = []
                    for row in match_rows:
                        all_proposals.extend(row.extracts or [])

                    _logger.info(
                        "lore_consolidate_proposals: session=%s %d total proposals",
                        session_id, len(all_proposals),
                    )

                    # Delegate to existing lore_service to validate, dedup, and write.
                    from app.models.lore_entry import LoreType
                    from app.services.lore_service import (
                        _coerce_uuid, _normalise_key, _validate_lore_type,
                        list_lore_entries, create_bot_lore_proposals,
                    )
                    approved_entries = await list_lore_entries(db, session.campaign_id)
                    approved_by_id = {e.id: e for e in approved_entries}

                    valid_proposals: list[dict] = []
                    seen_keys: set = set()
                    skipped = 0

                    for item in all_proposals:
                        if not isinstance(item, dict):
                            continue
                        title = (item.get("title") or "").strip()
                        body = (item.get("body") or "").strip()
                        if not title or not body:
                            continue
                        try:
                            entry_type = _validate_lore_type(
                                str(item.get("entry_type") or "concept")
                            )
                        except ValueError:
                            entry_type_val = LoreType.concept
                        else:
                            entry_type_val = entry_type
                        target_id = _coerce_uuid(item.get("proposed_for_entry_id"))
                        if target_id and target_id not in approved_by_id:
                            target_id = None

                        dedupe_key = (target_id, entry_type_val.value, _normalise_key(title))
                        if dedupe_key in seen_keys:
                            continue

                        if target_id:
                            target = approved_by_id[target_id]
                            if (
                                target.entry_type == entry_type_val
                                and _normalise_key(target.title) == _normalise_key(title)
                                and _normalise_key(target.body) == _normalise_key(body)
                            ):
                                skipped += 1
                                continue
                        else:
                            if any(
                                e.entry_type == entry_type_val
                                and _normalise_key(e.title) == _normalise_key(title)
                                and _normalise_key(e.body) == _normalise_key(body)
                                for e in approved_entries
                            ):
                                skipped += 1
                                continue

                        seen_keys.add(dedupe_key)
                        valid_proposals.append({
                            "entry_type": entry_type_val.value,
                            "title": title,
                            "body": body,
                            "linked_session_id": session.id,
                            "proposed_for_entry_id": target_id,
                        })

                    await create_bot_lore_proposals(
                        db,
                        campaign_id=session.campaign_id,
                        session_id=session.id,
                        proposals=valid_proposals,
                    )

                    # Clean up cache rows.
                    await db.execute(
                        _delete(LoreExtractCache).where(
                            LoreExtractCache.session_id == _uuid.UUID(session_id)
                        )
                    )

                    session.lore_generation_status = LoreGenerationStatus.ready
                    session.lore_generation_error = None
                    await db.commit()

                    _logger.info(
                        "lore_consolidate_proposals: session=%s done — %d proposals, %d skipped",
                        session_id, len(valid_proposals), skipped,
                    )

                    # Fire relationship proposal task after entry proposals are ready.
                    propose_lore_relationships.delay(session_id)

            loop.run_until_complete(_run())
        finally:
            loop.close()

    except self.MaxRetriesExceededError:
        import asyncio as _asyncio

        async def _fail():
            from app.database import AsyncSessionLocal
            from app.models.session import LoreGenerationStatus, Session
            import uuid as _uuid
            async with AsyncSessionLocal() as db:
                session = await db.get(Session, _uuid.UUID(session_id))
                if session:
                    session.lore_generation_status = LoreGenerationStatus.failed
                    session.lore_generation_error = "Consolidation timed out waiting for match tasks."
                    await db.commit()

        loop2 = _asyncio.new_event_loop()
        try:
            loop2.run_until_complete(_fail())
        finally:
            loop2.close()

    except Exception as exc:
        raise self.retry(exc=exc, countdown=self.default_retry_delay * (2 ** self.request.retries))


@celery_app.task(
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.send_vote_notification",
)
def send_vote_notification(
    self,
    campaign_name: str,
    session_title: str,
    webhook_url: str,
    mode: str,
    voter_name: str | None = None,
    *,
    session_id: str = "",
    campaign_id: str = "",
    guild_id: str = "",
    notification_channel_id: str = "",
    bot_url: str = "",
    bot_key: str = "",
) -> None:
    """Post a vote notification to the campaign's webhook or bot.

    mode="each_vote" — sent after every individual vote cast.
    mode="all_voted"  — sent once when all campaign members have voted.
    If guild_id and bot_url are set, routes to the bot for a rich embed.
    """
    import httpx

    title = session_title or "Untitled Session"

    if guild_id and bot_url:
        try:
            httpx.post(
                f"{bot_url}/notify",
                json={
                    "event_type": "vote_update",
                    "session_id": session_id,
                    "campaign_id": campaign_id,
                    "guild_id": guild_id,
                    "channel_id": notification_channel_id,
                    "extra": {
                        "mode": mode,
                        "voter_name": voter_name,
                        "title": title,
                        "campaign_name": campaign_name,
                    },
                },
                headers={"X-Bot-Key": bot_key},
                timeout=10,
            )
            return  # bot reachable — skip webhook
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning(
                "Bot notify (vote_update) failed, falling back to webhook: %s", exc
            )

    if mode == "all_voted":
        message = f"🗳️ All players have voted on **{title}** in **{campaign_name}**!"
    else:
        voter = voter_name or "Someone"
        message = f"🗳️ **{voter}** voted on **{title}** in **{campaign_name}**."

    try:
        resp = httpx.post(webhook_url, json={"content": message}, timeout=10)
        resp.raise_for_status()
    except Exception as exc:
        raise self.retry(exc=exc, countdown=self.default_retry_delay * (2 ** self.request.retries))


@celery_app.task(
    name="app.tasks.reminder_tasks.auto_close_voting",
)
def auto_close_voting(session_id: str) -> None:
    """Auto-close a vote-mode session by confirming the highest-scored time slot.

    Scheduled when a vote-mode session is created (if the campaign has
    vote_auto_close_hours set).  Fires silently if the session was already
    confirmed or cancelled by the GM.
    """
    import asyncio

    asyncio.run(_auto_close_voting_async(session_id))


async def _auto_close_voting_async(session_id: str) -> None:
    import uuid

    from sqlalchemy import select

    from app.database import AsyncSessionLocal
    from app.models.session import SchedulingMode, Session, SessionStatus
    from app.models.timeslot import TimeSlot
    from app.models.vote import Availability, Vote
    from app.services import session_service

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Session).where(Session.id == uuid.UUID(session_id))
        )
        session = result.scalar_one_or_none()

        # Only act on vote-mode sessions still in proposed state
        if (
            session is None
            or session.status != SessionStatus.proposed
            or session.scheduling_mode != SchedulingMode.vote
        ):
            return

        # Find all time slots and pick the highest-scored one
        slots_result = await db.execute(
            select(TimeSlot).where(TimeSlot.session_id == session.id)
        )
        slots = slots_result.scalars().all()
        if not slots:
            return

        best_slot = slots[0]
        best_score = -1
        for slot in slots:
            votes_result = await db.execute(
                select(Vote).where(Vote.time_slot_id == slot.id)
            )
            votes = votes_result.scalars().all()
            score = sum(
                2 if v.availability == Availability.yes
                else 1 if v.availability == Availability.maybe
                else 0
                for v in votes
            )
            if score > best_score:
                best_score = score
                best_slot = slot

        try:
            await session_service.confirm_session(db, session, best_slot.id)
        except ValueError:
            pass  # Already handled or cancelled concurrently


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.send_session_completed",
)
def send_session_completed(
    self,
    session_id: str,
    campaign_id: str,
    campaign_name: str,
    session_title: str,
    guild_id: str,
    notification_channel_id: str,
    bot_url: str = "",
    bot_key: str = "",
    attended: list[str] | None = None,
    absent: list[str] | None = None,
) -> None:
    """Notify the bot when a session auto-completes (transitions confirmed → completed).

    The bot uses this to prompt the GM to start a recording or post a
    "session complete" embed, and to check whether a transcript is still needed.
    attended and absent are display-name lists derived from session_attendance rows.
    """
    if not guild_id or not bot_url:
        return
    import httpx as _httpx
    try:
        resp = _httpx.post(
            f"{bot_url}/notify",
            json={
                "event_type": "session_completed",
                "session_id": session_id,
                "campaign_id": campaign_id,
                "guild_id": guild_id,
                "channel_id": notification_channel_id,
                "extra": {
                    "title": session_title,
                    "campaign_name": campaign_name,
                    "attended": attended or [],
                    "absent": absent or [],
                },
            },
            headers={"X-Bot-Key": bot_key},
            timeout=10,
        )
        resp.raise_for_status()
    except Exception as exc:
        raise self.retry(exc=exc, countdown=self.default_retry_delay * (2 ** self.request.retries))


@celery_app.task(
    name="app.tasks.reminder_tasks.poll_session_reminders",
)
def poll_session_reminders() -> None:
    """Check for due reminders and deliver any that haven't been sent yet.

    Runs every minute via Celery Beat. Uses the session_reminders_sent table
    as the idempotency record so reminders survive broker/worker restarts.

    For each confirmed session, checks every configured reminder offset. If
    now is within [eta, eta + 2 min) and no row exists in session_reminders_sent
    for that (session_id, offset_minutes) pair, delivers the reminder and inserts
    the row atomically.
    """
    import asyncio

    asyncio.run(_poll_session_reminders_async())


async def _poll_session_reminders_async() -> None:
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError

    from app.database import task_session
    from app.models.campaign import Campaign
    from app.models.session import Session, SessionStatus
    from app.models.session_reminder_sent import SessionReminderSent
    from app.services.session_service import _effective_webhook
    from app.services.settings_service import get_bot_api_key, get_bot_url

    now = datetime.now(timezone.utc)
    # Look ahead 2 minutes to catch tasks the beat scheduler fires slightly early,
    # and look back 2 minutes to recover from a brief outage without missing reminders.
    window_start = now - timedelta(minutes=2)
    window_end = now + timedelta(minutes=2)

    async with task_session() as db:
        # Fetch all confirmed sessions that have a confirmed_time in the future
        # (or recently passed — within the lookback window).
        result = await db.execute(
            select(Session).where(
                Session.status == SessionStatus.confirmed,
                Session.confirmed_time > window_start,
            )
        )
        sessions = result.scalars().all()

        if not sessions:
            return

        bot_url = await get_bot_url(db)
        bot_key = await get_bot_api_key(db) or ""

        for session in sessions:
            campaign = await db.get(Campaign, session.campaign_id)
            if not campaign:
                continue

            offsets_minutes: list[int] = campaign.reminder_offsets_minutes or [7 * 24 * 60, 24 * 60, 60]

            webhook_url = await _effective_webhook(db, campaign) if not (campaign.guild_id and bot_url) else None

            confirmed_time = session.confirmed_time.replace(tzinfo=timezone.utc) \
                if session.confirmed_time.tzinfo is None \
                else session.confirmed_time.astimezone(timezone.utc)

            for offset_minutes in offsets_minutes:
                eta = confirmed_time - timedelta(minutes=offset_minutes)
                if not (window_start <= eta <= window_end):
                    continue

                # Claim this reminder atomically — skip if already sent.
                try:
                    db.add(SessionReminderSent(
                        session_id=session.id,
                        offset_minutes=offset_minutes,
                    ))
                    await db.flush()
                except IntegrityError:
                    await db.rollback()
                    logger.info(
                        "poll_session_reminders: already sent session=%s offset=%d min",
                        session.id, offset_minutes,
                    )
                    continue

                hours_until = offset_minutes / 60
                session_id_str = str(session.id)
                confirmed_iso = confirmed_time.isoformat()
                title = session.title or "Untitled Session"

                try:
                    if campaign.guild_id and bot_url:
                        import httpx as _httpx
                        try:
                            _httpx.post(
                                f"{bot_url}/notify",
                                json={
                                    "event_type": "session_reminder",
                                    "session_id": session_id_str,
                                    "campaign_id": str(campaign.id),
                                    "guild_id": campaign.guild_id,
                                    "channel_id": campaign.notification_channel_id or "",
                                    "extra": {
                                        "confirmed_time": confirmed_iso,
                                        "hours_until": hours_until,
                                        "title": title,
                                        "campaign_name": campaign.name,
                                    },
                                },
                                headers={"X-Bot-Key": bot_key},
                                timeout=10,
                            )
                        except Exception as exc:
                            logger.warning(
                                "poll_session_reminders: bot notify failed, falling back to webhook "
                                "(session=%s offset=%d min): %s",
                                session.id, offset_minutes, exc,
                            )
                            if webhook_url is None:
                                webhook_url = await _effective_webhook(db, campaign)
                            if webhook_url:
                                for backend in _BACKENDS:
                                    backend.send_reminder(
                                        campaign_name=campaign.name,
                                        session_title=title,
                                        confirmed_time=confirmed_time,
                                        hours_until=hours_until,
                                        webhook_url=webhook_url,
                                    )
                    elif webhook_url:
                        for backend in _BACKENDS:
                            backend.send_reminder(
                                campaign_name=campaign.name,
                                session_title=title,
                                confirmed_time=confirmed_time,
                                hours_until=hours_until,
                                webhook_url=webhook_url,
                            )

                    await db.commit()
                    logger.info(
                        "poll_session_reminders: delivered session=%s offset=%d min",
                        session.id, offset_minutes,
                    )
                except Exception as exc:
                    await db.rollback()
                    logger.error(
                        "poll_session_reminders: failed to deliver session=%s offset=%d min: %s",
                        session.id, offset_minutes, exc,
                    )


@celery_app.task(
    name="app.tasks.reminder_tasks.auto_complete_sessions",
)
def auto_complete_sessions() -> None:
    """Advance session statuses based on the current time.

    Runs on a schedule (every 5 minutes via Celery Beat).

    Transitions:
    - confirmed  → in_progress  when confirmed_time has passed
    - in_progress → completed   when end_time has passed, OR when
                                confirmed_time + 8 h has passed (safety fallback)
    """
    import asyncio

    asyncio.run(_auto_complete_sessions_async())


async def _auto_complete_sessions_async() -> None:
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import or_, select

    from app.database import task_session
    from app.models.campaign import Campaign
    from app.models.session import Session, SessionStatus
    from app.models.session_attendance import SessionAttendance
    from app.models.user import User
    from app.services.settings_service import get_bot_api_key, get_bot_url

    now = datetime.now(timezone.utc)
    async with task_session() as db:
        bot_url = await get_bot_url(db)
        bot_key = await get_bot_api_key(db) or ""

        # ── confirmed → in_progress ────────────────────────────────────────────
        starting = (await db.execute(
            select(Session).where(
                Session.status == SessionStatus.confirmed,
                Session.confirmed_time < now,
            )
        )).scalars().all()

        for session in starting:
            session.status = SessionStatus.in_progress

        # ── in_progress → completed ────────────────────────────────────────────
        # A session completes when its explicit end_time has passed, or when 8 h
        # have elapsed since the confirmed start time (safety fallback).
        finishing = (await db.execute(
            select(Session).where(
                Session.status == SessionStatus.in_progress,
                or_(
                    Session.end_time < now,
                    Session.confirmed_time < now - timedelta(hours=8),
                ),
            )
        )).scalars().all()

        for session in finishing:
            session.status = SessionStatus.completed

        if not starting and not finishing:
            return

        await db.commit()

        # Notify the bot for each newly completed session (if bot-connected)
        for session in finishing:
            campaign = await db.get(Campaign, session.campaign_id)
            if campaign and campaign.guild_id and bot_url:
                att_rows = (await db.execute(
                    select(SessionAttendance, User)
                    .join(User, User.id == SessionAttendance.user_id)
                    .where(SessionAttendance.session_id == session.id)
                )).all()
                attended_names = [
                    (u.display_name_override or u.display_name)
                    for sa, u in att_rows if sa.attended
                ]
                absent_names = [
                    (u.display_name_override or u.display_name)
                    for sa, u in att_rows if not sa.attended
                ]

                send_session_completed.delay(
                    session_id=str(session.id),
                    campaign_id=str(campaign.id),
                    campaign_name=campaign.name,
                    session_title=session.title or "",
                    guild_id=campaign.guild_id,
                    notification_channel_id=campaign.notification_channel_id or "",
                    bot_url=bot_url,
                    bot_key=bot_key,
                    attended=attended_names,
                    absent=absent_names,
                )


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.send_session_proposed",
)
def send_session_proposed(
    self,
    session_id: str,
    campaign_id: str,
    campaign_name: str,
    session_title: str,
    guild_id: str,
    notification_channel_id: str,
    slot_ids: list[str],
    bot_url: str = "",
    bot_key: str = "",
) -> None:
    """Notify the bot when a vote-mode session is proposed."""
    if not guild_id or not bot_url:
        return
    import httpx as _httpx
    try:
        resp = _httpx.post(
            f"{bot_url}/notify",
            json={
                "event_type": "session_proposed",
                "session_id": session_id,
                "campaign_id": campaign_id,
                "guild_id": guild_id,
                "channel_id": notification_channel_id,
                "extra": {
                    "slot_ids": slot_ids,
                    "title": session_title,
                    "campaign_name": campaign_name,
                },
            },
            headers={"X-Bot-Key": bot_key},
            timeout=10,
        )
        resp.raise_for_status()
    except Exception as exc:
        raise self.retry(exc=exc, countdown=self.default_retry_delay * (2 ** self.request.retries))


@celery_app.task(
    bind=True,
    max_retries=0,  # failures are surfaced to the admin panel; no automatic retry
    name="app.tasks.reminder_tasks.process_audio",
)
def process_audio(
    self,
    session_id_str: str,
    audio_dir_path: str,
    guild_id: str,
    channel_id: str,
    duration_seconds: int,
) -> None:
    """Transcribe and summarise per-speaker WAVs uploaded by the Discord bot.

    *audio_dir_path* points to the per-session directory on the shared
    audio_temp volume.  The directory contains one 16 kHz mono WAV per
    Discord user and a speakers.json mapping user IDs to display names.

    Each WAV is transcribed independently via Whisper (verbose_json), then
    all segments are merged into a single attributed transcript sorted by
    timestamp before summarisation.

    On success the transcript and summary are saved to the session and a
    session_summarised notify is sent to the bot.  On failure the error is
    stored and the bot is notified so it can post a failure embed.

    The session directory is NEVER deleted here — it stays until a GM approves it.
    """
    import asyncio
    import json as _json
    import logging
    logger = logging.getLogger(__name__)

    async def _run() -> None:
        import uuid as _uuid

        from app.database import task_session
        from app.models.campaign import Campaign, CampaignMember, MemberRole
        from app.models.platform_link import PlatformLink, PlatformType
        from app.models.session import AudioProcessingStatus, Session
        from app.services.audio_path_service import validate_audio_path
        from app.services.audio_service import (
            merge_attributed_transcript,
            summarise,
            transcribe_session,
        )
        from app.services.settings_service import get_llm_config, get_whisper_config

        # ── Path traversal guard ──────────────────────────────────────────────
        session_dir = validate_audio_path(
            audio_dir_path,
            require_exists=True,
            require_directory=True,
        )

        # ── Discover WAV tracks and speaker names ─────────────────────────────
        wav_files = sorted(session_dir.glob("*.wav"))
        if not wav_files:
            raise FileNotFoundError(
                f"No WAV files found in session directory: {session_dir}"
            )

        speakers_file = session_dir / "speakers.json"
        if speakers_file.exists():
            # discord_user_id (str) → display_name
            speakers: dict[str, str] = _json.loads(speakers_file.read_text())
        else:
            speakers = {}

        tracks = [
            (wav, speakers.get(wav.stem, wav.stem))
            for wav in wav_files
        ]

        async with task_session() as db:
            session = await db.get(Session, _uuid.UUID(session_id_str))
            if session is None:
                logger.warning("process_audio: session %s not found", session_id_str)
                return

            campaign = await db.get(Campaign, session.campaign_id)
            campaign_name = campaign.name if campaign else "Quest Board"
            game_system = campaign.game_system if campaign else None

            # ── Resolve character names and GM status from linked accounts ────
            # Build display_name → character_name and collect GM display names.
            character_map: dict[str, str] = {}
            gm_names: list[str] = []
            if speakers:
                discord_ids = list(speakers.keys())
                from sqlalchemy import select as sel
                links_result = await db.execute(
                    sel(PlatformLink).where(
                        PlatformLink.platform == PlatformType.discord,
                        PlatformLink.platform_user_id.in_(discord_ids),
                    )
                )
                links = links_result.scalars().all()
                user_id_to_discord: dict = {str(lnk.user_id): lnk.platform_user_id for lnk in links}
                linked_user_ids = [lnk.user_id for lnk in links]

                if linked_user_ids:
                    members_result = await db.execute(
                        sel(CampaignMember).where(
                            CampaignMember.campaign_id == session.campaign_id,
                            CampaignMember.user_id.in_(linked_user_ids),
                        )
                    )
                    for member in members_result.scalars().all():
                        discord_id = user_id_to_discord.get(str(member.user_id))
                        if not discord_id:
                            continue
                        display_name = speakers.get(discord_id)
                        if not display_name:
                            continue
                        if member.character_name:
                            character_map[display_name] = member.character_name
                        if member.role == MemberRole.gm:
                            gm_names.append(display_name)

                logger.info(
                    "process_audio: session=%s character_map=%s gm_names=%s",
                    session_id_str, list(character_map.keys()), gm_names,
                )

            # Apply character names to segment speaker labels so the transcript
            # itself uses character names for linked players.
            def _apply_character_names(segments: list[dict]) -> list[dict]:
                if not character_map:
                    return segments
                return [
                    {**seg, "speaker": character_map.get(seg["speaker"], seg["speaker"])}
                    for seg in segments
                ]

            whisper_cfg = await get_whisper_config(db)
            llm_cfg = await get_llm_config(db)

            try:
                if whisper_cfg is None:
                    raise RuntimeError(
                        "Whisper endpoint not configured. Set it in Admin → Bot Settings."
                    )
                if llm_cfg is None:
                    raise RuntimeError(
                        "LLM endpoint not configured. Set it in Admin → Bot Settings."
                    )
                # Transcribe all tracks in one request via /transcribe/session.
                all_segments = await transcribe_session(
                    tracks,
                    whisper_cfg.endpoint_url,
                    whisper_cfg.api_key,
                )
                all_segments = _apply_character_names(all_segments)

                transcript = merge_attributed_transcript(all_segments)
                if not transcript.strip():
                    raise RuntimeError(
                        "Transcript was empty — audio may have contained no speech."
                    )

                summary = await summarise(
                    transcript,
                    campaign_name,
                    game_system,
                    llm_cfg.endpoint_url,
                    llm_cfg.api_key,
                    llm_cfg.model,
                    session.canonical_names or [],
                    character_map=character_map or None,
                    gm_names=gm_names or None,
                )

                from datetime import datetime, timezone
                session.transcript = transcript
                session.summary = summary
                session.transcript_updated_at = datetime.now(timezone.utc)
                session.audio_processing_status = AudioProcessingStatus.ready
                session.audio_processing_error = None
                from app.models.session import LoreGenerationStatus
                session.lore_generation_status = LoreGenerationStatus.pending
                session.lore_generation_error = None
                await db.commit()

                # Fire recap email for opted-in attendees.
                send_recap_email.delay(session_id_str)
                # Fire async lore proposal generation.
                generate_lore_proposals.delay(session_id_str)
                # Append a new chapter to the campaign storyline.
                update_campaign_storyline.delay(session_id_str)

                word_count = len(transcript.split())
                title = session.title or "Untitled Session"

                await _notify_bot_summarised(
                    db,
                    session_id_str,
                    guild_id,
                    channel_id,
                    extra={
                        "title": title,
                        "campaign_name": campaign_name,
                        "summary": summary,
                        "duration_seconds": duration_seconds,
                        "word_count": word_count,
                    },
                )
                logger.info(
                    "process_audio success: session=%s words=%d speakers=%d",
                    session_id_str, word_count, len(tracks),
                )

            except Exception as exc:
                error_msg = str(exc)
                logger.error(
                    "process_audio failed: session=%s error=%s", session_id_str, error_msg
                )
                session.audio_processing_status = AudioProcessingStatus.failed
                session.audio_processing_error = error_msg
                await db.commit()

                await _notify_bot_summarised(
                    db,
                    session_id_str,
                    guild_id,
                    channel_id,
                    extra={"error": error_msg},
                )
                raise

    asyncio.run(_run())


async def _notify_bot_summarised(db, session_id_str, guild_id, channel_id, extra):
    """POST session_summarised event to the bot's /notify endpoint."""
    from app.services.settings_service import get_bot_api_key, get_bot_url
    import httpx as _httpx

    bot_url = await get_bot_url(db)
    bot_key = await get_bot_api_key(db) or ""
    if not bot_url or not guild_id:
        return
    try:
        _httpx.post(
            f"{bot_url}/notify",
            json={
                "event_type": "session_summarised",
                "session_id": session_id_str,
                "guild_id": guild_id,
                "channel_id": channel_id,
                "extra": extra,
            },
            headers={"X-Bot-Key": bot_key},
            timeout=10,
        )
    except Exception as exc:
        import logging
        logging.getLogger(__name__).warning(
            "Failed to notify bot of session_summarised (session=%s): %s",
            session_id_str, exc,
        )


@celery_app.task(
    name="app.tasks.reminder_tasks.cleanup_trashed_audio",
)
def cleanup_trashed_audio() -> None:
    """Permanently delete audio files whose grace period has elapsed.

    Runs daily via Celery Beat.  Reads the retention period from
    app_settings (key: audio_trash_retention_days, default 7).
    """
    import asyncio
    asyncio.run(_cleanup_trashed_audio_async())


async def _cleanup_trashed_audio_async() -> None:
    import logging
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import select

    from app.database import AsyncSessionLocal
    from app.models.session import AudioProcessingStatus, Session
    from app.services.audio_path_service import validate_audio_path
    from app.services.settings_service import get_audio_trash_retention_days

    logger = logging.getLogger(__name__)

    async with AsyncSessionLocal() as db:
        retention_days = await get_audio_trash_retention_days(db)
        cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)

        result = await db.execute(
            select(Session).where(
                Session.audio_processing_status == AudioProcessingStatus.trashed,
                Session.audio_trashed_at < cutoff,
            )
        )
        sessions = result.scalars().all()

        changed = False
        for session in sessions:
            if session.audio_file_path:
                try:
                    audio_path = validate_audio_path(session.audio_file_path)
                    if audio_path.is_dir():
                        import shutil
                        shutil.rmtree(audio_path, ignore_errors=False)
                    else:
                        audio_path.unlink(missing_ok=True)
                    logger.info(
                        "Deleted trashed audio: session=%s path=%s",
                        session.id, session.audio_file_path,
                    )
                except ValueError as exc:
                    logger.error(
                        "Quarantined invalid audio path for session %s: %s",
                        session.id, exc,
                    )
                    session.audio_processing_status = AudioProcessingStatus.failed
                    session.audio_processing_error = f"Invalid audio path quarantined: {exc}"
                    session.audio_file_path = None
                    session.audio_trashed_at = None
                    session.audio_trashed_by_id = None
                    changed = True
                    continue
                except Exception as exc:
                    logger.error(
                        "Failed to delete audio for session %s: %s", session.id, exc
                    )
                    continue  # Don't mark approved if file deletion failed

            session.audio_processing_status = AudioProcessingStatus.approved
            session.audio_file_path = None
            session.audio_trashed_at = None
            session.audio_trashed_by_id = None
            changed = True

        if changed:
            await db.commit()
            logger.info("cleanup_trashed_audio: permanently deleted %d audio files", len(sessions))


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.send_session_cancelled",
)
def send_session_cancelled(
    self,
    session_id: str,
    campaign_id: str,
    campaign_name: str,
    session_title: str,
    guild_id: str,
    notification_channel_id: str,
    bot_url: str = "",
    bot_key: str = "",
) -> None:
    """Notify the bot when a session is cancelled."""
    if not guild_id or not bot_url:
        return
    import httpx as _httpx
    try:
        resp = _httpx.post(
            f"{bot_url}/notify",
            json={
                "event_type": "session_cancelled",
                "session_id": session_id,
                "campaign_id": campaign_id,
                "guild_id": guild_id,
                "channel_id": notification_channel_id,
                "extra": {"title": session_title, "campaign_name": campaign_name},
            },
            headers={"X-Bot-Key": bot_key},
            timeout=10,
        )
        resp.raise_for_status()
    except Exception as exc:
        raise self.retry(exc=exc, countdown=self.default_retry_delay * (2 ** self.request.retries))


# ── Scheduled database backup ──────────────────────────────────────────────────

@celery_app.task(
    name="app.tasks.reminder_tasks.run_scheduled_backup",
)
def run_scheduled_backup(force: bool = False) -> None:
    """Run a pg_dump backup if backups are enabled in admin settings.

    Runs daily via Celery Beat.  Reads configuration from app_settings
    (key: backup_config).  Does nothing if backups are disabled unless
    force=True (used by the admin "Run now" button).
    """
    import asyncio
    asyncio.run(_run_backup_async(force=force))


async def _run_backup_async(*, force: bool = False) -> None:
    import logging
    import os
    import subprocess
    from datetime import datetime, timezone

    from sqlalchemy.engine import make_url

    from app.database import AsyncSessionLocal
    from app.models.backup_log import BackupLog, BackupStatus
    from app.services.backup_path_service import get_backup_root, resolve_backup_destination
    from app.services.settings_service import KEY_BACKUP_CONFIG, get_backup_config, get_setting

    logger = logging.getLogger(__name__)

    async with AsyncSessionLocal() as db:
        raw_config = await get_setting(db, KEY_BACKUP_CONFIG) or {}
        if not bool(raw_config.get("enabled", False)) and not force:
            return

        log = BackupLog()
        db.add(log)
        await db.flush()

        try:
            config = await get_backup_config(db)
            dest_dir = resolve_backup_destination(config.destination_path)
            dest_dir.mkdir(parents=True, exist_ok=True)

            timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            filename = f"questboard_{timestamp}.dump"
            dest_path = dest_dir / filename

            from app.config import settings
            db_url = make_url(settings.database_url.replace("+asyncpg", ""))
            if not db_url.username or not db_url.password or not db_url.database:
                raise RuntimeError("Database URL is missing pg_dump connection details")

            pg_dump_env = {
                **os.environ,
                "PGPASSWORD": db_url.password,
            }
            host = db_url.host or "localhost"
            port = str(db_url.port or 5432)

            result = subprocess.run(
                [
                    "pg_dump",
                    "--format=custom",
                    f"--file={dest_path}",
                    "--host",
                    host,
                    "--port",
                    port,
                    "--username",
                    db_url.username,
                    db_url.database,
                ],
                capture_output=True,
                env=pg_dump_env,
                timeout=300,
            )

            if result.returncode != 0:
                raise RuntimeError(result.stderr.decode() or "pg_dump exited non-zero")

            size = dest_path.stat().st_size

            # Enforce retention: keep only the N most recent backups
            existing = sorted(dest_dir.glob("questboard_*.dump"))
            for old in existing[: max(0, len(existing) - config.retention_count)]:
                try:
                    old.resolve().relative_to(get_backup_root())
                except ValueError as exc:
                    raise RuntimeError(f"Refusing to delete backup outside root: {old}") from exc
                old.unlink(missing_ok=True)

            log.status = BackupStatus.success
            log.completed_at = datetime.now(timezone.utc)
            log.size_bytes = size
            log.destination = str(dest_path)

        except Exception as exc:
            logger.error("run_scheduled_backup failed: %s", exc)
            log.status = BackupStatus.failed
            log.completed_at = datetime.now(timezone.utc)
            log.error_message = str(exc)

        await db.commit()
        logger.info("run_scheduled_backup: status=%s", log.status.value)


@celery_app.task(
    name="app.tasks.reminder_tasks.generate_lore_entry_summary",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
)
def generate_lore_entry_summary(self, entry_id: str) -> None:
    """Generate a short LLM summary for a lore entry and store it on the record.

    Triggered after body changes (via the regenerate-summary endpoint) or
    after a new entry is created with a non-empty body.
    """
    import asyncio
    asyncio.run(_generate_lore_entry_summary_async(entry_id))


async def _generate_lore_entry_summary_async(entry_id: str) -> None:
    import logging
    import uuid as _uuid

    from app.database import AsyncSessionLocal
    from app.services import lore_service, settings_service

    logger = logging.getLogger(__name__)

    try:
        eid = _uuid.UUID(entry_id)
    except ValueError:
        logger.error("generate_lore_entry_summary: invalid entry_id %s", entry_id)
        return

    async with AsyncSessionLocal() as db:
        from app.models.lore_entry import LoreEntry
        from sqlalchemy import select

        entry = await db.scalar(
            select(LoreEntry).where(LoreEntry.id == eid)
        )
        if entry is None:
            logger.warning("generate_lore_entry_summary: entry %s not found", entry_id)
            return

        if not entry.body or not entry.body.strip():
            return

        llm_cfg = await settings_service.get_llm_config(db)
        if llm_cfg is None:
            logger.warning("generate_lore_entry_summary: LLM not configured, skipping entry %s", entry_id)
            return

        from app.services.audio_service import generate_structured_text

        entry_type_str = entry.entry_type.value if hasattr(entry.entry_type, "value") else str(entry.entry_type)
        prompt = (
            f"Write a 2-3 sentence summary of the following {entry_type_str} wiki entry "
            f"for a tabletop RPG campaign. Be concise and factual. "
            f"Do not include headings or bullet points — plain prose only.\n\n"
            f"Title: {entry.title}\n\n"
            f"{entry.body.strip()}"
        )

        try:
            raw = await generate_structured_text(
                prompt,
                llm_cfg.endpoint_url,
                llm_cfg.api_key,
                llm_cfg.model,
            )
            summary = raw.strip()
            if summary:
                entry.summary = summary
                await db.commit()
                logger.info("generate_lore_entry_summary: updated summary for entry %s", entry_id)
        except Exception as exc:
            logger.error("generate_lore_entry_summary: LLM call failed for entry %s: %s", entry_id, exc)


@celery_app.task(
    name="app.tasks.reminder_tasks.propose_lore_relationships",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def propose_lore_relationships(self, session_id: str) -> None:
    """Propose lore relationships between entries that co-appear in the same session.

    Runs after generate_lore_proposals completes. Asks the LLM to identify
    relationships between approved entries linked to the session, then stores
    proposals for GM review.
    """
    import asyncio
    asyncio.run(_propose_lore_relationships_async(session_id))


async def _propose_lore_relationships_async(session_id: str) -> None:
    import logging
    import uuid as _uuid

    from app.database import AsyncSessionLocal
    from app.services import settings_service
    from app.services.relationship_service import create_bot_relationship_proposals

    logger = logging.getLogger(__name__)

    try:
        sid = _uuid.UUID(session_id)
    except ValueError:
        logger.error("propose_lore_relationships: invalid session_id %s", session_id)
        return

    async with AsyncSessionLocal() as db:
        from app.models.session import Session
        from app.models.lore_entry import LoreEntry, LoreSessionAppearance
        from sqlalchemy import select

        session = await db.get(Session, sid)
        if session is None:
            logger.warning("propose_lore_relationships: session %s not found", session_id)
            return

        llm_cfg = await settings_service.get_llm_config(db)
        if llm_cfg is None:
            logger.warning("propose_lore_relationships: LLM not configured, skipping session %s", session_id)
            return

        # Load all approved lore entries for the campaign, with their session appearances.
        from sqlalchemy.orm import selectinload
        entries = list(
            (
                await db.execute(
                    select(LoreEntry)
                    .options(selectinload(LoreEntry.session_appearances))
                    .where(
                        LoreEntry.campaign_id == session.campaign_id,
                        LoreEntry.proposed_by_bot == False,  # noqa: E712
                    )
                )
            ).scalars().all()
        )

        if len(entries) < 2:
            logger.info("propose_lore_relationships: session %s — fewer than 2 entries, skipping", session_id)
            return

        # Build a concise entry list for the prompt, flagging which appeared in this session.
        session_entry_ids = {
            a.lore_entry_id
            for e in entries
            for a in e.session_appearances
            if a.session_id == sid
        }
        entry_lines = []
        for e in entries:
            appeared = e.id in session_entry_ids
            entry_lines.append(
                f"ID: {e.id}\nType: {e.entry_type.value}\nTitle: {e.title}"
                + (" [appeared this session]" if appeared else "")
            )

        prompt = (
            f"Campaign: {session.campaign_id}\n"
            f"Session title: {session.title or 'Untitled'}\n\n"
            "The following are wiki entries for a tabletop RPG campaign. "
            "Entries marked [appeared this session] are featured in this session.\n\n"
            + "\n\n".join(entry_lines)
            + "\n\nPropose directed relationships between these entries where a real narrative "
            "connection exists (e.g. membership, location, ownership, alliance, opposition). "
            "Prioritise pairs where at least one entry appeared this session. "
            "Do not invent connections not implied by the entry types and titles.\n\n"
            "Return JSON only:\n"
            '{"proposals": [{"from_entry_id": "<uuid>", "to_entry_id": "<uuid>", '
            '"relation_label": "short label", "inverse_label": "optional inverse label or null"}]}'
        )

        from app.services.audio_service import generate_structured_text, extract_json_object
        try:
            raw = await generate_structured_text(
                prompt,
                llm_cfg.endpoint_url,
                llm_cfg.api_key,
                llm_cfg.model,
            )
            payload = extract_json_object(raw)
        except Exception as exc:
            logger.error("propose_lore_relationships: LLM call failed for session %s: %s", session_id, exc)
            return

        raw_proposals = payload.get("proposals")
        if not isinstance(raw_proposals, list):
            logger.warning("propose_lore_relationships: session %s — no proposals array in response", session_id)
            return

        entry_id_set = {str(e.id) for e in entries}
        valid_proposals = []
        for p in raw_proposals:
            if not isinstance(p, dict):
                continue
            from_id = str(p.get("from_entry_id") or "")
            to_id = str(p.get("to_entry_id") or "")
            label = (p.get("relation_label") or "").strip()
            inverse = (p.get("inverse_label") or "").strip() or None
            if not from_id or not to_id or not label:
                continue
            if from_id not in entry_id_set or to_id not in entry_id_set:
                continue
            if from_id == to_id:
                continue
            try:
                valid_proposals.append({
                    "from_entry_id": _uuid.UUID(from_id),
                    "to_entry_id": _uuid.UUID(to_id),
                    "relation_label": label,
                    "inverse_label": inverse,
                })
            except ValueError:
                continue

        created = await create_bot_relationship_proposals(
            db,
            campaign_id=session.campaign_id,
            session_id=sid,
            proposals=valid_proposals,
        )
        logger.info(
            "propose_lore_relationships: session %s — %d relationship proposals created",
            session_id, len(created),
        )


@celery_app.task(
    name="app.tasks.reminder_tasks.update_campaign_storyline",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def update_campaign_storyline(self, session_id: str, full_regenerate: bool = False) -> None:
    """Append a new chapter to the campaign storyline after a session is summarised.

    Triggered automatically by process_audio after summarisation completes.
    Can also be triggered manually via POST /campaigns/{id}/storyline/regenerate
    (full_regenerate=True) or the append endpoint.

    Does not regenerate the full text by default — only appends one new chapter
    based on the latest session.  Full regeneration is triggered by passing
    full_regenerate=True (set on the task kwargs by the regenerate endpoint).
    """
    import asyncio
    asyncio.run(_update_campaign_storyline_async(session_id, full_regenerate=full_regenerate))


async def _update_campaign_storyline_async(session_id: str, *, full_regenerate: bool = False) -> None:
    import logging
    import uuid as _uuid
    from datetime import datetime, timezone

    from app.database import task_session
    from app.services import settings_service

    logger = logging.getLogger(__name__)

    try:
        sid = _uuid.UUID(session_id)
    except ValueError:
        logger.error("update_campaign_storyline: invalid session_id %s", session_id)
        return

    async with task_session() as db:
        from sqlalchemy import select
        from app.models.session import Session, SessionStatus
        from app.models.campaign import Campaign, CampaignMember
        from app.models.campaign_storyline import CampaignStoryline
        from app.models.lore_entry import LoreEntry, LoreSessionAppearance

        session = await db.get(Session, sid)
        if session is None:
            logger.warning("update_campaign_storyline: session %s not found", session_id)
            return

        campaign_id = session.campaign_id
        campaign = await db.get(Campaign, campaign_id)

        # Fetch all sessions with a summary for this campaign, ordered chronologically.
        # Include confirmed sessions — process_audio fires before auto_complete_sessions
        # runs, so a recently recorded session may still be in the confirmed state.
        completed_sessions = list(
            (
                await db.execute(
                    select(Session)
                    .where(
                        Session.campaign_id == campaign_id,
                        Session.status.in_([SessionStatus.completed, SessionStatus.confirmed]),
                        Session.summary.isnot(None),
                    )
                    .order_by(Session.confirmed_time.nulls_last(), Session.created_at)
                )
            ).scalars().all()
        )

        if not completed_sessions:
            logger.info("update_campaign_storyline: no summarised sessions for campaign %s", campaign_id)
            return

        # PC names from campaign members.
        members = list(
            (
                await db.execute(
                    select(CampaignMember).where(CampaignMember.campaign_id == campaign_id)
                )
            ).scalars().all()
        )
        pc_names = [m.character_name for m in members if m.character_name]
        pc_pronouns = [
            f"{m.character_name} ({m.character_pronouns})"
            for m in members
            if m.character_name and m.character_pronouns
        ]

        # Lore entries linked to sessions (approved only).
        session_ids = [s.id for s in completed_sessions]
        lore_rows = list(
            (
                await db.execute(
                    select(LoreEntry)
                    .join(LoreSessionAppearance, LoreSessionAppearance.lore_entry_id == LoreEntry.id)
                    .where(
                        LoreEntry.campaign_id == campaign_id,
                        LoreEntry.proposed_by_bot == False,  # noqa: E712
                        LoreSessionAppearance.session_id.in_(session_ids),
                    )
                    .distinct()
                )
            ).scalars().all()
        )

        llm_cfg = await settings_service.get_llm_config(db)
        if llm_cfg is None:
            logger.warning("update_campaign_storyline: LLM not configured, skipping campaign %s", campaign_id)
            return

        # Fetch or create the storyline record.
        storyline = await db.scalar(
            select(CampaignStoryline).where(CampaignStoryline.campaign_id == campaign_id)
        )
        if storyline is None:
            storyline = CampaignStoryline(campaign_id=campaign_id)
            db.add(storyline)
            await db.flush()

        narrative_style = (campaign.narrative_style if campaign else None) or "epic fantasy prose"
        existing_body = storyline.body or ""

        # Build the LLM prompt.
        pc_block = ", ".join(pc_names) if pc_names else "Unknown adventurers"
        pronouns_block = (
            "Character pronouns: " + "; ".join(pc_pronouns)
            if pc_pronouns else ""
        )
        lore_block = "\n".join(
            f"- {e.title} ({e.entry_type.value}): {e.summary or e.body[:200]}"
            for e in lore_rows
        ) if lore_rows else "No notable lore entries."

        def _session_source(s: Session) -> str:
            """Return transcript if available, otherwise summary."""
            return s.transcript or s.summary or ""

        def _chapter_block(i: int, s: Session) -> str:
            title = s.title or f"Session {i + 1}"
            return f"Chapter {i + 1} — {title}:\n{_session_source(s)}"

        if full_regenerate or not existing_body:
            session_blocks = "\n\n".join(
                _chapter_block(i, s) for i, s in enumerate(completed_sessions)
            )
            prompt_parts = [
                f"You are a campaign chronicler writing in {narrative_style} style.",
                f"Party members: {pc_block}",
            ]
            if pronouns_block:
                prompt_parts.append(pronouns_block)
            prompt_parts += [
                f"Key lore entries:\n{lore_block}",
                f"Session material:\n{session_blocks}",
                "Write a complete campaign storyline narrative in flowing prose. "
                "Write one chapter per session, titled exactly 'Chapter N — <Session Title>'. "
                "Separate chapters with a blank line. "
                "Use the PC names and lore entries naturally. "
                "Use the correct pronouns for each character throughout. "
                "Do not add any other headings or markdown beyond the chapter titles. "
                "The tone should match the narrative style specified.",
            ]
            prompt = "\n\n".join(prompt_parts)
        else:
            # Append-only: only send the latest session.
            latest = completed_sessions[-1]
            chapter_num = len(completed_sessions)
            prompt_parts = [
                f"You are a campaign chronicler writing in {narrative_style} style.",
                f"Party members: {pc_block}",
            ]
            if pronouns_block:
                prompt_parts.append(pronouns_block)
            prompt_parts += [
                f"Key lore entries:\n{lore_block}",
                f"Story so far:\n{existing_body}",
                _chapter_block(chapter_num - 1, latest),
                "Append one new chapter to the story based on the session material above. "
                f"Title it exactly 'Chapter {chapter_num} — {latest.title or f'Session {chapter_num}'}'. "
                "Continue seamlessly from where the story left off. "
                "Do not repeat the prior story — only write the new chapter. "
                "Use the correct pronouns for each character throughout. "
                "Do not add any other headings or markdown beyond the chapter title.",
            ]
            prompt = "\n\n".join(prompt_parts)

        _STORYLINE_SYSTEM_PROMPT = (
            "You are a creative writer crafting a campaign chronicle for a tabletop RPG group. "
            "Write in flowing narrative prose. No JSON, no bullet points, no markdown formatting. "
            "The only allowed structural elements are chapter titles in the exact format "
            "'Chapter N — Title'. Make the story engaging and immersive."
        )

        from app.services.audio_service import generate_structured_text, _PROSE_TIMEOUT
        try:
            raw = await generate_structured_text(
                prompt,
                llm_cfg.endpoint_url,
                llm_cfg.api_key,
                llm_cfg.model,
                system_prompt=_STORYLINE_SYSTEM_PROMPT,
                max_tokens=4096,
                json_mode=False,
                timeout=_PROSE_TIMEOUT,
            )
            new_text = raw.strip()
        except Exception as exc:
            logger.error("update_campaign_storyline: LLM call failed for campaign %s: %s", campaign_id, exc)
            return

        if not new_text:
            logger.warning("update_campaign_storyline: empty LLM response for campaign %s", campaign_id)
            return

        if full_regenerate or not existing_body:
            storyline.body = new_text
        else:
            storyline.body = existing_body.rstrip() + "\n\n" + new_text

        storyline.last_updated_session_id = session.id
        storyline.generated_at = datetime.now(timezone.utc)
        await db.commit()
        logger.info(
            "update_campaign_storyline: campaign %s updated (full_regenerate=%s)",
            campaign_id, full_regenerate,
        )


# ── Campaign journal auto-entry ───────────────────────────────────────────────

_JOURNAL_SYSTEM_PROMPT = (
    "You are a campaign scribe. Write a single short paragraph (3-5 sentences) summarising "
    "the key events of the session. Plain prose only — no headings, no bullet points."
)


@celery_app.task(
    name="app.tasks.reminder_tasks.generate_journal_entry",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def generate_journal_entry(self, session_id: str) -> None:
    """Generate a short public journal entry from an approved session summary.

    Creates a public SessionNote attributed to the session creator (the GM).
    Skips silently if a public note already exists for this session so the
    task is safe to call multiple times (e.g. from the backfill on startup).
    """
    import asyncio
    asyncio.run(_generate_journal_entry_async(session_id))


async def _generate_journal_entry_async(session_id: str) -> None:
    import uuid as _uuid
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.database import task_session
    from app.models.campaign import Campaign, CampaignMember
    from app.models.session import Session
    from app.models.session_note import NoteVisibility, SessionNote
    from app.services import settings_service

    try:
        sid = _uuid.UUID(session_id)
    except ValueError:
        logger.error("generate_journal_entry: invalid session_id %s", session_id)
        return

    async with task_session() as db:
        session = await db.get(Session, sid)
        if session is None:
            logger.warning("generate_journal_entry: session %s not found", session_id)
            return

        if not session.summary:
            logger.info("generate_journal_entry: session %s has no summary, skipping", session_id)
            return

        # Skip if a public note already exists for this session.
        existing = await db.scalar(
            select(SessionNote).where(
                SessionNote.session_id == sid,
                SessionNote.visibility == NoteVisibility.public,
            )
        )
        if existing is not None:
            logger.info(
                "generate_journal_entry: public note already exists for session %s, skipping",
                session_id,
            )
            return

        llm_cfg = await settings_service.get_llm_config(db)
        if llm_cfg is None:
            logger.warning("generate_journal_entry: LLM not configured, skipping session %s", session_id)
            return

        campaign = await db.get(Campaign, session.campaign_id)
        if campaign is None or not campaign.journal_entry_enabled:
            logger.info(
                "generate_journal_entry: journal entry disabled for campaign %s, skipping session %s",
                session.campaign_id,
                session_id,
            )
            return
        campaign_name = campaign.name

        # Fetch member pronouns to guide the LLM.
        members = list(
            (
                await db.execute(
                    select(CampaignMember).where(CampaignMember.campaign_id == session.campaign_id)
                )
            ).scalars().all()
        )
        pc_pronouns = [
            f"{m.character_name} ({m.character_pronouns})"
            for m in members
            if m.character_name and m.character_pronouns
        ]

        # Truncate long summaries so the prompt stays well within context limits.
        summary_words = session.summary.split()
        summary_excerpt = " ".join(summary_words[:800])

        prompt_parts = [
            f"Session title: {session.title or 'Untitled Session'}",
        ]
        if pc_pronouns:
            prompt_parts.append("Character pronouns: " + "; ".join(pc_pronouns))
        prompt_parts += [
            summary_excerpt,
            "Write one short paragraph summarising this session. Use the correct pronouns for each character.",
        ]
        prompt = "\n\n".join(prompt_parts)

        from app.services.audio_service import generate_structured_text, _PROSE_TIMEOUT
        try:
            raw = await generate_structured_text(
                prompt,
                llm_cfg.endpoint_url,
                llm_cfg.api_key,
                llm_cfg.model,
                system_prompt=_JOURNAL_SYSTEM_PROMPT,
                max_tokens=4096,
                json_mode=False,
                timeout=_PROSE_TIMEOUT,
            )
            entry_text = raw.strip()
        except Exception as exc:
            logger.error("generate_journal_entry: LLM call failed for session %s: %s", session_id, exc)
            return

        if not entry_text:
            logger.warning("generate_journal_entry: empty LLM response for session %s", session_id)
            return

        note = SessionNote(
            session_id=sid,
            user_id=session.created_by,
            content=entry_text,
            visibility=NoteVisibility.public,
        )
        db.add(note)
        await db.commit()
        logger.info("generate_journal_entry: journal entry created for session %s", session_id)


# ── Startup backfill ──────────────────────────────────────────────────────────

@celery_app.task(name="app.tasks.reminder_tasks.backfill_journal_entries")
def backfill_journal_entries() -> None:
    """Queue generate_journal_entry for any session that has a summary but no public note.

    Called once on worker startup so test/dev sessions created before this
    feature shipped are automatically caught up.
    """
    import asyncio
    asyncio.run(_backfill_journal_entries_async())


async def _backfill_journal_entries_async() -> None:
    from sqlalchemy import select, exists

    from app.database import task_session
    from app.models.campaign import Campaign
    from app.models.session import Session
    from app.models.session_note import NoteVisibility, SessionNote

    async with task_session() as db:
        # Find sessions with a summary but no public note yet, on campaigns
        # where journal entry generation is enabled.
        missing = list(
            (
                await db.execute(
                    select(Session.id)
                    .join(Campaign, Campaign.id == Session.campaign_id)
                    .where(
                        Campaign.journal_entry_enabled.is_(True),
                        Session.summary.isnot(None),
                        ~exists().where(
                            SessionNote.session_id == Session.id,
                            SessionNote.visibility == NoteVisibility.public,
                        ),
                    )
                )
            ).scalars().all()
        )

    if not missing:
        logger.info("backfill_journal_entries: nothing to backfill")
        return

    logger.info("backfill_journal_entries: queuing %d session(s)", len(missing))
    for sid in missing:
        generate_journal_entry.delay(str(sid))


try:
    from celery.signals import worker_ready

    @worker_ready.connect
    def _on_worker_ready(sender, **kwargs):
        backfill_journal_entries.delay()
except Exception:
    pass
