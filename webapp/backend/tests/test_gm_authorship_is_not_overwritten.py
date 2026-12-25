"""Generated content never silently replaces what a GM wrote (#400, #401).

Two separate paths, one principle. The storyline was rebuilt from raw session
summaries on every transcription in the campaign, and picking a canonical name
re-summarised the session from scratch. Both committed straight over prose a GM
had written, both without asking, and neither keeps history — so the GM's work
was not merely overwritten, it was unrecoverable.

The two compound: a canonical-name pick regenerated the summary *and* fired the
fan-out that rebuilt the storyline, so one click could destroy both.
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models.campaign_storyline import CampaignStoryline
from app.models.session import SchedulingMode, Session, SessionStatus
from app.tasks.wiki_tasks import _update_campaign_storyline_async
from app.providers.llm import LLMConfig

# `same_task_session` (patches `app.database.task_session`) is shared via
# conftest.py — see #457.

_LLM_CFG = LLMConfig(
    endpoint_url="https://api.example/v1/chat/completions",
    api_key="test-key",
    model="test-model",
    context_tokens=128_000,
    provider="",
)


@pytest.fixture
def llm_configured():
    """An instance that *could* re-summarise, and a summariser that would.

    Load-bearing, not scenery. The removed re-summarisation sat behind
    ``if llm_cfg is not None``, and the test suite has no LLM configured — so
    without this the canonical-name tests below pass whether or not the fix is
    present, which is exactly what they claim to rule out. With it, reverting
    the fix makes them fail.
    """
    with (
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=_LLM_CFG),
        ),
        patch(
            "app.services.summary_writer.summarise",
            new=AsyncMock(return_value="A REGENERATED summary that lost the fixes."),
        ),
    ):
        yield


# ── #400: the storyline rebuild ───────────────────────────────────────────────


async def _storyline(db, campaign_id):
    return await db.scalar(
        select(CampaignStoryline).where(CampaignStoryline.campaign_id == campaign_id)
    )


async def test_a_hand_written_storyline_survives_the_next_transcription(
    gm_client, db, campaign, confirmed_session, same_task_session
):
    """The issue's scenario: an hour of writing, then session 13 is recorded.

    Run against the unfixed task and this fails — the body comes back as
    concatenated raw summaries and the GM's chronicle is gone, with no history
    table to recover it from.
    """
    confirmed_session.summary = "Raw AI summary of session twelve."
    confirmed_session.status = SessionStatus.completed
    await db.commit()

    authored = "Chapter One\n\nThe company met in Sanctuary, and nothing was ever simple again."
    r = await gm_client.patch(
        f"/api/campaigns/{campaign.id}/storyline", json={"body": authored}
    )
    assert r.status_code == 200
    assert r.json()["manually_edited_at"] is not None

    # The following week, another session is transcribed in this campaign.
    await _update_campaign_storyline_async(str(confirmed_session.id))

    storyline = await _storyline(db, campaign.id)
    await db.refresh(storyline)
    assert storyline.body == authored


async def test_a_generated_storyline_is_still_rebuilt(
    db, campaign, confirmed_session, same_task_session
):
    """The guard must only protect authored prose, not freeze the feature.

    Without this, "the storyline was not overwritten" would pass just as well
    for a rebuild that never runs at all.
    """
    confirmed_session.summary = "Raw AI summary of session twelve."
    confirmed_session.status = SessionStatus.completed
    await db.commit()

    await _update_campaign_storyline_async(str(confirmed_session.id))

    storyline = await _storyline(db, campaign.id)
    assert storyline is not None
    assert "Raw AI summary of session twelve." in storyline.body
    assert storyline.manually_edited_at is None


async def test_an_explicit_regenerate_does_rebuild_a_hand_written_storyline(
    gm_client, db, campaign, confirmed_session, same_task_session
):
    """The GM asking for a rebuild is a different thing from a side effect.

    This is also the first behaviour `full_regenerate` has ever had: both of
    its branches compute the identical body, so until now the flag changed
    nothing at all.
    """
    confirmed_session.summary = "Raw AI summary of session twelve."
    confirmed_session.status = SessionStatus.completed
    await db.commit()
    await gm_client.patch(
        f"/api/campaigns/{campaign.id}/storyline", json={"body": "My own chronicle."}
    )

    await _update_campaign_storyline_async(
        str(confirmed_session.id), full_regenerate=True
    )

    storyline = await _storyline(db, campaign.id)
    await db.refresh(storyline)
    assert "Raw AI summary of session twelve." in storyline.body
    # The body is generated again, so the mark no longer describes it.
    assert storyline.manually_edited_at is None


# ── #1718: "Add a chapter" to an edited story (D406) ──────────────────────────


async def _played(db, campaign, gm_user, day: int, title: str, summary: str) -> Session:
    session = Session(
        campaign_id=campaign.id,
        created_by=gm_user.id,
        scheduling_mode=SchedulingMode.direct,
        title=title,
        summary=summary,
        status=SessionStatus.completed,
        confirmed_time=datetime(2026, 5, day, 18, tzinfo=timezone.utc),
    )
    db.add(session)
    await db.commit()
    return session


async def test_add_a_chapter_goes_after_the_edited_text(
    gm_client, db, campaign, gm_user, same_task_session
):
    first = await _played(db, campaign, gm_user, 1, "The Ledger", "A crate.")
    await _update_campaign_storyline_async(str(first.id))
    mine = "Chapter 1 — The Ledger\n\nA crate, and it was empty."
    await gm_client.patch(
        f"/api/campaigns/{campaign.id}/storyline", json={"body": mine}
    )
    second = await _played(db, campaign, gm_user, 8, "The Accord", "They signed.")
    third = await _played(db, campaign, gm_user, 15, "Low Tide", "No ferry.")

    # Whichever session's summary changed last, the story covers the newest.
    await _update_campaign_storyline_async(str(third.id), append=True)

    storyline = await _storyline(db, campaign.id)
    await db.refresh(storyline)
    assert storyline.body == "\n\n---\n\n".join(
        [
            mine,
            "Chapter 2 — The Accord\n\nThey signed.",
            "Chapter 3 — Low Tide\n\nNo ferry.",
        ]
    )
    assert storyline.last_updated_session_id == third.id
    assert storyline.manually_edited_at is not None

    # Pressed again, or run for an older session: nothing is added twice.
    whole = storyline.body
    await _update_campaign_storyline_async(str(second.id), append=True)
    await db.refresh(storyline)
    assert storyline.body == whole


async def test_add_a_chapter_to_a_story_written_by_hand_takes_the_newest_session(
    gm_client, db, campaign, gm_user, same_task_session
):
    await _played(db, campaign, gm_user, 1, "The Ledger", "A crate.")
    newest = await _played(db, campaign, gm_user, 8, "The Accord", "They signed.")
    await gm_client.patch(
        f"/api/campaigns/{campaign.id}/storyline",
        json={"body": "Chapter 6 — Before\n\nMy own chronicle."},
    )

    await _update_campaign_storyline_async(str(newest.id), append=True)

    storyline = await _storyline(db, campaign.id)
    await db.refresh(storyline)
    assert storyline.body == (
        "Chapter 6 — Before\n\nMy own chronicle.\n\n---\n\n"
        "Chapter 7 — The Accord\n\nThey signed."
    )


async def test_the_story_names_the_last_session_it_covers(
    db, campaign, gm_user, same_task_session
):
    """A corrected old summary rebuilds the story; it is still up to date."""
    first = await _played(db, campaign, gm_user, 1, "The Ledger", "A crate.")
    second = await _played(db, campaign, gm_user, 8, "The Accord", "They signed.")

    await _update_campaign_storyline_async(str(first.id))

    storyline = await _storyline(db, campaign.id)
    assert storyline.last_updated_session_id == second.id


async def test_the_add_a_chapter_button_asks_for_an_append(
    gm_client, db, campaign, gm_user
):
    session = await _played(db, campaign, gm_user, 1, "The Ledger", "A crate.")
    with patch("app.tasks.wiki_tasks.update_campaign_storyline.delay") as queued:
        r = await gm_client.post(f"/api/campaigns/{campaign.id}/storyline/append")
    assert r.status_code == 202
    queued.assert_called_once_with(str(session.id), append=True)


# ── #401: canonical-name selection ────────────────────────────────────────────


async def test_picking_a_canonical_name_leaves_the_summary_alone(
    gm_client, db, confirmed_session, llm_configured
):
    """The issue's scenario: naming a tavern rewrote the whole recap.

    A GM had corrected the summary by hand — wrong NPC name, wrong outcome of a
    fight — and picking a name silently replaced it with a fresh generation
    that reintroduced exactly those mistakes.
    """
    corrected = "Corrected by hand: it was Bram who fell, not Edda, and they won."
    confirmed_session.summary = corrected
    confirmed_session.transcript = "A long transcript that would be re-summarised."
    await db.commit()

    r = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/canonical-names",
        json={
            "category": "settlement",
            "prompt": "the tavern we visited",
            "selected_name": "The Drowned Rat",
            "options": [],
        },
    )

    assert r.status_code == 200
    await db.refresh(confirmed_session)
    assert confirmed_session.summary == corrected


async def test_the_picked_name_is_still_recorded(
    gm_client, db, confirmed_session, llm_configured
):
    """Dropping the regeneration must not drop the feature.

    The name lands in canonical_names, which every later generation reads — so
    it applies going forward without rewriting prose already approved.
    """
    confirmed_session.transcript = "A transcript."
    await db.commit()

    r = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/canonical-names",
        json={
            "category": "settlement",
            "prompt": "the tavern we visited",
            "selected_name": "The Drowned Rat",
            "options": [],
        },
    )

    assert r.status_code == 200
    await db.refresh(confirmed_session)
    names = confirmed_session.canonical_names or []
    assert any(n.get("selected_name") == "The Drowned Rat" for n in names)


async def test_picking_a_name_does_not_touch_the_storyline_either(
    gm_client, db, campaign, confirmed_session, same_task_session, llm_configured
):
    """The compounding case, which is what made #401 worse than it looked.

    The regeneration fired the summary fan-out, which rebuilt the storyline —
    so one canonical-name pick could destroy the GM's summary *and* their
    campaign chronicle.
    """
    confirmed_session.summary = "Corrected by hand."
    confirmed_session.transcript = "A transcript."
    confirmed_session.status = SessionStatus.completed
    await db.commit()

    authored = "My own chronicle, written by hand."
    await gm_client.patch(
        f"/api/campaigns/{campaign.id}/storyline", json={"body": authored}
    )

    await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/canonical-names",
        json={
            "category": "settlement",
            "prompt": "the tavern",
            "selected_name": "The Drowned Rat",
            "options": [],
        },
    )

    storyline = await _storyline(db, campaign.id)
    await db.refresh(storyline)
    assert storyline.body == authored
    await db.refresh(confirmed_session)
    assert confirmed_session.summary == "Corrected by hand."


async def test_a_manual_edit_records_when_it_happened(gm_client, db, campaign):
    """A timestamp, not a boolean — a GM asking why updates stopped wants when."""
    before = datetime.now(timezone.utc)

    r = await gm_client.patch(
        f"/api/campaigns/{campaign.id}/storyline", json={"body": "Mine."}
    )

    assert r.status_code == 200
    stamped = datetime.fromisoformat(r.json()["manually_edited_at"])
    assert stamped >= before.replace(microsecond=0)


async def test_a_chapter_with_no_title_is_named_by_its_session_number(
    db, campaign, gm_user
):
    from app.tasks.wiki_tasks import _story_chapter

    session = await _played(db, campaign, gm_user, 3, "", "They rested.")
    session.number = 14
    assert _story_chapter(2, session).startswith("Chapter 2 — Session 14\n")
