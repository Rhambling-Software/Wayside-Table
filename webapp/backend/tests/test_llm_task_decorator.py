"""Tests for the ``@task_body`` / ``@llm_task`` decorators (#294).

These pin the behaviour absorbed out of ``reminder_tasks.py``'s duplicated
preamble: uuid parsing, optional row loading, and (for ``llm_task``) the
deferred LLM-config resolver and its per-policy handling of "not configured".

No real database is used — ``app.database.task_session`` is patched with a
stub async context manager yielding a fake session object, following the
``_same_task_session`` pattern in ``test_session_title_suggestions.py``.
"""

import logging
import uuid
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

import pytest

from app.services.settings_service import LlmNotConfiguredError
from app.tasks.llm_task import LlmPolicy, llm_task, task_body


@asynccontextmanager
async def _stub_task_session(db):
    """Stand-in for ``app.database.task_session`` yielding a fake session."""
    yield db


class _FakeDb:
    """Minimal stand-in for an AsyncSession — only ``.get`` is exercised here."""

    def __init__(self, get_result=None):
        self.get_result = get_result
        self.get_calls: list[tuple] = []

    async def get(self, model, id_):
        self.get_calls.append((model, id_))
        return self.get_result

    async def scalar(self, *a, **k):
        return None


class _Widget:
    """Placeholder ``loads=`` target — never actually queried, just recorded."""


# ── task_body ─────────────────────────────────────────────────────────────────


async def test_invalid_uuid_body_never_runs_and_logs_error(caplog):
    @task_body(task_name="do_thing", subject="widget")
    async def _body(db, obj):
        pytest.fail("body must not run for an invalid id")

    with caplog.at_level(logging.DEBUG, logger=__name__):
        await _body("not-a-uuid")

    assert any(
        r.levelno == logging.ERROR
        and r.getMessage() == "do_thing: invalid widget_id not-a-uuid"
        for r in caplog.records
    )


async def test_loads_returning_none_skips_body_and_warns(caplog):
    @task_body(task_name="do_thing", subject="widget", loads=_Widget)
    async def _body(db, obj):
        pytest.fail("body must not run when the row is missing")

    fake_db = _FakeDb(get_result=None)
    raw_id = str(uuid.uuid4())

    with (
        patch("app.database.task_session", lambda: _stub_task_session(fake_db)),
        caplog.at_level(logging.DEBUG, logger=__name__),
    ):
        await _body(raw_id)

    assert fake_db.get_calls == [(_Widget, uuid.UUID(raw_id))]
    assert any(
        r.levelno == logging.WARNING
        and r.getMessage() == f"do_thing: widget {raw_id} not found"
        for r in caplog.records
    )


async def test_loads_none_passes_the_parsed_uuid_as_obj():
    seen = {}

    @task_body(task_name="do_thing", subject="widget")
    async def _body(db, obj):
        seen["obj"] = obj

    fake_db = _FakeDb()
    raw_id = str(uuid.uuid4())

    with patch("app.database.task_session", lambda: _stub_task_session(fake_db)):
        await _body(raw_id)

    assert seen["obj"] == uuid.UUID(raw_id)


async def test_kwargs_are_forwarded_to_the_body():
    seen = {}

    @task_body(task_name="do_thing", subject="widget")
    async def _body(db, obj, **kwargs):
        seen.update(kwargs)

    fake_db = _FakeDb()

    with patch("app.database.task_session", lambda: _stub_task_session(fake_db)):
        await _body(str(uuid.uuid4()), full_regenerate=True, extra="x")

    assert seen == {"full_regenerate": True, "extra": "x"}


# ── llm_task ──────────────────────────────────────────────────────────────────


async def test_skip_policy_stops_right_after_awaiting_llm(caplog):
    calls = {"before": 0, "after": 0}

    @llm_task(
        task_name="do_thing",
        subject="widget",
        feature="wiki.summary",
        llm=LlmPolicy.SKIP,
    )
    async def _body(db, obj, llm):
        calls["before"] += 1
        await llm()
        calls["after"] += 1  # must never run — SKIP stops the body here

    fake_db = _FakeDb()

    with (
        patch("app.database.task_session", lambda: _stub_task_session(fake_db)),
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=None),
        ),
        caplog.at_level(logging.DEBUG, logger=__name__),
    ):
        await _body(str(uuid.uuid4()))

    assert calls == {"before": 1, "after": 0}
    assert any(
        r.levelno == logging.WARNING
        and "do_thing: LLM not configured, skipping widget" in r.getMessage()
        for r in caplog.records
    )


async def test_skip_level_is_respected(caplog):
    @llm_task(
        task_name="do_thing",
        subject="widget",
        feature="wiki.summary",
        llm=LlmPolicy.SKIP,
        skip_level=logging.INFO,
    )
    async def _body(db, obj, llm):
        await llm()

    fake_db = _FakeDb()

    with (
        patch("app.database.task_session", lambda: _stub_task_session(fake_db)),
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=None),
        ),
        caplog.at_level(logging.DEBUG, logger=__name__),
    ):
        await _body(str(uuid.uuid4()))

    matching = [
        r
        for r in caplog.records
        if "LLM not configured, skipping widget" in r.getMessage()
    ]
    assert len(matching) == 1
    assert matching[0].levelno == logging.INFO
    assert not any(r.levelno == logging.WARNING for r in matching)


async def test_require_policy_raises_llm_not_configured_error():
    @llm_task(
        task_name="do_thing",
        subject="widget",
        feature="wiki.summary",
        llm=LlmPolicy.REQUIRE,
    )
    async def _body(db, obj, llm):
        await llm()
        pytest.fail("body must not continue past the raised sentinel")

    fake_db = _FakeDb()

    with (
        patch("app.database.task_session", lambda: _stub_task_session(fake_db)),
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=None),
        ),
    ):
        with pytest.raises(LlmNotConfiguredError):
            await _body(str(uuid.uuid4()))


async def test_record_on_row_calls_on_missing_with_db_and_obj():
    seen = {}

    async def _on_missing(db, obj):
        seen["db"] = db
        seen["obj"] = obj

    @llm_task(
        task_name="do_thing",
        subject="widget",
        feature="wiki.summary",
        llm=LlmPolicy.RECORD_ON_ROW,
        on_missing=_on_missing,
    )
    async def _body(db, obj, llm):
        await llm()
        pytest.fail("body must not continue past the raised sentinel")

    fake_db = _FakeDb()
    raw_id = str(uuid.uuid4())

    with (
        patch("app.database.task_session", lambda: _stub_task_session(fake_db)),
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=None),
        ),
    ):
        await _body(raw_id)

    assert seen["db"] is fake_db
    assert seen["obj"] == uuid.UUID(raw_id)


def test_record_on_row_without_on_missing_raises_at_decoration_time():
    with pytest.raises(ValueError):
        llm_task(
            task_name="do_thing",
            subject="widget",
            feature="wiki.summary",
            llm=LlmPolicy.RECORD_ON_ROW,
        )


def test_omitting_the_policy_is_an_error_rather_than_a_silent_default():
    """The whole point of #287 was that nobody had to state which policy they
    meant, so one condition grew eight behaviours. A decorator that quietly
    handed out policy 3 to any call site that left ``llm`` off would rebuild
    that drift one level up, so the argument is required.
    """
    with pytest.raises(TypeError):
        llm_task(task_name="do_thing", subject="widget", feature="wiki.summary")


async def test_sentinel_survives_a_bodys_own_except_exception(caplog):
    """The regression guard for the swallowing hazard.

    A body that wraps its ``await llm()`` call in its own bare
    ``try/except Exception`` (e.g. to log something unexpected) but still
    re-raises must not prevent the decorator from seeing the sentinel and
    dispatching the SKIP policy — the sentinel's type must survive passage
    through such a handler.
    """
    reached_after_reraise = {"value": False}

    @llm_task(
        task_name="do_thing",
        subject="widget",
        feature="wiki.summary",
        llm=LlmPolicy.SKIP,
    )
    async def _body(db, obj, llm):
        try:
            cfg = await llm()
        except Exception:
            # A body author might reasonably wrap this to log something
            # unexpected — as long as it re-raises, the sentinel must still
            # reach the decorator so the configured policy actually runs.
            raise
        reached_after_reraise["value"] = True
        return cfg

    fake_db = _FakeDb()

    with (
        patch("app.database.task_session", lambda: _stub_task_session(fake_db)),
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=None),
        ),
        caplog.at_level(logging.DEBUG, logger=__name__),
    ):
        await _body(str(uuid.uuid4()))

    assert reached_after_reraise["value"] is False
    assert any(
        "do_thing: LLM not configured, skipping widget" in r.getMessage()
        for r in caplog.records
    )


async def test_llm_kwargs_and_loaded_row_reach_the_body_on_the_happy_path():
    row = object()
    fake_db = _FakeDb(get_result=row)
    fake_cfg = object()
    seen = {}

    @llm_task(
        task_name="do_thing",
        subject="widget",
        loads=_Widget,
        feature="wiki.summary",
        llm=LlmPolicy.SKIP,
    )
    async def _body(db, obj, llm, **kwargs):
        seen["db"] = db
        seen["obj"] = obj
        seen["llm_cfg"] = await llm()
        seen["kwargs"] = kwargs

    with (
        patch("app.database.task_session", lambda: _stub_task_session(fake_db)),
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=fake_cfg),
        ),
    ):
        await _body(str(uuid.uuid4()), extra="x")

    assert seen["db"] is fake_db
    assert seen["obj"] is row
    assert seen["llm_cfg"] is fake_cfg
    assert seen["kwargs"] == {"extra": "x"}
