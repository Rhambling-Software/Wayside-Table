"""ORM model for a campaign import, read by the worker (#1054, D281).

An import's upload is received by the backend and read by the worker, which
has the memory to parse it. This row is what joins the two, and what the
page that started the import follows: ``receiving`` while the file arrives,
``waiting`` for the worker, ``working`` while it is read, then ``done`` (with
the answer the import gives, ``result``) or ``failed`` (with the sentence and
the HTTP status the import would have answered, ``detail`` and
``status_code``).

It is also where the limits on imports are counted (two at once on a server,
one for a person: ``app.services.import_jobs``), so they hold across every
backend process and for a file that is waiting as much as for one arriving.

``status`` is TEXT with a CHECK, not a PG enum, as ``generation_results`` is:
a new state needs no type migration. ``campaign_id`` is the campaign the
import made, and ``planned_campaign_id`` the id it was to have, chosen before
a file is written under it: a worker that dies mid-import leaves that id
behind, which is how its files are found and removed. No foreign key on it,
since for most of its life there is no such campaign.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

IMPORT_RECEIVING = "receiving"
IMPORT_WAITING = "waiting"
IMPORT_WORKING = "working"
IMPORT_DONE = "done"
IMPORT_FAILED = "failed"
IMPORT_KIND = "import"
CLONE_KIND = "clone"
IMPORT_KINDS = (IMPORT_KIND, CLONE_KIND)
IMPORT_STATUSES = (
    IMPORT_RECEIVING,
    IMPORT_WAITING,
    IMPORT_WORKING,
    IMPORT_DONE,
    IMPORT_FAILED,
)
#: The states that hold a place in the limits.
IMPORT_LIVE = (IMPORT_RECEIVING, IMPORT_WAITING, IMPORT_WORKING)


class ImportJob(Base):
    """One campaign import, from its upload to its answer (#1054)."""

    __tablename__ = "import_jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Who started it, and the only person (with an administrator) who may
    # read it.
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # While the file arrives: the last time a piece of it did. An upload that
    # has said nothing for longer than the stall bound allows is dead, and
    # holds no place.
    heartbeat_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # When the worker took it up, and when it ended (either way).
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The most the archive may unpack to: the import limit as it stood when
    # the file was received, so the worker reads it under the limit it was
    # taken under.
    limit_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    planned_campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="SET NULL"),
        nullable=True,
    )
    # ``ImportResponse`` as the route answered it before #1054.
    result: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text(), none_as_null=True), nullable=True, default=None
    )
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What the job is: a posted file ("import") or "Start a new campaign from
    # this one" ("clone", #125). A clone's choices are kept here so the sweep
    # can queue it again: it has no upload for ``read_import`` to find.
    kind: Mapped[str] = mapped_column(
        Text, nullable=False, default=IMPORT_KIND, server_default=IMPORT_KIND
    )
    clone_args: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text(), none_as_null=True), nullable=True, default=None
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('receiving', 'waiting', 'working', 'done', 'failed')",
            name="ck_import_jobs_status",
        ),
        CheckConstraint("kind IN ('import', 'clone')", name="ck_import_jobs_kind"),
        Index("ix_import_jobs_user_created", "user_id", "created_at"),
        Index("ix_import_jobs_status", "status"),
    )
