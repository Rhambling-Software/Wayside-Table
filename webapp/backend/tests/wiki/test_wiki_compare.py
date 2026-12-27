"""What changed between two texts, and two lists of facts (#1825, D419)."""

from __future__ import annotations

import time

from app.services import wiki_compare
from app.services.wiki_compare import compare_items, compare_text, tally


def _said(steps):
    """The steps in short: ``+`` added, ``-`` removed, ``~`` changed, ``=`` n."""
    out = []
    for s in steps:
        if s["op"] == "same":
            out.append(("=", len(s["paragraphs"])))
        elif s["op"] == "changed":
            mark = {"same": "{}", "added": "+{}+", "removed": "-{}-"}
            out.append(
                ("~", " ".join(mark[w["op"]].format(w["text"]) for w in s["words"]))
            )
        else:
            out.append(("+" if s["op"] == "added" else "-", s["text"]))
    return out


def test_only_the_changed_words_of_a_paragraph_are_marked():
    old = "She is polite.\n\nShe signs her name with a key.\n\nShe works alone."
    new = "She is polite.\n\nShe signs her name with a small wren.\n\nShe works alone."
    assert _said(compare_text(old, new)) == [
        ("=", 1),
        ("~", "She signs her name with a -key.- +small wren.+"),
        ("=", 1),
    ]


def test_a_rewritten_paragraph_is_one_removed_and_one_added():
    steps = compare_text("She works alone.", "Seen on the coast road with two clerks.")
    assert _said(steps) == [
        ("-", "She works alone."),
        ("+", "Seen on the coast road with two clerks."),
    ]
    assert tally(steps) == {"added": 1, "removed": 1, "changed": 0}


def test_a_new_paragraph_before_a_changed_one_keeps_its_place():
    assert _said(
        compare_text("The ferry leaves at dawn.", "New.\n\nThe ferry leaves at dusk.")
    ) == [("+", "New."), ("~", "The ferry leaves at -dawn.- +dusk.+")]


def test_each_list_item_is_compared_by_itself():
    old = "# Wares\n- rope\n- lamp oil\n- a map of the coast"
    new = "# Wares\n- rope\n- lamp oil\n- a map of the islands"
    assert _said(compare_text(old, new)) == [
        ("=", 3),
        ("~", "- a map of the -coast- +islands+"),
    ]


def test_a_code_block_is_one_paragraph():
    text = "```\n- one\n\n- two\n```"
    assert [p.text for p in wiki_compare.paragraphs(text)] == [text]


def test_links_read_as_the_page_shows_them():
    assert _said(compare_text("See [[Lowmoor]] today.", "See [[Lowmoor]] now.")) == [
        ("~", "See Lowmoor -today.- +now.+")
    ]


def test_a_link_that_goes_elsewhere_shows_its_markup():
    [(_, words)] = _said(compare_text("Ask [[Odile|her]].", "Ask [[Mirela|her]]."))
    assert words == "Ask -[[Odile|her]].- +[[Mirela|her]].+"


def test_a_block_is_named_and_its_markers_are_not_text():
    steps = compare_text("Open.", "Open.\n\n:::gm\nShe will not fight.\n:::")
    assert _said(steps) == [("=", 1), ("+", "She will not fight.")]
    assert steps[1]["block"] == {"kind": "gm", "who": [], "party": None}


def test_a_paragraph_moved_into_a_block_says_so():
    [step] = compare_text(
        "She will not fight.", ":::for Ossian Vale, @Priya\nShe will not fight.\n:::"
    )
    assert step["op"] == "changed"
    assert step["words"] == [{"op": "same", "text": "She will not fight."}]
    assert step["was_block"] is None
    assert step["block"] == {
        "kind": "for",
        "who": ["Ossian Vale", "@Priya"],
        "party": None,
    }


def test_two_equal_texts_have_no_steps_but_the_same():
    assert _said(compare_text("One.\n\nTwo.", "One.\r\n\r\n\r\nTwo.")) == [("=", 2)]
    assert compare_text("", None) == []


def test_a_very_long_rewrite_is_answered_quickly():
    old = "\n\n".join("the " * 1400 + f"end{i}" for i in range(60))
    new = "\n\n".join("the " * 1400 + f"other{i}" for i in range(60))
    started = time.monotonic()
    steps = compare_text(old, new)
    assert time.monotonic() - started < 10
    counts = tally(steps)
    assert counts["added"] + counts["changed"] == 60


def _fact(label, value, **more):
    return {"label": label, "value": value, **more}


def _facts(old, new):
    return compare_items(old, new, name="label", value="value")


def test_facts_are_matched_by_id_then_words_then_name():
    old = [
        _fact("Attitude", "Friendly", id="a"),
        _fact("Works for", "Tidewatch", id="b"),
        _fact("Last seen", "The road", id="c"),
        _fact("Age", "40", id="d"),
    ]
    new = [
        _fact("Mood", "Friendly", id="a"),
        _fact("Works for", "Tidewatch", id="b2"),
        _fact("Last seen", "The coast", id="c2"),
        _fact("Rank", "Clerk", id="e"),
    ]
    assert [
        (c["op"], (c["was"] or {}).get("id"), (c["now"] or {}).get("id"))
        for c in _facts(old, new)
    ] == [
        ("changed", "a", "a"),
        ("changed", "c", "c2"),
        ("added", None, "e"),
        ("removed", "d", None),
    ]


def test_a_fact_whose_audience_changed_says_only_details():
    was = _fact("Age", "40", id="a", audience={"kind": "gm"})
    now = _fact("Age", "40", id="a", audience={"kind": "table"})
    [change] = _facts([was], [now])
    assert (change["op"], change["only_details"]) == ("changed", True)
    assert _facts([was], [was]) == []
