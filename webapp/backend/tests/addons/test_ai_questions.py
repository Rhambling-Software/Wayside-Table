"""Every use of a campaign's AI is asked about first (#1143, step 2)."""

import ast
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.addons import policy
from app.addons.policy import Question
from app.models.room_recording import RoomRecordingPart
from app.models.session import AudioProcessingStatus, LoreGenerationStatus, Session
from app.models.session_usage import SessionUsage
from app.services import ai_failure, ai_use, settings_service
from app.tasks.llm_task import LlmPolicy, llm_task
from tests.addons.test_questions import NO, asked, refused  # noqa: F401 - fixture

APP = Path(settings_service.__file__).parents[1]
PICKS = {"get_llm_config", "get_whisper_config", "require_llm_config"}
ASKS = {"ask", "allowed"}

#: Picks a campaign's model and doesn't ask, and why that is right.
UNASKED = {
    # Only says whether there is one.
    ("routers/addon.py", "addon_ai_notices"): "says whether the campaign has its own",
    ("routers/campaign_ai.py", "test_campaign_llm"): "a GM checks the settings",
    ("routers/campaign_ai.py", "test_campaign_asr"): "a GM checks the settings",
    ("routers/invites.py", "preview_invite"): "says whether a session can be recorded",
    ("routers/workbench.py", "list_name_styles"): "says whether there is a model",
    ("services/capability_service.py", "describe_asr"): "says what it can do",
    ("services/capability_service.py", "describe_llm"): "says what it can do",
    ("services/settings_service.py", "require_llm_config"): "the picker itself",
    ("services/sheet_convert.py", "offer"): "says whether there is a model",
    ("services/ai_use.py", "recording_start"): "asks recording.start",
    ("services/recording_runs.py", "ahead_of"): "says who waits for the same server",
    # Asked by whoever calls it.
    ("routers/lore.py", "approve_lore_entry"): "approve_lore_proposal asks",
    ("services/sheet_convert.py", "_ask"): "draft asks",
    # Part of a run that generate_lore_proposals was allowed to start.
    ("services/lore_service.py", "generate_session_lore_proposals"): "same run",
    ("tasks/wiki_tasks.py", "lore_chunk_extract"): "same run",
    ("tasks/wiki_tasks.py", "lore_deduplicate_extracts"): "same run",
    ("tasks/wiki_tasks.py", "lore_match_category"): "same run",
}


#: Asks, and records no usage itself, and why that is right.
UNRECORDED = {
    # Only queue work, or hand the model over.
    ("routers/campaign_common.py", "require_llm"): "only queues",
    ("routers/workbench.py", "trigger_workbench_prefetch"): "only queues",
    ("services/prep_service.py", "draft_plan"): "only queues",
    ("tasks/llm_task.py", "llm_task"): "the job records",
    # generation_service.run_tool records.
    ("routers/workbench.py", "draw_workbench_item"): "run_tool",
    ("routers/workbench.py", "run_workbench_tool"): "run_tool",
    ("tasks/planning_tasks.py", "prefetch_workbench_pool"): "run_tool",
    ("tasks/wiki_tasks.py", "run_workbench_generation_core"): "run_tool",
    ("services/sheet_convert.py", "draft"): "_ask records",
}


RECORDS = {"recorded", "record_session_usage"}


def uses() -> dict:
    """``(file, function)`` that picks a model for a campaign: does it ask, and
    does it record what it used?"""
    found = {}
    for path in sorted(APP.rglob("*.py")):
        for top in ast.parse(path.read_text()).body:
            functions = [top] if not isinstance(top, ast.ClassDef) else top.body
            for function in functions:
                if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                # ``llm_task`` picks the model and asks, for the job it is on.
                picks = asks = any(
                    getattr(getattr(d, "func", None), "id", "") == "llm_task"
                    for d in function.decorator_list
                )
                records = False
                for node in ast.walk(function):
                    if not isinstance(node, ast.Call):
                        continue
                    name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                    owner = getattr(getattr(node.func, "value", None), "id", "")
                    if name in PICKS and (len(node.args) > 1 or node.keywords):
                        picks = True
                    if name in ASKS and owner == "ai_use":
                        asks = True
                    records = records or name in RECORDS
                if picks:
                    key = (path.relative_to(APP).as_posix(), function.name)
                    found[key] = (asks, records)
    return found


def test_every_use_of_a_campaigns_model_is_asked_about():
    found = uses()
    assert len(found) > 25, "the search has stopped finding them"
    silent = {key for key, (asks, _) in found.items() if not asks}
    assert silent == set(UNASKED), "ask with ai_use.ask, or say here why not"


def test_every_use_of_a_campaigns_model_is_recorded():
    silent = {key for key, (asks, records) in uses().items() if asks and not records}
    assert silent == set(UNRECORDED), "use usage_service.recorded, or say why not"


# ── The question ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("own", [False, True])
async def test_what_is_asked(db, campaign, gm_user, asked, own):  # noqa: F811
    config = SimpleNamespace(campaign_address=own)
    await ai_use.ask(db, campaign.id, "wiki.draft", config, actor_id=gm_user.id)
    assert asked == [
        Question(
            "ai.run",
            campaign_id=campaign.id,
            owner_id=campaign.owner_id,
            actor_id=gm_user.id,
            feature="wiki.draft",
            own_keys=own,
        )
    ]


async def _about(db, session, asked, seconds=None):  # noqa: F811
    config = SimpleNamespace(campaign_address=False)
    await ai_use.ask(
        db,
        session.campaign_id,
        "recording.summary",
        config,
        recording=session,
        seconds=seconds,
    )
    question = asked.pop()
    assert question.session_id == session.id
    return question.audio_seconds, question.begun


async def _ran(db, session, *, status="succeeded", llm_calls):
    now = datetime.now(timezone.utc)
    row = SessionUsage(
        campaign_id=session.campaign_id,
        session_id=session.id,
        started_at=now,
        finished_at=now,
        status=status,
        llm_calls=llm_calls,
    )
    db.add(row)
    await db.flush()


async def test_a_live_recording_is_promised_its_first_summary(
    db,
    confirmed_session,
    asked,  # noqa: F811
):
    session = confirmed_session
    assert await _about(db, session, asked) == (None, True)
    session.recorded_seconds = 7200
    await _ran(db, session, status="failed", llm_calls=3)
    await _ran(db, session, llm_calls=0)  # transcribed, and no more
    assert await _about(db, session, asked) == (7200, True)
    assert await _about(db, session, asked, 7100) == (7100, True)
    await _ran(db, session, llm_calls=4)
    assert await _about(db, session, asked) == (7200, False)


@pytest.mark.parametrize(
    ("parts", "begun"),
    [
        ([("mic", 9)], True),
        ([("mic", 9), ("mic", 0)], True),
        ([("file", 9)], False),
        ([("mic", 0)], False),
        ([("mic", 0), ("file", 9)], False),
        ([("mic", 9), ("file", 9)], False),
    ],
)
async def test_only_sound_from_the_microphone_was_promised_a_summary(
    db,
    confirmed_session,
    gm_user,
    asked,  # noqa: F811
    parts,
    begun,
):
    confirmed_session.recording_source = "room"
    for seq, (kind, received) in enumerate(parts):
        part = RoomRecordingPart(
            session_id=confirmed_session.id,
            seq=seq,
            kind=kind,
            content_type="audio/webm",
            bytes_received=received,
            created_by_id=gm_user.id,
        )
        db.add(part)
    await db.flush()
    assert await _about(db, confirmed_session, asked) == (None, begun)


async def test_no_model_is_no_question(db, campaign, asked):  # noqa: F811
    await ai_use.ask(db, campaign.id, "wiki.draft", None)
    await ai_use.button(db, campaign.id, "wiki.draft", actor_id=None)
    assert not asked


@pytest.mark.parametrize(
    ("exc", "passing"),
    [(policy.AddonRefused(NO), False), (policy.AddonUnavailable(), True)],
)
async def test_the_person_reads_the_add_ons_own_words(exc, passing):
    assert ai_failure.words(exc) == str(exc)
    assert ai_failure.is_passing(exc) is passing


# ── Buttons ──────────────────────────────────────────────────────────────────


@pytest.fixture
def refusing(asked, llm_is_set):  # noqa: F811
    asked.answer = NO
    return asked


@pytest.mark.parametrize(
    ("path", "body", "feature"),
    [
        (
            "names/describe",
            {"kind": "npc", "style": "elf", "name": "Odile"},
            "names.describe",
        ),
        ("workbench/instant_npc/prefetch", {}, "workbench.pool"),
        ("workbench/instant_npc/draw", {}, "workbench"),
    ],
)
async def test_a_workbench_button(gm_client, campaign, refusing, path, body, feature):
    empty = patch(
        "app.services.workbench_pool_service.draw_from_pool",
        AsyncMock(return_value=None),
    )
    with empty:
        refused(await gm_client.post(f"/api/campaigns/{campaign.id}/{path}", json=body))
    assert [q.feature for q in refusing] == [feature]


async def test_suggesting_wiki_updates(gm_client, confirmed_session, db, refusing):
    confirmed_session.summary = "They crossed the bridge."
    await db.flush()
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/lore-proposals/generate"
    )
    refused(resp)
    assert confirmed_session.lore_generation_status is None


async def test_trying_a_recording_again(
    gm_client,
    failed_audio_session,
    refusing,
    tmp_path,
    monkeypatch,
    db,
):
    monkeypatch.setattr("app.config.settings.audio_temp_dir", str(tmp_path))
    folder = tmp_path / str(failed_audio_session.id)
    folder.mkdir()
    failed_audio_session.audio_file_path = str(folder)
    await db.flush()
    resp = await gm_client.post(f"/api/sessions/{failed_audio_session.id}/audio/retry")
    refused(resp)
    assert failed_audio_session.audio_processing_status == AudioProcessingStatus.failed


# ── Workers ──────────────────────────────────────────────────────────────────


async def test_the_lore_run_is_asked_about_once_and_says_why_not(
    db, confirmed_session, refusing, same_task_session
):
    from app.tasks import wiki_tasks

    confirmed_session.summary = "They crossed the bridge."
    confirmed_session.lore_generation_status = LoreGenerationStatus.pending
    await db.flush()
    await run_task(wiki_tasks.generate_lore_proposals, str(confirmed_session.id))
    session = await db.get(Session, confirmed_session.id)
    assert session.lore_generation_status == LoreGenerationStatus.failed
    assert session.lore_generation_error == NO.detail
    assert [q.feature for q in refusing] == ["wiki.suggestions"]


async def run_task(task, *args) -> None:
    """A task that calls ``asyncio.run`` itself, in this test's loop."""
    held = []
    with patch("asyncio.run", held.append):
        task.run(*args)
    for coroutine in held:
        await coroutine


@pytest.mark.parametrize("how", [LlmPolicy.SKIP, LlmPolicy.REQUIRE])
async def test_background_work_is_left_out_or_says_no(
    db, campaign, refusing, same_task_session, how
):
    reached = AsyncMock()

    @llm_task(task_name="t", subject="campaign", llm=how, feature="wiki.summary")
    async def body(db, obj, llm):
        await llm()
        await reached()

    if how is LlmPolicy.SKIP:
        await body(str(campaign.id))
    else:
        with pytest.raises(policy.AddonRefused):
            await body(str(campaign.id))
    reached.assert_not_awaited()
    assert [q.feature for q in refusing] == ["wiki.summary"]


async def test_a_no_costs_the_merge_and_not_the_approval(db, campaign, refusing):
    config = SimpleNamespace(campaign_address=False)
    assert not await ai_use.allowed(db, campaign.id, "wiki.merge", config)
    refusing.answer = KeyError()
    with pytest.raises(policy.AddonUnavailable):
        await ai_use.allowed(db, campaign.id, "wiki.merge", config)


def test_a_plan_isnt_called_a_tool():
    from app.services import generation_service, prep_service

    assert generation_service.feature_of(prep_service.PLAN_TOOL_ID) == "workbench.plan"
    assert generation_service.feature_of("instant_npc") == "workbench"


@pytest.mark.parametrize(
    ("whisper", "llm", "own"),
    [(True, True, True), (True, None, True), (True, False, False), (None, None, True)],
)
async def test_a_start_says_whether_the_campaign_pays_for_it_all(
    db,
    confirmed_session,
    asked,  # noqa: F811
    whisper,
    llm,
    own,
):
    def config(owned):
        return None if owned is None else SimpleNamespace(campaign_address=owned)

    with (
        patch.object(
            settings_service, "get_whisper_config", return_value=config(whisper)
        ),
        patch.object(settings_service, "get_llm_config", return_value=config(llm)),
    ):
        await ai_use.recording_start(
            db, confirmed_session.campaign_id, session_id=confirmed_session.id
        )
    (question,) = asked
    assert (question.kind, question.own_keys) == ("recording.start", own)
    assert question.session_id == confirmed_session.id
