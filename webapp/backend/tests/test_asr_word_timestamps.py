"""Real word spans from the #352 server, and honest ones where it had none.

Forced alignment is not all-or-nothing. WhisperX places most words to the
centisecond and gives up on some — a number spoken over laughter, a proper noun
its phoneme model has never seen — writing ``null`` into that word's ``start``,
``end`` and ``score``. When alignment fails for a whole utterance the segment
comes back with ``"words": []``.

So there are three shapes on the wire and the point of these tests is that each
gets a different answer, rather than the whole track being rounded to whichever
is worst:

* an aligned word is *measured* — ``interpolated=False``, confidence carried
* an unaligned word is placed between its aligned neighbours and *marked*
* an unaligned segment falls back to the pre-#352 whole-segment interpolation

and the last of those is asserted to be byte-for-byte what a v1 deployment has
always produced, because a self-hoster who has not updated their image must get
exactly the transcripts they got yesterday.
"""

from __future__ import annotations

import httpx
import pytest

from app.providers.asr import (
    DEGRADED_INTERPOLATED_WORDS,
    DEGRADED_NO_CONFIDENCE,
    parse_aligned_segments,
    segments_to_words,
)
from app.providers.registry import resolve_asr_provider


EPSILON = 1e-6
ENDPOINT = "http://whisper.words.invalid:9000"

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
V1_HEALTH = {"status": "ok", "model_loaded": True}


def _w(word, start, end, score=0.9):
    return {"word": word, "start": start, "end": end, "score": score}


def _null(word):
    return {"word": word, "start": None, "end": None, "score": None}


def _install(monkeypatch, health, body):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json=health)
        return httpx.Response(200, json=body)

    class _Mocked(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _Mocked)


async def _transcribe(monkeypatch, tmp_path, health, body):
    audio = tmp_path / "track.wav"
    audio.write_bytes(b"RIFF....")
    _install(monkeypatch, health, body)
    provider = resolve_asr_provider(ENDPOINT)
    job = await provider.submit(track_id="t1", audio_path=audio)
    return job.result, provider


# ── The parser, on its own ────────────────────────────────────────────────────


def test_aligned_words_are_taken_as_measured():
    words, segments = parse_aligned_segments(
        [
            {
                "start": 0.0,
                "end": 2.0,
                "text": "we open the door",
                "words": [
                    _w("we", 0.10, 0.32),
                    _w("open", 0.32, 0.88, 0.71),
                    _w("the", 0.88, 1.02),
                    _w("door", 1.02, 1.90),
                ],
            }
        ]
    )

    assert [w.text for w in words] == ["we", "open", "the", "door"]
    assert [w.start for w in words] == [0.10, 0.32, 0.88, 1.02]
    assert all(not w.interpolated for w in words)
    assert words[1].confidence == 0.71
    assert len(segments) == 1
    assert segments[0].words == words


def test_an_unaligned_word_is_placed_between_its_neighbours():
    """And *only* it. One word nobody could place must not downgrade the rest."""
    words, _ = parse_aligned_segments(
        [
            {
                "start": 0.0,
                "end": 4.0,
                "text": "roll a d20 now",
                "words": [
                    _w("roll", 0.0, 1.0),
                    _null("a"),
                    _null("d20"),
                    _w("now", 3.0, 4.0),
                ],
            }
        ]
    )

    assert [w.interpolated for w in words] == [False, True, True, False]
    # The gap is [1.0, 3.0]; "a" and "d20" split it by character length, 1:3.
    assert words[1].start == pytest.approx(1.0)
    assert words[1].end == pytest.approx(1.5)
    assert words[2].start == pytest.approx(1.5)
    assert words[2].end == pytest.approx(3.0)
    # The measured neighbours are untouched.
    assert words[0].end == pytest.approx(1.0)
    assert words[3].start == pytest.approx(3.0)
    # Nothing invented claims a confidence.
    assert words[1].confidence is None
    assert words[3].confidence == 0.9


def test_unaligned_words_at_the_edges_use_the_segment_bounds():
    words, _ = parse_aligned_segments(
        [
            {
                "start": 10.0,
                "end": 14.0,
                "text": "um yes obviously",
                "words": [_null("um"), _w("yes", 11.0, 12.0), _null("obviously")],
            }
        ]
    )

    assert words[0].start == pytest.approx(10.0)
    assert words[0].end == pytest.approx(11.0)
    assert words[2].start == pytest.approx(12.0)
    assert words[2].end == pytest.approx(14.0)


def test_a_segment_whose_alignment_failed_gets_the_whole_segment_treatment():
    """``"words": []`` is the pre-#352 case, per segment rather than per track."""
    raw = {"start": 0.0, "end": 4.0, "text": "a troll waits below", "words": []}

    words, segments = parse_aligned_segments([raw])
    legacy_words, legacy_segments = segments_to_words([dict(raw)])

    assert [(w.text, w.start, w.end) for w in words] == [
        (w.text, w.start, w.end) for w in legacy_words
    ]
    assert all(w.interpolated for w in words)
    assert segments[0].start == legacy_segments[0].start
    assert segments[0].end == legacy_segments[0].end


def test_a_segment_with_every_word_unaligned_falls_back_the_same_way():
    words, _ = parse_aligned_segments(
        [
            {
                "start": 0.0,
                "end": 4.0,
                "text": "a troll waits below",
                "words": [_null(t) for t in ("a", "troll", "waits", "below")],
            }
        ]
    )

    assert all(w.interpolated for w in words)
    assert words[0].start == pytest.approx(0.0)
    assert words[-1].end == pytest.approx(4.0)


def test_words_stay_monotonic_across_segments():
    """Interpolation is clamped so an invented span never precedes a measured one.

    The floor matters where a segment opens with an unaligned word: the segment
    start is the server's summary and can sit *before* the previous segment's
    last measured word, so filling from it unclamped would emit a word that
    starts in the past.
    """
    words, _ = parse_aligned_segments(
        [
            {
                "start": 0.0,
                "end": 2.0,
                "text": "we open the door",
                "words": [_w("we", 0.0, 0.5), _w("open", 0.5, 2.2)],
            },
            {
                "start": 2.0,
                "end": 5.0,
                "text": "and step through",
                "words": [_null("and"), _w("step", 3.0, 4.0), _w("through", 4.0, 5.0)],
            },
        ]
    )

    for earlier, later in zip(words, words[1:]):
        assert earlier.start <= earlier.end + EPSILON
        assert earlier.end <= later.start + EPSILON


def test_segment_bounds_widen_to_hold_their_words():
    """The words are the measurement; the segment is a summary of them."""
    _, segments = parse_aligned_segments(
        [
            {
                "start": 1.0,
                "end": 2.0,
                "text": "we open",
                "words": [_w("we", 0.8, 1.4), _w("open", 1.4, 2.6)],
            }
        ]
    )

    assert segments[0].start == pytest.approx(0.8)
    assert segments[0].end == pytest.approx(2.6)


def test_empty_and_junk_segments_are_dropped():
    words, segments = parse_aligned_segments(
        [
            {"start": 0.0, "end": 1.0, "text": "   ", "words": [_w("x", 0.0, 1.0)]},
            {"start": 1.0, "end": 2.0, "text": "kept", "words": "not-a-list"},
            {
                "start": 2.0,
                "end": 3.0,
                "text": "also kept",
                "words": [_w("also", 2.0, 2.5), "junk", {"word": "  "}],
            },
        ]
    )

    assert [s.text for s in segments] == ["kept", "also kept"]
    # "kept" had no usable words at all, so it is interpolated whole.
    assert [w.text for w in words[:1]] == ["kept"]
    assert words[0].interpolated is True


def test_a_word_with_half_a_span_is_not_a_measurement():
    words, _ = parse_aligned_segments(
        [
            {
                "start": 0.0,
                "end": 2.0,
                "text": "one two",
                "words": [
                    {"word": "one", "start": 0.0, "end": None, "score": 0.5},
                    _w("two", 1.0, 2.0),
                ],
            }
        ]
    )

    assert words[0].interpolated is True
    assert words[0].confidence is None


# ── What the result admits ────────────────────────────────────────────────────


@pytest.mark.real_asr_probe
async def test_a_fully_aligned_result_is_not_marked_degraded(monkeypatch, tmp_path):
    result, provider = await _transcribe(
        monkeypatch,
        tmp_path,
        V2_HEALTH,
        {
            "api_version": 2,
            "language": "en",
            "segments": [
                {
                    "start": 0.0,
                    "end": 2.0,
                    "text": "we open the door",
                    "words": [
                        _w("we", 0.0, 0.3),
                        _w("open", 0.3, 0.9),
                        _w("the", 0.9, 1.2),
                        _w("door", 1.2, 2.0),
                    ],
                }
            ],
        },
    )

    assert provider.capabilities.word_timestamps is True
    assert result.degraded == ()
    assert all(not w.interpolated for w in result.words)


@pytest.mark.real_asr_probe
async def test_one_unaligned_word_marks_the_result_and_nothing_more(
    monkeypatch, tmp_path
):
    """``word_timestamps_interpolated`` is True if *any* word was interpolated.

    It is a claim about this track, not about the endpoint — which is why #358's
    panel keeps showing the endpoint as capable while this run says some of its
    timings were filled in.
    """
    result, provider = await _transcribe(
        monkeypatch,
        tmp_path,
        V2_HEALTH,
        {
            "api_version": 2,
            "language": "en",
            "segments": [
                {
                    "start": 0.0,
                    "end": 3.0,
                    "text": "roll a d20",
                    "words": [_w("roll", 0.0, 1.0), _null("a"), _w("d20", 2.0, 3.0)],
                }
            ],
        },
    )

    assert DEGRADED_INTERPOLATED_WORDS in result.degraded
    assert DEGRADED_NO_CONFIDENCE not in result.degraded
    assert provider.capabilities.word_timestamps is True


@pytest.mark.real_asr_probe
async def test_silence_admits_nothing(monkeypatch, tmp_path):
    result, _ = await _transcribe(
        monkeypatch, tmp_path, V2_HEALTH, {"api_version": 2, "segments": []}
    )

    assert result.words == ()
    assert result.segments == ()
    assert result.degraded == ()


# ── The v1 server is untouched ────────────────────────────────────────────────


@pytest.mark.real_asr_probe
async def test_a_v1_response_produces_exactly_the_old_result(monkeypatch, tmp_path):
    """The regression that would cost a self-hoster their transcripts.

    Everything about the pre-#352 path — the interpolation, the segment bounds,
    both degradation codes — has to survive #352 unchanged, because the server
    that produces it is still supported and still deployed.
    """
    segments = [
        {"start": 0.0, "end": 2.0, "text": "we open the door", "speaker": "SPEAKER_00"},
        {"start": 2.0, "end": 3.0, "text": ""},
        {"start": 5.0, "end": 7.5, "text": "a troll waits below"},
    ]

    result, provider = await _transcribe(
        monkeypatch, tmp_path, V1_HEALTH, {"segments": segments, "language": "en"}
    )

    expected_words, expected_segments = segments_to_words(
        [dict(seg) for seg in segments if (seg.get("text") or "").strip()]
    )

    assert provider.capabilities.word_timestamps is False
    assert result.words == expected_words
    assert result.segments == expected_segments
    assert result.degraded == (DEGRADED_INTERPOLATED_WORDS, DEGRADED_NO_CONFIDENCE)
    assert result.text == "we open the door a troll waits below"


@pytest.mark.real_asr_probe
async def test_words_behind_an_unreachable_health_are_not_used_but_are_reported(
    monkeypatch, tmp_path, caplog
):
    """``/transcribe`` reachable, ``/health`` not — one proxy rule away from words.

    The declaration decides how the body is read, so that what the adapter says
    and what it returns can never disagree. That is the right trade, but it is
    silent unless something says so, and "your timings are estimated because
    your health check is behind a proxy" is not a conclusion an operator will
    reach unaided.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/health"):
            return httpx.Response(404, text="not found")
        return httpx.Response(
            200,
            json={
                "api_version": 2,
                "segments": [
                    {
                        "start": 0.0,
                        "end": 1.0,
                        "text": "we open",
                        "words": [_w("we", 0.0, 0.4), _w("open", 0.4, 1.0)],
                    }
                ],
            },
        )

    class _Mocked(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _Mocked)
    audio = tmp_path / "track.wav"
    audio.write_bytes(b"RIFF....")

    with caplog.at_level("WARNING"):
        job = await resolve_asr_provider(ENDPOINT).submit(
            track_id="t1", audio_path=audio
        )

    assert all(w.interpolated for w in job.result.words)
    assert any("/health" in record.getMessage() for record in caplog.records)
