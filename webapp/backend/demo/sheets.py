"""Character sheets and stat blocks (lane 11, #737): what each seeded sheet
holds, and how it came to hold it.

The structured half of the bible for sheets, as :mod:`demo.world` is for the
rest. :mod:`demo.engine_sheets` writes every sheet here through the sheet
services themselves — the API's own validation, versions and projection — so a
seeded sheet is one the server could have made.

**A sheet's history.** Each :class:`SheetSpec` names its final state (``data``
and ``rows``) and the saves that got it there (``steps``). The sheet is made
with everything no step adds (and ``start``'s older values); each step is then
one autosave by one person, at one time — a version row each (L4 coalesces
one author's saves within ten minutes; the steps are further apart). What a
fight has done since (``hot``) is the hot half: no version (IS-414).

**Where the numbers come from.** The drawing's four — Ossian, Wren, Odile and
Tam — read their ``data`` from the built-in definitions' own fixtures, the
files the evaluator is tested against, so the seed is the drawing exactly and
cannot drift from it. The rest are written here. Every name and line is
invented; the mechanics are the Pathfinder Player Core's (ORC) and the SRD
5.2.1's (CC BY 4.0), and a class or background the mini packs don't carry is
typed by hand (owner answer L8).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from demo.world import MEMBER

BUILTIN = Path(__file__).resolve().parents[1] / "app" / "sheets" / "builtin"
#: The mini character packs (lane 11 PR 6): one source for the tests, the
#: journeys and this seed (``tests/fixtures/packs/README.md``).
PACKS = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "packs"
PF2E_PACK = "pf2e-characters"
DND5E_PACK = "dnd5e-characters"

#: Who a step is by: a cast key, :data:`MEMBER`, or the campaign's GM.
GM = "gm"


def fixture(system: str, name: str) -> dict[str, Any]:
    """A built-in definition fixture (the drawing's numbers)."""
    return json.loads((BUILTIN / system / "fixtures" / f"{name}.json").read_text())


def _data(system: str, name: str, **changes: Any) -> dict[str, Any]:
    data = dict(fixture(system, name)["data"])
    data.update(changes)
    return data


@dataclass(frozen=True)
class Row:
    """One entry row. ``slug`` names a record of the campaign's mini pack
    (by kind and slug); without one the row is typed by hand, its numbers in
    ``overrides``. ``gone`` names the Salt Crown marginalia record a row was
    added from before that pack was disabled (IS-411)."""

    key: str
    field: str
    slug: str | None = None
    name: str | None = None
    kind: str | None = None
    fields: dict = field(default_factory=dict)
    overrides: dict = field(default_factory=dict)
    gone: str | None = None


@dataclass(frozen=True)
class When:
    """A moment: hours after a session's start (Amberwake), or days before
    the run (Hollow & Ash, which has no sessions; and anything after the
    upgrade that made the blocks)."""

    session: int | None = None
    days_ago: float | None = None
    hours: float = 0


@dataclass(frozen=True)
class LevelUp:
    """A level reached on the sheet's own Level up (routes #23, #27, #28;
    wave B): the die the server rolled for its hit points (D85: the seed
    says what it came to, and the roll is kept with the sheet as any is),
    and what its steps chose."""

    to: int
    #: What the hit-point die came to; ``None`` where the system rolls none.
    hp_roll: int | None = None
    choices: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Step:
    """One save: *data* keys set to the sheet's final values, *rows* added,
    audiences chosen (``{key: wire}``), paths locked. Or, with ``level_up``,
    one Reach level n: the version before it, the level, and its milestone
    (D210)."""

    at: When
    by: str
    data: tuple[str, ...] = ()
    rows: tuple[str, ...] = ()
    visibility: dict = field(default_factory=dict)
    locks: tuple[str, ...] = ()
    summary: str = ""
    level_up: LevelUp | None = None


@dataclass(frozen=True)
class Started:
    """A character somebody began and has not finished (route #22, wave B):
    a sheet with ``status='creating'`` and no page yet (D202), waiting on
    Members as "Carry on with …" (D249).

    ``content`` is what its steps chose from the mini pack, by field —
    ``{"ancestry": "elf"}`` — each bringing what the page's picker brings
    (the ancestry's hit points, the class's, a background's skill) and kept
    in ``creation.picked``. ``boosts`` is Pathfinder's grid by source.
    ``rolls`` are the dice the server rolled for a generator, one list of
    dice per roll (D85); ``assigned`` is which of those totals have been
    given to a field so far."""

    key: str
    name: str
    for_: str
    at: When
    data: dict = field(default_factory=dict)
    content: dict = field(default_factory=dict)
    rows: tuple[Row, ...] = ()
    boosts: dict = field(default_factory=dict)
    #: (generator, method id, the step it was rolled on, the dice of each roll)
    rolls: tuple[tuple[str, str, str, tuple[tuple[int, ...], ...]], ...] = ()
    #: {field path: index of the roll it was given}
    assigned: dict = field(default_factory=dict)


@dataclass(frozen=True)
class SheetSpec:
    key: str
    #: The page's slug (a wiki article, or a page this module adds).
    page: str
    data: dict
    rows: tuple[Row, ...] = ()
    #: Values the sheet was made with that a later step changes.
    start: dict = field(default_factory=dict)
    made: When = When(session=1, hours=26)
    made_by: str = GM
    steps: tuple[Step, ...] = ()
    #: The hot half afterwards (route #7's ops), and who did it.
    hot: tuple[dict, ...] = ()
    hot_by: str = GM
    #: D205: the page's old stat block is converted first (the upgrade's
    #: conversion is the sheet's first version).
    convert: bool = False
    #: Show the table (D206): these reveal groups are the party's, for good.
    show: tuple[str, ...] = ()
    show_at: When | None = None
    #: The whole block is the GMs' alone, said in so many words.
    gm_only: bool = False


#: The upgrade that made every old stat block a sheet (D205), before the run.
UPGRADE = When(days_ago=6, hours=0)


def _mine(visibility_key: str) -> dict:
    return {visibility_key: {"kind": "mine"}}


#: The Notes & actions page's "Campaign notes" group (an audience group).
CAMPAIGN_NOTES = "view:notes:2"


# ── The Amberwake Accord: Pathfinder 2e ───────────────────────────────────────

_OSSIAN_NOTES = {
    "personality.edicts": "Pay a debt before it is called in.",
    "personality.anathema": "Giving his own name to anyone on the Blackfen.",
    "personality.likes": "Rooftops, rope, and the Drowned Lantern's fish stew.",
    "campaign.allies": "Orla Brennock, who kept his room. Garrow, while he lasted.",
    "campaign.enemies": "The Tidewatch surveyors, and whoever holds his true name.",
    "notes.private": "The name he gave the Tidewright was his brother's.",
}

#: XP from the ledger (D204). A Pathfinder sheet's XP is every award to the
#: character, or to their party, since the sheet was made, less what its levels
#: have spent. The Irregulars' sheets were made after Session 1 and the ledger
#: has given the party 2,700 since, so each has spent 1,800 of it on the levels
#: behind them: Wren stands at 900 of 1,000, Bastian and Quill at 930, Hollis
#: at 980 — and Ossian, whose own awards (:data:`demo.world.XP_BONUSES`) make
#: up the difference, at exactly 1,000: **Level 7 is waiting**.
PARTY_XP_SPENT = 1800

OSSIAN = SheetSpec(
    key="ossian",
    page="ossian-vale",
    data={
        **_data("pf2e", "ossian-vale-level-6"),
        **_OSSIAN_NOTES,
        "xp.spent": PARTY_XP_SPENT,
    },
    rows=(
        Row(
            "rapier",
            "inventory",
            "rapier",
            name="+1 striking rapier",
            fields={"qty": 1, "where": "held"},
            overrides={"runes": {"potency": 1, "striking": 1}},
        ),
        Row("shortbow", "inventory", "shortbow", fields={"qty": 1, "where": "held"}),
        Row("dagger", "inventory", "dagger", fields={"qty": 1, "where": "held"}),
        Row(
            "leather",
            "inventory",
            "leather-armor",
            name="Leather armor",
            fields={"qty": 1, "where": "worn", "invested": True},
        ),
        Row(
            "toolkit",
            "inventory",
            name="Thieves' toolkit",
            kind="item",
            fields={"qty": 1, "where": "worn"},
            overrides={"category": "gear", "bulk": 0.1},
        ),
        Row(
            "potion",
            "inventory",
            "healing-potion-minor",
            name="Healing potion (minor)",
            fields={"qty": 2, "where": "worn"},
        ),
        Row("arrows", "inventory", "arrows", fields={"qty": 50, "where": "worn"}),
        Row(
            "rope",
            "inventory",
            name="Rope (50 feet)",
            kind="item",
            fields={"qty": 1, "where": "stowed"},
            overrides={"category": "gear", "bulk": 1},
        ),
        Row(
            "ambition",
            "feats",
            "natural-ambition",
            fields={"level": 1, "slot": "ancestry"},
        ),
        Row("dodge", "feats", "nimble-dodge", fields={"level": 1, "slot": "class"}),
        Row(
            "marauder",
            "feats",
            "underwater-marauder",
            fields={"level": 1, "slot": "background"},
        ),
        Row("draw", "feats", "quick-draw", fields={"level": 2, "slot": "class"}),
        Row("catfall", "feats", "cat-fall", fields={"level": 2, "slot": "skill"}),
        Row("tough", "feats", "toughness", fields={"level": 3, "slot": "general"}),
        Row("gangup", "feats", "gang-up", fields={"level": 4, "slot": "class"}),
        Row("qjump", "feats", "quick-jump", fields={"level": 4, "slot": "skill"}),
        Row(
            "coop",
            "feats",
            "cooperative-nature",
            fields={"level": 5, "slot": "ancestry"},
        ),
        Row(
            "skirmish", "feats", "skirmish-strike", fields={"level": 6, "slot": "class"}
        ),
        Row("walljump", "feats", "wall-jump", fields={"level": 6, "slot": "skill"}),
        *(
            Row(
                f"cf-{i}",
                "class_features",
                name=name,
                kind="feat",
                fields={"level": level, "slot": "feature"},
            )
            for i, (name, level) in enumerate(
                (
                    ("Sneak Attack 2d6", 1),
                    ("Surprise Attack", 1),
                    ("Deny Advantage", 3),
                    ("Weapon Tricks", 5),
                )
            )
        ),
    ),
    start={"level": 5},
    made=When(session=1, hours=26),
    made_by="priya",
    steps=(
        Step(
            When(session=13, hours=3),
            "priya",
            data=("level",),
            rows=("skirmish", "walljump"),
            summary="Level 6: Skirmish Strike and Wall Jump",
        ),
        Step(When(session=18, hours=2), "priya", rows=("rope",)),
        Step(
            When(session=21, hours=3),
            "priya",
            data=(
                "personality.edicts",
                "personality.anathema",
                "personality.likes",
                "campaign.allies",
                "campaign.enemies",
                "notes.private",
            ),
        ),
        Step(When(session=22, hours=2), GM, data=("wealth.gp", "wealth.sp")),
    ),
    # The drawing's Statistics still: 51 of 68, two hero points.
    hot=(
        {"path": "hp", "op": "set", "value": 51},
        {"path": "hero", "op": "set", "value": 2},
    ),
    hot_by="priya",
)

_WREN_SPELLS = (
    ("bolt", "spells", "lightning-bolt", 3, True),
    ("heal-3", "spells", "heal", 3, False),
    ("breathing", "spells", "water-breathing", 2, False),
    ("flora", "spells", "entangling-flora", 2, False),
    ("heal-2", "spells", "heal", 2, True),
    ("heal-1", "spells", "heal", 1, False),
    ("pest", "spells", "pest-form", 1, False),
    ("runic", "spells", "runic-weapon", 1, False),
    ("arc", "cantrips", "electric-arc", 3, False),
    ("guidance", "cantrips", "guidance", 3, False),
    ("stabilize", "cantrips", "stabilize", 3, False),
    ("surge", "focus_spells", "tempest-surge", 3, False),
)

WREN = SheetSpec(
    key="wren",
    page="wren-halloway",
    data={
        **_data("pf2e", "wren-halloway-druid-spells"),
        "xp.spent": PARTY_XP_SPENT,
        "languages": ["Common", "Druidic"],
        "personality.likes": "Storms seen from indoors; Pike, most days.",
        "campaign.allies": "Pike. The ferrymen of the Sallow Reach, on a good day.",
    },
    rows=(
        *(
            Row(
                key, f, slug, fields={"rank": rank, "prepared": True, "expended": spent}
            )
            for key, f, slug, rank, spent in _WREN_SPELLS
        ),
        Row("staff", "inventory", "staff", fields={"qty": 1, "where": "held"}),
        Row(
            "clothing",
            "inventory",
            "explorers-clothing",
            fields={"qty": 1, "where": "worn"},
        ),
        Row("backpack", "inventory", "backpack", fields={"qty": 1, "where": "worn"}),
        Row(
            "potion",
            "inventory",
            "healing-potion-minor",
            fields={"qty": 1, "where": "worn"},
        ),
        Row(
            "storm-born",
            "feats",
            name="Storm Born",
            kind="feat",
            fields={"level": 1, "slot": "class"},
        ),
        Row("fleet", "feats", "fleet", fields={"level": 3, "slot": "general"}),
        Row(
            "widen",
            "feats",
            name="Widen Spell",
            kind="feat",
            fields={"level": 2, "slot": "class"},
        ),
        Row(
            "order",
            "class_features",
            name="Storm order",
            kind="feat",
            fields={"level": 1, "slot": "feature"},
        ),
    ),
    start={"level": 5, "focus.max_points": 1},
    made=When(session=1, hours=25),
    made_by="marcus",
    steps=(
        Step(When(session=13, hours=4), "marcus", data=("level",), summary="Level 6"),
        Step(When(session=14, hours=2), "marcus", rows=("bolt",)),
        Step(
            When(session=19, hours=3),
            "marcus",
            data=("focus.max_points", "personality.likes", "campaign.allies"),
        ),
    ),
    # Hurt, drained and a little stupefied after the Blackfen (conditions
    # and hurt HP, the first of two); a slot and a focus point spent.
    hot=(
        {"path": "hp", "op": "set", "value": 41},
        {"path": "slots.3.left", "op": "set", "value": 1},
        {"path": "slots.2.left", "op": "set", "value": 2},
        {"path": "focus", "op": "set", "value": 1},
        {"path": "hero", "op": "set", "value": 1},
        {"path": "conditions.drained", "op": "set", "value": {"value": 1}},
        {"path": "conditions.stupefied", "op": "set", "value": {"value": 1}},
    ),
    hot_by="marcus",
)

BASTIAN = SheetSpec(
    key="bastian",
    page="bastian-crowe",
    data={
        "name": "Bastian Crowe",
        "level": 6,
        "ancestry": "Human",
        "ancestry.hp": 8,
        "heritage": "Versatile",
        "background": "Guard",
        "class": "Fighter",
        "class.key_attribute": "str",
        "class.hp": 10,
        "xp.spent": PARTY_XP_SPENT,
        "size": "Medium",
        "speed.base": 25,
        "languages": ["Common", "Littoral cant"],
        "abilities.str.mod": 4,
        "abilities.dex.mod": 1,
        "abilities.con.mod": 2,
        "abilities.int.mod": 0,
        "abilities.wis.mod": 1,
        "abilities.cha.mod": 1,
        "proficiency.unarmored.rank": 1,
        "proficiency.light.rank": 1,
        "proficiency.medium.rank": 1,
        "proficiency.heavy.rank": 1,
        "proficiency.unarmed.rank": 2,
        "proficiency.simple.rank": 2,
        "proficiency.martial.rank": 3,
        "proficiency.advanced.rank": 2,
        "saves.fortitude.rank": 2,
        "saves.reflex.rank": 2,
        "saves.will.rank": 2,
        "perception.rank": 2,
        "class_dc.rank": 1,
        "skills.athletics.rank": 2,
        "skills.intimidation.rank": 2,
        "skills.medicine.rank": 1,
        "skills.society.rank": 1,
        "skills.survival.rank": 1,
        "lores": [{"name": "Tidewatch", "rank": 1}],
        "wealth.gp": 18,
        "wealth.sp": 4,
        "personality.edicts": "Keep the statement short and the door open.",
        "personality.dislikes": "Odile Marsh's handwriting. Odile Marsh.",
        "campaign.organizations": "The Tidewatch Company, formerly, and it will not let him forget it.",
    },
    rows=(
        Row("longsword", "inventory", "longsword", fields={"qty": 1, "where": "held"}),
        Row("shield", "inventory", "wooden-shield", fields={"qty": 1, "where": "held"}),
        Row("chain", "inventory", "chain-mail", fields={"qty": 1, "where": "worn"}),
        Row("spear", "inventory", "spear", fields={"qty": 1, "where": "stowed"}),
        Row("rope", "inventory", "rope", fields={"qty": 1, "where": "stowed"}),
        Row("charge", "feats", "sudden-charge", fields={"level": 1, "slot": "class"}),
        Row("block", "feats", "shield-block", fields={"level": 1, "slot": "general"}),
        Row(
            "reactive", "feats", "reactive-shield", fields={"level": 2, "slot": "class"}
        ),
        Row("tough", "feats", "toughness", fields={"level": 3, "slot": "general"}),
        *(
            Row(
                f"cf-{i}",
                "class_features",
                name=name,
                kind="feat",
                fields={"level": level, "slot": "feature"},
            )
            for i, (name, level) in enumerate(
                (
                    ("Reactive Strike", 1),
                    ("Shield Block", 1),
                    ("Bravery", 3),
                    ("Fighter Weapon Mastery", 5),
                )
            )
        ),
    ),
    start={"level": 5, "skills.intimidation.rank": 1},
    made=When(session=1, hours=27),
    made_by="tomas",
    steps=(
        Step(When(session=13, hours=2), "tomas", data=("level",), summary="Level 6"),
        Step(When(session=17, hours=2), "tomas", rows=("shield", "reactive")),
        Step(
            When(session=19, hours=26),
            GM,
            data=("skills.intimidation.rank", "campaign.organizations"),
        ),
    ),
    # The second of two with conditions and hurt HP: 53 of 80, frightened 1.
    hot=(
        {"path": "hp", "op": "set", "value": 53},
        {"path": "hero", "op": "set", "value": 1},
        {"path": "conditions.frightened", "op": "set", "value": {"value": 1}},
    ),
)

QUILL = SheetSpec(
    key="quill",
    page="sister-quill",
    data={
        "name": "Sister Quill",
        "level": 6,
        "ancestry": "Human",
        "ancestry.hp": 8,
        "heritage": "Skilled",
        "background": "Acolyte",
        "class": "Cleric",
        "class.subclass": "Cloistered",
        "class.key_attribute": "wis",
        "class.hp": 8,
        "xp.spent": PARTY_XP_SPENT,
        "deity": "The Drowned Saint",
        "size": "Medium",
        "speed.base": 25,
        "languages": ["Common", "Old Littoral"],
        "abilities.str.mod": 0,
        "abilities.dex.mod": 1,
        "abilities.con.mod": 2,
        "abilities.int.mod": 1,
        "abilities.wis.mod": 4,
        "abilities.cha.mod": 2,
        "proficiency.unarmored.rank": 1,
        "proficiency.light.rank": 1,
        "proficiency.unarmed.rank": 1,
        "proficiency.simple.rank": 1,
        "saves.fortitude.rank": 1,
        "saves.reflex.rank": 1,
        "saves.will.rank": 2,
        "perception.rank": 1,
        "class_dc.rank": 1,
        "skills.religion.rank": 2,
        "skills.medicine.rank": 2,
        "skills.diplomacy.rank": 1,
        "skills.society.rank": 1,
        "skills.occultism.rank": 1,
        "lores": [{"name": "Temple", "rank": 1}],
        "spellcasting.tradition": "divine",
        "spellcasting.type": "prepared",
        "spellcasting.attribute": "wis",
        "spellcasting.rank": 1,
        "slots.1.count": 3,
        "slots.2.count": 3,
        "slots.3.count": 2,
        "focus.max_points": 1,
        "wealth.gp": 9,
        "personality.edicts": "Tend the drowned; write down what they were owed.",
        "personality.anathema": "Letting a name go unrecorded.",
        "campaign.allies": "The temple's archivists, who let her copy the Accord.",
    },
    rows=(
        Row("heal-3", "spells", "heal", fields={"rank": 3, "prepared": True}),
        Row(
            "breathing",
            "spells",
            "water-breathing",
            fields={"rank": 2, "prepared": True},
        ),
        Row(
            "heal-2",
            "spells",
            "heal",
            fields={"rank": 2, "prepared": True, "expended": True},
        ),
        Row("heal-1", "spells", "heal", fields={"rank": 1, "prepared": True}),
        Row("guidance", "cantrips", "guidance", fields={"rank": 3, "prepared": True}),
        Row("stabilize", "cantrips", "stabilize", fields={"rank": 3, "prepared": True}),
        Row("staff", "inventory", "staff", fields={"qty": 1, "where": "held"}),
        Row(
            "symbol",
            "inventory",
            "religious-symbol-wooden",
            fields={"qty": 1, "where": "worn"},
        ),
        Row(
            "clothing",
            "inventory",
            "explorers-clothing",
            fields={"qty": 1, "where": "worn"},
        ),
        Row(
            "potion",
            "inventory",
            "healing-potion-minor",
            fields={"qty": 3, "where": "worn"},
        ),
        Row(
            "reliquary",
            "inventory",
            name="Quill's reliquary",
            kind="item",
            fields={"qty": 1, "where": "worn", "notes": "A saint's knuckle, she says."},
            overrides={"category": "gear", "bulk": 0.1},
        ),
        Row(
            "canon",
            "feats",
            "student-of-the-canon",
            fields={"level": 1, "slot": "skill"},
        ),
        Row(
            "hands",
            "feats",
            name="Healing Hands",
            kind="feat",
            fields={"level": 1, "slot": "class"},
        ),
        Row(
            "communal",
            "feats",
            name="Communal Healing",
            kind="feat",
            fields={"level": 2, "slot": "class"},
        ),
        Row(
            "font",
            "class_features",
            name="Divine font (heal)",
            kind="feat",
            fields={"level": 1, "slot": "feature"},
        ),
    ),
    start={"level": 5},
    made=When(session=1, hours=30),
    made_by="ade",
    steps=(
        Step(When(session=13, hours=5), "ade", data=("level",), summary="Level 6"),
        Step(When(session=16, hours=2), "ade", rows=("breathing", "reliquary")),
        Step(
            When(session=21, hours=4),
            "ade",
            data=("personality.edicts", "personality.anathema", "campaign.allies"),
        ),
    ),
    hot=(
        {"path": "slots.2.left", "op": "set", "value": 2},
        {"path": "hero", "op": "set", "value": 1},
    ),
    hot_by="ade",
)

HOLLIS = SheetSpec(
    key="hollis",
    page="hollis-fenwright",
    data={
        "name": "Hollis Fenwright",
        "level": 6,
        "ancestry": "Human",
        "ancestry.hp": 8,
        "heritage": "Skilled",
        "background": "Scrivener",
        "class": "Investigator",
        "class.subclass": "Forensic Medicine",
        "class.key_attribute": "int",
        "class.hp": 8,
        "size": "Medium",
        "speed.base": 25,
        "languages": ["Common", "Littoral cant", "Company shorthand"],
        "xp.spent": PARTY_XP_SPENT,
        "abilities.str.mod": 0,
        "abilities.dex.mod": 3,
        "abilities.con.mod": 1,
        "abilities.int.mod": 4,
        "abilities.wis.mod": 2,
        "abilities.cha.mod": 1,
        "proficiency.unarmored.rank": 1,
        "proficiency.light.rank": 1,
        "proficiency.unarmed.rank": 1,
        "proficiency.simple.rank": 1,
        "proficiency.martial.rank": 1,
        "saves.fortitude.rank": 1,
        "saves.reflex.rank": 2,
        "saves.will.rank": 2,
        "perception.rank": 2,
        "class_dc.rank": 1,
        "skills.society.rank": 3,
        "skills.thievery.rank": 2,
        "skills.deception.rank": 2,
        "skills.medicine.rank": 1,
        "skills.crafting.rank": 1,
        "skills.stealth.rank": 1,
        "skills.diplomacy.rank": 1,
        "lores": [{"name": "Legal", "rank": 2}, {"name": "Tidewatch", "rank": 1}],
        "wealth.gp": 41,
        "wealth.sp": 7,
        "personality.likes": "Company forms, filled in perfectly and signed by nobody.",
        "campaign.allies": "Orla Brennock. The magistrate's clerk, who owes a favour.",
        "campaign.enemies": "Ignatius Mott, who has seen the counter-document.",
        "campaign.organizations": "Fenwright's Chandlery, still in the family name.",
        "notes.private": "Kept the twelfth landing's page. The party thinks it burned.",
    },
    rows=(
        Row("dagger", "inventory", "dagger", fields={"qty": 2, "where": "worn"}),
        Row("rapier", "inventory", "rapier", fields={"qty": 1, "where": "held"}),
        Row(
            "armor",
            "inventory",
            "studded-leather-armor",
            fields={"qty": 1, "where": "worn", "invested": True},
        ),
        Row(
            "toolkit",
            "inventory",
            "thieves-toolkit",
            fields={"qty": 1, "where": "worn"},
        ),
        Row("backpack", "inventory", "backpack", fields={"qty": 1, "where": "worn"}),
        Row(
            "forms",
            "inventory",
            name="Blank Company forms",
            kind="item",
            fields={"qty": 40, "where": "stowed"},
            overrides={"category": "gear", "bulk": 0.1, "bulk_per": 20},
        ),
        # Added while the Salt Crown marginalia pack was loaded; the pack has
        # been disabled since, so the row keeps its name and last numbers.
        Row(
            "seal",
            "inventory",
            name="Signatory's seal",
            fields={"qty": 1, "where": "stowed"},
            gone="signatory-seal",
        ),
        Row(
            "smuggler",
            "feats",
            "experienced-smuggler",
            fields={"level": 1, "slot": "skill"},
        ),
        Row("tough", "feats", "toughness", fields={"level": 3, "slot": "general"}),
        Row(
            "weakness",
            "feats",
            name="Known Weaknesses",
            kind="feat",
            fields={"level": 1, "slot": "class"},
        ),
        Row(
            "finder",
            "feats",
            name="Trap Finder",
            kind="feat",
            fields={"level": 2, "slot": "class"},
        ),
        *(
            Row(
                f"cf-{i}",
                "class_features",
                name=name,
                kind="feat",
                fields={"level": level, "slot": "feature"},
            )
            for i, (name, level) in enumerate(
                (
                    ("Devise a Stratagem", 1),
                    ("Pursue a Lead", 1),
                    ("Strategic Strike 2d6", 1),
                    ("Keen Recollection", 3),
                )
            )
        ),
    ),
    start={"level": 5},
    made=When(session=1, hours=28),
    made_by=MEMBER,
    steps=(
        Step(When(session=13, hours=6), MEMBER, data=("level",), summary="Level 6"),
        # The GM's lock on Level & XP (IS-407): Hollis's player can no longer
        # change either; the GM can.
        Step(When(session=15, hours=2), GM, locks=("level", "xp.spent")),
        Step(
            When(session=19, hours=4),
            MEMBER,
            data=(
                "campaign.allies",
                "campaign.enemies",
                "campaign.organizations",
                "notes.private",
            ),
            # "Just you and the GM": the Campaign notes group, chosen by
            # Hollis's player.
            visibility=_mine(CAMPAIGN_NOTES),
        ),
        Step(When(session=20, hours=3), MEMBER, rows=("seal", "forms")),
        Step(When(session=22, hours=3), MEMBER, data=("wealth.gp", "wealth.sp")),
    ),
    hot=({"path": "hero", "op": "set", "value": 2},),
    hot_by=MEMBER,
)

ALDOUS = SheetSpec(
    key="aldous",
    page="brother-aldous-penn",
    data={
        "name": "Brother Aldous Penn",
        "level": 4,
        "ancestry": "Human",
        "ancestry.hp": 8,
        "heritage": "Versatile",
        "background": "Acolyte",
        "class": "Monk",
        "class.key_attribute": "dex",
        "class.hp": 10,
        "size": "Medium",
        "speed.base": 35,
        "languages": ["Common"],
        "abilities.str.mod": 2,
        "abilities.dex.mod": 4,
        "abilities.con.mod": 2,
        "abilities.int.mod": 0,
        "abilities.wis.mod": 2,
        "abilities.cha.mod": -1,
        "proficiency.unarmored.rank": 2,
        "proficiency.unarmed.rank": 1,
        "proficiency.simple.rank": 1,
        "saves.fortitude.rank": 2,
        "saves.reflex.rank": 2,
        "saves.will.rank": 2,
        "perception.rank": 1,
        "class_dc.rank": 1,
        "skills.athletics.rank": 1,
        "skills.acrobatics.rank": 2,
        "skills.religion.rank": 1,
        "skills.medicine.rank": 1,
        "personality.edicts": "Walk everywhere. Owe nobody a fare.",
        "campaign.allies": "The Lowmoor Irregulars, until Session 15.",
        "notes.private": "Left to take the brothers' vows properly. Yusuf plays Idra now.",
    },
    rows=(
        Row("staff", "inventory", "staff", fields={"qty": 1, "where": "held"}),
        Row(
            "clothing",
            "inventory",
            "explorers-clothing",
            fields={"qty": 1, "where": "worn"},
        ),
        Row("rope", "inventory", "rope", fields={"qty": 1, "where": "stowed"}),
        Row("fleet", "feats", "fleet", fields={"level": 3, "slot": "general"}),
        *(
            Row(
                f"f-{i}",
                "feats",
                name=name,
                kind="feat",
                fields={"level": level, "slot": "class"},
            )
            for i, (name, level) in enumerate(
                (("Crane Stance", 1), ("Stunning Blows", 2), ("Wall Run", 4))
            )
        ),
        Row(
            "flurry",
            "class_features",
            name="Flurry of Blows",
            kind="feat",
            fields={"level": 1, "slot": "feature"},
        ),
        Row(
            "fist",
            "class_features",
            name="Powerful Fist",
            kind="feat",
            fields={"level": 1, "slot": "feature"},
        ),
    ),
    start={"level": 3},
    made=When(session=1, hours=29),
    made_by="yusuf",
    steps=(
        Step(
            When(session=9, hours=2),
            "yusuf",
            data=("level",),
            rows=("f-2",),
            summary="Level 4: Wall Run",
        ),
        Step(
            When(session=15, hours=3),
            "yusuf",
            data=("personality.edicts", "campaign.allies", "notes.private"),
            summary="Retired at Session 15",
        ),
    ),
    hot_by="yusuf",
)

#: Hesper Doyle's sheet, as Jun left it at Session 6: typed in by Dana from
#: Jun's paper sheet (Jun is no longer a member, so it has no player now).
HESPER = SheetSpec(
    key="hesper",
    page="hesper-doyle",
    data={
        "name": "Hesper Doyle",
        "level": 2,
        "ancestry": "Human",
        "ancestry.hp": 8,
        "heritage": "Skilled",
        "background": "Scholar",
        "class": "Wizard",
        "class.subclass": "School of the Boundary",
        "class.key_attribute": "int",
        "class.hp": 6,
        "size": "Medium",
        "speed.base": 25,
        "languages": ["Common", "Old Littoral", "Company shorthand"],
        "abilities.str.mod": -1,
        "abilities.dex.mod": 2,
        "abilities.con.mod": 1,
        "abilities.int.mod": 4,
        "abilities.wis.mod": 1,
        "abilities.cha.mod": 0,
        "proficiency.unarmored.rank": 1,
        "proficiency.unarmed.rank": 1,
        "proficiency.simple.rank": 1,
        "saves.fortitude.rank": 1,
        "saves.reflex.rank": 1,
        "saves.will.rank": 2,
        "perception.rank": 1,
        "class_dc.rank": 1,
        "skills.arcana.rank": 1,
        "skills.society.rank": 1,
        "skills.occultism.rank": 1,
        "skills.crafting.rank": 1,
        "lores": [{"name": "Accord", "rank": 1}],
        "spellcasting.tradition": "arcane",
        "spellcasting.type": "prepared",
        "spellcasting.attribute": "int",
        "spellcasting.rank": 1,
        "slots.1.count": 3,
        "focus.max_points": 1,
    },
    rows=(
        Row("arc", "cantrips", "electric-arc", fields={"rank": 1, "prepared": True}),
        Row("runic", "spells", "runic-weapon", fields={"rank": 1, "prepared": True}),
        Row("pest", "spells", "pest-form", fields={"rank": 1, "prepared": True}),
        Row("staff", "inventory", "staff", fields={"qty": 1, "where": "held"}),
        Row(
            "clothing",
            "inventory",
            "explorers-clothing",
            fields={"qty": 1, "where": "worn"},
        ),
        Row(
            "notes",
            "inventory",
            name="Notes on the second copy",
            kind="item",
            fields={"qty": 1, "where": "stowed"},
            overrides={"category": "gear", "bulk": 0.1},
        ),
        Row(
            "familiar",
            "feats",
            name="Familiar",
            kind="feat",
            fields={"level": 1, "slot": "class"},
        ),
    ),
    start={"level": 1, "slots.1.count": 2},
    made=When(session=2, hours=26),
    made_by=GM,
    steps=(
        Step(
            When(session=5, hours=3),
            GM,
            data=("level", "slots.1.count"),
            summary="Level 2, from Jun's sheet",
        ),
        Step(When(session=6, hours=4), GM, rows=("notes",)),
    ),
)

CHARACTERS: tuple[SheetSpec, ...] = (
    OSSIAN,
    WREN,
    BASTIAN,
    QUILL,
    HOLLIS,
    ALDOUS,
    HESPER,
)

#: The NPC page Dana projected Hesper's old sheet into (IS-421): a copy, the
#: GMs' alone, for when the Tidewright comes looking for her.
HESPER_BLOCK_PAGE = "hesper-doyle-block"
HESPER_BLOCK_TITLE = "Hesper Doyle, at the Tuesday table"
HESPER_BLOCK_AT = When(session=21, hours=26)


# ── The Amberwake Accord: blocks ──────────────────────────────────────────────

_ODILE = fixture("pf2e", "odile-marsh-block")["data"]
#: What the upgrade's conversion (D205) gave Odile; Dana wrote the rest.
_ODILE_IDENTITY = ("rarity", "traits", "senses", "languages", "languages.details")
_ODILE_SKILLS = ("skills", "lores", "items")
_ODILE_FIGHT = (
    "saves.fortitude.value",
    "saves.reflex.value",
    "saves.will.value",
    "strikes",
)
_ODILE_ABILITIES = ("defensive_abilities", "offensive_abilities", "gm_notes")

ODILE = SheetSpec(
    key="odile",
    page="odile-marsh",
    data=dict(_ODILE),
    convert=True,
    steps=(
        Step(When(days_ago=5, hours=20), GM, data=_ODILE_IDENTITY + _ODILE_SKILLS),
        Step(When(days_ago=4, hours=21), GM, data=_ODILE_FIGHT),
        Step(When(days_ago=2, hours=19), GM, data=_ODILE_ABILITIES),
    ),
    # The drawing's table card: 44 of 58, frightened 1.
    hot=(
        {"path": "hp", "op": "set", "value": 44},
        {"path": "conditions.frightened", "op": "set", "value": {"value": 1}},
    ),
)

#: Partly shown: converted, filled out, then its name, defences and strike
#: names shown to the party for good (D206).
SEXTON = SheetSpec(
    key="sexton",
    page="drowned-sexton",
    data={
        "traits": ["undead", "water"],
        "rarity": "uncommon",
        "senses": ["darkvision", "tremorsense (imprecise) 30 feet"],
        "saves.fortitude.value": 13,
        "saves.reflex.value": 9,
        "saves.will.value": 12,
        "strikes": [
            {
                "name": "Bell rope",
                "attack": 14,
                "traits": ["reach-10"],
                "damage": "2d8+5 bludgeoning plus Grab",
            },
            {
                "name": "Drowning touch",
                "attack": 14,
                "traits": ["magical"],
                "damage": "2d6 cold plus 1d6 persistent drowning",
            },
        ],
        "offensive_abilities": [
            {
                "name": "Toll for the Drowned",
                "cost": "two",
                "traits": ["auditory", "incapacitation"],
                "text": "The sexton rings its bell. Each living creature within 30 feet must succeed at a DC 22 Will save or be frightened 1 (frightened 2 on a critical failure).",
            }
        ],
        "gm_notes": "It rings for everyone the sea wall has taken, and it knows the party's names.",
    },
    convert=True,
    steps=(
        Step(
            When(days_ago=5, hours=21),
            GM,
            data=(
                "traits",
                "rarity",
                "senses",
                "saves.fortitude.value",
                "saves.reflex.value",
                "saves.will.value",
            ),
        ),
        Step(
            When(days_ago=3, hours=20),
            GM,
            data=("strikes", "offensive_abilities", "gm_notes"),
        ),
    ),
    show=("identity", "defenses", "strikes_names"),
    show_at=When(days_ago=1, hours=20),
)

#: Fully the GMs': a block made by hand for a page the table can read, and
#: said in so many words — nothing on it is shown.
TIDEWRIGHT = SheetSpec(
    key="tidewright",
    page="the-tidewright",
    data={
        "level": 9,
        "rarity": "unique",
        "size": "Large",
        "traits": ["fey", "water"],
        "perception": 19,
        "senses": ["truesight within the Blackfen"],
        "languages": ["Common", "Old Littoral"],
        "languages.details": "knows the true name of anyone who has given it one",
        "skills": [
            {"name": "Deception", "value": 21},
            {"name": "Diplomacy", "value": 19},
            {"name": "Nature", "value": 18},
            {"name": "Stealth", "value": 17},
        ],
        "abilities.str.mod": 3,
        "abilities.dex.mod": 4,
        "abilities.con.mod": 3,
        "abilities.int.mod": 5,
        "abilities.wis.mod": 4,
        "abilities.cha.mod": 6,
        "ac": 28,
        "saves.fortitude.value": 16,
        "saves.reflex.value": 19,
        "saves.will.value": 20,
        "hp.max": 150,
        "speed": 30,
        "other_speeds": [{"type": "swim", "value": 50}],
        "strikes": [
            {
                "name": "Tidal grasp",
                "attack": 21,
                "traits": ["reach-10"],
                "damage": "2d10+9 bludgeoning plus Grab",
            },
        ],
        "offensive_abilities": [
            {
                "name": "Call the Debt",
                "cost": "two",
                "traits": ["divination", "mental"],
                "text": "The Tidewright speaks a name it holds. Whoever gave that name must succeed at a DC 28 Will save or be unable to act against the Tidewright for 1 minute.",
            }
        ],
        "gm_notes": "Holds Ossian's true name. Will call the debt at the twelfth landing.",
    },
    made=When(days_ago=3, hours=22),
    steps=(
        Step(When(days_ago=2, hours=21), GM, data=("offensive_abilities", "gm_notes")),
        Step(When(days_ago=1, hours=22), GM, data=("strikes",)),
    ),
    gm_only=True,
)

#: The converted blocks, left as the upgrade made them (D205). Odile's and
#: the sexton's are converted too, then written on.
CONVERTED = (
    "tide-wraith",
    "blackfen-adder",
    "fog-drinker",
    "pike",
    "reed-stalker",
    "salt-mephit",
)

BLOCKS: tuple[SheetSpec, ...] = (ODILE, SEXTON, TIDEWRIGHT)

#: Wave B: a second character the owner's seat began two evenings ago and left
#: at Attributes — an elf rogue from the loaded content, two of the four free
#: boosts still to place. Members says "Carry on with Perrin Loake" (D249); it
#: has no page yet (D202), and is its player's and the GMs' alone.
PERRIN = Started(
    key="perrin",
    name="Perrin Loake",
    for_=MEMBER,
    at=When(days_ago=2, hours=21),
    content={"ancestry": "elf", "background": "criminal", "class": "rogue"},
    boosts={
        "ancestry": ["dex", "int", "wis"],
        "background": ["dex", "cha"],
        "class": ["dex"],
        "free": ["dex", "con"],
    },
)

STARTED: tuple[Started, ...] = (PERRIN,)


# ── Hollow & Ash: D&D 5e (SRD 5.2.1) ─────────────────────────────────────────


def _d(days: float, hours: float = 20) -> When:
    return When(days_ago=days, hours=hours)


TAM = SheetSpec(
    key="tam",
    page="tam-ridley",
    # The drawing's Tam: "900/2,700 XP" is XP he had before this sheet
    # (``xp.base``): the ledger's awards arrive with level up (D204).
    data={**_data("dnd5e", "tam-ridley-level-3"), "xp.base": 900},
    rows=(
        Row("class", "class", "fighter", fields={"subclass": "Champion"}),
        Row("species", "species", "human"),
        Row("background", "background", "soldier"),
        Row("chain", "inventory", "chain-mail", fields={"equipped": True}),
        Row("shield", "inventory", "shield", fields={"equipped": True}),
        Row("longsword", "inventory", "longsword", fields={"equipped": True}),
        Row("javelin", "inventory", "javelin", fields={"qty": 4}),
        Row("savage", "feats", "savage-attacker", fields={"level": 1}),
    ),
    # Tam's HP rolls, decided in the build: 8 at level 2, 7 at level 3, so
    # max HP 31 = 10 + 8 + 7 + Con 2 × 3.
    start={"level": 2, "hp_levels": [{"level": 2, "method": "roll", "value": 8}]},
    made=_d(70),
    made_by=MEMBER,
    steps=(
        # Level 3, on the sheet's own Level up (wave B): 900 XP is level 3's
        # threshold, so it was waiting for him; the d10 came to 7 and is kept
        # with the sheet; and "Tam Ridley reached level 3" is a milestone in
        # the campaign's history (D210).
        Step(_d(21), MEMBER, level_up=LevelUp(to=3, hp_roll=7)),
        Step(_d(20, 9), GM, locks=("xp.base",)),
    ),
    # The drawing's still: 24 of 31, 2 of 3 Hit Point Dice left.
    hot=(
        {"path": "hp", "op": "set", "value": 24},
        {"path": "hit_dice", "op": "set", "value": 2},
    ),
    hot_by=MEMBER,
)

WYNN = SheetSpec(
    key="wynn",
    page="wynn-cadell",
    data={
        "name": "Wynn Cadell",
        "level": 3,
        "alignment": "Chaotic Good",
        "abilities.str.score": 8,
        "abilities.dex.score": 17,
        "abilities.con.score": 14,
        "abilities.int.score": 12,
        "abilities.wis.score": 13,
        "abilities.cha.score": 10,
        "abilities.dex.save_prof": True,
        "abilities.int.save_prof": True,
        "skills.stealth.prof": "expertise",
        "skills.sleight_of_hand.prof": "expertise",
        "skills.acrobatics.prof": "proficient",
        "skills.investigation.prof": "proficient",
        "skills.perception.prof": "proficient",
        "skills.deception.prof": "proficient",
        "hp_levels": [
            {"level": 2, "method": "fixed", "value": 5},
            {"level": 3, "method": "roll", "value": 6},
        ],
        "weapon_training": ["simple", "martial_finesse", "martial_light"],
        "armor_training": ["light"],
        "tool_proficiencies": ["Thieves' tools"],
        "languages": ["Common", "Elvish", "Thieves' cant"],
        "coins.gp": 23,
        "coins.sp": 8,
        "features": [
            {"name": "Sneak Attack", "source": "Rogue 1", "text": "2d6, once a turn."},
            {
                "name": "Cunning Action",
                "source": "Rogue 2",
                "text": "Dash, Disengage or Hide as a Bonus Action.",
            },
            {
                "name": "Fast Hands",
                "source": "Thief 3",
                "text": "Sleight of Hand or a utensil as a Bonus Action.",
            },
        ],
    },
    rows=(
        Row("class", "class", "rogue", fields={"subclass": "Thief"}),
        Row("species", "species", "elf"),
        Row("background", "background", "criminal"),
        Row("leather", "inventory", "leather-armor", fields={"equipped": True}),
        Row("rapier", "inventory", "rapier", fields={"equipped": True}),
        Row("shortbow", "inventory", "shortbow"),
        Row("arrows", "inventory", "arrows", fields={"qty": 20}),
        Row("dagger", "inventory", "dagger", fields={"qty": 2}),
        Row("tools", "inventory", "thieves-tools"),
        Row("alert", "feats", "alert", fields={"level": 1}),
    ),
    start={"level": 2, "hp_levels": [{"level": 2, "method": "fixed", "value": 5}]},
    made=_d(70, 21),
    made_by="priya",
    steps=(
        Step(
            _d(21, 21),
            "priya",
            data=("level", "hp_levels", "features"),
            summary="Level 3: Thief",
        ),
        Step(_d(14), "priya", data=("coins.gp", "coins.sp")),
    ),
    hot=({"path": "hp", "op": "set", "value": 19},),
    hot_by="priya",
)

OSWIN = SheetSpec(
    key="oswin",
    page="oswin-marl",
    data={
        "name": "Oswin Marl",
        "level": 3,
        "alignment": "Lawful Good",
        "abilities.str.score": 14,
        "abilities.dex.score": 8,
        "abilities.con.score": 15,
        "abilities.int.score": 10,
        "abilities.wis.score": 16,
        "abilities.cha.score": 12,
        "abilities.wis.save_prof": True,
        "abilities.cha.save_prof": True,
        "skills.insight.prof": "proficient",
        "skills.medicine.prof": "proficient",
        "skills.religion.prof": "proficient",
        "skills.persuasion.prof": "proficient",
        "hp_levels": [
            {"level": 2, "method": "roll", "value": 6},
            {"level": 3, "method": "fixed", "value": 5},
        ],
        "weapon_training": ["simple"],
        "armor_training": ["light", "medium", "shields"],
        "languages": ["Common", "Dwarvish"],
        "spellcasting.ability": "wis",
        "coins.gp": 11,
    },
    rows=(
        Row("class", "class", "cleric", fields={"subclass": "Life"}),
        Row("species", "species", "dwarf"),
        Row("background", "background", "acolyte"),
        Row("breastplate", "inventory", "breastplate", fields={"equipped": True}),
        Row("shield", "inventory", "shield", fields={"equipped": True}),
        Row("mace", "inventory", "mace", fields={"equipped": True}),
        Row("kit", "inventory", "healers-kit"),
        Row("guidance", "cantrips", "guidance"),
        Row("flame", "cantrips", "sacred-flame"),
        Row("light", "cantrips", "light"),
        Row("bless", "spells", "bless", fields={"prepared": True}),
        Row("cure", "spells", "cure-wounds", fields={"prepared": True}),
        Row("word", "spells", "healing-word", fields={"prepared": True}),
        Row("healer", "feats", "healer", fields={"level": 1}),
    ),
    start={"level": 2, "hp_levels": [{"level": 2, "method": "roll", "value": 6}]},
    made=_d(69),
    made_by="ines",
    steps=(
        Step(_d(21, 22), "ines", data=("level", "hp_levels"), summary="Level 3"),
        Step(_d(10), "ines", rows=("word",)),
    ),
    hot=({"path": "spell_slots.1", "op": "set", "value": 2},),
    hot_by="ines",
)

NELL = SheetSpec(
    key="nell",
    page="nell-brask",
    data={
        "name": "Nell Brask",
        "level": 3,
        "alignment": "Neutral",
        "abilities.str.score": 8,
        "abilities.dex.score": 14,
        "abilities.con.score": 13,
        "abilities.int.score": 17,
        "abilities.wis.score": 12,
        "abilities.cha.score": 10,
        "abilities.int.save_prof": True,
        "abilities.wis.save_prof": True,
        "skills.arcana.prof": "proficient",
        "skills.history.prof": "proficient",
        "skills.investigation.prof": "proficient",
        "skills.insight.prof": "proficient",
        "hp_levels": [
            {"level": 2, "method": "fixed", "value": 4},
            {"level": 3, "method": "fixed", "value": 4},
        ],
        "weapon_training": ["simple"],
        "languages": ["Common", "Draconic", "Sylvan"],
        "spellcasting.ability": "int",
        "coins.gp": 34,
    },
    rows=(
        # Typed by hand (L8): the mini pack carries no Wizard, and no Sage.
        Row(
            "class",
            "class",
            name="Wizard",
            kind="class",
            fields={"subclass": "Evoker"},
            overrides={"hit_die": 6},
        ),
        Row("species", "species", "human"),
        Row(
            "background",
            "background",
            name="Sage",
            kind="background",
            overrides={
                "ability_scores": ["con", "int", "wis"],
                "skills": ["arcana", "history"],
            },
        ),
        Row("staff", "inventory", "quarterstaff", fields={"equipped": True}),
        Row("dagger", "inventory", "dagger"),
        Row("bolt", "cantrips", "fire-bolt"),
        Row("light", "cantrips", "light"),
        Row("missile", "spells", "magic-missile", fields={"prepared": True}),
        Row("shield", "spells", "shield", fields={"prepared": True}),
        Row("initiate", "feats", "magic-initiate", fields={"level": 1}),
    ),
    start={"level": 2, "hp_levels": [{"level": 2, "method": "fixed", "value": 4}]},
    made=_d(68),
    made_by="meilin",
    steps=(
        Step(
            _d(21, 23), "meilin", data=("level", "hp_levels"), summary="Level 3: Evoker"
        ),
        Step(_d(7), "meilin", rows=("shield",)),
    ),
    hot=(
        {"path": "spell_slots.1", "op": "set", "value": 1},
        {"path": "hp", "op": "set", "value": 12},
    ),
    hot_by="meilin",
)

PELL = SheetSpec(
    key="pell",
    page="pell-rudd",
    data={
        "name": "Pell Rudd",
        "level": 3,
        "alignment": "Neutral Good",
        "abilities.str.score": 12,
        "abilities.dex.score": 17,
        "abilities.con.score": 14,
        "abilities.int.score": 10,
        "abilities.wis.score": 14,
        "abilities.cha.score": 8,
        "abilities.str.save_prof": True,
        "abilities.dex.save_prof": True,
        "skills.survival.prof": "proficient",
        "skills.perception.prof": "proficient",
        "skills.stealth.prof": "proficient",
        "skills.animal_handling.prof": "proficient",
        "skills.athletics.prof": "proficient",
        "hp_levels": [
            {"level": 2, "method": "roll", "value": 9},
            {"level": 3, "method": "roll", "value": 4},
        ],
        "weapon_training": ["simple", "martial"],
        "armor_training": ["light", "medium", "shields"],
        "languages": ["Common", "Elvish"],
        "spellcasting.ability": "wis",
        "spellcasting.progression": "half",
        "coins.gp": 7,
        "coins.sp": 15,
        "limited_uses": [
            {"name": "Favored Enemy", "max": 2, "spent": 1, "recharge": "long"},
        ],
    },
    rows=(
        # Typed by hand (L8): no Ranger in the mini pack.
        Row(
            "class",
            "class",
            name="Ranger",
            kind="class",
            fields={"subclass": "Hunter"},
            overrides={"hit_die": 10},
        ),
        Row("species", "species", "elf"),
        Row("background", "background", "soldier"),
        Row("armor", "inventory", "studded-leather-armor", fields={"equipped": True}),
        Row("shortbow", "inventory", "shortbow", fields={"equipped": True}),
        Row("arrows", "inventory", "arrows", fields={"qty": 20}),
        Row(
            "shortsword", "inventory", "shortsword", fields={"qty": 2, "equipped": True}
        ),
        Row("rope", "inventory", "rope"),
        Row("cure", "spells", "cure-wounds", fields={"prepared": True}),
        Row("archery", "feats", "archery", fields={"level": 2}),
    ),
    start={"level": 2, "hp_levels": [{"level": 2, "method": "roll", "value": 9}]},
    made=_d(67),
    made_by="ade",
    steps=(
        Step(_d(20, 22), "ade", data=("level", "hp_levels"), summary="Level 3: Hunter"),
        Step(_d(6), "ade", data=("limited_uses",)),
    ),
    hot=({"path": "hp", "op": "set", "value": 21},),
    hot_by="ade",
)

HOLLOW_CHARACTERS: tuple[SheetSpec, ...] = (TAM, WYNN, OSWIN, NELL, PELL)

#: D255 (#1007): after the levels above, Hollow & Ash went over to milestones
#: — Tomás says when a character reaches a level — and he has said that Tam's
#: level 4 is his player's to take: "Level 4 is waiting" on Tam's sheet for
#: you, as it is on Ossian's in the XP campaign, and a row in your bell.
#: Nothing of Tam's sheet changes for it: the mark is not sheet content.
#: (The sheet's key, the level, when the GM said so.)
HOLLOW_LEVEL_WAITING: tuple[str, int, When] = ("tam", 4, _d(2, 21))

#: Wave B: the dice kept with a sheet (D85). A second character of the
#: owner's, begun and left at Ability scores: 4d6, drop the lowest, six times
#: — every die kept, the dropped one marked — and the method allows no second
#: roll. Three of the six are placed. Members says "Carry on with Corwin Hale".
CORWIN = Started(
    key="corwin",
    name="Corwin Hale",
    for_=MEMBER,
    at=_d(3, 21),
    rows=(Row("class", "class", "rogue"),),
    rolls=(
        (
            "abilities.*.score",
            "roll",
            "abilities",
            # 15, 14, 15, 12, 12 and 8.
            (
                (6, 4, 5, 2),
                (3, 5, 5, 4),
                (6, 6, 1, 3),
                (2, 4, 3, 5),
                (1, 6, 2, 4),
                (3, 3, 2, 1),
            ),
        ),
    ),
    assigned={
        "abilities.dex.score": 0,
        "abilities.con.score": 1,
        "abilities.int.score": 3,
    },
)

HOLLOW_STARTED: tuple[Started, ...] = (CORWIN,)

_CAPTAIN = dict(fixture("dnd5e", "creature-watch-captain")["data"])
_CAPTAIN["name"] = "Maren Oake"
_WOLF = dict(fixture("dnd5e", "creature-hill-wolf-cr-quarter")["data"])
_WOLF["name"] = "Grey hill wolf"

HOLLOW_BLOCKS: tuple[SheetSpec, ...] = (
    SheetSpec(
        key="maren",
        page="maren-oake",
        data=_CAPTAIN,
        made=_d(40),
        steps=(Step(_d(30), GM, data=("reactions",)),),
    ),
    SheetSpec(
        key="wolf",
        page="grey-hill-wolf",
        data=_WOLF,
        made=_d(35),
        show=("identity", "defenses", "actions_names"),
        show_at=_d(21, 21),
    ),
)
