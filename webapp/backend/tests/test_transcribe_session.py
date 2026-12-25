"""Tests for the non-VAD transcription path (#342).

It used to send every speaker's track to ``/transcribe/session`` in one request
and recover attribution by mapping each returned label back to the track it was
sent for. That join is what #342 was opened about, and it cannot be repaired by
joining on a better key: a permutation of ids survives an id-join exactly as a
permutation of names survives a name-join, and nothing in the response can
confirm the very association it is asserting.

So the path now sends one file per request, like ``transcribe_track`` — which is
what the VAD path has always done, and VAD is on by default. A response can only
be about the file that was sent, so there is nothing left to permute.

These tests pin that directly against the HTTP layer, following the
``httpx.AsyncClient.post`` patching pattern in ``test_llm_transport.py``.
"""

from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from app.services.audio_service import transcribe_session
from app.services.recorded_tracks import Track


def _track(tmp_path: Path, owner_id: str, label: str) -> Track:
    path = tmp_path / f"{owner_id}.wav"
    path.write_bytes(b"RIFF....WAVEfmt ")
    return Track(path=path, label=label, owner_id=owner_id)


def _capturing_post(captured: dict, payload: dict):
    async def _post(self, url, **kwargs):
        captured["url"] = url
        captured["data"] = kwargs.get("data")
        captured["files"] = kwargs.get("files")
        return httpx.Response(200, json=payload)

    return _post


def _per_track_post(responses: dict[str, dict], seen: list | None = None):
    """Answer each single-file request based on the WAV that was sent.

    The whole point of the per-track path is that a response can only be about
    the file it was sent, so the double is keyed by filename rather than by call
    order — anything else would be modelling the join this design removed.
    """

    async def _post(self, url, **kwargs):
        # transcribe_track sends {"audio": (filename, handle, mimetype)}.
        files = kwargs.get("files") or {}
        entry = files.get("audio") if isinstance(files, dict) else None
        name = entry[0] if entry else ""
        if seen is not None:
            seen.append({"url": url, "name": name, "data": kwargs.get("data")})
        return httpx.Response(200, json=responses.get(name, {"segments": []}))

    return _post


async def test_every_track_is_sent_as_its_own_request(tmp_path):
    """One file per request is what removes the attribution join entirely."""
    tracks = [_track(tmp_path, "111", "Kira"), _track(tmp_path, "222", "Bryn")]
    seen: list = []
    responses = {
        "111.wav": {"segments": [{"start": 0.0, "end": 1.0, "text": "a"}]},
        "222.wav": {"segments": [{"start": 1.0, "end": 2.0, "text": "b"}]},
    }
    with patch.object(httpx.AsyncClient, "post", _per_track_post(responses, seen)):
        segments = await transcribe_session(tracks, "http://asr.lan:9000")

    assert [s["name"] for s in seen] == ["111.wav", "222.wav"]
    assert all(s["url"].endswith("/transcribe") for s in seen)
    # No `speakers` array — that was the join key of the multi-file request, and
    # the thing a permuting server could scramble. The singular `speaker` below
    # is sent *to* the server for its own labelling and is never read back.
    assert all("speakers" not in (s["data"] or {}) for s in seen)
    assert [(s["data"] or {}).get("speaker") for s in seen] == ["Kira", "Bryn"]
    assert [s["speaker"] for s in segments] == ["Kira", "Bryn"]
    assert [s["track_owner_id"] for s in segments] == ["111", "222"]


async def test_a_symmetric_swap_is_now_impossible(tmp_path):
    """The failure #342 was opened for, and the one an id-join could not fix.

    A server keying results by upload position returns Kira's audio labelled
    "Bryn" and Bryn's labelled "Kira". Under the old single-request join every
    label sent came back, so every segment resolved, every track received
    segments, `check_every_speaker_was_transcribed` passed — and the whole
    session was misattributed with nothing raised and nothing logged.

    Here each response is about the one file it answered, so the echoed name is
    simply ignored and the swap cannot express itself.
    """
    tracks = [_track(tmp_path, "111", "Kira"), _track(tmp_path, "222", "Bryn")]
    responses = {
        "111.wav": {
            "segments": [
                {"start": 0.0, "end": 1.0, "text": "Kira's words", "speaker": "Bryn"}
            ]
        },
        "222.wav": {
            "segments": [
                {"start": 1.0, "end": 2.0, "text": "Bryn's words", "speaker": "Kira"}
            ]
        },
    }
    with patch.object(httpx.AsyncClient, "post", _per_track_post(responses)):
        segments = await transcribe_session(tracks, "http://asr.lan:9000")

    by_text = {s["text"]: s["speaker"] for s in segments}
    assert by_text == {"Kira's words": "Kira", "Bryn's words": "Bryn"}


async def test_a_diarization_label_is_ignored_rather_than_fatal(tmp_path):
    """A server running diarization used to fail the whole session, because its
    labels were never among the ones sent. Now they are simply not consulted —
    the file says who it belongs to."""
    tracks = [_track(tmp_path, "111", "Kira")]
    responses = {
        "111.wav": {
            "segments": [
                {"start": 0.0, "end": 1.0, "text": "hello", "speaker": "SPEAKER_00"}
            ]
        }
    }
    with patch.object(httpx.AsyncClient, "post", _per_track_post(responses)):
        segments = await transcribe_session(tracks, "http://asr.lan:9000")

    assert [s["speaker"] for s in segments] == ["Kira"]


async def test_a_track_that_comes_back_empty_still_fails_loud(tmp_path):
    """Silent tracks are dropped before transcription (#348), so everything sent
    had audible speech in it — a speaker returning nothing was skipped, not
    quiet (#343). That guard must survive the move to per-file requests."""
    tracks = [_track(tmp_path, "111", "Kira"), _track(tmp_path, "222", "Bryn")]
    responses = {
        "111.wav": {"segments": [{"start": 0.0, "end": 1.0, "text": "a"}]},
        "222.wav": {"segments": []},
    }
    with patch.object(httpx.AsyncClient, "post", _per_track_post(responses)):
        with pytest.raises(RuntimeError):
            await transcribe_session(tracks, "http://asr.lan:9000")


async def test_empty_and_whitespace_only_segments_are_filtered_without_failing(
    tmp_path,
):
    tracks = [_track(tmp_path, "111", "Kira")]
    responses = {
        "111.wav": {
            "segments": [
                {"start": 0.0, "end": 1.0, "text": "real words"},
                {"start": 1.0, "end": 2.0, "text": "   "},
                {"start": 2.0, "end": 3.0, "text": ""},
                {"start": 3.0, "end": 4.0, "text": "also real"},
            ]
        }
    }
    with patch.object(httpx.AsyncClient, "post", _per_track_post(responses)):
        segments = await transcribe_session(tracks, "http://asr.lan:9000")

    assert [s["text"] for s in segments] == ["real words", "also real"]


async def test_a_pinned_language_reaches_every_track(tmp_path):
    """#419's per-campaign language was honoured on the VAD path and silently
    ignored on this one, because the single multi-file request took no language
    parameter. One file per request makes it the same call."""
    tracks = [_track(tmp_path, "111", "Kira"), _track(tmp_path, "222", "Bryn")]
    seen: list = []
    responses = {
        "111.wav": {"segments": [{"start": 0.0, "end": 1.0, "text": "a"}]},
        "222.wav": {"segments": [{"start": 1.0, "end": 2.0, "text": "b"}]},
    }
    with patch.object(httpx.AsyncClient, "post", _per_track_post(responses, seen)):
        await transcribe_session(tracks, "http://asr.lan:9000", language="is")

    assert all((s["data"] or {}).get("language") == "is" for s in seen)


# ── The per-track path, tested directly (#342) ───────────────────────────────
#
# `transcribe_track` is the function whose whole claim is that it never reads
# the server's echoed speaker field — and it is the *default* production path,
# because VAD is on by default (settings_service.VAD_DEFAULT_ENABLED) and the
# VAD path routes every span through it.
#
# It had no direct test. Every VAD test patches it out and its doubles return a
# pre-baked `"speaker": track.label`, so reverting the fix to
# `seg.get("speaker") or track.label` — the exact defect #342 names as its
# second site — passed the entire suite. Verified by mutation, not assumed.


async def test_transcribe_track_ignores_the_servers_echoed_speaker(tmp_path):
    """The file was sent for a known owner; the echo is advisory at most.

    Fails if `transcribe_track` ever prefers the echo again.
    """
    from app.services.audio_service import transcribe_track

    track = _track(tmp_path, "111", "Kira")
    payload = {
        "segments": [
            # A diarization label, and a real other participant's name — the two
            # shapes that silently relabelled a whole track.
            {
                "start": 0.0,
                "end": 2.0,
                "text": "I check the rune.",
                "speaker": "SPEAKER_00",
            },
            {"start": 2.0, "end": 4.0, "text": "It goes dark.", "speaker": "Bryn"},
        ]
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        segments = await transcribe_track(track, "http://asr.lan:9000")

    assert [s["speaker"] for s in segments] == ["Kira", "Kira"]
    assert [s["track_owner_id"] for s in segments] == ["111", "111"]


async def test_transcribe_track_attributes_a_segment_with_no_speaker_field(tmp_path):
    """A server that omits `speaker` entirely must still attribute correctly —
    ownership is known from the upload, not recovered from the response."""
    from app.services.audio_service import transcribe_track

    track = _track(tmp_path, "222", "Bryn")
    payload = {"segments": [{"start": 0.0, "end": 1.0, "text": "Hello."}]}
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        segments = await transcribe_track(track, "http://asr.lan:9000")

    assert segments[0]["speaker"] == "Bryn"
    assert segments[0]["track_owner_id"] == "222"
