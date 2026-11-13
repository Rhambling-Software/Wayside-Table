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
    #: ``img`` is a link the service signed itself (#150), so the adapter does
    #: not run it through ``safe_img`` (which takes ``https:`` only, and a dev
    #: install's own address may be ``http:``).
    own_img: bool = False
    foundry_system: dict[str, Any] | None = None
    compendium: dict[str, str] | None = None
    #: A reference creature's strikes and spells are not kept on import.
    lacks_attacks: bool = False


@dataclass(frozen=True)
class MemberField:
    """One value the module reads off each player character: ``path`` is
    evaluated on the Actor document with ``foundry.utils.getProperty``."""

    key: str
    path: str


@dataclass
class MemberSummary:
    """What Members shows under a linked character (#7). A part the actor did
    not have is None."""

    level: int | None = None
    class_name: str | None = None
    ancestry: str | None = None
    heritage: str | None = None
    hp: tuple[int, int] | None = None
    ac: int | None = None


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

    # Optional (docs/design/foundry-members.md): an adapter without these two
    # methods means no Foundry line in Members and no Refresh.

    def member_fields(self) -> list[MemberField]:
        """The values to read off each player character."""
        ...

    def actor_to_member(self, values: dict[str, Any]) -> MemberSummary | None:
        """A summary from the values the module sent, tolerant of anything
        missing or of the wrong type; None when nothing usable is there."""
        ...
