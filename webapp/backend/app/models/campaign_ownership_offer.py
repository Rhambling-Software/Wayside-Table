"""ORM model for an offer to transfer a campaign's ownership (#644).

Ownership moves only when the recipient accepts. An offer is a row the owner
creates, and it ends in exactly one of four ways, recorded in ``outcome``:
``accepted``, ``declined``, ``cancelled`` or ``expired``. Resolved rows are kept
as the record of what was offered to whom; the audit log carries the same
events, but this is what the "one open offer" rule is enforced against.

**At most one open offer per campaign**, enforced by the partial unique index
``uq_campaign_ownership_offers_one_open`` (``WHERE resolved_at IS NULL``) rather
than by a check in the service. Two owners' tabs racing to offer to two
different members would both pass a "no open offer" read; only the index
refuses the second.

**Expiry is lazy.** Nothing scans for stale offers. ``ownership_service``
resolves an offer as ``expired`` the moment it is read or acted on after
``expires_at``, so an expired offer can never be accepted and never shows as
pending, without a Celery job whose failure would leave one open for ever.

TEXT + CHECK rather than a PG enum for ``outcome``, per the house rule — see
:mod:`app.models.content_pack`.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.content_pack import _in_list

#: How an offer ended. Must match the CHECK in migration ``e4f5a6b7c8da`` — a
#: test compares them.
OFFER_OUTCOMES = ("accepted", "declined", "cancelled", "expired")


class CampaignOwnershipOffer(Base):
    """The owner of a campaign offering ownership to another member."""

    __tablename__ = "campaign_ownership_offers"
    __table_args__ = (
        # Named as the migration names them, so a create_all schema (the test
        # suite's) and a migrated one agree.
        CheckConstraint(
            _in_list("outcome", OFFER_OUTCOMES),
            name="ck_campaign_ownership_offers_outcome",
        ),
        # Resolved means both, open means neither: an outcome with no time, or
        # a time with no outcome, is a row no reader can interpret.
        CheckConstraint(
            "(resolved_at IS NULL) = (outcome IS NULL)",
            name="ck_campaign_ownership_offers_resolved",
        ),
        CheckConstraint(
            "from_user_id <> to_user_id",
            name="ck_campaign_ownership_offers_not_self",
        ),
        Index(
            "uq_campaign_ownership_offers_one_open",
            "campaign_id",
            unique=True,
            postgresql_where=text("resolved_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    # CASCADE on both people. An offer is not history anyone needs once either
    # account is gone — the audit log keeps the record — and RESTRICT here
    # would make an old, long-resolved offer block an account deletion.
    from_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    to_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    outcome: Mapped[str | None] = mapped_column(Text, nullable=True)
