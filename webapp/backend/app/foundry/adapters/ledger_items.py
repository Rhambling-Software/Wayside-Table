"""Coins and carried items, read from a Foundry character (#1464, D373/D374).

The character maps (``pf2e_character``, ``dnd5e_character``) keep the *build*;
this keeps what the party ledger follows: the coins a character holds and the
items they carry, read from the same ``character_build`` report. Both are left
out of the build projection, so a purchase in Foundry never reads as "Foundry's
build differs".

An item Wayside Table put on an actor *for the ledger* carries
``flags.quest-board.loot`` (the loot entry's id). Only those items are ever
removed by Wayside Table; everything else in Foundry is Foundry's (D374).

Coins are counted in copper pieces. One gold piece is 100 copper in both
systems; dnd5e also has electrum (50).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

LOOT_FLAG = "flags.quest-board.loot"
ROW_FLAG = "flags.quest-board.row"

#: Copper pieces per coin, per system.
COIN_RATES: dict[str, dict[str, int]] = {
    "pf2e": {"pp": 1000, "gp": 100, "sp": 10, "cp": 1},
    "dnd5e": {"pp": 1000, "gp": 100, "ep": 50, "sp": 10, "cp": 1},
}

#: pf2e keeps coins as treasure items; their slug says which coin.
PF2E_COIN_SLUGS = {
    "platinum-pieces": "pp",
    "gold-pieces": "gp",
    "silver-pieces": "sp",
    "copper-pieces": "cp",
}

#: The item types a carried item may be, per system (no class features, no
#: spells): what a "Suggested update" is ever about.
CARRIED_TYPES: dict[str, tuple[str, ...]] = {
    "pf2e": (
        "weapon",
        "armor",
        "shield",
        "equipment",
        "backpack",
        "treasure",
        "consumable",
        "ammo",
    ),
    "dnd5e": ("weapon", "equipment", "tool", "loot", "container", "consumable"),
}

#: An item Foundry's compendium doesn't have is made as this, per system.
FALLBACK_TYPE = {"pf2e": "equipment", "dnd5e": "loot"}

#: Where the module looks a ledger item up by name, per system and edition.
LOOT_PACKS: dict[str, dict[str, list[str]]] = {
    "pf2e": {"": ["pf2e.equipment-srd"]},
    "dnd5e": {
        "2024": ["dnd5e.equipment24", "dnd5e.items"],
        "2014": ["dnd5e.items", "dnd5e.equipment24"],
    },
}

NAME_MAX = 200
MAX_ITEMS = 200
_ID = re.compile(r"^[A-Za-z0-9]{1,64}$")


def _get(obj: Any, path: str) -> Any:
    for key in path.split("."):
        if not isinstance(obj, Mapping):
            return None
        obj = obj.get(key)
    return obj


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def loot_flag(item: Mapping[str, Any]) -> str | None:
    value = _get(item, LOOT_FLAG)
    return value if isinstance(value, str) and 0 < len(value) <= 64 else None


def is_ledger_item(item: Any) -> bool:
    """An item Wayside Table put on the actor for the ledger: never a build row."""
    return isinstance(item, Mapping) and loot_flag(item) is not None


def _items(actor: Mapping[str, Any]) -> list[dict]:
    raw = actor.get("items")
    return [i for i in raw if isinstance(i, dict)] if isinstance(raw, list) else []


def coins_of(system: str, actor: Mapping[str, Any]) -> dict[str, int] | None:
    """The character's coins, ``{"gp": 12, ...}``, or None when the report
    doesn't carry them (an older module, or a read that left them out)."""
    rates = COIN_RATES.get(system)
    if rates is None or not isinstance(actor, Mapping):
        return None
    if system == "dnd5e":
        currency = _get(actor, "system.currency")
        if not isinstance(currency, Mapping):
            return None
        out = {}
        for denom in rates:
            n = _int(currency.get(denom))
            out[denom] = n if n is not None and n >= 0 else 0
        return out
    # pf2e: the coin treasure items; a character with none has no coins.
    if not isinstance(actor.get("items"), list):
        return None
    out = dict.fromkeys(rates, 0)
    for item in _items(actor):
        if item.get("type") != "treasure" or _get(item, "system.category") != "coin":
            continue
        denom = PF2E_COIN_SLUGS.get(str(_get(item, "system.slug") or ""))
        qty = _int(_get(item, "system.quantity"))
        if denom and qty is not None and qty > 0:
            out[denom] += qty
    return out


def value_cp(system: str, coins: Mapping[str, Any] | None) -> int:
    rates = COIN_RATES.get(system) or {}
    total = 0
    for denom, n in (coins or {}).items():
        if denom in rates and isinstance(n, int) and not isinstance(n, bool):
            total += n * rates[denom]
    return total


def split_cp(system: str, cp: int, prefer: str = "gp") -> dict[str, int]:
    """A signed amount in copper as coins: as much as possible in *prefer*,
    the rest in smaller coins. ``-1250`` in gp → ``{"gp": -12, "sp": -5}``."""
    rates = COIN_RATES.get(system) or COIN_RATES["pf2e"]
    if prefer not in rates:
        prefer = "gp"
    sign = -1 if cp < 0 else 1
    left = abs(cp)
    out: dict[str, int] = {}
    for denom, rate in sorted(rates.items(), key=lambda kv: -kv[1]):
        if rate > rates[prefer] or denom == "ep":
            continue  # never make change upwards, and never in electrum
        n, left = divmod(left, rate)
        if n:
            out[denom] = sign * n
    return out


def carried_of(system: str, actor: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    """What the character carries, for the ledger: ``[{id, name, qty, loot,
    row}]`` (coins left out). None when the report carries no items."""
    if not isinstance(actor, Mapping) or not isinstance(actor.get("items"), list):
        return None
    types = CARRIED_TYPES.get(system, ())
    out: list[dict[str, Any]] = []
    for item in _items(actor):
        if item.get("type") not in types:
            continue
        if system == "pf2e" and _get(item, "system.category") == "coin":
            continue
        item_id = item.get("_id")
        name = item.get("name")
        if not (isinstance(item_id, str) and _ID.match(item_id)):
            continue
        if not isinstance(name, str) or not name.strip():
            continue
        qty = _int(_get(item, "system.quantity"))
        row = _get(item, ROW_FLAG)
        out.append(
            {
                "id": item_id,
                "name": " ".join(name.split())[:NAME_MAX],
                "qty": qty if qty is not None and qty > 0 else 1,
                "loot": loot_flag(item),
                "row": isinstance(row, str) and bool(row),
            }
        )
        if len(out) >= MAX_ITEMS:
            break
    return out
