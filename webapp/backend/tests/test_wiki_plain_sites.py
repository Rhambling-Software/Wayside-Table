"""Wiki link markup never leaves the server as markup (#1135).

A session's summary and notes can carry ``[[The sea wall|the sea wall]]``.
Outside the wiki nothing draws it, so every place the server cuts or composes
text from one — the cold open's recap, the one-line recap, search excerpts,
the Discord post, the recap email, the calendar feed, the reminder's
"Previously on" — goes through ``wiki_links.plain_text``. The helper's own
cases are ``test_wiki_plain_text.py``'s; these hold each *site* to it.
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.notifications.email import build_recap_email
from app.routers import search as search_router
from app.services import calendar_service, home_service, shelf_service, wiki_links
from tests.test_previously_on_recap import _make_session

LINKED = (
    "The undercroft stair under [[The sea wall|the sea wall]] ended at the gate "
    "the [[The Tidewatch Ledger|ledger]] calls the first. Nothing else."
)
PLAIN = (
    "The undercroft stair under the sea wall ended at the gate "
    "the ledger calls the first. Nothing else."
)


def test_one_line_recap_is_stripped_before_it_is_cut():
    assert home_service.first_sentence(LINKED) == (
        "The undercroft stair under the sea wall ended at the gate "
        "the ledger calls the first."
    )
    long = "Under [[The sea wall|the sea wall]] " + "word " * 100
    line = home_service.first_sentence(long)
    assert "[[" not in line and "]]" not in line
    assert line.startswith("Under the sea wall word")


def test_cold_open_recap_is_stripped_before_it_is_cut():
    prev = SimpleNamespace(
        id="s1",
        number=3,
        title="T",
        confirmed_time=None,
        summary=LINKED + "\n\n" + "[[A|a]] " * 900,
    )
    recap = shelf_service._recap(prev)
    # Cut, so it goes out as words, stripped before the cut (D296).
    assert recap["summary"].startswith(PLAIN)
    assert "[[" not in recap["summary"] and "]]" not in recap["summary"]
    assert recap["truncated"] is True
    # Closing paragraphs are whole, so they keep their links for the app.
    assert "[[A|a]]" in recap["closing_paragraphs"][-1]


def test_a_cold_open_recap_that_fits_keeps_its_links():
    prev = SimpleNamespace(
        id="s1", number=3, title="T", confirmed_time=None, summary=LINKED
    )
    recap = shelf_service._recap(prev)
    assert recap["summary"] == LINKED
    assert recap["truncated"] is False


def test_search_excerpts_never_show_or_cut_the_markup():
    text = "x " * 80 + "under [[The sea wall|the sea wall]] ended " + "y " * 80
    assert "[[" not in search_router._excerpt(text, "sea wall")
    assert "the sea wall" in search_router._excerpt(text, "sea wall")
    lead = search_router._lead("Under [[A|a]] " + "w " * 200, unless=None)
    assert lead.startswith("Under a w") and "[[" not in lead


def test_a_headline_cut_through_a_link_loses_the_half_that_is_left():
    assert wiki_links.plain_fragment("…sea wall|the sea wall]] ended") == "ended"
    assert wiki_links.plain_fragment("ended at [[The Tidewatch Led") == "ended at"
    assert (
        wiki_links.plain_fragment("a [[B|b]] c @@QB_HIT_START@@x@@QB_HIT_END@@")
        == "a b c @@QB_HIT_START@@x@@QB_HIT_END@@"
    )


def test_the_recap_email_carries_words_not_markup():
    html_body, _ = build_recap_email(
        session_title="S", campaign_name="C", summary=LINKED
    )
    assert "the sea wall" in html_body
    assert "[[" not in html_body


def test_the_calendar_description_carries_words_not_markup():
    out = calendar_service._description("Title", "Meet at [[The inn|the inn]].")
    assert "Meet at the inn." in out
    assert "[[" not in out


async def test_the_bot_is_sent_words_in_recap_and_history(
    bot_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    campaign.guild_id = "111222333444555666"
    session = Session(
        campaign_id=campaign.id,
        title="Linked",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        summary=LINKED,
        content_approved_at=datetime.now(timezone.utc),
        content_approved_by_id=gm_user.id,
        confirmed_time=datetime.now(timezone.utc),
    )
    db.add(session)
    await db.flush()

    recap = (await bot_client.get(f"/api/bot/sessions/{session.id}/summary")).json()
    assert recap["summary"] == LINKED.replace("[[The sea wall|", "").replace(
        "[[The Tidewatch Ledger|", ""
    ).replace("]]", "")

    history = await bot_client.get(
        f"/api/bot/guilds/{campaign.guild_id}/sessions/history"
    )
    assert history.status_code == 200
    assert [h["summary"] for h in history.json()] == [PLAIN]


async def test_the_approved_summary_event_carries_words_not_markup(
    gm_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
    db: AsyncSession,
):
    ready_audio_session.summary = LINKED
    campaign.guild_id = "111222333444555666"
    campaign.notification_channel_id = "999888777666555444"
    await db.flush()

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as mock_publish:
        resp = await gm_client.post(
            f"/api/sessions/{ready_audio_session.id}/audio/approve"
        )

    assert resp.status_code == 200
    extra = mock_publish.call_args[0][0]["extra"]
    assert extra["summary"] == PLAIN


async def test_the_reminders_previously_on_carries_words_not_markup(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.tasks.reminder_tasks import _build_reminder_recap

    upcoming = await _make_session(
        db, campaign, gm_user, audio_processing_status=None, summary=None
    )
    await _make_session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.approved,
        summary=LINKED,
    )
    recap = await _build_reminder_recap(db, campaign, upcoming.id)
    assert recap["recap_excerpt"] == PLAIN
