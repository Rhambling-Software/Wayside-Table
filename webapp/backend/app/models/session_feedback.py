"""One star and one wish about a session, from one person (#727, IS-213).

The prompt is the whole design, so it is worth writing down: *"Session 13, last
night: one star, one wish? A line each, for Dana. Not required, and gone from
here tomorrow either way."* It is asked **once**, on Home, the day after a
session, and never again — a row in this table is what makes "never again"
true, which is why a refusal is stored as loudly as an answer.

Three states, one table:

* ``star`` and/or ``wish`` set — an answer.
* both NULL with ``dismissed = TRUE`` — "Not this time". Not an absence: the
  whole point of IS-216 is that the prompt does not come back, and a missing
  row is indistinguishable from "we have not asked yet".
* no row at all — never asked, or asked and the window closed unanswered. The
  prompt is gone either way, because it is bounded by the session's age rather
  than by anything stored here.

``signed`` is the promise the prompt makes. The GM's read
(``GET /api/sessions/{id}/feedback``) returns a name **only** where this is
true — "without names, unless you put yours in" — and the rule lives in the
service that builds that response, not in the client. The row keeps
``user_id`` regardless, because the uniqueness rule above needs it and because
an unsigned line is unattributed, not anonymous: it is still subject to the
same account deletion and erasure paths as anything else a person wrote.

Five hundred characters each, enforced by a CHECK as well as by the request
schema. "A line each" is the instruction; the cap is there so a paste of a
whole session's notes is refused at the boundary rather than stored.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.content_pack import utcnow

#: The cap on each of the two lines, shared with ``app.schemas.session_feedback``
#: so the request schema and the CHECK cannot drift apart.
MAX_FEEDBACK_LENGTH = 500


class SessionFeedback(Base):
    """One person's answer to (or refusal of) the star-and-wish prompt."""

    __tablename__ = "session_feedback"
    __table_args__ = (
        # Once per person per session — the "never nagged" rule, kept by the
        # database rather than by a check the write path could forget.
        UniqueConstraint(
            "session_id", "user_id", name="uq_session_feedback_session_user"
        ),
        CheckConstraint(
            f"star IS NULL OR char_length(star) <= {MAX_FEEDBACK_LENGTH}",
            name="ck_session_feedback_star_length",
        ),
        CheckConstraint(
            f"wish IS NULL OR char_length(wish) <= {MAX_FEEDBACK_LENGTH}",
            name="ck_session_feedback_wish_length",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    star: Mapped[str | None] = mapped_column(Text, nullable=True)
    wish: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "Put your name to it." False is the default the prompt shows.
    signed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # True for "Not this time". Excluded from the GM's read entirely: a refusal
    # is feedback about the prompt, not about the session.
    dismissed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
        nullable=False,
    )
