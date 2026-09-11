"""A GM corrects the events behind a summary, and it is composed again (#424).

The motivating case is an error no model or detector can catch because it is
true to the transcript: the GM said "You're in Ironroot Hold", meaning "you
were", the event verified, and every summary since has said so. The fix is a
correction the GM makes, and these tests are about that correction doing what
it says and nothing else:

* the run the model produced is never touched — corrections go on a copy;
* the compose request that actually reaches the provider leaves struck text out
  and carries rewritten text (asserted on the wire, not on a mocked function);
* process_audio's compose and a recompose are the same step with the same
  header, so a correction changes the summary only through the events;
* the job is asynchronous, GM-only, refuses a duplicate while one is running,
  and a failure leaves the summary exactly as it was, with the failure shown;
* the summary it replaces can be put back;
* players see the corrected text and never a struck event.
"""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.models.campaign import CampaignMember, MemberRole
from app.models.session_beat import SummarisationRun
from app.providers.llm import LLMConfig
from app.services import (
    audio_service,
    beat_service,
    session_beat_service,
    summary_recompose_service,
)
from app.services.audio_service import SummarisationRecord
from app.services.beat_service import COMPOSE_SYSTEM_PROMPT, Beat, BeatValidation
from app.services.speaker_service import GM_LABEL, SpeakerIdentity, format_legend
from app.tasks import reminder_tasks
from app.tasks.reminder_tasks import _persist_summarisation_run
from tests.conformance.stubs import LlmFake, install_transport

IDENTITIES = [
    SpeakerIdentity(owner_id="1", label=GM_LABEL, role="gm", display_name="Ryan"),
    SpeakerIdentity(
        owner_id="2",
        label="Kira",
        role="player",
        display_name="ash",
        character_name="Kira",
        characters=("Kira",),
    ),
]

TRANSCRIPT = "\n".join(
    [
        "[00:00:10] GM: You're in Ironroot Hold, at the shrine sealed with a rune trap.",
        "[00:00:25] Kira: I check the rune for a disarm sequence.",
        "[00:01:05] Kira: Got it. The rune goes dark.",
        "[00:02:00] GM: The door grinds open.",
    ]
)

# Not openai.com, not anthropic.com, not an Ollama port: the llama.cpp path.
LLAMACPP = LLMConfig(
    endpoint_url="http://cpu-box.lan:8092",
    api_key="",
    model="qwen2.5-3b-instruct",
    context_tokens=200_000,
    provider="llamacpp",
)

IRONROOT = "The GM said the party is in Ironroot Hold"
DISARM = "Kira disarmed the rune trap"
DRAGON = "A dragon attacked the shrine"
CORRECTED = "The party had left Ironroot Hold the day before"

PROSE = (
    "The party had left Ironroot Hold behind. Kira disarmed the rune trap "
    "guarding the shrine door."
)


def _validation(summary, *, t, kind="decision", actors=("Kira",), problems=()):
    return BeatValidation(
        beat=Beat(
            t_start=t,
            t_end=t + 10,
            actors=tuple(actors),
            kind=kind,
            summary=summary,
            evidence=(t,),
        ),
        problems=tuple(problems),
    )


def _three_events(*, ironroot_problems=()):
    return [
        _validation(
            IRONROOT,
            t=10,
            kind="reveal",
            actors=(GM_LABEL,),
            problems=ironroot_problems,
        ),
        _validation(DISARM, t=25),
        _validation(DRAGON, t=120, kind="combat", actors=(GM_LABEL,)),
    ]


async def _seed(db, session, validations, *, summary="The model's own summary."):
    """A pipeline run, recorded the way process_audio records one."""
    session.transcript = TRANSCRIPT
    session.summary = summary
    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(
            validations=list(validations), extraction_passes=2, used_beats=True
        ),
        identities=IDENTITIES,
        model="gemma-4-26b",
    )
    await db.commit()
    return await session_beat_service.latest_run(db, session.id)


def _beat_id(run, summary):
    return str(next(beat.id for beat in run.beats if beat.summary == summary))


def _corrections(run):
    """Strike the dragon; correct the GM's misspoken tense."""
    return [
        {"beat_id": _beat_id(run, DRAGON), "action": "strike"},
        {"beat_id": _beat_id(run, IRONROOT), "action": "rewrite", "summary": CORRECTED},
    ]


async def _run_job(db, session, run, corrections, *, gm_user, expected=None):
    requested_at = summary_recompose_service.mark_pending(session)
    await db.commit()
    await summary_recompose_service.run_recompose(
        db,
        session_id=session.id,
        source_run_id=run.id,
        corrections=corrections,
        corrected_by_id=gm_user.id,
        requested_at=requested_at,
        expected_latest_run_id=expected or run.id,
    )


def _compose_bodies(fake):
    return [
        request.json_body
        for request in fake.requests
        if request.json_body
        and request.json_body["messages"][0]["content"] == COMPOSE_SYSTEM_PROMPT
    ]


async def _add_player(db, campaign, player_user):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.commit()


@asynccontextmanager
async def _yield_db(db):
    """The task's own session would not see this test's rows — see #457."""
    yield db


@pytest.fixture
def llm(monkeypatch):
    async def _config(db, campaign_id=None):
        return LLAMACPP

    monkeypatch.setattr("app.services.settings_service.get_llm_config", _config)
    return LLAMACPP


@pytest.fixture
def fanout(monkeypatch):
    """The hand-edit fan-out, recorded instead of sent to a broker."""
    calls = []

    def _fake(session_id, campaign_id, *, first_time):
        calls.append(first_time)
        return set()

    monkeypatch.setattr(
        "app.services.summary_events.on_session_summary_available", _fake
    )
    return calls


@pytest.fixture
def queued(monkeypatch):
    calls = []
    monkeypatch.setattr(
        reminder_tasks.recompose_session_summary,
        "delay",
        lambda *args: calls.append(args),
    )
    return calls


@pytest.fixture
def wire(monkeypatch):
    fake = LlmFake(provider="llamacpp", text=PROSE)
    install_transport(monkeypatch, fake.handler)
    return fake


# ── 1. What reaches the provider ─────────────────────────────────────────────


async def test_the_compose_request_leaves_out_struck_text_and_carries_the_rewrite(
    db, confirmed_session, gm_user, llm, fanout, wire
):
    """Asserted on the request body llama.cpp would receive.

    Mocking the compose function could not catch a correction applied to the
    wrong list, or a prompt built before the corrections were applied — both
    produce a perfectly good-looking call with the old events in it.
    """
    run = await _seed(db, confirmed_session, _three_events())

    await _run_job(db, confirmed_session, run, _corrections(run), gm_user=gm_user)

    bodies = _compose_bodies(wire)
    assert bodies, "no compose request reached the provider"
    for body in bodies:
        prompt = body["messages"][1]["content"]
        assert CORRECTED in prompt
        assert DISARM in prompt
        assert DRAGON not in prompt
        assert IRONROOT not in prompt
    assert confirmed_session.summary == PROSE


async def test_a_rewrite_the_validator_rejected_is_narrated_all_the_same(
    db, confirmed_session, gm_user, llm, fanout, wire
):
    """Rule 6: the GM vouches for it. Its original problems are still kept."""
    run = await _seed(
        db,
        confirmed_session,
        _three_events(ironroot_problems=("cites no line the GM spoke",)),
    )

    await _run_job(db, confirmed_session, run, _corrections(run), gm_user=gm_user)

    assert any(
        CORRECTED in body["messages"][1]["content"] for body in _compose_bodies(wire)
    )
    new = await session_beat_service.latest_run(db, confirmed_session.id)
    rewritten = next(beat for beat in new.beats if beat.gm_action == "rewritten")
    assert rewritten.summary == CORRECTED
    assert rewritten.problems == ["cites no line the GM spoke"]


async def test_process_audio_and_a_recompose_send_the_same_compose_request(
    db, campaign, confirmed_session, gm_user, llm, fanout, wire, monkeypatch
):
    """One compose step and one header, not two.

    The summary is produced through ``summarise`` — the function process_audio
    calls — and then recomposed with no corrections. The compose prompts must be
    byte-identical, so a GM's correction is the only thing that can ever make a
    recomposed summary differ from what the pipeline would have written.
    """
    from app.services.game_system_service import resolve_system_prompt_context

    async def _extract(prompt, **kwargs):
        return [
            {
                "t_start": "00:00:25",
                "t_end": "00:01:05",
                "actors": ["Kira"],
                "type": "decision",
                "summary": DISARM,
                "evidence": ["00:00:25", "00:01:05"],
            }
        ]

    monkeypatch.setattr(beat_service, "extract_beats", _extract)

    record = SummarisationRecord()
    summary = await audio_service.summarise(
        TRANSCRIPT,
        campaign.name,
        await resolve_system_prompt_context(db, campaign),
        LLAMACPP,
        confirmed_session.canonical_names or [],
        speaker_legend=format_legend(IDENTITIES),
        identities=IDENTITIES,
        record=record,
    )
    assert record.used_beats
    pipeline_bodies = _compose_bodies(wire)
    await _persist_summarisation_run(
        db, confirmed_session, record=record, identities=IDENTITIES, model="qwen"
    )
    confirmed_session.transcript = TRANSCRIPT
    confirmed_session.summary = summary
    await db.commit()
    run = await session_beat_service.latest_run(db, confirmed_session.id)

    wire.requests.clear()
    await _run_job(db, confirmed_session, run, [], gm_user=gm_user)

    recompose_bodies = _compose_bodies(wire)
    assert pipeline_bodies and recompose_bodies
    assert recompose_bodies[0]["messages"] == pipeline_bodies[0]["messages"]


# ── 2. What is written ──────────────────────────────────────────────────────


async def test_the_new_run_is_a_corrected_copy_and_the_source_is_untouched(
    db, confirmed_session, gm_user, llm, fanout, wire
):
    run = await _seed(db, confirmed_session, _three_events())
    source_id = run.id

    await _run_job(db, confirmed_session, run, _corrections(run), gm_user=gm_user)

    runs = await session_beat_service.list_runs(db, confirmed_session.id)
    assert [r.id for r in runs][1] == source_id
    new, source = runs[0], runs[1]

    # Provenance, and the summary it replaced.
    assert new.recomposed_from_run_id == source_id
    assert new.corrected_by_id == gm_user.id
    assert new.previous_summary == "The model's own summary."
    assert new.used_beats is True
    assert new.model == LLAMACPP.model
    assert new.speaker_legend == source.speaker_legend
    # Counts are the validator's, not the GM's.
    assert new.beats_extracted == 3
    assert new.beats_valid == 3

    # Every beat copied, with the corrections recorded on the copy.
    by_original = {
        (beat.gm_original_summary or beat.summary): beat for beat in new.beats
    }
    assert len(new.beats) == 3
    assert by_original[DRAGON].gm_action == "struck"
    assert by_original[DRAGON].summary == DRAGON
    assert by_original[DRAGON].gm_original_summary == DRAGON
    assert by_original[IRONROOT].gm_action == "rewritten"
    assert by_original[IRONROOT].summary == CORRECTED
    assert by_original[IRONROOT].gm_original_summary == IRONROOT
    assert by_original[DISARM].gm_action is None
    assert by_original[DISARM].gm_original_summary is None

    # The model's run, exactly as it was.
    assert {beat.summary for beat in source.beats} == {IRONROOT, DISARM, DRAGON}
    assert all(beat.gm_action is None for beat in source.beats)
    assert source.recomposed_from_run_id is None
    assert source.previous_summary is None

    # The session: new summary, status done, pointing at the new run.
    assert confirmed_session.summary == PROSE
    assert confirmed_session.summary_recompose_status == "done"
    assert confirmed_session.summary_recompose_error is None
    assert confirmed_session.summary_recompose_run_id == new.id
    # Changed after the fact, like a hand edit: fan out, but not first-time.
    assert fanout == [False]


async def test_a_failure_leaves_the_summary_untouched_and_says_so(
    db, confirmed_session, gm_user, llm, fanout, monkeypatch
):
    fake = LlmFake(provider="llamacpp", status_code=500, error_body="model crashed")
    install_transport(monkeypatch, fake.handler)
    run = await _seed(db, confirmed_session, _three_events())

    await _run_job(db, confirmed_session, run, _corrections(run), gm_user=gm_user)

    assert confirmed_session.summary == "The model's own summary."
    assert confirmed_session.summary_recompose_status == "failed"
    assert "500" in confirmed_session.summary_recompose_error
    runs = await session_beat_service.list_runs(db, confirmed_session.id)
    assert len(runs) == 1
    assert fanout == []


async def test_no_llm_configured_is_a_visible_failure(
    db, confirmed_session, gm_user, fanout, monkeypatch
):
    async def _none(db, campaign_id=None):
        return None

    monkeypatch.setattr("app.services.settings_service.get_llm_config", _none)
    run = await _seed(db, confirmed_session, _three_events())

    await _run_job(db, confirmed_session, run, [], gm_user=gm_user)

    assert confirmed_session.summary_recompose_status == "failed"
    assert "Admin → Bot Settings" in confirmed_session.summary_recompose_error
    assert confirmed_session.summary == "The model's own summary."


async def test_a_superseded_job_writes_nothing(
    db, confirmed_session, gm_user, llm, fanout, wire
):
    """A GM retried over a stale job; the old worker must not win."""
    run = await _seed(db, confirmed_session, _three_events())
    first = summary_recompose_service.mark_pending(confirmed_session)
    confirmed_session.summary_recompose_requested_at = first + timedelta(minutes=31)
    await db.commit()

    await summary_recompose_service.run_recompose(
        db,
        session_id=confirmed_session.id,
        source_run_id=run.id,
        corrections=[],
        corrected_by_id=gm_user.id,
        requested_at=first,
        expected_latest_run_id=run.id,
    )

    assert confirmed_session.summary_recompose_status == "pending"
    assert confirmed_session.summary == "The model's own summary."
    assert len(await session_beat_service.list_runs(db, confirmed_session.id)) == 1


async def test_a_reprocess_that_finished_meanwhile_is_not_overwritten(
    db, confirmed_session, gm_user, llm, fanout, wire
):
    run = await _seed(db, confirmed_session, _three_events())
    requested_at = summary_recompose_service.mark_pending(confirmed_session)
    await db.commit()
    # An admin reprocess lands while the compose is running.
    await _seed(
        db,
        confirmed_session,
        [_validation(DISARM, t=25)],
        summary="The reprocessed summary.",
    )

    await summary_recompose_service.run_recompose(
        db,
        session_id=confirmed_session.id,
        source_run_id=run.id,
        corrections=[],
        corrected_by_id=gm_user.id,
        requested_at=requested_at,
        expected_latest_run_id=run.id,
    )

    assert confirmed_session.summary == "The reprocessed summary."
    assert confirmed_session.summary_recompose_status == "failed"
    assert "summarised again" in confirmed_session.summary_recompose_error
    assert len(await session_beat_service.list_runs(db, confirmed_session.id)) == 2


async def test_the_celery_task_runs_the_job(
    db, confirmed_session, gm_user, llm, fanout, wire
):
    run = await _seed(db, confirmed_session, _three_events())
    requested_at = summary_recompose_service.mark_pending(confirmed_session)
    await db.commit()

    with patch("app.database.task_session", lambda: _yield_db(db)):
        await reminder_tasks._recompose_session_summary_async(
            str(confirmed_session.id),
            str(run.id),
            _corrections(run),
            str(gm_user.id),
            requested_at.isoformat(),
            str(run.id),
        )

    assert confirmed_session.summary_recompose_status == "done"
    assert confirmed_session.summary == PROSE


# ── 3. The endpoint: who, what, and when ─────────────────────────────────────


def _url(session, run, suffix="recompose"):
    return f"/api/sessions/{session.id}/summarisation-runs/{run.id}/{suffix}"


async def test_the_gm_queues_a_recompose_and_can_read_its_status(
    gm_client, db, confirmed_session, queued
):
    run = await _seed(db, confirmed_session, _three_events())

    r = await gm_client.post(
        _url(confirmed_session, run), json={"corrections": _corrections(run)}
    )

    assert r.status_code == 202, r.text
    assert r.json()["status"] == "pending"
    assert r.json()["stale"] is False
    (args,) = queued
    assert args[0] == str(confirmed_session.id)
    assert args[1] == str(run.id)
    assert {c["action"] for c in args[2]} == {"strike", "rewrite"}
    assert args[5] == str(run.id)

    status = await gm_client.get(
        f"/api/sessions/{confirmed_session.id}/summary-recompose"
    )
    assert status.status_code == 200
    assert status.json()["status"] == "pending"
    assert status.json()["requested_at"] is not None
    assert status.json()["run_id"] is None


async def test_an_empty_list_is_a_plain_regenerate(
    gm_client, db, confirmed_session, queued
):
    run = await _seed(db, confirmed_session, _three_events())

    r = await gm_client.post(_url(confirmed_session, run), json={"corrections": []})

    assert r.status_code == 202
    assert queued[0][2] == []


async def test_a_player_can_do_none_of_it(
    player_client, db, campaign, confirmed_session, player_user, queued
):
    """GM-only at the HTTP layer, for a member who is not the GM."""
    await _add_player(db, campaign, player_user)
    run = await _seed(db, confirmed_session, _three_events())
    run.previous_summary = "Something to restore."
    await db.commit()

    recompose = await player_client.post(
        _url(confirmed_session, run), json={"corrections": []}
    )
    status = await player_client.get(
        f"/api/sessions/{confirmed_session.id}/summary-recompose"
    )
    restore = await player_client.post(
        _url(confirmed_session, run, "restore-previous-summary")
    )

    assert recompose.status_code == 403
    assert status.status_code == 403
    assert restore.status_code == 403
    assert queued == []
    assert confirmed_session.summary == "The model's own summary."


@pytest.mark.parametrize(
    "build, needle",
    [
        (
            lambda run, other: [{"beat_id": other, "action": "strike"}],
            "not part of this summarisation run",
        ),
        (
            lambda run, other: [
                {"beat_id": _beat_id(run, DRAGON), "action": "strike"},
                {"beat_id": _beat_id(run, DRAGON), "action": "strike"},
            ],
            "more than once",
        ),
        (
            lambda run, other: [
                {"beat_id": _beat_id(run, DRAGON), "action": "rewrite", "summary": "  "}
            ],
            "needs its corrected text",
        ),
        (
            lambda run, other: [
                {
                    "beat_id": _beat_id(run, DRAGON),
                    "action": "rewrite",
                    "summary": "x" * 501,
                }
            ],
            "500 characters",
        ),
        (
            lambda run, other: [
                {"beat_id": _beat_id(run, DRAGON), "action": "strike", "summary": "no"}
            ],
            "takes no replacement text",
        ),
        (
            lambda run, other: [
                {"beat_id": _beat_id(run, summary), "action": "strike"}
                for summary in (IRONROOT, DISARM, DRAGON)
            ],
            "Nothing would be left",
        ),
    ],
    ids=["foreign", "duplicate", "empty", "too-long", "strike-text", "all-struck"],
)
async def test_corrections_the_run_cannot_take_are_refused(
    gm_client, db, confirmed_session, queued, build, needle
):
    run = await _seed(db, confirmed_session, _three_events())
    # A beat from a different run of the same session: real, but not this run's.
    other = await _seed(db, confirmed_session, [_validation(DISARM, t=25)])
    foreign = str(other.beats[0].id)

    r = await gm_client.post(
        _url(confirmed_session, run), json={"corrections": build(run, foreign)}
    )

    assert r.status_code == 422, r.text
    assert needle in r.json()["detail"]
    assert queued == []
    assert confirmed_session.summary_recompose_status is None


async def test_an_unknown_action_is_refused(gm_client, db, confirmed_session, queued):
    run = await _seed(db, confirmed_session, _three_events())

    r = await gm_client.post(
        _url(confirmed_session, run),
        json={"corrections": [{"beat_id": _beat_id(run, DRAGON), "action": "delete"}]},
    )

    assert r.status_code == 422
    assert queued == []


async def test_another_sessions_run_is_not_found(
    gm_client, db, confirmed_session, ready_audio_session, queued
):
    other = await _seed(db, ready_audio_session, _three_events())

    r = await gm_client.post(_url(confirmed_session, other), json={"corrections": []})

    assert r.status_code == 404
    assert queued == []


async def test_a_second_request_while_one_is_running_is_refused(
    gm_client, db, confirmed_session, queued
):
    run = await _seed(db, confirmed_session, _three_events())
    first = await gm_client.post(_url(confirmed_session, run), json={"corrections": []})
    assert first.status_code == 202

    second = await gm_client.post(
        _url(confirmed_session, run), json={"corrections": []}
    )

    assert second.status_code == 409
    assert "already being regenerated" in second.json()["detail"]
    assert len(queued) == 1


async def test_a_pending_job_with_no_stamp_counts_as_running(
    gm_client, db, confirmed_session, queued
):
    run = await _seed(db, confirmed_session, _three_events())
    confirmed_session.summary_recompose_status = "pending"
    confirmed_session.summary_recompose_requested_at = None
    await db.commit()

    r = await gm_client.post(_url(confirmed_session, run), json={"corrections": []})

    assert r.status_code == 409


async def test_a_stale_pending_job_can_be_retried(
    gm_client, db, confirmed_session, queued
):
    run = await _seed(db, confirmed_session, _three_events())
    confirmed_session.summary_recompose_status = "pending"
    confirmed_session.summary_recompose_requested_at = datetime.now(timezone.utc) - (
        summary_recompose_service.RECOMPOSE_STALE_AFTER + timedelta(minutes=1)
    )
    await db.commit()

    status = await gm_client.get(
        f"/api/sessions/{confirmed_session.id}/summary-recompose"
    )
    assert status.json()["stale"] is True

    r = await gm_client.post(_url(confirmed_session, run), json={"corrections": []})

    assert r.status_code == 202
    assert len(queued) == 1


async def test_an_approved_summary_can_be_regenerated_because_it_can_be_edited(
    gm_client, db, confirmed_session, gm_user, queued
):
    """The approval rule, mirrored rather than invented.

    ``PATCH /sessions/{id}`` lets a GM hand-edit an approved summary without
    withdrawing approval — withdrawal is what reposts it to Discord (#416), not
    what unlocks it. Both halves are pinned here, so a later decision to lock
    approved summaries has to change the two together.
    """
    run = await _seed(db, confirmed_session, _three_events())
    confirmed_session.content_approved_at = datetime.now(timezone.utc)
    confirmed_session.content_approved_by_id = gm_user.id
    await db.commit()
    # `updated_at` is server-generated on UPDATE, so the flush above expired it;
    # read it back rather than lazy-loading it outside the event loop.
    await db.refresh(confirmed_session, ["updated_at"])

    with patch(
        "app.services.summary_events.on_session_summary_available",
        lambda *a, **k: set(),
    ):
        edit = await gm_client.patch(
            f"/api/sessions/{confirmed_session.id}",
            json={
                "summary": "Edited by hand.",
                "expected_updated_at": confirmed_session.updated_at.isoformat(),
            },
        )
    assert edit.status_code == 200, edit.text

    r = await gm_client.post(_url(confirmed_session, run), json={"corrections": []})

    assert r.status_code == 202


async def test_a_broker_that_will_not_take_the_job_is_a_503_and_a_failed_status(
    gm_client, db, confirmed_session, monkeypatch
):
    def _refuse(*args):
        raise ConnectionError("broker down")

    monkeypatch.setattr(reminder_tasks.recompose_session_summary, "delay", _refuse)
    run = await _seed(db, confirmed_session, _three_events())

    r = await gm_client.post(_url(confirmed_session, run), json={"corrections": []})

    assert r.status_code == 503
    assert confirmed_session.summary_recompose_status == "failed"
    assert "broker" in confirmed_session.summary_recompose_error
    assert confirmed_session.summary == "The model's own summary."


# ── 4. Restoring the summary from before ─────────────────────────────────────


async def test_the_summary_from_before_can_be_restored(
    gm_client, db, confirmed_session, gm_user, llm, fanout, wire
):
    run = await _seed(db, confirmed_session, _three_events())
    await _run_job(db, confirmed_session, run, _corrections(run), gm_user=gm_user)
    new = await session_beat_service.latest_run(db, confirmed_session.id)
    assert confirmed_session.summary == PROSE

    r = await gm_client.post(_url(confirmed_session, new, "restore-previous-summary"))

    assert r.status_code == 200, r.text
    assert confirmed_session.summary == "The model's own summary."
    # The run is not changed by restoring from it.
    assert new.previous_summary == "The model's own summary."
    assert fanout == [False, False]


async def test_a_pipeline_run_has_nothing_to_restore(gm_client, db, confirmed_session):
    run = await _seed(db, confirmed_session, _three_events())

    r = await gm_client.post(_url(confirmed_session, run, "restore-previous-summary"))

    assert r.status_code == 404
    assert confirmed_session.summary == "The model's own summary."


async def test_restoring_waits_for_a_running_regenerate(
    gm_client, db, confirmed_session
):
    run = await _seed(db, confirmed_session, _three_events())
    run.previous_summary = "An older summary."
    summary_recompose_service.mark_pending(confirmed_session)
    await db.commit()

    r = await gm_client.post(_url(confirmed_session, run, "restore-previous-summary"))

    assert r.status_code == 409
    assert confirmed_session.summary == "The model's own summary."


# ── 5. Who sees what afterwards ──────────────────────────────────────────────


async def test_a_player_sees_the_corrected_text_and_never_a_struck_event(
    player_client,
    db,
    campaign,
    confirmed_session,
    player_user,
    gm_user,
    llm,
    fanout,
    wire,
):
    await _add_player(db, campaign, player_user)
    run = await _seed(db, confirmed_session, _three_events())
    await _run_job(db, confirmed_session, run, _corrections(run), gm_user=gm_user)

    r = await player_client.get(f"/api/sessions/{confirmed_session.id}/event-log")

    assert r.status_code == 200
    events = r.json()["events"]
    assert [event["summary"] for event in events] == [CORRECTED, DISARM]
    assert all(event["gm_action"] is None for event in events)
    assert all(event["original_summary"] is None for event in events)
    # Not anywhere in the payload: not the struck event, not the words it replaced.
    assert DRAGON not in r.text
    assert IRONROOT not in r.text


async def test_the_gm_sees_what_was_struck_and_what_each_correction_replaced(
    gm_client, db, confirmed_session, gm_user, llm, fanout, wire
):
    run = await _seed(db, confirmed_session, _three_events())
    await _run_job(db, confirmed_session, run, _corrections(run), gm_user=gm_user)

    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}/event-log")

    events = {event["summary"]: event for event in r.json()["events"]}
    assert set(events) == {CORRECTED, DISARM, DRAGON}
    assert events[DRAGON]["gm_action"] == "struck"
    assert events[CORRECTED]["gm_action"] == "rewritten"
    assert events[CORRECTED]["original_summary"] == IRONROOT
    assert events[DISARM]["gm_action"] is None
    assert all(event["beat_id"] for event in events.values())


async def test_a_struck_event_the_validator_rejected_stays_out_of_the_gms_log(
    gm_client, db, confirmed_session, gm_user, llm, fanout, wire
):
    """Struck or not, the log lists only what it would have listed before."""
    run = await _seed(
        db,
        confirmed_session,
        [
            _validation(DISARM, t=25),
            _validation(DRAGON, t=120, problems=("cites 07:00:00",)),
        ],
    )
    await _run_job(
        db,
        confirmed_session,
        run,
        [{"beat_id": _beat_id(run, DRAGON), "action": "strike"}],
        gm_user=gm_user,
    )

    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}/event-log")

    assert [event["summary"] for event in r.json()["events"]] == [DISARM]


async def test_the_run_detail_carries_the_corrections_and_their_provenance(
    gm_client, db, confirmed_session, gm_user, llm, fanout, wire
):
    run = await _seed(db, confirmed_session, _three_events())
    await _run_job(db, confirmed_session, run, _corrections(run), gm_user=gm_user)

    r = await gm_client.get(
        f"/api/sessions/{confirmed_session.id}/summarisation-runs/latest"
    )

    body = r.json()
    assert body["recomposed_from_run_id"] == str(run.id)
    assert body["corrected_by_id"] == str(gm_user.id)
    assert body["previous_summary"] == "The model's own summary."
    actions = {beat["summary"]: beat["gm_action"] for beat in body["beats"]}
    assert actions == {CORRECTED: "rewritten", DISARM: None, DRAGON: "struck"}
    # A struck event anchors nothing in the summary.
    assert [anchor["summary"] for anchor in body["anchors"]] == [CORRECTED, DISARM]


# ── 6. The migration ─────────────────────────────────────────────────────────


def _scripts():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend_root = Path(__file__).resolve().parent.parent
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    return ScriptDirectory.from_config(config)


def test_this_migration_is_the_one_head_and_chains_on_the_previous_one():
    """The tip of the chain, pinned here until the next migration lands."""
    assert list(_scripts().get_heads()) == ["9e0f1a2b3c4d"]
    assert _scripts().get_revision("9e0f1a2b3c4d").down_revision == "8d9e0f1a2b3c"


def test_the_migration_is_raw_ddl_with_the_constraints_it_promises():
    source = (
        Path(__file__).resolve().parent.parent
        / "alembic"
        / "versions"
        / "9e0f1a2b3c4d_summary_corrections_and_recompose.py"
    ).read_text(encoding="utf-8")

    assert "CHECK (gm_action IN ('struck', 'rewritten'))" in source
    assert "ADD COLUMN gm_original_summary TEXT" in source
    assert "ADD COLUMN recomposed_from_run_id UUID" in source
    assert "REFERENCES summarisation_runs(id) ON DELETE SET NULL" in source
    assert "REFERENCES users(id) ON DELETE SET NULL" in source
    assert "ADD COLUMN previous_summary TEXT" in source
    assert "CHECK (summary_recompose_status IN ('pending', 'done', 'failed'))" in source
    # Deliberately no foreign key back to summarisation_runs from sessions.
    assert 'ADD COLUMN summary_recompose_run_id UUID")' in source
    assert "sa.Enum(" not in source


async def test_the_constraints_hold_in_the_database(db, confirmed_session):
    """The model declares the same CHECKs, so the test schema enforces them.

    Raw UPDATEs, each in its own savepoint, rather than dirtying ORM objects:
    a failed flush leaves the attribute dirty, and the next flush anywhere in
    the test would try the bad value again.
    """
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    run = await _seed(db, confirmed_session, [_validation(DISARM, t=25)])
    beat_id = run.beats[0].id

    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            await db.execute(
                text(
                    "UPDATE sessions SET summary_recompose_status = 'running' WHERE id = :id"
                ),
                {"id": confirmed_session.id},
            )
    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            await db.execute(
                text("UPDATE session_beats SET gm_action = 'deleted' WHERE id = :id"),
                {"id": beat_id},
            )
    # And the values the code writes are accepted.
    async with db.begin_nested():
        await db.execute(
            text("UPDATE session_beats SET gm_action = 'struck' WHERE id = :id"),
            {"id": beat_id},
        )
        await db.execute(
            text(
                "UPDATE sessions SET summary_recompose_status = 'done' WHERE id = :id"
            ),
            {"id": confirmed_session.id},
        )


async def test_nothing_about_a_pipeline_run_changes(db, confirmed_session):
    """Every new column is NULL on a run process_audio records."""
    run = await _seed(db, confirmed_session, _three_events())

    row = await db.scalar(select(SummarisationRun).where(SummarisationRun.id == run.id))
    assert row.recomposed_from_run_id is None
    assert row.corrected_by_id is None
    assert row.previous_summary is None
    assert all(beat.gm_action is None for beat in row.beats)
    assert all(beat.gm_original_summary is None for beat in row.beats)
