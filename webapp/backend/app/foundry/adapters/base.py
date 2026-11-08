"""The shape every game system's Foundry adapter shares (#7, #151).

Contract: ``docs/design/foundry-push.md`` ("Adapters"). An adapter is pure: it
turns an :class:`NpcSource` into the document a Foundry world can create, and
touches no database, network or Redis. The service fills the source from any of
Quest Board's three kinds of thing and adds the link flag; the adapter only
knows its own system's actor.

Later slices add ``member_to_actor``, ``journal_entry`` and ``item`` to the
adapters that support them. An adapter that lacks a method does not support it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

#: A document the module can hand to Foundry: ``{name, type, img?, system}``.
ActorDoc = dict[str, Any]


@dataclass
class NpcSource:
    """One NPC as the service read it, whichever table it came from.

    A field a source does not have is empty. ``values`` is keyed by the pf2e
    ``schema_v1`` keys; ``sidebar`` is a list of ``{label, value, visibility}``
    rows (visibility ``public`` or ``gm``; player-private rows never get here).
    ``foundry_system`` is a reference entry's ``extra.system``, and
    ``compendium`` is ``{"pack": ..., "id": ...}`` when the world may already
    hold the creature.
    """

    name: str = ""
    pronouns: str = ""
    occupation: str = ""
    want: str = ""
    secret: str = ""
    voice_cue: str = ""
    summary_md: str = ""
    body_md: str = ""
    gm_notes_md: str = ""
    values: dict[str, Any] = field(default_factory=dict)
    sidebar: list[dict[str, Any]] = field(default_factory=list)
    img: str | None = None
    foundry_system: dict[str, Any] | None = None
    compendium: dict[str, str] | None = None
    #: A reference creature's strikes and spells are not kept on import.
    lacks_attacks: bool = False


class FoundryAdapter(Protocol):
    system_key: str  # game_systems.key, e.g. "pf2e"

    def npc_actor(self, source: NpcSource) -> ActorDoc | None:
        """The actor for *source*, or None when this system cannot take it."""
        ...

    def compendium_ref(self, source_ref: dict, extra: dict) -> dict[str, str] | None:
        """Where a world might already hold a rules-library creature, as
        ``{"pack": "<system>.<pack>", "id": "<_id>"}``, or None. The one place
        a different answer to the owner's FV3 would change."""
        ...
