"""A campaign's parties and who was in them, in its export and back in on
import (#991; export schema 17).

**Why they travel.** A character sheet's XP is its own awards plus its
party's (D204): an award to the party a character is in now, an award to no
party for a character who has never been in one (D254), and none of a
party's for a character who has left (D260). The sheet travels since schema
17, so what its total is worked out from has to as well. Without the parties
every award came back as the one party's, and every character's sheet counted
all of them: "Level 7 is waiting" for somebody who had earned none of it.

**What goes out** (``parties``): every party, the main one marked, with its
own page and home by their keys, and every span of every member: a
character (by its player's member key, its name and its page's key) or a
page (a companion, a hireling), with when and why it joined and left. An XP
award then names its party by ``party_key`` and the character it was for as
``character``.

**What comes back in**

* The main party is the new campaign's main party; every other is made, by
  name.
* **A member comes back as its page.** An import makes no characters (a
  member arrives as a placeholder), and a party's member may be a page, so a
  character's spans are written against the character's page, which is what a
  sheet's total looks at (``sheet_levelup.xp_awarded``). A character with no
  page has no sheet to total, and its spans are left out.
* **When the GM gives the placeholder to an account**, the character is
  made, and its page's spans become the character's (:func:`claim`), before
  it is made active: so it is in the party it was in, and a character who
  had left or retired is not put back in the main party.
* A page is a current member of one party at a time. A second current span
  for a page (a file made by hand) is left out.

**What an import does not widen.** Being in a party as a *page* gives nobody
anything to read: the audience rule looks at characters. Until a placeholder
is claimed nobody but the importer is in the campaign at all. Once it is,
the character is in the party it was in in the old campaign, where before
this it was treated as being in the main one whatever party it had been in.

An award's own rules are in ``import_service`` (the loot section): one that
was for a party is that party's; one that was for a character is nobody's
until the character is claimed (``sheet_archive.claim_awards``), and never
the party's.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign_character import CampaignCharacter
from app.models.party import (
    JOIN_REASONS,
    LEAVE_REASONS,
    MEMBER_ROLES,
    Party,
    PartyMember,
)
from app.services import archive_json as J

#: A party's name, as long as the form lets it be.
NAME_MAX = 200


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def _parse(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        at = datetime.fromisoformat(value.rstrip("Z"))
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        return at.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


# ── Export ───────────────────────────────────────────────────────────────────


async def export_parties(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    lore_key: dict[uuid.UUID, str],
    session_key: dict[uuid.UUID, str],
    member_key: dict[uuid.UUID, str],
) -> tuple[list[dict], dict[uuid.UUID, str], dict[uuid.UUID, dict]]:
    """``(the "parties" section, {party id: its key}, {character id: how the
    file names it})``. The last two are for the rows that name a party or a
    character: an XP award."""
    parties = (
        await db.scalars(
            select(Party)
            .where(Party.campaign_id == campaign_id)
            .order_by(Party.is_main.desc(), Party.created_at, Party.id)
        )
    ).all()
    party_key = {p.id: str(i) for i, p in enumerate(parties)}
    characters = {
        c.id: {
            "member_key": member_key.get(c.user_id),
            "name": c.name,
            "lore_key": lore_key.get(c.lore_entry_id),
        }
        for c in (
            await db.scalars(
                select(CampaignCharacter).where(
                    CampaignCharacter.campaign_id == campaign_id
                )
            )
        ).all()
    }
    members: dict[uuid.UUID, list[PartyMember]] = {}
    if parties:
        for m in (
            await db.scalars(
                select(PartyMember)
                .join(Party, Party.id == PartyMember.party_id)
                .where(Party.campaign_id == campaign_id)
                .order_by(PartyMember.joined_at, PartyMember.id)
            )
        ).all():
            members.setdefault(m.party_id, []).append(m)

    out = [
        {
            "key": party_key[p.id],
            "name": p.name,
            "is_main": bool(p.is_main),
            "lore_key": lore_key.get(p.lore_entry_id),
            "home_lore_key": lore_key.get(p.home_entry_id),
            "created_at": _iso(p.created_at),
            "members": [
                {
                    # One or the other: a player's character, or a page.
                    "character": characters.get(m.character_id),
                    "lore_key": lore_key.get(m.lore_entry_id),
                    "role": m.role,
                    "joined_session_key": session_key.get(m.joined_session_id),
                    "joined_at": _iso(m.joined_at),
                    "joined_reason": m.joined_reason,
                    "left_session_key": session_key.get(m.left_session_id),
                    "left_at": _iso(m.left_at),
                    "left_reason": m.left_reason,
                    "place_lore_key": lore_key.get(m.place_entry_id),
                    "note": m.note,
                }
                for m in members.get(p.id, [])
                # A member the file cannot name (a character of someone who
                # has gone, a page the file does not hold) is left out.
                if (m.character_id in characters)
                or (m.lore_entry_id is not None and m.lore_entry_id in lore_key)
            ],
        }
        for p in parties
    ]
    return out, party_key, characters


# ── Import ───────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class SpanPlan:
    page_key: str
    role: str
    joined_session_key: str | None
    joined_at: datetime | None
    joined_reason: str
    left: bool
    left_session_key: str | None
    left_at: datetime | None
    left_reason: str | None
    place_key: str | None
    note: str | None


@dataclass(frozen=True)
class PartyPlan:
    key: str | None
    name: str
    is_main: bool
    page_key: str | None
    home_key: str | None
    spans: list[SpanPlan] = field(default_factory=list)


def plan(raw) -> list[PartyPlan]:
    """The file's ``parties``, read and checked before anything is written.
    Raises :class:`~app.services.archive_json.Refused` for a section that is
    not a list of parties; a member that names nothing is left out, as a
    missing key always is."""
    what = "The parties"
    J.check(raw, what)
    out: list[PartyPlan] = []
    for party in J.rows(raw, what):
        name = J.text(party.get("name"), "A party's name").strip()
        if not name:
            raise J.Refused("A party has no name.")
        spans: list[SpanPlan] = []
        for m in J.rows(party.get("members"), f"The members of the party '{name}'"):
            character = m.get("character")
            page_key = (
                J.key(character.get("lore_key"))
                if isinstance(character, dict)
                else J.key(m.get("lore_key"))
            )
            if page_key is None:
                continue
            role = m.get("role")
            joined_reason = m.get("joined_reason")
            left_reason = m.get("left_reason")
            left = bool(m.get("left_at")) or left_reason is not None
            note = m.get("note")
            spans.append(
                SpanPlan(
                    page_key=page_key,
                    role=role if role in MEMBER_ROLES else "member",
                    joined_session_key=J.key(m.get("joined_session_key")),
                    joined_at=_parse(m.get("joined_at")),
                    joined_reason=joined_reason
                    if joined_reason in JOIN_REASONS
                    else "joined",
                    left=left,
                    left_session_key=J.key(m.get("left_session_key")),
                    left_at=_parse(m.get("left_at")),
                    left_reason=(
                        left_reason if left_reason in LEAVE_REASONS else "left"
                    )
                    if left
                    else None,
                    place_key=J.key(m.get("place_lore_key")),
                    note=note if isinstance(note, str) else None,
                )
            )
        out.append(
            PartyPlan(
                key=J.key(party.get("key")),
                name=name[:NAME_MAX],
                is_main=party.get("is_main") is True,
                page_key=J.key(party.get("lore_key")),
                home_key=J.key(party.get("home_lore_key")),
                spans=spans,
            )
        )
    return out


def write(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    main: Party,
    parties: list[PartyPlan],
    *,
    page_id_by_key: dict[str, uuid.UUID],
    session_by_key: dict,
) -> dict[str, Party]:
    """Add the file's parties and their members to the caller's transaction;
    *main* is the new campaign's main party, already made. Returns the
    parties by the file's keys. The pages are already written."""
    now = datetime.now(timezone.utc)
    by_key: dict[str, Party] = {}
    seen_main = False
    #: A page is a current member of one party at a time.
    current: set[uuid.UUID] = set()

    def session_id(key: str | None) -> uuid.UUID | None:
        found = session_by_key.get(key) if key is not None else None
        return found.id if found is not None else None

    for wanted in parties:
        if wanted.is_main and not seen_main:
            seen_main = True
            party = main
            party.name = wanted.name
        else:
            party = Party(id=uuid.uuid4(), campaign_id=campaign_id, name=wanted.name)
            db.add(party)
        party.lore_entry_id = page_id_by_key.get(wanted.page_key or "")
        party.home_entry_id = page_id_by_key.get(wanted.home_key or "")
        if wanted.key is not None:
            by_key.setdefault(wanted.key, party)
        for span in wanted.spans:
            page_id = page_id_by_key.get(span.page_key)
            if page_id is None:
                continue
            if not span.left:
                if page_id in current:
                    continue
                current.add(page_id)
            joined = min(span.joined_at or now, now)
            db.add(
                PartyMember(
                    id=uuid.uuid4(),
                    party_id=party.id,
                    lore_entry_id=page_id,
                    role=span.role,
                    joined_session_id=session_id(span.joined_session_key),
                    joined_at=joined,
                    joined_reason=span.joined_reason,
                    left_session_id=session_id(span.left_session_key)
                    if span.left
                    else None,
                    # Anything that says it left, left: a time that cannot be
                    # read must not put it back.
                    left_at=max(min(span.left_at or now, now), joined)
                    if span.left
                    else None,
                    left_reason=span.left_reason,
                    place_entry_id=page_id_by_key.get(span.place_key or ""),
                    note=span.note,
                )
            )
    return by_key


# ── When a placeholder is claimed ────────────────────────────────────────────


async def claim(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    page_id: uuid.UUID,
    character: CampaignCharacter,
) -> int:
    """A character has just been made for the page an import wrote its spans
    against: the spans are the character's now. Called before the character
    is made active, so it stays in the party it was in (or out of every
    party, if it had left) instead of joining the main one. Returns how many
    spans moved."""
    spans = (
        await db.scalars(
            select(PartyMember)
            .join(Party, Party.id == PartyMember.party_id)
            .where(
                Party.campaign_id == campaign_id,
                PartyMember.lore_entry_id == page_id,
                # A companion, a hireling or a mount is a page for good.
                PartyMember.role == "member",
            )
        )
    ).all()
    for span in spans:
        span.character_id = character.id
        span.lore_entry_id = None
    if spans:
        await db.flush()
    return len(spans)
