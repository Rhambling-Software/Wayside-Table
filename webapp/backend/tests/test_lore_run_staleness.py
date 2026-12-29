"""A stalled lore run stops hiding its own retry (#416).

Two defects, one change, because fixing either alone makes things worse.

The UI hid the re-run action for all three in-progress states, so a run killed
mid-flight was unreachable from the GM's chair. The obvious fix is to stop
hiding it — but the endpoint behind that button guarded only on ``pending``,
so ``extracting`` and ``matching`` fell through and queued a *second*
extraction over the same transcript. Relaxing the UI without closing the guard
would have turned a latent double-run into a one-click one.
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update as sa_update

from app.models.session import LoreGenerationStatus, Session
from app.services.suggestion_run import LORE_GENERATION_STALE_AFTER

pytestmark = pytest.mark.usefixtures("llm_is_set")


async def _in_progress(db, session, state, *, progress_age_minutes=None):
    """Put the session in *state*, optionally with an aged progress stamp."""
    progress = (
        None
        if progress_age_minutes is None
        else datetime.now(timezone.utc) - timedelta(minutes=progress_age_minutes)
    )
    await db.execute(
        sa_update(Session)
        .where(Session.id == session.id)
        .values(lore_generation_status=state, lore_generation_progress_at=progress)
    )
    await db.commit()


# ── The concurrency hole the issue did not mention ────────────────────────────


async def test_a_live_extracting_run_is_not_duplicated(
    gm_client, db, confirmed_session, monkeypatch
):
    """The defect: the guard named `pending` and nothing else.

    Run against the unfixed router and this fails — the call sails past the
    guard, commits `pending` over a live run and queues a second extraction of
    the same transcript.
    """
    queued = []
    from app.tasks import wiki_tasks

    monkeypatch.setattr(
        wiki_tasks.generate_lore_proposals,
        "delay",
        lambda *a, **k: queued.append(a),
    )

    confirmed_session.summary = "A summary worth extracting lore from."
    await db.commit()
    await _in_progress(
        db, confirmed_session, LoreGenerationStatus.extracting, progress_age_minutes=1
    )

    r = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/lore-proposals/generate"
    )

    assert r.status_code == 409
    assert queued == []


async def test_a_live_matching_run_is_not_duplicated(
    gm_client, db, confirmed_session, monkeypatch
):
    """The second half of the same hole."""
    queued = []
    from app.tasks import wiki_tasks

    monkeypatch.setattr(
        wiki_tasks.generate_lore_proposals,
        "delay",
        lambda *a, **k: queued.append(a),
    )

    confirmed_session.summary = "A summary."
    await db.commit()
    await _in_progress(
        db, confirmed_session, LoreGenerationStatus.matching, progress_age_minutes=1
    )

    r = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/lore-proposals/generate"
    )

    assert r.status_code == 409
    assert queued == []


# ── Superseding a run that has clearly stalled ────────────────────────────────


async def test_a_stalled_run_can_be_superseded(
    gm_client, db, confirmed_session, monkeypatch
):
    """The issue's ask: the retry stops being hidden forever.

    Past the staleness threshold the run is taken as lost, so the GM gets their
    session back without waiting out the watchdog's hourly sweep.
    """
    queued = []
    from app.tasks import wiki_tasks

    monkeypatch.setattr(
        wiki_tasks.generate_lore_proposals,
        "delay",
        lambda *a, **k: queued.append(a),
    )

    confirmed_session.summary = "A summary."
    await db.commit()
    stale_minutes = int(LORE_GENERATION_STALE_AFTER.total_seconds() // 60) + 5
    await _in_progress(
        db,
        confirmed_session,
        LoreGenerationStatus.extracting,
        progress_age_minutes=stale_minutes,
    )

    r = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/lore-proposals/generate"
    )

    assert r.status_code == 202
    assert len(queued) == 1
    await db.refresh(confirmed_session)
    assert confirmed_session.lore_generation_status == LoreGenerationStatus.pending
    # The new run reports its own progress immediately, so the next caller sees
    # a live run rather than inheriting the old stamp.
    assert confirmed_session.lore_generation_progress_at is not None
    age = datetime.now(timezone.utc) - confirmed_session.lore_generation_progress_at
    assert age < timedelta(minutes=1)


async def test_a_run_with_no_progress_stamp_is_left_alone(
    gm_client, db, confirmed_session, monkeypatch
):
    """A row predating the column reports nothing, and nothing is not "stale".

    Refusing costs the GM one more click later; guessing the other way pays for
    a second extraction. The watchdog frees the row either way.
    """
    queued = []
    from app.tasks import wiki_tasks

    monkeypatch.setattr(
        wiki_tasks.generate_lore_proposals,
        "delay",
        lambda *a, **k: queued.append(a),
    )

    confirmed_session.summary = "A summary."
    await db.commit()
    await _in_progress(
        db, confirmed_session, LoreGenerationStatus.pending, progress_age_minutes=None
    )

    r = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/lore-proposals/generate"
    )

    assert r.status_code == 409
    assert queued == []


async def test_a_failed_run_is_retryable_immediately(
    gm_client, db, confirmed_session, monkeypatch
):
    """Terminal states were never blocked and must not become blocked."""
    queued = []
    from app.tasks import wiki_tasks

    monkeypatch.setattr(
        wiki_tasks.generate_lore_proposals,
        "delay",
        lambda *a, **k: queued.append(a),
    )

    confirmed_session.summary = "A summary."
    await db.commit()
    await _in_progress(
        db, confirmed_session, LoreGenerationStatus.failed, progress_age_minutes=1
    )

    r = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/lore-proposals/generate"
    )

    assert r.status_code == 202
    assert len(queued) == 1


# ── The frontend needs to see it ──────────────────────────────────────────────


async def test_the_progress_stamp_reaches_the_api_response(
    gm_client, db, confirmed_session
):
    """Without this the UI cannot tell a stalled run from a fresh one.

    `updated_at` was never exposed and could not have served anyway — any
    unrelated write to the session resets it.
    """
    stamp = datetime.now(timezone.utc) - timedelta(minutes=90)
    await db.execute(
        sa_update(Session)
        .where(Session.id == confirmed_session.id)
        .values(
            lore_generation_status=LoreGenerationStatus.extracting,
            lore_generation_progress_at=stamp,
        )
    )
    await db.commit()

    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}")

    assert r.status_code == 200
    body = r.json()
    assert body["lore_generation_status"] == "extracting"
    assert body["lore_generation_progress_at"] is not None
    returned = datetime.fromisoformat(body["lore_generation_progress_at"])
    assert abs((returned - stamp).total_seconds()) < 2
