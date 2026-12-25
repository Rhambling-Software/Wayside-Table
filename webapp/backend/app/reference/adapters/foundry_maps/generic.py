"""Fallback map for Foundry documents from an unrecognised system (#553).

Foundry has hundreds of game systems and Wayside Table has stat schemas for two.
The rest still import: this map takes the fields every Foundry document shares
— name, type, a description somewhere under ``system`` — and keeps the whole
``system`` block in ``extra`` so nothing is lost and an export can round-trip
it. ``stats`` is always None: there is no schema to key values by, and a
guessed envelope would fail ``validate_stats_values`` anyway.

``CONSUMED_SYSTEM_KEYS`` is deliberately empty. The pf2e and dnd5e maps drop
the sub-blocks they fully consumed to avoid storing the description twice;
here we understood nothing, so the copy in ``extra`` is the authoritative one.
"""

from __future__ import annotations

from typing import Any

from app.reference.adapters.foundry_maps.common import as_text, dig, string_list

SYSTEM_KEY: str | None = None

# A union of the type names systems tend to agree on. Anything else is "other".
KIND_BY_TYPE: dict[str, str] = {
    "npc": "creature",
    "character": "creature",
    "creature": "creature",
    "monster": "creature",
    "actor": "creature",
    "hazard": "hazard",
    "spell": "spell",
    "power": "spell",
    "condition": "condition",
    "effect": "condition",
    "action": "action",
    "feat": "feat",
    "feature": "feat",
    "item": "item",
    "weapon": "item",
    "armor": "item",
    "equipment": "item",
    "consumable": "item",
    "gear": "item",
    "loot": "item",
    "treasure": "item",
    "container": "item",
    "class": "class",
    "background": "background",
    "journal": "rule",
    "rule": "rule",
}

CONSUMED_SYSTEM_KEYS: frozenset[str] = frozenset()


def kind_for(doc: dict) -> str:
    raw = as_text(doc.get("type"))
    if raw is None:
        return "other"
    return KIND_BY_TYPE.get(raw.lower(), "other")


def licence_block(doc: dict) -> dict | None:
    # Both places the pf2e system uses (items at the top of `system`, actors
    # under `details`) are checked here too: a document whose system we failed
    # to recognise may still declare a licence, and losing it is worse than
    # looking in one extra place.
    for path in (("publication",), ("details", "publication"), ("source",)):
        block = dig(doc, "system", *path)
        if isinstance(block, dict):
            return block
    return None


def description_html(doc: dict, kind: str) -> str:
    system = doc.get("system") if isinstance(doc.get("system"), dict) else {}
    for path in (
        ("description", "value"),
        ("description",),
        ("details", "description"),
        ("details", "publicNotes"),
        ("details", "biography", "value"),
        ("details", "biography"),
    ):
        text = as_text(dig(system, *path))
        if text:
            return text
    return ""


def traits(doc: dict, kind: str) -> list[str]:
    return string_list(dig(doc, "system", "traits", "value"))


def level(doc: dict, kind: str) -> float | None:
    return None


def stats_values(doc: dict, kind: str) -> dict | None:
    return None


def body_sections(doc: dict, kind: str) -> list[tuple[str, list[dict]]]:
    return []


def extra(doc: dict, kind: str) -> dict:
    system = doc.get("system") if isinstance(doc.get("system"), dict) else {}
    out: dict[str, Any] = {
        "foundry_type": as_text(doc.get("type")),
        "system": dict(system),
    }
    publication = licence_block(doc)
    if publication is not None:
        out["publication"] = publication
    return out
