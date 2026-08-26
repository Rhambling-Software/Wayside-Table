"""Integration tests for beat-based summarisation (#332, #333, #334).

The unit tests in test_beat_service.py cover the validator itself. These cover
the wiring: that `summarise` prefers the verified path, that only validated
beats reach the compose step, and — just as important — that a provider which
cannot hold a JSON shape still gets a summary rather than an error.
"""

import pytest

from app.services import audio_service, beat_service
from app.services.beat_service import GM_LABEL
from app.services.speaker_service import SpeakerIdentity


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


@pytest.fixture
def wired(monkeypatch):
    """Stub extraction and prose dispatch; record what each was asked to do."""
    state = {"beats": [GOOD_BEAT], "extract_calls": 0, "prose": []}

    async def fake_extract(prompt, **kwargs):
        state["extract_calls"] += 1
        result = state["beats"]
        if isinstance(result, Exception):
            raise result
        return list(result)

    async def fake_dispatch(
        prompt, *, endpoint_url, api_key, model, system_prompt, context_tokens=None
    ):
        state["prose"].append({"prompt": prompt, "system_prompt": system_prompt})
        return "The final summary."

    monkeypatch.setattr(beat_service, "extract_beats", fake_extract)
    monkeypatch.setattr(audio_service.beat_service, "extract_beats", fake_extract)
    monkeypatch.setattr(audio_service, "_dispatch_prose", fake_dispatch)
    return state


async def _run(**kwargs):
    return await audio_service.summarise(
        TRANSCRIPT,
        "Campaign",
        None,
        "http://llm.example",
        identities=IDENTITIES,
        context_tokens=200_000,
        **kwargs,
    )


async def test_beats_are_preferred_when_identities_are_available(wired):
    result = await _run()

    assert wired["extract_calls"] == 1
    assert result == "The final summary."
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

    assert result == "The final summary."
    systems = [c["system_prompt"] for c in wired["prose"]]
    assert beat_service.COMPOSE_SYSTEM_PROMPT not in systems
    assert audio_service._SUMMARISE_SYSTEM_PROMPT in systems


async def test_falls_back_to_prose_when_extraction_returns_nothing(wired):
    wired["beats"] = []
    result = await _run()

    assert result == "The final summary."
    assert wired["prose"][0]["system_prompt"] is audio_service._SUMMARISE_SYSTEM_PROMPT


async def test_falls_back_to_prose_when_extraction_raises(wired):
    # A provider that cannot produce JSON at all must not fail the session.
    wired["beats"] = RuntimeError("no JSON support")
    result = await _run()

    assert result == "The final summary."
    assert wired["prose"][0]["system_prompt"] is audio_service._SUMMARISE_SYSTEM_PROMPT


async def test_without_identities_the_beats_path_is_skipped(wired):
    # The validator checks a claimed actor against the speakers of cited lines;
    # with no resolved identities there is nothing to check against, so the
    # verified path would be verification in name only.
    await audio_service.summarise(
        TRANSCRIPT,
        "Campaign",
        None,
        "http://llm.example",
        context_tokens=200_000,
    )

    assert wired["extract_calls"] == 0
    assert wired["prose"][0]["system_prompt"] is audio_service._SUMMARISE_SYSTEM_PROMPT


async def test_the_speaker_legend_reaches_the_extractor(wired):
    legend = "Speakers:\n- GM — the game master\n\n"
    await _run(speaker_legend=legend)

    # The extractor decides who did what; without the legend it would be
    # guessing which labels are players and which is the GM.
    assert wired["extract_calls"] == 1
    assert legend in wired["prose"][0]["prompt"]
