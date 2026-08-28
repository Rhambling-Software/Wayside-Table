"""Per-speaker QA over a session's persisted transcript rows (#335).

#335's last unmet criterion: a query a GM can run against ``transcript_segments``
to sanity-check a recording — the motivating case being a track that captured
forty minutes of speech and produced zero transcribed segments, which nothing
in the pipeline surfaces on its own.

Honest limitation, worth stating plainly rather than glossing over: this reads
only the *transcript* rows, which exist only for speech Whisper actually
returned a segment for. The *audio* duration captured per track is not stored
anywhere alongside them. So this answers "how much did each speaker's
transcript contain" — it can show a track with an oddly low segment count or
spoken duration relative to the others — but it cannot by itself answer "was
this track transcribed at all when it had speech in the recording". Confirming
that requires listening to (or re-processing) the source audio; this query can
only raise the suspicion, not resolve it.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transcript_segment import TranscriptSegment
from app.schemas.transcript_qa import SpeakerTranscriptStats


async def get_speaker_transcript_stats(
    db: AsyncSession, session_id: uuid.UUID
) -> list[SpeakerTranscriptStats]:
    """Per-speaker segment counts and spoken duration for one session.

    Grouped by ``(track_owner_id, speaker_label)`` rather than either alone:
    a speaker's label can legitimately change mid-session (a rename, a
    mid-campaign character swap), and grouping on the label alone would
    silently merge two different people who happened to share one. Ordered by
    first appearance (``first_seconds``), track owner as a stable tiebreaker,
    so the result reads in the order the session actually happened and never
    reshuffles between calls.

    Returns an empty list for a session with no rows — including every
    session recorded before #335 (rows were deliberately not backfilled) and
    a session whose recording produced no transcribed speech at all.
    """
    stmt = (
        select(
            TranscriptSegment.track_owner_id,
            TranscriptSegment.speaker_label,
            func.count().label("segment_count"),
            func.sum(
                TranscriptSegment.end_seconds - TranscriptSegment.start_seconds
            ).label("spoken_seconds"),
            func.min(TranscriptSegment.start_seconds).label("first_seconds"),
            func.max(TranscriptSegment.end_seconds).label("last_seconds"),
        )
        .where(TranscriptSegment.session_id == session_id)
        .group_by(TranscriptSegment.track_owner_id, TranscriptSegment.speaker_label)
        .order_by(
            func.min(TranscriptSegment.start_seconds),
            TranscriptSegment.track_owner_id,
        )
    )
    rows = (await db.execute(stmt)).all()
    return [
        SpeakerTranscriptStats(
            track_owner_id=row.track_owner_id,
            speaker_label=row.speaker_label,
            segment_count=row.segment_count,
            spoken_seconds=row.spoken_seconds or 0.0,
            first_seconds=row.first_seconds,
            last_seconds=row.last_seconds,
        )
        for row in rows
    ]
