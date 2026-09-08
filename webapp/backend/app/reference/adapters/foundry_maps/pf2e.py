"""Pathfinder 2e map for the Foundry adapter (#553).

Reads the shapes the Foundry ``pf2e`` system stores its documents in and
projects them onto the Quest Board record: ``kind`` from the document type,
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

SYSTEM_KEY = "pf2e"

# Foundry pf2e document type -> Quest Board kind. Types absent here fall to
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
}

# system.* keys consumed into other fields of the record, so `extra["system"]`
# does not carry a second copy. Everything else is kept for export.
CONSUMED_SYSTEM_KEYS = frozenset({"description", "publication"})

_ACTION_COUNT_WORDS = {1: "one action", 2: "two actions", 3: "three actions"}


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
    """Return ``[(heading, rows)]`` for the actor's embedded items."""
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
    return [("Strikes", strikes), ("Abilities", abilities), ("Spells", spells)]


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
