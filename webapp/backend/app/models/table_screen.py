"""A shared screen: a TV or tablet the table reads, paired by a code (#1552).

``docs/design/shared-screen.md`` is the contract. A screen has no user. It holds
a secret token (only its sha256 is stored) and a short pairing code the GM types
in Table mode; once paired it is tied to one session and shows that session's
newest reveal made to ``screen``. It is display-only.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class TableScreen(Base):
    __tablename__ = "table_screens"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # sha256 of the screen's secret, never the secret.
    token_hash: Mapped[str] = mapped_column(Text, nullable=False)
    # The pairing code: unique while set; cleared when paired.
    code: Mapped[str | None] = mapped_column(Text, nullable=True)
    code_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=True
    )
    paired_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    paired_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # "Screen 1", "Screen 2"... within the session.
    number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_table_screens_token_hash"),
        UniqueConstraint("code", name="uq_table_screens_code"),
        Index(
            "ix_table_screens_session_live",
            "session_id",
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )
