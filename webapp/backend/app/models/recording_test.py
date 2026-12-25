"""A test of the bot: record, transcribe, summarise, attached to no session (D124).

A GM checks the whole recording pipeline without a real session to attach it
to (#824). The bot records a short sample in the campaign's voice channel
(D150: 30 seconds, stoppable early), hands the per-speaker WAVs over exactly as
it does for a session, and ``process_recording_test`` transcribes and
summarises them. One row is one run, and its stages are what the GM reads.

**It is not a session.** No number, no analytics, not in exports, and nothing
it produces reaches players: no notification, no Discord summary, no wiki
suggestions, no highlights, no storyline (D124). The only Discord posts are the
bot's own announcement ("Recording a test", D171) and its closing line.

**The audio is always deleted once it is transcribed** (D150), whatever the GM
chose. ``keep`` is about the *results* — transcript, summary and who was heard:

* ``keep`` true — the row stays, attached to no session, until a GM deletes it.
* ``keep`` false (the default in the page) — the page deletes the row when the
  GM closes the results, and ``sweep_recording_tests`` deletes any left older
  than a day, for a page that was never closed.

**Statuses.** ``recording`` → ``handing_over`` → ``transcribing`` →
``summarising`` → ``done``, or ``failed`` at any stage with ``failed_stage``
and a plain sentence in ``error`` (never a raw exception), or ``stopped`` — the
GM stopped it early before anyone had said anything, so there was nothing to
transcribe and nothing went wrong.

``stages`` is ``{stage: {"started_at", "finished_at"}}`` in ISO strings, so the
page can put a time against each tick without a column per stage.
``heard`` is ``{"speakers": [{"name", "seconds"}], "silent": [name, ...],
"unlinked": n}``: members named by their Wayside Table name, and anyone not
linked to Wayside Table counted rather than named.

TEXT + CHECK for the enumerations, per the house rule (see
``app.models.content_pack``).
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    func,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.content_pack import _in_list, utcnow

TEST_RECORDING = "recording"
TEST_HANDING_OVER = "handing_over"
TEST_TRANSCRIBING = "transcribing"
TEST_SUMMARISING = "summarising"
TEST_DONE = "done"
TEST_FAILED = "failed"
TEST_STOPPED = "stopped"

#: Every status, in the order a run moves through them.
RECORDING_TEST_STATUSES: tuple[str, ...] = (
    TEST_RECORDING,
    TEST_HANDING_OVER,
    TEST_TRANSCRIBING,
    TEST_SUMMARISING,
    TEST_DONE,
    TEST_FAILED,
    TEST_STOPPED,
)

#: The stages a run can fail at, which are the running statuses.
RECORDING_TEST_STAGES: tuple[str, ...] = (
    TEST_RECORDING,
    TEST_HANDING_OVER,
    TEST_TRANSCRIBING,
    TEST_SUMMARISING,
)

#: A run in one of these is over; the rest are still going.
FINISHED_STATUSES: frozenset[str] = frozenset({TEST_DONE, TEST_FAILED, TEST_STOPPED})

#: D150: "A 30-second sample the GM can stop early."
TEST_SECONDS = 30


class RecordingTest(Base):
    """One run of "Test the bot" for one campaign."""

    __tablename__ = "recording_tests"
    __table_args__ = (
        CheckConstraint(
            _in_list("status", RECORDING_TEST_STATUSES),
            name="ck_recording_tests_status",
        ),
        CheckConstraint(
            "failed_stage IS NULL OR "
            + _in_list("failed_stage", RECORDING_TEST_STAGES),
            name="ck_recording_tests_failed_stage",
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
    # The GM who ran it. SET NULL: a kept run outlives its GM's account, and
    # then says "someone" rather than disappearing.
    started_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    keep: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sql_text("false")
    )
    seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=TEST_SECONDS, server_default=sql_text("30")
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default=TEST_RECORDING, server_default=TEST_RECORDING
    )
    failed_stage: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The plain sentence the GM reads. Never a raw exception: those go to the
    # log, where the people who can act on them look.
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    stages: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sql_text("'{}'::jsonb")
    )
    heard: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    voice_channel: Mapped[str | None] = mapped_column(Text, nullable=True)
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When the per-speaker audio was deleted (D150: always, once transcribed,
    # or as soon as the run ends without getting that far).
    audio_deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
        nullable=False,
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
