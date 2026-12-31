"""Writing notifications, and building their sentences at read time (#655).

Two halves that never meet in the database.

``notify`` writes rows: recipient, kind, and a *reference* to the subject. It
knows nothing about wording. ``render`` turns a row into one sentence for one
reader, at the moment they read it, using that reader's permissions as they are
*now*. That split is the whole design, and it is what lets a notification about
a session in a campaign somebody has since left read "No longer available"
instead of leaking a title. A rendered string in the table would freeze both the
wording and the permission check; the permission check is the half that must not
freeze.

**The audience.** Recipients for a campaign event are that campaign's members,
and for a GM-only kind its members with the ``gm`` role. Owning a campaign is
not a role and grants no content access (#644), so an owner who plays gets
exactly what a player gets. ``campaign_members`` is the only place that rule is
written down, and ``test_notifications_audience`` is the proof that nothing
reaches anyone outside it.

**Never at the cost of the event.** A notification is a side effect of
something that already happened. ``notify`` therefore does its inserts inside a
SAVEPOINT: if anything goes wrong the savepoint rolls back, the caller's
transaction is untouched, and the vote still opened. It is logged, not raised.

**Delivery is somebody else's job.** ``notify`` queues
``app.tasks.notifications.deliver_notification`` per row and stops caring.
Nothing here sends an email.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.enqueue import off_loop
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_invite import CampaignInvite
from app.models.campaign_ownership_offer import CampaignOwnershipOffer
from app.models.lore_entry import LoreEntry
from app.models.notification import Notification, NotificationKind
from app.models.server_ownership_offer import ServerOwnershipOffer
from app.models.session import AudioProcessingStatus, Session
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.models.vote import Vote
from app.services import server_load

logger = logging.getLogger(__name__)

#: What an administrator did from Admin, as a campaign's GMs read it (#1396).
ADMIN_DID: dict[NotificationKind, str] = {
    NotificationKind.admin_processing_again: (
        "An administrator is processing the recording again"
    ),
    NotificationKind.admin_new_summary: "An administrator asked for a new summary",
    NotificationKind.admin_stopped_processing: (
        "An administrator stopped processing the recording"
    ),
    NotificationKind.admin_wiki_suggestions: (
        "An administrator asked for wiki suggestions again"
    ),
}

#: Kinds only a GM may see. Not the same list as the ``gm_tasks`` *category*:
#: an ownership offer is addressed to one person who may well be a player, and
#: the category is a settings row, not an audience rule.
GM_ONLY_KINDS: frozenset[NotificationKind] = frozenset(
    {
        NotificationKind.transcript_ready,
        NotificationKind.transcript_failed,
        NotificationKind.voices_to_name,
        NotificationKind.wiki_suggestions,
        NotificationKind.member_joined,
        NotificationKind.safety_waiting,
        # The GM's warnings, which used to go to the whole table's channel
        # (D151, #736).
        NotificationKind.session_at_risk,
        NotificationKind.audio_deletion_pending,
        # A reveal taken back down is the GM's business (O10, lane 10 PR 4b).
        NotificationKind.reveal_taken_back,
        # A vote nobody could decide (D405): theirs to pick a time for.
        NotificationKind.vote_undecided,
        *ADMIN_DID,
    }
)

#: Kinds about a session whose line carries its time, so a DM carries the
#: time too (D152: "for session news the time").
SESSION_NEWS_KINDS: frozenset[str] = frozenset(
    {
        NotificationKind.session_confirmed.value,
        NotificationKind.session_reminder.value,
        NotificationKind.rsvp_requested.value,
        NotificationKind.session_cancelled.value,
        NotificationKind.session_at_risk.value,
    }
)

#: Lane 7's discussion kinds. Their audience is the thread's (and the post's),
#: not the campaign's, so they are sent and rendered by
#: ``app.services.discussion_telling`` through the audience service.
DISCUSSION_KINDS: frozenset[NotificationKind] = frozenset(
    {
        NotificationKind.thread_started,
        NotificationKind.thread_reply,
        NotificationKind.rumour_decided,
        NotificationKind.thread_widened,
    }
)


@dataclass(frozen=True)
class RenderedNotification:
    """One notification as one reader sees it right now."""

    id: uuid.UUID
    kind: str
    what: str
    meta: str | None
    href: str | None
    unread: bool
    unavailable: bool
    created_at: datetime
    campaign_id: uuid.UUID | None
    # The number of the session it is about (#760, D86), when it is about one
    # the reader can still see. ``what`` already says it; this is for a client
    # that wants to draw it on its own.
    session_number: int | None = None


# ── The audience ──────────────────────────────────────────────────────────────


async def campaign_members(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    gm_only: bool = False,
    exclude: Iterable[uuid.UUID] = (),
) -> list[uuid.UUID]:
    """Who may hear about something that happened in this campaign.

    The only definition of a campaign notification's audience. ``gm_only``
    narrows it to members holding the ``gm`` role — deliberately by role and
    not by ownership, because an owner who plays sees what players see (#644).
    """
    query = select(CampaignMember.user_id).where(
        CampaignMember.campaign_id == campaign_id
    )
    if gm_only:
        query = query.where(CampaignMember.role == MemberRole.gm)
    rows = await db.execute(query)
    skip = set(exclude)
    return [uid for uid in rows.scalars().all() if uid not in skip]


async def members_yet_to_vote(
    db: AsyncSession, session_id: uuid.UUID, campaign_id: uuid.UUID
) -> list[uuid.UUID]:
    """Members of the campaign with no vote on any of this session's slots."""
    voted = await db.execute(
        select(Vote.user_id)
        .join(TimeSlot, Vote.time_slot_id == TimeSlot.id)
        .where(TimeSlot.session_id == session_id)
    )
    return await campaign_members(db, campaign_id, exclude=set(voted.scalars().all()))


# ── Writing ───────────────────────────────────────────────────────────────────


async def notify(
    db: AsyncSession,
    *,
    kind: NotificationKind | str,
    subject_type: str,
    subject_id: uuid.UUID,
    recipients: Iterable[User | uuid.UUID],
    campaign_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    in_bell: bool = True,
) -> list[Notification]:
    """Write one row per recipient and queue their external delivery.

    ``in_bell=False`` writes rows that are delivered but never shown in the
    bell or counted in its badge (#736): the earlier reminders (D153) and the
    star-and-wish ask Home already makes (D161).

    The actor is dropped: nobody is told about their own action. Duplicate
    recipients collapse, so one call is at most one row per person per
    (kind, subject) however the caller assembled the list — a second, genuinely
    separate event (a session rescheduled twice) is a second call and rightly a
    second row.

    Best-effort by construction: the inserts run in a SAVEPOINT, so a failure
    here can never roll back the event that caused it. Returns the rows it
    wrote, or ``[]`` if it wrote none.

    The caller commits. Delivery is queued immediately, and
    ``deliver_notification`` retries a row it cannot find yet — see that task
    for why that is the right way round.
    """
    kind_value = NotificationKind(kind).value
    wanted: list[uuid.UUID] = []
    seen: set[uuid.UUID] = set()
    for recipient in recipients:
        rid = recipient.id if isinstance(recipient, User) else recipient
        if rid is None or rid == actor_id or rid in seen:
            continue
        seen.add(rid)
        wanted.append(rid)
    if not wanted:
        return []

    rows = [
        Notification(
            user_id=rid,
            campaign_id=campaign_id,
            kind=kind_value,
            subject_type=subject_type,
            subject_id=subject_id,
            in_bell=in_bell,
        )
        for rid in wanted
    ]
    try:
        async with db.begin_nested():
            db.add_all(rows)
            await db.flush()
    except Exception:
        logger.exception(
            "Could not record %s notifications for subject %s", kind_value, subject_id
        )
        return []

    # One hop to the publish thread for the whole batch, not one per row (#841).
    await off_loop(_queue_deliveries, [row.id for row in rows])
    return rows


async def notify_campaign(
    db: AsyncSession,
    *,
    kind: NotificationKind | str,
    campaign_id: uuid.UUID,
    subject_type: str,
    subject_id: uuid.UUID,
    gm_only: bool = False,
    actor_id: uuid.UUID | None = None,
    exclude: Iterable[uuid.UUID] = (),
    recipients: Iterable[User | uuid.UUID] | None = None,
    in_bell: bool = True,
) -> list[Notification]:
    """``notify`` with the campaign's own audience worked out for you.

    Pass ``recipients`` only for an audience narrower than "the members" that
    the caller has already computed (who has not voted yet, the one person an
    offer is addressed to).
    """
    if recipients is None:
        recipients = await campaign_members(
            db, campaign_id, gm_only=gm_only, exclude=exclude
        )
    return await notify(
        db,
        kind=kind,
        subject_type=subject_type,
        subject_id=subject_id,
        recipients=recipients,
        campaign_id=campaign_id,
        actor_id=actor_id,
        in_bell=in_bell,
    )


async def notify_member_joined(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    actor_id: uuid.UUID | None = None,
) -> list[Notification]:
    """Tell the GMs somebody became a member. Three doors, one notification.

    People arrive by redeeming an invite, by having a join request approved, or
    by a GM adding them from the member search, and all three end in the same
    ``CampaignMember`` row. Call this straight after that row is flushed, so
    the arrival is already part of the audience it is announced to.

    ``actor_id`` is whoever caused it — the joiner themselves, or the GM who
    approved or added them. They are dropped from the recipients, which is what
    stops anyone being told about their own click.
    """
    return await notify_campaign(
        db,
        kind=NotificationKind.member_joined,
        campaign_id=campaign_id,
        subject_type="membership",
        subject_id=user_id,
        gm_only=True,
        actor_id=actor_id or user_id,
    )


async def notify_added(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    actor_id: uuid.UUID | None,
) -> None:
    """Somebody was made a member without an invitation: tell the GMs, and tell
    them. The page behind an invitation says whether sessions can be recorded,
    and they never saw it (#1151)."""
    await notify_member_joined(db, campaign_id, user_id, actor_id=actor_id)
    await notify(
        db,
        kind=NotificationKind.added_to_campaign,
        campaign_id=campaign_id,
        subject_type="membership",
        subject_id=actor_id or user_id,
        recipients=[user_id],
        actor_id=actor_id,
    )


async def notify_reveal_taken_back(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    subject_type: str,
    subject_id: uuid.UUID,
    actor_id: uuid.UUID | None,
) -> list[Notification]:
    """Tell the campaign's other GMs a reveal came back down (O10, #736;
    D238, #896).

    The GM who did it already knows — pressing "take back" is confirmation
    enough — and is dropped from the audience the same way
    ``notify_member_joined`` drops the person who caused that event. A
    campaign run by one GM gets no row at all, which is correct: there is
    nobody else to tell.

    One function for both shapes a reveal takes: a shelf card's (
    ``subject_type="session"``) and a handout's (``subject_type="lore_entry"``,
    #896) — the row is a reference to what was shown either way, never its
    content, so nothing else about the two differs.
    """
    return await notify_campaign(
        db,
        kind=NotificationKind.reveal_taken_back,
        campaign_id=campaign_id,
        subject_type=subject_type,
        subject_id=subject_id,
        gm_only=True,
        actor_id=actor_id,
    )


def _broker_unreachable(exc: BaseException) -> bool:
    """True if ``exc`` says the broker cannot be reached at all (#841).

    That is a fact about the connection, not about the one message: the next
    recipient's publish would wait out the same timeout and fail the same way.
    Anything else (an unserialisable payload, say) is about that message alone.
    Celery wraps connection failures in kombu's ``OperationalError``; the raw
    socket and redis-py errors are listed for the paths that do not go through
    kombu.
    """
    from kombu.exceptions import OperationalError
    from redis.exceptions import ConnectionError as RedisConnectionError
    from redis.exceptions import TimeoutError as RedisTimeoutError

    return isinstance(
        exc,
        (
            OperationalError,
            RedisConnectionError,
            RedisTimeoutError,
            ConnectionError,
            TimeoutError,
            OSError,
        ),
    )


def _queue_deliveries(notification_ids: list[uuid.UUID]) -> None:
    """``_queue_delivery`` for each row. Blocking: call it through ``off_loop``.

    Stops at the first publish that fails because the broker is unreachable:
    with N recipients and a dead broker, trying each would cost N timeouts, one
    after another, on the single publish thread. The in-app rows are already
    written, so the skipped recipients lose only the outbound message — as the
    one that failed did. A failure that is not about connectivity does not stop
    the others.
    """
    for index, notification_id in enumerate(notification_ids):
        if _queue_delivery(notification_id) is False:
            skipped = len(notification_ids) - index - 1
            if skipped:
                logger.warning(
                    "Broker unreachable; not queueing delivery for the remaining "
                    "%d notification(s) in this batch",
                    skipped,
                )
            return


def _queue_delivery(notification_id: uuid.UUID) -> bool:
    """Hand one row to the delivery task, logging a broker refusal rather than
    raising it — the in-app row is already written and is the part that matters.

    Returns ``False`` when the broker was unreachable (the caller should stop
    trying), ``True`` otherwise, including for a failure specific to this row.

    Blocking (a Celery publish): from async code, go through ``off_loop``."""
    try:
        from app.tasks.notifications import deliver_notification

        deliver_notification.delay(str(notification_id))
    except Exception as exc:
        logger.warning(
            "Could not queue delivery for notification %s: %s", notification_id, exc
        )
        return not _broker_unreachable(exc)
    return True


# ── Reading ───────────────────────────────────────────────────────────────────


def _zone(tz_name: str | None) -> ZoneInfo:
    """The reader's zone, falling back to UTC for a missing or invalid name."""
    try:
        return ZoneInfo(tz_name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _ago(moment: datetime, now: datetime) -> str:
    """ "2 hours ago", in the fewest words that are still true."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    seconds = (now - moment).total_seconds()
    if seconds < 60:
        return "just now"
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    days = hours // 24
    if days < 30:
        return f"{days} day{'s' if days != 1 else ''} ago"
    months = days // 30
    if months < 12:
        return f"{months} month{'s' if months != 1 else ''} ago"
    years = days // 365
    return f"{years} year{'s' if years != 1 else ''} ago"


_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)
_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _day(moment: datetime, zone: ZoneInfo) -> str:
    """ "Mon 22 Sep" in the reader's own time.

    Built by hand rather than with ``strftime``: ``%-d`` is a GNU extension and
    ``%b``/``%a`` follow the process locale, and a notification's wording should
    not depend on either.
    """
    local = moment.astimezone(zone)
    return f"{_DAYS[local.weekday()]} {local.day} {_MONTHS[local.month - 1]}"


def _clock(moment: datetime, zone: ZoneInfo) -> str:
    """ "8:00 PM CET" in the reader's own time, with the zone's abbreviation."""
    local = moment.astimezone(zone)
    hour = local.hour % 12 or 12
    meridiem = "AM" if local.hour < 12 else "PM"
    return f"{hour}:{local.minute:02d} {meridiem} {local.tzname()}"


def _relative_day(moment: datetime, ctx: "_Context") -> str:
    """ "Today", "Tomorrow", or "Mon 22 Sep", in the reader's zone."""
    local = moment.astimezone(ctx.zone).date()
    today = ctx.now.astimezone(ctx.zone).date()
    if local == today:
        return "Today"
    if (local - today).days == 1:
        return "Tomorrow"
    return _day(moment, ctx.zone)


def _title(session_title: str | None) -> str:
    return session_title or "A session"


def _subject(session: Session | None) -> str:
    """How a bell row names a session: "Session 14" (#760, D86).

    The number, not the title, because a bell row is one of the tight places
    D86 gives the number to — "3 wiki suggestions are waiting from Session
    13" — and because it is the name that does not change under the reader
    between the notification and the click. The title is the fallback for a
    session that somehow has no number.
    """
    if session is not None and session.number is not None:
        return f"Session {session.number}"
    return _title(session.title if session else None)


def _page_name(notification: Notification, ctx: "_Context") -> str:
    """How a row names a wiki page to *this* reader: its title to a GM of
    the campaign, and to anyone else the name everyone at the table reads —
    an unidentified item's ``player_title`` (IS-122, #877). The same
    sentence is the bell's line, the email's and the Discord message's."""
    from app.services import wiki_audience, wiki_text

    entry = ctx.lore_entries.get(notification.subject_id)
    if entry is None:
        return "A handout"
    is_gm = ctx.roles.get(notification.campaign_id) == MemberRole.gm
    return wiki_audience.title_for(
        entry, wiki_text.GM_VIEWER if is_gm else wiki_text.TABLE_VIEWER
    )


@dataclass
class _Context:
    """Everything ``render`` needs, fetched once for a whole page of rows."""

    reader: User
    now: datetime
    zone: ZoneInfo
    roles: dict[uuid.UUID, MemberRole]
    campaigns: dict[uuid.UUID, Campaign]
    sessions: dict[uuid.UUID, Session]
    slot_counts: dict[uuid.UUID, int]
    proposal_counts: dict[uuid.UUID, int]
    people: dict[uuid.UUID, str]
    offers: dict[uuid.UUID, CampaignOwnershipOffer]
    # The reader's own "are you in?" answer per session, for the reminder's
    # line (#736): only somebody with no answer is asked again.
    rsvps: dict[uuid.UUID, str | None]
    server_offers: dict[uuid.UUID, ServerOwnershipOffer]
    # A handout's own page (lane 8 PR 5, ``handout_shown``). Loaded by id only
    # — never its body, which may hold blocks this reader cannot see; the
    # sentence uses only the title.
    lore_entries: dict[uuid.UUID, LoreEntry]
    # The level that is waiting on a character's page now (D255,
    # ``level_waiting``), by that page; absent once it is reached or taken
    # back, and in a campaign that no longer levels by milestones.
    waiting_levels: dict[uuid.UUID, int] = field(default_factory=dict)
    # A new campaign's invite, by id, and that campaign (``campaign_invitation``).
    # The reader is not a member of it, so it cannot sit in ``campaigns``,
    # which is what the membership rules above are asked of.
    invites: dict[uuid.UUID, CampaignInvite] = field(default_factory=dict)
    invite_campaigns: dict[uuid.UUID, Campaign] = field(default_factory=dict)


async def _build_context(
    db: AsyncSession,
    notifications: Sequence[Notification],
    reader: User,
    zone: ZoneInfo | None = None,
) -> _Context:
    campaign_ids = {n.campaign_id for n in notifications if n.campaign_id}
    session_ids = {n.subject_id for n in notifications if n.subject_type == "session"}
    offer_ids = {
        n.subject_id for n in notifications if n.subject_type == "ownership_offer"
    }
    server_offer_ids = {
        n.subject_id
        for n in notifications
        if n.subject_type == "server_ownership_offer"
    }
    person_ids = {n.subject_id for n in notifications if n.subject_type == "membership"}
    invite_ids = {
        n.subject_id for n in notifications if n.subject_type == "campaign_invite"
    }
    lore_entry_ids = {
        n.subject_id for n in notifications if n.subject_type == "lore_entry"
    }

    roles: dict[uuid.UUID, MemberRole] = {}
    campaigns: dict[uuid.UUID, Campaign] = {}
    if campaign_ids:
        rows = await db.execute(
            select(CampaignMember.campaign_id, CampaignMember.role).where(
                CampaignMember.user_id == reader.id,
                CampaignMember.campaign_id.in_(campaign_ids),
            )
        )
        roles = {r.campaign_id: r.role for r in rows}
        found = await db.execute(select(Campaign).where(Campaign.id.in_(campaign_ids)))
        campaigns = {c.id: c for c in found.scalars().all()}

    sessions: dict[uuid.UUID, Session] = {}
    slot_counts: dict[uuid.UUID, int] = {}
    proposal_counts: dict[uuid.UUID, int] = {}
    if session_ids:
        found_sessions = await db.execute(
            select(Session).where(Session.id.in_(session_ids))
        )
        sessions = {s.id: s for s in found_sessions.scalars().all()}
        slot_rows = await db.execute(
            select(TimeSlot.session_id, func.count())
            .where(TimeSlot.session_id.in_(session_ids))
            .group_by(TimeSlot.session_id)
        )
        slot_counts = {sid: count for sid, count in slot_rows}
        proposal_rows = await db.execute(
            select(LoreEntry.linked_session_id, func.count())
            .where(
                LoreEntry.linked_session_id.in_(session_ids),
                LoreEntry.proposed_by_bot.is_(True),
                LoreEntry.deleted_at.is_(None),
            )
            .group_by(LoreEntry.linked_session_id)
        )
        proposal_counts = {sid: count for sid, count in proposal_rows}

    rsvps: dict[uuid.UUID, str | None] = {}
    reminder_sessions = {
        n.subject_id
        for n in notifications
        if n.kind == NotificationKind.session_reminder.value
    }
    if reminder_sessions:
        from app.models.session_attendance import SessionAttendance

        rsvp_rows = await db.execute(
            select(SessionAttendance.session_id, SessionAttendance.rsvp_status).where(
                SessionAttendance.user_id == reader.id,
                SessionAttendance.session_id.in_(reminder_sessions),
            )
        )
        rsvps = {
            sid: (status.value if status is not None else None)
            for sid, status in rsvp_rows
        }

    offers: dict[uuid.UUID, CampaignOwnershipOffer] = {}
    if offer_ids:
        found_offers = await db.execute(
            select(CampaignOwnershipOffer).where(
                CampaignOwnershipOffer.id.in_(offer_ids)
            )
        )
        offers = {o.id: o for o in found_offers.scalars().all()}
        person_ids |= {o.from_user_id for o in offers.values()}
        person_ids |= {o.to_user_id for o in offers.values()}

    server_offers: dict[uuid.UUID, ServerOwnershipOffer] = {}
    if server_offer_ids:
        found_server_offers = await db.execute(
            select(ServerOwnershipOffer).where(
                ServerOwnershipOffer.id.in_(server_offer_ids)
            )
        )
        server_offers = {o.id: o for o in found_server_offers.scalars().all()}
        person_ids |= {o.from_user_id for o in server_offers.values()}
        person_ids |= {o.to_user_id for o in server_offers.values()}

    invites: dict[uuid.UUID, CampaignInvite] = {}
    invite_campaigns: dict[uuid.UUID, Campaign] = {}
    if invite_ids:
        found_invites = await db.execute(
            select(CampaignInvite).where(CampaignInvite.id.in_(invite_ids))
        )
        invites = {i.id: i for i in found_invites.scalars().all()}
        person_ids |= {i.created_by for i in invites.values() if i.created_by}
        found_new = await db.execute(
            select(Campaign).where(
                Campaign.id.in_({i.campaign_id for i in invites.values()})
            )
        )
        invite_campaigns = {c.id: c for c in found_new.scalars().all()}

    people: dict[uuid.UUID, str] = {}
    if person_ids:
        found_people = await db.execute(select(User).where(User.id.in_(person_ids)))
        people = {u.id: u.effective_display_name for u in found_people.scalars().all()}

    # Only the id and title columns matter to the sentence — never `.body`
    # (see tests/wiki/test_body_readers.py): a handout's title is public to
    # anyone the notification was already written for.
    lore_entries: dict[uuid.UUID, LoreEntry] = {}
    if lore_entry_ids:
        found_entries = await db.execute(
            select(LoreEntry).where(LoreEntry.id.in_(lore_entry_ids))
        )
        lore_entries = {e.id: e for e in found_entries.scalars().all()}

    waiting_levels: dict[uuid.UUID, int] = {}
    waiting_pages = {
        n.subject_id
        for n in notifications
        if n.kind == NotificationKind.level_waiting.value
    }
    if waiting_pages:
        from app.models.sheet import CharacterSheet

        found_levels = await db.execute(
            select(
                CharacterSheet.lore_entry_id,
                CharacterSheet.campaign_id,
                CharacterSheet.level_waiting_to,
            ).where(
                CharacterSheet.lore_entry_id.in_(waiting_pages),
                CharacterSheet.level_waiting_to.is_not(None),
            )
        )
        for page_id, campaign_id, level in found_levels:
            campaign = campaigns.get(campaign_id)
            if campaign is not None and campaign.advancement == "milestone":
                waiting_levels[page_id] = level

    return _Context(
        reader=reader,
        now=datetime.now(timezone.utc),
        zone=zone or _zone(reader.timezone),
        roles=roles,
        campaigns=campaigns,
        sessions=sessions,
        slot_counts=slot_counts,
        proposal_counts=proposal_counts,
        people=people,
        offers=offers,
        rsvps=rsvps,
        server_offers=server_offers,
        lore_entries=lore_entries,
        waiting_levels=waiting_levels,
        invites=invites,
        invite_campaigns=invite_campaigns,
    )


def _still_visible(notification: Notification, ctx: _Context) -> bool:
    """Whether *reader* may still see what this notification is about.

    Four questions, all asked of the world as it is now: does the campaign
    still exist, is the reader still in it, do they still hold the role the
    kind requires, and is the subject still there.
    """
    kind = NotificationKind(notification.kind)
    if notification.campaign_id is not None:
        campaign = ctx.campaigns.get(notification.campaign_id)
        if campaign is None or campaign.deleted_at is not None:
            return False
        role = ctx.roles.get(notification.campaign_id)
        if role is None:
            return False
        if kind in GM_ONLY_KINDS and role != MemberRole.gm:
            return False

    if notification.subject_type == "session":
        session = ctx.sessions.get(notification.subject_id)
        if session is None:
            return False
        if (
            notification.campaign_id is not None
            and session.campaign_id != notification.campaign_id
        ):
            return False
    elif notification.subject_type == "ownership_offer":
        if notification.subject_id not in ctx.offers:
            return False
    elif notification.subject_type == "server_ownership_offer":
        if notification.subject_id not in ctx.server_offers:
            return False
    elif notification.subject_type == "membership":
        if notification.subject_id not in ctx.people:
            return False
    elif notification.subject_type == "campaign":
        if notification.subject_id not in ctx.campaigns:
            return False
    elif notification.subject_type == "campaign_invite":
        # Gone with its campaign (the invite cascades). Used, expired and
        # withdrawn invites are still here: the sentence says which.
        if notification.subject_id not in ctx.invites:
            return False
    elif notification.subject_type == "lore_entry":
        entry = ctx.lore_entries.get(notification.subject_id)
        if entry is None or entry.deleted_at is not None:
            return False
    return True


def _deletion_pending_what(session: Session | None) -> str:
    """What a deletion warning is about: the recording, the transcript, or both.

    One kind carries both warnings (#680): the row is a reference to the
    session, and what is about to go is read off the session when the sentence
    is — the same way every other sentence here is built — so a warning that
    covers a recording and a transcript is one row naming both rather than two
    rows. Each is named only once it has actually been warned about and while
    it is still in its bin. "recording" is what this said before transcripts
    had a bin, and what it falls back to when neither is in one any more.
    """
    if session is None:
        return "recording"
    recording = (
        session.audio_processing_status == AudioProcessingStatus.trashed
        and session.audio_deletion_warned_at is not None
    )
    transcript = (
        session.transcript_trashed_at is not None
        and session.transcript_deletion_warned_at is not None
    )
    if recording and transcript:
        return "recording and transcript"
    if transcript:
        return "transcript"
    return "recording"


def _invitation_sentence(
    notification: Notification, ctx: _Context
) -> tuple[str, str | None]:
    """The invitation sentence, with the join link while it works.

    Built when it is opened (like every sentence here): an invite that has
    been used, has run out of time or was withdrawn, or whose campaign no
    longer takes people, says so instead of offering a link that would fail.
    Nothing but the GM's name and the campaign's name travels, so the email
    and the DM carry no campaign content.
    """
    from app.services.invite_service import invite_is_live

    invite = ctx.invites.get(notification.subject_id)
    if invite is None:
        return "No longer available", None
    campaign = ctx.invite_campaigns.get(invite.campaign_id)
    who = (ctx.people.get(invite.created_by) if invite.created_by else None) or (
        "Someone"
    )
    name = campaign.name if campaign is not None else "a campaign"
    line = f"{who} invited you to {name}."
    if invite.revoked_at is not None:
        return f"{line} The invitation was withdrawn.", None
    if invite.max_uses is not None and invite.use_count >= invite.max_uses:
        return f"{line} Someone has already used the invitation.", None
    if not invite_is_live(invite):
        return f"{line} The invitation has expired.", None
    if campaign is None or campaign.deleted_at is not None or campaign.is_quiet:
        return f"{line} The invitation is no longer open.", None
    return line, f"/join/{invite.code}"


def _sentence(notification: Notification, ctx: _Context) -> tuple[str, str | None]:
    """The one sentence for this kind, and the app route it points at.

    Fact first, short, ordinary words, no exclamation marks (D66). The reader's
    own timezone decides what "Mon 22 Sep" means.
    """
    kind = NotificationKind(notification.kind)
    session = ctx.sessions.get(notification.subject_id)
    title = _subject(session)
    session_href = f"/sessions/{notification.subject_id}"
    campaign_href = f"/campaigns/{notification.campaign_id}"

    if kind is NotificationKind.session_scheduled:
        # The one row where the title is the news: nobody knows yet what the
        # new session is about, and its number alone would not tell them.
        named = session.title if session is not None else None
        if named and named != title:
            return f"A new session: {title} · {named}", session_href
        return f"A new session: {title}", session_href

    if kind is NotificationKind.session_confirmed:
        when = session.confirmed_time if session else None
        if when is None:
            return f"{title} is on", session_href
        return (
            f"{title} is confirmed: {_day(when, ctx.zone)}, {_clock(when, ctx.zone)}",
            session_href,
        )

    if kind is NotificationKind.session_cancelled:
        return f"{title} is canceled", session_href

    if kind is NotificationKind.vote_opened:
        options = ctx.slot_counts.get(notification.subject_id, 0)
        noun = "option" if options == 1 else "options"
        return (
            f"A time vote opened for {title}: {options} {noun}",
            f"{session_href}#vote",
        )

    if kind is NotificationKind.vote_undecided:
        return (
            f"Nobody is free at any of the times for {title}. The vote is still open",
            f"{session_href}#vote",
        )

    if kind is NotificationKind.rsvp_requested:
        when = session.confirmed_time if session else None
        if when is None:
            return f"Are you in? {title}", f"{session_href}#rsvp"
        return (
            f"Are you in? {title}, {_day(when, ctx.zone)}",
            f"{session_href}#rsvp",
        )

    if kind is NotificationKind.transcript_ready:
        # Straight to the GM's Review tab (SESS-4, #730), as Home's "approve
        # the transcript" is: approving is done there, not on Read.
        return f"A transcript to review · {title}", f"{session_href}/review"

    if kind is NotificationKind.transcript_failed:
        # The GM's Review tab says why and carries Try again (SESS-4, #730);
        # the sentence only has to say that there is something to do there
        # (D96). A session that is not played yet is sent on to its page.
        return (
            f"Wayside Table couldn't transcribe a recording · {title}",
            f"{session_href}/review",
        )

    if kind in ADMIN_DID:
        return f"{ADMIN_DID[kind]} · {title}", f"{session_href}/review"

    if kind is NotificationKind.voices_to_name:
        # The GM names the voices on the session page; the summary waits for
        # them (#1541, D394).
        return f"Name the voices for {title}", f"{session_href}/review"

    if kind is NotificationKind.summary_ready:
        return f"{title}'s recap is ready", session_href

    if kind is NotificationKind.wiki_suggestions:
        count = ctx.proposal_counts.get(notification.subject_id, 0)
        if count == 1:
            what = f"1 wiki suggestion is waiting from {title}"
        else:
            what = f"{count} wiki suggestions are waiting from {title}"
        return what, f"{campaign_href}/wiki/proposals"

    if kind is NotificationKind.member_joined:
        campaign = ctx.campaigns.get(notification.campaign_id)
        who = ctx.people.get(notification.subject_id, "Someone")
        where = campaign.name if campaign else "this campaign"
        return f"{who} joined {where}", campaign_href

    if kind is NotificationKind.added_to_campaign:
        campaign = ctx.campaigns.get(notification.campaign_id)
        who = ctx.people.get(notification.subject_id, "Someone")
        said = f"{who} added you to {campaign.name if campaign else 'a campaign'}"
        if campaign and campaign.ai_enabled:
            said += ". Sessions can be recorded"
        return said, campaign_href

    if kind in (NotificationKind.ai_turned_on, NotificationKind.ai_turned_off):
        campaign = ctx.campaigns.get(notification.campaign_id)
        who = ctx.people.get(notification.subject_id, "Someone")
        where = campaign.name if campaign else "this campaign"
        if kind is NotificationKind.ai_turned_on:
            said = f"{who} turned on AI features in {where}. Sessions can be recorded"
        else:
            said = (
                f"{who} turned off AI features in {where}. Sessions can’t be recorded"
            )
        return said, campaign_href

    if kind is NotificationKind.ownership_offer:
        offer = ctx.offers.get(notification.subject_id)
        who = ctx.people.get(offer.from_user_id, "Someone") if offer else "Someone"
        return f"{who} has offered you this campaign", campaign_href

    if kind is NotificationKind.ownership_answered:
        if notification.subject_type == "server_ownership_offer":
            server_offer = ctx.server_offers.get(notification.subject_id)
            who = (
                ctx.people.get(server_offer.to_user_id, "Someone")
                if server_offer
                else "Someone"
            )
            outcome = server_offer.outcome if server_offer else None
            if outcome == "accepted":
                return f"{who} accepted ownership of this server", "/admin"
            if outcome == "declined":
                return f"{who} turned down this server", "/admin"
            if outcome == "expired":
                return f"The offer to {who} expired", "/admin"
            return f"The offer to {who} was withdrawn", "/admin"
        offer = ctx.offers.get(notification.subject_id)
        who = ctx.people.get(offer.to_user_id, "Someone") if offer else "Someone"
        outcome = offer.outcome if offer else None
        if outcome == "accepted":
            return f"{who} accepted this campaign", campaign_href
        if outcome == "declined":
            return f"{who} turned down this campaign", campaign_href
        if outcome == "expired":
            return f"The offer to {who} expired", campaign_href
        return f"The offer to {who} was withdrawn", campaign_href

    if kind is NotificationKind.server_ownership_offer:
        server_offer = ctx.server_offers.get(notification.subject_id)
        who = (
            ctx.people.get(server_offer.from_user_id, "Someone")
            if server_offer
            else "Someone"
        )
        return f"{who} has offered you this server", "/admin"

    if kind is NotificationKind.campaign_handed_on:
        campaign = ctx.campaigns.get(notification.campaign_id)
        name = campaign.name if campaign else "This campaign"
        return f"{name} has a new owner", campaign_href

    if kind is NotificationKind.calendar_invite:
        return f"A calendar invite for {title}", session_href

    if kind is NotificationKind.safety_waiting:
        # Nothing from the submission: not its words, not its kind, not the
        # session it is about (#121). The page is where it is read.
        return "Something is waiting in Table rules & safety", (
            f"{campaign_href}/safety"
        )

    if kind is NotificationKind.session_reminder:
        # "Tomorrow: Session 14 at 8:00 PM · You said you're in" (EXT-5). The
        # day is relative to when it is read, so a reminder read late says
        # what is true then. Only somebody with no answer is asked again;
        # everybody else is told what they said (#736, lane 4's deferral).
        when = session.confirmed_time if session else None
        if when is None:
            return f"{title} is coming up", session_href
        line = f"{_relative_day(when, ctx)}: {title} at {_clock(when, ctx.zone)}"
        answer = ctx.rsvps.get(notification.subject_id)
        if answer == "yes":
            return f"{line} · You said you're in", session_href
        if answer == "maybe":
            return f"{line} · You said maybe", f"{session_href}#rsvp"
        if answer == "no":
            return f"{line} · You said you can't come", session_href
        return f"{line} · Are you in?", f"{session_href}#rsvp"

    if kind is NotificationKind.session_at_risk:
        # The numbers are not stored and not recomputed here: the page says
        # who has answered what, and it is one click away.
        when = session.confirmed_time if session else None
        if when is None:
            return f"{title} may be short of players", session_href
        return (
            f"{title} may be short of players · {_day(when, ctx.zone)}",
            session_href,
        )

    if kind is NotificationKind.audio_deletion_pending:
        return (
            f"Wayside Table will delete {title}'s {_deletion_pending_what(session)} soon",
            f"{session_href}/review",
        )

    if kind is NotificationKind.feedback_requested:
        # Home's own ask (IS-213), where it is answered. Never in the bell.
        return f"{title}: what went well, and what would you change?", "/dashboard"

    if kind is NotificationKind.reveal_taken_back:
        # For the campaign's other GMs (O10; D238, #896): the one who took
        # it back already knows, and is dropped from the audience (see
        # ``notify_reveal_taken_back``). No detail from the reveal itself
        # travels here — the row is a reference to what was shown, not to
        # what it said.
        if notification.subject_type == "lore_entry":
            # A handout's own take-back (#896): named at its page, not a
            # session — a handout may be shown between sessions at all.
            name = _page_name(notification, ctx)
            return (
                f"A reveal was taken back · {name}",
                f"/wiki/{notification.subject_id}",
            )
        return f"A reveal was taken back · {title}", session_href

    if kind is NotificationKind.handout_shown:
        # The title only — never anything derived from the page's body, which
        # may hold blocks this reader cannot see (§3.8) — and the title as
        # this reader knows it (#877).
        name = _page_name(notification, ctx)
        return f"{name} was shared with you", f"/wiki/{notification.subject_id}"

    if kind is NotificationKind.level_waiting:
        # The GM of a milestone campaign said so (D255, #1007). The level is
        # read off the sheet's mark as it stands, like every sentence here: a
        # level since reached, or taken back, is not said to be waiting.
        name = _page_name(notification, ctx)
        sheet_href = f"{campaign_href}/wiki/{notification.subject_id}/sheet"
        level = ctx.waiting_levels.get(notification.subject_id)
        if level is None:
            return f"A level was waiting for {name}", sheet_href
        return f"Level {level} is waiting for {name}", sheet_href

    if kind is NotificationKind.campaign_invitation:
        return _invitation_sentence(notification, ctx)

    if kind is NotificationKind.backup_failed:
        return "A scheduled backup failed", "/admin/backup"

    if kind is NotificationKind.server_filling_up:
        return server_load.sentence(notification.subject_id), "/admin/health"

    if kind in (NotificationKind.erasure_finished, NotificationKind.erasure_incomplete):
        who = ctx.people.get(notification.subject_id, "Someone")
        # An administrator outside the campaign has no page of it to go to.
        href = f"{campaign_href}/members" if notification.campaign_id else None
        if kind is NotificationKind.erasure_finished:
            return f"{who}’s recordings were erased", href
        return f"Not all of {who}’s recordings could be erased", href

    if kind in DISCUSSION_KINDS:
        # Worked out by ``discussion_telling.bell_lines`` in ``render_many``;
        # reaching here means a discussion row whose subject type is wrong.
        return "No longer available", None

    # Unreachable while every kind is handled; a new kind lands here loudly
    # rather than silently rendering nothing.
    raise KeyError(f"No sentence is defined for notification kind {kind.value!r}")


async def render_many(
    db: AsyncSession,
    notifications: Sequence[Notification],
    reader: User,
    *,
    zone: ZoneInfo | None = None,
) -> list[RenderedNotification]:
    """Render a page of notifications in a fixed number of queries.

    The bell asks for twenty at a time; rendering them one at a time would be
    forty round trips for one panel. Everything the sentences need is loaded
    up front by subject type instead.

    *zone* overrides the reader's own for the times in the sentences: an email
    or a DM uses ``reader_time.reader_zone`` (the reader's zone, else the
    campaign's, else UTC) where the bell has only the reader's.
    """
    if not notifications:
        return []
    ctx = await _build_context(db, notifications, reader, zone)
    # Discussions (lane 7) are worked out by their own module, through the
    # audience service: whether this reader can still see the thread and the
    # post, and the sentence. Imported here, not at the top: it notifies
    # through this module.
    from app.services import discussion_telling

    lines = await discussion_telling.bell_lines(db, notifications, reader)
    rendered: list[RenderedNotification] = []
    for notification in notifications:
        campaign = (
            ctx.campaigns.get(notification.campaign_id)
            if notification.campaign_id
            else None
        )
        campaign_name = (
            campaign.name if campaign and campaign.deleted_at is None else None
        )
        line = lines.get(notification.id)
        if not _still_visible(notification, ctx) or (
            line is not None and line.what is None
        ):
            rendered.append(
                RenderedNotification(
                    id=notification.id,
                    kind=notification.kind,
                    what="No longer available",
                    meta=campaign_name,
                    href=None,
                    unread=notification.read_at is None,
                    unavailable=True,
                    created_at=notification.created_at,
                    campaign_id=notification.campaign_id,
                )
            )
            continue
        if line is not None:
            what, href = line.what, line.href
        else:
            what, href = _sentence(notification, ctx)
        when = _ago(notification.created_at, ctx.now)
        meta = f"{campaign_name} · {when}" if campaign_name else when
        about = (
            ctx.sessions.get(notification.subject_id)
            if notification.subject_type == "session"
            else None
        )
        rendered.append(
            RenderedNotification(
                id=notification.id,
                kind=notification.kind,
                what=what,
                meta=meta,
                href=href,
                unread=notification.read_at is None,
                unavailable=False,
                created_at=notification.created_at,
                campaign_id=notification.campaign_id,
                session_number=about.number if about is not None else None,
            )
        )
    return rendered


async def render(
    db: AsyncSession,
    notification: Notification,
    reader: User,
    *,
    zone: ZoneInfo | None = None,
) -> RenderedNotification:
    """One notification, as *reader* sees it now. See ``render_many``."""
    return (await render_many(db, [notification], reader, zone=zone))[0]
