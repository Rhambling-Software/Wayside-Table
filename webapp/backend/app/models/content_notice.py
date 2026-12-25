"""ORM model for a rightsholder's notice about imported content (#555).

A notice is the *operator's record of a claim*, kept separately from the
content it is about. Two properties follow from that and shape the whole table.

**The notice outlives its targets.** ``targets`` is JSONB holding pack ids,
record ids and free text rather than foreign keys, because acting on a notice
may delete every row it names. A takedown that erased its own justification
would leave an operator unable to answer "why is this gone?" a year later,
which is the one question a notice file exists to answer. The audit rows carry
the notice id for the same reason, from the other direction.

**The software records; the operator decides.** There is no validity flag, no
expiry, no repeat-infringer counter, and nothing here changes ``status`` by
itself. ``status`` moves because a person moved it, ``actions_taken`` grows
because a person applied an action, and the two are deliberately independent:
applying a takedown does not close the notice, because whether a claim has been
answered is a judgement Wayside Table is in no position to make.

``counter_notice`` is one nullable JSONB rather than a second table. A notice
has at most one, it is written once and read as a whole, and a table would buy
a join for nothing.

TEXT + CHECK rather than a PG enum for ``status``, per the house rule — see
:mod:`app.models.content_pack`.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Index, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.content_pack import _in_list, utcnow

#: The lifecycle of a notice, exactly as #555 defines it.
#:
#: ``received``
#:     Logged; nothing decided.
#: ``reviewing``
#:     Someone is looking at it.
#: ``actioned``
#:     The operator decided to act — which is not the same as the actions
#:     having been applied; see ``actions_taken``.
#: ``rejected``
#:     The operator declined to act.
#: ``counter-noticed``
#:     The importer disputed it.
#:
#: ``counter-noticed`` is spelled with a hyphen because that is the value the
#: API contract names. It is a stored literal, never a Python identifier.
NOTICE_STATUSES = (
    "received",
    "reviewing",
    "actioned",
    "rejected",
    "counter-noticed",
)


class ContentNotice(Base):
    """One rightsholder notice, and what was done about it."""

    __tablename__ = "content_notices"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )

    # ── Who wrote in ──────────────────────────────────────────────────────────
    reporter_name: Mapped[str] = mapped_column(Text, nullable=False)
    reporter_organisation: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: However they asked to be reached — an address, an email, a phone number.
    #: Free text: a notice arriving by post is still a notice.
    reporter_contact: Mapped[str] = mapped_column(Text, nullable=False)

    # ── What they say ─────────────────────────────────────────────────────────
    claim: Mapped[str] = mapped_column(Text, nullable=False)
    #: ``{"pack_ids": [...], "record_ids": [...], "text": "..."}``. Ids are not
    #: checked against the tables on the way in: a notice may name content that
    #: has already gone, and refusing to file it would be the wrong answer.
    targets: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=utcnow,
        nullable=False,
    )

    # ── What the operator decided ─────────────────────────────────────────────
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="received", server_default=text("'received'")
    )
    # No FK, for the same reason as ``audit_logs.actor_id`` and
    # ``content_packs.disabled_by``: the reviewer may delete their account, and
    # the record of who reviewed a takedown should outlive them.
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    actioned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    #: Append-only. One entry per applied action:
    #: ``{"op", "pack_id", "pack_name", "scope", "records_removed", "at",
    #: "actor_id"}``.
    actions_taken: Mapped[list] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: ``{"received_at", "from", "body"}``, or NULL when there has been none.
    counter_notice: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text()), nullable=True
    )

    # Python-side timestamp defaults, as on ``ContentPack``: a server-side
    # default is not read back after an INSERT and a server-side ``onupdate``
    # expires the attribute, either of which turns building the API response
    # into a lazy refresh — a ``MissingGreenlet`` in an async session, not a
    # query.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=utcnow,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            _in_list("status", NOTICE_STATUSES), name="ck_content_notices_status"
        ),
        Index("ix_content_notices_status", "status"),
        Index("ix_content_notices_received_at", "received_at"),
    )
