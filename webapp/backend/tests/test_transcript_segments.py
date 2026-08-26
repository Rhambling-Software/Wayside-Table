"""Tests for persisted transcript segment rows (#335).

The transcript was a single flat Text column, and four places re-parsed it to
get at structure that had just been thrown away. These tests cover the rows
themselves and the ordering guarantee the rest of the pipeline now depends on —
beat evidence cites timestamps, so the same input must always render the same
lines.
"""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from app.services.audio_service import merge_attributed_transcript, order_segments


def _seg(start, speaker, text, owner="1", end=None):
    return {
        "start": start,
        "end": start if end is None else end,
        "speaker": speaker,
        "text": text,
        "track_owner_id": owner,
    }


# ── Ordering ──────────────────────────────────────────────────────────────────


def test_segments_are_ordered_by_start_time():
    ordered = order_segments(
        [_seg(30, "Bryn", "third"), _seg(10, "Kira", "first"), _seg(20, "GM", "second")]
    )
    assert [s["text"] for s in ordered] == ["first", "second", "third"]


def test_ties_are_broken_deterministically_by_track_owner():
    """Two speakers on the same second must render in a stable order.

    Before the tie-break, order depended on which path produced the segments:
    the VAD path feeds them in filename order, the session endpoint in whatever
    order the server returned. Beat evidence cites timestamps, so an unstable
    render would make citations unstable too.
    """
    a = [_seg(10, "Kira", "k", owner="222"), _seg(10, "Bryn", "b", owner="111")]
    b = list(reversed(a))

    assert [s["text"] for s in order_segments(a)] == [
        s["text"] for s in order_segments(b)
    ]
    assert [s["text"] for s in order_segments(a)] == ["b", "k"]


def test_ordering_survives_missing_owner_ids():
    # Older segments, or a path that has not been threaded through yet, must not
    # blow up the sort.
    ordered = order_segments(
        [
            {"start": 20, "end": 20, "speaker": "B", "text": "second"},
            {"start": 10, "end": 10, "speaker": "A", "text": "first"},
        ]
    )
    assert [s["text"] for s in ordered] == ["first", "second"]


def test_merge_renders_the_single_timestamp_form():
    # Load-bearing: beat evidence cites these stamps and beat_service parses
    # lines back out of this exact shape.
    rendered = merge_attributed_transcript([_seg(65, "Kira", "hello")])
    assert rendered == "[00:01:05] Kira: hello"


def test_merge_of_nothing_is_empty():
    assert merge_attributed_transcript([]) == ""


# ── Persistence ───────────────────────────────────────────────────────────────


@pytest.fixture
async def recorded_session(db: AsyncSession, campaign: Campaign, gm_user: User):
    session = Session(
        campaign_id=campaign.id,
        title="Recorded",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    return session


async def test_segments_persist_and_read_back_in_order(
    db: AsyncSession, recorded_session: Session
):
    for seq, seg in enumerate(
        order_segments(
            [_seg(30, "GM", "c"), _seg(10, "Kira", "a"), _seg(20, "Bryn", "b")]
        )
    ):
        db.add(
            TranscriptSegment(
                session_id=recorded_session.id,
                seq=seq,
                track_owner_id=seg["track_owner_id"],
                speaker_label=seg["speaker"],
                start_seconds=seg["start"],
                end_seconds=seg["end"],
                text=seg["text"],
            )
        )
    await db.flush()

    rows = (
        (
            await db.execute(
                select(TranscriptSegment)
                .where(TranscriptSegment.session_id == recorded_session.id)
                .order_by(TranscriptSegment.seq)
            )
        )
        .scalars()
        .all()
    )

    assert [r.text for r in rows] == ["a", "b", "c"]
    assert [r.seq for r in rows] == [0, 1, 2]


async def test_per_speaker_qa_becomes_a_query(
    db: AsyncSession, recorded_session: Session
):
    """ "This track had speech and produced no segments" was previously invisible.

    With rows it is a count, which is what #343 needs to distinguish a silently
    dropped speaker from someone who was simply quiet.
    """
    db.add_all(
        [
            TranscriptSegment(
                session_id=recorded_session.id,
                seq=0,
                track_owner_id="111",
                speaker_label="Kira",
                start_seconds=1,
                end_seconds=2,
                text="a",
            ),
            TranscriptSegment(
                session_id=recorded_session.id,
                seq=1,
                track_owner_id="111",
                speaker_label="Kira",
                start_seconds=3,
                end_seconds=4,
                text="b",
            ),
            TranscriptSegment(
                session_id=recorded_session.id,
                seq=2,
                track_owner_id="222",
                speaker_label="Bryn",
                start_seconds=5,
                end_seconds=6,
                text="c",
            ),
        ]
    )
    await db.flush()

    kira = (
        (
            await db.execute(
                select(TranscriptSegment).where(
                    TranscriptSegment.session_id == recorded_session.id,
                    TranscriptSegment.track_owner_id == "111",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(kira) == 2


async def test_segments_are_removed_with_their_session(
    db: AsyncSession, recorded_session: Session
):
    db.add(
        TranscriptSegment(
            session_id=recorded_session.id,
            seq=0,
            track_owner_id="111",
            speaker_label="Kira",
            start_seconds=1,
            end_seconds=2,
            text="a",
        )
    )
    await db.flush()
    session_id = recorded_session.id

    await db.delete(recorded_session)
    await db.flush()

    rows = (
        (
            await db.execute(
                select(TranscriptSegment).where(
                    TranscriptSegment.session_id == session_id
                )
            )
        )
        .scalars()
        .all()
    )
    assert rows == []


async def test_owner_is_stored_separately_from_the_rendered_label(
    db: AsyncSession, recorded_session: Session
):
    # The label is derived from the owner, never the other way round (#342), so
    # a server-side relabelling stays detectable rather than authoritative.
    db.add(
        TranscriptSegment(
            session_id=recorded_session.id,
            seq=0,
            track_owner_id="184623000000000000",
            speaker_label="Kira",
            start_seconds=1,
            end_seconds=2,
            text="a",
        )
    )
    await db.flush()

    row = (
        await db.execute(
            select(TranscriptSegment).where(
                TranscriptSegment.session_id == recorded_session.id
            )
        )
    ).scalar_one()
    assert row.track_owner_id == "184623000000000000"
    assert row.speaker_label == "Kira"
