"""Coercion helpers shared by the Foundry system maps (#553).

Foundry documents are hand-edited JSON as often as they are machine-written,
so a field that is an ``int`` in one pack is a ``"12"`` or a ``12.0`` in the
next. Every value that reaches a Wayside Table stat envelope goes through one of
these, because ``game_system_service.validate_stats_values`` type-checks
strictly: an ``int`` field holding ``"12"`` fails validation and costs the
whole record its stats.

Nothing here raises. A value that cannot be read is ``None``, and the caller
drops the key — partial stats are allowed by the schema, invented ones are not.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any

# Foundry's size codes (both the pf2e and dnd5e systems use these) mapped onto
# the `size` enum in app/game_systems/*/schema_v1.json. Long spellings are
# accepted too because hand-written packs use them.
SIZE_BY_CODE: dict[str, str] = {
    "tiny": "Tiny",
    "sm": "Small",
    "small": "Small",
    "med": "Medium",
    "medium": "Medium",
    "lg": "Large",
    "large": "Large",
    "huge": "Huge",
    "grg": "Gargantuan",
    "gargantuan": "Gargantuan",
}


def dig(source: Any, *keys: str, default: Any = None) -> Any:
    """Walk nested dicts, returning *default* the moment the path breaks."""
    current = source
    for key in keys:
        if not isinstance(current, dict):
            return default
        current = current.get(key)
    return default if current is None else current


def as_int(value: Any) -> int | None:
    """Return *value* as an int, or None when it is not integral.

    Rounds nothing: a non-integral number is dropped rather than silently
    turned into a different number.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        text = value.strip().lstrip("+")
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            pass
        number = as_float(text)
        if number is None:
            return None
        return int(number) if number.is_integer() else None
    return None


def as_float(value: Any) -> float | None:
    """Return *value* as a float, accepting fractions like ``"1/4"`` (5e CR)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip().lstrip("+")
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            pass
        try:
            return float(Fraction(text))
        except (ValueError, ZeroDivisionError):
            return None
    return None


def as_text(value: Any) -> str | None:
    """Return a non-empty stripped string, or None."""
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return None


def string_list(value: Any) -> list[str]:
    """Return the non-empty strings in *value*, de-duplicated, order kept."""
    if isinstance(value, str):
        candidates: list[Any] = [value]
    elif isinstance(value, (list, tuple, set)):
        candidates = list(value)
    elif isinstance(value, dict):
        # pf2e occasionally stores trait collections as {index: trait}.
        candidates = list(value.values())
    else:
        return []
    out: list[str] = []
    for candidate in candidates:
        text = as_text(candidate)
        if text and text not in out:
            out.append(text)
    return out


def embedded_items(doc: Any) -> list[dict]:
    """Return the embedded ``items[]`` documents of an actor, if any."""
    items = doc.get("items") if isinstance(doc, dict) else None
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def item_type(item: dict) -> str:
    return (as_text(item.get("type")) or "").lower()


def item_name(item: dict) -> str:
    return as_text(item.get("name")) or "Unnamed"


def signed(value: int | None) -> str | None:
    """Format an attack bonus as ``+7`` / ``-1``."""
    if value is None:
        return None
    return f"{value:+d}"
