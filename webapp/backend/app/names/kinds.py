"""Which styles each kind of wiki page offers (D331, #1257)."""

from app.names.catalog import STYLE_ROWS

_HUMANS = ["hearth", "sun", "north"]
_PEOPLE = [row[0] for row in STYLE_ROWS if row[2] == "person" and row[0] != "deity"]

#: The peoples a game system names first, after the humans.
_FIRST_BY_SYSTEM = {
    "pf2e": ["kobold", "leshy", "catfolk", "ratfolk", "kitsune", "tengu"],
    "dnd5e": ["dragonborn", "tiefling"],
}

_FIXED: dict[str, list[str]] = {
    "settlement": ["village", "towns", "city", "street", "temple"],
    "geography": ["forest", "mountain", "cave", "water", "coast", "wild"],
    "country": ["realm"],
    "organization": ["guild", "company", "order", "house"],
    "business": ["company", "tavern", "lodging"],
    "artifact": ["item", "boat", "merchant", "warship"],
    "creature": ["animal"],
    "historical_event": ["battle", "festival"],
    "document": ["book"],
    "concept": [],
    "quest": [],
}
_PEOPLE_KINDS = {"npc", "player_character", "deity"}


def people_styles(system_key: str | None) -> list[str]:
    """Every people's style: humans, the system's own peoples, then the rest."""
    first = _HUMANS + _FIRST_BY_SYSTEM.get(system_key or "", [])
    return first + [s for s in _PEOPLE if s not in first]


def styles_for_kind(kind: str, system_key: str | None = None) -> list[str] | None:
    """The style ids a kind offers, in order; ``None`` for an unknown kind."""
    if kind in _PEOPLE_KINDS:
        people = people_styles(system_key)
        return ["deity"] + people if kind == "deity" else people
    return list(_FIXED[kind]) if kind in _FIXED else None
