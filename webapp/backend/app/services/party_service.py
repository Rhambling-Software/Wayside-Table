"""The party: parties, who has been in them, where they stand, and what they
did between sessions (lane 8 PR 3, #734; IS-107 to IS-118, IS-088, IS-116,
IS-206, IS-218 to IS-221; D168).

**Parties.** Every campaign has a main party ("The party"): made with the
campaign, by migration ``8d4e5f6a7b8c`` for campaigns made before it, and by
:func:`ensure_main_party` for any made by a path that didn't. D168: "the
party" always names one party — the main one unless another is named — and
with one party nobody sees the choice.

**Membership over time.** A ``party_members`` row is one span: joined at a
session, and (once ``left_at`` is set) left at one, with why. A character is a
current member of at most one party. Who is in a party *for an audience* is
:mod:`app.services.audience_service`'s rule, read from these rows.

**Keeping the record in step.** Making a character active places it
(:func:`on_active_changed`): a character swapped out leaves its party as
``swapped``; the one swapped in joins the party it left, or the party its
player's previous character was in, or the main party. The GM moves anyone
by hand for everything else (left, retired, died, captured).

**Reputation** is a list of changes; the current level with an organisation
is the latest change a reader may see. **Downtime** is logged by a player for
their own character and waits for a GM, who may edit it first (IS-220).

Reading is per reader: a page (a party's own, a home, a place, a companion,
an organisation) a reader can't see is left out, and an unidentified item's
page is named as the party knows it (``wiki_audience.title_for``).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audience import AUDIENCE_GM, AUDIENCE_PARTY, AUDIENCE_TABLE
from app.models.campaign import Campaign
from app.models.campaign_character import CampaignCharacter
from app.models.lore_entry import LoreEntry
from app.models.party import (
    DOWNTIME_APPROVED,
    DOWNTIME_PENDING,
    JOIN_REASONS,
    LEAVE_REASONS,
    MEMBER_ROLES,
    DowntimeEntry,
    Party,
    PartyMember,
    ReputationChange,
)
from app.models.session import Session
from app.services.audience_service import (
    Audience,
    Roster,
    Viewer,
    load_roster,
    party_key,
)

MAIN_PARTY_NAME = "The party"
MAX_NAME = 80
MAX_NOTE = 2000
MAX_ACTIVITY = 80
MAX_DAYS = 365

#: Pathfinder 2e's downtime activities (IS-219), offered when the campaign
#: plays it. Other systems write their own.
PF2E_ACTIVITIES = (
    "Craft",
    "Earn Income",
    "Train",
    "Research",
    "Retrain",
    "Buy or sell",
    "Recover",
)


class PartyError(Exception):
    """A request the party can't take. ``status`` is 404, 409 or 422."""

    def __init__(self, detail: str, status: int = 422):
        super().__init__(detail)
        self.detail = detail
        self.status = status


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _clean(value: str | None, limit: int, what: str) -> str | None:
    text = " ".join((value or "").split())
    if not text:
        return None
    if len(text) > limit:
        raise PartyError(f"{what} can be up to {limit} characters.")
    return text


def _note(value: str | None) -> str | None:
    text = (value or "").strip()
    if not text:
        return None
    if len(text) > MAX_NOTE:
        raise PartyError(f"A note can be up to {MAX_NOTE} characters.")
    return text


# ── Parties ──────────────────────────────────────────────────────────────────


async def ensure_main_party(db: AsyncSession, campaign_id: uuid.UUID) -> Party:
    """The campaign's main party, made if it has none; and every active
    character never placed in a party placed in it, so the record says what
    the audience rule already reads (``audience_service``). Safe to call from
    two requests at once."""
    await db.execute(
        pg_insert(Party)
        .values(
            id=uuid.uuid4(), campaign_id=campaign_id, name=MAIN_PARTY_NAME, is_main=True
        )
        .on_conflict_do_nothing(
            index_elements=["campaign_id"], index_where=Party.is_main
        )
    )
    main = await db.scalar(
        select(Party).where(Party.campaign_id == campaign_id, Party.is_main)
    )
    assert main is not None
    unplaced = (
        await db.execute(
            select(CampaignCharacter.id, CampaignCharacter.created_at).where(
                CampaignCharacter.campaign_id == campaign_id,
                CampaignCharacter.is_active,
                ~select(PartyMember.id)
                .where(PartyMember.character_id == CampaignCharacter.id)
                .exists(),
            )
        )
    ).all()
    for row in unplaced:
        await _insert_member(
            db,
            party_id=main.id,
            character_id=row.id,
            joined_at=row.created_at,
        )
    return main


async def _insert_member(db: AsyncSession, **values) -> None:
    """One current membership, unless the character already has one (a
    second request placing it at the same moment)."""
    await db.execute(
        pg_insert(PartyMember)
        .values(id=uuid.uuid4(), **values)
        .on_conflict_do_nothing(
            index_elements=["character_id"],
            index_where=and_(
                PartyMember.left_at.is_(None), PartyMember.character_id.is_not(None)
            ),
        )
    )


async def list_parties(db: AsyncSession, campaign_id: uuid.UUID) -> list[Party]:
    return list(
        (
            await db.execute(
                select(Party)
                .where(Party.campaign_id == campaign_id)
                .order_by(Party.is_main.desc(), Party.created_at, Party.name)
            )
        )
        .scalars()
        .all()
    )


async def get_party(
    db: AsyncSession, campaign_id: uuid.UUID, party_id: uuid.UUID
) -> Party:
    party = await db.get(Party, party_id)
    if party is None or party.campaign_id != campaign_id:
        raise PartyError("That party isn't in this campaign.", 404)
    return party


async def _check_name(
    db: AsyncSession, campaign_id: uuid.UUID, name: str | None, *, not_id=None
) -> str:
    cleaned = _clean(name, MAX_NAME, "A party's name")
    if not cleaned:
        raise PartyError("A party needs a name.")
    for other in await list_parties(db, campaign_id):
        if other.id != not_id and party_key(other.name) == party_key(cleaned):
            raise PartyError(f"There is already a party called {other.name}.", 409)
    return cleaned


async def _check_page(
    db: AsyncSession, campaign_id: uuid.UUID, entry_id: uuid.UUID | None
) -> uuid.UUID | None:
    if entry_id is None:
        return None
    entry = await db.get(LoreEntry, entry_id)
    if entry is None or entry.campaign_id != campaign_id or entry.deleted_at:
        raise PartyError("Choose a page of this campaign's wiki.")
    return entry.id


async def create_party(
    db: AsyncSession, campaign_id: uuid.UUID, *, name: str, **pages
) -> Party:
    await ensure_main_party(db, campaign_id)
    party = Party(
        campaign_id=campaign_id,
        name=await _check_name(db, campaign_id, name),
        lore_entry_id=await _check_page(db, campaign_id, pages.get("lore_entry_id")),
        home_entry_id=await _check_page(db, campaign_id, pages.get("home_entry_id")),
    )
    db.add(party)
    await db.flush()
    return party


async def update_party(db: AsyncSession, party: Party, fields: dict) -> Party:
    """Rename, or point at a page or a home. A rename rewrites the
    ``:::party <name>`` blocks that named it, so they keep reaching it."""
    if "name" in fields:
        new = await _check_name(db, party.campaign_id, fields["name"], not_id=party.id)
        if new != party.name:
            from app.services import wiki_links

            old = party.name
            party.name = new
            await wiki_links.rename_party_in_blocks(db, party.campaign_id, old, new)
    for key in ("lore_entry_id", "home_entry_id"):
        if key in fields:
            setattr(party, key, await _check_page(db, party.campaign_id, fields[key]))
    await db.flush()
    return party


async def delete_party(db: AsyncSession, party: Party) -> None:
    """Only a party nobody has been in, and nothing is shown to. The main
    party is never deleted."""
    from app.models.lore_entry import LoreRelationship
    from app.models.loot import GoldLedgerEntry, LootEntry, XpAward
    from app.models.map import Atlas, Map, MapMarker, TrailStop
    from app.models.shelf_reveal import ShelfReveal
    from app.services import discussion_service

    if party.is_main:
        raise PartyError("The campaign's first party can't be deleted.", 409)
    if await db.scalar(select(PartyMember.id).where(PartyMember.party_id == party.id)):
        raise PartyError(
            "Someone has been in this party, so its record stays. Move them "
            "out instead.",
            409,
        )
    # Binned things count too: on an audience, no party means the main party
    # (D168), so one put back would be shown to the wrong people.
    shown = await discussion_service.shown_to_party(db, party.id)
    for model in (
        LoreEntry,
        LoreRelationship,
        ReputationChange,
        Atlas,
        Map,
        MapMarker,
        ShelfReveal,
    ):
        if shown:
            break
        column = model.audience_party_id
        shown = bool(
            await db.scalar(select(model.id).where(column == party.id).limit(1))
        )
    if shown:
        raise PartyError(
            "Something is shown to this party, so it can't be deleted.", 409
        )
    for model in (LootEntry, XpAward, GoldLedgerEntry, ReputationChange):
        if await db.scalar(select(model.id).where(model.party_id == party.id).limit(1)):
            raise PartyError(
                "This party has a ledger or a standing, so it can't be deleted.",
                409,
            )
    if await db.scalar(
        select(TrailStop.id).where(TrailStop.party_id == party.id).limit(1)
    ):
        raise PartyError(
            "This party has a trail on a map, so it can't be deleted.", 409
        )
    await db.delete(party)
    await db.flush()


# ── Members ──────────────────────────────────────────────────────────────────


async def _session_in(
    db: AsyncSession, campaign_id: uuid.UUID, session_id: uuid.UUID | None
) -> uuid.UUID | None:
    if session_id is None:
        return None
    found = await db.scalar(
        select(Session.id).where(
            Session.id == session_id, Session.campaign_id == campaign_id
        )
    )
    if found is None:
        raise PartyError("That session isn't in this campaign.")
    return found


async def _current(
    db: AsyncSession, *, character_id=None, lore_entry_id=None
) -> PartyMember | None:
    column = (
        PartyMember.character_id
        if character_id is not None
        else PartyMember.lore_entry_id
    )
    return await db.scalar(
        select(PartyMember).where(
            column == (character_id or lore_entry_id), PartyMember.left_at.is_(None)
        )
    )


async def add_member(
    db: AsyncSession,
    party: Party,
    *,
    character_id: uuid.UUID | None = None,
    lore_entry_id: uuid.UUID | None = None,
    role: str = "member",
    session_id: uuid.UUID | None = None,
    joined_reason: str = "joined",
    left_reason: str = "left",
    place_entry_id: uuid.UUID | None = None,
    of_character_id: uuid.UUID | None = None,
    note: str | None = None,
) -> PartyMember:
    """Put a character (or a page: a companion, a hireling) in *party*.

    Someone already in another party is **moved** (IS-110): that membership
    ends at the same session, with *left_reason* ("Swapped characters",
    "Left", …). Someone already in this party is refused.
    """
    cid = party.campaign_id
    if (character_id is None) == (lore_entry_id is None):
        raise PartyError("Choose a character or a page.")
    if role not in MEMBER_ROLES:
        raise PartyError(
            "A member is a member, a companion, a hireling, a mount or a vehicle."
        )
    if joined_reason not in JOIN_REASONS:
        raise PartyError("Someone joins, or comes in as a swap.")
    if left_reason not in LEAVE_REASONS:
        raise PartyError("Choose why they left their last party.")
    if character_id is not None:
        character = await db.get(CampaignCharacter, character_id)
        if character is None or character.campaign_id != cid:
            raise PartyError("That character isn't in this campaign.")
    else:
        await _check_page(db, cid, lore_entry_id)
    if of_character_id is not None:
        owner = await db.get(CampaignCharacter, of_character_id)
        if owner is None or owner.campaign_id != cid:
            raise PartyError("That character isn't in this campaign.")
    session = await _session_in(db, cid, session_id)
    place = await _check_page(db, cid, place_entry_id)

    now = _now()
    # One move at a time per character or page: two at once would both find them
    # free, and one would fail on the unique index (#1640).
    who = (
        select(CampaignCharacter.id).where(CampaignCharacter.id == character_id)
        if character_id is not None
        else select(LoreEntry.id).where(LoreEntry.id == lore_entry_id)
    )
    await db.execute(who.with_for_update(key_share=True))
    current = await _current(db, character_id=character_id, lore_entry_id=lore_entry_id)
    if current is not None:
        if current.party_id == party.id:
            raise PartyError("They're already in this party.", 409)
        current.left_at = now
        current.left_session_id = session
        current.left_reason = left_reason
        await db.flush()
    member = PartyMember(
        party_id=party.id,
        character_id=character_id,
        lore_entry_id=lore_entry_id,
        role=role,
        joined_session_id=session,
        joined_at=now,
        joined_reason=joined_reason,
        place_entry_id=place,
        of_character_id=of_character_id,
        note=_note(note),
    )
    db.add(member)
    await db.flush()
    return member


async def get_member(
    db: AsyncSession, party: Party, member_id: uuid.UUID
) -> PartyMember:
    member = await db.get(PartyMember, member_id)
    if member is None or member.party_id != party.id:
        raise PartyError("They aren't in that party's record.", 404)
    return member


async def leave(
    db: AsyncSession,
    member: PartyMember,
    *,
    campaign_id: uuid.UUID,
    session_id: uuid.UUID | None = None,
    reason: str = "left",
    note: str | None = None,
) -> PartyMember:
    if member.left_at is not None:
        raise PartyError("They've already left.", 409)
    if reason not in LEAVE_REASONS:
        raise PartyError("Choose why they left.")
    member.left_session_id = await _session_in(db, campaign_id, session_id)
    member.left_at = _now()
    member.left_reason = reason
    if note is not None:
        member.note = _note(note)
    await db.flush()
    return member


async def update_member(
    db: AsyncSession, member: PartyMember, *, campaign_id: uuid.UUID, fields: dict
) -> PartyMember:
    """Correct a span: its role, sessions, reasons, place, note; or put
    someone who left back (``current: true``, the undo of leaving)."""
    if "role" in fields:
        if fields["role"] not in MEMBER_ROLES:
            raise PartyError(
                "A member is a member, a companion, a hireling, a mount or a vehicle."
            )
        member.role = fields["role"]
    if "joined_session_id" in fields:
        member.joined_session_id = await _session_in(
            db, campaign_id, fields["joined_session_id"]
        )
    if "joined_reason" in fields:
        if fields["joined_reason"] not in JOIN_REASONS:
            raise PartyError("Someone joins, or comes in as a swap.")
        member.joined_reason = fields["joined_reason"]
    if "place_entry_id" in fields:
        member.place_entry_id = await _check_page(
            db, campaign_id, fields["place_entry_id"]
        )
    if "note" in fields:
        member.note = _note(fields["note"])
    if fields.get("current") is True and member.left_at is not None:
        other = await _current(
            db, character_id=member.character_id, lore_entry_id=member.lore_entry_id
        )
        if other is not None:
            raise PartyError("They are in another party now.", 409)
        member.left_at = None
        member.left_session_id = None
        member.left_reason = None
    elif member.left_at is not None:
        if "left_session_id" in fields:
            member.left_session_id = await _session_in(
                db, campaign_id, fields["left_session_id"]
            )
        if "left_reason" in fields:
            if fields["left_reason"] not in LEAVE_REASONS:
                raise PartyError("Choose why they left.")
            member.left_reason = fields["left_reason"]
    await db.flush()
    return member


async def party_of(db: AsyncSession, character_id: uuid.UUID) -> uuid.UUID | None:
    """The party a character is in now, or None."""
    current = await _current(db, character_id=character_id)
    return current.party_id if current is not None else None


async def on_active_changed(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    activated: CampaignCharacter,
    deactivated: list[CampaignCharacter],
    left_party: uuid.UUID | None = None,
) -> None:
    """Keep the record in step with a swap (``campaign_character_service``'s
    ``set_active``): the old character leaves its party as ``swapped``, and
    the new one joins (see the module docstring)."""
    now = _now()
    for character in deactivated:
        current = await _current(db, character_id=character.id)
        if current is not None:
            current.left_at = now
            current.left_reason = "swapped"
            left_party = left_party or current.party_id
    await db.flush()
    if await _current(db, character_id=activated.id) is not None:
        return
    last = await db.scalar(
        select(PartyMember)
        .where(PartyMember.character_id == activated.id)
        .order_by(PartyMember.left_at.desc().nulls_last())
        .limit(1)
    )
    if last is not None and last.left_reason != "swapped":
        # Left, retired, died or captured: the GM's to undo, not a swap's.
        return
    if last is not None:
        party_id, reason = last.party_id, "swapped"
    elif left_party is not None:
        party_id, reason = left_party, "swapped"
    else:
        party_id, reason = (await ensure_main_party(db, campaign_id)).id, "joined"
    await _insert_member(
        db,
        party_id=party_id,
        character_id=activated.id,
        joined_at=now,
        joined_reason=reason,
    )
    await db.flush()


# ── Reading ──────────────────────────────────────────────────────────────────


@dataclass
class Reader:
    """Who is reading, with what they may see of the wiki."""

    roster: Roster
    viewer: Viewer
    pages: dict[uuid.UUID, LoreEntry]
    """Every page referred to that this reader may see."""

    def page(self, entry_id: uuid.UUID | None) -> dict | None:
        from app.services.wiki_audience import title_for

        entry = self.pages.get(entry_id) if entry_id else None
        if entry is None:
            return None
        return {"id": entry.id, "title": title_for(entry, self.viewer)}


async def reader_for(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    entry_ids,
    *,
    roster: Roster | None = None,
) -> Reader:
    from app.services import wiki_audience

    roster = roster or await load_roster(db, campaign_id)
    viewer = roster.viewer(user_id)
    ids = {i for i in entry_ids if i is not None}
    visible = await wiki_audience.visible_page_ids(db, viewer, ids)
    pages = {}
    if visible:
        for entry in (
            await db.execute(select(LoreEntry).where(LoreEntry.id.in_(visible)))
        ).scalars():
            if entry.campaign_id == campaign_id:
                pages[entry.id] = entry
    return Reader(roster=roster, viewer=viewer, pages=pages)


def _character_out(reader: Reader, character_id: uuid.UUID | None) -> dict | None:
    character = reader.roster.characters.get(character_id) if character_id else None
    if character is None:
        return None
    player = reader.roster.people.get(character.user_id)
    return {
        "id": character.id,
        "name": character.name,
        "pronouns": character.pronouns,
        "is_active": character.is_active,
        "page": reader.page(character.lore_entry_id),
        "player": {"user_id": character.user_id, "name": player.name}
        if player
        else None,
    }


async def parties_out(
    db: AsyncSession, campaign_id: uuid.UUID, user_id: uuid.UUID
) -> list[dict]:
    """Every party, with who is in it now and who has been (IS-107 to
    IS-111, IS-234), as *user_id* may read it."""
    await ensure_main_party(db, campaign_id)
    parties = await list_parties(db, campaign_id)
    members = (
        (
            await db.execute(
                select(PartyMember)
                .where(PartyMember.party_id.in_([p.id for p in parties]))
                .order_by(PartyMember.joined_at, PartyMember.created_at)
            )
        )
        .scalars()
        .all()
    )
    ids = {p.lore_entry_id for p in parties} | {p.home_entry_id for p in parties}
    ids |= {m.lore_entry_id for m in members} | {m.place_entry_id for m in members}
    roster = await load_roster(db, campaign_id)
    ids |= {c.lore_entry_id for c in roster.characters.values()}
    reader = await reader_for(db, campaign_id, user_id, ids, roster=roster)
    numbers = await _session_numbers(db, campaign_id)

    def span(session_id, at, reason):
        return {
            "session_id": session_id,
            "session_number": numbers.get(session_id),
            "at": at,
            "reason": reason,
        }

    out = []
    for party in parties:
        rows = []
        for m in (m for m in members if m.party_id == party.id):
            if m.lore_entry_id is not None:
                page = reader.page(m.lore_entry_id)
                if page is None:
                    continue  # a companion whose page this reader can't see
                who = {"kind": "page", "page": page}
            else:
                character = _character_out(reader, m.character_id)
                if character is None:
                    continue
                who = {"kind": "character", "character": character}
            rows.append(
                {
                    "id": m.id,
                    **who,
                    "role": m.role,
                    "of_character": _character_out(reader, m.of_character_id),
                    "current": m.left_at is None,
                    "joined": span(m.joined_session_id, m.joined_at, m.joined_reason),
                    "left": span(m.left_session_id, m.left_at, m.left_reason)
                    if m.left_at is not None
                    else None,
                    "place": reader.page(m.place_entry_id),
                    "note": m.note,
                }
            )
        out.append(
            {
                "id": party.id,
                "name": party.name,
                "is_main": party.is_main,
                "page": reader.page(party.lore_entry_id),
                "home": reader.page(party.home_entry_id),
                "members": rows,
                "yours": party.id in reader.viewer.party_ids,
            }
        )
    return out


async def _session_numbers(
    db: AsyncSession, campaign_id: uuid.UUID
) -> dict[uuid.UUID, int]:
    return dict(
        (
            await db.execute(
                select(Session.id, Session.number).where(
                    Session.campaign_id == campaign_id
                )
            )
        ).all()
    )


# ── Reputation (IS-088, IS-116) ──────────────────────────────────────────────


async def levels(db: AsyncSession, campaign_id: uuid.UUID) -> list[str]:
    """The campaign's levels, best first (Pathfinder's seven by default)."""
    from app.services import wiki_settings_service

    rows = await wiki_settings_service.reputation_levels(db, campaign_id)
    if rows:
        return [r.name for r in rows]
    return list(wiki_settings_service.DEFAULT_REPUTATION_LEVELS)


def _reputation_audience(change: ReputationChange) -> Audience:
    return Audience(
        change.audience_kind,
        party_id=change.audience_party_id
        if change.audience_kind == AUDIENCE_PARTY
        else None,
    )


async def _check_reputation_audience(
    db: AsyncSession, campaign_id: uuid.UUID, wire: dict | None
) -> tuple[str, uuid.UUID | None]:
    kind = (wire or {}).get("kind") or AUDIENCE_TABLE
    if kind not in (AUDIENCE_TABLE, AUDIENCE_PARTY, AUDIENCE_GM):
        raise PartyError("A change is shown to everyone, a party, or the GMs only.")
    party_id = None
    if kind == AUDIENCE_PARTY:
        raw = (wire or {}).get("party_id")
        if raw:
            party_id = (await get_party(db, campaign_id, uuid.UUID(str(raw)))).id
        else:
            party_id = (await ensure_main_party(db, campaign_id)).id
    return kind, party_id


async def record_change(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    actor_id: uuid.UUID,
    *,
    org_entry_id: uuid.UUID,
    level_position: int,
    party_id: uuid.UUID | None = None,
    session_id: uuid.UUID | None = None,
    note: str | None = None,
    audience: dict | None = None,
) -> ReputationChange:
    scale = await levels(db, campaign_id)
    if not 1 <= level_position <= len(scale):
        raise PartyError("Choose one of the campaign's levels.")
    party = (
        await get_party(db, campaign_id, party_id)
        if party_id
        else await ensure_main_party(db, campaign_id)
    )
    kind, audience_party = await _check_reputation_audience(db, campaign_id, audience)
    change = ReputationChange(
        campaign_id=campaign_id,
        party_id=party.id,
        org_entry_id=await _check_page(db, campaign_id, org_entry_id),
        level_position=level_position,
        session_id=await _session_in(db, campaign_id, session_id),
        note=_note(note),
        audience_kind=kind,
        audience_party_id=audience_party,
        created_by_id=actor_id,
    )
    db.add(change)
    await db.flush()
    return change


async def get_change(
    db: AsyncSession, campaign_id: uuid.UUID, change_id: uuid.UUID
) -> ReputationChange:
    change = await db.get(ReputationChange, change_id)
    if change is None or change.campaign_id != campaign_id:
        raise PartyError("That change isn't in this campaign.", 404)
    return change


async def update_change(
    db: AsyncSession, change: ReputationChange, fields: dict
) -> ReputationChange:
    cid = change.campaign_id
    if "level_position" in fields:
        scale = await levels(db, cid)
        level = fields["level_position"]
        if level is None or not 1 <= level <= len(scale):
            raise PartyError("Choose one of the campaign's levels.")
        change.level_position = level
    if "session_id" in fields:
        change.session_id = await _session_in(db, cid, fields["session_id"])
    if "note" in fields:
        change.note = _note(fields["note"])
    if "audience" in fields:
        (
            change.audience_kind,
            change.audience_party_id,
        ) = await _check_reputation_audience(db, cid, fields["audience"])
    await db.flush()
    return change


async def reputation_out(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    party_id: uuid.UUID | None = None,
) -> dict:
    """Where each party stands with each organisation, as *user_id* may
    read it: every change they may see, and the latest of those as the
    current level (IS-088)."""
    query = select(ReputationChange).where(
        ReputationChange.campaign_id == campaign_id,
        ReputationChange.deleted_at.is_(None),
    )
    if party_id is not None:
        query = query.where(ReputationChange.party_id == party_id)
    changes = list((await db.execute(query)).scalars().all())
    reader = await reader_for(
        db, campaign_id, user_id, {c.org_entry_id for c in changes}
    )
    numbers = await _session_numbers(db, campaign_id)
    scale = await levels(db, campaign_id)
    tracks: dict[tuple[uuid.UUID, uuid.UUID], list[ReputationChange]] = {}
    for change in changes:
        if change.org_entry_id not in reader.pages:
            continue
        if not reader.viewer.can_see(_reputation_audience(change)):
            continue
        tracks.setdefault((change.party_id, change.org_entry_id), []).append(change)

    def in_order(history: list[ReputationChange]) -> list[ReputationChange]:
        """Story order: by session, whenever each was recorded. A change with
        no session belongs with what had been recorded by then."""
        reached = 0
        places = {}
        for change in sorted(history, key=lambda c: c.created_at):
            number = numbers.get(change.session_id)
            if number is not None:
                reached = max(reached, number)
            places[change.id] = reached if number is None else number
        return sorted(history, key=lambda c: (places[c.id], c.created_at))

    def level(position: int) -> str:
        return scale[min(position, len(scale)) - 1]

    out = []
    for (pid, org), history in tracks.items():
        history = in_order(history)
        latest = history[-1]
        out.append(
            {
                "party_id": pid,
                "org": reader.page(org),
                "level_position": min(latest.level_position, len(scale)),
                "level": level(latest.level_position),
                "history": [
                    {
                        "id": c.id,
                        "level_position": min(c.level_position, len(scale)),
                        "level": level(c.level_position),
                        "session_id": c.session_id,
                        "session_number": numbers.get(c.session_id),
                        "note": c.note,
                        "audience": {
                            "kind": c.audience_kind,
                            "party_id": c.audience_party_id,
                        }
                        if reader.viewer.is_gm
                        else None,
                        "created_at": c.created_at,
                    }
                    for c in history
                ],
            }
        )
    out.sort(key=lambda t: (str(t["party_id"]), t["org"]["title"].casefold()))
    return {"levels": scale, "tracks": out}


# ── Downtime (IS-206, IS-218 to IS-221) ──────────────────────────────────────


async def activities(db: AsyncSession, campaign_id: uuid.UUID) -> list[str]:
    """IS-219: Pathfinder 2e's activities when the campaign plays it; other
    systems write their own (an empty list)."""
    from app.models.game_system import GameSystem

    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        return []
    key = None
    if campaign.game_system_id is not None:
        key = await db.scalar(
            select(GameSystem.key).where(GameSystem.id == campaign.game_system_id)
        )
    name = (key or campaign.game_system or "").casefold().replace(" ", "")
    if key == "pf2e" or "pf2" in name or "pathfinder2" in name:
        return list(PF2E_ACTIVITIES)
    return []


async def _own_character(
    db: AsyncSession, campaign_id: uuid.UUID, character_id: uuid.UUID
) -> CampaignCharacter:
    character = await db.get(CampaignCharacter, character_id)
    if character is None or character.campaign_id != campaign_id:
        raise PartyError("That character isn't in this campaign.")
    return character


def _days(value) -> int:
    try:
        days = int(value)
    except (TypeError, ValueError):
        raise PartyError("Days are a whole number.") from None
    if not 0 <= days <= MAX_DAYS:
        raise PartyError(f"Days are between 0 and {MAX_DAYS}.")
    return days


async def log_downtime(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    viewer: Viewer,
    *,
    character_id: uuid.UUID,
    activity: str,
    days: int,
    session_id: uuid.UUID | None = None,
    note: str | None = None,
) -> DowntimeEntry:
    """A player logs their own character's; it waits for a GM (IS-220). A
    GM's own is approved as it is written."""
    character = await _own_character(db, campaign_id, character_id)
    if not viewer.is_gm and character.user_id != viewer.user_id:
        raise PartyError("You log downtime for your own character.", 403)
    cleaned = _clean(activity, MAX_ACTIVITY, "An activity")
    if not cleaned:
        raise PartyError("Say what they did.")
    entry = DowntimeEntry(
        campaign_id=campaign_id,
        character_id=character.id,
        session_id=await _session_in(db, campaign_id, session_id),
        activity=cleaned,
        days=_days(days),
        note=_note(note),
        status=DOWNTIME_APPROVED if viewer.is_gm else DOWNTIME_PENDING,
        approved_by=viewer.user_id if viewer.is_gm else None,
        approved_at=_now() if viewer.is_gm else None,
        created_by=viewer.user_id,
    )
    db.add(entry)
    await db.flush()
    return entry


async def get_downtime(
    db: AsyncSession, campaign_id: uuid.UUID, entry_id: uuid.UUID
) -> DowntimeEntry:
    entry = await db.get(DowntimeEntry, entry_id)
    if entry is None or entry.campaign_id != campaign_id:
        raise PartyError("That downtime isn't in this campaign.", 404)
    return entry


async def _may_change(db: AsyncSession, entry: DowntimeEntry, viewer: Viewer) -> None:
    if viewer.is_gm:
        return
    character = await db.get(CampaignCharacter, entry.character_id)
    if character is None or character.user_id != viewer.user_id:
        raise PartyError("You change only your own character's downtime.", 403)
    if entry.status != DOWNTIME_PENDING:
        raise PartyError("A GM has approved this, so only a GM can change it.", 409)


async def update_downtime(
    db: AsyncSession, entry: DowntimeEntry, viewer: Viewer, fields: dict
) -> DowntimeEntry:
    """A player edits their own while it waits; a GM edits any ("Edit
    first", IS-220)."""
    if entry.deleted_at is not None:
        raise PartyError("That downtime isn't in this campaign.", 404)
    await _may_change(db, entry, viewer)
    if "activity" in fields:
        cleaned = _clean(fields["activity"], MAX_ACTIVITY, "An activity")
        if not cleaned:
            raise PartyError("Say what they did.")
        entry.activity = cleaned
    if "days" in fields:
        entry.days = _days(fields["days"])
    if "note" in fields:
        entry.note = _note(fields["note"])
    if "session_id" in fields:
        entry.session_id = await _session_in(
            db, entry.campaign_id, fields["session_id"]
        )
    await db.flush()
    return entry


async def approve_downtime(
    db: AsyncSession, entry: DowntimeEntry, viewer: Viewer
) -> DowntimeEntry:
    if not viewer.is_gm:
        raise PartyError("Only a GM approves downtime.", 403)
    if entry.deleted_at is not None:
        raise PartyError("That downtime isn't in this campaign.", 404)
    entry.status = DOWNTIME_APPROVED
    entry.approved_by = viewer.user_id
    entry.approved_at = _now()
    await db.flush()
    return entry


async def remove_downtime(
    db: AsyncSession, entry: DowntimeEntry, viewer: Viewer, *, restore: bool = False
) -> DowntimeEntry:
    """Removed with an undo (D12): ``restore`` puts it back as it was."""
    await _may_change(db, entry, viewer)
    entry.deleted_at = None if restore else (entry.deleted_at or _now())
    await db.flush()
    return entry


async def downtime_out(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    session_id: uuid.UUID | None = None,
) -> dict:
    """Every live entry (the whole table reads each other's downtime, as
    the drawing shows), and each character's days per gap between sessions
    (IS-221)."""
    query = select(DowntimeEntry).where(
        DowntimeEntry.campaign_id == campaign_id, DowntimeEntry.deleted_at.is_(None)
    )
    if session_id is not None:
        query = query.where(DowntimeEntry.session_id == session_id)
    entries = list(
        (await db.execute(query.order_by(DowntimeEntry.created_at))).scalars().all()
    )
    roster = await load_roster(db, campaign_id)
    reader = await reader_for(
        db,
        campaign_id,
        user_id,
        {c.lore_entry_id for c in roster.characters.values()},
        roster=roster,
    )
    numbers = await _session_numbers(db, campaign_id)
    # Approved days count; days still waiting for a GM are a separate figure,
    # so a player's unapproved entry never reads as time already spent.
    totals: dict[tuple, list[int]] = {}
    for e in entries:
        key = (e.session_id, e.character_id)
        pair = totals.setdefault(key, [0, 0])
        pair[0 if e.status == DOWNTIME_APPROVED else 1] += e.days
    return {
        "activities": await activities(db, campaign_id),
        "entries": [
            {
                "id": e.id,
                "character": _character_out(reader, e.character_id),
                "session_id": e.session_id,
                "session_number": numbers.get(e.session_id),
                "activity": e.activity,
                "days": e.days,
                "note": e.note,
                "status": e.status,
                "approved_by": e.approved_by,
                "approved_at": e.approved_at,
                "created_by": e.created_by,
                "created_at": e.created_at,
            }
            for e in entries
        ],
        "totals": [
            {
                "session_id": sid,
                "session_number": numbers.get(sid),
                "character_id": char,
                "days": approved,
                "pending_days": pending,
            }
            for (sid, char), (approved, pending) in totals.items()
        ],
    }


# ── Loot's characters (D198) ─────────────────────────────────────────────────


async def played_character(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID | None,
    session_id: uuid.UUID | None,
) -> uuid.UUID | None:
    """The character *user_id* was playing at *session_id* (their pin for
    that session, else their active character); the rule migration
    ``8d4e5f6a7b8c`` gave every existing row by. None if they have none."""
    from app.models.campaign_character import SessionCharacterOverride

    if user_id is None:
        return None
    if session_id is not None:
        pinned = await db.scalar(
            select(SessionCharacterOverride.character_id)
            .join(
                CampaignCharacter,
                CampaignCharacter.id == SessionCharacterOverride.character_id,
            )
            .where(
                SessionCharacterOverride.session_id == session_id,
                SessionCharacterOverride.user_id == user_id,
                CampaignCharacter.campaign_id == campaign_id,
            )
        )
        if pinned is not None:
            return pinned
    return await db.scalar(
        select(CampaignCharacter.id)
        .where(
            CampaignCharacter.campaign_id == campaign_id,
            CampaignCharacter.user_id == user_id,
        )
        .order_by(CampaignCharacter.is_active.desc(), CampaignCharacter.position)
        .limit(1)
    )


__all__ = [
    "MAIN_PARTY_NAME",
    "PF2E_ACTIVITIES",
    "PartyError",
    "activities",
    "add_member",
    "approve_downtime",
    "create_party",
    "delete_party",
    "downtime_out",
    "ensure_main_party",
    "get_change",
    "get_downtime",
    "get_member",
    "get_party",
    "leave",
    "levels",
    "list_parties",
    "log_downtime",
    "on_active_changed",
    "parties_out",
    "played_character",
    "reader_for",
    "record_change",
    "remove_downtime",
    "reputation_out",
    "update_change",
    "update_downtime",
    "update_member",
    "update_party",
]
