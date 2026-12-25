"""Segment-aware lore chunking never splits a transcript mid-utterance (#335).

``chunk_text`` hard-cuts by character count with only a soft preference for a
paragraph or sentence boundary. Fed a persisted transcript, a cut can open a
chunk on half a sentence with no speaker attached, or close one mid-statement
so the extractor sees a claim that nobody actually made. ``TranscriptSegment``
rows (#335) carry the real utterance boundaries; ``chunk_segments``,
``sample_evenly_over_segments`` and ``chunk_transcript_for_extraction`` pack
those rows instead of raw characters, and ``render_segment_lines`` renders
them in the stored transcript's own format (including the ``[start-end]``
overlap form, #345).

Every test here would fail against a naive character-count chunker/sampler
applied to rendered segment lines, which is exactly the regression this file
guards.
"""

from app.models.transcript_segment import TranscriptSegment
from app.services import lore_service, transcript_assembly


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
    packing boundary, never two segments fused onto one line.

    ``overlap_segments=0`` here on purpose: this test is about the packing
    boundary itself, which the overlap feature (#335 follow-up) deliberately
    repeats a couple of lines across on purpose -- that property has its own
    dedicated test below, and mixing the two here would make this one no
    longer able to fail on a genuine mid-line split."""
    segments = [
        _seg(i, "GM", f"utterance text number {i:03d} with several more words")
        for i in range(30)
    ]

    chunks = lore_service.chunk_segments(segments, target_chars=200, overlap_segments=0)

    assert len(chunks) > 1, "the test needs at least one boundary to prove anything"
    all_lines = [line for chunk in chunks for line in chunk.split("\n")]
    assert len(all_lines) == len(segments)
    for i, segment in enumerate(sorted(segments, key=lambda s: s.seq)):
        assert segment.text in all_lines[i]


def test_segments_are_never_split_across_two_chunks():
    """If a segment's text were hard-cut across a chunk boundary, the first
    half would appear in one chunk and the second half in the next -- the
    extractor would see two unrelated, incomplete fragments instead of the one
    real statement a speaker made.

    ``overlap_segments=0``: with the overlap feature on, a segment can
    legitimately appear in two *adjacent* chunks verbatim -- that is not the
    defect this test guards against (a segment's text split *within* a
    single line), so the call is pinned to the non-overlapping case to keep
    "exactly one chunk" a meaningful assertion."""
    segments = [
        _seg(
            i,
            f"Player{i % 4}",
            f"START_{i:03d} " + ("filler word " * 15) + f"END_{i:03d}",
        )
        for i in range(25)
    ]

    chunks = lore_service.chunk_segments(segments, target_chars=400, overlap_segments=0)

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


# ── chunk_segments overlap (#335 follow-up) ──────────────────────────────────


def test_chunk_segments_overlap_carries_whole_segments_across_the_boundary():
    """``chunk_text`` repeats a slice of trailing characters at the top of the
    next chunk (``overlap_chars``) so an entity named right at a chunk edge is
    not stranded with no context on either side. ``chunk_segments`` dropped
    that property outright when it replaced the character chunker for
    sessions with rows -- every chunk boundary since has carried zero shared
    context. This pins down the replacement: each chunk after the first opens
    with the *whole*, verbatim last lines of the chunk before it -- never a
    partial line, and never merely "wherever the next segment happened to
    start"."""
    segments = [_seg(i, "GM", f"seg{i:03d}") for i in range(60)]

    chunks = lore_service.chunk_segments(segments, target_chars=300, overlap_segments=2)

    assert len(chunks) > 2, "need at least two boundaries to prove the overlap is real"
    for i in range(1, len(chunks)):
        prev_lines = chunks[i - 1].split("\n")
        this_lines = chunks[i].split("\n")
        carried = prev_lines[-2:]
        assert this_lines[: len(carried)] == carried


def test_the_default_actually_overlaps():
    """Named for what it asserts.

    It previously claimed to prove ``overlap_segments=0`` reproduces the old
    packing "exactly, not approximately" and then asserted only that the two
    differ — which is the opposite property. Renamed rather than re-scoped: two
    tests above already pin the zero case and the carrying behaviour, and what
    was actually missing was a guard that the *default* is not silently 0.
    """
    segments = [_seg(i, "GM", f"seg{i:03d}") for i in range(60)]

    with_zero = lore_service.chunk_segments(
        segments, target_chars=300, overlap_segments=0
    )
    default_call = lore_service.chunk_segments(segments, target_chars=300)

    assert with_zero != default_call, (
        "the default overlap must not be 0 — the whole point is that a chunk "
        "boundary carries shared context, and a default of 0 would restore the "
        "gap silently"
    )


def test_no_line_is_ever_cut_even_with_the_overlap_on():
    """The property the two tests above had to pin ``overlap_segments=0`` to keep
    meaningful — restored for the path that actually ships.

    Those tests assert "each segment appears in exactly one chunk", which the
    overlap makes false by design. But "no chunk boundary ever falls *inside* a
    line" must hold either way, and it is the property #335 exists for. With the
    default overlap nothing was checking it.
    """
    segments = [
        _seg(i, "GM", f"utterance text number {i:03d} with several more words")
        for i in range(60)
    ]
    whole_lines = set(lore_service.render_segment_lines(segments))

    chunks = lore_service.chunk_segments(segments, target_chars=300)

    assert len(chunks) > 1
    for chunk in chunks:
        for line in chunk.split("\n"):
            if not line.strip():
                continue
            assert line in whole_lines, f"a segment line was cut: {line!r}"


def test_overlap_never_pushes_a_chunk_past_the_budget():
    """A chunk that grew past ``target_chars`` because of the *overlap* would
    reintroduce the unbounded-prompt risk #335's own chunker exists to
    prevent, just via the overlap feature instead of a missing per-chunk
    check. The overlap must be dropped, not padded on top, whenever
    repeating it would blow the budget."""
    segments = [_seg(i, "GM", f"seg{i:03d}") for i in range(60)]

    chunks = lore_service.chunk_segments(segments, target_chars=300, overlap_segments=2)

    assert all(len(c) <= 300 for c in chunks)


# ── render_segment_lines matches the stored transcript's own format (#345) ──


def test_render_segment_lines_matches_the_stored_transcript_rendering():
    """The stored transcript renders a line that overlapped a different
    track's speech as ``[start-end]`` instead of ``[start]`` (#345).
    ``_render_segment_line`` used to always emit a single stamp, so a chunk's
    text differed from the transcript a GM was actually looking at for
    exactly the lines most likely to matter -- simultaneous speech.
    ``render_segment_lines`` must reproduce ``audio_service``'s own rendering
    byte-for-byte, including that range form."""
    alice = _seg(0, "Alice", "First line.", start=0.0)
    alice.end_seconds = 5.0
    bob = _seg(1, "Bob", "Interjects.", start=2.0)  # overlaps Alice's [0, 5)
    bob.end_seconds = 6.0
    carol = _seg(2, "Carol", "Later, alone.", start=20.0)
    carol.end_seconds = 21.0
    segments = [alice, bob, carol]

    expected = transcript_assembly.render_transcript_from_rows(segments)
    actual = "\n".join(lore_service.render_segment_lines(segments))

    assert actual == expected
    lines = actual.split("\n")
    assert "-" in lines[0].split("]")[0], "Alice's overlapping line must carry a range"
    assert "-" in lines[1].split("]")[0], "Bob's overlapping line must carry a range"
    assert (
        "-" not in lines[2].split("]")[0]
    ), "Carol's non-overlapping line must keep a single stamp"


# ── sample_evenly_over_segments (single-pass lore, #335 follow-up) ──────────


def test_sample_evenly_over_segments_never_cuts_inside_a_line():
    """``generate_session_lore_proposals``'s single-pass mode used to run
    ``llm_service.sample_evenly`` directly over the raw transcript
    *characters* -- exactly the mid-utterance cut #335 exists to prevent
    everywhere else. This reproduces a scenario that reliably produces a
    mid-line cut under the character-based sampler (confirmed below) and
    checks the segment-aware replacement never does: every non-marker line it
    keeps must be one segment's whole rendered line."""
    from app.services.llm_service import sample_evenly

    segments = [
        _seg(i, "GM", f"utterance text number {i:03d} with several more words")
        for i in range(60)
    ]
    full_lines = lore_service.render_segment_lines(segments)
    full_text = "\n".join(full_lines)

    naive = sample_evenly(full_text, 600)
    naive_lines = [
        line for line in naive.split("\n") if line.strip() and line.strip() != "[…]"
    ]
    assert any(line not in full_lines for line in naive_lines), (
        "the fixture must actually reproduce a mid-line cut under the "
        "character-based sampler for this test to mean anything"
    )

    sampled = lore_service.sample_evenly_over_segments(segments, 600)
    kept_lines = [
        line for line in sampled.split("\n") if line.strip() and line.strip() != "[…]"
    ]
    assert kept_lines, "the sample must keep something"
    for line in kept_lines:
        assert line in full_lines, f"not a whole rendered segment line: {line!r}"


def test_sample_evenly_over_segments_covers_the_whole_session():
    """Sampling evenly across the session is the entire reason this function
    exists instead of simply truncating -- a sample that only ever kept the
    first N segments would silently reintroduce the head-truncation defect
    #340 fixed for the character-based path, just for the single-pass
    pipeline specifically."""
    segments = [
        _seg(i, "GM", f"segment number {i:04d} with some more filler")
        for i in range(400)
    ]

    sampled = lore_service.sample_evenly_over_segments(segments, 2000)

    assert "segment number 0000" in sampled, "must keep material from the start"
    assert "segment number 0399" in sampled, "must keep material from the end"
    assert "segment number 0200" in sampled, "must keep material from the middle"


def test_sample_evenly_over_segments_returns_everything_when_it_fits():
    segments = [_seg(i, "GM", f"line {i}") for i in range(5)]

    sampled = lore_service.sample_evenly_over_segments(segments, 10_000)

    assert sampled == "\n".join(lore_service.render_segment_lines(segments))


def test_sample_evenly_over_segments_empty_input_returns_empty_string():
    assert lore_service.sample_evenly_over_segments([], 1000) == ""


def test_sample_evenly_over_segments_falls_back_to_both_ends_for_few_segments():
    """Too few segments to divide into the default 8 blocks meaningfully --
    the fallback must still never cut inside a line, and must still keep
    material from both the start and the end rather than just truncating
    from the front."""
    segments = [_seg(i, "GM", "word " * 40, start=float(i)) for i in range(3)]
    full_lines = lore_service.render_segment_lines(segments)

    sampled = lore_service.sample_evenly_over_segments(segments, 150)

    assert full_lines[0] in sampled, "must keep material from the start"
    assert full_lines[-1] in sampled, "must keep material from the end"
    for line in sampled.split("\n"):
        if line.strip() and line.strip() != "[…]":
            assert line in full_lines
