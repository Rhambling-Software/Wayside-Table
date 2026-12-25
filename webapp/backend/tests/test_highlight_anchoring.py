"""Quote highlights are attributed from the transcript, not from the model (#346).

``extract_highlights`` already proves a quote is *real* — the text must appear
verbatim in the transcript or it is dropped as a hallucination. What it never
checked is the ``speaker`` and ``timestamp_ref`` printed beside it, which are
LLM-asserted strings. A quote could therefore be genuine, word-for-word, and
captioned with the wrong player's name — then published to the whole group on
the quote board, where a misattribution is visible in a way a summary error is
not.

``anchor_highlights`` uses the one part already verified — the words — as the
key: find the utterance containing them and take the speaker and timestamp from
that. These tests pin the three cases in #346 plus the ones that decide whether
this is safe to run unconditionally.
"""

from app.services.highlight_finder import HighlightAnchoring, anchor_highlights


def _seg(start, speaker, text, owner="1"):
    return {
        "start": start,
        "end": start + 1,
        "speaker": speaker,
        "text": text,
        "track_owner_id": owner,
    }


def _quote(text, speaker=None, stamp=None):
    return {
        "kind": "quote",
        "speaker": speaker,
        "text": text,
        "timestamp_ref": stamp,
    }


SEGMENTS = [
    _seg(5, "Kira", "I roll to disbelieve.", owner="111"),
    _seg(65, "Bryn", "That is the third door this hour.", owner="222"),
    _seg(120, "GM", "The corridor ends in a wall of teeth.", owner="333"),
]


# ── The three cases in the issue ──────────────────────────────────────────────


def test_a_correct_quote_is_left_alone():
    quotes = [_quote("That is the third door this hour.", "Bryn", "[00:01:05]")]

    anchored, stats = anchor_highlights(quotes, SEGMENTS)

    assert anchored[0]["speaker"] == "Bryn"
    assert anchored[0]["timestamp_ref"] == "[00:01:05]"
    assert stats.speaker_corrected == 0
    assert stats.timestamp_corrected == 0
    assert stats.dropped == 0


def test_a_real_quote_credited_to_the_wrong_player_is_corrected():
    """The failure this exists for: verbatim quote, wrong name on the board."""
    quotes = [_quote("That is the third door this hour.", "Kira", "[00:01:05]")]

    anchored, stats = anchor_highlights(quotes, SEGMENTS)

    # Corrected, not dropped — the quote is good, only the caption was wrong.
    assert anchored[0]["speaker"] == "Bryn"
    assert anchored[0]["text"] == "That is the third door this hour."
    assert stats.speaker_corrected == 1


def test_an_invented_timestamp_is_replaced_by_the_real_one():
    quotes = [_quote("I roll to disbelieve.", "Kira", "[00:42:00]")]

    anchored, stats = anchor_highlights(quotes, SEGMENTS)

    assert anchored[0]["timestamp_ref"] == "[00:00:05]"
    assert stats.timestamp_corrected == 1
    assert stats.speaker_corrected == 0


# ── What anchoring must not do ────────────────────────────────────────────────


def test_no_segments_means_the_highlights_pass_through_untouched():
    """Sessions recorded before rows existed must not lose their quote board.

    Rows are never backfilled, so a reprocess of an old session has nothing to
    anchor against. Returning the highlights unchanged is right; dropping them
    all would delete a working quote board on upgrade.
    """
    quotes = [_quote("Something from 2025.", "Whoever", "[00:00:01]")]

    anchored, stats = anchor_highlights(quotes, [])

    assert anchored == quotes
    assert stats == HighlightAnchoring()


def test_moments_pass_through_unchanged():
    # Moments are the model's own descriptions, carry no attribution, and are
    # not substring-checked — there is nothing to anchor them to.
    moments = [
        {
            "kind": "moment",
            "speaker": None,
            "text": "The party finally opened the vault.",
            "timestamp_ref": None,
        }
    ]

    anchored, stats = anchor_highlights(moments, SEGMENTS)

    assert anchored == moments
    assert stats.total == 0


def test_a_quote_stitched_across_two_speakers_is_dropped():
    """A quote spanning a line break cannot be honestly captioned.

    The hallucination filter matches against the whole transcript with newlines
    collapsed, so a "quote" assembled from the ends of two people's lines passes
    it. There is no single speaker to credit, so publishing it under either name
    would be a misattribution by construction.
    """
    quotes = [_quote("I roll to disbelieve. That is the third door", "Kira")]

    anchored, stats = anchor_highlights(quotes, SEGMENTS)

    assert anchored == []
    assert stats.dropped == 1


def test_matching_ignores_case_and_whitespace():
    # Same tolerance the hallucination filter uses, so anchoring never drops a
    # quote that filter accepted over a difference neither of them cares about.
    quotes = [_quote("i  roll   TO disbelieve.", "Nobody")]

    anchored, stats = anchor_highlights(quotes, SEGMENTS)

    assert anchored[0]["speaker"] == "Kira"
    assert stats.dropped == 0


# ── Two people saying the same thing ──────────────────────────────────────────


def test_a_repeated_line_prefers_the_utterance_the_model_pointed_at():
    """Nothing is authoritative when two people said the same words.

    The model's own timestamp is at least evidence, so it breaks the tie — and
    the result is counted as ambiguous so a run full of them is visible.
    """
    segments = [
        _seg(10, "Kira", "Roll for initiative.", owner="111"),
        _seg(200, "Bryn", "Roll for initiative.", owner="222"),
    ]
    quotes = [_quote("Roll for initiative.", "Bryn", "[00:03:20]")]

    anchored, stats = anchor_highlights(quotes, segments)

    assert anchored[0]["speaker"] == "Bryn"
    assert anchored[0]["timestamp_ref"] == "[00:03:20]"
    assert stats.ambiguous == 1


def test_a_repeated_line_with_no_usable_hint_resolves_deterministically():
    # Neither the claimed stamp nor the claimed speaker matches, so the choice
    # falls to the earliest utterance — stable because order_segments is.
    segments = [
        _seg(10, "Kira", "Roll for initiative.", owner="111"),
        _seg(200, "Bryn", "Roll for initiative.", owner="222"),
    ]
    quotes = [_quote("Roll for initiative.", "Nobody", "[09:09:09]")]

    first, _ = anchor_highlights(quotes, segments)
    again, _ = anchor_highlights(quotes, list(reversed(segments)))

    assert first[0]["speaker"] == "Kira"
    assert first[0]["timestamp_ref"] == again[0]["timestamp_ref"]


# ── The counts are the model-quality signal ───────────────────────────────────


def test_counts_report_what_had_to_be_fixed():
    quotes = [
        _quote("I roll to disbelieve.", "Kira", "[00:00:05]"),  # clean
        _quote("That is the third door this hour.", "Kira", "[00:01:05]"),  # speaker
        _quote("The corridor ends in a wall of teeth.", "GM", "[05:00:00]"),  # stamp
        _quote("Never said by anyone.", "Bryn", "[00:00:01]"),  # dropped
    ]

    anchored, stats = anchor_highlights(quotes, SEGMENTS)

    assert len(anchored) == 3
    assert stats.total == 4
    assert stats.speaker_corrected == 1
    assert stats.timestamp_corrected == 1
    assert stats.dropped == 1
    assert "1 speaker correction(s)" in stats.summary


# ── Anchoring onto the word the quote starts on (#352) ────────────────────────
#
# A segment is an utterance, not a sentence. "and then — hold on, let me check
# something — I cast fireball" is one segment, and captioning the fireball line
# with the segment start sends a reader twenty seconds early. Since the bundled
# server aligns words, the anchor can be the word itself.
#
# Only when that word was measured. An interpolated span is a guess at a
# position inside a segment whose *bounds* were measured, so preferring it would
# trade a real number for an invented one.


def _word(text, start, end, interpolated=False):
    return {"word": text, "start": start, "end": end, "interpolated": interpolated}


def _spoken(start, speaker, phrase, owner="1", per_word=1.0, interpolated=False):
    """A segment whose words are laid out one per *per_word* seconds from *start*."""
    tokens = phrase.split()
    words = [
        _word(tok, start + i * per_word, start + (i + 1) * per_word, interpolated)
        for i, tok in enumerate(tokens)
    ]
    return {
        "start": start,
        "end": start + len(tokens) * per_word,
        "speaker": speaker,
        "text": phrase,
        "track_owner_id": owner,
        "words": words,
    }


def test_a_quote_inside_a_long_utterance_anchors_on_its_first_word():
    segment = _spoken(
        100, "Kira", "hold on let me check something first I cast fireball", owner="111"
    )
    quotes = [_quote("I cast fireball", "Kira", "[00:01:40]")]

    anchored, stats = anchor_highlights(quotes, [segment])

    # "I" is the eighth token, so 100 + 7 = 107 s — not the segment's 100.
    assert anchored[0]["timestamp_ref"] == "[00:01:47]"
    assert anchored[0]["speaker"] == "Kira"
    assert stats.timestamp_corrected == 1
    assert stats.dropped == 0


def test_interpolated_words_fall_back_to_the_segment_start():
    """Exactly as before #352, which is what a v1 deployment still gets.

    The words are there — every provider fills them — but their positions were
    invented, so the honest anchor is the one timestamp that was measured.
    """
    segment = _spoken(
        100,
        "Kira",
        "hold on let me check something first I cast fireball",
        owner="111",
        interpolated=True,
    )
    quotes = [_quote("I cast fireball", "Kira", "[00:01:40]")]

    anchored, stats = anchor_highlights(quotes, [segment])

    assert anchored[0]["timestamp_ref"] == "[00:01:40]"
    assert stats.timestamp_corrected == 0


def test_a_segment_with_no_words_at_all_behaves_exactly_as_it_did():
    """Sessions transcribed before the column existed keep working."""
    segment = _seg(100, "Kira", "I cast fireball", owner="111")
    quotes = [_quote("I cast fireball", "Kira", "[00:00:01]")]

    anchored, _ = anchor_highlights(quotes, [segment])

    assert anchored[0]["timestamp_ref"] == "[00:01:40]"


def test_a_phrase_spanning_two_segments_of_one_speaker_anchors_on_its_first_word():
    """The transcript the model reads is compacted (#341).

    Consecutive lines from one speaker render as a single line with their texts
    joined, so a quote lifted from it can span two segments — and it has exactly
    one person to credit, so dropping it would discard a real quote.
    """
    first = _spoken(200, "Kira", "I have been thinking about this", owner="111")
    second = _spoken(207, "Kira", "and I cast fireball anyway", owner="111")
    quotes = [_quote("about this and I cast fireball", "Kira", "[00:03:20]")]

    anchored, stats = anchor_highlights(quotes, [first, second])

    # "about" is the fifth token of the first segment: 200 + 4 = 204 s.
    assert anchored[0]["timestamp_ref"] == "[00:03:24]"
    assert anchored[0]["speaker"] == "Kira"
    assert stats.dropped == 0


def test_a_phrase_spanning_two_speakers_is_still_dropped():
    """One track is one person; two tracks have nobody to credit (#346)."""
    first = _spoken(200, "Kira", "I have been thinking about this", owner="111")
    second = _spoken(207, "Bryn", "and I cast fireball anyway", owner="222")
    quotes = [_quote("about this and I cast fireball", "Kira")]

    anchored, stats = anchor_highlights(quotes, [first, second])

    assert anchored == []
    assert stats.dropped == 1


def test_a_word_anchor_never_precedes_its_segment():
    """The anchor is a word's own start, so it is inside the segment by
    construction — asserted because a citation earlier than the utterance it
    cites would send a GM to the wrong place with no sign anything was wrong."""
    segment = _spoken(50, "GM", "the corridor ends in a wall of teeth", owner="333")
    quotes = [_quote("a wall of teeth", "GM")]

    anchored, _ = anchor_highlights(quotes, [segment])

    stamp = anchored[0]["timestamp_ref"].strip("[]")
    assert stamp >= "00:00:50"
    assert stamp <= "00:00:58"


def test_a_mid_word_substring_does_not_become_an_anchor():
    """ "art" inside "started" is a coincidence of substrings, not an utterance."""
    segment = _spoken(10, "Kira", "we started the ritual art of it", owner="111")
    quotes = [_quote("art of it", "Kira")]

    anchored, _ = anchor_highlights(quotes, [segment])

    # The real "art" is the fifth token: 10 + 4 = 14 s, not inside "started".
    assert anchored[0]["timestamp_ref"] == "[00:00:14]"


def test_words_that_do_not_reconstruct_the_text_fall_back_quietly():
    """A provider whose words disagree with its own text gets the old answer.

    Falling back is the only safe response: a character offset computed against
    text the words do not spell would land on an arbitrary word.
    """
    segment = {
        "start": 100,
        "end": 110,
        "speaker": "Kira",
        "text": "I cast fireball at the door",
        "track_owner_id": "111",
        "words": [_word("something", 100, 101), _word("else", 101, 102)],
    }
    quotes = [_quote("fireball at the door", "Kira")]

    anchored, _ = anchor_highlights(quotes, [segment])

    assert anchored[0]["timestamp_ref"] == "[00:01:40]"
