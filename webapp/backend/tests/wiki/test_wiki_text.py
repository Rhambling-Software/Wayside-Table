"""The wiki's text: blocks, the renderer, the merge, the old page's boxes
(lane 8 PR 1, #734). Examples; ``test_wiki_text_fuzz`` holds the properties.

Written for readers: each test is one sentence about what somebody at the
table reads or saves.
"""

from __future__ import annotations

import time
import uuid

import pytest

from app.services import wiki_text as wt
from app.services.audience_service import AUDIENCE_CHOSEN, AUDIENCE_GM, Audience
from tests.wiki.text_world import C, ROSTER, U, roster, viewer

PAGE = """The Tidewatch Ledger is kept by the harbour office.

:::gm
Sister Quill forged the last three pages.
:::

Anyone may ask to read it.

:::for Ossian Vale
Ossian's mother signed page forty.
:::

:::party
The party saw the ledger burn in a dream.
:::

It is bound in grey sealskin."""


def test_a_gm_reads_the_stored_text_exactly():
    assert wt.render_for(PAGE, viewer("dana"), ROSTER) == PAGE
    assert wt.render_for(PAGE, viewer("joss"), ROSTER) == PAGE


def test_a_player_outside_every_block_reads_none_of_them_and_no_gap():
    text = wt.render_for(PAGE, viewer("ade"), ROSTER)
    assert text == (
        "The Tidewatch Ledger is kept by the harbour office.\n\n"
        "Anyone may ask to read it.\n\n"
        "It is bound in grey sealskin."
    )
    assert "Quill" not in text and ":::" not in text


def test_whoever_plays_the_named_character_reads_its_block_with_its_label():
    text = wt.render_for(PAGE, viewer("priya"), ROSTER)
    assert ":::for Ossian Vale\nOssian's mother signed page forty.\n:::" in text
    assert "party saw" in text  # Priya's Ossian is active: she is in the party
    assert "Quill" not in text


def test_a_player_whose_character_is_not_active_is_outside_the_party():
    text = wt.render_for(PAGE, viewer("ines"), ROSTER)
    assert "party saw" not in text and "Ossian" not in text


def test_the_table_view_carries_no_block_at_all():
    text = wt.render_for(PAGE, wt.TABLE_VIEWER, ROSTER)
    assert ":::" not in text
    assert text == wt.render_for(PAGE, viewer("ade"), ROSTER)


def test_a_block_can_name_a_player_rather_than_a_character():
    text = ":::for @Tomás\nTomás owes the Survey Office.\n:::"
    assert "owes" in wt.render_for(text, viewer("tomas"), ROSTER)
    assert wt.render_for(text, viewer("marcus"), ROSTER) == ""


def test_names_match_without_regard_to_case_or_spacing():
    text = ":::FOR  ossian   vale , @priya\nx\n:::"
    assert "x" in wt.render_for(text, viewer("priya"), ROSTER)


# ── Failing closed ──────────────────────────────────────────────────────────


def test_a_name_nobody_has_is_for_the_gms_only():
    text = "Before.\n\n:::for Nobody Atall\nhidden\n:::"
    for who in ("priya", "marcus", "tomas", "ines", "ade"):
        assert "hidden" not in wt.render_for(text, viewer(who), ROSTER)
    assert "hidden" in wt.render_for(text, viewer("dana"), ROSTER)


def test_a_name_two_characters_share_is_for_the_gms_only():
    two = roster(
        {
            "Wren": (uuid.UUID(int=301), "priya", False),
            "wren": (uuid.UUID(int=302), "ines", False),
        }
    )
    text = ":::for Wren\nhidden\n:::"
    assert "hidden" not in wt.render_for(text, two.viewer(U["priya"]), two)
    assert "hidden" not in wt.render_for(text, two.viewer(U["ines"]), two)


def test_an_unknown_kind_is_for_the_gms_only():
    text = ":::table\nhidden\n:::\nafter"
    assert wt.render_for(text, viewer("priya"), ROSTER) == "after"


def test_a_block_never_closed_runs_to_the_end():
    text = "Open.\n\n:::gm\nhidden\n\nstill hidden"
    assert wt.render_for(text, viewer("priya"), ROSTER) == "Open."


def test_a_block_inside_a_block_is_read_only_by_someone_inside_both():
    text = ":::party\nparty line\n:::gm\ngm line\n:::\nparty again\n:::"
    priya = wt.render_for(text, viewer("priya"), ROSTER)
    assert "party line" in priya and "party again" in priya
    assert "gm line" not in priya


def test_a_code_fence_does_not_make_a_block_into_text():
    text = "```\n:::gm\nhidden\n:::\n```"
    assert "hidden" not in wt.render_for(text, viewer("priya"), ROSTER)


@pytest.mark.parametrize("mark", ["> ", ">", " >\t", "> > "])
def test_a_block_inside_a_quotation_is_a_block(mark):
    """The page draws it as one (#1714), so it is one here too."""
    text = "\n".join(
        ["Open.", ""]
        + [f"{mark}{line}" for line in ("said", ":::gm", "hidden", ":::", "more")]
    )
    assert wt.render_for(text, viewer("priya"), ROSTER) == "\n".join(
        ["Open.", "", f"{mark}said", f"{mark}more"]
    )
    assert wt.render_for(text, viewer("dana"), ROSTER) == text
    wt.check_writable(text, ROSTER, viewer("dana"))
    assert wt.gm_block_text(text) == f"{mark}hidden".strip()


@pytest.mark.parametrize(
    "text",
    [
        "> :::gm\n> hidden\n:::\nhidden too",
        ":::gm\nhidden\n> :::\nhidden too\n:::",
        "> :::gm\n> > :::\n> hidden\n> :::",
    ],
)
def test_a_block_closes_only_at_the_depth_it_opened(text):
    assert "hidden" not in wt.render_for(text, viewer("priya"), ROSTER)


def test_a_player_cannot_write_a_gm_block_inside_a_quotation():
    with pytest.raises(wt.WikiTextError):
        wt.check_writable("> :::gm\n> x\n> :::", ROSTER, viewer("priya"))


def test_an_unclosed_block_in_a_quotation_is_kept_closed_by_a_players_edit():
    text = "Open.\n\n> :::gm\n> hidden"
    merged = wt.merge_edit(text, "Open.\n\nMine.", viewer("priya"), ROSTER)
    assert "> hidden\n> :::" in merged
    assert wt.render_for(merged, viewer("priya"), ROSTER) == "Open.\n\nMine."


def test_a_stray_closer_and_an_escaped_marker_are_text():
    text = "a\n:::\n\\:::gm\nb"
    assert wt.render_for(text, viewer("ade"), ROSTER) == text


def test_nobody_outside_the_campaign_reads_anything():
    outsider = ROSTER.viewer(uuid.uuid4())
    assert wt.render_for("Plain text.", outsider, ROSTER) == ""


def test_windows_line_endings_read_the_same():
    assert wt.render_for(PAGE.replace("\n", "\r\n"), viewer("ade"), ROSTER) == (
        wt.render_for(PAGE, viewer("ade"), ROSTER)
    )


# ── Saving: what a writer may write ─────────────────────────────────────────


@pytest.mark.parametrize(
    "text, line, words",
    [
        (":::gm\n:::gm\nx\n:::\n:::", 2, "inside another block"),
        ("a\n:::\n", 2, "isn't open"),
        ("a\n:::gm\nb", 2, "never closed"),
        ("a\n\n:::secret\nb\n:::", 3, ":::gm, :::party, or :::for"),
        ("> :::gm\n> b\n:::", 1, "End it with > :::"),
        (":::for\nb\n:::", 1, ":::gm, :::party, or :::for"),
        (":::for Sister Quill\nb\n:::", 1, "No character in this campaign"),
        (":::for @Kit\nb\n:::", 1, "Nobody at this table"),
        # Lane 8 PR 3 lifted PR 1's refusal: a party may be named, but only
        # one this campaign has.
        (":::party Tuesday Watch\nb\n:::", 1, "No party in this campaign"),
    ],
)
def test_a_text_that_does_not_parse_is_refused_with_its_line(text, line, words):
    with pytest.raises(wt.WikiTextError) as caught:
        wt.check_writable(text, ROSTER, viewer("dana"))
    assert caught.value.status == 422
    assert caught.value.line == line
    assert words in caught.value.detail


def test_two_characters_with_one_name_are_refused_at_save():
    two = roster(
        {
            "Wren": (uuid.UUID(int=301), "priya", False),
            "WREN": (uuid.UUID(int=302), "ines", False),
        }
    )
    with pytest.raises(wt.WikiTextError) as caught:
        wt.check_writable(":::for Wren\nx\n:::", two, two.viewer(U["dana"]))
    assert "Two characters are called Wren. Choose one in the picker." in (
        caught.value.detail
    )


def test_a_player_cannot_write_a_gm_block():
    with pytest.raises(wt.WikiTextError) as caught:
        wt.check_writable(":::gm\nx\n:::", ROSTER, viewer("priya"))
    assert caught.value.detail == "Only a GM can write a block for GMs only."


def test_a_player_writes_blocks_only_for_audiences_including_them():
    wt.check_writable(
        ":::for Ossian Vale, Wren Halloway\nx\n:::", ROSTER, viewer("priya")
    )
    wt.check_writable(":::for @Priya\nx\n:::", ROSTER, viewer("priya"))
    wt.check_writable(":::party\nx\n:::", ROSTER, viewer("priya"))
    with pytest.raises(wt.WikiTextError):
        wt.check_writable(":::for Wren Halloway\nx\n:::", ROSTER, viewer("priya"))
    with pytest.raises(wt.WikiTextError):
        wt.check_writable(":::party\nx\n:::", ROSTER, viewer("ines"))


def test_a_block_kept_as_it_was_is_not_rejudged_on_its_names():
    wt.check_writable(
        ":::for Sister Quill\nx\n:::",
        ROSTER,
        viewer("dana"),
        known_headers=frozenset({":::for Sister Quill"}),
    )


# ── Saving: the merge ───────────────────────────────────────────────────────


def test_saving_your_own_view_unchanged_changes_nothing():
    for who in ("dana", "priya", "marcus", "tomas", "ines", "ade"):
        v = viewer(who)
        assert wt.merge_edit(PAGE, wt.render_for(PAGE, v, ROSTER), v, ROSTER) == PAGE


def test_a_players_edit_keeps_every_block_they_cannot_see_where_it_was():
    v = viewer("ade")
    view = wt.render_for(PAGE, v, ROSTER)
    edited = view.replace("Anyone may ask", "Any member of the guild may ask")
    merged = wt.merge_edit(PAGE, edited, v, ROSTER)
    assert merged == PAGE.replace("Anyone may ask", "Any member of the guild may ask")


def test_deleting_the_paragraph_a_secret_followed_keeps_the_secret_there():
    v = viewer("ade")
    view = wt.render_for(PAGE, v, ROSTER)
    edited = view.replace("Anyone may ask to read it.\n\n", "")
    merged = wt.merge_edit(PAGE, edited, v, ROSTER)
    assert "Sister Quill forged" in merged
    assert "Ossian's mother" in merged
    assert merged.index("harbour office") < merged.index("Sister Quill")
    assert merged.index("Sister Quill") < merged.index("grey sealskin")
    assert wt.render_for(merged, v, ROSTER) == edited


def test_deleting_everything_keeps_every_secret():
    v = viewer("ade")
    merged = wt.merge_edit(PAGE, "", v, ROSTER)
    for secret in ("Sister Quill", "Ossian's mother", "party saw"):
        assert secret in merged
    assert wt.render_for(merged, v, ROSTER) == ""


def test_a_player_cannot_wrap_a_secret_they_cannot_see_in_a_block_of_their_own():
    """Ossian's player puts the paragraph around Dana's block into a block of
    hers; Dana's block ends up after hers, never inside it."""
    v = viewer("priya")
    view = wt.render_for(PAGE, v, ROSTER)
    edited = view.replace(
        "The Tidewatch Ledger is kept by the harbour office.\n\n"
        "Anyone may ask to read it.",
        ":::for @Priya\nThe Tidewatch Ledger is kept by the harbour office.\n\n"
        "Anyone may ask to read it.\n:::",
    )
    merged = wt.merge_edit(PAGE, edited, v, ROSTER)
    wt.check_writable(merged, ROSTER, viewer("dana"))  # nothing nested
    assert wt.render_for(merged, viewer("marcus"), ROSTER).count("Sister Quill") == 0
    assert "Sister Quill forged" in merged


def test_a_player_cannot_close_a_hidden_block_early():
    v = viewer("ade")
    view = wt.render_for(PAGE, v, ROSTER)
    with pytest.raises(wt.WikiTextError):
        wt.merge_edit(PAGE, view + "\n:::", v, ROSTER)


def test_a_player_adding_a_block_for_themselves_keeps_it():
    v = viewer("tomas")
    view = wt.render_for(PAGE, v, ROSTER)
    edited = view + "\n\n:::for @Tomás\nBastian owes Quill.\n:::"
    merged = wt.merge_edit(PAGE, edited, v, ROSTER)
    assert "Bastian owes Quill." in wt.render_for(merged, v, ROSTER)
    assert "Bastian owes Quill." not in wt.render_for(merged, viewer("priya"), ROSTER)


def test_a_draft_edits_the_tables_view_on_a_gms_behalf():
    """An LLM rewrite never sees a block, and approving it keeps them all; the
    GM approving may add one of their own."""
    view = wt.render_for(PAGE, wt.TABLE_VIEWER, ROSTER)
    rewritten = view.upper() + "\n\n:::gm\nDana's new note.\n:::"
    merged = wt.merge_edit(
        PAGE, rewritten, wt.TABLE_VIEWER, ROSTER, writer=viewer("dana")
    )
    for secret in ("Sister Quill forged", "Ossian's mother", "party saw"):
        assert secret in merged
    assert "Dana's new note." in merged
    assert "Dana's new note." not in wt.render_for(merged, viewer("priya"), ROSTER)


def test_an_unclosed_hidden_block_is_closed_before_a_players_new_lines():
    stored = "Open.\n\n:::gm\nhidden"
    v = viewer("ade")
    merged = wt.merge_edit(stored, "Open.\n\nNew line from Ade.", v, ROSTER)
    assert "New line from Ade." in wt.render_for(merged, v, ROSTER)
    assert "hidden" in merged and "hidden" not in wt.render_for(merged, v, ROSTER)


# ── The old page's boxes ────────────────────────────────────────────────────


def test_the_old_pages_boxes_round_trip():
    text = wt.compose_legacy(
        "Quill forged it.\n:::sneaky",
        "The body.\n\n:::party\nparty\n:::",
        "Ossian's note.",
        ":::for Ossian Vale",
    )
    split = wt.split_legacy(text)
    assert split.gm_notes == "Quill forged it.\n:::sneaky"
    assert split.body == "The body.\n\n:::party\nparty\n:::"
    assert split.private_notes == "Ossian's note."
    assert split.private_header == ":::for Ossian Vale"
    # The escaped line is text, not a block: nothing leaks and nothing nests.
    wt.check_writable(text, ROSTER, viewer("dana"))
    # Two hidden blocks at the end: each takes a blank line, and the one
    # between them goes with the first — what is left ends in a newline.
    assert wt.render_for(text, viewer("ade"), ROSTER).strip() == "The body."


def test_a_body_with_no_notes_is_itself():
    assert wt.compose_legacy(None, "Just prose.") == "Just prose."
    assert wt.split_legacy("Just prose.").body == "Just prose."
    assert wt.split_legacy("Just prose.").gm_notes is None


def test_the_shelfs_harvest_goes_into_the_top_gm_block():
    once = wt.append_gm_note("The body.", "[Shelf notes — Session 3]\nHe lied.")
    assert once == ":::gm\n[Shelf notes — Session 3]\nHe lied.\n:::\n\nThe body."
    twice = wt.append_gm_note(once, "Second.")
    assert wt.split_legacy(twice).gm_notes == (
        "[Shelf notes — Session 3]\nHe lied.\n\nSecond."
    )
    assert wt.render_for(twice, viewer("priya"), ROSTER) == "The body."


def test_escaping_makes_any_text_inert():
    text = ":::gm\nx\n  :::\n:::for Ossian Vale"
    escaped = wt.escape_markers(text)
    assert wt.render_for(escaped, viewer("ade"), ROSTER) == escaped
    assert wt.unescape_markers(escaped) == text


def test_the_resolved_audiences():
    assert wt._resolve(wt.parse_header("gm"), ROSTER)[0] == Audience(AUDIENCE_GM)
    audience, problems = wt._resolve(wt.parse_header("for Ossian Vale, @Ines"), ROSTER)
    assert problems == []
    assert audience.kind == AUDIENCE_CHOSEN
    assert audience.character_ids == {C["Ossian Vale"][0]}
    assert audience.user_ids == {U["ines"]}


# ── Headings, and very long texts ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("line", "title"),
    [
        ("## The weir", "The weir"),
        ("##   The weir   ", "The weir"),
        ("## The weir ##", "The weir"),
        ("## The weir ## \t", "The weir"),
        ("# C#", "C#"),
        ("# a # b #", "a # b"),
    ],
)
def test_what_a_heading_says(line, title):
    assert wt.heading(line)[1] == title


@pytest.mark.parametrize("line", ["##", "##The weir", "####### Seven", "The ## weir"])
def test_what_is_not_a_heading(line):
    assert wt.heading(line) is None


def test_long_runs_of_spaces_and_blank_lines_are_read_quickly():
    started = time.perf_counter()
    assert wt.sections("# x" + " " * 40_000 + "x")
    blank = "\n" * 10_000
    stored = ":::gm\nSister Quill forged it.\n:::\n" + blank
    saved = blank[:5_000] + "z\n" + blank[5_000:]
    merged = wt.merge_edit(stored, saved, wt.TABLE_VIEWER, None)
    assert time.perf_counter() - started < 5
    assert "Sister Quill forged it." in merged
    assert "\nz\n" in merged


def test_a_hidden_block_keeps_its_place_in_a_very_long_page():
    """Too long to compare line by line, so it goes by the lines found once."""
    lines = [f"Line {i}" if i % 10 == 0 else "" for i in range(8_000)]
    at = lines.index("Line 4000")
    block = [":::gm", "Sister Quill forged it.", ":::"]
    stored = "\n".join([*lines[: at + 1], "", *block, "", *lines[at + 1 :]])
    shown = wt.render_for(stored, wt.TABLE_VIEWER)
    assert "Quill" not in shown
    saved = shown.replace("Line 100\n", "Line one hundred\n").replace(
        "Line 7000\n", "Line seven thousand\n"
    )
    merged = wt.merge_edit(stored, saved, wt.TABLE_VIEWER, None).split("\n")
    where = merged.index(":::gm")
    assert "Line 4000" in merged[where - 4 : where]
    assert "Line one hundred" in merged and "Line seven thousand" in merged


@pytest.mark.parametrize(
    ("text", "seen"),
    [
        ("One.\n\n:::gm\nSecret.\n:::\nTwo.", "One.\n\nTwo."),
        ("One.\n\n:::gm\nSecret.\n:::\n\nTwo.", "One.\n\nTwo."),
        ("One.\n\n:::gm\nSecret.\n:::", "One."),
        (":::gm\nSecret.\n:::\n\nTwo.", "Two."),
    ],
)
def test_a_hidden_block_leaves_the_paragraphs_around_it_apart(text, seen):
    """#1820: with no blank line after the block, the two ran together."""
    assert wt.render_for(text, wt.TABLE_VIEWER) == seen
