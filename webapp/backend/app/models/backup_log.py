"""BackupLog model — records each database backup attempt."""

import enum
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Enum, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class BackupStatus(str, enum.Enum):
    pending = "pending"
    success = "success"
    failed = "failed"


class BackupLog(Base):
    __tablename__ = "backup_logs"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("now()"),
        nullable=False,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    status: Mapped[BackupStatus] = mapped_column(
        Enum(BackupStatus, name="backupstatus"),
        server_default=text("'pending'"),
        nullable=False,
    )
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    destination: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
