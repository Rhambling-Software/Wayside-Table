"""Loot, XP and gold.

Part of what was one file, ``campaigns.py`` (#1669). Mounted under
``/api/campaigns`` with the others.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_campaign_member, require_gm
from app.database import get_db
from app.models.campaign import Campaign, MemberRole
from app.models.user import User
from app.routers.campaign_common import _member_role, _validate_session_in_campaign
from app.routers.lore_common import _not_shared, _page_reader
from app.schemas.loot import (
    CustodyIn,
    CustodyOut,
    GoldCreate,
    GoldResponse,
    LedgerTotals,
    LootCreate,
    LootResponse,
    LootTransfer,
    LootUpdate,
    XpCreate,
    XpResponse,
)
from app.services import loot_service, lore_service, wiki_audience


router = APIRouter()


async def _require_can_add_ledger(
    db: AsyncSession, campaign_id: uuid.UUID, user: User
) -> bool:
    """Authorise a ledger create. Returns True if the caller is the GM.

    GMs may always add. Players may add only when ``players_can_add_loot`` is on.
    Raises 403 otherwise.
    """
    role = await _member_role(db, campaign_id, user.id)
    if role == MemberRole.gm:
        return True
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None or not campaign.players_can_add_loot:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="In this campaign, only GMs add ledger entries.",
        )
    return False


async def _require_can_modify_ledger(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user: User,
    created_by_id: uuid.UUID | None,
) -> None:
    """Authorise an update/delete/transfer. GM always; otherwise creator only."""
    role = await _member_role(db, campaign_id, user.id)
    if role == MemberRole.gm:
        return
    if created_by_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can change only the ledger entries you added.",
        )


# ── Loot ──
#
# Lane 8 PR 3 (D198, IS-119 to IS-121): a line's holder is a character, the
# pool, an NPC or a place; every response is read for its reader (a holder or
# a page they can't see is nobody), and removing is undone (D12).


def _loot_error(exc: loot_service.LootError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.detail)


async def _loot_or_404(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    loot_id: uuid.UUID,
    *,
    deleted: bool = False,
):
    entry = await loot_service.get_loot(db, loot_id)
    if (
        entry is None
        or entry.campaign_id != campaign_id
        or (entry.deleted_at is not None) != deleted
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that loot entry. Check the link and try again.",
        )
    return entry


async def _loot_out(db: AsyncSession, entry, user: User) -> LootResponse:
    views = await loot_service.loot_views(db, entry.campaign_id, user.id, [entry])
    return LootResponse.model_validate(views[0])


@router.get("/{campaign_id}/loot", response_model=list[LootResponse])
async def list_loot(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[LootResponse]:
    entries = await loot_service.list_loot(db, campaign_id)
    views = await loot_service.loot_views(db, campaign_id, current_user.id, entries)
    return [LootResponse.model_validate(v) for v in views]


@router.post(
    "/{campaign_id}/loot",
    response_model=LootResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_loot(
    campaign_id: uuid.UUID,
    data: LootCreate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LootResponse:
    await _require_can_add_ledger(db, campaign_id, current_user)
    await _validate_session_in_campaign(db, campaign_id, data.session_id)
    try:
        entry = await loot_service.create_loot(db, campaign_id, current_user, data)
    except loot_service.LootError as exc:
        raise _loot_error(exc) from None
    return await _loot_out(db, entry, current_user)


@router.patch("/{campaign_id}/loot/{loot_id}", response_model=LootResponse)
async def update_loot(
    campaign_id: uuid.UUID,
    loot_id: uuid.UUID,
    data: LootUpdate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LootResponse:
    entry = await _loot_or_404(db, campaign_id, loot_id)
    await _require_can_modify_ledger(db, campaign_id, current_user, entry.created_by_id)
    await _validate_session_in_campaign(db, campaign_id, data.session_id)
    try:
        updated = await loot_service.update_loot(db, entry, data)
    except loot_service.LootError as exc:
        raise _loot_error(exc) from None
    return await _loot_out(db, updated, current_user)


@router.post("/{campaign_id}/loot/{loot_id}/transfer", response_model=LootResponse)
async def transfer_loot(
    campaign_id: uuid.UUID,
    loot_id: uuid.UUID,
    data: LootTransfer,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LootResponse:
    entry = await _loot_or_404(db, campaign_id, loot_id)
    await _require_can_modify_ledger(db, campaign_id, current_user, entry.created_by_id)
    await _validate_session_in_campaign(db, campaign_id, data.session_id)
    try:
        updated = await loot_service.transfer_loot(
            db, entry, data, actor_id=current_user.id
        )
    except loot_service.LootError as exc:
        raise _loot_error(exc) from None
    return await _loot_out(db, updated, current_user)


@router.delete("/{campaign_id}/loot/{loot_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_loot(
    campaign_id: uuid.UUID,
    loot_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    entry = await _loot_or_404(db, campaign_id, loot_id)
    await _require_can_modify_ledger(db, campaign_id, current_user, entry.created_by_id)
    await loot_service.soft_delete_loot(db, entry)


@router.post("/{campaign_id}/loot/{loot_id}/restore", response_model=LootResponse)
async def restore_loot(
    campaign_id: uuid.UUID,
    loot_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LootResponse:
    """The undo of removing a line (D12): whoever may remove it."""
    entry = await _loot_or_404(db, campaign_id, loot_id, deleted=True)
    await _require_can_modify_ledger(db, campaign_id, current_user, entry.created_by_id)
    return await _loot_out(db, await loot_service.restore_loot(db, entry), current_user)


@router.get("/{campaign_id}/loot/{loot_id}/custody", response_model=list[CustodyOut])
async def list_loot_custody(
    campaign_id: uuid.UUID,
    loot_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[CustodyOut]:
    """ "Who has had it" (IS-121), oldest first."""
    await _loot_or_404(db, campaign_id, loot_id)
    rows = await loot_service.custody_for(
        db, campaign_id, current_user.id, loot_entry_id=loot_id
    )
    return [CustodyOut.model_validate(r) for r in rows]


@router.post(
    "/{campaign_id}/loot/{loot_id}/custody",
    response_model=CustodyOut,
    status_code=status.HTTP_201_CREATED,
)
async def record_loot_custody(
    campaign_id: uuid.UUID,
    loot_id: uuid.UUID,
    data: CustodyIn,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CustodyOut:
    """A GM records something that happened to an item: taken, sold, lost."""
    entry = await _loot_or_404(db, campaign_id, loot_id)
    await _validate_session_in_campaign(db, campaign_id, data.session_id)
    try:
        row = await loot_service.record_custody(
            db, entry, data, actor_id=current_user.id
        )
    except loot_service.LootError as exc:
        raise _loot_error(exc) from None
    rows = await loot_service.custody_for(
        db, campaign_id, current_user.id, loot_entry_id=loot_id
    )
    return CustodyOut.model_validate(next(r for r in rows if r["id"] == row.id))


@router.get("/{campaign_id}/lore/{entry_id}/custody", response_model=list[CustodyOut])
async def list_item_page_custody(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[CustodyOut]:
    """An item page's "Who has had it": its lines' records (IS-121)."""
    reader = await _page_reader(db, campaign_id, current_user.id)
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )
    if not wiki_audience.can_see_page(reader.viewer, entry):
        raise _not_shared()
    rows = await loot_service.custody_for(
        db, campaign_id, current_user.id, lore_entry_id=entry_id
    )
    return [CustodyOut.model_validate(r) for r in rows]


# ── XP ──


async def _xp_or_404(db, campaign_id, xp_id, *, deleted: bool = False):
    award = await loot_service.get_xp(db, xp_id)
    if (
        award is None
        or award.campaign_id != campaign_id
        or (award.deleted_at is not None) != deleted
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that XP award. Check the link and try again.",
        )
    return award


@router.get("/{campaign_id}/xp", response_model=list[XpResponse])
async def list_xp(
    campaign_id: uuid.UUID,
    _user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[XpResponse]:
    awards = await loot_service.list_xp(db, campaign_id)
    return [XpResponse.model_validate(a) for a in awards]


@router.post(
    "/{campaign_id}/xp",
    response_model=XpResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_xp(
    campaign_id: uuid.UUID,
    data: XpCreate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> XpResponse:
    """Award XP: the GMs' alone (D241), whatever ``players_can_add_loot``
    says. That setting covers items and gold only; so do removing and
    restoring an award."""
    await _validate_session_in_campaign(db, campaign_id, data.session_id)
    try:
        award = await loot_service.create_xp(db, campaign_id, current_user, data)
    except loot_service.LootError as exc:
        raise _loot_error(exc) from None
    return XpResponse.model_validate(award)


@router.delete("/{campaign_id}/xp/{xp_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_xp(
    campaign_id: uuid.UUID,
    xp_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    award = await _xp_or_404(db, campaign_id, xp_id)
    await loot_service.delete_xp(db, award)


@router.post("/{campaign_id}/xp/{xp_id}/restore", response_model=XpResponse)
async def restore_xp(
    campaign_id: uuid.UUID,
    xp_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> XpResponse:
    """The undo of removing an award (D12)."""
    award = await _xp_or_404(db, campaign_id, xp_id, deleted=True)
    return XpResponse.model_validate(await loot_service.restore_xp(db, award))


# ── Gold ──


async def _gold_or_404(db, campaign_id, gold_id, *, deleted: bool = False):
    entry = await loot_service.get_gold(db, gold_id)
    if (
        entry is None
        or entry.campaign_id != campaign_id
        or (entry.deleted_at is not None) != deleted
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that gold entry. Check the link and try again.",
        )
    return entry


@router.get("/{campaign_id}/gold", response_model=list[GoldResponse])
async def list_gold(
    campaign_id: uuid.UUID,
    _user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[GoldResponse]:
    entries = await loot_service.list_gold(db, campaign_id)
    return [GoldResponse.model_validate(e) for e in entries]


@router.post(
    "/{campaign_id}/gold",
    response_model=GoldResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_gold(
    campaign_id: uuid.UUID,
    data: GoldCreate,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> GoldResponse:
    await _require_can_add_ledger(db, campaign_id, current_user)
    await _validate_session_in_campaign(db, campaign_id, data.session_id)
    try:
        entry = await loot_service.create_gold(db, campaign_id, current_user, data)
    except loot_service.LootError as exc:
        raise _loot_error(exc) from None
    return GoldResponse.model_validate(entry)


@router.delete("/{campaign_id}/gold/{gold_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_gold(
    campaign_id: uuid.UUID,
    gold_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    entry = await _gold_or_404(db, campaign_id, gold_id)
    await _require_can_modify_ledger(db, campaign_id, current_user, entry.created_by_id)
    await loot_service.delete_gold(db, entry)


@router.post("/{campaign_id}/gold/{gold_id}/restore", response_model=GoldResponse)
async def restore_gold(
    campaign_id: uuid.UUID,
    gold_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> GoldResponse:
    """The undo of removing a movement (D12)."""
    entry = await _gold_or_404(db, campaign_id, gold_id, deleted=True)
    await _require_can_modify_ledger(db, campaign_id, current_user, entry.created_by_id)
    return GoldResponse.model_validate(await loot_service.restore_gold(db, entry))


# ── Combined totals ──


@router.get("/{campaign_id}/loot-totals", response_model=LedgerTotals)
async def get_ledger_totals(
    campaign_id: uuid.UUID,
    _user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> LedgerTotals:
    totals = await loot_service.compute_totals(db, campaign_id)
    return LedgerTotals.model_validate(totals)
