"""Terminal-state guarantees for the multi-pass lore pipeline (#287).

Each phase sets ``lore_generation_status`` to ``extracting`` or ``matching``
before doing work. Nothing used to clear it when a task ran out of retries:
Celery raised MaxRetriesExceededError, the task died, and the session sat
"generating…" forever with no error and no way to tell it had stopped.

Two rules are under test:

1. a permanently-failed task always leaves a *terminal* status, and
2. a permanent condition (no LLM configured) fails immediately rather than
   burning three backoffs first — an unconfigured endpoint will still be
   unconfigured in two minutes.
"""

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import (
    LoreGenerationStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.providers.errors import ProviderError
from app.services.settings_service import LlmNotConfiguredError
from unittest.mock import patch

from app.tasks.wiki_tasks import (
    LoreGenerationTask,
    _mark_lore_generation_failed_async,
    _retry_unless_permanent,
)


# `same_task_session` (patches `app.database.task_session`) is shared via
# conftest.py — see #457.


# ── _retry_unless_permanent ───────────────────────────────────────────────────


def _fake_task():
    """A stand-in for a bound Celery task, recording whether retry was called."""
    calls = []

    def retry(**kwargs):
        calls.append(kwargs)
        return RuntimeError("retry-sentinel")

    return SimpleNamespace(
        retry=retry,
        default_retry_delay=30,
        request=SimpleNamespace(retries=0),
        calls=calls,
    )


def test_transient_errors_are_retried():
    task = _fake_task()
    with pytest.raises(RuntimeError, match="retry-sentinel"):
        _retry_unless_permanent(task, ConnectionError("endpoint unreachable"))
    assert len(task.calls) == 1, "a transport failure should be retried"


def test_unconfigured_llm_is_not_retried():
    """The regression: retrying a permanent condition just delays the failure."""
    task = _fake_task()
    original = LlmNotConfiguredError("LLM endpoint not configured.")
    with pytest.raises(LlmNotConfiguredError) as caught:
        _retry_unless_permanent(task, original)

    assert caught.value is original, "must propagate unchanged, reaching on_failure"
    assert task.calls == [], "must not consume a retry"


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422])
def test_a_refusal_the_service_would_repeat_is_not_retried(status):
    """A rejected key was tried twice more, minutes apart, before anyone heard (#1670)."""
    task = _fake_task()
    refused = ProviderError("no", provider="openai", status_code=status)
    with pytest.raises(ProviderError) as caught:
        _retry_unless_permanent(task, refused)
    assert caught.value is refused
    assert task.calls == []


@pytest.mark.parametrize("status", [408, 429, 500, 503, None])
def test_a_service_that_may_answer_later_is_asked_again(status):
    task = _fake_task()
    with pytest.raises(RuntimeError, match="retry-sentinel"):
        _retry_unless_permanent(
            task, ProviderError("no", provider="openai", status_code=status)
        )
    assert len(task.calls) == 1


def test_backoff_grows_with_retry_count():
    task = _fake_task()
    task.request.retries = 2
    with pytest.raises(RuntimeError):
        _retry_unless_permanent(task, ConnectionError("boom"))
    assert task.calls[0]["countdown"] == 30 * 4


def test_a_retry_exception_is_not_retried_a_second_time():
    """The regression at the heart of #609.

    ``lore_consolidate_proposals`` raises ``self.retry()`` itself (waiting on
    match tasks), which raises ``celery.exceptions.Retry`` — an ``Exception``
    subclass. That lands in the same ``except Exception`` block that calls
    this helper for the other three lore tasks, so without this check,
    calling ``task.retry()`` here published a *second* retry message with the
    same countdown as the first: two deliveries of the same retry running
    concurrently, each writing the wiki suggestions once.
    """
    from celery.exceptions import Retry as CeleryRetry

    task = _fake_task()
    original = CeleryRetry("waiting for match tasks")
    with pytest.raises(CeleryRetry) as caught:
        _retry_unless_permanent(task, original)

    assert caught.value is original, "must propagate unchanged, not be retried again"
    assert task.calls == [], "must not consume a second retry"


# ── _mark_lore_generation_failed ──────────────────────────────────────────────


async def _session_in(
    db: AsyncSession, campaign: Campaign, gm_user: User, status: LoreGenerationStatus
) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title="Lore Pipeline Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        transcript="Some transcript.",
        lore_generation_status=status,
    )
    db.add(s)
    await db.flush()
    await db.commit()
    return s


@pytest.mark.parametrize(
    "stuck", [LoreGenerationStatus.extracting, LoreGenerationStatus.matching]
)
async def test_mid_flight_status_is_moved_to_failed(
    db: AsyncSession, campaign: Campaign, gm_user: User, stuck, same_task_session
):
    s = await _session_in(db, campaign, gm_user, stuck)

    await _mark_lore_generation_failed_async(
        str(s.id), "Lore generation failed: ConnectionError"
    )

    await db.refresh(s)
    assert s.lore_generation_status == LoreGenerationStatus.failed
    assert "ConnectionError" in (s.lore_generation_error or "")


async def test_does_not_clobber_a_completed_run(
    db: AsyncSession, campaign: Campaign, gm_user: User, same_task_session
):
    """A late-failing straggler must not overwrite a pipeline that succeeded.

    The phases fan out, so a slow match task can fail after consolidate has
    already written `ready`. Marking that session failed would be a lie.
    """
    s = await _session_in(db, campaign, gm_user, LoreGenerationStatus.ready)

    await _mark_lore_generation_failed_async(
        str(s.id), "Lore generation failed: ConnectionError"
    )

    await db.refresh(s)
    assert s.lore_generation_status == LoreGenerationStatus.ready
    assert s.lore_generation_error is None


async def test_unknown_session_is_a_no_op(same_task_session):
    """Never raise from a failure handler — it would mask the original error."""
    await _mark_lore_generation_failed_async(str(uuid.uuid4()), "whatever")


async def test_malformed_session_id_is_a_no_op():
    await _mark_lore_generation_failed_async("not-a-uuid", "whatever")


# ── LoreGenerationTask.on_failure ─────────────────────────────────────────────


# on_failure's own job is finding the session id and delegating; the database
# effect is covered above against the async core. Splitting it this way keeps
# these tests out of the sync asyncio.run boundary, which cannot run inside
# pytest's event loop (it works fine in a Celery worker, which has no loop).


def _on_failure(task_name, args, kwargs):
    """Invoke on_failure with the marker patched, returning its call args."""
    task = LoreGenerationTask()
    task.name = task_name
    with patch("app.tasks.wiki_tasks._mark_lore_generation_failed") as marker:
        task.on_failure(ConnectionError("gone"), "task-id", args, kwargs, None)
    return marker


def test_on_failure_takes_the_session_id_from_the_first_positional_arg():
    """Every task using this base takes session_id first — lore_chunk_extract
    also receives a chunk index and body after it."""
    sid = str(uuid.uuid4())
    marker = _on_failure(
        "app.tasks.reminder_tasks.lore_chunk_extract", (sid, 0, "chunk text"), {}
    )
    marker.assert_called_once()
    assert marker.call_args.args[0] == sid
    assert "ConnectionError" in marker.call_args.args[1]


def test_on_failure_falls_back_to_kwargs():
    sid = str(uuid.uuid4())
    marker = _on_failure(
        "app.tasks.reminder_tasks.lore_match_category", (), {"session_id": sid}
    )
    marker.assert_called_once()
    assert marker.call_args.args[0] == sid


def test_on_failure_without_a_session_id_is_a_no_op():
    marker = _on_failure("app.tasks.reminder_tasks.lore_chunk_extract", (), {})
    marker.assert_not_called()


# ── The four pipeline tasks are actually wired to the base ────────────────────


def test_all_multipass_tasks_use_the_failure_base():
    """A phase added later without this base would reintroduce the stuck state."""
    from app.tasks import wiki_tasks as rt

    for name in (
        "lore_chunk_extract",
        "lore_deduplicate_extracts",
        "lore_match_category",
        "lore_consolidate_proposals",
    ):
        assert isinstance(getattr(rt, name), LoreGenerationTask), name


async def test_a_failed_dedup_call_is_logged_and_merges_by_title(caplog):
    from app.services import lore_writer

    extracts = [{"title": "Bram"}, {"title": "bram"}]
    with (
        patch.object(
            lore_writer,
            "generate_structured_text",
            side_effect=ProviderError("down", provider="llamacpp"),
        ),
        caplog.at_level("WARNING"),
    ):
        result = await lore_writer.deduplicate_extracts(extracts, SimpleNamespace())

    assert result == [{"title": "Bram"}]
    assert "merging by title only" in caplog.text
