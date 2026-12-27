"""What an AI feature that isn't a recording uses is recorded too (#1143)."""

import uuid
from importlib import util
from pathlib import Path
from types import SimpleNamespace
from typing import get_args

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.models.session_usage import SessionUsage
from app.providers.llm import Usage
from app.services import ai_use, usage_service
from app.services.preflight_service import measure_llm_tokens_per_run
from app.services.usage_meter import UsageMeter, meter_scope, record_llm_call
from tests import test_test_usage_migration as older

OWN = SimpleNamespace(
    provider="openai",
    endpoint_url="https://api.openai.com/v1",
    model="gpt-4o-mini",
    campaign_address=True,
)


def answer() -> None:
    record_llm_call(
        Usage(prompt_tokens=100, completion_tokens=10),
        provider="openai",
        model="gpt-4o-mini",
    )


async def rows(db) -> list[SessionUsage]:
    return list(await db.scalars(select(SessionUsage)))


async def test_a_feature_leaves_one_row(db, campaign, same_task_session):
    async with usage_service.recorded(campaign.id, "wiki.draft", OWN):
        answer()
        answer()
    (row,) = await rows(db)
    assert (row.purpose, row.status, row.session_id) == (
        "wiki.draft",
        "succeeded",
        None,
    )
    assert (row.llm_calls, row.llm_prompt_tokens) == (2, 200)
    assert (row.llm_own_keys, row.asr_own_keys) == (True, False)
    assert row.llm_endpoint_host == "api.openai.com"
    assert row.llm_cost_usd > 0


async def test_a_failure_that_used_tokens_is_recorded(db, campaign, same_task_session):
    with pytest.raises(ValueError):
        async with usage_service.recorded(campaign.id, "ask", OWN):
            answer()
            raise ValueError
    assert [row.status for row in await rows(db)] == ["failed"]


async def test_no_answer_or_no_campaign_is_no_row(db, campaign, same_task_session):
    async with usage_service.recorded(campaign.id, "ask", OWN):
        pass
    async with usage_service.recorded(None, "ask", OWN):
        answer()
    assert await rows(db) == []


async def test_inside_a_recordings_run_it_counts_there(db, campaign, same_task_session):
    run = UsageMeter()
    with meter_scope(run):
        async with usage_service.recorded(campaign.id, "ask", OWN):
            answer()
    assert run.calls == 1
    assert await rows(db) == []


async def test_a_count_that_cannot_be_written_costs_nobody_their_answer(
    db, same_task_session, caplog
):
    async with usage_service.recorded(uuid.uuid4(), "ask", OWN):
        answer()
    assert await rows(db) == []
    assert "Could not record" in caplog.text


async def test_the_speed_estimate_reads_recordings_only(
    db, campaign, same_task_session
):
    async with usage_service.recorded(campaign.id, "ask", OWN):
        answer()
    assert (await measure_llm_tokens_per_run(db))["runs"] == 0


async def test_admin_names_the_feature(db, campaign, same_task_session):
    async with usage_service.recorded(campaign.id, "ask", OWN):
        answer()
    report = await usage_service.usage_report(db)
    assert report["sessions"][0]["feature"] == "A question asked with /ask"


def test_every_feature_has_a_name():
    features = {f for f in get_args(ai_use.Feature) if not f.startswith("recording.")}
    assert set(usage_service.FEATURE_LABELS) == features


# ── The migration ────────────────────────────────────────────────────────────


def _migration():
    (path,) = (Path(older.BACKEND_ROOT) / "alembic/versions").glob("a1430b2c3d4e_*")
    spec = util.spec_from_file_location("ma1430b2c3d4e", path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_the_migration_up_down_and_up(engine):
    module = _migration()
    insert = text(
        "INSERT INTO session_usage "
        "(id, session_id, purpose, campaign_id, started_at, finished_at, status) "
        "VALUES (gen_random_uuid(), :s, :p, :c, now(), now(), 'succeeded')"
    )

    def values(purpose, session=None):
        return {"s": session, "p": purpose, "c": older.CAMPAIGN}

    async def check(conn):
        await older._insert_session_row(conn)
        await older._insert_test_row(conn)
        await older._run_alembic(conn, module.upgrade)
        await conn.execute(insert, values("wiki.draft"))
        for bad in (values("session"), values("wiki.draft", older.SESSION)):
            with pytest.raises(IntegrityError):
                async with conn.begin_nested():
                    await conn.execute(insert, bad)
        await older._run_alembic(conn, module.downgrade)
        kept = await conn.scalars(text("SELECT purpose FROM session_usage"))
        assert sorted(kept) == ["session", "test"]
        with pytest.raises(IntegrityError):
            async with conn.begin_nested():
                await conn.execute(insert, values("wiki.draft"))
        await older._run_alembic(conn, module.upgrade)

    await older._in_scratch(engine, check)
