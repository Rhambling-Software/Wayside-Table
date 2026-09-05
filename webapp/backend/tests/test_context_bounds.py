"""Prompt contexts stay bounded as a campaign grows (#340).

#271 established the pattern — budget each piece of context by position, and
truncate from the middle so the end of a summary survives. Four places did not
follow it, and each grew without limit: a year-old campaign eventually built a
prompt larger than the window it was sent to, and the failure mode is silent
front-truncation rather than an error.

Every test here asserts the bound holds *as the corpus grows*, which is the
thing a fixed-size fixture cannot catch.
"""

from unittest.mock import AsyncMock, patch

from app.models.transcript_segment import TranscriptSegment
from app.services import audio_service, lore_service
from app.services.llm_service import (
    rank_by_word_overlap,
    sample_evenly,
    truncate_keeping_ends,
)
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


# ── /ask: ten summaries plus the entire wiki ─────────────────────────────────


def _lore(n):
    return [
        {
            "type": "npc",
            "title": f"NPC {i:03d}",
            "body": "A person of some importance. " * 40,
        }
        for i in range(n)
    ]


def _summaries(n):
    return [
        {"title": f"Session {i}", "summary": f"Opening {i}. " + ("middle. " * 400)}
        for i in range(n)
    ]


async def _captured_ask_prompt(question, summaries, lore):
    # (text, truncated) — the double has to match the real signature, or it
    # passes while the caller unpacks a bare string into two characters (#426).
    with patch.object(
        audio_service, "_qa_llamacpp", new=AsyncMock(return_value=("ok", False))
    ) as qa:
        await audio_service.answer_question(
            question,
            summaries,
            "Test Campaign",
            _target("http://gpu.lan:8090", model="qwen3.5"),
            lore_entries=lore,
        )
    return qa.await_args.args[0]


async def test_ask_prompt_stops_growing_with_the_wiki():
    """The bound must hold as lore accumulates, not just at some fixture size."""
    small = await _captured_ask_prompt(
        "Who is the innkeeper?", _summaries(10), _lore(40)
    )
    huge = await _captured_ask_prompt(
        "Who is the innkeeper?", _summaries(10), _lore(400)
    )

    assert len(huge) == len(small) or len(huge) < len(small) * 1.1
    # And it is actually bounded, not merely equal-and-enormous.
    assert len(huge) < 80_000


async def test_ask_keeps_the_end_of_each_summary():
    """A summary ends where the party left off — the part most likely to answer
    a question about what happened recently."""
    summaries = [
        {"title": "S1", "summary": "OPENING. " + ("filler. " * 500) + "THE ENDING."}
    ]

    prompt = await _captured_ask_prompt("what happened?", summaries, [])

    assert "OPENING." in prompt
    assert "THE ENDING." in prompt


async def test_ask_prefers_wiki_entries_that_share_words_with_the_question():
    """Which entries get dropped matters.

    Ordering was alphabetical, so a campaign with 200 NPCs answered every
    question using the ones whose names begin with A.
    """
    lore = _lore(200) + [
        {
            "type": "npc",
            "title": "Zephyrine Duskwater",
            "body": "The innkeeper of the Gilded Newt.",
        }
    ]

    prompt = await _captured_ask_prompt(
        "Who is Zephyrine Duskwater?", _summaries(1), lore
    )

    assert "Zephyrine Duskwater" in prompt


async def test_ask_survives_a_campaign_with_no_wiki():
    prompt = await _captured_ask_prompt("what happened?", _summaries(3), [])
    assert "Campaign wiki" not in prompt


# ── Relevance ranking ────────────────────────────────────────────────────────


def test_ranking_is_a_no_op_when_everything_fits():
    entries = _lore(5)
    assert rank_by_word_overlap("anything", entries, 40) == entries


def test_ranking_is_deterministic_for_equally_irrelevant_entries():
    entries = _lore(100)
    first = rank_by_word_overlap("xyzzy", entries, 10)
    second = rank_by_word_overlap("xyzzy", list(reversed(entries)), 10)
    assert [e["title"] for e in first] == [e["title"] for e in second]


# ── Single-pass lore: the first twenty minutes of a three-hour session ───────


def _transcript(lines):
    return "\n".join(
        f"[{i // 60:02d}:{i % 60:02d}:00] Speaker: line {i}" for i in range(lines)
    )


def test_sampling_reaches_the_end_of_the_session():
    """Head truncation kept the opening and lost every NPC introduced later."""
    text = _transcript(3000)

    sampled = sample_evenly(text, 4000)

    assert len(sampled) <= 4000
    assert "line 0" in sampled
    # Something from the final tenth of the session survives.
    assert any(f"line {i}" in sampled for i in range(2700, 3000))


def test_sampling_covers_the_middle_too():
    # The part middle-out truncation loses.
    text = _transcript(3000)

    sampled = sample_evenly(text, 4000)

    assert any(f"line {i}" in sampled for i in range(1400, 1600))


def test_sampling_leaves_a_short_transcript_alone():
    text = _transcript(5)
    assert sample_evenly(text, 4000) == text


def test_sampling_falls_back_when_there_is_nothing_to_divide():
    # One enormous line cannot be sampled across blocks; keep both ends.
    text = "START " + ("x" * 5000) + " END"
    out = sample_evenly(text, 200)
    assert out.startswith("START")
    assert out.endswith("END")


# ── Session titles: the storyline is every chapter concatenated ──────────────


def test_storyline_context_is_bounded_as_chapters_accumulate():
    from app.tasks.reminder_tasks import _SESSION_TITLE_STORYLINE_CHARS

    fifty_sessions = "\n\n".join(
        f"Chapter {i}. " + ("prose. " * 100) for i in range(50)
    )

    bounded = truncate_keeping_ends(fifty_sessions, _SESSION_TITLE_STORYLINE_CHARS)

    assert len(bounded) <= _SESSION_TITLE_STORYLINE_CHARS
    # The premise and the most recent chapters both survive.
    assert "Chapter 0." in bounded
    assert "Chapter 49." in bounded


# ── Lore matching: dropping the wrong entry creates a duplicate ──────────────


def test_lore_matching_compares_against_the_entries_most_like_the_candidates():
    from app.tasks.reminder_tasks import _LORE_MATCH_MAX_EXISTING

    existing = [
        {"id": str(i), "title": f"Villager {i:03d}", "body": "Lives in the village."}
        for i in range(200)
    ] + [
        {"id": "x", "title": "Selle Marrowick", "body": "Innkeeper of the Gilded Newt."}
    ]

    ranked = rank_by_word_overlap(
        "Selle Marrowick the innkeeper", existing, _LORE_MATCH_MAX_EXISTING
    )

    assert len(ranked) == _LORE_MATCH_MAX_EXISTING
    # The entry a candidate would duplicate is present to be matched against.
    assert any(e["title"] == "Selle Marrowick" for e in ranked)


# ── Segment-aware lore chunking: per-chunk size stays bounded (#335) ─────────


def _segments(n):
    return [
        TranscriptSegment(
            session_id=None,
            seq=i,
            track_owner_id=str(i % 5),
            speaker_label=f"Speaker{i % 5}",
            start_seconds=float(i),
            end_seconds=float(i) + 1.0,
            text=f"Line {i}. " * 5,
        )
        for i in range(n)
    ]


def test_segment_chunking_stays_bounded_as_a_session_grows():
    """A chunker that only checked the budget once per session (instead of
    once per chunk) would let a single chunk balloon to the size of the whole
    transcript once a session got long enough -- silently reintroducing the
    unbounded-prompt failure this file exists to catch, just via
    TranscriptSegment rows instead of a raw transcript string."""
    small = lore_service.chunk_segments(_segments(500), target_chars=4000)
    large = lore_service.chunk_segments(_segments(5000), target_chars=4000)

    assert max(len(c) for c in small) <= 4000
    assert max(len(c) for c in large) <= 4000
    # Ten times the segments should produce roughly ten times the chunks, not
    # a handful of enormous ones -- the signature of a budget that stopped
    # being enforced per-chunk.
    assert len(small) * 7 <= len(large) <= len(small) * 13
