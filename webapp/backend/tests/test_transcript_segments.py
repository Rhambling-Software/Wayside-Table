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
from app.services.transcript_assembly import (
    mark_overlapping,
    merge_attributed_transcript,
    order_segments,
    render_transcript_from_rows,
)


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


def test_ordering_is_deterministic_across_repeated_runs():
    # Beat evidence cites timestamps, so the same input must always render the
    # same lines (#345) — this is the whole determinism guarantee, exercised
    # directly rather than only through the tie-break case above.
    segments = [
        _seg(30, "Bryn", "third", owner="3"),
        _seg(10, "Kira", "first", owner="1"),
        _seg(20, "GM", "second", owner="2"),
        _seg(10, "Alice", "first-tied", owner="4"),
    ]
    first_run = [s["text"] for s in order_segments(segments)]
    second_run = [s["text"] for s in order_segments(segments)]
    assert first_run == second_run


def test_merge_renders_the_single_timestamp_form():
    # Load-bearing: beat evidence cites these stamps and beat_service parses
    # lines back out of this exact shape.
    rendered = merge_attributed_transcript([_seg(65, "Kira", "hello")])
    assert rendered == "[00:01:05] Kira: hello"


def test_merge_of_nothing_is_empty():
    assert merge_attributed_transcript([]) == ""


# ── Overlapping speech (#345) ─────────────────────────────────────────────────


def test_a_non_overlapping_transcript_renders_exactly_as_before():
    # Regression guard: this is the important one. Ordinary, non-overlapping
    # dialogue must be byte-for-byte identical to the pre-#345 format.
    segments = [
        _seg(10, "Kira", "I open the door.", end=12, owner="1"),
        _seg(15, "Bryn", "Careful.", end=16, owner="2"),
        _seg(20, "GM", "It creaks open.", end=23, owner="3"),
    ]
    rendered = merge_attributed_transcript(segments)
    assert rendered == "\n".join(
        [
            "[00:00:10] Kira: I open the door.",
            "[00:00:15] Bryn: Careful.",
            "[00:00:20] GM: It creaks open.",
        ]
    )


def test_two_overlapping_segments_from_different_tracks_both_render_ranges():
    segments = [
        _seg(10, "Kira", "long line", end=25, owner="1"),
        _seg(12, "GM", "interjection", end=14, owner="2"),
    ]
    rendered = merge_attributed_transcript(segments)
    assert rendered == "\n".join(
        [
            "[00:00:10-00:00:25] Kira: long line",
            "[00:00:12-00:00:14] GM: interjection",
        ]
    )


def test_adjacent_segments_from_the_same_track_never_get_a_range():
    # Same owner: never "overlap" in the sense that matters, even if their
    # timings nest or touch.
    segments = [
        _seg(10, "Kira", "one", end=20, owner="1"),
        _seg(12, "Kira", "two", end=14, owner="1"),
    ]
    rendered = merge_attributed_transcript(segments)
    assert rendered == "\n".join(
        [
            "[00:00:10] Kira: one",
            "[00:00:12] Kira: two",
        ]
    )


def test_mark_overlapping_uses_speaker_label_when_owner_is_absent():
    segments = order_segments(
        [
            {"start": 10, "end": 25, "speaker": "Kira", "text": "a"},
            {"start": 12, "end": 14, "speaker": "GM", "text": "b"},
        ]
    )
    assert mark_overlapping(segments) == {0, 1}


def test_touching_but_not_overlapping_segments_are_not_flagged():
    # b starts exactly when a ends: not simultaneous.
    segments = order_segments(
        [
            _seg(0, "Kira", "a", end=1, owner="1"),
            _seg(1, "Bryn", "b", end=2, owner="2"),
        ]
    )
    assert mark_overlapping(segments) == set()


def test_merge_and_render_from_rows_agree_on_overlapping_segments():
    """Round-trip: a fresh render and a re-render from its own rows must match.

    ``reminder_tasks`` detects a hand-edited transcript by comparing
    ``session.transcript`` against ``render_transcript_from_rows(rows)`` — that
    equality must hold for a freshly processed session, overlaps included.
    """
    segments = [
        _seg(10, "Kira", "long line", end=25, owner="1"),
        _seg(12, "GM", "interjection", end=14, owner="2"),
        _seg(40, "Bryn", "later, alone", end=42, owner="3"),
    ]

    class _Row:
        def __init__(self, seq, seg):
            self.seq = seq
            self.track_owner_id = seg["track_owner_id"]
            self.speaker_label = seg["speaker"]
            self.start_seconds = seg["start"]
            self.end_seconds = seg["end"]
            self.text = seg["text"]

    rows = [_Row(seq, seg) for seq, seg in enumerate(order_segments(segments))]

    assert merge_attributed_transcript(segments) == render_transcript_from_rows(rows)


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


def test_mark_overlapping_does_not_depend_on_the_caller_sorting_first():
    """The sweep stops early on start order, so it has to establish that order
    itself rather than trust the caller.

    ``render_transcript_from_rows`` renders in stored ``seq`` order and
    deliberately does not re-derive the sort — exactly the shape of precondition
    that holds today and quietly stops holding after some later change. A
    violated precondition here would mark *fewer* overlaps, which reads as
    "nobody talked over anyone" rather than as an error.
    """
    segments = [
        {"start": 40.0, "end": 44.0, "track_owner_id": "b", "speaker": "Bryn"},
        {"start": 10.0, "end": 35.0, "track_owner_id": "a", "speaker": "Kira"},
        {"start": 12.0, "end": 14.0, "track_owner_id": "b", "speaker": "Bryn"},
    ]

    # Indices refer to the list as given, whatever order that is.
    assert mark_overlapping(segments) == {1, 2}

    ordered = order_segments(segments)
    assert mark_overlapping(ordered) == {
        ordered.index(segments[1]),
        ordered.index(segments[2]),
    }


# ── Per-word timings on a row (#352) ──────────────────────────────────────────


V2_HEALTH = {
    "status": "ok",
    "model_loaded": True,
    "api_version": 2,
    "capabilities": {
        "word_timestamps": True,
        "initial_prompt": True,
        "vad": True,
        "alignment": True,
        "concurrency_limit": 1,
    },
}


def _install_v2(monkeypatch, body):
    import httpx

    def handler(request):
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json=V2_HEALTH)
        return httpx.Response(200, json=body)

    class _Mocked(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _Mocked)


async def test_words_round_trip_through_a_row(
    db: AsyncSession, recorded_session: Session
):
    words = [
        {"word": "we", "start": 10.0, "end": 10.3, "interpolated": False},
        {"word": "open", "start": 10.3, "end": 10.9, "interpolated": True},
    ]
    db.add(
        TranscriptSegment(
            session_id=recorded_session.id,
            seq=0,
            track_owner_id="111",
            speaker_label="Kira",
            start_seconds=10.0,
            end_seconds=10.9,
            text="we open",
            words=words,
        )
    )
    await db.flush()
    db.expunge_all()

    row = (
        await db.execute(
            select(TranscriptSegment).where(
                TranscriptSegment.session_id == recorded_session.id
            )
        )
    ).scalar_one()

    assert row.words == words
    assert row.words[1]["interpolated"] is True


async def test_a_row_written_without_words_reads_back_as_not_recorded(
    db: AsyncSession, recorded_session: Session
):
    """Every session transcribed before #352, and nothing is backfilled.

    ``None`` rather than ``[]``: "this run recorded no words" and "this
    utterance had none" are different claims, and only the first is true of an
    old session. Inventing spans to fill the column would put an estimate in the
    one place whose purpose is to tell measured from estimated.
    """
    db.add(
        TranscriptSegment(
            session_id=recorded_session.id,
            seq=0,
            track_owner_id="111",
            speaker_label="Kira",
            start_seconds=1.0,
            end_seconds=2.0,
            text="from before",
        )
    )
    await db.flush()
    db.expunge_all()

    row = (
        await db.execute(
            select(TranscriptSegment).where(
                TranscriptSegment.session_id == recorded_session.id
            )
        )
    ).scalar_one()

    assert row.words is None
    assert render_transcript_from_rows([row]) == "[00:00:01] Kira: from before"


@pytest.mark.real_asr_probe
async def test_the_persisted_shape_is_the_same_whichever_provider_measured_it(
    db: AsyncSession, recorded_session: Session, monkeypatch, tmp_path
):
    """One code path for both, asserted rather than assumed.

    The managed adapter (#350) and the bundled server (#352) both return real
    word timings, through two entirely different wire formats and with
    confidence values on two different scales. If the stored shape differed by
    provider, every reader would have to know which one ran — the coupling
    ``app.providers`` exists to remove — and a campaign that changed provider
    mid-season would have two kinds of transcript in one table.

    So: drive both adapters over the same measured timings and require the
    persisted rows to come out identical.
    """
    from app.providers.asr import LocalWhisperProvider
    from app.providers.stub import StubAsrProvider
    from app.services.audio_service import words_as_dicts

    audio = tmp_path / "track.wav"
    audio.write_bytes(b"RIFF....")

    stub = StubAsrProvider()
    stub_result = (await stub.submit(track_id="Kira", audio_path=audio)).result

    # A v2 body reporting exactly what the stub measured — plus a confidence on
    # a different scale, which is precisely what must not reach the row.
    body = {
        "api_version": 2,
        "language": "en",
        "segments": [
            {
                "start": seg.start,
                "end": seg.end,
                "text": seg.text,
                "words": [
                    {"word": w.text, "start": w.start, "end": w.end, "score": 0.42}
                    for w in seg.words
                ],
            }
            for seg in stub_result.segments
        ],
    }
    _install_v2(monkeypatch, body)
    local_result = (
        await LocalWhisperProvider("http://asr.lan:9000").submit(
            track_id="Kira", audio_path=audio
        )
    ).result

    assert [w.confidence for w in stub_result.words] != [
        w.confidence for w in local_result.words
    ]

    for name, result in (("stub", stub_result), ("local", local_result)):
        for seq, seg in enumerate(result.segments):
            db.add(
                TranscriptSegment(
                    session_id=recorded_session.id,
                    seq=seq if name == "stub" else seq + 100,
                    track_owner_id=name,
                    speaker_label="Kira",
                    start_seconds=seg.start,
                    end_seconds=seg.end,
                    text=seg.text,
                    words=words_as_dicts(seg.words) or None,
                )
            )
    await db.flush()
    db.expunge_all()

    stored = (
        await db.execute(
            select(TranscriptSegment)
            .where(TranscriptSegment.session_id == recorded_session.id)
            .order_by(TranscriptSegment.seq)
        )
    ).scalars()
    rows: dict[str, list] = {}
    for row in stored:
        rows.setdefault(row.track_owner_id, []).append(row.words)

    assert rows["stub"] == rows["local"]
    assert rows["stub"][0][0]["interpolated"] is False
    assert set(rows["stub"][0][0]) == {"word", "start", "end", "interpolated"}
