"""Jobs run twice, answers that can't be used, and names that are words
(#1694, #1695, #1696, #1697)."""

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select, update

from app.models.generation_result import GenerationResult
from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_entry_draft import LoreDraftStatus, LoreEntryDraft
from app.models.session import (
    LoreGenerationStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.providers.asr_openai import _LANGUAGE_CODES
from app.providers.llm import LLMConfig
from app.services import (
    draft_service,
    generation_result_service,
    generation_service,
    prep_service,
    workbench_pool_service,
)
from app.services.language_service import ALIGNABLE_LANGUAGES
from app.services.person_rename import rename_in_prose
from app.tasks import reminder_tasks

CFG = LLMConfig(
    endpoint_url="http://llm.invalid",
    api_key="",
    model="m",
    context_tokens=8192,
    provider="openai",
)


@pytest.fixture
def llm():
    with patch(
        "app.services.settings_service.get_llm_config", AsyncMock(return_value=CFG)
    ):
        yield


# ── A draft written again, or edited meanwhile ───────────────────────────────


async def _draft(db, campaign, gm_user, *, status=LoreDraftStatus.generating):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Harrow",
        body="A harbour captain.",
    )
    db.add(entry)
    await db.flush()
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_rephrase_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )
    draft.status = status
    await db.flush()
    return draft


def _model(*, says="Model text.", then=None, fails=False):
    async def _rephrase(*args, **kwargs):
        if then is not None:
            await then()
        if fails:
            raise RuntimeError("the model is down")
        return says

    return patch("app.services.audio_service.rephrase_lore_entry_body", _rephrase)


async def test_a_draft_that_is_ready_is_not_written_again(db, campaign, gm_user, llm):
    draft = await _draft(db, campaign, gm_user, status=LoreDraftStatus.ready)
    draft.current_body = "The GM's own words."
    with _model():
        await reminder_tasks.run_lore_entry_draft_generation(db, draft.id)
    await db.refresh(draft)
    assert draft.current_body == "The GM's own words."


async def test_a_round_that_ends_after_the_next_began_is_dropped(
    db, campaign, gm_user, llm, monkeypatch
):
    draft = await _draft(db, campaign, gm_user)
    undone = AsyncMock()
    monkeypatch.setattr(db, "rollback", undone)

    async def _asked_again():
        await db.execute(
            update(LoreEntryDraft)
            .where(LoreEntryDraft.id == draft.id)
            .values(iteration_count=1)
            .execution_options(synchronize_session=False)
        )

    with _model(then=_asked_again):
        await reminder_tasks.run_lore_entry_draft_generation(db, draft.id)
    undone.assert_awaited_once()


@pytest.mark.parametrize("fails", [False, True])
async def test_a_draft_finished_by_another_delivery_is_left_alone(
    db, campaign, gm_user, llm, fails, monkeypatch
):
    draft = await _draft(db, campaign, gm_user)
    undone = AsyncMock()
    monkeypatch.setattr(db, "rollback", undone)

    async def _the_twin_finished():
        draft.status = LoreDraftStatus.ready
        draft.current_body = "The GM's own words."
        await db.flush()

    with _model(then=_the_twin_finished, fails=fails):
        await reminder_tasks.run_lore_entry_draft_generation(db, draft.id)

    undone.assert_awaited_once()
    db.expire(draft)
    await db.refresh(draft)
    assert draft.status == LoreDraftStatus.ready
    assert draft.last_error is None


async def test_a_round_that_fails_leaves_the_draft_it_had(db, campaign, gm_user, llm):
    draft = await _draft(db, campaign, gm_user, status=LoreDraftStatus.ready)
    draft.current_body = "Good text."
    sent = []
    with patch(
        "app.tasks.reminder_tasks.generate_lore_entry_draft.delay",
        lambda *args, **kwargs: sent.append((args, kwargs)),
    ):
        await draft_service.iterate_draft(db, draft, comments="shorter")
    assert sent == [((str(draft.id),), {"had_text": True})]

    with _model(fails=True):
        await reminder_tasks.run_lore_entry_draft_generation(
            db, draft.id, had_text=True
        )
    assert draft.status == LoreDraftStatus.ready
    assert (draft.current_body, draft.last_error) == ("Good text.", "the model is down")


async def test_a_first_round_that_fails_is_a_failure(db, campaign, gm_user, llm):
    draft = await _draft(db, campaign, gm_user)
    with _model(fails=True):
        await reminder_tasks.run_lore_entry_draft_generation(db, draft.id)
    assert draft.status == LoreDraftStatus.failed


# ── The Workbench ────────────────────────────────────────────────────────────


async def _run(db, campaign, tool="rumor", **kw):
    return await generation_result_service.create_result(
        db, campaign_id=campaign.id, tool_id=tool, params={}, **kw
    )


async def test_a_result_that_is_ready_is_not_made_again(db, campaign, llm):
    row = await _run(db, campaign, status="ready", output={"rumors": ["kept"]})
    with patch.object(generation_service, "run_tool", AsyncMock()) as ran:
        await reminder_tasks.run_workbench_generation_core(db, row.id)
    ran.assert_not_awaited()


async def test_a_ready_result_stands_whatever_a_second_run_says(db, campaign):
    row = await _run(db, campaign, status="ready", output={"rumors": ["kept"]})
    await generation_result_service.mark_ready(db, row.id, output={"rumors": ["new"]})
    await generation_result_service.mark_failed(db, row.id, error="no")
    await prep_service.land_plan(
        db, row.id, output={}, drafted_at=datetime.now(timezone.utc)
    )
    await db.refresh(row)
    assert (row.status, row.output, row.error) == ("ready", {"rumors": ["kept"]}, None)


REFUSAL = "I'm sorry, I can't help with that."


@pytest.mark.parametrize(
    "tool, answer",
    [
        *[
            (tool, REFUSAL)
            for tool, made in generation_service.GENERATOR_TOOLS.items()
            if made.runner is None
        ],
        ("random_table", '{"die_size": 6, "entries": []}'),
        ("loot_parcel", '{"items": [], "flavor": "Dust."}'),
        ("session_prep", "{}"),
    ],
)
async def test_an_answer_with_nothing_in_it_is_a_failure(db, campaign, tool, answer):
    made = _plain(generation_service.get_tool(tool))
    quiet = AsyncMock(return_value="")
    with (
        patch.object(
            generation_service,
            "generate_structured_text",
            AsyncMock(return_value=answer),
        ),
        patch.object(generation_service, "build_context", quiet),
        patch.object(generation_service.pronoun_context, "notes", quiet),
    ):
        with pytest.raises(RuntimeError, match="nothing Quest Board could use"):
            await generation_service.run_tool(db, made, campaign, {}, CFG)


def _plain(tool):
    """The tool with nothing to look up, so only its answer is under test."""
    import dataclasses

    return dataclasses.replace(tool, build_prompt=None, system_prompt="")


async def test_words_with_no_json_are_still_a_description(db, campaign):
    prose = "Salt wind and tar. Gulls wheel over the masts."
    with (
        patch.object(
            generation_service,
            "generate_structured_text",
            AsyncMock(return_value=prose),
        ),
        patch.object(generation_service, "build_context", AsyncMock(return_value="")),
    ):
        made = _plain(generation_service.get_tool("description"))
        result = await generation_service.run_tool(db, made, campaign, {}, CFG)
    assert result.output["paragraph"] == prose


async def test_a_run_nothing_will_take_is_failed_at_once(
    gm_client, db, campaign, llm, monkeypatch
):
    def _down(*args):
        raise ConnectionError("no broker")

    monkeypatch.setattr(reminder_tasks.run_workbench_generation, "delay", _down)
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/arc_suggester/generate", json={}
    )
    assert resp.status_code == 503, resp.text
    (row,) = (await db.scalars(select(GenerationResult))).all()
    assert row.status == "failed"


# ── The pool of ready ideas ──────────────────────────────────────────────────


async def test_a_drawn_idea_goes_back_when_it_could_not_be_given(
    gm_client, campaign, monkeypatch
):
    item = {"name": "Odile"}
    back = AsyncMock()
    monkeypatch.setattr(
        workbench_pool_service, "draw_from_pool", AsyncMock(return_value=item)
    )
    monkeypatch.setattr(workbench_pool_service, "put_back", back)
    monkeypatch.setattr(
        generation_result_service,
        "create_result",
        AsyncMock(side_effect=RuntimeError("the database is away")),
    )
    with pytest.raises(RuntimeError):
        await gm_client.post(f"/api/campaigns/{campaign.id}/workbench/instant_npc/draw")
    owner = workbench_pool_service.pool_owner(campaign)
    back.assert_awaited_once_with(owner, "instant_npc", item)


async def test_an_idea_put_back_is_the_next_one_drawn(monkeypatch):
    held: list = []

    class _Redis:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def lpush(self, key, value):
            held.insert(0, value)

        async def rpush(self, key, *values):
            held.extend(values)

        async def lpop(self, key):
            return held.pop(0) if held else None

        async def expire(self, key, ttl):
            return True

    monkeypatch.setattr(workbench_pool_service.redis_pool, "adhoc_client", _Redis)
    held.append('{"name": "Bram"}')
    await workbench_pool_service.put_back("c", "instant_npc", {"name": "Odile"})
    drawn = await workbench_pool_service.draw_from_pool("c", "instant_npc")
    assert drawn == {"name": "Odile"}


def test_a_change_of_game_starts_a_new_pool(campaign):
    campaign.game_system = "Pathfinder 2e"
    first = workbench_pool_service.pool_owner(campaign)
    assert first == workbench_pool_service.pool_owner(campaign)
    campaign.game_system = "Honey Heist"
    assert workbench_pool_service.pool_owner(campaign) != first


# ── Wiki suggestions cleared while a run was going ───────────────────────────


async def _session(db, campaign, gm_user, status):
    session = Session(
        campaign_id=campaign.id,
        title="S",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        summary="New.",
        lore_generation_status=status,
    )
    db.add(session)
    await db.flush()
    return session


@pytest.mark.parametrize(
    "status, cleared", [(None, True), (LoreGenerationStatus.matching, False)]
)
async def test_a_run_knows_when_it_was_cleared(db, campaign, gm_user, status, cleared):
    session = await _session(db, campaign, gm_user, status)
    assert await reminder_tasks._lore_run_cleared(db, str(session.id)) is cleared


async def test_a_run_whose_session_is_gone_stops(db):
    assert await reminder_tasks._lore_run_cleared(db, str(uuid.uuid4())) is True


# ── A fact, a language, a name ───────────────────────────────────────────────


def test_every_language_offered_can_be_sent():
    assert set(ALIGNABLE_LANGUAGES) <= set(_LANGUAGE_CODES.values())


@pytest.mark.parametrize(
    "old, text, expected",
    [
        ("Will", "Will the party survive?", None),
        ("Will", "They ran. Will they be back?", None),
        ("Will", '"Will anyone help?"', None),
        ("Will", "Will opened the door.", "X opened the door."),
        ("Will", "Then Will the brave spoke.", "Then X the brave spoke."),
        ("Will", "Will's sword broke.", "X's sword broke."),
        ("May", "May the gods help them.", None),
        ("May", "They met on the 3rd of May.", None),
        ("May", "They met in early May.", None),
        ("May", "The ship sailed on May 3rd.", None),
        ("May", "The campaign began in May 2026.", None),
        ("May", "They believed in May.", "They believed in X."),
        ("May", "On a roll of 12 May fell.", "On a roll of 12 X fell."),
        (
            "May",
            "They mourned the 3rd of May's crew.",
            "They mourned the 3rd of X's crew.",
        ),
        ("Will", "Will the brave fell.", "X the brave fell."),
        ("May", "They met May in the inn.", "They met X in the inn."),
        ("May", "They slept in May's cabin.", "They slept in X's cabin."),
        ("Grace", "Grace fell.", "X fell."),
    ],
)
def test_a_name_that_is_a_word_is_left_where_it_is_the_word(old, text, expected):
    assert rename_in_prose(text, old, "X") == (expected or text)
