"""The adapter registry (#553).

Adding a format is two lines: import the module and ``register()`` its adapter
instance. Detection order is declared separately in ``DETECT_ORDER`` so it does
not depend on import order — a later lane that appends its registration at the
bottom of this file cannot accidentally change which adapter claims a file.

``detect`` asks each registered adapter, in ``DETECT_ORDER``, whether a file
looks like its format; the first yes wins. ``sniff`` is contractually cheap and
never raises, so a broken adapter cannot take the whole registry down — but a
raising one is caught here anyway and treated as "not mine", because a format
lane's bug should not stop the four other formats from importing.
"""

from __future__ import annotations

from app.reference.adapters import fivetools
from app.reference.adapters import foundry
from app.reference.adapters import open5e
from app.reference.adapters import orcbrew
from app.reference.adapters import questboard
from app.reference.adapters.base import (
    Adapter,
    AdapterError,
    KINDS,
    Licence,
    NormalizedRecord,
    PackMeta,
)

__all__ = [
    "ADAPTERS",
    "Adapter",
    "AdapterError",
    "DETECT_ORDER",
    "KINDS",
    "Licence",
    "NormalizedRecord",
    "PackMeta",
    "detect",
    "get_adapter",
    "list_formats",
    "register",
]

#: The order ``detect`` asks in. Formats not yet implemented are listed anyway:
#: the tuple is the spec's order (#553 §2), and an entry with no registered
#: adapter is simply skipped.
DETECT_ORDER: tuple[str, ...] = (
    "questboard",
    "foundry",
    "fivetools",
    "orcbrew",
    "open5e",
)

ADAPTERS: dict[str, Adapter] = {}


def register(adapter: Adapter) -> Adapter:
    """Add *adapter* to the registry, keyed by its ``format_id``."""
    ADAPTERS[adapter.format_id] = adapter
    return adapter


def get_adapter(format_id: str | None) -> Adapter | None:
    """Return the adapter for *format_id*, or None if there is no such format."""
    if not format_id:
        return None
    return ADAPTERS.get(format_id)


def detect(filename: str, head: bytes) -> Adapter | None:
    """Return the first adapter in ``DETECT_ORDER`` that claims this file."""
    for format_id in DETECT_ORDER:
        adapter = ADAPTERS.get(format_id)
        if adapter is None:
            continue
        try:
            if adapter.sniff(filename, head):
                return adapter
        except Exception:  # pragma: no cover - sniff is contractually safe
            continue
    return None


def list_formats() -> list[dict]:
    """Return ``[{"id", "name", "extensions"}]`` for the registered adapters."""
    formats = []
    for format_id in DETECT_ORDER:
        adapter = ADAPTERS.get(format_id)
        if adapter is None:
            continue
        formats.append(
            {
                "id": adapter.format_id,
                "name": adapter.display_name,
                "extensions": list(adapter.extensions),
            }
        )
    return formats


# ── Registrations ────────────────────────────────────────────────────────────
# One line per format, in DETECT_ORDER so the file reads the way detection
# runs. The order here does not actually decide anything — `detect` and
# `list_formats` both walk DETECT_ORDER — which is what lets a lane add its
# line without reasoning about the lines around it.
register(questboard.adapter)
register(foundry.adapter)
register(fivetools.adapter)
register(orcbrew.adapter)
register(open5e.adapter)
