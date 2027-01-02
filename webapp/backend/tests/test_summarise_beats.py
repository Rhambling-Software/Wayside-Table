"""Integration tests for beat-based summarisation (#332, #333, #334).

The unit tests in test_beat_service.py cover the validator itself. These cover
the wiring: that `summarise` prefers the verified path, that only validated
beats reach the compose step, and — just as important — that a provider which
cannot hold a JSON shape still gets a summary rather than an error.
"""

import pytest

from app.services import beat_service, summary_writer, transcript_assembly
from app.services.beat_service import GM_LABEL
from app.services.speaker_service import SpeakerIdentity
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


TRANSCRIPT = "\n".join(
    [
        "[00:00:10] GM: You come to a shrine sealed with a rune trap.",
        "[00:00:25] Kira: I check the rune for a disarm sequence.",
        "[00:01:05] Kira: Got it. The rune goes dark.",
        "[00:02:00] GM: The door grinds open.",
    ]
)

IDENTITIES = [
    SpeakerIdentity(owner_id="1", label=GM_LABEL, role="gm", display_name="Ryan"),
    SpeakerIdentity(
        owner_id="2",
        label="Kira",
        role="player",
        display_name="ash",
        character_name="Kira",
    ),
]

GOOD_BEAT = {
    "t_start": "00:00:25",
    "t_end": "00:01:05",
    "actors": ["Kira"],
    "type": "decision",
    "summary": "Kira disarmed the rune trap",
    "evidence": ["00:00:25", "00:01:05"],
}

BAD_BEAT = {
    "t_start": "00:00:25",
    "t_end": "00:01:05",
    "actors": ["Kira"],
    "type": "combat",
    "summary": "Kira fought a dragon",
    "evidence": ["07:00:00"],  # never happened
}

TABLE_TALK_BEAT = {
    "t_start": "00:00:25",
    "t_end": "00:00:25",
    "actors": ["Kira"],
    "type": "table_admin",
    "summary": "Kira's player arrived late",
    "evidence": ["00:00:25"],
}


@pytest.fixture
def wired(monkeypatch):
    """Stub extraction and prose dispatch; record what each was asked to do."""
    # The composed summary has to actually reflect the beat it was given.
    # It used to be a constant ("The final summary.") that mentioned nothing
    # from its own input — a compose step that ignored everything handed to it,
    # which is not a thing that should ever be treated as fine. #423 added a
    # check for exactly that, and the double was the only caller producing it.
    state = {
        "beats": [GOOD_BEAT],
        "extract_calls": 0,
        "prose": [],
        "summary": "Kira disarmed the rune trap guarding the shrine door.",
    }

    async def fake_extract(prompt, **kwargs):
        state["extract_calls"] += 1
        result = state["beats"]
        if isinstance(result, Exception):
            raise result
        return list(result)

    async def fake_dispatch(
        prompt,
        *,
        target,
        system_prompt,
        record=None,
    ):
        state["prose"].append({"prompt": prompt, "system_prompt": system_prompt})
        return state["summary"]

    monkeypatch.setattr(beat_service, "extract_beats", fake_extract)
    monkeypatch.setattr(summary_writer.beat_service, "extract_beats", fake_extract)
    monkeypatch.setattr(summary_writer, "_dispatch_prose", fake_dispatch)
    return state


async def _run(**kwargs):
    return await summary_writer.summarise(
        TRANSCRIPT,
        "Campaign",
        None,
        _target("http://llm.example", context_tokens=200_000),
        identities=IDENTITIES,
        **kwargs,
    )


async def test_beats_are_preferred_when_identities_are_available(wired):
    result = await _run()

    assert wired["extract_calls"] == beat_service.MIN_BEAT_EXTRACTION_PASSES
    assert result == wired["summary"]
    # Exactly one prose call, and it is the compose step — not the old
    # whole-transcript summarisation.
    assert len(wired["prose"]) == 1
    assert wired["prose"][0]["system_prompt"] is beat_service.COMPOSE_SYSTEM_PROMPT


async def test_the_compose_step_receives_beats_not_the_transcript(wired):
    await _run()

    prompt = wired["prose"][0]["prompt"]
    assert "Kira disarmed the rune trap" in prompt
    assert "00:00:25-00:01:05" in prompt
    # The raw dialogue must not be there — composing from beats is what makes
    # the summary unable to introduce events nothing verified.
    assert "I check the rune for a disarm sequence" not in prompt


async def test_only_validated_beats_reach_the_compose_step(wired):
    wired["beats"] = [GOOD_BEAT, BAD_BEAT]
    await _run()

    prompt = wired["prose"][0]["prompt"]
    assert "Kira disarmed the rune trap" in prompt
    assert "fought a dragon" not in prompt


async def test_falls_back_to_prose_when_no_beat_validates(wired):
    # A model that cites nothing real should produce a worse summary, not an
    # error and not a fabricated one.
    wired["beats"] = [BAD_BEAT]
    result = await _run()

    assert result == wired["summary"]
    systems = [c["system_prompt"] for c in wired["prose"]]
    assert beat_service.COMPOSE_SYSTEM_PROMPT not in systems
    assert summary_writer._SUMMARISE_SYSTEM_PROMPT in systems


async def test_falls_back_to_prose_when_only_table_talk_validates(wired):
    # Table talk is never narrated, so compose would be handed an empty list of
    # events, and the model answers that by asking for one.
    wired["beats"] = [TABLE_TALK_BEAT, BAD_BEAT]
    record = summary_writer.SummarisationRecord()
    result = await _run(record=record)

    assert result == wired["summary"]
    systems = [c["system_prompt"] for c in wired["prose"]]
    assert beat_service.COMPOSE_SYSTEM_PROMPT not in systems
    assert summary_writer._SUMMARISE_SYSTEM_PROMPT in systems
    assert record.used_beats is False
    # What was found is still kept for the GM to see.
    assert any(
        v.ok and v.beat.kind == beat_service.TABLE_ADMIN for v in record.validations
    )


async def test_table_talk_beside_a_story_event_is_still_composed(wired):
    wired["beats"] = [TABLE_TALK_BEAT, GOOD_BEAT]
    await _run()

    assert len(wired["prose"]) == 1
    assert wired["prose"][0]["system_prompt"] is beat_service.COMPOSE_SYSTEM_PROMPT
    assert "arrived late" not in wired["prose"][0]["prompt"]


async def test_falls_back_to_prose_when_extraction_returns_nothing(wired):
    wired["beats"] = []
    result = await _run()

    assert result == wired["summary"]
    assert wired["prose"][0]["system_prompt"] is summary_writer._SUMMARISE_SYSTEM_PROMPT


async def test_falls_back_to_prose_when_extraction_raises(wired):
    # A provider that cannot produce JSON at all must not fail the session.
    wired["beats"] = RuntimeError("no JSON support")
    result = await _run()

    assert result == wired["summary"]
    assert wired["prose"][0]["system_prompt"] is summary_writer._SUMMARISE_SYSTEM_PROMPT


async def test_without_identities_the_beats_path_is_skipped(wired):
    # The validator checks a claimed actor against the speakers of cited lines;
    # with no resolved identities there is nothing to check against, so the
    # verified path would be verification in name only.
    await summary_writer.summarise(
        TRANSCRIPT,
        "Campaign",
        None,
        _target("http://llm.example", context_tokens=200_000),
    )

    assert wired["extract_calls"] == 0
    assert wired["prose"][0]["system_prompt"] is summary_writer._SUMMARISE_SYSTEM_PROMPT


async def test_the_speaker_legend_reaches_the_extractor(wired):
    legend = "Speakers:\n- GM — the game master\n\n"
    await _run(speaker_legend=legend)

    # The extractor decides who did what; without the legend it would be
    # guessing which labels are players and which is the GM.
    assert wired["extract_calls"] == beat_service.MIN_BEAT_EXTRACTION_PASSES
    assert legend in wired["prose"][0]["prompt"]


# ── Compose must not quietly drop verified events (#423) ─────────────────────


async def test_a_dropped_event_is_re_requested_and_the_better_draft_kept(
    wired, monkeypatch
):
    """Measured on a real session, compose discarded about a quarter of the
    events extraction had found and the validator had confirmed — one of them
    in three runs out of three. So the summary is checked against its own
    input, and anything missing is asked for again by name."""
    drafts = iter(
        [
            "The party had an eventful evening in the shrine.",  # mentions nothing
            "Kira disarmed the rune trap guarding the shrine door.",
        ]
    )

    async def fake_dispatch(
        prompt,
        *,
        target,
        system_prompt,
        record=None,
    ):
        wired["prose"].append({"prompt": prompt, "system_prompt": system_prompt})
        return next(drafts)

    monkeypatch.setattr(summary_writer, "_dispatch_prose", fake_dispatch)
    result = await _run()

    assert len(wired["prose"]) == 2, "the dropped event should have been re-requested"
    assert "rune trap" in wired["prose"][1]["prompt"]
    assert "must appear" in wired["prose"][1]["prompt"]
    assert result == "Kira disarmed the rune trap guarding the shrine door."


async def test_a_retry_that_recovers_nothing_keeps_the_first_draft(wired, monkeypatch):
    """A second draft that covers no more is discarded rather than kept — it
    has no upside and may have drifted in ways the first had not."""

    async def fake_dispatch(
        prompt,
        *,
        target,
        system_prompt,
        record=None,
    ):
        wired["prose"].append({"prompt": prompt, "system_prompt": system_prompt})
        return "The party had an eventful evening in the shrine."

    monkeypatch.setattr(summary_writer, "_dispatch_prose", fake_dispatch)
    result = await _run()

    assert len(wired["prose"]) == 2
    assert result == "The party had an eventful evening in the shrine."


async def test_repeated_passes_do_not_duplicate_an_event_in_the_compose_input(wired):
    """The point of a second pass is more events, not the same event twice.

    Both passes here return the same beat, so the compose step must see it
    once. A duplicate would have the summary say the same thing twice, which
    is the obvious way this change could make output worse rather than better.
    """
    await _run()

    prompt = wired["prose"][0]["prompt"]
    assert wired["extract_calls"] == beat_service.MIN_BEAT_EXTRACTION_PASSES
    assert prompt.count("Kira disarmed the rune trap") == 1


async def test_an_event_only_the_second_pass_finds_still_reaches_compose(
    wired, monkeypatch
):
    """Extraction is not deterministic, and the draws are not nested — this is
    the whole reason for running it more than once."""
    second_only = {
        "t_start": "00:02:00",
        "t_end": "00:02:00",
        "actors": [GM_LABEL],
        "type": "reveal",
        "summary": "The shrine door grinds open",
        "evidence": ["00:02:00"],
    }
    calls = {"n": 0}

    async def fake_extract(prompt, **kwargs):
        calls["n"] += 1
        wired["extract_calls"] += 1
        return [GOOD_BEAT] if calls["n"] == 1 else [GOOD_BEAT, second_only]

    monkeypatch.setattr(beat_service, "extract_beats", fake_extract)
    monkeypatch.setattr(summary_writer.beat_service, "extract_beats", fake_extract)

    await _run()

    prompt = wired["prose"][0]["prompt"]
    assert "Kira disarmed the rune trap" in prompt
    assert (
        "The shrine door grinds open" in prompt
    ), "a beat only the second pass found must survive into compose"
    assert prompt.count("Kira disarmed the rune trap") == 1


async def test_passes_stop_as_soon_as_one_finds_nothing_new(wired):
    """A session whose passes agree must cost the minimum.

    The adaptive loop exists to spend extra calls on sessions going badly, not
    on every session — if a quiet agreement still cost the maximum, this would
    just be a more expensive fixed count.
    """
    await _run()

    assert wired["extract_calls"] == beat_service.MIN_BEAT_EXTRACTION_PASSES


async def test_passes_continue_while_they_keep_finding_events(wired, monkeypatch):
    """The floor case: keep drawing while the draws are still paying.

    A fixed count cannot rescue the run where every draw was poor, which is the
    run that sets the floor. Here each pass finds one more event, so extraction
    keeps going past the minimum and stops only once a pass adds nothing.
    """
    # Distinct *events* means distinct cited lines: two beats citing the same
    # line with the same actor are one event by design, so reusing a timestamp
    # here would exercise the deduper rather than the loop.
    extra = [
        {
            "t_start": stamp,
            "t_end": stamp,
            "actors": [GM_LABEL],
            "type": "reveal",
            "summary": summary,
            "evidence": [stamp],
        }
        for stamp, summary in (
            ("00:00:10", "The GM describes the sealed shrine"),
            ("00:02:00", "The shrine door grinds open"),
        )
    ]
    calls = {"n": 0}

    async def fake_extract(prompt, **kwargs):
        wired["extract_calls"] += 1
        calls["n"] += 1
        # One more genuinely new event each pass, until there are none left.
        return [GOOD_BEAT] + extra[: calls["n"]]

    monkeypatch.setattr(beat_service, "extract_beats", fake_extract)
    monkeypatch.setattr(summary_writer.beat_service, "extract_beats", fake_extract)

    await _run()

    # Passes 1 and 2 each find something new so a third runs; it finds nothing
    # left, and the loop stops there rather than running on to the cap.
    assert wired["extract_calls"] == 3
    assert wired["extract_calls"] > beat_service.MIN_BEAT_EXTRACTION_PASSES
    assert (
        "The shrine door grinds open" in wired["prose"][0]["prompt"]
    ), "an event only a later pass found must survive into compose"


async def test_a_pass_of_pure_hallucination_does_not_keep_the_loop_running(
    wired, monkeypatch
):
    """New beats only count if they survive validation.

    Otherwise a model emitting fresh invented events every pass would look like
    steady progress and run to the cap every time, paying maximum cost for
    nothing.

    The invented beat must be **distinct every pass** for this test to mean
    anything. It previously reused one evidence stamp and one actor, so
    `dedupe_beats` collapsed the hallucinations into each other and the loop
    stopped for that reason — the test passed while `gained` counted flagged
    beats, and would have gone on passing if the `.ok` filter it is named for
    were deleted, which it then was, because it never existed (#333).
    """
    calls = {"n": 0}

    async def fake_extract(prompt, **kwargs):
        wired["extract_calls"] += 1
        calls["n"] += 1
        invented = {
            # A different actor and a different bogus stamp each pass, so
            # `_same_event` cannot merge them and only the verdict can stop the
            # loop.
            "t_start": "00:00:25",
            "t_end": "00:01:05",
            "actors": [f"Dragonslayer{calls['n']}"],
            "type": "combat",
            "summary": f"Kira fought dragon number {calls['n']}",
            "evidence": [f"0{6 + calls['n']}:00:00"],  # never happened
        }
        return [GOOD_BEAT, invented]

    monkeypatch.setattr(beat_service, "extract_beats", fake_extract)
    monkeypatch.setattr(summary_writer.beat_service, "extract_beats", fake_extract)

    await _run()

    assert wired["extract_calls"] == beat_service.MIN_BEAT_EXTRACTION_PASSES


# ── Critic pass: did compose introduce anyone unverified? (#334) ─────────────


async def test_critic_logs_but_never_alters_a_summary_naming_an_unverified_person(
    wired, caplog
):
    """The critic is log-only. A summary the GM can read must never be
    withheld or rewritten because this heuristic was unsure."""
    wired["summary"] = (
        "Kira disarmed the rune trap while Elyndra watched from the shadows."
    )

    with caplog.at_level("WARNING"):
        result = await _run()

    assert result == wired["summary"], "the critic must never alter the summary"
    assert any("Elyndra" in message for message in caplog.messages)
    # Exactly one prose call: the beat's own distinctive words ("rune trap")
    # are present, so recover_dropped_events has no reason to ask again — this
    # failure mode is unrelated to the critic and must not trigger a retry.
    assert len(wired["prose"]) == 1


async def test_critic_logs_nothing_when_every_name_is_grounded(wired, caplog):
    with caplog.at_level("WARNING"):
        await _run()

    assert not any("no verified beat accounts for" in m for m in caplog.messages)


async def test_what_an_event_says_is_never_logged(wired, monkeypatch, caplog):
    """An event that failed its check, and one the summary still leaves out."""
    left_out = {
        "t_start": "00:02:00",
        "t_end": "00:02:00",
        "actors": ["GM"],
        "type": "discovery",
        "summary": "A flooded crypt yawns below",
        "evidence": ["00:02:00"],
    }
    wired["beats"] = [GOOD_BEAT, left_out, BAD_BEAT]
    drafts = iter(["Nothing of note happened.", wired["summary"]])

    async def dispatch(*args, **kwargs):
        return next(drafts)

    monkeypatch.setattr(summary_writer, "_dispatch_prose", dispatch)

    with caplog.at_level("DEBUG"):
        await _run()

    logged = "\n".join(caplog.messages)
    assert "Unverified beat [" in logged
    assert "does not represent 1 verified" in logged
    for said in ("dragon", "crypt", "rune trap"):
        assert said not in logged


async def test_the_critic_never_logs_the_summary_text_itself(wired, caplog):
    """This module's invariant is that neither the transcript nor the summary is
    ever written to logs, and a flagged sentence is a fragment of the summary.

    For a session of real people talking, that is exactly the content the
    invariant exists to keep out of log aggregators and support tickets. The
    reason already names the ungrounded name, which is the actionable half.
    """
    # Mid-sentence, because a name that only ever opens a sentence is set aside
    # as ordinary grammar since #567 — and it is the *reporting* that is under
    # test here, not the detection.
    wired["summary"] = (
        "The party was met by Elyndra the Pale, who offered them a bargain "
        "they refused."
    )
    with caplog.at_level("WARNING"):
        await _run()

    # The name is reported; the sentence it came from is not.
    assert any("Elyndra" in message for message in caplog.messages)
    assert not any(
        "offered the party a bargain" in message for message in caplog.messages
    )


async def test_the_record_carries_the_unsupported_sentence_count(wired):
    wired["summary"] = (
        "Kira disarmed the rune trap while Elyndra watched from the shadows."
    )
    record = summary_writer.SummarisationRecord()

    await _run(record=record)

    assert record.unsupported_sentences == 1


async def test_the_record_stays_zero_when_nothing_is_unsupported(wired):
    record = summary_writer.SummarisationRecord()

    await _run(record=record)

    assert record.unsupported_sentences == 0


# ── The one-release rollback lever (#334) ────────────────────────────────────
#
# "The old single-shot path stays available behind a setting for one release."
# The path existed but only as an automatic fallback, which triggers when a
# provider cannot hold a JSON shape. That is a different question from "the new
# path is misbehaving on my data and I need last release's behaviour while it is
# looked at" — and a self-hoster cannot answer the second by editing code
# mid-campaign.


async def test_prose_mode_skips_the_beats_path_entirely(wired, monkeypatch):
    """use_beats=False must not merely fall back after trying — a rollback that
    still runs the thing being rolled back is not a rollback."""
    result = await summary_writer.summarise(
        TRANSCRIPT,
        "Campaign",
        None,
        _target("http://llm.example", context_tokens=200_000),
        identities=IDENTITIES,
        use_beats=False,
    )

    assert wired["extract_calls"] == 0, "no extraction may run in prose mode"
    assert result == wired["summary"]


async def test_prose_mode_says_so_in_the_logs(wired, caplog):
    """A session summarised without checks must not be silently indistinguishable
    from one that passed them."""
    with caplog.at_level("WARNING"):
        await summary_writer.summarise(
            TRANSCRIPT,
            "Campaign",
            None,
            _target("http://llm.example", context_tokens=200_000),
            identities=IDENTITIES,
            use_beats=False,
        )

    assert "not being checked against the transcript" in caplog.text


async def test_beats_are_the_default(wired):
    """Omitting the flag must give the verified path, not the old one."""
    await summary_writer.summarise(
        TRANSCRIPT,
        "Campaign",
        None,
        _target("http://llm.example", context_tokens=200_000),
        identities=IDENTITIES,
    )

    assert wired["extract_calls"] > 0


# ── Chronology survives the merge between passes (#566) ──────────────────────


async def test_beats_from_two_passes_reach_compose_interleaved_in_time(
    wired, monkeypatch
):
    """The order compose is told it is reading has to be the order it gets.

    Extraction is not deterministic, so a second pass surfaces events the first
    missed — and they land *in the middle of* what the first found. The merge
    appended them (`validations + new`, then a dedupe that preserves list
    order), so the model was handed pass one's beats followed by pass two's and
    told they were "already in chronological order". Every run takes at least
    two passes, so every run was affected.
    """
    first = {
        "t_start": "00:00:25",
        "t_end": "00:00:25",
        "actors": ["Kira"],
        "type": "decision",
        "summary": "Kira checked the rune for a disarm sequence",
        "evidence": ["00:00:25"],
    }
    third = {
        "t_start": "00:02:00",
        "t_end": "00:02:00",
        "actors": [GM_LABEL],
        "type": "reveal",
        "summary": "The door ground open",
        "evidence": ["00:02:00"],
    }
    # The one the second pass found, which belongs between the other two.
    second = {
        "t_start": "00:01:05",
        "t_end": "00:01:05",
        "actors": ["Kira"],
        "type": "reveal",
        "summary": "The rune went dark under Kira's hands",
        "evidence": ["00:01:05"],
    }
    passes = [[first, third], [second]]

    async def fake_extract(prompt, **kwargs):
        wired["extract_calls"] += 1
        return list(passes.pop(0)) if passes else []

    monkeypatch.setattr(beat_service, "extract_beats", fake_extract)
    monkeypatch.setattr(summary_writer.beat_service, "extract_beats", fake_extract)

    await _run()

    rendered = wired["prose"][0]["prompt"]
    positions = [
        rendered.index(text)
        for text in (
            "checked the rune",
            "went dark under",
            "door ground open",
        )
    ]
    assert positions == sorted(positions), "compose was handed the session scrambled"


# ── An answer mistaken for an event (#584) ────────────────────────────────────

# The shape of the real defect, invented: the GM answers "where were we before?"
# in the present tense, two turns after the question was asked.
#
# No two consecutive lines share a speaker, so this fixture is identical before
# and after `compact_transcript` and exercises the check on its own. The case
# where that is *not* true — a GM answering twice in a row, which compaction
# merges into one long line — is the run #584 was reported from, and it has its
# own test below.
ANSWER_TRANSCRIPT = "\n".join(
    [
        "[00:41:02] GM: One of those marks is close to where you were before.",
        "[00:41:14] Kira: We were at Pellhaven, right?",
        "[00:41:19] GM: No, you were not at Pellhaven.",
        "[00:41:24] Kira: The one with all the goats?",
        "[00:41:27] GM: No.",
        "[00:41:31] Kira: Fetterlow, then.",
        "[00:41:35] GM: You're at Duskhollow Keep.",
        "[00:41:52] Kira: Then we are nine days from anywhere.",
    ]
)

ANSWER_BEAT = {
    "t_start": "00:41:35",
    "t_end": "00:41:35",
    "actors": [],
    "type": "reveal",
    "summary": "The party is currently at Duskhollow Keep",
    "evidence": ["00:41:35"],
}


async def test_a_beat_that_may_be_an_answer_is_counted_but_still_composed(
    wired, caplog
):
    """The pipeline reports the #584 shape and summarises anyway.

    Both halves matter. Reporting is how we learn whether the extraction prompt's
    rule is working on real sessions; composing anyway is because the heuristic
    is not trusted to reject — a false positive would take a real event out of
    the summary, which is the trade #333 exists to refuse.
    """
    wired["beats"] = [ANSWER_BEAT]
    # What the real summaries said, and why the beat has to reach compose for
    # this to be worth reporting at all.
    wired["summary"] = "The party is currently at Duskhollow Keep."

    with caplog.at_level("INFO", logger="app.services.summary_writer"):
        result = await summary_writer.summarise(
            ANSWER_TRANSCRIPT,
            "Campaign",
            None,
            _target("http://llm.example", context_tokens=200_000),
            identities=IDENTITIES,
        )

    assert result == wired["summary"]
    assert "#584" in caplog.text
    # Counts only. The beat is the GM answering a question in a real session, so
    # its text does not go to a log aggregator; the run record keeps it instead.
    assert ANSWER_BEAT["summary"] not in caplog.text


async def test_a_session_with_no_answer_shaped_beat_says_nothing(wired, caplog):
    with caplog.at_level("INFO", logger="app.services.summary_writer"):
        await _run()

    assert "#584" not in caplog.text


# The exchange the check was reported from, in the one respect that mattered:
# the GM answers in three short bursts, so the compacted transcript the pipeline
# prompts from holds one ten-word line and the "short enough to be a reply" bound
# cannot fire on it. That run logged nothing at all.
BURSTS_TRANSCRIPT = "\n".join(
    [
        "[00:41:02] GM: One of those marks is close to where you were before.",
        "[00:41:14] Kira: We were at Pellhaven, right?",
        "[00:41:19] GM: No, you were not at Pellhaven.",
        "[00:41:24] Kira: The one with all the goats?",
        "[00:41:27] GM: No.",
        "[00:41:31] Kira: Fetterlow, then.",
        "[00:41:35] GM: You're at Duskhollow Keep.",
        "[00:41:38] GM: Not the goats.",
        "[00:41:41] GM: Nowhere near it.",
    ]
)


async def test_the_check_sees_the_lines_the_table_spoke_not_the_merged_ones(
    wired, caplog
):
    """The wiring #584 turns on: `summarise` keeps the transcript it was given.

    Everything downstream prompts from the compacted view, and it must — the
    validator resolves citations against it. But the compacted view cannot answer
    "how long was that line", so the pre-compaction text is carried down to the
    one check that asks. If that plumbing is ever dropped, this is the test that
    notices, because the compacted form of this fixture reports nothing.
    """
    wired["beats"] = [{**ANSWER_BEAT, "t_end": "00:41:41"}]
    wired["summary"] = "The party is currently at Duskhollow Keep."

    compacted = transcript_assembly.compact_transcript(BURSTS_TRANSCRIPT)
    assert compacted != BURSTS_TRANSCRIPT, "fixture no longer exercises the compactor"
    assert (
        beat_service.answer_shaped_beats(
            beat_service.validate_beats(wired["beats"], compacted, IDENTITIES),
            compacted,
            IDENTITIES,
        )
        == []
    ), "the compacted view alone already reports this, so the test proves nothing"

    with caplog.at_level("INFO", logger="app.services.summary_writer"):
        result = await summary_writer.summarise(
            BURSTS_TRANSCRIPT,
            "Campaign",
            None,
            _target("http://llm.example", context_tokens=200_000),
            identities=IDENTITIES,
        )

    assert result == wired["summary"]
    assert "#584" in caplog.text
    # Counts only, as ever: nothing the GM said reaches the log.
    assert "Duskhollow" not in caplog.text
