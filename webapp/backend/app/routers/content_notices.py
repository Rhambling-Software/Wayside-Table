"""Rightsholder notice and takedown routes (#555).

A sibling of :mod:`app.routers.content_packs` rather than more of it: these
routes are about the operator's claim file, not about the content, and the two
only meet in :func:`apply_notice_actions`. Everything under
``/api/admin/content-notices`` is admin-only — a notice carries a reporter's
name and contact details, which is not something to hand to whoever imported
the content they complained about.

The one open route is ``GET /api/content-packs/notice-contact``: the address an
operator has chosen to publish, readable by any signed-in user so a licences
page can print it. It is deliberately on the ``/content-packs`` prefix rather
than under ``/admin``, because it is a fact about the instance, not an admin
control, and putting it beside the affirmation is where a client will look.

Nothing here decides anything. The endpoints record what a person was told,
apply what a person chose, and report what happened.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, require_admin
from app.database import get_db
from app.models.content_notice import NOTICE_STATUSES, ContentNotice
from app.models.user import User
from app.reference import notice_service, pack_state
from app.services import settings_service

router = APIRouter()


# ── Schemas ───────────────────────────────────────────────────────────────────


class NoticeTargets(BaseModel):
    """What the notice says is at issue.

    All three are optional and none is validated against the tables: a notice
    may name a pack that has already gone, or nothing precise at all, and
    refusing to file it would be the wrong answer to a letter that has already
    arrived.
    """

    pack_ids: list[uuid.UUID] = Field(default_factory=list)
    record_ids: list[uuid.UUID] = Field(default_factory=list)
    text: str = ""


class CounterNotice(BaseModel):
    """What the importer said back, if anything. Free text, unjudged."""

    received_at: datetime | None = None
    from_: str = Field(default="", alias="from")
    body: str = ""

    model_config = {"populate_by_name": True}


class NoticeCreateRequest(BaseModel):
    reporter_name: str = Field(min_length=1, max_length=200)
    reporter_organisation: str | None = Field(default=None, max_length=200)
    reporter_contact: str = Field(min_length=1, max_length=2000)
    claim: str = Field(min_length=1, max_length=20000)
    targets: NoticeTargets = Field(default_factory=NoticeTargets)
    received_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=20000)


class NoticeUpdateRequest(BaseModel):
    """A PATCH. Only the fields actually sent are applied.

    ``null`` clears; an absent key leaves the value alone. That distinction is
    read from ``model_fields_set``, which is the only way to tell the two apart
    when every field is nullable.
    """

    status: str | None = None
    notes: str | None = None
    counter_notice: CounterNotice | None = None
    reviewer_id: uuid.UUID | None = None


class NoticeAction(BaseModel):
    op: str
    pack_id: uuid.UUID | None = None
    record_ids: list[uuid.UUID] = Field(default_factory=list)


class NoticeActionsRequest(BaseModel):
    actions: list[NoticeAction] = Field(min_length=1)


class ContentNoticeResponse(BaseModel):
    id: uuid.UUID
    reporter_name: str
    reporter_organisation: str | None
    reporter_contact: str
    claim: str
    targets: dict
    received_at: datetime
    status: str
    reviewer_id: uuid.UUID | None
    actioned_at: datetime | None
    actions_taken: list
    notes: str | None
    counter_notice: dict | None
    created_at: datetime
    updated_at: datetime


class NoticeActionsResponse(BaseModel):
    notice: ContentNoticeResponse
    #: One entry per applied action, in the order they were applied.
    results: list[dict]


class NoticeContactResponse(BaseModel):
    name: str
    email: str
    url: str
    postal_address: str
    instructions: str
    #: ``False`` until an operator has published something. A licences page
    #: should say "no contact has been published" rather than print five empty
    #: fields.
    is_set: bool
    #: Keeps the address stored while hiding it from the public read (§3.2).
    #: The public ``GET`` answers as fully withdrawn (every field blank,
    #: ``is_set: false``) whenever this is ``false`` — the admin read/write
    #: below is the only place the address itself is seen once unpublished.
    published: bool = True


class NoticeContactRequest(BaseModel):
    name: str = Field(default="", max_length=200)
    email: str = Field(default="", max_length=320)
    url: str = Field(default="", max_length=2000)
    postal_address: str = Field(default="", max_length=2000)
    instructions: str = Field(default="", max_length=4000)
    published: bool = True


# ── Helpers ───────────────────────────────────────────────────────────────────


def _notice_response(notice: ContentNotice) -> ContentNoticeResponse:
    return ContentNoticeResponse(
        id=notice.id,
        reporter_name=notice.reporter_name,
        reporter_organisation=notice.reporter_organisation,
        reporter_contact=notice.reporter_contact,
        claim=notice.claim,
        targets=notice.targets or {},
        received_at=notice.received_at,
        status=notice.status,
        reviewer_id=notice.reviewer_id,
        actioned_at=notice.actioned_at,
        actions_taken=notice.actions_taken or [],
        notes=notice.notes,
        counter_notice=notice.counter_notice,
        created_at=notice.created_at,
        updated_at=notice.updated_at,
    )


def _contact_response(
    contact: settings_service.ContentNoticeContact,
) -> NoticeContactResponse:
    return NoticeContactResponse(**contact.as_dict(), is_set=contact.is_set)


_WITHDRAWN_CONTACT = settings_service.ContentNoticeContact(published=False)


def _aware(when: datetime | None) -> datetime | None:
    """Read a naive ``received_at`` as UTC rather than refusing it.

    ``received_at`` is typed by hand by whoever opened the letter, so a client
    that sends ``2026-09-01T09:00:00`` with no offset is the common case, and
    asyncpg will not write a naive value into a ``TIMESTAMPTZ``.
    """
    if when is None or when.tzinfo is not None:
        return when
    return when.replace(tzinfo=timezone.utc)


async def _notice_or_404(db: AsyncSession, notice_id: uuid.UUID) -> ContentNotice:
    notice = await notice_service.get_notice(db, notice_id)
    if notice is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that notice. Check the link and try again.",
        )
    return notice


# ── The published contact ─────────────────────────────────────────────────────


@router.get(
    "/content-packs/notice-contact",
    response_model=NoticeContactResponse,
    tags=["content-packs"],
)
async def get_notice_contact(
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> NoticeContactResponse:
    """Where to send a notice about content on this instance.

    Any signed-in user, because the whole point of publishing an address is
    that people can find it. Empty until an operator sets one — and answered
    as fully withdrawn (every field blank, ``is_set: false``) whenever an
    operator has unpublished it (§3.2): the address stays in storage, kept
    for `GET/PUT /api/admin/content-notices/contact` below, but a licences
    page reading this route never sees it.
    """
    contact = await settings_service.get_content_notice_contact(db)
    if not contact.published:
        return _contact_response(_WITHDRAWN_CONTACT)
    return _contact_response(contact)


@router.get(
    "/admin/content-notices/contact",
    response_model=NoticeContactResponse,
    tags=["content-packs"],
)
async def get_notice_contact_admin(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> NoticeContactResponse:
    """The rightsholder-notice contact as stored, published or not (§3.2).

    Admin's own form needs the real values to edit even while unpublished —
    the public ``GET`` above answers as withdrawn instead, which would erase
    the address from the one place meant to let an operator get it back.
    """
    return _contact_response(await settings_service.get_content_notice_contact(db))


@router.put(
    "/admin/content-notices/contact",
    response_model=NoticeContactResponse,
    tags=["content-packs"],
)
async def set_notice_contact(
    body: NoticeContactRequest,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> NoticeContactResponse:
    """Publish the rightsholder-notice contact. An all-empty body withdraws it.

    ``published`` (§3.2) keeps the address stored while hiding it from the
    public read — for the case where an operator wants to stop the address
    being shown without losing what they typed. Defaults ``true``, so a body
    that predates this field publishes exactly as it always did.
    """
    contact = settings_service.ContentNoticeContact(
        name=body.name.strip(),
        email=body.email.strip(),
        url=body.url.strip(),
        postal_address=body.postal_address.strip(),
        instructions=body.instructions.strip(),
        published=body.published,
    )
    await settings_service.set_content_notice_contact(db, contact)
    return _contact_response(contact)


# ── The notice file ───────────────────────────────────────────────────────────


@router.post(
    "/admin/content-notices",
    response_model=ContentNoticeResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["content-packs"],
)
async def create_notice(
    body: NoticeCreateRequest,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ContentNoticeResponse:
    """File a notice. Recording it commits the operator to nothing."""
    notice = await notice_service.create_notice(
        db,
        reporter_name=body.reporter_name.strip(),
        reporter_organisation=(body.reporter_organisation or "").strip() or None,
        reporter_contact=body.reporter_contact.strip(),
        claim=body.claim.strip(),
        targets=body.targets.model_dump(mode="json"),
        received_at=_aware(body.received_at),
        notes=body.notes,
        actor=current_user,
    )
    await db.commit()
    return _notice_response(notice)


@router.get(
    "/admin/content-notices",
    response_model=list[ContentNoticeResponse],
    tags=["content-packs"],
)
async def list_notices(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=200, ge=1, le=500),
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[ContentNoticeResponse]:
    """Notices, most recently received first. **Admin only.**"""
    if status_filter is not None and status_filter not in NOTICE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"The status must be one of: {', '.join(NOTICE_STATUSES)}.",
        )
    notices = await notice_service.list_notices(db, status=status_filter, limit=limit)
    return [_notice_response(notice) for notice in notices]


@router.get(
    "/admin/content-notices/{notice_id}",
    response_model=ContentNoticeResponse,
    tags=["content-packs"],
)
async def get_notice(
    notice_id: uuid.UUID,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ContentNoticeResponse:
    """One notice, with everything done about it so far. **Admin only.**"""
    return _notice_response(await _notice_or_404(db, notice_id))


@router.patch(
    "/admin/content-notices/{notice_id}",
    response_model=ContentNoticeResponse,
    tags=["content-packs"],
)
async def update_notice(
    notice_id: uuid.UUID,
    body: NoticeUpdateRequest,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ContentNoticeResponse:
    """Move a notice along: its status, notes, reviewer or counter-notice.

    Every one of these is the operator's judgement being written down. Nothing
    validates that the transition makes sense, because there is no defensible
    order for "reviewing" and "counter-noticed" that would hold in every
    jurisdiction.
    """
    notice = await _notice_or_404(db, notice_id)
    sent = body.model_fields_set
    changes: dict = {}

    if "status" in sent:
        if body.status not in NOTICE_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"The status must be one of: {', '.join(NOTICE_STATUSES)}.",
            )
        changes["status"] = body.status
    if "notes" in sent:
        changes["notes"] = body.notes
    if "counter_notice" in sent:
        changes["counter_notice"] = (
            body.counter_notice.model_dump(mode="json", by_alias=True)
            if body.counter_notice is not None
            else None
        )
    if "reviewer_id" in sent:
        if body.reviewer_id is not None:
            reviewer = await db.get(User, body.reviewer_id)
            if reviewer is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="There's no user with that ID.",
                )
        changes["reviewer_id"] = body.reviewer_id

    if not changes:
        return _notice_response(notice)

    await notice_service.update_notice(db, notice, changes=changes, actor=current_user)
    await db.commit()
    return _notice_response(notice)


@router.post(
    "/admin/content-notices/{notice_id}/actions",
    response_model=NoticeActionsResponse,
    tags=["content-packs"],
)
async def apply_notice_actions(
    notice_id: uuid.UUID,
    body: NoticeActionsRequest,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> NoticeActionsResponse:
    """Act on a notice, across every scope on the instance. **Admin only.**

    ``disable`` is immediate and reversible; ``remove_pack`` and
    ``remove_records`` are final. The batch is all-or-nothing, every action
    writes an audit row carrying the notice id, and every pack left standing
    gets a ``status_detail`` telling its importer what happened and pointing at
    the affirmation they made.
    """
    notice = await _notice_or_404(db, notice_id)
    try:
        results = await notice_service.apply_actions(
            db,
            notice,
            [action.model_dump() for action in body.actions],
            actor=current_user,
        )
    # No explicit rollback: raising out of the handler is what undoes the
    # partial batch. ``get_db`` rolls the request's session back on any
    # exception, so a failure part-way through leaves nothing applied — which
    # is the all-or-nothing property, and is why these are raised rather than
    # collected into a per-action result list.
    except notice_service.NoticeTargetNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except pack_state.PackStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    except notice_service.NoticeActionError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    await db.commit()
    return NoticeActionsResponse(notice=_notice_response(notice), results=results)
