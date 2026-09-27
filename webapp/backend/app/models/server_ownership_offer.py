"""ORM model for an offer to hand the server itself on (D68, IS-397, lane 9 A).

Modelled on :mod:`app.models.campaign_ownership_offer`, minus a ``campaign_id``:
a server has exactly one owner, not one per campaign, so there is nothing to
partition the "one open offer" rule by. **At most one open offer, full
stop**, enforced by the partial unique index
``uq_server_ownership_offers_one_open`` (``WHERE resolved_at IS NULL``) on
``from_user_id`` — in practice the same thing, since ``from_user_id`` can only
ever be the current owner (``users.is_server_owner`` is itself
uniquely-indexed).

**Expiry is lazy**, exactly as a campaign's offer is: nothing scans for stale
rows. ``ownership_service`` resolves an offer as ``expired`` the moment it is
read or acted on past ``expires_at``.

Reuses ``OFFER_OUTCOMES`` from the campaign model rather than redefining the
same four strings — the CHECK in the migration is what actually constrains the
column, and both tables' CHECKs list the same four values.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.campaign_ownership_offer import OFFER_OUTCOMES
from app.models.content_pack import _in_list


class ServerOwnershipOffer(Base):
    """The server's owner offering ownership to another administrator."""

    __tablename__ = "server_ownership_offers"
    __table_args__ = (
        CheckConstraint(
            _in_list("outcome", OFFER_OUTCOMES),
            name="ck_server_ownership_offers_outcome",
        ),
        CheckConstraint(
            "(resolved_at IS NULL) = (outcome IS NULL)",
            name="ck_server_ownership_offers_resolved",
        ),
        CheckConstraint(
            "from_user_id <> to_user_id",
            name="ck_server_ownership_offers_not_self",
        ),
        Index(
            "uq_server_ownership_offers_one_open",
            "from_user_id",
            unique=True,
            postgresql_where=text("resolved_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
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
