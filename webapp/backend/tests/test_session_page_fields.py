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

from app.models.campaign import CampaignMember, MemberRole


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
