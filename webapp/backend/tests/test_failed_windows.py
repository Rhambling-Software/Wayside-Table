"""A window the summarizer never answered for is retried, recorded and said (#572).

Beat extraction reads a session in consecutive windows and a window that failed
was logged and skipped. On the replayed session that motivated this, window 4 of
5 — the payoff — failed on every pass, the composed summary covered none of that
stretch, and the only trace was one line per pass reading

    Beat extraction failed for window 4/5 (pass 1):

with nothing after the colon, because `%s` of that provider's exception is the
empty string.

Four claims, in the order the fix makes them:

1. **The log says what happened** — the exception type and repr, always, and an
   empty answer described in different words from a failed call.
2. **The window gets a second call** before it is given up on, since the
   failures are intermittent per window rather than a property of the excerpt.
3. **The run remembers** which windows produced nothing, and `[]` is a
   different claim from `null`.
4. **The GM is told**, in the summary itself, which is the only place the
   person who needs to know is looking.
"""

import json
import re
import types
import uuid
from pathlib import Path

import pytest

from app.models.campaign import Campaign
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.services import (
    audio_service,
    beat_service,
    highlight_finder,
    llm_service,
    recorded_tracks,
    session_beat_service,
    summary_writer,
    transcript_assembly,
)
from app.services.summary_writer import SummarisationRecord, TranscriptWindow
from app.services.speaker_service import SpeakerIdentity
from app.tasks.recording_tasks import _persist_summarisation_run
from tests.fake_redis import install_fake_redis

TRANSCRIPT = "\n".join(
    [
        "[00:00:00] Kira: We start at the gate.",
        "[00:00:30] Kira: The gate is barred from the inside.",
    ]
)

IDENTITIES = [
    SpeakerIdentity(owner_id="222", label="Kira", role="player", display_name="ash")
]


def _window(index: int, total: int = 2) -> TranscriptWindow:
    return TranscriptWindow(
        index=index,
        total=total,
        text=TRANSCRIPT,
        start_label="00:00:00",
        end_label="00:00:30",
    )


def _beat(seconds: int = 0) -> dict:
    stamp = beat_service.format_timestamp(seconds)
    return {
        "t_start": stamp,
        "t_end": stamp,
        "actors": ["Kira"],
        "type": "travel",
        "summary": "Kira arrived at the barred gate",
        "evidence": [stamp],
    }


# ── 1. The log says what happened ─────────────────────────────────────────────


async def test_a_provider_error_with_no_message_still_names_itself(caplog):
    """The bug, exactly: `%s` of this exception is "" and the line said nothing.

    A subclass with an empty message is not a contrived case — it is what the
    local router returned on every failed window of the session behind #572.
    """

    class RouterError(RuntimeError):
        pass

    async def _extract(prompt, **kwargs):
        raise RouterError("")

    with caplog.at_level("WARNING"):
        raw, outcomes = await summary_writer._extract_one_pass(
            [_window(0, total=1)], "Campaign: X\n\n", extract=_extract, attempt=0
        )

    assert raw == []
    assert outcomes == {0: summary_writer._WINDOW_ERROR}
    failures = [m for m in caplog.messages if "Beat extraction failed" in m]
    assert failures, caplog.messages
    assert all("RouterError" in message for message in failures)
    # And the attempt count, so a reader can tell one bad call from a window
    # that could not be read twice.
    assert all("attempt 1/2" in m or "attempt 2/2" in m for m in failures)


async def test_an_empty_answer_is_not_reported_as_a_failure(caplog):
    """ "The model found no events here" and "the call failed" were the same log
    line, which is how a quiet window and a lost one became indistinguishable."""

    async def _extract(prompt, **kwargs):
        return []

    with caplog.at_level("INFO"):
        raw, outcomes = await summary_writer._extract_one_pass(
            [_window(0, total=1)], "Campaign: X\n\n", extract=_extract, attempt=0
        )

    assert raw == []
    assert outcomes == {0: summary_writer._WINDOW_EMPTY}
    assert not any("Beat extraction failed" in m for m in caplog.messages)
    assert any("an answer, not a failure" in m for m in caplog.messages)


# ── 2. The second call ────────────────────────────────────────────────────────


async def test_a_failed_window_is_tried_once_more_in_the_same_pass():
    """The failures are intermittent per window, so the cheapest thing that
    recovers the session's payoff is asking the same question again."""
    calls: list[int] = []

    async def _extract(prompt, *, window_index, total_windows):
        calls.append(window_index)
        if len(calls) == 1:
            raise RuntimeError("")
        return [_beat()]

    raw, outcomes = await summary_writer._extract_one_pass(
        [_window(0, total=1)], "Campaign: X\n\n", extract=_extract, attempt=0
    )

    assert calls == [0, 0]
    assert outcomes == {0: summary_writer._WINDOW_BEATS}
    assert len(raw) == 1


async def test_an_answered_window_is_never_called_twice():
    """One retry, not two calls per window: the retry is for the failure, and
    doubling every extraction would double the bill for every session."""
    calls: list[int] = []

    async def _extract(prompt, *, window_index, total_windows):
        calls.append(window_index)
        return [_beat()]

    await summary_writer._extract_one_pass(
        [_window(0), _window(1)], "Campaign: X\n\n", extract=_extract, attempt=0
    )

    assert calls == [0, 1]


# ── A context-window rejection is re-split, not just retried (#613, #614) ────
#
# estimate_tokens under-counts a diarized transcript, so a window sized to fit
# it can still be rejected by the real endpoint. Retrying with the same prompt
# would just reject it again — deterministically, unlike the intermittent
# failures section 2 above is for — so this is a different code path with a
# different, one-shot recovery: re-split the window's own text at the ratio
# the endpoint just measured, and try each piece exactly once.


def _context_rejection(estimated_tokens: int = 200, n_prompt_tokens: int = 1000):
    return llm_service.ContextWindowExceededError(
        "too big",
        n_ctx=100,
        n_prompt_tokens=n_prompt_tokens,
        estimated_tokens=estimated_tokens,
        provider="llamacpp",
    )


async def test_a_context_rejection_is_resplit_and_recovers():
    """The retry doing its job: the window that would have been lost still
    contributes a beat, via smaller sub-excerpts."""
    calls: list[str] = []

    async def _extract(prompt, *, window_index, total_windows):
        calls.append(prompt)
        if len(calls) == 1:
            raise _context_rejection()
        return [_beat()]

    raw, outcomes = await summary_writer._extract_one_pass(
        [_window(0, total=1)],
        "Campaign: X\n\n",
        extract=_extract,
        attempt=0,
        context_tokens=2048,
        endpoint_url="http://llm.local",
    )

    assert outcomes == {0: summary_writer._WINDOW_BEATS}
    assert raw
    # More than the one call a plain retry would have made for this window.
    assert len(calls) > 1


async def test_a_context_rejection_whose_resplit_also_fails_is_not_retried_again():
    """One retry, not a loop: every resplit piece failing must not trigger a
    second full retry cycle — that is what ``_WINDOW_ATTEMPTS`` is for
    intermittent failures, and this is a deterministic one."""
    calls: list[str] = []

    async def _extract(prompt, *, window_index, total_windows):
        calls.append(prompt)
        raise _context_rejection()

    raw, outcomes = await summary_writer._extract_one_pass(
        [_window(0, total=1)],
        "Campaign: X\n\n",
        extract=_extract,
        attempt=0,
        context_tokens=2048,
        endpoint_url="http://llm.local",
    )

    assert outcomes == {0: summary_writer._WINDOW_ERROR}
    assert raw == []
    # The initial attempt plus each resplit piece, once each — never doubled
    # by _WINDOW_ATTEMPTS, which this failure kind does not go through.
    assert len(calls) == len(summary_writer.split_transcript_windows(TRANSCRIPT, 1)) + 1


async def test_a_context_rejection_without_calibration_info_falls_back_to_plain_retry():
    """Callers that give no endpoint to calibrate against (the #349 eval
    harness, today) get the pre-#614 behaviour: the same prompt, retried."""
    calls: list[str] = []

    async def _extract(prompt, *, window_index, total_windows):
        calls.append(prompt)
        if len(calls) == 1:
            raise _context_rejection()
        return [_beat()]

    raw, outcomes = await summary_writer._extract_one_pass(
        [_window(0, total=1)], "Campaign: X\n\n", extract=_extract, attempt=0
    )

    assert len(calls) == 2
    assert calls[0] == calls[1]  # the unchanged prompt, sent again
    assert outcomes == {0: summary_writer._WINDOW_BEATS}


async def test_the_rejection_calibrates_the_endpoint_for_later_calls():
    """The ratio the endpoint just measured is not thrown away with the
    exception — it narrows the budget for whatever asks about this endpoint
    next, with no setting touched (#613)."""
    from app.services.llm_service import (
        effective_prompt_budget_tokens,
        prompt_budget_tokens,
    )

    endpoint = "http://llm.local.beats-calibration-test:9999"
    calls: list[str] = []

    async def _extract(prompt, *, window_index, total_windows):
        calls.append(prompt)
        if len(calls) == 1:
            raise _context_rejection(estimated_tokens=200, n_prompt_tokens=5000)
        return [_beat()]

    await summary_writer._extract_one_pass(
        [_window(0, total=1)],
        "Campaign: X\n\n",
        extract=_extract,
        attempt=0,
        context_tokens=8192,
        endpoint_url=endpoint,
    )

    assert effective_prompt_budget_tokens(8192, endpoint) < prompt_budget_tokens(8192)


async def test_gather_validated_beats_forwards_calibration_to_the_retry():
    """The end-to-end wiring: ``gather_validated_beats`` (what
    ``_summarise_from_beats`` actually calls) passes *context_tokens* and
    *endpoint_url* down to ``_extract_one_pass`` rather than the retry only
    working when the lower-level function is called directly."""
    calls: list[str] = []

    async def _extract(prompt, *, window_index, total_windows):
        calls.append(prompt)
        if len(calls) == 1:
            raise _context_rejection()
        return [_beat()]

    validations = await summary_writer.gather_validated_beats(
        [_window(0, total=1)],
        "Campaign: X\n\n",
        extract=_extract,
        transcript=TRANSCRIPT,
        identities=IDENTITIES,
        context_tokens=2048,
        endpoint_url="http://llm.local",
    )

    assert [v.beat.summary for v in validations]
    assert len(calls) > 1


# ── 3. The run remembers ──────────────────────────────────────────────────────


async def _gather(extract, *, record=None, failed=None, windows=2):
    return await summary_writer.gather_validated_beats(
        [_window(index, total=windows) for index in range(windows)],
        "Campaign: X\n\n",
        extract=extract,
        transcript=TRANSCRIPT,
        identities=IDENTITIES,
        record=record,
        failed_windows=failed,
    )


async def test_a_window_that_never_answers_is_recorded_as_lost():
    async def _extract(prompt, *, window_index, total_windows):
        if window_index == 1:
            raise RuntimeError("")
        return [_beat()]

    record = SummarisationRecord()
    failed: list[int] = []
    validations = await _gather(_extract, record=record, failed=failed)

    assert [v.beat.summary for v in validations] == ["Kira arrived at the barred gate"]
    assert failed == [1]
    assert record.windows_failed == [1]


async def test_a_window_that_answers_on_the_retry_is_not_lost():
    """A window that came back at all covered its stretch of the session; how
    hard it was to get is a matter for the log, not for the summary."""
    seen: list[int] = []

    async def _extract(prompt, *, window_index, total_windows):
        seen.append(window_index)
        if window_index == 1 and seen.count(1) == 1:
            raise RuntimeError("")
        return [_beat()]

    record = SummarisationRecord()
    await _gather(_extract, record=record)

    assert record.windows_failed == []


async def test_a_quiet_window_is_not_a_lost_one():
    """An empty answer is an answer. Telling a GM a stretch of their session
    could not be read, when the extractor read it and found the table arguing
    about pizza, is the false alarm that stops the true one being believed."""

    async def _extract(prompt, *, window_index, total_windows):
        return [] if window_index == 1 else [_beat()]

    record = SummarisationRecord()
    await _gather(_extract, record=record)

    assert record.windows_failed == []


async def test_every_window_read_records_the_empty_list_not_none():
    """`[]` is "measured, nothing lost"; `null` is "not measured at all" — the
    convention `hallucination_drops` set, and the reason a run that fell back to
    prose reads differently from a clean one."""

    async def _extract(prompt, *, window_index, total_windows):
        return [_beat()]

    record = SummarisationRecord()
    await _gather(_extract, record=record)

    assert record.windows_failed == []
    assert SummarisationRecord().windows_failed is None


# ── 4. The GM is told ─────────────────────────────────────────────────────────

SENTENCE = (
    "Part of the session (from 00:41 to 00:52) couldn't be summarized because "
    "the summarizer returned nothing for it; the transcript is complete."
)


def test_the_note_goes_before_the_hook_when_there_is_one():
    """The hook is the summary's closing line; a note after it reads as part of
    the fiction rather than as a caveat about the summary."""
    summary = (
        "The party forced the gate.\n\n"
        "They found the vault empty.\n\n"
        "What's next? The road south, and whoever emptied it."
    )

    noted = summary_writer.note_unsummarised_windows(summary, ["00:41:12-00:52:30"])

    assert noted.index(SENTENCE) < noted.index("What's next?")
    assert noted.index("vault empty") < noted.index(SENTENCE)
    # Not a word of the composed prose is rewritten.
    for paragraph in summary.split("\n\n"):
        assert paragraph in noted


@pytest.mark.parametrize("hook", ["What's next?", "What’s next?", "Whats next?"])
def test_the_hook_is_found_however_the_model_typed_its_apostrophe(hook):
    summary = f"The party forced the gate.\n\n{hook} Nobody agreed."

    noted = summary_writer.note_unsummarised_windows(summary, ["00:41:12-00:52:30"])

    assert noted.index(SENTENCE) < noted.index("Nobody agreed")


def test_the_note_goes_at_the_end_when_no_hook_can_be_found():
    summary = "The party forced the gate.\n\nThey found the vault empty."

    noted = summary_writer.note_unsummarised_windows(summary, ["00:41:12-00:52:30"])

    assert noted.endswith(SENTENCE)
    assert noted.startswith(summary)


def test_a_hook_in_the_opening_paragraph_does_not_pull_the_note_to_the_top():
    summary = "What's next was already on everyone's mind.\n\nThe gate held."

    noted = summary_writer.note_unsummarised_windows(summary, ["00:41:12-00:52:30"])

    assert noted.startswith("What's next was already")
    assert noted.endswith(SENTENCE)


def test_two_lost_windows_are_two_sentences():
    summary = "The party forced the gate."

    noted = summary_writer.note_unsummarised_windows(
        summary, ["00:41:12-00:52:30", "01:03:00-01:11:45"]
    )

    assert noted.count("couldn't be summarized") == 2
    assert "(from 01:03 to 01:11)" in noted


def test_a_window_with_no_timestamps_still_gets_a_sentence():
    """A hand-edited transcript chunks fine and simply has no range labels. The
    GM still needs to know a stretch is missing; what is dropped is the claim to
    know which stretch."""
    noted = summary_writer.note_unsummarised_windows("The gate held.", ["part 2 of 5"])

    assert noted.endswith(
        "Part of the session couldn't be summarized because the summarizer "
        "returned nothing for it; the transcript is complete."
    )


def test_nothing_is_appended_when_nothing_was_lost():
    summary = "The party forced the gate."

    assert summary_writer.note_unsummarised_windows(summary, []) == summary
    assert summary_writer.note_unsummarised_windows("", ["00:41:12-00:52:30"]) == ""


# ── 5. Through process_audio's seam ───────────────────────────────────────────
#
# The harness is the one in `test_hallucination_filter.py` and
# `test_name_snapping.py`, with one deliberate difference: `summarise` is *not*
# stubbed. The claim under test is what the summarisation pipeline does with a
# window it cannot read, so the pipeline has to actually run — only the two
# provider calls at the bottom of it are doubles.

_EXCERPT_RE = re.compile(r"Transcript excerpt (\d+) of (\d+)")

#: Nine minutes of table talk, one line a minute, so the windows below land on
#: whole-minute boundaries and the sentence the GM reads has a range in it.
FAKE_SEGMENTS = [
    {"start": 60.0 * i, "end": 60.0 * i + 5.0, "text": text}
    for i, text in enumerate(
        [
            "We start outside the barred gate.",
            "I put my shoulder to it and heave.",
            "The bar splinters and the gate swings.",
            "Inside there is a long hall of amphorae.",
            "I check the nearest one for a maker's mark.",
            "The mark is a crown over a broken wheel.",
            "That is the sigil from the ledger we took.",
            "We should take one jar and leave the rest.",
            "Agreed. Out the way we came, quietly.",
        ]
    )
]

COMPOSED = (
    "The party forced the barred gate and found the hall of amphorae.\n\n"
    "What's next? Whoever stamped that crown."
)


@pytest.fixture
def seam(monkeypatch, tmp_path):
    """`process_audio` with only the two provider calls stubbed.

    Returns the captured artifacts: the record `_persist_summarisation_run` was
    asked to store, the prompts beat extraction saw, and the session row.
    """
    from app.providers.llm import LLMConfig
    from app.services import (
        audio_path_service,
        campaign_service,
        game_system_service,
        post_session_tasks,
        settings_service,
        speaker_service,
        summary_events,
        usage_service,
    )
    from app.services.settings_service import WhisperConfig
    from app.tasks import recording_tasks

    install_fake_redis(monkeypatch)

    session_dir = tmp_path / "session"
    session_dir.mkdir()
    (session_dir / "222.wav").write_bytes(b"RIFF")
    (session_dir / "speakers.json").write_text(json.dumps({"222": "Kira"}))

    monkeypatch.setattr(
        audio_path_service, "validate_audio_path", lambda *a, **k: session_dir
    )
    monkeypatch.setattr(
        transcript_assembly, "check_tracks_cover_session", lambda *a, **k: None
    )
    monkeypatch.setattr(
        recorded_tracks, "drop_silent_tracks", lambda tracks: (tracks, [])
    )

    async def _no_campaign(*a, **k):
        return None

    monkeypatch.setattr(campaign_service, "get_campaign_even_in_trash", _no_campaign)
    monkeypatch.setattr(
        game_system_service, "resolve_system_prompt_context", _no_campaign
    )

    async def _identities(*a, **k):
        return list(IDENTITIES)

    monkeypatch.setattr(speaker_service, "resolve_speakers", _identities)
    monkeypatch.setattr(speaker_service, "format_legend", lambda ids: "Kira = Kira")

    async def _whisper(*a, **k):
        return WhisperConfig(
            endpoint_url="http://asr:9000", api_key="", provider="local_whisper"
        )

    async def _llm(*a, **k):
        return LLMConfig(
            endpoint_url="http://gpu:8080", api_key="", model="m", provider="llamacpp"
        )

    async def _vad(*a, **k):
        return None

    async def _beats_mode(*a, **k):
        return settings_service.SUMMARISATION_MODE_BEATS

    monkeypatch.setattr(settings_service, "get_whisper_config", _whisper)
    monkeypatch.setattr(settings_service, "get_llm_config", _llm)
    monkeypatch.setattr(settings_service, "get_vad_config", _vad)
    monkeypatch.setattr(settings_service, "get_summarisation_mode", _beats_mode)

    async def _vocabulary(*a, **k):
        return ()

    async def _people(*a, **k):
        return frozenset()

    async def _aliases(*a, **k):
        return {}

    monkeypatch.setattr(recording_tasks, "resolve_asr_vocabulary", _vocabulary)
    monkeypatch.setattr(recording_tasks, "resolve_person_names", _people)
    monkeypatch.setattr(recording_tasks, "resolve_character_aliases", _aliases)

    async def _transcribe(tracks, *a, **k):
        return (
            [
                dict(seg, speaker=tracks[0].label, track_owner_id=tracks[0].owner_id)
                for seg in FAKE_SEGMENTS
            ],
            None,
            None,
        )

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", _transcribe)

    # Small windows, and no overlap, so the split is exactly three consecutive
    # thirds of the transcript and the failing one has a range of its own.
    monkeypatch.setattr(summary_writer, "_EXTRACTION_CONTEXT_CAP", 800)
    monkeypatch.setattr(summary_writer, "_WINDOW_OVERLAP_LINES", 0)

    # Window 4 of 5, which is what failed on the session behind #572.
    captured: dict = {"prompts": [], "failing_window": 4}

    async def _extract(prompt, **kwargs):
        captured["prompts"].append(prompt)
        match = _EXCERPT_RE.search(prompt)
        assert match, "the excerpt prompt must say which window it is"
        index = int(match.group(1))
        captured["total_windows"] = int(match.group(2))
        if index == captured["failing_window"]:
            # Read off the prompt rather than assumed: the range the GM is told
            # about has to be this window's own, and where the splitter puts its
            # boundaries is the splitter's business.
            captured["failing_range"] = re.search(
                r"\((\d{2}:\d{2}):\d{2}-(\d{2}:\d{2}):\d{2}\)", prompt
            ).groups()
            # The shape the local router actually failed with: an exception
            # whose message is the empty string.
            raise RuntimeError("")
        stamp = re.search(r"\[(\d{2}:\d{2}:\d{2})\]", prompt).group(1)
        return [
            {
                "t_start": stamp,
                "t_end": stamp,
                "actors": ["Kira"],
                "type": "travel",
                "summary": f"Kira spoke at {stamp}",
                "evidence": [stamp],
            }
        ]

    async def _dispatch_prose(prompt, *, target, system_prompt, record=None):
        captured.setdefault("prose", []).append(system_prompt)
        return COMPOSED

    monkeypatch.setattr(beat_service, "extract_beats", _extract)
    monkeypatch.setattr(summary_writer, "_dispatch_prose", _dispatch_prose)

    async def _persist(db, session, *, record, identities, model):
        captured["record"] = record

    async def _highlights(*a, **k):
        return []

    monkeypatch.setattr(highlight_finder, "extract_highlights", _highlights)
    monkeypatch.setattr(recording_tasks, "_persist_summarisation_run", _persist)
    monkeypatch.setattr(
        recording_tasks, "apply_post_processing_audio_retention", _no_campaign
    )
    monkeypatch.setattr(
        summary_events, "on_session_summary_available", lambda *a, **k: []
    )

    async def _fanout(*a, **k):
        return None

    monkeypatch.setattr(post_session_tasks, "record_fanout", _fanout)
    monkeypatch.setattr(recording_tasks, "_notify_gms_processing_failed", _fanout)

    async def _usage(db, *, status, **kwargs):
        captured.setdefault("usage", []).append(status)
        return None

    monkeypatch.setattr(usage_service, "record_session_usage", _usage)

    session_id = uuid.uuid4()
    row = types.SimpleNamespace(
        id=session_id,
        campaign_id=uuid.uuid4(),
        transcript_updated_at=None,
        audio_processed_at=None,
        canonical_names=[],
        audio_processing_status=AudioProcessingStatus.processing,
        audio_processing_started_at=None,
        audio_processing_error=None,
        title=None,
        confirmed_time=None,
    )
    captured["session"] = row

    class _Db:
        async def get(self, model, pk):
            return row

        async def scalar(self, *a, **k):
            return None

        async def execute(self, *a, **k):
            return None

        def add(self, obj):
            pass

        async def refresh(self, *a, **k):
            pass

        async def commit(self):
            pass

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _session():
        yield _Db()

    monkeypatch.setattr("app.database.task_session", _session)
    captured["session_id"] = str(session_id)
    return captured


def test_a_window_that_fails_every_pass_is_named_in_the_summary(seam):
    """End to end, and both halves matter. A GM whose session's payoff is
    missing from the summary must be able to see that it is missing — and must
    be told the transcript still has it, because the recovery is to go and read
    it, not to re-record the session."""
    from app.tasks.recording_tasks import process_audio

    process_audio.run(seam["session_id"], "/audio/session", "", "", 600)

    assert seam["total_windows"] == 5
    summary = seam["session"].summary
    assert "couldn't be summarized because the summarizer returned nothing" in summary
    assert "the transcript is complete" in summary
    # The range the failing window itself covered, to the minute.
    start, end = seam["failing_range"]
    assert f"(from {start} to {end})" in summary
    # Before the hook, and the composed prose is untouched.
    assert summary.index("couldn't be summarized") < summary.index("What's next?")
    assert "The party forced the barred gate" in summary
    assert seam["session"].audio_processing_status == AudioProcessingStatus.ready


def test_the_run_records_which_window_was_lost(seam):
    from app.tasks.recording_tasks import process_audio

    process_audio.run(seam["session_id"], "/audio/session", "", "", 600)

    # Zero-based, as the pass loop and the logs name them: window 4 of 5.
    assert seam["record"].windows_failed == [3]
    assert seam["usage"] == ["succeeded"]


def test_the_failing_window_is_asked_twice_in_every_pass(seam):
    from app.tasks.recording_tasks import process_audio

    process_audio.run(seam["session_id"], "/audio/session", "", "", 600)

    asked = [int(_EXCERPT_RE.search(p).group(1)) for p in seam["prompts"]]
    assert asked.count(4) == 2 * beat_service.MIN_BEAT_EXTRACTION_PASSES
    assert asked.count(1) == beat_service.MIN_BEAT_EXTRACTION_PASSES


def test_a_session_with_no_lost_window_gets_no_note(seam):
    """The note must be evidence of a real gap, or it is noise on every summary."""
    from app.tasks.recording_tasks import process_audio

    seam["failing_window"] = 0  # window numbers start at 1, so none fails
    process_audio.run(seam["session_id"], "/audio/session", "", "", 600)

    assert "couldn't be summarized" not in seam["session"].summary
    assert seam["record"].windows_failed == []


# ── 6. The record, stored ─────────────────────────────────────────────────────


async def _session_row(db):
    suffix = uuid.uuid4()
    gm = User(
        oidc_sub=f"windows-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="GM",
        email=f"windows-{suffix}@test.example",
    )
    db.add(gm)
    await db.flush()
    campaign = Campaign(name=f"Windows Campaign {suffix}", owner_id=gm.id)
    db.add(campaign)
    await db.flush()
    session = Session(
        campaign_id=campaign.id,
        title="Recorded",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm.id,
    )
    db.add(session)
    await db.flush()
    return session


async def test_the_lost_windows_reach_the_run_and_the_response(db):
    session = await _session_row(db)

    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(windows_failed=[3]),
        identities=[],
        model="qwen3.5",
    )

    run = await session_beat_service.latest_run(db, session.id)
    assert run.windows_failed == [3]
    assert session_beat_service.to_response(run, transcript="").windows_failed == [3]


async def test_a_run_with_no_windows_records_null_rather_than_an_empty_list(db):
    """A run that never took the beats path has no windows to lose; `[]` there
    would claim a measurement nobody made."""
    session = await _session_row(db)

    await _persist_summarisation_run(
        db, session, record=SummarisationRecord(), identities=[], model="qwen3.5"
    )

    run = await session_beat_service.latest_run(db, session.id)
    assert run.windows_failed is None
    assert session_beat_service.to_response(run, transcript="").windows_failed is None


# ── 7. The migration ──────────────────────────────────────────────────────────


def _scripts():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend_root = Path(__file__).resolve().parent.parent
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    return ScriptDirectory.from_config(config)


def test_this_migration_is_on_the_one_chain():
    """It was the head; #595/#588 chained ``8d9e0f1a2b3c`` onto it.

    So what this asserts is what stays true as migrations land: there is exactly
    one head, and this migration is still on the way to it. The current tip is
    pinned by ``tests/test_empty_hook.py``.

    ``tests/test_content_pack_migration.py`` asserts the property that outlives
    any particular tip — that there is exactly one of it.
    """
    scripts = _scripts()
    heads = list(scripts.get_heads())
    assert len(heads) == 1, heads
    chain = {rev.revision for rev in scripts.iterate_revisions(heads[0], "base")}
    assert "7c8d9e0f1a2b" in chain
    assert scripts.get_revision("7c8d9e0f1a2b").down_revision == "6b7c8d9e0f1a"


def test_the_migration_adds_the_column_as_raw_ddl_and_leaves_old_rows_null():
    source = (
        Path(__file__).resolve().parent.parent
        / "alembic"
        / "versions"
        / "7c8d9e0f1a2b_summarisation_run_windows_failed.py"
    ).read_text(encoding="utf-8")

    # Nullable, no default, not backfilled: an existing row says "not measured"
    # rather than claiming every window of it was read.
    assert "ALTER TABLE summarisation_runs ADD COLUMN windows_failed JSONB" in source
    assert "DEFAULT" not in source
    assert "sa.Enum(" not in source


# ── 8. Giving up on beats unsays it ───────────────────────────────────────────


async def test_a_run_that_falls_back_to_prose_reports_no_lost_window(monkeypatch):
    """`windows_failed` describes the summary the GM ends up with.

    When the beats path declines — nothing extracted, or nothing that survived
    validation — the caller summarises the whole transcript as prose instead, so
    nothing is missing from what they read. A window index left on the record
    would say the opposite, on a run whose `used_beats` is already false. The
    same reasoning as a quiet window: a false alarm here is what stops the true
    one being believed.
    """
    from app.providers.llm import LLMConfig

    # Small enough that each line of the transcript below is its own window.
    # Two speakers, because `compact_transcript` merges consecutive lines from
    # one speaker and would leave a single line with nothing to split.
    transcript = "\n".join(
        [
            "[00:00:00] Kira: We start at the gate.",
            "[00:00:30] GM: The gate is barred from the inside.",
        ]
    )
    monkeypatch.setattr(summary_writer, "_EXTRACTION_CONTEXT_CAP", 740)
    monkeypatch.setattr(summary_writer, "_WINDOW_OVERLAP_LINES", 0)

    asked: list[str] = []

    async def _extract(prompt, **kwargs):
        asked.append(prompt)
        if "excerpt 2 of" in prompt:
            raise RuntimeError("")
        # Parses, and cites a line that was never spoken, so nothing survives
        # validation and the beats path has to decline.
        return [
            {
                "t_start": "09:00:00",
                "t_end": "09:00:00",
                "actors": ["Kira"],
                "type": "combat",
                "summary": "Kira fought a dragon",
                "evidence": ["09:00:00"],
            }
        ]

    prose: list[str] = []

    async def _dispatch(prompt, *, target, system_prompt, record=None):
        prose.append(system_prompt)
        return "The party started at the gate and found it barred."

    monkeypatch.setattr(beat_service, "extract_beats", _extract)
    monkeypatch.setattr(summary_writer, "_dispatch_prose", _dispatch)

    record = SummarisationRecord()
    summary = await summary_writer.summarise(
        transcript,
        "Campaign",
        None,
        LLMConfig(
            endpoint_url="http://llm.example",
            api_key="",
            model="m",
            provider="llamacpp",
        ),
        identities=IDENTITIES,
        record=record,
    )

    # A window really did fail on this run — that is what makes it the case
    # worth pinning rather than a run with nothing to unsay.
    assert sum("excerpt 2 of" in prompt for prompt in asked) >= 2
    assert summary_writer._SUMMARISE_SYSTEM_PROMPT in prose
    assert record.used_beats is False
    assert record.windows_failed is None
    assert "couldn't be summarized" not in summary
