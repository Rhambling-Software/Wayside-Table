"""Saved corrections: the pending set a regenerate will apply (D31).

A GM's strikes, rewrites, relabels and emphases used to live in the session
page's state until Regenerate was pressed, so a reload lost the lot. They are
now rows (:class:`~app.models.session_pending_correction.SessionPendingCorrection`),
one set per session, shared by every GM of the campaign.

The rules, all here:

* **One base run.** The first save sets it to the session's latest run; every
  later row names the same one.
* **Validated whole, on every save.** A save replaces one beat's corrections
  and runs the *whole* set through
  :func:`~app.services.summary_recompose_service.apply_corrections` against the
  base run, so the set on the server is always one a regenerate would accept.
  A combination it refuses is a :class:`~summary_recompose_service.CorrectionError`
  (422), in its own words.
* **Stale is kept, not added to.** Once the session has a newer run than the
  base, the set was made against a summary it no longer shows. Adding to it is
  refused (:class:`StaleCorrectionsError`, 409); clearing a beat, or the lot,
  is not, because taking a correction away can never be wrong.
* **Applied is deleted by the job**, on success only —
  ``summary_recompose_service.run_recompose``.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session import Session
from app.models.session_pending_correction import SessionPendingCorrection
from app.services import session_beat_service, text_versions
from app.services.summary_recompose_service import (
    ACTION_REWRITE,
    Correction,
    apply_corrections,
    clean_actors,
)

STALE_DETAIL = (
    "The summary was regenerated or reprocessed since these corrections were "
    "made, so they belong to an older summary. Discard them and correct the "
    "new one's events."
)


class StaleCorrectionsError(Exception):
    """The saved set belongs to an older run. Maps to 409."""


class NoRunError(Exception):
    """The session has no summarisation run to correct. Maps to 404."""


async def load(
    db: AsyncSession, session_id: uuid.UUID
) -> list[SessionPendingCorrection]:
    """The session's saved corrections, oldest first."""
    rows = await db.scalars(
        select(SessionPendingCorrection)
        .where(SessionPendingCorrection.session_id == session_id)
        .order_by(SessionPendingCorrection.created_at, SessionPendingCorrection.id)
    )
    return list(rows.all())


def as_corrections(rows: list[SessionPendingCorrection]) -> list[Correction]:
    return [
        Correction(
            beat_id=row.beat_id,
            action=row.action,
            summary=row.summary,
            kind=row.kind,
            actors=None if row.actors is None else tuple(row.actors),
        )
        for row in rows
    ]


async def snapshot(db: AsyncSession, session: Session) -> dict:
    """What ``GET .../pending-corrections`` returns."""
    rows = await load(db, session.id)
    if not rows:
        return {
            "base_run_id": None,
            "stale": False,
            "corrections": [],
            "updated_at": None,
        }
    base_run_id = rows[0].base_run_id
    latest = await session_beat_service.latest_run_id(db, session.id)
    names = await text_versions.people(db, (row.created_by for row in rows))
    return {
        "base_run_id": base_run_id,
        "stale": latest != base_run_id,
        "corrections": [
            {
                "beat_id": row.beat_id,
                "action": row.action,
                "summary": row.summary,
                "kind": row.kind,
                "actors": None if row.actors is None else list(row.actors),
                "created_by": names.get(row.created_by),
                "created_at": row.created_at,
                "updated_at": row.updated_at,
            }
            for row in rows
        ],
        "updated_at": max(row.updated_at for row in rows),
    }


def _normalised(
    item,
) -> tuple[str, str | None, str | None, tuple[str, ...] | None]:
    summary = item.summary
    actors = getattr(item, "actors", None)
    if item.action == ACTION_REWRITE and summary is not None:
        # Stored as a regenerate would use it; apply_corrections strips too.
        summary = summary.strip()
    if actors is not None:
        # Stored as a regenerate would use them (#1190): trimmed and de-duplicated.
        # A name too long or too many are refused here, in a sentence, before
        # anything is written.
        actors = clean_actors(actors)
    return item.action, summary, item.kind, actors


async def replace_for_beat(
    db: AsyncSession,
    session: Session,
    beat_id: uuid.UUID,
    items: list,
    *,
    actor_id: uuid.UUID | None,
) -> None:
    """Make *items* the saved corrections for *beat_id*, and commit.

    A correction whose action is already saved with the same text, kind and
    people is left as it was, so "made this morning" stays true of it; one whose
    text, kind or people changed is updated and takes the editor as its maker; one no longer
    listed is deleted.

    Raises :class:`NoRunError`, :class:`StaleCorrectionsError`, or
    ``CorrectionError`` — before anything is written.
    """
    # Two GMs saving at once would otherwise each validate the set without the
    # other's row in it. The session row is the set's lock.
    await db.scalar(
        select(Session.id).where(Session.id == session.id).with_for_update()
    )
    rows = await load(db, session.id)
    latest = await session_beat_service.latest_run_id(db, session.id)
    base_run_id = rows[0].base_run_id if rows else latest

    mine = {row.action: row for row in rows if row.beat_id == beat_id}
    others = [row for row in rows if row.beat_id != beat_id]
    wanted = [_normalised(item) for item in items]

    if not wanted:
        # Undo: clearing is never refused, stale or not.
        if mine:
            await db.execute(
                delete(SessionPendingCorrection).where(
                    SessionPendingCorrection.session_id == session.id,
                    SessionPendingCorrection.beat_id == beat_id,
                )
            )
            await db.commit()
        return

    if base_run_id is None:
        raise NoRunError()
    if rows and base_run_id != latest:
        raise StaleCorrectionsError()

    run = await session_beat_service.get_run(db, session.id, base_run_id)
    if run is None:  # pragma: no cover — the FK cascades a deleted run's rows
        raise NoRunError()
    apply_corrections(
        list(run.beats),
        as_corrections(others)
        + [
            Correction(
                beat_id=beat_id,
                action=action,
                summary=summary,
                kind=kind,
                actors=actors,
            )
            for action, summary, kind, actors in wanted
        ],
    )

    now = datetime.now(timezone.utc)
    wanted_actions = {action for action, _, _, _ in wanted}
    for action, row in mine.items():
        if action not in wanted_actions:
            await db.delete(row)
    for action, summary, kind, actors in wanted:
        row = mine.get(action)
        if row is None:
            db.add(
                SessionPendingCorrection(
                    session_id=session.id,
                    base_run_id=base_run_id,
                    beat_id=beat_id,
                    action=action,
                    summary=summary,
                    kind=kind,
                    actors=None if actors is None else list(actors),
                    created_by=actor_id,
                )
            )
        elif (
            row.summary,
            row.kind,
            None if row.actors is None else tuple(row.actors),
        ) != (summary, kind, actors):
            row.summary = summary
            row.kind = kind
            row.actors = None if actors is None else list(actors)
            row.created_by = actor_id
            row.updated_at = now
    await db.commit()


async def clear(db: AsyncSession, session_id: uuid.UUID) -> int:
    """Discard every saved correction on the session; returns how many."""
    result = await db.execute(
        delete(SessionPendingCorrection).where(
            SessionPendingCorrection.session_id == session_id
        )
    )
    await db.commit()
    return result.rowcount or 0
