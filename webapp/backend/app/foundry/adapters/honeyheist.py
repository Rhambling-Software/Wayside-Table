"""The Honey Heist adapter: an actor for the ``honey-heist`` Foundry system
(#1528, D357).

Design: ``docs/design/foundry-honeyheist.md``. The system has one actor type,
``character``, and no NPC type, so an NPC is a ``character`` actor. The creature
sheet has no numbers of its own ("No numbers" is its reminder), so an NPC
carries only what the generic adapter sends (name, portrait, a GM-only
journal), plus Bear and Criminal when a source has a Bear.
"""

from __future__ import annotations

from typing import Any

from app.foundry.adapters.base import (
    ActorDoc,
    MemberField,
    MemberSummary,
    NpcSource,
)
from app.foundry.adapters.generic import GenericAdapter
from app.foundry.adapters.honeyheist_character import (
    FOUNDRY_SYSTEM_ID,
    STAT_TOTAL,
    SYSTEM_KEY,
)
from app.foundry.adapters.pf2e import _whole

MEMBER_FIELDS: tuple[MemberField, ...] = (
    MemberField("bear", "system.stats.bear"),
    MemberField("criminal", "system.stats.criminal"),
)


class HoneyHeistAdapter(GenericAdapter):
    system_key = SYSTEM_KEY
    #: The world must run this system. Unlike dnd5e there is no generic
    #: fallback: ``foundry_push.readiness`` reports a mismatch, as for pf2e.
    foundry_system_id = FOUNDRY_SYSTEM_ID

    def npc_actor(self, source: NpcSource) -> ActorDoc | None:
        doc = super().npc_actor(source)
        if doc is None:
            return None
        # No NPC type in this system: the module makes it only where the world
        # has no ``npc`` type.
        doc["type"] = "character"
        bear = _whole((source.values or {}).get("bear"))
        if bear is not None and 0 <= bear <= STAT_TOTAL:
            doc["system"] = {"stats": {"bear": bear, "criminal": STAT_TOTAL - bear}}
        return doc

    # -- members ---------------------------------------------------------------

    def member_fields(self) -> list[MemberField]:
        return list(MEMBER_FIELDS)

    def actor_to_member(self, values: dict[str, Any]) -> MemberSummary | None:
        if not isinstance(values, dict):
            return None
        summary = MemberSummary()
        for key in ("bear", "criminal"):
            n = _whole(values.get(key))
            if n is not None and 0 <= n <= STAT_TOTAL:
                setattr(summary, key, n)
        if summary.bear is None and summary.criminal is None:
            return None
        return summary
