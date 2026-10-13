"""This week, ``GET /api/campaigns/{id}/this-week`` (#729, lane 3, CAMP-1).

The page's own three questions, in order: when, who is coming, and what still
needs doing. What is worth testing is that it picks the same session Home
picks, that a player is given nothing of the GM's, that "has not answered" and
"no" stay different things, and that a campaign with nothing scheduled gets an
answer rather than an error.
"""

from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import RsvpStatus, SessionAttendance
from app.models.shelf_card import ShelfCard
from app.models.timeslot import TimeSlot
from app.models.user import User

NOW = datetime.now(timezone.utc)


def _url(campaign: Campaign) -> str:
    return f"/api/campaigns/{campaign.id}/this-week"


async def _session(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    *,
    title: str | None = "The Drowned Halls",
    status: SessionStatus = SessionStatus.confirmed,
    mode: SchedulingMode = SchedulingMode.direct,
    at: timedelta | None = timedelta(days=3),
    **kwargs,
) -> Session:
    session = Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=mode,
        status=status,
        confirmed_time=NOW + at if at is not None else None,
        created_by=gm_user.id,
        **kwargs,
    )
    db.add(session)
    await db.flush()
    return session


def _row(body: dict, user: User) -> dict:
    return next(r for r in body["roster"] if r["user_id"] == str(user.id))


# ── When ──────────────────────────────────────────────────────────────────────


async def test_nothing_scheduled_is_an_answer_not_an_error(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.get(_url(campaign))

    assert resp.status_code == 200
    body = resp.json()
    assert body["session"] is None
    assert body["last_time"] is None
    assert body["at_risk"] is None
    assert body["gm"]["has_any_session"] is False


async def test_the_next_confirmed_session_with_the_campaigns_zone(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    campaign.timezone = "America/Chicago"
    session = await _session(db, campaign, gm_user)

    body = (await gm_client.get(_url(campaign))).json()

    assert body["session"]["id"] == str(session.id)
    assert body["session"]["status"] == "confirmed"
    assert body["session"]["scheduling_mode"] == "direct"
    assert body["session"]["live"] is False
    assert body["session"]["vote"] is None
    # The table's zone, for the line that reconciles a reader whose day differs
    # from it (D17). The instant is the instant.
    assert body["session"]["timezone"] == "America/Chicago"


async def test_a_session_being_played_wins_over_the_next_confirmed_one(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The same priority Home's card uses, because it is the same function."""
    await _session(db, campaign, gm_user, title="Next week")
    live = await _session(
        db,
        campaign,
        gm_user,
        title="Tonight",
        status=SessionStatus.in_progress,
        at=-timedelta(hours=1),
    )

    body = (await gm_client.get(_url(campaign))).json()

    assert body["session"]["id"] == str(live.id)
    assert body["session"]["live"] is True


async def test_an_open_vote_is_the_session_and_says_how_many_times(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    campaign.vote_auto_close_hours = 48
    session = await _session(
        db,
        campaign,
        gm_user,
        title="Pick a night",
        status=SessionStatus.proposed,
        mode=SchedulingMode.vote,
        at=None,
    )
    db.add(TimeSlot(session_id=session.id, proposed_time=NOW + timedelta(days=7)))
    db.add(TimeSlot(session_id=session.id, proposed_time=NOW + timedelta(days=8)))
    db.add(TimeSlot(session_id=session.id, proposed_time=NOW + timedelta(days=9)))
    await db.flush()

    body = (await gm_client.get(_url(campaign))).json()

    assert body["session"]["vote"]["options"] == 3
    assert body["session"]["vote"]["closes_at"] is not None


async def test_an_archived_campaign_has_nothing_this_week_but_keeps_last_time(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """#479: a group that has stopped playing stops being counted down to."""
    await _session(db, campaign, gm_user, title="Never happening now")
    await _session(
        db,
        campaign,
        gm_user,
        title="Low Tide",
        status=SessionStatus.completed,
        at=-timedelta(days=7),
        summary="A ferryman would not take their coin.",
    )
    campaign.is_archived = True
    await db.flush()

    body = (await gm_client.get(_url(campaign))).json()

    assert body["session"] is None
    assert body["last_time"]["title"] == "Low Tide"
    assert body["last_time"]["recap_line"] == "A ferryman would not take their coin."


# ── Who is coming ─────────────────────────────────────────────────────────────


async def test_the_roster_is_every_member_answered_or_not(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    """Not answering is not the same as saying no."""
    session = await _session(db, campaign_with_player, gm_user)
    db.add(
        SessionAttendance(
            session_id=session.id,
            user_id=gm_user.id,
            rsvp_status=RsvpStatus.yes,
            rsvp_at=NOW,
        )
    )
    await db.flush()

    body = (await gm_client.get(_url(campaign_with_player))).json()

    assert len(body["roster"]) == 2
    assert _row(body, gm_user)["status"] == "yes"
    assert _row(body, gm_user)["responded_at"] is not None
    assert _row(body, player_user)["status"] is None
    assert _row(body, player_user)["responded_at"] is None


async def test_the_roster_carries_the_character_and_the_person(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    """The drawing prints the character for a player and the person for the GM."""
    from app.services import campaign_character_service

    player_user.display_name = "Priya Raghunathan"
    player_user.pronouns = "she/her"
    gm_user.display_name = "Dana Whitlock"
    gm_user.pronouns = "she/her"
    await db.flush()
    await campaign_character_service.create_character(
        db,
        campaign_id=campaign_with_player.id,
        user_id=player_user.id,
        name="Ossian Vale",
        pronouns="she/her",
        link_lore=False,
    )
    await _session(db, campaign_with_player, gm_user)

    body = (await gm_client.get(_url(campaign_with_player))).json()

    priya = _row(body, player_user)
    assert priya["display_name"] == "Priya Raghunathan"
    assert priya["pronouns"] == "she/her"
    assert priya["character_name"] == "Ossian Vale"
    assert priya["character_pronouns"] == "she/her"
    assert priya["role"] == "player"
    dana = _row(body, gm_user)
    assert dana["role"] == "gm"
    assert dana["character_name"] is None


async def test_with_no_session_the_roster_is_still_who_is_at_the_table(
    gm_client: AsyncClient, campaign_with_player: Campaign
):
    body = (await gm_client.get(_url(campaign_with_player))).json()

    assert len(body["roster"]) == 2
    assert all(row["status"] is None for row in body["roster"])


async def test_at_risk_only_when_the_campaign_set_a_quorum(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    session = await _session(db, campaign_with_player, gm_user)
    db.add(
        SessionAttendance(
            session_id=session.id,
            user_id=player_user.id,
            rsvp_status=RsvpStatus.no,
            rsvp_at=NOW,
        )
    )
    await db.flush()

    without = (await gm_client.get(_url(campaign_with_player))).json()
    assert without["at_risk"] is None

    campaign_with_player.quorum_min_players = 2
    await db.flush()
    with_quorum = (await gm_client.get(_url(campaign_with_player))).json()

    assert with_quorum["at_risk"] == {
        "likely_attendance": 1,
        "quorum_min_players": 2,
    }


# ── What still needs doing ────────────────────────────────────────────────────


async def test_a_player_is_given_none_of_the_gms_page(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    campaign_with_player.next_session_title_suggestions = [
        {"title": "The Split Key", "description": "…"}
    ]
    await _session(db, campaign_with_player, gm_user, beat_notes="Open on the marsh.")

    body = (await player_client.get(_url(campaign_with_player))).json()

    assert body["gm"] is None
    assert body["session"] is not None


async def test_the_gm_gets_the_prep_sheet_and_the_ideas_waiting(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    campaign.next_session_title_suggestions = [
        {"title": "The Split Key", "description": "…"},
        {"title": "Low Tide", "description": "…"},
    ]
    session = await _session(db, campaign, gm_user, beat_notes="Open on the marsh.")
    db.add(
        ShelfCard(
            session_id=session.id,
            card_kind="note",
            snapshot={"title": "The ferryman"},
            position={"x": 0, "y": 0},
        )
    )
    await db.flush()

    body = (await gm_client.get(_url(campaign))).json()

    assert body["gm"]["title_suggestions"] == 2
    assert body["gm"]["prep"] == {
        "has_beat_notes": True,
        "generation_results": 0,
        "shelf_cards": 1,
        # Lane 6 PR 3: the sheet's own words for the "Continue" line.
        "beats": 1,
        "plan_drafted": False,
        "has_sheet": False,
    }
    assert body["gm"]["has_any_session"] is True


async def test_a_player_is_given_neither_of_the_remind_buttons_fields(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    await _session(db, campaign_with_player, gm_user, rsvp_nudged_at=NOW)

    resp = await player_client.get(_url(campaign_with_player))

    assert resp.json()["gm"] is None
    assert "rsvp_nudged_at" not in resp.text
    assert "unanswered_players" not in resp.text


async def test_the_gm_reads_what_the_remind_button_needs(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    """#1158: the button's last-sent time and whether a player is unanswered."""
    nudged = NOW - timedelta(hours=2)
    session = await _session(db, campaign_with_player, gm_user, rsvp_nudged_at=nudged)

    gm_body = (await gm_client.get(_url(campaign_with_player))).json()
    assert gm_body["gm"]["unanswered_players"] == 1  # the GM is not asked
    assert datetime.fromisoformat(gm_body["gm"]["rsvp_nudged_at"]) == nudged

    db.add(
        SessionAttendance(
            session_id=session.id,
            user_id=player_user.id,
            rsvp_status=RsvpStatus.maybe,
            rsvp_at=NOW,
        )
    )
    await db.flush()
    answered = (await gm_client.get(_url(campaign_with_player))).json()
    assert answered["gm"]["unanswered_players"] == 0


async def test_a_session_not_confirmed_has_nobody_to_remind(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    await _session(
        db,
        campaign_with_player,
        gm_user,
        status=SessionStatus.proposed,
        mode=SchedulingMode.tentative,
    )
    body = (await gm_client.get(_url(campaign_with_player))).json()
    assert body["gm"]["unanswered_players"] == 0


async def test_with_no_session_there_is_no_prep_sheet_to_continue(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """A campaign whose only session was called off still counts as started."""
    await _session(
        db,
        campaign,
        gm_user,
        status=SessionStatus.cancelled,
        at=timedelta(days=2),
    )

    body = (await gm_client.get(_url(campaign))).json()

    assert body["session"] is None
    assert body["gm"]["prep"] is None
    assert body["gm"]["has_any_session"] is True


# ── Who may read it ───────────────────────────────────────────────────────────


async def test_a_non_member_may_not_read_it(
    player_client: AsyncClient, db: AsyncSession, gm_user: User
):
    theirs = Campaign(name="Someone else's game", owner_id=gm_user.id)
    db.add(theirs)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=theirs.id, user_id=gm_user.id, role=MemberRole.gm)
    )
    await db.flush()

    resp = await player_client.get(_url(theirs))

    assert resp.status_code == 403
    assert resp.json() == {"detail": "You are not a member of this campaign"}
