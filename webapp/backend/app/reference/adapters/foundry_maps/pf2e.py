"""Pathfinder 2e map for the Foundry adapter (#553).

Reads the shapes the Foundry ``pf2e`` system stores its documents in and
projects them onto the Wayside Table record: ``kind`` from the document type,
``stats.values`` keyed exactly by ``app/game_systems/pf2e/schema_v1.json``,
and the parts of an actor's ``items[]`` a GM actually reads at the table
(strikes, activated abilities, prepared spells) as Markdown sections.

Both the remaster and the legacy field names are accepted where they differ
(``system.perception.mod`` vs ``system.attributes.perception.value``), because
a self-hoster's export may predate the remaster and a half-read creature is
worse than a slightly longer lookup chain.
"""

from __future__ import annotations

from typing import Any

from app.reference.adapters.foundry_maps.common import (
    SIZE_BY_CODE,
    as_int,
    as_float,
    as_text,
    dig,
    embedded_items,
    item_name,
    item_type,
    signed,
    string_list,
)
from app.reference.fields import price_in_copper, whole
from app.reference.slugs import slugify

SYSTEM_KEY = "pf2e"

# Foundry pf2e document type -> Wayside Table kind. Types absent here fall to
# "other", which imports as a text record rather than being dropped.
KIND_BY_TYPE: dict[str, str] = {
    "npc": "creature",
    "character": "creature",
    "hazard": "hazard",
    "spell": "spell",
    "condition": "condition",
    "action": "action",
    "feat": "feat",
    "equipment": "item",
    "weapon": "item",
    "armor": "item",
    "consumable": "item",
    "treasure": "item",
    "backpack": "item",
    "journal": "rule",
    "class": "class",
    "background": "background",
    # Lane 11 (#737): the remaster's own item types for shields and
    # ammunition, and the character options Start a character reads.
    "shield": "item",
    "ammo": "item",
    "kit": "item",
    "ancestry": "ancestry",
    "heritage": "heritage",
}

# system.* keys consumed into other fields of the record, so `extra["system"]`
# does not carry a second copy. Everything else is kept for export.
CONSUMED_SYSTEM_KEYS = frozenset({"description", "publication"})

_ACTION_COUNT_WORDS = {1: "one action", 2: "two actions", 3: "three actions"}

#: Sense types whose printed form is not just the code with its hyphens
#: opened out. Only one so far: "greater-darkvision" is printed "greater
#: darkvision", but "low-light vision" keeps the first hyphen.
_SENSE_LABELS = {"low-light-vision": "low-light vision"}


def kind_for(doc: dict) -> str:
    raw = as_text(doc.get("type"))
    if raw is None:
        return "other"
    return KIND_BY_TYPE.get(raw.lower(), "other")


def licence_block(doc: dict) -> dict | None:
    """Return the block carrying the per-record licence declaration.

    The pf2e system does not put it in one place. **Items** carry it at
    ``system.publication``; **actors** carry it at
    ``system.details.publication`` — so reading only the item shape leaves
    every creature in a Monster Core-style pack with no licence at all, which
    is the one field a content pack cannot afford to lose. The pre-remaster
    name for both was ``source``, kept here because a self-hoster's export may
    predate it.
    """
    for path in (
        ("publication",),
        ("details", "publication"),
        ("source",),
        ("details", "source"),
    ):
        block = dig(doc, "system", *path)
        if isinstance(block, dict):
            return block
    return None


def description_html(doc: dict, kind: str) -> str:
    """Return the record's description as raw HTML (the caller sanitises).

    ``details.privateNotes`` is deliberately never read: it is the GM-only half
    of a creature entry, and this adapter has no way to mark a fragment of
    ``body_md`` as GM-only.
    """
    system = doc.get("system") if isinstance(doc.get("system"), dict) else {}
    for path in (
        ("description", "value"),
        ("details", "publicNotes"),
        ("details", "description"),
        ("details", "blurb"),
    ):
        text = as_text(dig(system, *path))
        if text:
            return text
    return ""


def traits(doc: dict, kind: str) -> list[str]:
    """``system.traits.value`` plus the rarity when it is not the default.

    "common" is the unmarked default in PF2e — Foundry itself only shows a
    rarity chip for uncommon and up — so adding it to every record would put a
    trait on the search index that distinguishes nothing.
    """
    block = dig(doc, "system", "traits", default={})
    out = string_list(block.get("value") if isinstance(block, dict) else None)
    rarity = as_text(block.get("rarity")) if isinstance(block, dict) else None
    if rarity and rarity.lower() != "common" and rarity not in out:
        out.append(rarity)
    return out


def level(doc: dict, kind: str) -> float | None:
    """PF2e levels one axis, so spells, items and feats carry a level too."""
    if kind in ("creature", "hazard"):
        return as_float(dig(doc, "system", "details", "level", "value"))
    value = dig(doc, "system", "level", "value")
    if value is None:
        value = dig(doc, "system", "level")
    return as_float(value)


def stats_values(doc: dict, kind: str) -> dict | None:
    """Return values keyed by the pf2e v1 schema, or None when there is no map."""
    if kind != "creature":
        return None
    system = doc.get("system") if isinstance(doc.get("system"), dict) else {}

    perception = dig(system, "perception", "mod")
    if perception is None:
        perception = dig(system, "attributes", "perception", "value")

    values: dict[str, Any] = {
        "armor_class": as_int(dig(system, "attributes", "ac", "value")),
        "hit_points": as_int(dig(system, "attributes", "hp", "max")),
        "creature_level": as_int(dig(system, "details", "level", "value")),
        "perception": as_int(perception),
        "speed": _speed_text(system),
        "size": SIZE_BY_CODE.get(
            (as_text(dig(system, "traits", "size", "value")) or "").lower()
        ),
    }
    for key, short in (
        ("strength", "str"),
        ("dexterity", "dex"),
        ("constitution", "con"),
        ("intelligence", "int"),
        ("wisdom", "wis"),
        ("charisma", "cha"),
    ):
        # The remaster stores modifiers directly; legacy actors stored a score
        # in `.value` alongside the modifier, so `.mod` is the one to read.
        values[key] = as_int(dig(system, "abilities", short, "mod"))

    values = {key: value for key, value in values.items() if value is not None}
    return values or None


def body_sections(doc: dict, kind: str) -> list[tuple[str, list[dict]]]:
    """Return ``[(heading, rows)]`` — the stat block, then the embedded items.

    Two headings before the strikes, in the order Monster Core prints them:
    *Statistics* (Perception and senses, languages, skills) and *Defenses*
    (AC with the saves, HP with immunities, weaknesses and resistances).

    They are here rather than in ``stats_values`` because there is no schema
    field for a save or an immunity and inventing one would not help — the
    stat envelope covers what the UI renders as numbers, and everything else
    only reaches a GM through ``body_md``. Before this, a creature imported
    from Foundry showed its strikes but neither its saves nor what it was
    immune to; the data was in ``extra["system"]``, which nothing renders.

    AC and HP are repeated here even though they are in the envelope, because
    a defence block that lists Fort/Ref/Will but not the AC they sit beside
    reads as though something went missing.
    """
    if kind not in ("creature", "hazard"):
        return []
    strikes: list[dict] = []
    abilities: list[dict] = []
    spells: list[dict] = []
    for item in embedded_items(doc):
        kind_of_item = item_type(item)
        if kind_of_item == "melee":
            strikes.append(_strike_row(item))
        elif kind_of_item == "action":
            abilities.append(_action_row(item))
        elif kind_of_item == "spell":
            spells.append(_spell_row(item))
    return [
        ("Statistics", _statistics_rows(doc)),
        ("Defenses", _defence_rows(doc)),
        ("Strikes", strikes),
        ("Abilities", abilities),
        ("Spells", spells),
    ]


def extra(doc: dict, kind: str) -> dict:
    """Source fields kept for export: publication, raw traits, unmapped system."""
    system = doc.get("system") if isinstance(doc.get("system"), dict) else {}
    out: dict[str, Any] = {
        "foundry_type": as_text(doc.get("type")),
        "system": {
            key: value
            for key, value in system.items()
            if key not in CONSUMED_SYSTEM_KEYS
        },
    }
    publication = licence_block(doc)
    if publication is not None:
        out["publication"] = publication
    block = system.get("traits")
    if isinstance(block, dict):
        out["traits"] = block
    return out


# ── The stat block ──────────────────────────────────────────────────────────


def _statistics_rows(doc: dict) -> list[dict]:
    system = doc.get("system") if isinstance(doc.get("system"), dict) else {}
    rows = [
        ("Perception", _perception_text(system)),
        ("Languages", _languages_text(system)),
        ("Skills", _skills_text(system)),
    ]
    return [{"name": name, "meta": text} for name, text in rows if text]


def _defence_rows(doc: dict) -> list[dict]:
    system = doc.get("system") if isinstance(doc.get("system"), dict) else {}
    rows = [
        ("AC", _armour_text(system)),
        ("HP", _hit_points_text(system)),
    ]
    return [{"name": name, "meta": text} for name, text in rows if text]


def _perception_text(system: dict) -> str | None:
    """``+11; low-light vision, scent (imprecise) 30 feet``."""
    modifier = as_int(dig(system, "perception", "mod"))
    if modifier is None:
        modifier = as_int(dig(system, "attributes", "perception", "value"))
    senses = _senses_text(system)
    if modifier is None:
        return senses
    return f"{signed(modifier)}; {senses}" if senses else signed(modifier)


def _sense_label(code: str) -> str:
    return _SENSE_LABELS.get(code.lower(), code.replace("-", " "))


def _senses_text(system: dict) -> str | None:
    senses = dig(system, "perception", "senses")
    if senses is None:
        senses = dig(system, "traits", "senses")
    if isinstance(senses, str):
        return as_text(senses)
    if isinstance(senses, dict):
        senses = list(senses.values())
    if not isinstance(senses, list):
        return None
    parts: list[str] = []
    for sense in senses:
        if isinstance(sense, str):
            label = as_text(sense)
            if label:
                parts.append(_sense_label(label))
            continue
        if not isinstance(sense, dict):
            continue
        label = as_text(sense.get("type"))
        if not label:
            continue
        label = _sense_label(label)
        acuity = as_text(sense.get("acuity"))
        # "precise" is the unmarked default; the book only names the others.
        if acuity and acuity.lower() != "precise":
            label = f"{label} ({acuity})"
        distance = as_int(sense.get("range"))
        if distance:
            label = f"{label} {distance} feet"
        parts.append(label)
    return ", ".join(parts) or None


def _languages_text(system: dict) -> str | None:
    block = dig(system, "details", "languages", default={})
    if isinstance(block, dict):
        values = string_list(block.get("value"))
        details = as_text(block.get("details"))
    else:
        values = string_list(block)
        details = None
    text = ", ".join(value.replace("-", " ").title() for value in values)
    if details:
        return f"{text}; {details}" if text else details
    return text or None


def _skills_text(system: dict) -> str | None:
    skills = system.get("skills")
    if not isinstance(skills, dict):
        return None
    parts: list[str] = []
    for key in sorted(skills):
        entry = skills[key]
        if not isinstance(entry, dict):
            continue
        # The remaster stores the modifier as `base`; older actors used `value`.
        value = as_int(entry.get("base"))
        if value is None:
            value = as_int(entry.get("value"))
        if value is None:
            continue
        parts.append(f"{key.replace('-', ' ').title()} {signed(value)}")
    return ", ".join(parts) or None


def _saves_text(system: dict) -> str | None:
    saves = system.get("saves")
    if not isinstance(saves, dict):
        return None
    parts: list[str] = []
    for key, label in (("fortitude", "Fort"), ("reflex", "Ref"), ("will", "Will")):
        entry = saves.get(key)
        detail = None
        if isinstance(entry, dict):
            value = as_int(entry.get("value"))
            detail = as_text(entry.get("saveDetail"))
        else:
            value = as_int(entry)
        if value is None:
            continue
        text = f"{label} {signed(value)}"
        parts.append(f"{text} ({detail})" if detail else text)
    return ", ".join(parts) or None


def _armour_text(system: dict) -> str | None:
    """``21; Fort +12, Ref +14, Will +9``."""
    pieces: list[str] = []
    armour_class = as_int(dig(system, "attributes", "ac", "value"))
    if armour_class is not None:
        pieces.append(str(armour_class))
    saves = _saves_text(system)
    if saves:
        pieces.append(saves)
    text = "; ".join(pieces)
    note = as_text(dig(system, "attributes", "allSaves", "value"))
    if note:
        return f"{text} ({note})" if text else note
    return text or None


def _hit_points_text(system: dict) -> str | None:
    """``58; Immunities poison; Weaknesses cold iron 5``."""
    pieces: list[str] = []
    hit_points = as_int(dig(system, "attributes", "hp", "max"))
    if hit_points is not None:
        details = as_text(dig(system, "attributes", "hp", "details"))
        pieces.append(f"{hit_points} ({details})" if details else str(hit_points))
    for label, key in (
        ("Immunities", "immunities"),
        ("Weaknesses", "weaknesses"),
        ("Resistances", "resistances"),
    ):
        text = _adjustments_text(dig(system, "attributes", key))
        if text:
            pieces.append(f"{label} {text}")
    return "; ".join(pieces) or None


def _adjustments_text(entries: Any) -> str | None:
    """``cold iron 5, physical 5 (except adamantine)`` from an IWR list."""
    if isinstance(entries, dict):
        entries = list(entries.values())
    if not isinstance(entries, list):
        return None
    parts: list[str] = []
    for entry in entries:
        if isinstance(entry, str):
            label = as_text(entry)
            if label:
                parts.append(label.replace("-", " "))
            continue
        if not isinstance(entry, dict):
            continue
        label = as_text(entry.get("type"))
        if not label:
            continue
        label = label.replace("-", " ")
        value = as_int(entry.get("value"))
        if value is not None:
            label = f"{label} {value}"
        exceptions = string_list(entry.get("exceptions"))
        if exceptions:
            named = ", ".join(item.replace("-", " ") for item in exceptions)
            label = f"{label} (except {named})"
        parts.append(label)
    return ", ".join(parts) or None


# ── Row builders ────────────────────────────────────────────────────────────


def _strike_row(item: dict) -> dict:
    bonus = signed(as_int(dig(item, "system", "bonus", "value")))
    return {
        "name": item_name(item),
        "meta": bonus,
        "detail": _damage_text(dig(item, "system", "damageRolls", default={})),
        "html": as_text(dig(item, "system", "description", "value")) or "",
    }


def _damage_text(rolls: Any) -> str | None:
    if isinstance(rolls, dict):
        entries = list(rolls.values())
    elif isinstance(rolls, list):
        entries = list(rolls)
    else:
        return None
    parts: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        formula = as_text(entry.get("damage"))
        if not formula:
            continue
        damage_type = as_text(entry.get("damageType"))
        parts.append(f"{formula} {damage_type}".strip())
    if not parts:
        return None
    return "damage " + " plus ".join(parts)


def _action_row(item: dict) -> dict:
    action_type = (as_text(dig(item, "system", "actionType", "value")) or "").lower()
    count = as_int(dig(item, "system", "actions", "value"))
    if action_type == "passive":
        meta = "passive"
    elif action_type == "reaction":
        meta = "reaction"
    elif action_type == "free":
        meta = "free action"
    else:
        meta = _ACTION_COUNT_WORDS.get(count or 0, "action")
    return {
        "name": item_name(item),
        "meta": f"({meta})",
        "detail": None,
        "html": as_text(dig(item, "system", "description", "value")) or "",
    }


def _spell_row(item: dict) -> dict:
    rank = as_int(dig(item, "system", "level", "value"))
    if rank == 0:
        meta = "(cantrip)"
    elif rank is None:
        meta = None
    else:
        meta = f"(rank {rank})"
    return {"name": item_name(item), "meta": meta, "detail": None, "html": ""}


def _speed_text(system: dict) -> str | None:
    """``25 feet, fly 40 feet`` from ``attributes.speed`` + ``otherSpeeds``."""
    speed = dig(system, "attributes", "speed", default={})
    if not isinstance(speed, dict):
        return None
    parts: list[str] = []
    base = as_int(speed.get("value"))
    if base is not None:
        parts.append(f"{base} feet")
    others = speed.get("otherSpeeds")
    if isinstance(others, list):
        for other in others:
            if not isinstance(other, dict):
                continue
            value = as_int(other.get("value"))
            if value is None:
                continue
            label = as_text(other.get("type")) or ""
            parts.append(f"{label} {value} feet".strip())
    return ", ".join(parts) or None


# ── Structured fields (lane 11, contract §3.3) ──────────────────────────────
#
# What the PF2e sheet definition reads from a rules record, in exactly the
# shapes its fixtures use (``app/sheets/builtin/pf2e/fixtures``): an item's
# ``bulk`` with light Bulk as 0.1, a weapon's damage as ``{dice: 1, die:
# "d6", type}``, an action cost as ``one|two|three|free|reaction``. A thrown
# melee weapon keeps ``range: null`` — its range increment is the
# ``thrown-10`` trait — because the definition treats any range as a ranged
# Strike.
#
# What cannot be read from the data stays out: a consumable's activation cost
# lives only in its description prose, and a feat's rule elements (Foundry's
# own automation language) are not translated into modifiers or grants. Both
# remain in ``extra["system"]``.

_ATTRIBUTES = ("str", "dex", "con", "int", "wis", "cha")
_COST_WORDS = {1: "one", 2: "two", 3: "three"}
_TIME_WORDS = {"1": "one", "2": "two", "3": "three"}

#: Legacy (pre-remaster) rune values, as the numbers the remaster stores.
_LEGACY_RUNES = {
    "striking": 1,
    "greaterstriking": 2,
    "majorstriking": 3,
    "resilient": 1,
    "greaterresilient": 2,
    "majorresilient": 3,
}

#: Foundry rule-element selectors a condition's modifier can be written
#: against, as the definition's modifier targets.
_CONDITION_TARGETS = {
    "all": "all",
    "ac": "ac",
    "attack": "attack",
    "attack-roll": "attack",
    "perception": "perception",
    "saving-throw": "defense",
    "str-based": "attr.str",
    "dex-based": "attr.dex",
    "con-based": "attr.con",
    "int-based": "attr.int",
    "wis-based": "attr.wis",
    "cha-based": "attr.cha",
}

#: Named together, as Stupefied does, these are one penalty to everything
#: mental. The definition has a target for that, and its spell attack and spell
#: DC, which can't tell which attribute they use, answer only to it.
_MENTAL = ("int-based", "wis-based", "cha-based")

#: How long a description kept in ``fields`` may be. The Actions list prints
#: it; the full text is the record's body either way.
_DESCRIPTION_LIMIT = 2000


def fields(doc: dict, kind: str, *, description: str = "") -> dict:
    """The record's ``fields`` for *kind*, or ``{}`` when there is no map.

    *description* is the record's description already turned into Markdown by
    the adapter; feats, actions, spells and items carry it (capped) because
    the Actions list prints ``entry.description``.
    """
    system = doc.get("system") if isinstance(doc.get("system"), dict) else {}
    builder = _FIELD_BUILDERS.get(kind)
    if builder is None:
        return {}
    out = builder(doc, system)
    if description and kind in ("feat", "action", "spell", "item"):
        text = description.strip()
        if len(text) > _DESCRIPTION_LIMIT:
            text = text[: _DESCRIPTION_LIMIT - 1].rstrip() + "…"
        out["description"] = text
    return _prune(out)


def _prune(value: Any, *, weapon: bool = False) -> Any:
    """Drop ``None`` from objects, recursively — except a weapon's ``range``,
    whose ``null`` is meaningful (a melee weapon)."""
    if isinstance(value, dict):
        return {
            key: _prune(item, weapon=key == "weapon")
            for key, item in value.items()
            if item is not None or (weapon and key == "range")
        }
    return value


def _lower(values: Any) -> list[str]:
    return [value.lower() for value in string_list(values)]


def _trait_values(system: dict) -> list[str]:
    block = system.get("traits")
    return _lower(block.get("value") if isinstance(block, dict) else None)


def action_cost(system: dict) -> str | None:
    """``one|two|three|free|reaction``, or None for a passive or unknown cost."""
    action_type = (as_text(dig(system, "actionType", "value")) or "").lower()
    if action_type in ("reaction", "free"):
        return action_type
    if action_type == "action":
        return _COST_WORDS.get(as_int(dig(system, "actions", "value")) or 0)
    return None


def _bulk(system: dict) -> float | None:
    """Light Bulk is 0.1, negligible 0. Remaster ``bulk.value``; legacy
    ``weight.value`` wrote light as ``"L"`` and negligible as ``"-"``."""
    value = dig(system, "bulk", "value")
    if value is None:
        value = dig(system, "weight", "value")
    if isinstance(value, str):
        text = value.strip().upper()
        if text == "L":
            return 0.1
        if text in ("-", "", "—"):
            return 0
    number = as_float(value)
    return None if number is None else whole(number)


def _bulk_per(doc: dict, system: dict) -> int | None:
    """How many of the item one unit of ``bulk`` is for (arrows: 10).

    ``bulk.per`` where the data has it; for ammunition the batch the price is
    quoted for, which is the same batch the Bulk is (Player Core's "L per 10")."""
    per = as_int(dig(system, "bulk", "per"))
    if per is None and item_type(doc) == "ammo":
        per = as_int(dig(system, "price", "per"))
    return per if per and per > 1 else None


def _item_category(doc: dict, system: dict) -> str:
    kind_of_item = item_type(doc)
    if kind_of_item == "weapon":
        return "weapon"
    if kind_of_item == "shield":
        return "shield"
    if kind_of_item == "armor":
        category = (as_text(system.get("category")) or "").lower()
        return "shield" if category == "shield" else "armor"
    if kind_of_item in ("consumable", "ammo"):
        return "consumable"
    usage = (as_text(dig(system, "usage", "value")) or "").lower()
    if kind_of_item == "equipment" and usage.startswith("worn"):
        return "worn"
    return "gear"


def _hands(usage: str | None) -> int | str | None:
    text = (usage or "").lower()
    if "one-plus" in text:
        return "1+"
    if "two-hand" in text:
        return 2
    if "one-hand" in text:
        return 1
    return None


def _rune(system: dict, remaster: str, legacy: str) -> int:
    value = as_int(dig(system, "runes", remaster))
    if value is not None:
        return value
    raw = dig(system, legacy, "value")
    if isinstance(raw, str):
        return _LEGACY_RUNES.get(raw.replace("-", "").replace(" ", "").lower(), 0)
    return as_int(raw) or 0


def _runes(system: dict, *, armour: bool) -> dict | None:
    second_key = "resilient" if armour else "striking"
    second = (
        _rune(system, "resilient", "resiliencyRune")
        if armour
        else _rune(system, "striking", "strikingRune")
    )
    runes = {
        "potency": _rune(system, "potency", "potencyRune"),
        second_key: second,
        "property": _lower(dig(system, "runes", "property")),
    }
    if not runes["potency"] and not second and not runes["property"]:
        return None
    return runes


def _weapon(system: dict) -> dict:
    damage = system.get("damage") if isinstance(system.get("damage"), dict) else {}
    range_value = system.get("range")
    if isinstance(range_value, dict):  # legacy {"value": "60"}
        range_value = range_value.get("value")
    return {
        "category": (as_text(system.get("category")) or "").lower() or None,
        "group": (as_text(system.get("group")) or "").lower() or None,
        "damage": {
            "dice": as_int(damage.get("dice")),
            "die": as_text(damage.get("die")),
            "type": (as_text(damage.get("damageType")) or "").lower() or None,
        },
        "traits": _trait_values(system),
        "range": as_int(range_value) or None,
        "reload": as_text(dig(system, "reload", "value")),
        "hands": _hands(as_text(dig(system, "usage", "value"))),
    }


def _armour_strength(system: dict) -> int | None:
    """The remaster stores the Strength *modifier* the armour asks for; the
    legacy data stored a score (16), which becomes its modifier (3)."""
    value = as_int(system.get("strength"))
    if value is None:
        value = as_int(dig(system, "strength", "value"))
    if value is not None and value > 6:
        return (value - 10) // 2
    return value


def _first_int(system: dict, *paths: tuple[str, ...]) -> int | None:
    for path in paths:
        value = as_int(dig(system, *path))
        if value is not None:
            return value
    return None


def _armour(system: dict) -> dict:
    return {
        "category": (as_text(system.get("category")) or "").lower() or None,
        "group": (as_text(system.get("group")) or "").lower() or None,
        "ac_bonus": _first_int(system, ("acBonus",), ("armor", "value")),
        "dex_cap": _first_int(system, ("dexCap",), ("dex", "value")),
        "check_penalty": _first_int(system, ("checkPenalty",), ("check", "value")),
        "speed_penalty": _first_int(system, ("speedPenalty",), ("speed", "value")),
        "strength": _armour_strength(system),
    }


def _shield(system: dict) -> dict:
    hp = as_int(dig(system, "hp", "max"))
    return {
        "ac_bonus": _first_int(system, ("acBonus",), ("armor", "value")),
        "hardness": as_int(system.get("hardness")),
        "hp": hp,
        "bt": hp // 2 if hp is not None else None,
    }


def _item_fields(doc: dict, system: dict) -> dict:
    category = _item_category(doc, system)
    per = as_int(dig(system, "price", "per"))
    out: dict[str, Any] = {
        "category": category,
        "level": as_int(dig(system, "level", "value")),
        "price_cp": price_in_copper(dig(system, "price", "value")),
        "price_per": per if per and per > 1 else None,
        "bulk": _bulk(system),
        "bulk_per": _bulk_per(doc, system),
        "usage": as_text(dig(system, "usage", "value")),
        "traits": _trait_values(system),
    }
    if category == "weapon":
        out["weapon"] = _weapon(system)
        out["runes"] = _runes(system, armour=False)
    elif category == "armor":
        out["armor"] = _armour(system)
        out["runes"] = _runes(system, armour=True)
    elif category == "shield":
        out["shield"] = _shield(system)
    return out


def _feat_fields(doc: dict, system: dict) -> dict:
    prerequisites = dig(system, "prerequisites", "value")
    listed: list[str] = []
    if isinstance(prerequisites, list):
        for item in prerequisites:
            text = as_text(item.get("value") if isinstance(item, dict) else item)
            if text:
                listed.append(text)
    category = as_text(system.get("category")) or as_text(
        dig(system, "featType", "value")
    )
    return {
        "level": as_int(dig(system, "level", "value")),
        "category": category.lower() if category else None,
        "prerequisites": listed,
        "actions": action_cost(system),
        "traits": _trait_values(system),
    }


def _action_fields(doc: dict, system: dict) -> dict:
    return {
        "actions": action_cost(system),
        "traits": _trait_values(system),
    }


def _spell_cost(system: dict) -> str | None:
    text = as_text(dig(system, "time", "value"))
    if text is None:
        return None
    lowered = text.lower()
    if lowered in ("reaction", "free"):
        return lowered
    return _TIME_WORDS.get(lowered, text)


def _spell_area(system: dict) -> str | None:
    area = system.get("area")
    if not isinstance(area, dict):
        return as_text(area)
    size = as_int(area.get("value"))
    shape = as_text(area.get("type"))
    if size and shape:
        return f"{size}-foot {shape}"
    return as_text(area.get("details")) or shape


def _spell_defense(system: dict) -> str | None:
    defense = system.get("defense")
    if isinstance(defense, dict):
        save = defense.get("save")
        if isinstance(save, dict):
            statistic = as_text(save.get("statistic"))
            if statistic:
                label = statistic.capitalize()
                return f"basic {label}" if save.get("basic") else label
        passive = defense.get("passive")
        if isinstance(passive, dict):
            statistic = as_text(passive.get("statistic"))
            if statistic:
                return "AC" if statistic.lower() == "ac" else statistic.capitalize()
    legacy = as_text(dig(system, "save", "value"))
    return legacy.capitalize() if legacy else None


def _spell_fields(doc: dict, system: dict) -> dict:
    traits = _trait_values(system)
    legacy_category = (as_text(dig(system, "category", "value")) or "").lower()
    duration = as_text(dig(system, "duration", "value"))
    if dig(system, "duration", "sustained") is True:
        duration = f"sustained, {duration}" if duration else "sustained"
    return {
        "rank": as_int(dig(system, "level", "value")),
        "traditions": _lower(dig(system, "traits", "traditions"))
        or _lower(dig(system, "traditions", "value")),
        "actions": _spell_cost(system),
        "range": as_text(dig(system, "range", "value")),
        "area": _spell_area(system),
        "targets": as_text(dig(system, "target", "value")),
        "duration": duration,
        "defense": _spell_defense(system),
        "cantrip": "cantrip" in traits or legacy_category == "cantrip",
        "focus": "focus" in traits or legacy_category == "focus",
        "traits": traits,
    }


def _choice_list(block: Any) -> list:
    """Foundry's ``{"0": {"value": [...]}, …}`` boost slots as a list: one
    attribute (``"con"``), a choice (``["dex", "str"]``) or ``"free"``."""
    if not isinstance(block, dict):
        return []
    out: list = []
    for key in sorted(block, key=lambda k: (len(str(k)), str(k))):
        slot = block[key]
        values = _lower(slot.get("value") if isinstance(slot, dict) else slot)
        values = [value for value in values if value in _ATTRIBUTES]
        if not values:
            continue
        if len(set(values)) == len(_ATTRIBUTES):
            out.append("free")
        elif len(values) == 1:
            out.append(values[0])
        else:
            out.append(values)
    return out


_VISION = {
    "lowlightvision": "low-light vision",
    "low-light-vision": "low-light vision",
    "darkvision": "darkvision",
    "greaterdarkvision": "greater darkvision",
}


def _ancestry_fields(doc: dict, system: dict) -> dict:
    size = as_text(system.get("size"))
    vision = (as_text(system.get("vision")) or "").lower()
    return {
        "hp": as_int(system.get("hp")),
        "size": SIZE_BY_CODE.get((size or "").lower(), size),
        "speed": as_int(system.get("speed")),
        "boosts": _choice_list(system.get("boosts")),
        "flaws": _choice_list(system.get("flaws")),
        "languages": {
            "given": _lower(dig(system, "languages", "value")),
            "additional": as_int(dig(system, "additionalLanguages", "count")) or 0,
        },
        "traits": _trait_values(system),
        "vision": _VISION.get(vision),
    }


def _heritage_fields(doc: dict, system: dict) -> dict:
    ancestry = system.get("ancestry")
    slug = None
    if isinstance(ancestry, dict):
        slug = as_text(ancestry.get("slug"))
        if slug is None and as_text(ancestry.get("name")):
            slug = slugify(ancestry["name"])
    return {"ancestry": slug, "traits": _trait_values(system)}


def _background_fields(doc: dict, system: dict) -> dict:
    items = system.get("items")
    feat = None
    if isinstance(items, dict):
        for key in sorted(items):
            name = as_text(dig(items, key, "name"))
            if name:
                feat = slugify(name)
                break
    return {
        "boosts": _choice_list(system.get("boosts")),
        "skills": _lower(dig(system, "trainedSkills", "value")),
        "lore": string_list(dig(system, "trainedSkills", "lore")),
        "feat": feat,
    }


_LEVEL_CHOICES = (
    ("ancestryFeatLevels", {"kind": "feat", "category": "ancestry"}),
    ("classFeatLevels", {"kind": "feat", "category": "class"}),
    ("skillFeatLevels", {"kind": "feat", "category": "skill"}),
    ("generalFeatLevels", {"kind": "feat", "category": "general"}),
    ("skillIncreaseLevels", {"kind": "skill_increase"}),
)


def _class_levels(system: dict) -> dict:
    """``{"1": {"grants": [feature names], "choose": [{kind, category}]}}`` —
    the choices in the same shape as the definition's own ``levels``."""
    levels: dict[str, dict] = {}

    def at(number: int) -> dict:
        return levels.setdefault(str(number), {"grants": [], "choose": []})

    for key, choice in _LEVEL_CHOICES:
        for raw in dig(system, key, "value", default=[]) or []:
            number = as_int(raw)
            if number is not None and 1 <= number <= 20:
                at(number)["choose"].append(dict(choice))
    items = system.get("items")
    if isinstance(items, dict):
        for key in sorted(items):
            item = items[key]
            if not isinstance(item, dict):
                continue
            number = as_int(item.get("level"))
            name = as_text(item.get("name"))
            if number is not None and name and 1 <= number <= 20:
                at(number)["grants"].append(name)
    for entry in levels.values():
        entry["grants"].sort()
    return dict(sorted(levels.items(), key=lambda pair: int(pair[0])))


def _ranks(block: Any, keys: tuple[str, ...]) -> dict | None:
    if not isinstance(block, dict):
        return None
    return {key: as_int(block.get(key)) or 0 for key in keys}


def _class_fields(doc: dict, system: dict) -> dict:
    return {
        "hp": as_int(system.get("hp")),
        "key_attribute": _lower(dig(system, "keyAbility", "value")),
        "perception": as_int(system.get("perception")),
        "saves": _ranks(system.get("savingThrows"), ("fortitude", "reflex", "will")),
        "skills": {
            "trained": _lower(dig(system, "trainedSkills", "value")),
            "additional": as_int(dig(system, "trainedSkills", "additional")) or 0,
        },
        "attacks": _ranks(
            system.get("attacks"), ("simple", "martial", "advanced", "unarmed")
        ),
        "defenses": _ranks(
            system.get("defenses"), ("unarmored", "light", "medium", "heavy")
        ),
        "spellcasting": as_int(system.get("spellcasting")),
        "levels": _class_levels(system),
    }


def _condition_modifiers(doc: dict) -> list[dict]:
    """A condition's unconditional ``FlatModifier`` rules, as modifiers.

    ``-@item.badge.value`` (the condition's own value) becomes
    ``-row.value``; a rule with a predicate, or a selector with no
    definition target, is left in ``extra`` rather than guessed at."""
    rules = dig(doc, "system", "rules")
    out: list[dict] = []
    if not isinstance(rules, list):
        return out
    for rule in rules:
        if not isinstance(rule, dict) or rule.get("key") != "FlatModifier":
            continue
        if rule.get("predicate"):
            continue
        selectors = rule.get("selector")
        if isinstance(selectors, str):
            selectors = [selectors]
        if not isinstance(selectors, list):
            continue
        value = rule.get("value")
        if isinstance(value, str) and "badge.value" in value:
            value = "-row.value" if value.strip().startswith("-") else "row.value"
        elif isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        else:
            value = str(value)
        named = [str(selector).lower() for selector in selectors]
        targets = [_CONDITION_TARGETS.get(selector) for selector in named]
        if all(selector in named for selector in _MENTAL):
            targets = ["attr.mental"] + [
                target
                for selector, target in zip(named, targets)
                if selector not in _MENTAL
            ]
        for target in targets:
            if target is None:
                continue
            out.append(
                {
                    "target": target,
                    "mode": "add",
                    "value": value,
                    "stack": (as_text(rule.get("type")) or "untyped").lower(),
                }
            )
    return out


def _condition_fields(doc: dict, system: dict) -> dict:
    return {
        "value": dig(system, "value", "isValued") is True,
        "modifiers": _condition_modifiers(doc),
    }


_FIELD_BUILDERS = {
    "item": _item_fields,
    "feat": _feat_fields,
    "action": _action_fields,
    "spell": _spell_fields,
    "class": _class_fields,
    "ancestry": _ancestry_fields,
    "heritage": _heritage_fields,
    "background": _background_fields,
    "condition": _condition_fields,
}
