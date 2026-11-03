"""The "Needs you" aggregate — what is waiting on one user (#368).

The dashboard rendered a campaign list and nothing else. Everything actually
waiting on you lived one or two clicks inside a campaign: a vote you have not
cast, a session you have not RSVPed to, a transcript waiting for a
GM to approve, suggested wiki updates nobody has reviewed, a recording running
right now. None of it was visible from the front page, so the app's answer to
"is there anything I should do?" was "go and look".

Design constraints worth keeping:

**One query per kind, five kinds.** A user with a dozen campaigns must not cost
a dozen round trips per kind — every query is scoped by ``campaign_id IN (...)``
against the membership set fetched once up front, and the "has this user
already answered?" tests are correlated ``EXISTS`` subqueries rather than a
second pass in Python. A kind whose id list is empty is skipped entirely rather
than issuing ``IN ()``.

**Archived and trashed campaigns contribute nothing.** Archiving a campaign is
how a group says it has stopped playing (#479); a dashboard that kept nagging
about its open votes would undo that.

**Absence is absence.** No item is invented to fill the section. The frontend
renders nothing at all when the list is empty, which is the normal state and
should look like it.
"""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.fact_suggestion import FactSuggestion
from app.models.lore_entry import LoreEntry
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.session_attendance import SessionAttendance
from app.models.timeslot import TimeSlot
from app.models.vote import Vote
from app.schemas.attention import AttentionItem
from app.services import ownership_service
from app.services.session_label import display_title

# How far ahead an un-RSVPed session is worth nagging about. Beyond this the
# honest answer is "you do not know yet", and an item you cannot usefully act on
# is the thing that trains people to ignore the whole section.
RSVP_HORIZON = timedelta(days=14)

# The order the section reads in: what is happening now, then what closes
# soonest, then the GM's review queue. Ties break on ``when``, then title, so
# two calls with the same data return the same list.
_KIND_ORDER = {
    # D141: rare, time-boxed (seven days), and about the server rather than a
    # game — first, ahead of a session already being played.
    "server_owner_offer": -1,
    "in_progress": 0,
    "vote": 1,
    "rsvp": 2,
    "approve_transcript": 3,
    "wiki_suggestions": 4,
    # Lane 7 (IS-152): a question put to you, then the GM's discussion queue.
    "question_for_you": 5,
    "question_for_party": 6,
    "rumours_to_decide": 7,
    "questions_waiting": 8,
    # A one-shot that has been played: archive it? (#125, Q191.) Last: it is a
    # tidy-up, not something the table is waiting on.
    "archive_one_shot": 9,
}


def _sort_key(item: AttentionItem) -> tuple:
    # Items with no `when` sort after those with one inside a kind — an undated
    # row is never more urgent than a dated one.
    return (
        _KIND_ORDER.get(item.kind, 99),
        item.when is None,
        item.when or datetime.max.replace(tzinfo=timezone.utc),
        item.title,
    )


async def _memberships(
    db: AsyncSession, user_id: uuid.UUID
) -> dict[uuid.UUID, tuple[str, MemberRole, str | None]]:
    """Live, non-archived campaigns this user belongs to → (name, role, timezone)."""
    rows = await db.execute(
        select(Campaign.id, Campaign.name, CampaignMember.role, Campaign.timezone)
        .join(CampaignMember, CampaignMember.campaign_id == Campaign.id)
        .where(
            CampaignMember.user_id == user_id,
            Campaign.deleted_at.is_(None),
            Campaign.is_archived.is_(False),
        )
    )
    return {row.id: (row.name, row.role, row.timezone) for row in rows}


async def get_attention_items(
    db: AsyncSession, user_id: uuid.UUID
) -> list[AttentionItem]:
    """Everything currently waiting on ``user_id``, newest concern first."""
    items: list[AttentionItem] = []

    # ── The server itself, offered to you (D141) ──────────────────────────────
    # Independent of campaign membership — an administrator with no campaigns
    # of their own can still be the server's owner-to-be — so this is checked
    # before the membership short-circuit below.
    offer = await ownership_service.get_open_server_offer(db, expire=False)
    if offer is not None and offer.to_user_id == user_id:
        items.append(
            AttentionItem(
                kind="server_owner_offer",
                title="This server",
                href="/admin",
            )
        )

    memberships = await _memberships(db, user_id)
    if not memberships:
        return sorted(items, key=_sort_key)

    all_ids = list(memberships)
    gm_ids = [
        cid for cid, (_, role, _tz) in memberships.items() if role == MemberRole.gm
    ]

    def _name(campaign_id: uuid.UUID) -> str:
        return memberships[campaign_id][0]

    def _tz(campaign_id: uuid.UUID) -> str | None:
        return memberships[campaign_id][2]

    # ── A session is being played right now ───────────────────────────────────
    for row in await db.execute(
        select(
            Session.id,
            Session.campaign_id,
            Session.number,
            Session.title,
            Session.confirmed_time,
        ).where(
            Session.campaign_id.in_(all_ids),
            Session.status == SessionStatus.in_progress,
        )
    ):
        items.append(
            AttentionItem(
                kind="in_progress",
                campaign_id=row.campaign_id,
                campaign_name=_name(row.campaign_id),
                session_id=row.id,
                session_number=row.number,
                title=display_title(row),
                href=f"/sessions/{row.id}",
                when=row.confirmed_time,
                timezone=_tz(row.campaign_id),
            )
        )

    # ── An open vote this user has not answered ───────────────────────────────
    has_voted = (
        select(Vote.id)
        .join(TimeSlot, Vote.time_slot_id == TimeSlot.id)
        .where(TimeSlot.session_id == Session.id, Vote.user_id == user_id)
        .correlate(Session)
        .exists()
    )
    earliest_slot = (
        select(func.min(TimeSlot.proposed_time))
        .where(TimeSlot.session_id == Session.id)
        .correlate(Session)
        .scalar_subquery()
    )
    for row in await db.execute(
        select(
            Session.id,
            Session.campaign_id,
            Session.number,
            Session.title,
            earliest_slot.label("earliest"),
        ).where(
            Session.campaign_id.in_(all_ids),
            Session.status == SessionStatus.proposed,
            Session.scheduling_mode == SchedulingMode.vote,
            ~has_voted,
        )
    ):
        items.append(
            AttentionItem(
                kind="vote",
                campaign_id=row.campaign_id,
                campaign_name=_name(row.campaign_id),
                session_id=row.id,
                session_number=row.number,
                title=display_title(row),
                href=f"/sessions/{row.id}",
                when=row.earliest,
                timezone=_tz(row.campaign_id),
            )
        )

    # ── A confirmed session soon with no RSVP from this user (#370) ───────────
    now = datetime.now(timezone.utc)
    has_rsvped = (
        select(SessionAttendance.id)
        .where(
            SessionAttendance.session_id == Session.id,
            SessionAttendance.user_id == user_id,
            SessionAttendance.rsvp_status.is_not(None),
        )
        .correlate(Session)
        .exists()
    )
    for row in await db.execute(
        select(
            Session.id,
            Session.campaign_id,
            Session.number,
            Session.title,
            Session.confirmed_time,
        ).where(
            Session.campaign_id.in_(all_ids),
            Session.status == SessionStatus.confirmed,
            Session.confirmed_time.is_not(None),
            Session.confirmed_time >= now,
            Session.confirmed_time <= now + RSVP_HORIZON,
            ~has_rsvped,
        )
    ):
        items.append(
            AttentionItem(
                kind="rsvp",
                campaign_id=row.campaign_id,
                campaign_name=_name(row.campaign_id),
                session_id=row.id,
                session_number=row.number,
                title=display_title(row),
                href=f"/sessions/{row.id}",
                when=row.confirmed_time,
                timezone=_tz(row.campaign_id),
            )
        )

    # ── Discussions: questions for you, rumours and questions waiting ─────────
    # (IS-152, lane 7). Their own module, because who is inside a thread's
    # audience is the audience service's to say.
    from app.services import discussion_telling

    items.extend(await discussion_telling.needs_you(db, user_id, memberships))

    if not gm_ids:
        return sorted(items, key=_sort_key)

    # ── A one-shot that has been played: the single suggestion to archive it ──
    # (#125, Q191.) Exists while the campaign is a one-shot, is not archived
    # (``_memberships`` already leaves those out), has a session that was played
    # and the GM has not answered it. Answering is the dismiss route in
    # ``routers/campaign_setup.py``; archiving ends it too. One item per
    # campaign, never repeated once answered.
    for row in await db.execute(
        select(Campaign.id)
        .where(
            Campaign.id.in_(gm_ids),
            Campaign.is_one_shot.is_(True),
            Campaign.one_shot_archive_dismissed_at.is_(None),
            select(Session.id)
            .where(
                Session.campaign_id == Campaign.id,
                Session.status == SessionStatus.completed,
            )
            .exists(),
        )
        .order_by(Campaign.id)
    ):
        items.append(
            AttentionItem(
                kind="archive_one_shot",
                campaign_id=row.id,
                campaign_name=_name(row.id),
                title=_name(row.id),
                href=f"/campaigns/{row.id}/settings/archive",
                timezone=_tz(row.id),
            )
        )

    # ── A transcript waiting for its GM to approve it ─────────────────────────
    # Approval is of the *content*, not the file (D96, `content_approved_at`),
    # so where the audio is only narrows which sessions are candidates:
    #
    # - `ready` — kept, and waiting on the GM (a retain mode).
    # - `trashed` with a summary, while the bin still holds it — "bin once
    #   transcribed", the instance default, bins the audio the moment the
    #   transcript is saved (#427), so an unapproved summary is `trashed`
    #   from the start; and a withdrawn approval leaves it there. Bounded by
    #   the bin (`audio_trashed_at`, cleared by the sweep), so sessions
    #   binned long ago under the old audio-gated approval are not dredged
    #   back up — the backfill in `e0f1a2b3c4d5` could not reach those.
    #
    # Found by J5 (#730): the bell said "A transcript to review" and Home did
    # not, on every install left at its default.
    in_the_bin = and_(
        Session.audio_processing_status == AudioProcessingStatus.trashed,
        Session.audio_trashed_at.is_not(None),
        func.coalesce(func.length(func.trim(Session.summary)), 0) > 0,
    )
    for row in await db.execute(
        select(
            Session.id,
            Session.campaign_id,
            Session.number,
            Session.title,
            Session.transcript_updated_at,
        ).where(
            Session.campaign_id.in_(gm_ids),
            Session.content_approved_at.is_(None),
            or_(
                Session.audio_processing_status == AudioProcessingStatus.ready,
                in_the_bin,
            ),
        )
    ):
        items.append(
            AttentionItem(
                kind="approve_transcript",
                campaign_id=row.campaign_id,
                campaign_name=_name(row.campaign_id),
                session_id=row.id,
                session_number=row.number,
                title=display_title(row),
                # Straight to the GM's Review tab (SESS-4, #730): approving is
                # done there, not on the Read tab everyone shares.
                href=f"/sessions/{row.id}/review",
                when=row.transcript_updated_at,
                timezone=_tz(row.campaign_id),
            )
        )

    # ── Suggested wiki updates nobody has reviewed ────────────────────────────
    # Counted, not listed: the destination is the proposals page whatever the
    # number is, so one row per campaign with a count beats forty rows.
    # `deleted_at IS NULL` matches what the proposals page itself lists, so the
    # number here is the number the GM will find there.
    waiting: dict[uuid.UUID, int] = {}
    for row in await db.execute(
        select(LoreEntry.campaign_id, func.count().label("n"))
        .where(
            LoreEntry.campaign_id.in_(gm_ids),
            LoreEntry.proposed_by_bot.is_(True),
            LoreEntry.deleted_at.is_(None),
        )
        .group_by(LoreEntry.campaign_id)
    ):
        waiting[row.campaign_id] = int(row.n)
    # Facts a session may have changed (#1280) wait on the same page, so they
    # join the same row: no new kind of notice.
    for row in await db.execute(
        select(FactSuggestion.campaign_id, func.count().label("n"))
        .join(LoreEntry, LoreEntry.id == FactSuggestion.lore_entry_id)
        .join(Session, Session.id == FactSuggestion.session_id)
        .where(
            FactSuggestion.campaign_id.in_(gm_ids),
            FactSuggestion.status == "pending",
            LoreEntry.deleted_at.is_(None),
            Session.transcript_trashed_at.is_(None),
        )
        .group_by(FactSuggestion.campaign_id)
    ):
        waiting[row.campaign_id] = waiting.get(row.campaign_id, 0) + int(row.n)
    for campaign_id, n in waiting.items():
        items.append(
            AttentionItem(
                kind="wiki_suggestions",
                campaign_id=campaign_id,
                campaign_name=_name(campaign_id),
                title=_name(campaign_id),
                href=f"/campaigns/{campaign_id}/wiki/proposals",
                count=n,
                timezone=_tz(campaign_id),
            )
        )

    return sorted(items, key=_sort_key)
