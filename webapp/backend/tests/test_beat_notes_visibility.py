"""Beat notes get a read path, and only the GM gets it (#454).

`beat_notes` appeared in no read schema at all — the column was writable and
never readable. The frontend composed an "append" against a field it could
never have loaded, so `current` was always empty and the append replaced the
GM's prep with the generated sheet, then reported success.

Giving it a read path is the fix, and the risk that comes with it. The session
detail endpoint is member-readable, so the field has to be gated the way
`transcript` already is: beat notes are the GM's plan for the evening, and a
player reading them ahead spoils exactly what they are for.
"""

from sqlalchemy import update as sa_update

from app.models.campaign import CampaignMember, MemberRole
from app.models.session import Session


async def _set_beat_notes(db, session_id, text):
    await db.execute(
        sa_update(Session).where(Session.id == session_id).values(beat_notes=text)
    )
    await db.commit()


async def test_the_gm_can_read_the_beat_notes_back(gm_client, db, confirmed_session):
    """Without this there is no way to append to them without losing them."""
    await _set_beat_notes(db, confirmed_session.id, "Open on the crypt. Rust monster.")

    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}")

    assert r.status_code == 200
    assert r.json()["beat_notes"] == "Open on the crypt. Rust monster."


async def test_a_player_never_sees_the_beat_notes(
    player_client, db, campaign, confirmed_session, player_user
):
    """The gate, and the reason this field could not simply be added to a list.

    `GET /api/sessions/{id}` is member-readable. Beat notes are the GM's plan
    for the evening — a player who can read them has been handed the session's
    surprises. Gated exactly like `transcript`.
    """
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.commit()
    await _set_beat_notes(db, confirmed_session.id, "The innkeeper is the villain.")

    r = await player_client.get(f"/api/sessions/{confirmed_session.id}")

    assert r.status_code == 200
    assert r.json()["beat_notes"] is None


async def test_the_session_list_still_does_not_carry_beat_notes(
    player_client, db, campaign, confirmed_session, player_user
):
    """Pinning the decision, not just the behaviour.

    Putting `beat_notes` on ``SessionListItem`` was the smaller fix and was
    rejected: that list is served to every campaign member with no per-field
    gating, so it would have published the GM's plan to the table. If someone
    later adds it there for convenience, this fails.
    """
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.commit()
    await _set_beat_notes(db, confirmed_session.id, "The innkeeper is the villain.")

    r = await player_client.get(f"/api/campaigns/{campaign.id}/sessions")

    assert r.status_code == 200
    rows = r.json()
    assert rows, "expected the session to be listed"
    for row in rows:
        assert "beat_notes" not in row
