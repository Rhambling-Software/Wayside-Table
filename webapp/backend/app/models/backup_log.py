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
    # Two facts, two columns (#753). ``destination`` is where the dump is on
    # *this* server — a path something here can open — and nothing else.
    # ``remote_destination`` is where it was shipped (#414), already redacted
    # by ``backup_offsite_service.redact_remote``: worth showing a person, but
    # never a path. Before #753 a shipped backup wrote the remote spec over the
    # local path in ``destination``, so a row migrated from then has only the
    # remote and ``destination`` NULL — every reader must allow for that.
    destination: Mapped[str | None] = mapped_column(Text, nullable=True)
    remote_destination: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Where the audio snapshot landed, beside the dump (#795, IS-396). Only
    # written when ``include_audio`` produced one — the same condition that
    # appends it to the shipped artefact list. A row from before this column
    # existed has none, and its path is instead derived from ``destination``
    # by ``backup_offsite_service.derive_audio_archive_path``.
    audio_archive_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Where the uploaded-media snapshot landed, beside the dump (#795,
    # IS-396). Only written when ``include_media`` produced one. Unlike
    # ``audio_archive_path``, nothing derives this for an older row — a media
    # snapshot did not exist before ``include_media`` did, so there is no
    # naming scheme predating this column to reverse-engineer.
    media_archive_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
