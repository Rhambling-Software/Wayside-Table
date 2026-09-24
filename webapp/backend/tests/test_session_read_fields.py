"""What the Read tab reads after a session (SESS-3, lane 4, #730).

``GET /api/sessions/{id}`` carries four more facts for the page every member
reads once a session has been played, and holds back two it should not have
been giving away:

- ``audio_deleted_at`` — "Deleted on 12 June": when the recording went for
  good, which the terminal ``approved`` state never said.
- ``audio_retention_days`` — "…after the 90 days this campaign keeps
  recordings": only when that is the true reason the recording went.
- ``summary_limits`` — "Summarised with a limited setup", for every member:
  the titles of what the providers could not do, never the detail.
- **D28** — the post-session checklist is the GM's: a player reads whether
  each task ran, not why one failed, and not why the wiki suggestions failed.
  The transcription failure stays, because the page tells a player that.
"""

from datetime import datetime, timedelta, timezone

from app.models.campaign import CampaignMember, MemberRole
from app.models.session import AudioProcessingStatus, LoreGenerationStatus
from app.models.session_beat import SummarisationRun
from app.services.settings_service import (
    AUDIO_RETENTION_RETAIN_DAYS,
    AUDIO_RETENTION_TRASH_AFTER_PROCESSING,
)

TASKS = {
    "campaign_storyline": {
        "status": "succeeded",
        "error": None,
        "at": "2026-09-09T05:00:00Z",
    },
    "recap_email": {
        "status": "failed",
        "error": "SMTP relay refused the login for mail.example",
        "at": "2026-09-09T05:01:00Z",
    },
    "title_suggestions": {"status": "queued", "error": None, "at": None},
}


async def _join(db, campaign, user, role=MemberRole.player):
    db.add(CampaignMember(campaign_id=campaign.id, user_id=user.id, role=role))
    await db.flush()


# ── D28: the checklist is the GM's ───────────────────────────────────────────


async def test_the_gm_reads_the_whole_checklist(gm_client, db, failed_audio_session):
    failed_audio_session.post_session_tasks = TASKS
    failed_audio_session.lore_generation_status = LoreGenerationStatus.failed
    failed_audio_session.lore_generation_error = "The model did not answer in time"
    await db.flush()

    body = (await gm_client.get(f"/api/sessions/{failed_audio_session.id}")).json()

    assert body["post_session_tasks"] == TASKS
    assert body["lore_generation_error"] == "The model did not answer in time"
    assert body["audio_processing_error"] == "Whisper endpoint unreachable"


async def test_a_player_reads_what_ran_but_not_why_it_failed(
    player_client, db, campaign, player_user, failed_audio_session
):
    await _join(db, campaign, player_user)
    failed_audio_session.post_session_tasks = TASKS
    failed_audio_session.lore_generation_status = LoreGenerationStatus.failed
    failed_audio_session.lore_generation_error = "The model did not answer in time"
    await db.flush()

    body = (await player_client.get(f"/api/sessions/{failed_audio_session.id}")).json()

    tasks = body["post_session_tasks"]
    assert set(tasks) == set(TASKS)
    assert tasks["recap_email"]["status"] == "failed"
    assert tasks["recap_email"]["at"] == "2026-09-09T05:01:00Z"
    assert all(entry["error"] is None for entry in tasks.values())
    assert body["lore_generation_status"] == "failed"
    assert body["lore_generation_error"] is None
    # The page tells a player why their session could not be transcribed.
    assert body["audio_processing_error"] == "Whisper endpoint unreachable"


async def test_a_session_with_no_checklist_stays_null_for_a_player(
    player_client, db, campaign, player_user, approved_audio_session
):
    await _join(db, campaign, player_user)

    body = (
        await player_client.get(f"/api/sessions/{approved_audio_session.id}")
    ).json()

    assert body["post_session_tasks"] is None


# ── When the recording went, and why ────────────────────────────────────────


async def test_a_deleted_recording_says_when(gm_client, db, approved_audio_session):
    gone = datetime(2026, 6, 12, 3, 0, tzinfo=timezone.utc)
    approved_audio_session.audio_deleted_at = gone
    await db.flush()

    body = (await gm_client.get(f"/api/sessions/{approved_audio_session.id}")).json()

    assert datetime.fromisoformat(body["audio_deleted_at"]) == gone


async def test_an_old_deletion_says_nothing_it_did_not_record(
    gm_client, approved_audio_session
):
    body = (await gm_client.get(f"/api/sessions/{approved_audio_session.id}")).json()

    assert body["audio_deleted_at"] is None


async def test_the_window_is_named_when_it_is_why_the_recording_went(
    gm_client, db, campaign, approved_audio_session
):
    campaign.audio_retention_mode = AUDIO_RETENTION_RETAIN_DAYS
    campaign.audio_retention_days = 90
    approved_audio_session.audio_processed_at = datetime(
        2026, 3, 1, tzinfo=timezone.utc
    )
    approved_audio_session.audio_deleted_at = datetime(2026, 6, 12, tzinfo=timezone.utc)
    await db.flush()

    body = (await gm_client.get(f"/api/sessions/{approved_audio_session.id}")).json()

    assert body["audio_retention_days"] == 90


async def test_an_undated_deletion_still_names_the_window(
    gm_client, db, campaign, approved_audio_session
):
    """No date to check against: the window is the campaign's, and the page
    says "Deleted after the 90 days…" without a date."""
    campaign.audio_retention_mode = AUDIO_RETENTION_RETAIN_DAYS
    campaign.audio_retention_days = 90
    await db.flush()

    body = (await gm_client.get(f"/api/sessions/{approved_audio_session.id}")).json()

    assert body["audio_retention_days"] == 90


async def test_the_window_is_not_blamed_for_a_recording_that_went_sooner(
    gm_client, db, campaign, approved_audio_session
):
    """Approved on day one and swept a week later: the trash removed it, not
    the 90 days, and the page must not say otherwise."""
    campaign.audio_retention_mode = AUDIO_RETENTION_RETAIN_DAYS
    campaign.audio_retention_days = 90
    processed = datetime(2026, 6, 1, tzinfo=timezone.utc)
    approved_audio_session.audio_processed_at = processed
    approved_audio_session.audio_deleted_at = processed + timedelta(days=8)
    await db.flush()

    body = (await gm_client.get(f"/api/sessions/{approved_audio_session.id}")).json()

    assert body["audio_retention_days"] is None


async def test_no_window_for_a_campaign_that_bins_on_processing(
    gm_client, db, campaign, approved_audio_session
):
    campaign.audio_retention_mode = AUDIO_RETENTION_TRASH_AFTER_PROCESSING
    await db.flush()

    body = (await gm_client.get(f"/api/sessions/{approved_audio_session.id}")).json()

    assert body["audio_retention_days"] is None


async def test_no_window_while_the_recording_is_still_there(
    gm_client, db, campaign, ready_audio_session
):
    campaign.audio_retention_mode = AUDIO_RETENTION_RETAIN_DAYS
    campaign.audio_retention_days = 90
    await db.flush()

    body = (await gm_client.get(f"/api/sessions/{ready_audio_session.id}")).json()

    assert body["audio_processing_status"] == AudioProcessingStatus.ready.value
    assert body["audio_retention_days"] is None


# ── Summarised with a limited setup ──────────────────────────────────────────


async def test_every_member_reads_what_the_summary_was_written_without(
    player_client, db, campaign, player_user, ready_audio_session
):
    await _join(db, campaign, player_user)
    db.add(
        SummarisationRun(
            session_id=ready_audio_session.id,
            capability_gaps=[
                {"code": "old", "severity": "info", "title": "An older run"}
            ],
        )
    )
    await db.flush()
    db.add(
        SummarisationRun(
            session_id=ready_audio_session.id,
            capability_gaps=[
                {
                    "code": "no_json_mode",
                    "severity": "warning",
                    "title": "The model is not held to the format Quest Board asks for",
                    "consequence": "A paragraph only an admin needs.",
                },
                {
                    "code": "no_hotwords",
                    "severity": "info",
                    "title": "Campaign names cannot be given to the transcriber",
                    "consequence": "Another paragraph.",
                },
            ],
        )
    )
    await db.flush()

    body = (await player_client.get(f"/api/sessions/{ready_audio_session.id}")).json()

    # The latest run's, titles only.
    assert body["summary_limits"] == [
        "The model is not held to the format Quest Board asks for",
        "Campaign names cannot be given to the transcriber",
    ]


async def test_no_limits_without_a_summary_to_qualify(
    gm_client, db, failed_audio_session
):
    db.add(
        SummarisationRun(
            session_id=failed_audio_session.id,
            capability_gaps=[{"title": "The model is not held to the format"}],
        )
    )
    await db.flush()

    body = (await gm_client.get(f"/api/sessions/{failed_audio_session.id}")).json()

    assert body["summary_limits"] == []


async def test_no_limits_when_the_run_never_recorded_them(
    gm_client, db, ready_audio_session
):
    db.add(SummarisationRun(session_id=ready_audio_session.id, capability_gaps=None))
    await db.flush()

    body = (await gm_client.get(f"/api/sessions/{ready_audio_session.id}")).json()

    assert body["summary_limits"] == []


async def test_only_the_page_read_carries_the_new_facts(gm_client, ready_audio_session):
    """A write's response is the session, not the page."""
    r = await gm_client.patch(
        f"/api/sessions/{ready_audio_session.id}", json={"title": "The Drowned Halls"}
    )

    assert r.status_code == 200
    assert r.json()["summary_limits"] == []
    assert r.json()["audio_retention_days"] is None
