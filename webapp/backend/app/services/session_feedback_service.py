"""One star, one wish — the post-session prompt on Home (#727, IS-213/IS-216).

*"Session 13, last night: one star, one wish? A line each, for Dana. Not
required, and gone from here tomorrow either way."*

Two rules do most of the work here, and both are about **not nagging**:

1. **The window closes on its own.** The prompt is offered for 36 hours after a
   session, and then it is gone whether it was answered or not. Nothing
   re-surfaces it and nothing reminds anyone about it. "Gone from here
   tomorrow either way" is a promise the endpoint keeps by construction, not a
   setting. Since lane 10 (D161) the *first* ask can also go by email or DM to
   a player who has turned that on — once, when the session completes, and
   never into the bell (:func:`notify_asked`).
2. **One ask per person per session.** Any ``session_feedback`` row — an
   answer, or a "Not this time" — ends the asking. That is why the refusal is
   stored: a missing row and a declined prompt would otherwise be the same
   nothing, and the prompt would come back on the next page load.

**When did the session happen?** ``sessions`` has no ``completed_at``: the
status is a word, and nothing stamps the moment it was set. The anchor used
here is ``COALESCE(end_time, confirmed_time)`` — when the session was actually
scheduled to finish, else when it started — which is the same thing
``analytics_service`` treats as a completed session's date. It deliberately is
*not* ``updated_at``: any unrelated edit to the row moves that, so a GM fixing
a typo a fortnight later would re-open a window that had closed. The corollary
is that a completed session with no time at all (a tentative one force-completed
before it was ever scheduled) is never asked about, which is the right way to
be wrong.

**A GM is asked nothing about their own session.** The prompt is addressed to
the players — "a line each, for Dana" — so membership with the ``gm`` role in
that campaign excludes it. This is a filter on the *prompt*, not on the write:
the POST does not refuse a GM, because nothing asks one and a GM who posts
anyway has gone out of their way to.
"""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import Session, SessionStatus
from app.models.session_attendance import SessionAttendance
from app.models.session_feedback import SessionFeedback
from app.models.user import User
from app.schemas.session_feedback import (
    SessionFeedbackCreate,
    SessionFeedbackEntry,
    SessionFeedbackListResponse,
    StarWishPrompt,
)

#: How long after a session the prompt is offered. "Gone from here tomorrow
#: either way" — a day and a half, so a session that ran late on a Saturday is
#: still askable on Sunday evening, and never on Monday.
PROMPT_WINDOW = timedelta(hours=36)


class WindowClosed(Exception):
    """The session is outside ``PROMPT_WINDOW``, or was never really held."""


class AlreadyAnswered(Exception):
    """This person already answered or dismissed this session's prompt."""


def _held_at():
    """SQL for when the session happened — see the module docstring."""
    return func.coalesce(Session.end_time, Session.confirmed_time)


def _was_asked(session_id, user_id):
    """SQL: the attendance rule for who is asked (#122).

    When the GM has marked anybody as attended, only those people are asked.
    An RSVP row alone (``attended`` false) is not a record of attendance, so
    "recorded" means at least one row marked attended. With none, everybody is
    asked, as before.
    """
    marked = (
        select(SessionAttendance.id)
        .where(
            SessionAttendance.session_id == session_id,
            SessionAttendance.attended.is_(True),
        )
        .exists()
    )
    present = (
        select(SessionAttendance.id)
        .where(
            SessionAttendance.session_id == session_id,
            SessionAttendance.user_id == user_id,
            SessionAttendance.attended.is_(True),
        )
        .exists()
    )
    return or_(~marked, present)


def held_at(session: Session) -> datetime | None:
    """The Python-side twin of :func:`_held_at`."""
    return session.end_time or session.confirmed_time


def is_open(session: Session, *, now: datetime | None = None) -> bool:
    """Whether this session is still inside the asking window."""
    when = held_at(session)
    if session.status != SessionStatus.completed or when is None:
        return False
    return (now or datetime.now(timezone.utc)) - when <= PROMPT_WINDOW


async def get_prompts(db: AsyncSession, user_id: uuid.UUID) -> list[StarWishPrompt]:
    """Every session this person is being asked about: one per campaign.

    A player in two campaigns that both played last night is asked about both,
    at once (#980) — before this Home showed one, and the other only appeared
    on the next page load after the first was answered, which read as the
    same question twice. Within one campaign it is still one ask, about the
    newest session, so a group that played twice in a day is asked about the
    one they have just finished. Newest first across campaigns.

    An empty list is the ordinary answer — Home renders nothing rather than an
    empty card.
    """
    answered = (
        select(SessionFeedback.id)
        .where(
            SessionFeedback.session_id == Session.id,
            SessionFeedback.user_id == user_id,
        )
        .exists()
    )
    when = _held_at()
    # The cutoff is computed here rather than as ``now() - interval``: Postgres
    # ``now()`` is *transaction* start time, and the test harness runs a whole
    # test inside one transaction, so a SQL-side clock would disagree with the
    # Python-side one in :func:`is_open` by however long the test has been
    # running. Two clocks, one answer.
    cutoff = datetime.now(timezone.utc) - PROMPT_WINDOW
    rows = (
        await db.execute(
            # One row per campaign, its newest askable session: DISTINCT ON
            # keeps the first row of each campaign in the ORDER BY below.
            select(
                Session.id,
                Session.title,
                Campaign.id,
                Campaign.name,
                when.label("held_at"),
            )
            .distinct(Campaign.id)
            .join(Campaign, Campaign.id == Session.campaign_id)
            .join(
                CampaignMember,
                (CampaignMember.campaign_id == Campaign.id)
                & (CampaignMember.user_id == user_id),
            )
            .where(
                Session.status == SessionStatus.completed,
                # Archived and trashed campaigns ask nothing, the same rule the
                # "Needs you" aggregate follows: a group that has stopped
                # playing must stop being prompted.
                Campaign.deleted_at.is_(None),
                Campaign.is_archived.is_(False),
                CampaignMember.role != MemberRole.gm,
                when.is_not(None),
                when >= cutoff,
                ~answered,
                _was_asked(Session.id, user_id),
            )
            .order_by(Campaign.id, when.desc(), Session.id)
        )
    ).all()
    prompts = [
        StarWishPrompt(
            session_id=session_id,
            session_title=session_title,
            campaign_id=campaign_id,
            campaign_name=campaign_name,
            gm_name=await _gm_name(db, campaign_id),
            completed_at=held,
        )
        for session_id, session_title, campaign_id, campaign_name, held in rows
    ]
    # Newest first; the campaign's name breaks a tie, so the order is stable.
    prompts.sort(key=lambda p: (-p.completed_at.timestamp(), p.campaign_name))
    return prompts


async def _gm_name(db: AsyncSession, campaign_id: uuid.UUID) -> str | None:
    """The name the prompt addresses the lines to.

    The longest-standing GM when there is more than one, and None when there is
    none at all (#644 allows a campaign with no GM). Not the owner as a
    fallback: an owner who is only a player did not run the session, and
    putting their name on the prompt would be a guess presented as a fact.
    """
    gm = (
        await db.execute(
            select(User)
            .join(CampaignMember, CampaignMember.user_id == User.id)
            .where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.role == MemberRole.gm,
            )
            .order_by(CampaignMember.joined_at)
            .limit(1)
        )
    ).scalar_one_or_none()
    return gm.effective_display_name if gm is not None else None


async def notify_asked(db: AsyncSession, session: Session) -> list:
    """Write ``feedback_requested`` for the players Home now asks (D161, #736).

    Called where a session becomes completed — the moment Home's prompt would
    first show — for exactly the people the prompt is for: the campaign's
    non-GM members with no answer or dismissal yet, while the window is open,
    in a live, unarchived campaign.

    **Never in the bell** (``in_bell=False``): Home already asks, and a second
    ask beside it would be the nagging this module exists to avoid. The row
    exists so the ask can go by email or Discord DM to somebody whose
    notification settings say so — it is a line under Sessions, the player's
    own choice, and off unless they turn it on (D161). The caller commits.
    """
    from app.models.notification import NotificationKind
    from app.services import notification_service

    players = await _players_asked(db, session)
    if not players:
        return []
    return await notification_service.notify_campaign(
        db,
        kind=NotificationKind.feedback_requested,
        campaign_id=session.campaign_id,
        subject_type="session",
        subject_id=session.id,
        recipients=players,
        in_bell=False,
    )


async def discord_ask(db: AsyncSession, session: Session) -> dict:
    """The ask, for the "Played" post in the campaign's channel (#1255).

    ``{"stars_wishes": {"url", "closes_at", "gm_name"}}`` to splat into that
    event's ``extra``, or ``{}`` when Home is asking nobody about this session
    (window shut, campaign archived or trashed, no players, or attendance
    marked and none of them there). One line in a post that goes out anyway,
    once, when the session completes: the channel is asked, not each player,
    and nothing brings it back, so it keeps this module's promise not to nag.

    ``url`` is Home, where the answering is done. With no ``APP_URL`` there is
    nowhere to send anyone, so there is no ask either.
    """
    from app.services.bot_pubsub import app_url_for

    url = app_url_for("/dashboard")
    if url is None or not await _players_asked(db, session):
        return {}
    return {
        "stars_wishes": {
            "url": url,
            "closes_at": (held_at(session) + PROMPT_WINDOW).isoformat(),
            "gm_name": await _gm_name(db, session.campaign_id),
        }
    }


async def _players_asked(db: AsyncSession, session: Session) -> list[uuid.UUID]:
    """Who Home asks about *session* now: the campaign's non-GM members with
    no answer or dismissal yet, while the window is open, in a live,
    unarchived campaign, under the attendance rule. Empty otherwise."""
    if not is_open(session):
        return []
    campaign = await db.get(Campaign, session.campaign_id)
    if campaign is None or campaign.deleted_at is not None or campaign.is_archived:
        return []
    answered = select(SessionFeedback.user_id).where(
        SessionFeedback.session_id == session.id
    )
    players = await db.execute(
        select(CampaignMember.user_id).where(
            CampaignMember.campaign_id == campaign.id,
            CampaignMember.role != MemberRole.gm,
            CampaignMember.user_id.not_in(answered),
            _was_asked(session.id, CampaignMember.user_id),
        )
    )
    return list(players.scalars().all())


async def _existing(
    db: AsyncSession, session_id: uuid.UUID, user_id: uuid.UUID
) -> SessionFeedback | None:
    return await db.scalar(
        select(SessionFeedback).where(
            SessionFeedback.session_id == session_id,
            SessionFeedback.user_id == user_id,
        )
    )


async def record(
    db: AsyncSession,
    session: Session,
    user: User,
    data: SessionFeedbackCreate,
) -> SessionFeedback:
    """Store one person's star and wish.

    Raises :class:`WindowClosed` once the session is too old to be asked about,
    and :class:`AlreadyAnswered` on a second submission — including one that
    follows a dismissal, because "Not this time" is an answer to the prompt and
    the prompt is only asked once.
    """
    if not is_open(session):
        raise WindowClosed
    if await _existing(db, session.id, user.id) is not None:
        raise AlreadyAnswered
    row = SessionFeedback(
        session_id=session.id,
        user_id=user.id,
        star=(data.star or "").strip() or None,
        wish=(data.wish or "").strip() or None,
        signed=data.signed,
        dismissed=False,
    )
    db.add(row)
    await db.commit()
    return row


async def dismiss(db: AsyncSession, session: Session, user: User) -> None:
    """Record "Not this time". Idempotent, and never an error.

    Deliberately not gated on the window. Dismissing is a refusal to answer,
    not an answer, so a client whose 36 hours ran out between rendering the
    card and the person clicking gets silence rather than a 409 telling them
    off for declining. An existing row of either sort is left exactly as it is.
    """
    if await _existing(db, session.id, user.id) is not None:
        return
    db.add(
        SessionFeedback(
            session_id=session.id,
            user_id=user.id,
            star=None,
            wish=None,
            signed=False,
            dismissed=True,
        )
    )
    await db.commit()


async def list_for_gm(
    db: AsyncSession, session_id: uuid.UUID
) -> SessionFeedbackListResponse:
    """Every answer to this session's prompt, for the GM who ran it.

    Dismissals are excluded — a refusal is feedback about the prompt, not about
    the session, and listing "(nothing)" rows would turn an opt-out into a
    visible non-answer with a name next to it.

    ``signed_by`` is filled in **only** where the person signed. This is the
    one place the promise in the prompt is kept, so the join to ``users`` is
    conditional on ``signed`` rather than being applied and then blanked: an
    unsigned row's author never reaches the response object at all.
    """
    rows = (
        await db.execute(
            select(SessionFeedback, User)
            .join(User, User.id == SessionFeedback.user_id)
            .where(
                SessionFeedback.session_id == session_id,
                SessionFeedback.dismissed.is_(False),
            )
            .order_by(SessionFeedback.created_at)
        )
    ).all()
    items = [
        SessionFeedbackEntry(
            star=row.star,
            wish=row.wish,
            signed_by=author.effective_display_name if row.signed else None,
            created_at=row.created_at,
        )
        for row, author in rows
    ]
    return SessionFeedbackListResponse(items=items, count=len(items))
