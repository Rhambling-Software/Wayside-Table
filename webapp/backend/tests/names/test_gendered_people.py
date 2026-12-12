"""Gender-diverse generated people (#1376, D377, D378).

Readings of names, rolled pronouns, family words that follow pronouns, and the
data review: being trans or nonbinary is never generated content.
"""

from __future__ import annotations

import random
import re
from collections import Counter

import pytest

from app.fill import data as D
from app.fill import engine as E
from app.fill import kin as K
from app.names import generate
from app.names import lists as L
from app.names import pronouns as P
from app.names.engine import MAKERS, Gen
from app.names.readings import (
    EITHER,
    ENDINGS,
    FEMININE,
    MASCULINE,
    PERSON_STYLES,
    reading_of,
)
from tests.fill.support import pool_draw_for

# ── Readings ─────────────────────────────────────────────────────────────────


def test_every_person_style_is_tagged():
    """All 17 person styles have an entry (Leshy's is empty on purpose)."""
    from app.names.generate import STYLES

    # Deities share the "person" kind but are saints' titles, not given names.
    people = {
        sid
        for sid, (_l, kind, _b) in STYLES.items()
        if kind == "person" and sid != "deity"
    }
    assert people == set(PERSON_STYLES)
    assert len(PERSON_STYLES) == 17


def test_the_owners_examples_read_as_tagged():
    assert reading_of("hearth", "Aldric Barrowford") == MASCULINE
    assert reading_of("hearth", "Wilfled Cooper") == FEMININE
    assert reading_of("sun", "Marina da Belvara") == FEMININE
    assert reading_of("sun", "Alessandro Corezzi") == MASCULINE
    assert reading_of("elf", "Aelith Lorthal") == EITHER
    assert reading_of("leshy", "Poppyling") == EITHER


def test_the_owners_names_review_a_masculine_first_piece_wins():
    """The owner's review, 2026-12-11: Hearthland's "either" names led by a
    plainly masculine piece read masculine, and a feminine ending on one is
    never offered as feminine."""
    from app.names.readings import MIXED

    for name in (
        "Brandlac Hobwell",
        "Grimlac Pikeden",
        "Rodmer Crowshaw",
        "Stanmer Lorimer",
    ):
        assert reading_of("hearth", name) == MASCULINE, name
    for name in ("Garrun Bramholt", "Rodrun Whitford"):
        assert reading_of("hearth", name) == MIXED, name
    # The ones the owner liked still read as they did.
    for name in (
        "Ranlac Yewcombe",
        "Wynwin Bramcombe",
        "Siglac Redwick",
        "Fenwin Greendale",
    ):
        assert reading_of("hearth", name) == EITHER, name
    for name in ("Tidwen Salter", "Edhild Lincombe", "Dagrun Leech"):
        assert reading_of("hearth", name) == FEMININE, name


@pytest.mark.parametrize(
    "style, name, want",
    [
        ("elf", "Faerawyn", FEMININE),
        ("elf", "Verrimir", MASCULINE),
        ("dwarf", "Tharrain", MASCULINE),
        ("north", "Ragnar", MASCULINE),
        ("north", "Hildra", FEMININE),
        ("catfolk", "Nyasa", FEMININE),
        ("kitsune", "Rita", EITHER),
        ("kitsune", "Chisa", FEMININE),
        ("tiefling", "Damael", EITHER),
        ("hearth", "Godwyn", "mixed"),
    ],
)
def test_the_owners_review_across_styles(style, name, want):
    """The owner's names review, 2026-12-11: endings and first pieces that read
    the other way from how they were tagged."""
    assert reading_of(style, name) == want


def test_a_name_pulling_both_ways_is_never_drawn_for_a_reading():
    import random

    from app.names.generate import generate

    for style in ("hearth", "north", "dwarf"):
        for reading in (FEMININE, MASCULINE, EITHER):
            for name in generate(style, 30, rng=random.Random(3), reading=reading):
                assert reading_of(style, name) == reading, (style, reading, name)


@pytest.mark.parametrize("style", PERSON_STYLES)
@pytest.mark.parametrize("reading", [FEMININE, MASCULINE, EITHER])
def test_a_reading_holds_every_name_drawn(style, reading):
    names = generate(
        style, 10, rng=random.Random(f"{style}-{reading}"), reading=reading
    )
    assert len(names) == 10
    fem, masc = ENDINGS[style]
    expect = reading
    if (reading == FEMININE and not fem) or (reading == MASCULINE and not masc):
        expect = EITHER
    assert {reading_of(style, n) for n in names} == {expect}


@pytest.mark.parametrize("style", ["hearth", "elf", "north", "kitsune", "towns"])
def test_without_a_reading_a_draw_is_unchanged(style):
    """No reading and no family: exactly the names drawn before #1376."""
    a = generate(style, 10, rng=random.Random(7))
    b = generate(style, 10, rng=random.Random(7), reading=None, family=None)
    c = generate(style, 10, rng=random.Random(7), reading="any")
    assert a == b == c


def test_northmarch_patronymics_follow_the_family_word():
    def tails(family):
        g = Gen(random.Random(3), family=family)
        out = Counter()
        for _ in range(3000):
            n = MAKERS["north"](g)
            if n and "-" not in n:
                out[re.search(r"(sson|sdottir|sbur)$", n).group(1)] += 1
        return set(out)

    assert tails("he") == {"sson"}
    assert tails("she") == {"sdottir"}
    assert tails("neutral") == {"sbur"}
    assert tails(None) == {"sson", "sdottir"}


def test_an_unknown_reading_is_refused():
    with pytest.raises(ValueError):
        generate("hearth", 1, rng=random.Random(1), reading="male")


# ── Pronouns ─────────────────────────────────────────────────────────────────


def test_the_default_mix_is_40_40_20():
    rng = random.Random("mix")
    n = 40000
    got = Counter(P.roll(P.DEFAULT_MIX, rng).label for _ in range(n))
    assert abs(got["she/her"] / n - 0.40) < 0.015
    assert abs(got["he/him"] / n - 0.40) < 0.015
    they = got["they/them"] + got["she/they"] + got["he/they"]
    assert abs(they / n - 0.20) < 0.015
    assert got["she/they"] and got["he/they"]
    # Neopronouns are opt-in: none in the default.
    assert set(got) == {"she/her", "he/him", "they/them", "she/they", "he/they"}


def test_neopronouns_and_typed_sets_come_only_when_switched_on():
    off = P.parse_mix({"weights": {"more": 50}}, strict=True)
    rng = random.Random(1)
    assert all(P.roll(off, rng).short for _ in range(2000))
    on = P.parse_mix(
        {
            "weights": {"she": 0, "he": 0, "they": 0, "more": 10},
            "neopronouns": ["xe", "fae"],
            "custom": [["ey", "em", "eir", "eirs", "emself"]],
        },
        strict=True,
    )
    labels = {P.roll(on, rng).label for _ in range(2000)}
    assert labels == {
        "xe/xem/xyr/xyrs/xemself",
        "fae/faer/faer/faers/faerself",
        "ey/em/eir/eirs/emself",
    }


def test_sets_are_held_in_five_forms():
    assert P.XE.forms == ("xe", "xem", "xyr", "xyrs", "xemself")
    assert P.ZE.label == "ze/hir/hir/hirs/hirself"
    assert P.THEY.forms == ("they", "them", "their", "theirs", "themselves")
    assert P.SHE.label == "she/her"


@pytest.mark.parametrize(
    "bad",
    [
        {"weights": {"she": -1}},
        {"weights": {"she": 0, "he": 0, "they": 0, "more": 0}},
        {"weights": {"she": 101}},
        {"weights": {"cis": 10}},
        {"neopronouns": ["zz"]},
        {"custom": [["xe", "xem"]]},
        {"custom": [["xe/xem", "xem", "xyr", "xyrs", "xemself"]]},
        {"custom": [["a", "b", "c", "d", "e"]] * 9},
        "she/her",
    ],
)
def test_a_bad_mix_is_refused_when_sent_and_ignored_when_stored(bad):
    with pytest.raises(P.MixError):
        P.parse_mix(bad, strict=True)
    assert P.parse_mix(bad) == P.DEFAULT_MIX


def test_the_default_is_stored_as_null():
    assert P.stored_mix(P.DEFAULT_MIX) is None
    assert P.stored_mix(P.parse_mix(None)) is None
    changed = P.parse_mix({"weights": {"she": 30}}, strict=True)
    assert P.stored_mix(changed)["weights"]["she"] == 30


def test_family_words_follow_pronouns_only():
    assert P.family_of(P.SHE) == "she"
    assert P.family_of("he/him") == "he"
    for s in (P.THEY, P.SHE_THEY, P.HE_THEY, P.XE, "ey/em/eir/eirs/emself", None, ""):
        assert P.family_of(s) == "neutral"


def test_the_name_usually_follows_the_pronouns():
    rng = random.Random(2)
    she = Counter(P.reading_for(P.SHE, rng) for _ in range(5000))
    assert she[FEMININE] > 3500 and she[EITHER] > 500 and not she[MASCULINE]
    they = Counter(P.reading_for(P.THEY, rng) for _ in range(5000))
    assert set(they) == {EITHER, "any"}


def test_nothing_rolled_labels_anyone_cis_or_trans():
    """The generator's whole vocabulary for a person: pronoun sets and
    readings. Neither says cis or trans."""
    words = " ".join(
        [
            s.label
            for s in (P.SHE, P.HE, P.THEY, P.SHE_THEY, P.HE_THEY, P.XE, P.ZE, P.FAE)
        ]
        + list(P.DEFAULT_WEIGHTS)
        + [FEMININE, MASCULINE, EITHER]
    )
    assert not re.search(r"\b(cis|trans)", words, re.I)
    assert not {f.name for f in E.Person.__dataclass_fields__.values()} & {
        "gender",
        "sex",
        "trans",
        "cis",
    }


# ── Family words in a company ────────────────────────────────────────────────


def test_relation_words_follow_pronouns():
    assert K.relation_word("the owner's child", "she") == "the owner's daughter"
    assert K.relation_word("the owner's child", "he") == "the owner's son"
    assert K.relation_word("the owner's child", "neutral") == "the owner's child"
    assert K.relation_word("the owner's sibling", "she") == "the owner's sister"
    assert K.relation_word("the owner's spouse", "he") == "the owner's husband"
    assert K.relation_word("the owner's spouse", "neutral") == "the owner's spouse"
    assert K.relation_word("the owner's partner", "she") == "the owner's partner"
    assert (
        K.relation_word("the owner's in-law", "neutral") == "the owner's sibling-in-law"
    )
    assert K.relation_word("the owner's in-law", "she") == "the owner's sister-in-law"


def test_titles_follow_pronouns():
    assert K.title_word("Stable boy", "she") == "Stable girl"
    assert K.title_word("Stable boy", "he") == "Stable boy"
    assert K.title_word("Stable boy", "neutral") == "Stable person"
    assert K.title_word("Miller's boy", "neutral") == "Miller's apprentice"
    assert K.title_word("Insurer's man", "she") == "Insurer's woman"
    assert K.title_word("Insurer's man", "neutral") == "Insurer's agent"
    assert K.title_word("Lord marshal", "neutral") == "Marshal"
    assert K.title_word("Call boy", "she") == "Call person"
    assert K.title_word("Delivery boy", "neutral") == "Delivery person"
    assert K.title_word("Potboy", "neutral") == "Pot washer"
    assert K.title_word("Master brewer", "she") == "Master brewer"


def test_firm_words_need_matching_kin():
    assert K.firm_words(0, 0) == []
    assert K.firm_words(1, 0) == ["Sons", "Son"]
    assert K.firm_words(2, 1) == ["Sons", "Daughters", "Daughter"]
    assert K.firm_words(0, 2) == ["Daughters"]


def test_companies_roll_people_with_pronouns_and_matching_words():
    rng = random.Random("people")
    draw = pool_draw_for(rng)
    seen_firm = Counter()
    seen_relation = set()
    for t in D.TRADES:
        for size in t["sizes"]:
            for _ in range(60):
                c = E.build_company(rng=rng, trade=t["id"], size=size, draw=draw)
                spouses = 0
                for p in c.people:
                    fam = P.family_of(p.pronouns)
                    if p.relation_key:
                        assert p.relation == K.relation_word(p.relation_key, fam)
                        seen_relation.add(p.relation)
                        spouses += p.relation_key in K.ONE_OF
                    if fam == "neutral":
                        assert not re.search(r"\b(boy|girl)\b", p.title), p.title
                    if fam == "he":
                        assert not re.search(r"\bgirl\b", p.title)
                    if fam == "she":
                        assert not re.search(r"\bboy\b", p.title)
                assert spouses <= 1
                m = re.search(r"& (Sons?|Daughters?)\b", c.name)
                if m:
                    seen_firm[m.group(1)] += 1
    # Both ways round come up; the exact counts each word needs are
    # test_firm_words_need_matching_kin's. A firm word is rare (a family name,
    # a child working there, then a coin toss), so roll on until each side has
    # shown rather than hang the test on one seed's luck.
    trades = [(t["id"], size) for t in D.TRADES for size in t["sizes"]]
    for i in range(3000):
        if set(seen_firm) & {"Sons", "Son"} and set(seen_firm) & {
            "Daughters",
            "Daughter",
        }:
            break
        trade, size = trades[i % len(trades)]
        c = E.build_company(rng=rng, trade=trade, size=size, draw=draw)
        m = re.search(r"& (Sons?|Daughters?)\b", c.name)
        if m:
            seen_firm[m.group(1)] += 1
    assert set(seen_firm) & {"Sons", "Son"}
    assert set(seen_firm) & {"Daughters", "Daughter"}
    assert {"the owner's daughter", "the owner's son", "the owner's child"} <= (
        seen_relation
    )
    assert {"the owner's wife", "the owner's husband", "the owner's spouse"} <= (
        seen_relation
    )


def test_a_company_draft_carries_each_persons_pronouns():
    rng = random.Random("draft")
    draft = E.roll_company("dnd5e", rng=rng, draw=pool_draw_for(rng))
    people = [p for p in draft.pages if p.entry_type == "npc"]
    assert people and all(p.pronouns for p in people)
    assert all("pronouns" in p.to_wire() for p in people)


def test_a_rolled_npc_page_carries_pronouns():
    rng = random.Random("npc")
    page = E._new_page("npc", "dnd5e", rng=rng, key="n1", draw=pool_draw_for(rng))
    assert page.pronouns in {
        "she/her",
        "he/him",
        "they/them",
        "she/they",
        "he/they",
    }


# ── The data review ─────────────────────────────────────────────────────────

#: Being trans or nonbinary as a secret, rumour, punchline or twist, and the
#: slurs. The review (2026-12-02) found none of these in the lists; this keeps
#: it so. "Translator" and "translates" are words, not matches.
_NEVER = re.compile(
    r"\b(trans|transgender|transsexual|transvestite|tranny|non-?binary|"
    r"genderqueer|gender|intersex|shemale|ladyboy|he-she|cross-?dress\w*|"
    r"dead-?name\w*|sex change|true sex)\b"
    r"|\b(secretly|really|actually|born|once|used to be|disguised as|"
    r"pretends? to be|passes? as|passing as)\s+an?\s+(man|woman|girl|boy|male|female)\b",
    re.I,
)


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for k, v in x.items():
            yield from _strings(k)
            yield from _strings(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _strings(v)


def _list_strings():
    for value in vars(L).values():
        if hasattr(value, "__dict__") and type(value).__name__ == "SimpleNamespace":
            yield from _strings(list(vars(value).values()))


def test_the_review_pattern_catches_what_it_is_for():
    for bad in (
        "Is secretly a woman and nobody knows",
        "They say the baker was born a girl",
        "Is trans and hides it",
        "Pretends to be a man to keep the job",
    ):
        assert _NEVER.search(bad), bad
    for fine in ("Translator", "Never translates a joke", "Stable boy", "Cooper"):
        assert not _NEVER.search(fine), fine


def test_no_generated_text_makes_an_identity_a_secret_rumour_or_joke():
    """Every trait, secret, want, fear, rumour, title and fact value Fill it in
    rolls, and every word the name generator joins."""
    found = [s for s in _strings(D._raw) if _NEVER.search(s)]
    found += [s for s in _list_strings() if _NEVER.search(s)]
    assert found == []


def test_the_writing_prompts_say_so_too():
    from app.services import generation_service as G

    assert "transgender or nonbinary is never" in G._INSTANT_NPC_SYSTEM_PROMPT
    assert "transgender or nonbinary is never" in G._RUMOR_SYSTEM_PROMPT
