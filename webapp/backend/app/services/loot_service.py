"""Business logic for the party loot ledger and XP / gold tracking (#112).

All DB access lives here so the inline campaign routes stay thin. The three
resources are deliberately independent (no cross-table invariants); the only
shared surface is :func:`compute_totals`, which aggregates all three for the
combined ledger-totals endpoint.
"""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.loot import GoldLedgerEntry, LootEntry, XpAward, XpAwardScope
from app.models.user import User
from app.schemas.loot import GoldCreate, LootCreate, LootUpdate, XpCreate


# ── Loot CRUD ────────────────────────────────────────────────────────────────


async def create_loot(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    creator: User,
    data: LootCreate,
) -> LootEntry:
    entry = LootEntry(
        campaign_id=campaign_id,
        session_id=data.session_id,
        name=data.name,
        qty=data.qty,
        est_value=data.est_value,
        currency=data.currency,
        holder_user_id=data.holder_user_id,
        notes=data.notes,
        created_by_id=creator.id,
    )
    db.add(entry)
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
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(entry, field, value)
    await db.commit()
    await db.refresh(entry)
    return entry


async def transfer_loot(
    db: AsyncSession, entry: LootEntry, holder_user_id: uuid.UUID | None
) -> LootEntry:
    """Move an item to a member (``holder_user_id``) or the party pool (None)."""
    entry.holder_user_id = holder_user_id
    await db.commit()
    await db.refresh(entry)
    return entry


async def soft_delete_loot(db: AsyncSession, entry: LootEntry) -> None:
    """Mark a loot entry deleted (recoverable). Idempotent."""
    if entry.deleted_at is None:
        entry.deleted_at = datetime.now(timezone.utc)
        await db.commit()


# ── XP ───────────────────────────────────────────────────────────────────────


async def create_xp(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    creator: User,
    data: XpCreate,
) -> XpAward:
    award = XpAward(
        campaign_id=campaign_id,
        session_id=data.session_id,
        amount=data.amount,
        scope=data.scope,
        member_user_id=data.member_user_id,
        note=data.note,
        created_by_id=creator.id,
    )
    db.add(award)
    await db.commit()
    await db.refresh(award)
    return award


async def list_xp(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    session_id: uuid.UUID | None = None,
) -> list[XpAward]:
    stmt = select(XpAward).where(XpAward.campaign_id == campaign_id)
    if session_id is not None:
        stmt = stmt.where(XpAward.session_id == session_id)
    stmt = stmt.order_by(XpAward.created_at.desc())
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_xp(db: AsyncSession, xp_id: uuid.UUID) -> XpAward | None:
    return await db.get(XpAward, xp_id)


async def delete_xp(db: AsyncSession, award: XpAward) -> None:
    await db.delete(award)
    await db.commit()


# ── Gold ─────────────────────────────────────────────────────────────────────


async def create_gold(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    creator: User,
    data: GoldCreate,
) -> GoldLedgerEntry:
    entry = GoldLedgerEntry(
        campaign_id=campaign_id,
        session_id=data.session_id,
        amount=data.amount,
        currency=data.currency,
        description=data.description,
        member_user_id=data.member_user_id,
        created_by_id=creator.id,
    )
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return entry


async def list_gold(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    session_id: uuid.UUID | None = None,
) -> list[GoldLedgerEntry]:
    stmt = select(GoldLedgerEntry).where(GoldLedgerEntry.campaign_id == campaign_id)
    if session_id is not None:
        stmt = stmt.where(GoldLedgerEntry.session_id == session_id)
    stmt = stmt.order_by(GoldLedgerEntry.created_at.desc())
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_gold(db: AsyncSession, gold_id: uuid.UUID) -> GoldLedgerEntry | None:
    return await db.get(GoldLedgerEntry, gold_id)


async def delete_gold(db: AsyncSession, entry: GoldLedgerEntry) -> None:
    await db.delete(entry)
    await db.commit()


# ── Totals ───────────────────────────────────────────────────────────────────


async def compute_totals(db: AsyncSession, campaign_id: uuid.UUID) -> dict:
    """Aggregate XP, loot, and gold for a campaign into the combined-totals shape.

    XP: party-scope awards are reported as a single ``party_xp`` pool; member
    awards are summed per member (``per_member``). Party awards are deliberately
    *not* split across members — how a party award is divided is a table
    convention, so we keep the two pools separate and unambiguous.

    Loot: active (non-deleted) entries grouped into the party pool
    (holder NULL) and per holder, with a row count and summed quantity each.

    Gold: signed sum overall (``total``), the party fund (member NULL), and a
    per-member balance.
    """
    # ── XP ──
    party_xp = 0
    xp_per_member: dict[uuid.UUID, int] = {}
    for award in (
        (await db.execute(select(XpAward).where(XpAward.campaign_id == campaign_id)))
        .scalars()
        .all()
    ):
        if award.scope == XpAwardScope.member and award.member_user_id is not None:
            xp_per_member[award.member_user_id] = (
                xp_per_member.get(award.member_user_id, 0) + award.amount
            )
        else:
            party_xp += award.amount

    # ── Loot ──
    party_pool = {"count": 0, "qty": 0}
    loot_per_holder: dict[uuid.UUID, dict[str, int]] = {}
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

    # ── Gold ──
    total = Decimal(0)
    party_fund = Decimal(0)
    gold_per_member: dict[uuid.UUID, Decimal] = {}
    for gold in (
        (
            await db.execute(
                select(GoldLedgerEntry).where(
                    GoldLedgerEntry.campaign_id == campaign_id
                )
            )
        )
        .scalars()
        .all()
    ):
        amount = gold.amount if gold.amount is not None else Decimal(0)
        total += amount
        if gold.member_user_id is None:
            party_fund += amount
        else:
            gold_per_member[gold.member_user_id] = (
                gold_per_member.get(gold.member_user_id, Decimal(0)) + amount
            )

    return {
        "xp": {"party_xp": party_xp, "per_member": xp_per_member},
        "loot": {"party_pool": party_pool, "per_holder": loot_per_holder},
        "gold": {
            "total": total,
            "party_fund": party_fund,
            "per_member": gold_per_member,
        },
    }
