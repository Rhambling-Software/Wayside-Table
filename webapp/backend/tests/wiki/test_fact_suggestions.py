"""Facts the session may have changed (#1280; D323 to D326).

The table is the discussions tests' (:mod:`tests.discussions.world`): Dana and
Joss are the GMs, Priya and Marcus play.

What is held here: the question asked of the model (prompt and schema, on the
request itself); that a suggestion is kept only with a quote found in the
transcript, and takes its speaker and second from the line that matched; the
drops and their counts; a re-run replacing pending ones only; the routes (GM
only, writing the fact as the GM's own, Undo); and that nothing is on a
player's read.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, select, update

from app.models.fact_suggestion import FactSuggestion
from app.models.lore_entry import LoreEntry, LoreSessionAppearance, LoreType
from app.models.lore_entry_version import LoreEntryVersion
from app.models.session import Session, SessionStatus
from app.models.session_beat import SummarisationRun
from app.models.transcript_segment import TranscriptSegment
from app.providers.llm import LLMConfig
from app.services import (
    attention_service,
    fact_suggestions,
    llm_service,
    member_erasure,
    settings_service,
)

CFG = LLMConfig(
    endpoint_url="http://llm.invalid/v1", api_key="", model="m", context_tokens=8192
)

#: (speaker, second, text). Only the middle two mention Captain Harrow, so the
#: excerpt is lines 0 to 3; the dragon line (5) is outside it.
LINES = [
    ("Ossian", 0.0, "We reached the dock at dawn."),
    ("Wren", 12.5, "Captain Harrow was waiting there."),
    ("Dana", 20.0, "The tide took him last night. Captain Harrow is dead."),
    ("Ossian", 31.0, "We should tell the harbour."),
    ("Wren", 40.0, "We rested."),
    ("Dana", 50.0, "The dragon sleeps under the hill."),
    ("Ossian", 60.0, "Fine."),
    ("Wren", 70.0, "Captain Harrow swore to the Tidewatch before the end."),
    ("Dana", 80.0, "Some say Captain Harrow is missing, and no one knows where."),
]


def _base(world) -> str:
    return f"/api/campaigns/{world.campaign.id}"


def _url(world, suggestion=None, action=None) -> str:
    url = f"{_base(world)}/wiki/fact-suggestions"
    if suggestion is not None:
        url += f"/{suggestion}"
    if action:
        url += f"/{action}"
    return url


class Model:
    """The LLM, mocked at the request: records every call's prompt and
    keyword arguments and answers with ``reply``."""

    def __init__(self):
        self.calls: list[dict] = []
        self.reply: dict | str = {"changes": []}
        self.fail = False

    async def __call__(self, prompt, target, **kwargs):
        self.calls.append({"prompt": prompt, "target": target, **kwargs})
        if self.fail:
            raise RuntimeError("the model is down")
        return self.reply if isinstance(self.reply, str) else json.dumps(self.reply)


@pytest.fixture
def model(monkeypatch):
    fake = Model()

    async def _require(db, campaign_id=None):
        return CFG

    monkeypatch.setattr(settings_service, "require_llm_config", _require)
    monkeypatch.setattr(llm_service, "generate_structured_text", fake)
    return fake


def _change(fact="Status", value="Dead", quote="Harrow is dead", at=999.0):
    return {"fact": fact, "value": value, "quote": quote, "at_seconds": at}


async def _transcribe(db, session, lines=LINES) -> None:
    session.transcript = "\n".join(t for _s, _a, t in lines)
    for seq, (speaker, at, text) in enumerate(lines):
        db.add(
            TranscriptSegment(
                session_id=session.id,
                seq=seq,
                track_owner_id=f"d{seq}",
                speaker_label=speaker,
                start_seconds=at,
                end_seconds=at + 3,
                text=text,
            )
        )
    await db.flush()


async def _page(db, world, session, title="Captain Harrow", entry_type="npc", **kw):
    entry = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType(entry_type),
        title=title,
        body="A harbour captain.",
        **kw,
    )
    db.add(entry)
    await db.flush()
    db.add(LoreSessionAppearance(lore_entry_id=entry.id, session_id=session.id))
    await db.flush()
    return entry


def _row(label="Status", value="Alive", audience=None):
    return {
        "id": str(uuid.uuid4()),
        "label": label,
        "value": value,
        "audience": audience or {"kind": "gm"},
    }


async def _setup(db, world, **page_kw):
    session = world.played
    await _transcribe(db, session)
    run = SummarisationRun(session_id=session.id)
    db.add(run)
    fields = page_kw.pop("sidebar_fields", [_row()] if not page_kw else None)
    page = await _page(db, world, session, sidebar_fields=fields, **page_kw)
    await db.flush()
    return session, page, run


async def _pending(db, session=None):
    rows = (
        (
            await db.execute(
                select(FactSuggestion)
                .where(FactSuggestion.status == "pending")
                .order_by(FactSuggestion.label)
            )
        )
        .scalars()
        .all()
    )
    return [r for r in rows if session is None or r.session_id == session.id]


# ── The question ─────────────────────────────────────────────────────────────


async def test_the_request_carries_the_prompt_and_the_schema(db, world, model):
    session, page, _run = await _setup(db, world)
    await fact_suggestions.suggest_for_session(db, session.id)

    assert len(model.calls) == 1
    call = model.calls[0]
    assert call["target"] is CFG
    assert call["system_prompt"] == fact_suggestions.SYSTEM_PROMPT
    prompt = call["prompt"]
    assert "Page: Captain Harrow" in prompt and "Type: NPC" in prompt
    assert "- Status (one of Alive, Dead, Missing, Unknown): Alive" in prompt
    assert "- Allegiances: (empty)" in prompt
    assert "[0:00:12] Wren: Captain Harrow was waiting there." in prompt
    assert (
        "[0:00:20] Dana: The tide took him last night. Captain Harrow is dead."
        in prompt
    )
    # One line either side of a mention; nothing beyond that.
    assert "We reached the dock" in prompt and "We should tell the harbour" in prompt
    assert "dragon" not in prompt
    assert "Return an empty list unless" in prompt
    schema = call["json_schema"]
    item = schema["properties"]["changes"]["items"]
    assert item["properties"]["fact"] == {
        "type": "string",
        "enum": ["Status", "Allegiances"],
    }
    assert item["required"] == ["fact", "value", "quote", "at_seconds"]
    assert schema["required"] == ["changes"]


async def test_a_status_only_type_constrains_the_value_to_the_four(db, world, model):
    schema = fact_suggestions.build_schema("creature")
    value = schema["properties"]["changes"]["items"]["properties"]["value"]
    assert value["enum"] == ["Alive", "Dead", "Missing", "Unknown"]
    ruler = fact_suggestions.build_schema("settlement")
    assert ruler["properties"]["changes"]["items"]["properties"]["fact"]["enum"] == [
        "Ruler"
    ]


async def test_the_allowed_facts_are_d323s():
    allowed = fact_suggestions.ALLOWED_FACTS
    assert allowed["npc"] == ("Status", "Allegiances")
    for kind in ("player_character", "creature", "deity"):
        assert allowed[kind] == ("Status",)
    assert allowed["settlement"] == allowed["country"] == ("Ruler",)
    assert allowed["organization"] == ("Leader",)
    assert allowed["business"] == ("Owner",)
    assert "artifact" not in allowed and "quest" not in allowed


async def test_a_page_not_mentioned_costs_no_call(db, world, model):
    session, _page_, run = await _setup(db, world)
    await _page(db, world, session, title="Mother Quill")
    counts = await fact_suggestions.suggest_for_session(db, session.id)
    assert len(model.calls) == 1  # Captain Harrow's only
    assert counts["pages_asked"] == 1


async def test_a_type_with_no_allowed_fact_is_not_asked(db, world, model):
    session, *_ = await _setup(db, world)
    await _page(db, world, session, title="Harrow's Ring", entry_type="artifact")
    await fact_suggestions.suggest_for_session(db, session.id)
    assert len(model.calls) == 1


async def test_an_alias_is_a_mention(db, world, model):
    from app.models.lore_entry import LoreEntryAlias

    session = world.played
    await _transcribe(db, session, [("Dana", 5.0, "Old Sourpuss left town.")])
    page = await _page(db, world, session, title="Captain Harrow")
    db.add(LoreEntryAlias(lore_entry_id=page.id, alias="Old Sourpuss"))
    await db.flush()
    await fact_suggestions.suggest_for_session(db, session.id)
    assert len(model.calls) == 1
    assert "Also called: Old Sourpuss" in model.calls[0]["prompt"]


# ── Keeping and dropping ─────────────────────────────────────────────────────


async def test_a_quote_in_the_transcript_is_kept_with_the_lines_speaker_and_time(
    db, world, model
):
    session, page, run = await _setup(db, world)
    model.reply = {"changes": [_change(value="dead", quote="  “Harrow is dead.” ")]}
    counts = await fact_suggestions.suggest_for_session(db, session.id)

    (s,) = await _pending(db, session)
    assert (s.label, s.value, s.old_value) == ("Status", "Dead", "Alive")
    # The model said 999 seconds; the line says 20, and Dana said it.
    assert (s.speaker, s.at_seconds) == ("Dana", 20.0)
    assert s.lore_entry_id == page.id and s.campaign_id == world.campaign.id
    assert counts == {
        "pages_asked": 1,
        "suggested": 1,
        "dropped_no_quote": 0,
        "dropped_unsupported": 0,
        "dropped_same": 0,
        "failed_calls": 0,
        "skipped_cap": 0,
    }
    await db.refresh(run)
    assert run.fact_suggestions == counts


async def test_a_quote_across_two_adjacent_lines_takes_the_first_ones(db, world, model):
    session, *_ = await _setup(db, world)
    model.reply = {
        "changes": [_change(quote="was waiting there. The tide took him last night")]
    }
    await fact_suggestions.suggest_for_session(db, session.id)
    (s,) = await _pending(db, session)
    assert (s.speaker, s.at_seconds) == ("Wren", 12.5)
    assert s.segment_seqs == [1, 2]


async def test_a_quote_not_in_the_excerpt_is_dropped_and_counted(db, world, model):
    session, _p, run = await _setup(db, world)
    # Said in the session, but not in the lines about this page.
    model.reply = {"changes": [_change(quote="The dragon sleeps under the hill")]}
    counts = await fact_suggestions.suggest_for_session(db, session.id)
    assert await _pending(db, session) == []
    assert counts["dropped_no_quote"] == 1 and counts["suggested"] == 0
    await db.refresh(run)
    assert run.fact_suggestions["dropped_no_quote"] == 1


async def test_a_quote_that_only_mentions_the_page_is_dropped_and_counted(
    db, world, model
):
    """The dev rehearsal's case: the words are in the transcript, but they don't
    say the change. Kept only when the quote names the new value and holds a
    word for the fact (or, for Status, for that status)."""
    session, _p, run = await _setup(db, world)
    model.reply = {
        "changes": [
            _change(value="Missing", quote="Captain Harrow was waiting there"),
            _change(
                fact="Allegiances",
                value="The Harbour",
                quote="We should tell the harbour",
            ),
        ]
    }
    counts = await fact_suggestions.suggest_for_session(db, session.id)
    assert await _pending(db, session) == []
    assert counts["dropped_unsupported"] == 2 and counts["suggested"] == 0
    await db.refresh(run)
    assert run.fact_suggestions["dropped_unsupported"] == 2


def test_supports_reads_the_quote_for_the_value_and_a_word_for_the_fact():
    s = fact_suggestions.supports
    # The four the dev rehearsal of 4.7.0-rc2 offered.
    assert s("Owner", "Orla Brennock", "Orla Brennock is behind it")
    assert not s(
        "Ruler", "Tamsin Reed", "Tamsin Reed doesn't so much greet you as size you up"
    )
    assert not s(
        "Leader", "Petronella Vay", "Petronella Vay, Kettlebridge Assay Office"
    )
    assert not s(
        "Leader",
        "Jory Callander",
        "Jory Callander doesn't anchor anywhere he hasn't paid to be safe.",
    )
    # Saying it outright.
    assert s("Ruler", "Tamsin Reed", "Tamsin Reed rules Sallow Reach now")
    assert s("Leader", "Jory Callander", "Jory Callander leads the Gull's Wake")
    assert s("Status", "Dead", "They buried Harrow at dawn")
    assert s("Status", "Missing", "Nobody has seen her; she vanished")
    # A word for the fact but not the value, or the value with no such word.
    assert not s("Owner", "Orla Brennock", "Someone else owns it")
    assert not s("Status", "Dead", "Harrow is missing")


async def test_a_value_the_page_already_holds_is_dropped(db, world, model):
    session, *_ = await _setup(db, world, sidebar_fields=[_row("Status", "DEAD")])
    model.reply = {"changes": [_change(value="Dead", quote="Harrow is dead")]}
    counts = await fact_suggestions.suggest_for_session(db, session.id)
    assert await _pending(db, session) == []
    assert counts["dropped_same"] == 1


async def test_a_fact_the_type_does_not_have_is_dropped(db, world, model):
    session, *_ = await _setup(db, world)
    model.reply = {"changes": [_change(fact="Ruler", value="Harrow")]}
    counts = await fact_suggestions.suggest_for_session(db, session.id)
    assert await _pending(db, session) == []
    assert counts["suggested"] == 0


async def test_a_status_outside_the_four_is_dropped(db, world, model):
    session, *_ = await _setup(db, world)
    model.reply = {"changes": [_change(value="Undead")]}
    counts = await fact_suggestions.suggest_for_session(db, session.id)
    assert await _pending(db, session) == []
    assert counts["suggested"] == 0


async def test_one_change_per_fact_the_first_wins(db, world, model):
    session, *_ = await _setup(db, world)
    model.reply = {
        "changes": [
            _change(value="Dead"),
            _change(value="Missing", quote="Captain Harrow was waiting there"),
            _change(
                fact="Allegiances",
                value="The Tidewatch",
                quote="Harrow swore to the Tidewatch",
            ),
        ]
    }
    counts = await fact_suggestions.suggest_for_session(db, session.id)
    rows = await _pending(db, session)
    assert [(r.label, r.value) for r in rows] == [
        ("Allegiances", "The Tidewatch"),
        ("Status", "Dead"),
    ]
    assert counts["suggested"] == 2


async def test_a_page_with_no_value_has_no_old_value(db, world, model):
    session = world.played
    await _transcribe(db, session)
    await _page(db, world, session, sidebar_fields=[])
    model.reply = {
        "changes": [
            _change(
                fact="Allegiances",
                value="The Tidewatch",
                quote="Harrow swore to the Tidewatch",
            )
        ]
    }
    await fact_suggestions.suggest_for_session(db, session.id)
    (s,) = await _pending(db, session)
    assert s.old_value is None


async def test_the_answer_is_read_through_the_tolerant_parser(db, world, model):
    session, *_ = await _setup(db, world)
    model.reply = "Here you go:\n" + json.dumps({"changes": [_change()]})
    await fact_suggestions.suggest_for_session(db, session.id)
    assert len(await _pending(db, session)) == 1


async def test_a_failed_call_is_counted_and_keeps_the_pages_earlier_ones(
    db, world, model
):
    session, page, run = await _setup(db, world)
    model.reply = {"changes": [_change()]}
    await fact_suggestions.suggest_for_session(db, session.id)
    model.fail = True
    counts = await fact_suggestions.suggest_for_session(db, session.id)
    assert counts["failed_calls"] == 1
    assert len(await _pending(db, session)) == 1


async def _erase(db, session, speaker) -> None:
    """What an erasure does to a member's lines, from another connection."""
    await db.execute(
        update(TranscriptSegment)
        .where(
            TranscriptSegment.session_id == session.id,
            TranscriptSegment.speaker_label == speaker,
        )
        .values(text="[removed]", speaker_label="Removed")
        .execution_options(synchronize_session=False)
    )


async def test_words_erased_while_the_model_writes_are_not_stored(
    db, world, model, monkeypatch
):
    """The erasure ends while this run waits for its lock, after the model has
    answered from the old lines (#1690)."""
    session, *_ = await _setup(db, world)
    model.reply = {"changes": [_change()]}
    locked = []

    async def _lock(_db, campaign_id):
        assert len(model.calls) == 1
        locked.append(campaign_id)
        await _erase(db, session, "Dana")

    monkeypatch.setattr(member_erasure, "lock", _lock)
    counts = await fact_suggestions.suggest_for_session(db, session.id)
    assert locked == [session.campaign_id]
    assert await _pending(db, session) == []
    assert counts["suggested"] == 0 and counts["dropped_no_quote"] == 1


async def test_a_line_deleted_while_the_model_writes_is_not_quoted(
    db, world, model, monkeypatch
):
    session, *_ = await _setup(db, world)

    async def _answer(prompt, target, **kwargs):
        await db.execute(
            delete(TranscriptSegment)
            .where(
                TranscriptSegment.session_id == session.id,
                TranscriptSegment.speaker_label == "Dana",
            )
            .execution_options(synchronize_session=False)
        )
        return json.dumps({"changes": [_change()]})

    monkeypatch.setattr(llm_service, "generate_structured_text", _answer)
    counts = await fact_suggestions.suggest_for_session(db, session.id)
    assert await _pending(db, session) == []
    assert counts["dropped_no_quote"] == 1


async def test_a_speaker_renamed_while_the_model_writes_is_named_as_now(
    db, world, model, monkeypatch
):
    session, *_ = await _setup(db, world)

    async def _answer(prompt, target, **kwargs):
        await db.execute(
            update(TranscriptSegment)
            .where(TranscriptSegment.speaker_label == "Dana")
            .values(speaker_label="Joss")
            .execution_options(synchronize_session=False)
        )
        return json.dumps({"changes": [_change()]})

    monkeypatch.setattr(llm_service, "generate_structured_text", _answer)
    await fact_suggestions.suggest_for_session(db, session.id)
    (s,) = await _pending(db, session)
    assert s.speaker == "Joss"


async def test_the_next_page_is_asked_about_from_the_lines_as_they_are_now(
    db, world, model, monkeypatch
):
    session, *_ = await _setup(db, world)
    await _page(db, world, session, title="The Tidewatch", entry_type="organization")
    prompts = []

    async def _answer(prompt, target, **kwargs):
        prompts.append(prompt)
        if len(prompts) == 1:
            await _erase(db, session, "Wren")
        return json.dumps({"changes": []})

    # Both pages are named in a line Wren says; Dana's line names both too.
    line = await db.scalar(select(TranscriptSegment).where(TranscriptSegment.seq == 8))
    line.text = "Captain Harrow left the Tidewatch, some say."
    await db.flush()
    monkeypatch.setattr(llm_service, "generate_structured_text", _answer)
    await fact_suggestions.suggest_for_session(db, session.id)
    assert len(prompts) == 2
    assert "swore to the Tidewatch" in prompts[0]
    assert "swore to the Tidewatch" not in prompts[1]


async def test_a_transcript_binned_while_the_model_writes_ends_the_run(
    db, world, model, monkeypatch
):
    session, *_ = await _setup(db, world)
    await _page(db, world, session, title="The Tidewatch", entry_type="organization")
    calls = []

    async def _answer(prompt, target, **kwargs):
        calls.append(prompt)
        await db.execute(
            update(Session)
            .where(Session.id == session.id)
            .values(transcript_trashed_at=datetime.now(timezone.utc))
            .execution_options(synchronize_session=False)
        )
        return json.dumps({"changes": [_change()]})

    monkeypatch.setattr(llm_service, "generate_structured_text", _answer)
    await fact_suggestions.suggest_for_session(db, session.id)
    assert len(calls) == 1
    assert await _pending(db, session) == []


async def test_a_rerun_replaces_pending_and_never_a_decided_one(db, world, model):
    session, page, run = await _setup(db, world)
    model.reply = {"changes": [_change(value="Dead")]}
    await fact_suggestions.suggest_for_session(db, session.id)
    (first,) = await _pending(db, session)
    first.status = "rejected"
    await db.flush()
    said = "Harrow is missing, and no one knows where"
    model.reply = {"changes": [_change(value="Missing", quote=said)]}
    await fact_suggestions.suggest_for_session(db, session.id)
    model.reply = {"changes": [_change(value="Unknown", quote=said)]}
    await fact_suggestions.suggest_for_session(db, session.id)

    every = (await db.execute(select(FactSuggestion))).scalars().all()
    assert sorted((r.status, r.value) for r in every) == [
        ("pending", "Unknown"),
        ("rejected", "Dead"),
    ]


async def test_one_the_gm_refused_is_not_offered_again(db, world, model):
    session, page, run = await _setup(db, world)
    model.reply = {"changes": [_change(value="Dead")]}
    await fact_suggestions.suggest_for_session(db, session.id)
    (first,) = await _pending(db, session)
    first.status = "rejected"
    await db.flush()
    model.reply = {"changes": [_change(value="dead")]}
    counts = await fact_suggestions.suggest_for_session(db, session.id)

    assert await _pending(db, session) == []
    assert counts["suggested"] == 0
    same = fact_suggestions._same_fact
    assert same("Last  seen", "At sea") == same("last seen ", "at  Sea")
    assert same("Last seen", "At sea") != same("Last seen", "At home")


async def test_it_skips_quietly_without_an_llm(db, world, monkeypatch):
    session, _p, run = await _setup(db, world)

    async def _none(db, campaign_id=None):
        raise settings_service.LlmNotConfiguredError("none")

    monkeypatch.setattr(settings_service, "require_llm_config", _none)
    assert await fact_suggestions.suggest_for_session(db, session.id) is None
    await db.refresh(run)
    assert run.fact_suggestions is None


async def test_it_skips_a_session_with_no_transcript_lines(db, world, model):
    session = world.played
    await _page(db, world, session)
    assert await fact_suggestions.suggest_for_session(db, session.id) is None
    assert model.calls == []


async def test_it_skips_a_transcript_in_the_bin(db, world, model):
    from datetime import datetime, timezone

    session, *_ = await _setup(db, world)
    session.transcript_trashed_at = datetime.now(timezone.utc)
    await db.flush()
    assert await fact_suggestions.suggest_for_session(db, session.id) is None
    assert model.calls == []


async def test_a_deleted_page_and_a_bot_proposal_are_not_asked(db, world, model):
    from datetime import datetime, timezone

    session, *_ = await _setup(db, world)
    await _page(
        db, world, session, title="Harrow Jr", deleted_at=datetime.now(timezone.utc)
    )
    await _page(db, world, session, title="Harrow Sr", proposed_by_bot=True)
    await fact_suggestions.suggest_for_session(db, session.id)
    assert len(model.calls) == 1


async def test_the_task_never_raises(monkeypatch):
    from app.tasks import fact_tasks

    async def _boom(session_id):
        raise RuntimeError("broker down")

    monkeypatch.setattr(fact_tasks, "_suggest", _boom)
    assert fact_tasks.suggest_fact_changes(str(uuid.uuid4())) == {"status": "failed"}


# ── The routes ───────────────────────────────────────────────────────────────


async def _one(db, world, model, **change):
    session, page, run = await _setup(db, world)
    model.reply = {"changes": [_change(**change)]}
    await fact_suggestions.suggest_for_session(db, session.id)
    (s,) = await _pending(db, session)
    return session, page, s


async def test_the_list(db, api, world, model):
    session, page, s = await _one(db, world, model)
    r = await api("dana", "GET", _url(world))
    assert r.status_code == 200, r.text
    body = r.json()
    print("GET fact-suggestions ->", json.dumps(body, indent=2))
    (item,) = body["suggestions"]
    assert item == {
        "id": str(s.id),
        "label": "Status",
        "old_value": "Alive",
        "value": "Dead",
        "quote": "Harrow is dead",
        "speaker": "Dana",
        "at_seconds": 20.0,
        "status": "pending",
        "entry": {
            "id": str(page.id),
            "title": "Captain Harrow",
            "entry_type": "npc",
            "type_label": "NPC",
        },
        "session": {
            "id": str(session.id),
            "number": session.number,
            "title": session.title,
        },
        "written": True,
    }


async def test_the_list_is_newest_session_first_then_title(db, api, world, model):
    session, *_ = await _setup(db, world)
    older = world.upcoming
    await _transcribe(db, older, [("Dana", 1.0, "Bastian rules Kettlebridge.")])
    await _page(db, world, older, title="Kettlebridge", entry_type="settlement")
    model.reply = {"changes": [_change()]}
    await fact_suggestions.suggest_for_session(db, session.id)
    model.reply = {
        "changes": [_change(fact="Ruler", value="Bastian", quote="Bastian rules")]
    }
    await fact_suggestions.suggest_for_session(db, older.id)
    r = await api("dana", "GET", _url(world))
    got = [
        (i["session"]["number"], i["entry"]["title"]) for i in r.json()["suggestions"]
    ]
    assert got == sorted(got, key=lambda g: -g[0]) and len(got) == 2
    assert world.played.number != older.number


async def test_a_decided_one_is_not_listed(db, api, world, model):
    _s, _p, s = await _one(db, world, model)
    await api("dana", "POST", _url(world, s.id, "dismiss"))
    r = await api("dana", "GET", _url(world))
    assert r.json() == {"suggestions": []}


async def test_use_it_updates_the_row_and_keeps_its_audience(db, api, world, model):
    _s, page, s = await _one(db, world, model)
    before = (
        (
            await db.execute(
                select(LoreEntryVersion).where(
                    LoreEntryVersion.lore_entry_id == page.id
                )
            )
        )
        .scalars()
        .all()
    )
    r = await api("dana", "POST", _url(world, s.id, "use"), json={})
    assert r.status_code == 200, r.text
    body = r.json()
    print("POST use ->", json.dumps(body, indent=2))
    assert body["suggestion"]["status"] == "used"
    (row,) = body["sidebar_fields"]
    assert (row["label"], row["value"]) == ("Status", "Dead")
    assert body["version_id"]
    await db.refresh(page)
    assert page.sidebar_fields[0]["audience"] == {"kind": "gm"}
    assert str(page.version_id) == body["version_id"]
    # Through the ordinary update: the page as it was is in its history.
    after = (
        (
            await db.execute(
                select(LoreEntryVersion).where(
                    LoreEntryVersion.lore_entry_id == page.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(after) == len(before) + 1
    assert any(
        v.sidebar_fields and v.sidebar_fields[0]["value"] == "Alive" for v in after
    )
    row = await db.get(FactSuggestion, s.id)
    assert row.used_value == "Dead" and row.decided_by_id == world.id("dana")
    assert row.previous_row["value"] == "Alive"


async def test_use_it_appends_a_table_row_when_there_is_none(db, api, world, model):
    session = world.played
    await _transcribe(db, session)
    page = await _page(db, world, session, sidebar_fields=[_row("Origin", "Tidewatch")])
    model.reply = {
        "changes": [
            _change(
                fact="Allegiances",
                value="The Tidewatch",
                quote="Harrow swore to the Tidewatch",
            )
        ]
    }
    await fact_suggestions.suggest_for_session(db, session.id)
    (s,) = await _pending(db, session)
    assert s.old_value is None
    r = await api("dana", "POST", _url(world, s.id, "use"))
    assert r.status_code == 200, r.text
    await db.refresh(page)
    added = page.sidebar_fields[-1]
    assert (added["label"], added["value"], added["audience"]) == (
        "Allegiances",
        "The Tidewatch",
        {"kind": "table"},
    )
    assert added["id"] and len(page.sidebar_fields) == 2
    row = await db.get(FactSuggestion, s.id)
    assert row.previous_row is None


async def test_change_it_writes_the_gms_value_and_says_changed(db, api, world, model):
    _s, page, s = await _one(db, world, model)
    r = await api("dana", "POST", _url(world, s.id, "use"), json={"value": "missing"})
    assert r.status_code == 200, r.text
    assert r.json()["suggestion"]["status"] == "changed"
    await db.refresh(page)
    assert page.sidebar_fields[0]["value"] == "Missing"


async def test_change_it_holds_the_values_limits(db, api, world, model):
    _s, page, s = await _one(db, world, model)
    for bad, detail in (
        ("Undead", fact_suggestions.VALUE_NOT_A_STATUS),
        ("   ", fact_suggestions.VALUE_MISSING),
        ("x" * 301, fact_suggestions.VALUE_TOO_LONG),
    ):
        r = await api("dana", "POST", _url(world, s.id, "use"), json={"value": bad})
        assert r.status_code == 422 and r.json() == {"detail": detail}
    await db.refresh(page)
    assert page.sidebar_fields[0]["value"] == "Alive"


async def test_it_cannot_be_used_twice(db, api, world, model):
    _s, _p, s = await _one(db, world, model)
    assert (await api("dana", "POST", _url(world, s.id, "use"))).status_code == 200
    r = await api("dana", "POST", _url(world, s.id, "use"))
    assert r.status_code == 409
    assert r.json() == {"detail": fact_suggestions.ALREADY_DECIDED}


async def test_undo_restores_the_row_and_the_suggestion_waits_again(
    db, api, world, model
):
    _s, page, s = await _one(db, world, model)
    await api("dana", "POST", _url(world, s.id, "use"))
    r = await api("dana", "POST", _url(world, s.id, "undo"))
    assert r.status_code == 200, r.text
    body = r.json()
    print("POST undo ->", json.dumps(body, indent=2))
    assert body["suggestion"]["status"] == "pending"
    assert body["sidebar_fields"][0]["value"] == "Alive"
    row = await db.get(FactSuggestion, s.id)
    assert row.status == "pending" and row.used_value is None
    await db.refresh(page)
    assert page.sidebar_fields[0]["value"] == "Alive"
    assert page.sidebar_fields[0]["audience"] == {"kind": "gm"}


async def test_undo_removes_a_row_the_use_added(db, api, world, model):
    session = world.played
    await _transcribe(db, session)
    page = await _page(db, world, session, sidebar_fields=[])
    model.reply = {
        "changes": [
            _change(
                fact="Allegiances",
                value="The Tidewatch",
                quote="Harrow swore to the Tidewatch",
            )
        ]
    }
    await fact_suggestions.suggest_for_session(db, session.id)
    (s,) = await _pending(db, session)
    await api("dana", "POST", _url(world, s.id, "use"))
    r = await api("dana", "POST", _url(world, s.id, "undo"))
    assert r.status_code == 200, r.text
    assert r.json()["sidebar_fields"] == []
    await db.refresh(page)
    assert page.sidebar_fields == []


async def test_undo_is_refused_after_the_fact_was_edited(db, api, world, model):
    _s, page, s = await _one(db, world, model)
    await api("dana", "POST", _url(world, s.id, "use"))
    await db.refresh(page)
    page.sidebar_fields = [{**page.sidebar_fields[0], "value": "Risen"}]
    await db.flush()
    r = await api("dana", "POST", _url(world, s.id, "undo"))
    assert r.status_code == 409
    assert r.json() == {"detail": fact_suggestions.EDITED_SINCE}
    assert (await db.get(FactSuggestion, s.id)).status == "used"
    await db.refresh(page)
    assert page.sidebar_fields[0]["value"] == "Risen"


async def test_undo_of_a_pending_one_is_refused(db, api, world, model):
    _s, _p, s = await _one(db, world, model)
    r = await api("dana", "POST", _url(world, s.id, "undo"))
    assert r.status_code == 409
    assert r.json() == {"detail": fact_suggestions.NOT_USED}


async def test_not_this_one(db, api, world, model):
    _s, page, s = await _one(db, world, model)
    r = await api("dana", "POST", _url(world, s.id, "dismiss"))
    assert r.status_code == 200, r.text
    body = r.json()
    print("POST dismiss ->", json.dumps(body, indent=2))
    assert body["suggestion"]["status"] == "rejected"
    await db.refresh(page)
    assert page.sidebar_fields[0]["value"] == "Alive"
    again = await api("dana", "POST", _url(world, s.id, "dismiss"))
    assert again.status_code == 409


async def test_another_campaigns_suggestion_is_not_found(db, api, world, model):
    _s, _p, s = await _one(db, world, model)
    url = f"/api/campaigns/{world.other_campaign.id}/wiki/fact-suggestions/{s.id}/use"
    r = await api("kit", "POST", url)
    assert r.status_code == 404
    assert r.json() == {"detail": fact_suggestions.NO_SUCH}


async def test_every_route_is_the_gms(db, api, world, model):
    _s, _p, s = await _one(db, world, model)
    calls = [
        ("GET", _url(world)),
        ("POST", _url(world, s.id, "use")),
        ("POST", _url(world, s.id, "undo")),
        ("POST", _url(world, s.id, "dismiss")),
    ]
    for who in ("priya", "marcus", "ade"):
        for method, url in calls:
            r = await api(who, method, url)
            assert r.status_code == 403, (who, method, url, r.text)
    for method, url in calls:
        assert (await api("kit", method, url)).status_code in (401, 403, 404)
    assert (await db.get(FactSuggestion, s.id)).status == "pending"


async def test_the_article_read_carries_the_pages_pending_ones_for_a_gm_only(
    db, api, world, model
):
    _s, page, s = await _one(db, world, model)
    page.audience_kind = "table"
    await db.flush()
    r = await api("dana", "GET", f"{_base(world)}/lore/{page.id}")
    assert r.status_code == 200, r.text
    got = r.json()["entry"]["fact_suggestions"]
    print("GET article fact_suggestions ->", json.dumps(got, indent=2))
    (item,) = got
    assert item["id"] == str(s.id) and item["value"] == "Dead"
    assert "entry" not in item and item["session"]["id"] == str(s.session_id)
    assert item["written"] is True
    for who in ("priya", "marcus"):
        r = await api(who, "GET", f"{_base(world)}/lore/{page.id}")
        assert r.status_code == 200, r.text
        assert not r.json()["entry"].get("fact_suggestions")
        assert "Dead" not in r.text and "Harrow is dead" not in r.text
    await api("dana", "POST", _url(world, s.id, "dismiss"))
    r = await api("dana", "GET", f"{_base(world)}/lore/{page.id}")
    assert r.json()["entry"]["fact_suggestions"] == []


async def test_a_list_read_and_a_player_session_read_have_none(db, api, world, model):
    session, page, s = await _one(db, world, model)
    page.audience_kind = "table"
    await db.flush()
    r = await api("priya", "GET", f"{_base(world)}/lore")
    assert r.status_code == 200
    assert (
        "fact_suggestions" not in r.text
        or '"fact_suggestions":null' in r.text.replace(" ", "")
    )
    assert "Harrow is dead" not in r.text
    r = await api("priya", "GET", f"/api/sessions/{session.id}")
    assert r.status_code == 200, r.text
    assert not r.json().get("fact_suggestions_waiting")


async def test_the_session_line_counts_the_waiting_ones(db, api, world, model):
    session, _p, s = await _one(db, world, model)
    r = await api("dana", "GET", f"/api/sessions/{session.id}")
    assert r.status_code == 200, r.text
    assert r.json()["fact_suggestions_waiting"] == 1
    await api("dana", "POST", _url(world, s.id, "dismiss"))
    r = await api("dana", "GET", f"/api/sessions/{session.id}")
    assert r.json()["fact_suggestions_waiting"] == 0


async def test_attention_counts_the_waiting_ones_in_the_wiki_row(db, world, model):
    # The world has one bot proposal waiting already.
    before = await attention_service.get_attention_items(db, world.id("dana"))
    (base,) = [i for i in before if i.kind == "wiki_suggestions"]
    await _one(db, world, model)
    items = await attention_service.get_attention_items(db, world.id("dana"))
    (row,) = [i for i in items if i.kind == "wiki_suggestions"]
    assert row.count == base.count + 1 and row.campaign_id == world.campaign.id
    # Not a player's.
    items = await attention_service.get_attention_items(db, world.id("priya"))
    assert not [i for i in items if i.kind == "wiki_suggestions"]


# ── The backfill ─────────────────────────────────────────────────────────────


async def test_the_backfill_goes_newest_first_and_skips_what_is_done(db, world, model):
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    old, new = world.played, world.upcoming
    old.started_at = now - timedelta(days=14)
    new.started_at = now - timedelta(days=7)
    for s in (old, new):
        s.status = SessionStatus.completed
        await _transcribe(db, s, [("Dana", 1.0, f"Captain Harrow, {s.id}.")])
        db.add(SummarisationRun(session_id=s.id))
    await _page(db, world, old)
    await db.flush()
    # A session with a transcript and no run is found too.
    first = await fact_suggestions.sessions_to_backfill(db)
    assert first[:2] == [new.id, old.id]

    done_run = await db.scalar(
        select(SummarisationRun).where(SummarisationRun.session_id == new.id)
    )
    done_run.fact_suggestions = {"pages_asked": 0}
    await db.flush()
    again = await fact_suggestions.sessions_to_backfill(db)
    assert new.id not in again and old.id in again
    assert await fact_suggestions.sessions_to_backfill(db, uuid.uuid4()) == []


async def test_the_backfill_leaves_a_binned_transcript_alone(db, world, model):
    """A transcript in the bin (#680) is never handed to a model, so the
    backfill doesn't pick its session; a restore brings it back."""
    from datetime import datetime, timezone

    s = world.played
    s.status = SessionStatus.completed
    await _transcribe(db, s, [("Dana", 1.0, "Captain Harrow is dead.")])
    db.add(SummarisationRun(session_id=s.id))
    await db.flush()
    assert s.id in await fact_suggestions.sessions_to_backfill(db)

    s.transcript_trashed_at = datetime.now(timezone.utc)
    await db.flush()
    assert s.id not in await fact_suggestions.sessions_to_backfill(db)

    s.transcript_trashed_at = None
    await db.flush()
    assert s.id in await fact_suggestions.sessions_to_backfill(db)


async def test_the_backfill_asks_one_session_at_a_time_and_is_repeatable(
    db, world, model, monkeypatch
):
    from contextlib import asynccontextmanager

    from app.tasks import fact_tasks

    session, _p, run = await _setup(db, world)
    model.reply = {"changes": [_change()]}

    @asynccontextmanager
    async def _task_session():
        yield db

    monkeypatch.setattr(fact_tasks, "task_session", _task_session)
    first = await fact_tasks._backfill(None)
    assert first["done"] == 1 and first["failed"] == 0
    assert len(model.calls) == 1
    second = await fact_tasks._backfill(None)
    assert second["sessions"] == 0 and len(model.calls) == 1


# ── Pages the transcript names (#1342) ───────────────────────────────────────


async def _unlinked(db, world, title, entry_type="npc", campaign=None, **kw):
    """A page of the campaign that the session does not link."""
    entry = LoreEntry(
        campaign_id=(campaign or world.campaign).id,
        entry_type=LoreType(entry_type),
        title=title,
        body="A page.",
        **kw,
    )
    db.add(entry)
    await db.flush()
    return entry


async def test_a_page_the_transcript_names_is_asked_with_no_appearance_link(
    db, world, model
):
    session = world.played
    await _transcribe(db, session)
    db.add(SummarisationRun(session_id=session.id))
    page = await _unlinked(db, world, "Captain Harrow")
    model.reply = {"changes": [_change()]}

    counts = await fact_suggestions.suggest_for_session(db, session.id)

    assert counts["pages_asked"] == 1 and counts["suggested"] == 1
    assert counts["skipped_cap"] == 0
    assert len(model.calls) == 1 and "Page: Captain Harrow" in model.calls[0]["prompt"]
    (row,) = await _pending(db, session)
    assert row.lore_entry_id == page.id and row.value == "Dead"


async def test_an_alias_the_transcript_names_finds_the_page(db, world, model):
    from app.models.lore_entry import LoreEntryAlias

    session = world.played
    await _transcribe(db, session)
    page = await _unlinked(db, world, "Ser Edric")
    db.add(LoreEntryAlias(lore_entry_id=page.id, alias="Captain Harrow"))
    await db.flush()

    counts = await fact_suggestions.suggest_for_session(db, session.id)
    assert counts["pages_asked"] == 1


async def test_the_cap_keeps_linked_pages_then_the_most_named(db, world, model):
    cap = fact_suggestions.MAX_PAGES_PER_SESSION
    session = world.played
    extra = cap + 2
    # Figure k is named k times, so the most named is the highest k. The
    # linked page is named once: it is asked first all the same.
    lines = [("Dana", 0.0, "Zed Linked nodded.")]
    for k in range(1, extra + 1):
        lines += [("Dana", 100.0 + k, f"Someone saw Figure{k:02d}.")] * k
    await _transcribe(db, session, lines)
    db.add(SummarisationRun(session_id=session.id))
    for k in range(1, extra + 1):
        await _unlinked(db, world, f"Figure{k:02d}")
    await _page(db, world, session, title="Zed Linked")
    model.reply = {"changes": []}

    counts = await fact_suggestions.suggest_for_session(db, session.id)

    asked = [c["prompt"].splitlines()[0] for c in model.calls]
    assert len(asked) == cap
    assert asked[0] == "Page: Zed Linked"
    assert asked[1:] == [
        f"Page: Figure{k:02d}" for k in range(extra, extra - cap + 1, -1)
    ]
    assert counts["pages_asked"] == cap
    assert counts["skipped_cap"] == extra + 1 - cap


async def test_linked_pages_never_named_take_no_capped_place(db, world, model):
    cap = fact_suggestions.MAX_PAGES_PER_SESSION
    session = world.played
    lines = [
        ("Dana", 100.0 + k, f"Someone saw Figure{k:02d}.") for k in range(1, cap + 1)
    ]
    await _transcribe(db, session, lines)
    db.add(SummarisationRun(session_id=session.id))
    for k in range(1, cap + 1):
        await _unlinked(db, world, f"Figure{k:02d}")
    # Linked to the session but never said aloud: not asked, and no place used.
    for k in range(3):
        await _page(db, world, session, title=f"Silent Linked {k}")
    model.reply = {"changes": []}

    counts = await fact_suggestions.suggest_for_session(db, session.id)

    asked = [c["prompt"].splitlines()[0] for c in model.calls]
    assert len(asked) == cap
    assert not any(a.startswith("Page: Silent Linked") for a in asked)
    assert counts["skipped_cap"] == 0


async def test_the_counts_land_on_the_run_with_skipped_cap(db, world, model):
    session = world.played
    await _transcribe(db, session)
    run = SummarisationRun(session_id=session.id)
    db.add(run)
    await _unlinked(db, world, "Captain Harrow")
    await db.flush()
    await fact_suggestions.suggest_for_session(db, session.id)
    await db.refresh(run)
    assert run.fact_suggestions["skipped_cap"] == 0
    assert set(run.fact_suggestions) == set(fact_suggestions.COUNT_KEYS)


async def test_trashed_bot_proposed_and_other_campaign_pages_are_never_asked(
    db, world, model
):
    from datetime import datetime, timezone

    session = world.played
    await _transcribe(db, session)
    await _unlinked(db, world, "Captain Harrow", deleted_at=datetime.now(timezone.utc))
    await _unlinked(db, world, "Captain Harrow", proposed_by_bot=True)
    await _unlinked(db, world, "Captain Harrow", campaign=world.other_campaign)
    # A type with no allowed fact is not asked either.
    await _unlinked(db, world, "Captain Harrow", entry_type="artifact")

    counts = await fact_suggestions.suggest_for_session(db, session.id)

    assert counts["pages_asked"] == 0 and model.calls == []


async def test_short_and_common_titles_do_not_find_pages(db, world, model):
    """A page is found by a name of three or more characters that is not a
    small word. "Al" is too short and "The" is a small word: neither is
    "mentioned" by an ordinary transcript, so neither page is asked about.
    A real one-word name ("Guard") still is."""
    session = world.played
    await _transcribe(
        db,
        session,
        [
            ("Dana", 1.0, "The guard looked at Al and the others."),
            ("Dana", 2.0, "The road was long, and the night was cold."),
        ],
    )
    await _unlinked(db, world, "The")
    await _unlinked(db, world, "Al")
    await _unlinked(db, world, "Ob")
    await _unlinked(db, world, "Guard")

    counts = await fact_suggestions.suggest_for_session(db, session.id)

    assert counts["pages_asked"] == 1
    assert [c["prompt"].splitlines()[0] for c in model.calls] == ["Page: Guard"]
    names = fact_suggestions.discovery_names(["The", "Al", "she", "Harrow", " Wren "])
    assert names == ["Harrow", "Wren"]


async def test_a_linked_page_is_still_asked_by_a_short_name(db, world, model):
    """The length rule is only for finding pages the session did not link."""
    session = world.played
    await _transcribe(db, session, [("Dana", 1.0, "Al is dead.")])
    await _page(db, world, session, title="Al")
    counts = await fact_suggestions.suggest_for_session(db, session.id)
    assert counts["pages_asked"] == 1


async def test_the_backfill_can_force_sessions_that_asked_nothing(db, world, model):
    zero, asked = world.played, world.upcoming
    for s in (zero, asked):
        s.status = SessionStatus.completed
        await _transcribe(db, s, [("Dana", 1.0, f"Captain Harrow, {s.id}.")])
    zero_run = SummarisationRun(session_id=zero.id)
    zero_run.fact_suggestions = {"pages_asked": 0, "suggested": 0}
    asked_run = SummarisationRun(session_id=asked.id)
    asked_run.fact_suggestions = {"pages_asked": 2, "suggested": 1}
    db.add_all([zero_run, asked_run])
    await db.flush()

    default = await fact_suggestions.sessions_to_backfill(db)
    forced = await fact_suggestions.sessions_to_backfill(db, force_zero_asked=True)

    assert zero.id not in default and asked.id not in default
    assert zero.id in forced and asked.id not in forced


async def test_the_backfill_task_passes_force_zero_asked_on(
    db, world, model, monkeypatch
):
    from contextlib import asynccontextmanager

    from app.tasks import fact_tasks

    s = world.played
    s.status = SessionStatus.completed
    await _transcribe(db, s, [("Dana", 1.0, "Captain Harrow is dead.")])
    run = SummarisationRun(session_id=s.id)
    run.fact_suggestions = {"pages_asked": 0}
    db.add(run)
    await _unlinked(db, world, "Captain Harrow")
    await db.flush()

    @asynccontextmanager
    async def _task_session():
        yield db

    monkeypatch.setattr(fact_tasks, "task_session", _task_session)
    assert (await fact_tasks._backfill(None))["sessions"] == 0
    forced = await fact_tasks._backfill(None, True)
    assert forced["sessions"] == 1 and forced["done"] == 1
    assert len(model.calls) == 1
