"""Account deletion — self-service and admin, with an orphan-free cascade (#117).

A deletion removes a user's personal data outright and anonymizes their authored
/ historical contributions by repointing the foreign keys to the reserved
"Deleted user" tombstone row (see ``app.models.user.TOMBSTONE_USER_ID``). This
keeps voting grids, attendance, session authorship, shared notes, wiki ownership
and the loot/XP/gold ledger referentially intact — they resolve to "Deleted
user" instead of dangling — while genuinely personal rows (memberships,
platform links, availability, private notes, transcript feedback, attendance
proposals) are deleted.

Deletion is refused (409) while the user is the *sole* GM of any campaign: there
is no one to inherit the campaign, so the caller must transfer GM or delete the
campaign first. The sole-GM check runs before any mutation.

Deletion is local only — the OIDC provider identity is untouched. Logging in
again with the same (oidc_sub, oidc_issuer) creates a brand-new empty user.
"""

import uuid

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attendance_proposal import AttendanceProposal
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.loot import GoldLedgerEntry, LootEntry, XpAward
from app.models.lore_entry import LoreEntry, LoreEntryOwner, LoreRelationship
from app.models.lore_entry_draft import LoreEntryDraft
from app.models.lore_entry_version import LoreEntryVersion
from app.models.milestone import Milestone
from app.models.npc import NPC
from app.models.platform_link import PlatformLink
from app.models.session import Session
from app.models.session_attendance import SessionAttendance
from app.models.session_highlight import SessionHighlight
from app.models.session_note import NoteVisibility, SessionNote
from app.models.session_series import SessionSeries
from app.models.transcript_feedback import TranscriptFeedback
from app.models.user import (
    TOMBSTONE_DISPLAY_NAME,
    TOMBSTONE_OIDC_ISSUER,
    TOMBSTONE_OIDC_SUB,
    TOMBSTONE_USER_ID,
    User,
)
from app.models.user_availability import UserAbsence, UserWeeklyAvailability
from app.models.vote import Vote
from app.services import audit_service


class SoleGMError(Exception):
    """Raised when the target user is the only GM of one or more campaigns.

    Carries the blocking campaigns as ``[(id, name), ...]`` so the endpoint can
    return a 409 listing them.
    """

    def __init__(self, campaigns: list[tuple[uuid.UUID, str]]):
        self.campaigns = campaigns
        super().__init__(
            "User is the sole GM of one or more campaigns; transfer GM or delete "
            "the campaign first."
        )


class SystemUserDeletionError(Exception):
    """Raised when a caller attempts to delete the reserved tombstone/system user."""


async def get_sole_gm_campaigns(
    db: AsyncSession, user_id: uuid.UUID
) -> list[tuple[uuid.UUID, str]]:
    """Return campaigns where ``user_id`` is a GM and the ONLY GM member.

    Read-only — mutates nothing.
    """
    # Campaigns that have exactly one gm member.
    single_gm = (
        select(CampaignMember.campaign_id)
        .where(CampaignMember.role == MemberRole.gm)
        .group_by(CampaignMember.campaign_id)
        .having(func.count() == 1)
        .subquery()
    )
    rows = await db.execute(
        select(Campaign.id, Campaign.name)
        .join(
            CampaignMember,
            (CampaignMember.campaign_id == Campaign.id)
            & (CampaignMember.user_id == user_id)
            & (CampaignMember.role == MemberRole.gm),
        )
        .where(Campaign.id.in_(select(single_gm.c.campaign_id)))
    )
    return [(cid, name) for cid, name in rows.all()]


async def _ensure_tombstone(db: AsyncSession) -> User:
    """Return the reserved tombstone user, creating it if absent (idempotent).

    Production seeds it via migration; the test harness builds tables with
    ``create_all`` (no migrations), so the row must self-heal on first use.
    """
    row = await db.scalar(select(User).where(User.id == TOMBSTONE_USER_ID))
    if row is None:
        row = User(
            id=TOMBSTONE_USER_ID,
            oidc_sub=TOMBSTONE_OIDC_SUB,
            oidc_issuer=TOMBSTONE_OIDC_ISSUER,
            display_name=TOMBSTONE_DISPLAY_NAME,
            is_system=True,
        )
        db.add(row)
        await db.flush()
    return row


async def _repoint_anonymize(
    db: AsyncSession,
    model,
    *,
    user_id: uuid.UUID,
    tombstone_id: uuid.UUID,
    conflict_cols: list[str],
) -> int:
    """Repoint ``model.user_id`` rows from ``user_id`` to the tombstone.

    ``conflict_cols`` are the other columns of a uniqueness constraint that
    includes ``user_id`` (e.g. votes are unique on ``(time_slot_id, user_id)``).
    Any of the user's rows that would collide with an existing tombstone row on
    those columns are deleted first, so the repoint never raises an
    IntegrityError. Within a single deletion the tombstone has no prior rows, so
    nothing is dropped; the guard only matters across repeated deletions that
    accumulate on the tombstone. Returns the number of rows repointed.
    """
    tomb = model.__table__.alias("tomb")
    # Explicit FROM on the alias so the outer model columns auto-correlate; a
    # bare exists() can mis-correlate and cross-join.
    collision = (
        select(1)
        .select_from(tomb)
        .where(
            tomb.c.user_id == tombstone_id,
            *[tomb.c[c] == getattr(model, c) for c in conflict_cols],
        )
    )
    collide = delete(model).where(
        model.user_id == user_id,
        collision.exists(),
    )
    await db.execute(collide.execution_options(synchronize_session=False))
    result = await db.execute(
        update(model)
        .where(model.user_id == user_id)
        .values(user_id=tombstone_id)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount or 0


async def _delete_where(db: AsyncSession, model, whereclause) -> int:
    result = await db.execute(
        delete(model).where(whereclause).execution_options(synchronize_session=False)
    )
    return result.rowcount or 0


async def _repoint_column(
    db: AsyncSession, model, column, *, user_id: uuid.UUID, tombstone_id: uuid.UUID
) -> int:
    """Repoint a plain (non-unique) authored-content FK column to the tombstone."""
    result = await db.execute(
        update(model)
        .where(column == user_id)
        .values({column.key: tombstone_id})
        .execution_options(synchronize_session=False)
    )
    return result.rowcount or 0


async def delete_user_account(
    db: AsyncSession, user: User, *, actor_id: uuid.UUID
) -> dict:
    """Delete ``user`` and its data in one transaction; return anonymization counts.

    Raises:
        SystemUserDeletionError: if ``user`` is the reserved tombstone/system user.
        SoleGMError: if the user is the sole GM of any campaign (nothing mutated).
    """
    if user.is_system or user.id == TOMBSTONE_USER_ID:
        raise SystemUserDeletionError("The reserved system user cannot be deleted.")

    uid = user.id

    # ── Sole-GM gate FIRST — mutate nothing before this passes. ────────────────
    blocking = await get_sole_gm_campaigns(db, uid)
    if blocking:
        raise SoleGMError(blocking)

    tombstone = await _ensure_tombstone(db)
    tid = tombstone.id

    counts: dict[str, int] = {}

    # ── 1. Delete genuinely personal rows ─────────────────────────────────────
    counts["platform_links"] = await _delete_where(
        db, PlatformLink, PlatformLink.user_id == uid
    )
    counts["transcript_feedback"] = await _delete_where(
        db, TranscriptFeedback, TranscriptFeedback.user_id == uid
    )
    counts["weekly_availability"] = await _delete_where(
        db, UserWeeklyAvailability, UserWeeklyAvailability.user_id == uid
    )
    counts["absences"] = await _delete_where(
        db, UserAbsence, UserAbsence.user_id == uid
    )
    counts["attendance_proposals"] = await _delete_where(
        db, AttendanceProposal, AttendanceProposal.user_id == uid
    )
    counts["private_notes_deleted"] = await _delete_where(
        db,
        SessionNote,
        (SessionNote.user_id == uid)
        & (SessionNote.visibility == NoteVisibility.private),
    )
    counts["campaign_memberships"] = await _delete_where(
        db, CampaignMember, CampaignMember.user_id == uid
    )

    # ── 2. Anonymize uniqueness-constrained history to the tombstone ───────────
    counts["votes"] = await _repoint_anonymize(
        db, Vote, user_id=uid, tombstone_id=tid, conflict_cols=["time_slot_id"]
    )
    counts["attendance"] = await _repoint_anonymize(
        db,
        SessionAttendance,
        user_id=uid,
        tombstone_id=tid,
        conflict_cols=["session_id"],
    )
    # Only public/shared notes remain (private ones were deleted above).
    counts["shared_notes"] = await _repoint_anonymize(
        db,
        SessionNote,
        user_id=uid,
        tombstone_id=tid,
        conflict_cols=["session_id", "visibility"],
    )
    counts["lore_owners"] = await _repoint_anonymize(
        db,
        LoreEntryOwner,
        user_id=uid,
        tombstone_id=tid,
        conflict_cols=["lore_entry_id"],
    )

    # ── 3. Anonymize plain authored-content / ledger FKs to the tombstone ──────
    # session.created_by is NOT NULL, so it must be repointed (not nulled);
    # the rest are SET NULL columns repointed for consistent "Deleted user"
    # attribution rather than losing the author.
    counts["authored_sessions"] = await _repoint_column(
        db, Session, Session.created_by, user_id=uid, tombstone_id=tid
    )
    counts["trashed_sessions"] = await _repoint_column(
        db, Session, Session.audio_trashed_by_id, user_id=uid, tombstone_id=tid
    )
    counts["lore_entries"] = await _repoint_column(
        db, LoreEntry, LoreEntry.created_by, user_id=uid, tombstone_id=tid
    )
    counts["lore_relationships"] = await _repoint_column(
        db, LoreRelationship, LoreRelationship.created_by, user_id=uid, tombstone_id=tid
    )
    counts["lore_versions"] = await _repoint_column(
        db, LoreEntryVersion, LoreEntryVersion.edited_by, user_id=uid, tombstone_id=tid
    )
    counts["lore_drafts"] = await _repoint_column(
        db, LoreEntryDraft, LoreEntryDraft.requested_by, user_id=uid, tombstone_id=tid
    )
    counts["npcs"] = await _repoint_column(
        db, NPC, NPC.created_by, user_id=uid, tombstone_id=tid
    )
    counts["milestones"] = await _repoint_column(
        db, Milestone, Milestone.created_by, user_id=uid, tombstone_id=tid
    )
    counts["highlights"] = await _repoint_column(
        db,
        SessionHighlight,
        SessionHighlight.edited_by_id,
        user_id=uid,
        tombstone_id=tid,
    )
    counts["session_series"] = await _repoint_column(
        db, SessionSeries, SessionSeries.created_by, user_id=uid, tombstone_id=tid
    )
    counts["loot_holder"] = await _repoint_column(
        db, LootEntry, LootEntry.holder_user_id, user_id=uid, tombstone_id=tid
    )
    counts["loot_created"] = await _repoint_column(
        db, LootEntry, LootEntry.created_by_id, user_id=uid, tombstone_id=tid
    )
    counts["xp_member"] = await _repoint_column(
        db, XpAward, XpAward.member_user_id, user_id=uid, tombstone_id=tid
    )
    counts["xp_created"] = await _repoint_column(
        db, XpAward, XpAward.created_by_id, user_id=uid, tombstone_id=tid
    )
    counts["gold_member"] = await _repoint_column(
        db,
        GoldLedgerEntry,
        GoldLedgerEntry.member_user_id,
        user_id=uid,
        tombstone_id=tid,
    )
    counts["gold_created"] = await _repoint_column(
        db,
        GoldLedgerEntry,
        GoldLedgerEntry.created_by_id,
        user_id=uid,
        tombstone_id=tid,
    )

    # ── 4. Delete the user row last (all children repointed/removed) ───────────
    await db.execute(
        delete(User).where(User.id == uid).execution_options(synchronize_session=False)
    )
    # The bulk DELETE above doesn't touch the ORM identity map; expunge the row
    # so any later lookup in this session re-queries the DB (returns None) rather
    # than returning the stale cached object.
    db.expunge(user)

    # ── 5. Audit (actor = the user themselves for self-service, else the admin) ─
    await audit_service.log_event(
        db,
        event="user.deleted",
        description=f"Account deleted for user {user.effective_display_name} ({uid})",
        actor_id=actor_id,
        target_type="user",
        target_id=str(uid),
        context={k: v for k, v in counts.items()},
    )

    await db.commit()
    return counts
