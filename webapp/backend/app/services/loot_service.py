"""Business logic for the party loot ledger and XP / gold tracking (#112).

All DB access lives here so the inline campaign routes stay thin. The three
resources are deliberately independent (no cross-table invariants); the only
shared surface is :func:`compute_totals`, which aggregates all three for the
combined ledger-totals endpoint.

**Lane 8 PR 3 (D198, IS-119 to IS-121, D12).**

* Everything belongs to **characters**. A line's holder is the pool, a
  character, or an NPC's or a place's page; an award or a movement names a
  character. The old per-player columns are written alongside (the
  character's player) for one release. A request that still names a player
  gets the character that player was playing at the row's session
  (``party_service.played_character``), the same rule the migration used; a
  player with no character leaves the line in the pool and the award or
  movement with no character, the player column kept.
* **Custody** (IS-121): a line records "found" when it is written and "given"
  whenever it changes hands; a GM records "taken", "sold" or "lost".
* **Removing is undone, not confirmed** (D12): loot, XP and gold are all
  soft-deleted, and each has a restore.
* **Reading is per reader.** A holder or a linked page the reader can't see is
  named as nobody, and an unidentified item's page is named as the party
  knows it (``wiki_audience.title_for``), which is also the line's name when
  the line is linked to it.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign_character import CampaignCharacter
from app.models.lore_entry import LoreEntry
from app.models.loot import GoldLedgerEntry, LootEntry, XpAward, XpAwardScope
from app.models.party import (
    HOLDER_CHARACTER,
    HOLDER_POOL,
    LootCustody,
    Party,
)
from app.models.user import User
from app.schemas.loot import (
    CustodyIn,
    GoldCreate,
    HolderIn,
    LootCreate,
    LootTransfer,
    LootUpdate,
    XpCreate,
)


class LootError(Exception):
    """A request the ledger can't take (422 unless ``status`` says)."""

    def __init__(self, detail: str, status: int = 422):
        super().__init__(detail)
        self.detail = detail
        self.status = status


def _now() -> datetime:
    return datetime.now(timezone.utc)


# A linked character's Foundry actor follows the ledger (#1464, D373): each
# change is noted in its own transaction, and sent after the commit.


async def _note_loot(db: AsyncSession, campaign_id: uuid.UUID, character_ids) -> None:
    from app.services import foundry_ledger

    await foundry_ledger.note_loot(db, campaign_id, character_ids)


async def _note_gold(db: AsyncSession, entry: GoldLedgerEntry, sign: int) -> None:
    from app.services import foundry_ledger

    await foundry_ledger.note_gold(db, entry, sign)


@dataclass(frozen=True)
class Holder:
    kind: str = HOLDER_POOL
    character_id: uuid.UUID | None = None
    entry_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    """The legacy column: the character's player, or a player with none."""


# ── Checking what a request names ────────────────────────────────────────────


async def _character(
    db: AsyncSession, campaign_id: uuid.UUID, character_id: uuid.UUID
) -> CampaignCharacter:
    character = await db.get(CampaignCharacter, character_id)
    if character is None or character.campaign_id != campaign_id:
        raise LootError("That character isn't in this campaign.")
    return character


async def _page(
    db: AsyncSession, campaign_id: uuid.UUID, entry_id: uuid.UUID
) -> LoreEntry:
    entry = await db.get(LoreEntry, entry_id)
    if entry is None or entry.campaign_id != campaign_id or entry.deleted_at:
        raise LootError("Choose a page of this campaign's wiki.")
    return entry


async def _party(
    db: AsyncSession, campaign_id: uuid.UUID, party_id: uuid.UUID | None
) -> uuid.UUID | None:
    if party_id is None:
        return None
    party = await db.get(Party, party_id)
    if party is None or party.campaign_id != campaign_id:
        raise LootError("That party isn't in this campaign.")
    return party.id


async def resolve_holder(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    holder: HolderIn | None,
    holder_user_id: uuid.UUID | None,
    session_id: uuid.UUID | None,
) -> Holder:
    """The holder a request names: ``holder`` if it sent one, else the
    legacy ``holder_user_id`` (NULL = the pool)."""
    from app.services.party_service import played_character

    if holder is not None:
        if holder.kind == HOLDER_CHARACTER:
            character = await _character(db, campaign_id, holder.character_id)
            return Holder(HOLDER_CHARACTER, character.id, None, character.user_id)
        if holder.kind == HOLDER_POOL:
            return Holder()
        page = await _page(db, campaign_id, holder.entry_id)
        return Holder(holder.kind, None, page.id, None)
    if holder_user_id is None:
        return Holder()
    character_id = await played_character(db, campaign_id, holder_user_id, session_id)
    if character_id is None:
        return Holder(HOLDER_POOL, None, None, holder_user_id)
    return Holder(HOLDER_CHARACTER, character_id, None, holder_user_id)


def _holder_of(entry: LootEntry) -> Holder:
    return Holder(
        entry.holder_kind or HOLDER_POOL,
        entry.holder_character_id,
        entry.holder_entry_id,
        entry.holder_user_id,
    )


def _set_holder(entry: LootEntry, holder: Holder) -> None:
    entry.holder_kind = holder.kind
    entry.holder_character_id = holder.character_id
    entry.holder_entry_id = holder.entry_id
    entry.holder_user_id = holder.user_id


async def _recipient(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    character_id: uuid.UUID | None,
    member_user_id: uuid.UUID | None,
    session_id: uuid.UUID | None,
) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    """``(character_id, member_user_id)`` for an award or a movement."""
    from app.services.party_service import played_character

    if character_id is not None:
        character = await _character(db, campaign_id, character_id)
        return character.id, character.user_id
    if member_user_id is None:
        return None, None
    return (
        await played_character(db, campaign_id, member_user_id, session_id),
        member_user_id,
    )


def _custody(
    entry: LootEntry,
    event: str,
    *,
    before: Holder | None,
    after: Holder | None,
    session_id: uuid.UUID | None,
    note: str | None,
    actor_id: uuid.UUID | None,
) -> LootCustody:
    return LootCustody(
        campaign_id=entry.campaign_id,
        loot_entry_id=entry.id,
        event=event,
        from_kind=before.kind if before else None,
        from_character_id=before.character_id if before else None,
        from_entry_id=before.entry_id if before else None,
        to_kind=after.kind if after else None,
        to_character_id=after.character_id if after else None,
        to_entry_id=after.entry_id if after else None,
        session_id=session_id,
        note=(note or "").strip() or None,
        created_by_id=actor_id,
    )


# ── Loot CRUD ────────────────────────────────────────────────────────────────


async def create_loot(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    creator: User,
    data: LootCreate,
) -> LootEntry:
    holder = await resolve_holder(
        db,
        campaign_id,
        holder=data.holder,
        holder_user_id=data.holder_user_id,
        session_id=data.session_id,
    )
    entry = LootEntry(
        campaign_id=campaign_id,
        session_id=data.session_id,
        name=data.name,
        qty=data.qty,
        est_value=data.est_value,
        currency=data.currency,
        notes=data.notes,
        party_id=await _party(db, campaign_id, data.party_id),
        lore_entry_id=(await _page(db, campaign_id, data.lore_entry_id)).id
        if data.lore_entry_id
        else None,
        created_by_id=creator.id,
    )
    _set_holder(entry, holder)
    db.add(entry)
    await db.flush()
    db.add(
        _custody(
            entry,
            "found",
            before=None,
            after=holder,
            session_id=data.session_id,
            note=None,
            actor_id=creator.id,
        )
    )
    await _note_loot(db, campaign_id, [holder.character_id])
    await db.commit()
    await db.refresh(entry)
    return entry


async def list_loot(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    session_id: uuid.UUID | None = None,
    include_deleted: bool = False,
) -> list[LootEntry]:
    """Return loot for a campaign, newest first. Excludes soft-deleted by default.

    ``session_id`` restricts to entries recorded for a specific session.
    """
    stmt = select(LootEntry).where(LootEntry.campaign_id == campaign_id)
    if not include_deleted:
        stmt = stmt.where(LootEntry.deleted_at.is_(None))
    if session_id is not None:
        stmt = stmt.where(LootEntry.session_id == session_id)
    stmt = stmt.order_by(LootEntry.created_at.desc())
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_loot(db: AsyncSession, loot_id: uuid.UUID) -> LootEntry | None:
    return await db.get(LootEntry, loot_id)


async def update_loot(
    db: AsyncSession, entry: LootEntry, data: LootUpdate
) -> LootEntry:
    fields = data.model_dump(exclude_unset=True)
    if "party_id" in fields:
        entry.party_id = await _party(db, entry.campaign_id, fields.pop("party_id"))
    if "lore_entry_id" in fields:
        page = fields.pop("lore_entry_id")
        entry.lore_entry_id = (
            (await _page(db, entry.campaign_id, page)).id if page else None
        )
    for field, value in fields.items():
        setattr(entry, field, value)
    if "qty" in fields or "name" in fields:
        await _note_loot(db, entry.campaign_id, [entry.holder_character_id])
    await db.commit()
    await db.refresh(entry)
    return entry


async def transfer_loot(
    db: AsyncSession,
    entry: LootEntry,
    data: LootTransfer | uuid.UUID | None,
    *,
    actor_id: uuid.UUID | None = None,
) -> LootEntry:
    """Give a line to someone (a character, the pool, an NPC or a place),
    recording who had it (IS-121). A bare user id (or None) is the legacy
    call."""
    if not isinstance(data, LootTransfer):
        data = LootTransfer(holder_user_id=data)
    session_id = data.session_id or entry.session_id
    after = await resolve_holder(
        db,
        entry.campaign_id,
        holder=data.holder,
        holder_user_id=data.holder_user_id,
        session_id=session_id,
    )
    before = _holder_of(entry)
    _set_holder(entry, after)
    if (before.kind, before.character_id, before.entry_id) != (
        after.kind,
        after.character_id,
        after.entry_id,
    ):
        db.add(
            _custody(
                entry,
                "given",
                before=before,
                after=after,
                session_id=data.session_id,
                note=data.note,
                actor_id=actor_id,
            )
        )
        await _note_loot(
            db, entry.campaign_id, [before.character_id, after.character_id]
        )
    await db.commit()
    await db.refresh(entry)
    return entry


async def record_custody(
    db: AsyncSession,
    entry: LootEntry,
    data: CustodyIn,
    *,
    actor_id: uuid.UUID,
) -> LootCustody:
    """A GM's record of something that happened to an item: taken or given
    (which moves it), found again, sold or lost (which don't)."""
    before = _holder_of(entry)
    after = None
    if data.to is not None:
        after = await resolve_holder(
            db,
            entry.campaign_id,
            holder=data.to,
            holder_user_id=None,
            session_id=data.session_id,
        )
        if data.event in ("given", "taken", "found"):
            _set_holder(entry, after)
    row = _custody(
        entry,
        data.event,
        before=before,
        after=after,
        session_id=data.session_id,
        note=data.note,
        actor_id=actor_id,
    )
    db.add(row)
    await _note_loot(
        db,
        entry.campaign_id,
        [before.character_id, entry.holder_character_id],
    )
    await db.commit()
    await db.refresh(row)
    return row


async def soft_delete_loot(db: AsyncSession, entry: LootEntry) -> None:
    """Mark a loot entry deleted (recoverable). Idempotent."""
    if entry.deleted_at is None:
        entry.deleted_at = _now()
        await _note_loot(db, entry.campaign_id, [entry.holder_character_id])
        await db.commit()


async def restore_loot(db: AsyncSession, entry: LootEntry) -> LootEntry:
    """The undo of removing it (D12): back as it was."""
    was_deleted = entry.deleted_at is not None
    entry.deleted_at = None
    if was_deleted:
        await _note_loot(db, entry.campaign_id, [entry.holder_character_id])
    await db.commit()
    await db.refresh(entry)
    return entry


# ── XP ───────────────────────────────────────────────────────────────────────


async def create_xp(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    creator: User,
    data: XpCreate,
) -> XpAward:
    character_id, member_user_id = (None, None)
    if data.scope == XpAwardScope.member:
        character_id, member_user_id = await _recipient(
            db,
            campaign_id,
            character_id=data.character_id,
            member_user_id=data.member_user_id,
            session_id=data.session_id,
        )
    award = XpAward(
        campaign_id=campaign_id,
        session_id=data.session_id,
        amount=data.amount,
        scope=data.scope,
        member_user_id=member_user_id,
        character_id=character_id,
        party_id=await _party(db, campaign_id, data.party_id),
        note=data.note,
        created_by_id=creator.id,
    )
    db.add(award)
    await db.commit()
    await db.refresh(award)
    return award


async def _with_names(db: AsyncSession, rows: list) -> list:
    """*rows* with ``character_name``, so one for somebody who has left the
    campaign or the party still says whose it was."""
    ids = {r.character_id for r in rows} - {None}
    names = {}
    if ids:
        found = await db.execute(
            select(CampaignCharacter.id, CampaignCharacter.name).where(
                CampaignCharacter.id.in_(ids)
            )
        )
        names = {row.id: row.name for row in found}
    for row in rows:
        row.character_name = names.get(row.character_id)
    return rows


async def list_xp(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    session_id: uuid.UUID | None = None,
) -> list[XpAward]:
    stmt = select(XpAward).where(
        XpAward.campaign_id == campaign_id, XpAward.deleted_at.is_(None)
    )
    if session_id is not None:
        stmt = stmt.where(XpAward.session_id == session_id)
    stmt = stmt.order_by(XpAward.created_at.desc())
    result = await db.execute(stmt)
    return await _with_names(db, list(result.scalars().all()))


async def get_xp(db: AsyncSession, xp_id: uuid.UUID) -> XpAward | None:
    return await db.get(XpAward, xp_id)


async def delete_xp(db: AsyncSession, award: XpAward) -> None:
    """Removed with an undo (D12). Idempotent."""
    if award.deleted_at is None:
        award.deleted_at = _now()
        await db.commit()


async def restore_xp(db: AsyncSession, award: XpAward) -> XpAward:
    award.deleted_at = None
    await db.commit()
    await db.refresh(award)
    return award


# ── Gold ─────────────────────────────────────────────────────────────────────


async def create_gold(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    creator: User,
    data: GoldCreate,
) -> GoldLedgerEntry:
    character_id, member_user_id = await _recipient(
        db,
        campaign_id,
        character_id=data.character_id,
        member_user_id=data.member_user_id,
        session_id=data.session_id,
    )
    entry = GoldLedgerEntry(
        campaign_id=campaign_id,
        session_id=data.session_id,
        amount=data.amount,
        currency=data.currency,
        description=data.description,
        member_user_id=member_user_id,
        character_id=character_id,
        party_id=await _party(db, campaign_id, data.party_id),
        created_by_id=creator.id,
    )
    db.add(entry)
    await db.flush()
    await _note_gold(db, entry, +1)
    await db.commit()
    await db.refresh(entry)
    return entry


async def list_gold(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    session_id: uuid.UUID | None = None,
) -> list[GoldLedgerEntry]:
    stmt = select(GoldLedgerEntry).where(
        GoldLedgerEntry.campaign_id == campaign_id,
        GoldLedgerEntry.deleted_at.is_(None),
    )
    if session_id is not None:
        stmt = stmt.where(GoldLedgerEntry.session_id == session_id)
    stmt = stmt.order_by(GoldLedgerEntry.created_at.desc())
    result = await db.execute(stmt)
    return await _with_names(db, list(result.scalars().all()))


async def get_gold(db: AsyncSession, gold_id: uuid.UUID) -> GoldLedgerEntry | None:
    return await db.get(GoldLedgerEntry, gold_id)


async def delete_gold(db: AsyncSession, entry: GoldLedgerEntry) -> None:
    """Removed with an undo (D12). Idempotent, also for two at once: the row is
    read again under a lock, so Foundry is told once (#1599)."""
    await db.refresh(entry, with_for_update=True)
    if entry.deleted_at is None:
        entry.deleted_at = _now()
        await _note_gold(db, entry, -1)
        await db.commit()


async def restore_gold(db: AsyncSession, entry: GoldLedgerEntry) -> GoldLedgerEntry:
    await db.refresh(entry, with_for_update=True)
    was_deleted = entry.deleted_at is not None
    entry.deleted_at = None
    if was_deleted:
        await _note_gold(db, entry, +1)
    await db.commit()
    await db.refresh(entry)
    return entry


# ── Reading, per reader ──────────────────────────────────────────────────────


class LedgerReader:
    """What one reader may see of the pages and characters a ledger names."""

    def __init__(self, reader, party_names: dict[uuid.UUID, str] | None = None):
        self._reader = reader
        #: What the party calls each unidentified item these lines link to,
        #: including one whose page the reader can't open. Empty for a GM.
        self.party_names = party_names or {}

    @property
    def viewer(self):
        return self._reader.viewer

    def page(self, entry_id: uuid.UUID | None) -> dict | None:
        return self._reader.page(entry_id)

    def holder(self, kind, character_id, entry_id) -> dict | None:
        if kind is None:
            return None
        if kind == HOLDER_CHARACTER:
            character = self._reader.roster.characters.get(character_id)
            if character is None:
                # The character is gone: the line is the pool's now.
                return {"kind": HOLDER_POOL}
            return {
                "kind": kind,
                "character_id": character.id,
                "name": character.name,
            }
        if kind == HOLDER_POOL:
            return {"kind": kind}
        page = self.page(entry_id)
        if page is None:
            # An NPC or a place this reader can't see: held by someone.
            return {"kind": kind}
        return {"kind": kind, "entry_id": page["id"], "name": page["title"]}


async def ledger_reader(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    entries: list[LootEntry],
    custody: list[LootCustody] = (),
) -> LedgerReader:
    from app.services.party_service import reader_for

    ids = {e.holder_entry_id for e in entries} | {e.lore_entry_id for e in entries}
    for row in custody:
        ids |= {row.from_entry_id, row.to_entry_id, row.lore_entry_id}
    reader = await reader_for(db, campaign_id, user_id, ids)
    party_names = {}
    linked = {e.lore_entry_id for e in entries} - {None}
    if linked and not reader.viewer.is_gm:
        from app.services.wiki_audience import is_unidentified

        rows = await db.execute(
            select(LoreEntry.id, LoreEntry.player_title, LoreEntry.identified_at).where(
                LoreEntry.id.in_(linked), LoreEntry.campaign_id == campaign_id
            )
        )
        party_names = {r.id: r.player_title for r in rows if is_unidentified(r)}
    return LedgerReader(reader, party_names)


def loot_view(entry: LootEntry, reader: LedgerReader) -> dict:
    """A line as *reader* reads it (the legacy fields and the new ones)."""
    page = reader.page(entry.lore_entry_id)
    # The party knows an unidentified item by the name its page gives it
    # (IS-122), whether or not this reader can open that page (#1627).
    name = reader.party_names.get(entry.lore_entry_id, entry.name)
    return {
        "id": entry.id,
        "campaign_id": entry.campaign_id,
        "session_id": entry.session_id,
        "name": name,
        "qty": entry.qty,
        "est_value": entry.est_value,
        "currency": entry.currency,
        "holder_user_id": entry.holder_user_id,
        "notes": entry.notes,
        "created_by_id": entry.created_by_id,
        "created_at": entry.created_at,
        "updated_at": entry.updated_at,
        "holder": reader.holder(
            entry.holder_kind or HOLDER_POOL,
            entry.holder_character_id,
            entry.holder_entry_id,
        ),
        "party_id": entry.party_id,
        "page": page,
        "deleted_at": entry.deleted_at,
    }


async def loot_views(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    entries: list[LootEntry],
) -> list[dict]:
    reader = await ledger_reader(db, campaign_id, user_id, entries)
    return [loot_view(e, reader) for e in entries]


async def custody_for(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    loot_entry_id: uuid.UUID | None = None,
    lore_entry_id: uuid.UUID | None = None,
) -> list[dict]:
    """ "Who has had it" (IS-121): one line's, or an item page's (its own
    rows and those of every line linked to it), oldest first."""
    if lore_entry_id is not None:
        lines = select(LootEntry.id).where(LootEntry.lore_entry_id == lore_entry_id)
        where = or_(
            LootCustody.lore_entry_id == lore_entry_id,
            LootCustody.loot_entry_id.in_(lines),
        )
    else:
        where = LootCustody.loot_entry_id == loot_entry_id
    rows = list(
        (
            await db.execute(
                select(LootCustody)
                .where(
                    LootCustody.campaign_id == campaign_id,
                    where,
                    # Not a line taken back: it says nobody had it (#1599).
                    or_(
                        LootCustody.loot_entry_id.is_(None),
                        LootCustody.loot_entry_id.in_(
                            select(LootEntry.id).where(LootEntry.deleted_at.is_(None))
                        ),
                    ),
                )
                .order_by(LootCustody.created_at)
            )
        )
        .scalars()
        .all()
    )
    reader = await ledger_reader(db, campaign_id, user_id, [], rows)
    return [
        {
            "id": r.id,
            "loot_entry_id": r.loot_entry_id,
            "lore_entry_id": r.lore_entry_id,
            "event": r.event,
            "from_holder": reader.holder(
                r.from_kind, r.from_character_id, r.from_entry_id
            ),
            "to_holder": reader.holder(r.to_kind, r.to_character_id, r.to_entry_id),
            "session_id": r.session_id,
            "note": r.note,
            "created_at": r.created_at,
        }
        for r in rows
    ]


# ── Totals ───────────────────────────────────────────────────────────────────


async def compute_totals(db: AsyncSession, campaign_id: uuid.UUID) -> dict:
    """Aggregate XP, loot, and gold for a campaign into the combined-totals shape.

    XP: party-scope awards are reported as a single ``party_xp`` pool; member
    awards are summed per member (``per_member``) and, since D198, per
    character (``per_character``). Party awards are deliberately *not* split
    across members — how a party award is divided is a table convention, so we
    keep the two pools separate and unambiguous.

    Loot: active (non-deleted) entries grouped into the party pool
    (holder NULL) and per holder, with a row count and summed quantity each;
    ``per_character`` groups the lines characters hold.

    Gold: signed sum overall (``total``), the party fund (member NULL), and a
    per-member (and per-character) balance.

    A removed row (D12) counts for nothing until it is put back.
    """
    # ── XP ──
    party_xp = 0
    xp_per_member: dict[uuid.UUID, int] = {}
    xp_per_character: dict[uuid.UUID, int] = {}
    for award in (
        (
            await db.execute(
                select(XpAward).where(
                    XpAward.campaign_id == campaign_id, XpAward.deleted_at.is_(None)
                )
            )
        )
        .scalars()
        .all()
    ):
        if award.scope == XpAwardScope.member and (
            award.member_user_id is not None or award.character_id is not None
        ):
            if award.member_user_id is not None:
                xp_per_member[award.member_user_id] = (
                    xp_per_member.get(award.member_user_id, 0) + award.amount
                )
            if award.character_id is not None:
                xp_per_character[award.character_id] = (
                    xp_per_character.get(award.character_id, 0) + award.amount
                )
        else:
            party_xp += award.amount

    # ── Loot ──
    party_pool = {"count": 0, "qty": 0}
    loot_per_holder: dict[uuid.UUID, dict[str, int]] = {}
    loot_per_character: dict[uuid.UUID, dict[str, int]] = {}
    for entry in (
        (
            await db.execute(
                select(LootEntry).where(
                    LootEntry.campaign_id == campaign_id,
                    LootEntry.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    ):
        bucket = (
            party_pool
            if entry.holder_user_id is None
            else loot_per_holder.setdefault(
                entry.holder_user_id, {"count": 0, "qty": 0}
            )
        )
        bucket["count"] += 1
        bucket["qty"] += entry.qty
        if entry.holder_kind == HOLDER_CHARACTER and entry.holder_character_id:
            mine = loot_per_character.setdefault(
                entry.holder_character_id, {"count": 0, "qty": 0}
            )
            mine["count"] += 1
            mine["qty"] += entry.qty

    # ── Gold ──
    total = Decimal(0)
    party_fund = Decimal(0)
    gold_per_member: dict[uuid.UUID, Decimal] = {}
    gold_per_character: dict[uuid.UUID, Decimal] = {}
    for gold in (
        (
            await db.execute(
                select(GoldLedgerEntry).where(
                    GoldLedgerEntry.campaign_id == campaign_id,
                    GoldLedgerEntry.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    ):
        amount = gold.amount if gold.amount is not None else Decimal(0)
        total += amount
        if gold.member_user_id is None and gold.character_id is None:
            party_fund += amount
        if gold.member_user_id is not None:
            gold_per_member[gold.member_user_id] = (
                gold_per_member.get(gold.member_user_id, Decimal(0)) + amount
            )
        if gold.character_id is not None:
            gold_per_character[gold.character_id] = (
                gold_per_character.get(gold.character_id, Decimal(0)) + amount
            )

    return {
        "xp": {
            "party_xp": party_xp,
            "per_member": xp_per_member,
            "per_character": xp_per_character,
        },
        "loot": {
            "party_pool": party_pool,
            "per_holder": loot_per_holder,
            "per_character": loot_per_character,
        },
        "gold": {
            "total": total,
            "party_fund": party_fund,
            "per_member": gold_per_member,
            "per_character": gold_per_character,
        },
    }
