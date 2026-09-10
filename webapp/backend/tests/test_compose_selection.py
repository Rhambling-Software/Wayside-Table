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
    t_end: int | None = None,
) -> BeatValidation:
    return BeatValidation(
        beat=Beat(
            t_start=t,
            t_end=t + 5 if t_end is None else t_end,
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


def test_one_event_comes_out_of_each_slice_of_the_clock():
    """The rule, at a size small enough to read (#589).

    Six events, three slots: the session's span is cut in three and the first
    event of each third is what the summary is written from. Under the old
    kind-ranked rule this would have been the first three events and the second
    half of the session would have gone unmentioned.
    """
    selected = select_beats_for_compose(_session(6), limit=3)

    assert [result.beat.t_start for result in selected] == [0, 20, 40]


def test_within_one_slice_the_kind_that_carries_it_wins():
    """Kind still decides — inside a slice, never across the session.

    Two events in each half; the reveal takes the first half even though the
    small talk happened first, because that is the beat that half was about.
    """
    validations = [
        _validation(t=0, kind="social"),
        _validation(t=10, kind="reveal"),
        _validation(t=100, kind="social"),
        _validation(t=110, kind="social"),
    ]

    selected = select_beats_for_compose(validations, limit=2)

    assert [result.beat.t_start for result in selected] == [10, 100]


def test_the_slices_left_empty_are_spent_on_the_best_of_the_rest():
    """A session with a quiet stretch still gets the full cap.

    Four events in the first minute and nothing for an hour: the clock's later
    slices are empty, and the slots they did not use go to the events left over
    rather than being thrown away.
    """
    validations = [_validation(t=index, kind="social") for index in range(4)] + [
        _validation(t=3600, kind="reveal")
    ]

    selected = select_beats_for_compose(validations, limit=3)

    assert len(selected) == 3
    assert selected[-1].beat.t_start == 3600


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


# ── The session's beginning is not optional (#589) ────────────────────────────
#
# The first real session the cap ran on lost its own opening. Ranked by kind,
# everything that established the session — a long rest, waking somewhere else,
# realising the caverns had shifted — was typed ``other`` by the extractor and
# demoted below every reveal and travel beat in the following fifty minutes. Of
# 81 verified beats, 35 came back ``other`` and 15 ``social``, so 62% of the
# session sat in the losing tier and the summary opened at 02:38 on one
# character walking down a ramp.

_ESTABLISHING = (
    (4, "The characters complete a long rest in the caverns."),
    (50, "The characters wake up to find they are no longer where they fell asleep."),
    (77, "The characters realize they were in the shifting caverns."),
)


def _exploration_session() -> list[BeatValidation]:
    """81 verified beats over fifty minutes, kinded the way that run came back.

    The three beats that establish the session are ``other``, as they were, and
    every kind the old rule preferred happens later — which is the whole of why
    ranking by kind cut the beginning off.
    """
    beats = [
        _validation(t=t, kind="other", summary=summary) for t, summary in _ESTABLISHING
    ]
    beats.append(_validation(t=138, kind="other", summary="Idani found a bridge."))
    beats.append(_validation(t=158, kind="travel", summary="Idani went down a level."))
    # The rest in the run's proportions. Stepping through the list rather than
    # taking it in order spreads the kinds over the session without a shuffle,
    # so the fixture stays deterministic.
    kinds = (
        ["other"] * 31
        + ["social"] * 15
        + ["reveal"] * 8
        + ["decision"] * 8
        + ["combat"] * 7
        + ["travel"] * 7
    )
    beats.extend(
        _validation(
            t=200 + 37 * index,
            kind=kinds[(index * 7) % len(kinds)],
            summary=f"event {index}",
        )
        for index in range(len(kinds))
    )
    return beats


def test_the_session_opens_where_the_session_opened():
    """The regression, as a test: the summary's first sentence is the session's.

    Ranked by kind, the ``other`` beat at 00:04 lost to every reveal in the next
    fifty minutes and the prose began at 02:38. Stratified by time, the first
    slice of the clock is entitled to a slot and spends it on the earliest beat
    it holds.
    """
    selected = select_beats_for_compose(_exploration_session())

    assert selected[0].beat.summary == _ESTABLISHING[0][1]


def test_the_demoted_kinds_are_no_longer_wiped_out():
    """62% of that session was ``other`` or ``social``. It is a session, not
    filler, and a selection that keeps none of it is not a summary of it."""
    session = _exploration_session()
    demoted = {"other", "social"}
    assert sum(1 for r in session if r.beat.kind in demoted) / len(session) > 0.6

    selected = select_beats_for_compose(session)

    kept = sum(1 for result in selected if result.beat.kind in demoted)
    assert kept >= _COMPOSE_MAX_BEATS // 3


def test_every_fifth_of_the_session_is_represented():
    """Coverage is the property being bought, so it is asserted directly.

    Each fifth of the run's span holds beats, so each fifth must reach the
    summary. Under the old rule the first fifth contributed one beat out of
    thirty; the two before it contributed none.
    """
    session = _exploration_session()
    selected = select_beats_for_compose(session)

    first = min(result.beat.t_start for result in session)
    span = max(result.beat.t_end for result in session) - first
    fifths = {min(4, (result.beat.t_start - first) * 5 // span) for result in selected}

    assert fifths == {0, 1, 2, 3, 4}


def test_a_dense_opening_still_costs_its_second_and_third_beat():
    """What the cap costs, stated rather than hidden.

    Thirty slots over fifty minutes is one beat per hundred seconds, and all
    three establishing beats happened inside the first eighty — so two of them
    are still cut. The difference #589 makes is *where* the cost falls: evenly
    across the session, instead of entirely on its beginning.
    """
    selected = select_beats_for_compose(_exploration_session())

    kept = {result.beat.summary for result in selected}
    assert sum(1 for _, summary in _ESTABLISHING if summary in kept) == 1


def test_a_shorter_session_keeps_the_whole_opening():
    """The same three beats, in a session whose slices are narrower than they are.

    Forty-five beats over fifteen minutes puts each establishing beat in a slice
    of its own, and all three survive — which is the point: what a slice can
    hold is a function of the session's length, not of what the extractor called
    the beat.
    """
    validations = [
        _validation(t=t, kind="other", summary=summary) for t, summary in _ESTABLISHING
    ] + [
        _validation(t=100 + 19 * index, kind="reveal", summary=f"reveal {index}")
        for index in range(42)
    ]

    selected = select_beats_for_compose(validations)

    kept = {result.beat.summary for result in selected}
    assert all(summary in kept for _, summary in _ESTABLISHING)


def test_the_same_session_always_selects_the_same_events():
    """Deterministic, and independent of the order the beats arrived in.

    This runs twice on every session — once for compose, once for the
    dropped-event check that follows it — and a selection that disagreed with
    itself would ask the model to add back an event it had deliberately never
    been shown (#568).
    """
    session = _exploration_session()

    once = select_beats_for_compose(session)
    again = select_beats_for_compose(session)
    reversed_input = select_beats_for_compose(list(reversed(session)))

    assert once == again
    assert [r.beat.summary for r in once] == [r.beat.summary for r in reversed_input]


def test_a_session_inside_one_minute_is_still_cut_to_the_cap():
    """Every beat in one slice, including the degenerate zero-length span.

    A mangled recording (#320) or one frantic minute both land here, and
    dividing by the span is a division by zero waiting to happen. The cap is
    still spent in full, from the fill rather than from the slices.
    """
    crowded = [
        _validation(t=1000 + index, kind="other", summary=f"event {index}")
        for index in range(_COMPOSE_MAX_BEATS + 12)
    ]
    stopped_clock = [
        _validation(t=1000, t_end=1000, kind="other", summary=f"event {index}")
        for index in range(_COMPOSE_MAX_BEATS + 12)
    ]

    assert len(select_beats_for_compose(crowded)) == _COMPOSE_MAX_BEATS
    assert len(select_beats_for_compose(stopped_clock)) == _COMPOSE_MAX_BEATS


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
