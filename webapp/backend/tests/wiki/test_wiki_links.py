"""The wiki's links, footnotes, names and sections, as rules (lane 8 PR 2a).

No database: :mod:`app.services.wiki_links`' parser and names, and
:mod:`app.services.wiki_text`'s sections and block reading, on the invented
table in :mod:`tests.wiki.text_world`.
"""

from __future__ import annotations

import time
import uuid

import pytest

from app.services import wiki_edit, wiki_links, wiki_text
from app.services.audience_service import Viewer
from tests.wiki.text_world import ROSTER, U, viewer

# ── Parsing ──────────────────────────────────────────────────────────────────


def test_links_carry_their_name_section_words_and_block():
    text = (
        "Works for [[The Tidewatch Company|the Company]].\n\n"
        ":::gm\nReports to [[Mercy Adlam#Payments]].\n:::\n\n"
        ":::for Ossian Vale\n![[Blackfen adder]]\n:::"
    )
    links, refs = wiki_links.parse(text)
    assert refs == []
    assert [(k.title, k.section, k.display, k.embed, k.block) for k in links] == [
        ("The Tidewatch Company", None, "the Company", False, None),
        ("Mercy Adlam", "Payments", None, False, ":::gm"),
        ("Blackfen adder", None, None, True, ":::for Ossian Vale"),
    ]


def test_code_and_escapes_are_text():
    text = "`[[code]]` and \\[[escaped]]\n```\n[[fenced]]\n```\n~~~\n[[tilde]]\n~~~\n[[real]]"
    links, _ = wiki_links.parse(text)
    assert [k.title for k in links] == ["real"]


@pytest.mark.parametrize(
    "target, expected",
    [
        (
            "https://example.org/survey",
            ("url", "https://example.org/survey", None, None),
        ),
        ("HTTP://EXAMPLE.ORG words after", ("url", "HTTP://EXAMPLE.ORG", None, None)),
        ("javascript:alert(1)", ("note", None, None, None)),
        ("ftp://example.org", ("note", None, None, None)),
        (f"thread:{uuid.UUID(int=1)}", ("thread", None, uuid.UUID(int=1), None)),
        (f"post:{uuid.UUID(int=2)}", ("post", None, uuid.UUID(int=2), None)),
        (f"rule:{uuid.UUID(int=3)}", ("rule", None, uuid.UUID(int=3), None)),
        (
            f"session:{uuid.UUID(int=4)}@0:42:10",
            ("session", None, uuid.UUID(int=4), 2530),
        ),
        (
            f"session:{uuid.UUID(int=4)}@42:10",
            ("session", None, uuid.UUID(int=4), 2530),
        ),
        (f"session:{uuid.UUID(int=4)}@95", ("session", None, uuid.UUID(int=4), 95)),
        (f"session:{uuid.UUID(int=4)}", ("session", None, uuid.UUID(int=4), None)),
        ("thread:not-an-id", ("note", None, None, None)),
        ("Heard from the ferryman.", ("note", None, None, None)),
    ],
)
def test_a_footnote_says_what_it_points_at(target, expected):
    """The server never fetches a URL, and only http(s) is a link at all."""
    assert wiki_links.parse_target(target) == expected


def test_footnotes_hide_with_their_block():
    text = (
        "Said.[^1]\n\n[^1]: Heard from the ferryman.\n\n"
        ":::gm\n[^2]: https://example.org/secret\n:::"
    )
    _, refs = wiki_links.parse(text)
    assert [(r.label, r.kind, r.note, r.block) for r in refs] == [
        ("1", "note", "Heard from the ferryman.", None),
        ("2", "url", None, ":::gm"),
    ]


# ── Names (D72) ──────────────────────────────────────────────────────────────


def _names():
    ids = {k: uuid.uuid4() for k in ("town", "boat", "odile", "mercy")}
    names = wiki_links.NameIndex()
    names.add(ids["town"], "Kettlebridge (town)", "settlement")
    names.add(ids["boat"], "Kettlebridge (boat)", "artifact")
    names.add(ids["odile"], "Odile Marsh", "npc")
    names.add(ids["mercy"], "Mercy Adlam", "npc")
    names._other(wiki_links.key("The Informant"), ids["mercy"])
    return names, ids


def test_a_name_means_one_page_several_or_none():
    names, ids = _names()
    assert names.resolve(wiki_links.key("odile  MARSH")) == ids["odile"]
    assert names.resolve(wiki_links.key("Kettlebridge (town)")) == ids["town"]
    assert names.resolve(wiki_links.key("Kettlebridge")) is None
    assert set(names.candidates(wiki_links.key("Kettlebridge"))) == {
        ids["town"],
        ids["boat"],
    }
    assert names.resolve(wiki_links.key("The Informant")) == ids["mercy"]
    assert names.resolve(wiki_links.key("Halvard Crane")) is None


def test_a_gm_can_point_a_shared_name_at_one_page():
    names, ids = _names()
    names.targets[wiki_links.key("Kettlebridge")] = ids["boat"]
    assert names.resolve(wiki_links.key("Kettlebridge")) == ids["boat"]


def test_what_a_name_means_depends_on_what_the_reader_sees():
    names, ids = _names()
    everything = set(ids.values())
    no_mercy = everything - {ids["mercy"]}
    only_town = {ids["town"], ids["odile"]}
    kettle = wiki_links.key("Kettlebridge")
    assert names.for_reader(kettle, everything) == (
        "name",
        [ids["town"], ids["boat"]],
    )
    # The boat is GM-only: to a player the bare name just is the town.
    assert names.for_reader(kettle, only_town) == ("page", [ids["town"]])
    # A page they can't see is plain words, never a "wanted" dashed link.
    assert names.for_reader(wiki_links.key("The Informant"), no_mercy) == (
        "plain",
        [],
    )
    assert names.for_reader(wiki_links.key("Halvard Crane"), everything) == (
        "wanted",
        [],
    )


def test_a_page_carries_its_kind_after_a_shared_name():
    assert wiki_links.qualified("Kettlebridge", "settlement") == (
        "Kettlebridge (settlement)"
    )
    assert wiki_links.qualified("Kettlebridge (town)", "artifact") == (
        "Kettlebridge (thing)"
    )
    assert wiki_links.bare_name("Kettlebridge (town)") == "Kettlebridge"
    assert wiki_links.bare_name("Kettlebridge") is None


# ── Renaming ─────────────────────────────────────────────────────────────────


def test_a_rename_rewrites_the_links_that_use_the_old_name():
    text = (
        "[[Odile Marsh]], [[odile marsh|her]], [[Odile Marsh#Wants]], "
        "![[Odile Marsh]] and [[Odile]].\n```\n[[Odile Marsh]]\n```\n"
        ":::gm\n[[Odile Marsh]]\n:::"
    )
    assert wiki_links.rewrite_link_names(text, "Odile Marsh", "Surveyor Odile") == (
        "[[Surveyor Odile]], [[Surveyor Odile|her]], [[Surveyor Odile#Wants]], "
        "![[Surveyor Odile]] and [[Odile]].\n```\n[[Odile Marsh]]\n```\n"
        ":::gm\n[[Surveyor Odile]]\n:::"
    )


def test_a_renamed_character_keeps_their_blocks():
    text = (
        ":::for Ossian Vale, Nix Tallow\nA\n:::\n"
        "  :::for ossian vale\nB\n:::\n"
        ":::for @Priya\nC\n:::\n"
        ":::gm\nOssian Vale\n:::"
    )
    assert wiki_links.rewrite_block_names(text, "Ossian Vale", "Ossian Marr") == (
        ":::for Ossian Marr, Nix Tallow\nA\n:::\n"
        "  :::for Ossian Marr\nB\n:::\n"
        ":::for @Priya\nC\n:::\n"
        ":::gm\nOssian Vale\n:::"
    )


# ── Blocks, read when read ───────────────────────────────────────────────────


def test_a_record_of_a_line_is_read_by_whoever_reads_the_line():
    headers = [":::for Ossian Vale"]
    assert wiki_text.blocks_visible(headers, viewer("priya"), ROSTER)
    assert not wiki_text.blocks_visible(headers, viewer("marcus"), ROSTER)
    assert wiki_text.blocks_visible(headers, viewer("dana"), ROSTER)
    assert wiki_text.blocks_visible((), viewer("ade"), ROSTER)
    assert not wiki_text.blocks_visible([":::gm"], viewer("ade"), ROSTER)
    assert not wiki_text.blocks_visible([":::nonsense"], viewer("priya"), ROSTER)
    # Nested: inside both, or not at all.
    assert not wiki_text.blocks_visible(
        [":::party", ":::for Ossian Vale"], viewer("marcus"), ROSTER
    )
    assert not wiki_text.blocks_visible((), Viewer(user_id=uuid.uuid4()), ROSTER)


# ── Sections (IS-048) ────────────────────────────────────────────────────────

NPC = (
    "Odile is a surveyor.\n\n"
    "## Appearance\n\nTall.\n\n"
    "### Her hat\n\nGrey.\n\n"
    "## Wants\n\nThe ledger.\n\n"
    ":::gm\n## Secrets\n\nReports to Mercy.\n:::\n\n"
    "```\n## not a heading\n```\n"
    "## Last\n\nEnd."
)


def test_a_text_has_a_lead_and_a_section_per_heading():
    got = [(s.index, s.level, s.title) for s in wiki_text.sections(NPC)]
    assert got == [
        (0, 0, ""),
        (1, 2, "Appearance"),
        (2, 3, "Her hat"),
        (3, 2, "Wants"),
        (4, 2, "Secrets"),
        (5, 2, "Last"),
    ]
    assert wiki_text.section_text(NPC, 0) == "Odile is a surveyor.\n"
    assert wiki_text.section_text(NPC, 1) == (
        "## Appearance\n\nTall.\n\n### Her hat\n\nGrey.\n"
    )
    # A heading in a block ends at the block's end, not the next heading.
    assert wiki_text.section_text(NPC, 4) == "## Secrets\n\nReports to Mercy."
    # A section that would end inside a block it opened runs on to the
    # block's end: Wants holds the GM block that Secrets sits in.
    assert wiki_text.section_text(NPC, 3) == (
        "## Wants\n\nThe ledger.\n\n:::gm\n## Secrets\n\nReports to Mercy.\n:::"
    )
    assert wiki_text.section_text(NPC, 9) is None


def test_replacing_a_section_leaves_the_rest_as_it_was():
    changed = wiki_text.replace_section(NPC, 2, "### Her hat\n\nBlue now.\n")
    assert "Blue now." in changed and "Grey." not in changed
    assert changed.replace("### Her hat\n\nBlue now.\n", "") == NPC.replace(
        "### Her hat\n\nGrey.\n", ""
    )
    for section in wiki_text.sections(NPC):
        same = wiki_text.replace_section(
            NPC, section.index, wiki_text.section_text(NPC, section.index)
        )
        assert same == NPC, section
    with pytest.raises(KeyError):
        wiki_text.replace_section(NPC, 42, "x")


def test_a_players_sections_are_of_the_text_they_read():
    view = wiki_text.render_for(NPC, viewer("priya"), ROSTER)
    assert [s.title for s in wiki_text.sections(view)] == [
        "",
        "Appearance",
        "Her hat",
        "Wants",
        "Last",
    ]


# ── Who may edit (#779) ──────────────────────────────────────────────────────


class _Page:
    def __init__(self, entry_type="npc", created_by=None, owners=()):
        self.id = uuid.uuid4()
        self.entry_type = entry_type
        self.created_by = created_by
        self.owners = list(owners)


@pytest.mark.parametrize(
    "mode, own, other, create",
    [
        ("gm_only", None, None, None),
        ("own_pages", "edit", None, "edit"),
        ("everyone", "edit", "edit", "edit"),
        ("suggest", "suggest", "suggest", "suggest"),
    ],
)
def test_who_may_edit_in_each_mode(mode, own, other, create):
    priya = viewer("priya")
    mine = _Page(created_by=U["priya"])
    theirs = _Page(created_by=U["dana"])
    assert wiki_edit.page_right(mode, priya, mine, ROSTER) == own
    assert wiki_edit.page_right(mode, priya, theirs, ROSTER) == other
    assert wiki_edit.create_right(mode, priya) == create
    # A GM may always; someone outside the campaign never.
    assert wiki_edit.page_right(mode, viewer("dana"), theirs, ROSTER) == "edit"
    stranger = Viewer(user_id=uuid.uuid4())
    assert wiki_edit.page_right(mode, stranger, mine, ROSTER) is None
    assert wiki_edit.create_right(mode, stranger) is None


def test_a_players_own_pages():
    priya = viewer("priya")

    class Owner:
        def __init__(self, user_id):
            self.user_id = user_id

    owned = _Page(entry_type="player_character", owners=[Owner(U["priya"])])
    owned_npc = _Page(entry_type="npc", owners=[Owner(U["priya"])])
    assert wiki_edit.owns_page(owned, priya, ROSTER)
    assert not wiki_edit.owns_page(owned_npc, priya, ROSTER)
    assert wiki_edit.owns_page(_Page(created_by=U["priya"]), priya, ROSTER)
    assert not wiki_edit.owns_page(_Page(created_by=U["marcus"]), priya, ROSTER)


@pytest.mark.parametrize(
    ("line", "label", "target"),
    [
        ("[^1]: The ledger", "1", "The ledger"),
        ("  [^a]:   The ledger \t ", "a", "The ledger"),
        ("[^1]:", "1", ""),
    ],
)
def test_a_footnotes_target_has_no_spaces_around_it(line, label, target):
    assert wiki_links.footnote(line).groups() == (label, target)


def test_a_footnote_with_a_long_run_of_spaces_is_read_quickly():
    started = time.perf_counter()
    wiki_links.parse("[^a]: x" + " " * 40_000 + "x")
    assert time.perf_counter() - started < 5
