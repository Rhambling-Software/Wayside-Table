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

import itertools

import pytest

from app.services.summary_writer import recover_dropped_events
from app.services.beat_service import (
    _COMPOSE_MAX_BEATS,
    COMPOSE_SYSTEM_PROMPT,
    EMPHASIS_MARKER,
    EMPHASIS_RULE,
    TABLE_ADMIN,
    Beat,
    BeatValidation,
    _share_leftover_slots,
    _spread,
    in_time_order,
    render_beats_for_compose,
    render_event_log,
    render_missing_beats_reminder,
    render_summary_anchors_with_people,
    select_beats_for_compose,
    unrepresented_beats,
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
    emphasised: bool = False,
) -> BeatValidation:
    return BeatValidation(
        beat=Beat(
            t_start=t,
            t_end=t + 5 if t_end is None else t_end,
            actors=actors,
            kind=kind,
            summary=summary or f"event at {t}",
            evidence=evidence if evidence is not None else (t,),
            emphasised=emphasised,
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
    no cut at all — in a slice with one slot to spend.

    Thirty-six slices, each holding small talk and then a reveal, so every slice
    gets exactly one slot. In every slice but the two ends the reveal wins,
    though it came second. The ends are anchors instead (#603): the first slice
    opens on its earliest beat and the last closes on its latest.

    Rewritten for #603. The old version packed all four load-bearing beats into
    the first forty seconds and forty-six social beats after them, and passed
    only because the leftover slots were filled from one session-wide queue,
    story kinds first — kind deciding which *part of the session* got the slots,
    which #589 set out to stop and #603 finishes stopping.
    """
    talk = [
        _validation(t=100 * index, kind="social", summary=f"talk {index}")
        for index in range(_COMPOSE_MAX_BEATS)
    ]
    reveals = [
        _validation(t=100 * index + 10, kind="reveal", summary=f"reveal {index}")
        for index in range(_COMPOSE_MAX_BEATS)
    ]

    selected = select_beats_for_compose(talk + reveals)

    kept = [result.beat.summary for result in selected]
    assert kept == ["talk 0"] + [
        f"reveal {index}" for index in range(1, _COMPOSE_MAX_BEATS)
    ]


def test_one_event_comes_out_of_each_slice_of_the_clock():
    """The rule, at a size small enough to read (#589).

    Six events, three slots: the session's span is cut in three and each third
    contributes one event — the first third its earliest, the last third its
    latest (#603), the middle its first. Under the old kind-ranked rule this
    would have been the first three events and the second half of the session
    would have gone unmentioned.
    """
    selected = select_beats_for_compose(_session(6), limit=3)

    assert [result.beat.t_start for result in selected] == [0, 20, 50]


def test_within_one_slice_the_kind_that_carries_it_wins():
    """Kind still decides — inside a middle slice with one slot, never across
    the session.

    The reveal takes the middle third even though the small talk happened
    first, because that is the beat that stretch was about. (The two ends are
    anchored to the session's first and last beats instead; see below.)
    """
    validations = [
        _validation(t=0, kind="social"),
        _validation(t=100, kind="social"),
        _validation(t=110, kind="reveal"),
        _validation(t=200, kind="social"),
    ]

    selected = select_beats_for_compose(validations, limit=3)

    assert [result.beat.t_start for result in selected] == [0, 110, 200]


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


# ── Leftover slots follow the session, not the start of it (#603) ────────────
#
# After one beat per non-empty slice, the slots empty slices leave used to go to
# one queue of every unpicked beat, story kinds first and then *earliest first*.
# On a real run with 54 verified story events the Thieves' Cant (01:08:55) and
# the mid-sized city (01:11:26) were cut at a cap of 30 and of 36: both late,
# both ``other``, both in a stretch holding six reveals in about three minutes.
# The ending lost every tie. The slots now go to slices in proportion to the
# beats each one still holds; a slice with several slots spreads them across
# its stretch, both ends included; and the last slice with one slot closes on
# its latest beat, as the first opens on its earliest.


def _stretch(start: int, count: int, *, kind: str = "social") -> list[BeatValidation]:
    """*count* beats a second apart from *start*: one slice's worth of activity."""
    return [
        _validation(t=start + index, kind=kind, summary=f"{kind} {start + index}")
        for index in range(count)
    ]


def _starts(selected: list[BeatValidation]) -> list[int]:
    return [result.beat.t_start for result in selected]


def test_a_dense_late_stretch_gets_more_than_one_slot():
    """The #603 shape, small enough to read.

    Six slices: a pair of beats at the start, one beat each in the next two,
    two slices empty, and six beats together at the end. Two slots are left
    over; the end holds five of the six unpicked beats, so it is owed five
    sixths of them and takes both, and its three are spread across the stretch
    rather than taken off the front of it. The old fill gave one to the start's
    second beat simply because it came first.
    """
    validations = _stretch(0, 2) + _stretch(100, 1) + _stretch(200, 1)
    validations += _stretch(500, 6)

    selected = select_beats_for_compose(validations, limit=6)

    assert _starts(selected) == [0, 100, 200, 500, 503, 505]


def test_a_sparse_early_stretch_keeps_its_one_slot():
    """Proportion never takes a slice's own slot away.

    However crowded the end of the session, every slice that holds a beat still
    contributes one — the #589 guarantee the fill is built on top of, not
    instead of.
    """
    # 200 s apart, which is wider than a slice here (~101 s), so each is alone.
    sparse = [
        _validation(t=200 * index, summary=f"early {index}") for index in range(10)
    ]
    crowded = _stretch(3500, 120, kind="reveal")

    selected = select_beats_for_compose(sparse + crowded)

    kept = {result.beat.summary for result in selected}
    assert all(result.beat.summary in kept for result in sparse)
    assert len(selected) == _COMPOSE_MAX_BEATS


def test_a_tied_slot_goes_to_the_middle_not_the_start():
    """No early-slice bias when shares tie.

    Three stretches of two beats, one slot spare: each is owed a third of it.
    A first-come tie rule would give it to the first stretch — the #603 bias in
    miniature — so tied slots are spaced evenly across the tied slices instead,
    which for one slot among three is the middle one. (The last stretch's one
    slot is its later beat: the ending anchor.)
    """
    validations = _stretch(0, 2) + _stretch(300, 2) + _stretch(600, 2)

    selected = select_beats_for_compose(validations, limit=4)

    assert _starts(selected) == [0, 300, 301, 601]


def test_tied_slots_are_spread_evenly_and_symmetrically():
    """Two slots among five equal stretches land on the second and fourth.

    Neither end is favoured: the result is its own mirror image, which is what
    "spaced evenly across the tied slices" means when it can be exact.
    """
    validations = []
    for start in (0, 1000, 2000, 3000, 4000):
        validations += _stretch(start, 2)

    selected = select_beats_for_compose(validations, limit=7)

    doubled = sorted(
        start
        for start in (0, 1000, 2000, 3000, 4000)
        if sum(1 for t in _starts(selected) if start <= t < start + 10) == 2
    )
    assert doubled == [1000, 3000]


def test_kind_never_buys_a_stretch_more_slots():
    """Kind never decides how many slots a slice gets.

    Two equally busy stretches, one all reveals and one all small talk, split
    the spare slots evenly. The old fill handed every spare slot to the
    reveals, because its one queue ranked kind before time across the whole
    session.
    """
    talk = _stretch(0, 5, kind="social")
    reveals = _stretch(600, 5, kind="reveal")

    selected = select_beats_for_compose(talk + reveals, limit=6)

    kinds = [result.beat.kind for result in selected]
    assert kinds.count("social") == kinds.count("reveal") == 3


def test_a_slice_with_several_slots_spreads_them_across_its_stretch():
    """Two slots among three beats take the first and the third (#603).

    A busy stretch is covered end to end rather than read off the front, which
    is what cut the Thieves' Cant: third of three in its slice, behind two
    earlier beats of the same kind. Kind does not enter a spread — the middle
    beat here is a reveal and still is not taken.
    """
    busy = [
        _validation(t=0, kind="social"),
        _validation(t=1, kind="reveal"),
        _validation(t=2, kind="social"),
    ]

    selected = select_beats_for_compose(busy + [_validation(t=600)], limit=3)

    assert _starts(selected) == [0, 2, 600]


def test_a_spread_over_a_longer_stretch_is_even_and_keeps_both_ends():
    first = _stretch(0, 5)
    second = _stretch(600, 5)

    selected = select_beats_for_compose(first + second, limit=6)

    assert _starts(selected) == [0, 2, 4, 600, 602, 604]


def test_the_first_slice_opens_on_its_earliest_beat_even_over_a_reveal():
    """The opening anchor (#589): with one slot, the first slice does not rank.

    Ranked by kind, the reveal ten seconds in would open the summary and the
    beat that opened the session would go.
    """
    validations = [
        _validation(t=0, kind="social"),
        _validation(t=10, kind="reveal"),
        _validation(t=100, kind="social"),
        _validation(t=200, kind="social"),
    ]

    selected = select_beats_for_compose(validations, limit=3)

    assert _starts(selected) == [0, 100, 200]


def test_the_last_slice_closes_on_its_latest_beat_even_over_a_reveal():
    """The ending anchor (#603): the closing hook is written from the last
    thing that happened, so the last slice's one slot is its latest beat."""
    validations = [
        _validation(t=0, kind="social"),
        _validation(t=100, kind="social"),
        _validation(t=190, kind="reveal"),
        _validation(t=200, kind="social"),
    ]

    selected = select_beats_for_compose(validations, limit=3)

    assert _starts(selected) == [0, 100, 200]


def test_one_slice_with_one_slot_keeps_the_earliest():
    """Both anchors on the same slice: the opening wins. Only ``limit=1`` can
    produce this, since a lone slice is owed every spare slot."""
    validations = [
        _validation(t=0, kind="social"),
        _validation(t=10, kind="reveal"),
        _validation(t=20, kind="social"),
    ]

    assert _starts(select_beats_for_compose(validations, limit=1)) == [0]


@pytest.mark.parametrize("limit", [1, 2, 3, 7, 12, _COMPOSE_MAX_BEATS])
@pytest.mark.parametrize(
    "shape",
    ["even", "front_loaded", "back_loaded", "two_clusters", "stopped_clock"],
)
def test_the_cap_is_always_spent_exactly(shape, limit):
    """Exactly *limit* verified beats, none twice, whatever the session's shape."""
    validations = _shaped(shape, limit)

    selected = select_beats_for_compose(validations, limit=limit)

    assert len(selected) == limit
    assert len({id(result) for result in selected}) == limit
    assert all(any(result is v for v in validations) for result in selected)


_SHAPES = ["even", "front_loaded", "back_loaded", "two_clusters", "stopped_clock"]


def _shaped(shape: str, limit: int) -> list[BeatValidation]:
    if shape == "even":
        return _session(limit + 30)
    if shape == "front_loaded":
        return _stretch(0, limit + 20) + _stretch(5000, 3)
    if shape == "back_loaded":
        return _stretch(0, 3) + _stretch(5000, limit + 20)
    if shape == "two_clusters":
        return _stretch(0, limit) + _stretch(9000, limit + 7, kind="reveal")
    return [
        _validation(t=1000, t_end=1000, summary=f"event {index}")
        for index in range(limit + 5)
    ]


@pytest.mark.parametrize("limit", [2, 3, 7, 12, _COMPOSE_MAX_BEATS])
@pytest.mark.parametrize("shape", _SHAPES)
def test_the_first_and_last_story_beats_are_always_picked(shape, limit):
    """The two anchors, as the property the docstring states (#589, #603).

    Framed by beats that are not eligible — an unverified one before the
    session's first story beat and table admin after its last — so the anchors
    are shown to be the first and last *eligible* beats, not the first and last
    in the list.
    """
    story = _shaped(shape, limit)
    ordered = in_time_order(story)
    earliest, latest = ordered[0].beat.t_start, ordered[-1].beat.t_start
    framed = (
        [_validation(t=earliest - 50, problems=("unsupported",))]
        + story
        + [_validation(t=latest + 50, kind=TABLE_ADMIN)]
    )

    selected = select_beats_for_compose(framed, limit=limit)

    assert selected[0] is ordered[0]
    assert selected[-1] is ordered[-1]


def test_the_fill_is_deterministic_whatever_order_the_beats_arrive_in():
    """Ties are where a selection is most tempted to depend on input order.

    The five-stretch session above ties every spare slot, so it is the one to
    replay forwards, backwards and interleaved.
    """
    validations = []
    for start in (0, 1000, 2000, 3000, 4000):
        validations += _stretch(start, 2)
    interleaved = validations[::2] + validations[1::2]

    results = [
        _starts(select_beats_for_compose(order, limit=7))
        for order in (validations, list(reversed(validations)), interleaved)
    ]

    assert results[0] == results[1] == results[2]


def test_a_zero_length_session_spreads_across_its_one_slice():
    """The stopped clock (#320): one slice holds everything and is owed every
    spare slot, so they are spread across it, both ends included.

    With every timestamp equal, "time order" is the order the beats arrived in
    (``in_time_order`` is a stable sort), which is as good as the recording can
    offer; the property that matters is that the choice is still well defined.
    """
    validations = [
        _validation(t=1000, t_end=1000, kind="social", summary=f"talk {index}")
        for index in range(8)
    ] + [
        _validation(t=1000, t_end=1000, kind="reveal", summary=f"reveal {index}")
        for index in range(3)
    ]

    selected = select_beats_for_compose(validations, limit=5)

    kept = {result.beat.summary for result in selected}
    assert len(selected) == 5
    assert kept == {"talk 0", "talk 3", "talk 5", "reveal 0", "reveal 2"}


def test_the_spread_is_exact_increasing_and_keeps_both_ends():
    """``_spread`` on its own, exhaustively over small inputs: exactly *picks*
    distinct indices, in order, from the first beat to the last."""
    assert _spread(3, 2) == [0, 2]
    assert _spread(6, 3) == [0, 3, 5]
    for count in range(1, 40):
        for picks in range(2, count + 1):
            indices = _spread(count, picks)
            assert len(indices) == picks, (count, picks, indices)
            assert indices == sorted(set(indices)), (count, picks, indices)
            assert indices[0] == 0 and indices[-1] == count - 1
        assert _spread(count, 1) == [0]
        assert _spread(count, count + 3) == list(range(count))


def test_the_share_is_proportional_and_never_more_than_a_slice_holds():
    """The arithmetic on its own, exhaustively over small inputs.

    Largest remainder: every share is its exact quota rounded down or up, never
    more than the slice has to spare, and the shares add up to the slots.
    """
    for spare in itertools.product(range(5), repeat=4):
        total = sum(spare)
        for slots in range(total):
            shares = _share_leftover_slots(list(spare), slots)
            assert sum(shares) == slots, (spare, slots, shares)
            for count, share in zip(spare, shares):
                assert 0 <= share <= count, (spare, slots, shares)
                # |share - slots * count / total| < 1, in integers.
                assert abs(share * total - slots * count) < total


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
    """``render_summary_anchors_with_people`` is a projection of the log, not a second walk.

    Two implementations of "which beats, anchored where" is how a GM comes to be
    sent to one timestamp by the anchor and a different one by the log row beside
    it (#568).
    """
    validations = [_validation(t=300), _validation(t=25, problems=("nope",))]

    assert render_summary_anchors_with_people(validations) == [
        (entry.timestamp, entry.summary, tuple(entry.actors))
        for entry in render_event_log(validations)
    ]


# ── A GM's emphasis goes on top of the cap (#607) ────────────────────────────
#
# The owner's call: an event a GM marks as essential is composed *in addition
# to* the time-stratified sample, never in place of one of its slots. So the
# sample over everything else is exactly what it would have been without the
# emphasised beats, and k of them make a long session's list limit + k long.


def _emphasise(validations, starts):
    """*validations*, with the beats starting at *starts* marked by the GM."""
    return [
        _validation(t=result.beat.t_start, kind=result.beat.kind, emphasised=True)
        if result.beat.t_start in starts
        else result
        for result in validations
    ]


def test_emphasised_beats_are_added_on_top_of_the_sample_never_in_place_of_it():
    session = _session(_COMPOSE_MAX_BEATS + 20)
    sampled = set(_starts(select_beats_for_compose(session)))
    cut = [start for start in _starts(session) if start not in sampled][:3]
    assert len(cut) == 3
    marked = _emphasise(session, set(cut))

    selected = select_beats_for_compose(marked)

    assert len(selected) == _COMPOSE_MAX_BEATS + 3
    assert [r.beat.t_start for r in selected if r.beat.emphasised] == cut
    # The rest is exactly the sample of everything else, all *limit* of it: the
    # GM's beats took no slot and moved no bucket.
    rest = [result for result in marked if not result.beat.emphasised]
    sample = [result for result in selected if not result.beat.emphasised]
    assert sample == select_beats_for_compose(rest)
    assert len(sample) == _COMPOSE_MAX_BEATS
    # Still chronological, and still anchored on the session's first and last.
    assert selected == in_time_order(selected)
    assert selected[0].beat.t_start == session[0].beat.t_start
    assert selected[-1].beat.t_start == session[-1].beat.t_start


def test_emphasising_a_beat_the_sample_would_pick_anyway_still_adds_one():
    """The opening anchor is always picked. Emphasised, it no longer counts
    towards the sample, which opens on the next beat instead — one more event
    in the summary, not the same list with a star on it."""
    session = _session(_COMPOSE_MAX_BEATS + 20)
    marked = _emphasise(session, {session[0].beat.t_start})

    selected = select_beats_for_compose(marked)

    assert len(selected) == _COMPOSE_MAX_BEATS + 1
    assert selected[0].beat.emphasised
    assert selected[0].beat.t_start == session[0].beat.t_start
    sample = [result for result in selected if not result.beat.emphasised]
    assert len(sample) == _COMPOSE_MAX_BEATS
    assert sample[0].beat.t_start == session[1].beat.t_start


@pytest.mark.parametrize("count", [12, _COMPOSE_MAX_BEATS, _COMPOSE_MAX_BEATS + 3])
def test_with_emphasis_a_session_at_or_under_the_cap_is_still_the_identity(count):
    """Counted without the emphasised beats: the cap plus three the GM marked is
    still a session the selection does not touch."""
    validations = _emphasise(_session(count), {0, 30, 10 * (count - 1)})

    assert select_beats_for_compose(validations) == validations


def test_selection_with_emphasis_is_deterministic():
    session = _emphasise(_session(_COMPOSE_MAX_BEATS + 20), {150, 250, 410})

    once = select_beats_for_compose(session)

    assert select_beats_for_compose(session) == once
    assert _starts(select_beats_for_compose(list(reversed(session)))) == _starts(once)


def test_an_emphasised_table_note_is_still_never_narrated():
    """The recompose refuses this combination. The selection and the renderer
    hold anyway, for a caller that skipped the rules."""
    admin = _validation(t=5, kind=TABLE_ADMIN, summary="rules call", emphasised=True)
    over = _session(_COMPOSE_MAX_BEATS + 5) + [admin]

    assert admin not in select_beats_for_compose(_session(5) + [admin])
    assert admin not in select_beats_for_compose(over)
    assert len(select_beats_for_compose(over)) == _COMPOSE_MAX_BEATS
    assert render_beats_for_compose([admin]) == ""


def test_only_verified_emphasis_is_added():
    """Vouching for a failed beat is the read path's job — ``as_validation``
    clears the problems of a beat the GM emphasised. One that reaches the
    selection still flagged is not narrated, emphasised or not."""
    flagged = _validation(t=5, emphasised=True, problems=("cites 07:00:00",))

    selected = select_beats_for_compose(_session(_COMPOSE_MAX_BEATS + 5) + [flagged])

    assert flagged not in selected
    assert len(selected) == _COMPOSE_MAX_BEATS


def test_an_emphasised_event_is_marked_in_the_compose_input_and_the_prompt_says_why():
    plain = _validation(t=10, summary="Kira opened the vault")
    marked = _validation(t=20, summary="Bram swore the oath", emphasised=True)

    lines = render_beats_for_compose([plain, marked]).splitlines()

    assert lines[0].endswith(": Kira opened the vault")
    assert lines[1].endswith(f": Bram swore the oath {EMPHASIS_MARKER}")
    assert EMPHASIS_MARKER in EMPHASIS_RULE
    assert EMPHASIS_RULE in COMPOSE_SYSTEM_PROMPT


def test_an_emphasised_event_with_no_words_of_its_own_is_still_checked():
    """An ordinary beat with nothing distinctive is assumed present, because
    asking again for it would be a guess. One the GM marked essential is not
    given that benefit of the doubt."""
    first = _validation(t=10, summary="Kira found the silver amulet")
    again = _validation(t=20, summary="Kira found the silver amulet again")
    marked = _validation(
        t=20, summary="Kira found the silver amulet again", emphasised=True
    )
    prose = "The party rested at the inn."

    assert unrepresented_beats([first, again], prose) == []
    assert unrepresented_beats([first, marked], prose) == [marked.beat]
    assert unrepresented_beats([first, marked], "Kira held up the amulet.") == []


def test_the_missing_events_reminder_keeps_the_marker():
    marked = _validation(t=20, summary="Bram swore the oath", emphasised=True)

    assert f"Bram swore the oath {EMPHASIS_MARKER}" in render_missing_beats_reminder(
        [marked.beat]
    )


ESSENTIAL = "Kira shattered the obsidian mirror"
FERRY = "Bram bargained with the ferryman"
BEACON = "Tovin kindled the beacon tower"
FIRST_DRAFT = "Bram bargained with the ferryman, and Tovin kindled the beacon."
RETRY = "Kira shattered the obsidian mirror."


def _ferry_and_beacon():
    return [
        _validation(t=20, summary=FERRY, actors=("Bram",)),
        _validation(t=30, summary=BEACON, actors=("Tovin",)),
    ]


async def test_the_dropped_event_retry_keeps_a_draft_that_brings_back_an_emphasised_event():
    """Judged on emphasised events missing first (#607). The retry recovers the
    GM's event and loses two ordinary ones, and is kept: the GM said which the
    summary must have."""
    sent = []

    async def _compose(prompt):
        sent.append(prompt)
        return RETRY

    kept = await recover_dropped_events(
        FIRST_DRAFT,
        validations=[_validation(t=10, summary=ESSENTIAL, emphasised=True)]
        + _ferry_and_beacon(),
        compose_prompt="events",
        compose=_compose,
    )

    assert kept == RETRY
    assert f"{ESSENTIAL} {EMPHASIS_MARKER}" in sent[0]


async def test_without_emphasis_the_same_retry_is_discarded():
    """The counterpart: covering fewer events is still worse when none of them
    is the GM's, exactly as before #607."""

    async def _compose(prompt):
        return RETRY

    kept = await recover_dropped_events(
        FIRST_DRAFT,
        validations=[_validation(t=10, summary=ESSENTIAL)] + _ferry_and_beacon(),
        compose_prompt="events",
        compose=_compose,
    )

    assert kept == FIRST_DRAFT
