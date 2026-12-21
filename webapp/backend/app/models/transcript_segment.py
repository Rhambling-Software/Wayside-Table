"""Per-utterance transcript rows (#335).

The transcript was persisted as a single flat ``Text`` column, and four separate
places re-parsed that text with a regex or by character offset to get at the
structure that had just been thrown away:

* member erasure regex-parsed the blob to find and scrub a speaker's lines
* highlight quotes were validated by substring match, while the ``speaker`` and
  ``timestamp_ref`` stored on each row were LLM-asserted and never checked
* lore chunking cut the blob by character count, so a chunk could open with an
  unattributed fragment
* the GM edits the raw blob in the UI, and a hand edit could break the erasure
  regex silently

That made the *rendering format* a load-bearing data contract: changing how a
line looks risked breaking erasure. Rows make the structure the source of truth
and the text a view of it, so the format can change freely — and the checks that
used to be string matching become queries.

``track_owner_id`` is the Discord user id that owned the audio file, carried
through from capture. It is the authoritative attribution key (#342): the
speaker label is derived from it, never the other way round, which is what makes
a server-side relabelling detectable rather than silently authoritative.
"""

import uuid

from sqlalchemy import Float, ForeignKey, Index, Integer, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class TranscriptSegment(Base):
    """One transcribed utterance, attributed to the track it came from."""

    __tablename__ = "transcript_segments"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Position within the session, assigned after the cross-speaker merge. The
    # rendered transcript is these rows in `seq` order, so a renderer never has
    # to re-derive ordering — and a reader can tell "the model cited line 412"
    # apart from "the model cited a timestamp that happens to collide".
    seq: Mapped[int] = mapped_column(Integer, nullable=False)

    # Discord user id of the track this came from. Authoritative for attribution.
    track_owner_id: Mapped[str] = mapped_column(Text, nullable=False)
    # The label as it appears in the rendered transcript, resolved by
    # speaker_service — a character name, a display name, or the reserved GM.
    speaker_label: Mapped[str] = mapped_column(Text, nullable=False)

    start_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    end_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)

    # Per-word timings within this utterance (#352):
    # ``[{"word", "start", "end", "interpolated"}]``, in seconds on the session
    # timeline, in spoken order. The same shape for every provider — the
    # bundled server's forced alignment, a managed API's word list, and the
    # interpolation used when neither is available.
    #
    # ``NULL`` means *this run recorded no words*, not "this utterance had
    # none": every session transcribed before #352, and nothing is backfilled,
    # because the words were never measured and inventing them would put an
    # estimate in the one column whose purpose is to tell measured from
    # estimated. That is what ``interpolated`` carries per word — a reader
    # deciding whether a citation can be trusted to the second checks it, and
    # anything that presents a timestamp to a GM must.
    words: Mapped[list | None] = mapped_column(JSONB, nullable=True)

    # The voice a room recording's line came from (#1541), so naming the voices
    # again can start over from the same lines. NULL for a Discord recording
    # and for typed chat.
    voice_number: Mapped[int | None] = mapped_column(Integer, nullable=True)

    session: Mapped["Session"] = relationship(  # noqa: F821
        "Session", back_populates="transcript_segments"
    )

    __table_args__ = (
        Index("ix_transcript_segments_session_seq", "session_id", "seq"),
        Index("ix_transcript_segments_session_owner", "session_id", "track_owner_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"<TranscriptSegment session={self.session_id} seq={self.seq} "
            f"speaker={self.speaker_label!r}>"
        )
