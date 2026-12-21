"""Diarization on the bundled ASR server, opt-in (#1541, ASR API v3)."""

from unittest.mock import patch

import pytest

from app.providers import asr
from app.providers.errors import ProviderError

V3_HEALTH = {
    "api_version": 3,
    "model": "large-v3",
    "capabilities": {"word_timestamps": True, "diarization": True},
}

BODY = {
    "language": "en",
    "segments": [
        {
            "start": 0.0,
            "end": 2.0,
            "text": "hello there",
            "speaker": "SPEAKER_00",
            "words": [
                {
                    "word": "hello",
                    "start": 0.0,
                    "end": 1.0,
                    "score": 0.9,
                    "speaker": "SPEAKER_00",
                },
                {
                    "word": "there",
                    "start": 1.0,
                    "end": 2.0,
                    "score": 0.9,
                    "speaker": "SPEAKER_01",
                },
            ],
        }
    ],
    "speakers": [
        {"speaker": "SPEAKER_00", "seconds": 1.0, "turns": 1, "spread": 0.2},
        {"speaker": "SPEAKER_01", "seconds": 1.0, "turns": 1, "spread": None},
        {"nonsense": True},
    ],
}


def test_capability_flag_comes_from_health_and_defaults_off():
    assert asr._local_whisper_capabilities(V3_HEALTH).diarization is True
    v2 = {"api_version": 2, "capabilities": {"word_timestamps": True}}
    assert asr._local_whisper_capabilities(v2).diarization is False
    assert asr._local_whisper_capabilities(None).diarization is False


def test_aligned_segments_carry_speakers_only_when_asked():
    plain_words, plain = asr.parse_aligned_segments(BODY["segments"])
    assert plain[0].speaker is None and all(w.speaker is None for w in plain_words)

    words, segments = asr.parse_aligned_segments(BODY["segments"], diarize=True)
    assert segments[0].speaker == "SPEAKER_00"
    assert [w.speaker for w in words] == ["SPEAKER_00", "SPEAKER_01"]


def test_speakers_are_read_defensively():
    out = asr._parse_speakers(BODY["speakers"])
    assert [s["speaker"] for s in out] == ["SPEAKER_00", "SPEAKER_01"]
    assert out[0] == {
        "speaker": "SPEAKER_00",
        "seconds": 1.0,
        "turns": 1,
        "spread": 0.2,
    }
    assert out[1]["spread"] is None
    assert asr._parse_speakers(None) == ()


class _Resp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body
        self.headers = {}
        self.text = ""

    def json(self):
        return self._body


def fake_client(posts, health):
    class Client:
        def __init__(self, *a, timeout=None, **k):
            posts.append({"timeout": timeout})

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url, **k):
            return _Resp(200, health)

        async def post(self, url, *, headers=None, files=None, data=None):
            posts[-1]["data"] = dict(data)
            return _Resp(200, BODY)

    return Client


async def submit(health, **kwargs):
    asr.reset_capability_cache()
    posts: list = []
    provider = asr.LocalWhisperProvider("http://asr.invalid")
    audio = __import__("pathlib").Path(__file__)  # any readable file will do
    with patch("httpx.AsyncClient", fake_client(posts, health)), patch.object(
        asr, "enforce_input_limits", lambda *a, **k: None
    ):
        job = await provider.submit(track_id="room", audio_path=audio, **kwargs)
    return job.result, [p for p in posts if "data" in p][0]


@pytest.mark.real_asr_probe
async def test_a_diarized_request_sends_diarize_never_speaker_and_waits_longer():
    result, post = await submit(V3_HEALTH, diarize=True)
    assert post["data"]["diarize"] == "true"
    assert "speaker" not in post["data"]
    assert post["timeout"] >= 3600
    assert result.segments[0].speaker == "SPEAKER_00"
    assert [s["speaker"] for s in result.speakers] == ["SPEAKER_00", "SPEAKER_01"]


@pytest.mark.real_asr_probe
async def test_an_ordinary_request_is_unchanged():
    result, post = await submit(V3_HEALTH)
    assert post["data"] == {"speaker": "room"}
    assert result.segments[0].speaker is None and result.speakers == ()


@pytest.mark.real_asr_probe
async def test_diarizing_on_a_server_that_cannot_is_refused_before_a_request():
    v2 = {"api_version": 2, "capabilities": {"word_timestamps": True}}
    with pytest.raises(ProviderError):
        await submit(v2, diarize=True)
