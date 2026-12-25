"""``/api/email/stop`` and ``/api/email/answer`` (lane 10 PR 3, #736, D154/D155).

Both are public and unauthenticated by design (see ``app.routers.email``'s
module docstring) — every test here uses ``anon_client``.
"""

from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import SessionAttendance
from app.models.user import User
from app.services import email_tokens, notification_settings_service

STOP = "/api/email/stop"
ANSWER = "/api/email/answer"

RUN_OUT = "This link has expired."


# ── Stop ──────────────────────────────────────────────────────────────────────


async def test_describing_a_stop_token_acts_on_nothing(
    anon_client: AsyncClient, player_user: User
):
    token = email_tokens.make_stop_token(
        player_user.id, email_tokens.stop_what("sessions")
    )

    resp = await anon_client.get(STOP, params={"t": token})

    assert resp.status_code == 200
    assert "session" in resp.json()["what"].lower()


async def test_a_bad_stop_token_is_a_plain_run_out(anon_client: AsyncClient):
    resp = await anon_client.get(STOP, params={"t": "garbage"})
    assert resp.status_code == 404
    assert RUN_OUT in resp.json()["detail"]


async def test_stopping_writes_the_grid_cell_off(
    anon_client: AsyncClient, db: AsyncSession, player_user: User
):
    await notification_settings_service.set_channel(
        db, player_user, "sessions", "email", True
    )
    await db.commit()
    token = email_tokens.make_stop_token(
        player_user.id, email_tokens.stop_what("sessions")
    )

    resp = await anon_client.post(STOP, json={"t": token})

    assert resp.status_code == 200
    assert (
        await notification_settings_service.channel_enabled(
            db, player_user.id, "sessions", "email"
        )
        is False
    )


async def test_a_mail_apps_one_click_unsubscribe_stops_it(
    anon_client: AsyncClient, db: AsyncSession, player_user: User
):
    """RFC 8058: the mail app POSTs ``List-Unsubscribe=One-Click``, form-encoded,
    to the address in ``List-Unsubscribe`` — the token in the query, no JSON.
    That address was the page's, which nginx answers with a 405 (#736)."""
    from app.notifications.templates import unsubscribe_headers

    await notification_settings_service.set_channel(
        db, player_user, "sessions", "email", True
    )
    await db.commit()
    token = email_tokens.make_stop_token(
        player_user.id, email_tokens.stop_what("sessions")
    )
    header = unsubscribe_headers(
        f"https://example.test/email/stop?t={token}", "noreply@example.test"
    )["List-Unsubscribe"]
    address = header.split(">", 1)[0].lstrip("<")
    path = address.removeprefix("https://example.test")
    assert path.startswith("/api/")

    resp = await anon_client.post(
        path,
        content="List-Unsubscribe=One-Click",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )

    assert resp.status_code == 200
    assert (
        await notification_settings_service.channel_enabled(
            db, player_user.id, "sessions", "email"
        )
        is False
    )


async def test_opening_the_one_click_address_shows_the_page_and_stops_nothing(
    anon_client: AsyncClient, db: AsyncSession, player_user: User
):
    await notification_settings_service.set_channel(
        db, player_user, "sessions", "email", True
    )
    await db.commit()
    token = email_tokens.make_stop_token(
        player_user.id, email_tokens.stop_what("sessions")
    )

    resp = await anon_client.get(f"{STOP}/one-click", params={"t": token})

    assert resp.status_code == 303
    assert resp.headers["location"].endswith(f"/email/stop?t={token}")
    assert (
        await notification_settings_service.channel_enabled(
            db, player_user.id, "sessions", "email"
        )
        is True
    )


async def test_undo_puts_it_back(
    anon_client: AsyncClient, db: AsyncSession, player_user: User
):
    token = email_tokens.make_stop_token(
        player_user.id, email_tokens.stop_what("session_feedback")
    )
    await anon_client.post(STOP, json={"t": token})

    resp = await anon_client.post(f"{STOP}/undo", json={"t": token})

    assert resp.status_code == 200
    assert (
        await notification_settings_service.channel_enabled(
            db, player_user.id, "session_feedback", "email"
        )
        is True
    )


async def test_stopping_calendar_invites_is_the_flag_not_a_grid_cell(
    anon_client: AsyncClient, db: AsyncSession, player_user: User
):
    player_user.calendar_invite_opt_in = True
    await db.commit()
    token = email_tokens.make_stop_token(
        player_user.id, email_tokens.CALENDAR_INVITES_WHAT
    )

    resp = await anon_client.post(STOP, json={"t": token})

    assert resp.status_code == 200
    await db.refresh(player_user)
    assert player_user.calendar_invite_opt_in is False


async def test_a_stop_link_never_needs_a_sign_in(
    anon_client: AsyncClient, player_user: User
):
    """Not a 401: the whole point (module docstring)."""
    token = email_tokens.make_stop_token(player_user.id, email_tokens.stop_what("wiki"))
    resp = await anon_client.post(STOP, json={"t": token})
    assert resp.status_code != 401


# ── Answer ───────────────────────────────────────────────────────────────────


async def test_describing_an_answer_token(
    anon_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    token = email_tokens.make_answer_token(player_user.id, confirmed_session.id)

    resp = await anon_client.get(ANSWER, params={"t": token})

    assert resp.status_code == 200
    body = resp.json()
    assert body["session_number"] == confirmed_session.number
    assert body["title"] == confirmed_session.title
    assert body["current_answer"] is None
    assert body["session_id"] == str(confirmed_session.id)
    assert body["campaign_name"] == campaign_with_player.name
    assert body["state"] == "open"
    assert body["cancelled_by"] is None
    assert body["cancel_reason"] is None


async def test_answering_records_the_rsvp_through_the_same_writer_as_the_web(
    anon_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    token = email_tokens.make_answer_token(player_user.id, confirmed_session.id)

    resp = await anon_client.post(ANSWER, json={"t": token, "rsvp": "yes"})

    assert resp.status_code == 200
    assert resp.json() == {"session_number": confirmed_session.number, "rsvp": "yes"}
    row = await db.scalar(
        select(SessionAttendance).where(
            SessionAttendance.session_id == confirmed_session.id,
            SessionAttendance.user_id == player_user.id,
        )
    )
    assert row.rsvp_status.value == "yes"

    # And a GET after answering shows the current answer.
    follow_up = await anon_client.get(ANSWER, params={"t": token})
    assert follow_up.json()["current_answer"] == "yes"


async def test_an_invalid_rsvp_value_is_refused(
    anon_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    token = email_tokens.make_answer_token(player_user.id, confirmed_session.id)
    resp = await anon_client.post(ANSWER, json={"t": token, "rsvp": "definitely"})
    assert resp.status_code == 400


async def _started_session(
    db: AsyncSession, campaign: Campaign, creator: User
) -> Session:
    session = Session(
        campaign_id=campaign.id,
        title="Already Started",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.in_progress,
        confirmed_time=datetime.now(timezone.utc) - timedelta(hours=1),
        created_by=creator.id,
    )
    db.add(session)
    await db.flush()
    return session


async def test_an_answer_token_for_a_session_that_has_started_says_so(
    anon_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
):
    session = await _started_session(db, campaign_with_player, player_user)
    token = email_tokens.make_answer_token(player_user.id, session.id)

    resp = await anon_client.get(ANSWER, params={"t": token})

    assert resp.status_code == 200
    body = resp.json()
    assert body["state"] == "started"
    assert body["session_id"] == str(session.id)
    assert body["cancelled_by"] is None


async def test_answering_a_session_that_has_started_is_a_409_and_records_nothing(
    anon_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
):
    session = await _started_session(db, campaign_with_player, player_user)
    token = email_tokens.make_answer_token(player_user.id, session.id)

    resp = await anon_client.post(ANSWER, json={"t": token, "rsvp": "yes"})

    assert resp.status_code == 409
    assert (
        resp.json()["detail"]
        == f"Session {session.number} has started, so Wayside Table didn't record your answer."
    )
    row = await db.scalar(
        select(SessionAttendance).where(SessionAttendance.session_id == session.id)
    )
    assert row is None


async def test_a_cancelled_session_says_who_and_why(
    anon_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    confirmed_session.status = SessionStatus.cancelled
    confirmed_session.cancel_reason = "The GM is ill"
    confirmed_session.cancelled_by_id = player_user.id
    await db.flush()
    token = email_tokens.make_answer_token(player_user.id, confirmed_session.id)

    resp = await anon_client.get(ANSWER, params={"t": token})

    assert resp.status_code == 200
    body = resp.json()
    assert body["state"] == "cancelled"
    assert body["cancelled_by"] == player_user.effective_display_name
    assert body["cancel_reason"] == "The GM is ill"
    assert body["campaign_name"] == campaign_with_player.name


async def test_answering_a_cancelled_session_is_a_409_and_records_nothing(
    anon_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    confirmed_session.status = SessionStatus.cancelled
    await db.flush()
    token = email_tokens.make_answer_token(player_user.id, confirmed_session.id)

    resp = await anon_client.post(ANSWER, json={"t": token, "rsvp": "no"})

    assert resp.status_code == 409
    assert resp.json()["detail"] == (
        f"The GM canceled session {confirmed_session.number}, so Wayside Table didn't record your answer."
    )
    row = await db.scalar(
        select(SessionAttendance).where(
            SessionAttendance.session_id == confirmed_session.id
        )
    )
    assert row is None


async def test_a_session_with_no_time_and_not_cancelled_runs_out(
    anon_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    confirmed_session.status = SessionStatus.proposed
    confirmed_session.confirmed_time = None
    await db.flush()
    token = email_tokens.make_answer_token(player_user.id, confirmed_session.id)

    resp = await anon_client.get(ANSWER, params={"t": token})

    assert resp.status_code == 404
    assert RUN_OUT in resp.json()["detail"]


async def test_a_lapsed_member_learns_nothing_of_a_cancelled_session(
    anon_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    player_user: User,
    confirmed_session: Session,
):
    confirmed_session.status = SessionStatus.cancelled
    await db.flush()
    token = email_tokens.make_answer_token(player_user.id, confirmed_session.id)

    resp = await anon_client.get(ANSWER, params={"t": token})

    assert resp.status_code == 404
    assert RUN_OUT in resp.json()["detail"]


async def test_a_non_member_cannot_answer(
    anon_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
    player_user: User,
):
    """``player_user`` is not on ``campaign`` (only ``campaign_with_player``
    adds that row) — the token still verifies, but membership is checked live."""
    token = email_tokens.make_answer_token(player_user.id, confirmed_session.id)

    resp = await anon_client.get(ANSWER, params={"t": token})

    assert resp.status_code == 404


async def test_a_bad_answer_token_is_a_plain_run_out(anon_client: AsyncClient):
    resp = await anon_client.get(ANSWER, params={"t": "garbage"})
    assert resp.status_code == 404
    assert RUN_OUT in resp.json()["detail"]


# ── The dev preview (O17) ────────────────────────────────────────────────────


async def test_the_preview_404s_off_development(anon_client: AsyncClient, monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    resp = await anon_client.get("/api/dev/email-preview/notification")
    assert resp.status_code == 404


async def test_the_preview_renders_every_known_kind_in_development(
    anon_client: AsyncClient, monkeypatch
):
    monkeypatch.setattr(settings, "environment", "development")
    for kind in (
        "notification",
        "reminder",
        "recap",
        "invite_request",
        "invite_cancel",
    ):
        resp = await anon_client.get(f"/api/dev/email-preview/{kind}")
        assert resp.status_code == 200, kind
        assert resp.text  # something rendered


async def test_the_preview_404s_an_unknown_kind_even_in_development(
    anon_client: AsyncClient, monkeypatch
):
    monkeypatch.setattr(settings, "environment", "development")
    resp = await anon_client.get("/api/dev/email-preview/nonsense")
    assert resp.status_code == 404
