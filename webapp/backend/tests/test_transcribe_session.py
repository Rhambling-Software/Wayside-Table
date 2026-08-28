"""Tests for ``transcribe_session``, the default (non-VAD) transcription path
that sends every speaker's track to ``/transcribe/session`` in one request
and gets back a single merged, cross-speaker list of segments (#342).

Unlike the per-track path (``transcribe_track``), which never even looks at
the server's echoed ``speaker`` field, this path has no file to attribute a
segment to directly — it recovers attribution by mapping each returned label
back to the track that label was sent for. That recovery step is exactly what
#342 broke: a diarization label the server invented used to flow straight
into the transcript as if it were a person, silently overriding the track's
real, known owner. These tests pin the fix directly against the HTTP layer,
following the ``httpx.AsyncClient.post`` patching pattern in
``test_llm_transport.py``.
"""

import json
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from app.services.audio_service import Track, transcribe_session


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


async def test_rejects_a_server_echoed_diarization_label_never_sent(tmp_path):
    """The headline case #342 exists for.

    If this didn't raise, a diarization label the server invented on its own
    (never sent, never chosen by anyone) would flow into the transcript as if
    it were a real participant — exactly the bug #342 was opened to stop.
    """
    kira = _track(tmp_path, "111", "Kira")
    bryn = _track(tmp_path, "222", "Bryn")
    payload = {
        "segments": [
            {"start": 0.0, "end": 1.0, "text": "hello there", "speaker": "Kira"},
            {"start": 1.0, "end": 2.0, "text": "hi back", "speaker": "Bryn"},
            # The server's own diarization identity, never part of `speakers`.
            {
                "start": 2.0,
                "end": 3.0,
                "text": "unlabeled mutter",
                "speaker": "SPEAKER_00",
            },
        ]
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        with pytest.raises(RuntimeError, match="SPEAKER_00"):
            await transcribe_session([kira, bryn], "http://whisper.example")


async def test_results_out_of_order_are_attributed_by_label_not_position(tmp_path):
    """Proves attribution keys off the echoed label, not array/upload order.

    If this ever regressed to matching ``tracks[i]`` against
    ``response_segments[i]`` — a tempting simplification since both lists are
    the same length — every session where the server doesn't happen to return
    results in upload order would swap two players' dialogue. A session
    server merging concurrent per-file transcriptions has no reason to
    preserve that order.
    """
    kira = _track(tmp_path, "111", "Kira")
    bryn = _track(tmp_path, "222", "Bryn")
    # Bryn's line comes back first, ahead of the first-uploaded track (Kira).
    payload = {
        "segments": [
            {"start": 5.0, "end": 6.0, "text": "bryn's line", "speaker": "Bryn"},
            {"start": 0.0, "end": 1.0, "text": "kira's line", "speaker": "Kira"},
        ]
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        segments = await transcribe_session([kira, bryn], "http://whisper.example")

    by_text = {s["text"]: s for s in segments}
    assert by_text["bryn's line"]["track_owner_id"] == "222"
    assert by_text["bryn's line"]["speaker"] == "Bryn"
    assert by_text["kira's line"]["track_owner_id"] == "111"
    assert by_text["kira's line"]["speaker"] == "Kira"


async def test_a_full_identity_swap_to_another_known_speaker_fails_loud(tmp_path):
    """The real misattribution vector: the server doesn't invent a label, it
    borrows a *different real* participant's name.

    ``by_label`` has no way to tell this apart from a correct echo — both are
    labels that were genuinely sent. What catches it here is that Bryn's
    track then has nothing recorded under Bryn's own name at all, and this
    path treats any such absence as fatal (there is no VAD-derived speech
    duration on this path to excuse it, unlike the VAD path's quiet-player
    allowance). If this stopped raising, Bryn's entire turn would be silently
    folded into Kira's line — one person's dialogue erased, another person
    credited with words they never said, and nothing in the transcript would
    look wrong.
    """
    kira = _track(tmp_path, "111", "Kira")
    bryn = _track(tmp_path, "222", "Bryn")
    # Both segments — including what was actually Bryn's audio — come back
    # labeled "Kira". "Bryn" never appears anywhere in the response.
    payload = {
        "segments": [
            {"start": 0.0, "end": 1.0, "text": "kira's real words", "speaker": "Kira"},
            {
                "start": 1.0,
                "end": 2.0,
                "text": "actually bryn's words",
                "speaker": "Kira",
            },
        ]
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        with pytest.raises(RuntimeError, match="Bryn"):
            await transcribe_session([kira, bryn], "http://whisper.example")


async def test_happy_path_attributes_every_track_correctly(tmp_path):
    """Baseline correctness: a well-behaved server must still work.

    If this broke, every ordinary session — not just the adversarial ones
    above — would lose content or misattribute it, since this is the same
    merge/attribution code the edge-case tests exercise.
    """
    kira = _track(tmp_path, "111", "Kira")
    bryn = _track(tmp_path, "222", "Bryn")
    payload = {
        "segments": [
            {"start": 0.0, "end": 1.5, "text": "first line", "speaker": "Kira"},
            {"start": 1.5, "end": 3.0, "text": "second line", "speaker": "Bryn"},
        ]
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        segments = await transcribe_session([kira, bryn], "http://whisper.example")

    assert segments == [
        {
            "start": 0.0,
            "end": 1.5,
            "text": "first line",
            "speaker": "Kira",
            "track_owner_id": "111",
        },
        {
            "start": 1.5,
            "end": 3.0,
            "text": "second line",
            "speaker": "Bryn",
            "track_owner_id": "222",
        },
    ]


async def test_the_speakers_sent_are_exactly_the_tracks_own_labels(tmp_path):
    """Pins the sending side of "labels come from track.label, never the
    server's echo": the ``speakers`` field this module sends is built from
    ``track.label``, not from anything the server has said before.

    If this drifted — e.g. building it from some other field, or in a
    different order than the uploaded files — a well-behaved server would
    have nothing correct to echo back in the first place, and every
    downstream ``by_label`` lookup would fail regardless of the fixes above.
    """
    kira = _track(tmp_path, "111", "Kira")
    bryn = _track(tmp_path, "222", "Bryn")
    payload = {"segments": []}
    captured: dict = {}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        # No tracks produce output, so this fails the completeness check —
        # but the outgoing request is captured before that happens.
        with pytest.raises(RuntimeError):
            await transcribe_session([kira, bryn], "http://whisper.example")

    assert json.loads(captured["data"]["speakers"]) == ["Kira", "Bryn"]


async def test_empty_and_whitespace_only_segments_are_filtered_without_failing(
    tmp_path,
):
    """A speaker's turn can genuinely produce a blank Whisper segment.

    If these leaked through unfiltered, the transcript would gain empty or
    whitespace-only lines attributed to a real speaker, and anything counting
    turns or spans downstream (highlight extraction, coverage scoring) would
    treat silence as if someone had spoken.
    """
    kira = _track(tmp_path, "111", "Kira")
    bryn = _track(tmp_path, "222", "Bryn")
    payload = {
        "segments": [
            {"start": 0.0, "end": 0.2, "text": "", "speaker": "Kira"},
            {"start": 0.2, "end": 0.4, "text": "   ", "speaker": "Kira"},
            {"start": 0.4, "end": 1.0, "text": "real words", "speaker": "Kira"},
            {"start": 1.0, "end": 1.5, "text": "also real", "speaker": "Bryn"},
        ]
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        segments = await transcribe_session([kira, bryn], "http://whisper.example")

    texts = [s["text"] for s in segments]
    assert texts == ["real words", "also real"]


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
