"""Who can see a thing: one audience definition, checked in one place (#593).

Lane 7's discussions are the first user; lane 8 (GM blocks, visibility blocks,
map markers, reveals, handouts) and lane 11 (sheet fields, D77) reuse this
module rather than writing their own rule. **Nothing else in the app decides
who is inside an audience.**

The model (#593, 2026-09-15): the GMs, plus any mix of everyone, the party,
chosen players and chosen characters. The picker's five kinds are presets of
it, resolved **when read**, never when written:

``table``   every member of the campaign
``party``   one party (``Audience.party_id``): whoever plays, now, a character
            that is one of its current members
``mine``    one player (``Audience.user_id``)
``chosen``  named users, and whoever plays each named character now
``gm``      nobody else

**Every GM is inside every audience** (D97: nothing is hidden from the GMs).
Nobody outside the campaign is inside any audience.

**The party (D168, lane 8 PR 3).** "The party" always names one party. A
``party`` audience with no ``party_id`` names the campaign's **main** party,
which is what every audience written before a campaign could have two meant
("everything already set to the party becomes the first party"). A reader is
in a party when a character they play is *active* and a current member of it
(``party_members``, ``left_at`` NULL). An active character that has never been
placed in any party at all — made before its campaign had parties, or by a
path that bypassed ``party_service`` — counts as in the main party, so a
campaign with one party reads exactly as lane 7's "members with an active
character" did. A character that has *left* every party is in none.

Three ways to ask, which a test holds equal for every kind and every reader:

* :meth:`Viewer.can_see` — one reader, one or more audiences (an intersection:
  a post inside a thread is ``Viewer.can_see(thread, post)``).
* :meth:`Roster.members_of` — everyone inside an audience, for notifications,
  the "seen by" foot, and the widen/narrow preview.
* :func:`sql_can_see` — a WHERE clause for list queries, so a board page is one
  query rather than a filter in Python.

:meth:`Roster.within` is the write-time check that a narrower thing (a GM's note
in a thread) does not reach outside a wider one (IS-145). It is the page's
"Refused"; the read-time intersection is the guarantee, and it holds even when
someone leaves the party or a character changes hands after the note was
written.

**Choosing.** :func:`from_wire` turns what a page sends into an
:class:`Audience`, refusing a kind the writer may not choose
(:data:`PLAYER_CHOICES`, :data:`GM_CHOICES`), naming someone outside the
campaign, or an audience the writer would not be inside. A player's ``mine``
and ``chosen`` always include the player ("Tomás, Ines and you").

**Names.** :func:`to_wire` names the people of an audience and lists the GMs,
who are always included (T10: the page names every GM — "Just you and Dana",
"Just you, Dana and Tomás" — from ``gms``).

Storage is the caller's: a table keeps ``audience_kind`` and
``audience_user_id`` and a people table with ``user_id`` and ``character_id``
columns (see :class:`PeopleTable`); :func:`audience_of` rebuilds the
:class:`Audience` from them.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Iterable, Literal

from pydantic import BaseModel, model_validator
from sqlalchemy import ColumnElement, and_, exists, false, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models.audience import (
    AUDIENCE_CHOSEN,
    AUDIENCE_GM,
    AUDIENCE_KINDS,
    AUDIENCE_MINE,
    AUDIENCE_PARTY,
    AUDIENCE_TABLE,
)
from app.models.campaign import CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.user import User

__all__ = [
    "AUDIENCE_CHOSEN",
    "AUDIENCE_GM",
    "AUDIENCE_KINDS",
    "AUDIENCE_MINE",
    "AUDIENCE_PARTY",
    "AUDIENCE_TABLE",
    "GM_CHOICES",
    "PLAYER_CHOICES",
    "Audience",
    "AudienceError",
    "AudienceIn",
    "PartyRef",
    "PeopleTable",
    "Roster",
    "Viewer",
    "audience_from_json",
    "audience_of",
    "audience_to_json",
    "from_wire",
    "load_roster",
    "names",
    "party_key",
    "sql_can_see",
    "to_wire",
    "viewers_for",
]

#: What a player may choose: "A player's four" (lane 0's picker states).
PLAYER_CHOICES = (AUDIENCE_TABLE, AUDIENCE_PARTY, AUDIENCE_MINE, AUDIENCE_CHOSEN)
#: What a GM may choose. A GM has no ``mine`` (D97); "GMs only" is theirs.
GM_CHOICES = (AUDIENCE_TABLE, AUDIENCE_PARTY, AUDIENCE_CHOSEN, AUDIENCE_GM)


# ── The audience ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Audience:
    """An audience as stored: a kind, and the people it names."""

    kind: str
    user_id: uuid.UUID | None = None
    """The one player of ``mine``."""
    party_id: uuid.UUID | None = None
    """``party``: which party. ``None`` is the campaign's main party."""
    user_ids: frozenset[uuid.UUID] = frozenset()
    """``chosen``: named players."""
    character_ids: frozenset[uuid.UUID] = frozenset()
    """``chosen``: named characters, meaning whoever plays them now."""

    def __post_init__(self) -> None:
        if self.kind not in AUDIENCE_KINDS:
            raise ValueError(f"Unknown audience kind {self.kind!r}")


class AudienceError(Exception):
    """An audience the writer may not choose. ``status`` is 422 or 403."""

    def __init__(self, detail: str, status: int = 422):
        super().__init__(detail)
        self.detail = detail
        self.status = status


# ── Readers ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Viewer:
    """One reader of one campaign, as far as audiences care."""

    user_id: uuid.UUID
    is_member: bool = False
    is_gm: bool = False
    in_party: bool = False
    """In the campaign's main party (see the module docstring)."""
    character_ids: frozenset[uuid.UUID] = frozenset()
    """Every character this member plays in the campaign, active or not."""
    party_ids: frozenset[uuid.UUID] = frozenset()
    """Every party they are in now, by id (the main one included, once it
    exists)."""

    def can_see(self, *audiences: Audience | None) -> bool:
        """Whether this reader is inside **every** audience given.

        ``None`` is "no audience of its own" (a post that reaches its whole
        thread), so it narrows nothing. The whole rule is here; the SQL form
        (:func:`sql_can_see`) is held equal to it by a test.
        """
        if not self.is_member:
            return False
        return all(self._inside(a) for a in audiences if a is not None)

    def _inside(self, audience: Audience) -> bool:
        if self.is_gm:
            return True
        kind = audience.kind
        if kind == AUDIENCE_TABLE:
            return True
        if kind == AUDIENCE_PARTY:
            if audience.party_id is None:
                return self.in_party
            return audience.party_id in self.party_ids
        if kind == AUDIENCE_MINE:
            return audience.user_id == self.user_id
        if kind == AUDIENCE_CHOSEN:
            return self.user_id in audience.user_ids or bool(
                self.character_ids & audience.character_ids
            )
        return False  # AUDIENCE_GM


@dataclass(frozen=True)
class Person:
    user_id: uuid.UUID
    name: str
    pronouns: str | None
    is_gm: bool


@dataclass(frozen=True)
class Character:
    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    pronouns: str | None
    is_active: bool
    lore_entry_id: uuid.UUID | None = None
    """The character's wiki page, if one is linked (lane 8: "who plays a
    character is one link", 6b:222)."""


@dataclass(frozen=True)
class PartyRef:
    id: uuid.UUID
    name: str
    is_main: bool


@dataclass(frozen=True)
class Roster:
    """A campaign's members and characters, loaded once per request."""

    campaign_id: uuid.UUID
    people: dict[uuid.UUID, Person] = field(default_factory=dict)
    characters: dict[uuid.UUID, Character] = field(default_factory=dict)
    parties: dict[uuid.UUID, PartyRef] = field(default_factory=dict)
    memberships: dict[uuid.UUID, frozenset[uuid.UUID]] = field(default_factory=dict)
    """character id → the parties it is a current member of."""
    placed: frozenset[uuid.UUID] = frozenset()
    """Characters with any membership row, current or past."""

    @property
    def main_party_id(self) -> uuid.UUID | None:
        return next((p.id for p in self.parties.values() if p.is_main), None)

    @property
    def gm_ids(self) -> frozenset[uuid.UUID]:
        return frozenset(p.user_id for p in self.people.values() if p.is_gm)

    def viewer(self, user_id: uuid.UUID) -> Viewer:
        person = self.people.get(user_id)
        if person is None:
            return Viewer(user_id=user_id)
        mine = [c for c in self.characters.values() if c.user_id == user_id]
        in_main, party_ids = _parties_of(
            [(c.id, c.is_active) for c in mine],
            self.memberships,
            self.placed,
            self.main_party_id,
        )
        return Viewer(
            user_id=user_id,
            is_member=True,
            is_gm=person.is_gm,
            in_party=in_main,
            character_ids=frozenset(c.id for c in mine),
            party_ids=party_ids,
        )

    def party_named(self, name: str) -> list[PartyRef]:
        """The parties called *name*, ignoring case and spacing."""
        key = party_key(name)
        return [p for p in self.parties.values() if party_key(p.name) == key]

    def party_name(self, party_id: uuid.UUID | None) -> str | None:
        pid = party_id or self.main_party_id
        party = self.parties.get(pid) if pid else None
        return party.name if party else None

    def members_of(self, *audiences: Audience | None) -> frozenset[uuid.UUID]:
        """Everyone inside every audience given, by the same rule as
        :meth:`Viewer.can_see` (it *is* that rule, asked of each member)."""
        return frozenset(
            uid for uid in self.people if self.viewer(uid).can_see(*audiences)
        )

    def within(self, inner: Audience, outer: Audience) -> bool:
        """Whether *inner* reaches nobody *outer* doesn't, today (IS-145)."""
        return self.members_of(inner) <= self.members_of(outer)

    def active_character(self, user_id: uuid.UUID) -> Character | None:
        for character in self.characters.values():
            if character.user_id == user_id and character.is_active:
                return character
        return None

    def name(self, user_id: uuid.UUID | None) -> str | None:
        person = self.people.get(user_id) if user_id else None
        return person.name if person else None

    def plays_page(self, user_id: uuid.UUID, lore_entry_id: uuid.UUID) -> bool:
        """Whether *user_id* plays a character whose wiki page this is."""
        return any(
            c.user_id == user_id and c.lore_entry_id == lore_entry_id
            for c in self.characters.values()
        )


def party_key(name: str) -> str:
    return " ".join((name or "").casefold().split())


def _parties_of(
    characters: list[tuple[uuid.UUID, bool]],
    memberships: dict[uuid.UUID, frozenset[uuid.UUID]],
    placed: frozenset[uuid.UUID] | set[uuid.UUID],
    main_party_id: uuid.UUID | None,
) -> tuple[bool, frozenset[uuid.UUID]]:
    """``(in the main party, every party)`` for a reader playing
    *characters* (``(id, is_active)``): the one rule, shared by
    :meth:`Roster.viewer` and :func:`viewers_for`."""
    party_ids: set[uuid.UUID] = set()
    in_main = False
    for character_id, is_active in characters:
        if not is_active:
            continue
        if character_id in placed:
            party_ids |= memberships.get(character_id, frozenset())
        else:
            in_main = True
    if main_party_id is not None:
        if main_party_id in party_ids:
            in_main = True
        elif in_main:
            party_ids.add(main_party_id)
    return in_main, frozenset(party_ids)


async def _load_parties(
    db: AsyncSession, campaign_ids: list[uuid.UUID], character_ids: list[uuid.UUID]
) -> tuple[
    dict[uuid.UUID, list[PartyRef]],
    dict[uuid.UUID, frozenset[uuid.UUID]],
    frozenset[uuid.UUID],
]:
    """``(campaign → its parties, character → its current parties, the
    characters ever placed)``."""
    from app.models.party import Party, PartyMember

    parties: dict[uuid.UUID, list[PartyRef]] = {}
    if campaign_ids:
        for row in await db.execute(
            select(Party.id, Party.campaign_id, Party.name, Party.is_main)
            .where(Party.campaign_id.in_(campaign_ids))
            .order_by(Party.is_main.desc(), Party.created_at, Party.name)
        ):
            parties.setdefault(row.campaign_id, []).append(
                PartyRef(id=row.id, name=row.name, is_main=row.is_main)
            )
    memberships: dict[uuid.UUID, set[uuid.UUID]] = {}
    placed: set[uuid.UUID] = set()
    if character_ids:
        for row in await db.execute(
            select(
                PartyMember.character_id, PartyMember.party_id, PartyMember.left_at
            ).where(PartyMember.character_id.in_(character_ids))
        ):
            placed.add(row.character_id)
            if row.left_at is None:
                memberships.setdefault(row.character_id, set()).add(row.party_id)
    return (
        parties,
        {cid: frozenset(p) for cid, p in memberships.items()},
        frozenset(placed),
    )


async def load_roster(db: AsyncSession, campaign_id: uuid.UUID) -> Roster:
    """The campaign's members (with names and roles), characters and
    parties."""
    members = await db.execute(
        select(
            CampaignMember.user_id,
            CampaignMember.role,
            User.display_name,
            User.display_name_override,
            User.pronouns,
        )
        .join(User, User.id == CampaignMember.user_id)
        .where(CampaignMember.campaign_id == campaign_id)
    )
    people = {
        row.user_id: Person(
            user_id=row.user_id,
            name=row.display_name_override or row.display_name,
            pronouns=row.pronouns,
            is_gm=row.role == MemberRole.gm,
        )
        for row in members
    }
    rows = await db.execute(
        select(
            CampaignCharacter.id,
            CampaignCharacter.user_id,
            CampaignCharacter.name,
            CampaignCharacter.pronouns,
            CampaignCharacter.is_active,
            CampaignCharacter.lore_entry_id,
        ).where(CampaignCharacter.campaign_id == campaign_id)
    )
    characters = {
        row.id: Character(
            id=row.id,
            user_id=row.user_id,
            name=row.name,
            pronouns=row.pronouns,
            is_active=row.is_active,
            lore_entry_id=row.lore_entry_id,
        )
        for row in rows
    }
    parties, memberships, placed = await _load_parties(
        db, [campaign_id], list(characters)
    )
    return Roster(
        campaign_id=campaign_id,
        people=people,
        characters=characters,
        parties={p.id: p for p in parties.get(campaign_id, [])},
        memberships=memberships,
        placed=placed,
    )


async def viewers_for(
    db: AsyncSession, user_id: uuid.UUID, campaign_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, Viewer]:
    """One reader across many campaigns, in two queries — for a page that
    spans campaigns (Needs you) and so can't load a roster for each. The same
    :class:`Viewer` :meth:`Roster.viewer` would give."""
    ids = list(campaign_ids)
    if not ids:
        return {}
    roles = dict(
        (
            await db.execute(
                select(CampaignMember.campaign_id, CampaignMember.role).where(
                    CampaignMember.user_id == user_id,
                    CampaignMember.campaign_id.in_(ids),
                )
            )
        ).all()
    )
    characters: dict[uuid.UUID, list] = {}
    for row in await db.execute(
        select(
            CampaignCharacter.campaign_id,
            CampaignCharacter.id,
            CampaignCharacter.is_active,
        ).where(
            CampaignCharacter.user_id == user_id,
            CampaignCharacter.campaign_id.in_(ids),
        )
    ):
        characters.setdefault(row.campaign_id, []).append(row)
    parties, memberships, placed = await _load_parties(
        db,
        [cid for cid in ids if cid in roles],
        [c.id for rows in characters.values() for c in rows],
    )
    out = {}
    for cid in ids:
        if cid not in roles:
            out[cid] = Viewer(user_id=user_id)
            continue
        mine = characters.get(cid, [])
        main = next((p.id for p in parties.get(cid, []) if p.is_main), None)
        in_main, party_ids = _parties_of(
            [(c.id, c.is_active) for c in mine], memberships, placed, main
        )
        out[cid] = Viewer(
            user_id=user_id,
            is_member=True,
            is_gm=roles[cid] == MemberRole.gm,
            in_party=in_main,
            character_ids=frozenset(c.id for c in mine),
            party_ids=party_ids,
        )
    return out


# ── Storage, and SQL ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class PeopleTable:
    """A table naming the people of ``chosen`` audiences.

    ``model`` has ``user_id`` and ``character_id`` columns (exactly one set per
    row) and a column ``owner`` pointing at the row whose audience it is.
    """

    model: Any
    owner: str


def audience_of(
    kind: str,
    user_id: uuid.UUID | None,
    people: Iterable[Any] = (),
    *,
    party_id: uuid.UUID | None,
) -> Audience:
    """Rebuild an :class:`Audience` from its stored columns and people rows.
    *party_id* is required, so no storage can forget which party it names."""
    people = list(people)
    return Audience(
        kind=kind,
        user_id=user_id if kind == AUDIENCE_MINE else None,
        party_id=party_id if kind == AUDIENCE_PARTY else None,
        user_ids=frozenset(p.user_id for p in people if p.user_id is not None),
        character_ids=frozenset(
            p.character_id for p in people if p.character_id is not None
        ),
    )


@lru_cache(maxsize=None)
def _person(model: Any) -> Any:
    """*model* under a name of its own, made once. Making one is slow, and it
    also made SQLAlchemy work out the whole query again on every call (#1152)."""
    return aliased(model)


def sql_can_see(
    viewer: Viewer,
    *,
    kind: Any,
    user_id: Any,
    party_id: Any,
    owner_id: Any,
    people: PeopleTable,
    null_inherits: bool = False,
) -> ColumnElement[bool]:
    """The SQL form of :meth:`Viewer.can_see`, over a row's audience columns.

    *kind*, *user_id* and *party_id* are the row's ``audience_kind``,
    ``audience_user_id`` and ``audience_party_id`` columns, *owner_id* its
    primary key, and *people* the table naming a ``chosen`` audience's
    people. With *null_inherits*, a NULL kind means "no audience of its own"
    and passes (a post in its thread).
    """
    if not viewer.is_member:
        return false()
    if viewer.is_gm:
        return true()
    person = _person(people.model)
    named = exists(
        select(1).where(
            getattr(person, people.owner) == owner_id,
            or_(
                person.user_id == viewer.user_id,
                person.character_id.in_(list(viewer.character_ids))
                if viewer.character_ids
                else false(),
            ),
        )
    )
    clause = or_(
        kind == AUDIENCE_TABLE,
        and_(
            kind == AUDIENCE_PARTY,
            or_(
                and_(party_id.is_(None), true() if viewer.in_party else false()),
                party_id.in_(list(viewer.party_ids)) if viewer.party_ids else false(),
            ),
        ),
        and_(kind == AUDIENCE_MINE, user_id == viewer.user_id),
        and_(kind == AUDIENCE_CHOSEN, named),
    )
    if null_inherits:
        clause = or_(kind.is_(None), clause)
    return clause


# ── The wire ─────────────────────────────────────────────────────────────────


class PersonRef(BaseModel):
    """One chosen person: a player (``user_id``) or a character."""

    user_id: uuid.UUID | None = None
    character_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> "PersonRef":
        if (self.user_id is None) == (self.character_id is None):
            raise ValueError("Name a player or a character, not both.")
        return self


class AudienceIn(BaseModel):
    """An audience as a page sends it.

    ``{kind, people?: [{user_id} | {character_id}], by?: "players" |
    "characters"}``. ``by`` is which way the picker listed people; it is not
    stored, because the people themselves say it.
    """

    kind: Literal["table", "party", "mine", "chosen", "gm"]
    people: list[PersonRef] = []
    by: Literal["players", "characters"] | None = None
    party_id: uuid.UUID | None = None
    """``party``: which one (D168). None is the main party."""


def from_wire(
    wire: AudienceIn,
    roster: Roster,
    *,
    writer_id: uuid.UUID,
    add_writer: bool | None = None,
) -> Audience:
    """The :class:`Audience` *writer* chose, or :class:`AudienceError`.

    *add_writer* puts the writer into their own ``chosen`` audience ("Tomás,
    Ines and you"); it defaults to "when the writer is a player", since a GM is
    inside every audience anyway.
    """
    writer = roster.viewer(writer_id)
    allowed = GM_CHOICES if writer.is_gm else PLAYER_CHOICES
    if wire.kind not in allowed:
        if wire.kind == AUDIENCE_GM:
            raise AudienceError("Only a GM can make something for GMs only.")
        raise AudienceError(
            "A GM's audiences are the table, the party, chosen people or GMs only."
        )
    if wire.kind != AUDIENCE_CHOSEN and wire.people:
        raise AudienceError("Only chosen people are named.")
    if wire.kind != AUDIENCE_PARTY and wire.party_id is not None:
        raise AudienceError("Only the party is named by a party.")

    if wire.kind == AUDIENCE_MINE:
        audience = Audience(AUDIENCE_MINE, user_id=writer_id)
    elif wire.kind == AUDIENCE_CHOSEN:
        user_ids: set[uuid.UUID] = set()
        character_ids: set[uuid.UUID] = set()
        for ref in wire.people:
            if ref.user_id is not None:
                if ref.user_id not in roster.people:
                    raise AudienceError("Everyone chosen has to be at this table.")
                user_ids.add(ref.user_id)
            else:
                if ref.character_id not in roster.characters:
                    raise AudienceError("That character isn't in this campaign.")
                character_ids.add(ref.character_id)
        if add_writer if add_writer is not None else not writer.is_gm:
            user_ids.add(writer_id)
        if not user_ids - roster.gm_ids and not character_ids:
            raise AudienceError("Choose at least one person.")
        audience = Audience(
            AUDIENCE_CHOSEN,
            user_ids=frozenset(user_ids),
            character_ids=frozenset(character_ids),
        )
    elif wire.kind == AUDIENCE_PARTY:
        if wire.party_id is not None and wire.party_id not in roster.parties:
            raise AudienceError("That party isn't in this campaign.")
        # Stored by id once the campaign has parties, so a later second party
        # never changes what this meant.
        audience = Audience(
            AUDIENCE_PARTY, party_id=wire.party_id or roster.main_party_id
        )
    else:
        audience = Audience(wire.kind)

    if not writer.can_see(audience):
        # Only "the party", for a player with no active character yet.
        raise AudienceError(
            "You aren't in the party yet, so you couldn't see it yourself. "
            "Choose people instead."
        )
    return audience


def _person_out(roster: Roster, user_id: uuid.UUID) -> dict:
    return {"user_id": user_id, "name": roster.name(user_id) or "Deleted user"}


def to_wire(audience: Audience, roster: Roster) -> dict:
    """An audience as a page reads it, with names.

    ``people`` lists ``chosen``'s players, then its characters (each with who
    plays them now). ``user`` is ``mine``'s player. ``gms`` is every GM, who is
    always included (T10). ``by`` is "characters" when only characters are
    named, else "players".
    """
    people: list[dict] = [
        _person_out(roster, uid)
        for uid in sorted(audience.user_ids, key=lambda u: roster.name(u) or "")
    ]
    for cid in sorted(
        audience.character_ids,
        key=lambda c: roster.characters[c].name if c in roster.characters else "",
    ):
        character = roster.characters.get(cid)
        if character is None:
            continue
        people.append(
            {
                "character_id": cid,
                "name": character.name,
                "played_by": _person_out(roster, character.user_id),
            }
        )
    party = None
    if audience.kind == AUDIENCE_PARTY:
        pid = audience.party_id or roster.main_party_id
        party = {"id": pid, "name": roster.party_name(pid) or "The party"}
    return {
        "kind": audience.kind,
        "user": _person_out(roster, audience.user_id) if audience.user_id else None,
        "party": party,
        "people": people,
        "by": "characters"
        if audience.character_ids and not audience.user_ids
        else "players",
        "gms": [
            _person_out(roster, uid)
            for uid in sorted(roster.gm_ids, key=lambda u: roster.name(u) or "")
        ],
    }


def names(roster: Roster, user_ids: Iterable[uuid.UUID]) -> list[dict]:
    """``[{user_id, name}]``, in name order."""
    return [
        _person_out(roster, uid)
        for uid in sorted(user_ids, key=lambda u: roster.name(u) or "")
    ]


# ── JSON storage (lane 11) ───────────────────────────────────────────────────
#
# A sheet's per-field audiences live in one JSONB map rather than columns and a
# people table (a sheet has hundreds of fields). ``audience_json`` is the
# :class:`Audience` dataclass as JSON — ``{"kind", "user_id"?, "party_id"?,
# "user_ids"?: [], "character_ids"?: []}`` — resolved when read, like every
# other audience.


def audience_to_json(audience: Audience) -> dict:
    """*audience* as a JSON object; only the keys its kind uses."""
    out: dict[str, Any] = {"kind": audience.kind}
    if audience.user_id is not None:
        out["user_id"] = str(audience.user_id)
    if audience.party_id is not None:
        out["party_id"] = str(audience.party_id)
    if audience.user_ids:
        out["user_ids"] = sorted(str(u) for u in audience.user_ids)
    if audience.character_ids:
        out["character_ids"] = sorted(str(c) for c in audience.character_ids)
    return out


def audience_from_json(value: Any) -> Audience:
    """The :class:`Audience` stored as *value*. Raises ``ValueError`` for
    anything that isn't one (callers fail closed to ``gm``)."""
    if not isinstance(value, dict):
        raise ValueError("An audience is an object.")
    kind = value.get("kind")
    if kind not in AUDIENCE_KINDS:
        raise ValueError(f"Unknown audience kind {kind!r}")

    def _one(key: str) -> uuid.UUID | None:
        raw = value.get(key)
        return uuid.UUID(str(raw)) if raw else None

    def _many(key: str) -> frozenset[uuid.UUID]:
        raw = value.get(key) or []
        if not isinstance(raw, list):
            raise ValueError(f"{key} is a list.")
        return frozenset(uuid.UUID(str(item)) for item in raw)

    return Audience(
        kind=kind,
        user_id=_one("user_id") if kind == AUDIENCE_MINE else None,
        party_id=_one("party_id") if kind == AUDIENCE_PARTY else None,
        user_ids=_many("user_ids") if kind == AUDIENCE_CHOSEN else frozenset(),
        character_ids=_many("character_ids")
        if kind == AUDIENCE_CHOSEN
        else frozenset(),
    )
