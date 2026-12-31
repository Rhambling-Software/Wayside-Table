"""What failed or is stuck, and what an administrator can do about it (#1396).

It names a campaign, its owner and a session's number, and never a title or
anything people wrote: an administrator sees no content here (D426). Every
action is in the audit log and is told to the campaign's GMs.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import HTTPException, status as http_status
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.generation_result import (
    GENERATION_STATUS_FAILED,
    GENERATION_STATUS_READY,
    GenerationResult,
)
from app.models.lore_entry import LoreEntry
from app.models.lore_entry_draft import LoreDraftStatus, LoreEntryDraft
from app.models.map import Map
from app.models.notification import NotificationKind
from app.models.session import AudioProcessingStatus, LoreGenerationStatus, Session
from app.models.user import User
from app.services import (
    ai_use,
    post_session_tasks,
    recording_runs,
    reprocess_service,
    suggestion_run,
    summary_recompose_service as recompose,
)
from app.services.session_label import session_name

SHOWN_FOR = timedelta(days=30)

Kind = Literal[
    "recording",
    "summary",
    "wiki_suggestions",
    "wiki_draft",
    "prep",
    "map",
    "story",
    "titles",
    "recap_email",
]
Act = Literal["stop", "process", "summary", "wiki_suggestions"]

NO_ANSWER_ASR = "The transcriber didn’t answer."
NO_ANSWER_LLM = "The AI service didn’t answer."
SEE_THE_LOG = "The server’s log says why."


class Problem(BaseModel):
    kind: Kind
    stuck: bool = False
    campaign_id: uuid.UUID
    campaign_name: str
    owner_name: str | None
    session_id: uuid.UUID | None = None
    session_number: int | None = None
    #: A sentence. None when nothing more is known.
    reason: str | None = None
    since: datetime
    actions: list[Act] = []
    #: ``process``: only the summary is left to write.
    summary_only: bool = False
    #: ``process``: there is a transcript or a summary that a new one replaces.
    replaces: bool = False
    #: What a GM has to do, when an administrator can't.
    for_gm: Literal["upload", "retry"] | None = None


# ── Reasons ──────────────────────────────────────────────────────────────────

_NO_ANSWER = re.compile(
    r"connect|timed? ?out|didn.t answer|disconnected|name or service|unreachable"
    r"|temporary failure|broken pipe|reset by peer",
    re.IGNORECASE,
)
#: Written as a sentence, by the app or by a service. Anything else is an
#: exception's own text, which can quote what it choked on.
_SENTENCE = re.compile(r"[A-Z][^\n{}<>]{5,300}[.!?]")
#: Two of the app's own name the people in the recording, for its GMs.
_WITHOUT_NAMES = {
    "Transcription returned nothing for ": (
        "Someone spoke in this recording, and the transcript has nothing they said."
    ),
    "Track for ": "Someone's part of this recording is shorter than the recording.",
}
#: Something quoted, but not an apostrophe.
_QUOTED = re.compile(r"(?<!\w)'[^']+'(?!\w)|\"[^\"]+\"|[“‘][^”’]+[”’]")


def reason(stored: str | None, silent: str | None = None) -> str | None:
    """What went wrong, for someone who isn't in the campaign. *silent* is what
    to say when a service didn't answer."""
    text = (stored or "").strip()
    if silent and (not text or _NO_ANSWER.search(text)):
        return silent
    if not text:
        return None
    for start, instead in _WITHOUT_NAMES.items():
        if text.startswith(start):
            return instead
    fit = _SENTENCE.fullmatch(text) and not _QUOTED.search(text)
    return text if fit else SEE_THE_LOG


# ── The list ─────────────────────────────────────────────────────────────────


async def problems(db: AsyncSession, now: datetime | None = None) -> list[Problem]:
    """Newest first. A problem is left out once the job has worked."""
    now = now or datetime.now(timezone.utc)
    found: list[Problem] = []
    for read in (_sessions, _drafts, _prep, _maps):
        async for problem in read(db, now):
            if problem.stuck or problem.since >= now - SHOWN_FOR:
                found.append(problem)
    return sorted(found, key=lambda problem: problem.since, reverse=True)


def _with_campaign(*what):
    return (
        select(*what, Campaign, User)
        .join(User, User.id == Campaign.owner_id)
        .where(Campaign.deleted_at.is_(None))
    )


def _of(campaign: Campaign, owner: User) -> dict:
    return {
        "campaign_id": campaign.id,
        "campaign_name": campaign.name,
        "owner_name": owner.effective_display_name,
    }


async def _sessions(db: AsyncSession, now: datetime) -> AsyncIterator[Problem]:
    failed_task = [
        Session.post_session_tasks[key]["status"].as_string()
        == post_session_tasks.FAILED
        for key in _TASKS
    ]
    rows = await db.execute(
        _with_campaign(Session)
        .join(Session, Session.campaign_id == Campaign.id)
        .where(
            or_(
                Session.audio_processing_status.in_(
                    [AudioProcessingStatus.processing, AudioProcessingStatus.failed]
                ),
                Session.lore_generation_status.in_(
                    [
                        *suggestion_run.LORE_GENERATION_IN_PROGRESS,
                        LoreGenerationStatus.failed,
                    ]
                ),
                Session.summary_recompose_status.in_(
                    [recompose.STATUS_PENDING, recompose.STATUS_FAILED]
                ),
                *failed_task,
            )
        )
    )
    for session, campaign, owner in rows:
        about = {
            **_of(campaign, owner),
            "session_id": session.id,
            "session_number": session.number,
        }
        for problem in (
            await _recording(db, session, about, now),
            _new_summary(session, about, now),
            _suggestions(session, about, now),
        ):
            if problem is not None:
                yield problem
        for key, kind in _TASKS.items():
            entry = (session.post_session_tasks or {}).get(key) or {}
            if entry.get("status") == post_session_tasks.FAILED:
                yield Problem(
                    kind=kind,
                    reason=reason(entry.get("error")),
                    since=datetime.fromisoformat(entry["at"]),
                    **about,
                )


_TASKS: dict[str, Kind] = {
    post_session_tasks.CAMPAIGN_STORYLINE: "story",
    post_session_tasks.TITLE_SUGGESTIONS: "titles",
    post_session_tasks.RECAP_EMAIL: "recap_email",
}


async def _recording(
    db: AsyncSession, session: Session, about: dict, now: datetime
) -> Problem | None:
    from app.tasks.recording_tasks import transcript_saved_by_run

    stuck = recording_runs.is_stuck(session, now)
    if not stuck and session.audio_processing_status != AudioProcessingStatus.failed:
        return None
    if session.recording_source == "room":
        summary_only = session.transcript_updated_at is not None
    else:
        summary_only = await transcript_saved_by_run(db, session)
    can = (
        session.audio_file_path
        and session.content_approved_at is None
        and session.transcript_trashed_at is None
    )
    if not can and not stuck:
        return None  # there is nothing left to do about it
    return Problem(
        kind="recording",
        stuck=stuck,
        reason=None
        if stuck
        else reason(
            session.audio_processing_error,
            NO_ANSWER_LLM if summary_only else NO_ANSWER_ASR,
        ),
        since=recording_runs.last_moved(session),
        actions=[*(["stop"] if stuck else []), *(["process"] if can else [])],
        summary_only=summary_only,
        replaces=bool(session.summary if summary_only else session.transcript),
        **about,
    )


def _new_summary(session: Session, about: dict, now: datetime) -> Problem | None:
    since = session.summary_recompose_requested_at
    stuck = (
        session.summary_recompose_status == recompose.STATUS_PENDING
        and since is not None
        and now - since >= recording_runs.STUCK_AFTER
    )
    if since is None or not (
        stuck or session.summary_recompose_status == recompose.STATUS_FAILED
    ):
        return None
    can = reprocess_service.summary_refusal(session) is None
    return Problem(
        kind="summary",
        stuck=stuck,
        reason=None
        if stuck
        else reason(session.summary_recompose_error, NO_ANSWER_LLM),
        since=since,
        actions=["summary"] if can else [],
        for_gm=None if can else "retry",
        **about,
    )


def _suggestions(session: Session, about: dict, now: datetime) -> Problem | None:
    since = session.lore_generation_progress_at or session.updated_at
    stuck = (
        session.lore_generation_status in suggestion_run.LORE_GENERATION_IN_PROGRESS
        and now - since >= recording_runs.STUCK_AFTER
    )
    if not stuck and session.lore_generation_status != LoreGenerationStatus.failed:
        return None
    return Problem(
        kind="wiki_suggestions",
        stuck=stuck,
        reason=None if stuck else reason(session.lore_generation_error, NO_ANSWER_LLM),
        since=since,
        actions=["wiki_suggestions"],
        **about,
    )


async def _drafts(db: AsyncSession, now: datetime) -> AsyncIterator[Problem]:
    rows = await db.execute(
        _with_campaign(LoreEntryDraft)
        .join(LoreEntry, LoreEntry.campaign_id == Campaign.id)
        .join(LoreEntryDraft, LoreEntryDraft.lore_entry_id == LoreEntry.id)
        .where(
            LoreEntry.deleted_at.is_(None),
            or_(
                LoreEntryDraft.status == LoreDraftStatus.failed,
                (LoreEntryDraft.status == LoreDraftStatus.generating)
                & (LoreEntryDraft.updated_at <= now - recording_runs.STUCK_AFTER),
            ),
        )
    )
    for draft, campaign, owner in rows:
        stuck = draft.status == LoreDraftStatus.generating
        yield Problem(
            kind="wiki_draft",
            stuck=stuck,
            reason=None if stuck else reason(draft.last_error, NO_ANSWER_LLM),
            since=draft.updated_at,
            for_gm="retry",
            **_of(campaign, owner),
        )


async def _prep(db: AsyncSession, now: datetime) -> AsyncIterator[Problem]:
    """The last try with each tool of each campaign, if it failed."""
    later = GenerationResult.__table__.alias("later")
    worked_since = (
        select(later.c.id)
        .where(
            later.c.campaign_id == GenerationResult.campaign_id,
            later.c.tool_id == GenerationResult.tool_id,
            later.c.created_at > GenerationResult.created_at,
            later.c.status.in_([GENERATION_STATUS_READY, GENERATION_STATUS_FAILED]),
        )
        .exists()
    )
    rows = await db.execute(
        _with_campaign(GenerationResult)
        .join(GenerationResult, GenerationResult.campaign_id == Campaign.id)
        .where(
            GenerationResult.status == GENERATION_STATUS_FAILED,
            GenerationResult.deleted_at.is_(None),
            GenerationResult.created_at >= now - SHOWN_FOR,
            ~worked_since,
        )
    )
    for result, campaign, owner in rows:
        yield Problem(
            kind="prep",
            reason=reason(result.error, NO_ANSWER_LLM),
            since=result.created_at,
            for_gm="retry",
            **_of(campaign, owner),
        )


async def _maps(db: AsyncSession, now: datetime) -> AsyncIterator[Problem]:
    since = func.coalesce(Map.tiles_status_at, Map.created_at)
    rows = await db.execute(
        _with_campaign(Map, since)
        .join(Map, Map.campaign_id == Campaign.id)
        .where(Map.tiles_status == "failed", Map.deleted_at.is_(None))
    )
    for map_, at, campaign, owner in rows:
        yield Problem(
            kind="map",
            reason=reason(map_.tiles_failure_reason),
            since=at,
            for_gm="upload",
            **_of(campaign, owner),
        )


# ── What an administrator can do ─────────────────────────────────────────────

_EVENTS = {
    NotificationKind.admin_processing_again: "admin.audio.reprocess_queued",
    NotificationKind.admin_new_summary: "admin.audio.summary_queued",
    NotificationKind.admin_stopped_processing: "admin.audio.stopped",
    NotificationKind.admin_wiki_suggestions: "admin.audio.suggestions_queued",
}


def _entry(kind: NotificationKind, session: Session) -> dict:
    from app.services.notification_service import ADMIN_DID

    return {
        "event": _EVENTS[kind],
        "description": f"{ADMIN_DID[kind]} · {session_name(session)}",
    }


async def _tell(
    db: AsyncSession, session: Session, kind: NotificationKind, admin: User
) -> None:
    from app.services import notification_service

    await notification_service.notify_campaign(
        db,
        kind=kind,
        campaign_id=session.campaign_id,
        subject_type="session",
        subject_id=session.id,
        gm_only=True,
        actor_id=admin.id,
    )
    await db.commit()


async def _or_conflict(work: Awaitable[None]) -> None:
    try:
        await work
    except ValueError as exc:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc


async def process_again(
    db: AsyncSession, session: Session, admin: User, *, enqueue: Callable
) -> None:
    """Whatever state it is in: one that worked, one that failed (which goes on
    from where it got to), and one that is stuck."""
    from app.services import audit_service

    kind = NotificationKind.admin_processing_again
    entry = _entry(kind, session)
    if recording_runs.is_stuck(session):
        session.audio_processing_status = AudioProcessingStatus.failed
        session.audio_processing_error = reprocess_service.STOPPED
    with ai_use.for_administrator():
        if session.audio_processing_status == AudioProcessingStatus.failed:

            async def audit() -> None:
                await audit_service.log_event(
                    db,
                    **entry,
                    actor_id=admin.id,
                    target_type="session",
                    target_id=str(session.id),
                    campaign_id=session.campaign_id,
                )

            await reprocess_service.retry(
                db, session, enqueue=enqueue, actor_id=admin.id, before_commit=audit
            )
        else:
            await _or_conflict(
                reprocess_service.start(db, session, actor_id=admin.id, **entry)
            )
    await _tell(db, session, kind, admin)


async def new_summary(db: AsyncSession, session: Session, admin: User) -> None:
    kind = NotificationKind.admin_new_summary
    with ai_use.for_administrator():
        await _or_conflict(
            reprocess_service.start(
                db,
                session,
                actor_id=admin.id,
                summary_only=True,
                **_entry(kind, session),
            )
        )
    await _tell(db, session, kind, admin)


async def stop_processing(db: AsyncSession, session: Session, admin: User) -> None:
    kind = NotificationKind.admin_stopped_processing
    await _or_conflict(
        reprocess_service.stop(db, session, actor_id=admin.id, **_entry(kind, session))
    )
    await _tell(db, session, kind, admin)


async def suggest_again(
    db: AsyncSession, session: Session, admin: User, *, enqueue: Callable
) -> None:
    from app.services import audit_service

    kind = NotificationKind.admin_wiki_suggestions
    with ai_use.for_administrator():
        await suggestion_run.start(db, session, enqueue=enqueue, actor=admin)
    await audit_service.log_event(
        db,
        **_entry(kind, session),
        actor_id=admin.id,
        target_type="session",
        target_id=str(session.id),
        campaign_id=session.campaign_id,
    )
    await _tell(db, session, kind, admin)
