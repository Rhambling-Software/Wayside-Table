"""The engine (#1328): every check ``fill_engine_check.js`` runs, over every
trade at every size, plus the calls the editor needs (one fact, the rest of a
page). ``QB_FILL_ROLLS`` sets the rolls per trade and size (300 here, 2,000 for
a long local run)."""

from __future__ import annotations

import random

import pytest

from app.fill import data as D
from app.fill import engine as E
from app.fill import policy
from app.services import wiki_facts
from tests.fill.support import (
    IN_LAWS,
    LIVE,
    ROLLS,
    check_company,
    pool_draw_for,
)

STYLE_SETS = [["hearth"], ["hearth", "sun", "north"], E.person_styles()]


@pytest.mark.parametrize("trade", D.TRADES, ids=[t["id"] for t in D.TRADES])
def test_every_size_of_a_trade_rolls_clean(trade):
    rng = random.Random(f"fill-{trade['id']}")
    draw = pool_draw_for(rng)
    failures: set[str] = set()
    reached: set[str] = set()
    for size in trade["sizes"]:
        for i in range(max(ROLLS, 300)):
            # Most rolls use one style (fast); some mix them all, so the
            # surname rule is tried on every style.
            styles = (
                STYLE_SETS[2]
                if i % 10 == 0
                else STYLE_SETS[1]
                if i % 10 < 3
                else STYLE_SETS[0]
            )
            c = E.build_company(
                rng=rng, trade=trade["id"], size=size, styles=styles, draw=draw
            )
            failures.update(check_company(c, trade, size, f"{trade['id']} {size}"))
            reached.update(p.job for p in c.people)
    assert sorted(failures) == []
    # Every job, trade and size reached, so no recipe is dead data.
    largest = trade["sizes"][-1]
    for j in D.JOBS:
        if trade["id"] in j["trades"] and D.SIZES.index(j["minSize"]) <= D.SIZES.index(
            largest
        ):
            assert j["id"] in reached, f"job {j['id']} never came up in {trade['id']}"


@pytest.mark.parametrize("trade", D.TRADES, ids=[t["id"] for t in D.TRADES])
def test_names_drawn_live_from_the_generators_roll_clean(trade):
    rng = random.Random(f"live-{trade['id']}")
    failures: set[str] = set()
    for size in trade["sizes"]:
        for i in range(LIVE):
            styles = STYLE_SETS[2] if i % 2 else STYLE_SETS[1]
            c = E.build_company(rng=rng, trade=trade["id"], size=size, styles=styles)
            failures.update(check_company(c, trade, size, f"live {trade['id']} {size}"))
    assert sorted(failures) == []


def test_surprise_me_always_gives_a_real_trade_and_size():
    rng = random.Random("surprise")
    draw = pool_draw_for(rng)
    failures: set[str] = set()
    for _ in range(ROLLS):
        c = E.build_company(rng=rng, draw=draw)
        t = D.TRADES_BY_ID[c.trade["id"]]
        assert c.size in t["sizes"]
        failures.update(check_company(c, t, c.size, f"surprise {t['id']} {c.size}"))
    assert sorted(failures) == []


@pytest.mark.parametrize("size", D.SIZES)
def test_a_size_with_any_trade_and_magic_off_never_yields_magic(size):
    rng = random.Random(f"nomagic-{size}")
    draw = pool_draw_for(rng)
    for _ in range(max(ROLLS // 4, 40)):
        c = E.build_company(rng=rng, size=size, magic=False, draw=draw)
        assert not c.trade.get("magic")
        assert c.size == size


def test_asking_for_the_magic_trade_with_magic_off_stops():
    with pytest.raises(E.FillError):
        E.build_company(rng=random.Random(1), trade="magic", magic=False)


def test_a_size_the_trade_does_not_come_in_is_refused():
    with pytest.raises(E.FillError):
        E.build_company(rng=random.Random(1), trade="mercenary", size="small")


def test_an_unknown_trade_is_refused():
    with pytest.raises(E.FillError):
        E.build_company(rng=random.Random(1), trade="no-such-trade")


def test_the_magic_trade_comes_up_while_switched_on():
    rng = random.Random("magic")
    draw = pool_draw_for(rng)
    assert any(
        E.build_company(rng=rng, draw=draw).trade.get("magic") for _ in range(4000)
    )


def test_in_laws_and_family_names_actually_come_up():
    """The new rules were exercised, not just never reached: an in-law with a
    surname of their own, and a family-named company with a blood relative."""
    rng = random.Random("rules")
    draw = pool_draw_for(rng)
    in_laws = family_names = 0
    for t in D.TRADES:
        for size in t["sizes"]:
            for _ in range(60):
                c = E.build_company(
                    rng=rng, trade=t["id"], size=size, styles=STYLE_SETS[1], draw=draw
                )
                in_laws += sum(1 for p in c.people if p.relation_key in IN_LAWS)
                if any(w in c.name for w in ("& Kin", "& Family", "& Children")):
                    family_names += 1
    assert in_laws > 0
    assert family_names > 0


def test_a_family_named_company_always_has_a_blood_relative():
    rng = random.Random("family")
    draw = pool_draw_for(rng)
    seen = 0
    for t in D.TRADES:
        for size in t["sizes"]:
            for _ in range(80):
                c = E.build_company(rng=rng, trade=t["id"], size=size, draw=draw)
                if any(w in c.name for w in ("& Kin", "& Family", "& Children")):
                    seen += 1
                    assert any(p.blood for p in c.people)
    assert seen


def test_in_laws_have_their_own_surname():
    rng = random.Random("inlaw")
    draw = pool_draw_for(rng)
    seen = 0
    for t in D.TRADES:
        for size in t["sizes"]:
            for _ in range(80):
                c = E.build_company(
                    rng=rng, trade=t["id"], size=size, styles=STYLE_SETS[1], draw=draw
                )
                for p in c.people[1:]:
                    if p.relation_key in IN_LAWS:
                        seen += 1
                        assert p.surname != c.people[0].surname
                        assert not p.blood
    assert seen


def test_nearly_same_matches_the_source():
    assert E.nearly_same("Sells ale.", "sells ale")
    assert E.nearly_same(
        "Brews strong ale for the street", "Brews the strong ale for street"
    )
    assert not E.nearly_same("Brews ale", "Mends boots")
    assert not E.nearly_same("", "Mends boots")


def test_a_fixed_seed_gives_a_fixed_company():
    a = E.roll_company("pf2e", rng=random.Random(42)).to_wire()
    b = E.roll_company("pf2e", rng=random.Random(42)).to_wire()
    assert a == b
    assert a != E.roll_company("pf2e", rng=random.Random(43)).to_wire()


# ── A company as pages ───────────────────────────────────────────────────────


@pytest.mark.parametrize("system", D.SYSTEMS)
def test_each_systems_name_styles_make_clean_companies(system):
    styles = policy.name_styles_for(system)
    assert set(styles) <= set(E.person_styles())
    rng = random.Random(f"styles-{system}")
    draw = pool_draw_for(rng)
    failures: set[str] = set()
    for t in D.TRADES:
        size = t["sizes"][0]
        for _ in range(15):
            c = E.build_company(
                rng=rng, trade=t["id"], size=size, styles=styles, draw=draw
            )
            failures.update(check_company(c, t, size, f"{system} {t['id']}"))
    assert sorted(failures) == []


def test_the_company_draft_is_a_business_and_its_people():
    d = E.roll_company("dnd5e", rng=random.Random(5), trade="smithy", size="medium")
    npcs = [p for p in d.pages if p.entry_type == "npc"]
    assert len(npcs) == len(d.company.people)
    assert [p.entry_type for p in d.pages if p.entry_type != "npc"] == ["settlement"]
    keys = [p.key for p in d.pages]
    assert keys == [f"p{i}" for i in range(1, len(keys) + 1)]
    labels = [f.label for f in d.facts]
    assert labels[:2] == ["Trade", "Owner"]
    assert labels.count("Staff") == len(npcs) - 1
    assert "Location" in labels and "Prices" in labels and "Hours" in labels
    # Owner and staff and the place are other pages of the bundle.
    owner = next(f for f in d.facts if f.label == "Owner")
    assert owner.page_key == npcs[0].key and owner.value == npcs[0].title
    # What it does is the business page's text.
    for line in d.does:
        assert line in d.body
    # The secret, want and fear are the owner's; the rumours are on the page
    # they are about.
    assert d.company.secret in npcs[0].body
    assert ":::gm" in npcs[0].body
    assert [f.label for f in npcs[0].facts if f.visibility == "gm"] == [
        policy.WANT_LABEL,
        policy.FEAR_LABEL,
    ]
    for text, subject in zip(d.company.rumours, d.company.rumour_subjects):
        page_body = d.body if subject is None else npcs[subject].body
        assert text in page_body


def test_a_players_company_leaves_out_what_only_a_gm_can_save():
    d = E.roll_company("generic", rng=random.Random(5), include_gm=False)
    assert ":::gm" not in d.body
    for p in d.pages:
        assert ":::gm" not in p.body
        assert all(f.visibility is None for f in p.facts)


def test_a_company_at_an_existing_place_makes_no_settlement():
    d = E.roll_company(
        "generic",
        rng=random.Random(9),
        trade="smithy",
        size="small",
        place=("11111111-1111-1111-1111-111111111111", "Kettlebridge"),
    )
    assert all(p.entry_type == "npc" for p in d.pages)
    loc = next(f for f in d.facts if f.label == "Location")
    assert loc.related_entry_id == "11111111-1111-1111-1111-111111111111"
    assert loc.page_key is None and loc.value == "Kettlebridge"


def test_a_roll_at_an_existing_place_is_clean_for_every_trade():
    rng = random.Random("place")
    draw = pool_draw_for(rng)
    failures: set[str] = set()
    for t in D.TRADES:
        for size in t["sizes"]:
            for _ in range(20):
                c = E.build_company(
                    rng=rng,
                    trade=t["id"],
                    size=size,
                    draw=draw,
                    existing_place=("x", "Kettlebridge"),
                )
                failures.update(check_company(c, t, size, f"place {t['id']} {size}"))
    assert sorted(failures) == []


# ── One fact, and the rest of a page ─────────────────────────────────────────


def _values(entry_type: str, label: str, system: str) -> set[str]:
    spec = D.FACT_VALUES[entry_type][label]
    return {text for text, _w in E._entries(spec, system, True)}


@pytest.mark.parametrize(
    "entry_type,label",
    [
        (t, lb)
        for t, tables in D.FACT_VALUES.items()
        for lb, s in tables.items()
        if not s.get("dependsOn")
    ],
)
@pytest.mark.parametrize("system", D.SYSTEMS)
def test_every_table_rolls_a_value_from_its_own_list(entry_type, label, system):
    rng = random.Random(f"{entry_type}{label}{system}")
    allowed = _values(entry_type, label, system)
    for _ in range(25):
        assert E.roll_value(system, entry_type, label, rng=rng) in allowed


@pytest.mark.parametrize(
    "entry_type,label",
    [
        (t, lb)
        for t, tables in D.FACT_VALUES.items()
        for lb, s in tables.items()
        if s.get("dependsOn")
    ],
)
def test_a_dependent_table_honours_what_it_depends_on(entry_type, label):
    spec = D.FACT_VALUES[entry_type][label]
    rng = random.Random(label)
    for base, values in spec["by"].items():
        for _ in range(10):
            got = E.roll_value(
                "generic", entry_type, label, rng=rng, context={spec["dependsOn"]: base}
            )
            assert got in values
    # With nothing to depend on, still a value from the table.
    assert E.roll_value("generic", entry_type, label, rng=rng) in {
        v for vs in spec["by"].values() for v in vs
    }


def test_a_weighted_table_follows_its_weights():
    rng = random.Random(3)
    got = [E.roll_value("generic", "npc", "Status", rng=rng) for _ in range(2000)]
    assert got.count("Alive") > 1500  # w 27 of 30


def test_the_trade_table_leaves_magic_out_where_the_system_does_not_sell_it():
    rng = random.Random(4)
    magic = D.TRADES_BY_ID["magic"]["label"]
    seen = {E.roll_value("generic", "business", "Trade", rng=rng) for _ in range(800)}
    assert magic not in seen
    seen = {E.roll_value("pf2e", "business", "Trade", rng=rng) for _ in range(1500)}
    assert magic in seen


def test_the_role_table_is_the_jobs():
    assert _values("npc", "Role", "generic") == {j["label"] for j in D.JOBS}


@pytest.mark.parametrize("system", D.SYSTEMS)
def test_a_link_fact_is_a_new_page_of_the_right_type_one_level_deep(system):
    rng = random.Random(f"link-{system}")
    for entry_type, tables in wiki_facts.load()[system].items():
        for item in tables:
            label = item["label"]
            if item.get("known") or label not in E.LINK_TARGETS:
                continue
            for _ in range(5):
                r = E.roll_fact(system, entry_type, label, rng=rng)
                assert r.kind == "page" and r.new is not None
                assert r.new.entry_type in E.LINK_TARGETS[label]
                assert r.new.title
                # Its own value facts are rolled; its own links stay empty.
                for f in r.new.facts:
                    assert f.value and f.page_key is None
                    assert f.label not in E.LINK_TARGETS
                    assert f.label in D.FACT_VALUES[r.new.entry_type]


def test_new_pages_get_keys_in_order():
    rng = random.Random(8)
    keys = E.Keys()
    a = E.roll_fact("generic", "npc", "Home", rng=rng, keys=keys)
    b = E.roll_fact("generic", "npc", "Allegiances", rng=rng, keys=keys)
    assert (a.new.key, b.new.key) == ("n1", "n2")


def test_a_free_fact_or_a_known_one_or_a_stranger_is_not_rolled():
    rng = random.Random(1)
    for entry_type, label in (
        ("player_character", "Role"),
        ("npc", "First met"),
        ("npc", "Nonsense"),
        ("quest", "Anything"),
    ):
        with pytest.raises(E.FillError):
            E.roll_fact("generic", entry_type, label, rng=rng)


def test_roll_the_rest_never_rolls_a_known_or_a_filled_fact():
    rng = random.Random(2)
    got = E.roll_page(
        "generic",
        "npc",
        rng=rng,
        filled={"Role": "Harbourmaster", "home": "Ickhurst"},
        known=["Status"],
    )
    labels = [r.label for r in got]
    assert labels == [
        "Allegiances"
    ]  # Role, Home filled; Status known; the rest known/free
    # Nothing filled and nothing known: every table and link fact.
    every = E.roll_page("generic", "npc", rng=rng)
    assert [r.label for r in every] == ["Role", "Home", "Allegiances", "Status"]
    # A blank value is empty.
    again = E.roll_page("generic", "npc", rng=rng, filled={"Role": "  "})
    assert "Role" in [r.label for r in again]


def test_roll_the_rest_rolls_a_population_from_the_size_it_has():
    rng = random.Random(6)
    for _ in range(20):
        got = E.roll_page("generic", "settlement", rng=rng, filled={"Size": "City"})
        pop = next(r for r in got if r.label == "Population")
        assert pop.value in D.FACT_VALUES["settlement"]["Population"]["by"]["City"]
    # Rolled together, the Population follows the Size just rolled.
    for _ in range(20):
        got = {r.label: r for r in E.roll_page("generic", "settlement", rng=rng)}
        size = got["Size"].value
        assert (
            got["Population"].value
            in D.FACT_VALUES["settlement"]["Population"]["by"][size]
        )


def test_roll_the_rest_is_repeatable_from_a_seed():
    def run(seed):
        return [
            (r.label, r.value, r.new.to_wire() if r.new else None)
            for r in E.roll_page("pf2e", "business", rng=random.Random(seed))
        ]

    assert run(11) == run(11)


# ── The open decisions are one name each ─────────────────────────────────────


def test_the_recommended_answers():
    assert policy.system_sells_magic("pf2e") and policy.system_sells_magic("dnd5e")
    assert not policy.system_sells_magic("generic") and not policy.system_sells_magic(
        None
    )
    assert policy.should_summarise("Some text") and not policy.should_summarise("  \n")
    assert policy.name_styles_for("generic") == ["hearth", "sun", "north"]
    assert "elf" in policy.name_styles_for("pf2e")
    assert policy.name_styles_for("unknown") == policy.name_styles_for("generic")
    assert policy.gm_block("x") == ":::gm\nx\n:::"
