"""What a GM is told when an AI request fails, what an admin can read, and what
is tried again (#1820)."""

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from celery.exceptions import Retry
from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.models.generation_result import GenerationResult
from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_entry_draft import LoreDraftStatus
from app.providers.errors import ProviderError, ProviderRateLimitError
from app.services import ai_failure, draft_service, generation_service
from app.services.llm_service import ReplyCutShort
from app.tasks import wiki_tasks

SECRET = "https://llm.internal:8443 rejected key sk-ab***yz for org 'dana-home'"


async def _logged(db):
    return (
        await db.scalars(select(AuditLog).where(AuditLog.event == ai_failure.EVENT))
    ).all()


@pytest.mark.parametrize(
    ("exc", "shown", "passing"),
    [
        (ProviderError(SECRET, status_code=401), ai_failure.REFUSED, False),
        (ProviderError(SECRET, status_code=413), ai_failure.TOO_LONG, False),
        (ProviderError(SECRET, status_code=429), ai_failure.BUSY, True),
        (ProviderRateLimitError(SECRET), ai_failure.BUSY, True),
        (ProviderError(SECRET, status_code=503), ai_failure.DOWN, True),
        (ProviderError(SECRET, status_code=501), ai_failure.DOWN, False),
        (httpx.ConnectError(SECRET), ai_failure.DOWN, True),
        (httpx.ReadTimeout(SECRET), ai_failure.SLOW, False),
        (KeyError(SECRET), ai_failure.OTHER, False),
        (UnicodeError(SECRET), ai_failure.OTHER, False),
        (ReplyCutShort(), str(ReplyCutShort()), False),
        (RuntimeError("The AI returned nothing."), "The AI returned nothing.", False),
    ],
)
def test_the_words_never_carry_the_providers_text(exc, shown, passing):
    assert ai_failure.words(exc) == shown
    assert "sk-ab" not in ai_failure.words(exc)
    assert ai_failure.is_passing(exc) is passing


async def test_a_failed_tool_tells_the_gm_what_to_do_and_the_admin_why(
    gm_client, campaign, db, llm_is_set
):
    with patch.object(
        generation_service,
        "run_tool",
        AsyncMock(side_effect=ProviderError(SECRET, status_code=401)),
    ):
        response = await gm_client.post(
            f"/api/campaigns/{campaign.id}/workbench/random_table/generate",
            json={"prompt": "Harbour rumors", "die_size": 6},
        )
    assert response.status_code in (200, 201, 202), response.text
    assert "sk-ab" not in response.text

    row = await db.scalar(select(GenerationResult))
    if row.status == "pending":  # a tool that runs on the worker
        with patch.object(
            generation_service,
            "run_tool",
            AsyncMock(side_effect=ProviderError(SECRET, status_code=401)),
        ):
            await wiki_tasks.run_workbench_generation_core(db, row.id)
        await db.refresh(row)
    assert (row.status, row.error) == ("failed", ai_failure.REFUSED)

    (entry,) = await _logged(db)
    assert entry.campaign_id == campaign.id
    assert entry.context["error"] == SECRET and entry.context["status"] == 401
    assert "sk-ab" not in entry.description


async def test_our_own_sentence_is_not_logged_twice(db):
    shown = await ai_failure.record(db, RuntimeError("Nothing usable."), doing="x")
    assert shown == "Nothing usable."
    assert await _logged(db) == []


# ── Trying again ─────────────────────────────────────────────────────────────


async def _page(db, campaign):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Harrow",
        body="A harbour captain.",
    )
    db.add(entry)
    await db.flush()
    return entry


async def test_a_draft_waits_while_the_service_is_busy_then_says_so(
    campaign, gm_user, db, llm_is_set
):
    entry = await _page(db, campaign)
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_rephrase_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )
    draft_id = draft.id
    busy = AsyncMock(side_effect=ProviderError(SECRET, status_code=503))
    rolled_back = AsyncMock()
    with patch("app.services.lore_writer.rephrase_lore_entry_body", busy):
        with patch.object(db, "rollback", rolled_back), pytest.raises(ProviderError):
            await wiki_tasks.run_lore_entry_draft_generation(
                db, draft_id, may_retry=True
            )
        assert draft.status == LoreDraftStatus.generating
        await wiki_tasks.run_lore_entry_draft_generation(db, draft_id)
    assert (draft.status, draft.last_error) == (
        LoreDraftStatus.failed,
        ai_failure.DOWN,
    )


@pytest.mark.parametrize("status", [503, 401])
async def test_a_summary_is_tried_again_only_when_it_may_work(
    campaign, db, llm_is_set, same_task_session, status
):
    entry = await _page(db, campaign)
    model = AsyncMock(side_effect=ProviderError(SECRET, status_code=status))
    run = wiki_tasks._generate_lore_entry_summary_async
    with patch("app.services.llm_service.generate_structured_text", model):
        await run(str(entry.id))  # the last try: logged, as before
        if status == 503:
            with pytest.raises(ProviderError):
                await run(str(entry.id), may_retry=True)
        else:
            await run(str(entry.id), may_retry=True)


def test_the_task_waits_longer_each_time():
    task = MagicMock(max_retries=2, default_retry_delay=30)
    task.request.retries = 1
    task.retry.return_value = Retry()
    assert wiki_tasks._tries_left(task)
    with pytest.raises(Retry):
        wiki_tasks._retry_if_passing(task, ProviderError("x", status_code=503))
    assert task.retry.call_args.kwargs["countdown"] == 60
    task.request.retries = 2
    assert not wiki_tasks._tries_left(task)
    with pytest.raises(KeyError):
        wiki_tasks._retry_if_passing(task, KeyError("x"))


# ── Nothing is queued without a model ────────────────────────────────────────


async def test_title_ideas_say_there_is_no_model(gm_client, campaign):
    with patch("app.tasks.wiki_tasks.generate_session_title_suggestions") as task:
        response = await gm_client.post(
            f"/api/campaigns/{campaign.id}/session-title-suggestions/generate"
        )
    assert response.status_code == 503
    assert "Admin → AI models" in response.json()["detail"]
    task.delay.assert_not_called()
