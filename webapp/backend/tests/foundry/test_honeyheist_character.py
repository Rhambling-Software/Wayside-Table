"""The Honey Heist character map (#1528, docs/design/foundry-honeyheist.md): pure.

The Foundry side is ``tests/fixtures/foundry_honeyheist/boris.json``, hand-built
from the system's data model (see the NOTICE beside it).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.foundry.adapters import honeyheist_character as H

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "foundry_honeyheist"
DEFINITION = (
    Path(__file__).resolve().parents[2] / "app/sheets/builtin/honeyheist/character.json"
)


def boris() -> dict:
    return json.loads((FIXTURES / "boris.json").read_text())


#: Boris as a Wayside Table sheet.
DATA = {
    "name": "Boris Pawlowski",
    "descriptor": "Washed-up",
    "kind": "Grizzly",
    "role": "Driver",
    "hat": "Fez and Crown",
    "bear": 4,
    "disguise.top_colour": "Fluorescent Yellow",
    "disguise.top": "Trench Coat",
    "disguise.bottom_colour": "Tartan",
    "disguise.bottom": "Cargo Pants",
    "disguise.accessory": "Cool Shades",
    "relationships": [{"name": "Ursula", "relationship": "Sibling rival"}],
}


def payload(data=None, **kw):
    return H.character_payload(link="L1", data=data or DATA, rows=[], create=True, **kw)


# ── The tables against the sheet definition ──────────────────────────────────


def test_the_choice_lists_are_the_sheets():
    fields = json.loads(DEFINITION.read_text())["fields"]
    assert list(H.DESCRIPTORS) == fields["descriptor"]["choices"]
    assert list(H.KINDS) == fields["kind"]["choices"]
    assert list(H.ROLES) == fields["role"]["choices"]
    for field, (_key, choices) in H.DISGUISE.items():
        assert list(choices) == fields[f"disguise.{field}"]["choices"]


# ── Sheet to Foundry ─────────────────────────────────────────────────────────


def test_every_field_lands_on_its_path():
    p = payload()
    s = p["document"]["system"]
    assert p["document"]["type"] == "character"
    assert p["system"] == "honeyheist"
    assert s["stats"] == {"bear": 4, "criminal": 2}
    assert s["descriptor"] == "washed-up"
    assert s["bear-type"] == "grizzly"
    assert s["role"] == "driver"
    assert (s["hat"], s["hat2a"], s["hat2b"]) == ("roll-twice", "fez", "crown")
    assert s["disguise"] == {
        "colour": 1,
        "top": 6,
        "pattern": 3,
        "bottom": 5,
        "accessory": 6,
    }
    assert p["document"]["flags"] == {"quest-board": {"link": "L1"}}
    assert "report_notes" not in p


def test_an_update_has_no_type():
    p = H.character_payload(link="L1", data=DATA, rows=[], create=False)
    assert "type" not in p["document"]


@pytest.mark.parametrize(
    "bear,criminal", [(0, 6), (1, 5), (3, 3), (6, 0), (None, 3), (9, 0), (-2, 6)]
)
def test_bear_and_criminal_always_add_up_to_six(bear, criminal):
    data = {"name": "B"} if bear is None else {"name": "B", "bear": bear}
    stats = payload(data)["document"]["system"]["stats"]
    assert stats["bear"] + stats["criminal"] == 6
    assert stats["criminal"] == criminal


def test_the_honey_badger_and_washed_up_keys():
    s = payload({"name": "B", "kind": "Honey badger", "descriptor": "Washed-up"})[
        "document"
    ]["system"]
    assert (s["bear-type"], s["descriptor"]) == ("honey-badger", "washed-up")


def test_an_unset_choice_is_an_empty_key():
    s = payload({"name": "B"})["document"]["system"]
    assert (s["descriptor"], s["bear-type"], s["role"], s["hat"]) == ("", "", "", "")


@pytest.mark.parametrize(
    "text,keys",
    [
        ("Trilby", ("tribly", "", "")),
        ("trilby", ("tribly", "", "")),
        ("TOP", ("top", "", "")),
        ("top hat", ("top", "", "")),
        ("Bowler", ("bowler", "", "")),
        ("flat cap", ("flat-cap", "", "")),
        ("Flat-Cap", ("flat-cap", "", "")),
        ("  Cowboy  ", ("cowboy", "", "")),
        ("Fez", ("fez", "", "")),
        ("crown", ("crown", "", "")),
        ("Fez and Crown", ("roll-twice", "fez", "crown")),
        ("bowler AND flat cap", ("roll-twice", "bowler", "flat-cap")),
    ],
)
def test_a_hat_is_matched_whole_ignoring_case(text, keys):
    s = payload({"name": "B", "hat": text})["document"]["system"]
    assert (s["hat"], s["hat2a"], s["hat2b"]) == keys


@pytest.mark.parametrize(
    "text", ["A flat cap", "Sombrero", "Fez and a shoe", "Fez and Crown and Top"]
)
def test_a_hat_with_no_key_stays_in_quest_board_and_is_said(text):
    p = payload({"name": "B", "hat": text})
    s = p["document"]["system"]
    assert (s["hat"], s["hat2a"], s["hat2b"]) == ("", "", "")
    assert p["report_notes"] == [{"kind": "hat_not_sent", "text": text}]


def test_no_hat_is_nothing_to_report():
    assert "report_notes" not in payload({"name": "B", "hat": "  "})


def test_disguise_goes_by_its_d6_index_and_unset_is_zero():
    data = {"name": "B", "disguise.top": "Mittens", "disguise.bottom": "Smart Trousers"}
    d = payload(data)["document"]["system"]["disguise"]
    assert d == {"colour": 0, "top": 1, "pattern": 0, "bottom": 6, "accessory": 0}


def test_every_disguise_choice_has_its_index_and_comes_back():
    for field, (_key, choices) in H.DISGUISE.items():
        for i, choice in enumerate(choices, start=1):
            assert H.disguise_index(field, choice) == i
            assert H.disguise_choice(field, i) == choice
        assert H.disguise_index(field, None) == 0
        assert H.disguise_index(field, "Sombrero") == 0
        for bad in (0, 7, -1, None, "3", True, 2.5):
            assert H.disguise_choice(field, bad) is None


def test_no_outfit_at_all_leaves_foundrys_rolls_alone():
    assert "disguise" not in payload({"name": "B"})["document"]["system"]


def test_the_relationships_ride_along_as_a_section():
    section = payload()["biography"]["relationships"]
    assert section == (
        "<h2>Relationships</h2>"
        "<ul><li><strong>Ursula</strong>: Sibling rival</li></ul>"
    )


def test_a_section_is_escaped_and_skips_empty_rows():
    rows = [
        {"name": "<b>Ursula</b>", "relationship": "a & b"},
        {"name": "", "relationship": ""},
        {"name": "Nobody", "relationship": ""},
        {"name": "", "relationship": "an unnamed cousin"},
        "junk",
    ]
    html = H.relationships_html(rows)
    assert "<b>" not in html
    assert "&lt;b&gt;Ursula&lt;/b&gt;" in html and "a &amp; b" in html
    assert "<li><strong>Nobody</strong></li>" in html
    assert "<li>an unnamed cousin</li>" in html
    assert html.count("<li>") == 3
    assert H.relationships_html([]) == "" and H.relationships_html(None) == ""


# ── Foundry to sheet ─────────────────────────────────────────────────────────


def test_a_pull_reads_every_field_in_the_sheets_words():
    p = H.project_build(boris())
    assert p["scalars"] == {
        "name": "Boris Pawlowski",
        "descriptor": "Washed-up",
        "kind": "Grizzly",
        "role": "Driver",
        "hat": "Fez and Crown",
        "bear": 4,
        "disguise.top_colour": "Fluorescent Yellow",
        "disguise.top": "Trench Coat",
        "disguise.bottom_colour": "Tartan",
        "disguise.bottom": "Cargo Pants",
        "disguise.accessory": "Cool Shades",
    }
    assert p["system"] == "honeyheist" and p["lists"] == {} and p["lores"] == []
    assert p["notes"] == []
    assert H.validate_projection(p) is not None


def test_criminal_is_never_read_as_a_value():
    assert "criminal" not in H.project_build(boris())["scalars"]


def test_bear_and_criminal_that_do_not_add_to_six_are_reported():
    actor = boris()
    actor["system"]["stats"] = {"bear": 4, "criminal": 3}
    p = H.project_build(actor)
    assert p["scalars"]["bear"] == 4
    assert p["notes"] == [
        "Bear and Criminal add up to 7 in Foundry, not 6. "
        "Criminal is worked out from Bear here."
    ]


def test_every_key_comes_back_as_its_label():
    for table, path, key in (
        (H.DESCRIPTORS, "descriptor", "descriptor"),
        (H.KINDS, "kind", "bear-type"),
        (H.ROLES, "role", "role"),
    ):
        for label, value in table.items():
            actor = {"system": {key: value}}
            assert H.project_build(actor)["scalars"][path] == label


@pytest.mark.parametrize(
    "system,text",
    [
        ({"hat": "tribly"}, "Trilby"),
        ({"hat": "flat-cap"}, "Flat Cap"),
        ({"hat": "roll-twice", "hat2a": "top", "hat2b": "bowler"}, "Top and Bowler"),
        ({"hat": "roll-twice", "hat2a": "fez", "hat2b": ""}, "Fez"),
        ({"hat": "roll-twice"}, None),
        ({"hat": ""}, None),
        ({"hat": "sombrero"}, None),
    ],
)
def test_a_hat_key_comes_back_as_its_label_or_none(system, text):
    scalars = H.project_build({"system": system})["scalars"]
    assert scalars.get("hat") == text


def test_a_disguise_roll_of_zero_is_unset():
    actor = boris()
    actor["system"]["disguise"] = {
        "colour": 0,
        "top": 2,
        "pattern": 0,
        "bottom": 0,
        "accessory": 0,
    }
    s = H.project_build(actor)["scalars"]
    assert s["disguise.top"] == "Crop Top"
    assert not any(
        k in s for k in ("disguise.top_colour", "disguise.bottom", "disguise.accessory")
    )


def test_a_pull_is_tolerant_of_the_wrong_types():
    actor = {
        "name": 5,
        "system": {"stats": {"bear": "4"}, "descriptor": 3, "disguise": []},
    }
    p = H.project_build(actor)
    assert p["scalars"] == {}
    assert H.project_build({})["scalars"] == {}


def test_there_is_no_play_state():
    assert H.play_state(boris()) == {}
    assert H.TRACKS == {}


# ── The biography ────────────────────────────────────────────────────────────

SECTION = H.relationships_html(DATA["relationships"])


def test_a_round_trip_leaves_the_biography_unchanged():
    own = boris()["system"]["biography"]
    sent = H.with_relationships(own, SECTION)
    assert sent == own + SECTION
    actor = boris()
    actor["system"]["biography"] = sent
    assert H.project_build(actor)["extras"]["biography"] == own
    # And again: a second send replaces the section, never stacks it.
    assert H.with_relationships(sent, SECTION) == sent
    assert H.with_relationships(sent, "") == own


def test_a_gms_edit_above_the_heading_comes_back_and_survives_the_next_send():
    actor = boris()
    actor["system"]["biography"] = H.with_relationships("<p>Old.</p>", SECTION)
    actor["system"]["biography"] = actor["system"]["biography"].replace(
        "<p>Old.</p>", "<p>Boris now runs a bakery.</p>"
    )
    assert (
        H.project_build(actor)["extras"]["biography"]
        == "<p>Boris now runs a bakery.</p>"
    )
    after = H.with_relationships(actor["system"]["biography"], SECTION)
    assert after == "<p>Boris now runs a bakery.</p>" + SECTION


def test_an_edit_below_the_heading_is_never_read_back():
    actor = boris()
    actor["system"]["biography"] = (
        "<p>Mine.</p>" + SECTION + "<p>A GM note under the list.</p>"
    )
    assert H.project_build(actor)["extras"]["biography"] == "<p>Mine.</p>"


def test_the_heading_is_found_whatever_its_level_or_case():
    assert (
        H.strip_relationships("<p>x</p><H3 id='a'> RELATIONSHIPS </H3><p>y</p>")
        == "<p>x</p>"
    )
    assert H.strip_relationships("<p>x</p>") == "<p>x</p>"
    assert H.strip_relationships("") == ""
    assert H.with_relationships(None, SECTION) == SECTION


def test_the_biography_is_not_part_of_the_build_hash():
    a, b = boris(), boris()
    b["system"]["biography"] = "<p>Something else entirely.</p>"
    assert H.build_hash(H.project_build(a)) == H.build_hash(H.project_build(b))


def test_the_read_asks_for_a_long_biography():
    paths = {p["path"]: p for p in H.build_request()["paths"]}
    assert paths["system.biography"]["max"] == H.BIOGRAPHY_MAX
    assert "system.bear-type" in paths and "system.disguise.accessory" in paths
    assert H.build_request()["item_types"] == []
    assert H.watch_request() == {"paths": [], "item_paths": [], "item_types": []}


# ── Sheet and Foundry, side by side ──────────────────────────────────────────


def test_a_sent_sheet_reads_back_as_itself():
    """Send, apply the payload to an actor the way the module does, pull."""
    p = payload()
    actor: dict = {"name": p["document"]["name"], "system": {}}
    for key, value in p["document"]["system"].items():
        actor["system"][key] = copy.deepcopy(value)
    actor["system"]["biography"] = H.with_relationships(
        "", p["biography"]["relationships"]
    )
    pulled = H.project_build(actor)
    assert pulled["scalars"] == H.sheet_projection(DATA, [])["scalars"]
    assert H.diff_lines(H.sheet_projection(DATA, []), pulled) == []


def test_the_first_link_preview_names_what_a_send_would_change():
    foundry = H.project_build(boris())
    mine = dict(DATA, bear=2, role="Face", hat="Sombrero")
    lines = H.diff_lines(foundry, H.sheet_projection(mine, []))
    changed = {line["path"]: (line["from"], line["to"]) for line in lines}
    assert changed == {
        "bear": (4, 2),
        "role": ("Driver", "Face"),
        "hat": ("Fez and Crown", None),
    }
    kept, notes = H.what_a_send_changes(lines, foundry)
    assert kept == lines and notes == []


def test_sheet_projection_defaults_bear_and_drops_a_hat_it_cannot_send():
    s = H.sheet_projection({"name": "B", "hat": "a hat"}, [])["scalars"]
    assert s == {"name": "B", "bear": 3}
    assert H.sheet_projection({"hat": "TRILBY"}, [])["scalars"]["hat"] == "Trilby"
