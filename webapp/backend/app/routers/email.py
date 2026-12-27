"""Public (unauthenticated) email actions: stopping and answering
(lane 10 PR 3, #736, D154/D155).

Both endpoints exist because the person clicking is, by construction, not
signed in anywhere the browser that opens the link — the whole point of a
one-click stop and an answer-from-email button is that neither needs that.
Tokens are stateless (``app.services.email_tokens``): nothing is stored when
one is issued, so there is nothing here to look up by id, only a signature to
verify and, for the answer flow, a session to check live.

**A GET never acts.** Mail apps and security scanners open links by
themselves (O7's whole reason for the RFC 8058 header instead of a bare GET
link) — a GET here only ever describes what a token would do; the frontend
page (lane 10 PR 7b) shows that sentence and asks for a click before the POST
that acts.

Every route is rate-limited: a token is unguessable, but a link an attacker
can see (a forwarded email, a browser history sync) is a token they can
resubmit, and a limiter is the cheap first line against a script trying many
per second.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.limiter import limiter
from app.models.session import Session
from app.models.session_attendance import RsvpStatus
from app.models.user import User
from app.services import (
    campaign_access,
    attendance_service,
    campaign_service,
    email_tokens,
    notification_settings_service,
)
from app.services.email_tokens import CALENDAR_INVITES_WHAT, DIGEST_WHAT
from app.services.session_label import display_title

router = APIRouter()

_RUN_OUT_DETAIL = (
    "This link has expired. Change what you get in Settings → Notifications."
)

#: Human labels for the "what will stop" sentence, keyed by the token's
#: ``what``. Matches the grid's own words (``Notifications.jsx``'s
#: ``CATEGORIES``) closely enough to be recognisable without importing across
#: the stack boundary — this is prose for an email footer, not the grid itself.
_STOP_LABELS: dict[str, str] = {
    "sessions:email": "session times, votes, reminders and changes",
    "session_feedback:email": "the one star, one wish ask after a session",
    "recaps:email": "session recap emails",
    "discussions:email": "discussion emails",
    "wiki:email": "wiki suggestion emails",
    "gm_tasks:email": "GM task emails",
    CALENDAR_INVITES_WHAT: "calendar invites",
    DIGEST_WHAT: "the weekly digest",
}


class StopRequest(BaseModel):
    t: str


class StopResponse(BaseModel):
    what: str


class AnswerRequest(BaseModel):
    t: str
    rsvp: str


class AnswerLookup(BaseModel):
    session_id: uuid.UUID
    session_number: int
    title: str
    campaign_name: str
    #: The reader's own-timezone time; None when the session has no time set.
    when: str | None
    #: "open" (answerable), "started" (its time has passed) or "cancelled".
    state: Literal["open", "started", "cancelled"]
    cancelled_by: str | None = None
    cancel_reason: str | None = None
    current_answer: str | None


class AnswerResponse(BaseModel):
    session_number: int
    rsvp: str


def _label(what: str) -> str:
    return _STOP_LABELS.get(what, what)


async def _stop_user(db: AsyncSession, t: str) -> tuple[User, str]:
    parsed = email_tokens.read_stop_token(t)
    if parsed is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_RUN_OUT_DETAIL
        )
    user_id, what = parsed
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_RUN_OUT_DETAIL
        )
    return user, what


async def _set_stop(db: AsyncSession, user: User, what: str, enabled: bool) -> None:
    if what == CALENDAR_INVITES_WHAT:
        user.calendar_invite_opt_in = enabled
        await db.commit()
        return
    if what == DIGEST_WHAT:
        user.digest_email_opt_in = enabled
        await db.commit()
        return
    category, _, channel = what.partition(":")
    await notification_settings_service.set_channel(
        db, user, category, channel, enabled
    )
    await db.commit()


@router.get("/api/email/stop", response_model=StopResponse)
@limiter.limit("30/minute")
async def describe_stop(
    request: Request, t: str, db: AsyncSession = Depends(get_db, scope="function")
) -> StopResponse:
    """What a "Stop these emails" click on this link would stop. Acts on
    nothing — see the module docstring for why a GET must not."""
    _user, what = await _stop_user(db, t)
    return StopResponse(what=_label(what))


@router.post("/api/email/stop", response_model=StopResponse)
@limiter.limit("10/minute")
async def stop_email(
    request: Request,
    body: StopRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> StopResponse:
    user, what = await _stop_user(db, body.t)
    await _set_stop(db, user, what, False)
    return StopResponse(what=_label(what))


@router.post("/api/email/stop/undo", response_model=StopResponse)
@limiter.limit("10/minute")
async def undo_stop_email(
    request: Request,
    body: StopRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> StopResponse:
    user, what = await _stop_user(db, body.t)
    await _set_stop(db, user, what, True)
    return StopResponse(what=_label(what))


@router.post("/api/email/stop/one-click", response_model=StopResponse)
@limiter.limit("10/minute")
async def stop_email_one_click(
    request: Request, t: str, db: AsyncSession = Depends(get_db, scope="function")
) -> StopResponse:
    """A mail app's own Unsubscribe button (RFC 8058, D154).

    The ``List-Unsubscribe`` header names this address with the token in it,
    and ``List-Unsubscribe-Post`` tells the mail app to POST
    ``List-Unsubscribe=One-Click`` here, form-encoded. The body says nothing
    the token does not, so it is not read. A POST, never a GET — see the
    module docstring — and the same stop as the page's button.
    """
    user, what = await _stop_user(db, t)
    await _set_stop(db, user, what, False)
    return StopResponse(what=_label(what))


@router.get("/api/email/stop/one-click", include_in_schema=False)
async def one_click_opened(t: str) -> RedirectResponse:
    """A mail client that *opens* the header's address instead of POSTing to
    it gets the page, which asks before it stops anything."""
    base = settings.app_url.rstrip("/")
    return RedirectResponse(
        f"{base}/email/stop?{urlencode({'t': t})}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


# ── Answering "Are you in?" from an email (D155, O8) ────────────────────────

_RSVP_VALUES = {choice.value for choice in RsvpStatus}


async def _answer_context(
    db: AsyncSession, t: str
) -> tuple[User, Session, Literal["open", "started", "cancelled"]]:
    """The user, the session a token names, and what has become of it.

    Only a link that cannot be trusted reads as "run out" (404): a bad or old
    token, a user or session that is gone, a campaign in the trash, a reader no
    longer in the session's campaign, or a session with no time set. Membership is checked before any
    state is revealed, so a lapsed member learns nothing about the session.
    Past that, the session says what it is: ``cancelled``, ``started`` (its
    time has passed) or ``open``."""
    from app.models.campaign import CampaignMember
    from app.models.session import SessionStatus

    parsed = email_tokens.read_answer_token(t)
    if parsed is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_RUN_OUT_DETAIL
        )
    user_id, session_id = parsed
    user = await db.get(User, user_id)
    session = await db.get(Session, session_id)
    if user is None or session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_RUN_OUT_DETAIL
        )
    # The token pairs a real recipient with a real session, but membership can
    # lapse between the email going out and the click — checked live, the same
    # as every other fact this endpoint trusts nothing baked into the token for.
    member = await db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == session.campaign_id,
            CampaignMember.user_id == user.id,
        )
    )
    if (
        member is None
        or await campaign_service.get_live_campaign(db, session.campaign_id) is None
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_RUN_OUT_DETAIL
        )
    if session.status == SessionStatus.cancelled:
        return user, session, "cancelled"
    if session.confirmed_time is None:
        # Back to proposed/voting: there is nothing to be "in" for yet.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_RUN_OUT_DETAIL
        )
    if session.confirmed_time <= datetime.now(timezone.utc):
        return user, session, "started"
    return user, session, "open"


@router.get("/api/email/answer", response_model=AnswerLookup)
@limiter.limit("30/minute")
async def describe_answer(
    request: Request, t: str, db: AsyncSession = Depends(get_db, scope="function")
) -> AnswerLookup:
    """What this token names, what has become of it (``state``), and the
    reader's current answer, if any. Acts on nothing."""
    from app.models.campaign import Campaign
    from app.models.session_attendance import SessionAttendance
    from app.services import reader_time

    user, session, state = await _answer_context(db, t)
    campaign = await db.get(Campaign, session.campaign_id)
    current = await db.scalar(
        select(SessionAttendance.rsvp_status).where(
            SessionAttendance.session_id == session.id,
            SessionAttendance.user_id == user.id,
        )
    )
    cancelled_by: str | None = None
    cancel_reason: str | None = None
    if state == "cancelled":
        cancel_reason = session.cancel_reason
        if session.cancelled_by_id is not None:
            canceller = await db.get(User, session.cancelled_by_id)
            if canceller is not None:
                cancelled_by = canceller.effective_display_name
    return AnswerLookup(
        session_id=session.id,
        session_number=session.number,
        title=display_title(session),
        campaign_name=campaign.name if campaign is not None else "",
        when=(
            reader_time.format_for_reader(session.confirmed_time, user, campaign)
            if session.confirmed_time is not None
            else None
        ),
        state=state,
        cancelled_by=cancelled_by,
        cancel_reason=cancel_reason,
        current_answer=current.value if current else None,
    )


@router.post("/api/email/answer", response_model=AnswerResponse)
@limiter.limit("10/minute")
async def answer_email(
    request: Request,
    body: AnswerRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AnswerResponse:
    """Record the RSVP, through the same writer as the web (D155). A session
    that has started or been cancelled is a 409 and records nothing."""
    if body.rsvp not in _RSVP_VALUES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Wayside Table doesn't recognize that answer. Use one of the buttons in the email.",
        )
    user, session, state = await _answer_context(db, body.t)
    if state != "open":
        why = (
            f"The GM canceled session {session.number}"
            if state == "cancelled"
            else f"Session {session.number} has started"
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{why}, so Wayside Table didn't record your answer.",
        )
    await campaign_access.refuse(db, session.campaign_id)
    await attendance_service.upsert_rsvp(db, session.id, user.id, RsvpStatus(body.rsvp))
    return AnswerResponse(session_number=session.number, rsvp=body.rsvp)


# ── The dev email preview (O17, D164) ───────────────────────────────────────
#
# Dev's demo campaigns send nothing outbound by design (root CLAUDE.md's
# "nothing outbound"), so nobody has ever seen these emails rendered. This is
# how the owner reviews them: every drawn template, filled with invented
# fixture data — Dana, Priya, Tomás, Ines, The Amberwake Accord — never a real
# person's mail, never sent anywhere. Locked to ``ENVIRONMENT=development``
# (see ``app.config.Settings.environment``): a self-hoster's real instance,
# even a dev/staging one carrying real users' campaigns, gets a 404.


def _fixture_session() -> Session:
    """An unsaved ``Session`` — never flushed — good enough for
    ``calendar_service``'s builders, which only read attributes."""
    now = datetime.now(timezone.utc)
    session = Session(
        id=uuid.UUID(int=14),
        campaign_id=uuid.UUID(int=1),
        title="The Amberwake Council",
        description="Picking up where the party left the ledger.",
        number=14,
        confirmed_time=now + timedelta(days=1, hours=2),
        created_by=uuid.UUID(int=2),
    )
    session.updated_at = now
    return session


def _preview_url() -> str:
    return f"{settings.app_url.rstrip('/')}/sessions/{uuid.UUID(int=14)}"


def _preview_stop() -> str:
    return f"{settings.app_url.rstrip('/')}/email/stop?t=preview"


def _preview_answer(answer: str) -> str:
    return f"{settings.app_url.rstrip('/')}/email/answer?t=preview&a={answer}"


def _preview_notification() -> tuple[str, str]:
    from app.notifications.email import build_notification_email
    from app.notifications.templates import EmailButton

    return build_notification_email(
        line="Session 14 is on: Mon 21 Sep, 8:00 PM BST",
        url=_preview_url(),
        when="Mon 21 Sep, 8:00 PM BST",
        stop_url=_preview_stop(),
        answer=[
            EmailButton("I'm in", _preview_answer("yes")),
            EmailButton("Maybe", _preview_answer("maybe")),
            EmailButton("I can't", _preview_answer("no")),
        ],
    )


def _preview_reminder() -> tuple[str, str]:
    from app.notifications.email import build_notification_email

    return build_notification_email(
        line="Tomorrow: Session 14 at 8:00 PM",
        url=_preview_url(),
        when="Mon 21 Sep, 8:00 PM BST",
        stop_url=_preview_stop(),
    )


def _preview_recap() -> tuple[str, str]:
    from app.notifications.email import build_recap_email

    return build_recap_email(
        session_title="The Amberwake Council",
        campaign_name="The Amberwake Accord",
        summary=(
            "Dana: Can everyone hear me? Priya: Loud and clear.\n"
            "The party confronted the council over the missing ledger, and "
            "Tomás talked the guard captain down without a fight."
        ),
        stop_url=_preview_stop(),
    )


def _preview_invite(method: str) -> tuple[str, str]:
    """The .ics text stands in for the HTML+text pair here: there is no
    template-rendered body of its own to preview beyond what the calendar
    client shows, so the raw invite is what this kind returns."""
    from app.services import calendar_service

    session = _fixture_session()
    ics = calendar_service.build_itip_invite(
        session,
        "The Amberwake Accord",
        organizer_email="quest-board@example.test",
        attendee_email="priya@example.test",
        method=method,
        reason="Three of us are out this week" if method == "CANCEL" else "",
    )
    return f"<pre>{ics}</pre>", ics


_PREVIEWS = {
    "notification": _preview_notification,
    "reminder": _preview_reminder,
    "recap": _preview_recap,
    "invite_request": lambda: _preview_invite("REQUEST"),
    "invite_cancel": lambda: _preview_invite("CANCEL"),
}


@router.get("/api/dev/email-preview/{kind}")
async def dev_email_preview(kind: str) -> HTMLResponse:
    if settings.environment != "development":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    builder = _PREVIEWS.get(kind)
    if builder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No such preview: {kind!r}. Known: {', '.join(sorted(_PREVIEWS))}",
        )
    html_body, _text_body = builder()
    return HTMLResponse(html_body)
