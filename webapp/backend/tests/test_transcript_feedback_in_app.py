"""The table's accuracy check, asked in Wayside Table (D96).

"Does this look right?" used to be 👍 / ⚠️ / ❌ on a draft the bot posted to
the campaign's channel. Nothing reaches the channel before approval now, so the
question moves under the summary:

- ``PUT /api/sessions/{id}/transcript-feedback`` answers it, one answer per
  member, and ``DELETE`` takes the answer back;
- any member may answer, while there is a summary and until the GM approves it;
- the session tells each member their own answer (``my_feedback``), and only a
  GM the tally (``transcript_feedback_counts``).

One signed-in client per test (see conftest): the other people's answers are
written straight into the table rather than through a second client.
"""

import uuid
from datetime import datetime, timezone

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.transcript_feedback import TranscriptFeedback, TranscriptRating
from app.models.user import User

SUMMARY = "The accord was signed at the amber gate, and Ossian Vale kept a copy."


def _url(session: Session) -> str:
    return f"/api/sessions/{session.id}/transcript-feedback"


async def _summarised(
    db: AsyncSession, campaign: Campaign, gm_user: User, **fields
) -> Session:
    values = {
        "audio_processing_status": AudioProcessingStatus.ready,
        "summary": SUMMARY,
        "transcript": "[00:00:01] Ossian Vale: I will keep the second copy.",
    }
    values.update(fields)
    session = Session(
        campaign_id=campaign.id,
        title="The Amberwake Accord",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        **values,
    )
    db.add(session)
    await db.flush()
    return session


async def _answers(db: AsyncSession, session: Session) -> dict[uuid.UUID, str]:
    # Columns rather than entities: the endpoint writes with a core statement,
    # and an entity already in the identity map would report its old rating.
    rows = await db.execute(
        select(TranscriptFeedback.user_id, TranscriptFeedback.rating).where(
            TranscriptFeedback.session_id == session.id
        )
    )
    return {user_id: TranscriptRating(rating).value for user_id, rating in rows}


async def _member(db: AsyncSession, campaign: Campaign, name: str) -> User:
    user = User(
        oidc_sub=f"{name}-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
        email=f"{uuid.uuid4().hex[:8]}@test.example",
    )
    db.add(user)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=campaign.id, user_id=user.id, role=MemberRole.player)
    )
    await db.flush()
    return user


# ── Answering ─────────────────────────────────────────────────────────────────


async def test_a_player_answers_and_it_is_stored_as_theirs(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    session = await _summarised(db, campaign_with_player, gm_user)

    resp = await player_client.put(_url(session), json={"rating": "accurate"})

    assert resp.status_code == 200
    assert resp.json() == {"rating": "accurate"}
    assert await _answers(db, session) == {player_user.id: "accurate"}


async def test_answering_again_replaces_the_answer(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    session = await _summarised(db, campaign_with_player, gm_user)

    await player_client.put(_url(session), json={"rating": "accurate"})
    resp = await player_client.put(_url(session), json={"rating": "wrong"})

    assert resp.status_code == 200
    assert await _answers(db, session) == {player_user.id: "wrong"}


async def test_an_answer_given_by_reaction_is_the_same_answer(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    """A draft posted before D96 may still be in the channel. A reaction on it
    and an answer here are one row, so nobody is counted twice."""
    session = await _summarised(db, campaign_with_player, gm_user)
    db.add(
        TranscriptFeedback(
            session_id=session.id,
            user_id=player_user.id,
            rating=TranscriptRating.accurate,
        )
    )
    await db.flush()

    resp = await player_client.put(_url(session), json={"rating": "issues"})

    assert resp.status_code == 200
    assert await _answers(db, session) == {player_user.id: "issues"}


async def test_an_answer_is_one_of_the_three(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    session = await _summarised(db, campaign_with_player, gm_user)

    resp = await player_client.put(_url(session), json={"rating": "mostly"})

    assert resp.status_code == 422
    assert await _answers(db, session) == {}


async def test_taking_an_answer_back(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    session = await _summarised(db, campaign_with_player, gm_user)
    other = await _member(db, campaign_with_player, "Other Player")
    db.add(
        TranscriptFeedback(
            session_id=session.id, user_id=other.id, rating=TranscriptRating.wrong
        )
    )
    await player_client.put(_url(session), json={"rating": "issues"})

    resp = await player_client.delete(_url(session))

    assert resp.status_code == 204
    # Only the caller's answer goes; somebody else's is not theirs to remove.
    assert await _answers(db, session) == {other.id: "wrong"}
    # And a second time is not an error.
    assert (await player_client.delete(_url(session))).status_code == 204


async def test_a_non_member_can_neither_answer_nor_take_back(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    # `campaign`, not `campaign_with_player`: the player is not in this one.
    session = await _summarised(db, campaign, gm_user)

    put = await player_client.put(_url(session), json={"rating": "accurate"})
    delete = await player_client.delete(_url(session))

    assert put.status_code == 403
    assert delete.status_code == 403
    assert await _answers(db, session) == {}


async def test_there_is_nothing_to_rate_before_there_is_a_summary(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    session = await _summarised(
        db,
        campaign_with_player,
        gm_user,
        summary=None,
        audio_processing_status=AudioProcessingStatus.processing,
    )

    resp = await player_client.put(_url(session), json={"rating": "accurate"})

    assert resp.status_code == 409
    assert resp.json()["detail"] == "This session has no summary to rate yet."


async def test_the_question_is_over_once_the_gm_approves(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    session = await _summarised(
        db,
        campaign_with_player,
        gm_user,
        content_approved_at=datetime.now(timezone.utc),
        content_approved_by_id=gm_user.id,
    )
    db.add(
        TranscriptFeedback(
            session_id=session.id,
            user_id=player_user.id,
            rating=TranscriptRating.issues,
        )
    )
    await db.flush()

    put = await player_client.put(_url(session), json={"rating": "accurate"})
    delete = await player_client.delete(_url(session))

    assert put.status_code == 409
    assert put.json()["detail"] == "The GM has already approved this summary."
    assert delete.status_code == 409
    # The tally the GM approved against is left exactly as it was.
    assert await _answers(db, session) == {player_user.id: "issues"}


async def test_a_gm_may_answer_too(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    session = await _summarised(db, campaign_with_player, gm_user)

    resp = await gm_client.put(_url(session), json={"rating": "accurate"})

    assert resp.status_code == 200
    assert await _answers(db, session) == {gm_user.id: "accurate"}


# ── What the session says ─────────────────────────────────────────────────────


async def _with_three_answers(
    db: AsyncSession, campaign: Campaign, gm_user: User, player_user: User
) -> Session:
    session = await _summarised(db, campaign, gm_user)
    other = await _member(db, campaign, "Other Player")
    for user, rating in (
        (player_user, TranscriptRating.issues),
        (other, TranscriptRating.accurate),
        (gm_user, TranscriptRating.accurate),
    ):
        db.add(
            TranscriptFeedback(session_id=session.id, user_id=user.id, rating=rating)
        )
    await db.flush()
    return session


async def test_a_player_sees_their_own_answer_and_never_the_tally(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    session = await _with_three_answers(db, campaign_with_player, gm_user, player_user)

    body = (await player_client.get(f"/api/sessions/{session.id}")).json()

    assert body["my_feedback"] == "issues"
    assert body["transcript_feedback_counts"] is None


async def test_a_player_who_has_not_answered_sees_null(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    session = await _summarised(db, campaign_with_player, gm_user)

    body = (await player_client.get(f"/api/sessions/{session.id}")).json()

    assert body["my_feedback"] is None
    assert body["transcript_feedback_counts"] is None


async def test_the_gm_sees_the_tally_and_their_own_answer(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    session = await _with_three_answers(db, campaign_with_player, gm_user, player_user)

    body = (await gm_client.get(f"/api/sessions/{session.id}")).json()

    assert body["transcript_feedback_counts"] == {
        "accurate": 2,
        "issues": 1,
        "wrong": 0,
    }
    assert body["my_feedback"] == "accurate"


async def test_the_gms_tally_is_zeros_before_anyone_answers(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    """A tally of nothing is still a tally: "nobody has said" is worth
    knowing when deciding whether to approve."""
    session = await _summarised(db, campaign_with_player, gm_user)

    body = (await gm_client.get(f"/api/sessions/{session.id}")).json()

    assert body["transcript_feedback_counts"] == {
        "accurate": 0,
        "issues": 0,
        "wrong": 0,
    }
    assert body["my_feedback"] is None
