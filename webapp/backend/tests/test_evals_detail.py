"""The eval harness's beat-detail report (#1189).

A report rather than a metric, but a report that miscounts would still mislead
the one decision it exists for: whether a prompt asking for more detail got it
from the transcript or made it up.
"""

from __future__ import annotations

from app.services.beat_service import TABLE_ADMIN, Beat, BeatValidation
from evals.detail import render_detail_report, score_detail

TRANSCRIPT = "\n".join(
    [
        "[00:00:05] GM: Old Brannoc waits by the ferry at Saltmere.",
        "[00:00:12] Kira: I pay Brannoc ten silver for the map.",
        "[00:00:20] Tomas: Let's ask about the Ashen Road later.",
    ]
)


def _ok(
    summary: str, evidence: tuple[int, ...], kind: str = "social"
) -> BeatValidation:
    return BeatValidation(
        beat=Beat(
            t_start=evidence[0],
            t_end=evidence[-1],
            actors=("Kira",),
            kind=kind,
            summary=summary,
            evidence=evidence,
        )
    )


def test_names_are_sorted_by_where_the_model_could_have_read_them():
    cited_beat = _ok("Kira paid Brannoc ten silver for the map at Saltmere.", (5, 12))
    elsewhere = _ok("Kira mentioned the Ashen Road.", (12,))
    invented = _ok("Kira paid Brannoc and left for Ironroot Hold.", (12,))

    detail = score_detail([cited_beat, elsewhere, invented], TRANSCRIPT)

    # "Kira" opens every sentence and still counts: a speaker label is a name,
    # so it vouches for the capital a sentence's first word would otherwise owe
    # to grammar.
    assert detail.beats == 3
    assert detail.names_cited == 6  # Kira x3, Brannoc x2, Saltmere
    assert detail.names_elsewhere == 1  # "Ashen Road", not in line 00:00:12
    assert detail.names_invented == 1
    assert detail.invented == ("Ironroot Hold",)


def test_only_verified_story_beats_count():
    failed = BeatValidation(
        beat=_ok("Kira found Ironroot Hold.", (12,)).beat, problems=("no citation",)
    )
    admin = _ok("Kira asked about the Ironroot Hold rules.", (12,), kind=TABLE_ADMIN)

    detail = score_detail([failed, admin, _ok("Kira paid.", (12,))], TRANSCRIPT)

    assert detail.beats == 1
    assert detail.words == 2
    assert detail.names_invented == 0


def test_a_name_in_the_speaker_legend_is_not_invented():
    beat = _ok("Kira thanked Vesper.", (12,))

    assert score_detail([beat], TRANSCRIPT).names_invented == 1
    assert (
        score_detail([beat], TRANSCRIPT, "Player Ann plays Vesper").names_invented == 0
    )


def test_the_report_renders_a_total_and_names_what_was_invented():
    class _Result:
        fixture_id = "f"
        skipped_reason = None
        detail = score_detail([_ok("Kira met Zarn.", (12,))], TRANSCRIPT)

    report = render_detail_report([_Result()])

    assert "TOTAL" in report
    assert "invented: Zarn" in report
