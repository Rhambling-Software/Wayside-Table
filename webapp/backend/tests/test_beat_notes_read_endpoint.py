"""The beat notes read endpoint, the mirror of the write (#303).

`PATCH /api/campaigns/{id}/planning/sessions/{sid}/beat-notes` is a
full-replace write, so anything that wants to *add* to the notes has to know
what they currently are. Until now the only way to find that out was
`GET /api/sessions/{id}` — a large, member-readable payload reached by a
session-scoped route, GM-gated per field (#454). Prep now has a read that
pairs with the write it is about to make: same path, same campaign scope,
same `{beat_notes, updated_at}` body, and GM-only at the routing layer rather
than by a field strip inside a shared serializer.
"""

import uuid

from sqlalchemy import update as sa_update

from app.models.campaign import CampaignMember, MemberRole
from app.models.session import Session


async def _set_beat_notes(db, session_id, text):
    await db.execute(
        sa_update(Session).where(Session.id == session_id).values(beat_notes=text)
    )
    await db.commit()


async def test_the_gm_reads_the_notes_and_the_token_to_write_them_back(
    gm_client, db, campaign, confirmed_session
):
    """The whole point: read, compose, write back with the token just received."""
    await _set_beat_notes(db, confirmed_session.id, "Open on the crypt.")

    r = await gm_client.get(
        f"/api/campaigns/{campaign.id}/planning/sessions/{confirmed_session.id}/beat-notes"
    )

    assert r.status_code == 200
    body = r.json()
    assert body["beat_notes"] == "Open on the crypt."
    assert body["updated_at"] is not None

    # The token round-trips into the conditional write, which is what makes an
    # append safe against a second tab.
    w = await gm_client.patch(
        f"/api/campaigns/{campaign.id}/planning/sessions/{confirmed_session.id}/beat-notes",
        json={
            "beat_notes": body["beat_notes"] + "\n\nRust monster.",
            "expected_updated_at": body["updated_at"],
        },
    )
    assert w.status_code == 200
    assert w.json()["beat_notes"].endswith("Rust monster.")


async def test_notes_that_were_never_written_read_back_as_null_not_404(
    gm_client, campaign, confirmed_session
):
    """An empty session is not a missing one.

    A 404 here would be indistinguishable from "wrong session id", and the
    caller would have no safe way to tell "nothing stored yet" from "could not
    read" — which is the distinction an append has to get right.
    """
    r = await gm_client.get(
        f"/api/campaigns/{campaign.id}/planning/sessions/{confirmed_session.id}/beat-notes"
    )

    assert r.status_code == 200
    assert r.json()["beat_notes"] is None


async def test_a_player_cannot_read_the_beat_notes(
    player_client, db, campaign, confirmed_session, player_user
):
    """Beat notes are the GM's plan for the evening, including its surprises."""
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.commit()
    await _set_beat_notes(db, confirmed_session.id, "The innkeeper is the villain.")

    r = await player_client.get(
        f"/api/campaigns/{campaign.id}/planning/sessions/{confirmed_session.id}/beat-notes"
    )

    assert r.status_code == 403
    assert "The innkeeper" not in r.text


async def test_an_unknown_session_is_a_404(gm_client, campaign):
    r = await gm_client.get(
        f"/api/campaigns/{campaign.id}/planning/sessions/{uuid.uuid4()}/beat-notes"
    )

    assert r.status_code == 404
    assert (
        r.json()["detail"]
        == "Wayside Table can't find that session. Check the link and try again."
    )


async def test_a_session_from_another_campaign_is_a_404(
    gm_client, db, gm_user, campaign, confirmed_session
):
    """Scoped to the campaign in the path, exactly as the PATCH is.

    Without the campaign guard a GM of *any* campaign could read any session's
    notes by guessing an id, because `require_gm` only checks the campaign in
    the URL.
    """
    from app.models.campaign import Campaign

    other = Campaign(
        name="Someone else's game", game_system="D&D 5e", owner_id=gm_user.id
    )
    db.add(other)
    await db.flush()
    db.add(CampaignMember(campaign_id=other.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.commit()
    await _set_beat_notes(db, confirmed_session.id, "Secret.")

    r = await gm_client.get(
        f"/api/campaigns/{other.id}/planning/sessions/{confirmed_session.id}/beat-notes"
    )

    assert r.status_code == 404


async def test_the_read_agrees_with_the_session_detail_endpoint(
    gm_client, db, campaign, confirmed_session
):
    """Two read paths for one field; they must not drift.

    `beat_notes` is on `SessionResponse` too (GM-gated, #454). Keeping both is
    deliberate — the session page and Prep want different payloads — but a
    change to one that does not reach the other would be a silent split-brain.
    """
    await _set_beat_notes(db, confirmed_session.id, "Two ways in, one answer.")

    a = await gm_client.get(
        f"/api/campaigns/{campaign.id}/planning/sessions/{confirmed_session.id}/beat-notes"
    )
    b = await gm_client.get(f"/api/sessions/{confirmed_session.id}")

    assert a.json()["beat_notes"] == b.json()["beat_notes"]
