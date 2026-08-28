"""Schemas for the per-speaker transcript QA query (#335).

Read-only. This reflects what is already in ``transcript_segments``; nothing a
client sends can change it.
"""

from pydantic import BaseModel


class SpeakerTranscriptStats(BaseModel):
    """One speaker's transcribed footprint in a session, per ``transcript_segments``."""

    track_owner_id: str
    speaker_label: str

    segment_count: int
    """How many transcribed utterances this speaker/track produced."""

    spoken_seconds: float
    """Sum of ``end_seconds - start_seconds`` across this speaker's segments.

    Transcript-derived, not audio-derived (see ``transcript_qa_service``'s
    module docstring) — silence a speaker sat through mid-recording is not
    counted, and a track with real speech that Whisper failed to transcribe
    contributes nothing here either.
    """

    first_seconds: float
    last_seconds: float
    """The first and last timestamps this speaker's segments span, in seconds
    from the start of the recording."""

    model_config = {"from_attributes": True}
