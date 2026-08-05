"""Tolerant JSON parsing for model responses (#279).

A JSON-mode endpoint may not actually enforce the grammar: a llama.cpp router
was observed returning ``finish_reason=stop`` with a structurally invalid object
on roughly two thirds of large prompts. The three corruption shapes below were
captured verbatim from that live endpoint — a missing ``}``, a missing ``]}``,
and one extra trailing ``}``.

The critical property under test is that repair never *invents* data: every
candidate is validated with ``json.loads``, so a repaired parse is always real
JSON, just possibly a truncated prefix of what the model meant to send.
"""

import pytest

from app.services.llm_service import extract_json_object, repair_json_object

# ── The three real corruption shapes ──────────────────────────────────────────

_MISSING_BRACE = (
    '{"quotes": [{"speaker": "Kira", "quote": "We owe them nothing but our '
    'obligations."]'
)
_MISSING_BRACKET_BRACE = (
    '{"quotes": [{"speaker": "Bram", "quote": "Someone has been salting the ' 'trail."}'
)
_EXTRA_BRACE = (
    '{"quotes": [{"speaker": "Wren", "quote": "The library remembered a fire."}]}}'
)


def test_clean_json_is_not_flagged_as_repaired():
    parsed, repaired = repair_json_object('{"quotes": [], "moments": []}')
    assert parsed == {"quotes": [], "moments": []}
    assert repaired is False


def test_fenced_json_is_not_flagged_as_repaired():
    """A markdown fence is normal model behaviour, not structural damage."""
    parsed, repaired = repair_json_object('```json\n{"quotes": []}\n```')
    assert parsed == {"quotes": []}
    assert repaired is False


@pytest.mark.parametrize(
    "raw,speaker",
    [
        (_MISSING_BRACE, "Kira"),
        (_MISSING_BRACKET_BRACE, "Bram"),
        (_EXTRA_BRACE, "Wren"),
    ],
)
def test_real_corruption_shapes_are_recovered(raw, speaker):
    parsed, repaired = repair_json_object(raw)
    assert parsed is not None, "should have been recovered"
    assert repaired is True
    assert parsed["quotes"][0]["speaker"] == speaker


def test_truncated_mid_string_keeps_complete_elements():
    """Cut inside a string literal — appending closers cannot work, so the
    repair falls back to truncating at the last parseable point.

    Note what this does NOT promise: the trailing half-element may survive as a
    structurally-valid object missing the key that was being written. That is
    the documented contract — callers validate required fields (see
    ``test_extract_highlights_drops_a_repaired_half_object``).
    """
    raw = (
        '{"quotes": [{"speaker": "A", "quote": "complete one"}, '
        '{"speaker": "B", "quote": "this one was cut off mid-sen'
    )
    parsed, repaired = repair_json_object(raw)
    assert repaired is True
    quotes = parsed["quotes"]
    assert quotes[0] == {"speaker": "A", "quote": "complete one"}
    # Whatever else survived must not carry a fabricated quote.
    for q in quotes[1:]:
        assert "quote" not in q or q["quote"] != "this one was cut off mid-sen"


def test_prose_wrapped_json_is_extracted():
    parsed, _ = repair_json_object(
        'Sure! Here are the highlights:\n{"quotes": [], "moments": []}\nHope that helps.'
    )
    assert parsed == {"quotes": [], "moments": []}


def test_unrecoverable_input_returns_none():
    for raw in ["", "   ", "no json here at all", "[1, 2, 3]"]:
        parsed, repaired = repair_json_object(raw)
        assert parsed is None, f"{raw!r} should not have parsed"
        assert repaired is False


def test_valid_array_is_not_mined_for_an_inner_object():
    """A bare ``[...]`` is well-formed JSON, not damage — repairing it by
    grabbing the first inner ``{`` would silently drop every later element and
    present the fragment as the whole response.

    Regression guard: ``_parse_rumor_output`` accepts a bare list of rumor
    objects via its own fallback, and an over-eager repair swallowed it.
    """
    raw = '[{"text": "A ghost haunts the inn."}, {"text": "Bad harvest coming."}]'
    parsed, repaired = repair_json_object(raw)
    assert parsed is None
    assert repaired is False


def test_repair_never_invents_data():
    """Whatever survives repair must be a genuine subset of the input's content."""
    parsed, _ = repair_json_object(_MISSING_BRACE)
    assert parsed["quotes"][0]["quote"] == "We owe them nothing but our obligations."
    assert list(parsed) == ["quotes"]  # no invented top-level keys


def test_repair_keeps_the_longest_parseable_prefix():
    """A complete trailing element must not be discarded in favour of an
    earlier element boundary — that would throw away a real quote."""
    parsed, _ = repair_json_object(_MISSING_BRACE)
    # The speaker/quote pair before the damage is fully preserved.
    assert parsed["quotes"][0] == {
        "speaker": "Kira",
        "quote": "We owe them nothing but our obligations.",
    }


# ── extract_json_object wiring ────────────────────────────────────────────────


def test_extract_json_object_recovers_by_default():
    assert extract_json_object(_EXTRA_BRACE)["quotes"][0]["speaker"] == "Wren"


def test_extract_json_object_strict_rejects_a_repaired_parse():
    """strict=True is for callers where a truncated object would be written as
    if it were complete (e.g. schema-targeted stat blocks)."""
    with pytest.raises(ValueError):
        extract_json_object(_MISSING_BRACE, strict=True)


def test_extract_json_object_strict_still_accepts_clean_json():
    assert extract_json_object('{"ok": true}', strict=True) == {"ok": True}


def test_extract_json_object_raises_when_unrecoverable():
    with pytest.raises(ValueError):
        extract_json_object("not json at all")


def test_extract_json_object_does_not_log_the_response(caplog):
    """The raw response may contain session content — only its size is logged."""
    secret = '{"quotes": [{"quote": "SENSITIVE-TABLE-TALK"'
    with caplog.at_level("WARNING"):
        extract_json_object(secret)
    assert "SENSITIVE-TABLE-TALK" not in caplog.text
    assert str(len(secret)) in caplog.text
