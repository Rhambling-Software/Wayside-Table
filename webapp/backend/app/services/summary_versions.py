"""Summary versions: every text ``sessions.summary`` has held (IS-379, D51).

``sessions.summary`` stays canonical — every reader uses it, and nothing about
players or the bot changes. What changes is that no write to it is lost any
more. Each writer calls :func:`record` in the same transaction as the write:

* ``process_audio``'s success path — ``pipeline``, with the run;
* the recompose task — ``rewrite``, with the run and how many corrections;
* ``restore-previous-summary`` — ``put_back``, from the version it restores;
* ``PATCH /sessions/{id}`` — ``gm_edit``, only when the text really changed;
* a campaign import — every version the file carries, and ``import`` for a
  summary they do not end on (Q286, #1491).

The migration wrote ``legacy`` rows for everything that existed before.

The versions are left alone by a member's erasure (D94, #797), exactly as the
summaries themselves are.

The generic half — ordering, "showing", put-back's no-op rule, the response
helpers — is :mod:`app.services.text_versions`, which the table note's history
is to reuse.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session import Session
from app.models.session_summary_version import SessionSummaryVersion
from app.services import text_versions


def record(
    db: AsyncSession,
    session: Session,
    *,
    source: str,
    text: str | None = None,
    created_by_id: uuid.UUID | None = None,
    run_id: uuid.UUID | None = None,
    correction_count: int | None = None,
    restored_from_id: uuid.UUID | None = None,
    created_at: datetime | None = None,
) -> SessionSummaryVersion:
    """Append the version *session* is about to show, in the caller's transaction.

    *text* defaults to ``session.summary``, so a writer calls this straight
    after assigning it. *created_at* is for an import carrying a version's own
    date (Q286); everything else takes the server's clock.
    """
    columns = {"created_at": created_at} if created_at is not None else {}
    return text_versions.record(
        db,
        SessionSummaryVersion,
        parent_id=session.id,
        text=session.summary if text is None else text,
        source=source,
        created_by_id=created_by_id,
        restored_from_id=restored_from_id,
        run_id=run_id,
        correction_count=correction_count,
        **columns,
    )


async def list_for_session(
    db: AsyncSession, session_id: uuid.UUID
) -> list[SessionSummaryVersion]:
    return await text_versions.list_versions(db, SessionSummaryVersion, session_id)


async def get_for_session(
    db: AsyncSession, session_id: uuid.UUID, version_id: uuid.UUID
) -> SessionSummaryVersion | None:
    return await text_versions.get_version(
        db, SessionSummaryVersion, session_id, version_id
    )


async def showing(
    db: AsyncSession, session_id: uuid.UUID
) -> SessionSummaryVersion | None:
    return await text_versions.showing(db, SessionSummaryVersion, session_id)


async def put_back(
    db: AsyncSession,
    session: Session,
    version_id: uuid.UUID,
    *,
    actor_id: uuid.UUID | None,
) -> text_versions.PutBack | None:
    """Show *version_id* again: the summary, a ``put_back`` row, the follow-ups.

    None when the version is not this session's. A version that already reads
    as the summary does is a no-op that writes nothing and fires nothing. The
    in-flight and concurrency checks are the router's, made before this runs.

    The follow-ups are exactly a hand edit's (``announce_summary_changed``,
    ``first_time=False``): the storyline, journal and title suggestions follow
    the new text, and stale wiki suggestions are cleared.
    """
    from app.services.summary_recompose_service import announce_summary_changed

    result = await text_versions.put_back(
        db,
        SessionSummaryVersion,
        parent_id=session.id,
        version_id=version_id,
        current_text=session.summary,
        created_by_id=actor_id,
    )
    if result is None or result.written is None:
        return result
    session.summary = result.version.text
    # The #403 concurrency token, from the wall clock as every other summary
    # writer stamps it.
    session.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await announce_summary_changed(db, session)
    return result


async def version_restored_by(
    db: AsyncSession, session_id: uuid.UUID, text: str, *, before: datetime
) -> SessionSummaryVersion | None:
    """The newest version with *text* made no later than *before*.

    ``restore-previous-summary`` puts back a run's ``previous_summary``; this
    finds the version that text was, so the ``put_back`` row can say which one
    it copied. None when there is none — a history begun after that text was
    written, say.
    """
    return await db.scalar(
        select(SessionSummaryVersion)
        .where(
            SessionSummaryVersion.session_id == session_id,
            SessionSummaryVersion.text == text,
            SessionSummaryVersion.created_at <= before,
        )
        .order_by(
            SessionSummaryVersion.created_at.desc(), SessionSummaryVersion.id.desc()
        )
        .limit(1)
    )
