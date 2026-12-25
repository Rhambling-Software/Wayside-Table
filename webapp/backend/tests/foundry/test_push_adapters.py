"""The pf2e adapter: every mapped field, and everything unmapped lands in the notes."""

import pytest

from app.foundry.adapters import REGISTRY, NpcSource, adapter_for
from app.foundry.adapters.generic import GenericAdapter
from app.foundry.adapters.pf2e import Pf2eAdapter, first_number, safe_img

adapter = Pf2eAdapter()

FULL = {
    "creature_level": 3,
    "armor_class": 19,
    "hit_points": 45,
    "perception": 9,
    "speed": "25 feet, fly 40 feet",
    "size": "Large",
    "strength": 4,
    "dexterity": 1,
    "constitution": 3,
    "intelligence": -1,
    "wisdom": 2,
    "charisma": 0,
}


def actor(**kw):
    doc = adapter.npc_actor(NpcSource(name="Aldous Pellow", **kw))
    assert doc is not None
    return doc


def test_registry_is_keyed_by_the_game_system():
    assert set(REGISTRY) == {"dnd5e", "honeyheist", "pf2e"}
    assert adapter_for("pf2e") is REGISTRY["pf2e"]
    assert adapter_for("dnd5e") is REGISTRY["dnd5e"]
    # A system with no adapter of its own gets the generic fallback (D357).
    assert isinstance(adapter_for("swade"), GenericAdapter)
    assert adapter_for("swade").system_key == "generic"
    assert adapter_for(None) is None


def test_every_mapped_field_lands_on_its_path():
    s = actor(values=FULL)["system"]
    assert s["details"]["level"]["value"] == 3
    assert s["attributes"]["ac"]["value"] == 19
    assert s["attributes"]["hp"] == {"value": 45, "max": 45}
    assert s["perception"]["mod"] == 9
    assert s["traits"]["size"]["value"] == "lg"
    assert s["attributes"]["speed"]["value"] == 25
    assert {k: v["mod"] for k, v in s["abilities"].items()} == {
        "str": 4,
        "dex": 1,
        "con": 3,
        "int": -1,
        "wis": 2,
        "cha": 0,
    }


def test_name_type_and_cap():
    doc = adapter.npc_actor(NpcSource(name="x" * 300))
    assert doc["type"] == "npc" and len(doc["name"]) == 200
    assert adapter.npc_actor(NpcSource(name=""))["name"] == "Unnamed"


@pytest.mark.parametrize(
    "name,code",
    [
        ("Tiny", "tiny"),
        ("Small", "sm"),
        ("Medium", "med"),
        ("Large", "lg"),
        ("Huge", "huge"),
        ("Gargantuan", "grg"),
    ],
)
def test_size_codes(name, code):
    assert actor(values={"size": name})["system"]["traits"]["size"]["value"] == code


def test_unknown_size_is_not_written():
    assert "traits" not in actor(values={"size": "Colossal"})["system"]


def test_speed_first_number_mapped_and_only_the_remainder_in_notes():
    doc = actor(values={"speed": "25 feet, fly 40 feet"})
    assert doc["system"]["attributes"]["speed"]["value"] == 25
    notes = doc["system"]["details"]["publicNotes"]
    assert "<strong>Speed:</strong> fly 40 feet" in notes
    assert "25 feet" not in notes


@pytest.mark.parametrize("text", ["25 feet", "25", "25 ft.", "25 Feet"])
def test_a_plain_mapped_speed_is_never_repeated_in_the_notes(text):
    doc = actor(values={"speed": text})
    assert doc["system"]["attributes"]["speed"]["value"] == 25
    assert "details" not in doc["system"]


def test_what_is_left_of_a_gm_only_speed_stays_with_the_gm():
    """Players read the public notes of an actor that is shared (#1775)."""
    doc = actor(
        sidebar=[
            {
                "label": "Speed",
                "value": "25 feet, fly 60 feet in true form",
                "visibility": "gm",
            }
        ]
    )
    details = doc["system"]["details"]
    assert doc["system"]["attributes"]["speed"]["value"] == 25
    assert "fly 60 feet" in details["privateNotes"]
    assert "fly 60 feet" not in details.get("publicNotes", "")


def test_a_mapped_sidebar_speed_is_not_repeated_either():
    doc = actor(
        sidebar=[{"label": "Speed", "value": "20 feet", "visibility": "public"}]
    )
    assert doc["system"]["attributes"]["speed"]["value"] == 20
    assert "details" not in doc["system"]


def test_no_other_mapped_value_reaches_the_notes():
    doc = actor(values=FULL)
    notes = doc["system"].get("details", {}).get("publicNotes", "")
    for word in ("Armor", "Hit", "Perception", "Size", "Level", "Strength"):
        assert word not in notes


def test_unparsed_speed_goes_only_to_the_notes():
    doc = actor(values={"speed": "slow and sure"})
    assert "attributes" not in doc["system"]
    assert "slow and sure" in doc["system"]["details"]["publicNotes"]


def test_first_number():
    assert first_number("30 ft") == 30
    assert first_number("none") is None
    assert first_number(None) is None


def test_unmapped_fields_go_to_the_right_notes():
    doc = actor(
        occupation="Ferryman",
        want="A quiet retirement",
        voice_cue="Dry, slow",
        summary_md="Runs the **north** ferry.",
        body_md="He knows the river.",
        secret="Sells maps to smugglers",
        gm_notes_md="Use him in session 4",
        pronouns="he/him",
    )["system"]["details"]
    pub, priv = doc["publicNotes"], doc["privateNotes"]
    for needle in ("Ferryman", "quiet retirement", "Dry, slow", "he/him", "river"):
        assert needle in pub
    assert "<strong>north</strong>" in pub
    assert "smugglers" in priv and "session 4" in priv
    assert "smugglers" not in pub and "session 4" not in pub


def test_no_secret_means_no_private_notes():
    assert "privateNotes" not in actor(occupation="x")["system"].get("details", {})


def test_sidebar_rows_fill_missing_fields_and_the_rest_are_kept():
    doc = actor(
        sidebar=[
            {"label": "AC", "value": "17", "visibility": "public"},
            {"label": " Hit  Points", "value": "30 hp", "visibility": "public"},
            {"label": "Level", "value": "Level 4", "visibility": "public"},
            {"label": "Perception", "value": "+8", "visibility": "public"},
            {"label": "Str", "value": "+3", "visibility": "public"},
            {"label": "Speed", "value": "20 feet", "visibility": "public"},
            {"label": "Home", "value": "The Reach", "visibility": "public"},
            {"label": "Vice", "value": "Gambling", "visibility": "gm"},
        ]
    )["system"]
    assert doc["attributes"]["ac"]["value"] == 17
    assert doc["attributes"]["hp"]["max"] == 30
    assert doc["details"]["level"]["value"] == 4
    assert doc["perception"]["mod"] == 8
    assert doc["abilities"]["str"]["mod"] == 3
    assert doc["attributes"]["speed"]["value"] == 20
    assert "<strong>Home:</strong> The Reach" in doc["details"]["publicNotes"]
    assert "Vice" in doc["details"]["privateNotes"]
    assert "Vice" not in doc["details"]["publicNotes"]


def test_sidebar_does_not_override_values_and_nothing_is_dropped():
    doc = actor(
        values={"armor_class": 20},
        sidebar=[{"label": "AC", "value": "10", "visibility": "public"}],
    )["system"]
    assert doc["attributes"]["ac"]["value"] == 20
    assert "AC:" in doc["details"]["publicNotes"]


def test_a_score_is_not_taken_for_a_modifier():
    doc = actor(sidebar=[{"label": "Str", "value": "18", "visibility": "public"}])
    assert "abilities" not in doc["system"]
    assert "Str:" in doc["system"]["details"]["publicNotes"]


def test_foundry_system_is_merged_under_the_mapped_values():
    imported = {
        "attributes": {"ac": {"value": 5, "details": "x"}, "hp": {"temp": 2}},
        "details": {
            "level": {"value": 9},
            "publicNotes": "<script>alert(1)</script>old",
            "privateNotes": "old private",
        },
        "resources": {"focus": 1},
    }
    doc = actor(values={"armor_class": 21}, foundry_system=imported)["system"]
    assert doc["attributes"]["ac"] == {"value": 21, "details": "x"}
    assert doc["details"]["level"]["value"] == 9
    assert doc["resources"] == {"focus": 1}
    assert "publicNotes" not in doc["details"]
    assert "privateNotes" not in doc["details"]
    # The input is not changed.
    assert imported["attributes"]["ac"]["value"] == 5


def test_markup_in_an_imported_system_string_is_cleaned():
    doc = actor(
        foundry_system={"traits": {"note": "<img src=x onerror=alert(1)><b>ok</b>"}}
    )["system"]
    assert "onerror" not in doc["traits"]["note"]
    assert "<b>ok</b>" in doc["traits"]["note"]


def test_notes_html_is_sanitised():
    doc = actor(
        body_md="<script>alert(1)</script> hi [x](javascript:alert(1)) ![i](http://e/x.png)",
        gm_notes_md="<iframe src=//evil></iframe>fine",
    )["system"]["details"]
    for html in (doc["publicNotes"], doc["privateNotes"]):
        assert "<script" not in html and "<iframe" not in html
        assert "javascript:" not in html
    assert "<img" not in doc["publicNotes"]


def test_notes_are_capped_at_64_kib():
    doc = actor(body_md="word " * 40000, gm_notes_md="secret " * 40000)["system"][
        "details"
    ]
    assert len(doc["publicNotes"].encode()) <= 64 * 1024
    assert len(doc["privateNotes"].encode()) <= 64 * 1024


@pytest.mark.parametrize(
    "value,ok",
    [
        ("https://example.org/a.png", True),
        ("systems/pf2e/icons/x.webp", True),
        ("modules/foo/x.png", True),
        ("javascript:alert(1)", False),
        ("data:image/png;base64,AAAA", False),
        ("http://example.org/a.png", False),
        ("/api/media/x.png", False),
        ("systems/../../etc/passwd", False),
        ("", False),
        (None, False),
    ],
)
def test_img_filter(value, ok):
    assert (safe_img(value) is not None) is ok
    doc = adapter.npc_actor(NpcSource(name="A", img=value))
    assert ("img" in doc) is ok
    # The token shows the portrait, and nothing else of the token is set (#150).
    assert (doc.get("prototypeToken") == {"texture": {"src": value}}) is ok
    assert "prototypeToken" not in doc or set(doc["prototypeToken"]) == {"texture"}


def test_an_own_signed_link_is_kept_even_over_http():
    link = "http://localhost:5173/api/foundry/img/" + "A" * 64 + ".png"
    doc = adapter.npc_actor(NpcSource(name="A", img=link, own_img=True))
    assert doc["img"] == link
    assert doc["prototypeToken"]["texture"]["src"] == link
    # Without the flag the same address is an outside http one and is dropped.
    assert "img" not in adapter.npc_actor(NpcSource(name="A", img=link))


def test_lacks_attacks_says_so_in_the_notes():
    doc = actor(lacks_attacks=True)["system"]["details"]["publicNotes"]
    assert "without its attacks" in doc


# ── The compendium path (FV3) ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "path,expected",
    [
        ("packs/pf2e/pathfinder-bestiary/goblin.json", "pf2e.pathfinder-bestiary"),
        ("packs/pathfinder-bestiary/goblin.json", "pf2e.pathfinder-bestiary"),
        ("packs/invented/bramblewisp.json", "pf2e.invented"),
        ("bramblewisp-stalker.json", None),
        ("packs/goblin.json", None),
        ("packs/pf2e/goblin.json", None),
        ("packs/Bad Dir/x.json", None),
    ],
)
def test_compendium_ref_from_the_path(path, expected):
    ref = adapter.compendium_ref(
        {"format": "foundry", "id": "abc123", "path": path}, {"foundry_type": "npc"}
    )
    assert (ref["pack"] if ref else None) == expected
    if ref:
        assert ref["id"] == "abc123"


def test_compendium_ref_needs_a_foundry_npc():
    ok = {"format": "foundry", "id": "a", "path": "packs/pf2e/x/y.json"}
    assert adapter.compendium_ref(ok, {"foundry_type": "npc"}) is not None
    assert adapter.compendium_ref(ok, {"foundry_type": "hazard"}) is None
    assert (
        adapter.compendium_ref({**ok, "format": "5etools"}, {"foundry_type": "npc"})
        is None
    )
    assert adapter.compendium_ref({**ok, "id": ""}, {"foundry_type": "npc"}) is None
    assert adapter.compendium_ref({}, {}) is None


@pytest.mark.parametrize("system", ["pf2e", "dnd5e"])
def test_what_a_stat_row_says_after_its_number_is_kept(system):
    """#1776: the field takes the number, the notes keep the row, on the side
    the row is for."""
    from app.foundry.adapters import adapter_for

    def notes(visibility, value="115, regeneration 20 (deactivated by acid)"):
        row = {"label": "HP", "value": value, "visibility": visibility}
        doc = adapter_for(system).npc_actor(NpcSource(name="Troll", sidebar=[row]))
        assert doc["system"]["attributes"]["hp"]["max"] == 115
        details = doc["system"].get("details") or {}
        if system == "pf2e":
            return details.get("publicNotes", ""), details.get("privateNotes", "")
        bio = details.get("biography") or {}
        return bio.get("public", ""), bio.get("value", "")

    public, _ = notes("public")
    assert "regeneration 20" in public
    public, private = notes("gm")
    assert "regeneration 20" not in public and "regeneration 20" in private
    assert "115" not in "".join(notes("public", "115"))
