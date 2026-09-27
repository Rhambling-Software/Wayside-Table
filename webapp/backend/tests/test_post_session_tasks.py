"""The four invisible post-session tasks now say what happened (#380).

Six tasks fan out from one summary event. Two report for themselves; the other
four — storyline rebuild, journal entry, title suggestions, recap email — wrote
nothing anywhere, so a silent failure and "has not run" were the same nothing.

What is asserted here is the transitions, per task, with the heavy work mocked:
that "queued" is written when the broker takes the job, that a refused enqueue
is `failed` rather than `queued`, that each task marks itself running and then
lands on a terminal state, and that skipping is distinguishable from failing.
"""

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
#
# `same_task_session` (patches `app.database.task_session`) is shared via
# conftest.py — see #457.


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


async def test_a_count_is_recorded_only_when_there_is_one(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The recap email says how many it reached ("To four people", SESS-4);
    every other task's entry keeps the three keys it always had."""
    s = await _summarised_session(db, campaign, gm_user)

    await pst.mark(db, s.id, pst.RECAP_EMAIL, pst.SUCCEEDED, sent=4)
    await pst.mark(db, s.id, pst.CAMPAIGN_STORYLINE, pst.SUCCEEDED)

    tasks = await _tasks(db, s.id)
    assert tasks[pst.RECAP_EMAIL]["sent"] == 4
    assert set(tasks[pst.CAMPAIGN_STORYLINE]) == {"status", "error", "at"}


async def test_marking_never_raises_on_an_unknown_task(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Bookkeeping must not be able to fail the work it describes."""
    s = await _summarised_session(db, campaign, gm_user)

    await pst.mark(db, s.id, "not_a_task", pst.QUEUED)

    assert await _tasks(db, s.id) == {}


# ── The fan-out writes "queued" ───────────────────────────────────────────────


async def test_the_fanout_queues_the_always_tasks_on_a_first_transcription(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Two: the journal entry is not queued any more (D98), and the recap
    email is no longer part of this fan-out at all (D162) — it fires from
    approval instead, so it is absent here rather than "queued"."""
    s = await _summarised_session(db, campaign, gm_user)

    await pst.record_fanout(db, s.id, first_time=True, failed=set())

    tasks = await _tasks(db, s.id)
    assert set(tasks) == {pst.CAMPAIGN_STORYLINE, pst.TITLE_SUGGESTIONS}
    assert all(t["status"] == pst.QUEUED for t in tasks.values())


async def test_the_fanout_never_touches_the_recap_email_key(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """D162: the recap fires from approval, never from this fan-out, on
    either branch — so whatever the approval flow already wrote there is
    exactly what a fan-out call, first-time or edit, leaves behind."""
    s = await _summarised_session(db, campaign, gm_user)
    await pst.mark(db, s.id, pst.RECAP_EMAIL, pst.SUCCEEDED)

    await pst.record_fanout(db, s.id, first_time=True, failed=set())
    await pst.record_fanout(db, s.id, first_time=False, failed=set())

    tasks = await _tasks(db, s.id)
    assert tasks[pst.RECAP_EMAIL]["status"] == pst.SUCCEEDED
    assert tasks[pst.CAMPAIGN_STORYLINE]["status"] == pst.QUEUED
    assert pst.JOURNAL_ENTRY not in tasks
    assert tasks[pst.TITLE_SUGGESTIONS]["status"] == pst.QUEUED


async def test_a_refused_enqueue_is_recorded_as_failed_not_queued(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """A row claiming work is in flight that nobody will pick up is the exact
    failure #413 fixed for lore generation."""
    s = await _summarised_session(db, campaign, gm_user)

    await pst.record_fanout(
        db, s.id, first_time=True, failed={"generate_session_title_suggestions"}
    )

    tasks = await _tasks(db, s.id)
    assert tasks[pst.TITLE_SUGGESTIONS]["status"] == pst.FAILED
    assert "broker" in tasks[pst.TITLE_SUGGESTIONS]["error"]
    assert tasks[pst.CAMPAIGN_STORYLINE]["status"] == pst.QUEUED


async def test_the_fanout_key_map_covers_every_task_the_fanout_fires(db: AsyncSession):
    """The mapping and the fan-out are two lists that must not drift: a task
    missing from the map would sit at "queued" forever.

    On first_time=True every tracked task fires and nothing else does — since
    #610, wiki-suggestion generation is queued from session approval rather
    than from here, and since D162 so is the recap email, so there is no
    longer a fired-but-untracked task on this branch. On first_time=False,
    clear_wiki_suggestions — the one edit-only task — fires instead; it is
    untracked here for the same reason generate_lore_proposals used to be: it
    has its own status column (lore_generation_status) rather than one in
    post_session_tasks.
    """
    from app.services.summary_events import fanout_task_names

    tracked = set(pst.CELERY_TASK_KEYS)

    fired_first_time = set(fanout_task_names(first_time=True))
    assert fired_first_time == tracked

    fired_edit = set(fanout_task_names(first_time=False))
    assert fired_edit - tracked == {"clear_wiki_suggestions"}
    assert tracked - fired_edit == set()

    # Every key but the journal entry's and the recap's: the journal stays a
    # known key only so old sessions' records still read (D98), and the
    # recap is written by its own task's bookkeeping rather than by this
    # fan-out (D162).
    assert set(pst.CELERY_TASK_KEYS.values()) == set(pst.TASK_KEYS) - {
        pst.JOURNAL_ENTRY,
        pst.RECAP_EMAIL,
    }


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


# ── The journal entry, retired (D98) ─────────────────────────────────────────


async def test_a_queued_journal_entry_does_nothing_and_records_nothing(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    """A message already on the broker when the upgrade lands must not crash,
    write a note, or claim a status: the task is a no-op."""
    from app.models.session_note import SessionNote
    from app.tasks.reminder_tasks import (
        backfill_journal_entries,
        generate_journal_entry,
    )

    campaign.journal_entry_enabled = True
    s = await _summarised_session(db, campaign, gm_user)

    generate_journal_entry.run(str(s.id))
    backfill_journal_entries.run()

    assert await _tasks(db, s.id) == {}
    assert (
        await db.scalar(select(SessionNote).where(SessionNote.session_id == s.id))
    ) is None


async def test_an_old_journal_entry_status_is_still_read_as_it_was(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Sessions summarised before D98 keep what they recorded."""
    s = await _summarised_session(db, campaign, gm_user)
    await pst.mark(db, s.id, pst.JOURNAL_ENTRY, pst.SUCCEEDED)

    await pst.record_fanout(db, s.id, first_time=False, failed=set())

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
    await pst.record_fanout(
        db, s.id, first_time=True, failed={"generate_session_title_suggestions"}
    )

    resp = await gm_client.get(f"/api/sessions/{s.id}")

    assert resp.status_code == 200
    body = resp.json()
    # Two: the journal entry is not queued any more (D98), and the recap
    # email is not part of this fan-out (D162) — it has no record until a GM
    # approves the summary.
    assert set(body["post_session_tasks"]) == {
        pst.CAMPAIGN_STORYLINE,
        pst.TITLE_SUGGESTIONS,
    }
    assert body["post_session_tasks"][pst.TITLE_SUGGESTIONS]["status"] == pst.FAILED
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


# ── The recap email's pre-approval forecast (D162, #871) ───────────────────────


async def test_recap_forecast_says_the_campaign_has_recaps_turned_off(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    """The ``campaign`` fixture defaults to ``recap_email_enabled=False`` —
    the checklist's "Recap email" row must say so before the GM ever
    approves, not read as if nothing were known."""
    s = await _summarised_session(db, campaign, gm_user)

    resp = await gm_client.get(f"/api/sessions/{s.id}")

    forecast = resp.json()["recap_email_forecast"]
    assert forecast["skip_reason"] == "Recap emails are turned off for this campaign."
    assert forecast["recipient_count"] is None


async def test_recap_forecast_says_who_it_would_reach(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    from app.models.session_attendance import SessionAttendance

    campaign.recap_email_enabled = True
    gm_user.recap_email_opt_in = True
    s = await _summarised_session(db, campaign, gm_user)
    db.add(SessionAttendance(session_id=s.id, user_id=gm_user.id, attended=True))
    await db.commit()

    resp = await gm_client.get(f"/api/sessions/{s.id}")

    forecast = resp.json()["recap_email_forecast"]
    assert forecast["skip_reason"] is None
    assert forecast["recipient_count"] == 1


async def test_recap_forecast_says_nobody_has_opted_in(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    """Recaps on, but nobody at the table wants one: still a truthful
    "Skipped", not a false "on approval" promise."""
    campaign.recap_email_enabled = True
    s = await _summarised_session(db, campaign, gm_user)

    resp = await gm_client.get(f"/api/sessions/{s.id}")

    forecast = resp.json()["recap_email_forecast"]
    assert forecast["skip_reason"] == (
        "Nobody on the attendance list has opted in to recap emails."
    )
    assert forecast["recipient_count"] is None


async def test_recap_forecast_goes_away_once_there_is_a_real_record(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    """Once approval has queued the real task, its record is the truth and
    the guess is not drawn beside it."""
    s = await _summarised_session(db, campaign, gm_user)
    await pst.mark(db, s.id, pst.RECAP_EMAIL, pst.QUEUED)

    resp = await gm_client.get(f"/api/sessions/{s.id}")

    assert resp.json()["recap_email_forecast"] is None
    assert resp.json()["post_session_tasks"][pst.RECAP_EMAIL]["status"] == pst.QUEUED


async def test_recap_forecast_is_null_for_a_player(
    player_client: AsyncClient,
    db: AsyncSession,
    gm_user: User,
    campaign_with_player: Campaign,
):
    """SESS-4's checklist is the GM's tab (D28); a player never reads Review
    at all, so the forecast — which would name who else is on the list —
    stays GM-only like the rest of that section."""
    s = await _summarised_session(db, campaign_with_player, gm_user)

    resp = await player_client.get(f"/api/sessions/{s.id}")

    assert resp.status_code == 200
    assert resp.json()["recap_email_forecast"] is None
