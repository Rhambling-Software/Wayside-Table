"""D&D 5e map for the Foundry adapter (#553).

The mirror of ``foundry_maps.pf2e`` for the Foundry ``dnd5e`` system. Two
shapes of the same field are accepted throughout, because the dnd5e system
reworked its data model between major versions and self-hosters export from
whichever they run: ``system.attributes.ac.value`` and ``.flat``,
``system.attack.bonus`` and ``system.attackBonus``, damage parts as
``[formula, type]`` pairs (v3) and as objects (v4).

``level`` is filled from the challenge rating for creatures and left None
everywhere else: a 5e spell's level is a different axis from CR, and the
search filter in the spec (``level_min`` / ``level_max``) is one number.
"""

from __future__ import annotations

from typing import Any

from app.reference.adapters.foundry_maps.common import (
    SIZE_BY_CODE,
    as_float,
    as_int,
    as_text,
    dig,
    embedded_items,
    item_name,
    item_type,
    signed,
    string_list,
)

SYSTEM_KEY = "dnd5e"

KIND_BY_TYPE: dict[str, str] = {
    "npc": "creature",
    "character": "creature",
    "spell": "spell",
    "feat": "feat",
    "weapon": "item",
    "equipment": "item",
    "consumable": "item",
    "tool": "item",
    "loot": "item",
    "container": "item",
    "class": "class",
    "subclass": "class",
    "background": "background",
    "race": "other",
    "journal": "rule",
}

CONSUMED_SYSTEM_KEYS = frozenset({"description", "source"})

_SCHOOLS = {
    "abj": "abjuration",
    "con": "conjuration",
    "div": "divination",
    "enc": "enchantment",
    "evo": "evocation",
    "ill": "illusion",
    "nec": "necromancy",
    "trs": "transmutation",
}

_ACTIVATIONS = {
    "action": "action",
    "bonus": "bonus action",
    "reaction": "reaction",
    "legendary": "legendary action",
    "lair": "lair action",
    "special": "special",
}

# CR is stored as a number but read as a fraction below 1.
_CR_FRACTIONS = {0.125: "1/8", 0.25: "1/4", 0.5: "1/2"}


def kind_for(doc: dict) -> str:
    raw = as_text(doc.get("type"))
    if raw is None:
        return "other"
    return KIND_BY_TYPE.get(raw.lower(), "other")


def licence_block(doc: dict) -> dict | None:
    for key in ("source", "publication"):
        block = dig(doc, "system", key)
        if isinstance(block, dict):
            return block
    return None


def description_html(doc: dict, kind: str) -> str:
    system = doc.get("system") if isinstance(doc.get("system"), dict) else {}
    for path in (
        ("description", "value"),
        ("details", "biography", "value"),
        ("details", "description"),
    ):
        text = as_text(dig(system, *path))
        if text:
            return text
    return ""


def traits(doc: dict, kind: str) -> list[str]:
    system = doc.get("system") if isinstance(doc.get("system"), dict) else {}
    out: list[str] = []
    if kind == "creature":
        # The raw type, not the prettified one the stat envelope carries: a
        # trait is search-index text and should read as the source wrote it.
        out.extend(
            string_list(
                as_text(dig(system, "details", "type", "value"))
                or as_text(dig(system, "details", "type", "custom"))
            )
        )
        out.extend(string_list(dig(system, "details", "type", "subtype")))
    elif kind == "spell":
        school = (as_text(system.get("school")) or "").lower()
        out.extend(string_list(_SCHOOLS.get(school, school)))
    rarity = as_text(system.get("rarity"))
    if rarity:
        out.append(rarity)
    return [trait for index, trait in enumerate(out) if trait not in out[:index]]


def level(doc: dict, kind: str) -> float | None:
    if kind != "creature":
        return None
    return as_float(dig(doc, "system", "details", "cr"))


def stats_values(doc: dict, kind: str) -> dict | None:
    """Return values keyed by the dnd5e v1 schema, or None when there is no map."""
    if kind != "creature":
        return None
    system = doc.get("system") if isinstance(doc.get("system"), dict) else {}

    armor_class = dig(system, "attributes", "ac", "value")
    if armor_class is None:
        armor_class = dig(system, "attributes", "ac", "flat")

    values: dict[str, Any] = {
        "armor_class": as_int(armor_class),
        "hit_points": as_int(dig(system, "attributes", "hp", "max")),
        "speed": _speed_text(system),
        "challenge_rating": _cr_text(dig(system, "details", "cr")),
        "size": SIZE_BY_CODE.get(
            (as_text(dig(system, "traits", "size")) or "").lower()
        ),
        "creature_type": _creature_type(system),
    }
    for key, short in (
        ("strength", "str"),
        ("dexterity", "dex"),
        ("constitution", "con"),
        ("intelligence", "int"),
        ("wisdom", "wis"),
        ("charisma", "cha"),
    ):
        values[key] = as_int(dig(system, "abilities", short, "value"))

    values = {key: value for key, value in values.items() if value is not None}
    return values or None


def body_sections(doc: dict, kind: str) -> list[tuple[str, list[dict]]]:
    """Return ``[(heading, rows)]`` — the stat block, then the embedded items.

    The same two headings as the pf2e map, for the same reason: senses,
    languages, damage immunities and condition immunities have no schema field
    and would otherwise survive only in ``extra["system"]``, where nothing
    renders them.

    Saves and skills are the one place this map cannot match its pf2e
    counterpart. The 5e system stores *proficiency* (``proficient: 1``, or a
    skill's 0/1/2 multiplier), not the computed bonus, so printing "Dex +5"
    would mean deriving the proficiency bonus from the challenge rating and
    inventing a number the file does not contain. The rows therefore name the
    proficiencies and say that is what they are.
    """
    if kind != "creature":
        return []
    attacks: list[dict] = []
    features: list[dict] = []
    spells: list[dict] = []
    for item in embedded_items(doc):
        kind_of_item = item_type(item)
        if kind_of_item == "weapon":
            attacks.append(_attack_row(item))
        elif kind_of_item == "feat":
            features.append(_feature_row(item))
        elif kind_of_item == "spell":
            spells.append(_spell_row(item))
    return [
        ("Statistics", _statistics_rows(doc)),
        ("Defences", _defence_rows(doc)),
        ("Attacks", attacks),
        ("Features", features),
        ("Spells", spells),
    ]


def extra(doc: dict, kind: str) -> dict:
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

_ABILITY_NAMES = {
    "str": "Strength",
    "dex": "Dexterity",
    "con": "Constitution",
    "int": "Intelligence",
    "wis": "Wisdom",
    "cha": "Charisma",
}

_SKILL_NAMES = {
    "acr": "Acrobatics",
    "ani": "Animal Handling",
    "arc": "Arcana",
    "ath": "Athletics",
    "dec": "Deception",
    "his": "History",
    "ins": "Insight",
    "itm": "Intimidation",
    "inv": "Investigation",
    "med": "Medicine",
    "nat": "Nature",
    "prc": "Perception",
    "prf": "Performance",
    "per": "Persuasion",
    "rel": "Religion",
    "slt": "Sleight of Hand",
    "ste": "Stealth",
    "sur": "Survival",
}

_SENSE_KEYS = ("darkvision", "blindsight", "tremorsense", "truesight")

#: What the `bypasses` codes on a damage trait stand for.
_MATERIALS = {"ada": "adamantine", "mgc": "magical", "sil": "silvered"}


def _statistics_rows(doc: dict) -> list[dict]:
    system = doc.get("system") if isinstance(doc.get("system"), dict) else {}
    rows = [
        ("Save Proficiencies", _proficient_saves(system)),
        ("Skill Proficiencies", _proficient_skills(system)),
        ("Senses", _senses_text(system)),
        ("Languages", _trait_list_text(dig(system, "traits", "languages"))),
    ]
    return [{"name": name, "meta": text} for name, text in rows if text]


def _defence_rows(doc: dict) -> list[dict]:
    system = doc.get("system") if isinstance(doc.get("system"), dict) else {}
    rows = [
        ("Damage Immunities", _trait_list_text(dig(system, "traits", "di"))),
        ("Damage Resistances", _trait_list_text(dig(system, "traits", "dr"))),
        ("Damage Vulnerabilities", _trait_list_text(dig(system, "traits", "dv"))),
        ("Condition Immunities", _trait_list_text(dig(system, "traits", "ci"))),
    ]
    return [{"name": name, "meta": text} for name, text in rows if text]


def _proficient_saves(system: dict) -> str | None:
    abilities = system.get("abilities")
    if not isinstance(abilities, dict):
        return None
    names = [
        label
        for key, label in _ABILITY_NAMES.items()
        if as_int(dig(abilities, key, "proficient"))
    ]
    return ", ".join(names) or None


def _proficient_skills(system: dict) -> str | None:
    skills = system.get("skills")
    if not isinstance(skills, dict):
        return None
    labels: list[str] = []
    for key, entry in skills.items():
        value = as_int(entry.get("value")) if isinstance(entry, dict) else as_int(entry)
        if not value:
            continue
        label = _SKILL_NAMES.get(key.lower(), key.title())
        labels.append(f"{label} (expertise)" if value >= 2 else label)
    return ", ".join(sorted(labels)) or None


def _senses_text(system: dict) -> str | None:
    senses = dig(system, "attributes", "senses", default={})
    if isinstance(senses, str):
        return as_text(senses)
    if not isinstance(senses, dict):
        return None
    units = as_text(senses.get("units")) or "ft."
    parts = []
    for key in _SENSE_KEYS:
        distance = as_int(senses.get(key))
        if distance:
            parts.append(f"{key} {distance} {units}")
    special = as_text(senses.get("special"))
    if special:
        parts.append(special)
    return ", ".join(parts) or None


def _trait_list_text(block: Any) -> str | None:
    """``poison, cold (bypassed by adamantine); not from its own vanes``."""
    if not isinstance(block, dict):
        values = [value.replace("-", " ") for value in string_list(block)]
        return ", ".join(values) or None
    values = [value.replace("-", " ") for value in string_list(block.get("value"))]
    text = ", ".join(values)
    bypasses = [
        _MATERIALS.get(code.lower(), code.replace("-", " "))
        for code in string_list(block.get("bypasses"))
    ]
    if text and bypasses:
        text = f"{text} (bypassed by {', '.join(bypasses)})"
    custom = as_text(block.get("custom"))
    if custom:
        return f"{text}; {custom}" if text else custom
    return text or None


# ── Row builders ────────────────────────────────────────────────────────────


def _attack_row(item: dict) -> dict:
    bonus = dig(item, "system", "attack", "bonus")
    if bonus is None:
        bonus = dig(item, "system", "attackBonus")
    numeric = as_int(bonus)
    meta = signed(numeric) if numeric is not None else as_text(bonus)
    return {
        "name": item_name(item),
        "meta": meta,
        "detail": _damage_text(_damage_parts(item)),
        "html": as_text(dig(item, "system", "description", "value")) or "",
    }


def _damage_parts(item: dict) -> list:
    """A weapon's damage, from the shape of dnd5e v3 or of v4 and later.

    v3 lists it all in ``damage.parts``. v4 keeps the weapon's own damage in
    ``damage.base`` and what an attack adds in that attack's activity, which
    can also say that the weapon's own damage does not count.
    """
    damage = dig(item, "system", "damage", default={})
    damage = damage if isinstance(damage, dict) else {}
    if isinstance(damage.get("parts"), list) and damage["parts"]:
        return damage["parts"]
    activities = dig(item, "system", "activities", default={})
    if isinstance(activities, dict):
        activities = list(activities.values())
    attacks = [
        activity["damage"]
        for activity in activities or []
        if isinstance(activity, dict)
        and activity.get("type") == "attack"
        and isinstance(activity.get("damage"), dict)
    ]
    # One line per weapon: a second attack is usually the same one thrown.
    first = attacks[0] if attacks else {}
    base = damage.get("base")
    parts = [base] if base and first.get("includeBase") is not False else []
    extra = first.get("parts")
    return parts + (extra if isinstance(extra, list) else [])


def _damage_text(parts: Any) -> str | None:
    if not isinstance(parts, list):
        return None
    rendered: list[str] = []
    for part in parts:
        if isinstance(part, (list, tuple)) and part:
            formula = as_text(part[0])
            damage_type = as_text(part[1]) if len(part) > 1 else None
        elif isinstance(part, dict):
            formula = _v4_formula(part)
            types = string_list(part.get("types")) or string_list(part.get("type"))
            damage_type = types[0] if types else None
        else:
            continue
        if not formula:
            continue
        rendered.append(f"{formula} {damage_type}".strip())
    if not rendered:
        return None
    return "damage " + " plus ".join(rendered)


def _v4_formula(part: dict) -> str | None:
    """Rebuild ``2d6 + 4`` from the dnd5e v4 damage object."""
    if dig(part, "custom", "enabled"):
        return as_text(dig(part, "custom", "formula"))
    number = as_int(part.get("number"))
    denomination = as_int(part.get("denomination"))
    bonus = as_text(part.get("bonus"))
    if number is None or denomination is None:
        return as_text(part.get("formula")) or bonus
    formula = f"{number}d{denomination}"
    if bonus:
        formula = f"{formula} + {bonus}"
    return formula


def _feature_row(item: dict) -> dict:
    activation = (as_text(dig(item, "system", "activation", "type")) or "").lower()
    label = _ACTIVATIONS.get(activation)
    return {
        "name": item_name(item),
        "meta": f"({label})" if label else None,
        "detail": None,
        "html": as_text(dig(item, "system", "description", "value")) or "",
    }


def _spell_row(item: dict) -> dict:
    spell_level = as_int(dig(item, "system", "level"))
    if spell_level == 0:
        meta = "(cantrip)"
    elif spell_level is None:
        meta = None
    else:
        meta = f"(level {spell_level})"
    return {"name": item_name(item), "meta": meta, "detail": None, "html": ""}


def _creature_type(system: dict) -> str | None:
    """``system.details.type.value``, honouring the "custom" escape hatch."""
    value = as_text(dig(system, "details", "type", "value"))
    if value is None or value.lower() == "custom":
        value = as_text(dig(system, "details", "type", "custom")) or value
    if value is None:
        return None
    return value if any(char.isupper() for char in value) else value.title()


def _cr_text(value: Any) -> str | None:
    """CR as the string a 5e stat block prints: ``1/4``, ``0``, ``12``."""
    number = as_float(value)
    if number is None:
        return as_text(value)
    fraction = _CR_FRACTIONS.get(number)
    if fraction:
        return fraction
    return str(int(number)) if number.is_integer() else str(number)


def _speed_text(system: dict) -> str | None:
    """``30 ft., fly 60 ft.`` from ``attributes.movement``."""
    movement = dig(system, "attributes", "movement", default={})
    if not isinstance(movement, dict):
        return None
    units = as_text(movement.get("units")) or "ft."
    if units == "ft":
        units = "ft."
    # dnd5e 6.x keeps the speeds under ``movement.speeds`` (formula strings);
    # earlier versions, and the 2014 packs' sources, have them on ``movement``
    # itself (#1399: a creature sent to a 6.x world reads back with its speed).
    speeds = movement.get("speeds")
    modes = speeds if isinstance(speeds, dict) and speeds else movement
    parts: list[str] = []
    walk = as_int(modes.get("walk"))
    if walk:
        parts.append(f"{walk} {units}")
    for mode in sorted(modes):
        if mode in ("walk", "units", "hover", "speeds", "special"):
            continue
        value = as_int(modes.get(mode))
        if not value:
            continue
        parts.append(f"{mode} {value} {units}")
    if not parts:
        return None
    if movement.get("hover") is True:
        parts.append("hover")
    return ", ".join(parts)
