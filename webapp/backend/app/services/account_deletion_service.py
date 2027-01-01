"""Account deletion — self-service and admin, with an orphan-free cascade (#117).

A deletion removes a user's personal data outright and anonymizes their authored
/ historical contributions by repointing the foreign keys to the reserved
"Deleted user" tombstone row (see ``app.models.user.TOMBSTONE_USER_ID``). This
keeps voting grids, attendance, session authorship, shared notes, wiki ownership
and the loot/XP/gold ledger referentially intact — they resolve to "Deleted
user" instead of dangling — while genuinely personal rows (memberships,
platform links, availability, private notes, transcript feedback, attendance
proposals) are deleted.

Deletion is refused (409) while the user **owns** any campaign (#644), trashed
ones included: a campaign always has an owner. Each is either transferred first
or named in ``delete_campaigns`` (#1872): those go to the trash, if they aren't
there already, and wait out its days owned by the tombstone. An administrator can
still give one to a member and restore it. The check runs before any mutation. Being a campaign's only GM
no longer blocks — the campaign is simply left with no GM, which is allowed.

Table rules & safety (#121) needs nothing here. A line or veil is the table's,
not its writer's: ``safety_entries.created_by`` is ``SET NULL`` by the foreign
key and the entry stands unchanged. An anonymous submission has no user column
at all, so a departing member's suggestions and concerns stay in the GMs' queue
exactly as before — there is nothing that could find them.

Discussions (lane 7): threads started and posts written are repointed to the
tombstone and read as "Deleted user"; follows, read markers and the rows naming
the user in a chosen audience are deleted.

Deletion is local only — the OIDC provider identity is untouched. Logging in
again with the same (oidc_sub, oidc_issuer) creates a brand-new empty user.
"""

import uuid
from collections.abc import Collection
from datetime import datetime, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons import events as addon_events
from app.models.attendance_proposal import AttendanceProposal
from app.models.campaign import Campaign, CampaignMember
from app.models.discussion import (
    DiscussionAudiencePerson,
    DiscussionFollow,
    DiscussionPost,
    DiscussionRead,
    DiscussionThread,
)
from app.models.loot import GoldLedgerEntry, LootEntry, XpAward
from app.models.lore_entry import LoreEntry, LoreEntryOwner, LoreRelationship
from app.models.lore_entry_draft import LoreEntryDraft
from app.models.lore_entry_version import LoreEntryVersion
from app.models.milestone import Milestone
from app.models.npc import NPC
from app.models.platform_link import PlatformLink
from app.models.session import Session
from app.models.session_attendance import SessionAttendance
from app.models.session_feedback import SessionFeedback
from app.models.session_highlight import SessionHighlight
from app.models.lore_personal_note import LorePersonalNote
from app.models.session_note import NOTE_MINE, SessionNote, SessionNoteVersion
from app.models.session_series import SessionSeries
from app.models.session_summary_version import SessionSummaryVersion
from app.models.transcript_feedback import TranscriptFeedback
from app.models.user import (
    TOMBSTONE_DISPLAY_NAME,
    TOMBSTONE_OIDC_ISSUER,
    TOMBSTONE_OIDC_SUB,
    TOMBSTONE_USER_ID,
    User,
)
from app.models.user_availability import UserAbsence, UserWeeklyAvailability
from app.models.user_passkey import UserPasskey
from app.models.vote import Vote
from app.services import audit_service, deletion_record


class CampaignOwnerError(Exception):
    """Raised when the target user owns one or more campaigns (#644).

    Carries the blocking campaigns as ``[(id, name), ...]`` so the endpoint can
    return a 409 listing them.

    Replaces the old sole-GM block. That one counted GMs, and told a sole GM to
    "transfer GM", which no endpoint could do; and now that a campaign may have
    no GM, a sole GM leaving loses nothing that cannot be reassigned. What a
    campaign cannot lose is its owner, so ownership is what blocks.
    """

    def __init__(self, campaigns: list[tuple[uuid.UUID, str]]):
        self.campaigns = campaigns
        super().__init__(
            "User owns one or more campaigns; transfer ownership of each first."
        )


class SystemUserDeletionError(Exception):
    """Raised when a caller attempts to delete the reserved tombstone/system user."""


class LastAdminError(Exception):
    """Raised when deleting ``user`` would leave zero administrators (#835)."""


class ImportUnderWayError(Exception):
    """Raised when ``user`` has a campaign import the worker has not finished
    (#1054).

    The import is one transaction that makes a campaign this account owns.
    Deleting the account under it either fails the import on the owner it
    names, or waits for the import and then fails on the campaign it made.
    It ends within the hour either way: the remedy is to wait.
    """


class ServerOwnerError(Exception):
    """Raised when ``user`` is the server's owner (D68).

    Unlike ``LastAdminError`` this fires regardless of how many other
    administrators exist — the owner is a narrower role than "an
    administrator", and the remedy is to hand the server on, not to promote
    someone else.
    """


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
    merge_text_col: str | None = None,
) -> tuple[int, int]:
    """Repoint ``model.user_id`` rows from ``user_id`` to the tombstone.

    ``conflict_cols`` are the other columns of a uniqueness constraint that
    includes ``user_id`` (e.g. votes are unique on ``(time_slot_id, user_id)``).
    A row that would collide with one the tombstone already owns cannot simply
    be repointed — the constraint forbids two rows for one user — so something
    has to give. Within a single deletion the tombstone owns nothing and this
    never fires; it only matters across repeated deletions accumulating there.

    ``merge_text_col`` decides what gives (#412):

    - **Set** (session notes): the colliding row's text is appended to the
      tombstone's existing row before the row is removed, so the content
      survives even though the row cannot. Two departed GMs' notes on one
      session end up as one tombstone note containing both.
    - **None** (votes, attendance, lore ownership): the colliding row is
      dropped. Merging is not meaningful for these — one vote per person is
      the whole point of the constraint, attendance is a single yes/no, and an
      ownership link is not additive — and the data model has exactly one
      tombstone, so two anonymised people genuinely cannot both be represented.
      That is a real limit, not an oversight, which is why the count is
      returned and recorded rather than discarded.

    Returns ``(repointed, lost)`` — where ``lost`` counts only collisions
    whose content did **not** survive. A merged note is not lost, and neither
    is a blank one, so both report zero. Counting "collisions handled" instead
    would report the same number whether the text was preserved or destroyed,
    which is the one thing this number exists to tell apart.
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

    colliding = list(
        (
            await db.execute(
                select(model).where(model.user_id == user_id, collision.exists())
            )
        )
        .scalars()
        .all()
    )

    lost = 0
    for row in colliding:
        incoming = (
            (getattr(row, merge_text_col) or "").strip() if merge_text_col else ""
        )
        if not merge_text_col:
            # Nothing to merge; the row goes and takes its meaning with it.
            lost += 1
            continue
        if not incoming:
            # A blank note carries nothing, so nothing is lost by dropping it.
            continue
        existing = await db.scalar(
            select(model).where(
                model.user_id == tombstone_id,
                *[getattr(model, c) == getattr(row, c) for c in conflict_cols],
            )
        )
        if existing is None:
            # The collision subquery saw one; if it has gone, the plain repoint
            # below will carry this row across intact.
            continue
        kept = (getattr(existing, merge_text_col) or "").strip()
        # Separated by a rule so a reader can see two people wrote this,
        # without naming either — both accounts are gone.
        setattr(
            existing,
            merge_text_col,
            f"{kept}\n\n---\n\n{incoming}" if kept else incoming,
        )
    if colliding:
        await db.flush()
        await db.execute(
            delete(model)
            .where(model.user_id == user_id, collision.exists())
            .execution_options(synchronize_session=False)
        )

    result = await db.execute(
        update(model)
        .where(model.user_id == user_id)
        .values(user_id=tombstone_id)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount or 0, lost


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


async def _trash_owned(
    db: AsyncSession, campaigns: list[Campaign], tombstone_id: uuid.UUID
) -> None:
    """Move *campaigns* to the trash and leave them to the tombstone (#1872).

    Two flushes, so that an add-on hears that its owner trashed it, and then
    that it changed hands."""
    now = datetime.now(timezone.utc)
    for campaign in campaigns:
        if campaign.deleted_at is None:
            campaign.deleted_at = now
    await db.flush()
    for campaign in campaigns:
        campaign.deleted_by_id = None
        campaign.owner_id = tombstone_id
    await db.flush()


async def delete_user_account(
    db: AsyncSession,
    user: User,
    *,
    actor_id: uuid.UUID,
    again: bool = False,
    delete_campaigns: Collection[uuid.UUID] = (),
) -> dict:
    """Delete ``user`` and its data in one transaction; return anonymization counts.

    *again*: it was deleted before, and a restored backup brought it back (#1866).
    *delete_campaigns*: the campaigns of theirs to delete with it (#1872). One
    they own that isn't named still refuses the whole deletion, so nobody loses a
    campaign they weren't shown.

    Raises:
        SystemUserDeletionError: if ``user`` is the reserved tombstone/system user.
        LastAdminError: if the user is the only administrator (#835).
        CampaignOwnerError: if the user owns a campaign that isn't in
            *delete_campaigns* (nothing mutated).
        ImportUnderWayError: if an import of theirs is waiting or being read.
    """
    from app.services import user_service
    from app.services.ownership_service import get_owned_campaigns

    if user.is_system or user.id == TOMBSTONE_USER_ID:
        raise SystemUserDeletionError("The reserved system user cannot be deleted.")

    uid = user.id

    # ── Server-owner gate (D68) — before any mutation, and before the ──────────
    # last-administrator gate: the owner's remedy is to hand the server on,
    # which the more generic "make someone else an administrator" message
    # would not tell them to do.
    if user.is_server_owner:
        raise ServerOwnerError(
            "The server's owner cannot be deleted. Hand the server on first."
        )

    # ── Last-administrator gate (#835) — before any mutation. ──────────────────
    if user.is_admin:
        admin_count = await user_service.count_admins(db, lock=True)
        if admin_count <= 1:
            raise LastAdminError(
                "This is the only administrator. Make someone else an "
                "administrator before deleting this account."
            )

    # ── Ownership gate (#644) — mutate nothing before this passes. ─────────────
    # Locked: a transfer accepted meanwhile must not be undone by what follows.
    owned = list(
        await db.scalars(
            select(Campaign)
            .where(Campaign.owner_id == uid)
            .order_by(Campaign.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    if any(campaign.id not in delete_campaigns for campaign in owned):
        raise CampaignOwnerError(await get_owned_campaigns(db, uid))

    # ── Import gate (#1054) — still before any mutation. ───────────────────────
    from app.services import import_jobs

    if await import_jobs.live_job_of(db, uid) is not None:
        raise ImportUnderWayError(
            "This account has a campaign import in progress. Wait for it to "
            "finish before deleting the account."
        )

    tombstone = await _ensure_tombstone(db)
    tid = tombstone.id

    counts: dict[str, int] = {"campaigns_deleted": len(owned)}
    await _trash_owned(db, owned, tid)

    # ── 1. Delete genuinely personal rows ─────────────────────────────────────
    counts["platform_links"] = await _delete_where(
        db, PlatformLink, PlatformLink.user_id == uid
    )
    counts["transcript_feedback"] = await _delete_where(
        db, TranscriptFeedback, TranscriptFeedback.user_id == uid
    )
    # The star-and-wish rows (#727). The FK is ON DELETE CASCADE and would take
    # them anyway, but they are named here for the same reason its neighbour
    # above is: this list is the declaration of what counts as *personal*, and a
    # row that vanishes only as a side effect of a cascade never appears in the
    # audit entry. Not anonymised to the tombstone — an unsigned line is
    # unattributed, not anonymous, and keeping it after the author has gone
    # would turn "without names" into "without recourse".
    counts["session_feedback"] = await _delete_where(
        db, SessionFeedback, SessionFeedback.user_id == uid
    )
    counts["weekly_availability"] = await _delete_where(
        db, UserWeeklyAvailability, UserWeeklyAvailability.user_id == uid
    )
    counts["passkeys"] = await _delete_where(
        db, UserPasskey, UserPasskey.user_id == uid
    )
    counts["absences"] = await _delete_where(
        db, UserAbsence, UserAbsence.user_id == uid
    )
    counts["attendance_proposals"] = await _delete_where(
        db, AttendanceProposal, AttendanceProposal.user_id == uid
    )
    # Their "just me and the GM" notes (D97): personal, so they go.
    counts["private_notes_deleted"] = await _delete_where(
        db,
        SessionNote,
        (SessionNote.user_id == uid) & (SessionNote.visibility == NOTE_MINE),
    )
    # Their own notes on a wiki page (lane 8, IS-105, D197): the same rule.
    counts["lore_personal_notes"] = await _delete_where(
        db, LorePersonalNote, LorePersonalNote.user_id == uid
    )
    from app.services import foundry_members, foundry_sheets

    await foundry_sheets.erase_member_character_links(db, uid)
    await foundry_members.forget_member(db, None, uid)
    counts["campaign_memberships"] = await _delete_where(
        db, CampaignMember, CampaignMember.user_id == uid
    )

    # ── 2. Anonymize uniqueness-constrained history to the tombstone ───────────
    #
    # Every `*_lost` count below is a row that could not be repointed
    # because the tombstone already owned one for the same key (#412). They are
    # recorded rather than swallowed: a second departing member's history
    # shrinking a tally is a real consequence of having exactly one tombstone,
    # and it should be visible in the audit entry rather than inferred from
    # numbers that quietly stopped adding up.
    counts["votes"], counts["votes_lost"] = await _repoint_anonymize(
        db, Vote, user_id=uid, tombstone_id=tid, conflict_cols=["time_slot_id"]
    )
    counts["attendance"], counts["attendance_lost"] = await _repoint_anonymize(
        db,
        SessionAttendance,
        user_id=uid,
        tombstone_id=tid,
        conflict_cols=["session_id"],
    )
    counts["lore_owners"], counts["lore_owners_lost"] = await _repoint_anonymize(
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
    # A summary version a departed GM wrote reads "Deleted user", as a wiki
    # version does, rather than looking like the pipeline's (IS-379).
    counts["summary_versions"] = await _repoint_column(
        db,
        SessionSummaryVersion,
        SessionSummaryVersion.created_by,
        user_id=uid,
        tombstone_id=tid,
    )
    # The shared notes (D97): only the table's and the GMs' remain, one per
    # session whoever wrote them, so there is nothing to collide with. A note
    # they created reads "Deleted user"; one they saved last keeps its text and
    # forgets who, and a version they saved reads "Deleted user", as a summary
    # version does.
    counts["shared_notes"] = await _repoint_column(
        db, SessionNote, SessionNote.user_id, user_id=uid, tombstone_id=tid
    )
    counts["shared_notes_last_saved"] = (
        await db.execute(
            update(SessionNote)
            .where(SessionNote.updated_by_id == uid)
            .values(updated_by_id=None)
            .execution_options(synchronize_session=False)
        )
    ).rowcount or 0
    counts["note_versions"] = await _repoint_column(
        db,
        SessionNoteVersion,
        SessionNoteVersion.created_by,
        user_id=uid,
        tombstone_id=tid,
    )
    # A wiki suggestion still waiting for a GM (lane 8 PR 2a) is merged *as
    # its writer* when accepted, which a departed writer can't be: it goes.
    counts["wiki_suggestions"] = (
        await db.execute(
            delete(LoreEntryDraft)
            .where(LoreEntryDraft.suggested_by == uid)
            .execution_options(synchronize_session=False)
        )
    ).rowcount or 0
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

    # ── 3b. Discussions (lane 7, #654) ─────────────────────────────────────────
    # What they wrote stays, as "Deleted user", like every other authored row:
    # a thread's replies make no sense with its opening post gone. What was
    # theirs alone goes: follows and read markers. An audience that named them
    # stops naming them, so a thread chosen for them alone becomes the GMs'.
    counts["discussion_threads"] = await _repoint_column(
        db, DiscussionThread, DiscussionThread.started_by, user_id=uid, tombstone_id=tid
    )
    counts["discussion_posts"] = await _repoint_column(
        db, DiscussionPost, DiscussionPost.author_id, user_id=uid, tombstone_id=tid
    )
    for model, column in (
        (DiscussionThread, DiscussionThread.locked_by),
        (DiscussionThread, DiscussionThread.verdict_by),
        (DiscussionPost, DiscussionPost.edited_by),
        (DiscussionPost, DiscussionPost.hidden_by),
        (DiscussionPost, DiscussionPost.canon_by),
    ):
        await _repoint_column(db, model, column, user_id=uid, tombstone_id=tid)
    counts["discussion_follows"] = await _delete_where(
        db, DiscussionFollow, DiscussionFollow.user_id == uid
    )
    counts["discussion_reads"] = await _delete_where(
        db, DiscussionRead, DiscussionRead.user_id == uid
    )
    counts["discussion_audience_people"] = await _delete_where(
        db, DiscussionAudiencePerson, DiscussionAudiencePerson.user_id == uid
    )
    # A "just me and the GMs" thread is left with the GMs (SET NULL would do
    # the same; done here so it is on the record, not a side effect).
    await db.execute(
        update(DiscussionThread)
        .where(DiscussionThread.audience_user_id == uid)
        .values(audience_user_id=None)
        .execution_options(synchronize_session=False)
    )
    await db.execute(
        update(DiscussionPost)
        .where(DiscussionPost.audience_user_id == uid)
        .values(audience_user_id=None)
        .execution_options(synchronize_session=False)
    )

    # ── 4. Delete the user row last (all children repointed/removed) ───────────
    await db.execute(
        delete(User).where(User.id == uid).execution_options(synchronize_session=False)
    )
    # The bulk DELETE above doesn't touch the ORM identity map; expunge the row
    # so any later lookup in this session re-queries the DB (returns None) rather
    # than returning the stale cached object.
    db.expunge(user)
    await addon_events.account_deleted(db, uid)

    # ── 5. Audit (actor = the user themselves for self-service, else the admin) ─
    await audit_service.log_event(
        db,
        event="user.deleted",
        description=f"Account deleted for user {uid}",
        actor_id=actor_id,
        target_type="user",
        target_id=str(uid),
        context={k: v for k, v in counts.items()},
    )

    for campaign in owned:
        await audit_service.log_event(
            db,
            event="campaign.trashed",
            description=(
                f"Campaign {campaign.name!r} ({campaign.id}) moved to the trash "
                "with its owner's account"
            ),
            actor_id=None if actor_id == uid else actor_id,
            campaign_id=campaign.id,
            target_type="campaign",
            target_id=str(campaign.id),
            context={"campaign_name": campaign.name},
        )

    gone = [str(campaign.id) for campaign in owned]
    await db.commit()
    if not again:
        await deletion_record.note(
            deletion_record.ACCOUNT, user_id=uid, campaign_ids=gone
        )
    return counts
