"""No summary text reaches Discord before a GM approves it (D96), by any route.

The draft post at processing was the loud route (see test_summary_on_approval).
These are the quiet ones — every ``/api/bot/*`` response that carried summary
text, because anything the bot receives it can post:

- ``GET /bot/sessions/{id}/summary`` — ``/recap``, and the session-completed
  embed's excerpt. The text is null until approval and ``summary_status`` says
  why; the accuracy tally is never sent.
- ``GET /bot/guilds/{g}/sessions/list`` — ``/history``'s ✦, which points at
  ``/recap``, so it marks approved summaries only.
- ``GET /bot/guilds/{g}/sessions/history`` — approved summaries only.
- ``POST /bot/guilds/{g}/sessions/ask`` — answered from approved summaries
  only, since the answer is posted to the channel.

The final reminder's "Previously on" excerpt is in test_previously_on_recap.
Each route is tested both ways: unapproved gives no text, approved gives it.

"Approved" here is really "cleared for Discord" (``app.services.discord_summary``):
a summary whose draft the bot already posted before D96 is public already, and
the owner decided it counts as cleared. So each route also has a case with no
approval and a stored ``summary_discord_message_id``, which is shown, beside
the one with neither, which waits.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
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

GUILD = "guild-amberwake-777"
DRAFT = "Draft: the accord was signed at the amber gate."
APPROVED = "Approved: Ossian Vale kept the second copy of the accord."


async def _campaign(db: AsyncSession, gm_user: User) -> Campaign:
    campaign = Campaign(
        name="The Amberwake Accord", guild_id=GUILD, owner_id=gm_user.id
    )
    db.add(campaign)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=campaign.id, user_id=gm_user.id, role=MemberRole.gm)
    )
    await db.flush()
    return campaign


async def _session(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    *,
    summary: str | None,
    approved: bool,
    days_ago: int = 7,
    posted: bool = False,
) -> Session:
    """``posted`` is a draft the bot put in the channel before D96: its message
    id is stored, and nobody has approved the summary since."""
    session = Session(
        campaign_id=campaign.id,
        title="The Amberwake Accord",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime.now(timezone.utc) - timedelta(days=days_ago),
        created_by=gm_user.id,
        # Binned at processing, as "bin it once transcribed" does: the audio
        # state says nothing about whether a GM has looked.
        audio_processing_status=AudioProcessingStatus.trashed,
        summary=summary,
        content_approved_at=datetime.now(timezone.utc) if approved else None,
        content_approved_by_id=gm_user.id if approved else None,
        summary_discord_message_id="555444333222111000" if posted else None,
    )
    db.add(session)
    await db.flush()
    return session


# ── /recap and the session-completed embed ────────────────────────────────────


async def test_an_unapproved_summary_is_withheld_and_says_why(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    campaign = await _campaign(db, gm_user)
    session = await _session(db, campaign, gm_user, summary=DRAFT, approved=False)

    data = (await bot_client.get(f"/api/bot/sessions/{session.id}/summary")).json()

    assert data["summary"] is None
    assert data["summary_status"] == "awaiting_approval"
    assert DRAFT not in str(data)


async def test_an_approved_summary_is_sent(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    campaign = await _campaign(db, gm_user)
    session = await _session(db, campaign, gm_user, summary=APPROVED, approved=True)

    data = (await bot_client.get(f"/api/bot/sessions/{session.id}/summary")).json()

    assert data["summary"] == APPROVED
    assert data["summary_status"] == "approved"


async def test_no_summary_is_null_with_no_status(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    campaign = await _campaign(db, gm_user)
    session = await _session(db, campaign, gm_user, summary=None, approved=False)

    data = (await bot_client.get(f"/api/bot/sessions/{session.id}/summary")).json()

    assert data["summary"] is None
    assert data["summary_status"] is None


async def test_the_accuracy_tally_never_goes_to_the_bot(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """/recap posted it to the channel. It is the reviewing GM's (D96),
    before approval and after."""
    campaign = await _campaign(db, gm_user)
    session = await _session(db, campaign, gm_user, summary=APPROVED, approved=True)
    db.add(
        TranscriptFeedback(
            session_id=session.id, user_id=gm_user.id, rating=TranscriptRating.wrong
        )
    )
    await db.flush()

    data = (await bot_client.get(f"/api/bot/sessions/{session.id}/summary")).json()

    assert data["feedback_counts"] is None


# ── /history ──────────────────────────────────────────────────────────────────


async def test_the_history_list_marks_only_approved_summaries(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    campaign = await _campaign(db, gm_user)
    draft = await _session(
        db, campaign, gm_user, summary=DRAFT, approved=False, days_ago=1
    )
    approved = await _session(
        db, campaign, gm_user, summary=APPROVED, approved=True, days_ago=8
    )

    items = (await bot_client.get(f"/api/bot/guilds/{GUILD}/sessions/list")).json()

    marked = {item["session_id"]: item["has_summary"] for item in items}
    assert marked == {str(draft.id): False, str(approved.id): True}


async def test_the_summary_history_carries_approved_summaries_only(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    campaign = await _campaign(db, gm_user)
    await _session(db, campaign, gm_user, summary=DRAFT, approved=False, days_ago=1)
    approved = await _session(
        db, campaign, gm_user, summary=APPROVED, approved=True, days_ago=8
    )

    items = (await bot_client.get(f"/api/bot/guilds/{GUILD}/sessions/history")).json()

    assert [item["session_id"] for item in items] == [str(approved.id)]
    assert [item["summary"] for item in items] == [APPROVED]


# ── /ask ──────────────────────────────────────────────────────────────────────


def _answering():
    """A configured LLM and a captured answer_question, so the test can see
    which summaries the answer would have been drawn from."""
    from app.services import settings_service
    from app.services.audio_service import QaAnswer

    answer = AsyncMock(return_value=QaAnswer(text="The accord holds."))
    return (
        patch(
            "app.services.settings_service.get_llm_config",
            return_value=settings_service.LLMConfig(
                endpoint_url="http://gpu:8080", api_key="k", model="m"
            ),
        ),
        patch("app.services.audio_service.answer_question", answer),
        answer,
    )


async def test_ask_never_draws_on_an_unapproved_summary(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    campaign = await _campaign(db, gm_user)
    await _session(db, campaign, gm_user, summary=DRAFT, approved=False, days_ago=1)
    await _session(db, campaign, gm_user, summary=APPROVED, approved=True, days_ago=8)

    llm, qa, answer = _answering()
    with llm, qa:
        resp = await bot_client.post(
            f"/api/bot/guilds/{GUILD}/sessions/ask",
            json={"question": "Who kept the accord?"},
        )

    assert resp.status_code == 200
    assert resp.json()["sessions_searched"] == 1
    summaries = answer.await_args.args[1]
    assert [s["summary"] for s in summaries] == [APPROVED]


async def test_ask_with_only_unapproved_summaries_says_they_await_the_gm(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    campaign = await _campaign(db, gm_user)
    await _session(db, campaign, gm_user, summary=DRAFT, approved=False)

    llm, qa, answer = _answering()
    with llm, qa:
        resp = await bot_client.post(
            f"/api/bot/guilds/{GUILD}/sessions/ask",
            json={"question": "Who kept the accord?"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["reason"] == "awaiting_approval"
    assert body["sessions_searched"] == 0
    assert DRAFT not in body["answer"]
    answer.assert_not_awaited()


async def test_ask_with_nothing_summarised_is_still_no_transcripts(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    await _campaign(db, gm_user)

    resp = await bot_client.post(
        f"/api/bot/guilds/{GUILD}/sessions/ask",
        json={"question": "Who kept the accord?"},
    )

    assert resp.status_code == 200
    assert resp.json()["reason"] == "no_transcripts"


# ── Already posted before D96: public already, so cleared ─────────────────────

POSTED = "Posted before D96: the accord was read aloud at the amber gate."


async def test_the_rule_is_approved_or_already_posted():
    from app.services.discord_summary import summary_cleared_for_discord

    def _s(approved: bool, posted: bool) -> Session:
        return Session(
            content_approved_at=datetime.now(timezone.utc) if approved else None,
            summary_discord_message_id="555444333222111000" if posted else None,
        )

    assert summary_cleared_for_discord(_s(approved=True, posted=False))
    assert summary_cleared_for_discord(_s(approved=False, posted=True))
    assert summary_cleared_for_discord(_s(approved=True, posted=True))
    assert not summary_cleared_for_discord(_s(approved=False, posted=False))


async def test_recap_shows_a_summary_already_posted(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    campaign = await _campaign(db, gm_user)
    session = await _session(
        db, campaign, gm_user, summary=POSTED, approved=False, posted=True
    )

    data = (await bot_client.get(f"/api/bot/sessions/{session.id}/summary")).json()

    assert data["summary"] == POSTED
    # The bot only tests for "awaiting_approval"; cleared needs no third value.
    assert data["summary_status"] == "approved"


async def test_the_history_list_marks_a_summary_already_posted(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    campaign = await _campaign(db, gm_user)
    posted = await _session(
        db, campaign, gm_user, summary=POSTED, approved=False, posted=True, days_ago=1
    )
    waiting = await _session(
        db, campaign, gm_user, summary=DRAFT, approved=False, days_ago=8
    )

    items = (await bot_client.get(f"/api/bot/guilds/{GUILD}/sessions/list")).json()

    marked = {item["session_id"]: item["has_summary"] for item in items}
    assert marked == {str(posted.id): True, str(waiting.id): False}


async def test_the_summary_history_carries_a_summary_already_posted(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    campaign = await _campaign(db, gm_user)
    posted = await _session(
        db, campaign, gm_user, summary=POSTED, approved=False, posted=True, days_ago=1
    )
    await _session(db, campaign, gm_user, summary=DRAFT, approved=False, days_ago=8)

    items = (await bot_client.get(f"/api/bot/guilds/{GUILD}/sessions/history")).json()

    assert [item["session_id"] for item in items] == [str(posted.id)]
    assert [item["summary"] for item in items] == [POSTED]


async def test_ask_draws_on_a_summary_already_posted(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    campaign = await _campaign(db, gm_user)
    await _session(
        db, campaign, gm_user, summary=POSTED, approved=False, posted=True, days_ago=1
    )
    await _session(db, campaign, gm_user, summary=DRAFT, approved=False, days_ago=8)

    llm, qa, answer = _answering()
    with llm, qa:
        resp = await bot_client.post(
            f"/api/bot/guilds/{GUILD}/sessions/ask",
            json={"question": "Who read the accord aloud?"},
        )

    assert resp.status_code == 200
    assert resp.json()["sessions_searched"] == 1
    assert [s["summary"] for s in answer.await_args.args[1]] == [POSTED]


async def test_ask_counts_a_posted_summary_as_available_not_awaiting(
    bot_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """The "awaiting approval" empty must not count a summary that is cleared:
    with only a posted one, /ask answers rather than saying it waits."""
    campaign = await _campaign(db, gm_user)
    await _session(db, campaign, gm_user, summary=POSTED, approved=False, posted=True)

    llm, qa, answer = _answering()
    with llm, qa:
        resp = await bot_client.post(
            f"/api/bot/guilds/{GUILD}/sessions/ask",
            json={"question": "Who read the accord aloud?"},
        )

    assert resp.json().get("reason") is None
    answer.assert_awaited_once()
