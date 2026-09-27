"""The party's server (lane 8 PR 3, #734): parties and who has been in them,
where they stand, and downtime. Mounted under ``/api/campaigns``.

Every member reads; the GM writes parties, membership and reputation; a player
logs their own character's downtime, which waits for a GM (IS-220). The rules
are :mod:`app.services.party_service`'s; this module only translates.
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_campaign_member, require_gm
from app.database import get_db
from app.models.user import User
from app.services import party_service
from app.services.audience_service import load_roster
from app.services.party_service import PartyError

router = APIRouter(tags=["parties"])


def _raise(exc: PartyError):
    raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


# ── Bodies ───────────────────────────────────────────────────────────────────


class PartyIn(BaseModel):
    name: str = Field(max_length=200)
    lore_entry_id: uuid.UUID | None = None
    home_entry_id: uuid.UUID | None = None


class PartyPatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    lore_entry_id: uuid.UUID | None = None
    home_entry_id: uuid.UUID | None = None


class MemberIn(BaseModel):
    """Put someone in a party; someone in another party is moved (IS-110),
    that membership ending with ``left_reason``."""

    character_id: uuid.UUID | None = None
    lore_entry_id: uuid.UUID | None = None
    role: Literal["member", "companion", "hireling", "mount", "vehicle"] = "member"
    session_id: uuid.UUID | None = None
    joined_reason: Literal["joined", "swapped"] = "joined"
    left_reason: Literal["left", "retired", "died", "captured", "swapped"] = "left"
    place_entry_id: uuid.UUID | None = None
    of_character_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=2000)


class MemberPatch(BaseModel):
    role: Literal["member", "companion", "hireling", "mount", "vehicle"] | None = None
    joined_session_id: uuid.UUID | None = None
    joined_reason: Literal["joined", "swapped"] | None = None
    left_session_id: uuid.UUID | None = None
    left_reason: Literal["left", "retired", "died", "captured", "swapped"] | None = (
        None
    )
    place_entry_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=2000)
    current: bool | None = None
    """``true`` puts someone who left back (the undo of leaving)."""


class LeaveIn(BaseModel):
    session_id: uuid.UUID | None = None
    reason: Literal["left", "retired", "died", "captured", "swapped"] = "left"
    note: str | None = Field(default=None, max_length=2000)


class ReputationAudience(BaseModel):
    kind: Literal["table", "party", "gm"] = "table"
    party_id: uuid.UUID | None = None


class ReputationIn(BaseModel):
    org_entry_id: uuid.UUID
    level_position: int = Field(ge=1)
    party_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=2000)
    audience: ReputationAudience | None = None


class ReputationPatch(BaseModel):
    level_position: int | None = Field(default=None, ge=1)
    session_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=2000)
    audience: ReputationAudience | None = None


class DowntimeIn(BaseModel):
    character_id: uuid.UUID
    activity: str = Field(max_length=200)
    days: int = Field(ge=0)
    session_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=2000)


class DowntimePatch(BaseModel):
    activity: str | None = Field(default=None, max_length=200)
    days: int | None = Field(default=None, ge=0)
    session_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=2000)


# ── Parties ──────────────────────────────────────────────────────────────────


async def _one(db, campaign_id, user_id, party_id) -> dict:
    return next(
        p
        for p in await party_service.parties_out(db, campaign_id, user_id)
        if p["id"] == party_id
    )


@router.get("/{campaign_id}/parties")
async def list_parties(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    """Every party, with who is in it and who has been (IS-107 to IS-111)."""
    return await party_service.parties_out(db, campaign_id, current_user.id)


@router.post("/{campaign_id}/parties", status_code=status.HTTP_201_CREATED)
async def create_party(
    campaign_id: uuid.UUID,
    body: PartyIn,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    try:
        party = await party_service.create_party(
            db,
            campaign_id,
            name=body.name,
            lore_entry_id=body.lore_entry_id,
            home_entry_id=body.home_entry_id,
        )
    except PartyError as exc:
        _raise(exc)
    return await _one(db, campaign_id, current_user.id, party.id)


@router.patch("/{campaign_id}/parties/{party_id}")
async def update_party(
    campaign_id: uuid.UUID,
    party_id: uuid.UUID,
    body: PartyPatch,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    try:
        party = await party_service.get_party(db, campaign_id, party_id)
        await party_service.update_party(db, party, body.model_dump(exclude_unset=True))
    except PartyError as exc:
        _raise(exc)
    return await _one(db, campaign_id, current_user.id, party_id)


@router.delete(
    "/{campaign_id}/parties/{party_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_party(
    campaign_id: uuid.UUID,
    party_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    try:
        party = await party_service.get_party(db, campaign_id, party_id)
        await party_service.delete_party(db, party)
    except PartyError as exc:
        _raise(exc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{campaign_id}/parties/{party_id}/members", status_code=status.HTTP_201_CREATED
)
async def add_party_member(
    campaign_id: uuid.UUID,
    party_id: uuid.UUID,
    body: MemberIn,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Put someone in the party, or move them here from another (IS-110)."""
    try:
        party = await party_service.get_party(db, campaign_id, party_id)
        await party_service.add_member(db, party, **body.model_dump())
    except PartyError as exc:
        _raise(exc)
    return await _one(db, campaign_id, current_user.id, party_id)


@router.patch("/{campaign_id}/parties/{party_id}/members/{member_id}")
async def update_party_member(
    campaign_id: uuid.UUID,
    party_id: uuid.UUID,
    member_id: uuid.UUID,
    body: MemberPatch,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    try:
        party = await party_service.get_party(db, campaign_id, party_id)
        member = await party_service.get_member(db, party, member_id)
        await party_service.update_member(
            db,
            member,
            campaign_id=campaign_id,
            fields=body.model_dump(exclude_unset=True),
        )
    except PartyError as exc:
        _raise(exc)
    return await _one(db, campaign_id, current_user.id, party_id)


@router.post("/{campaign_id}/parties/{party_id}/members/{member_id}/leave")
async def leave_party(
    campaign_id: uuid.UUID,
    party_id: uuid.UUID,
    member_id: uuid.UUID,
    body: LeaveIn,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Someone leaves: at a session, with why (IS-108)."""
    try:
        party = await party_service.get_party(db, campaign_id, party_id)
        member = await party_service.get_member(db, party, member_id)
        await party_service.leave(
            db,
            member,
            campaign_id=campaign_id,
            session_id=body.session_id,
            reason=body.reason,
            note=body.note,
        )
    except PartyError as exc:
        _raise(exc)
    return await _one(db, campaign_id, current_user.id, party_id)


# ── Reputation ───────────────────────────────────────────────────────────────


@router.get("/{campaign_id}/reputation")
async def list_reputation(
    campaign_id: uuid.UUID,
    party_id: uuid.UUID | None = None,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Where the party stands (IS-088, IS-116): each organisation's history
    and current level, as the reader may see them."""
    return await party_service.reputation_out(
        db, campaign_id, current_user.id, party_id=party_id
    )


@router.post("/{campaign_id}/reputation", status_code=status.HTTP_201_CREATED)
async def record_reputation(
    campaign_id: uuid.UUID,
    body: ReputationIn,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    try:
        change = await party_service.record_change(
            db,
            campaign_id,
            current_user.id,
            org_entry_id=body.org_entry_id,
            level_position=body.level_position,
            party_id=body.party_id,
            session_id=body.session_id,
            note=body.note,
            audience=body.audience.model_dump(mode="json") if body.audience else None,
        )
    except PartyError as exc:
        _raise(exc)
    return {"id": change.id}


@router.patch("/{campaign_id}/reputation/{change_id}")
async def update_reputation(
    campaign_id: uuid.UUID,
    change_id: uuid.UUID,
    body: ReputationPatch,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    fields = body.model_dump(exclude_unset=True, mode="json")
    if "session_id" in fields and fields["session_id"]:
        fields["session_id"] = uuid.UUID(fields["session_id"])
    try:
        change = await party_service.get_change(db, campaign_id, change_id)
        if change.deleted_at is not None:
            raise PartyError("That change isn't in this campaign.", 404)
        await party_service.update_change(db, change, fields)
    except PartyError as exc:
        _raise(exc)
    return {"id": change.id}


@router.delete(
    "/{campaign_id}/reputation/{change_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_reputation(
    campaign_id: uuid.UUID,
    change_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Removed with an undo (D12)."""
    from datetime import datetime, timezone

    try:
        change = await party_service.get_change(db, campaign_id, change_id)
    except PartyError as exc:
        _raise(exc)
    change.deleted_at = change.deleted_at or datetime.now(timezone.utc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{campaign_id}/reputation/{change_id}/restore")
async def restore_reputation(
    campaign_id: uuid.UUID,
    change_id: uuid.UUID,
    _user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    try:
        change = await party_service.get_change(db, campaign_id, change_id)
    except PartyError as exc:
        _raise(exc)
    change.deleted_at = None
    return {"id": change.id}


# ── Downtime ─────────────────────────────────────────────────────────────────


async def _viewer(db, campaign_id, user_id):
    return (await load_roster(db, campaign_id)).viewer(user_id)


@router.get("/{campaign_id}/downtime")
async def list_downtime(
    campaign_id: uuid.UUID,
    session_id: uuid.UUID | None = None,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Every character's downtime, and the days each spent between two
    sessions (IS-221); with the activities to pick from (IS-219)."""
    return await party_service.downtime_out(
        db, campaign_id, current_user.id, session_id=session_id
    )


async def _downtime_view(db, campaign_id, user_id, entry_id) -> dict:
    out = await party_service.downtime_out(db, campaign_id, user_id)
    return next(e for e in out["entries"] if e["id"] == entry_id)


@router.post("/{campaign_id}/downtime", status_code=status.HTTP_201_CREATED)
async def log_downtime(
    campaign_id: uuid.UUID,
    body: DowntimeIn,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    viewer = await _viewer(db, campaign_id, current_user.id)
    try:
        entry = await party_service.log_downtime(
            db, campaign_id, viewer, **body.model_dump()
        )
    except PartyError as exc:
        _raise(exc)
    return await _downtime_view(db, campaign_id, current_user.id, entry.id)


@router.patch("/{campaign_id}/downtime/{entry_id}")
async def update_downtime(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    body: DowntimePatch,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    viewer = await _viewer(db, campaign_id, current_user.id)
    try:
        entry = await party_service.get_downtime(db, campaign_id, entry_id)
        await party_service.update_downtime(
            db, entry, viewer, body.model_dump(exclude_unset=True)
        )
    except PartyError as exc:
        _raise(exc)
    return await _downtime_view(db, campaign_id, current_user.id, entry_id)


@router.post("/{campaign_id}/downtime/{entry_id}/approve")
async def approve_downtime(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    viewer = await _viewer(db, campaign_id, current_user.id)
    try:
        entry = await party_service.get_downtime(db, campaign_id, entry_id)
        await party_service.approve_downtime(db, entry, viewer)
    except PartyError as exc:
        _raise(exc)
    return await _downtime_view(db, campaign_id, current_user.id, entry_id)


@router.delete(
    "/{campaign_id}/downtime/{entry_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_downtime(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Removed with an undo (D12)."""
    viewer = await _viewer(db, campaign_id, current_user.id)
    try:
        entry = await party_service.get_downtime(db, campaign_id, entry_id)
        if entry.deleted_at is not None:
            raise PartyError("That downtime isn't in this campaign.", 404)
        await party_service.remove_downtime(db, entry, viewer)
    except PartyError as exc:
        _raise(exc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{campaign_id}/downtime/{entry_id}/restore")
async def restore_downtime(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    viewer = await _viewer(db, campaign_id, current_user.id)
    try:
        entry = await party_service.get_downtime(db, campaign_id, entry_id)
        await party_service.remove_downtime(db, entry, viewer, restore=True)
    except PartyError as exc:
        _raise(exc)
    return await _downtime_view(db, campaign_id, current_user.id, entry_id)
