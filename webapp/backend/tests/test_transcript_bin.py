"""An expired transcript goes to the bin before it is destroyed (#680).

The issue, in one sentence: a GM shortened "Transcript retention", and on the
next nightly sweep every transcript older than the new window was destroyed —
text, structured rows and cache — with no bin, no grace and no warning, while
the same sweep had given audio all three since #427.

What these prove, in the order a transcript lives through them:

1. Shortening the window **bins rather than destroys**.
2. A binned transcript is destroyed only once the bin's grace — audio's own —
   has passed, and is let back out if the window is lengthened first.
3. While it is in the bin nobody reads it, no search finds it, nothing is
   written through it; a GM is told it is there and until when.
4. A GM's restore brings it back whole.
5. What is in the bin does not travel in an export.

The warning before the destruction is in ``test_deletion_warning.py``, beside
the recording's; a member erase reaching a binned transcript is in
``test_retention_anchor.py``, beside the erase's other clock tests; and the
rule that every reader goes through ``readable_transcript`` is pinned in
``test_transcript_bin_readers.py``.

**The clock is pinned** for the sweep (``retention.retention_now``), as in
``test_retention_preview.py``, and the sweep runs against the test's own
transaction (``same_task_session``).
"""

import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app import retention
from app.models.audit_log import AuditLog
from app.models.campaign import Campaign
from app.models.lore_extract_cache import LoreExtractCache
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.session_highlight import HighlightKind, SessionHighlight
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from app.services.transcript_assembly import render_transcript_from_rows
from app.tasks.cleanup_tasks import _enforce_retention_async
from tests.import_answer import import_answer

#: The instance's bin grace when nothing is configured, and its floor.
GRACE_DAYS = 7

SUMMARY = "The party crossed the drowned road and lost the lantern."
LINES = [
    ("111000111000111000", "Dana Whitlock", "The lantern gutters as the water rises."),
    ("222000222000222000", "Wren Ashdown", "I wade in after the ferryman."),
]


@pytest.fixture
def clock(monkeypatch):
    """The sweep's clock, movable. Starts at the real now, so the routes'
    own ``datetime.now`` and the sweep agree to begin with."""
    state = {"now": datetime.now(timezone.utc)}
    monkeypatch.setattr(retention, "retention_now", lambda: state["now"])
    return state


async def _seed(
    db,
    campaign: Campaign,
    gm: User,
    *,
    processed_days_ago: int = 100,
    binned_days_ago: int | None = None,
    summary: str | None = SUMMARY,
) -> Session:
    """A played session with a two-line transcript, its rows, a cache row and
    a published highlight that cites the first line."""
    now = datetime.now(timezone.utc)
    processed = now - timedelta(days=processed_days_ago)
    session = Session(
        campaign_id=campaign.id,
        title="The drowned road",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm.id,
        confirmed_time=processed - timedelta(hours=3),
        summary=summary,
        audio_processed_at=processed,
        transcript_updated_at=processed,
        content_approved_at=processed + timedelta(hours=1),
    )
    db.add(session)
    await db.flush()
    rows = [
        TranscriptSegment(
            session_id=session.id,
            seq=seq,
            track_owner_id=owner,
            speaker_label=label,
            start_seconds=float(seq * 60),
            end_seconds=float(seq * 60) + 4.0,
            text=text,
        )
        for seq, (owner, label, text) in enumerate(LINES)
    ]
    db.add_all(rows)
    db.add(
        LoreExtractCache(
            session_id=session.id,
            chunk_index=0,
            extracts=[{"title": "The ferryman", "entry_type": "npc"}],
        )
    )
    db.add(
        SessionHighlight(
            session_id=session.id,
            campaign_id=campaign.id,
            kind=HighlightKind.quote,
            speaker="Dana Whitlock",
            text="The lantern gutters as the water rises.",
            timestamp_ref="[00:00:00]",
            approved=True,
        )
    )
    await db.flush()
    session.transcript = render_transcript_from_rows(rows)
    if binned_days_ago is not None:
        session.transcript_trashed_at = now - timedelta(days=binned_days_ago)
    await db.flush()
    return session


def _keeps_for_a_month(campaign: Campaign) -> None:
    campaign.transcript_retention_mode = "retain_months"
    campaign.transcript_retention_months = 1


async def _count(db, model, session: Session) -> int:
    return (
        await db.execute(
            select(func.count())
            .select_from(model)
            .where(model.session_id == session.id)
        )
    ).scalar_one()


async def _last_sweep(db) -> dict:
    row = (
        (
            await db.execute(
                select(AuditLog)
                .where(AuditLog.event == "retention.enforced")
                .order_by(AuditLog.created_at.desc())
            )
        )
        .scalars()
        .first()
    )
    assert row is not None
    return row.context


# ── 1. Shortening the window bins rather than destroys ────────────────────────


async def test_shortening_the_window_bins_rather_than_destroys(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User, same_task_session
):
    """The issue's own scenario, end to end.

    "Retain indefinitely", a hundred-day-old transcript, and a GM who saves
    "retain one month". The next sweep used to destroy it. It now stamps it
    and destroys nothing.
    """
    campaign.transcript_retention_mode = "retain_indefinitely"
    session = await _seed(db, campaign, gm_user)
    words = session.transcript

    await _enforce_retention_async()
    await db.refresh(session)
    assert session.transcript_trashed_at is None

    saved = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={
            "transcript_retention_mode": "retain_months",
            "transcript_retention_months": 1,
        },
    )
    assert saved.status_code == 200, saved.text

    await _enforce_retention_async()
    await db.refresh(session)

    assert session.transcript_trashed_at is not None
    assert session.transcript == words
    assert await _count(db, TranscriptSegment, session) == 2
    assert await _count(db, LoreExtractCache, session) == 1
    assert session.summary == SUMMARY
    swept = await _last_sweep(db)
    assert swept["transcripts_trashed"] == 1
    assert swept["transcripts_cleared"] == 0
    assert swept["cache_rows"] == 0


# ── 2. The grace, and the way back out ────────────────────────────────────────


async def test_a_binned_transcript_is_destroyed_only_after_the_grace(
    db, campaign: Campaign, gm_user: User, same_task_session, clock
):
    _keeps_for_a_month(campaign)
    session = await _seed(db, campaign, gm_user)
    start = clock["now"]

    await _enforce_retention_async()
    await db.refresh(session)
    assert session.transcript_trashed_at == start

    # Every night inside the grace: still there, and the stamp is not moved —
    # a grace the sweep restarted nightly would never end.
    for day in (1, GRACE_DAYS - 1):
        clock["now"] = start + timedelta(days=day)
        await _enforce_retention_async()
        await db.refresh(session)
        assert session.transcript is not None
        assert session.transcript_trashed_at == start
        assert await _count(db, TranscriptSegment, session) == 2

    # The warning went out on time, so the date is the one the bin gave.
    session.transcript_deletion_warned_at = start + timedelta(days=GRACE_DAYS - 3)
    await db.commit()
    clock["now"] = start + timedelta(days=GRACE_DAYS, minutes=1)
    await _enforce_retention_async()
    await db.refresh(session)

    # What pass 3 always destroyed, and nothing more.
    assert session.transcript is None
    assert session.transcript_trashed_at is None
    assert await _count(db, TranscriptSegment, session) == 0
    assert await _count(db, LoreExtractCache, session) == 0
    assert session.summary == SUMMARY
    assert await _count(db, SessionHighlight, session) == 1
    swept = await _last_sweep(db)
    assert swept["transcripts_cleared"] == 1
    assert swept["cache_rows"] == 1

    # And it is not binned again: there is nothing left for a window to catch.
    clock["now"] = start + timedelta(days=GRACE_DAYS + 1)
    await _enforce_retention_async()
    await db.refresh(session)
    assert session.transcript_trashed_at is None


async def test_lengthening_the_window_lets_it_back_out(
    db, campaign: Campaign, gm_user: User, same_task_session, clock
):
    """The mistake undone: put the window back, and the transcripts come back.

    Even long past the grace — nothing is destroyed under a policy that says
    to keep it, and the GM does not have to restore them one by one.
    """
    _keeps_for_a_month(campaign)
    session = await _seed(db, campaign, gm_user, binned_days_ago=30)
    session.transcript_deletion_warned_at = datetime.now(timezone.utc)
    words = session.transcript
    campaign.transcript_retention_mode = "retain_indefinitely"
    await db.flush()

    await _enforce_retention_async()
    await db.refresh(session)

    assert session.transcript == words
    assert session.transcript_trashed_at is None
    assert session.transcript_deletion_warned_at is None
    assert await _count(db, TranscriptSegment, session) == 2
    swept = await _last_sweep(db)
    assert swept["transcripts_released"] == 1
    assert swept["transcripts_cleared"] == 0


async def test_a_campaign_in_the_bin_keeps_its_binned_transcripts(
    db, campaign: Campaign, gm_user: User, same_task_session, clock
):
    """#405's rule, kept: a restored campaign comes back as it was."""
    _keeps_for_a_month(campaign)
    session = await _seed(db, campaign, gm_user, binned_days_ago=30)
    binned_at = session.transcript_trashed_at
    campaign.deleted_at = datetime.now(timezone.utc) - timedelta(days=2)
    await db.flush()

    await _enforce_retention_async()
    await db.refresh(session)

    assert session.transcript is not None
    assert session.transcript_trashed_at == binned_at
    assert await _count(db, TranscriptSegment, session) == 2


async def test_a_run_in_flight_is_never_destroyed_under(
    db, campaign: Campaign, gm_user: User, same_task_session, clock
):
    _keeps_for_a_month(campaign)
    session = await _seed(db, campaign, gm_user, binned_days_ago=30)
    session.audio_processing_status = AudioProcessingStatus.processing
    await db.flush()

    await _enforce_retention_async()
    await db.refresh(session)

    assert session.transcript is not None
    assert session.transcript_trashed_at is not None


# ── 3. While it is in the bin ─────────────────────────────────────────────────


async def test_the_gm_is_told_it_is_in_the_bin_and_until_when(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User
):
    _keeps_for_a_month(campaign)
    session = await _seed(db, campaign, gm_user, binned_days_ago=2)

    body = (await gm_client.get(f"/api/sessions/{session.id}")).json()

    # Not served, even to the GM — and not "gone" either.
    assert body["transcript"] is None
    binned_at = datetime.fromisoformat(body["transcript_trashed_at"])
    assert binned_at == session.transcript_trashed_at
    assert datetime.fromisoformat(
        body["transcript_permanent_deletion_at"]
    ) == binned_at + timedelta(days=GRACE_DAYS)
    # The summary stays as written.
    assert body["summary"] == SUMMARY


async def test_a_transcript_not_in_the_bin_says_nothing_about_one(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User
):
    session = await _seed(db, campaign, gm_user)

    body = (await gm_client.get(f"/api/sessions/{session.id}")).json()

    assert body["transcript"] == session.transcript
    assert body["transcript_trashed_at"] is None
    assert body["transcript_permanent_deletion_at"] is None


async def test_a_player_reads_nothing_of_it_and_cannot_restore_it(
    db,
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
):
    campaign = campaign_with_player
    _keeps_for_a_month(campaign)
    session = await _seed(db, campaign, gm_user, binned_days_ago=2)

    body = (await player_client.get(f"/api/sessions/{session.id}")).json()
    assert body["transcript"] is None
    # Whether it is in the bin is the GM's to know, like the transcript itself.
    assert body["transcript_trashed_at"] is None
    assert body["transcript_permanent_deletion_at"] is None
    # What was published to players stays readable: the summary, the highlight.
    assert body["summary"] == SUMMARY
    highlights = (
        await player_client.get(f"/api/sessions/{session.id}/highlights")
    ).json()
    assert [h["text"] for h in highlights] == [
        "The lantern gutters as the water rises."
    ]

    spoken = await player_client.get(
        f"/api/campaigns/{campaign.id}/search-all",
        params={"q": "ferryman", "transcripts": 1},
    )
    assert spoken.status_code == 403
    memory = await player_client.get(
        f"/api/campaigns/{campaign.id}/search",
        params={"q": "ferryman", "include_transcripts": "true"},
    )
    assert memory.json() == []

    for method, path in (
        ("POST", f"/api/sessions/{session.id}/transcript/restore"),
        ("GET", f"/api/sessions/{session.id}/transcript-qa/speakers"),
        ("GET", f"/api/sessions/{session.id}/summarisation-runs"),
    ):
        refused = await player_client.request(method, path)
        assert refused.status_code == 403, path
    await db.refresh(session)
    assert session.transcript_trashed_at is not None


async def test_no_search_finds_a_binned_transcript_even_for_a_gm(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User
):
    _keeps_for_a_month(campaign)
    session = await _seed(db, campaign, gm_user, binned_days_ago=2)

    spoken = await gm_client.get(
        f"/api/campaigns/{campaign.id}/search-all",
        params={"q": "ferryman", "transcripts": 1},
    )
    assert [i for i in spoken.json()["items"] if i["spoken"]] == []
    # "ferryman" is in the transcript and not in the summary.
    memory = await gm_client.get(
        f"/api/campaigns/{campaign.id}/search",
        params={"q": "ferryman", "include_transcripts": "true"},
    )
    assert memory.json() == []
    speakers = await gm_client.get(f"/api/sessions/{session.id}/transcript-qa/speakers")
    assert speakers.json() == []


async def test_nothing_is_written_through_the_bin(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User
):
    """New words are refused; the null the GM was shown destroys nothing."""
    _keeps_for_a_month(campaign)
    session = await _seed(db, campaign, gm_user, binned_days_ago=2)
    words = session.transcript

    refused = await gm_client.patch(
        f"/api/sessions/{session.id}", json={"transcript": "Somebody else's words."}
    )
    assert refused.status_code == 409
    assert "trash" in refused.json()["detail"]

    # A form that sends back what it was shown — null — with another edit.
    saved = await gm_client.patch(
        f"/api/sessions/{session.id}",
        json={"transcript": None, "description": "The road east."},
    )
    assert saved.status_code == 200, saved.text
    await db.refresh(session)
    assert session.description == "The road east."
    assert session.transcript == words
    assert session.transcript_trashed_at is not None


async def test_a_binned_transcript_is_not_something_to_look_for_wiki_updates_in(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User
):
    """With no summary beside it, there is nothing a model may be sent."""
    _keeps_for_a_month(campaign)
    session = await _seed(db, campaign, gm_user, binned_days_ago=2, summary=None)

    resp = await gm_client.post(f"/api/sessions/{session.id}/lore-proposals/generate")

    assert resp.status_code == 400
    await db.refresh(session)
    assert session.lore_generation_status is None


# ── 4. Restore ────────────────────────────────────────────────────────────────


async def test_restore_brings_it_back_whole(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User
):
    _keeps_for_a_month(campaign)
    session = await _seed(db, campaign, gm_user, binned_days_ago=5)
    session.transcript_deletion_warned_at = datetime.now(timezone.utc)
    await db.flush()
    words = session.transcript
    processed = session.audio_processed_at

    resp = await gm_client.post(f"/api/sessions/{session.id}/transcript/restore")

    assert resp.status_code == 200, resp.text
    # The window has not changed, and the page is told so.
    assert resp.json()["returns_to_bin"] is True
    await db.refresh(session)
    assert session.transcript_trashed_at is None
    # Re-armed, so a second trip to the bin is warned about again.
    assert session.transcript_deletion_warned_at is None
    # The retention clock is not restarted by a restore (#791's rule).
    assert session.audio_processed_at == processed

    # The text.
    body = (await gm_client.get(f"/api/sessions/{session.id}")).json()
    assert body["transcript"] == words
    assert body["transcript_trashed_at"] is None
    # The structured lines.
    speakers = (
        await gm_client.get(f"/api/sessions/{session.id}/transcript-qa/speakers")
    ).json()
    assert {s["speaker_label"] for s in speakers} == {"Dana Whitlock", "Wren Ashdown"}
    # Search, both of them.
    spoken = (
        await gm_client.get(
            f"/api/campaigns/{campaign.id}/search-all",
            params={"q": "ferryman", "transcripts": 1},
        )
    ).json()
    hit = next(i for i in spoken["items"] if i["spoken"])
    assert hit["href"] == f"/sessions/{session.id}#t=60"
    memory = (
        await gm_client.get(
            f"/api/campaigns/{campaign.id}/search",
            params={"q": "ferryman", "include_transcripts": "true"},
        )
    ).json()
    assert [m["session_id"] for m in memory] == [str(session.id)]
    # A highlight's citation still lands on its line.
    highlight = (await gm_client.get(f"/api/sessions/{session.id}/highlights")).json()[
        0
    ]
    cited = next(
        line
        for line in body["transcript"].splitlines()
        if line.startswith(highlight["timestamp_ref"])
    )
    assert highlight["text"] in cited

    # Audited, as the admin's audio restore is — with no transcript text.
    audit = (
        (
            await db.execute(
                select(AuditLog).where(
                    AuditLog.event == "session.transcript_restored",
                    AuditLog.target_id == str(session.id),
                )
            )
        )
        .scalars()
        .one()
    )
    assert audit.actor_id == gm_user.id
    assert audit.campaign_id == campaign.id
    assert "ferryman" not in audit.description

    again = await gm_client.post(f"/api/sessions/{session.id}/transcript/restore")
    assert again.status_code == 409


async def test_a_restore_under_a_window_that_still_reaches_it_is_binned_again(
    db,
    gm_client: AsyncClient,
    campaign: Campaign,
    gm_user: User,
    same_task_session,
    clock,
):
    """As restored audio is under a day window: a restore is not a new policy.

    It buys a fresh grace, and the warning that goes with it; lengthening the
    window is what keeps a transcript.
    """
    _keeps_for_a_month(campaign)
    session = await _seed(db, campaign, gm_user, binned_days_ago=5)
    await gm_client.post(f"/api/sessions/{session.id}/transcript/restore")

    await _enforce_retention_async()
    await db.refresh(session)

    assert session.transcript is not None
    assert session.transcript_trashed_at == clock["now"]


async def test_a_restore_after_the_window_was_lengthened_stays_out(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User
):
    _keeps_for_a_month(campaign)
    session = await _seed(db, campaign, gm_user, binned_days_ago=5)
    campaign.transcript_retention_months = 12
    await db.flush()

    resp = await gm_client.post(f"/api/sessions/{session.id}/transcript/restore")

    assert resp.json()["returns_to_bin"] is False


# ── 5. What is in the bin does not travel ─────────────────────────────────────


async def _export(gm_client: AsyncClient, campaign: Campaign) -> zipfile.ZipFile:
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    assert resp.status_code == 200, resp.text
    return zipfile.ZipFile(io.BytesIO(resp.content))


async def test_an_export_leaves_a_binned_transcript_out(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User
):
    _keeps_for_a_month(campaign)
    session = await _seed(db, campaign, gm_user, binned_days_ago=2)

    archive = await _export(gm_client, campaign)

    data = json.loads(archive.read("data.json"))
    (exported,) = data["sessions"]
    assert exported["transcript"] is None
    assert exported["summary"] == SUMMARY
    # Its age travels, so an import does not restart any clock (#791).
    assert exported["audio_processed_at"] is not None
    # Nowhere in the archive, in any file: not the words, not the bin's stamp.
    for name in archive.namelist():
        text = archive.read(name).decode("utf-8", errors="replace")
        assert "ferryman" not in text, name
        assert "transcript_trashed_at" not in text, name

    # Restored, it travels again.
    await gm_client.post(f"/api/sessions/{session.id}/transcript/restore")
    data = json.loads((await _export(gm_client, campaign)).read("data.json"))
    assert "ferryman" in data["sessions"][0]["transcript"]


async def test_a_file_that_says_a_transcript_was_binned_imports_none(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User
):
    """There is no importing into the bin, so a hand-made file's binned
    transcript must not come in live. The session itself does."""
    await _seed(db, campaign, gm_user)
    archive = await _export(gm_client, campaign)
    data = json.loads(archive.read("data.json"))
    assert "ferryman" in data["sessions"][0]["transcript"]
    # The exporter never writes this; somebody's hands did.
    data["sessions"][0]["transcript_trashed_at"] = "2026-05-02T12:00:00+00:00"
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w") as out:
        for name in archive.namelist():
            body = json.dumps(data) if name == "data.json" else archive.read(name)
            out.writestr(name, body)

    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", made.getvalue(), "application/zip")},
        )
    )

    assert resp.status_code == 201, resp.text
    imported = (
        (
            await db.execute(
                select(Session).where(Session.campaign_id == resp.json()["id"])
            )
        )
        .scalars()
        .one()
    )
    assert imported.transcript is None
    assert imported.transcript_trashed_at is None
    assert imported.summary == SUMMARY
