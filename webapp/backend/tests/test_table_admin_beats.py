"""The table running the game is labelled, kept, and never narrated (#596).

A replay of a real session with a 26B model verified a string of events that
were the GM running the table rather than anything happening in the game — a
token fixed on the map, a term explained, which skill a check uses. Each was
honestly cited, so validation passed it; each took a place among the events the
summary is written from; one reached the prose. A prompt rule telling the model
to *omit* such lines had not held on that model, so the model now *labels*
them ``table_admin`` and code decides what the label means.

What these tests pin, in the order the pipeline meets it:

* the kind exists everywhere a kind is checked — the prompt, the enforced
  schema, validation, persistence, the read path;
* compose never sees one, at any session size, and one cannot take a slice of
  the clock from a real event (#589);
* nothing that checks "every event was narrated" counts one as omitted;
* the backstop that tells us whether the label is being used matches what it
  should, and does not match a player's action;
* the rule and the enum actually reach the wire.
"""

import logging

import pytest

from app.providers.llm import LLMConfig
from app.services import beat_service, summary_writer
from app.services.summary_writer import SummarisationRecord
from app.services.beat_service import (
    BEAT_TYPES,
    EXTRACT_SCHEMA,
    EXTRACT_SYSTEM_PROMPT,
    TABLE_ADMIN,
    Beat,
    BeatValidation,
    DEDUPE_EXACT_DUPLICATE,
    DEDUPE_SAME_EVENT,
    answer_shaped_beats,
    dedupe_beats,
    looks_like_table_admin,
    render_beats_for_compose,
    render_event_log,
    select_beats_for_compose,
    unlabelled_table_admin,
    unrepresented_beats,
    validate_beats,
)
from app.services.speaker_service import GM_LABEL, SpeakerIdentity
from app.tasks.recording_tasks import _persist_summarisation_run

from tests.conformance.stubs import LlmFake, install_transport

IDENTITIES = [
    SpeakerIdentity(owner_id="1", label=GM_LABEL, role="gm", display_name="Wren"),
    SpeakerIdentity(
        owner_id="2",
        label="Kira",
        role="player",
        display_name="ash",
        character_name="Kira",
        characters=("Kira",),
    ),
]

TRANSCRIPT = (
    "[00:01:00] GM: That climb is an Athletics check.\n"
    "[00:01:10] Kira: I climb the wall and pull myself onto the ledge.\n"
)


def _raw(**overrides) -> dict:
    raw = {
        "t_start": "00:01:00",
        "t_end": "00:01:00",
        "actors": [GM_LABEL],
        "type": TABLE_ADMIN,
        "summary": "The GM ruled that the climb needs an Athletics check.",
        "evidence": ["00:01:00"],
        "narrated": False,
    }
    raw.update(overrides)
    return raw


def _validation(
    *,
    t: int,
    kind: str = "social",
    summary: str | None = None,
    actors: tuple[str, ...] = ("Kira",),
    problems: tuple[str, ...] = (),
) -> BeatValidation:
    return BeatValidation(
        beat=Beat(
            t_start=t,
            t_end=t + 5,
            actors=actors,
            kind=kind,
            summary=summary or f"event at {t}",
            evidence=(t,),
        ),
        problems=problems,
    )


def _admin(t: int, summary: str | None = None) -> BeatValidation:
    return _validation(
        t=t, kind=TABLE_ADMIN, actors=(GM_LABEL,), summary=summary or f"admin at {t}"
    )


# ── The kind exists everywhere a kind is checked ─────────────────────────────


def test_table_admin_is_a_kind_and_the_enforced_enum_is_the_same_list():
    """llama.cpp enforces the enum, so a kind the prompt describes and the enum
    omits is one the model cannot emit at all."""
    enum = EXTRACT_SCHEMA["properties"]["beats"]["items"]["properties"]["type"]["enum"]

    assert TABLE_ADMIN == "table_admin"
    assert TABLE_ADMIN in BEAT_TYPES
    assert enum == list(BEAT_TYPES)


def test_table_admin_is_offered_last():
    """Local models lean towards the first option in a one-of list, so the kind
    that keeps a beat out of the summary goes at the end — leading with it would
    push real events into it and make the label measure worse than it is."""
    assert BEAT_TYPES[-1] == TABLE_ADMIN
    assert (
        '"type": "combat|decision|reveal|travel|social|other|table_admin"'
        in EXTRACT_SYSTEM_PROMPT
    )


def _extract_rules() -> list[str]:
    _, _, rules = EXTRACT_SYSTEM_PROMPT.partition("Rules:\n")
    return [rule.strip() for rule in rules.split("\n- ") if rule.strip()]


def test_the_prompt_asks_for_the_label_rather_than_an_omission():
    """Structural, so rewording the rule does not break it: the shape line
    offers the kind, and a rule tells the model to *record* table admin under
    it rather than leave it out."""
    shape, _, _ = EXTRACT_SYSTEM_PROMPT.partition("Rules:\n")
    assert TABLE_ADMIN in shape

    labelling = [rule for rule in _extract_rules() if f'type "{TABLE_ADMIN}"' in rule]
    assert labelling, _extract_rules()
    assert any("record" in rule and "do not leave it out" in rule for rule in labelling)


def test_the_answer_rule_now_labels_instead_of_omitting():
    """#584's rule told the model not to record a GM answer; it now says to
    label one, so a wrong call costs a folded row rather than an event."""
    [answer_rule] = [
        rule
        for rule in _extract_rules()
        if "question" in rule.lower() and "answer" in rule.lower()
    ]
    assert TABLE_ADMIN in answer_rule
    assert "Do not record" not in answer_rule


def test_validation_accepts_and_keeps_the_kind():
    [result] = validate_beats([_raw()], TRANSCRIPT, IDENTITIES)

    assert result.ok, result.problems
    assert result.beat.kind == TABLE_ADMIN


@pytest.mark.parametrize("spelling", ["table-admin", "Table Admin", " TABLE_ADMIN "])
def test_an_unenforced_spelling_is_read_as_the_kind_it_obviously_is(spelling):
    """Without a grammar a model writes the kind however it likes (#332), and a
    spelling must not put table admin back into the story as ``other``."""
    [result] = validate_beats([_raw(type=spelling)], TRANSCRIPT, IDENTITIES)

    assert result.beat.kind == TABLE_ADMIN


async def test_the_kind_is_persisted_and_served_in_the_event_log(
    gm_client, db, confirmed_session
):
    """End to end on the read path: stored as extracted, and served to the page
    that folds it, in its place in the timeline."""
    validations = [
        _validation(t=25, kind="reveal", summary="The amphora was a mimic"),
        *validate_beats([_raw()], TRANSCRIPT, IDENTITIES),
    ]
    await _persist_summarisation_run(
        db,
        confirmed_session,
        record=SummarisationRecord(
            validations=validations, extraction_passes=2, used_beats=True
        ),
        identities=IDENTITIES,
        model="gemma-4-26b",
    )
    await db.commit()

    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}/event-log")

    assert r.status_code == 200
    events = r.json()["events"]
    assert [(event["timestamp"], event["kind"]) for event in events] == [
        ("00:00:25", "reveal"),
        ("00:01:00", TABLE_ADMIN),
    ]


def test_the_event_log_keeps_table_admin():
    """Folded on the page, never dropped: a mislabelled real event must still be
    findable."""
    log = render_event_log([_validation(t=10), _admin(20)])

    assert [entry.kind for entry in log] == ["social", TABLE_ADMIN]


# ── Compose never sees it ────────────────────────────────────────────────────


def test_below_the_cap_table_admin_is_the_only_thing_removed():
    """The under-cap path stays the identity function in every other respect —
    order kept, flagged beats riding along — so a session with no table admin
    composes byte-for-byte as before."""
    story = [_validation(t=10 * index) for index in range(5)]
    flagged = _validation(
        t=25, problems=("cites 07:00:00, which is not in the transcript",)
    )
    validations = story[:2] + [_admin(15)] + story[2:] + [flagged]

    assert select_beats_for_compose(validations) == story + [flagged]


def test_table_admin_does_not_count_towards_the_cap():
    """Twenty-five real events and ten table-admin notes is a session under the
    cap: nothing real is cut to make room for notes that were never going in."""
    story = [_validation(t=10 * index) for index in range(25)]
    admin = [_admin(5 + 10 * index) for index in range(10)]

    selected = select_beats_for_compose(story + admin, limit=30)

    assert selected == story


def test_table_admin_does_not_take_a_slice_of_the_clock():
    """Excluded *before* stratifying (#589), not after.

    Six real events in the first minute and a burst of token-fixing an hour
    later. Were the notes stratified with the rest, they would stretch the span
    so every real event fell into the first slice, win a slice of their own, and
    leave the real events one slot between six of them.
    """
    story = [_validation(t=10 * index, summary=f"story {index}") for index in range(6)]
    admin = [_admin(3600 + index) for index in range(4)]

    selected = select_beats_for_compose(story + admin, limit=3)

    # The last third closes on its latest story beat (#603), not the admin.
    assert [result.beat.t_start for result in selected] == [0, 20, 50]


def test_above_the_cap_none_is_selected():
    validations = [_validation(t=10 * index) for index in range(40)] + [
        _admin(10 * index + 5) for index in range(40)
    ]

    selected = select_beats_for_compose(validations, limit=30)

    assert len(selected) == 30
    assert all(result.beat.kind != TABLE_ADMIN for result in selected)


def test_the_renderer_skips_it_even_when_handed_one_directly():
    """The door compose cannot bypass: a caller that forgot to select first
    still cannot narrate a rules call."""
    rendered = render_beats_for_compose(
        [
            _validation(t=10, summary="Kira opened the vault"),
            _admin(20, "The GM explained grappling"),
        ]
    )

    assert "Kira opened the vault" in rendered
    assert "grappling" not in rendered


# ── Nothing counts it as omitted ─────────────────────────────────────────────


def test_a_summary_without_the_table_admin_is_not_missing_anything():
    story = _validation(t=10, summary="Kira unmasked the ferryman as a smuggler")
    admin = _admin(20, "The GM explained how grappling works")

    assert (
        unrepresented_beats([story, admin], "Kira unmasked the ferryman as a smuggler.")
        == []
    )


async def test_the_dropped_event_retry_never_asks_for_table_admin():
    """Handed the *unselected* list on purpose: even a caller that skipped the
    selection must not have compose asked again for a rules call."""
    calls: list[str] = []

    async def _compose(prompt: str) -> str:
        calls.append(prompt)
        return "rewritten"

    summary = "Kira unmasked the ferryman as a smuggler."
    result = await summary_writer.recover_dropped_events(
        summary,
        validations=[
            _validation(t=10, summary="Kira unmasked the ferryman as a smuggler"),
            _admin(20, "The GM explained how grappling works"),
        ],
        compose_prompt="prompt",
        compose=_compose,
    )

    assert calls == []
    assert result == summary


def test_a_labelled_answer_is_not_counted_as_an_answer_posing_as_an_event():
    """#584's count measures answers still presented as events. One the model
    labelled table admin is the rule working; counting it would make that number
    rise as the prompt improves."""
    transcript = (
        "[00:00:10] Kira: Where were we before the caves?\n"
        "[00:00:14] GM: In Halloway.\n"
    )
    beat = {
        "t_start": "00:00:14",
        "t_end": "00:00:14",
        "actors": [GM_LABEL],
        "summary": "The party was in Halloway.",
        "evidence": ["00:00:14"],
        "narrated": False,
    }

    as_event = validate_beats([{**beat, "type": "reveal"}], transcript, IDENTITIES)
    as_admin = validate_beats([{**beat, "type": TABLE_ADMIN}], transcript, IDENTITIES)

    assert len(answer_shaped_beats(as_event, transcript, IDENTITIES)) == 1
    assert answer_shaped_beats(as_admin, transcript, IDENTITIES) == []


# ── The backstop: is the label being used? ───────────────────────────────────

_GM = {GM_LABEL}


def _beat(summary: str, *, kind: str = "other", actors=(GM_LABEL,)) -> Beat:
    return Beat(
        t_start=10,
        t_end=10,
        actors=tuple(actors),
        kind=kind,
        summary=summary,
        evidence=(10,),
    )


@pytest.mark.parametrize(
    "summary",
    [
        "The GM fixes Bramble's position on the map.",
        "The GM explains what a grell is.",
        "The GM asks the players for their characters' backstories.",
        "The GM moved Kira's token to the lower level.",
        "The GM adjusts the initiative order.",
        "The GM clarified how cover works.",
        "The GM confirms the check is Investigation.",
        "The GM rules that the shove uses Athletics.",
        "The GM decided the journal needs an Arcana roll.",
        "The GM allows the players to redo their rolls.",
        "The GM agreed to add the feat to the sheet.",
        "The GM describes the results of the Perception check.",
        "the gm explains flanking.",
    ],
)
def test_the_shape_matches_the_gm_running_the_table(summary):
    assert looks_like_table_admin(_beat(summary), _GM)


@pytest.mark.parametrize(
    "summary",
    [
        # A GM verb the list does not name: narration, not administration.
        "The GM narrates the bridge collapsing beneath the party.",
        # "describes" only in the "describes the results" sense.
        "The GM describes the dragon uncoiling from the hoard.",
        # Not opening the sentence.
        "Then the GM explains flanking.",
        # A possessive is not the GM acting.
        "The GM's familiar explains the riddle.",
        # Someone else opening the sentence.
        "Kira asks the GM whether the door is locked.",
    ],
)
def test_the_shape_does_not_match_other_sentences(summary):
    assert not looks_like_table_admin(_beat(summary), _GM)


@pytest.mark.parametrize("kind", [TABLE_ADMIN, "reveal", "decision"])
def test_only_beats_labelled_other_are_counted(kind):
    """Already labelled table admin is the success case; labelled as story is a
    different judgement this check does not second-guess."""
    assert not looks_like_table_admin(
        _beat("The GM explains what a grell is.", kind=kind), _GM
    )


def test_a_player_among_the_actors_is_never_table_admin():
    """ "The GM allows Kira to…" with Kira acting is the fiction moving."""
    assert not looks_like_table_admin(
        _beat("The GM allows Kira to leap the chasm.", actors=(GM_LABEL, "Kira")), _GM
    )
    assert not looks_like_table_admin(
        _beat("The GM explains what a grell is.", actors=("Kira",)), _GM
    )


def test_no_actors_is_not_only_the_gm():
    assert not looks_like_table_admin(
        _beat("The GM explains what a grell is.", actors=()), _GM
    )


def test_the_count_is_of_verified_beats_and_the_gm_label_is_always_the_gm():
    """An unverified beat reaches neither the summary nor the log, so its label
    does not matter here. And a legend with no identity marked as the GM still
    has the transcript's GM label, which is what the model writes."""
    unlabelled = BeatValidation(beat=_beat("The GM explains what a grell is."))
    unverified = BeatValidation(
        beat=_beat("The GM moves the token."), problems=("nope",)
    )
    labelled = BeatValidation(beat=_beat("The GM moves the token.", kind=TABLE_ADMIN))

    found = unlabelled_table_admin([unlabelled, unverified, labelled], identities=[])

    assert found == [unlabelled.beat]


def _backstop_lines(caplog) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == "app.services.summary_writer"
        and "(#596)" in record.getMessage()
    ]


def test_the_backstop_logs_one_line_and_changes_nothing(caplog):
    validations = [
        BeatValidation(beat=_beat("The GM explains what a grell is.")),
        BeatValidation(beat=_beat("The GM moves the token.", kind=TABLE_ADMIN)),
        _validation(t=30, kind="reveal", summary="Kira found the key"),
    ]
    before = list(validations)

    with caplog.at_level(logging.INFO, logger="app.services.summary_writer"):
        summary_writer._log_unlabelled_table_admin(validations, identities=IDENTITIES)

    assert _backstop_lines(caplog) == [
        "1 beats look like table admin but were labelled other (#596)"
    ]
    assert validations == before
    assert [result.beat.kind for result in validations] == [
        "other",
        TABLE_ADMIN,
        "reveal",
    ]


def test_the_backstop_reports_zero_too(caplog):
    """Zero is the answer we are hoping to read, so it is logged rather than
    implied by silence."""
    with caplog.at_level(logging.INFO, logger="app.services.summary_writer"):
        summary_writer._log_unlabelled_table_admin(
            [_validation(t=10, kind="reveal")], identities=IDENTITIES
        )

    assert _backstop_lines(caplog) == [
        "0 beats look like table admin but were labelled other (#596)"
    ]


# ── Dedupe keeps the story copy (#596, #588) ─────────────────────────────────
#
# Two passes can label one event differently. The surviving copy decides whether
# it is narrated, so letting citation count or arrival order choose would let a
# mislabel cost an event. Verification still comes first (#333).


def _copy(
    kind: str,
    *,
    evidence: tuple[int, ...],
    ok: bool = True,
    summary: str = "Kira forced the vault door open",
) -> BeatValidation:
    return BeatValidation(
        beat=Beat(
            t_start=100,
            t_end=110,
            actors=("Kira",),
            kind=kind,
            summary=summary,
            evidence=evidence,
        ),
        problems=() if ok else ("cites 07:00:00, which is not in the transcript",),
    )


@pytest.mark.parametrize(
    "admin_first", [True, False], ids=["admin-first", "story-first"]
)
def test_shared_evidence_keeps_the_verified_story_copy_over_a_better_cited_admin_copy(
    admin_first,
):
    story = _copy("decision", evidence=(100,))
    admin = _copy(TABLE_ADMIN, evidence=(100, 105))
    removed: dict[str, int] = {}

    kept = dedupe_beats(
        [admin, story] if admin_first else [story, admin], removed=removed
    )

    assert kept == [story]
    assert removed == {DEDUPE_SAME_EVENT: 1}


@pytest.mark.parametrize(
    "admin_first", [True, False], ids=["admin-first", "story-first"]
)
def test_shared_evidence_still_puts_verification_first(admin_first):
    """A verified table-admin copy beats an unverified story copy: an unverified
    beat reaches nothing, so preferring it would lose the event outright."""
    story = _copy("decision", evidence=(100, 105), ok=False)
    admin = _copy(TABLE_ADMIN, evidence=(100,))

    kept = dedupe_beats([admin, story] if admin_first else [story, admin])

    assert kept == [admin]


@pytest.mark.parametrize(
    "admin_first", [True, False], ids=["admin-first", "story-first"]
)
def test_an_exact_duplicate_keeps_the_verified_story_copy(admin_first):
    """Same second, same words, no shared citation — the #588 rule — and the
    first occurrence no longer wins when it is the table-admin one."""
    story = _copy("decision", evidence=(100,))
    admin = _copy(TABLE_ADMIN, evidence=(104, 106))
    removed: dict[str, int] = {}

    kept = dedupe_beats(
        [admin, story] if admin_first else [story, admin], removed=removed
    )

    assert kept == [story]
    assert removed == {DEDUPE_EXACT_DUPLICATE: 1}


@pytest.mark.parametrize(
    "admin_first", [True, False], ids=["admin-first", "story-first"]
)
def test_an_exact_duplicate_still_puts_verification_first(admin_first):
    story = _copy("decision", evidence=(104,), ok=False)
    admin = _copy(TABLE_ADMIN, evidence=(100,))
    removed: dict[str, int] = {}

    kept = dedupe_beats(
        [admin, story] if admin_first else [story, admin], removed=removed
    )

    assert kept == [admin]
    assert removed == {DEDUPE_EXACT_DUPLICATE: 1}


def test_neither_copy_table_admin_is_ranked_as_before():
    """The preference only speaks when exactly one copy is table admin:
    otherwise citation count (shared evidence) and first occurrence (exact
    duplicate) decide, as they did."""
    fewer = _copy("decision", evidence=(100,))
    more = _copy("reveal", evidence=(100, 105))
    assert dedupe_beats([fewer, more]) == [more]

    first = _copy("decision", evidence=(100,))
    second = _copy("reveal", evidence=(104, 106))
    assert dedupe_beats([first, second]) == [first]

    both_admin_fewer = _copy(TABLE_ADMIN, evidence=(100,))
    both_admin_more = _copy(TABLE_ADMIN, evidence=(100, 105))
    assert dedupe_beats([both_admin_fewer, both_admin_more]) == [both_admin_more]


# ── On the wire ──────────────────────────────────────────────────────────────


def _system_text(body: dict) -> str:
    parts: list[str] = []
    for message in body.get("messages") or []:
        if message.get("role") != "system":
            continue
        content = message.get("content")
        if isinstance(content, list):
            content = " ".join(str(part.get("text", "")) for part in content)
        parts.append(str(content or ""))
    return "\n".join(parts)


@pytest.mark.asyncio
async def test_the_request_carries_the_table_admin_rule_and_enum(monkeypatch):
    """Asserted on the body httpx actually sent, not on the kwargs a caller
    passed: a mock of ``generate_structured_text`` cannot catch a call that
    quietly sends a different system prompt or schema."""
    fake = LlmFake(provider="llamacpp", text='{"beats": []}')
    install_transport(monkeypatch, fake.handler)

    await beat_service.extract_beats(
        "[00:01:00] GM: That climb is an Athletics check.",
        target=LLMConfig(
            endpoint_url="http://cpu-box.lan:8092",
            api_key="",
            model="gemma-4-26b",
            context_tokens=8192,
            provider="llamacpp",
        ),
    )

    body = fake.last_body
    system = _system_text(body)
    assert f'with type "{TABLE_ADMIN}"' in system
    assert "do not leave it out" in system
    schema = body["response_format"]["json_schema"]["schema"]
    assert (
        TABLE_ADMIN
        in schema["properties"]["beats"]["items"]["properties"]["type"]["enum"]
    )


# ── Chatter is labelled too (#603) ───────────────────────────────────────────
#
# The rule used to say "leave out chatter that is not about the game at all",
# and the model recorded it anyway, as a story kind: "The players engage in
# off-topic chatter about the game Phasmophobia." (``other``), and a player's
# pun that the prose then narrated (``social``). Omission failed for chatter the
# way it failed for table admin, so chatter gets the same label.


def test_the_chatter_rule_labels_rather_than_omits():
    rules = _extract_rules()

    [labelling] = [
        rule
        for rule in rules
        if f'type "{TABLE_ADMIN}"' in rule and "do not leave it out" in rule
    ]
    assert "not part of the story" in labelling
    assert "not about the game" in labelling
    assert not any("leave out chatter" in rule for rule in rules)
    # Narrowed by #596 and deliberately untouched here.
    assert any(rule.startswith("Treat suggestions as NOT performed.") for rule in rules)


@pytest.mark.asyncio
async def test_the_request_carries_the_chatter_labelling_rule(monkeypatch):
    """On the wire, for the same reason as the table-admin rule above."""
    fake = LlmFake(provider="llamacpp", text='{"beats": []}')
    install_transport(monkeypatch, fake.handler)

    await beat_service.extract_beats(
        "[00:01:00] Kira: Did anyone finish that ghost-hunting game?",
        target=LLMConfig(
            endpoint_url="http://cpu-box.lan:8092",
            api_key="",
            model="gemma-4-26b",
            context_tokens=8192,
            provider="llamacpp",
        ),
    )

    system = _system_text(fake.last_body)
    assert "or talk that is not about the game at all" in system
    assert f'record it, but with type "{TABLE_ADMIN}"' in system
    assert "leave out chatter" not in system
