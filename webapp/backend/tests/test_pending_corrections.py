"""Saved corrections: the pending set survives a reload (D31).

A GM's strikes, rewrites, relabels and emphases used to live in the page until
Regenerate. These tests are about the server's half of keeping them:

* the set is saved per beat, read back whole, and discarded at once;
* every save is checked against the rules a regenerate applies, so the saved
  set is always one a regenerate would take;
* a newer run makes the set *stale* — seen, discardable, not added to;
* ``use_pending`` hands the saved set to the job, which deletes it on success
  and keeps it on failure, because "the summary was not changed" has to mean
  the corrections were not lost either;
* all of it is the GM's alone.
"""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models.campaign import CampaignMember, MemberRole
from app.models.session_pending_correction import SessionPendingCorrection
from app.services import session_beat_service, summary_recompose_service
from app.tasks import recording_tasks
from tests.conformance.stubs import LlmFake, install_transport
from tests.test_summary_recompose import (
    CORRECTED,
    DISARM,
    DRAGON,
    IRONROOT,
    LLAMACPP,
    PROSE,
    _beat_id,
    _seed,
    _three_events,
    _validation,
)


def _url(session, suffix=""):
    return f"/api/sessions/{session.id}/pending-corrections{suffix}"


def _recompose_url(session, run):
    return f"/api/sessions/{session.id}/summarisation-runs/{run.id}/recompose"


async def _rows(db, session):
    result = await db.scalars(
        select(SessionPendingCorrection)
        .where(SessionPendingCorrection.session_id == session.id)
        .order_by(SessionPendingCorrection.created_at)
    )
    return list(result.all())


@pytest.fixture
def llm(monkeypatch):
    async def _config(db, campaign_id=None):
        return LLAMACPP

    monkeypatch.setattr("app.services.settings_service.get_llm_config", _config)
    return LLAMACPP


@pytest.fixture
def fanout(monkeypatch):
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
        recording_tasks.recompose_session_summary,
        "delay",
        lambda *args: calls.append(args),
    )
    return calls


@pytest.fixture
def wire(monkeypatch):
    fake = LlmFake(provider="llamacpp", text=PROSE)
    install_transport(monkeypatch, fake.handler)
    return fake


# ── 1. Save, read, undo, discard ─────────────────────────────────────────────


async def test_a_gm_saves_corrections_reads_them_back_and_discards_them(
    gm_client, db, confirmed_session, gm_user
):
    run = await _seed(db, confirmed_session, _three_events())
    dragon, ironroot = _beat_id(run, DRAGON), _beat_id(run, IRONROOT)

    first = await gm_client.put(
        _url(confirmed_session, f"/{dragon}"),
        json={"corrections": [{"action": "strike"}]},
    )
    second = await gm_client.put(
        _url(confirmed_session, f"/{ironroot}"),
        json={"corrections": [{"action": "rewrite", "summary": f"  {CORRECTED} "}]},
    )

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    body = (await gm_client.get(_url(confirmed_session))).json()
    assert body["base_run_id"] == str(run.id)
    assert body["stale"] is False
    assert [(c["beat_id"], c["action"], c["summary"]) for c in body["corrections"]] == [
        (dragon, "strike", None),
        (ironroot, "rewrite", CORRECTED),
    ]
    for correction in body["corrections"]:
        assert correction["created_by"] == {"id": str(gm_user.id), "name": "Test GM"}
        assert correction["created_at"]
    assert body["updated_at"] == max(c["updated_at"] for c in body["corrections"])
    # The PUT answers with the whole set, so the page needs no second request.
    assert second.json()["corrections"] == body["corrections"]

    discard = await gm_client.delete(_url(confirmed_session))

    assert discard.status_code == 204
    assert (await gm_client.get(_url(confirmed_session))).json() == {
        "base_run_id": None,
        "stale": False,
        "corrections": [],
        "updated_at": None,
    }
    assert await _rows(db, confirmed_session) == []


async def test_nothing_saved_reads_as_an_empty_set(gm_client, db, confirmed_session):
    r = await gm_client.get(_url(confirmed_session))

    assert r.status_code == 200
    assert r.json()["corrections"] == [] and r.json()["base_run_id"] is None


async def test_an_empty_list_clears_the_beat_which_is_undo(
    gm_client, db, confirmed_session
):
    run = await _seed(db, confirmed_session, _three_events())
    dragon, disarm = _beat_id(run, DRAGON), _beat_id(run, DISARM)
    await gm_client.put(
        _url(confirmed_session, f"/{dragon}"),
        json={"corrections": [{"action": "strike"}]},
    )
    await gm_client.put(
        _url(confirmed_session, f"/{disarm}"),
        json={"corrections": [{"action": "emphasise"}]},
    )

    r = await gm_client.put(
        _url(confirmed_session, f"/{dragon}"), json={"corrections": []}
    )

    assert r.status_code == 200
    assert [(c["beat_id"], c["action"]) for c in r.json()["corrections"]] == [
        (disarm, "emphasise")
    ]


async def test_a_save_replaces_the_beats_set_and_keeps_what_did_not_change(
    gm_client, db, confirmed_session
):
    """A correction nobody touched keeps its maker and its time ("Made this
    morning")."""
    run = await _seed(db, confirmed_session, _three_events())
    disarm = _beat_id(run, DISARM)
    await gm_client.put(
        _url(confirmed_session, f"/{disarm}"),
        json={
            "corrections": [
                {"action": "emphasise"},
                {"action": "rewrite", "summary": "Kira disarmed it quietly"},
            ]
        },
    )
    (emphasis,) = [
        r for r in await _rows(db, confirmed_session) if r.action == "emphasise"
    ]
    kept_at = emphasis.created_at

    r = await gm_client.put(
        _url(confirmed_session, f"/{disarm}"),
        json={
            "corrections": [
                {"action": "emphasise"},
                {"action": "relabel", "kind": "combat"},
            ]
        },
    )

    assert r.status_code == 200, r.text
    rows = {row.action: row for row in await _rows(db, confirmed_session)}
    assert set(rows) == {"emphasise", "relabel"}
    assert rows["emphasise"].id == emphasis.id
    assert rows["emphasise"].created_at == kept_at
    assert rows["relabel"].kind == "combat"


# ── 2. Every save is one a regenerate would accept ───────────────────────────


@pytest.mark.parametrize(
    "corrections, needle",
    [
        ([{"action": "strike"}, {"action": "rewrite", "summary": "x"}], "no other"),
        ([{"action": "strike"}, {"action": "strike"}], "more than once"),
        ([{"action": "rewrite", "summary": "  "}], "needs its corrected text"),
        ([{"action": "rewrite", "summary": "x" * 501}], "500 characters"),
        ([{"action": "strike", "summary": "no"}], "takes no replacement text"),
        ([{"action": "unemphasise"}], "not emphasised"),
    ],
    ids=["strike-and-rewrite", "twice", "empty", "too-long", "strike-text", "unemph"],
)
async def test_a_combination_a_regenerate_would_refuse_is_a_422(
    gm_client, db, confirmed_session, corrections, needle
):
    run = await _seed(db, confirmed_session, _three_events())

    r = await gm_client.put(
        _url(confirmed_session, f"/{_beat_id(run, DRAGON)}"),
        json={"corrections": corrections},
    )

    assert r.status_code == 422, r.text
    assert needle in r.json()["detail"]
    assert await _rows(db, confirmed_session) == []


async def test_the_whole_set_is_checked_not_just_the_beat_being_saved(
    gm_client, db, confirmed_session
):
    """Striking the last narratable event is refused on the save that does it."""
    run = await _seed(db, confirmed_session, _three_events())
    for summary in (IRONROOT, DISARM):
        ok = await gm_client.put(
            _url(confirmed_session, f"/{_beat_id(run, summary)}"),
            json={"corrections": [{"action": "strike"}]},
        )
        assert ok.status_code == 200

    r = await gm_client.put(
        _url(confirmed_session, f"/{_beat_id(run, DRAGON)}"),
        json={"corrections": [{"action": "strike"}]},
    )

    assert r.status_code == 422
    assert "Nothing would be left" in r.json()["detail"]
    assert len(await _rows(db, confirmed_session)) == 2


async def test_a_beat_from_another_run_is_refused(gm_client, db, confirmed_session):
    await _seed(db, confirmed_session, _three_events())
    older = await session_beat_service.latest_run(db, confirmed_session.id)
    foreign = older.beats[0].id
    await _seed(db, confirmed_session, [_validation(DISARM, t=25)])

    r = await gm_client.put(
        _url(confirmed_session, f"/{foreign}"),
        json={"corrections": [{"action": "emphasise"}]},
    )

    assert r.status_code == 422
    assert "isn't part of this summary run" in r.json()["detail"]


async def test_an_unknown_action_is_refused(gm_client, db, confirmed_session):
    run = await _seed(db, confirmed_session, _three_events())

    r = await gm_client.put(
        _url(confirmed_session, f"/{_beat_id(run, DRAGON)}"),
        json={"corrections": [{"action": "delete"}]},
    )

    assert r.status_code == 422


async def test_a_session_never_summarised_has_nothing_to_correct(
    gm_client, db, confirmed_session
):
    r = await gm_client.put(
        _url(confirmed_session, f"/{uuid.uuid4()}"),
        json={"corrections": [{"action": "strike"}]},
    )

    assert r.status_code == 404


async def test_saving_waits_for_a_running_regenerate(gm_client, db, confirmed_session):
    run = await _seed(db, confirmed_session, _three_events())
    summary_recompose_service.mark_pending(confirmed_session)
    await db.commit()

    r = await gm_client.put(
        _url(confirmed_session, f"/{_beat_id(run, DRAGON)}"),
        json={"corrections": [{"action": "strike"}]},
    )

    assert r.status_code == 409
    assert "Wayside Table is regenerating the summary" in r.json()["detail"]


# ── 3. Stale: summarised again since ─────────────────────────────────────────


async def test_a_newer_run_makes_the_set_stale_and_it_can_only_be_taken_away(
    gm_client, db, confirmed_session
):
    run = await _seed(db, confirmed_session, _three_events())
    dragon, disarm = _beat_id(run, DRAGON), _beat_id(run, DISARM)
    await gm_client.put(
        _url(confirmed_session, f"/{dragon}"),
        json={"corrections": [{"action": "strike"}]},
    )
    await gm_client.put(
        _url(confirmed_session, f"/{disarm}"),
        json={"corrections": [{"action": "emphasise"}]},
    )
    # An admin reprocess, say: a new run the corrections were not made against.
    reprocessed = await _seed(db, confirmed_session, _three_events())

    body = (await gm_client.get(_url(confirmed_session))).json()
    assert body["stale"] is True
    assert body["base_run_id"] == str(run.id)
    assert len(body["corrections"]) == 2

    added = await gm_client.put(
        _url(confirmed_session, f"/{_beat_id(reprocessed, IRONROOT)}"),
        json={"corrections": [{"action": "strike"}]},
    )
    assert added.status_code == 409
    assert "older summary" in added.json()["detail"]

    cleared = await gm_client.put(
        _url(confirmed_session, f"/{dragon}"), json={"corrections": []}
    )
    assert cleared.status_code == 200
    assert [c["beat_id"] for c in cleared.json()["corrections"]] == [disarm]

    assert (await gm_client.delete(_url(confirmed_session))).status_code == 204
    fresh = await gm_client.put(
        _url(confirmed_session, f"/{_beat_id(reprocessed, IRONROOT)}"),
        json={"corrections": [{"action": "strike"}]},
    )
    assert fresh.status_code == 200
    assert fresh.json()["base_run_id"] == str(reprocessed.id)
    assert fresh.json()["stale"] is False


# ── 4. Regenerating from the saved set ───────────────────────────────────────


async def _save_two(gm_client, session, run):
    await gm_client.put(
        _url(session, f"/{_beat_id(run, DRAGON)}"),
        json={"corrections": [{"action": "strike"}]},
    )
    await gm_client.put(
        _url(session, f"/{_beat_id(run, IRONROOT)}"),
        json={"corrections": [{"action": "rewrite", "summary": CORRECTED}]},
    )


async def test_use_pending_queues_the_saved_set_with_its_ids(
    gm_client, db, confirmed_session, queued
):
    run = await _seed(db, confirmed_session, _three_events())
    await _save_two(gm_client, confirmed_session, run)
    rows = await _rows(db, confirmed_session)

    r = await gm_client.post(
        _recompose_url(confirmed_session, run), json={"use_pending": True}
    )

    assert r.status_code == 202, r.text
    (args,) = queued
    assert {(c["beat_id"], c["action"], c["summary"]) for c in args[2]} == {
        (_beat_id(run, DRAGON), "strike", None),
        (_beat_id(run, IRONROOT), "rewrite", CORRECTED),
    }
    assert sorted(args[6]) == sorted(str(row.id) for row in rows)
    # Queued is not applied: the rows stay until the job succeeds.
    assert len(await _rows(db, confirmed_session)) == 2


async def test_a_list_in_the_body_leaves_the_saved_set_alone(
    gm_client, db, confirmed_session, queued
):
    """The old page's request, unchanged."""
    run = await _seed(db, confirmed_session, _three_events())
    await _save_two(gm_client, confirmed_session, run)

    r = await gm_client.post(
        _recompose_url(confirmed_session, run),
        json={
            "corrections": [{"beat_id": _beat_id(run, DISARM), "action": "emphasise"}]
        },
    )

    assert r.status_code == 202
    assert queued[0][6] is None
    assert [c["action"] for c in queued[0][2]] == ["emphasise"]


async def test_use_pending_and_a_list_together_are_refused(
    gm_client, db, confirmed_session, queued
):
    run = await _seed(db, confirmed_session, _three_events())
    await _save_two(gm_client, confirmed_session, run)

    r = await gm_client.post(
        _recompose_url(confirmed_session, run),
        json={
            "use_pending": True,
            "corrections": [{"beat_id": _beat_id(run, DISARM), "action": "emphasise"}],
        },
    )

    assert r.status_code == 422
    assert "not both" in r.json()["detail"]
    assert queued == []


async def test_use_pending_with_nothing_saved_is_refused(
    gm_client, db, confirmed_session, queued
):
    run = await _seed(db, confirmed_session, _three_events())

    r = await gm_client.post(
        _recompose_url(confirmed_session, run), json={"use_pending": True}
    )

    assert r.status_code == 422
    assert "no saved corrections" in r.json()["detail"]
    assert queued == []
    assert confirmed_session.summary_recompose_status is None


async def test_use_pending_on_a_stale_set_is_refused(
    gm_client, db, confirmed_session, queued
):
    run = await _seed(db, confirmed_session, _three_events())
    await _save_two(gm_client, confirmed_session, run)
    newer = await _seed(db, confirmed_session, _three_events())

    against_old = await gm_client.post(
        _recompose_url(confirmed_session, run), json={"use_pending": True}
    )
    against_new = await gm_client.post(
        _recompose_url(confirmed_session, newer), json={"use_pending": True}
    )

    assert against_old.status_code == 409
    assert against_new.status_code == 409
    assert "older summary" in against_new.json()["detail"]
    assert queued == []


async def test_the_job_deletes_the_applied_corrections_when_it_succeeds(
    gm_client, db, confirmed_session, gm_user, llm, fanout, wire, same_task_session
):
    run = await _seed(db, confirmed_session, _three_events())
    await _save_two(gm_client, confirmed_session, run)
    applied = await _rows(db, confirmed_session)
    # Saved after the regenerate was asked for, so not part of it: it must
    # survive the job, by id, rather than be swept up with the rest.
    late = SessionPendingCorrection(
        session_id=confirmed_session.id,
        base_run_id=run.id,
        beat_id=uuid.UUID(_beat_id(run, DISARM)),
        action="emphasise",
        created_by=gm_user.id,
    )
    db.add(late)
    await db.commit()
    requested_at = summary_recompose_service.mark_pending(confirmed_session)
    await db.commit()

    await recording_tasks._recompose_session_summary_async(
        str(confirmed_session.id),
        str(run.id),
        [c.as_payload() for c in _as_corrections(applied)],
        str(gm_user.id),
        requested_at.isoformat(),
        str(run.id),
        [str(row.id) for row in applied],
    )

    assert confirmed_session.summary_recompose_status == "done"
    assert confirmed_session.summary == PROSE
    assert [row.id for row in await _rows(db, confirmed_session)] == [late.id]


async def test_a_failed_regenerate_keeps_the_saved_corrections(
    gm_client,
    db,
    confirmed_session,
    gm_user,
    llm,
    fanout,
    monkeypatch,
    same_task_session,
):
    """The page says "The summary was not changed", and neither was the GM's
    work."""
    fake = LlmFake(provider="llamacpp", status_code=500, error_body="model crashed")
    install_transport(monkeypatch, fake.handler)
    run = await _seed(db, confirmed_session, _three_events())
    await _save_two(gm_client, confirmed_session, run)
    applied = await _rows(db, confirmed_session)
    requested_at = summary_recompose_service.mark_pending(confirmed_session)
    await db.commit()

    await recording_tasks._recompose_session_summary_async(
        str(confirmed_session.id),
        str(run.id),
        [c.as_payload() for c in _as_corrections(applied)],
        str(gm_user.id),
        requested_at.isoformat(),
        str(run.id),
        [str(row.id) for row in applied],
    )

    assert confirmed_session.summary_recompose_status == "failed"
    assert confirmed_session.summary == "The model's own summary."
    assert {row.id for row in await _rows(db, confirmed_session)} == {
        row.id for row in applied
    }


async def test_a_regenerate_that_finds_a_newer_run_keeps_them_too(
    gm_client, db, confirmed_session, gm_user, llm, fanout, wire
):
    run = await _seed(db, confirmed_session, _three_events())
    await _save_two(gm_client, confirmed_session, run)
    applied = await _rows(db, confirmed_session)
    requested_at = summary_recompose_service.mark_pending(confirmed_session)
    await db.commit()
    await _seed(
        db, confirmed_session, _three_events(), summary="The reprocessed summary."
    )

    await summary_recompose_service.run_recompose(
        db,
        session_id=confirmed_session.id,
        source_run_id=run.id,
        corrections=[c.as_payload() for c in _as_corrections(applied)],
        corrected_by_id=gm_user.id,
        requested_at=requested_at,
        expected_latest_run_id=run.id,
        pending_correction_ids=[row.id for row in applied],
    )

    assert confirmed_session.summary_recompose_status == "failed"
    assert len(await _rows(db, confirmed_session)) == 2


def _as_corrections(rows):
    from app.services import pending_corrections_service

    return pending_corrections_service.as_corrections(rows)


async def test_a_task_queued_before_saved_corrections_existed_still_runs(
    db, confirmed_session, gm_user, llm, fanout, wire, same_task_session
):
    """The seventh argument is optional: a message from the release before."""
    run = await _seed(db, confirmed_session, _three_events())
    requested_at = summary_recompose_service.mark_pending(confirmed_session)
    await db.commit()

    await recording_tasks._recompose_session_summary_async(
        str(confirmed_session.id),
        str(run.id),
        [],
        str(gm_user.id),
        requested_at.isoformat(),
        str(run.id),
    )

    assert confirmed_session.summary_recompose_status == "done"


# ── 5. The GM's alone ────────────────────────────────────────────────────────


async def test_a_player_can_do_none_of_it(
    player_client, db, campaign, confirmed_session, player_user
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.commit()
    run = await _seed(db, confirmed_session, _three_events())
    beat = _beat_id(run, DRAGON)

    read = await player_client.get(_url(confirmed_session))
    save = await player_client.put(
        _url(confirmed_session, f"/{beat}"),
        json={"corrections": [{"action": "strike"}]},
    )
    discard = await player_client.delete(_url(confirmed_session))
    versions = await player_client.get(
        f"/api/sessions/{confirmed_session.id}/summary-versions"
    )

    assert read.status_code == 403
    assert save.status_code == 403
    assert discard.status_code == 403
    assert versions.status_code == 403
    assert await _rows(db, confirmed_session) == []


async def test_a_stale_pending_job_does_not_block_saving(
    gm_client, db, confirmed_session
):
    """Past RECOMPOSE_STALE_AFTER a pending job is taken as lost, here too."""
    run = await _seed(db, confirmed_session, _three_events())
    summary_recompose_service.mark_pending(confirmed_session)
    confirmed_session.summary_recompose_requested_at -= timedelta(minutes=31)
    await db.commit()

    r = await gm_client.put(
        _url(confirmed_session, f"/{_beat_id(run, DRAGON)}"),
        json={"corrections": [{"action": "strike"}]},
    )

    assert r.status_code == 200
