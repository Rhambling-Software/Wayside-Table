"""A session's prep sheet (lane 6, #732, D38–D41).

The sheet is made lazily, on its first save: until then a session's sheet
reads at ``version`` 0 with nothing on it but the session's beats. Every save
names the version it was made on (D40); a save made on an older one is a
:class:`SheetChanged`, which the route turns into a 409 carrying the sheet as
it now is.

**The beats** stay in ``sessions.beat_notes`` (a named contract) and are saved
under the sheet's version. Until the old Prep page goes, its beat-notes
endpoint is a second writer; it calls :func:`beats_changed`, so a save from
either editor is a change the other meets as a conflict.

Who may open a sheet is the route's: every GM of the campaign (P7).
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.prep_sheet import PrepSheet
from app.models.session import Session
from app.schemas.prep import PrepSheetUpdate
from app.services import shelf_service, text_versions


class SheetChanged(Exception):
    """A save made on a version the sheet has moved on from."""

    detail = (
        "This sheet changed in another window since you opened it. "
        "Nothing was saved over it."
    )


async def get_sheet(
    db: AsyncSession, session_id: uuid.UUID, *, for_update: bool = False
) -> PrepSheet | None:
    query = select(PrepSheet).where(PrepSheet.session_id == session_id)
    if for_update:
        query = query.with_for_update()
    return await db.scalar(query)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def plan_stale(sheet: PrepSheet | None) -> bool:
    """IS-329: what the plan was drafted from changed after it was drafted."""
    if sheet is None or sheet.plan_drafted_at is None:
        return False
    changed = _aware(sheet.inputs_changed_at)
    return changed is not None and changed > _aware(sheet.plan_drafted_at)


def _session_view(session: Session) -> dict:
    status = session.status
    return {
        "id": session.id,
        "campaign_id": session.campaign_id,
        "number": session.number,
        "title": session.title,
        "status": status.value if hasattr(status, "value") else str(status),
        "confirmed_time": session.confirmed_time,
        "series_id": session.series_id,
    }


async def sheet_view(db: AsyncSession, session: Session) -> dict:
    """The sheet as ``PrepSheetOut`` reads it.

    Reconciles the shelf's pins first, as reading a shelf does, so that
    ``carried[].on_shelf`` is true of a pin that rides this shelf even if the
    shelf itself hasn't been opened since.
    """
    await shelf_service.reconcile_pins(db, session)
    sheet = await get_sheet(db, session.id)
    people = await text_versions.people(db, [sheet.updated_by] if sheet else [])
    return {
        "session": _session_view(session),
        "want": sheet.want if sheet else None,
        "beat_notes": session.beat_notes,
        "plan": sheet.plan if sheet else None,
        "plan_drafted_at": sheet.plan_drafted_at if sheet else None,
        "inputs_changed_at": sheet.inputs_changed_at if sheet else None,
        "plan_stale": plan_stale(sheet),
        "version": sheet.version if sheet else 0,
        "updated_at": sheet.updated_at if sheet else None,
        "updated_by": people.get(sheet.updated_by) if sheet else None,
        "where_we_left": await shelf_service.previously_on(db, session),
        "carried": await shelf_service.carried_onto_sheet(db, session),
    }


def _new_sheet(session: Session, user_id: uuid.UUID | None) -> PrepSheet:
    return PrepSheet(
        campaign_id=session.campaign_id,
        session_id=session.id,
        version=0,  # the save that makes it moves it to 1
        updated_by=user_id,
    )


def _moved(sheet: PrepSheet, now: datetime, user_id: uuid.UUID | None, *, inputs: bool):
    """Stamp a change: a new version, who and when, and (for a change to what
    the plan is drafted from) that a drafted plan is now behind."""
    sheet.version += 1
    sheet.updated_by = user_id
    # Stamped explicitly: Postgres ``now()`` is the transaction's start, so
    # the column's onupdate would not move within one transaction.
    sheet.updated_at = now
    if inputs and sheet.plan_drafted_at is not None:
        sheet.inputs_changed_at = now


async def update_sheet(
    db: AsyncSession,
    session: Session,
    payload: PrepSheetUpdate,
    user_id: uuid.UUID,
) -> None:
    """Save the fields *payload* sent, if it was made on the current version.

    Raises :class:`SheetChanged` if it wasn't, having saved nothing. A save
    that changes nothing keeps the version, so an autosave of what is already
    there can't set off a conflict in another window. Commits.
    """
    sent = payload.model_fields_set
    sheet = await get_sheet(db, session.id, for_update=True)
    current = sheet.version if sheet is not None else 0
    if payload.expected_version != current:
        raise SheetChanged

    want_changed = "want" in sent and payload.want != (sheet.want if sheet else None)
    beats_changed_ = "beat_notes" in sent and payload.beat_notes != session.beat_notes
    if not (want_changed or beats_changed_):
        return

    now = datetime.now(timezone.utc)
    if sheet is None:
        sheet = _new_sheet(session, user_id)
        db.add(sheet)
    if want_changed:
        sheet.want = payload.want
    if beats_changed_:
        session.beat_notes = payload.beat_notes
        # The old beat-notes editor's token is the session's ``updated_at``;
        # move it, so that editor meets this save as a conflict too.
        session.updated_at = now
    _moved(sheet, now, user_id, inputs=True)
    try:
        await db.flush()
    except IntegrityError:
        # Two first saves at once: the other one made the sheet.
        await db.rollback()
        raise SheetChanged from None
    await db.commit()


async def beats_changed(
    db: AsyncSession, session: Session, user_id: uuid.UUID | None
) -> None:
    """The old Prep page saved the beats: move the sheet's version.

    Makes the sheet if there isn't one, so a page that loaded it at version 0
    meets the change too. Mutates in place; the caller commits.
    """
    sheet = await get_sheet(db, session.id, for_update=True)
    if sheet is None:
        sheet = _new_sheet(session, user_id)
        db.add(sheet)
    _moved(sheet, datetime.now(timezone.utc), user_id, inputs=True)
