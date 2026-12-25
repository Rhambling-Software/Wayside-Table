"""The shape every game system's Foundry adapter shares (#7, #151).

Contract: ``docs/design/foundry-push.md`` ("Adapters"). An adapter is pure: it
turns an :class:`NpcSource` into the document a Foundry world can create, and
touches no database, network or Redis. The service fills the source from any of
Wayside Table's three kinds of thing and adds the link flag; the adapter only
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
    #: Wiki links the world can open, per reader (D365): ``public_links`` for
    #: what players read, ``gm_links`` for the GM-only text.
    public_links: dict[str, tuple[str, str]] = field(default_factory=dict)
    gm_links: dict[str, tuple[str, str]] = field(default_factory=dict)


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
    #: Honey Heist's two stats (#1528).
    bear: int | None = None
    criminal: int | None = None


@dataclass(frozen=True)
class PlayField:
    """One value the module reads off each chat message: ``path`` is evaluated
    on the ChatMessage document with ``foundry.utils.getProperty``."""

    key: str
    path: str


@dataclass
class PlayEvent:
    """What an adapter made of one chat message (#1382): the kind, the line a
    person reads (at most 300 characters; the service cuts it), and the compact
    facts. ``data`` holds only the keys that apply: ``total``, ``d20``,
    ``outcome``, ``target``, ``damage_type``, ``text``."""

    kind: str
    summary: str
    data: dict[str, Any] = field(default_factory=dict)


def _first_roll(raw: dict[str, Any]) -> dict[str, Any]:
    rolls = raw.get("rolls")
    if isinstance(rolls, list) and rolls and isinstance(rolls[0], dict):
        return rolls[0]
    return {}


def roll_facts(raw: dict[str, Any]) -> dict[str, Any]:
    """``total`` and ``d20`` from the first roll of a validated event, only the
    parts that are there. Shared by every reading."""
    first = _first_roll(raw)
    out: dict[str, Any] = {}
    total = first.get("total")
    if isinstance(total, (int, float)) and not isinstance(total, bool):
        out["total"] = total
    d20 = first.get("d20")
    if isinstance(d20, list) and d20:
        out["d20"] = [n for n in d20 if isinstance(n, (int, float))]
    return out


def fmt_num(value: Any) -> str:
    """A roll's number as a person writes it: 24, not 24.0."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def generic_play_event(raw: dict[str, Any]) -> PlayEvent | None:
    """The reading for a system with no adapter, and what an adapter falls back
    on for a message it does not recognise: a chat message with a roll is a
    ``roll`` with its total; one without is a ``chat`` of its text. A message
    with neither (an empty card) is None."""
    who = str(raw.get("actor") or raw.get("user") or "").strip() or "Someone"
    facts = roll_facts(raw)
    flavor = str(raw.get("flavor") or "").strip()
    if "total" in facts:
        total = facts["total"]
        line = f"{who} rolled {fmt_num(total)}"
        if flavor:
            line += f" ({flavor})"
        return PlayEvent("roll", line, facts)
    text = str(raw.get("text") or flavor).strip()
    if not text:
        return None
    return PlayEvent("chat", f"{who}: {text}", {"text": text})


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

    # Optional (docs/design/foundry-play-record.md): an adapter without these
    # two methods gets the generic reading.

    def play_fields(self) -> list[PlayField]:
        """The chat message paths to read, for ``play_event``."""
        ...

    def play_event(self, raw: dict[str, Any]) -> PlayEvent | None:
        """The event for one validated chat message, or None when this adapter
        does not recognise it (the generic reading is used then). Tolerant of
        anything missing or of the wrong type."""
        ...

    def is_system_message(self, raw: dict[str, Any]) -> bool:
        """Optional. True when the message was written by the game system, not
        a person (pf2e's "X takes 4 damage."), judged from the marker paths
        ``play_fields`` declared. Such a message is never stored as ``chat``.
        An adapter without it has no markers."""
        ...
