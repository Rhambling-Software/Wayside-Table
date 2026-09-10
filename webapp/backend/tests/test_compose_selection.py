"""What the summary is written from, and what the event log keeps (#568).

``COMPOSE_SYSTEM_PROMPT`` carries two instructions that only agree while a
session yields a few dozen events: "3-6 paragraphs", and #423's "EVERY event in
the list must be represented". Measured on a real session the local model
verified 59 events and compose left 12 out; hosted models verified 84 to 93 and
wrote 10,000-character "summaries". Both are the same conflict, resolved by the
model, silently.

#568 resolves it in code instead: the prose is written from a bounded selection,
and *every* verified event is rendered separately by ``render_event_log``. So
these tests are really one claim in two halves — the cap never loses an event,
and it never touches a session small enough not to need it.
"""

from app.services.beat_service import (
    _COMPOSE_MAX_BEATS,
    Beat,
    BeatValidation,
    render_beats_for_compose,
    render_event_log,
    render_summary_anchors,
    select_beats_for_compose,
)


def _validation(
    *,
    t: int,
    kind: str = "social",
    summary: str | None = None,
    actors: tuple[str, ...] = ("Kira",),
    problems: tuple[str, ...] = (),
    evidence: tuple[int, ...] | None = None,
) -> BeatValidation:
    return BeatValidation(
        beat=Beat(
            t_start=t,
            t_end=t + 5,
            actors=actors,
            kind=kind,
            summary=summary or f"event at {t}",
            evidence=evidence if evidence is not None else (t,),
        ),
        problems=problems,
    )


def _session(count: int, *, kind: str = "social") -> list[BeatValidation]:
    """*count* verified beats, one every ten seconds."""
    return [_validation(t=10 * index, kind=kind) for index in range(count)]


# ── Below the cap, nothing happens at all ────────────────────────────────────


def test_a_typical_session_is_selected_by_the_identity_function():
    """The regression this shape exists to make impossible.

    A cap that quietly rewrote every *short* session's summary would have fixed
    the long ones by changing the product for everybody. Asserted on the list
    itself and on the rendering, because it is the rendering that determines the
    prompt, and a reordered list with the same members would still change it.
    """
    validations = _session(12)

    selected = select_beats_for_compose(validations)

    assert selected == validations
    assert render_beats_for_compose(selected) == render_beats_for_compose(validations)


def test_a_session_exactly_at_the_cap_is_still_untouched():
    """The boundary is inclusive: 30 events is a summary, not an overflow."""
    validations = _session(_COMPOSE_MAX_BEATS)

    assert select_beats_for_compose(validations) == validations


def test_unverified_beats_ride_along_untouched_below_the_cap():
    """Identity means identity, flagged beats included.

    ``render_beats_for_compose`` skips them, so keeping them changes nothing
    about what the model reads — but returning the input unaltered is what makes
    the under-cap path provably a no-op rather than a filter that happens to
    agree with one.
    """
    validations = _session(5) + [
        _validation(t=999, problems=("cites 07:00:00, which is not in the transcript",))
    ]

    assert select_beats_for_compose(validations) == validations


# ── Above the cap ────────────────────────────────────────────────────────────


def test_a_long_session_is_cut_to_the_cap():
    selected = select_beats_for_compose(_session(_COMPOSE_MAX_BEATS + 20))

    assert len(selected) == _COMPOSE_MAX_BEATS


def test_what_survives_the_cut_is_back_in_chronological_order():
    """The prompt's one unverifiable promise (#566).

    ``COMPOSE_SYSTEM_PROMPT`` tells the model the events are "already in
    chronological order". Ranking by kind necessarily scrambles that, so the
    survivors are re-sorted before rendering — and this asserts it through the
    rendering, which is what the model actually reads.
    """
    # Every reveal late in the session, every social early, so a selection that
    # forgot to re-sort would emit the reveals first.
    validations = [
        _validation(t=10 * index, kind="social") for index in range(_COMPOSE_MAX_BEATS)
    ] + [
        _validation(t=10_000 + 10 * index, kind="reveal")
        for index in range(_COMPOSE_MAX_BEATS)
    ]

    selected = select_beats_for_compose(validations)

    starts = [result.beat.t_start for result in selected]
    assert starts == sorted(starts)


def test_the_kinds_that_carry_a_session_are_kept_over_the_ones_that_fill_it_in():
    """A cut that dropped the reveal and kept the small talk would be worse than
    no cut at all."""
    load_bearing = [
        _validation(t=10 * index, kind=kind, summary=f"important {index}")
        for index, kind in enumerate(("reveal", "decision", "combat", "travel"))
    ]
    filler = [
        _validation(t=1000 + 10 * index, kind="social", summary=f"chatter {index}")
        for index in range(_COMPOSE_MAX_BEATS + 10)
    ]

    selected = select_beats_for_compose(filler + load_bearing)

    kept = {result.beat.summary for result in selected}
    for result in load_bearing:
        assert result.beat.summary in kept


def test_within_a_tier_the_cut_prefers_the_earlier_event():
    """Time is the tiebreak, so a truncated list still reads as the start of a
    session rather than an arbitrary sample of it."""
    validations = _session(_COMPOSE_MAX_BEATS + 5)

    selected = select_beats_for_compose(validations)

    assert [result.beat.t_start for result in selected] == [
        result.beat.t_start for result in validations[:_COMPOSE_MAX_BEATS]
    ]


def test_a_flagged_beat_is_never_selected_over_a_verified_one():
    """Above the cap the selection ranks verified beats only.

    Below it, unverified beats ride along and are skipped by the renderer; above
    it there is a real choice to make, and an unverified beat has no claim on a
    place the prompt says must be represented.
    """
    flagged = [
        _validation(
            t=index,
            kind="reveal",
            summary=f"unverified {index}",
            problems=("'Kira' did not speak any cited line",),
        )
        for index in range(5)
    ]

    selected = select_beats_for_compose(flagged + _session(_COMPOSE_MAX_BEATS + 5))

    assert all(result.ok for result in selected)
    assert len(selected) == _COMPOSE_MAX_BEATS


def test_the_cap_is_a_keyword_so_a_caller_can_measure_a_different_one():
    """The number is a judgement, and the harness should be able to vary it
    without monkeypatching a module constant."""
    assert len(select_beats_for_compose(_session(10), limit=4)) == 4


# ── The event log: nothing is lost by capping the prose ──────────────────────


def test_every_verified_event_reaches_the_log_however_long_the_session():
    """The other half of the decision. The summary is bounded; the log is not."""
    validations = _session(_COMPOSE_MAX_BEATS + 40)

    assert len(render_event_log(validations)) == _COMPOSE_MAX_BEATS + 40


def test_the_log_never_carries_a_beat_the_validator_rejected():
    """The whole of the difference in audience between the log and the run detail.

    A rejected beat's ``problems`` quote transcript content — including a line a
    member may since have had erased — and the log is readable by every campaign
    member. An event nobody could confirm belongs on the GM-only page that can
    also show why.
    """
    validations = [
        _validation(t=10, summary="Kira disarmed the trap"),
        _validation(
            t=20,
            summary="Kira fought a dragon",
            problems=("cites 07:00:00, which is not in the transcript",),
        ),
    ]

    log = render_event_log(validations)

    assert [entry.summary for entry in log] == ["Kira disarmed the trap"]


def test_the_log_is_chronological_whatever_order_it_is_given():
    validations = [_validation(t=300), _validation(t=25), _validation(t=195)]

    assert [entry.timestamp for entry in render_event_log(validations)] == [
        "00:00:25",
        "00:03:15",
        "00:05:00",
    ]


def test_a_row_carries_the_time_the_kind_the_actors_and_the_sentence():
    """What the session page renders. Each field is here because a row without
    it does not answer "what happened and who did it"."""
    validations = [
        _validation(
            t=125,
            kind="reveal",
            actors=("Kira", "Bramble"),
            summary="The amphora turned out to be a mimic",
            evidence=(130, 125),
        )
    ]

    (entry,) = render_event_log(validations)

    # The first *cited* line, not t_start: after #333's re-anchoring those
    # usually agree, and where they do not the citation is the checked value.
    assert entry.timestamp == "00:02:05"
    assert entry.range_label == "00:02:05-00:02:10"
    assert entry.kind == "reveal"
    assert entry.actors == ("Kira", "Bramble")
    assert entry.summary == "The amphora turned out to be a mimic"


def test_the_anchors_and_the_log_can_never_disagree():
    """``render_summary_anchors`` is a projection of the log, not a second walk.

    Two implementations of "which beats, anchored where" is how a GM comes to be
    sent to one timestamp by the anchor and a different one by the log row beside
    it (#568).
    """
    validations = [_validation(t=300), _validation(t=25, problems=("nope",))]

    assert render_summary_anchors(validations) == [
        (entry.timestamp, entry.summary) for entry in render_event_log(validations)
    ]
