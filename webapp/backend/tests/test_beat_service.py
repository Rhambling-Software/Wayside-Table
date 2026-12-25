"""Tests for structured beats and their code-side validation (#332, #333).

The summary was free prose with no citations, so a total corruption of the input
(#320) produced output that read fine to a human for months. These tests are the
guarantee that replaced that trust:

* chronology comes from ``sorted()``, not from the model
* a claimed actor is checked against the lines the model cited

Both checks are pure code, so they behave identically on a 9B local model and a
frontier hosted one — a small model loses more beats, but cannot produce a
confidently wrong summary.
"""

import pytest

from app.services import beat_service
from app.services.beat_service import (
    GM_LABEL,
    build_transcript_index,
    format_timestamp,
    parse_timestamp,
    render_beats_for_compose,
    validate_beats,
)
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
        "[00:00:10] GM: You come to a shrine, its door sealed with a rune trap.",
        "[00:00:25] Kira: I check the rune for a disarm sequence.",
        "[00:00:40] Bryn: Careful — the last one took my eyebrows.",
        "[00:01:05] Kira: Got it. The rune goes dark.",
        "[00:02:00] GM: The door grinds open. Vex the archivist steps out.",
        "[00:03:15] GM: Behind them, Kira spots a second trap on the floor.",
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
    SpeakerIdentity(
        owner_id="3",
        label="Bryn",
        role="player",
        display_name="bryn",
        character_name="Bryn",
    ),
]


def _beat(**overrides):
    base = {
        "t_start": "00:00:25",
        "t_end": "00:01:05",
        "actors": ["Kira"],
        "type": "decision",
        "summary": "Kira disarmed the rune trap",
        "evidence": ["00:00:25", "00:01:05"],
    }
    base.update(overrides)
    return base


# ── Timestamp handling ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "value,expected",
    [("00:00:10", 10), ("[00:01:05]", 65), ("01:02:03", 3723), ("at 00:00:40", 40)],
)
def test_parse_timestamp_is_tolerant_of_the_bracketed_form(value, expected):
    # A model asked for HH:MM:SS routinely returns the bracketed form it saw.
    assert parse_timestamp(value) == expected


@pytest.mark.parametrize("value", ["", "nonsense", None, 42, "12:34"])
def test_parse_timestamp_rejects_non_timestamps(value):
    assert parse_timestamp(value) is None


def test_format_timestamp_round_trips():
    assert format_timestamp(3723) == "01:02:03"
    assert parse_timestamp(format_timestamp(3723)) == 3723


def test_transcript_index_keys_lines_by_second():
    index = build_transcript_index(TRANSCRIPT)
    assert index[25][0].speaker == "Kira"
    assert "disarm sequence" in index[25][0].text
    assert index[10][0].speaker == GM_LABEL


def test_transcript_index_keeps_several_speakers_on_one_second():
    # The rendered format truncates to whole seconds, so collisions are normal.
    index = build_transcript_index("[00:00:05] Kira: first\n[00:00:05] Bryn: second")
    assert {line.speaker for line in index[5]} == {"Kira", "Bryn"}


def test_transcript_index_ignores_unparseable_lines():
    index = build_transcript_index("a hand-edited note\n[00:00:05] Kira: real")
    assert list(index) == [5]


# ── Overlap ranges (#345) ─────────────────────────────────────────────────────


def test_transcript_index_parses_both_the_old_and_the_range_form():
    # Every transcript already stored in production is in the old, single-stamp
    # form, and beat evidence over it must keep resolving. A line that overlapped
    # another track renders a [start-end] range instead; either way the index
    # keys off the leading *start* second.
    index = build_transcript_index(
        "\n".join(
            [
                "[00:00:10] GM: old form, unchanged.",
                "[00:00:25-00:00:40] Kira: overlapped Bryn here.",
            ]
        )
    )
    assert index[10][0].speaker == GM_LABEL
    assert index[25][0].speaker == "Kira"
    assert "overlapped Bryn" in index[25][0].text
    # Keyed by start only — the range's end second is not a separate key.
    assert 40 not in index


def test_line_re_matches_a_range_form_line():
    match = beat_service.LINE_RE.match("[00:00:25-00:00:40] Kira: hello")
    assert match is not None
    assert match.group(1) == "00:00:25-00:00:40"
    assert match.group(2) == "Kira"
    assert match.group(3) == "hello"
    assert parse_timestamp(match.group(1)) == 25


# ── Validation: the core guarantees ───────────────────────────────────────────


def test_a_well_cited_beat_validates():
    [result] = validate_beats([_beat()], TRANSCRIPT, IDENTITIES)
    assert result.ok, result.problems
    assert result.beat.actors == ("Kira",)


def test_a_beat_citing_a_line_that_does_not_exist_is_flagged():
    # The signature of an invented event.
    [result] = validate_beats(
        [_beat(evidence=["00:09:99", "00:44:00"])], TRANSCRIPT, IDENTITIES
    )
    assert not result.ok
    assert any("not in the transcript" in p for p in result.problems)


def test_a_beat_citing_nothing_is_flagged():
    [result] = validate_beats([_beat(evidence=[])], TRANSCRIPT, IDENTITIES)
    assert not result.ok
    assert any("cites no transcript line" in p for p in result.problems)


def test_an_actor_who_never_spoke_a_cited_line_is_flagged():
    # This is the misattribution case: the quote is real, the actor is wrong.
    [result] = validate_beats(
        [_beat(actors=["Bryn"], evidence=["00:00:25", "00:01:05"])],
        TRANSCRIPT,
        IDENTITIES,
    )
    assert not result.ok
    assert any("did not speak any cited line" in p for p in result.problems)


def test_a_gm_narrated_action_validates_when_the_gm_names_the_actor():
    # "Behind them, Kira spots a second trap" — Kira did not speak, but the GM
    # named her, which is exactly how a GM describes a player's action.
    [result] = validate_beats(
        [
            _beat(
                t_start="00:03:15",
                t_end="00:03:15",
                actors=["Kira"],
                evidence=["00:03:15"],
                narrated=True,
                summary="Kira spotted a second trap",
            )
        ],
        TRANSCRIPT,
        IDENTITIES,
    )
    assert result.ok, result.problems
    assert result.beat.narrated


def test_a_gm_line_that_does_not_name_the_actor_is_flagged():
    # Guards the exact hazard the old prompt invited: crediting a player with an
    # action purely because the GM was talking nearby.
    [result] = validate_beats(
        [
            _beat(
                t_start="00:02:00",
                t_end="00:02:00",
                actors=["Bryn"],
                evidence=["00:02:00"],
                narrated=True,
                summary="Bryn opened the door",
            )
        ],
        TRANSCRIPT,
        IDENTITIES,
    )
    assert not result.ok


def test_an_npc_named_by_the_gm_is_accepted():
    [result] = validate_beats(
        [
            _beat(
                t_start="00:02:00",
                t_end="00:02:00",
                actors=["Vex"],
                evidence=["00:02:00"],
                summary="Vex the archivist emerged",
                type="reveal",
            )
        ],
        TRANSCRIPT,
        IDENTITIES,
    )
    assert result.ok, result.problems


def test_an_invented_actor_is_flagged():
    [result] = validate_beats(
        [
            _beat(
                t_start="00:02:00",
                t_end="00:02:00",
                actors=["Mordenkainen"],
                evidence=["00:02:00"],
            )
        ],
        TRANSCRIPT,
        IDENTITIES,
    )
    assert not result.ok
    assert any("not named in any cited line" in p for p in result.problems)


def test_a_beat_starting_after_the_session_ends_is_flagged():
    """It must be *flagged*, not merely clamped.

    This test used to assert only `result.beat.t_start <= max(index)` — which
    the clamp in `_coerce_beat` guarantees unconditionally, so it could not
    fail. Worse, the check it was named for was unreachable: `validate_beats`
    compared against the bound `_coerce_beat` had already clamped to, so
    "starts after the session ends" was never appended under any input (#333).
    """
    [result] = validate_beats(
        [_beat(t_start="09:00:00", t_end="09:01:00", evidence=["00:00:25"])],
        TRANSCRIPT,
        IDENTITIES,
    )
    # Still clamped — a beat hours past the end of the recording must not sit
    # there and drag the chronology with it.
    assert result.beat.t_start <= max(build_transcript_index(TRANSCRIPT))
    # ...and the correction is now recorded rather than performed in silence.
    # A repair, not a problem: the beat is usable once the code has fixed it.
    assert result.ok is True
    assert "starts after the session ends" in result.repairs


def test_an_inverted_range_is_flagged_as_well_as_repaired():
    """Collapsing it keeps a possibly-real event; saying nothing hides that the
    model produced a range that cannot exist."""
    [result] = validate_beats(
        [_beat(t_start="00:01:05", t_end="00:00:25", evidence=["00:01:05"])],
        TRANSCRIPT,
        IDENTITIES,
    )

    assert result.beat.t_end == result.beat.t_start
    assert "ends before it starts" in result.repairs


def test_a_beat_with_no_end_is_not_treated_as_a_defect():
    """An absent `t_end` is the model declining to guess a duration, not an
    error — flagging it would train a GM to ignore the flag."""
    [result] = validate_beats(
        [_beat(t_start="00:00:25", t_end=None, evidence=["00:00:25"])],
        TRANSCRIPT,
        IDENTITIES,
    )

    assert result.beat.t_end == result.beat.t_start
    assert result.ok is True


def test_a_beat_citing_nothing_inside_its_own_range_is_re_anchored():
    """Check 3's missing third clause (#333).

    Every other check passes here: the citation is real, its speaker is the
    actor, the range is well-formed and inside the session. Only the range and
    the evidence disagree — and chronology is `sorted()` on `t_start`, so this
    beat sorted into a place nothing supported. The `scrambled_chronology` eval
    fixture is five of these.

    Corrected rather than rejected. The evidence has been checked against the
    transcript; the declared range has not been checked by anything, so when the
    two disagree the verified value wins. Rejecting would lose a real,
    correctly-attributed event over a field the transcript can fix.
    """
    [result] = validate_beats(
        [_beat(t_start="00:00:20", t_end="00:00:30", evidence=["00:01:05"])],
        TRANSCRIPT,
        IDENTITIES,
    )

    assert result.beat.t_start == 65  # 00:01:05, where its evidence actually is
    assert result.ok is True
    assert any("re-anchored" in r for r in result.repairs)


def test_a_re_anchored_beat_spans_all_of_its_citations():
    [result] = validate_beats(
        [
            _beat(
                t_start="00:09:00", t_end="00:09:10", evidence=["00:00:25", "00:01:05"]
            )
        ],
        TRANSCRIPT,
        IDENTITIES,
    )

    assert (result.beat.t_start, result.beat.t_end) == (25, 65)


def test_a_beat_whose_range_covers_one_of_its_citations_is_left_alone():
    """The correction must not fire on a beat that cites a supporting line
    outside its span as well as one inside it — that is normal, not a defect,
    and rewriting its range would be exactly the silent damage this guards
    against."""
    [result] = validate_beats(
        [
            _beat(
                t_start="00:00:20", t_end="00:00:30", evidence=["00:00:25", "00:01:05"]
            )
        ],
        TRANSCRIPT,
        IDENTITIES,
    )

    assert result.ok is True
    assert result.repairs == ()
    assert (result.beat.t_start, result.beat.t_end) == (20, 30)


def test_a_hallucinated_citation_is_never_used_as_an_anchor():
    """Re-anchoring onto a timestamp that is not in the transcript would move
    the beat somewhere nothing supports — trading a wrong time the validator
    reported for a wrong time it invented."""
    [result] = validate_beats(
        [_beat(t_start="00:00:20", t_end="00:00:30", evidence=["07:00:00"])],
        TRANSCRIPT,
        IDENTITIES,
    )

    assert result.ok is False  # the bogus citation is still a problem
    assert result.repairs == ()
    assert (result.beat.t_start, result.beat.t_end) == (20, 30)


# ── Chronology is applied in code ─────────────────────────────────────────────


def test_beats_are_ordered_by_time_regardless_of_extraction_order():
    """The chronology guarantee. Order does not depend on the model."""
    scrambled = [
        _beat(
            t_start="00:03:15",
            t_end="00:03:15",
            evidence=["00:03:15"],
            narrated=True,
            summary="third",
        ),
        _beat(
            t_start="00:00:10",
            t_end="00:00:10",
            actors=[GM_LABEL],
            evidence=["00:00:10"],
            summary="first",
        ),
        _beat(t_start="00:00:25", t_end="00:01:05", summary="second"),
    ]
    results = validate_beats(scrambled, TRANSCRIPT, IDENTITIES)
    assert [r.beat.summary for r in results] == ["first", "second", "third"]


def test_ordering_holds_even_for_flagged_beats():
    # A flagged beat still has to sit in the right place, so the log reads in
    # session order and a reviewer can find it.
    results = validate_beats(
        [
            _beat(t_start="00:03:15", evidence=["00:44:00"], summary="late but broken"),
            _beat(t_start="00:00:25", summary="early and fine"),
        ],
        TRANSCRIPT,
        IDENTITIES,
    )
    assert [r.beat.summary for r in results] == ["early and fine", "late but broken"]


# ── Coercion of sloppy model output ───────────────────────────────────────────


def test_a_beat_with_no_summary_is_discarded():
    assert validate_beats([_beat(summary="  ")], TRANSCRIPT, IDENTITIES) == []


def test_a_beat_with_no_start_is_discarded():
    assert validate_beats([_beat(t_start="soon")], TRANSCRIPT, IDENTITIES) == []


def test_non_dict_entries_are_discarded():
    assert validate_beats(["nonsense", None, 5], TRANSCRIPT, IDENTITIES) == []


def test_an_inverted_range_collapses_rather_than_losing_the_beat():
    [result] = validate_beats(
        [_beat(t_start="00:01:05", t_end="00:00:25")], TRANSCRIPT, IDENTITIES
    )
    assert result.beat.t_end == result.beat.t_start


def test_scalar_actors_and_evidence_are_accepted():
    [result] = validate_beats(
        [_beat(actors="Kira", evidence="00:00:25")], TRANSCRIPT, IDENTITIES
    )
    assert result.beat.actors == ("Kira",)
    assert result.ok, result.problems


def test_an_unknown_beat_type_normalises_rather_than_failing():
    [result] = validate_beats([_beat(type="banter")], TRANSCRIPT, IDENTITIES)
    assert result.beat.kind == "other"
    assert result.ok


def test_empty_input_validates_to_nothing():
    assert validate_beats([], TRANSCRIPT, IDENTITIES) == []
    assert validate_beats(None, TRANSCRIPT, IDENTITIES) == []


# ── Rendering for the compose step ────────────────────────────────────────────


def test_only_validated_beats_reach_the_compose_step():
    results = validate_beats(
        [
            _beat(summary="verified event"),
            _beat(evidence=["00:44:00"], summary="unverified event"),
        ],
        TRANSCRIPT,
        IDENTITIES,
    )
    rendered = render_beats_for_compose(results)
    assert "verified event" in rendered
    assert "unverified event" not in rendered


def test_rendered_beats_carry_time_and_actor():
    results = validate_beats([_beat()], TRANSCRIPT, IDENTITIES)
    rendered = render_beats_for_compose(results)
    assert "00:00:25-00:01:05" in rendered
    assert "Kira" in rendered


# ── Several characters through one account (#330) ─────────────────────────────

MULTI_IDENTITIES = [
    SpeakerIdentity(owner_id="1", label=GM_LABEL, role="gm", display_name="Ryan"),
    SpeakerIdentity(
        owner_id="2",
        label="ash (Kira)",
        role="player",
        display_name="ash",
        character_name="Kira",
        characters=("Kira", "Whiskers"),
    ),
]


def test_a_sidekick_named_as_actor_is_grounded_by_its_players_line():
    """The acceptance criterion: any of a member's characters counts as a valid
    actor for that speaker's lines.

    Without the alias map this beat is rejected — 'Whiskers' is not a transcript
    label, so the validator would call it an invented name, even though the
    player who runs Whiskers demonstrably spoke the cited line.
    """
    transcript = "[00:00:25] ash (Kira): Whiskers darts under the table.\n"
    results = validate_beats(
        [_beat(actors=["Whiskers"], evidence=["00:00:25"])],
        transcript,
        MULTI_IDENTITIES,
    )

    assert len(results) == 1
    assert results[0].problems == (), results[0].problems


def test_the_main_character_is_still_grounded_by_the_same_line():
    transcript = "[00:00:25] ash (Kira): I open the door.\n"
    results = validate_beats(
        [_beat(actors=["Kira"], evidence=["00:00:25"])],
        transcript,
        MULTI_IDENTITIES,
    )

    assert results[0].problems == ()


def test_a_character_belonging_to_nobody_is_still_rejected():
    # The alias map must not become a way for any invented name to pass.
    transcript = "[00:00:25] ash (Kira): I open the door.\n"
    results = validate_beats(
        [_beat(actors=["Gorbag"], evidence=["00:00:25"])],
        transcript,
        MULTI_IDENTITIES,
    )

    assert results[0].problems, "an unknown actor must not be silently accepted"


def test_a_character_whose_player_did_not_speak_the_cited_line_is_rejected():
    transcript = (
        "[00:00:25] GM: The door creaks open.\n"
        "[00:00:30] ash (Kira): I step through.\n"
    )
    results = validate_beats(
        [_beat(actors=["Whiskers"], evidence=["00:00:25"], narrated=False)],
        transcript,
        MULTI_IDENTITIES,
    )

    assert any("did not speak" in p for p in results[0].problems), results[0].problems


# ── Crediting an actor from inside the cited exchange (#1189) ────────────────
#
# Default off. The shape it exists for: a richer-beat prompt makes the model
# cite the GM's set-up and outcome lines and not the player's own line between
# them. The transcript is the eval fixtures' ooze fight, bystander included.

OOZE = "\n".join(
    [
        "[00:00:40] Astrid: I keep my axe ready. This place reeks of rot.",
        "[00:01:05] GM: A gelatinous ooze rises from a cracked sarcophagus.",
        "[00:01:22] Astrid: I swing hard, aiming for the seam where it's thinnest!",
        "[00:01:24] GM: Roll it.",
        "[00:01:40] Astrid: Natural twenty! I follow it with another swing.",
        "[00:01:58] GM: The ooze splits apart and collapses into harmless slime.",
        "[00:02:05] Fenwick: Nice work! That ooze never stood a chance.",
    ]
)

OOZE_IDENTITIES = [
    SpeakerIdentity(owner_id="1", label=GM_LABEL, role="gm", display_name="Nix"),
    SpeakerIdentity(
        owner_id="2",
        label="Astrid",
        role="player",
        display_name="astrid",
        character_name="Astrid",
    ),
    SpeakerIdentity(
        owner_id="3",
        label="Fenwick",
        role="player",
        display_name="fen",
        character_name="Fenwick",
    ),
    SpeakerIdentity(
        owner_id="4",
        label="Belric",
        role="player",
        display_name="bel",
        character_name="Belric",
    ),
]


def _ooze_beat(**overrides):
    base = {
        "t_start": "00:01:05",
        "t_end": "00:01:58",
        "actors": ["Astrid"],
        "type": "combat",
        "summary": "Astrid split the ooze with two swings of her axe.",
        "evidence": ["00:01:05", "00:01:58"],
    }
    base.update(overrides)
    return base


@pytest.fixture
def credit_inside_span(monkeypatch):
    monkeypatch.setattr(beat_service, "CREDIT_ACTOR_INSIDE_CITED_SPAN", True)


def test_span_credit_is_on_by_default():
    assert beat_service.CREDIT_ACTOR_INSIDE_CITED_SPAN is True


def test_with_span_credit_off_the_actor_must_speak_a_cited_line(monkeypatch):
    monkeypatch.setattr(beat_service, "CREDIT_ACTOR_INSIDE_CITED_SPAN", False)
    [result] = validate_beats([_ooze_beat()], OOZE, OOZE_IDENTITIES)
    assert result.problems == ("'Astrid' did not speak any cited line",)
    assert result.repairs == ()


def test_an_actor_between_the_cited_gm_lines_is_credited_and_cited(
    credit_inside_span,
):
    [result] = validate_beats([_ooze_beat()], OOZE, OOZE_IDENTITIES)

    assert result.ok, result.problems
    # Both of her lines inside the exchange, appended after the model's own.
    assert result.beat.evidence == (65, 118, 82, 100)
    assert result.repairs == (
        "credited 'Astrid' from 00:01:22, 00:01:40 inside the cited exchange, "
        "and cited it",
    )
    # She acted on-mic; the GM did not merely describe it.
    assert result.beat.narrated is False
    # Credited lines lie inside the span, so the range is untouched.
    assert (result.beat.t_start, result.beat.t_end) == (65, 118)


def test_every_actor_of_a_shared_beat_is_credited_from_the_span(credit_inside_span):
    transcript = "\n".join(
        [
            "[00:12:50] Belric: Let's count what we found and split it fairly.",
            "[00:13:10] Fenwick: All told it's sixty silver. Twenty each.",
            "[00:13:25] Astrid: Works for me.",
            "[00:13:40] Belric: Agreed, twenty silver each.",
        ]
    )
    [result] = validate_beats(
        [
            _ooze_beat(
                t_start="00:12:50",
                t_end="00:13:40",
                actors=["Belric", "Fenwick", "Astrid"],
                summary="The party split sixty silver, twenty each.",
                evidence=["00:12:50", "00:13:40"],
            )
        ],
        transcript,
        OOZE_IDENTITIES,
    )
    assert result.ok, result.problems
    assert sorted(result.beat.evidence) == [770, 790, 805, 820]


def test_the_bystander_just_after_the_exchange_is_not_credited(credit_inside_span):
    # The misattributed_actor fixture's trap: Fenwick's reaction is the line
    # straight after the cited outcome. A window around the citations would
    # credit him with Astrid's kill; the span does not reach him.
    [result] = validate_beats(
        [_ooze_beat(actors=["Fenwick"], summary="Fenwick split the ooze.")],
        OOZE,
        OOZE_IDENTITIES,
    )
    assert result.problems == ("'Fenwick' did not speak any cited line",)
    assert result.repairs == ()
    assert result.beat.evidence == (65, 118)


def test_a_bystander_speaking_inside_the_span_blocks_the_credit(credit_inside_span):
    # Fenwick's line now lies inside the cited span. Astrid did speak there too,
    # but so did someone the beat does not name, so the exchange is not hers
    # alone with the GM and nothing is credited.
    [result] = validate_beats(
        [_ooze_beat(t_end="00:02:05", evidence=["00:01:05", "00:01:24", "00:02:05"])],
        OOZE,
        OOZE_IDENTITIES,
    )
    assert any("'Astrid' did not speak" in p for p in result.problems)


def test_the_original_misattribution_case_stays_rejected(credit_inside_span):
    # Bryn's aside lies between Kira's two cited lines: inside the span, but
    # Kira spoke there and is not an actor of the beat.
    [result] = validate_beats(
        [_beat(actors=["Bryn"], evidence=["00:00:25", "00:01:05"])],
        TRANSCRIPT,
        IDENTITIES,
    )
    assert any("did not speak any cited line" in p for p in result.problems)


def test_an_actor_who_never_spoke_is_not_credited(credit_inside_span):
    [result] = validate_beats(
        [_ooze_beat(actors=["Belric"], summary="Belric split the ooze.")],
        OOZE,
        OOZE_IDENTITIES,
    )
    assert result.problems == ("'Belric' did not speak any cited line",)


def test_a_single_citation_has_no_span_to_credit_from(credit_inside_span):
    [result] = validate_beats(
        [_ooze_beat(t_start="00:01:58", evidence=["00:01:58"])],
        OOZE,
        OOZE_IDENTITIES,
    )
    assert result.problems == ("'Astrid' did not speak any cited line",)


def test_a_span_wider_than_the_cap_is_not_credited(credit_inside_span, monkeypatch):
    monkeypatch.setattr(beat_service, "CITED_SPAN_MAX_SECONDS", 52)  # span is 53 s
    [result] = validate_beats([_ooze_beat()], OOZE, OOZE_IDENTITIES)
    assert result.problems == ("'Astrid' did not speak any cited line",)


def test_a_span_with_an_invented_citation_is_not_credited(credit_inside_span):
    [result] = validate_beats(
        [_ooze_beat(evidence=["00:01:05", "00:01:58", "00:01:50"])],
        OOZE,
        OOZE_IDENTITIES,
    )
    assert any("not in the transcript" in p for p in result.problems)
    assert any("'Astrid' did not speak" in p for p in result.problems)


def test_a_character_is_credited_through_its_players_label(credit_inside_span):
    transcript = (
        "[00:00:20] GM: The cat flap rattles.\n"
        "[00:00:25] ash (Kira): Whiskers darts under the table.\n"
        "[00:00:30] GM: Whiskers comes back with a key.\n"
    )
    [result] = validate_beats(
        [
            _beat(
                t_start="00:00:20",
                t_end="00:00:30",
                actors=["Whiskers"],
                summary="Whiskers fetched the key from under the table.",
                evidence=["00:00:20", "00:00:30"],
            )
        ],
        transcript,
        MULTI_IDENTITIES,
    )
    # The GM names Whiskers in a cited line, so this passed as narrated already;
    # the span credit must not be what decides it, and adds nothing.
    assert result.ok, result.problems
    assert result.repairs == ()


def test_a_gm_narrated_action_is_unchanged_by_span_credit(credit_inside_span):
    [result] = validate_beats(
        [
            _beat(
                t_start="00:03:15",
                t_end="00:03:15",
                actors=["Kira"],
                evidence=["00:03:15"],
                narrated=True,
                summary="Kira spotted a second trap",
            )
        ],
        TRANSCRIPT,
        IDENTITIES,
    )
    assert result.ok, result.problems
    assert result.beat.narrated
    assert result.repairs == ()


def test_a_character_whose_player_spoke_inside_the_span_is_credited(
    credit_inside_span,
):
    transcript = (
        "[00:00:20] GM: The cat flap rattles.\n"
        "[00:00:25] ash (Kira): Whiskers darts under the table.\n"
        "[00:00:30] GM: Something comes back with a key.\n"
    )
    [result] = validate_beats(
        [
            _beat(
                t_start="00:00:20",
                t_end="00:00:30",
                actors=["Whiskers"],
                summary="Whiskers fetched the key from under the table.",
                evidence=["00:00:20", "00:00:30"],
            )
        ],
        transcript,
        MULTI_IDENTITIES,
    )
    assert result.ok, result.problems
    assert 25 in result.beat.evidence


# ── Did compose keep what it was given? (#423) ───────────────────────────────


def _validated(summary, actors=("Kira",), t=25):
    from app.services.beat_service import Beat, BeatValidation

    return BeatValidation(
        beat=Beat(
            t_start=t,
            t_end=t + 10,
            actors=tuple(actors),
            kind="other",
            summary=summary,
            evidence=(t,),
        )
    )


def test_an_event_absent_from_the_prose_is_reported_missing():
    from app.services.beat_service import unrepresented_beats

    validations = [
        _validated("Kira picks the lock on the iron strongbox"),
        _validated("Kira follows the tracks to a corridor of clay amphora", t=60),
    ]
    prose = "Kira picked the lock on the strongbox and found a pile of coins."

    missing = unrepresented_beats(validations, prose)

    assert [b.summary for b in missing] == [
        "Kira follows the tracks to a corridor of clay amphora"
    ]


def test_the_actor_name_alone_does_not_count_as_representation():
    """The failure this guards against: a player is named all over a summary,
    so matching on their name would call every dropped event of theirs present.
    """
    from app.services.beat_service import unrepresented_beats

    validations = [_validated("Kira disarms the pressure plate in the vestibule")]
    prose = "Kira did several things this session, and the party moved on."

    assert len(unrepresented_beats(validations, prose)) == 1


def test_a_beat_compressed_into_a_clause_still_counts_as_present():
    from app.services.beat_service import unrepresented_beats

    validations = [_validated("Kira picks the lock on the iron strongbox")]
    prose = "After picking the strongbox lock, the party divided what was inside."

    assert unrepresented_beats(validations, prose) == []


def test_unverified_beats_are_not_expected_in_the_prose():
    """A beat that failed validation was never handed to compose, so its
    absence is correct and must not trigger a retry."""
    from app.services.beat_service import BeatValidation, unrepresented_beats

    good = _validated("Kira picks the lock on the iron strongbox")
    bad = BeatValidation(
        beat=_validated("Bryn wrestles the kraken in the flooded nave", t=90).beat,
        problems=("'Bryn' did not speak any cited line",),
    )
    prose = "Kira picked the strongbox lock."

    assert unrepresented_beats([good, bad], prose) == []


def test_a_beat_of_only_common_words_is_not_nagged_about():
    from app.services.beat_service import unrepresented_beats

    validations = [_validated("They go there and then come back")]

    assert unrepresented_beats(validations, "An unrelated summary.") == []


def test_the_reminder_names_every_missing_event():
    from app.services.beat_service import render_missing_beats_reminder

    missing = [
        _validated("Kira picks the lock", actors=("Kira",)).beat,
        _validated("Bryn splits the gold", actors=("Bryn",), t=99).beat,
    ]

    reminder = render_missing_beats_reminder(missing)

    assert "Kira picks the lock" in reminder
    assert "Bryn splits the gold" in reminder
    assert "must appear" in reminder


# ── Repeated extraction passes (#423) ────────────────────────────────────────


def _v(summary, actors=("Kira",), evidence=(25,), t=25):
    from app.services.beat_service import Beat, BeatValidation

    return BeatValidation(
        beat=Beat(
            t_start=t,
            t_end=t + 10,
            actors=tuple(actors),
            kind="other",
            summary=summary,
            evidence=tuple(evidence),
        )
    )


def test_two_passes_describing_one_event_collapse_to_one():
    """Two passes word the same event differently, so the merge is judged on
    the transcript lines they cite, not on how alike the wording is."""
    from app.services.beat_service import dedupe_beats

    merged = dedupe_beats(
        [
            _v("Kira disarms the rune trap", evidence=(25, 65)),
            _v("Kira defuses the trap on the shrine door", evidence=(65,)),
        ]
    )

    assert len(merged) == 1
    # The better-evidenced one survives — more citations give the validator and
    # anything downstream more to work with.
    assert merged[0].beat.evidence == (25, 65)


def test_distinct_events_are_not_merged_just_for_sharing_a_moment():
    """One transcript line can carry two people's actions, so shared evidence
    alone must not collapse them."""
    from app.services.beat_service import dedupe_beats

    merged = dedupe_beats(
        [
            _v("Kira shoots the mimic", actors=("Kira",), evidence=(25,)),
            _v("Bryn bars the door", actors=("Bryn",), evidence=(25,)),
        ]
    )

    assert len(merged) == 2


def test_the_same_actor_doing_two_things_at_different_moments_is_kept_twice():
    from app.services.beat_service import dedupe_beats

    merged = dedupe_beats(
        [
            _v("Kira picks the lock", evidence=(25,), t=25),
            _v("Kira splits the gold", evidence=(900,), t=900),
        ]
    )

    assert len(merged) == 2


def test_dedupe_keeps_a_beat_that_matches_nothing():
    from app.services.beat_service import dedupe_beats

    only = [_v("Kira picks the lock")]
    assert dedupe_beats(only) == only


def test_dedupe_is_a_no_op_on_a_single_pass():
    """A single pass has no duplicates to find, so nothing may be lost —
    an over-eager merge here would silently drop events for every user who
    never enabled a second pass."""
    from app.services.beat_service import dedupe_beats

    beats = [
        _v("Kira picks the lock", evidence=(25,), t=25),
        _v("Bryn watches the corridor", actors=("Bryn",), evidence=(40,), t=40),
        _v("Kira splits the gold", evidence=(900,), t=900),
    ]

    assert dedupe_beats(beats) == beats


# ── Did compose introduce anyone unverified? (#334) ──────────────────────────


def _ok(summary, actors=("Kira",), t=25):
    from app.services.beat_service import Beat, BeatValidation

    return BeatValidation(
        beat=Beat(
            t_start=t,
            t_end=t + 10,
            actors=tuple(actors),
            kind="other",
            summary=summary,
            evidence=(t,),
        )
    )


def test_an_invented_person_is_flagged():
    from app.services.beat_service import unsupported_sentences

    validations = [_ok("Kira disarmed the rune trap")]
    summary = (
        "Afterward, the party met Elyndra, a hooded stranger with a hidden agenda."
    )

    findings = unsupported_sentences(validations, IDENTITIES, summary)

    assert len(findings) == 1
    sentence, reason = findings[0]
    assert "Elyndra" in sentence
    assert "Elyndra" in reason


def test_a_multi_word_invented_name_is_flagged_as_one_candidate():
    from app.services.beat_service import unsupported_sentences

    validations = [_ok("Kira disarmed the rune trap")]
    summary = "Baron Thaddeus offered the party a reward for their discretion."

    findings = unsupported_sentences(validations, IDENTITIES, summary)

    assert len(findings) == 1
    assert findings[0][0].startswith("Baron Thaddeus")


def test_a_gm_narrated_npc_named_in_a_beat_summary_is_not_flagged():
    """The important false-positive guard: the beat validator accepts an NPC
    the GM names in a cited line without ever adding them to `actors` (see
    test_an_npc_named_by_the_gm_is_accepted above) — the critic must not then
    call that same name invented just because it is not a listed actor."""
    from app.services.beat_service import unsupported_sentences

    validations = [_ok("Vex the archivist emerged from the vault", actors=())]
    summary = "Vex the archivist stepped forward and greeted the party."

    assert unsupported_sentences(validations, IDENTITIES, summary) == []


def test_a_player_character_from_the_identity_set_is_not_flagged():
    from app.services.beat_service import unsupported_sentences

    validations = [_ok("Kira disarmed the rune trap")]
    summary = "Kira carefully disarmed the trap guarding the shrine door."

    assert unsupported_sentences(validations, IDENTITIES, summary) == []


def test_a_possessive_form_of_a_known_name_is_not_flagged():
    from app.services.beat_service import unsupported_sentences

    validations = [_ok("Kira disarmed the rune trap")]
    summary = "Kira's caution kept the party alive."

    assert unsupported_sentences(validations, IDENTITIES, summary) == []


@pytest.mark.parametrize(
    "summary",
    [
        "The party pressed on toward the shrine.",
        "Meanwhile, the group regrouped outside the vault.",
    ],
)
def test_a_sentence_initial_common_word_is_not_flagged(summary):
    from app.services.beat_service import unsupported_sentences

    assert unsupported_sentences([], IDENTITIES, summary) == []


def test_a_bare_single_letter_capital_is_not_treated_as_a_name():
    from app.services.beat_service import unsupported_sentences

    validations = [_ok("Kira disarmed the rune trap")]
    summary = 'Kira said, "I will handle this myself."'

    assert unsupported_sentences(validations, IDENTITIES, summary) == []


def test_empty_summary_is_never_flagged():
    from app.services.beat_service import unsupported_sentences

    validations = [_ok("Kira disarmed the rune trap")]

    assert unsupported_sentences(validations, IDENTITIES, "") == []
    assert unsupported_sentences(validations, IDENTITIES, "   ") == []


def test_no_verified_beats_does_not_crash_or_flag_ordinary_prose():
    """A beat that failed validation contributes nothing to the allowed set —
    this must not crash, and ordinary prose naming nobody new must not be
    flagged just because there was nothing verified to check it against."""
    from app.services.beat_service import BeatValidation, unsupported_sentences

    bad = BeatValidation(
        beat=_ok("Bryn wrestles the kraken", actors=("Bryn",), t=90).beat,
        problems=("'Bryn' did not speak any cited line",),
    )
    summary = "The party regrouped and pressed on toward the shrine."

    assert unsupported_sentences([bad], IDENTITIES, summary) == []
    assert unsupported_sentences([], IDENTITIES, summary) == []


def test_the_critic_never_alters_the_summary():
    from app.services.beat_service import unsupported_sentences

    validations = [_ok("Kira disarmed the rune trap")]
    summary = "Afterward, the party met Elyndra, a hooded stranger."

    unsupported_sentences(validations, IDENTITIES, summary)

    assert summary == "Afterward, the party met Elyndra, a hooded stranger."


# ── A verified beat outranks an unverified duplicate (#333) ──────────────────
#
# `dedupe_beats` kept whichever duplicate had more citations, with no reference
# to the verdict — and `gather_validated_beats` validates each pass *before*
# merging, so both sides already carry one. A second-pass beat citing the same
# real line plus one hallucinated stamp therefore beat a clean single-citation
# beat, and since `render_beats_for_compose` skips failing beats, the event
# disappeared from the summary having been both correctly extracted and
# correctly checked.


def _flagged(summary, actors=("Kira",), evidence=(25,), t=25, problems=("bad",)):
    from app.services.beat_service import Beat, BeatValidation

    return BeatValidation(
        beat=Beat(
            t_start=t,
            t_end=t + 10,
            actors=tuple(actors),
            kind="other",
            summary=summary,
            evidence=tuple(evidence),
        ),
        problems=tuple(problems),
    )


def test_a_verified_beat_survives_a_better_cited_unverified_duplicate():
    """More citations are only better when they are real."""
    from app.services.beat_service import dedupe_beats

    clean = _v("Kira disarmed the rune trap", evidence=(25,))
    # Same event, one extra citation — which is the hallucinated one.
    hallucinating = _flagged(
        "Kira disarmed the rune trap", evidence=(25, 25200), problems=("bogus cite",)
    )

    [survivor] = dedupe_beats([clean, hallucinating])

    assert survivor is clean
    assert survivor.ok


def test_order_does_not_decide_which_duplicate_survives():
    """The verified one wins whichever pass produced it."""
    from app.services.beat_service import dedupe_beats

    clean = _v("Kira disarmed the rune trap", evidence=(25,))
    hallucinating = _flagged(
        "Kira disarmed the rune trap", evidence=(25, 25200), problems=("bogus cite",)
    )

    [survivor] = dedupe_beats([hallucinating, clean])

    assert survivor is clean


def test_between_two_verified_duplicates_the_better_cited_one_wins():
    """The original rule still applies once the verdicts match — more real
    citations give the validator and any later check more to work with."""
    from app.services.beat_service import dedupe_beats

    thin = _v("Kira disarmed the rune trap", evidence=(25,))
    rich = _v("Kira disarmed the rune trap", evidence=(25, 65))

    [survivor] = dedupe_beats([thin, rich])

    assert survivor is rich


def test_between_two_unverified_duplicates_the_better_cited_one_wins():
    """Neither is usable, but the record should keep the more informative one."""
    from app.services.beat_service import dedupe_beats

    thin = _flagged("Kira fought a dragon", evidence=(25,))
    rich = _flagged("Kira fought a dragon", evidence=(25, 65))

    [survivor] = dedupe_beats([thin, rich])

    assert survivor is rich


# ── extract_beats, actually invoked (#332) ───────────────────────────────────
#
# Every test in the suite monkeypatches this function out, and the doubles
# return pre-parsed dicts — so the parsing it exists to do had no coverage at
# all. "Tests cover a well-formed response, a malformed one, and a truncated
# one" was met one layer down at the transport, never here.


def _extract_payload(monkeypatch, raw: str):
    """Make generate_structured_text return *raw* verbatim."""

    async def _fake(*args, **kwargs):
        return raw

    from app.services import llm_service

    monkeypatch.setattr(llm_service, "generate_structured_text", _fake)
    return _fake


_ONE_BEAT = (
    '{"beats":[{"t_start":"00:00:25","t_end":"00:01:05","actors":["Kira"],'
    '"type":"decision","summary":"Kira disarmed the rune trap",'
    '"evidence":["00:00:25"],"narrated":false}]}'
)


async def test_extract_beats_parses_a_well_formed_response(monkeypatch):
    from app.services.beat_service import extract_beats

    _extract_payload(monkeypatch, _ONE_BEAT)
    beats = await extract_beats(
        "prompt", target=_target("http://llm.local", api_key="", model="m")
    )

    assert len(beats) == 1
    assert beats[0]["summary"] == "Kira disarmed the rune trap"


async def test_extract_beats_returns_empty_on_unparseable_output(monkeypatch):
    """One barren window must not fail a whole session."""
    from app.services.beat_service import extract_beats

    _extract_payload(monkeypatch, "I'm sorry, I can't help with that.")
    assert (
        await extract_beats(
            "prompt", target=_target("http://llm.local", api_key="", model="m")
        )
        == []
    )


async def test_extract_beats_returns_empty_when_there_is_no_beats_key(monkeypatch):
    from app.services.beat_service import extract_beats

    _extract_payload(monkeypatch, '{"events": []}')
    assert (
        await extract_beats(
            "prompt", target=_target("http://llm.local", api_key="", model="m")
        )
        == []
    )


async def test_a_repaired_response_reports_the_schema_was_not_enforced(monkeypatch):
    """A grammar-constrained endpoint cannot emit malformed JSON. If repair was
    needed, the schema was not applied — and #281 is the reason that has to be
    visible rather than inferred from a green test."""
    from app.services.beat_service import extract_beats

    # Truncated mid-object: the tolerant parser recovers the complete first beat
    # and drops the partial second one.
    truncated = _ONE_BEAT.rstrip("]}") + ',{"t_start":"00:02:00","sum'
    _extract_payload(monkeypatch, truncated)

    noted = []
    beats = await extract_beats(
        "prompt",
        target=_target("http://llm.local", api_key="", model="m"),
        on_repair=lambda: noted.append(True),
    )

    assert noted == [True]
    assert len(beats) == 1


async def test_a_clean_response_does_not_report_degradation(monkeypatch):
    """The flag must mean "the grammar was not enforced", not "we checked"."""
    from app.services.beat_service import extract_beats

    _extract_payload(monkeypatch, _ONE_BEAT)

    noted = []
    await extract_beats(
        "prompt",
        target=_target("http://llm.local", api_key="", model="m"),
        on_repair=lambda: noted.append(True),
    )

    assert noted == []


# ── Timestamp anchors back into the transcript (#334) ────────────────────────


def test_anchors_point_at_the_first_cited_line():
    """A GM checking the summary jumps to where it was actually said, and the
    anchor is built from a citation the validator already confirmed — so it
    cannot point at a line nobody spoke."""
    from app.services.beat_service import render_summary_anchors_with_people

    [result] = validate_beats(
        [_beat(evidence=["00:00:25", "00:01:05"])], TRANSCRIPT, IDENTITIES
    )

    assert render_summary_anchors_with_people([result]) == [
        ("00:00:25", "Kira disarmed the rune trap", ("Kira",))
    ]


def test_anchors_are_chronological():
    from app.services.beat_service import render_summary_anchors_with_people

    results = validate_beats(
        [
            _beat(
                t_start="00:03:15",
                t_end="00:03:15",
                evidence=["00:03:15"],
                narrated=True,
                summary="Kira spotted a second trap",
            ),
            _beat(evidence=["00:00:25"]),
        ],
        TRANSCRIPT,
        IDENTITIES,
    )

    assert [t for t, *_ in render_summary_anchors_with_people(results)] == [
        "00:00:25",
        "00:03:15",
    ]


def test_an_unverified_beat_gets_no_anchor():
    """An anchor invites a GM to go and look. Sending them to a timestamp for an
    event the validator rejected spends their trust on the one claim already
    known to be unsupported — those stay visible, with reasons, on the runs API.
    """
    from app.services.beat_service import render_summary_anchors_with_people

    results = validate_beats(
        [_beat(evidence=["00:00:25"]), _beat(actors=["Bryn"], evidence=["00:00:25"])],
        TRANSCRIPT,
        IDENTITIES,
    )

    assert len([r for r in results if not r.ok]) == 1
    assert len(render_summary_anchors_with_people(results)) == 1


# ── Beats gathered across passes reach compose in order (#566) ────────────────
#
# `validate_beats` sorts one pass; `dedupe_beats` returns in list order; and
# `gather_validated_beats` merges as `validations + new`. So a two-pass run —
# which is every run, since `MIN_BEAT_EXTRACTION_PASSES` is 2 — handed compose
# pass one's beats followed by pass two's, while `COMPOSE_SYSTEM_PROMPT` told
# the model they were "already in chronological order". These pin the ordering
# at the two places a caller cannot skip.


def test_render_sorts_beats_that_reach_it_out_of_order():
    """The list arriving unsorted is the bug; rendering it unsorted was the harm.

    Deliberately asserted through `render_beats_for_compose` rather than through
    a sort helper: the rendering is what the model reads, so this is the claim
    `COMPOSE_SYSTEM_PROMPT` makes on the pipeline's behalf.
    """
    first_pass = [
        _v("Kira picks the lock", evidence=(25,), t=25),
        _v("Kira splits the gold", evidence=(900,), t=900),
    ]
    second_pass = [
        _v("Bryn watches the corridor", actors=("Bryn",), evidence=(400,), t=400),
        _v("Bryn bars the door", actors=("Bryn",), evidence=(1200,), t=1200),
    ]

    rendered = render_beats_for_compose(first_pass + second_pass).splitlines()

    assert [line.split(": ", 1)[1] for line in rendered] == [
        "Kira picks the lock",
        "Bryn watches the corridor",
        "Kira splits the gold",
        "Bryn bars the door",
    ]


def test_in_time_order_leaves_the_caller_s_list_alone():
    """Ordering is a view for the reader, not a mutation of the caller's list."""
    from app.services.beat_service import in_time_order

    given = [_v("later", t=900, evidence=(900,)), _v("earlier", t=25, evidence=(25,))]

    ordered = in_time_order(given)

    assert [r.beat.summary for r in ordered] == ["earlier", "later"]
    assert [r.beat.summary for r in given] == ["later", "earlier"]


def test_the_dropped_event_check_still_works_on_a_sorted_list():
    """`unrepresented_beats` and its reminder read the same list compose reads,
    so sorting it must not change which events they call missing."""
    from app.services.beat_service import (
        in_time_order,
        render_missing_beats_reminder,
        unrepresented_beats,
    )

    validations = [
        _v("Kira picks the lock on the iron strongbox", evidence=(900,), t=900),
        _v(
            "Kira follows the tracks to a corridor of clay amphora",
            evidence=(25,),
            t=25,
        ),
    ]
    prose = "Kira picked the lock on the strongbox and found a pile of coins."

    missing = unrepresented_beats(in_time_order(validations), prose)

    assert [b.summary for b in missing] == [
        "Kira follows the tracks to a corridor of clay amphora"
    ]
    reminder = render_missing_beats_reminder(missing)
    assert "corridor of clay amphora" in reminder
    assert "strongbox" not in reminder


# ── A sentence's first word is grammar, not a name (#567) ────────────────────
#
# The critic reported "Early", "Fortunately", "Undeterred", "Continuing",
# "Ahead", "Getting", "Whatever", "Among" and "Rounding" as invented people on
# real runs, because a capitalised word outside the closed name set looked like
# one. English capitalises the first word of every sentence, so that position
# carries no information at all.


@pytest.mark.parametrize(
    "opener",
    [
        "Early",
        "Fortunately",
        "Undeterred",
        "Continuing",
        "Ahead",
        "Getting",
        "Whatever",
        "Among",
        "Rounding",
        "Meanwhile",
    ],
)
def test_a_sentence_opening_adverb_is_not_a_person(opener):
    from app.services.beat_service import unsupported_sentences

    validations = [_ok("Kira disarmed the rune trap")]
    summary = f"{opener} the party pressed on toward the shrine."

    assert unsupported_sentences(validations, IDENTITIES, summary) == []


def test_a_summary_of_nothing_but_openers_reports_nothing():
    """The shape of a real composed summary that produced nine findings."""
    from app.services.beat_service import unsupported_sentences

    validations = [_ok("Kira disarmed the rune trap")]
    summary = (
        "Fortunately the rune trap gave way before anyone was hurt. "
        "Meanwhile the rest of the party searched the antechamber. "
        "Undeterred they pressed on into the dark."
    )

    assert unsupported_sentences(validations, IDENTITIES, summary) == []


def test_an_unknown_name_used_mid_sentence_is_still_flagged():
    """The finding this check exists for: a name nothing accounts for, in the
    position where capitalisation actually means something."""
    from app.services.beat_service import unsupported_sentences

    validations = [_ok("Kira disarmed the rune trap")]
    summary = "The party was met at the gate by Elyndra, who said nothing."

    findings = unsupported_sentences(validations, IDENTITIES, summary)

    assert len(findings) == 1
    assert "Elyndra" in findings[0][1]


def test_a_name_the_summary_uses_mid_sentence_is_flagged_where_it_opens_one():
    """One mid-sentence use vouches for the word everywhere else in the summary.

    Without that, an invented NPC would only have to start a sentence to become
    invisible — and composed prose names a person it has just introduced again.
    """
    from app.services.beat_service import unsupported_sentences

    validations = [_ok("Kira disarmed the rune trap")]
    summary = (
        "The party was met at the gate by Elyndra. "
        "Elyndra offered them a bargain they refused."
    )

    findings = unsupported_sentences(validations, IDENTITIES, summary)

    assert len(findings) == 2
    assert all("Elyndra" in reason for _, reason in findings)


def test_a_known_name_opening_a_sentence_is_accepted_as_known():
    """Set aside is not the same as recognised, and the difference shows in the
    tail: "Kira" opening a sentence is a name the caller knows, so the run is
    read whole rather than reported as a bare "Stormhold"."""
    from app.services.beat_service import _capitalised_names, unsupported_sentences

    validations = [_ok("Kira disarmed the rune trap")]
    summary = "Kira Stormhold disarmed the trap guarding the shrine door."

    assert _capitalised_names(
        "Kira Stormhold disarmed the trap.", vouched=frozenset({"kira"})
    ) == ["Kira Stormhold"]
    # With nothing vouching for it, only the tail of the run is a candidate.
    assert _capitalised_names("Kira Stormhold disarmed the trap.") == ["Stormhold"]
    findings = unsupported_sentences(validations, IDENTITIES, summary)
    assert len(findings) == 1
    assert "Kira Stormhold" in findings[0][1]


# ── An answer mistaken for an event (#584) ────────────────────────────────────
#
# Every summariser tried on one real session put the party in a place the whole
# session was about them being teleported away from, because a *verified* beat
# said so: the GM had answered "where were we before?" in the present tense, and
# the validator's checks — was the line spoken, did the actor speak it — all
# passed. The transcript below is the same shape, entirely invented.


ANSWER_TRANSCRIPT = "\n".join(
    [
        "[00:41:02] GM: One of those marks is close to where you were before "
        "you went underground.",
        "[00:41:14] Kira: We were at Pellhaven, right?",
        "[00:41:19] GM: No, you were not at Pellhaven.",
        "[00:41:24] Kira: The one with all the goats?",
        "[00:41:27] GM: No.",
        "[00:41:31] Bryn: Fetterlow.",
        "[00:41:35] GM: You're at Duskhollow Keep.",
        "[00:41:52] Kira: Then we are nine days from anywhere.",
    ]
)

# Two turns separate the question from the answer, which is why the lookback is
# lines rather than "the line immediately before".
ANSWER_BEAT = {
    "t_start": "00:41:35",
    "t_end": "00:41:35",
    "actors": [],
    "type": "reveal",
    "summary": "The party is currently at Duskhollow Keep.",
    "evidence": ["00:41:35"],
}


def test_the_validator_still_accepts_the_answer_shaped_beat():
    """The premise, pinned first: nothing here is a validation failure.

    If this ever starts failing, ``answer_shaped_beats`` has stopped being the
    thing that notices #584 and the validator has taken on a check it cannot
    make from the text — which is the change to argue about, not to discover.
    """
    validations = validate_beats([ANSWER_BEAT], ANSWER_TRANSCRIPT, IDENTITIES)

    assert [r.problems for r in validations] == [()]
    assert render_beats_for_compose(validations)


def test_a_beat_citing_only_a_short_gm_reply_after_a_question_is_reported():
    validations = validate_beats([ANSWER_BEAT], ANSWER_TRANSCRIPT, IDENTITIES)

    findings = beat_service.answer_shaped_beats(
        validations, ANSWER_TRANSCRIPT, IDENTITIES
    )

    assert len(findings) == 1
    beat, reason = findings[0]
    assert beat.summary == ANSWER_BEAT["summary"]
    # The question it may be answering, so the reason is checkable.
    assert "00:41:24" in reason


def test_reporting_an_answer_shaped_beat_never_rejects_it():
    """The whole design decision, as a test: this is an observation, not a check.

    A ``problems`` entry keeps a beat out of compose and out of the anchors, so a
    false positive would delete a real event from the summary — the trade #333
    exists to refuse. See ``answer_shaped_beats`` for why the heuristic is not
    trusted with that.
    """
    validations = validate_beats([ANSWER_BEAT], ANSWER_TRANSCRIPT, IDENTITIES)
    before = list(validations)

    beat_service.answer_shaped_beats(validations, ANSWER_TRANSCRIPT, IDENTITIES)

    assert validations == before
    assert all(r.ok for r in validations)
    assert all(not r.problems for r in validations)


def test_a_gm_line_naming_the_actor_is_reported_the_same_way():
    """Crediting the GM with the answer does not exempt it.

    The GM spoke the cited line, so this beat is grounded by the ordinary rule
    and reaches compose exactly like the actor-less form.
    """
    validations = validate_beats(
        [{**ANSWER_BEAT, "actors": [GM_LABEL]}], ANSWER_TRANSCRIPT, IDENTITIES
    )

    assert all(r.ok for r in validations)
    assert (
        len(
            beat_service.answer_shaped_beats(validations, ANSWER_TRANSCRIPT, IDENTITIES)
        )
        == 1
    )


def test_a_beat_citing_a_players_own_line_is_left_alone():
    """A player describing their action is the ordinary evidence for an event."""
    beat = {
        **ANSWER_BEAT,
        "summary": "The party worked out how far they had been moved.",
        "evidence": ["00:41:35", "00:41:52"],
    }
    validations = validate_beats([beat], ANSWER_TRANSCRIPT, IDENTITIES)

    assert (
        beat_service.answer_shaped_beats(validations, ANSWER_TRANSCRIPT, IDENTITIES)
        == []
    )


NARRATION_TRANSCRIPT = "\n".join(
    [
        "[00:10:00] Kira: Can I get over the wall before it closes?",
        "[00:10:04] GM: Roll it.",
        "[00:10:12] Kira: Nineteen.",
        "[00:10:20] GM: Kira is over the wall and the gate slams shut behind her.",
    ]
)


def test_a_gm_narrating_an_event_after_a_question_is_left_alone():
    """The common case the heuristic must not touch.

    The GM answers "can I?" with "roll it" and then narrates the result. That is
    a real event, cited from a real GM line, a couple of lines after a player's
    question — and it survives only because narration is longer than a reply.
    """
    beat = {
        "t_start": "00:10:20",
        "t_end": "00:10:20",
        "actors": ["Kira"],
        "type": "travel",
        "summary": "Kira got over the wall before the gate shut.",
        "evidence": ["00:10:20"],
        "narrated": True,
    }
    validations = validate_beats([beat], NARRATION_TRANSCRIPT, IDENTITIES)

    assert all(r.ok for r in validations)
    assert (
        beat_service.answer_shaped_beats(validations, NARRATION_TRANSCRIPT, IDENTITIES)
        == []
    )


def test_a_short_gm_line_with_no_question_behind_it_is_left_alone():
    transcript = "\n".join(
        [
            "[00:20:00] Kira: I put my shoulder to the door.",
            "[00:20:06] Bryn: I am right behind her.",
            "[00:20:11] GM: The door gives.",
        ]
    )
    beat = {
        "t_start": "00:20:11",
        "t_end": "00:20:11",
        "actors": [],
        "type": "other",
        "summary": "The door gave way.",
        "evidence": ["00:20:11"],
    }
    validations = validate_beats([beat], transcript, IDENTITIES)

    assert beat_service.answer_shaped_beats(validations, transcript, IDENTITIES) == []


def test_a_question_further_back_than_the_lookback_is_not_reached():
    """Honest about the reach: this catches one surface shape, not the defect.

    The same falsehood with the question five turns back gets through, which is
    why the extraction prompt is the fix and this is only the measurement.
    """
    padded = ANSWER_TRANSCRIPT.replace(
        "[00:41:31] Bryn: Fetterlow.",
        "[00:41:29] Bryn: Fetterlow.\n"
        "[00:41:31] Bryn: Or the one with the bridge.\n"
        "[00:41:33] Kira: It had a bridge.",
    )
    validations = validate_beats([ANSWER_BEAT], padded, IDENTITIES)

    assert all(r.ok for r in validations)
    assert beat_service.answer_shaped_beats(validations, padded, IDENTITIES) == []


def test_an_already_flagged_beat_is_not_reported_twice():
    """It never reaches compose, so there is nothing to add about it."""
    beat = {**ANSWER_BEAT, "actors": ["Vex"]}
    validations = validate_beats([beat], ANSWER_TRANSCRIPT, IDENTITIES)

    assert not validations[0].ok
    assert (
        beat_service.answer_shaped_beats(validations, ANSWER_TRANSCRIPT, IDENTITIES)
        == []
    )


def test_the_gms_own_label_is_used_rather_than_the_default():
    """A table whose GM is labelled something else is checked the same way."""
    identities = [
        SpeakerIdentity(owner_id="1", label="Nix", role="gm", display_name="Nix"),
        SpeakerIdentity(
            owner_id="2",
            label="Kira",
            role="player",
            display_name="ash",
            character_name="Kira",
        ),
    ]
    transcript = ANSWER_TRANSCRIPT.replace("] GM:", "] Nix:")
    validations = validate_beats([ANSWER_BEAT], transcript, identities)

    assert (
        len(beat_service.answer_shaped_beats(validations, transcript, identities)) == 1
    )
    # Under the default label the same lines are nobody's narration, so the
    # short-reply rule cannot apply and nothing is reported.
    assert beat_service.answer_shaped_beats(validations, transcript, IDENTITIES) == []


@pytest.mark.parametrize(
    "validations,transcript",
    [([], ANSWER_TRANSCRIPT), (None, ANSWER_TRANSCRIPT), ([], ""), (None, "")],
)
def test_nothing_to_check_is_not_an_error(validations, transcript):
    assert beat_service.answer_shaped_beats(validations, transcript, IDENTITIES) == []


# ── The same check, against the transcript the table actually spoke (#584) ────
#
# The pipeline prompts from the *compacted* transcript (``compact_transcript``,
# #341), where a speaker's consecutive lines become one line carrying the run's
# first stamp. Every test above is written on a transcript with nothing to
# compact, which is why they all passed while the run that motivated the check
# reported nothing: in the compacted view a GM answering in three short bursts is
# one thirty-word line, and the word-count bound that gives this predicate its
# precision cannot fire on it.


BURSTS_TRANSCRIPT = "\n".join(
    [
        "[00:41:02] GM: One of those marks is close to where you were before "
        "you went underground.",
        "[00:41:14] Kira: We were at Pellhaven, right?",
        "[00:41:19] GM: No, you were not at Pellhaven.",
        "[00:41:24] Kira: The one with all the goats?",
        "[00:41:27] GM: No.",
        "[00:41:31] Bryn: Fetterlow.",
        "[00:41:35] GM: You're at Duskhollow Keep.",
        "[00:41:38] GM: Not the goats.",
        "[00:41:41] GM: Nowhere near it.",
    ]
)

# The beat cites the merged run's stamp, because that is the only stamp the
# compacted transcript offers and the validator resolves citations against it.
BURSTS_BEAT = {
    "t_start": "00:41:35",
    "t_end": "00:41:41",
    "actors": [],
    "type": "reveal",
    "summary": "The party is currently at Duskhollow Keep.",
    "evidence": ["00:41:35"],
}


def _compacted(transcript: str) -> str:
    """The real compactor, never a stand-in for it.

    This check and ``compact_transcript`` have to agree about what a line is, so
    the test runs the pipeline's own function over the fixture rather than
    hand-writing what it thinks the merge looks like.
    """
    from app.services.transcript_assembly import compact_transcript

    return compact_transcript(transcript)


def test_a_gm_answering_in_three_short_bursts_reads_as_one_long_line():
    """The premise of #584, pinned before the fix that depends on it.

    Three replies of three or four words each become one line of ten, so the
    "short enough to be a reply" bound cannot fire — and the whole exchange is
    invisible to a check that only sees the compacted text.
    """
    compacted = _compacted(BURSTS_TRANSCRIPT)
    merged = [line for line in compacted.splitlines() if "Duskhollow" in line]

    assert len(merged) == 1
    assert merged[0].startswith("[00:41:35] GM:")
    assert (
        len(merged[0].split(": ", 1)[1].split()) > beat_service._ANSWER_REPLY_MAX_WORDS
    )

    validations = validate_beats([BURSTS_BEAT], compacted, IDENTITIES)

    assert all(r.ok for r in validations)
    assert beat_service.answer_shaped_beats(validations, compacted, IDENTITIES) == []


def test_the_raw_lines_behind_a_merged_run_are_what_gets_checked():
    """The fix: the cited stamp resolves to the run of raw lines it stands for.

    Each of those raw lines is a reply, and a player asked a question three raw
    lines before the first of them — which is the shape, and it is only visible
    here.
    """
    compacted = _compacted(BURSTS_TRANSCRIPT)
    validations = validate_beats([BURSTS_BEAT], compacted, IDENTITIES)

    findings = beat_service.answer_shaped_beats(
        validations, compacted, IDENTITIES, raw_transcript=BURSTS_TRANSCRIPT
    )

    assert len(findings) == 1
    beat, reason = findings[0]
    assert beat.summary == BURSTS_BEAT["summary"]
    # The raw question's own stamp, so a GM looking it up finds the line.
    assert "00:41:24" in reason


def test_a_question_with_one_more_remark_after_it_is_still_a_question():
    """The other thing compaction hides: what a line ends with.

    "The one with all the goats?" followed by the same player saying one more
    thing is a merged line that does not end in a question mark, so the lookback
    finds no question and the beat is never considered.
    """
    raw = "\n".join(
        [
            "[00:41:02] GM: One of those marks is close to where you were before "
            "you went underground.",
            "[00:41:14] Kira: We were at Pellhaven, right?",
            "[00:41:19] GM: No, you were not at Pellhaven.",
            "[00:41:24] Kira: The one with all the goats?",
            "[00:41:26] Kira: I liked those goats.",
            "[00:41:31] Bryn: Fetterlow.",
            "[00:41:35] GM: You're at Duskhollow Keep.",
        ]
    )
    compacted = _compacted(raw)
    assert "goats? I liked those goats." in compacted

    beat = {**BURSTS_BEAT, "t_end": "00:41:35"}
    validations = validate_beats([beat], compacted, IDENTITIES)
    assert all(r.ok for r in validations)

    assert beat_service.answer_shaped_beats(validations, compacted, IDENTITIES) == []
    findings = beat_service.answer_shaped_beats(
        validations, compacted, IDENTITIES, raw_transcript=raw
    )
    assert len(findings) == 1
    assert "00:41:24" in findings[0][1]


def test_a_reply_filed_with_the_gms_narration_is_left_alone():
    """Every raw line in the run has to be reply-shaped, not just one of them.

    The beat cites a run in which the GM answered and then narrated, and there is
    nothing in the citation to say which of the two the beat was drawn from.
    Reporting it would cry wolf over the narration, and the false positive is the
    error this check refuses to make — see ``answer_shaped_beats``.
    """
    raw = "\n".join(
        [
            "[00:41:24] Kira: The one with all the goats?",
            "[00:41:27] GM: No.",
            "[00:41:31] GM: You're at Duskhollow Keep, and the gate behind you "
            "has already closed.",
        ]
    )
    compacted = _compacted(raw)
    beat = {
        **BURSTS_BEAT,
        "t_start": "00:41:27",
        "t_end": "00:41:31",
        "evidence": ["00:41:27"],
    }
    validations = validate_beats([beat], compacted, IDENTITIES)

    assert all(r.ok for r in validations)
    assert (
        beat_service.answer_shaped_beats(
            validations, compacted, IDENTITIES, raw_transcript=raw
        )
        == []
    )


def test_a_raw_transcript_with_nothing_to_compact_changes_nothing():
    """The fixtures above this section have no runs in them, and must not care.

    Passing the raw text where it equals the compacted text has to give the same
    answer as passing none, or every test written before #584 was measuring a
    different function from the one that runs.
    """
    validations = validate_beats([ANSWER_BEAT], ANSWER_TRANSCRIPT, IDENTITIES)

    assert _compacted(ANSWER_TRANSCRIPT) == ANSWER_TRANSCRIPT
    assert beat_service.answer_shaped_beats(
        validations, ANSWER_TRANSCRIPT, IDENTITIES, raw_transcript=ANSWER_TRANSCRIPT
    ) == beat_service.answer_shaped_beats(validations, ANSWER_TRANSCRIPT, IDENTITIES)


def test_two_speakers_in_one_second_do_not_lose_their_lines():
    """Why the raw lines are aligned by speaker rather than by stamp arithmetic.

    Both speak in the same second, so "from this stamp up to the next one" is an
    empty range for the first of them — and a beat citing it would silently stop
    being checked. On the one transcript this was measured against that is 4
    lines in 209.
    """
    raw = "\n".join(
        [
            "[00:41:24] Kira: The one with all the goats?",
            "[00:41:24] Bryn: Fetterlow.",
            "[00:41:27] GM: No.",
            "[00:41:29] GM: Duskhollow Keep.",
        ]
    )
    compacted = _compacted(raw)
    lines = beat_service.transcript_lines(compacted)
    spans = beat_service.merged_line_spans(lines, beat_service.transcript_lines(raw))

    # Kira's line covers itself, not nothing: "up to the next stamp" is an empty
    # range for it, and the GM's two lines are the run the last span holds.
    assert spans == [(0,), (1,), (2, 3)]

    beat = {
        **BURSTS_BEAT,
        "t_start": "00:41:27",
        "t_end": "00:41:29",
        "evidence": ["00:41:27"],
    }
    validations = validate_beats([beat], compacted, IDENTITIES)
    assert all(r.ok for r in validations)
    assert (
        len(
            beat_service.answer_shaped_beats(
                validations, compacted, IDENTITIES, raw_transcript=raw
            )
        )
        == 1
    )


def test_every_raw_line_belongs_to_exactly_one_merged_span():
    """The invariant, over a transcript that really does compact.

    ``compact_transcript`` partitions the lines, so the spans must too: a raw
    line in two spans would be word-counted twice, and one in none would be a
    line nothing checks.
    """
    raw = "\n".join(
        [
            "[00:00:01] GM: Fog to the waist and the wheel is dead still.",
            "[00:00:09] GM: The dykes are already over their marks.",
            "[00:00:14] Kira: How far up the gate post is it?",
            "[00:00:20] GM: Two hands above the winter line.",
            "[00:00:26] Bryn: That is wrong by a month.",
            "[00:00:31] Bryn: Something is holding it back.",
            "[00:01:04] Bryn: Or letting it in.",
        ]
    )
    compacted = beat_service.transcript_lines(_compacted(raw))
    raw_lines = beat_service.transcript_lines(raw)

    spans = beat_service.merged_line_spans(compacted, raw_lines)

    assert len(spans) == len(compacted)
    assert [index for span in spans for index in span] == list(range(len(raw_lines)))
    # The 30-second run cap splits Bryn: her third line is 38 seconds after the
    # run began, so it starts a new one rather than joining it.
    assert [len(span) for span in spans] == [2, 1, 1, 2, 1]


def test_an_unparseable_raw_transcript_falls_back_to_the_compacted_lines():
    """A caller with a raw transcript this module cannot read loses nothing.

    Reading no lines out of it would silently disable the check; the compacted
    lines are still lines, and each one still stands for itself.
    """
    validations = validate_beats([ANSWER_BEAT], ANSWER_TRANSCRIPT, IDENTITIES)

    findings = beat_service.answer_shaped_beats(
        validations,
        ANSWER_TRANSCRIPT,
        IDENTITIES,
        raw_transcript="a transcript with no timestamps in it at all",
    )

    assert len(findings) == 1


def test_the_ordered_line_list_and_the_index_agree():
    """One parse, two views. A line one can resolve the other must resolve too."""
    lines = beat_service.transcript_lines(ANSWER_TRANSCRIPT)
    index = build_transcript_index(ANSWER_TRANSCRIPT)

    assert [line.seconds for line in lines] == sorted(line.seconds for line in lines)
    assert sum(len(v) for v in index.values()) == len(lines)
    for line in lines:
        assert line in index[line.seconds]


# ── The extraction prompt's own rules ─────────────────────────────────────────
#
# A prompt's effect on a model cannot be asserted with a fake extractor: a fake
# does not read the prompt, so a test built on one would be asserting the fake.
# What *is* checkable is that the rule is briefed at all and that it reached the
# provider — the two ways it silently stops working. Both are structural rather
# than verbatim, so rewording the rule does not break them.


def _extract_rules() -> list[str]:
    _, _, rules = beat_service.EXTRACT_SYSTEM_PROMPT.partition("Rules:\n")
    return [rule.strip() for rule in rules.split("\n- ") if rule.strip()]


def test_the_extractor_is_told_that_an_answer_is_not_an_event():
    """#584: exactly one rule covers a GM line answering a player's question."""
    rules = _extract_rules()
    matching = [
        rule
        for rule in rules
        if "question" in rule.lower() and "answer" in rule.lower()
    ]

    assert len(matching) == 1, rules
    assert GM_LABEL in matching[0]


def test_the_rule_that_gm_lines_are_narration_is_still_there():
    """The #584 rule carves an exception out of this one; it must not replace it.

    A GM line is still narration and NPC dialogue, and a narrated action is
    still how a character gets credited for something they did off-mic.
    """
    rules = _extract_rules()

    assert any("narration" in rule and "NPC" in rule for rule in rules)
    assert any('"narrated": true' in rule for rule in rules)


def test_the_extractor_is_asked_for_specific_beats_from_the_cited_lines():
    """#1189: "<one sentence, plain past tense>" was honoured minimally, and the
    event log read as bare verbs. The shape line asks for who, what and the
    outcome; one rule asks for names, and ties every name to the cited lines,
    because validation checks citations and actors, not each noun."""
    shape, _, _ = beat_service.EXTRACT_SYSTEM_PROMPT.partition("Rules:\n")
    assert "one sentence, plain past tense>" not in shape
    assert "who did what" in shape

    [detail_rule] = [rule for rule in _extract_rules() if "specific" in rule]
    assert "cited lines" in detail_rule
    assert "rather than guess" in detail_rule
    # The example is placeholders, so there are no nouns in it to copy, and has
    # one actor, so there is no two-person shape to copy either.
    assert "<character>" in detail_rule
    assert "<NPC>" not in detail_rule
    # Whoever an action was done to stays out of 'actors', or the validator
    # rejects the beat for an actor who never spoke a cited line.
    assert "not added to 'actors'" in detail_rule


async def test_the_extraction_call_carries_the_prompt_that_holds_the_rules(monkeypatch):
    """The rule reaching the provider is a separate failure from it existing.

    Mocking ``generate_structured_text`` cannot catch a call that quietly sends
    a different system prompt, so this asserts on the request itself.
    """
    from app.services import llm_service
    from app.services.beat_service import extract_beats

    seen: dict = {}

    async def _fake(*args, **kwargs):
        seen.update(kwargs)
        return _ONE_BEAT

    monkeypatch.setattr(llm_service, "generate_structured_text", _fake)
    await extract_beats("prompt", target=_target("http://llm.local", model="m"))

    assert seen["system_prompt"] is beat_service.EXTRACT_SYSTEM_PROMPT
    assert seen["json_schema"] is beat_service.EXTRACT_SCHEMA


# ── A cited stamp inside a range line (#1189) ────────────────────────────────
#
# A range line ``[start-end]`` was being spoken for the whole range, but the index
# keys it by its start, and the model often cites its end or a moment inside it.
# Measured on a real session: a GM line [00:16:41-00:17:03] cited at 00:17:03,
# where a player's "Ok." starts, read as "'GM' did not speak any cited line"; and
# 00:53:24, inside a GM line [00:53:03-00:53:26], read as "not in the transcript".

RANGE_TRANSCRIPT = "\n".join(
    [
        "[00:16:30] Kira: What does the captain say?",
        "[00:16:41-00:17:03] GM: Captain Vell says the bridge is out and the Watch "
        "will not help you.",
        "[00:17:03] Bryn: Ok.",
        "[00:17:10] Kira: Then we go round by the ford.",
        "[00:53:03-00:53:26] GM: A troll guards the ford and demands a toll.",
        "[00:53:30] Bryn: I pay it.",
        "[00:54:00-00:54:20] Bryn: I keep talking while the troll counts the coins.",
        "[00:54:05] GM: The troll lets you pass.",
    ]
)


def _range_beat(**overrides):
    base = {
        "t_start": "00:53:24",
        "t_end": "00:53:24",
        "actors": [GM_LABEL],
        "type": "reveal",
        "summary": "A troll demanded a toll at the ford",
        "evidence": ["00:53:24"],
    }
    base.update(overrides)
    return base


def test_transcript_lines_carry_a_range_lines_end():
    lines = beat_service.transcript_lines(RANGE_TRANSCRIPT)
    assert (lines[1].seconds, lines[1].end) == (1001, 1023)
    assert lines[0].end is None and lines[0].last_second == lines[0].seconds
    # A range that runs backwards spans nothing.
    [backwards] = beat_service.transcript_lines("[00:00:40-00:00:25] GM: hm.")
    assert backwards.end is None


def test_a_stamp_inside_a_gm_range_grounds_the_gm_and_cites_its_start():
    [result] = validate_beats([_range_beat()], RANGE_TRANSCRIPT, IDENTITIES)

    assert result.ok, result.problems
    assert result.beat.evidence == (parse_timestamp("00:53:03"),)
    assert result.repairs == (
        "cited 00:53:24 inside the GM line 00:53:03-00:53:26; cited its start",
    )
    # 00:53:24 is a moment the line covers, so the beat's own range is
    # consistent and is not moved.
    assert result.beat.t_start == parse_timestamp("00:53:24")
    assert result.beat.narrated


def test_a_beat_placed_elsewhere_re_anchors_to_the_range_lines_start():
    [result] = validate_beats(
        [_range_beat(t_start="00:10:00", t_end="00:10:00")],
        RANGE_TRANSCRIPT,
        IDENTITIES,
    )
    assert result.ok, result.problems
    assert result.beat.t_start == parse_timestamp("00:53:03")
    assert any("re-anchored" in r for r in result.repairs)


def test_the_event_log_jumps_to_the_start_of_the_resolved_line():
    validations = validate_beats([_range_beat()], RANGE_TRANSCRIPT, IDENTITIES)
    [entry] = beat_service.render_event_log(validations)
    assert entry.timestamp == "00:53:03"


def test_an_end_stamp_on_a_players_line_grounds_the_gm_and_keeps_the_player():
    [result] = validate_beats(
        [
            _range_beat(
                t_start="00:17:03",
                t_end="00:17:03",
                summary="Captain Vell said the bridge was out",
                evidence=["00:17:03"],
            )
        ],
        RANGE_TRANSCRIPT,
        IDENTITIES,
    )
    assert result.ok, result.problems
    # Both lines: the player's line the stamp starts, and the GM's it ends.
    assert set(result.beat.evidence) == {
        parse_timestamp("00:17:03"),
        parse_timestamp("00:16:41"),
    }
    assert result.repairs == (
        "cited 00:17:03 inside the GM line 00:16:41-00:17:03; cited its start as well",
    )
    # The stamp names Bryn's line, so it is not the GM narrating alone.
    assert not result.beat.narrated


def test_an_overlapping_range_is_not_added_when_the_cited_line_grounds_the_actor():
    # Overlap is what a range means, so a stamp starting one line inside another
    # is common; the other line is only cited when it grounds someone.
    [result] = validate_beats(
        [
            _range_beat(
                t_start="00:17:03",
                t_end="00:17:03",
                actors=["Bryn"],
                summary="Bryn agreed",
                evidence=["00:17:03"],
            )
        ],
        RANGE_TRANSCRIPT,
        IDENTITIES,
    )
    assert result.ok, result.problems
    assert result.beat.evidence == (parse_timestamp("00:17:03"),)
    assert result.repairs == ()


def test_a_stamp_inside_a_players_range_credited_to_the_gm_is_still_rejected(
    monkeypatch,
):
    # 00:54:10 is inside Bryn's range and starts no line: it resolves to Bryn,
    # and the GM's 00:54:05 line is a different line that it does not name.
    # The GM's neighbouring line is a separate check, off here.
    monkeypatch.setattr(beat_service, "GM_NEIGHBOUR_SECONDS", 0)
    [result] = validate_beats(
        [
            _range_beat(
                t_start="00:54:10",
                t_end="00:54:10",
                summary="The troll let the party pass",
                evidence=["00:54:10"],
            )
        ],
        RANGE_TRANSCRIPT,
        IDENTITIES,
    )
    assert not result.ok
    assert result.problems == ("'GM' did not speak any cited line",)


def test_the_gm_line_starting_inside_the_cited_players_range_is_its_neighbour():
    # With the neighbouring-line check on, the GM's 00:54:05 line is the next
    # line after Bryn's cited range, with nobody in between, so it grounds the GM.
    [result] = validate_beats(
        [
            _range_beat(
                t_start="00:54:10",
                t_end="00:54:10",
                summary="The troll let the party pass",
                evidence=["00:54:10"],
            )
        ],
        RANGE_TRANSCRIPT,
        IDENTITIES,
    )
    assert result.ok, result.problems
    assert parse_timestamp("00:54:05") in result.beat.evidence
    assert (
        "credited GM from their line at 00:54:05, just after the cited Bryn line "
        "at 00:54:00"
    ) in result.repairs


def test_a_gm_start_inside_a_players_range_stays_narrated_for_an_npc():
    # The GM's 00:54:05 line starts inside Bryn's range. The stamp names the GM's
    # line, so the beat is still narrated and the troll, named there, grounds.
    [result] = validate_beats(
        [
            _range_beat(
                t_start="00:54:05",
                t_end="00:54:05",
                actors=["troll"],
                summary="The troll let the party pass",
                evidence=["00:54:05"],
            )
        ],
        RANGE_TRANSCRIPT,
        IDENTITIES,
    )
    assert result.ok, result.problems
    assert result.beat.narrated
    assert result.beat.evidence == (parse_timestamp("00:54:05"),)


def test_a_stamp_in_no_line_is_still_not_in_the_transcript():
    [result] = validate_beats(
        [_range_beat(t_start="00:40:00", t_end="00:40:00", evidence=["00:40:00"])],
        RANGE_TRANSCRIPT,
        IDENTITIES,
    )
    assert not result.ok
    assert "cites 00:40:00, which is not in the transcript" in result.problems


# ── The GM's neighbouring line (#1189) ────────────────────────────────────────

LOOKBACK_TRANSCRIPT = "\n".join(
    [
        "[00:47:50] Bryn: Anything in the paper?",
        "[00:47:58] GM: The paper says the Plyope Circus is in town for a week.",
        "[00:47:59] Kira: The circus!",
        "[00:48:01] Bryn: I'll buy the tickets.",
        "[00:48:20] GM: The ticket seller asks for two silver.",
        "[00:48:22] Bryn: Fine.",
        "[00:48:23] Kira: Too much!",
        "[00:49:00] GM: Night falls over the camp.",
        "[00:49:10] Kira: We sleep.",
        "[00:50:00-00:50:20] GM: A stranger tells a long tale about the circus owner.",
        "[00:50:24] Kira: Who is he?",
        "[00:51:00] Kira: Can we follow him?",
        "[00:51:03] GM: He slips into the crowd by the big top.",
        "[00:52:00] Bryn: Wait for me.",
        "[00:52:01] Kira: Hurry.",
        "[00:52:03] GM: The crowd closes behind you.",
        "[00:53:00] Bryn: We look around.",
        "[00:53:20] GM: Lanterns light the midway.",
    ]
)


def _lookback_beat(stamp: str, actors=(GM_LABEL,), summary="The GM revealed news"):
    return {
        "t_start": stamp,
        "t_end": stamp,
        "actors": list(actors),
        "type": "reveal",
        "summary": summary,
        "evidence": [stamp],
    }


@pytest.fixture
def lookback_on(monkeypatch):
    monkeypatch.setattr(beat_service, "GM_NEIGHBOUR_SECONDS", 5)


def test_the_gm_neighbour_check_is_on_at_five_seconds():
    assert beat_service.GM_NEIGHBOUR_SECONDS == 5


def test_with_the_check_off_a_gm_beat_citing_the_players_reply_is_rejected(
    monkeypatch,
):
    monkeypatch.setattr(beat_service, "GM_NEIGHBOUR_SECONDS", 0)
    [result] = validate_beats(
        [_lookback_beat("00:47:59")], LOOKBACK_TRANSCRIPT, IDENTITIES
    )
    assert not result.ok
    assert result.problems == ("'GM' did not speak any cited line",)
    assert result.beat.evidence == (parse_timestamp("00:47:59"),)


def test_the_look_back_credits_the_gm_line_a_second_before(lookback_on):
    [result] = validate_beats(
        [_lookback_beat("00:47:59")], LOOKBACK_TRANSCRIPT, IDENTITIES
    )
    assert result.ok, result.problems
    assert set(result.beat.evidence) == {
        parse_timestamp("00:47:58"),
        parse_timestamp("00:47:59"),
    }
    assert result.repairs == (
        "credited GM from their line at 00:47:58, just before the cited Kira line "
        "at 00:47:59",
    )


def test_the_look_back_measures_from_a_gm_ranges_end(lookback_on):
    # The GM's line ran to 00:50:20; Kira's question four seconds later.
    [result] = validate_beats(
        [_lookback_beat("00:50:24")], LOOKBACK_TRANSCRIPT, IDENTITIES
    )
    assert result.ok, result.problems
    assert parse_timestamp("00:50:00") in result.beat.evidence


def test_the_look_back_never_helps_a_player(lookback_on):
    # Kira spoke two seconds before Bryn's cited line; a player is never credited
    # from the line before, which would credit them with someone else's words.
    [result] = validate_beats(
        [_lookback_beat("00:48:01", actors=["Kira"], summary="Kira bought tickets")],
        LOOKBACK_TRANSCRIPT,
        IDENTITIES,
    )
    assert not result.ok
    assert result.problems == ("'Kira' did not speak any cited line",)


def test_the_look_back_refuses_when_someone_else_spoke_in_between(lookback_on):
    # GM 00:48:20, Bryn 00:48:22, cited Kira 00:48:23: Bryn is in between.
    [result] = validate_beats(
        [_lookback_beat("00:48:23")], LOOKBACK_TRANSCRIPT, IDENTITIES
    )
    assert not result.ok
    assert result.problems == ("'GM' did not speak any cited line",)


def test_the_look_back_refuses_a_gm_line_outside_the_window(lookback_on):
    # GM 00:49:00, cited Kira 00:49:10: ten seconds, outside five.
    [result] = validate_beats(
        [_lookback_beat("00:49:10")], LOOKBACK_TRANSCRIPT, IDENTITIES
    )
    assert not result.ok
    assert result.problems == ("'GM' did not speak any cited line",)


def test_the_look_forward_credits_the_gm_line_just_after(lookback_on):
    # Kira 00:51:00 (her line before is hers too, not the GM's); GM 00:51:03.
    [result] = validate_beats(
        [_lookback_beat("00:51:00")], LOOKBACK_TRANSCRIPT, IDENTITIES
    )
    assert result.ok, result.problems
    assert set(result.beat.evidence) == {
        parse_timestamp("00:51:00"),
        parse_timestamp("00:51:03"),
    }
    assert result.repairs == (
        "credited GM from their line at 00:51:03, just after the cited Kira line "
        "at 00:51:00",
    )


def test_the_look_forward_refuses_when_someone_else_spoke_in_between(lookback_on):
    # Cited Bryn 00:52:00, Kira 00:52:01, GM 00:52:03: Kira is in between.
    [result] = validate_beats(
        [_lookback_beat("00:52:00")], LOOKBACK_TRANSCRIPT, IDENTITIES
    )
    assert not result.ok
    assert result.problems == ("'GM' did not speak any cited line",)


def test_the_look_forward_refuses_a_gm_line_outside_the_window(lookback_on):
    # Cited Bryn 00:53:00, GM 00:53:20: twenty seconds, outside five.
    [result] = validate_beats(
        [_lookback_beat("00:53:00")], LOOKBACK_TRANSCRIPT, IDENTITIES
    )
    assert not result.ok
    assert result.problems == ("'GM' did not speak any cited line",)


def test_the_look_forward_never_helps_a_player(lookback_on):
    # Bryn's cited line is followed by Kira's a second later; a player is never
    # credited from a neighbouring line.
    [result] = validate_beats(
        [_lookback_beat("00:52:00", actors=["Kira"], summary="Kira hurried them")],
        LOOKBACK_TRANSCRIPT,
        IDENTITIES,
    )
    assert not result.ok
    assert result.problems == ("'Kira' did not speak any cited line",)
