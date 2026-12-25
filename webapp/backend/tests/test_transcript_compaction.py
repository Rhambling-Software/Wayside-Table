"""Same-speaker runs are merged before prompting (#341).

`[HH:MM:SS] Name: ` costs 10-14 tokens per line and a session runs to roughly
1,700 lines, so about a third of a full-transcript prompt is spent repeating who
is talking. Speech clusters — a person says several things in a row far more
often than speakers strictly alternate — so merging runs removes both the
repeated stamp and the repeated name.

The constraint that shapes the whole design: beat evidence cites timestamps and
the validator resolves them against the transcript, so every stamp left in the
output has to remain a real line start, and the model must be shown exactly the
text the validator will index.
"""

from app.services import beat_service
from app.services.transcript_assembly import compact_transcript


def _t(*lines):
    return "\n".join(lines)


def test_consecutive_lines_from_one_speaker_become_one():
    out = compact_transcript(
        _t(
            "[00:00:01] Kira: I open the door.",
            "[00:00:04] Kira: Carefully.",
            "[00:00:09] Bryn: Too late.",
        )
    )

    assert out == _t(
        "[00:00:01] Kira: I open the door. Carefully.",
        "[00:00:09] Bryn: Too late.",
    )


def test_the_run_keeps_its_first_timestamp():
    # Load-bearing: the retained stamp has to be a real line start, or a beat
    # citing it resolves to nothing and the event is discarded as invented.
    out = compact_transcript(
        _t("[00:10:00] GM: One.", "[00:10:10] GM: Two.", "[00:10:20] GM: Three.")
    )

    assert out == "[00:10:00] GM: One. Two. Three."


def test_a_long_monologue_is_not_collapsed_to_one_moment():
    """The cap that makes compaction safe for the beat pipeline.

    Merging without a time bound turns a five-minute GM monologue into a single
    line at one timestamp: every beat drawn from it shares a start time, so
    ordering inside it is lost, and cited evidence can sit minutes from the
    moment it describes. Half a minute is finer than the ranges beats work in.
    """
    out = compact_transcript(
        _t(
            "[00:10:00] GM: The door opens.",
            "[00:10:20] GM: Beyond it, a stair.",
            "[00:11:00] GM: At the bottom, a light.",
            "[00:15:00] GM: And then it moves.",
        )
    )

    assert out.splitlines() == [
        "[00:10:00] GM: The door opens. Beyond it, a stair.",
        "[00:11:00] GM: At the bottom, a light.",
        "[00:15:00] GM: And then it moves.",
    ]


def test_alternating_speakers_are_untouched():
    text = _t(
        "[00:00:01] Kira: A.",
        "[00:00:02] Bryn: B.",
        "[00:00:03] Kira: C.",
    )
    assert compact_transcript(text) == text


def test_a_speaker_returning_later_starts_a_new_run():
    out = compact_transcript(
        _t(
            "[00:00:01] Kira: A.",
            "[00:00:02] Kira: B.",
            "[00:00:03] Bryn: interruption",
            "[00:00:04] Kira: C.",
        )
    )

    assert out == _t(
        "[00:00:01] Kira: A. B.",
        "[00:00:03] Bryn: interruption",
        "[00:00:04] Kira: C.",
    )


def test_lines_that_do_not_parse_pass_through_and_break_the_run():
    # A GM may hand-edit the transcript. Nothing here may mangle their text.
    out = compact_transcript(
        _t(
            "[00:00:01] Kira: A.",
            "-- the party takes a break --",
            "[00:00:40] Kira: B.",
        )
    )

    assert out == _t(
        "[00:00:01] Kira: A.",
        "-- the party takes a break --",
        "[00:00:40] Kira: B.",
    )


def test_empty_transcript_is_empty():
    assert compact_transcript("") == ""


# ── Overlap ranges survive compaction (#345) ─────────────────────────────────


def test_a_run_containing_a_range_compacts_into_first_start_last_known_end():
    # The middle line was not itself overlapping anyone, so it carries no range
    # and does not move the merged end — only lines that showed a range
    # contribute one.
    out = compact_transcript(
        _t(
            "[00:10:00-00:10:25] Kira: One overlapped.",
            "[00:10:05] Kira: Two, not overlapped.",
            "[00:10:30] Bryn: Three.",
        )
    )

    assert out == _t(
        "[00:10:00-00:10:25] Kira: One overlapped. Two, not overlapped.",
        "[00:10:30] Bryn: Three.",
    )


def test_the_merged_range_keeps_the_largest_end_seen_in_the_run():
    out = compact_transcript(
        _t(
            "[00:10:00-00:10:05] Kira: One.",
            "[00:10:06-00:10:20] Kira: Two, bigger overlap.",
        )
    )

    assert out == "[00:10:00-00:10:20] Kira: One. Two, bigger overlap."


def test_a_run_with_no_range_anywhere_still_emits_a_single_stamp():
    # Unchanged behaviour: nothing here overlapped, so no line carries a range.
    out = compact_transcript(_t("[00:10:00] GM: One.", "[00:10:10] GM: Two."))

    assert out == "[00:10:00] GM: One. Two."


# ── The property the beat pipeline depends on ────────────────────────────────


def test_every_remaining_stamp_still_indexes_to_a_real_line():
    """The validator's index must resolve every stamp the model can see.

    This is why timestamps are merged rather than coarsened into per-block
    headers: a block stamp would let a citation say only "somewhere in these 30
    seconds", across several speakers, which is exactly the verification the
    beat pipeline exists to provide.
    """
    text = _t(
        "[00:00:01] Kira: A.",
        "[00:00:02] Kira: B.",
        "[00:00:30] Bryn: C.",
        "[00:01:00] GM: D.",
        "[00:01:05] GM: E.",
    )

    compacted = compact_transcript(text)
    index = beat_service.build_transcript_index(compacted)

    for line in compacted.splitlines():
        stamp = beat_service.LINE_RE.match(line).group(1)
        assert beat_service.parse_timestamp(stamp) in index


def test_the_merged_line_keeps_its_speaker_for_attribution_checks():
    compacted = compact_transcript(_t("[00:00:01] Kira: A.", "[00:00:02] Kira: B."))
    index = beat_service.build_transcript_index(compacted)

    assert index[1][0].speaker == "Kira"
    assert index[1][0].text == "A. B."


# ── Measured reduction ───────────────────────────────────────────────────────


def test_compaction_is_worth_doing_on_a_realistic_transcript():
    """A regression guard on the saving, not a prediction of it.

    Measured across seven real production transcripts (672k chars total), the
    saving was **10.9%** — 9-13% each, roughly 1,900-5,100 tokens per session.
    That is well under the ~35% the issue estimated, because the estimate
    assumed merging would collapse far more lines than speech actually clusters
    into: line counts fell 24-30%, not most of the way.

    The synthetic transcript below is more favourable than reality (uniform
    3-line runs, short utterances), so its threshold is looser than the real
    figure and is here to catch a regression, not to assert the real saving.
    """
    lines = []
    speakers = ["Kira", "Bryn", "GM", "Tam"]
    for i in range(600):
        speaker = speakers[(i // 3) % len(speakers)]
        # ~8 s apart, so a 3-line run fits inside the run cap as real speech does.
        t = i * 8
        lines.append(
            f"[{t // 3600:02d}:{t // 60 % 60:02d}:{t % 60:02d}] "
            f"{speaker}: some spoken words here"
        )
    text = _t(*lines)

    compacted = compact_transcript(text)

    assert len(compacted) < len(text) * 0.8
    # And nothing was lost: every word survives.
    assert len(compacted.split()) >= len(text.split()) - len(lines) * 2
