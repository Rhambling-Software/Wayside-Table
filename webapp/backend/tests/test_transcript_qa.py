"""Per-speaker transcript QA over ``transcript_segments`` rows (#335).

#335's last unmet criterion: a query a GM can run to sanity-check a
recording — the motivating case being a track that captured forty minutes of
speech and produced zero transcribed segments, with nothing in the pipeline to
surface that on its own. These tests pin down the aggregation
(``transcript_qa_service.get_speaker_transcript_stats``) and that the new
endpoint is wired up GM-only, the same as the other transcript-derived
endpoints (``summarisation-runs``).
"""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import Session, SchedulingMode, SessionStatus
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from app.services import transcript_qa_service


def _row(session_id, seq, track_owner_id, speaker_label, start, end, text="hi"):
    return TranscriptSegment(
        session_id=session_id,
        seq=seq,
        track_owner_id=track_owner_id,
        speaker_label=speaker_label,
        start_seconds=start,
        end_seconds=end,
        text=text,
    )


# ── Service: aggregation ─────────────────────────────────────────────────────


async def test_stats_are_grouped_per_speaker_with_count_and_duration(
    db: AsyncSession, confirmed_session: Session
):
    """The whole point of the query: a GM reading this must be able to tell
    each speaker's segment count and total spoken time apart from the
    others'. A query that summed everything into one row, or mixed up two
    speakers' totals, would still "run" without erroring -- only checking the
    actual numbers per speaker catches that."""
    db.add_all(
        [
            _row(confirmed_session.id, 0, "111", "Alice", 0.0, 5.0),
            _row(confirmed_session.id, 1, "111", "Alice", 10.0, 12.5),
            _row(confirmed_session.id, 2, "222", "Bob", 6.0, 9.0),
        ]
    )
    await db.flush()

    stats = await transcript_qa_service.get_speaker_transcript_stats(
        db, confirmed_session.id
    )

    by_owner = {s.track_owner_id: s for s in stats}
    assert set(by_owner) == {"111", "222"}

    alice = by_owner["111"]
    assert alice.speaker_label == "Alice"
    assert alice.segment_count == 2
    assert alice.spoken_seconds == 5.0 + 2.5
    assert alice.first_seconds == 0.0
    assert alice.last_seconds == 12.5

    bob = by_owner["222"]
    assert bob.segment_count == 1
    assert bob.spoken_seconds == 3.0
    assert bob.first_seconds == 6.0
    assert bob.last_seconds == 9.0


async def test_same_label_on_two_tracks_is_not_merged_into_one_row(
    db: AsyncSession, confirmed_session: Session
):
    """A speaker label is resolved per session and can collide -- two
    different Discord accounts both landing on 'GM', say. Grouping on the
    label alone would silently fold two different people's stats into one
    row; track_owner_id is the part of the group key that keeps them apart."""
    db.add_all(
        [
            _row(confirmed_session.id, 0, "111", "GM", 0.0, 1.0),
            _row(confirmed_session.id, 1, "222", "GM", 2.0, 3.0),
        ]
    )
    await db.flush()

    stats = await transcript_qa_service.get_speaker_transcript_stats(
        db, confirmed_session.id
    )

    assert len(stats) == 2
    assert {s.track_owner_id for s in stats} == {"111", "222"}
    assert all(s.speaker_label == "GM" for s in stats)
    assert all(s.segment_count == 1 for s in stats)


async def test_results_are_ordered_by_first_appearance(
    db: AsyncSession, confirmed_session: Session
):
    """Ordered by when a speaker first appears, not insertion order or id --
    otherwise the same session could render this list in a different order on
    every call, which is exactly what 'deterministic' rules out."""
    db.add_all(
        [
            _row(confirmed_session.id, 0, "333", "Carol", 20.0, 21.0),
            _row(confirmed_session.id, 1, "111", "Alice", 0.0, 1.0),
            _row(confirmed_session.id, 2, "222", "Bob", 10.0, 11.0),
        ]
    )
    await db.flush()

    stats = await transcript_qa_service.get_speaker_transcript_stats(
        db, confirmed_session.id
    )

    assert [s.track_owner_id for s in stats] == ["111", "222", "333"]


async def test_a_session_with_no_rows_returns_an_empty_list(
    db: AsyncSession, confirmed_session: Session
):
    """The zero-segments case is exactly the motivating scenario for this
    query (a track that spoke for forty minutes and produced nothing) -- it
    must read back as an empty, queryable result, not an error, so a GM can
    tell 'nothing was transcribed' apart from 'the query itself is broken'."""
    stats = await transcript_qa_service.get_speaker_transcript_stats(
        db, confirmed_session.id
    )
    assert stats == []


# ── Router: GM-only ───────────────────────────────────────────────────────────


async def test_endpoint_returns_stats_for_the_gm(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    db.add(_row(confirmed_session.id, 0, "111", "Alice", 0.0, 5.0))
    await db.flush()

    resp = await gm_client.get(
        f"/api/sessions/{confirmed_session.id}/transcript-qa/speakers"
    )

    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0]["track_owner_id"] == "111"
    assert body[0]["segment_count"] == 1
    assert body[0]["spoken_seconds"] == 5.0


async def test_endpoint_is_gm_only(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """Beat evidence and other transcript-derived detail are GM-only
    (summarisation-runs, for the same reason); a track's segment counts and
    spoken-time totals are the same kind of detail and must be gated the
    same way, not left open to any campaign member."""
    session = Session(
        campaign_id=campaign_with_player.id,
        title="Player-visible campaign session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()

    resp = await player_client.get(f"/api/sessions/{session.id}/transcript-qa/speakers")

    assert resp.status_code == 403
