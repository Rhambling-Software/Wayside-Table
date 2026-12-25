"""Transcript versions: the last texts ``sessions.transcript`` has held (#1491).

``sessions.transcript`` stays canonical; this is its recent history, kept the
way :mod:`app.services.summary_versions` keeps the summary's, with two
differences:

* **Only the last five are kept** (Q285, :data:`KEEP_VERSIONS`). Every
  :func:`record` prunes the oldest beyond that, in the same transaction.
* **Erasure reaches them** (D94, #118). :func:`scrub` redacts a member's lines
  from every stored version, or putting one back would undo the erasure.

Every writer of ``sessions.transcript`` calls :func:`record` in the same
transaction as the write:

* ``process_audio``'s success path (first run, retry and Process again) —
  ``pipeline``;
* ``PATCH /sessions/{id}`` — ``gm_edit``, only when the text really changed;
* :func:`put_back` — ``put_back``;
* a member's erasure — ``erasure``, after every version is scrubbed;
* a campaign import — ``import``, or each version the file carries.

Retention removes the rows with the transcript (:func:`delete_all`). Taking a
transcript out of the bin writes no version: the text is the one it held.
``tests/test_transcript_versions.py`` fails if a new write path skips this.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session import Session
from app.models.session_transcript_version import (
    KEEP_VERSIONS,
    SOURCE_PIPELINE,
    SessionTranscriptVersion,
)
from app.retention import transcript_in_bin
from app.services import text_versions


async def prune(
    db: AsyncSession, session_id: uuid.UUID, keep_newest: int = KEEP_VERSIONS
) -> None:
    """Delete every version of *session_id* but the newest *keep_newest*.

    A row added in this session is flushed first by the session's autoflush,
    so it is counted.
    """
    keep = (
        select(SessionTranscriptVersion.id)
        .where(SessionTranscriptVersion.session_id == session_id)
        .order_by(
            SessionTranscriptVersion.created_at.desc(),
            SessionTranscriptVersion.id.desc(),
        )
        .limit(keep_newest)
    )
    await db.execute(
        delete(SessionTranscriptVersion)
        .where(
            SessionTranscriptVersion.session_id == session_id,
            SessionTranscriptVersion.id.not_in(keep.scalar_subquery()),
        )
        .execution_options(synchronize_session=False)
    )


async def landed_since(
    db: AsyncSession, session: Session, seen: datetime | None
) -> bool:
    """Has somebody written *session*'s transcript since it was dated *seen*?

    A transcription takes minutes to hours, and what it checked at its start
    says nothing about its end (#1608). Holds the session's row, so nobody can
    write one between this answer and the caller's commit. A transcript that
    was cleared, or that is in the bin, is not one to keep.
    """
    await db.refresh(
        session,
        [
            "transcript",
            "transcript_updated_at",
            "transcript_trashed_at",
            "audio_processing_status",
        ],
        with_for_update=True,
    )
    return (
        session.transcript_updated_at != seen
        and not transcript_in_bin(session)
        and bool((session.transcript or "").strip())
    )


async def record(
    db: AsyncSession,
    session: Session,
    *,
    source: str,
    text: str | None = None,
    created_by_id: uuid.UUID | None = None,
    restored_from_id: uuid.UUID | None = None,
    created_at: datetime | None = None,
    findings: dict | None = None,
) -> SessionTranscriptVersion:
    """Append the version *session* is about to show, keeping the newest five.

    The oldest beyond four go first, then the new row is added: no flush is
    needed, so it is one statement and an add. *text* defaults to
    ``session.transcript``, so a writer calls this straight after assigning
    it. *created_at* is for an import carrying a version's own date (always
    older than the ones it is added after); everything else takes the
    server's clock.
    """
    await prune(db, session.id, keep_newest=KEEP_VERSIONS - 1)
    columns = {"created_at": created_at} if created_at is not None else {}
    row = text_versions.record(
        db,
        SessionTranscriptVersion,
        parent_id=session.id,
        text=session.transcript if text is None else text,
        source=source,
        created_by_id=created_by_id,
        restored_from_id=restored_from_id,
        findings=findings,
        **columns,
    )
    return row


async def record_behind(
    db: AsyncSession,
    session: Session,
    *,
    text: str,
    source: str,
    created_at: datetime,
    findings: dict | None = None,
) -> SessionTranscriptVersion:
    """Keep *text* as a version without showing it (#1608).

    For a transcription that finished after a GM had written the session's
    transcript themselves: theirs stays, and this one can be put back. The
    newest version is the one showing, so this is dated just before it.
    """
    newest = await showing(db, session.id)
    if newest is not None:
        created_at = min(created_at, newest.created_at - timedelta(milliseconds=1))
    return await record(
        db,
        session,
        source=source,
        text=text,
        created_at=created_at,
        findings=findings,
    )


async def latest_findings(db: AsyncSession, session_id: uuid.UUID) -> dict:
    """What the newest transcription of the session found, or ``{}`` (#1794)."""
    found = await db.scalar(
        select(SessionTranscriptVersion.findings)
        .where(
            SessionTranscriptVersion.session_id == session_id,
            SessionTranscriptVersion.source == SOURCE_PIPELINE,
        )
        .order_by(
            SessionTranscriptVersion.created_at.desc(),
            SessionTranscriptVersion.id.desc(),
        )
        .limit(1)
    )
    return found or {}


async def list_for_session(
    db: AsyncSession, session_id: uuid.UUID
) -> list[SessionTranscriptVersion]:
    return await text_versions.list_versions(db, SessionTranscriptVersion, session_id)


async def get_for_session(
    db: AsyncSession, session_id: uuid.UUID, version_id: uuid.UUID
) -> SessionTranscriptVersion | None:
    return await text_versions.get_version(
        db, SessionTranscriptVersion, session_id, version_id
    )


async def showing(
    db: AsyncSession, session_id: uuid.UUID
) -> SessionTranscriptVersion | None:
    return await text_versions.showing(db, SessionTranscriptVersion, session_id)


async def put_back(
    db: AsyncSession,
    session: Session,
    version_id: uuid.UUID,
    *,
    actor_id: uuid.UUID | None,
) -> text_versions.PutBack | None:
    """Show *version_id* again: the transcript, and a ``put_back`` row.

    None when the version is not this session's. A version that already reads
    as the transcript does writes nothing. The binned, in-flight and
    concurrency checks are the router's, made before this runs.
    """
    result = await text_versions.put_back(
        db,
        SessionTranscriptVersion,
        parent_id=session.id,
        version_id=version_id,
        current_text=session.transcript,
        created_by_id=actor_id,
    )
    if result is None or result.written is None:
        return result
    session.transcript = result.version.text
    now = datetime.now(timezone.utc)
    session.transcript_updated_at = now
    # The #403 concurrency token.
    session.updated_at = now
    await prune(db, session.id)
    await db.commit()
    return result


async def scrub(
    db: AsyncSession,
    session_id: uuid.UUID,
    labels: set[str],
    lines: dict[str, str] | None = None,
) -> int:
    """Redact every line spoken under *labels* in every stored version (D94).

    The same line rule erasure applies to a transcript's text
    (``_scrub_transcript_for_labels``): the timestamp and label stay, the words
    become the erasure marker. Returns how many versions changed. A version
    holds only text, so a name is the usual key to it: *labels* are the ones
    that mean the member alone in this session. *lines* are their own lines, as
    rendered, for a label somebody else used there too (#1581).
    """
    from app.tasks.reminder_tasks import _scrub_transcript_for_labels

    if not labels and not lines:
        return 0
    changed = 0
    for version in await list_for_session(db, session_id):
        new_text, did = _scrub_transcript_for_labels(version.text, labels, lines)
        if did:
            version.text = new_text or ""
            changed += 1
    return changed


async def delete_all(db: AsyncSession, session_id: uuid.UUID) -> int:
    """Remove every version of a session's transcript, for retention."""
    result = await db.execute(
        delete(SessionTranscriptVersion)
        .where(SessionTranscriptVersion.session_id == session_id)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount or 0
