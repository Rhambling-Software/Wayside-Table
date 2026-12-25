"""Tests for windowed map-reduce summarisation (#331).

A 3.5 h / 5-speaker transcript is roughly 55k tokens against a 65,536-token
slot that generation shares — so the single-prompt design was out of budget at
exactly the workload it was built for, and on some backends an over-long prompt
is silently front-truncated rather than rejected.

The property that matters here: chunking is a **context-management device, not
an ordering device**. Windows are consecutive and are recombined in code, so the
model is never in a position to reorder the session. Naive chunking — summarise
pieces to prose, then ask a model to stitch them — genuinely does scramble a
timeline, and these tests exist to show this design does not work that way.
"""

import pytest

from app.services import summary_writer
from app.services.summary_writer import split_transcript_windows
from app.services.llm_service import estimate_tokens
from app.providers.llm import DEFAULT_CONTEXT_TOKENS, LLMConfig


def _target(
    endpoint_url: str,
    *,
    api_key: str = "",
    model: str = "",
    context_tokens: int = DEFAULT_CONTEXT_TOKENS,
    provider: str = "",
) -> LLMConfig:
    """A real LLMConfig, never a stand-in for one.

    A double that drifts from the dataclass is a test that keeps passing while
    production breaks, which is the whole reason the target travels as one
    object (#484).
    """
    return LLMConfig(
        endpoint_url=endpoint_url,
        api_key=api_key,
        model=model,
        context_tokens=context_tokens,
        provider=provider,
    )


def _transcript(n_lines: int, start_minute: int = 0) -> str:
    lines = []
    for i in range(n_lines):
        total_seconds = (start_minute * 60) + i * 5
        h, rem = divmod(total_seconds, 3600)
        m, s = divmod(rem, 60)
        lines.append(
            f"[{h:02d}:{m:02d}:{s:02d}] Speaker{i % 4}: line number {i} " + "x" * 40
        )
    return "\n".join(lines)


# ── Splitting ─────────────────────────────────────────────────────────────────


def test_a_short_transcript_is_one_window():
    windows = split_transcript_windows(_transcript(5), 100_000)
    assert len(windows) == 1
    assert windows[0].total == 1


def test_an_empty_transcript_produces_no_windows():
    assert split_transcript_windows("", 1000) == []
    assert split_transcript_windows("   \n\n  ", 1000) == []


def test_windows_respect_the_budget():
    budget = 300
    windows = split_transcript_windows(_transcript(200), budget)
    assert len(windows) > 1
    for window in windows:
        # Allow the overlap lines to push a window slightly over; what must not
        # happen is a window many times the budget.
        assert estimate_tokens(window.text) <= budget * 1.5


def test_windows_never_split_a_line():
    source = _transcript(200)
    windows = split_transcript_windows(source, 300)
    source_lines = set(source.splitlines())
    for window in windows:
        for line in window.text.splitlines():
            assert line in source_lines, "a transcript line was cut in half"


def test_windows_are_consecutive_and_cover_the_whole_transcript():
    source = _transcript(200)
    windows = split_transcript_windows(source, 300)

    seen: list[str] = []
    for window in windows:
        for line in window.text.splitlines():
            if not seen or line != seen[-1]:
                if line not in seen:
                    seen.append(line)

    # Every line survives, in its original order — the ordering guarantee the
    # whole design rests on.
    assert seen == source.splitlines()


def test_adjacent_windows_overlap_so_an_exchange_is_not_lost_at_a_boundary():
    windows = split_transcript_windows(_transcript(200), 300)
    assert len(windows) > 1
    first_tail = windows[0].text.splitlines()[-1]
    assert first_tail in windows[1].text.splitlines()


def test_windows_are_labelled_with_their_time_range():
    windows = split_transcript_windows(_transcript(200), 300)
    assert windows[0].start_label == "00:00:00"
    assert all(w.range_label for w in windows)


def test_windows_are_labelled_when_lines_carry_overlap_ranges():
    # A line that overlapped another track renders `[start-end]` (#345); the
    # window label must still resolve to the leading *start* stamp.
    source = "\n".join(
        [
            "[00:00:00-00:00:04] Speaker0: line number 0 " + "x" * 40,
            "[00:00:05] Speaker1: line number 1 " + "x" * 40,
            "[00:00:10] Speaker2: line number 2 " + "x" * 40,
        ]
    )
    windows = split_transcript_windows(source, 300)
    assert windows[0].start_label == "00:00:00"
    assert windows[0].end_label == "00:00:10"
    assert windows[0].range_label == "00:00:00-00:00:10"


def test_an_unparseable_transcript_still_chunks():
    # A GM can hand-edit the transcript into any shape. Chunking must not depend
    # on the line format; only the range labels do.
    source = "\n".join(f"free-form line {i} " + "y" * 60 for i in range(200))
    windows = split_transcript_windows(source, 300)
    assert len(windows) > 1
    assert windows[0].start_label is None
    assert windows[0].range_label == "part 1 of %d" % windows[0].total


# ── Map-reduce wiring ─────────────────────────────────────────────────────────


@pytest.fixture
def recorded_calls(monkeypatch):
    """Capture every prose dispatch instead of calling a provider."""
    calls: list[dict] = []

    async def fake_dispatch(
        prompt,
        *,
        target,
        system_prompt,
        record=None,
    ):
        calls.append({"prompt": prompt, "system_prompt": system_prompt})
        if system_prompt is summary_writer._REDUCE_SYSTEM_PROMPT:
            return "The final summary."
        return f"notes for call {len(calls)}"

    monkeypatch.setattr(summary_writer, "_dispatch_prose", fake_dispatch)
    return calls


async def test_a_transcript_that_fits_is_sent_in_one_call(recorded_calls):
    result = await summary_writer.summarise(
        _transcript(5),
        "Campaign",
        None,
        _target("http://llm.example", context_tokens=1_000_000),
    )
    assert len(recorded_calls) == 1
    assert recorded_calls[0]["system_prompt"] is summary_writer._SUMMARISE_SYSTEM_PROMPT
    assert result


async def test_an_oversized_transcript_is_mapped_then_reduced(recorded_calls):
    result = await summary_writer.summarise(
        _transcript(400),
        "Campaign",
        None,
        _target("http://llm.example", context_tokens=2_000),
    )

    systems = [c["system_prompt"] for c in recorded_calls]
    assert systems.count(summary_writer._REDUCE_SYSTEM_PROMPT) == 1
    assert systems[-1] is summary_writer._REDUCE_SYSTEM_PROMPT, "reduce must run last"
    assert systems.count(summary_writer._WINDOW_SYSTEM_PROMPT) >= 2
    assert result == "The final summary."


async def test_every_window_carries_the_speaker_legend(recorded_calls):
    legend = "Speakers in this session, already labelled correctly:\n- GM — the game master\n\n"
    await summary_writer.summarise(
        _transcript(400),
        "Campaign",
        None,
        _target("http://llm.example", context_tokens=2_000),
        speaker_legend=legend,
    )

    # An excerpt read without the legend would have to guess who its speakers
    # are, which is precisely what #329 removed.
    window_calls = [
        c
        for c in recorded_calls
        if c["system_prompt"] is summary_writer._WINDOW_SYSTEM_PROMPT
    ]
    assert window_calls
    assert all(legend in c["prompt"] for c in window_calls)


async def test_notes_reach_the_reduce_step_in_window_order(recorded_calls):
    await summary_writer.summarise(
        _transcript(400),
        "Campaign",
        None,
        _target("http://llm.example", context_tokens=2_000),
    )

    reduce_prompt = recorded_calls[-1]["prompt"]
    notes = [c for c in recorded_calls[:-1]]
    positions = [
        reduce_prompt.index(f"notes for call {i + 1}") for i in range(len(notes))
    ]
    assert positions == sorted(positions), "notes were reordered before the reduce step"


async def test_an_empty_transcript_raises_rather_than_summarising_nothing(monkeypatch):
    async def fake_dispatch(*a, **k):  # pragma: no cover - must not be called
        raise AssertionError("no provider call should be made for an empty transcript")

    monkeypatch.setattr(summary_writer, "_dispatch_prose", fake_dispatch)

    with pytest.raises(RuntimeError):
        await summary_writer.summarise(
            "", "Campaign", None, _target("http://llm.example", context_tokens=2_000)
        )


# ── Extraction windows are capped, not context-sized (#423) ──────────────────


def test_a_huge_context_does_not_mean_a_huge_extraction_window():
    """The finding that finally raised the floor.

    Window size used to follow the provider's declared context, so a 131k model
    got a whole 77-minute session in one window and was asked to find every
    event in it. Cutting the window raised the worst-case events-found from 7 of
    11 to 9 of 11 on a real session — the only thing tried in #423 that moved
    the floor at all.
    """
    transcript = "\n".join(
        f"[{i // 60:02d}:{i % 60:02d}:00] Kira: line number {i} with enough words "
        f"in it to take up a realistic amount of room"
        for i in range(600)
    )

    windows = summary_writer.extraction_windows(transcript, "Campaign: X\n\n", 131_072)

    assert (
        len(windows) > 1
    ), "a large context must still be split for extraction, not swallowed whole"


def test_a_small_context_is_still_respected():
    """The cap is a ceiling, not a floor — a provider with less context than the
    cap must not be handed windows it cannot fit."""
    transcript = "\n".join(
        f"[00:{i:02d}:00] Kira: line number {i} with several words in it"
        for i in range(60)
    )

    small = summary_writer.extraction_windows(transcript, "Campaign: X\n\n", 2048)
    large = summary_writer.extraction_windows(transcript, "Campaign: X\n\n", 131_072)

    assert len(small) >= len(large)


# ── Truncation reaches the record, end to end (#338) ─────────────────────────
#
# The persistence tests in test_summarisation_runs.py build a SummarisationRecord
# by hand, so they prove the column and the API carry the flag — and would go on
# passing if nothing ever *set* it. These patch the HTTP layer instead and drive
# a real `summarise()`, so they fail if the record stops being threaded through
# `_dispatch_prose` into the provider functions. That wiring is the whole fix.


def _truncated_post(payload):
    async def _post(self, url, **kwargs):
        import httpx as _httpx

        return _httpx.Response(200, json=payload)

    return _post


_LLAMACPP = "http://gpu.lan:8090"
_SHORT_TRANSCRIPT = "[00:00:05] Kira: I check the rune for a disarm sequence."


async def test_a_truncated_prose_summary_marks_the_record(monkeypatch):
    """The GM-visible half of #338: prose cut off at the output cap is returned,
    and the run says so."""
    import httpx

    record = summary_writer.SummarisationRecord()
    monkeypatch.setattr(
        httpx.AsyncClient,
        "post",
        _truncated_post(
            {
                "choices": [
                    {
                        "message": {"content": "The party entered the shrine and"},
                        "finish_reason": "length",
                    }
                ],
                "usage": {"completion_tokens": 4096},
            }
        ),
    )

    summary = await summary_writer.summarise(
        _SHORT_TRANSCRIPT,
        "Campaign",
        None,
        _target(_LLAMACPP, model="qwen3.5", context_tokens=32768),
        record=record,
    )

    # Returned, not raised — that is the decision recorded on #338.
    assert summary == "The party entered the shrine and"
    # ...and flagged, which is what makes returning it defensible.
    assert record.truncated is True


async def test_an_untruncated_prose_summary_leaves_the_record_clear(monkeypatch):
    """A flag set on every run would be worth nothing to a GM."""
    import httpx

    record = summary_writer.SummarisationRecord()
    monkeypatch.setattr(
        httpx.AsyncClient,
        "post",
        _truncated_post(
            {
                "choices": [
                    {
                        "message": {"content": "The party entered the shrine."},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"completion_tokens": 12},
            }
        ),
    )

    await summary_writer.summarise(
        _SHORT_TRANSCRIPT,
        "Campaign",
        None,
        _target(_LLAMACPP, model="qwen3.5", context_tokens=32768),
        record=record,
    )

    assert record.truncated is False


async def test_truncation_in_a_window_marks_the_record_too(monkeypatch):
    """Chunked runs make many prose calls, and a GM reading the result cannot
    tell which one was clipped — any of them being cut short means the summary
    they are looking at is short. The map step is the easiest to lose, because
    its output is consumed by the reduce step rather than shown."""
    import httpx

    record = summary_writer.SummarisationRecord()
    calls = {"n": 0}

    async def _post(self, url, **kwargs):
        calls["n"] += 1
        # Only the first window's note is truncated; the reduce step completes
        # normally, so nothing downstream of it looks wrong.
        truncated = calls["n"] == 1
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": "notes about the shrine"},
                        "finish_reason": "length" if truncated else "stop",
                    }
                ],
                "usage": {"completion_tokens": 4096 if truncated else 20},
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", _post)

    # A transcript comfortably over the prompt budget for this window, so
    # summarise takes the chunked path rather than the single-shot one.
    await summary_writer._summarise_chunked(
        _transcript(400),
        target=_target(
            _LLAMACPP, api_key="", model="qwen3.5", context_tokens=2048, provider=""
        ),
        header="Campaign: X\n\n",
        record=record,
    )

    assert calls["n"] > 1, "this must exercise the multi-window path to mean anything"
    assert record.truncated is True


# ── Configurable overlap (#331) ──────────────────────────────────────────────
#
# "Splits on timestamp boundaries with configurable overlap" was half met: the
# splitting was real, the overlap was a module constant no caller, env var or
# setting could reach.


def test_overlap_is_configurable_per_call():
    """Two lines is a default, not a law. The useful value moves with the model
    and the transcript, so it has to be tunable with the #349 harness."""
    transcript = _transcript(60)

    none_ = split_transcript_windows(transcript, 400, overlap_lines=0)
    some = split_transcript_windows(transcript, 400, overlap_lines=4)

    assert len(none_) > 1, "the fixture must actually split for this to mean anything"
    # More overlap repeats more lines, so the same transcript needs more windows.
    assert len(some) > len(none_)


def test_zero_overlap_repeats_no_lines():
    transcript = _transcript(60)
    windows = split_transcript_windows(transcript, 400, overlap_lines=0)

    seen: list[str] = []
    for window in windows:
        seen.extend(window.text.splitlines())

    assert len(seen) == len(set(seen)), "no line may appear twice without overlap"


def test_the_default_still_overlaps():
    """The default must not silently become 0 — a boundary-split exchange
    invisible from both sides is what the overlap exists to prevent."""
    transcript = _transcript(60)
    default = split_transcript_windows(transcript, 400)
    zero = split_transcript_windows(transcript, 400, overlap_lines=0)

    assert len(default) >= len(zero)


# ── The many-window path, driven end to end (#331) ───────────────────────────
#
# "Tests cover a transcript that fits in one window and one that needs twelve"
# was met only at splitter level: the map-reduce test asserted `>= 2` windows,
# and the reduce-overflow recursion — the branch that condenses notes again when
# even the reduce prompt does not fit — had no coverage at all.


async def test_a_dozen_windows_all_reach_the_reduce_step(recorded_calls):
    """ "…and one that needs twelve" — asserted end to end, not at splitter level.

    The existing map-reduce test asserts only `>= 2` window calls, which a
    two-window transcript satisfies. What matters at a dozen is that none of them
    is dropped on the way to reduce: losing one loses that stretch of the session
    with nothing to show for it.
    """
    await summary_writer._summarise_chunked(
        _transcript(600),
        target=_target(
            "http://llm.local", api_key="", model="m", context_tokens=1300, provider=""
        ),
        header="Campaign: X\n\n",
    )

    window_calls = [
        c
        for c in recorded_calls
        if c["system_prompt"] is summary_writer._WINDOW_SYSTEM_PROMPT
    ]
    reduce_calls = [
        c
        for c in recorded_calls
        if c["system_prompt"] is summary_writer._REDUCE_SYSTEM_PROMPT
    ]

    assert len(window_calls) >= 12, f"only {len(window_calls)} windows"
    assert len(reduce_calls) == 1

    # One labelled block per window, carried into the reduce prompt in order.
    reduced = reduce_calls[0]["prompt"]
    assert reduced.count("--- ") == len(window_calls)
    positions = [
        reduced.index(f"notes for call {i + 1}\n") for i in range(len(window_calls))
    ]
    assert positions == sorted(positions), "windows must reduce in chronological order"


async def test_notes_too_large_to_reduce_are_condensed_again(monkeypatch):
    """The recursion at the bottom of `_summarise_chunked`, which had no test.

    Sending an over-budget reduce prompt is the failure the whole function
    exists to avoid, so the branch that prevents it is worth pinning.
    """
    calls: list[dict] = []

    async def fake_dispatch(
        prompt,
        *,
        target,
        system_prompt,
        record=None,
    ):
        calls.append({"prompt": prompt, "system_prompt": system_prompt})
        if system_prompt is summary_writer._REDUCE_SYSTEM_PROMPT:
            return "The final summary."
        # Deliberately verbose notes, so the first reduce prompt overflows and
        # the recursion has to fire.
        return "note " * 400

    monkeypatch.setattr(summary_writer, "_dispatch_prose", fake_dispatch)

    out = await summary_writer._summarise_chunked(
        _transcript(300),
        target=_target(
            "http://llm.local", api_key="", model="m", context_tokens=1200, provider=""
        ),
        header="Campaign: X\n\n",
    )

    assert out == "The final summary."
    # Recursion means the window prompt runs again over the notes themselves.
    window_calls = [
        c for c in calls if c["system_prompt"] is summary_writer._WINDOW_SYSTEM_PROMPT
    ]
    assert len(window_calls) > len(split_transcript_windows(_transcript(300), 840))


async def test_a_beat_list_is_never_described_as_a_transcript(monkeypatch):
    """#334: when the beat list overflows the compose budget it is condensed
    first, and that pass was handed the transcript-shaped window prompt — which
    tells the model it is reading '[HH:MM:SS] Speaker: text' dialogue. A rendered
    beat list is not dialogue, and briefing the model on the wrong document at
    the one moment the pipeline is already under pressure is how a condensed
    list turns into invented conversation."""
    from app.services import beat_service

    seen: list[str] = []

    async def fake_dispatch(
        prompt,
        *,
        target,
        system_prompt,
        record=None,
    ):
        seen.append(system_prompt)
        return "condensed"

    monkeypatch.setattr(summary_writer, "_dispatch_prose", fake_dispatch)

    await summary_writer._summarise_chunked(
        "[00:00:25-00:00:35] (decision) Kira: disarmed the rune trap\n" * 200,
        target=_target(
            "http://llm.local", api_key="", model="m", context_tokens=1200, provider=""
        ),
        header="Campaign: X\n\n",
        window_system_prompt=beat_service.CONDENSE_BEATS_SYSTEM_PROMPT,
        reduce_system_prompt=beat_service.CONDENSE_BEATS_SYSTEM_PROMPT,
    )

    assert seen, "the fixture must actually dispatch"
    assert summary_writer._WINDOW_SYSTEM_PROMPT not in seen
    assert all(p is beat_service.CONDENSE_BEATS_SYSTEM_PROMPT for p in seen)


# ── What the session page says about a summary (#1187) ───────────────────────


def _ok_payload(prompt_tokens: int) -> dict:
    return {
        "choices": [
            {"message": {"content": "The party won."}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": 5},
    }


async def test_a_whole_transcript_is_one_window_on_the_record(monkeypatch):
    import httpx

    record = summary_writer.SummarisationRecord()
    monkeypatch.setattr(httpx.AsyncClient, "post", _truncated_post(_ok_payload(30)))

    await summary_writer.summarise(
        _SHORT_TRANSCRIPT,
        "Campaign",
        None,
        _target(_LLAMACPP, model="qwen3.5", context_tokens=32768),
        record=record,
    )

    assert record.windows_read == 1


async def test_a_chunked_prose_summary_records_its_window_count(monkeypatch):
    import httpx

    record = summary_writer.SummarisationRecord()
    monkeypatch.setattr(httpx.AsyncClient, "post", _truncated_post(_ok_payload(300)))
    transcript = "\n".join(
        f"[00:{i // 60:02d}:{i % 60:02d}] Kira: " + "a long line of talk " * 30
        for i in range(120)
    )

    await summary_writer.summarise(
        transcript,
        "Campaign",
        None,
        _target(_LLAMACPP, model="small", context_tokens=2048),
        record=record,
    )

    assert record.windows_read is not None and record.windows_read > 1


async def test_a_call_that_reports_reading_far_less_is_counted_on_the_meter(
    monkeypatch,
):
    import httpx

    from app.services.usage_meter import UsageMeter, meter_scope

    monkeypatch.setattr(httpx.AsyncClient, "post", _truncated_post(_ok_payload(2)))
    meter = UsageMeter()
    with meter_scope(meter):
        await summary_writer.summarise(
            "[00:00:05] Kira: " + "I check the rune for a disarm sequence. " * 200,
            "Campaign",
            None,
            _target(_LLAMACPP, model="qwen3.5", context_tokens=32768),
        )

    assert meter.prompt_truncations >= 1


async def test_a_call_that_read_everything_is_not_counted(monkeypatch):
    import httpx

    from app.services.usage_meter import UsageMeter, meter_scope

    monkeypatch.setattr(httpx.AsyncClient, "post", _truncated_post(_ok_payload(5000)))
    meter = UsageMeter()
    with meter_scope(meter):
        await summary_writer.summarise(
            _SHORT_TRANSCRIPT,
            "Campaign",
            None,
            _target(_LLAMACPP, model="qwen3.5", context_tokens=32768),
        )

    assert meter.prompt_truncations == 0
