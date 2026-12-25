"""A summary never ends on an empty "What's next?" heading (#595).

Every summary prompt asked for "a short 'What's next?' hook", and Gemma 4 26B
printed the quoted phrase and stopped: both reruns of one session ended on a bare
``What's next?`` line with nothing under it. Two halves to the fix, and these
pin both:

1. **The prompts ask for content**, not for the phrase — checked on the request
   actually sent, because a double for the dispatcher cannot tell a wrong system
   prompt from a right one.
2. **A guard strips an empty heading** that gets through anyway, on the beats
   path and the prose paths, and says so on the run (``hook_dropped``). It runs
   *before* the missing-window note, which positions itself relative to the hook.
"""

import uuid
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.providers.llm import LLMConfig
from app.services import beat_service, session_beat_service, summary_writer
from app.services.summary_writer import SummarisationRecord, TranscriptWindow
from app.services.speaker_service import SpeakerIdentity
from app.tasks.recording_tasks import _persist_summarisation_run
from tests.fake_redis import install_fake_redis

#: The reworded instruction, as a literal rather than via the constant, so a
#: change to the constant that loses the point of #595 fails here.
INSTRUCTION = (
    "End with a final short paragraph that begins 'What's next?' and says, in "
    "one or two sentences, what the party is left facing or has decided to do."
)
OLD_INSTRUCTION = "end with a short 'what's next?' hook"

BODY = "The party forced the gate.\n\nThey found the vault empty."


# ── 1. The guard ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "hook",
    [
        "What's next?",
        "What’s next?",  # curly apostrophe
        "Whats next?",  # none at all
        "WHAT'S NEXT",
        "What's next:",
        "**What's next?**",
        "## What's next?",
        "*What’s next…*",
    ],
)
def test_a_bare_hook_at_the_end_is_removed(hook):
    cleaned, dropped = summary_writer.drop_empty_hook(f"{BODY}\n\n{hook}\n  \n")

    assert dropped is True
    # Everything before it is byte-identical.
    assert cleaned == BODY


def test_a_bare_hook_in_the_same_paragraph_as_the_prose_is_removed():
    cleaned, dropped = summary_writer.drop_empty_hook(f"{BODY}\nWhat's next?")

    assert dropped is True
    assert cleaned == BODY


@pytest.mark.parametrize(
    "summary",
    [
        f"{BODY}\n\nWhat's next? The road south, and whoever emptied it.",
        f"{BODY}\n\nWhat's next?\nThe road south, and whoever emptied it.",
        f"{BODY}\n\nWhat’s next?\n\nThe road south.",
    ],
)
def test_a_hook_with_something_after_it_is_untouched(summary):
    assert summary_writer.drop_empty_hook(summary) == (summary, False)


@pytest.mark.parametrize(
    "summary",
    [
        "Nobody at the table could agree on what's next.",
        f"{BODY}\n\nNobody could agree on what's next.",
        f"{BODY}\n\nWhat's next? was the question nobody answered",
        "What's next was already on everyone's mind.\n\nThe gate held.",
        f"What's next?\n\n{BODY}",
    ],
)
def test_whats_next_anywhere_but_a_bare_last_line_is_untouched(summary):
    assert summary_writer.drop_empty_hook(summary) == (summary, False)


def test_a_summary_with_no_hook_is_untouched():
    assert summary_writer.drop_empty_hook(BODY) == (BODY, False)
    assert summary_writer.drop_empty_hook("") == ("", False)
    assert summary_writer.drop_empty_hook("   \n") == ("   \n", False)


# ── 2. Through summarise, and before the missing-window note ──────────────────

TRANSCRIPT = "\n".join(
    [
        "[00:00:00] Kira: We start at the gate.",
        "[00:00:30] GM: The gate is barred from the inside.",
    ]
)

IDENTITIES = [
    SpeakerIdentity(owner_id="222", label="Kira", role="player", display_name="ash")
]

BEAT = {
    "t_start": "00:00:00",
    "t_end": "00:00:00",
    "actors": ["Kira"],
    "type": "travel",
    "summary": "Kira arrived at the gate",
    "evidence": ["00:00:00"],
}

NOTE = (
    "Part of the session (from 00:41 to 00:52) couldn't be summarized because "
    "the summarizer returned nothing for it; the transcript is complete."
)


def _target(context_tokens: int = 200_000) -> LLMConfig:
    return LLMConfig(
        endpoint_url="http://gpu.lan:8090",
        api_key="",
        model="m",
        provider="llamacpp",
        context_tokens=context_tokens,
    )


@pytest.fixture
def composing(monkeypatch):
    """Extraction and prose stubbed; two windows, the second of which can fail."""
    state = {"composed": BODY, "fail_second_window": False, "prose": []}

    async def _extract(prompt, **kwargs):
        if state["fail_second_window"] and "excerpt 2 of" in prompt:
            raise RuntimeError("")
        return [dict(BEAT)]

    async def _dispatch(prompt, *, target, system_prompt, record=None):
        state["prose"].append(system_prompt)
        return state["composed"]

    def _windows(transcript, header, context_tokens):
        lines = transcript.splitlines()
        return [
            TranscriptWindow(
                index=0,
                total=2,
                text=lines[0],
                start_label="00:00:00",
                end_label="00:00:00",
            ),
            # A range of its own, so the note names it.
            TranscriptWindow(
                index=1,
                total=2,
                text=lines[-1],
                start_label="00:41:12",
                end_label="00:52:30",
            ),
        ]

    monkeypatch.setattr(beat_service, "extract_beats", _extract)
    monkeypatch.setattr(summary_writer, "_dispatch_prose", _dispatch)
    monkeypatch.setattr(summary_writer, "extraction_windows", _windows)
    return state


async def _summarise(record, **kwargs):
    return await summary_writer.summarise(
        TRANSCRIPT,
        "Campaign",
        None,
        _target(),
        identities=IDENTITIES,
        record=record,
        **kwargs,
    )


async def test_the_composed_summary_loses_its_empty_hook_and_says_so(composing):
    composing["composed"] = "Kira arrived at the gate.\n\nWhat's next?"
    record = SummarisationRecord()

    summary = await _summarise(record)

    assert summary == "Kira arrived at the gate."
    assert record.used_beats is True
    assert record.hook_dropped is True


async def test_a_real_hook_leaves_the_flag_false(composing):
    composing["composed"] = "Kira arrived at the gate.\n\nWhat's next? The keep."
    record = SummarisationRecord()

    summary = await _summarise(record)

    assert summary == composing["composed"]
    assert record.hook_dropped is False
    assert SummarisationRecord().hook_dropped is False


async def test_the_guard_runs_before_the_missing_window_note(composing):
    """The ordering claim. With the heading still there, the note would be
    placed relative to it — and the heading kept once a note sat above it."""
    composing["fail_second_window"] = True
    composing["composed"] = (
        "Kira arrived at the gate.\n\nThey found it barred.\n\nWhat's next?"
    )
    record = SummarisationRecord()

    summary = await _summarise(record)

    assert record.windows_failed == [1]
    assert record.hook_dropped is True
    assert "next" not in summary.casefold()
    assert summary == f"Kira arrived at the gate.\n\nThey found it barred.\n\n{NOTE}"


async def test_a_heading_inside_the_last_paragraph_does_not_misplace_the_note(
    composing,
):
    """The case the order is observable in. The note goes before whichever
    paragraph holds the hook, so run first it would land above "They found it
    barred." — in the middle of the prose — and then lose its anchor."""
    composing["fail_second_window"] = True
    composing["composed"] = (
        "Kira arrived at the gate.\n\nThey found it barred.\nWhat's next?"
    )
    record = SummarisationRecord()

    summary = await _summarise(record)

    assert summary == f"Kira arrived at the gate.\n\nThey found it barred.\n\n{NOTE}"
    assert record.hook_dropped is True


async def test_a_real_hook_still_takes_the_note_above_it(composing):
    """What #572 built, unchanged: the guard only removes an *empty* hook."""
    composing["fail_second_window"] = True
    composing["composed"] = "Kira arrived at the gate.\n\nWhat's next? The keep."
    record = SummarisationRecord()

    summary = await _summarise(record)

    assert summary == f"Kira arrived at the gate.\n\n{NOTE}\n\nWhat's next? The keep."
    assert record.hook_dropped is False


async def test_the_prose_path_is_guarded_too(composing):
    composing["composed"] = "The party started at the gate.\n\nWhat’s next?"
    record = SummarisationRecord()

    summary = await _summarise(record, use_beats=False)

    assert composing["prose"] == [summary_writer._SUMMARISE_SYSTEM_PROMPT]
    assert summary == "The party started at the gate."
    assert record.used_beats is False
    assert record.hook_dropped is True


# ── 3. The prompt, on the wire ────────────────────────────────────────────────
#
# `_dispatch_prose` is real from here down: the system prompt asserted on is the
# one in the llama.cpp request body, which is the only place a wrong prompt
# would actually show.


def _capturing_post(bodies: list, content: str):
    async def _post(self, url, **kwargs):
        bodies.append(kwargs.get("json"))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                "usage": {"completion_tokens": 40},
            },
        )

    return _post


def _system_prompts(bodies: list) -> list[str]:
    return [
        body["messages"][0]["content"]
        for body in bodies
        if body and body.get("messages") and body["messages"][0]["role"] == "system"
    ]


def _asks_for_content(system_prompt: str) -> None:
    assert INSTRUCTION in system_prompt
    assert OLD_INSTRUCTION not in system_prompt.casefold()


@pytest.fixture
def on_the_wire(monkeypatch):
    install_fake_redis(monkeypatch)

    async def _extract(prompt, **kwargs):
        return [dict(BEAT)]

    monkeypatch.setattr(beat_service, "extract_beats", _extract)
    return []


async def test_the_compose_request_asks_for_a_closing_paragraph(on_the_wire):
    record = SummarisationRecord()
    with patch.object(
        httpx.AsyncClient,
        "post",
        _capturing_post(on_the_wire, "Kira arrived at the gate.\n\nWhat's next?"),
    ):
        summary = await summary_writer.summarise(
            TRANSCRIPT,
            "Campaign",
            None,
            _target(),
            identities=IDENTITIES,
            record=record,
        )

    systems = _system_prompts(on_the_wire)
    assert beat_service.COMPOSE_SYSTEM_PROMPT in systems
    _asks_for_content(beat_service.COMPOSE_SYSTEM_PROMPT)
    # And the model that ignores it anyway is caught on the way out.
    assert summary == "Kira arrived at the gate."
    assert record.hook_dropped is True


async def test_the_single_shot_prose_request_asks_for_a_closing_paragraph(
    on_the_wire,
):
    with patch.object(
        httpx.AsyncClient,
        "post",
        _capturing_post(on_the_wire, "The party started at the gate."),
    ):
        await summary_writer.summarise(
            TRANSCRIPT,
            "Campaign",
            None,
            _target(),
            identities=IDENTITIES,
            use_beats=False,
        )

    systems = _system_prompts(on_the_wire)
    assert systems == [summary_writer._SUMMARISE_SYSTEM_PROMPT]
    _asks_for_content(systems[0])


async def test_the_reduce_request_asks_for_a_closing_paragraph(on_the_wire):
    """The chunked prose path's last call is the reduce step, and it writes the
    summary the GM reads — so it carries the same instruction and the same guard."""
    # Two speakers alternating, so compaction cannot merge the lines away, and
    # long enough that the default window has to chunk it.
    lines = [
        f"[{i // 3600:02d}:{i // 60 % 60:02d}:{i % 60:02d}] "
        f"{'Kira' if i % 2 else 'GM'}: The party walks further down the long "
        f"corridor of the old keep, checking door number {i} as they go."
        for i in range(0, 3000, 2)
    ]
    record = SummarisationRecord()
    with patch.object(
        httpx.AsyncClient,
        "post",
        _capturing_post(on_the_wire, "The party searched the keep.\n\nWhat's next?"),
    ):
        summary = await summary_writer.summarise(
            "\n".join(lines),
            "Campaign",
            None,
            _target(context_tokens=32_768),
            identities=IDENTITIES,
            record=record,
            use_beats=False,
        )

    systems = _system_prompts(on_the_wire)
    assert summary_writer._WINDOW_SYSTEM_PROMPT in systems, "the path did not chunk"
    assert systems[-1] == summary_writer._REDUCE_SYSTEM_PROMPT
    _asks_for_content(systems[-1])
    assert summary == "The party searched the keep."
    assert record.hook_dropped is True


def test_no_prompt_asks_for_the_hook_by_name():
    """Belt to the wire tests' braces: every prompt that ends a summary."""
    for prompt in (
        beat_service.COMPOSE_SYSTEM_PROMPT,
        summary_writer._SUMMARISE_SYSTEM_PROMPT,
        summary_writer._REDUCE_SYSTEM_PROMPT,
    ):
        _asks_for_content(prompt)


# ── 4. The run, stored ────────────────────────────────────────────────────────


async def _session_row(db):
    suffix = uuid.uuid4()
    gm = User(
        oidc_sub=f"hook-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="GM",
        email=f"hook-{suffix}@test.example",
    )
    db.add(gm)
    await db.flush()
    campaign = Campaign(name=f"Hook Campaign {suffix}", owner_id=gm.id)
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


async def test_a_dropped_hook_reaches_the_run_and_the_response(db):
    session = await _session_row(db)

    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(hook_dropped=True),
        identities=[],
        model="gemma-4-26b",
    )

    run = await session_beat_service.latest_run(db, session.id)
    assert run.hook_dropped is True
    assert session_beat_service.to_response(run, transcript="").hook_dropped is True


async def test_a_run_with_no_empty_hook_stores_false(db):
    session = await _session_row(db)

    await _persist_summarisation_run(
        db, session, record=SummarisationRecord(), identities=[], model="m"
    )

    run = await session_beat_service.latest_run(db, session.id)
    assert run.hook_dropped is False
    assert session_beat_service.to_response(run, transcript="").hook_dropped is False


# ── 5. The migration (both columns, #595 and #588) ────────────────────────────


def _scripts():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend_root = Path(__file__).resolve().parent.parent
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    return ScriptDirectory.from_config(config)


def test_this_migration_is_on_the_one_chain():
    """It was the head; #424 chained ``9e0f1a2b3c4d`` onto it.

    So what this asserts is what stays true as migrations land: there is exactly
    one head, and this migration is still on the way to it. The current tip is
    pinned by ``tests/test_summary_recompose.py``.

    ``tests/test_content_pack_migration.py`` asserts the property that outlives
    any particular tip — that there is exactly one of it.
    """
    scripts = _scripts()
    heads = list(scripts.get_heads())
    assert len(heads) == 1, heads
    chain = {rev.revision for rev in scripts.iterate_revisions(heads[0], "base")}
    assert "8d9e0f1a2b3c" in chain
    assert scripts.get_revision("8d9e0f1a2b3c").down_revision == "7c8d9e0f1a2b"


def test_the_migration_adds_both_columns_as_raw_ddl():
    source = (
        Path(__file__).resolve().parent.parent
        / "alembic"
        / "versions"
        / "8d9e0f1a2b3c_summarisation_run_hook_and_collapse.py"
    ).read_text(encoding="utf-8")

    assert "ADD COLUMN hook_dropped BOOLEAN NOT NULL DEFAULT false" in source
    # Nullable with no default: an existing row is "not measured", not 0.
    assert 'ADD COLUMN beats_collapsed INTEGER")' in source
    assert "sa.Enum(" not in source
