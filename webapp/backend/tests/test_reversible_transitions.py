"""Every one-way transition gets a way back (#416).

Four states could be entered and never left: a completed session, a cancelled
session, an approved summary, and a draft stuck generating. None had a reverse
action, so a mis-click or a dead worker left an UPDATE against the database as
the only repair — the manual-intervention class this milestone exists to close.

What these do *not* assert is that side effects are undone. A Discord message
already delivered cannot be recalled and shelf notes already merged into
gm_notes are edited canon. Those stay done deliberately, and the tests below
pin that so nobody later "improves" the reversal into a rewrite of history.
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update as sa_update

from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_entry_draft import LoreDraftMode, LoreDraftStatus, LoreEntryDraft
from app.models.session import Session, SessionStatus
from app.models.session_highlight import HighlightKind, SessionHighlight
from app.services import draft_service


# ── Un-completing a session ───────────────────────────────────────────────────


async def test_a_miscliked_completion_can_be_taken_back(
    gm_client, db, confirmed_session
):
    """The scenario in the issue: "Mark completed" hit on the wrong row."""
    r = await gm_client.post(f"/api/sessions/{confirmed_session.id}/complete")
    assert r.status_code == 200
    assert r.json()["status"] == "completed"

    r = await gm_client.post(f"/api/sessions/{confirmed_session.id}/uncomplete")

    assert r.status_code == 200
    assert r.json()["status"] == "confirmed"
    await db.refresh(confirmed_session)
    assert confirmed_session.status == SessionStatus.confirmed


async def test_un_completing_a_session_that_is_not_complete_is_a_conflict(
    gm_client, confirmed_session
):
    """409, not 500 and not a silent no-op."""
    r = await gm_client.post(f"/api/sessions/{confirmed_session.id}/uncomplete")
    assert r.status_code == 409
    assert "isn't marked as played" in r.json()["detail"]


async def test_un_completing_is_audited(gm_client, db, confirmed_session):
    """It rewrites a state players have already seen, so it leaves a record."""
    from app.models.audit_log import AuditLog

    await gm_client.post(f"/api/sessions/{confirmed_session.id}/complete")
    await gm_client.post(f"/api/sessions/{confirmed_session.id}/uncomplete")

    row = (
        await db.execute(
            select(AuditLog).where(
                AuditLog.event == "session.uncompleted",
                AuditLog.target_id == str(confirmed_session.id),
            )
        )
    ).scalar_one_or_none()
    assert row is not None
    assert row.campaign_id == confirmed_session.campaign_id


# ── Un-cancelling a session ───────────────────────────────────────────────────


async def test_a_cancelled_session_with_a_time_returns_to_confirmed(
    gm_client, db, confirmed_session
):
    """Prior status is reconstructed, since nothing records it."""
    assert confirmed_session.confirmed_time is not None
    r = await gm_client.delete(f"/api/sessions/{confirmed_session.id}")
    assert r.status_code == 204

    r = await gm_client.post(f"/api/sessions/{confirmed_session.id}/uncancel")

    assert r.status_code == 200
    assert r.json()["status"] == "confirmed"


async def test_a_cancelled_session_with_no_time_returns_to_proposed(
    gm_client, db, confirmed_session
):
    """A session cancelled while still out for votes had no confirmed time."""
    await db.execute(
        sa_update(Session)
        .where(Session.id == confirmed_session.id)
        .values(confirmed_time=None, status=SessionStatus.cancelled)
    )
    await db.commit()

    r = await gm_client.post(f"/api/sessions/{confirmed_session.id}/uncancel")

    assert r.status_code == 200
    assert r.json()["status"] == "proposed"


async def test_un_cancelling_a_live_session_is_a_conflict(gm_client, confirmed_session):
    r = await gm_client.post(f"/api/sessions/{confirmed_session.id}/uncancel")
    assert r.status_code == 409


# ── Withdrawing a content approval ────────────────────────────────────────────


async def test_a_corrected_summary_can_reach_discord_again(
    gm_client, db, confirmed_session
):
    """Approving is what reposts to Discord, and it could only happen once.

    A GM who approved and then spotted an error had no way to publish the
    correction — that is the defect. Withdrawing makes approving reachable
    again, which is the whole path.
    """
    confirmed_session.summary = "Original summary with an error in it."
    await db.commit()

    r = await gm_client.post(f"/api/sessions/{confirmed_session.id}/approve")
    assert r.status_code == 200

    # Before the fix this second approve was permanently unreachable.
    r = await gm_client.post(f"/api/sessions/{confirmed_session.id}/approve")
    assert r.status_code == 409

    r = await gm_client.post(f"/api/sessions/{confirmed_session.id}/unapprove")
    assert r.status_code == 200

    await db.refresh(confirmed_session)
    assert confirmed_session.content_approved_at is None
    assert confirmed_session.content_approved_by_id is None

    r = await gm_client.post(f"/api/sessions/{confirmed_session.id}/approve")
    assert r.status_code == 200


async def test_withdrawing_approval_unpublishes_highlights(
    gm_client, db, confirmed_session
):
    """Symmetric with approval, which is what published them to players."""
    confirmed_session.summary = "A summary."
    db.add(
        SessionHighlight(
            session_id=confirmed_session.id,
            campaign_id=confirmed_session.campaign_id,
            kind=HighlightKind.quote,
            speaker="Someone",
            text="A line worth keeping.",
        )
    )
    await db.commit()

    await gm_client.post(f"/api/sessions/{confirmed_session.id}/approve")
    row = (
        await db.execute(
            select(SessionHighlight).where(
                SessionHighlight.session_id == confirmed_session.id
            )
        )
    ).scalar_one()
    await db.refresh(row)
    assert row.approved is True

    await gm_client.post(f"/api/sessions/{confirmed_session.id}/unapprove")

    await db.refresh(row)
    assert row.approved is False


async def test_withdrawing_approval_does_not_rescue_the_audio_from_trash(
    gm_client, db, confirmed_session
):
    """Deliberate asymmetry, and the reason it is deliberate.

    Under the default mode (`trash_after_approval`, #834) approval moves the
    audio to trash, with the 7-day grace running from that moment. If
    un-approving pulled it back, an approve/unapprove cycle would reset the
    window every time — turning a bounded retention guarantee into an
    unbounded one. The file stays recoverable on its own terms; it just does
    not follow the approval flag.
    """
    from app.models.session import AudioProcessingStatus

    confirmed_session.summary = "A summary."
    confirmed_session.audio_processing_status = AudioProcessingStatus.ready
    await db.commit()

    await gm_client.post(f"/api/sessions/{confirmed_session.id}/approve")
    await db.refresh(confirmed_session)
    assert confirmed_session.audio_processing_status == AudioProcessingStatus.trashed
    trashed_at = confirmed_session.audio_trashed_at

    r = await gm_client.post(f"/api/sessions/{confirmed_session.id}/unapprove")
    # Assert the withdrawal actually happened, or "the audio is still trashed"
    # would hold just as well for an endpoint that does not exist.
    assert r.status_code == 200

    await db.refresh(confirmed_session)
    assert confirmed_session.content_approved_at is None
    assert confirmed_session.audio_processing_status == AudioProcessingStatus.trashed
    assert confirmed_session.audio_trashed_at == trashed_at


async def test_withdrawing_an_approval_that_was_never_given_is_a_conflict(
    gm_client, confirmed_session
):
    r = await gm_client.post(f"/api/sessions/{confirmed_session.id}/unapprove")
    assert r.status_code == 409


# ── Releasing a draft stuck generating ────────────────────────────────────────


async def _stuck_draft(db, campaign_id, *, age_minutes: int):
    entry = LoreEntry(
        campaign_id=campaign_id,
        entry_type=LoreType.npc,
        title="Subject of a stalled draft",
        body="The entry as it stands.",
    )
    db.add(entry)
    await db.flush()
    draft = LoreEntryDraft(
        lore_entry_id=entry.id,
        status=LoreDraftStatus.generating,
        mode=LoreDraftMode.rephrase,
        current_title="Subject of a stalled draft",
        current_body="Four rounds of GM iteration live in this column.",
        iteration_count=4,
        last_directive="make it terser",
    )
    db.add(draft)
    await db.commit()
    await db.execute(
        sa_update(LoreEntryDraft)
        .where(LoreEntryDraft.id == draft.id)
        .values(updated_at=datetime.now(timezone.utc) - timedelta(minutes=age_minutes))
    )
    await db.commit()
    await db.refresh(draft)
    return entry, draft


async def test_a_stalled_draft_is_released_without_losing_the_iteration(db, campaign):
    """Discarding was the only exit and it deleted the row outright."""
    _, draft = await _stuck_draft(db, campaign.id, age_minutes=60)

    released = await draft_service.reset_stuck_draft(db, draft)

    assert released.status == LoreDraftStatus.failed
    # `failed` is the state iterate_draft and approve_draft both accept, which
    # is the point — every other action becomes reachable again.
    assert "worker was lost" in released.last_error
    assert released.current_body == "Four rounds of GM iteration live in this column."
    assert released.iteration_count == 4
    assert released.last_directive == "make it terser"


async def test_a_draft_that_may_still_be_running_is_not_reset(db, campaign):
    """Do not derail a slow run. The guard is elapsed time, not optimism."""
    _, draft = await _stuck_draft(db, campaign.id, age_minutes=2)

    with pytest.raises(draft_service.DraftNotStaleError):
        await draft_service.reset_stuck_draft(db, draft)

    await db.refresh(draft)
    assert draft.status == LoreDraftStatus.generating


async def test_resetting_a_draft_that_is_not_generating_is_refused(db, campaign):
    """A ready draft is not stuck; resetting it would only discard its result."""
    _, draft = await _stuck_draft(db, campaign.id, age_minutes=60)
    draft.status = LoreDraftStatus.ready
    await db.commit()

    with pytest.raises(draft_service.DraftNotReadyError):
        await draft_service.reset_stuck_draft(db, draft)


async def test_a_released_draft_can_then_be_iterated(db, campaign, monkeypatch):
    """The recovery is only real if the next action actually works.

    ``iterate_draft`` refuses a generating draft, which is exactly what made
    the stuck state terminal. Asserting the refusal is gone is the difference
    between changing a status field and restoring the workflow.
    """
    _, draft = await _stuck_draft(db, campaign.id, age_minutes=60)
    await draft_service.reset_stuck_draft(db, draft)

    enqueued = []
    monkeypatch.setattr(
        draft_service,
        "_enqueue_llm_task",
        lambda draft_id, had_text: enqueued.append((draft_id, had_text)),
    )

    iterated = await draft_service.iterate_draft(db, draft, comments="tighter")

    assert iterated.status == LoreDraftStatus.generating
    # The count carries on from where the lost run left it — the GM's four
    # rounds were not reset to zero by the recovery.
    assert iterated.iteration_count == 5
    assert iterated.last_directive == "tighter"
    assert iterated.last_error is None
    assert enqueued == [(draft.id, False)]
