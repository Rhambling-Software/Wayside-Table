"""The same words at the same second are one beat (#588, the exact half).

A real run kept three pairs of beats word for word — "Clio discovers the water
is much deeper…" twice at 00:04:56, "The GM confirms there are plants growing in
the area" twice at 00:34:29, "Viquilonto (Viq) finds a journal tucked under a
rock" twice at 00:47:09 — because the older rule wants a shared citation *and*
an overlapping actor, and the copies had drifted apart on one or the other.

Only the judgement-free part of #588 is here: same start second, same text once
case, whitespace and edge punctuation are set aside. Same-moment rewordings and
split moments need judgement, and #588 stays open for them — so several tests
below pin what must *not* collapse.
"""

import uuid

import pytest

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.providers.llm import LLMConfig
from app.services import beat_service, session_beat_service, summary_writer
from app.services.summary_writer import SummarisationRecord, TranscriptWindow
from app.services.beat_service import (
    DEDUPE_EXACT_DUPLICATE,
    DEDUPE_SAME_EVENT,
    Beat,
    BeatValidation,
    dedupe_beats,
)
from app.services.speaker_service import SpeakerIdentity
from app.tasks.recording_tasks import _persist_summarisation_run

CLIO = "Clio discovers the water is much deeper than it looked"


def _v(summary, *, t=296, actors=("Clio",), evidence=(296,), ok=True):
    return BeatValidation(
        beat=Beat(
            t_start=t,
            t_end=t + 10,
            actors=tuple(actors),
            kind="reveal",
            summary=summary,
            evidence=tuple(evidence),
        ),
        problems=() if ok else ("cited 07:00:00, which is not in the transcript",),
    )


# ── 1. What collapses ─────────────────────────────────────────────────────────


def test_identical_beats_at_the_same_second_collapse_to_the_first():
    """Different citations, so the older rule never saw these as one event."""
    first = _v(CLIO, evidence=(296,))
    second = _v(CLIO, evidence=(301,))
    removed: dict[str, int] = {}

    kept = dedupe_beats([first, second], removed=removed)

    assert kept == [first]
    assert removed == {DEDUPE_EXACT_DUPLICATE: 1}


@pytest.mark.parametrize(
    "variant",
    [
        CLIO.upper(),
        "clio discovers the water is much deeper than it looked",
        "Clio  discovers the water\nis much   deeper than it looked",
        f"  {CLIO}.  ",
        f"“{CLIO}…”",
        f"{CLIO}!",
    ],
)
def test_case_whitespace_and_edge_punctuation_do_not_make_a_difference(variant):
    first = _v(CLIO, evidence=(296,))

    kept = dedupe_beats([first, _v(variant, evidence=(301,))])

    assert kept == [first]


def test_the_copies_actors_and_citations_are_not_merged():
    """The survivor's citations were checked as a set against its own actors;
    borrowing the other copy's would make a beat nobody validated."""
    first = _v(CLIO, actors=("Clio",), evidence=(296,))
    second = _v(CLIO, actors=("Idani",), evidence=(301,))

    [survivor] = dedupe_beats([first, second])

    assert survivor.beat.actors == ("Clio",)
    assert survivor.beat.evidence == (296,)


def test_a_verified_copy_replaces_an_unverified_first_one():
    """ "Keep the first" must not mean "keep the one the validator rejected" —
    that is the inversion #333 fixed for the older rule."""
    unverified = _v(CLIO, evidence=(296,), ok=False)
    verified = _v(CLIO, evidence=(301,))

    assert dedupe_beats([unverified, verified]) == [verified]
    assert dedupe_beats([verified, unverified]) == [verified]


# ── 2. What does not ──────────────────────────────────────────────────────────


def test_the_same_words_at_a_different_second_are_two_beats():
    first = _v(CLIO, t=296, evidence=(296,))
    later = _v(CLIO, t=2069, evidence=(2069,))

    assert dedupe_beats([first, later]) == [first, later]


def test_different_words_at_the_same_second_are_two_beats():
    """Two things happened at 00:34:29; that is not a duplicate."""
    plants = _v(
        "The GM confirms there are plants growing in the area",
        t=2069,
        actors=("GM",),
        evidence=(2069,),
    )
    journal = _v(
        "Viquilonto (Viq) finds a journal tucked under a rock",
        t=2069,
        actors=("Viq",),
        evidence=(2070,),
    )

    assert dedupe_beats([plants, journal]) == [plants, journal]


def test_a_reworded_copy_is_left_for_judgement():
    """The other half of #588, deliberately not attempted here."""
    first = _v(CLIO, evidence=(296,))
    reworded = _v("Clio realises the water is far deeper", evidence=(301,))

    assert dedupe_beats([first, reworded]) == [first, reworded]


def test_punctuation_inside_the_text_still_counts():
    """Only the *edges* are stripped: an apostrophe mid-word changes the words."""
    first = _v("Viq finds the journal's key", evidence=(2829,))
    other = _v("Viq finds the journals key", evidence=(2830,))

    assert dedupe_beats([first, other]) == [first, other]


# ── 3. The older rule, unchanged ──────────────────────────────────────────────


def test_the_older_rule_still_wins_where_it_applies():
    """The exact rule is a fallback, so a beat the older rule would have merged
    is merged into the same survivor as before — even when it is also word for
    word identical to a different kept beat."""
    lock = _v("Kira picks the lock", t=25, actors=("Kira",), evidence=(25,))
    trap = _v("Kira disarms the trap", t=25, actors=("Kira",), evidence=(65,))
    # Same event as `lock` (shared citation, same actor); same words as `trap`.
    candidate = _v("Kira disarms the trap", t=25, actors=("Kira",), evidence=(25,))
    removed: dict[str, int] = {}

    kept = dedupe_beats([lock, trap, candidate], removed=removed)

    assert kept == [lock, trap]
    assert removed == {DEDUPE_SAME_EVENT: 1}


def test_nothing_is_counted_when_nothing_is_removed():
    beats = [_v(CLIO, t=296), _v("Viq finds a journal", t=2829, evidence=(2829,))]
    removed: dict[str, int] = {}

    assert dedupe_beats(beats, removed=removed) == beats
    assert removed == {}


# ── 4. Counted on the run ─────────────────────────────────────────────────────

TRANSCRIPT = "\n".join(
    [
        "[00:00:10] Kira: I shove the door.",
        "[00:00:10] Bryn: I shove it with her.",
        "[00:00:40] Kira: It gives way.",
    ]
)

IDENTITIES = [
    SpeakerIdentity(owner_id="1", label="Kira", role="player", display_name="ash"),
    SpeakerIdentity(owner_id="2", label="Bryn", role="player", display_name="bo"),
]


def _raw(actor: str) -> dict:
    return {
        "t_start": "00:00:10",
        "t_end": "00:00:10",
        "actors": [actor],
        "type": "other",
        "summary": "The door is shoved open",
        "evidence": ["00:00:10"],
    }


async def _gather(extract, record):
    window = TranscriptWindow(
        index=0,
        total=1,
        text=TRANSCRIPT,
        start_label="00:00:00",
        end_label="00:00:40",
    )
    return await summary_writer.gather_validated_beats(
        [window],
        "Campaign: X\n\n",
        extract=extract,
        transcript=TRANSCRIPT,
        identities=IDENTITIES,
        record=record,
    )


async def test_the_run_counts_every_beat_dedupe_removed(caplog):
    """Both rules, every pass. Each pass returns the same two beats — one line,
    two speakers, the same words — so:

    * pass 1: Bryn's copy is an exact duplicate of Kira's (1 exact);
    * pass 2: Kira's re-found beat is the same event as pass 1's (1 same-event),
      and Bryn's is again an exact duplicate (1 exact).
    """

    async def _extract(prompt, **kwargs):
        return [_raw("Kira"), _raw("Bryn")]

    record = SummarisationRecord()
    with caplog.at_level("INFO"):
        validations = await _gather(_extract, record)

    assert [v.beat.actors for v in validations] == [("Kira",)]
    assert record.extraction_passes == 2
    assert record.beats_collapsed == 3
    # The whole run's figure, with the new rule's share reported apart.
    assert any(
        "Dedupe removed 3 beat(s)" in m
        and "1 by shared citation" in m
        and "2 exact duplicate(s)" in m
        for m in caplog.messages
    ), caplog.messages


async def test_a_run_that_extracted_nothing_records_zero_not_none():
    """Dedupe ran and removed nothing: 0 is a measurement, None is not."""

    async def _extract(prompt, **kwargs):
        return []

    record = SummarisationRecord()
    await _gather(_extract, record)

    assert record.beats_collapsed == 0
    assert SummarisationRecord().beats_collapsed is None


def _target() -> LLMConfig:
    return LLMConfig(
        endpoint_url="http://llm.example",
        api_key="",
        model="m",
        provider="llamacpp",
        context_tokens=200_000,
    )


@pytest.fixture
def prose(monkeypatch):
    async def _dispatch(prompt, *, target, system_prompt, record=None):
        return "Kira and Bryn shoved the door open."

    monkeypatch.setattr(summary_writer, "_dispatch_prose", _dispatch)


async def test_a_prose_mode_run_records_none(prose):
    record = SummarisationRecord()

    await summary_writer.summarise(
        TRANSCRIPT,
        "Campaign",
        None,
        _target(),
        identities=IDENTITIES,
        record=record,
        use_beats=False,
    )

    assert record.used_beats is False
    assert record.beats_collapsed is None


async def test_a_run_that_fell_back_to_prose_keeps_its_count(prose, monkeypatch):
    """Unlike `windows_failed`, which describes the prose: this describes the
    beats, and a run that fell back still stores them."""

    async def _extract(prompt, **kwargs):
        # Cites a line nobody spoke, so nothing verifies and the run falls back.
        return [dict(_raw("Kira"), evidence=["09:00:00"])]

    monkeypatch.setattr(beat_service, "extract_beats", _extract)
    record = SummarisationRecord()

    await summary_writer.summarise(
        TRANSCRIPT,
        "Campaign",
        None,
        _target(),
        identities=IDENTITIES,
        record=record,
    )

    assert record.used_beats is False
    assert isinstance(record.beats_collapsed, int)
    assert record.beats_collapsed >= 1


# ── 5. Stored ─────────────────────────────────────────────────────────────────


async def _session_row(db):
    suffix = uuid.uuid4()
    gm = User(
        oidc_sub=f"dupes-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="GM",
        email=f"dupes-{suffix}@test.example",
    )
    db.add(gm)
    await db.flush()
    campaign = Campaign(name=f"Dupes Campaign {suffix}", owner_id=gm.id)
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


async def test_the_count_reaches_the_run_and_the_response(db):
    session = await _session_row(db)

    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(beats_collapsed=3),
        identities=[],
        model="m",
    )

    run = await session_beat_service.latest_run(db, session.id)
    assert run.beats_collapsed == 3
    assert session_beat_service.to_response(run, transcript="").beats_collapsed == 3


async def test_an_unmeasured_run_stores_null(db):
    session = await _session_row(db)

    await _persist_summarisation_run(
        db, session, record=SummarisationRecord(), identities=[], model="m"
    )

    run = await session_beat_service.latest_run(db, session.id)
    assert run.beats_collapsed is None
    assert session_beat_service.to_response(run, transcript="").beats_collapsed is None
