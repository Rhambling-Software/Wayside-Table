"""The Foundry adapters, keyed by the campaign's one game system (#7, #151).

The campaign's adapter is ``campaigns.game_system_id`` to ``game_systems.key``:
one identity, no Foundry-only system field. No adapter means Send to Foundry is
not offered (D36).
"""

from __future__ import annotations

from app.foundry.adapters.base import (
    ActorDoc,
    FoundryAdapter,
    MemberField,
    MemberSummary,
    NpcSource,
    PlayEvent,
    PlayField,
    fmt_num,
    generic_play_event,
)
from app.foundry.adapters.dnd5e import Dnd5eAdapter
from app.foundry.adapters.generic import GenericAdapter
from app.foundry.adapters.honeyheist import HoneyHeistAdapter
from app.foundry.adapters.pf2e import Pf2eAdapter

REGISTRY: dict[str, FoundryAdapter] = {
    "dnd5e": Dnd5eAdapter(),
    "honeyheist": HoneyHeistAdapter(),
    "pf2e": Pf2eAdapter(),
}


GENERIC = GenericAdapter()


def adapter_for(system_key: str | None) -> FoundryAdapter | None:
    """The named adapter, else the generic fallback (#10, D357). None only when
    the campaign has no game system at all."""
    if not system_key:
        return None
    return REGISTRY.get(system_key, GENERIC)


def foundry_system_id(system_key: str | None) -> str | None:
    """The Foundry system id a campaign's game system runs as: the adapter's
    own when it says so (Honey Heist is ``honey-heist``), else the key."""
    adapter = REGISTRY.get(system_key or "")
    return getattr(adapter, "foundry_system_id", None) or system_key


__all__ = [
    "ActorDoc",
    "FoundryAdapter",
    "MemberField",
    "MemberSummary",
    "NpcSource",
    "GENERIC",
    "GenericAdapter",
    "Dnd5eAdapter",
    "HoneyHeistAdapter",
    "foundry_system_id",
    "PlayEvent",
    "PlayField",
    "fmt_num",
    "generic_play_event",
    "REGISTRY",
    "adapter_for",
]
