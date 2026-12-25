"""``lore_chunk_extract`` re-chunks and retries once on a context-window rejection (#613, #614).

``chunk_transcript_for_extraction`` sizes chunks by character count, which is
only a proxy for the token count the endpoint itself enforces — a diarized
transcript's stamps and short disfluent fragments push the real count above
what that proxy assumed more often than ordinary prose would. Unlike the
highlights and beats paths (see ``test_highlights.py`` /
``test_failed_windows.py``), this one chunk was never itself windowed by
``estimate_tokens`` before being sent, so the recovery lives in the task that
makes the one call per chunk: on ``ContextWindowExceededError`` the endpoint's
own ratio is recorded, this chunk's text is re-chunked at the corrected size,
and each piece is tried once. If every re-chunked piece still fails, the task
re-raises into its existing retry/failure handling, exactly as any other
``RuntimeError`` from this call always has.

``lore_chunk_extract`` is a plain (non-async) Celery task that manages its own
event loop internally (``asyncio.run(_run())``), so — same as
``process_audio.run(...)`` in ``test_failed_windows.py``'s ``seam`` fixture —
these tests call it from a *sync* test function with a lightweight fake
``db``, never the real async ``db`` fixture: mixing a real
``asyncpg``-backed session (bound to pytest-asyncio's loop) into a second loop
``asyncio.run()`` creates internally fails with "Future attached to a
different loop".
"""

import uuid
from contextlib import asynccontextmanager

import pytest

from app.models.lore_extract_cache import LoreExtractCache
from app.providers.llm import LLMConfig
from app.services import audio_service, settings_service
from app.services.llm_service import (
    ContextWindowExceededError,
    effective_prompt_budget_tokens,
    prompt_budget_tokens,
    reset_context_ratio_cache,
)
from app.tasks.reminder_tasks import lore_chunk_extract

_ENDPOINT = "http://llm.local.lore-context-retry-test:9999"
_CAMPAIGN_ID = uuid.uuid4()


class _FakeDb:
    """Just enough of ``AsyncSession`` for ``lore_chunk_extract`` to run.

    Mirrors ``test_failed_windows.py``'s ``seam`` fixture's ``_Db``: a real
    session cannot cross into the second event loop ``lore_chunk_extract``'s
    own ``asyncio.run()`` creates, so this is a plain object instead.
    """

    def __init__(self):
        self.added: list = []

    async def scalar(self, *a, **k):
        # The only scalar query the task issues is
        # session_service.get_campaign_id — the actual session_id in the
        # SELECT is irrelevant to a fake that has no rows.
        return _CAMPAIGN_ID

    async def execute(self, *a, **k):
        return None

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        pass


@pytest.fixture
def fake_db(monkeypatch):
    db = _FakeDb()

    @asynccontextmanager
    async def _session():
        yield db

    monkeypatch.setattr("app.database.task_session", _session)

    async def _going(db, session_id):
        return False

    monkeypatch.setattr("app.tasks.reminder_tasks._lore_run_cleared", _going)
    return db


@pytest.fixture
def llm_target(monkeypatch):
    target = LLMConfig(
        endpoint_url=_ENDPOINT, api_key="", model="m", context_tokens=8192
    )

    async def _require_llm_config(db, campaign_id=None):
        return target

    monkeypatch.setattr(settings_service, "require_llm_config", _require_llm_config)
    return target


def _rejection(estimated_tokens: int, n_prompt_tokens: int):
    return ContextWindowExceededError(
        "too big",
        n_ctx=4096,
        n_prompt_tokens=n_prompt_tokens,
        estimated_tokens=estimated_tokens,
        provider="llamacpp",
    )


def _cached_extracts(fake_db) -> list[dict]:
    rows = [row for row in fake_db.added if isinstance(row, LoreExtractCache)]
    assert rows, "lore_chunk_extract must still write a cache row"
    return rows[0].extracts


def test_a_rejected_chunk_is_rechunked_and_retried_once(
    fake_db, llm_target, monkeypatch
):
    session_id = str(uuid.uuid4())
    chunk_text = "\n\n".join(f"Paragraph {i} of table talk." for i in range(200))

    calls: list[str] = []

    async def _extract(chunk, target, *, pronoun_notes=""):
        calls.append(chunk)
        if len(calls) == 1:
            raise _rejection(estimated_tokens=200, n_prompt_tokens=4000)
        return [
            {"title": f"Thing {len(calls)}", "entry_type": "concept", "description": ""}
        ]

    monkeypatch.setattr(audio_service, "extract_lore_from_chunk", _extract)

    lore_chunk_extract.run(session_id, 0, chunk_text)

    extracts = _cached_extracts(fake_db)
    assert extracts, "at least one re-chunked piece must have succeeded"
    assert len(calls) > 1, "the rejection must trigger a re-chunk, not a single call"


def test_a_rejected_chunk_whose_retry_also_fails_re_raises(
    fake_db, llm_target, monkeypatch
):
    """Exactly what happened before #614 for this exact error, preserved: a
    chunk nothing can be salvaged from goes through the task's ordinary
    retry/failure handling rather than being silently recorded as empty."""
    session_id = str(uuid.uuid4())
    chunk_text = "\n\n".join(f"Paragraph {i} of table talk." for i in range(200))

    async def _always_rejects(chunk, target, *, pronoun_notes=""):
        raise _rejection(estimated_tokens=200, n_prompt_tokens=4000)

    monkeypatch.setattr(audio_service, "extract_lore_from_chunk", _always_rejects)

    # .run() bypasses Celery's retry machinery entirely and calls the task
    # body directly, so a re-raised exception surfaces as whatever
    # self.retry() raises synchronously rather than a requeue.
    with pytest.raises(Exception):
        lore_chunk_extract.run(session_id, 0, chunk_text)

    assert not any(
        isinstance(row, LoreExtractCache) for row in fake_db.added
    ), "a chunk that never recovered must not write a cache row"


def test_the_rejection_calibrates_the_endpoint(fake_db, llm_target, monkeypatch):
    """The ratio the endpoint measured narrows the budget for the next thing
    that asks about this endpoint — with no setting touched (#613)."""
    reset_context_ratio_cache()
    session_id = str(uuid.uuid4())
    chunk_text = "\n\n".join(f"Paragraph {i} of table talk." for i in range(200))

    calls: list[str] = []

    async def _extract(chunk, target, *, pronoun_notes=""):
        calls.append(chunk)
        if len(calls) == 1:
            raise _rejection(estimated_tokens=200, n_prompt_tokens=8000)
        return []

    monkeypatch.setattr(audio_service, "extract_lore_from_chunk", _extract)

    lore_chunk_extract.run(session_id, 0, chunk_text)

    assert effective_prompt_budget_tokens(8192, _ENDPOINT) < prompt_budget_tokens(8192)
