"""First-run setup — the wizard's own progress (#728, PUB-8, D70).

Every step the wizard walks already writes through an existing admin
endpoint — Admin -> Bot Settings, Backups, Retention, the AI test buttons —
see the lane-2 contract and ``docs/design/redesign-surfaces/sources/headers.md``
(PUB-8). This router adds only the one thing that did not already exist:
whether a server has been through the wizard, which of its steps were
completed, and which were deliberately skipped.

**D70: an unfinished setup reminds, and never blocks.** ``finish`` never
refuses because ``skipped`` is non-empty, and no step here writes an
application setting — the step's own admin endpoint already does that, and
already validates, audits and encrypts it where it must. A second path to the
same settings would be a second set of rules to keep in step with the first.

Admin-only throughout: every step's own endpoint already is, and the shape of
a server's setup — what is configured, what was skipped — is not a
stranger's business.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_admin
from app.database import get_db
from app.models.user import User
from app.services import settings_service

router = APIRouter()


class SetupStateResponse(BaseModel):
    done: list[str]
    skipped: list[str]
    completed_at: str | None
    steps: list[str]


def _to_response(state: settings_service.SetupState) -> SetupStateResponse:
    return SetupStateResponse(
        done=state.done,
        skipped=state.skipped,
        completed_at=state.completed_at,
        steps=list(settings_service.SETUP_STEPS),
    )


@router.get("/setup/state", response_model=SetupStateResponse)
async def get_setup_state(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SetupStateResponse:
    """Which setup steps are done, which were skipped, and whether it's finished.

    The frontend uses ``completed_at is None`` to decide whether to offer the
    wizard at all, and ``skipped`` to draw Admin's waiting list.
    """
    return _to_response(await settings_service.get_setup_state(db))


ALREADY_SET_UP = (
    "This server is already set up. Anything that was skipped is finished in Admin."
)


async def _refuse_once_set_up(db: AsyncSession) -> None:
    """D108: the wizard closes once setup is finished (R1-8).

    The page redirects to Admin, but a page is only a page: the two writes are
    refused here too, 409 with the usual ``{"detail": ...}``. Nothing Admin
    uses is closed — Admin reads ``GET /setup/state`` for its list of what was
    skipped, and its own saves take a skipped step off that list
    (``settings_service.settle_setup_step``), so the list still empties (D70).
    """
    state = await settings_service.get_setup_state(db)
    if state.completed_at is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=ALREADY_SET_UP)


class SetupStepRequest(BaseModel):
    outcome: str  # "done" | "skipped" — validated in the service, not here, so
    # an invalid value reaches the client as this file's plain {"detail": "..."}
    # rather than FastAPI's list-shaped 422 body.


@router.post("/setup/steps/{step}", response_model=SetupStateResponse)
async def record_setup_step(
    step: str,
    data: SetupStepRequest,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SetupStateResponse:
    """Record one step's outcome. Re-recording replaces its earlier outcome.

    Nothing here writes an application setting — the step's own admin endpoint
    (Bot Settings, Backups, Retention...) already does, and already validates,
    audits and encrypts it. This only tracks the wizard's own progress, so an
    administrator who comes back and does a step they had skipped sees it
    leave the skipped list (D70 — that list has to be able to empty, or it
    becomes a nag nobody can satisfy). Once setup is finished that happens in
    Admin instead, and this refuses (D108).
    """
    await _refuse_once_set_up(db)
    try:
        state = await settings_service.record_setup_step(db, step, data.outcome)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    from app.services import audit_service

    await audit_service.log_event(
        db,
        event="admin.setup.step_recorded",
        description=f"Setup step {step!r} recorded as {data.outcome!r}",
        actor_id=current_user.id,
        context={"step": step, "outcome": data.outcome},
    )
    await db.commit()
    return _to_response(state)


@router.post("/setup/finish", response_model=SetupStateResponse)
async def finish_setup(
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SetupStateResponse:
    """Mark setup finished. Never refuses because a step was skipped (D70),
    and refuses a second time (D108): finishing again would move the date."""
    await _refuse_once_set_up(db)
    state = await settings_service.finish_setup(db)

    from app.services import audit_service

    await audit_service.log_event(
        db,
        event="admin.setup.finished",
        description="First-run setup marked finished",
        actor_id=current_user.id,
        context={"skipped": state.skipped},
    )
    await db.commit()
    return _to_response(state)
