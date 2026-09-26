"""ORM models for a campaign's Table rules & safety (CAMP-18, #121, lane 7).

Two tables, and the second is the reason this module has a docstring this long.

``SafetyEntry`` is one of the table's **lines** ("not in this game at all") or
**veils** ("can happen, off-screen"). Everyone in the campaign reads them; only
a GM writes them. ``created_by`` is the GM who wrote the entry, never whoever
suggested it, and there is deliberately **no provenance column**: an entry that
began as a suggestion is indistinguishable from one the GM thought of, which is
what the drawing asks for (not even "from a suggestion", ``lane6.html:518``).
Remove is a soft delete (``removed_at``) so it has an undo (D12).

``SafetySubmission`` is the one queue a GM works through: a suggested line or
veil, a "not sure", or a flagged **concern** (optionally about one session).
**It is anonymous, and the schema is what makes that true**, not a promise a
query keeps:

* **No column refers to a user.** Not the sender, not "the GM who read it", not
  a hash of either. There is nothing to join, so there is nothing a future
  query, an admin with ``psql``, a backup or an export can recover.
* **No request metadata** — no IP, user agent, session or request id.
* **A day, not a moment** (T3(a)). ``submitted_on`` is a ``DATE`` in the
  campaign's timezone, which is all the GM's page shows ("· Tuesday"). A
  ``timestamptz`` would let a GM line a submission up against who was online,
  or who had just picked up their phone at the table. Rows of one day are
  listed by their random ``id``, so even the order inside a day says nothing.
* **Nothing expires it** (T11(a)). A submission waits until a GM adds it as an
  entry or dismisses it; either deletes the row. A timer would be a sweep in
  ``app/retention.py`` keyed on ``submitted_on`` — there is none on purpose: a
  concern deleted because nobody read it in time is worse than one kept.

``test_safety_anonymity`` holds the schema to this (no foreign key to
``users``, no timestamp column), and the endpoint that writes a row keeps the
sender out of the logs and the notification — see ``app.routers.safety``.

Neither table is ever AI context: nothing in the summarisation or wiki pipeline
reads them.

TEXT + CHECK for ``kind``, per the house rule (see ``app.models.content_pack``).
"""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    func,
)
from sqlalchemy import text as sql_text  # ``text`` is a column name below
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.content_pack import _in_list, utcnow

SAFETY_LINE = "line"
SAFETY_VEIL = "veil"
#: What the table has agreed: "not in this game at all", "can happen, off-screen".
SAFETY_ENTRY_KINDS: tuple[str, ...] = (SAFETY_LINE, SAFETY_VEIL)

SAFETY_UNSURE = "unsure"
SAFETY_CONCERN = "concern"
#: What a member can send: a suggested line or veil, "Not sure", or a flag.
SAFETY_SUBMISSION_KINDS: tuple[str, ...] = (
    SAFETY_LINE,
    SAFETY_VEIL,
    SAFETY_UNSURE,
    SAFETY_CONCERN,
)


class SafetyEntry(Base):
    """One line or veil the table has agreed. A GM's to write."""

    __tablename__ = "safety_entries"
    __table_args__ = (
        CheckConstraint(
            _in_list("kind", SAFETY_ENTRY_KINDS), name="ck_safety_entries_kind"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # The order within its list; a new entry goes to the end.
    sort: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=sql_text("0")
    )
    # The GM who wrote it. SET NULL: the entry is the table's, not theirs, so
    # it outlives their account unchanged (and is never shown).
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
        nullable=False,
    )
    # Removed with an undo (D12). Null while it stands.
    removed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class SafetySubmission(Base):
    """One anonymous suggestion or concern, waiting for a GM.

    Read the module docstring before adding a column. Every column here is
    one the sender could be found by; the list is short on purpose.
    """

    __tablename__ = "safety_submissions"
    __table_args__ = (
        CheckConstraint(
            _in_list("kind", SAFETY_SUBMISSION_KINDS),
            name="ck_safety_submissions_kind",
        ),
    )

    # Random (uuid4), so ordering by it inside a day says nothing about which
    # came first.
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # What a concern is about ("About Session 13"). SET NULL: the concern
    # outlives the session, and reads as about no session in particular.
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # The day it was sent, in the campaign's timezone (T3). A day, never a
    # moment: see the module docstring.
    submitted_on: Mapped[date] = mapped_column(Date, nullable=False)
