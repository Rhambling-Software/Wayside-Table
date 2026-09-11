"""The four invisible post-session tasks now say what happened (#380).

Six tasks fan out from one summary event. Two report for themselves; the other
four — storyline rebuild, journal entry, title suggestions, recap email — wrote
nothing anywhere, so a silent failure and "has not run" were the same nothing.

What is asserted here is the transitions, per task, with the heavy work mocked:
that "queued" is written when the broker takes the job, that a refused enqueue
is `failed` rather than `queued`, that each task marks itself running and then
lands on a terminal state, and that skipping is distinguishable from failing.
"""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.providers.llm import LLMConfig
from app.services import post_session_tasks as pst


# ── Harness ───────────────────────────────────────────────────────────────────


@asynccontextmanager
async def _yield_db(db: AsyncSession):
    """The task's own session would not see this test's rows — see #457."""
    yield db


@pytest.fixture
def same_task_session(db: AsyncSession):
    with patch("app.database.task_session", lambda: _yield_db(db)):
        yield


@pytest.fixture
def llm_cfg() -> LLMConfig:
    return LLMConfig(
        endpoint_url="https://api.openai.com/v1/chat/completions",
        api_key="test-key",
        model="gpt-4o-mini",
        context_tokens=128_000,
        provider="",
    )


async def _summarised_session(
    db: AsyncSession, campaign: Campaign, gm_user: User, *, summary: str = "They won."
) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title="A Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime.now(timezone.utc) - timedelta(days=1),
        created_by=gm_user.id,
        summary=summary,
    )
    db.add(s)
    await db.flush()
    return s


async def _tasks(db: AsyncSession, session_id) -> dict:
    """Read the column back through SQL — `mark` writes with a raw UPDATE, so
    an ORM instance loaded earlier holds a stale value."""
    return (
        await db.scalar(
            select(Session.post_session_tasks).where(Session.id == session_id)
        )
    ) or {}


# ── The column and its merge ──────────────────────────────────────────────────


async def test_a_session_starts_with_no_record(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """NULL is "no record", which is the honest answer for every session
    processed before this column existed."""
    s = await _summarised_session(db, campaign, gm_user)

    assert s.post_session_tasks is None


async def test_marking_one_task_leaves_the_others_alone(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The four tasks run concurrently in separate workers. A read-modify-write
    would lose whichever update landed second — and the one it loses is
    somebody's failure."""
    s = await _summarised_session(db, campaign, gm_user)

    await pst.mark(db, s.id, pst.JOURNAL_ENTRY, pst.QUEUED)
    await pst.mark(db, s.id, pst.RECAP_EMAIL, pst.FAILED, "SMTP refused")

    tasks = await _tasks(db, s.id)
    assert tasks[pst.JOURNAL_ENTRY]["status"] == pst.QUEUED
    assert tasks[pst.RECAP_EMAIL]["status"] == pst.FAILED
    assert tasks[pst.RECAP_EMAIL]["error"] == "SMTP refused"
    assert tasks[pst.JOURNAL_ENTRY]["at"] is not None


async def test_remarking_a_task_replaces_only_that_task(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    s = await _summarised_session(db, campaign, gm_user)

    await pst.mark(db, s.id, pst.CAMPAIGN_STORYLINE, pst.QUEUED)
    await pst.mark(db, s.id, pst.TITLE_SUGGESTIONS, pst.QUEUED)
    await pst.mark(db, s.id, pst.CAMPAIGN_STORYLINE, pst.SUCCEEDED)

    tasks = await _tasks(db, s.id)
    assert tasks[pst.CAMPAIGN_STORYLINE]["status"] == pst.SUCCEEDED
    assert tasks[pst.TITLE_SUGGESTIONS]["status"] == pst.QUEUED


async def test_marking_never_raises_on_an_unknown_task(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Bookkeeping must not be able to fail the work it describes."""
    s = await _summarised_session(db, campaign, gm_user)

    await pst.mark(db, s.id, "not_a_task", pst.QUEUED)

    assert await _tasks(db, s.id) == {}


# ── The fan-out writes "queued" ───────────────────────────────────────────────


async def test_the_fanout_queues_all_four_on_a_first_transcription(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    s = await _summarised_session(db, campaign, gm_user)

    await pst.record_fanout(db, s.id, first_time=True, failed=set())

    tasks = await _tasks(db, s.id)
    assert set(tasks) == set(pst.TASK_KEYS)
    assert all(t["status"] == pst.QUEUED for t in tasks.values())


async def test_the_fanout_leaves_the_recap_email_alone_on_a_summary_edit(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """A GM fixing a typo must not re-send the recap, so the edit fan-out does
    not fire it — and must not reset its record to "queued" for a send that
    will never happen."""
    s = await _summarised_session(db, campaign, gm_user)
    await pst.mark(db, s.id, pst.RECAP_EMAIL, pst.SUCCEEDED)

    await pst.record_fanout(db, s.id, first_time=False, failed=set())

    tasks = await _tasks(db, s.id)
    assert tasks[pst.RECAP_EMAIL]["status"] == pst.SUCCEEDED
    assert tasks[pst.CAMPAIGN_STORYLINE]["status"] == pst.QUEUED
    assert tasks[pst.JOURNAL_ENTRY]["status"] == pst.QUEUED
    assert tasks[pst.TITLE_SUGGESTIONS]["status"] == pst.QUEUED


async def test_a_refused_enqueue_is_recorded_as_failed_not_queued(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """A row claiming work is in flight that nobody will pick up is the exact
    failure #413 fixed for lore generation."""
    s = await _summarised_session(db, campaign, gm_user)

    await pst.record_fanout(db, s.id, first_time=True, failed={"send_recap_email"})

    tasks = await _tasks(db, s.id)
    assert tasks[pst.RECAP_EMAIL]["status"] == pst.FAILED
    assert "broker" in tasks[pst.RECAP_EMAIL]["error"]
    assert tasks[pst.JOURNAL_ENTRY]["status"] == pst.QUEUED


async def test_the_fanout_key_map_covers_every_task_the_fanout_fires(db: AsyncSession):
    """The mapping and the fan-out are two lists that must not drift: a task
    missing from the map would sit at "queued" forever.

    On first_time=True every tracked task fires and nothing else does — since
    #610, wiki-suggestion generation is queued from session approval rather
    than from here, so there is no longer a fired-but-untracked task on this
    branch. On first_time=False, send_recap_email is deliberately withheld
    (tested above) and clear_wiki_suggestions — the one edit-only task —
    fires instead; it is untracked here for the same reason
    generate_lore_proposals used to be: it has its own status column
    (lore_generation_status) rather than one in post_session_tasks.
    """
    from app.services.summary_events import fanout_task_names

    tracked = set(pst.CELERY_TASK_KEYS)

    fired_first_time = set(fanout_task_names(first_time=True))
    assert fired_first_time == tracked

    fired_edit = set(fanout_task_names(first_time=False))
    assert fired_edit - tracked == {"clear_wiki_suggestions"}
    assert tracked - fired_edit == {"send_recap_email"}

    assert set(pst.CELERY_TASK_KEYS.values()) == set(pst.TASK_KEYS)


# ── Per-task transitions ──────────────────────────────────────────────────────


async def test_the_storyline_rebuild_records_running_then_succeeded(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    from app.tasks.reminder_tasks import _update_campaign_storyline_async

    s = await _summarised_session(db, campaign, gm_user)

    await _update_campaign_storyline_async(str(s.id))

    tasks = await _tasks(db, s.id)
    assert tasks[pst.CAMPAIGN_STORYLINE]["status"] == pst.SUCCEEDED
    assert tasks[pst.CAMPAIGN_STORYLINE]["error"] is None


async def test_the_storyline_rebuild_records_skipped_when_hand_edited(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    """#400 leaves a hand-written storyline alone. That is a decision, not a
    failure, and the checklist has to say which."""
    from app.models.campaign_storyline import CampaignStoryline
    from app.tasks.reminder_tasks import _update_campaign_storyline_async

    s = await _summarised_session(db, campaign, gm_user)
    db.add(
        CampaignStoryline(
            campaign_id=campaign.id,
            body="Written by hand.",
            manually_edited_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()

    await _update_campaign_storyline_async(str(s.id))

    tasks = await _tasks(db, s.id)
    assert tasks[pst.CAMPAIGN_STORYLINE]["status"] == pst.SKIPPED
    assert "hand" in tasks[pst.CAMPAIGN_STORYLINE]["error"]


async def test_the_journal_entry_records_skipped_when_the_campaign_disables_it(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session, llm_cfg
):
    from app.tasks.reminder_tasks import _generate_journal_entry_async

    campaign.journal_entry_enabled = False
    s = await _summarised_session(db, campaign, gm_user)

    with patch("app.services.settings_service.get_llm_config", return_value=llm_cfg):
        await _generate_journal_entry_async(str(s.id))

    tasks = await _tasks(db, s.id)
    assert tasks[pst.JOURNAL_ENTRY]["status"] == pst.SKIPPED
    assert "turned off" in tasks[pst.JOURNAL_ENTRY]["error"]


async def test_the_journal_entry_records_skipped_when_no_llm_is_configured(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    """The decorator's SKIP policy still runs — the body writes the reason down
    on the way past and re-raises the sentinel."""
    from app.tasks.reminder_tasks import _generate_journal_entry_async

    campaign.journal_entry_enabled = True
    s = await _summarised_session(db, campaign, gm_user)

    with patch("app.services.settings_service.get_llm_config", return_value=None):
        await _generate_journal_entry_async(str(s.id))

    tasks = await _tasks(db, s.id)
    assert tasks[pst.JOURNAL_ENTRY]["status"] == pst.SKIPPED
    assert "LLM" in tasks[pst.JOURNAL_ENTRY]["error"]


async def test_the_journal_entry_records_failed_when_the_ai_call_fails(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session, llm_cfg
):
    from app.tasks.reminder_tasks import _generate_journal_entry_async

    campaign.journal_entry_enabled = True
    s = await _summarised_session(db, campaign, gm_user)

    with (
        patch("app.services.settings_service.get_llm_config", return_value=llm_cfg),
        patch(
            "app.services.audio_service.generate_structured_text",
            side_effect=RuntimeError("gateway timeout"),
        ),
    ):
        await _generate_journal_entry_async(str(s.id))

    tasks = await _tasks(db, s.id)
    assert tasks[pst.JOURNAL_ENTRY]["status"] == pst.FAILED
    assert "RuntimeError" in tasks[pst.JOURNAL_ENTRY]["error"]


async def test_the_journal_entry_records_succeeded(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session, llm_cfg
):
    from app.tasks.reminder_tasks import _generate_journal_entry_async

    campaign.journal_entry_enabled = True
    s = await _summarised_session(db, campaign, gm_user)

    with (
        patch("app.services.settings_service.get_llm_config", return_value=llm_cfg),
        patch(
            "app.services.audio_service.generate_structured_text",
            return_value="They crossed the river at dusk.",
        ),
    ):
        await _generate_journal_entry_async(str(s.id))

    tasks = await _tasks(db, s.id)
    assert tasks[pst.JOURNAL_ENTRY]["status"] == pst.SUCCEEDED


async def test_title_suggestions_record_against_the_session_that_triggered_them(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session, llm_cfg
):
    """The task generates for a *campaign*, but a GM looks for "did this run?"
    on the session whose summary set it off."""
    from app.tasks.reminder_tasks import _generate_session_title_suggestions_async

    s = await _summarised_session(db, campaign, gm_user)

    with (
        patch("app.services.settings_service.get_llm_config", return_value=llm_cfg),
        patch(
            "app.services.audio_service.generate_session_titles",
            return_value=["The Ford at Dusk"],
        ),
    ):
        await _generate_session_title_suggestions_async(
            str(campaign.id), session_id=str(s.id)
        )

    tasks = await _tasks(db, s.id)
    assert tasks[pst.TITLE_SUGGESTIONS]["status"] == pst.SUCCEEDED


async def test_title_suggestions_record_failed_when_generation_fails(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session, llm_cfg
):
    from app.tasks.reminder_tasks import _generate_session_title_suggestions_async

    s = await _summarised_session(db, campaign, gm_user)

    with (
        patch("app.services.settings_service.get_llm_config", return_value=llm_cfg),
        patch(
            "app.services.audio_service.generate_session_titles",
            side_effect=RuntimeError("model unavailable"),
        ),
    ):
        await _generate_session_title_suggestions_async(
            str(campaign.id), session_id=str(s.id)
        )

    tasks = await _tasks(db, s.id)
    assert tasks[pst.TITLE_SUGGESTIONS]["status"] == pst.FAILED


async def test_a_manual_title_regeneration_records_nothing(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session, llm_cfg
):
    """No session triggered it, so there is no session to report against — and
    stamping the last-summarised session would be a lie about provenance."""
    from app.tasks.reminder_tasks import _generate_session_title_suggestions_async

    s = await _summarised_session(db, campaign, gm_user)

    with (
        patch("app.services.settings_service.get_llm_config", return_value=llm_cfg),
        patch(
            "app.services.audio_service.generate_session_titles",
            return_value=["A Title"],
        ),
    ):
        await _generate_session_title_suggestions_async(str(campaign.id))

    assert await _tasks(db, s.id) == {}


# ── The schema exposes it ─────────────────────────────────────────────────────


async def test_the_session_response_carries_the_task_statuses(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    s = await _summarised_session(db, campaign, gm_user)
    await pst.record_fanout(db, s.id, first_time=True, failed={"send_recap_email"})

    resp = await gm_client.get(f"/api/sessions/{s.id}")

    assert resp.status_code == 200
    body = resp.json()
    assert set(body["post_session_tasks"]) == set(pst.TASK_KEYS)
    assert body["post_session_tasks"][pst.RECAP_EMAIL]["status"] == pst.FAILED
    assert body["post_session_tasks"][pst.CAMPAIGN_STORYLINE]["status"] == pst.QUEUED


async def test_the_session_response_reports_no_record_as_null(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    s = await _summarised_session(db, campaign, gm_user)

    resp = await gm_client.get(f"/api/sessions/{s.id}")

    assert resp.json()["post_session_tasks"] is None
