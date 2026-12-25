"""Imported text cannot make the server work for minutes (#1738).

A record's text comes from a stranger's file. Each step that reads it has to
cost about as much as the text is long, whatever the text is.
"""

from __future__ import annotations

import time

import pytest

from app.reference import sanitize
from app.reference.adapters import foundry
from app.reference.sanitize import sanitize_body, sanitize_markdown, sanitize_trait

#: Of the processor's time, not the clock's, so a busy machine doesn't count.
#: Well above what any of these takes (under two seconds), and far below what
#: they took when a step went over the text once for every bracket in it.
SECONDS = 5.0


@pytest.mark.parametrize(
    "piece",
    ["[[", "@A[", "<", "![", "[a](", "[a]:", "<a href=", "`", "\n ", "<div>", "![a]("],
)
def test_repeated_openers_cost_no_more_than_their_length(piece):
    started = time.process_time()
    sanitize_body(piece * 20_000)
    assert time.process_time() - started < SECONDS


@pytest.mark.parametrize("piece", ["@UUID[", "[[", "@Check[x", "@A[b]{"])
def test_foundry_enrichers_cost_no_more_than_their_length(piece):
    started = time.process_time()
    foundry._strip_enrichers(piece * 20_000)
    assert time.process_time() - started < SECONDS


def test_text_far_over_the_limit_is_cut_before_it_is_read():
    text, cut = sanitize.cap_raw("word " * sanitize.MAX_RAW_CHARS)
    assert cut
    assert len(text) <= sanitize.MAX_RAW_CHARS + 3
    assert text.endswith("…")
    assert sanitize.cap_raw("word") == ("word", False)


def test_the_cut_does_not_go_through_a_tag():
    before = "a" * (sanitize.MAX_RAW_CHARS - 10)
    text, _ = sanitize.cap_raw(before + '<a href="https://example.com/long">x</a>')
    assert "<a" not in text


def test_a_body_cut_before_it_was_read_says_so():
    # Mostly markup, so what is left after cleaning is under the body's own cap.
    _, cut = sanitize_body("<b></b>" * sanitize.MAX_RAW_CHARS + "end")
    assert cut


def test_markup_nested_too_deep_keeps_its_words_and_loses_its_tags():
    deep = "<div>" * 500 + "The <b>wren</b> sings" + "</div>" * 500
    out = sanitize_markdown(deep)
    assert " ".join(out.split()) == "The wren sings"
    assert "The" in sanitize_trait(deep) and "<" not in sanitize_trait(deep)


def test_nothing_that_was_a_tag_survives_the_deep_route():
    out = sanitize_markdown("<div>" * 500 + "<scr<b>ipt>alert(1)</script> <img src=x")
    assert "<" not in out


def test_siblings_are_not_nesting():
    out = sanitize_markdown("<p>One <b>two</b></p>" * 300)
    assert "**two**" in out


def test_a_picture_whose_words_hold_brackets_is_a_link():
    out = sanitize_markdown("![a [b] c](https://tracker.example/p.png)")
    assert out == "[a [b] c](https://tracker.example/p.png)"


def test_a_picture_inside_a_pictures_words_is_no_picture_either():
    out = sanitize_markdown("![![x](https://t.example/1.png)](https://t.example/2.png)")
    assert "![" not in out


def test_a_picture_that_never_ends_is_no_picture():
    assert "![" not in sanitize_markdown("![x](https://tracker.example/p.png")


def test_a_picture_of_nothing_leaves_its_words():
    assert sanitize_markdown("A ![wren]() sings") == "A wren sings"


def test_a_picture_with_a_very_long_address_is_still_a_link():
    address = "https://t.example/" + "a" * 5000
    for title in ("", ' "a title"'):
        out = sanitize_markdown(f"![wren]({address}{title})")
        assert out.startswith("[wren](https://t.example/") and "![" not in out
