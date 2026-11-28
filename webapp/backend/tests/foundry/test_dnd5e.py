"""The D&D 5e Foundry adapter (#1399, D357): NPC actor, members, play record.

Contract: docs/design/foundry-dnd5e.md.
"""

import json
from pathlib import Path

import pytest

from app.foundry.adapters import GENERIC, NpcSource, adapter_for
from app.foundry.adapters.dnd5e import (
    Dnd5eAdapter,
    parse_cr,
    parse_creature_type,
    parse_speed,
)
from app.reference.adapters.foundry_maps import dnd5e as import_map
from app.services import foundry_play, foundry_push, game_system_service
from tests.foundry.conftest import make_world

adapter = Dnd5eAdapter()
FIXTURE = (
    Path(__file__).parent.parent
    / "fixtures/reference/foundry/dnd5e-invented-pack/hollowvane-sentinel.json"
)

FULL = {
    "armor_class": 15,
    "hit_points": 52,
    "speed": "30 ft., fly 60 ft.",
    "challenge_rating": "1/4",
    "size": "Large",
    "creature_type": "humanoid (goblinoid)",
    "strength": 18,
    "dexterity": 9,
    "constitution": 16,
    "intelligence": 5,
    "wisdom": 12,
    "charisma": 6,
}


def actor(**kw):
    doc = adapter.npc_actor(NpcSource(name="Brannoc Veil", **kw))
    assert doc is not None
    return doc


# ── The actor ────────────────────────────────────────────────────────────────


def test_every_mapped_field_lands_on_its_path():
    doc = actor(values=FULL)
    s = doc["system"]
    assert doc["type"] == "npc"
    assert {k: v["value"] for k, v in s["abilities"].items()} == {
        "str": 18,
        "dex": 9,
        "con": 16,
        "int": 5,
        "wis": 12,
        "cha": 6,
    }
    assert s["attributes"]["ac"] == {"flat": 15, "calc": "flat"}
    assert s["attributes"]["hp"] == {"value": 52, "max": 52}
    assert s["attributes"]["movement"]["speeds"] == {"walk": 30, "fly": 60}
    assert s["details"]["cr"] == 0.25
    assert s["traits"]["size"] == "lg"
    assert s["details"]["type"] == {"value": "humanoid", "subtype": "goblinoid"}


def test_derived_paths_are_never_written():
    s = actor(values=FULL, foundry_system={"attributes": {"ac": {"value": 3}}})[
        "system"
    ]
    flat = json.dumps(s)
    for derived in ('"mod"', '"bloodied"', '"init"', '"spell"', '"prof"', '"level"'):
        assert derived not in flat
    assert "value" not in s["attributes"]["ac"]
    assert "formula" not in s["attributes"]["ac"]
    assert "movement" in s["attributes"] and "walk" not in s["attributes"]["movement"]


@pytest.mark.parametrize(
    "text,speeds,left",
    [
        ("30 ft.", {"walk": 30}, []),
        ("30 ft., fly 60 ft.", {"walk": 30, "fly": 60}, []),
        ("walk 30 ft., swim 40 ft., climb 20 ft., burrow 10 ft.", None, []),
        ("40 feet", {"walk": 40}, []),
        ("30", {"walk": 30}, []),
        ("9 m", None, ["9 m"]),
        ("30 ft., teleport 20 ft.", {"walk": 30}, ["teleport 20 ft."]),
        ("0 ft.", {"walk": 0}, []),
    ],
)
def test_speed_parsing(text, speeds, left):
    got, _, rest = parse_speed(text)
    if speeds is None and text.startswith("walk"):
        speeds = {"walk": 30, "swim": 40, "climb": 20, "burrow": 10}
    if speeds is None:
        speeds = {}
    assert got == speeds
    assert rest == left


def test_speed_hover_and_leftovers_reach_the_notes():
    s = actor(values={"speed": "30 ft., fly 60 ft. (hover), teleport 20 ft."})
    assert s["system"]["attributes"]["movement"]["hover"] is True
    assert "teleport 20 ft." in s["system"]["details"]["biography"]["public"]
    assert "Speed" in s["system"]["details"]["biography"]["public"]


@pytest.mark.parametrize(
    "text,number",
    [("1/8", 0.125), ("1/4", 0.25), ("1/2", 0.5), ("0", 0), ("5", 5), ("30", 30)],
)
def test_challenge_rating(text, number):
    assert parse_cr(text) == number
    assert actor(values={"challenge_rating": text})["system"]["details"]["cr"] == number


@pytest.mark.parametrize("bad", ["", "lots", "1/0", "31", "-1", True, None, [1]])
def test_a_bad_cr_is_dropped_not_an_error(bad):
    assert parse_cr(bad) is None
    doc = actor(values={"challenge_rating": bad} if bad is not None else {})
    assert "cr" not in doc["system"].get("details", {})


def test_an_unreadable_cr_goes_to_the_notes():
    doc = actor(values={"challenge_rating": "see below"})
    assert "see below" in doc["system"]["details"]["biography"]["public"]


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
    assert actor(values={"size": name})["system"]["traits"]["size"] == code


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Humanoid (goblinoid)", ("humanoid", "goblinoid", "")),
        ("dragon", ("dragon", "", "")),
        ("Construct", ("construct", "", "")),
        ("Spirit of the Hearth", ("", "", "Spirit of the Hearth")),
    ],
)
def test_creature_type(text, expected):
    assert parse_creature_type(text) == expected


def test_an_unknown_type_goes_to_custom():
    d = actor(values={"creature_type": "Spirit of the Hearth"})["system"]["details"]
    assert d["type"] == {"custom": "Spirit of the Hearth"}


def test_sidebar_rows_fill_senses_languages_and_alignment():
    rows = [
        {
            "label": "Senses",
            "value": "darkvision 60 ft., tremorsense 30 ft., sees through lies",
            "visibility": "public",
        },
        {
            "label": "Languages",
            "value": "Common, Goblin, Deep Speech, the old harbour cant",
            "visibility": "public",
        },
        {"label": "Alignment", "value": "Chaotic Neutral", "visibility": "public"},
        {"label": "AC", "value": "16", "visibility": "public"},
        {"label": "STR", "value": "14", "visibility": "public"},
        {"label": "Home", "value": "Port Vell", "visibility": "public"},
    ]
    s = actor(sidebar=rows)["system"]
    assert s["attributes"]["senses"]["ranges"] == {
        "darkvision": 60,
        "tremorsense": 30,
    }
    assert s["attributes"]["senses"]["special"] == "sees through lies"
    assert s["traits"]["languages"]["value"] == ["common", "goblin", "deep"]
    assert s["traits"]["languages"]["custom"] == "the old harbour cant"
    assert s["details"]["alignment"] == "Chaotic Neutral"
    assert s["attributes"]["ac"]["flat"] == 16
    assert s["abilities"]["str"]["value"] == 14
    # A row with no path is kept in the notes, not dropped.
    assert "Port Vell" in s["details"]["biography"]["public"]


def test_a_modifier_is_not_taken_for_a_score_and_bounds_hold():
    rows = [{"label": "STR", "value": "+4 (18)", "visibility": "public"}]
    s = actor(sidebar=rows)["system"]
    assert "abilities" not in s
    assert "+4 (18)" in s["details"]["biography"]["public"]
    assert "abilities" not in actor(values={"strength": 99})["system"]


def test_wrong_types_are_dropped_never_errors():
    doc = actor(
        values={"armor_class": "n/a", "hit_points": {}, "speed": 30, "size": 7},
        sidebar=[{"label": None, "value": None}, {"label": "Senses", "value": ""}],
        foundry_system={"traits": "nope", "skills": 5},
    )
    assert doc["type"] == "npc"


@pytest.mark.parametrize(
    "label,text,path,expected",
    [
        ("AC", "27", ("attributes", "ac", "flat"), 27),
        ("Speed", "90 ft.", ("attributes", "movement", "speeds", "walk"), 90),
        (
            "Senses",
            "truesight 120 ft.",
            ("attributes", "senses", "ranges", "truesight"),
            120,
        ),
        ("Alignment", "Lawful Evil", ("details", "alignment"), "Lawful Evil"),
    ],
)
def test_a_gm_only_stat_fills_the_actor_but_never_the_public_biography(
    label, text, path, expected
):
    # #1458: Foundry needs the stat (an NPC's AC decides hits), and the sheet is
    # GM-only unless the GM shares it. The public biography, which players with
    # Limited access read, never carries it.
    s = actor(sidebar=[{"label": label, "value": text, "visibility": "gm"}])["system"]
    node = s
    for step in path:
        node = node[step]
    assert node == expected
    assert text not in s.get("details", {}).get("biography", {}).get("public", "")


def test_an_unmapped_gm_row_and_a_gm_rows_leftovers_go_to_the_gm_biography():
    s = actor(
        sidebar=[
            {
                "label": "Reliquary",
                "value": "hidden under the altar",
                "visibility": "gm",
            },
            {"label": "Speed", "value": "40 ft., teleport at will", "visibility": "gm"},
        ]
    )["system"]
    bio = s["details"]["biography"]
    assert "hidden under the altar" in bio["value"]
    assert "teleport at will" in bio["value"]
    assert "public" not in bio
    assert s["attributes"]["movement"]["speeds"]["walk"] == 40


def test_a_public_rows_leftovers_still_go_to_the_public_biography():
    s = actor(
        sidebar=[
            {
                "label": "Speed",
                "value": "40 ft., teleport at will",
                "visibility": "public",
            }
        ]
    )["system"]
    assert "teleport at will" in s["details"]["biography"]["public"]


def test_audience_gm_text_never_in_public():
    doc = actor(
        summary_md="The ferryman nods.",
        secret="Sells maps to the Compact.",
        gm_notes_md="Roll on the harbour table.",
        sidebar=[
            {"label": "Rumour", "value": "owes a debt", "visibility": "public"},
            {"label": "Price", "value": "everything", "visibility": "gm"},
        ],
    )
    bio = doc["system"]["details"]["biography"]
    assert "ferryman nods" in bio["public"] and "owes a debt" in bio["public"]
    for secret in ("Compact", "harbour table", "everything"):
        assert secret not in bio["public"]
        assert secret in bio["value"]


def test_a_players_block_never_reaches_the_actor():
    # The service strips player blocks before an adapter sees them; the adapter
    # must not invent a way back in.
    doc = actor(summary_md="Public.", body_md="Also public.")
    assert "Wren" not in json.dumps(doc)


def test_script_in_imported_system_is_cleaned():
    doc = actor(
        foundry_system={
            "traits": {
                "di": {"value": ["poison"], "custom": "<script>x</script>hi"},
            }
        }
    )
    assert "<script" not in json.dumps(doc)
    assert doc["system"]["traits"]["di"]["value"] == ["poison"]


def test_imported_system_is_not_copied_wholesale():
    doc = actor(
        foundry_system={
            "attributes": {"movement": {"walk": 30}, "ac": {"value": 4}},
            "traits": {"dr": {"value": ["bludgeoning"], "bypasses": ["ada"]}},
        }
    )
    s = doc["system"]
    assert "walk" not in s.get("attributes", {}).get("movement", {})
    assert s["traits"]["dr"]["bypasses"] == ["ada"]


def test_img_and_name():
    doc = adapter.npc_actor(NpcSource(name="x" * 300, img="https://a.test/p.png"))
    assert len(doc["name"]) == 200
    assert doc["img"] == "https://a.test/p.png"
    assert doc["prototypeToken"] == {"texture": {"src": "https://a.test/p.png"}}
    assert adapter.npc_actor(NpcSource(name=""))["name"] == "Unnamed"
    assert "img" not in adapter.npc_actor(NpcSource(name="a", img="javascript:x"))


def test_round_trip_with_the_import_map():
    doc = json.loads(FIXTURE.read_text())
    read = import_map.stats_values(doc, "creature")
    assert read
    sent = adapter.npc_actor(NpcSource(name=doc["name"], values=read))
    back = import_map.stats_values(
        {"type": "npc", "system": sent["system"]}, "creature"
    )
    # The import map reads the 6.x ``movement.speeds`` this adapter writes as
    # well as the older paths, so everything comes back, speed included.
    assert back == read
    assert sent["system"]["attributes"]["movement"]["speeds"] == {
        "walk": 30,
        "climb": 20,
    }


# ── compendium_ref ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "path,pack",
    [
        ("packs/dnd5e/monsters/goblin.json", "dnd5e.monsters"),
        ("packs/monsters/goblin.json", "dnd5e.monsters"),
        ("packs/_source/actors24/goblin.json", "dnd5e.actors24"),
        ("C:\\x\\packs\\dnd5e\\actors24\\goblin.json", "dnd5e.actors24"),
    ],
)
def test_compendium_ref(path, pack):
    ref = adapter.compendium_ref(
        {"format": "foundry", "id": "abc123", "path": path}, {"foundry_type": "npc"}
    )
    assert ref == {"pack": pack, "id": "abc123"}


@pytest.mark.parametrize(
    "source_ref,extra",
    [
        ({"format": "foundry", "id": "a", "path": "packs/spells/x.json"}, {}),
        ({"format": "foundry", "id": "a", "path": "packs/pf2e/bestiary/x.json"}, {}),
        ({"format": "foundry", "id": "a", "path": "monsters/x.json"}, {}),
        ({"format": "foundry", "id": "a", "path": "packs/monsters"}, {}),
        ({"format": "foundry", "id": "", "path": "packs/monsters/x.json"}, {}),
        ({"format": "json", "id": "a", "path": "packs/monsters/x.json"}, {}),
        (
            {"format": "foundry", "id": "a", "path": "packs/monsters/x.json"},
            {"foundry_type": "character"},
        ),
        ({"format": "foundry", "id": 5, "path": "packs/monsters/x.json"}, {}),
        (None, {}),
    ],
)
def test_compendium_ref_none(source_ref, extra):
    assert adapter.compendium_ref(source_ref, extra) is None


# ── Members ────────────────────────────────────────────────────────────────────


def test_member_fields_fit_the_modules_limits():
    fields = adapter.member_fields()
    assert len(fields) <= 20
    assert all(foundry_play.PATH_RE.match(f.path) for f in fields)
    assert len({f.key for f in fields}) == len(fields)


def test_single_class_member():
    m = adapter.actor_to_member(
        {
            "level": 5,
            "class0": "Fighter",
            "class0_levels": 5,
            "class0_id": "fighter",
            "sub0": "Champion",
            "sub0_of": "fighter",
            "species": "Dwarf",
            "hp": 44,
            "hp_max": 52,
            "ac": 18,
        }
    )
    assert m.level == 5
    assert m.class_name == "Fighter (Champion) 5"
    assert m.ancestry == "Dwarf" and m.heritage is None
    assert m.hp == (44, 52) and m.ac == 18


def test_multiclass_member():
    m = adapter.actor_to_member(
        {
            "class0": "Fighter",
            "class0_levels": 3,
            "class0_id": "fighter",
            "class1": "Rogue",
            "class1_levels": 2,
            "class1_id": "rogue",
            "sub1": "Thief",
            "sub1_of": "rogue",
        }
    )
    assert m.class_name == "Fighter 3 / Rogue (Thief) 2"
    assert m.level == 5


def test_a_class_past_the_slots_is_in_the_prepared_level():
    m = adapter.actor_to_member({"level": 9, "class0": "Wizard", "class0_levels": 4})
    assert m.level == 9


def test_member_tolerates_wrong_types():
    assert adapter.actor_to_member({}) is None
    assert adapter.actor_to_member("x") is None
    m = adapter.actor_to_member(
        {"level": "x", "class0": 7, "hp": "a", "hp_max": 3, "ac": None, "species": " "}
    )
    assert m is None


# ── The play record ────────────────────────────────────────────────────────────


def raw(values=None, *, total=17, d20=(12,), actor="Mira", rolls=None, **over):
    return {
        "id": "chat:m1",
        "kind_hint": "roll",
        "actor": actor,
        "user": "Brenna",
        "flavor": "",
        "text": "",
        "rolls": rolls
        if rolls is not None
        else (
            [{"formula": "1d20+5", "total": total, "d20": list(d20)}]
            if total is not None
            else []
        ),
        "values": values or {},
        **over,
    }


def test_play_fields_are_valid_paths():
    fields = adapter.play_fields()
    assert len(fields) <= 20
    assert all(foundry_play.PATH_RE.match(f.path) for f in fields)


def attack(**kw):
    return adapter.play_event(
        raw(
            {"type": "attack", "target": "Goblin", "target_ac": 15, **kw.pop("v", {})},
            **kw,
        )
    )


def test_attack_hit():
    e = attack(flavor="Longsword - Attack Roll")
    assert e.kind == "attack"
    assert e.data["outcome"] == "success" and e.data["target"] == "Goblin"
    assert e.summary == "Mira's Longsword against Goblin: 17, a hit"


def test_attack_miss():
    e = attack(total=11, d20=(6,))
    assert e.data["outcome"] == "failure"
    assert e.summary.endswith("11, a miss")


def test_attack_ac_is_met_exactly():
    assert attack(total=15, d20=(10,)).data["outcome"] == "success"


def test_attack_critical_and_fumble():
    crit = attack(total=25, d20=(20,))
    assert crit.data["outcome"] == "criticalSuccess"
    assert crit.summary.endswith("a critical hit")
    # A lower threshold from the roll's options.
    assert attack(d20=(19,), v={"crit_on": 19}).data["outcome"] == "criticalSuccess"
    fumble = attack(total=6, d20=(1,))
    assert fumble.data["outcome"] == "criticalFailure"
    assert fumble.summary.endswith("a fumble")


def test_attack_with_no_target_has_no_outcome():
    e = adapter.play_event(raw({"type": "attack"}))
    assert e.kind == "attack" and "outcome" not in e.data
    assert e.summary == "Mira's attack: 17"


def test_damage_with_type_and_total_of_all_rolls():
    e = adapter.play_event(
        raw(
            {
                "type": "damage",
                "damage_type": "slashing",
                "damage_type_2": "fire",
                "target": "Goblin",
                "critical": True,
            },
            rolls=[
                {"formula": "1d8+3", "total": 9},
                {"formula": "1d6", "total": 4},
            ],
        )
    )
    assert e.kind == "damage"
    assert e.data["total"] == 13
    assert e.data["damage_type"] == "slashing and fire"
    assert (
        e.summary
        == "Mira's damage against Goblin: 13 slashing and fire damage (critical)"
    )


def test_damage_without_a_type():
    e = adapter.play_event(raw({"type": "damage"}, total=7))
    assert e.summary == "Mira's damage: 7 damage"


def test_damage_type_from_the_types_list():
    e = adapter.play_event(raw({"type": "damage", "damage_type_1": "cold"}, total=7))
    assert e.data["damage_type"] == "cold"


def test_save_and_check_and_tool():
    save = adapter.play_event(
        raw({"type": "save", "ability": "dex", "outcome": "failure"}, total=9)
    )
    assert save.kind == "save"
    assert save.summary == "Mira's Dexterity saving throw: 9, a failure"
    death = adapter.play_event(raw({"type": "save", "save_type": "death"}, total=14))
    assert death.summary == "Mira's death save: 14"
    check = adapter.play_event(raw({"type": "check", "skill": "ath", "ability": "str"}))
    assert check.kind == "skill"
    assert check.summary == "Mira's Athletics check: 17"
    plain = adapter.play_event(raw({"type": "check", "ability": "wis"}))
    assert plain.summary == "Mira's Wisdom check: 17"
    tool = adapter.play_event(raw({"type": "check", "tool": "thief"}))
    assert tool.summary == "Mira's thief check: 17"


def test_typed_chat_is_the_generic_reading():
    e = adapter.play_event(
        {**raw({"type": "base"}, total=None, kind_hint="chat"), "text": "hello"}
    )
    assert e.kind == "chat" and e.data == {"text": "hello"}
    assert adapter.play_event(raw(None, total=None, text="")) is None


def test_bad_values_never_raise():
    assert adapter.play_event("x") is None
    assert adapter.play_event({"values": "x"}) is None
    e = adapter.play_event(
        raw({"type": "attack", "target_ac": "x", "crit_on": [], "target": 5})
    )
    assert e.kind == "attack"


@pytest.mark.parametrize(
    "mtype",
    [
        "usage",
        "rest",
        "turn",
        "request",
        "prompt",
        "timePassed",
        "hitPoints",
        "bastionTurn",
    ],
)
def test_system_messages(mtype):
    card = raw({"type": mtype}, total=None, kind_hint="chat", text="Longsword")
    assert adapter.is_system_message(card) is True
    assert foundry_play.read_event(adapter, card) is None


def test_a_persons_line_is_not_a_system_message():
    line = raw({"type": "base"}, total=None, kind_hint="chat", text="we leave")
    assert adapter.is_system_message(line) is False
    assert foundry_play.read_event(adapter, line).kind == "chat"
    assert adapter.is_system_message({"values": None}) is False


# ── Readiness: the fallback ────────────────────────────────────────────────────


async def test_dnd5e_campaign_in_a_dnd5e_world_gets_the_adapter(
    db, campaign, gm_user, game_systems
):
    campaign.game_system_id = game_systems["dnd5e"].id
    await make_world(db, campaign, gm_user, system_id="dnd5e")
    ready = await foundry_push.readiness(db, campaign.id)
    assert isinstance(ready.adapter, Dnd5eAdapter)
    assert ready.mismatch is None


@pytest.mark.parametrize("world_system", ["pf2e", "swade"])
async def test_dnd5e_campaign_in_another_world_falls_back_to_generic(
    db, campaign, gm_user, game_systems, world_system
):
    campaign.game_system_id = game_systems["dnd5e"].id
    await make_world(db, campaign, gm_user, system_id=world_system)
    ready = await foundry_push.readiness(db, campaign.id)
    assert ready.adapter is GENERIC
    assert ready.mismatch is None


async def test_dnd5e_campaign_with_no_world_has_the_adapter(db, campaign, game_systems):
    campaign.game_system_id = game_systems["dnd5e"].id
    await db.flush()
    ready = await foundry_push.readiness(db, campaign.id)
    assert isinstance(ready.adapter, Dnd5eAdapter)


async def test_pf2e_still_reports_a_mismatch(db, campaign, gm_user, game_systems):
    campaign.game_system_id = game_system_service.PF2E_SYSTEM_ID
    await make_world(db, campaign, gm_user, system_id="dnd5e")
    ready = await foundry_push.readiness(db, campaign.id)
    assert ready.adapter is adapter_for("pf2e")
    assert ready.mismatch == {"campaign": "pf2e", "world": "dnd5e"}


async def test_a_dnd5e_push_queues_a_full_actor(
    db, campaign, gm_user, gm_client, game_systems
):
    from tests.foundry.test_push_routes import (
        only_command,
        push,
        npc_run,
    )

    campaign.game_system_id = game_systems["dnd5e"].id
    await make_world(db, campaign, gm_user, system_id="dnd5e")
    run = await npc_run(db, campaign)
    r = await push(gm_client, campaign, "generation_result", run.id)
    assert r.status_code == 202
    doc = (await only_command(db, campaign)).payload["document"]
    assert doc["type"] == "npc"
    assert "journal" not in doc
