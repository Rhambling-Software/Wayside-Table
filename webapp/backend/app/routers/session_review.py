"""The GM's review of a summary: saved corrections and versions (D31, D51).

Two server halves of SESS-4's Review tab, both GM-only through
``get_session_for_gm`` — a player gets the 403 every other review endpoint
gives:

* **Saved corrections** (D31) — ``/sessions/{id}/pending-corrections``. The
  pending set a regenerate applies, kept on the server and shared by every GM
  of the campaign. ``POST .../summarisation-runs/{run_id}/recompose`` with
  ``{"use_pending": true}`` applies it (``routers/sessions.py``).
* **Summary versions** (IS-379, D51) — ``/sessions/{id}/summary-versions``.
  Every text the summary has held, newest (showing) first, and any of them can
  be put back.

Their own module rather than more of ``routers/sessions.py``, which is long
enough; the recompose endpoint they work with stays where it is.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, get_session_for_gm
from app.concurrency import require_unmodified_since
from app.database import get_db
from app.models.session import Session
from app.models.session_summary_version import SessionSummaryVersion
from app.models.user import User
from app.schemas.session_beat import PendingCorrectionsPut, PendingCorrectionsResponse
from app.schemas.text_version import (
    SummaryPutBackRequest,
    SummaryPutBackResponse,
    SummaryVersionListItem,
    SummaryVersionResponse,
)
from app.services import (
    audit_service,
    pending_corrections_service,
    summary_recompose_service,
    summary_versions,
    text_versions,
)

router = APIRouter()


# ── Saved corrections (D31) ──────────────────────────────────────────────────


@router.get(
    "/sessions/{session_id}/pending-corrections",
    response_model=PendingCorrectionsResponse,
)
async def get_pending_corrections(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> PendingCorrectionsResponse:
    """The session's saved corrections, oldest first (GM only).

    ``stale`` is true when the session has been summarised again since they
    were made — the page says they were made against an older summary.
    """
    return PendingCorrectionsResponse(
        **await pending_corrections_service.snapshot(db, session)
    )


@router.put(
    "/sessions/{session_id}/pending-corrections/{beat_id}",
    response_model=PendingCorrectionsResponse,
)
async def put_pending_corrections(
    session_id: uuid.UUID,
    beat_id: uuid.UUID,
    body: PendingCorrectionsPut,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> PendingCorrectionsResponse:
    """Replace one beat's saved corrections; returns the whole set (GM only).

    The unit one click changes. An empty list clears the beat — that is Undo.
    The first save on a session fixes the set to the session's latest run.

    * ``404`` — the session has no summarisation run to correct.
    * ``409`` — a regenerate is running; or the saved set belongs to an older
      summary (a reprocess or another regenerate since), which only Discard
      clears. Clearing a beat is never refused for either.
    * ``422`` — the whole set, with this change, is one a regenerate would
      refuse; ``detail`` says why in a sentence.
    """
    if body.corrections and summary_recompose_service.is_in_flight(session):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The summary is being regenerated — wait for that to finish "
                "before correcting its events."
            ),
        )
    try:
        await pending_corrections_service.replace_for_beat(
            db, session, beat_id, body.corrections, actor_id=current_user.id
        )
    except pending_corrections_service.NoRunError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "This session has no summarisation run, so there are no events "
                "to correct."
            ),
        ) from exc
    except pending_corrections_service.StaleCorrectionsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=pending_corrections_service.STALE_DETAIL,
        ) from exc
    except summary_recompose_service.CorrectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return PendingCorrectionsResponse(
        **await pending_corrections_service.snapshot(db, session)
    )


@router.delete(
    "/sessions/{session_id}/pending-corrections",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def discard_pending_corrections(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Discard every saved correction on the session (GM only). Idempotent."""
    await pending_corrections_service.clear(db, session.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Summary versions (IS-379, D51) ───────────────────────────────────────────


async def _list_items(
    db: AsyncSession, versions: list[SessionSummaryVersion]
) -> list[dict]:
    names = await text_versions.people(db, (v.created_by for v in versions))
    return [_item(v, names, showing=index == 0) for index, v in enumerate(versions)]


def _item(version: SessionSummaryVersion, names: dict, *, showing: bool) -> dict:
    return {
        "id": version.id,
        "source": version.source,
        "created_at": version.created_at,
        "created_by": names.get(version.created_by),
        "restored_from_id": version.restored_from_id,
        "showing": showing,
        "preview": text_versions.preview(version.text),
        "correction_count": version.correction_count,
        "run_id": version.run_id,
    }


@router.get(
    "/sessions/{session_id}/summary-versions",
    response_model=list[SummaryVersionListItem],
)
async def list_summary_versions(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[SummaryVersionListItem]:
    """Every version of the summary, newest first (GM only).

    The first is the one showing. Empty for a session never summarised.
    """
    versions = await summary_versions.list_for_session(db, session.id)
    return [SummaryVersionListItem(**item) for item in await _list_items(db, versions)]


@router.get(
    "/sessions/{session_id}/summary-versions/{version_id}",
    response_model=SummaryVersionResponse,
)
async def get_summary_version(
    session_id: uuid.UUID,
    version_id: uuid.UUID,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SummaryVersionResponse:
    """One version with its whole text (GM only). 404 if not this session's."""
    version = await summary_versions.get_for_session(db, session.id, version_id)
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That version of the summary does not belong to this session.",
        )
    newest = await summary_versions.showing(db, session.id)
    names = await text_versions.people(db, [version.created_by])
    return SummaryVersionResponse(
        **_item(version, names, showing=newest is not None and newest.id == version.id),
        text=version.text,
    )


@router.post(
    "/sessions/{session_id}/summary-versions/{version_id}/put-back",
    response_model=SummaryPutBackResponse,
)
async def put_back_summary_version(
    session_id: uuid.UUID,
    version_id: uuid.UUID,
    body: SummaryPutBackRequest,
    session: Session = Depends(get_session_for_gm),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SummaryPutBackResponse:
    """Show an earlier version of the summary again (GM only).

    Writes it to ``sessions.summary``, appends a ``put_back`` version naming
    the one it copied, stamps ``updated_at``, and fires what a hand edit fires.
    A version that already reads as the summary does is a no-op: ``changed:
    false``, nothing written, nothing fired.

    * ``404`` — the version is not this session's.
    * ``409`` — a regenerate is running, which would overwrite this moments
      later; or ``expected_updated_at`` is stale (#403), because someone else
      changed the session since the page loaded it.
    """
    if summary_recompose_service.is_in_flight(session):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The summary is being regenerated — wait for that to finish "
                "before putting an earlier version back."
            ),
        )
    require_unmodified_since(
        session.updated_at, body.expected_updated_at, what="session"
    )
    version = await summary_versions.get_for_session(db, session.id, version_id)
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That version of the summary does not belong to this session.",
        )
    if version.text == (session.summary or ""):
        # Already what the summary reads: no row, no audit, no follow-ups.
        return SummaryPutBackResponse(
            changed=False, version=None, updated_at=session.updated_at
        )
    await audit_service.log_event(
        db,
        event="session.summary_put_back",
        description=(
            f"An earlier summary was put back for session "
            f"{session.title or 'Untitled'} ({session_id})"
        ),
        actor_id=current_user.id,
        campaign_id=session.campaign_id,
        target_type="session",
        target_id=str(session_id),
    )
    result = await summary_versions.put_back(
        db, session, version_id, actor_id=current_user.id
    )
    if result is None or result.written is None:  # pragma: no cover — checked above
        return SummaryPutBackResponse(
            changed=False, version=None, updated_at=session.updated_at
        )
    names = await text_versions.people(db, [current_user.id])
    return SummaryPutBackResponse(
        changed=True,
        version=SummaryVersionListItem(**_item(result.written, names, showing=True)),
        updated_at=session.updated_at,
    )
