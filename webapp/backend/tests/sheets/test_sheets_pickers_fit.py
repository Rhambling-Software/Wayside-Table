"""What the sheet's pickers open on (#1243, D314).

``GET .../sheets/{id}/picker`` and ``.../options`` answer ``fits`` (the stage 3
filters that match what fits this character at this step), ``fits_label``,
``filters`` and ``total``; ``f_*`` or ``all=1`` list the whole kind by those
filters instead of the D291 narrowing. The test sheets are the levelup tests':
Priya's Ossian Vale (PF2e Rogue 6, human, 35.2 gp) and Tam Ridley (5e Fighter 3).
"""

from __future__ import annotations

import pytest

from app.reference import browse_defs
from tests.sheets.test_sheet_content_packs import _character_sheet, _import
from tests.sheets.test_sheets_levelup import (
    _apply,
    _base,
    _class_sheet,
    _data,
    _ossian,
    _preview,
    _step,
    _tam,
)


async def _get(api, who, world, sheet, route, status=200, **params):
    r = await api(
        who, "GET", f"{_base(world)}/sheets/{sheet['id']}/{route}", params=params
    )
    assert r.status_code == status, r.text
    return r.json()


def _names(body) -> set[str]:
    return {r["name"] for r in body["results"]}


# ── fits, per system and kind ────────────────────────────────────────────────


async def test_pf2e_class_feat_step_fits_class_and_the_level_being_reached(
    api, world, db
):
    sheet, _ = await _ossian(api, world, db)
    body = await _get(api, "priya", world, sheet, "options", category="class")
    assert body["fits"] == {
        "type": "class",
        "class_or_ancestry": "rogue",
        "level": "..7",
    }
    assert body["fits_label"] == "Ossian Vale"
    assert isinstance(body["total"], int) and body["total"] >= 1
    assert {f["key"] for f in body["filters"]} >= {"type", "class_or_ancestry"}
    assert body["sorts"][0]["key"] == "name"
    # The list itself is the D291 one, under results.
    assert "Sudden Charge" not in _names(body)


async def test_pf2e_ancestry_feat_fits_the_ancestry(api, world, db):
    sheet, _ = await _ossian(api, world, db)
    body = await _get(
        api, "priya", world, sheet, "picker", kind="feat", category="ancestry"
    )
    assert body["fits"] == {
        "type": "ancestry",
        "class_or_ancestry": "human",
        "level": "..6",
    }
    assert body["page"] == 1 and body["per_page"] == 20


async def test_a_general_feat_step_fits_a_type_and_a_level_only(api, world, db):
    sheet, _ = await _ossian(api, world, db)
    body = await _get(api, "priya", world, sheet, "options", step="feat_general")
    assert body["fits"] == {"type": "general,skill", "level": "..7"}


async def test_pf2e_item_fits_the_level_and_the_gold_on_the_sheet(api, world, db):
    sheet, _ = await _ossian(api, world, db)
    body = await _get(
        api, "priya", world, sheet, "picker", kind="item", field="inventory"
    )
    # 34 gp and 12 sp.
    assert body["fits"] == {"level": "..6", "price": "..35.2"}
    assert body["total"] > 0


async def test_no_gold_on_the_sheet_sets_no_price(api, world, db):
    """A new character's wealth is 0 until someone fills it in; capping the list
    at 0 gp offered only free items (#1243 render check). No price, then."""
    zero = {"wealth.pp": 0, "wealth.gp": 0, "wealth.sp": 0, "wealth.cp": 0}
    sheet, _ = await _caster(api, world, db, **zero)
    body = await _get(
        api, "priya", world, sheet, "picker", kind="item", field="inventory"
    )
    assert "price" not in body["fits"]
    assert body["fits"]["level"] == "..6"


async def _caster(api, world, db, **extra):
    ids = await _import(db, "pf2e")
    data = {
        **_data("pf2e/fixtures/ossian-vale-level-6.json"),
        "spellcasting.tradition": "primal",
        **extra,
    }
    return await _character_sheet(api, world, db, "pf2e", data), ids


async def test_pf2e_spell_fits_the_tradition_and_up_to_the_highest_rank(api, world, db):
    sheet, _ = await _caster(api, world, db, **{"slots.2.count": 3})
    body = await _get(
        api, "priya", world, sheet, "picker", kind="spell", field="spells"
    )
    assert body["fits"] == {"tradition": "primal", "rank": "1..2"}


async def test_pf2e_spell_rank_falls_back_to_the_cantrip_rank(api, world, db):
    sheet, _ = await _caster(api, world, db)
    body = await _get(
        api, "priya", world, sheet, "picker", kind="spell", field="spells"
    )
    assert body["fits"] == {"tradition": "primal", "rank": "1..3"}  # ceil(6 / 2)


async def test_a_fact_the_sheet_lacks_is_left_out_not_guessed(api, world, db):
    sheet, _ = await _ossian(api, world, db)  # no tradition
    body = await _get(
        api, "priya", world, sheet, "picker", kind="spell", field="spells"
    )
    assert body["fits"] == {}


async def test_dnd5e_spell_fits_the_class_and_the_highest_slot(api, world, db):
    ids = await _import(db, "dnd5e")
    data = {
        **_data("dnd5e/fixtures/tam-ridley-level-3.json"),
        "spellcasting.ability": "int",
        "spellcasting.progression": "full",
    }
    sheet = await _character_sheet(api, world, db, "dnd5e", data)
    from tests.sheets.test_sheet_content_packs import _add

    sheet = await _add(api, world, sheet, "class", ids["class/fighter"], {})
    body = await _get(
        api, "priya", world, sheet, "picker", kind="spell", field="spells"
    )
    assert body["fits"] == {"class": "fighter", "level": "1..2"}


async def test_dnd5e_feat_step_fits_its_category(api, world, db):
    sheet, _ = await _tam(api, world, db)
    body = await _get(api, "priya", world, sheet, "options", category="general")
    assert body["fits"]["category"] == "general,skill"


def test_fits_for_leaves_out_what_the_facts_lack():
    facts = {"character.level": 6, "step.level": 7}
    assert browse_defs.fits_for("pf2e", "feat", facts) == {"level": "..7"}
    assert browse_defs.fits_for("pf2e", "item", facts) == {"level": "..6"}
    assert browse_defs.fits_for("pf2e", "creature", facts) == {}
    assert browse_defs.fits_for("nothing", "feat", facts) == {}


def test_a_fits_rule_must_name_a_known_fact_and_a_real_filter():
    from pydantic import ValidationError

    base = {"browse": {"id": "x", "system": "x", "version": 1}}
    bad_fact = {
        **base,
        "kinds": {"feat": {"fits": [{"filter": "level", "range_to": "character.wit"}]}},
    }
    with pytest.raises(ValidationError):
        browse_defs.parse_definition(bad_fact)
    no_filter = {
        **base,
        "kinds": {"feat": {"fits": [{"filter": "nope", "is": "character.class"}]}},
    }
    with pytest.raises(ValidationError):
        browse_defs.parse_definition(no_filter)


# ── f_* and all=1 replace the D291 narrowing ─────────────────────────────────


async def test_f_params_replace_the_narrowing_and_all_lists_the_kind(api, world, db):
    sheet, ids = await _class_sheet(api, world, db, class_name="Rogue", level=7)
    legacy = await _get(api, "dana", world, sheet, "options", category="class")
    assert "Sudden Charge" not in _names(legacy)

    widened = await _get(
        api,
        "dana",
        world,
        sheet,
        "options",
        category="class",
        f_type="class",
        per_page=100,
    )
    by_name = {r["name"]: r for r in widened["results"]}
    # Another class's feat is listed now, and says why it cannot be taken.
    assert by_name["Sudden Charge"]["eligible"] is False
    assert by_name["Sudden Charge"]["why"] == "A fighter feat."
    assert by_name["Gang Up"]["eligible"] is True
    assert widened["total"] == len(widened["results"])

    everything = await _get(
        api, "dana", world, sheet, "options", category="class", all=1, per_page=100
    )
    assert everything["total"] > widened["total"]
    assert "Dwarven Lore" in _names(everything)


async def test_the_picker_widens_the_same_way(api, world, db):
    sheet, ids = await _ossian(api, world, db)
    human = ids["ancestry/human"]
    legacy = await _get(
        api, "priya", world, sheet, "picker", kind="feat", category="ancestry",
        ancestry_id=human,
    )  # fmt: skip
    assert "Dwarven Lore" not in _names(legacy)
    widened = await _get(
        api, "priya", world, sheet, "picker", kind="feat", category="ancestry",
        f_type="ancestry", limit=100, ancestry_id=human,
    )  # fmt: skip
    assert "Dwarven Lore" in _names(widened)
    everything = await _get(api, "priya", world, sheet, "picker", kind="feat", all=1)
    assert everything["total"] > widened["total"]


async def test_with_no_params_the_picker_answers_as_before(api, world, db):
    sheet, _ = await _ossian(api, world, db)
    body = await _get(
        api, "priya", world, sheet, "picker", kind="feat", category="ancestry"
    )
    assert set(body) >= {"accepts", "results", "fits", "fits_label", "filters", "total"}
    assert "feat" in body["accepts"]
    assert all(r["fields"]["category"] == "ancestry" for r in body["results"])


# ── counts follow the selection ──────────────────────────────────────────────


async def test_total_and_filter_counts_follow_the_selection(api, world, db):
    sheet, _ = await _class_sheet(api, world, db, class_name="Rogue", level=7)
    kinds = await _get(api, "dana", world, sheet, "picker", kind="feat", all=1)
    classes = await _get(
        api, "dana", world, sheet, "picker", kind="feat", f_type="class", per_page=100
    )
    rogues = await _get(
        api, "dana", world, sheet, "picker", kind="feat",
        f_type="class", f_class_or_ancestry="rogue", per_page=100,
    )  # fmt: skip
    assert rogues["total"] < classes["total"] < kinds["total"]
    assert rogues["total"] == len(rogues["results"])
    type_filter = next(f for f in classes["filters"] if f["key"] == "type")
    counts = {c["value"]: c["count"] for c in type_filter["choices"]}
    # A filter's own selection never narrows its own choices (D311).
    assert counts["class"] == classes["total"]
    assert counts["ancestry"] > 0
    other = next(f for f in rogues["filters"] if f["key"] == "class_or_ancestry")
    rogue = next(c for c in other["choices"] if c["value"] == "rogue")
    assert rogue["count"] == rogues["total"]


async def test_f_level_is_the_level_range(api, world, db):
    sheet, _ = await _ossian(api, world, db)
    low = await _get(
        api, "priya", world, sheet, "picker", kind="feat", f_level="..1", per_page=100
    )
    assert low["results"] and all(r["level"] <= 1 for r in low["results"])
    every = await _get(api, "priya", world, sheet, "picker", kind="feat", all=1)
    assert low["total"] < every["total"]


async def test_paging(api, world, db):
    sheet, _ = await _ossian(api, world, db)
    one = await _get(
        api, "priya", world, sheet, "picker", kind="feat", all=1, per_page=3
    )
    two = await _get(
        api, "priya", world, sheet, "picker", kind="feat", all=1, per_page=3, page=2
    )
    assert (one["page"], two["page"], two["per_page"]) == (1, 2, 3)
    assert len(one["results"]) == 3
    assert not _names(one) & _names(two)


# ── a widened list never widens what can be saved ────────────────────────────


async def test_a_widened_choice_is_still_refused_at_the_preview_and_the_apply(
    api, world, db
):
    sheet, ids = await _class_sheet(api, world, db, class_name="Rogue", level=7)
    widened = await _get(
        api, "dana", world, sheet, "options", step="feat_class", f_type="class",
        per_page=100,
    )  # fmt: skip
    chosen = next(r for r in widened["results"] if r["name"] == "Sudden Charge")
    assert chosen["eligible"] is False
    choice = {"feat_class": {"entry_id": chosen["entry_id"]}}
    p = await _preview(api, "dana", world, sheet, choices=choice)
    step = _step(p, "feat_class")
    assert (step["done"], step["blocking"]) == (False, "A fighter feat.")
    r = await _apply(api, "dana", world, sheet, status=422, choices=choice)
    assert "feat_class" in {e["path"] for e in r["errors"]}


# ── authorisation and bad requests are as before ─────────────────────────────


async def test_only_an_editor_reads_either_route(api, world, db):
    sheet, _ = await _ossian(api, world, db)
    for route, params in (
        ("picker", {"kind": "feat", "all": 1}),
        ("options", {"category": "class", "f_type": "class"}),
        ("picker", {"kind": "feat"}),
    ):
        await _get(api, "marcus", world, sheet, route, status=403, **params)


async def test_a_filter_the_kind_does_not_have_is_a_400(api, world, db):
    sheet, _ = await _ossian(api, world, db)
    r = await _get(
        api, "priya", world, sheet, "picker", status=400, kind="feat", f_nope="x"
    )
    assert r["detail"] == "No such filter: nope"
    r = await _get(
        api, "priya", world, sheet, "options", status=400, category="class", f_level="x"
    )
    assert "range" in r["detail"] or "numbers" in r["detail"]
