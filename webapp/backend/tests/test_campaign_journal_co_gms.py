"""The campaign journal survives a campaign with two GMs (#411).

`get_campaign_notes` called `scalar_one_or_none()` on a query that returns one
row per GM. With co-GMs — a configuration the rest of the app supports — that
raises `MultipleResultsFound` and 500s the journal for **every member** of the
campaign, not just the GMs. The user-visible symptom is "my notes are gone",
which is a read-path crash wearing a data-loss costume.
"""

import uuid

from app.models.campaign import CampaignMember, MemberRole
from app.models.session_note import NoteVisibility, SessionNote
from app.models.user import User
from app.services import session_note_service


async def _add_gm(db, campaign, display_name: str) -> User:
    suffix = uuid.uuid4()
    user = User(
        oidc_sub=f"cogm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name=display_name,
        email=f"cogm-{suffix}@test.example",
    )
    db.add(user)
    await db.flush()
    db.add(CampaignMember(campaign_id=campaign.id, user_id=user.id, role=MemberRole.gm))
    await db.flush()
    return user


async def _public_note(db, session, author: User, content: str) -> None:
    db.add(
        SessionNote(
            session_id=session.id,
            user_id=author.id,
            content=content,
            visibility=NoteVisibility.public,
        )
    )
    await db.flush()


# ── The crash ─────────────────────────────────────────────────────────────────


async def test_the_journal_does_not_crash_for_a_campaign_with_two_gms(
    db, campaign, gm_user, confirmed_session, player_user
):
    """The issue's scenario.

    Run against the unfixed service and this raises MultipleResultsFound —
    which the router turns into a 500 for every member of the campaign.
    """
    await _add_gm(db, campaign, "Second GM")
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()

    entries = await session_note_service.get_campaign_notes(
        db, player_user.id, campaign.id
    )

    assert entries == []


async def test_a_player_sees_both_gms_public_notes(
    db, campaign, gm_user, confirmed_session, player_user
):
    """Not just "does not crash" — the notes have to actually arrive.

    A fix that returned one GM's note and dropped the other would pass a
    crash-only test while silently hiding a co-GM's writing.
    """
    second_gm = await _add_gm(db, campaign, "Second GM")
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await _public_note(db, confirmed_session, gm_user, "Note from the first GM.")
    await _public_note(db, confirmed_session, second_gm, "Note from the second GM.")
    await db.commit()

    entries = await session_note_service.get_campaign_notes(
        db, player_user.id, campaign.id
    )

    assert len(entries) == 1
    contents = [n.content for n in entries[0].gm_public_notes]
    assert "Note from the first GM." in contents
    assert "Note from the second GM." in contents


async def test_each_note_says_who_wrote_it(
    db, campaign, gm_user, confirmed_session, player_user
):
    """Two unattributed notes under one "GM Notes" heading read as one person
    contradicting themselves."""
    second_gm = await _add_gm(db, campaign, "Second GM")
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await _public_note(db, confirmed_session, second_gm, "Note from the second GM.")
    await db.commit()

    entries = await session_note_service.get_campaign_notes(
        db, player_user.id, campaign.id
    )

    assert entries[0].gm_public_notes[0].author == "Second GM"


async def test_a_gm_does_not_see_their_own_note_twice(
    db, campaign, gm_user, confirmed_session
):
    """The reader's own notes are already under my_notes.

    Repeating them under "GM Notes" would read as the journal duplicating
    itself — the behaviour the original single-GM check was protecting.
    """
    await _public_note(db, confirmed_session, gm_user, "My own public note.")
    await db.commit()

    entries = await session_note_service.get_campaign_notes(db, gm_user.id, campaign.id)

    assert len(entries) == 1
    assert entries[0].my_notes == ["My own public note."]
    assert entries[0].gm_public_notes == []


async def test_one_gm_still_behaves_as_before(
    db, campaign, gm_user, confirmed_session, player_user
):
    """The common case must not regress on the way past."""
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await _public_note(db, confirmed_session, gm_user, "The only GM's note.")
    await db.commit()

    entries = await session_note_service.get_campaign_notes(
        db, player_user.id, campaign.id
    )

    assert len(entries) == 1
    assert len(entries[0].gm_public_notes) == 1
    assert entries[0].gm_public_notes[0].content == "The only GM's note."


# ── Through the endpoint ──────────────────────────────────────────────────────


async def test_the_journal_endpoint_returns_200_with_co_gms(
    player_client, db, campaign, gm_user, confirmed_session, player_user
):
    """The 500 the issue describes, at the layer a member actually hits."""
    second_gm = await _add_gm(db, campaign, "Second GM")
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await _public_note(db, confirmed_session, second_gm, "Second GM's note.")
    await db.commit()

    r = await player_client.get(f"/api/campaigns/{campaign.id}/my-notes")

    assert r.status_code == 200
    body = r.json()
    assert body[0]["gm_public_notes"][0]["content"] == "Second GM's note."
    assert body[0]["gm_public_notes"][0]["author"] == "Second GM"
