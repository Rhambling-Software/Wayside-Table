"""The built-in name generator's engine (#1257, D330, D331).

No database: these are the lists, the joins, the filters and the set rules.
"""

import random
import re

import pytest

from app.names import STYLES, generate, name_key, styles_for_kind
from app.names.catalog import STYLE_ROWS
from app.names.filters import ok
from app.names.kinds import people_styles

ALL = [row[0] for row in STYLE_ROWS]


def test_there_are_forty_four_styles_in_the_sites_order():
    assert len(ALL) == 44
    assert ALL[:4] == ["hearth", "sun", "north", "elf"]
    assert ALL[-2:] == ["battle", "festival"]
    # The five styles retired on 3 Nov are not offered.
    for retired in ("town", "inn", "geo", "org", "ship"):
        assert retired not in ALL
    assert all(STYLES[s][0] and STYLES[s][2] for s in ALL)


@pytest.mark.parametrize("style", ALL)
def test_a_style_draws_ten_clean_names_for_any_seed(style):
    kind = STYLES[style][1]
    for seed in range(300):
        names = generate(style, 10, rng=random.Random(seed))
        assert len(names) == 10, (style, seed, names)
        assert len({name_key(n) for n in names}) == 10, (style, seed, names)
        for n in names:
            assert ok(n, kind), (style, seed, n)
            assert n == n.strip() and "  " not in n


def test_the_same_seed_draws_the_same_set():
    for style in ("hearth", "company", "house"):
        a = generate(style, 10, rng=random.Random(42))
        b = generate(style, 10, rng=random.Random(42))
        c = generate(style, 10, rng=random.Random(43))
        assert a == b
        assert a != c


@pytest.mark.parametrize("style", ["hearth", "elf", "city", "deity", "tavern", "house"])
def test_a_set_is_varied(style):
    """No two share a first letter or the end of their first word."""
    for seed in range(50):
        names = generate(style, 10, rng=random.Random(seed))
        cores = [re.sub(r"^(The|House) ", "", n) for n in names]
        assert len({c[0].lower() for c in cores}) == 10, names
        assert len({c.split(" ")[0][-3:].lower() for c in cores}) == 10, names


def test_exclusion_is_by_key_and_ignores_case_and_spacing():
    first = generate("hearth", 10, rng=random.Random(1))
    muddled = [f"  {n.upper().replace(' ', '   ')} " for n in first]
    again = generate("hearth", 10, rng=random.Random(1), exclude=muddled)
    assert len(again) == 10
    assert not ({name_key(n) for n in first} & {name_key(n) for n in again})


def test_name_key_folds_case_punctuation_and_space():
    assert name_key("  St  Odile's   Chapel ") == "st odiles chapel"
    assert name_key("Soft-Step") == "softstep"
    assert name_key("THE Crooked  Hound") == name_key("the crooked hound")


def test_a_style_that_runs_out_returns_fewer_and_does_not_raise():
    everything = set()
    for seed in range(40):
        everything.update(generate("realm", 10, rng=random.Random(seed)))
    # The pool for 'realm' is finite: ask for more than is left.
    left = generate("realm", 10, rng=random.Random(5), exclude=everything)
    assert len(left) <= 10


def test_an_unknown_style_is_a_value_error():
    with pytest.raises(ValueError):
        generate("nonesuch", 10, rng=random.Random(1))


# ── The place slot (D330) ────────────────────────────────────────────────────


def _many(style, place=None, seeds=60):
    out = []
    for seed in range(seeds):
        out += generate(style, 10, rng=random.Random(seed), place=place)
    return out


@pytest.mark.parametrize(
    "style, shape",
    [
        ("guild", r"^The Hollowford .+ Guild$"),
        ("house", r"^House .+ of Hollowford — .+$"),
        ("temple", r"^Hollowford (Abbey|Priory|Minster|Kirk)$"),
    ],
)
def test_a_supplied_place_appears_in_the_names_that_name_one(style, shape):
    names = _many(style, "Hollowford")
    assert any("Hollowford" in n for n in names)
    assert any(re.search(shape, n) for n in names)


def test_a_supplied_place_reaches_a_company_s_region_too():
    names = _many("company", "Hollowford")
    assert any(re.search(r"^The Hollowford .*(Company|Bank)", n) for n in names)
    assert any(re.search(r"^The \w+ Hollowford Company$", n) for n in names)


def test_a_supplied_place_is_not_held_to_the_famous_place_filter():
    # "Waterdeep" is on the famous list; it is the GM's own town here.
    names = _many("house", "Waterdeep")
    assert any("of Waterdeep" in n for n in names)


def test_without_a_place_each_name_makes_its_own():
    seats = set()
    for n in _many("house", None):
        m = re.search(r" of (\S+) — ", n)
        assert m, n
        seats.add(m.group(1))
    assert len(seats) > 50
    guild_towns = [n for n in _many("guild") if re.match(r"^The \S+ \S+ Guild$", n)]
    assert guild_towns


# ── Kinds → styles (D331) ────────────────────────────────────────────────────

HUMANS = ["hearth", "sun", "north"]


def test_people_lead_with_the_campaign_systems_peoples():
    pf2e = people_styles("pf2e")
    assert pf2e[:9] == HUMANS + [
        "kobold",
        "leshy",
        "catfolk",
        "ratfolk",
        "kitsune",
        "tengu",
    ]
    dnd = people_styles("dnd5e")
    assert dnd[:5] == HUMANS + ["dragonborn", "tiefling"]
    generic = people_styles("generic")
    assert generic[:3] == HUMANS
    assert generic == people_styles(None)
    # Every system still offers every people, once.
    for order in (pf2e, dnd, generic):
        assert sorted(order) == sorted(set(order))
        assert set(order) == {r[0] for r in STYLE_ROWS if r[2] == "person"} - {"deity"}


def test_each_kind_offers_its_styles_in_order():
    assert styles_for_kind("npc", "dnd5e") == styles_for_kind(
        "player_character", "dnd5e"
    )
    assert styles_for_kind("settlement") == [
        "village",
        "towns",
        "city",
        "street",
        "temple",
    ]
    assert styles_for_kind("geography") == [
        "forest",
        "mountain",
        "cave",
        "water",
        "coast",
        "wild",
    ]
    assert styles_for_kind("country") == ["realm"]
    assert styles_for_kind("organization") == ["guild", "company", "order", "house"]
    assert styles_for_kind("business") == ["company", "tavern", "lodging"]
    assert styles_for_kind("artifact") == ["item", "boat", "merchant", "warship"]
    assert styles_for_kind("creature") == ["animal"]
    assert styles_for_kind("historical_event") == ["battle", "festival"]
    assert styles_for_kind("document") == ["book"]
    deity = styles_for_kind("deity", "pf2e")
    assert deity[0] == "deity" and deity[1:] == people_styles("pf2e")
    assert styles_for_kind("concept") == []
    assert styles_for_kind("quest") == []
    assert styles_for_kind("nonesuch") is None


def test_every_lore_type_has_a_kind():
    from app.models.lore_entry import LoreType

    for t in LoreType:
        assert styles_for_kind(t.value) is not None, t
