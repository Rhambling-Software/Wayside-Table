"""Home's aggregate, ``GET /api/me/home`` (#727, lane 1).

What is worth testing here is not that the three lists can be produced — it is
that a person sees their own campaigns and nobody else's, that a campaign put
away is in the fold and out of the list, that "this week" picks the right one of
three possible sessions, and that the recap line is the first sentence of a
summary rather than the whole of it.
"""

import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.services.home_service import first_sentence

ENDPOINT = "/api/me/home"


# ── Helpers ───────────────────────────────────────────────────────────────────


async def _session(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    *,
    title: str = "A Session",
    status: SessionStatus = SessionStatus.confirmed,
    mode: SchedulingMode = SchedulingMode.direct,
    confirmed_in: timedelta | None = timedelta(days=3),
    **kwargs,
) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=mode,
        status=status,
        confirmed_time=(
            datetime.now(timezone.utc) + confirmed_in if confirmed_in else None
        ),
        created_by=gm_user.id,
        **kwargs,
    )
    db.add(s)
    await db.flush()
    return s


def _card(body: dict, name: str) -> dict:
    return next(c for c in body["campaigns"] if c["name"] == name)


# ── The shape ─────────────────────────────────────────────────────────────────


async def test_a_person_in_no_campaigns_gets_three_empty_lists(
    player_client: AsyncClient,
):
    """Not an error and not a 204: the ordinary answer, with a shape."""
    resp = await player_client.get(ENDPOINT)

    assert resp.status_code == 200
    assert resp.json() == {"campaigns": [], "archived": [], "bin": []}


async def test_the_endpoint_requires_a_signed_in_user(anon_client: AsyncClient):
    resp = await anon_client.get(ENDPOINT)

    assert resp.status_code == 401


# ── Who sees what ─────────────────────────────────────────────────────────────


async def test_only_the_campaigns_you_are_in(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    others = Campaign(name="Someone else's game", owner_id=gm_user.id)
    db.add(others)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=others.id, user_id=gm_user.id, role=MemberRole.gm)
    )
    await db.flush()

    body = (await player_client.get(ENDPOINT)).json()

    assert [c["name"] for c in body["campaigns"]] == [campaign_with_player.name]


async def test_the_card_says_what_you_are_to_the_campaign(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    """Priya's Home said "you run it" on the campaign she plays in (lane 1b)."""
    body = (await player_client.get(ENDPOINT)).json()

    assert _card(body, campaign_with_player.name)["my_role"] == "player"


async def test_the_card_counts_every_member(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    body = (await player_client.get(ENDPOINT)).json()

    assert _card(body, campaign_with_player.name)["member_count"] == 2


async def test_rules_linked_is_true_only_for_a_registry_match(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    dnd5e_campaign: Campaign,
):
    body = (await gm_client.get(ENDPOINT)).json()

    linked = _card(body, dnd5e_campaign.name)
    free_text = _card(body, campaign.name)
    assert linked["rules_linked"] is True
    assert linked["game_system"] == "D&D 5e"
    assert free_text["rules_linked"] is False
    assert free_text["game_system"] == "D&D 5e"  # the free-text column's own words


async def test_a_one_shot_says_so(
    gm_client: AsyncClient, db: AsyncSession, gm_user: User
):
    c = Campaign(name="The Salt Chapel", owner_id=gm_user.id, is_one_shot=True)
    db.add(c)
    await db.flush()
    db.add(CampaignMember(campaign_id=c.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()

    body = (await gm_client.get(ENDPOINT)).json()

    assert _card(body, "The Salt Chapel")["is_one_shot"] is True


# ── This week ─────────────────────────────────────────────────────────────────


async def test_a_fresh_campaign_has_nothing_this_week(
    gm_client: AsyncClient, campaign: Campaign
):
    body = (await gm_client.get(ENDPOINT)).json()

    card = _card(body, campaign.name)
    assert card["this_week"] is None
    assert card["last_time"] is None


async def test_this_week_is_the_next_confirmed_session(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _session(db, campaign, gm_user, title="Later", confirmed_in=timedelta(days=9))
    soon = await _session(
        db, campaign, gm_user, title="Sooner", confirmed_in=timedelta(days=2)
    )
    campaign.timezone = "America/Chicago"
    await db.flush()

    card = _card((await gm_client.get(ENDPOINT)).json(), campaign.name)

    assert card["this_week"]["session_id"] == str(soon.id)
    assert card["this_week"]["title"] == "Sooner"
    assert card["this_week"]["status"] == "confirmed"
    assert card["this_week"]["live"] is False
    assert card["this_week"]["timezone"] == "America/Chicago"
    assert card["this_week"]["vote"] is None


async def test_a_session_already_played_is_not_this_week(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _session(db, campaign, gm_user, confirmed_in=timedelta(days=-2))

    card = _card((await gm_client.get(ENDPOINT)).json(), campaign.name)

    assert card["this_week"] is None


async def test_a_session_being_played_beats_the_one_scheduled(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The render check's second fault: counting down while the table sat playing."""
    await _session(
        db, campaign, gm_user, title="Next week", confirmed_in=timedelta(days=4)
    )
    live = await _session(
        db,
        campaign,
        gm_user,
        title="Tonight",
        status=SessionStatus.in_progress,
        confirmed_in=timedelta(hours=-1),
    )

    card = _card((await gm_client.get(ENDPOINT)).json(), campaign.name)

    assert card["this_week"]["session_id"] == str(live.id)
    assert card["this_week"]["live"] is True
    assert card["this_week"]["status"] == "in_progress"


async def test_an_open_vote_is_this_week_with_its_options(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    s = await _session(
        db,
        campaign,
        gm_user,
        title="Session 9",
        status=SessionStatus.proposed,
        mode=SchedulingMode.vote,
        confirmed_in=None,
    )
    now = datetime.now(timezone.utc)
    for days in (5, 6, 7, 8):
        db.add(TimeSlot(session_id=s.id, proposed_time=now + timedelta(days=days)))
    s.vote_closes_at = now + timedelta(hours=48)
    await db.flush()

    card = _card((await gm_client.get(ENDPOINT)).json(), campaign.name)

    assert card["this_week"]["session_id"] == str(s.id)
    assert card["this_week"]["status"] == "proposed"
    assert card["this_week"]["vote"]["options"] == 4
    assert card["this_week"]["vote"]["closes_at"] is not None


async def test_a_vote_in_a_campaign_that_does_not_auto_close_has_no_deadline(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    s = await _session(
        db,
        campaign,
        gm_user,
        status=SessionStatus.proposed,
        mode=SchedulingMode.vote,
        confirmed_in=None,
    )
    db.add(
        TimeSlot(
            session_id=s.id,
            proposed_time=datetime.now(timezone.utc) + timedelta(days=3),
        )
    )
    await db.flush()

    card = _card((await gm_client.get(ENDPOINT)).json(), campaign.name)

    assert card["this_week"]["vote"] == {"options": 1, "closes_at": None}


async def test_a_confirmed_session_beats_an_open_vote(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _session(
        db,
        campaign,
        gm_user,
        title="Voting",
        status=SessionStatus.proposed,
        mode=SchedulingMode.vote,
        confirmed_in=None,
    )
    confirmed = await _session(db, campaign, gm_user, title="Confirmed")

    card = _card((await gm_client.get(ENDPOINT)).json(), campaign.name)

    assert card["this_week"]["session_id"] == str(confirmed.id)


# ── Last time, and the recap line ─────────────────────────────────────────────


async def test_last_time_is_the_most_recent_completed_session(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _session(
        db,
        campaign,
        gm_user,
        title="Session 12",
        status=SessionStatus.completed,
        confirmed_in=timedelta(days=-21),
        summary="They found the door. It was locked.",
    )
    latest = await _session(
        db,
        campaign,
        gm_user,
        title="Session 13",
        status=SessionStatus.completed,
        confirmed_in=timedelta(days=-7),
        summary="The party reached the Amberwake gate before dusk. Nobody was waiting.",
    )

    card = _card((await gm_client.get(ENDPOINT)).json(), campaign.name)

    assert card["last_time"]["session_id"] == str(latest.id)
    assert card["last_time"]["title"] == "Session 13"
    assert (
        card["last_time"]["recap_line"]
        == "The party reached the Amberwake gate before dusk."
    )


async def test_a_played_session_with_no_summary_has_no_recap_line(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The card reads this as "No recap yet" rather than hiding the row."""
    await _session(
        db,
        campaign,
        gm_user,
        title="Session 1",
        status=SessionStatus.completed,
        confirmed_in=timedelta(days=-3),
    )

    card = _card((await gm_client.get(ENDPOINT)).json(), campaign.name)

    assert card["last_time"]["title"] == "Session 1"
    assert card["last_time"]["recap_line"] is None


def test_the_recap_line_is_one_sentence():
    assert first_sentence(None) is None
    assert first_sentence("") is None
    assert first_sentence("One. Two. Three.") == "One."
    assert first_sentence("A line\nover two.") == "A line over two."
    # No punctuation at all: the whole of it, until it stops being a line.
    assert first_sentence("Just a fragment") == "Just a fragment"
    long_one = "word " * 200
    assert first_sentence(long_one).endswith("…")
    assert len(first_sentence(long_one)) <= 281
    # A decimal point is not the end of a sentence.
    assert first_sentence("They rolled 12.5 on average. Then they left.") == (
        "They rolled 12.5 on average."
    )


# ── Put away: archived and the bin ────────────────────────────────────────────


async def test_an_archived_campaign_leaves_the_list_for_the_fold(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _session(db, campaign, gm_user)
    campaign.is_archived = True
    campaign.archived_at = datetime.now(timezone.utc)
    await db.flush()

    body = (await gm_client.get(ENDPOINT)).json()

    assert body["campaigns"] == []
    assert len(body["archived"]) == 1
    row = body["archived"][0]
    assert row["name"] == campaign.name
    assert row["my_role"] == "gm"
    assert row["member_count"] == 1
    assert row["archived_at"] is not None
    assert row["can_unarchive"] is True


async def test_only_the_owner_may_un_archive(
    player_client: AsyncClient, db: AsyncSession, campaign_with_player: Campaign
):
    """D36: Un-archive is drawn where it can work, not where it would 403."""
    campaign_with_player.is_archived = True
    await db.flush()

    body = (await player_client.get(ENDPOINT)).json()

    assert body["archived"][0]["can_unarchive"] is False


async def test_the_bin_lists_a_campaign_you_were_in_and_who_can_restore_it(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    campaign_with_player.deleted_at = datetime.now(timezone.utc)
    await db.flush()

    body = (await player_client.get(ENDPOINT)).json()

    assert body["campaigns"] == []
    assert len(body["bin"]) == 1
    row = body["bin"][0]
    assert row["name"] == campaign_with_player.name
    assert row["can_restore"] is False
    assert row["owner_name"] == gm_user.display_name
    assert row["deleted_at"] is not None
    assert row["purge_at"] is not None


async def test_the_owner_of_a_binned_campaign_may_restore_it(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    campaign.deleted_at = datetime.now(timezone.utc)
    await db.flush()

    body = (await gm_client.get(ENDPOINT)).json()

    assert body["bin"][0]["can_restore"] is True


async def test_a_binned_campaign_you_were_never_in_is_not_listed(
    player_client: AsyncClient, db: AsyncSession, gm_user: User
):
    c = Campaign(name="Not yours", owner_id=gm_user.id)
    c.deleted_at = datetime.now(timezone.utc)
    db.add(c)
    await db.flush()
    db.add(CampaignMember(campaign_id=c.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()

    body = (await player_client.get(ENDPOINT)).json()

    assert body["bin"] == []


async def test_an_archived_campaigns_sessions_are_never_looked_at(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Archiving is how a group says it has stopped playing (#479)."""
    await _session(db, campaign, gm_user, status=SessionStatus.in_progress)
    campaign.is_archived = True
    await db.flush()

    body = (await gm_client.get(ENDPOINT)).json()

    assert body["campaigns"] == []
    assert "this_week" not in body["archived"][0]


async def test_one_read_answers_for_many_campaigns(
    gm_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """The point of the endpoint: a fixed number of queries, not N+2 requests."""
    made = []
    for i in range(5):
        c = Campaign(name=f"Campaign {i}", owner_id=gm_user.id)
        db.add(c)
        await db.flush()
        db.add(CampaignMember(campaign_id=c.id, user_id=gm_user.id, role=MemberRole.gm))
        await _session(db, c, gm_user, title=f"Night {i}")
        made.append(c)
    await db.flush()

    body = (await gm_client.get(ENDPOINT)).json()

    assert len(body["campaigns"]) == 5
    assert all(c["this_week"] is not None for c in body["campaigns"])


async def test_a_campaign_id_is_a_uuid_the_client_can_route_to(
    gm_client: AsyncClient, campaign: Campaign
):
    body = (await gm_client.get(ENDPOINT)).json()

    assert uuid.UUID(body["campaigns"][0]["id"]) == campaign.id
