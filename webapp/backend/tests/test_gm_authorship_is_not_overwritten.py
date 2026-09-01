"""Generated content never silently replaces what a GM wrote (#400, #401).

Two separate paths, one principle. The storyline was rebuilt from raw session
summaries on every transcription in the campaign, and picking a canonical name
re-summarised the session from scratch. Both committed straight over prose a GM
had written, both without asking, and neither keeps history — so the GM's work
was not merely overwritten, it was unrecoverable.

The two compound: a canonical-name pick regenerated the summary *and* fired the
fan-out that rebuilt the storyline, so one click could destroy both.
"""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign_storyline import CampaignStoryline
from app.models.session import SessionStatus
from app.tasks.reminder_tasks import _update_campaign_storyline_async


@asynccontextmanager
async def _same_task_session(db: AsyncSession):
    """Yield the test's own `db` in place of the task's real `task_session()`.

    The `db` fixture never really commits, so the separate connection the task
    would open cannot see fixture rows — the task would find no sessions and
    return early, and every "the storyline was not overwritten" assertion here
    would pass without the guard existing. Same pattern as
    test_lore_generation_failure.py.
    """
    yield db


@pytest.fixture
def same_task_session(db: AsyncSession):
    with patch("app.database.task_session", lambda: _same_task_session(db)):
        yield


_LLM_CFG = SimpleNamespace(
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
            "app.services.audio_service.summarise",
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
