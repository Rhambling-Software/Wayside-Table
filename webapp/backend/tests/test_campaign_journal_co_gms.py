"""The old campaign journal, answered from D97's notes, with two GMs (#411).

`get_campaign_notes` called `scalar_one_or_none()` on a query that returned one
row per GM. With co-GMs — a configuration the rest of the app supports — that
raised `MultipleResultsFound` and 500'd the journal for **every member** of the
campaign.

D47 retired the journal and D97 replaced per-GM public notes with one table
note per session, but the old campaign page still asks, so the endpoint keeps
answering: the reader's own "just me and the GM" note as ``my_notes``, and the
table note as the one ``gm_public_notes`` entry, credited to whoever saved it
last.
"""

import uuid

from app.models.campaign import CampaignMember, MemberRole
from app.models.session_note import NOTE_MINE, NOTE_TABLE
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


async def _join(db, campaign, player_user) -> None:
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()


async def _save(db, session, author: User, audience: str, content: str) -> None:
    await session_note_service.save(db, session, audience, content, actor_id=author.id)


# ── The crash ─────────────────────────────────────────────────────────────────


async def test_the_journal_does_not_crash_for_a_campaign_with_two_gms(
    db, campaign, gm_user, confirmed_session, player_user
):
    """The issue's scenario: two GMs, nothing written yet."""
    await _add_gm(db, campaign, "Second GM")
    await _join(db, campaign, player_user)

    entries = await session_note_service.get_campaign_notes(
        db, player_user.id, campaign.id
    )

    assert entries == []


async def test_a_player_reads_what_both_gms_wrote_on_the_table_note(
    db, campaign, gm_user, confirmed_session, player_user
):
    """Not just "does not crash": both GMs' words arrive, because they are one
    note now rather than two that one query could drop."""
    second_gm = await _add_gm(db, campaign, "Second GM")
    await _join(db, campaign, player_user)
    await _save(db, confirmed_session, gm_user, NOTE_TABLE, "Note from the first GM.")
    await _save(
        db,
        confirmed_session,
        second_gm,
        NOTE_TABLE,
        "Note from the first GM.\nNote from the second GM.",
    )
    await db.commit()

    entries = await session_note_service.get_campaign_notes(
        db, player_user.id, campaign.id
    )

    assert len(entries) == 1
    [shared] = entries[0].gm_public_notes
    assert "Note from the first GM." in shared.content
    assert "Note from the second GM." in shared.content


async def test_the_table_note_says_who_saved_it_last(
    db, campaign, gm_user, confirmed_session, player_user
):
    second_gm = await _add_gm(db, campaign, "Second GM")
    await _join(db, campaign, player_user)
    await _save(db, confirmed_session, gm_user, NOTE_TABLE, "Draft.")
    await _save(db, confirmed_session, second_gm, NOTE_TABLE, "Draft, finished.")
    await db.commit()

    entries = await session_note_service.get_campaign_notes(
        db, player_user.id, campaign.id
    )

    assert entries[0].gm_public_notes[0].author == "Second GM"


async def test_a_players_own_note_is_theirs_and_nobody_elses(
    db, campaign, gm_user, confirmed_session, player_user
):
    """``my_notes`` is the reader's "just me and the GM" note; another
    reader's never appears in it."""
    await _join(db, campaign, player_user)
    await _save(db, confirmed_session, player_user, NOTE_MINE, "Ossian's own.")
    await db.commit()

    mine = await session_note_service.get_campaign_notes(
        db, player_user.id, campaign.id
    )
    theirs = await session_note_service.get_campaign_notes(db, gm_user.id, campaign.id)

    assert mine[0].my_notes == ["Ossian's own."]
    assert theirs == []


# ── Through the endpoint ──────────────────────────────────────────────────────


async def test_the_journal_endpoint_returns_200_with_co_gms(
    player_client, db, campaign, gm_user, confirmed_session, player_user
):
    """The 500 the issue described, at the layer a member actually hits."""
    second_gm = await _add_gm(db, campaign, "Second GM")
    await _join(db, campaign, player_user)
    await _save(db, confirmed_session, second_gm, NOTE_TABLE, "Second GM's note.")
    await db.commit()

    r = await player_client.get(f"/api/campaigns/{campaign.id}/my-notes")

    assert r.status_code == 200
    body = r.json()
    assert body[0]["gm_public_notes"][0]["content"] == "Second GM's note."
    assert body[0]["gm_public_notes"][0]["author"] == "Second GM"
