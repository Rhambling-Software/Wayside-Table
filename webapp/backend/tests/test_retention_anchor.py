"""Retention counts from a session's first processing (#791, the owner's R1).

Both retention windows used to measure from ``transcript_updated_at`` — "when
the transcript was last touched". A member erase rewrites it on every session
it scrubs, so erasing Ade from a 25-day-old session kept everybody else's audio
and words from it for another full window; a reprocess did the same, and a
session being reprocessed could have its audio binned out from under the run.

They now measure from ``audio_processed_at``, stamped once by the first
successful ``process_audio`` and moved by nothing after it, and a session whose
audio is being processed is never caught.

**The clock is pinned.** ``app.retention.retention_now`` is the one clock the
preview and the sweep read, and every test here fixes it. The only wall-clock
value anywhere is the stamp an erase or a reprocess writes to
``transcript_updated_at`` — and what these tests prove is that retention no
longer reads it.

Dana Whitlock is the GM; Ade is the member whose recordings are erased.
"""

import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select

from app import retention
from app.config import settings
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from app.services.transcript_assembly import render_transcript_from_rows
from app.tasks.cleanup_tasks import _enforce_retention_async
from app.tasks.erasure_tasks import run_member_erasure
from tests.test_hallucination_filter import build_seam

REF = datetime(2020, 6, 15, 12, 0, tzinfo=timezone.utc)
#: When the session in the erase tests was first processed: 25 days before
#: REF, so a 30-day window has not reached it at REF, and has a week later.
PROCESSED = REF - timedelta(days=25)

ADE_DISCORD = "anchor-ade-791"
DANA_DISCORD = "anchor-dana-791"

EVERY_POLICY = [
    {
        "audio_mode": "retain_days",
        "audio_days": 1,
        "transcript_mode": "retain_months",
        "transcript_months": 1,
    },
    {
        "audio_mode": "trash_after_approval",
        "audio_days": 1,
        "transcript_mode": "retain_months",
        "transcript_months": 1,
    },
]


def _session(**kw) -> Session:
    """An unsaved row: the window functions read attributes, not the database."""
    return Session(
        campaign_id=uuid.uuid4(),
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=uuid.uuid4(),
        **kw,
    )


# ── 1. The rules, one row at a time ───────────────────────────────────────────


@pytest.mark.parametrize("policy", EVERY_POLICY)
def test_a_session_mid_processing_is_never_caught_whatever_its_dates(policy):
    """Every date is years past every window, and it is being processed."""
    long_ago = REF - timedelta(days=4000)
    session = _session(
        audio_file_path="/audio/reprocessing",
        audio_processing_status=AudioProcessingStatus.processing,
        transcript="[00:00:01] Dana Whitlock: Being read again.",
        audio_processed_at=long_ago,
        transcript_updated_at=long_ago,
        updated_at=long_ago,
        created_at=long_ago,
    )

    assert retention.in_flight(session)
    assert not retention.audio_window_catches(session, policy, REF)
    assert not retention.transcript_window_catches(session, policy, REF)


@pytest.mark.parametrize("policy", EVERY_POLICY)
def test_the_same_session_is_caught_once_the_run_lands(policy):
    """The control for the test above: only the status was holding it.

    Approved (#834): trash_after_approval only catches an already-approved
    recording, so this session is marked approved — harmless under
    retain_days, which never reads the field — to keep the parametrize
    covering both modes with one session.
    """
    long_ago = REF - timedelta(days=4000)
    session = _session(
        audio_file_path="/audio/reprocessed",
        audio_processing_status=AudioProcessingStatus.ready,
        transcript="[00:00:01] Dana Whitlock: Read again.",
        audio_processed_at=long_ago,
        transcript_updated_at=REF - timedelta(minutes=5),
        content_approved_at=REF - timedelta(minutes=1),
    )

    assert retention.audio_window_catches(session, policy, REF)
    assert retention.transcript_window_catches(session, policy, REF)


def test_the_clock_is_the_first_processing_not_the_last_touch():
    session = _session(
        audio_processed_at=REF - timedelta(days=100),
        transcript_updated_at=REF - timedelta(days=1),
        audio_processing_status=AudioProcessingStatus.ready,
    )

    assert retention.first_processed_at(session) == REF - timedelta(days=100)
    assert retention.audio_retention_anchor(session) == REF - timedelta(days=100)


def test_an_unstamped_transcript_falls_back_to_its_last_touch():
    """Imported from an export older than #791: the best date the row has.

    Without the fallback it would have no anchor, and its transcript would be
    kept for good — the wrong way for a retention rule to fail.
    """
    session = _session(
        transcript="[00:00:01] Dana Whitlock: Long ago.",
        transcript_updated_at=REF - timedelta(days=400),
    )

    assert retention.first_processed_at(session) == REF - timedelta(days=400)
    assert retention.transcript_window_catches(session, EVERY_POLICY[0], REF)


def test_a_failed_run_still_counts_from_its_last_update():
    """Unchanged by #791: never processed successfully, so no stamp."""
    session = _session(
        audio_file_path="/audio/failed",
        audio_processing_status=AudioProcessingStatus.failed,
        updated_at=REF - timedelta(days=50),
    )
    thirty = {**EVERY_POLICY[0], "audio_days": 30}
    sixty = {**EVERY_POLICY[0], "audio_days": 60}

    assert retention.audio_retention_anchor(session) == REF - timedelta(days=50)
    assert retention.audio_window_catches(session, thirty, REF)
    assert not retention.audio_window_catches(session, sixty, REF)
    # Binning on success does not take it at once; it waits out its window.
    assert not retention.transcribed_successfully(session)


def test_a_failed_run_counts_from_when_its_audio_arrived_not_its_last_update():
    """#798: ``audio_received_at`` outranks ``updated_at``, which any write moves."""
    session = _session(
        audio_file_path="/audio/failed",
        audio_processing_status=AudioProcessingStatus.failed,
        audio_received_at=REF - timedelta(days=50),
        updated_at=REF - timedelta(days=1),
    )

    assert retention.audio_retention_anchor(session) == REF - timedelta(days=50)
    assert retention.audio_window_catches(
        session, {**EVERY_POLICY[0], "audio_days": 30}, REF
    )


def test_a_processed_session_keeps_its_processing_anchor_over_audio_received_at():
    session = _session(
        audio_file_path="/audio/ready",
        audio_processing_status=AudioProcessingStatus.ready,
        audio_processed_at=REF - timedelta(days=10),
        audio_received_at=REF - timedelta(days=50),
        updated_at=REF - timedelta(days=1),
    )

    assert retention.audio_retention_anchor(session) == REF - timedelta(days=10)


def test_a_failed_row_with_neither_stamp_falls_back_to_updated_at():
    session = _session(
        audio_processing_status=AudioProcessingStatus.failed,
        updated_at=REF - timedelta(days=7),
    )

    assert retention.audio_retention_anchor(session) == REF - timedelta(days=7)


_STAMP = REF - timedelta(days=3)


@pytest.mark.parametrize("status", list(AudioProcessingStatus))
@pytest.mark.parametrize(
    "processed_at, touched_at",
    [
        (None, None),  # never processed
        (_STAMP, _STAMP),  # processed, or backfilled by the migration
        (_STAMP, REF),  # processed, then erased or reprocessed
        (None, _STAMP),  # imported from an export older than #791
    ],
)
def test_transcribed_successfully_means_what_it_meant(status, processed_at, touched_at):
    """Option A's test (#778), keyed on the new stamp, answers as before.

    Every state a row can reach: the stamp is only ever written alongside
    ``transcript_updated_at``, so "stamp without a touch" is not one of them.
    """
    session = _session(
        audio_processing_status=status,
        audio_processed_at=processed_at,
        transcript_updated_at=touched_at,
    )

    before_791 = (
        status == AudioProcessingStatus.ready
        and session.transcript_updated_at is not None
    )
    assert retention.transcribed_successfully(session) == before_791


# ── 2. What process_audio stamps ──────────────────────────────────────────────


@pytest.fixture
def seam(monkeypatch, tmp_path):
    return build_seam(monkeypatch, tmp_path)


def test_the_first_successful_run_starts_the_clock(seam):
    from app.tasks.recording_tasks import process_audio

    process_audio.run(seam["session_id"], "/audio/session", "", "", 300)

    row = seam["session"]
    assert row.audio_processing_status == AudioProcessingStatus.ready
    assert row.audio_processed_at is not None
    assert row.audio_processed_at == row.transcript_updated_at


def test_a_reprocess_does_not_restart_the_clock(seam):
    """A new transcript, the same retention clock."""
    from app.tasks.recording_tasks import process_audio

    row = seam["session"]
    row.audio_processed_at = PROCESSED
    row.transcript_updated_at = PROCESSED

    process_audio.run(
        seam["session_id"], "/audio/session", "", "", 300, replace_existing=True
    )

    assert row.audio_processing_status == AudioProcessingStatus.ready
    # The transcript really is new, and says so...
    assert row.transcript_updated_at > PROCESSED
    # ...but how long we have held the recording has not changed.
    assert row.audio_processed_at == PROCESSED


def test_a_run_that_fails_starts_no_clock(seam, monkeypatch):
    from app.services import audio_service
    from app.tasks.recording_tasks import process_audio

    async def _only_junk(tracks, *a, **k):
        return (
            [{"start": 1.0, "end": 1.4, "text": "Thank you.", "speaker": "Kira"}],
            None,
            None,
        )

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", _only_junk)

    with pytest.raises(RuntimeError):
        process_audio.run(seam["session_id"], "/audio/session", "", "", 300)

    assert seam["session"].audio_processed_at is None


# ── 3. Erasing a member, through the preview and the sweep ────────────────────


@pytest.fixture
def audio_dir():
    root = Path(settings.audio_temp_dir)
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"anchor-{uuid.uuid4()}"
    path.mkdir(parents=True)
    for owner in (ADE_DISCORD, DANA_DISCORD):
        (path / f"{owner}.wav").write_bytes(b"RIFF....WAVEfake")
    (path / "speakers.json").write_text("{}")
    yield path
    shutil.rmtree(path, ignore_errors=True)


async def _seed_shared_session(db, campaign: Campaign, gm: User, audio_dir: Path):
    """Ade and Dana both spoke in one session, first processed 25 days ago."""
    ade = User(
        oidc_sub=f"ade-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Ade",
        email=f"ade-{uuid.uuid4()}@test.example",
    )
    db.add(ade)
    await db.flush()
    db.add_all(
        [
            CampaignMember(
                campaign_id=campaign.id, user_id=ade.id, role=MemberRole.player
            ),
            CampaignCharacter(
                campaign_id=campaign.id,
                user_id=ade.id,
                name="Wren Ashdown",
                is_active=True,
                position=0,
            ),
            PlatformLink(
                user_id=ade.id,
                platform=PlatformType.discord,
                platform_user_id=ADE_DISCORD,
                verified_at=PROCESSED,
            ),
        ]
    )
    # The instance keeps audio 30 days and transcripts a month; this campaign
    # says the same, so nothing but the anchor decides.
    campaign.audio_retention_mode = "retain_days"
    campaign.audio_retention_days = 30
    campaign.transcript_retention_mode = "retain_months"
    campaign.transcript_retention_months = 1
    session = Session(
        campaign_id=campaign.id,
        title="The drowned road",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm.id,
        confirmed_time=PROCESSED - timedelta(hours=3),
        audio_file_path=str(audio_dir),
        audio_processing_status=AudioProcessingStatus.ready,
        audio_processed_at=PROCESSED,
        transcript_updated_at=PROCESSED,
    )
    db.add(session)
    await db.flush()
    rows = [
        TranscriptSegment(
            session_id=session.id,
            seq=seq,
            track_owner_id=owner,
            speaker_label=label,
            start_seconds=float(seq),
            end_seconds=float(seq) + 1.0,
            text=line,
        )
        for seq, (owner, label, line) in enumerate(
            [
                (DANA_DISCORD, "Dana Whitlock", "The water is rising."),
                (ADE_DISCORD, "Wren Ashdown", "I climb the mast."),
            ]
        )
    ]
    db.add_all(rows)
    await db.flush()
    session.transcript = render_transcript_from_rows(rows)
    await db.flush()
    return session, ade


async def _previewed(gm_client: AsyncClient, campaign: Campaign) -> tuple[set, set]:
    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/retention-preview",
        params={
            "audio_mode": "retain_days",
            "audio_days": 30,
            "transcript_mode": "retain_months",
            "transcript_months": 1,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return (
        {item["id"] for item in body["audio"]},
        {item["id"] for item in body["transcripts"]},
    )


async def test_erasing_a_member_does_not_restart_everyone_elses_clock(
    db,
    gm_client: AsyncClient,
    campaign: Campaign,
    gm_user: User,
    same_task_session,
    monkeypatch,
    audio_dir,
):
    """Dana's audio and words go on the schedule they had before Ade left.

    Before #791 the erase set the anchor to the moment it ran, so a week later
    — 32 days after processing, a week after the erase — neither the preview
    nor the sweep would have taken anything for another three weeks.
    """
    clock = {"now": REF}
    monkeypatch.setattr(retention, "retention_now", lambda: clock["now"])
    session, ade = await _seed_shared_session(db, campaign, gm_user, audio_dir)
    session_id = str(session.id)

    result = await run_member_erasure(db, campaign.id, ade.id)

    assert result["sessions_scrubbed"] == 1
    await db.refresh(session)
    # The erase did its work: Ade's recording and words are gone, Dana's stay.
    assert not (audio_dir / f"{ADE_DISCORD}.wav").exists()
    assert (audio_dir / f"{DANA_DISCORD}.wav").exists()
    assert "The water is rising." in session.transcript
    assert "I climb the mast." not in session.transcript
    # It touched the transcript, as it always has — and not the clock.
    assert session.transcript_updated_at > PROCESSED
    assert session.audio_processed_at == PROCESSED

    # Day 25 of a 30-day window: nothing yet, on either side.
    assert await _previewed(gm_client, campaign) == (set(), set())

    # A week on: day 32 since processing. Both windows have closed on the
    # original schedule, and the preview says so...
    clock["now"] = REF + timedelta(days=7)
    assert await _previewed(gm_client, campaign) == ({session_id}, {session_id})

    # ...and the sweep does exactly that.
    await _enforce_retention_async()
    await db.refresh(session)
    assert session.audio_processing_status == AudioProcessingStatus.trashed
    assert session.audio_trashed_at == REF + timedelta(days=7)
    # The transcript goes to its bin on the same night (#680): stamped,
    # with Dana's words and Ade's erased line both still as the erase left
    # them. The erase moved neither clock; the bin's starts now.
    assert session.transcript_trashed_at == REF + timedelta(days=7)
    assert "The water is rising." in session.transcript
    assert "I climb the mast." not in session.transcript

    # Past the bin's grace, and warned about in time, the sweep destroys it —
    # text and rows.
    session.transcript_deletion_warned_at = REF + timedelta(days=7 + 4)
    await db.commit()
    clock["now"] = REF + timedelta(days=7 + 8)
    await _enforce_retention_async()
    await db.refresh(session)
    assert session.transcript is None
    assert session.transcript_trashed_at is None
    remaining = (
        (
            await db.execute(
                select(TranscriptSegment).where(
                    TranscriptSegment.session_id == session.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert remaining == []


# ── 4. A failed run: a write to its row must not restart its clock (#798) ─────


async def _seed_failed_session(db, campaign: Campaign, gm: User, audio_dir: Path):
    """The shared session, but its processing only ever failed (25 days ago)."""
    session, ade = await _seed_shared_session(db, campaign, gm, audio_dir)
    await db.execute(
        delete(TranscriptSegment).where(TranscriptSegment.session_id == session.id)
    )
    session.transcript = None
    session.transcript_updated_at = None
    session.audio_processed_at = None
    session.audio_processing_status = AudioProcessingStatus.failed
    session.audio_received_at = PROCESSED
    session.updated_at = PROCESSED
    await db.flush()
    return session, ade


async def _assert_failed_clock_unmoved(db, gm_client, campaign, session, clock):
    session_id = str(session.id)
    # Day 25 of a 30-day window: nothing yet.
    assert await _previewed(gm_client, campaign) == (set(), set())
    # A week on: day 32 since the audio arrived, and the preview says so...
    clock["now"] = REF + timedelta(days=7)
    assert await _previewed(gm_client, campaign) == ({session_id}, set())
    # ...and the sweep agrees.
    await _enforce_retention_async()
    await db.refresh(session)
    assert session.audio_processing_status == AudioProcessingStatus.trashed


async def test_erasing_a_member_from_a_failed_run_does_not_restart_its_clock(
    db,
    gm_client: AsyncClient,
    campaign: Campaign,
    gm_user: User,
    same_task_session,
    monkeypatch,
    audio_dir,
):
    clock = {"now": REF}
    monkeypatch.setattr(retention, "retention_now", lambda: clock["now"])
    session, ade = await _seed_failed_session(db, campaign, gm_user, audio_dir)

    result = await run_member_erasure(db, campaign.id, ade.id)

    assert result["wavs_deleted"] == 1
    await db.refresh(session)
    assert not (audio_dir / f"{ADE_DISCORD}.wav").exists()
    assert session.erasure_notes
    # The erase wrote to the row, which is what used to restart the clock.
    assert session.updated_at > PROCESSED
    assert session.audio_received_at == PROCESSED
    await _assert_failed_clock_unmoved(db, gm_client, campaign, session, clock)


async def test_editing_a_failed_runs_title_does_not_restart_its_clock(
    db,
    gm_client: AsyncClient,
    campaign: Campaign,
    gm_user: User,
    same_task_session,
    monkeypatch,
    audio_dir,
):
    clock = {"now": REF}
    monkeypatch.setattr(retention, "retention_now", lambda: clock["now"])
    session, _ = await _seed_failed_session(db, campaign, gm_user, audio_dir)

    session.title = "The drowned road, renamed"
    await db.flush()
    await db.refresh(session)

    assert session.updated_at > PROCESSED
    assert session.audio_received_at == PROCESSED
    await _assert_failed_clock_unmoved(db, gm_client, campaign, session, clock)


# ── 5. A transcript in the bin is still erased from (#680) ───────────────────


async def test_erasing_a_member_reaches_a_transcript_in_the_bin(
    db,
    gm_client: AsyncClient,
    campaign: Campaign,
    gm_user: User,
    same_task_session,
    monkeypatch,
    audio_dir,
):
    """A privacy control must never be defeated by the bin.

    A binned transcript is withheld from every reader, but its words are still
    stored until the grace has passed — so an erase has to reach them exactly
    as it reaches a live one, and a restore afterwards must bring back the
    erased version, not the original. And the erase restarts nothing: not the
    retention clock (#791), and not the bin's.
    """
    clock = {"now": REF}
    monkeypatch.setattr(retention, "retention_now", lambda: clock["now"])
    session, ade = await _seed_shared_session(db, campaign, gm_user, audio_dir)
    binned_at = REF - timedelta(days=2)
    session.transcript_trashed_at = binned_at
    await db.flush()

    result = await run_member_erasure(db, campaign.id, ade.id)

    assert result["sessions_scrubbed"] == 1
    await db.refresh(session)
    # Read from the row itself: the stored words, which is what an erase is of.
    assert "I climb the mast." not in session.transcript
    assert "The water is rising." in session.transcript
    rows = (
        (
            await db.execute(
                select(TranscriptSegment)
                .where(TranscriptSegment.session_id == session.id)
                .order_by(TranscriptSegment.seq)
            )
        )
        .scalars()
        .all()
    )
    assert [row.text for row in rows] == ["The water is rising.", "[removed]"]
    # Still in the bin, since the same moment, on the same clock.
    assert session.transcript_trashed_at == binned_at
    assert session.audio_processed_at == PROCESSED

    # Restored, it is the erased transcript that comes back.
    restored = await gm_client.post(f"/api/sessions/{session.id}/transcript/restore")
    assert restored.status_code == 200, restored.text
    body = (await gm_client.get(f"/api/sessions/{session.id}")).json()
    assert "I climb the mast." not in body["transcript"]
    assert "[removed]" in body["transcript"]
