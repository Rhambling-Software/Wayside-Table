"""Segment-aware lore chunking never splits a transcript mid-utterance (#335).

``chunk_text`` hard-cuts by character count with only a soft preference for a
paragraph or sentence boundary. Fed a persisted transcript, a cut can open a
chunk on half a sentence with no speaker attached, or close one mid-statement
so the extractor sees a claim that nobody actually made. ``TranscriptSegment``
rows (#335) carry the real utterance boundaries; ``chunk_segments`` and
``chunk_transcript_for_extraction`` pack those rows instead of raw characters.

Every test here would fail against a naive character-count chunker applied to
rendered segment lines, which is exactly the regression this file guards.
"""

from app.models.transcript_segment import TranscriptSegment
from app.services import lore_service


def _seg(seq: int, speaker: str, text: str, start: float = 0.0) -> TranscriptSegment:
    return TranscriptSegment(
        session_id=None,
        seq=seq,
        track_owner_id=str(seq),
        speaker_label=speaker,
        start_seconds=start,
        end_seconds=start + 1.0,
        text=text,
    )


def test_no_chunk_boundary_falls_inside_a_segment_line():
    """A chunk boundary landing inside a segment's own text truncates a
    speaker's statement, or opens the next chunk on an orphaned fragment with
    no speaker attached. Rebuilding every chunk back into lines must reproduce
    exactly one whole line per segment -- never a partial one split by the
    packing boundary, never two segments fused onto one line."""
    segments = [
        _seg(i, "GM", f"utterance text number {i:03d} with several more words")
        for i in range(30)
    ]

    chunks = lore_service.chunk_segments(segments, target_chars=200)

    assert len(chunks) > 1, "the test needs at least one boundary to prove anything"
    all_lines = [line for chunk in chunks for line in chunk.split("\n")]
    assert len(all_lines) == len(segments)
    for i, segment in enumerate(sorted(segments, key=lambda s: s.seq)):
        assert segment.text in all_lines[i]


def test_segments_are_never_split_across_two_chunks():
    """If a segment's text were hard-cut across a chunk boundary, the first
    half would appear in one chunk and the second half in the next -- the
    extractor would see two unrelated, incomplete fragments instead of the one
    real statement a speaker made."""
    segments = [
        _seg(
            i,
            f"Player{i % 4}",
            f"START_{i:03d} " + ("filler word " * 15) + f"END_{i:03d}",
        )
        for i in range(25)
    ]

    chunks = lore_service.chunk_segments(segments, target_chars=400)

    assert len(chunks) > 1
    for i in range(25):
        start_marker, end_marker = f"START_{i:03d}", f"END_{i:03d}"
        holding_chunks = [c for c in chunks if start_marker in c]
        assert len(holding_chunks) == 1
        assert end_marker in holding_chunks[0]


def test_oversized_single_segment_becomes_its_own_chunk():
    """A single utterance longer than the whole chunk budget (a long GM
    monologue transcribed as one segment) must not make the packer loop
    forever waiting for it to fit, and must not be silently dropped for being
    'too big to pack' -- either way, the material inside it would never reach
    the extractor."""
    huge_text = "word " * 5000
    segments = [_seg(0, "GM", huge_text), _seg(1, "Player", "short reply")]

    chunks = lore_service.chunk_segments(segments, target_chars=500)

    assert len(chunks) == 2
    assert huge_text in chunks[0]
    assert "short reply" in chunks[1]


def test_no_segment_rows_falls_back_to_chunk_text():
    """Sessions recorded before #335 have no TranscriptSegment rows -- the
    migration deliberately did not backfill them. If the segment-aware path
    ran unconditionally, lore extraction would silently stop producing any
    chunks -- and therefore any lore -- for every session recorded before this
    feature shipped. This is the regression guard that matters most."""
    summary = "A short summary of the session."
    transcript = "Some transcript text goes here. " * 500
    expected = lore_service.chunk_text(f"{summary}\n\n{transcript}".strip())

    for empty_segments in ([], None):
        chunks = lore_service.chunk_transcript_for_extraction(
            summary, transcript, empty_segments
        )
        assert chunks == expected
        assert chunks, "the fallback must still produce chunks, not none"


def test_segments_are_preferred_over_the_fallback_when_present():
    """When rows exist, the caller must get the segment-packed chunks, not
    the character-count fallback -- otherwise persisting rows in #335 bought
    nothing for lore chunking, which is the exact gap this closes."""
    segments = [_seg(i, "GM", f"Line {i}") for i in range(5)]

    chunks = lore_service.chunk_transcript_for_extraction(None, None, segments)

    assert chunks == lore_service.chunk_segments(segments)


def test_summary_becomes_its_own_leading_chunk_alongside_segments():
    """The summary carries context the transcript segments alone do not
    (session title context, GM framing) and must not be silently dropped once
    a session has segment rows."""
    segments = [_seg(0, "GM", "Something happened.")]

    chunks = lore_service.chunk_transcript_for_extraction(
        "Session summary text.", "ignored raw transcript", segments
    )

    assert chunks[0] == "Session summary text."
    assert chunks[1:] == lore_service.chunk_segments(segments)
