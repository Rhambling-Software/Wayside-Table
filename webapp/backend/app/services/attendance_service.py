"""Attendance tracking business logic.

GMs record who attended a completed session.  In v2.0 the Discord recording
bot will call the same PUT endpoint (with a bot token or GM credentials) to
set attendance automatically.
"""

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.attendance_proposal import (
    AttendanceProposal,
    AttendanceProposalSource,
)
from app.models.campaign import AttendanceAutofillMode, Campaign, CampaignMember
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import Session
from app.models.session_attendance import SessionAttendance
from app.schemas.session import AttendanceEntry


async def get_session_attendance(
    db: AsyncSession, session_id: uuid.UUID, campaign_id: uuid.UUID
) -> list[AttendanceEntry]:
    """Return attendance status for every campaign member.

    Members not yet recorded default to attended=False.
    """
    # Fetch all members of the campaign with their user info
    result = await db.execute(
        select(CampaignMember)
        .where(CampaignMember.campaign_id == campaign_id)
        .options(selectinload(CampaignMember.user))
    )
    members = list(result.scalars().all())

    # Fetch existing attendance records for this session
    att_result = await db.execute(
        select(SessionAttendance).where(SessionAttendance.session_id == session_id)
    )
    attendance_map: dict[uuid.UUID, bool] = {
        a.user_id: a.attended for a in att_result.scalars().all()
    }

    return [
        AttendanceEntry(
            user_id=m.user_id,
            display_name=m.user.effective_display_name,
            attended=attendance_map.get(m.user_id, False),
        )
        for m in members
    ]


async def upsert_attendance(
    db: AsyncSession,
    session_id: uuid.UUID,
    user_id: uuid.UUID,
    attended: bool,
) -> SessionAttendance:
    """Create or update an attendance record for a (session, user) pair."""
    result = await db.execute(
        select(SessionAttendance).where(
            SessionAttendance.session_id == session_id,
            SessionAttendance.user_id == user_id,
        )
    )
    record = result.scalar_one_or_none()
    if record is None:
        record = SessionAttendance(
            session_id=session_id,
            user_id=user_id,
            attended=attended,
        )
        db.add(record)
    else:
        record.attended = attended
    await db.commit()
    await db.refresh(record)
    return record


# ── Attendance auto-fill from recording speakers (#114) ────────────────────────


async def _existing_attendance_user_ids(
    db: AsyncSession, session_id: uuid.UUID
) -> set[uuid.UUID]:
    """Return the set of user_ids that already have a SessionAttendance row."""
    rows = await db.execute(
        select(SessionAttendance.user_id).where(
            SessionAttendance.session_id == session_id
        )
    )
    return set(rows.scalars().all())


async def bulk_insert_attendance_absent(
    db: AsyncSession,
    session_id: uuid.UUID,
    user_ids: list[uuid.UUID],
    attended: bool = True,
) -> tuple[int, int]:
    """Insert attendance rows ONLY for pairs with no existing row.

    This is the single invariant-enforcing chokepoint: a pre-existing
    ``SessionAttendance`` row is NEVER overwritten — the existing row always
    wins. Used by both ``apply`` and the ``auto_apply`` pipeline path. Does not
    commit (the caller owns the transaction).

    Returns ``(inserted, skipped_existing)``.
    """
    unique_ids = list(dict.fromkeys(user_ids))  # dedupe, preserve order
    if not unique_ids:
        return (0, 0)
    existing = await _existing_attendance_user_ids(db, session_id)
    inserted = 0
    skipped = 0
    for uid in unique_ids:
        if uid in existing:
            skipped += 1
            continue
        db.add(
            SessionAttendance(
                session_id=session_id,
                user_id=uid,
                attended=attended,
            )
        )
        inserted += 1
    return (inserted, skipped)


async def _resolve_discord_ids_to_members(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    discord_ids: list[str],
) -> dict[str, uuid.UUID]:
    """Map Discord user IDs → campaign-member user_id via VERIFIED discord links.

    Only verified PlatformLinks count (an unverified/unclaimed link must never
    drive attendance). Discord IDs that resolve to no verified link, or to a
    user who is not a member of ``campaign_id``, are simply absent from the map.
    """
    if not discord_ids:
        return {}
    links_result = await db.execute(
        select(PlatformLink).where(
            PlatformLink.platform == PlatformType.discord,
            PlatformLink.verified_at.is_not(None),
            PlatformLink.platform_user_id.in_(discord_ids),
        )
    )
    links = links_result.scalars().all()
    if not links:
        return {}
    user_id_to_discord = {lnk.user_id: lnk.platform_user_id for lnk in links}

    members_result = await db.execute(
        select(CampaignMember.user_id).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id.in_(list(user_id_to_discord.keys())),
        )
    )
    member_user_ids = set(members_result.scalars().all())

    return {
        user_id_to_discord[uid]: uid
        for uid in member_user_ids
        if uid in user_id_to_discord
    }


async def generate_attendance_proposals(
    db: AsyncSession,
    session: Session,
    campaign: Campaign | None,
    speakers: dict[str, str],
    uncaptured_member_ids: list[str],
) -> dict[str, int]:
    """Regenerate attendance proposals for a processed session (#114).

    * ``speakers`` maps captured Discord user IDs → display name.
    * ``uncaptured_member_ids`` are Discord IDs of members who were in the voice
      channel but produced no captured audio.

    Behaviour is driven by ``campaign.attendance_autofill``:
      * ``off``   → generate nothing (no proposals, no unmatched, no writes).
      * ``propose`` (default) → write proposals + unmatched speaker names.
      * ``auto_apply`` → the above AND insert attendance for each matched member
        that has no existing attendance row (THE INVARIANT is respected via
        :func:`bulk_insert_attendance_absent`).

    Idempotent: existing proposals for the session are deleted before the fresh
    set is inserted, so a reprocess never duplicates. Does not commit — the
    caller owns the transaction.

    Returns a metadata dict of counts only (never names/text).
    """
    counts = {"spoke": 0, "in_channel_silent": 0, "unmatched": 0, "auto_applied": 0}

    if campaign is None:
        return counts

    mode = campaign.attendance_autofill
    if mode == AttendanceAutofillMode.off:
        return counts

    speaker_ids = list(speakers.keys())
    all_ids = list(dict.fromkeys(speaker_ids + list(uncaptured_member_ids)))
    discord_to_user = await _resolve_discord_ids_to_members(
        db, session.campaign_id, all_ids
    )

    # ── spoke: captured speakers resolving to a member ────────────────────────
    proposed: dict[uuid.UUID, AttendanceProposalSource] = {}
    for discord_id in speaker_ids:
        uid = discord_to_user.get(discord_id)
        if uid is not None:
            proposed[uid] = AttendanceProposalSource.spoke

    # ── in_channel_silent: silent members not already counted as spoke ────────
    for discord_id in uncaptured_member_ids:
        uid = discord_to_user.get(discord_id)
        if uid is not None and uid not in proposed:
            proposed[uid] = AttendanceProposalSource.in_channel_silent

    # ── unmatched: captured speaker display names with no verified member ─────
    # (Silent unlinked IDs carry no display name, so they are dropped silently.)
    unmatched: list[str] = []
    for discord_id, display_name in speakers.items():
        if discord_id not in discord_to_user:
            unmatched.append(display_name)

    # ── Idempotent regen: clear this session's prior proposals first ──────────
    await db.execute(
        delete(AttendanceProposal).where(AttendanceProposal.session_id == session.id)
    )
    for uid, source in proposed.items():
        db.add(
            AttendanceProposal(
                session_id=session.id,
                user_id=uid,
                source=source,
            )
        )
    session.attendance_unmatched_speakers = unmatched

    for source in proposed.values():
        counts[source.value] += 1
    counts["unmatched"] = len(unmatched)

    if mode == AttendanceAutofillMode.auto_apply and proposed:
        inserted, _skipped = await bulk_insert_attendance_absent(
            db, session.id, list(proposed.keys()), attended=True
        )
        counts["auto_applied"] = inserted

    return counts
