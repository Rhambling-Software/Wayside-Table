"""Attendance tracking business logic.

Two facts share the ``session_attendance`` row and this module (see the model
docstring for why they are separate columns):

* ``attended`` — who turned up. GM-owned, set after the fact, and fed by the
  recording auto-fill proposals (#114).
* ``rsvp_status`` — who said they were coming. Member-owned, set before the
  session by the web RSVP control (#370) or a Discord reaction.

Nothing here derives one from the other in either direction.
"""

import uuid
from datetime import datetime, timezone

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
from app.models.session_attendance import RsvpStatus, SessionAttendance
from app.schemas.session import AttendanceEntry, RsvpEntry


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


# ── Member-facing RSVP (#370) ─────────────────────────────────────────────────


async def _get_or_create_row(
    db: AsyncSession, session_id: uuid.UUID, user_id: uuid.UUID
) -> SessionAttendance:
    """Return the (session, user) attendance row, creating it if absent."""
    record = await db.scalar(
        select(SessionAttendance).where(
            SessionAttendance.session_id == session_id,
            SessionAttendance.user_id == user_id,
        )
    )
    if record is None:
        record = SessionAttendance(session_id=session_id, user_id=user_id)
        db.add(record)
    return record


async def upsert_rsvp(
    db: AsyncSession,
    session_id: uuid.UUID,
    user_id: uuid.UUID,
    status: RsvpStatus,
) -> SessionAttendance:
    """Record a member's RSVP, creating the attendance row if needed.

    Deliberately does **not** touch ``attended``. An RSVP is a statement of
    intent; ``attended`` is a record of fact that the GM signs off on and that
    ``bulk_insert_attendance_absent`` refuses to overwrite once a row exists.
    Writing "yes" through to ``attended`` would both assert something untrue of
    a session that has not happened and quietly disable the recording auto-fill
    for everyone who RSVPed (#114's invariant: the existing row always wins).
    """
    record = await _get_or_create_row(db, session_id, user_id)
    record.rsvp_status = status
    record.rsvp_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(record)
    return record


async def set_rsvp_from_reaction(
    db: AsyncSession,
    session_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    attended: bool | None = None,
    rsvp: RsvpStatus | None = None,
) -> SessionAttendance:
    """Apply a Discord ✅/❌/❔ reaction (#370, EX-023, D50).

    ✅/❌ (``attended`` given, ``rsvp`` None) behave exactly as before: both
    facts on the row change together — an older reading of the same reaction,
    kept so the recap-email recipient query and the GM's attendance panel
    behave exactly as before. The RSVP is written alongside it so a reaction
    on Discord and a click on the web control land in the same place and the
    roster shows both.

    ❔ (``rsvp=RsvpStatus.maybe``) writes only the soft answer and leaves
    ``attended`` exactly as it was: a "maybe" says nothing about whether the
    player will actually turn up, which is the fact ``attended`` records —
    the same separation ``upsert_rsvp`` keeps for the web control.

    Exactly one of *attended* or *rsvp* is given; the caller (the bot
    endpoint) has already refused a request with neither.
    """
    record = await _get_or_create_row(db, session_id, user_id)
    if rsvp is not None:
        record.rsvp_status = rsvp
        if rsvp is not RsvpStatus.maybe:
            record.attended = rsvp is RsvpStatus.yes
    else:
        record.attended = bool(attended)
        record.rsvp_status = RsvpStatus.yes if attended else RsvpStatus.no
    record.rsvp_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(record)
    return record


async def get_session_rsvps(
    db: AsyncSession, session_id: uuid.UUID | None, campaign_id: uuid.UUID
) -> list[RsvpEntry]:
    """Return the RSVP roster: one entry per campaign member, in joining order.

    ``status`` is None for a member who has not answered — which is why this
    reads the whole membership rather than only the rows that exist. With no
    session (``session_id`` None) everybody's is None: the roster is still who
    is at the table.

    The one roster builder (lane 4, #730): This week's roster
    (``this_week_service``) and the session page's (``GET …/rsvps``) are this,
    so the two pages cannot count the same table two ways. Each row carries the
    person's pronouns and role and the character they play, with its own
    pronouns, because the roster prints the character for a player and the
    person for the GM, and a player's pronouns are not their character's.
    """
    members = list(
        (
            await db.execute(
                select(CampaignMember)
                .where(CampaignMember.campaign_id == campaign_id)
                .options(selectinload(CampaignMember.user))
                .order_by(CampaignMember.joined_at)
            )
        )
        .scalars()
        .all()
    )

    by_user: dict[uuid.UUID, SessionAttendance] = {}
    if session_id is not None:
        rows = (
            await db.execute(
                select(SessionAttendance).where(
                    SessionAttendance.session_id == session_id
                )
            )
        ).scalars()
        by_user = {row.user_id: row for row in rows}

    entries: list[RsvpEntry] = []
    for m in members:
        row = by_user.get(m.user_id)
        entries.append(
            RsvpEntry(
                user_id=m.user_id,
                display_name=m.user.effective_display_name,
                status=row.rsvp_status.value if row and row.rsvp_status else None,
                responded_at=row.rsvp_at if row else None,
                pronouns=m.user.pronouns,
                role=m.role.value,
                character_name=m.character_name,
                character_pronouns=m.character_pronouns,
            )
        )
    return entries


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


async def generate_attendance_proposals_for_members(
    db: AsyncSession,
    session: Session,
    campaign: Campaign | None,
    user_ids: list[uuid.UUID],
) -> dict[str, int]:
    """The same proposals for a recording whose voices the GM named (#1541).

    A room recording has no Discord ids: the GM said which member each voice
    was, so those members spoke. Same modes, same idempotent regeneration, same
    invariant as :func:`generate_attendance_proposals`; nobody is "unmatched"
    because a guest is not a person to match. Does not commit.
    """
    counts = {"spoke": 0, "in_channel_silent": 0, "unmatched": 0, "auto_applied": 0}
    if campaign is None:
        return counts
    mode = campaign.attendance_autofill
    if mode == AttendanceAutofillMode.off:
        return counts

    proposed = list(dict.fromkeys(user_ids))
    await db.execute(
        delete(AttendanceProposal).where(AttendanceProposal.session_id == session.id)
    )
    for uid in proposed:
        db.add(
            AttendanceProposal(
                session_id=session.id,
                user_id=uid,
                source=AttendanceProposalSource.spoke,
            )
        )
    session.attendance_unmatched_speakers = []
    counts["spoke"] = len(proposed)

    if mode == AttendanceAutofillMode.auto_apply and proposed:
        inserted, _skipped = await bulk_insert_attendance_absent(
            db, session.id, proposed, attended=True
        )
        counts["auto_applied"] = inserted
    return counts
