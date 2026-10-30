"""One star, one wish (#727, IS-213/IS-216).

The prompt promises three things, and each is a section below: it is asked of
the right person about the right session, it is asked **once**, and what comes
back to the GM carries no name unless the person put one there.

Client fixtures share ``app.dependency_overrides``, so a test uses one client.
Where a test needs both sides — a player answering and their GM reading — the
row is written straight to the database and only the read goes over HTTP.
"""

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_feedback import SessionFeedback
from app.models.user import User

PROMPT = "/api/me/star-wish"


def _feedback_url(session_id) -> str:
    return f"/api/sessions/{session_id}/feedback"


async def _held(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    *,
    hours_ago: float = 12,
    title: str = "Session 13",
    status: SessionStatus = SessionStatus.completed,
    timed: bool = True,
) -> Session:
    """A session the group played ``hours_ago`` hours ago."""
    session = Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=status,
        confirmed_time=(
            datetime.now(timezone.utc) - timedelta(hours=hours_ago) if timed else None
        ),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    return session


@pytest.fixture
async def last_night(
    db: AsyncSession, campaign_with_player: Campaign, gm_user: User
) -> Session:
    return await _held(db, campaign_with_player, gm_user)


# ── Who is asked, and about what ──────────────────────────────────────────────


async def test_nothing_to_ask_about_is_a_null_prompt(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    """The ordinary answer. Home renders nothing rather than an empty card."""
    resp = await player_client.get(PROMPT)

    assert resp.status_code == 200
    assert resp.json() == {"prompt": None, "prompts": []}


async def test_the_endpoint_requires_a_signed_in_user(anon_client: AsyncClient):
    resp = await anon_client.get(PROMPT)

    assert resp.status_code == 401


async def test_a_session_last_night_is_asked_about(
    player_client: AsyncClient,
    last_night: Session,
    campaign_with_player: Campaign,
    gm_user: User,
):
    resp = await player_client.get(PROMPT)

    prompt = resp.json()["prompt"]
    assert prompt["session_id"] == str(last_night.id)
    assert prompt["session_title"] == "Session 13"
    assert prompt["campaign_id"] == str(campaign_with_player.id)
    assert prompt["campaign_name"] == campaign_with_player.name
    assert prompt["gm_name"] == gm_user.effective_display_name
    assert prompt["completed_at"] is not None


async def test_a_session_older_than_the_window_is_not_asked_about(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    """Gone from here tomorrow either way: 36 hours, and then silence."""
    await _held(db, campaign_with_player, gm_user, hours_ago=40)

    assert (await player_client.get(PROMPT)).json()["prompt"] is None


async def test_a_session_that_has_not_been_completed_is_not_asked_about(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    await _held(
        db,
        campaign_with_player,
        gm_user,
        hours_ago=2,
        status=SessionStatus.confirmed,
    )

    assert (await player_client.get(PROMPT)).json()["prompt"] is None


async def test_a_completed_session_with_no_time_at_all_is_not_asked_about(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    """Nothing says when it happened, so nothing can say whether it was last night."""
    await _held(db, campaign_with_player, gm_user, timed=False)

    assert (await player_client.get(PROMPT)).json()["prompt"] is None


async def test_the_gm_is_asked_nothing_about_their_own_session(
    gm_client: AsyncClient, last_night: Session
):
    """A line each, for Dana — and Dana is not asked what she thought of herself."""
    assert (await gm_client.get(PROMPT)).json()["prompt"] is None


async def test_an_archived_campaign_asks_nothing(
    player_client: AsyncClient,
    db: AsyncSession,
    last_night: Session,
    campaign_with_player: Campaign,
):
    campaign_with_player.is_archived = True
    await db.flush()

    assert (await player_client.get(PROMPT)).json()["prompt"] is None


async def test_a_trashed_campaign_asks_nothing(
    player_client: AsyncClient,
    db: AsyncSession,
    last_night: Session,
    campaign_with_player: Campaign,
):
    campaign_with_player.deleted_at = datetime.now(timezone.utc)
    await db.flush()

    assert (await player_client.get(PROMPT)).json()["prompt"] is None


async def test_the_most_recent_session_is_the_one_asked_about(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    await _held(db, campaign_with_player, gm_user, hours_ago=30, title="Session 12")
    newest = await _held(
        db, campaign_with_player, gm_user, hours_ago=3, title="Session 13"
    )

    prompt = (await player_client.get(PROMPT)).json()["prompt"]
    assert prompt["session_id"] == str(newest.id)


async def test_a_campaign_with_no_gm_still_asks(
    player_client: AsyncClient,
    db: AsyncSession,
    last_night: Session,
    campaign_with_player: Campaign,
    gm_user: User,
):
    """#644 allows it. The lines are for nobody in particular, not for the owner."""
    from app.models.campaign import CampaignMember

    gm_row = await db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_with_player.id,
            CampaignMember.user_id == gm_user.id,
        )
    )
    await db.delete(gm_row)
    await db.flush()

    prompt = (await player_client.get(PROMPT)).json()["prompt"]
    assert prompt is not None
    assert prompt["gm_name"] is None


# ── Two campaigns at once (#980) ──────────────────────────────────────────────
#
# The owner plays in two campaigns that both played last night. Home asked
# about one, and the other only appeared on a refresh after the first was
# answered — which read as the same question twice. Both are asked at once.


async def _second_campaign(
    db: AsyncSession, gm_user: User, player_user: User, *, role="player"
) -> Campaign:
    from app.models.campaign import CampaignMember, MemberRole

    other = Campaign(name="The Tuesday Tide", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    db.add(CampaignMember(campaign_id=other.id, user_id=gm_user.id, role=MemberRole.gm))
    if role == "gm":
        # The player is a GM of this one too — the GM-copy case.
        db.add(
            CampaignMember(
                campaign_id=other.id, user_id=player_user.id, role=MemberRole.gm
            )
        )
    else:
        db.add(
            CampaignMember(
                campaign_id=other.id, user_id=player_user.id, role=MemberRole.player
            )
        )
    await db.flush()
    return other


async def test_two_campaigns_are_asked_about_together_newest_first(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    other = await _second_campaign(db, gm_user, player_user)
    older = await _held(db, campaign_with_player, gm_user, hours_ago=16)
    newer = await _held(db, other, gm_user, hours_ago=8, title="The Reading Room")

    body = (await player_client.get(PROMPT)).json()

    assert [p["session_id"] for p in body["prompts"]] == [str(newer.id), str(older.id)]
    assert [p["campaign_id"] for p in body["prompts"]] == [
        str(other.id),
        str(campaign_with_player.id),
    ]
    # `prompt` is the first of them, for a client that reads one.
    assert body["prompt"] == body["prompts"][0]


async def test_one_campaign_is_still_one_ask_about_its_newest_session(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    await _held(db, campaign_with_player, gm_user, hours_ago=30, title="Session 12")
    newest = await _held(db, campaign_with_player, gm_user, hours_ago=3)

    prompts = (await player_client.get(PROMPT)).json()["prompts"]

    assert [p["session_id"] for p in prompts] == [str(newest.id)]


async def test_answering_one_campaign_leaves_the_other_asking(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    other = await _second_campaign(db, gm_user, player_user)
    first = await _held(db, campaign_with_player, gm_user, hours_ago=16)
    second = await _held(db, other, gm_user, hours_ago=8)

    await player_client.post(_feedback_url(second.id), json={"star": "The ledger"})

    prompts = (await player_client.get(PROMPT)).json()["prompts"]
    assert [p["session_id"] for p in prompts] == [str(first.id)]


async def test_a_campaign_the_player_gms_is_not_asked_about(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    """The owner's "(GM copy)" of a campaign they play in: the same night's
    session in both, and only the seat they played in is asked."""
    gm_copy = await _second_campaign(db, gm_user, player_user, role="gm")
    played = await _held(db, campaign_with_player, gm_user, hours_ago=16)
    await _held(db, gm_copy, gm_user, hours_ago=16)

    prompts = (await player_client.get(PROMPT)).json()["prompts"]
    assert [p["session_id"] for p in prompts] == [str(played.id)]


# ── Asked once ────────────────────────────────────────────────────────────────


async def test_answering_ends_the_asking(
    player_client: AsyncClient, last_night: Session
):
    posted = await player_client.post(
        _feedback_url(last_night.id),
        json={"star": "The bit where the bridge went", "signed": False},
    )

    assert posted.status_code == 201
    assert posted.json() == {"ok": True}
    assert (await player_client.get(PROMPT)).json()["prompt"] is None


async def test_not_this_time_also_ends_the_asking(
    player_client: AsyncClient, last_night: Session, db: AsyncSession
):
    """Stored, not forgotten: no row and a declined prompt must not look alike."""
    resp = await player_client.post(f"{_feedback_url(last_night.id)}/dismiss")

    assert resp.status_code == 204
    assert (await player_client.get(PROMPT)).json()["prompt"] is None
    row = await db.scalar(
        select(SessionFeedback).where(SessionFeedback.session_id == last_night.id)
    )
    assert row.dismissed is True
    assert row.star is None and row.wish is None


async def test_dismissing_twice_is_not_an_error_and_writes_one_row(
    player_client: AsyncClient, last_night: Session, db: AsyncSession
):
    assert (
        await player_client.post(f"{_feedback_url(last_night.id)}/dismiss")
    ).status_code == 204
    assert (
        await player_client.post(f"{_feedback_url(last_night.id)}/dismiss")
    ).status_code == 204

    rows = (
        (
            await db.execute(
                select(SessionFeedback).where(
                    SessionFeedback.session_id == last_night.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1


async def test_a_second_answer_is_refused(
    player_client: AsyncClient, last_night: Session
):
    await player_client.post(
        _feedback_url(last_night.id), json={"star": "First", "signed": False}
    )

    second = await player_client.post(
        _feedback_url(last_night.id), json={"star": "Again", "signed": False}
    )

    assert second.status_code == 409


async def test_answering_after_declining_is_refused(
    player_client: AsyncClient, last_night: Session
):
    """Not this time was an answer to the prompt, and the prompt is asked once."""
    await player_client.post(f"{_feedback_url(last_night.id)}/dismiss")

    resp = await player_client.post(
        _feedback_url(last_night.id), json={"star": "Changed my mind", "signed": False}
    )

    assert resp.status_code == 409


async def test_an_old_session_is_no_longer_asking(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    old = await _held(db, campaign_with_player, gm_user, hours_ago=40)

    resp = await player_client.post(
        _feedback_url(old.id), json={"star": "Late", "signed": False}
    )

    assert resp.status_code == 409
    assert resp.json()["detail"] == "That session is no longer asking."


async def test_declining_late_is_still_not_an_error(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    """Saying no is never told off, even a second past the window."""
    old = await _held(db, campaign_with_player, gm_user, hours_ago=40)

    resp = await player_client.post(f"{_feedback_url(old.id)}/dismiss")

    assert resp.status_code == 204


async def test_two_empty_lines_are_refused(
    player_client: AsyncClient, last_night: Session
):
    """An empty submission is not a refusal; there is an endpoint that is."""
    resp = await player_client.post(
        _feedback_url(last_night.id), json={"star": "   ", "wish": "", "signed": False}
    )

    assert resp.status_code == 422


async def test_a_line_longer_than_the_cap_is_refused(
    player_client: AsyncClient, last_night: Session
):
    resp = await player_client.post(
        _feedback_url(last_night.id), json={"star": "x" * 501, "signed": False}
    )

    assert resp.status_code == 422


async def test_someone_outside_the_campaign_cannot_answer(
    player_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    session = await _held(db, campaign, gm_user)

    resp = await player_client.post(
        _feedback_url(session.id), json={"star": "Nosy", "signed": False}
    )

    assert resp.status_code == 403


# ── What the GM reads ─────────────────────────────────────────────────────────


async def _write(
    db: AsyncSession, session: Session, user: User, **kwargs
) -> SessionFeedback:
    row = SessionFeedback(session_id=session.id, user_id=user.id, **kwargs)
    db.add(row)
    await db.flush()
    return row


async def test_the_gm_sees_the_lines_and_no_names(
    gm_client: AsyncClient, db: AsyncSession, last_night: Session, player_user: User
):
    """Without names, unless you put yours in."""
    await _write(
        db,
        last_night,
        player_user,
        star="The bridge",
        wish="Fewer maps",
        signed=False,
    )

    resp = await gm_client.get(_feedback_url(last_night.id))

    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 1
    assert body["items"][0]["star"] == "The bridge"
    assert body["items"][0]["wish"] == "Fewer maps"
    assert body["items"][0]["signed_by"] is None


async def test_a_signed_line_carries_the_name(
    gm_client: AsyncClient, db: AsyncSession, last_night: Session, player_user: User
):
    await _write(db, last_night, player_user, star="The bridge", signed=True)

    resp = await gm_client.get(_feedback_url(last_night.id))

    assert resp.json()["items"][0]["signed_by"] == player_user.effective_display_name


async def test_declines_are_not_listed(
    gm_client: AsyncClient, db: AsyncSession, last_night: Session, player_user: User
):
    """A refusal is feedback about the prompt, not about the session."""
    await _write(db, last_night, player_user, dismissed=True)

    resp = await gm_client.get(_feedback_url(last_night.id))

    assert resp.json() == {"items": [], "count": 0}


async def test_a_player_cannot_read_the_gms_view(
    player_client: AsyncClient, last_night: Session, campaign_with_player: Campaign
):
    resp = await player_client.get(_feedback_url(last_night.id))

    assert resp.status_code == 403


# ── Leaving ───────────────────────────────────────────────────────────────────


async def test_deleting_an_account_takes_its_lines_with_it(
    db: AsyncSession, last_night: Session, player_user: User
):
    """Deleted outright, not repointed at the tombstone.

    An unsigned line is unattributed, not anonymous — keeping it after its
    author has gone would turn "without names" into "without recourse". Named
    explicitly in ``account_deletion_service`` rather than left to the FK
    cascade, so the count appears in the audit entry.
    """
    from sqlalchemy import func

    from app.services import account_deletion_service

    await _write(db, last_night, player_user, star="Said something", signed=True)

    counts = await account_deletion_service.delete_user_account(
        db, player_user, actor_id=player_user.id
    )

    assert counts["session_feedback"] == 1
    assert (
        await db.scalar(
            select(func.count())
            .select_from(SessionFeedback)
            .where(SessionFeedback.session_id == last_night.id)
        )
    ) == 0


# ── Attendance narrows who is asked (#122) ────────────────────────────────────


async def _mark(db: AsyncSession, session: Session, user: User, attended: bool):
    from app.models.session_attendance import SessionAttendance

    db.add(SessionAttendance(session_id=session.id, user_id=user.id, attended=attended))
    await db.flush()


async def test_a_player_not_marked_attended_is_not_asked_when_attendance_is_recorded(
    player_client: AsyncClient,
    db: AsyncSession,
    last_night: Session,
    gm_user: User,
):
    # Attendance exists for somebody else; the player is not among those present.
    await _mark(db, last_night, gm_user, True)

    assert (await player_client.get(PROMPT)).json() == {"prompt": None, "prompts": []}


async def test_a_player_marked_attended_is_asked(
    player_client: AsyncClient,
    db: AsyncSession,
    last_night: Session,
    player_user: User,
):
    await _mark(db, last_night, player_user, True)

    prompt = (await player_client.get(PROMPT)).json()["prompt"]
    assert prompt["session_id"] == str(last_night.id)


async def test_rsvp_rows_alone_are_not_recorded_attendance(
    player_client: AsyncClient,
    db: AsyncSession,
    last_night: Session,
    player_user: User,
):
    """No one marked attended: fall back to every player."""
    await _mark(db, last_night, player_user, False)

    prompt = (await player_client.get(PROMPT)).json()["prompt"]
    assert prompt["session_id"] == str(last_night.id)


async def test_the_dm_goes_only_to_players_who_attended(
    db: AsyncSession, last_night: Session, gm_user: User, player_user: User
):
    from app.services import session_feedback_service

    await _mark(db, last_night, gm_user, True)
    assert await session_feedback_service.notify_asked(db, last_night) == []

    await _mark(db, last_night, player_user, True)
    rows = await session_feedback_service.notify_asked(db, last_night)
    assert [r.user_id for r in rows] == [player_user.id]


# ── Asked in the channel too: the "Played" post (#1255) ───────────────────────


@pytest.fixture
def app_url(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "app_url", "https://qb.test")


async def test_the_played_post_asks_while_home_does(
    app_url, db: AsyncSession, last_night: Session, gm_user: User
):
    from app.services import session_feedback_service

    ask = (await session_feedback_service.discord_ask(db, last_night))["stars_wishes"]

    assert ask["url"] == "https://qb.test/dashboard"
    assert datetime.fromisoformat(ask["closes_at"]) == last_night.confirmed_time + (
        session_feedback_service.PROMPT_WINDOW
    )
    assert ask["gm_name"] == gm_user.effective_display_name


async def test_the_played_post_does_not_ask_when_home_asks_nobody(
    app_url,
    db: AsyncSession,
    campaign_with_player: Campaign,
    last_night: Session,
    gm_user: User,
    player_user: User,
):
    """The same rule as Home: here, attendance marked and no player there,
    then every player answered, then an old session, then an archived campaign."""
    from app.services import session_feedback_service

    await _mark(db, last_night, gm_user, True)
    assert await session_feedback_service.discord_ask(db, last_night) == {}

    await _mark(db, last_night, player_user, True)
    db.add(SessionFeedback(session_id=last_night.id, user_id=player_user.id, star="S"))
    await db.flush()
    assert await session_feedback_service.discord_ask(db, last_night) == {}

    old = await _held(db, campaign_with_player, gm_user, hours_ago=40, title="Old")
    assert await session_feedback_service.discord_ask(db, old) == {}

    fresh = await _held(db, campaign_with_player, gm_user, hours_ago=1, title="New")
    assert await session_feedback_service.discord_ask(db, fresh) != {}
    campaign_with_player.is_archived = True
    await db.flush()
    assert await session_feedback_service.discord_ask(db, fresh) == {}


async def test_no_ask_without_an_app_url_to_answer_at(
    monkeypatch, db: AsyncSession, last_night: Session
):
    from app.config import settings
    from app.services import session_feedback_service

    monkeypatch.setattr(settings, "app_url", "")

    assert await session_feedback_service.discord_ask(db, last_night) == {}


async def test_completing_a_session_puts_the_ask_in_the_played_post(
    app_url, db: AsyncSession, campaign_with_player: Campaign, gm_user: User
):
    from unittest.mock import AsyncMock, patch

    from app.services import session_service

    campaign_with_player.guild_id = "777"
    campaign_with_player.notification_channel_id = "999"
    session = await _held(
        db, campaign_with_player, gm_user, hours_ago=3, status=SessionStatus.confirmed
    )

    with patch("app.services.session_service.enqueue", new_callable=AsyncMock) as enq:
        await session_service.complete_session(db, session)

    [call] = [c for c in enq.await_args_list if "post_extra" in c.kwargs]
    post_extra = call.kwargs["post_extra"]
    assert post_extra["stars_wishes"]["url"] == "https://qb.test/dashboard"
    assert post_extra["title"] == "Session 13"  # played_facts is still all there
