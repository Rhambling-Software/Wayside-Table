"""What the session page reads about its reader and its campaign (lane 4, #730).

``GET /api/sessions/{id}`` is the one read the new session page makes, and it
needs two facts the session row does not carry:

- ``campaign_timezone`` — D17 prints every time in the reader's own zone and
  says which day *the table* calls it only when the two differ, so the page
  has to know the table's zone. It used to fetch the whole campaign for it.
- ``my_role`` — which of the page's two drawings the reader gets (a GM's, or a
  player's). Every write is still GM-gated on the server.

Both are additive: null on every other response that shares the schema.
"""

from datetime import datetime, timezone

from app.models.campaign import CampaignMember, MemberRole
from app.models.session_attendance import RsvpStatus, SessionAttendance


async def test_the_page_learns_the_table_zone_and_that_the_reader_runs_it(
    gm_client, db, campaign, vote_session
):
    campaign.timezone = "America/Chicago"
    await db.flush()

    r = await gm_client.get(f"/api/sessions/{vote_session.id}")

    assert r.status_code == 200
    body = r.json()
    assert body["campaign_timezone"] == "America/Chicago"
    assert body["my_role"] == "gm"


async def test_a_player_is_told_they_play(
    player_client, db, campaign, player_user, vote_session
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()

    r = await player_client.get(f"/api/sessions/{vote_session.id}")

    assert r.status_code == 200
    assert r.json()["my_role"] == "player"
    # And the GM-only fields stay stripped, as the role now decides.
    assert r.json()["transcript"] is None


async def test_a_campaign_with_no_zone_says_so_rather_than_guessing(
    gm_client, campaign, vote_session
):
    """Null, not the server's zone: there is then no table day to reconcile to."""
    r = await gm_client.get(f"/api/sessions/{vote_session.id}")

    assert r.status_code == 200
    assert r.json()["campaign_timezone"] is None


async def test_only_the_page_read_carries_them(gm_client, campaign, vote_session):
    """A write's response is the session, not the page: both stay null there."""
    r = await gm_client.patch(
        f"/api/sessions/{vote_session.id}", json={"title": "The Coast Road"}
    )

    assert r.status_code == 200
    assert r.json()["campaign_timezone"] is None
    assert r.json()["my_role"] is None


# ── At risk, in numbers (#730) ────────────────────────────────────────────────
#
# The page words the warning as "below the four you set", so it needs the
# quorum as well as the flag — the same numbers This week's ``at_risk`` and the
# Discord warning carry, from the one evaluation.


async def test_an_at_risk_session_says_by_how_much(
    player_client, db, campaign_with_player, player_user, confirmed_session
):
    campaign_with_player.quorum_min_players = 2
    db.add(
        SessionAttendance(
            session_id=confirmed_session.id,
            user_id=player_user.id,
            rsvp_status=RsvpStatus.no,
            rsvp_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()

    body = (await player_client.get(f"/api/sessions/{confirmed_session.id}")).json()

    assert body["at_risk"] is True
    assert body["at_risk_detail"] == {"likely_attendance": 1, "quorum_min_players": 2}


async def test_a_session_that_is_not_at_risk_has_no_numbers(
    gm_client, db, campaign, confirmed_session
):
    # No quorum set: the feature is off, and there is nothing to be below.
    body = (await gm_client.get(f"/api/sessions/{confirmed_session.id}")).json()
    assert body["at_risk"] is False
    assert body["at_risk_detail"] is None

    # A quorum the table clears.
    campaign.quorum_min_players = 1
    await db.flush()
    body = (await gm_client.get(f"/api/sessions/{confirmed_session.id}")).json()
    assert body["at_risk"] is False
    assert body["at_risk_detail"] is None


async def test_only_a_confirmed_session_is_judged(
    gm_client, db, campaign, vote_session
):
    campaign.quorum_min_players = 5
    await db.flush()

    body = (await gm_client.get(f"/api/sessions/{vote_session.id}")).json()

    assert body["at_risk_detail"] is None
