"""ORM model for a person's passkeys (#1148, part 3)."""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

MAX_PASSKEY_NAME = 60


class UserPasskey(Base):
    """The public half of a passkey. There is nothing secret here: the private
    half never leaves the person's device."""

    __tablename__ = "user_passkeys"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    credential_id: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    public_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    # Goes up with each use on devices that count; 0 for ever on those that
    # don't. One that goes back means a copied key, and is refused.
    sign_count: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("credential_id", name="uq_user_passkeys_credential_id"),
        CheckConstraint(
            f"char_length(name) BETWEEN 1 AND {MAX_PASSKEY_NAME}",
            name="ck_user_passkeys_name",
        ),
        Index("ix_user_passkeys_user_id", "user_id"),
    )
