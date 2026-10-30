"""The order and names of the kinds when browsing the rules (#1240).

One order for every system, so the list does not move when a table switches
system; only a label differs where the system calls a thing by another name
(a 5e ancestry is a species).
"""

from __future__ import annotations

KIND_ORDER = (
    "spell",
    "creature",
    "feat",
    "item",
    "action",
    "condition",
    "ancestry",
    "heritage",
    "background",
    "class",
    "hazard",
    "rule",
    "other",
)

KIND_LABELS = {
    "spell": "Spells",
    "creature": "Creatures",
    "feat": "Feats",
    "item": "Equipment",
    "action": "Actions",
    "condition": "Conditions",
    "ancestry": "Ancestries",
    "heritage": "Heritages",
    "background": "Backgrounds",
    "class": "Classes",
    "hazard": "Hazards",
    "rule": "Rules",
    "other": "Other",
}

SYSTEM_LABELS = {"dnd5e": {"ancestry": "Species"}}


def kind_label(system_key: str, kind: str) -> str:
    override = SYSTEM_LABELS.get((system_key or "").strip().lower(), {}).get(kind)
    return override or KIND_LABELS.get(kind) or kind.replace("-", " ").capitalize()


def kind_sort_key(kind: str) -> tuple[int, str]:
    """Known kinds in display order, then any other kind A-Z."""
    if kind in KIND_ORDER:
        return KIND_ORDER.index(kind), kind
    return len(KIND_ORDER), kind
