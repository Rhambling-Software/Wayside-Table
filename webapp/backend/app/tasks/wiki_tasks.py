"""What the language model writes for the wiki, the story and Prep.

The registered names still start with ``app.tasks.reminder_tasks``, where these
jobs used to live (#1669). A job already in the queue refers to them by name.
"""

from datetime import datetime, timezone
import hashlib
import logging
import re

from celery.exceptions import Retry as CeleryRetry

from app.addons import policy
from app.services import ai_use, usage_service
from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry
from app.models.session import Session
from app.services import post_session_tasks as pst, wiki_text
from app.services.session_label import display_title
from app.tasks.celery_app import celery_app
from app.tasks.llm_task import LlmPolicy, llm_task, task_body


logger = logging.getLogger(__name__)


# How many existing lore entries of one type a match prompt may compare against.
# At 800 chars each this is ~12k characters — bounded, where it previously grew
# with the wiki (#340). Ranked by relevance to the candidates rather than cut
# arbitrarily, because a dropped entry becomes a duplicate wiki page.
_LORE_MATCH_MAX_EXISTING = 60


def lore_match_chunk_index(entry_type: str) -> int:
    """Return the synthetic lore_extract_cache chunk_index for an entry type.

    Negative so match rows stay distinguishable from real chunk rows (>= 0).
    The digest must be stable across interpreter processes — the builtin hash()
    is PYTHONHASHSEED-salted, so a worker restart mid-pipeline would orphan
    every checkpointed match row.
    """
    digest = hashlib.sha1(entry_type.encode()).hexdigest()
    return -(int(digest, 16) % 10_000 + 1)


@celery_app.task(
    bind=True,
    max_retries=1,
    default_retry_delay=60,
    name="app.tasks.reminder_tasks.generate_lore_proposals",
)
def generate_lore_proposals(
    self, session_id: str, by_administrator: bool = False
) -> None:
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
        from app.database import task_session
        from app.models.session import LoreGenerationStatus, Session
        from app.services import lore_service, settings_service
        from app.services.settings_service import LORE_PIPELINE_SINGLE_PASS

        async def _run():
            import uuid as _uuid

            async with task_session() as db:
                session = await db.get(Session, _uuid.UUID(session_id))
                if session is None:
                    logger.warning(
                        "generate_lore_proposals: session %s not found", session_id
                    )
                    return

                # A transcript in the bin is sent to no model (#680): the
                # run reads the summary alone, as it does for a session
                # whose transcript has gone.
                from app.retention import readable_transcript

                transcript = readable_transcript(session)
                if not (session.summary or transcript):
                    session.lore_generation_status = LoreGenerationStatus.failed
                    session.lore_generation_error = (
                        "No summary or transcript available."
                    )
                    await db.commit()
                    return

                # Once, for the whole run: the tasks below don't ask again.
                try:
                    with ai_use.for_administrator(by_administrator):
                        await ai_use.button(
                            db, session.campaign_id, "wiki.suggestions", actor_id=None
                        )
                except (policy.AddonRefused, policy.AddonUnavailable) as exc:
                    if (
                        isinstance(exc, policy.AddonUnavailable)
                        and self.request.retries < self.max_retries
                    ):
                        raise
                    session.lore_generation_status = LoreGenerationStatus.failed
                    session.lore_generation_error = str(exc)
                    await db.commit()
                    return

                pipeline_mode = await settings_service.get_lore_pipeline_mode(db)

                if pipeline_mode == LORE_PIPELINE_SINGLE_PASS:
                    # ── Single-pass (legacy) ──────────────────────────
                    try:
                        await lore_service.generate_session_lore_proposals(db, session)
                        if await _lore_run_cleared(db, session_id):
                            await lore_service.clear_pending_bot_proposals(
                                db, session.campaign_id, session.id
                            )
                            await db.commit()
                            return
                        session.lore_generation_status = LoreGenerationStatus.ready
                        session.lore_generation_error = None
                        await db.commit()
                        # Relationship proposals are NOT fired here (#286).
                        # This task only considers entries with
                        # proposed_by_bot == False, and everything just written
                        # is an unapproved proposal — firing now would run over
                        # a set that structurally excludes the new material.
                        # lore_service.approve_lore_proposal schedules it
                        # instead, debounced, when entries actually become canon.
                    except Exception as exc:
                        logger.error(
                            "generate_lore_proposals (single-pass) failed: session=%s error=%s",
                            session_id,
                            exc,
                        )
                        session.lore_generation_status = LoreGenerationStatus.failed
                        session.lore_generation_error = (
                            str(exc)
                            if isinstance(exc, settings_service.LlmNotConfiguredError)
                            else "Wayside Table couldn't suggest wiki updates. "
                            "Try again."
                        )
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
                    # Sign of life, so a healthy run does not age into "stuck"
                    # and invite a duplicate (#416).
                    session.lore_generation_progress_at = datetime.now(timezone.utc)
                    await db.commit()

                    # Chunk on segment boundaries where the rows exist (#335).
                    #
                    # A chunk that starts mid-utterance hands the extractor half
                    # a sentence with no speaker attached, and one that ends
                    # mid-utterance truncates a statement so the extractor reads
                    # a claim nobody made. Since #335 the structure to avoid
                    # that exists — but only for sessions recorded after it, as
                    # the migration deliberately did not backfill. Sessions
                    # without rows fall back to the character-based chunker and
                    # behave exactly as they did before.
                    from sqlalchemy import select as _seg_select

                    from app.models.transcript_segment import TranscriptSegment

                    segment_rows = (
                        list(
                            (
                                await db.execute(
                                    _seg_select(TranscriptSegment).where(
                                        TranscriptSegment.session_id
                                        == _uuid.UUID(session_id)
                                    )
                                )
                            )
                            .scalars()
                            .all()
                        )
                        # The rows are the transcript too (#335), so a
                        # binned one's are not read either (#680).
                        if transcript is not None
                        else []
                    )
                    chunks = lore_service.chunk_transcript_for_extraction(
                        session.summary, transcript, segment_rows
                    )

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
                        session_id,
                        len(chunks),
                    )

        asyncio.run(_run())

    except Exception as exc:
        raise self.retry(
            exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
        )


@celery_app.task(
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.clear_wiki_suggestions",
)
def clear_wiki_suggestions(self, session_id: str) -> None:
    """Discard a session's unapproved wiki suggestions after its summary changes (#610).

    Fired by the non-first-time branch of the summary fan-out — a canonical-
    name pick or a GM hand-edit reran summarisation, which means whatever bot
    proposals are sitting in ``lore_generation_status`` were extracted from
    content that may no longer exist. Rather than let a GM approve a
    suggestion for a scene that got rewritten out from under it, this deletes
    the still-pending ones and resets the session's lore state to the same
    NULL it carries before "Suggest wiki updates" is ever pressed — which is
    what sends the session page's button back to offering a fresh run
    instead of showing "ready"/"failed" chrome for a run that no longer
    corresponds to the current summary.

    Approved entries (``proposed_by_bot == False``) are never touched — see
    ``lore_service.clear_pending_bot_proposals``, which this delegates the
    actual delete to.
    """
    import asyncio
    import logging as _logging

    _logger = _logging.getLogger(__name__)

    try:
        from app.database import task_session
        from sqlalchemy import delete as _delete

        from app.models.lore_extract_cache import LoreExtractCache
        from app.models.session import Session
        from app.services import lore_service

        async def _run():
            import uuid as _uuid

            async with task_session() as db:
                session = await db.get(Session, _uuid.UUID(session_id))
                if session is None:
                    _logger.warning(
                        "clear_wiki_suggestions: session %s not found", session_id
                    )
                    return

                deleted = await lore_service.clear_pending_bot_proposals(
                    db, session.campaign_id, session.id
                )

                # What a run still going has read goes too, and with no status
                # it stops at its next step (``_lore_run_cleared``, #1696).
                await db.execute(
                    _delete(LoreExtractCache).where(
                        LoreExtractCache.session_id == session.id
                    )
                )
                session.lore_generation_status = None
                session.lore_generation_error = None
                session.lore_generation_progress_at = None
                await db.commit()

                _logger.info(
                    "clear_wiki_suggestions: session=%s cleared %d pending "
                    "proposal(s) and reset lore_generation_status",
                    session_id,
                    deleted,
                )

        asyncio.run(_run())

    except Exception as exc:
        raise self.retry(
            exc=exc, countdown=self.default_retry_delay * (2**self.request.retries)
        )


# ── Multi-pass lore pipeline tasks ────────────────────────────────────────────


async def _lore_run_cleared(db, session_id: str) -> bool:
    """Whether the summary changed under this run and its suggestions were
    cleared (#1696): what it read is out of date, so it writes nothing.

    Holds the session's row until the next commit, so that a clear comes wholly
    before the step's write or wholly after it, and then removes it.
    """
    import uuid as _uuid

    from sqlalchemy import select

    from app.models.session import Session

    status = (
        await db.execute(
            select(Session.lore_generation_status)
            .where(Session.id == _uuid.UUID(session_id))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if status is None:
        logger.info("lore run: session=%s was cleared; stopping", session_id)
    return status is None


async def _mark_lore_generation_failed_async(session_id: str, message: str) -> None:
    """Move a session's lore generation to the terminal ``failed`` state."""
    import uuid as _uuid

    from app.database import task_session
    from app.models.session import LoreGenerationStatus, Session

    try:
        sid = _uuid.UUID(session_id)
    except (ValueError, AttributeError, TypeError):
        logger.error("_mark_lore_generation_failed: invalid session_id %r", session_id)
        return

    async with task_session() as db:
        session = await db.get(Session, sid)
        if session is None:
            return
        # Don't clobber a terminal state a later phase already reached. The
        # phases fan out, so a slow match task can fail after consolidate has
        # already written `ready` — marking that session failed would be a lie.
        if session.lore_generation_status in (
            LoreGenerationStatus.ready,
            LoreGenerationStatus.failed,
        ):
            return
        session.lore_generation_status = LoreGenerationStatus.failed
        session.lore_generation_error = message
        await db.commit()


def _mark_lore_generation_failed(session_id: str, message: str) -> None:
    """Sync wrapper for the Celery failure hook.

    Swallows everything and never re-raises — a failure handler that itself
    fails would leave the very state it exists to clean up.
    """
    import asyncio

    try:
        asyncio.run(_mark_lore_generation_failed_async(session_id, message))
    except Exception as exc:  # pragma: no cover — defensive
        logger.error(
            "could not mark lore generation failed for session %s: %s",
            session_id,
            type(exc).__name__,
        )


class LoreGenerationTask(celery_app.Task):
    """Base for the multi-pass lore tasks — never leave a session mid-flight.

    Each phase sets ``lore_generation_status`` to ``extracting`` or ``matching``
    before doing work, but nothing used to clear it when a task ran out of
    retries: Celery raised MaxRetriesExceededError, the task died, and the
    session sat in a non-terminal state forever, showing "generating…" in the UI
    with no error and no way to tell it had stopped (#287).

    ``on_failure`` fires once, after the final retry is exhausted, so this marks
    the session failed exactly when the pipeline has genuinely given up. Every
    task using this base takes ``session_id`` as its first positional argument.
    """

    def on_failure(self, exc, task_id, args, kwargs, einfo):  # noqa: D102
        session_id = args[0] if args else kwargs.get("session_id")
        if not session_id:
            return
        logger.error(
            "%s permanently failed for session %s: %s",
            self.name,
            session_id,
            type(exc).__name__,
        )
        _mark_lore_generation_failed(
            str(session_id), f"Lore generation failed: {type(exc).__name__}"
        )


#: What an AI service answers when it will answer the same again: a request it
#: cannot read, a key it rejects, a model it does not have, a prompt too large.
FINAL_REFUSALS = frozenset({400, 401, 402, 403, 404, 413, 422})


def _retry_unless_permanent(task, exc):
    """Retry transient failures; let permanent ones fail straight through.

    An unconfigured LLM will still be unconfigured after every backoff, so
    retrying it just delays the inevitable by minutes and makes the eventual
    failure look like a timeout rather than a configuration problem (#287).
    The same goes for a key the service rejects or a request it refuses (#1670).
    Raising here reaches ``on_failure``, which records a terminal status.

    ``exc`` can itself already be a ``celery.exceptions.Retry`` — the one
    ``lore_consolidate_proposals`` raises via ``self.retry()`` when match
    tasks are still running is an ``Exception`` subclass, so it lands in the
    same ``except Exception`` block this helper is called from. Calling
    ``task.retry()`` a second time here published a *second* retry message
    with the same countdown as the first, so two identical deliveries of the
    same retry ran concurrently and every write downstream of it — the wiki
    proposals themselves — happened twice (#609). ``Retry`` has already done
    its job by the time it reaches here, so let it straight through instead
    of retrying the retry.
    """
    from app.providers.errors import ProviderError
    from app.services.settings_service import LlmNotConfiguredError

    if isinstance(exc, CeleryRetry):
        raise exc
    if isinstance(exc, (LlmNotConfiguredError, policy.AddonRefused)):
        raise exc
    if isinstance(exc, ProviderError) and exc.status_code in FINAL_REFUSALS:
        raise exc
    raise task.retry(
        exc=exc, countdown=task.default_retry_delay * (2**task.request.retries)
    )


@celery_app.task(
    bind=True,
    base=LoreGenerationTask,
    max_retries=2,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.lore_chunk_extract",
)
def lore_chunk_extract(
    self, session_id: str, chunk_index: int, chunk_text: str
) -> None:
    """Phase 2 — extract candidate lore entities from one transcript chunk.

    Saves results to lore_extract_cache so they survive worker restarts.

    A chunk the endpoint rejects as too large for its context window gets one
    retry (#613, #614): ``chunk_transcript_for_extraction`` sizes chunks by
    character count, which is only a proxy for the token count the endpoint
    itself enforces, and a diarized transcript's stamps and short disfluent
    fragments push the real token count above what that proxy assumed more
    often than ordinary prose would. On a
    ``llm_service.ContextWindowExceededError`` the ratio the endpoint just
    measured is recorded and *this chunk's own text* — not the whole
    session's — is re-chunked at the corrected size and tried again, once. If
    every re-chunked piece still fails, this re-raises rather than absorbing
    it into "found nothing": that is exactly what happened before #614 (a
    plain ``RuntimeError``, indistinguishable from any other call failure),
    and this task's existing retry/failure handling
    (``_retry_unless_permanent`` / ``LoreGenerationTask.on_failure``) is where
    a chunk that could not be read at all is supposed to end up.
    """
    import asyncio
    import logging as _logging

    _logger = _logging.getLogger(__name__)

    try:
        from app.database import task_session
        from app.models.lore_extract_cache import LoreExtractCache
        from app.services import (
            lore_service,
            lore_writer,
            pronoun_context,
            session_service,
            settings_service,
        )
        from app.services.llm_service import (
            ContextWindowExceededError,
            chars_for_token_budget,
            effective_prompt_budget_tokens,
            record_context_ratio,
            resolve_window,
        )

        async def _run():
            async with task_session() as db:
                import uuid as _campaign_uuid

                # This campaign's own LLM if it has one, the instance's
                # otherwise (#128).
                campaign_id = await session_service.get_campaign_id(
                    db, _campaign_uuid.UUID(session_id)
                )
                # Policy 1 (require it) — see settings_service's module docstring.
                llm_cfg = await settings_service.require_llm_config(
                    db, campaign_id=campaign_id
                )
                # Whose pronouns the extractor is told (#999): the players',
                # their characters', and those of the table's wiki pages this
                # chunk names. A description written here becomes a page.
                pronoun_notes = await pronoun_context.notes(
                    db,
                    campaign_id,
                    world_text=chunk_text,
                    context=f"session={session_id} chunk={chunk_index}",
                )
                try:
                    async with usage_service.recorded(
                        campaign_id, "wiki.suggestions", llm_cfg
                    ):
                        extracts = await lore_writer.extract_lore_from_chunk(
                            chunk_text,
                            llm_cfg,
                            pronoun_notes=pronoun_notes,
                        )
                except ContextWindowExceededError as exc:
                    _logger.warning(
                        "lore_chunk_extract: chunk %d rejected as too large "
                        "for the endpoint's context window (session=%s, "
                        "estimated %d tokens; the endpoint counted %d against "
                        "a %d-token window) — recording the ratio and "
                        "re-chunking this piece once",
                        chunk_index,
                        session_id,
                        exc.estimated_tokens,
                        exc.n_prompt_tokens,
                        exc.n_ctx,
                    )
                    record_context_ratio(
                        llm_cfg.endpoint_url,
                        n_prompt_tokens=exc.n_prompt_tokens,
                        estimated_tokens=exc.estimated_tokens,
                    )
                    corrected_tokens = effective_prompt_budget_tokens(
                        resolve_window(llm_cfg.context_tokens), llm_cfg.endpoint_url
                    )
                    corrected_chars = chars_for_token_budget(corrected_tokens)
                    sub_chunks = lore_service.chunk_text(
                        chunk_text, corrected_chars
                    ) or [chunk_text]
                    extracts = []
                    sub_ok = False
                    for sub in sub_chunks:
                        try:
                            async with usage_service.recorded(
                                campaign_id, "wiki.suggestions", llm_cfg
                            ):
                                sub_extracts = (
                                    await lore_writer.extract_lore_from_chunk(
                                        sub, llm_cfg, pronoun_notes=pronoun_notes
                                    )
                                )
                        except Exception as retry_exc:  # noqa: BLE001
                            _logger.warning(
                                "lore_chunk_extract: retry after re-chunk "
                                "still failed for chunk %d (session=%s): %s",
                                chunk_index,
                                session_id,
                                type(retry_exc).__name__,
                            )
                            continue
                        sub_ok = True
                        extracts.extend(sub_extracts)
                    if not sub_ok:
                        # One retry, not a loop (#572's reasoning, applied
                        # here) — every re-chunked piece failed too, so this
                        # chunk is given up on exactly as it would have been
                        # before #614: re-raise into the task's existing
                        # retry/failure handling below.
                        raise
                import uuid as _uuid

                if await _lore_run_cleared(db, session_id):
                    return
                cache_row = LoreExtractCache(
                    session_id=_uuid.UUID(session_id),
                    chunk_index=chunk_index,
                    extracts=extracts,
                )
                db.add(cache_row)
                await db.commit()
                _logger.info(
                    "lore_chunk_extract: session=%s chunk=%d extracted %d candidates",
                    session_id,
                    chunk_index,
                    len(extracts),
                )

        asyncio.run(_run())

    except Exception as exc:
        # Permanent conditions (an unconfigured LLM) must not burn retries;
        # they fail straight through to on_failure, which records a terminal
        # status instead of leaving the session mid-flight (#287).
        _retry_unless_permanent(self, exc)


@celery_app.task(
    bind=True,
    base=LoreGenerationTask,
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
        from app.database import task_session
        from app.models.lore_extract_cache import LoreExtractCache
        from app.models.session import LoreGenerationStatus, Session
        from app.services import lore_writer, session_service, settings_service

        async def _run():
            import uuid as _uuid

            async with task_session() as db:
                if await _lore_run_cleared(db, session_id):
                    return
                await db.commit()  # let go of the row: the model takes a while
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
                        "lore_deduplicate_extracts: no extracts found for session=%s",
                        session_id,
                    )
                    session = await db.get(Session, _uuid.UUID(session_id))
                    if session:
                        session.lore_generation_status = LoreGenerationStatus.failed
                        session.lore_generation_error = (
                            "The model found nothing for the wiki in this transcript."
                        )
                        await db.commit()
                    return

                # This campaign's own LLM if it has one (#128).
                campaign_id = await session_service.get_campaign_id(
                    db, _uuid.UUID(session_id)
                )
                # Policy 1 (require it) — see settings_service's module docstring.
                llm_cfg = await settings_service.require_llm_config(
                    db, campaign_id=campaign_id
                )

                async with usage_service.recorded(
                    campaign_id, "wiki.suggestions", llm_cfg
                ):
                    deduped = await lore_writer.deduplicate_extracts(
                        all_extracts,
                        llm_cfg,
                    )
                _logger.info(
                    "lore_deduplicate_extracts: session=%s %d→%d after dedup",
                    session_id,
                    len(all_extracts),
                    len(deduped),
                )

                # Group by entry_type and fire one match task per category.
                from collections import defaultdict

                by_type: dict[str, list[dict]] = defaultdict(list)
                for item in deduped:
                    by_type[item.get("entry_type", "concept")].append(item)

                if await _lore_run_cleared(db, session_id):
                    return
                session = await db.get(Session, _uuid.UUID(session_id))
                if session:
                    session.lore_generation_status = LoreGenerationStatus.matching
                    session.lore_generation_progress_at = datetime.now(timezone.utc)
                    await db.commit()

                expected_types = list(by_type.keys())
                for entry_type, candidates in by_type.items():
                    lore_match_category.delay(
                        session_id, entry_type, candidates, expected_types
                    )

                # The 60 s wait (lane 8 #734, the reminder deferral). Every
                # ``lore_match_category`` checks, once it has written its own
                # row, whether every expected type is now in — and if so fires
                # consolidation itself, at ``countdown=0``. This call is the
                # *backstop*: a match task that fails after writing its row
                # (or a worker that dies mid-check) would otherwise leave
                # consolidation stuck forever, so it still runs unconditionally.
                # #609's lock makes a double delivery of consolidate harmless.
                lore_consolidate_proposals.apply_async(
                    args=[session_id, expected_types],
                    countdown=60,  # give match tasks time to complete
                )

        asyncio.run(_run())

    except Exception as exc:
        # Permanent conditions (an unconfigured LLM) must not burn retries;
        # they fail straight through to on_failure, which records a terminal
        # status instead of leaving the session mid-flight (#287).
        _retry_unless_permanent(self, exc)


@celery_app.task(
    bind=True,
    base=LoreGenerationTask,
    max_retries=2,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.lore_match_category",
)
def lore_match_category(
    self,
    session_id: str,
    entry_type: str,
    candidates: list[dict],
    expected_types: list[str] | None = None,
) -> None:
    """Phase 4 — match candidates for one entry_type against existing approved lore.

    Writes matched proposals to lore_extract_cache under a stable negative
    chunk_index per type so consolidate can collect them in one query.

    ``expected_types`` (lane 8 #734, the 60 s wait): once this task's own row
    is written, if every other expected type's row is already in too, this
    fires ``lore_consolidate_proposals`` immediately (``countdown=0``) rather
    than waiting for the 60 s backstop. ``None`` (an older-shaped call) skips
    the check — the backstop still runs.
    """
    import asyncio
    import logging as _logging

    _logger = _logging.getLogger(__name__)

    try:
        from app.database import task_session
        from app.models.lore_entry import LoreType
        from app.models.lore_extract_cache import LoreExtractCache
        from app.services import (
            lore_service,
            lore_writer,
            pronoun_context,
            settings_service,
            wiki_audience,
        )

        async def _run():
            import uuid as _uuid

            async with task_session() as db:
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
                    {
                        "id": str(e.id),
                        # An unidentified item by the name the table knows.
                        "title": wiki_audience.table_title(e),
                        "body": wiki_audience.table_text(e)[:800],
                        # The page's own pronouns, on its own entry (#999).
                        **pronoun_context.page_field(e),
                    }
                    for e in same_type
                ]

                # Bounded per entry but not in count, so 200 NPCs was ~45k
                # tokens of prompt (#340). Ranked against what we are actually
                # trying to match rather than truncated arbitrarily: dropping
                # the wrong entry here does not just cost context, it creates a
                # duplicate wiki page for someone who already exists.
                from app.services.llm_service import rank_by_word_overlap

                needle = " ".join(
                    f"{c.get('title') or ''} {c.get('description') or ''}"
                    for c in candidates
                    if isinstance(c, dict)
                )
                ranked = rank_by_word_overlap(
                    needle, existing_for_prompt, _LORE_MATCH_MAX_EXISTING
                )
                if len(ranked) < len(existing_for_prompt):
                    _logger.info(
                        "lore_match_category: session=%s type=%s comparing against "
                        "%d of %d existing entries (most relevant first)",
                        session_id,
                        entry_type,
                        len(ranked),
                        len(existing_for_prompt),
                    )
                existing_for_prompt = ranked

                # Policy 1 (require it) — see settings_service's module docstring.
                # The session is already loaded, so this campaign's own LLM
                # costs nothing extra to resolve against (#128).
                llm_cfg = await settings_service.require_llm_config(
                    db, campaign_id=session.campaign_id
                )

                # The bodies written here are wiki text about the fiction, and
                # there is no transcript in this prompt: the characters'
                # pronouns, and no player's (#999). A page's own ride on its
                # entry above.
                async with usage_service.recorded(
                    session.campaign_id, "wiki.suggestions", llm_cfg
                ):
                    proposals = await lore_writer.match_extracts_to_lore(
                        candidates,
                        existing_for_prompt,
                        llm_cfg,
                        pronoun_notes=await pronoun_context.notes(
                            db,
                            session.campaign_id,
                            players=False,
                            context=f"session={session_id} type={entry_type}",
                        ),
                    )
                _logger.info(
                    "lore_match_category: session=%s type=%s %d candidates→%d proposals",
                    session_id,
                    entry_type,
                    len(candidates),
                    len(proposals),
                )

                if await _lore_run_cleared(db, session_id):
                    return
                type_index = lore_match_chunk_index(entry_type)
                # Delete any previous match result for this type (idempotent retry).
                from sqlalchemy import delete as _delete

                await db.execute(
                    _delete(LoreExtractCache).where(
                        LoreExtractCache.session_id == _uuid.UUID(session_id),
                        LoreExtractCache.chunk_index == type_index,
                    )
                )
                db.add(
                    LoreExtractCache(
                        session_id=_uuid.UUID(session_id),
                        chunk_index=type_index,
                        extracts=proposals,
                    )
                )
                await db.commit()

                # The 60 s wait: this row may be the last one expected. If so,
                # fire consolidation now instead of leaving it to the 60 s
                # backstop scheduled in lore_deduplicate_extracts.
                if expected_types:
                    from sqlalchemy import select as _select

                    expected_indices = {
                        lore_match_chunk_index(t) for t in expected_types
                    }
                    completed = await db.execute(
                        _select(LoreExtractCache.chunk_index).where(
                            LoreExtractCache.session_id == _uuid.UUID(session_id),
                            LoreExtractCache.chunk_index < 0,
                        )
                    )
                    completed_indices = {row[0] for row in completed}
                    if expected_indices <= completed_indices:
                        lore_consolidate_proposals.apply_async(
                            args=[session_id, expected_types],
                            countdown=0,
                        )

        asyncio.run(_run())

    except Exception as exc:
        # Permanent conditions (an unconfigured LLM) must not burn retries;
        # they fail straight through to on_failure, which records a terminal
        # status instead of leaving the session mid-flight (#287).
        _retry_unless_permanent(self, exc)


@celery_app.task(
    bind=True,
    base=LoreGenerationTask,
    # Raised from 3 (lane 8 #734): the fast path (lore_match_category firing
    # this at countdown=0 once every type is in) makes this only a backstop
    # now, so it can afford to wait longer for a slow local model before
    # giving up. 3 retries at 30/60/120 s gave up after about 4.5 minutes
    # total; 6 at 30/60/120/240/480/960 s gives about 31.5.
    max_retries=6,
    default_retry_delay=30,
    name="app.tasks.reminder_tasks.lore_consolidate_proposals",
)
def lore_consolidate_proposals(
    self, session_id: str, expected_types: list[str]
) -> None:
    """Phase 5 — collect match results, write final proposals, update session status.

    Retries with backoff if not all match tasks have finished yet.

    Takes a row lock on the session before reading anything, and re-checks
    "already ready, nothing left in the cache" after acquiring it — see the
    comment at the top of ``_run`` for why (#609). Celery delivers at least
    once regardless of what ``_retry_unless_permanent`` does about the
    Retry-leak this task used to have, so the write has to be safe against a
    second delivery on its own.
    """
    import asyncio
    import logging as _logging

    _logger = _logging.getLogger(__name__)

    try:
        from sqlalchemy import select as _select, delete as _delete, func as _func
        from app.database import task_session
        from app.models.lore_extract_cache import LoreExtractCache
        from app.models.session import LoreGenerationStatus, Session

        async def _run():
            import uuid as _uuid

            async with task_session() as db:
                # Locked for the rest of this delivery, not just the final
                # write. Celery's at-least-once delivery means a second copy
                # of this exact message can be in flight even after the
                # Retry-swallowing fix in _retry_unless_permanent — a plain
                # redelivery after a worker restart, say — so the lock is the
                # backstop rather than the only defence (#609). A second
                # delivery queues behind the first's transaction right here.
                session = await db.scalar(
                    _select(Session)
                    .where(Session.id == _uuid.UUID(session_id))
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
                if session is None or session.lore_generation_status is None:
                    return  # gone, or cleared since this run read the summary

                # By the time a second delivery gets the lock, the first may
                # already have written the proposals, deleted the cache rows,
                # and set the session to `ready`. That combination — ready and
                # nothing left in the cache — is exactly what this delivery
                # would otherwise produce a second time, so treat it as "the
                # twin already finished" rather than redoing the write.
                if session.lore_generation_status == LoreGenerationStatus.ready:
                    remaining = await db.scalar(
                        _select(_func.count())
                        .select_from(LoreExtractCache)
                        .where(LoreExtractCache.session_id == _uuid.UUID(session_id))
                    )
                    if not remaining:
                        _logger.info(
                            "lore_consolidate_proposals: session=%s already "
                            "consolidated by a concurrent delivery — nothing "
                            "left to write",
                            session_id,
                        )
                        return

                # Load all negative-index rows (match results).
                rows = await db.execute(
                    _select(LoreExtractCache).where(
                        LoreExtractCache.session_id == _uuid.UUID(session_id),
                        LoreExtractCache.chunk_index < 0,
                    )
                )
                match_rows = list(rows.scalars())
                completed_types = {r.chunk_index for r in match_rows}
                expected_indices = {lore_match_chunk_index(t) for t in expected_types}
                missing = expected_indices - completed_types
                if missing:
                    # Not all match tasks done yet — retry after backoff.
                    _logger.info(
                        "lore_consolidate_proposals: session=%s waiting for %d more match task(s)",
                        session_id,
                        len(missing),
                    )
                    raise self.retry(
                        countdown=30 * (2**self.request.retries),
                        exc=RuntimeError("Waiting for match tasks"),
                    )

                # Collect all proposals from match rows.
                all_proposals: list[dict] = []
                for row in match_rows:
                    all_proposals.extend(row.extracts or [])

                _logger.info(
                    "lore_consolidate_proposals: session=%s %d total proposals",
                    session_id,
                    len(all_proposals),
                )

                # Delegate to existing lore_service to validate, dedup, cap, and write.
                from app.services.lore_service import (
                    _prepare_lore_proposals,
                    list_lore_entries,
                    create_bot_lore_proposals,
                )

                approved_entries = await list_lore_entries(db, session.campaign_id)
                valid_proposals, proposal_stats = _prepare_lore_proposals(
                    all_proposals,
                    approved_entries,
                    session.id,
                )

                await create_bot_lore_proposals(
                    db,
                    campaign_id=session.campaign_id,
                    session_id=session.id,
                    proposals=valid_proposals,
                )
                # Saving them let go of the row, and a clear may have waited.
                if await _lore_run_cleared(db, session_id):
                    return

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
                    "lore_consolidate_proposals: session=%s done — %d proposals, %d existing, %d duplicate, %d over limit, %d invalid skipped",
                    session_id,
                    len(valid_proposals),
                    proposal_stats["skipped_existing"],
                    proposal_stats["skipped_duplicate"],
                    proposal_stats["skipped_over_limit"],
                    proposal_stats["skipped_invalid"],
                )

                # Relationship proposals are deliberately not fired here —
                # see the note on the single-pass branch above (#286).

        asyncio.run(_run())

    except Exception as exc:
        # Permanent conditions (an unconfigured LLM) must not burn retries;
        # they fail straight through to on_failure, which records a terminal
        # status instead of leaving the session mid-flight (#287).
        _retry_unless_permanent(self, exc)


# Prose, explicitly. generate_structured_text defaults to json_mode=True with the
# lore-proposal system prompt, so calling it bare — as this task used to — asks a
# model for "plain prose only" while simultaneously instructing it to emit lore
# proposals as JSON. It obliged: entries came out with a summary of
# `{"proposals":[]}`. Harmless while only the manual regenerate button reached
# this task; not harmless once every approval does (#285).
_LORE_ENTRY_SUMMARY_SYSTEM_PROMPT = (
    "You are a campaign wiki editor. Write a 2-3 sentence summary of the entry "
    "you are given. Plain prose only — no headings, no bullet points, no JSON."
)


def _table_title(entry) -> str:
    from app.services import wiki_audience

    return wiki_audience.table_title(entry)


def _page_pronouns(entry) -> str:
    """The page's own pronouns as a paragraph of a prompt about that page,
    or ``""`` (#999)."""
    from app.services import pronoun_context

    line = pronoun_context.of_page(_table_title(entry), entry.pronouns)
    return f"{line}\n\n" if line else ""


def _tries_left(task) -> bool:
    return task.request.retries < task.max_retries


def _retry_if_passing(task, exc) -> None:
    """Try a page's summary or draft again after the AI service was busy or
    away (#1820). Anything else is raised as it is."""
    from app.services import ai_failure

    if not ai_failure.is_passing(exc):
        raise exc
    raise task.retry(
        exc=exc, countdown=task.default_retry_delay * (2**task.request.retries)
    )


@celery_app.task(
    name="app.tasks.reminder_tasks.generate_lore_entry_summary",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
)
def generate_lore_entry_summary(self, entry_id: str) -> None:
    """Generate a short LLM summary for a lore entry and store it on the record.

    Enqueued by ``lore_service.enqueue_lore_entry_summary`` whenever an entry's
    body becomes canon — on direct creation, on approval of a bot proposal, and
    on a body edit — plus manually via the regenerate-summary endpoint.

    Not fired when a bot proposal is first written: a proposal may never be
    approved, and summarising rejected proposals spends tokens on content that
    never becomes canon.
    """
    import asyncio

    try:
        asyncio.run(
            _generate_lore_entry_summary_async(entry_id, may_retry=_tries_left(self))
        )
    except Exception as exc:
        _retry_if_passing(self, exc)


@llm_task(
    task_name="generate_lore_entry_summary",
    subject="entry",
    loads=LoreEntry,
    feature="wiki.summary",
    llm=LlmPolicy.SKIP,
)
async def _generate_lore_entry_summary_async(
    db, entry, llm, *, may_retry: bool = False
) -> None:
    # The one-line summary is shown in lists, previews and cards to everyone
    # who can see the page, so it is written from the table's view of the
    # text: never from a block (lane 8).
    text = wiki_text.table_view(entry.body).strip()
    if not text:
        return
    title = _table_title(entry)

    # Policy 3 (skip, with a warning) — optional enrichment nobody requested
    # directly. The entry keeps a NULL summary and can be filled in later;
    # failing the task would be noise. See settings_service's module docstring.
    llm_cfg = await llm()

    from app.services.llm_service import generate_structured_text

    entry_type_str = (
        entry.entry_type.value
        if hasattr(entry.entry_type, "value")
        else str(entry.entry_type)
    )
    prompt = (
        f"Write a 2-3 sentence summary of the following {entry_type_str} wiki entry "
        f"for a tabletop RPG campaign. Be concise and factual. "
        f"Do not include headings or bullet points — plain prose only.\n\n"
        # The summary is shown to everyone: an unidentified item is summarised
        # under the name the party knows it by (lane 8 PR 3, IS-122).
        f"Title: {title}\n\n"
        # The page's own pronouns, for the two sentences about its subject
        # (#999). Whoever reads this summary reads them on the page.
        f"{_page_pronouns(entry)}"
        f"{text}"
    )

    try:
        async with usage_service.recorded(entry.campaign_id, "wiki.summary", llm_cfg):
            raw = await generate_structured_text(
                prompt,
                llm_cfg,
                system_prompt=_LORE_ENTRY_SUMMARY_SYSTEM_PROMPT,
                json_mode=False,
                # Half a sentence must not replace the summary there is (#1689).
                whole=True,
            )
        summary = raw.strip()
        from app.services import wiki_summary

        # The page may have changed while the model wrote (#1646): a line now
        # in a GM-only block, or an item hidden under another name, must not
        # come back in the summary. The edit queued its own rewrite.
        await db.refresh(
            entry,
            ["body", "title", "player_title", "identified_at"],
            with_for_update=True,
        )
        if (
            wiki_summary.table_reads(entry.body) != wiki_summary.table_reads(text)
            or _table_title(entry) != title
        ):
            await db.commit()
            logger.info(
                "generate_lore_entry_summary: entry %s changed meanwhile; "
                "its summary was not stored",
                entry.id,
            )
            return
        if summary:
            entry.summary = summary
            await db.commit()
            logger.info(
                "generate_lore_entry_summary: updated summary for entry %s",
                entry.id,
            )
    except Exception as exc:
        logger.error(
            "generate_lore_entry_summary: LLM call failed for entry %s: %s",
            entry.id,
            exc,
        )
        from app.services import ai_failure

        if may_retry and ai_failure.is_passing(exc):
            raise


@celery_app.task(
    name="app.tasks.reminder_tasks.generate_lore_entry_draft",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
)
def generate_lore_entry_draft(self, draft_id: str, had_text: bool = False) -> None:
    """Run the LLM for a wiki entry draft and update the row.

    The draft enters this task with status='generating'. The task runs the flow
    its ``LoreDraftMode`` names, stages the result on the draft and flips status
    to 'ready'. On failure, status flips to 'failed' and
    `last_error` is populated; the GM can iterate or discard. With *had_text*
    the draft already had a finished text, so it goes back to 'ready' with
    `last_error` set (#1695).
    """
    import asyncio

    try:
        asyncio.run(
            _generate_lore_entry_draft_async(
                draft_id, had_text=had_text, may_retry=_tries_left(self)
            )
        )
    except Exception as exc:
        _retry_if_passing(self, exc)


def _draft_view(draft) -> str:
    """What a model reads of a draft: the table's view of it (lane 8). A
    block the GM wrote in the review never reaches the model."""
    return wiki_text.render_for(draft.current_body, wiki_text.TABLE_VIEWER)


def _draft_merge(draft, output: str) -> str:
    """The model's rewrite, escaped, put back into the draft around any
    block the GM wrote in the review (``wiki_text.merge_edit``)."""
    return wiki_text.merge_edit(
        draft.current_body,
        wiki_text.escape_markers(output),
        wiki_text.TABLE_VIEWER,
        None,
        writer=wiki_text.GM_VIEWER,
    )


@task_body(task_name="generate_lore_entry_draft", subject="draft")
async def _generate_lore_entry_draft_async(
    db, draft_id, had_text=False, may_retry=False
) -> None:
    """Celery task body — opens its own session and delegates to the testable core."""
    await run_lore_entry_draft_generation(
        db, draft_id, had_text=had_text, may_retry=may_retry
    )


async def _draft_still_this_round(db, draft_id, round_no: int) -> bool:
    """Whether the draft still waits for this round's text; holds its row.

    False when another delivery has written it, and the GM may have edited it
    since, or when it was thrown away (#1694). Read past the loaded object,
    whose changes are not saved yet.
    """
    from app.models.lore_entry_draft import LoreDraftStatus, LoreEntryDraft
    from sqlalchemy import select

    with db.no_autoflush:
        row = (
            await db.execute(
                select(LoreEntryDraft.status, LoreEntryDraft.iteration_count)
                .where(LoreEntryDraft.id == draft_id)
                .with_for_update()
            )
        ).first()
    return (
        row is not None
        and row.status == LoreDraftStatus.generating
        and (row.iteration_count or 0) == round_no
    )


async def run_lore_entry_draft_generation(
    db, draft_id, had_text=False, *, may_retry=False
) -> None:
    """Run the LLM for a draft on an open session.

    Split out from the Celery wrapper so tests can drive it with the per-test
    transactional session without having to patch the task's session factory.
    With *may_retry* a failure that may pass is raised and the draft stays
    'generating' (#1820).
    """
    import logging
    from app.models.lore_entry import LoreEntry
    from app.models.lore_entry_draft import LoreDraftStatus, LoreEntryDraft
    from app.services import ai_failure, settings_service, wiki_audience
    from sqlalchemy import select

    logger = logging.getLogger(__name__)

    draft = await db.scalar(select(LoreEntryDraft).where(LoreEntryDraft.id == draft_id))
    if draft is None:
        logger.warning("generate_lore_entry_draft: draft %s not found", draft_id)
        return
    if draft.status != LoreDraftStatus.generating:
        # A second delivery of a message already dealt with (#1694).
        logger.info("generate_lore_entry_draft: draft %s is not waiting", draft_id)
        return
    round_no = draft.iteration_count or 0
    # Where a round that fails leaves it (#1695).
    after_failure = LoreDraftStatus.ready if had_text else LoreDraftStatus.failed

    # A draft belongs to a wiki entry, and the entry belongs to a campaign —
    # which is whose LLM this rewrite runs on (#128).
    campaign_id = await db.scalar(
        select(LoreEntry.campaign_id).where(LoreEntry.id == draft.lore_entry_id)
    )
    llm_cfg = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    if llm_cfg is None:
        draft.status = after_failure
        draft.last_error = (
            settings_service.AI_OFF
            if await settings_service.ai_is_off(db, campaign_id)
            else "LLM is not configured. Configure it in Admin → AI models."
        )
        await db.commit()
        return

    mode_value = draft.mode.value if hasattr(draft.mode, "value") else str(draft.mode)

    # What the model is called the page: an unidentified item by the name the
    # table knows it by (#993). ``draft.current_title`` stays the page's own,
    # because it is what an approval writes back.
    prompt_title = draft.current_title
    page = await db.scalar(select(LoreEntry).where(LoreEntry.id == draft.lore_entry_id))
    if page is not None and wiki_audience.is_unidentified(page):
        prompt_title = wiki_audience.table_title(page)
    # The page's own pronouns, for the prose written about its subject (#999):
    # the draft's if the review has set some, else the page's. One line beside
    # the title; nobody else's are in these prompts.
    prompt_pronouns = draft.current_pronouns or (
        page.pronouns if page is not None else None
    )

    try:
        await ai_use.ask(db, campaign_id, "wiki.draft", llm_cfg)
        if mode_value in ("expand_backstory", "generate_statblock"):
            # NPC/creature "flesh out" flows (#130). Both read the entry's
            # persisted body as context (not the possibly-mutated draft body) so
            # iteration regenerates cleanly instead of compounding appends.
            entry = await db.scalar(
                select(LoreEntry).where(
                    LoreEntry.id == draft.lore_entry_id,
                    LoreEntry.deleted_at.is_(None),
                )
            )
            if entry is None:
                # Covers both "never existed" and "trashed while this draft was
                # generating" (#408) — the GM's next step is the same either
                # way, and naming only the first would be wrong half the time.
                raise RuntimeError(
                    "This draft is for a page that no longer exists. "
                    "Somebody may have deleted it."
                )
            from app.models.campaign import Campaign
            from app.services import game_system_service
            from sqlalchemy.orm import selectinload

            # Eager-load game_system_ref so resolve_system_prompt_context /
            # validate_entry_stats never trigger a lazy load in async context.
            campaign = await db.scalar(
                select(Campaign)
                .options(selectinload(Campaign.game_system_ref))
                .where(Campaign.id == entry.campaign_id)
            )
            # #137: resolve the rich system context (linked prompt_hint /
            # short_name, or the raw free-text for unlinked campaigns) instead of
            # interpolating the raw game_system column into the flesh-out prompts.
            system_context = (
                await game_system_service.resolve_system_prompt_context(db, campaign)
                if campaign is not None
                else None
            )
            entry_type = (
                entry.entry_type.value
                if hasattr(entry.entry_type, "value")
                else str(entry.entry_type)
            )
            base_body = wiki_text.render_for(entry.body, wiki_text.TABLE_VIEWER)
            # The draft is now written from the page as it is here (#1648).
            base_version_id = entry.version_id

            if mode_value == "expand_backstory":
                from app.services.lore_writer import expand_lore_entry_backstory

                async with usage_service.recorded(campaign_id, "wiki.draft", llm_cfg):
                    new_body = await expand_lore_entry_backstory(
                        base_body,
                        prompt_title,
                        entry_type,
                        system_context,
                        draft.last_directive,
                        llm_cfg,
                        pronouns=prompt_pronouns,
                    )
                draft.current_body = wiki_text.escape_markers(new_body)
            else:  # generate_statblock
                # Sheet-targeted path (#142; lane 11 PR 7): if the campaign's
                # creature sheet definition names draft fields, ask the LLM for
                # their `values` and stage them for the page's sheet (approving
                # writes the sheet). Otherwise fall back to #130's free-form
                # generator (current_stats stays NULL).
                from app.services import sheet_drafts

                fields = await sheet_drafts.for_campaign(db, campaign)

                if fields is not None:
                    from app.services.lore_writer import (
                        generate_lore_entry_statblock_targeted,
                    )

                    async with usage_service.recorded(
                        campaign_id, "wiki.draft", llm_cfg
                    ):
                        result = await generate_lore_entry_statblock_targeted(
                            base_body,
                            prompt_title,
                            entry_type,
                            fields,
                            system_context,
                            draft.last_directive,
                            llm_cfg,
                        )
                else:
                    from app.services.lore_writer import generate_lore_entry_statblock

                    async with usage_service.recorded(
                        campaign_id, "wiki.draft", llm_cfg
                    ):
                        result = await generate_lore_entry_statblock(
                            base_body,
                            prompt_title,
                            entry_type,
                            system_context,
                            draft.last_directive,
                            llm_cfg,
                        )

                if "values" in result:
                    # The block lives on the sheet: the page's text is left
                    # as it is, and the values wait, gm-only by default, for
                    # the GM's approval to write the sheet.
                    draft.current_body = base_body
                    draft.current_sidebar_fields = None
                    draft.current_stats = fields.staged(result["values"], "gm")
                else:
                    # #130's free-form fallback: markdown appended to the text,
                    # loose rows stamped gm so they stay hidden until the GM
                    # changes it during review.
                    markdown = wiki_text.escape_markers(
                        result.get("markdown") or ""
                    ).strip()
                    draft.current_body = (
                        f"{base_body}\n\n{markdown}" if base_body else markdown
                    )
                    draft.current_sidebar_fields = [
                        {
                            "label": row.get("label", ""),
                            "value": row.get("value", ""),
                            "visibility": "gm",
                        }
                        for row in (result.get("sidebar_fields") or [])
                    ]
                    draft.current_stats = None
            draft.base_version_id = base_version_id
        elif mode_value == "convert_stats":
            # Conversion wizard (#145): MAP the entry's EXISTING free-form data
            # (body + loose sidebar_fields) into a schema-validated stats
            # envelope. Requires a linked system whose active schema covers this
            # entry type — this mode maps INTO a schema, so with no schema there
            # is nothing to map to; fail the draft with a clear error.
            entry = await db.scalar(
                select(LoreEntry).where(
                    LoreEntry.id == draft.lore_entry_id,
                    LoreEntry.deleted_at.is_(None),
                )
            )
            if entry is None:
                # Covers both "never existed" and "trashed while this draft was
                # generating" (#408) — the GM's next step is the same either
                # way, and naming only the first would be wrong half the time.
                raise RuntimeError(
                    "This draft is for a page that no longer exists. "
                    "Somebody may have deleted it."
                )
            from app.models.campaign import Campaign
            from app.services import game_system_service
            from sqlalchemy.orm import selectinload

            campaign = await db.scalar(
                select(Campaign)
                .options(selectinload(Campaign.game_system_ref))
                .where(Campaign.id == entry.campaign_id)
            )
            entry_type = (
                entry.entry_type.value
                if hasattr(entry.entry_type, "value")
                else str(entry.entry_type)
            )
            # Lane 11 PR 7: maps INTO the campaign's creature sheet definition's
            # draft fields; with none (no linked system, the generic sheet)
            # there is nothing to map to.
            from app.services import sheet_drafts

            fields = await sheet_drafts.for_campaign(db, campaign)
            if fields is None or entry_type not in ("npc", "creature"):
                raise RuntimeError(
                    "Converting stats requires this campaign to be linked to a "
                    "game system whose stat block covers "
                    f"'{entry_type}' entries."
                )

            system_context = (
                await game_system_service.resolve_system_prompt_context(db, campaign)
                if campaign is not None
                else None
            )
            from app.services.lore_writer import convert_lore_entry_stats

            async with usage_service.recorded(campaign_id, "wiki.draft", llm_cfg):
                result = await convert_lore_entry_stats(
                    wiki_text.render_for(entry.body, wiki_text.TABLE_VIEWER),
                    entry.sidebar_fields or [],
                    prompt_title,
                    entry_type,
                    fields,
                    system_context,
                    draft.last_directive,
                    llm_cfg,
                )
            # Stage the values, stamped from the target (the review notes never
            # reach them). The prose and loose sidebar_fields are left
            # UNCHANGED — approving adds the values to the page's sheet.
            draft.current_stats = fields.staged(result["values"], "gm")
            # Review-only per-field provenance (not persisted to entry.stats).
            draft.current_stats_notes = result.get("notes") or []
        elif mode_value == "promote":
            # Shelf card → wiki entry (#247). Clean/merge the card's scratch
            # content into a polished body. The new material captured this session
            # rides in `last_directive` ("" for a pure clean-up: a lore card or a
            # freshly created stub). Reads the entry's persisted body as the base
            # (like the flesh-out flows) so iteration regenerates cleanly.
            entry = await db.scalar(
                select(LoreEntry).where(
                    LoreEntry.id == draft.lore_entry_id,
                    LoreEntry.deleted_at.is_(None),
                )
            )
            if entry is None:
                # Covers both "never existed" and "trashed while this draft was
                # generating" (#408) — the GM's next step is the same either
                # way, and naming only the first would be wrong half the time.
                raise RuntimeError(
                    "This draft is for a page that no longer exists. "
                    "Somebody may have deleted it."
                )
            from app.models.campaign import Campaign
            from app.services import game_system_service
            from sqlalchemy.orm import selectinload

            campaign = await db.scalar(
                select(Campaign)
                .options(selectinload(Campaign.game_system_ref))
                .where(Campaign.id == entry.campaign_id)
            )
            system_context = (
                await game_system_service.resolve_system_prompt_context(db, campaign)
                if campaign is not None
                else None
            )
            entry_type = (
                entry.entry_type.value
                if hasattr(entry.entry_type, "value")
                else str(entry.entry_type)
            )
            from app.services.lore_writer import promote_lore_entry_body

            base_version_id = entry.version_id
            draft.current_body = wiki_text.escape_markers(
                await promote_lore_entry_body(
                    wiki_text.render_for(entry.body, wiki_text.TABLE_VIEWER),
                    draft.last_directive or "",
                    prompt_title,
                    entry_type,
                    system_context,
                    llm_cfg,
                    pronouns=prompt_pronouns,
                )
            )
            draft.base_version_id = base_version_id
        elif mode_value == "merge" or draft.source_proposal_id is not None:
            # Merge case: pull the proposal's body and merge into target body.
            # (source_proposal_id fallback keeps pre-#130 in-flight merge drafts
            # working even though their `mode` defaulted to 'rephrase'.)
            proposal = await db.scalar(
                select(LoreEntry).where(
                    LoreEntry.id == draft.source_proposal_id,
                    LoreEntry.deleted_at.is_(None),
                )
            )
            if proposal is None:
                raise RuntimeError("Source proposal no longer exists")
            from app.services.lore_writer import merge_lore_entry_body

            merged = await merge_lore_entry_body(
                _draft_view(draft).strip(),
                wiki_text.escape_markers(proposal.body or "").strip(),
                prompt_title,
                llm_cfg,
                pronouns=prompt_pronouns,
                # A draft the GM reviews is a merge or a failure, never an
                # append that looks like one (#1195).
                fallback_append=False,
            )
            draft.current_body = _draft_merge(draft, merged)
        else:
            # Rephrase case: rewrite the current body, optionally with directives /
            # iteration feedback (`last_directive` carries both — directive on the
            # first pass, GM feedback on subsequent passes).
            from app.services.lore_writer import rephrase_lore_entry_body

            is_first_pass = (draft.iteration_count or 0) == 0
            rewritten = await rephrase_lore_entry_body(
                _draft_view(draft),
                prompt_title,
                llm_cfg,
                directives=draft.last_directive if is_first_pass else None,
                feedback=draft.last_directive if not is_first_pass else None,
                pronouns=prompt_pronouns,
            )
            draft.current_body = _draft_merge(draft, rewritten)

        if not await _draft_still_this_round(db, draft_id, round_no):
            await db.rollback()
            logger.info("generate_lore_entry_draft: draft %s moved on", draft_id)
            return
        draft.status = LoreDraftStatus.ready
        draft.last_error = None
        await db.commit()
        logger.info("generate_lore_entry_draft: draft %s ready", draft_id)
    except Exception as exc:
        logger.error(
            "generate_lore_entry_draft: LLM call failed for draft %s: %s", draft_id, exc
        )
        if may_retry and ai_failure.is_passing(exc):
            # Still 'generating': the task tries again in a moment.
            await db.rollback()
            raise
        # The LLM call raises before any draft mutation, so no rollback is
        # required — just record the failure on the draft we already loaded.
        if not await _draft_still_this_round(db, draft_id, round_no):
            await db.rollback()
            return
        draft.status = after_failure
        draft.last_error = await ai_failure.record(
            db,
            exc,
            doing="a wiki draft",
            campaign_id=campaign_id,
            actor_id=draft.requested_by,
        )
        await db.commit()


# ── GM Workbench async generation (#136) ──────────────────────────────────────


@celery_app.task(
    name="app.tasks.reminder_tasks.run_workbench_generation",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
)
def run_workbench_generation(self, result_id: str) -> None:
    """Run an async GM Workbench tool for a pending GenerationResult row (#136).

    The row enters this task in ``pending`` state (created by the workbench
    generate endpoint). The task resolves the tool from the row's ``tool_id``,
    executes it through ``generation_service.run_tool``, and transitions the row
    to ``ready`` (with output) or ``failed`` (with an error) — the same shape the
    lore draft pipeline uses. Modeled on ``generate_lore_entry_draft``.
    """
    import asyncio

    asyncio.run(_run_workbench_generation_async(result_id))


@task_body(task_name="run_workbench_generation", subject="result")
async def _run_workbench_generation_async(db, result_id) -> None:
    """Celery task body — opens its own session and delegates to the testable core."""
    await run_workbench_generation_core(db, result_id)


async def run_workbench_generation_core(db, result_id) -> None:
    """Run a workbench tool for a GenerationResult on an open session.

    Split out from the Celery wrapper so tests can drive it with the per-test
    transactional session without patching the task's session factory (mirrors
    ``run_lore_entry_draft_generation``).
    """
    from app.models.generation_result import GENERATION_STATUS_READY
    from app.services import (
        ai_failure,
        generation_result_service,
        generation_service,
        settings_service,
    )

    row = await generation_result_service.get_result(db, result_id)
    if row is None:
        logger.warning("run_workbench_generation: result %s not found", result_id)
        return
    if row.status == GENERATION_STATUS_READY:
        # A second delivery of a message already dealt with (#1694).
        logger.info("run_workbench_generation: result %s is done", result_id)
        return

    tool = generation_service.get_tool(row.tool_id)
    if tool is None:
        await generation_result_service.mark_failed(
            db, result_id, error=f"Unknown workbench tool: {row.tool_id}"
        )
        return

    # The result row already knows whose campaign this generation is for (#128).
    llm_cfg = await settings_service.get_llm_config(db, campaign_id=row.campaign_id)
    if llm_cfg is None:
        await generation_result_service.mark_failed(
            db,
            result_id,
            error=(
                settings_service.AI_OFF
                if await settings_service.ai_is_off(db, row.campaign_id)
                else "LLM endpoint not configured. Set it in Admin → AI models."
            ),
        )
        return

    campaign = await generation_service.load_campaign(db, row.campaign_id)
    # When the tool read its inputs: a prep sheet's plan is dated by this, so
    # a change the GM makes while it drafts leaves it stale (lane 6, IS-329).
    started_at = datetime.now(timezone.utc)
    try:
        await ai_use.ask(
            db, row.campaign_id, generation_service.feature_of(row.tool_id), llm_cfg
        )
        result = await generation_service.run_tool(
            db, tool, campaign, row.params or {}, llm_cfg
        )
    except Exception as exc:
        logger.warning(
            "run_workbench_generation: tool %s failed for result %s: %s",
            row.tool_id,
            result_id,
            type(exc).__name__,
        )
        shown = await ai_failure.record(
            db,
            exc,
            doing=f"the {row.tool_id} tool",
            campaign_id=row.campaign_id,
            actor_id=row.created_by,
        )
        await generation_result_service.mark_failed(db, result_id, error=shown)
        return

    # The plan lands in its prep sheet here, on the worker, not in the browser
    # (lane 6, D38): a GM who closed the tab finds it on the sheet. Only if the
    # sheet still names this run, so a redraft replaces it cleanly — and in the
    # same commit that marks the run ready, because the sheet stops polling
    # once it reads the run as ready (#732).
    from app.services import prep_service

    if row.tool_id == prep_service.PLAN_TOOL_ID:
        await prep_service.land_plan(
            db,
            row.id,
            output=result.output,
            token_usage=result.token_usage,
            drafted_at=started_at,
        )
        return

    await generation_result_service.mark_ready(
        db, result_id, output=result.output, token_usage=result.token_usage
    )


@celery_app.task(
    name="app.tasks.reminder_tasks.propose_lore_relationships",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def propose_lore_relationships(self, campaign_id: str) -> None:
    """Propose lore relationships among a campaign's approved lore entries.

    Scheduled (debounced) by lore_service.schedule_relationship_proposals on
    proposal approval, not by pipeline generation — the task only considers
    entries with proposed_by_bot == False, and generation-time firing ran over
    a set that structurally excluded everything just produced (#286).

    The work is campaign-scoped: it reasons over every approved entry in the
    campaign, not entries tied to one session (#289). A hand-written entry
    with no linked_session_id is just as eligible as one that came out of a
    transcript.
    """
    import asyncio

    asyncio.run(_propose_lore_relationships_async(campaign_id))


@llm_task(
    task_name="propose_lore_relationships",
    subject="campaign",
    feature="wiki.relationships",
    llm=LlmPolicy.SKIP,
)
async def _propose_lore_relationships_async(db, campaign_id, llm) -> None:
    import uuid as _uuid

    from app.services import lore_service, wiki_audience
    from app.services.relationship_service import create_bot_relationship_proposals
    from app.models.lore_entry import LoreEntry
    from sqlalchemy import select

    # Policy 3 (skip, with a warning) — suggestions are enrichment on top of
    # already-approved lore; absent an LLM the wiki is simply unlinked.
    llm_cfg = await llm()

    # Load all approved lore entries for the campaign.
    entries = list(
        (
            await db.execute(
                select(LoreEntry).where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.proposed_by_bot == False,  # noqa: E712
                    LoreEntry.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )

    if len(entries) < 2:
        logger.info(
            "propose_lore_relationships: campaign %s — fewer than 2 entries, skipping",
            campaign_id,
        )
        return

    # Entries approved during the debounce window. Campaign scoping removed
    # the single triggering session and with it the "[appeared this
    # session]" steer, which mattered: without one, a mature wiki is a flat
    # list with no reason to prefer any pair. Approval is the trigger, so
    # what was just approved is a better focus than the session ever was —
    # and it works for an NPC a GM typed in by hand, which the old flag
    # could not serve at all (#289).
    focus_ids = await lore_service.collect_relationship_focus(campaign_id)
    focused = [e for e in entries if e.id in focus_ids]
    if focused:
        logger.info(
            "propose_lore_relationships: campaign %s — %d of %d entries "
            "newly approved, prioritising pairs involving them",
            campaign_id,
            len(focused),
            len(entries),
        )

    entry_lines = [
        # An unidentified item by the name the table knows it by (#993).
        f"ID: {e.id}\nType: {e.entry_type.value}\nTitle: {wiki_audience.table_title(e)}"
        + (" [newly approved]" if e.id in focus_ids else "")
        for e in entries
    ]

    prompt = (
        f"Campaign: {campaign_id}\n\n"
        "The following are wiki entries for a tabletop RPG campaign.\n\n"
        + "\n\n".join(entry_lines)
        + (
            "\n\nEntries marked [newly approved] have just been added to the "
            "wiki. Prioritise pairs where at least one entry is newly approved."
            if focused
            else ""
        )
        + "\n\nPropose directed relationships between these entries where a real narrative "
        "connection exists (e.g. membership, location, ownership, alliance, opposition). "
        "Do not invent connections not implied by the entry types and titles.\n\n"
        "Return at most 12 high-signal relationship proposals. "
        "Return JSON only:\n"
        '{"proposals": [{"from_entry_id": "<uuid>", "to_entry_id": "<uuid>", '
        '"relation_label": "short label", "inverse_label": "optional inverse label or null"}]}'
    )

    from app.services.llm_service import generate_structured_text, extract_json_object

    try:
        async with usage_service.recorded(campaign_id, "wiki.relationships", llm_cfg):
            raw = await generate_structured_text(
                prompt,
                llm_cfg,
            )
        payload = extract_json_object(raw)
    except Exception as exc:
        logger.error(
            "propose_lore_relationships: LLM call failed for campaign %s: %s",
            campaign_id,
            exc,
        )
        return

    raw_proposals = payload.get("proposals")
    if not isinstance(raw_proposals, list):
        logger.warning(
            "propose_lore_relationships: campaign %s — no proposals array in response",
            campaign_id,
        )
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
            valid_proposals.append(
                {
                    "from_entry_id": _uuid.UUID(from_id),
                    "to_entry_id": _uuid.UUID(to_id),
                    "relation_label": label,
                    "inverse_label": inverse,
                }
            )
        except ValueError:
            continue

    created = await create_bot_relationship_proposals(
        db,
        campaign_id=campaign_id,
        # relationship_service never persists session_id (LoreRelationship
        # has no such column, and the parameter is otherwise unused) — this
        # pass is now campaign-scoped and does not have a single triggering
        # session to attribute it to. See #289.
        session_id=None,
        proposals=valid_proposals,
    )
    logger.info(
        "propose_lore_relationships: campaign %s — %d relationship proposals created",
        campaign_id,
        len(created),
    )


@celery_app.task(
    name="app.tasks.reminder_tasks.update_campaign_storyline",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def update_campaign_storyline(
    self, session_id: str, full_regenerate: bool = False, append: bool = False
) -> None:
    """Write the campaign story again from the session summaries.

    Runs by itself when a session has a new summary, and leaves a story a GM
    has edited alone. ``full_regenerate`` ("Rewrite it all") replaces that one
    too. ``append`` ("Add a chapter") adds the missing chapters after it (D406).
    """
    import asyncio

    try:
        asyncio.run(
            _update_campaign_storyline_async(
                session_id, full_regenerate=full_regenerate, append=append
            )
        )
    except Exception as exc:
        # #380 — the body marks its own running/skipped/succeeded transitions;
        # this catches everything that escapes it (including a retry giving up)
        # so a crashed rebuild is distinguishable from one that never started.
        pst.mark_sync(
            session_id,
            pst.CAMPAIGN_STORYLINE,
            pst.FAILED,
            type(exc).__name__,
        )
        raise


_CHAPTER_BREAK = "\n\n---\n\n"
_CHAPTER_NUMBER = re.compile(r"^Chapter\s+(\d+)\s*[—–-]", re.IGNORECASE | re.MULTILINE)


def _story_chapter(number: int, s: Session) -> str:
    return f"Chapter {number} — {display_title(s)}\n\n{s.summary or ''}"


def _not_in_the_story(storyline, sessions: list[Session]) -> list[Session]:
    """The sessions played after the last one *storyline* covers, in order.

    A story with no such session was written by hand from the start, so only
    the newest session is new to it. A summary that is already in the text word
    for word is left out: stories written before D406 can name an earlier
    session than the last one they hold.
    """
    ids = [s.id for s in sessions]
    if storyline.last_updated_session_id in ids:
        later = sessions[ids.index(storyline.last_updated_session_id) + 1 :]
    else:
        later = sessions[-1:]
    body = storyline.body or ""
    return [s for s in later if s.summary.strip() not in body]


def _with_chapters(body: str, sessions: list[Session]) -> str:
    """*body* as it is, then one chapter for each of *sessions*."""
    last = max((int(n) for n in _CHAPTER_NUMBER.findall(body)), default=0)
    added = [_story_chapter(last + i, s) for i, s in enumerate(sessions, start=1)]
    return _CHAPTER_BREAK.join([body.rstrip(), *added] if body.strip() else added)


@task_body(task_name="update_campaign_storyline", subject="session", loads=Session)
async def _update_campaign_storyline_async(
    db, session, *, full_regenerate: bool = False, append: bool = False
) -> None:
    from datetime import datetime, timezone

    from sqlalchemy import select
    from app.models.session import SessionStatus
    from app.models.campaign_storyline import CampaignStoryline

    campaign_id = session.campaign_id
    await pst.mark(db, session.id, pst.CAMPAIGN_STORYLINE, pst.RUNNING)

    # All summarised sessions for this campaign in chronological order.
    # Include confirmed — process_audio fires before auto_complete_sessions.
    completed_sessions = list(
        (
            await db.execute(
                select(Session)
                .where(
                    Session.campaign_id == campaign_id,
                    Session.status.in_(
                        [SessionStatus.completed, SessionStatus.confirmed]
                    ),
                    Session.summary.isnot(None),
                )
                .order_by(
                    Session.confirmed_time.nulls_last(),
                    Session.created_at,
                )
            )
        )
        .scalars()
        .all()
    )

    if not completed_sessions:
        logger.info(
            "update_campaign_storyline: no summarised sessions for campaign %s",
            campaign_id,
        )
        await pst.mark(
            db,
            session.id,
            pst.CAMPAIGN_STORYLINE,
            pst.SKIPPED,
            "No session in this campaign has a summary yet.",
        )
        return

    # Locked, so a GM's save lands before this or after it, never underneath.
    storyline = await db.scalar(
        select(CampaignStoryline)
        .where(CampaignStoryline.campaign_id == campaign_id)
        .with_for_update()
    )
    if storyline is None:
        storyline = CampaignStoryline(campaign_id=campaign_id)
        db.add(storyline)
        await db.flush()

    # #400 — a hand-written storyline is not ours to rebuild. This task fires
    # on every transcription, every summary edit and every canonical-name pick,
    # for any session in the campaign; before this check it overwrote the body
    # unconditionally, and there is no history table to recover from. An hour
    # of a GM's writing was one recorded session away from being gone.
    #
    # The explicit regenerate (full_regenerate=True) is the GM saying "rebuild
    # it anyway", so it proceeds and clears the mark. "Add a chapter" keeps
    # every word of theirs and writes after it (D406).
    edited = storyline.manually_edited_at is not None and not full_regenerate
    if edited and not append:
        logger.info(
            "update_campaign_storyline: campaign %s was hand-edited at %s — "
            "leaving it alone (regenerate explicitly to rebuild)",
            campaign_id,
            storyline.manually_edited_at,
        )
        await pst.mark(
            db,
            session.id,
            pst.CAMPAIGN_STORYLINE,
            pst.SKIPPED,
            "The storyline was edited by hand — regenerate it explicitly to "
            "rebuild.",
        )
        return

    if edited:
        # Still the GM's story, so the mark stays.
        storyline.body = _with_chapters(
            storyline.body or "", _not_in_the_story(storyline, completed_sessions)
        )
    else:
        storyline.body = _CHAPTER_BREAK.join(
            _story_chapter(i, s) for i, s in enumerate(completed_sessions, start=1)
        )
        storyline.manually_edited_at = None
    # The last session the story covers, not the one whose summary changed.
    storyline.last_updated_session_id = completed_sessions[-1].id
    storyline.generated_at = datetime.now(timezone.utc)
    await db.commit()
    await pst.mark(db, session.id, pst.CAMPAIGN_STORYLINE, pst.SUCCEEDED)
    logger.info(
        "update_campaign_storyline: campaign %s updated (%d chapters)",
        campaign_id,
        len(completed_sessions),
    )


# ── Campaign journal auto-entry (retired, D98) ────────────────────────────────


@celery_app.task(
    name="app.tasks.reminder_tasks.generate_journal_entry",
    bind=True,
)
def generate_journal_entry(self, session_id: str) -> None:
    """Retired (D98): does nothing, and records nothing.

    It wrote a short public note from each approved summary under the GM's
    name. The journal it fed is gone (D47), and under D97 that note would read
    as a table note "last changed by Dana" that Dana never wrote — so it
    stopped. The summary fan-out no longer queues it; the entries already
    written became ordinary table notes in the upgrade.

    Kept registered so a message already on the broker when the upgrade lands
    is acknowledged rather than refused as an unknown task. A session's old
    ``journal_entry`` status in ``post_session_tasks`` is left as it was.
    """
    logger.info(
        "generate_journal_entry: retired (D98), nothing written for session %s",
        session_id,
    )


# ── Next-session title suggestions (#23) ──────────────────────────────────────

_SESSION_TITLE_SUGGESTION_COUNT = 3
# How many recent completed sessions' summaries feed the "campaign so far"
# context, and how much of each summary to keep — bounds prompt size.
_SESSION_TITLE_RECENT_SESSIONS = 3
_SESSION_TITLE_SUMMARY_WORD_CAP = 400
# The storyline is every chapter concatenated, so it has no natural ceiling.
# ~4000 chars is a generous slice of campaign arc for the purpose of naming one
# session, and keeps this prompt roughly the size the rest of it assumes.
_SESSION_TITLE_STORYLINE_CHARS = 4000


@celery_app.task(
    name="app.tasks.reminder_tasks.generate_session_title_suggestions",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def generate_session_title_suggestions(
    self, campaign_id: str, session_id: str | None = None
) -> None:
    """Pre-generate thematic next-session title suggestions for a campaign.

    Triggered automatically after a GM approves a session transcript
    (approve_audio), and can also be triggered manually via
    POST /campaigns/{id}/session-title-suggestions/generate. Stores the
    result on the campaign so the session-create form can read it instantly
    (GET /campaigns/{id}/session-title-suggestions) with no LLM wait.

    No-ops silently if the LLM is not configured. Safe to call at any time —
    idempotent in the sense that it always replaces the stored suggestion set
    with the latest generation attempt.

    ``session_id`` is optional and carries no work: it names the session whose
    summary triggered this run, so the run can report its status there (#380).
    The manual "regenerate" endpoint omits it — a GM who just pressed the
    button is already watching the result, and there is no session the run
    belongs to.
    """
    import asyncio

    try:
        asyncio.run(
            _generate_session_title_suggestions_async(
                campaign_id, session_id=session_id
            )
        )
    except Exception as exc:
        if session_id:
            pst.mark_sync(
                session_id,
                pst.TITLE_SUGGESTIONS,
                pst.FAILED,
                type(exc).__name__,
            )
        raise


@llm_task(
    task_name="generate_session_title_suggestions",
    subject="campaign",
    loads=Campaign,
    feature="session.titles",
    llm=LlmPolicy.SKIP,
    # Logged at INFO rather than the SKIP default of WARNING — this task
    # fires on a schedule, not on user action, so an install with no LLM
    # configured would otherwise warn forever instead of just once per run.
    skip_level=logging.INFO,
)
async def _generate_session_title_suggestions_async(
    db, campaign, llm, *, session_id: str | None = None
) -> None:
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.models.campaign_storyline import CampaignStoryline
    from app.models.session import SessionStatus

    async def _mark(status: str, detail: str | None = None) -> None:
        """No-op when this run has no session to report against (#380)."""
        if session_id:
            await pst.mark(db, session_id, pst.TITLE_SUGGESTIONS, status, detail)

    await _mark(pst.RUNNING)

    # Policy 3 (skip, with a warning) — suggestions are a convenience; the
    # GM can always title a session by hand. See settings_service's module
    # docstring.
    #
    # Re-raised, never swallowed: llm_task catches its own sentinel here to
    # apply the SKIP policy.
    try:
        llm_cfg = await llm()
    except Exception as exc:
        await _mark(
            pst.SKIPPED,
            str(exc)
            if isinstance(exc, (policy.AddonRefused, policy.AddonUnavailable))
            else "No LLM endpoint is set. An admin sets one in Admin → AI models.",
        )
        raise

    # Bounded "campaign so far" context: identity, the living storyline
    # (if any), and the last few completed sessions' summaries — each
    # truncated so the prompt stays well within context limits.
    context_parts = [f"Campaign: {campaign.name}"]
    if campaign.game_system:
        context_parts.append(f"System: {campaign.game_system}")
    if campaign.description:
        context_parts.append(f"Description: {campaign.description}")

    storyline = await db.scalar(
        select(CampaignStoryline).where(CampaignStoryline.campaign_id == campaign.id)
    )
    if storyline is not None and storyline.body:
        # The storyline is the concatenation of every session's chapter, so
        # it grows without limit — roughly 35k tokens by session 50, in a
        # prompt whose comment claimed everything here was truncated (#340).
        # Middle-out, because for a *next session* title the most recent
        # chapters matter most and the opening establishes the premise.
        from app.services.llm_service import truncate_keeping_ends

        context_parts.append(
            "Campaign storyline so far:\n"
            + truncate_keeping_ends(storyline.body, _SESSION_TITLE_STORYLINE_CHARS)
        )

    recent_sessions = list(
        (
            await db.execute(
                select(Session)
                .where(
                    Session.campaign_id == campaign.id,
                    # Include confirmed — process_audio fires before
                    # auto_complete_sessions, so a just-summarised session
                    # is often still 'confirmed' rather than 'completed'.
                    Session.status.in_(
                        [SessionStatus.completed, SessionStatus.confirmed]
                    ),
                    Session.summary.isnot(None),
                )
                .order_by(
                    Session.confirmed_time.desc().nulls_last(),
                    Session.created_at.desc(),
                )
                .limit(_SESSION_TITLE_RECENT_SESSIONS)
            )
        )
        .scalars()
        .all()
    )
    for s in recent_sessions:
        words = (s.summary or "").split()
        excerpt = " ".join(words[:_SESSION_TITLE_SUMMARY_WORD_CAP])
        title = display_title(s)
        context_parts.append(f"Recent session — {title}:\n{excerpt}")

    context = "\n\n".join(context_parts)

    try:
        from app.services import pronoun_context
        from app.services.lore_writer import generate_session_titles

        # The characters', and the wiki's people the context names (#1378).
        # No player is in this text, so none is listed. Never raises.
        title_pronouns = await pronoun_context.notes(
            db,
            campaign.id,
            players=False,
            world_text=context,
            context=f"title suggestions campaign={campaign.id}",
        )
        async with usage_service.recorded(campaign.id, "session.titles", llm_cfg):
            suggestions = await generate_session_titles(
                context,
                llm_cfg,
                count=_SESSION_TITLE_SUGGESTION_COUNT,
                pronoun_notes=title_pronouns,
            )
    except Exception as exc:
        # Return early without writing anything on failure — a transient
        # LLM timeout must not overwrite a previously-good suggestion set
        # (or its generated_at) with an empty one.
        logger.error(
            "generate_session_title_suggestions: generation failed for "
            "campaign %s: %s",
            campaign.id,
            type(exc).__name__,
        )
        await _mark(pst.FAILED, f"The AI call failed: {type(exc).__name__}")
        return

    campaign.next_session_title_suggestions = suggestions
    campaign.next_session_title_suggestions_generated_at = datetime.now(timezone.utc)
    await db.commit()
    await _mark(pst.SUCCEEDED)
    logger.info(
        "generate_session_title_suggestions: campaign %s — %d suggestions " "generated",
        campaign.id,
        len(suggestions),
    )


# ── Startup backfill (retired, D98) ───────────────────────────────────────────


@celery_app.task(name="app.tasks.reminder_tasks.backfill_journal_entries")
def backfill_journal_entries() -> None:
    """Retired with the journal entry (D98): does nothing.

    It queued ``generate_journal_entry`` for every summarised session without
    a public note. Kept registered so a message already on the broker is
    acknowledged rather than refused as an unknown task.
    """
    logger.info("backfill_journal_entries: retired (D98), nothing to do")
