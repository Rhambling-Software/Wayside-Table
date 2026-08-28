"""The events behind a summary outlive the task that made them (#332, #333, #329).

Beats used to exist for the length of one Celery task. The summary was the only
artifact of a run, so a beat "flagged rather than dropped" was flagged into a log
nobody reads, validation rate could not be tracked over time, and nothing
downstream could be built on structure that did not survive.
"""

import uuid

from sqlalchemy import select

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_beat import SessionBeat, SummarisationRun
from app.models.user import User
from app.services.audio_service import SummarisationRecord
from app.services.beat_service import Beat, BeatValidation
from app.services.speaker_service import GM_LABEL, SpeakerIdentity
from app.tasks.reminder_tasks import _persist_summarisation_run

IDENTITIES = [
    SpeakerIdentity(owner_id="1", label=GM_LABEL, role="gm", display_name="Ryan"),
    SpeakerIdentity(
        owner_id="2",
        label="Kira",
        role="player",
        display_name="ash",
        character_name="Kira",
        characters=("Kira", "Whiskers"),
    ),
]


def _validation(summary, *, problems=(), t=25, actors=("Kira",), evidence=(25,)):
    return BeatValidation(
        beat=Beat(
            t_start=t,
            t_end=t + 10,
            actors=tuple(actors),
            kind="decision",
            summary=summary,
            evidence=tuple(evidence),
        ),
        problems=tuple(problems),
    )


async def _session(db):
    suffix = uuid.uuid4()
    gm = User(
        oidc_sub=f"beats-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="GM",
        email=f"beats-{suffix}@test.example",
    )
    db.add(gm)
    await db.flush()
    campaign = Campaign(name=f"Beats Campaign {suffix}")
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


async def _run_rows(db, session_id):
    runs = (
        (
            await db.execute(
                select(SummarisationRun).where(
                    SummarisationRun.session_id == session_id
                )
            )
        )
        .scalars()
        .all()
    )
    return list(runs)


async def test_a_run_records_every_beat_and_its_verdict(db):
    session = await _session(db)
    record = SummarisationRecord(
        validations=[
            _validation("Kira disarmed the rune trap"),
            _validation(
                "Kira fought a dragon",
                problems=("cites 07:00:00, which is not in the transcript",),
                t=90,
            ),
        ],
        extraction_passes=2,
    )

    await _persist_summarisation_run(
        db, session, record=record, identities=IDENTITIES, model="qwen3.5"
    )

    runs = await _run_rows(db, session.id)
    assert len(runs) == 1
    assert runs[0].beats_extracted == 2
    assert runs[0].beats_valid == 1
    assert runs[0].extraction_passes == 2
    assert runs[0].model == "qwen3.5"


async def test_a_failed_beat_keeps_the_reason_it_failed(db):
    """The point of flagging rather than dropping (#333).

    A real event with a bad citation must not vanish — and "did not vanish" has
    to mean something a person can look at, not a line in a worker log.
    """
    session = await _session(db)
    record = SummarisationRecord(
        validations=[
            _validation(
                "Kira fought a dragon",
                problems=("'Kira' did not speak any cited line",),
            )
        ],
        extraction_passes=1,
    )

    await _persist_summarisation_run(
        db, session, record=record, identities=IDENTITIES, model=""
    )

    beat = (await db.execute(select(SessionBeat))).scalars().first()
    assert beat.problems == ["'Kira' did not speak any cited line"]
    assert beat.ok is False


async def test_the_legend_is_stored_as_it_was_used(db):
    """Not as it would be recomputed later.

    A member's active character can change (#330), so re-deriving the legend for
    an old run would describe that session with names nobody used at the time.
    """
    session = await _session(db)
    record = SummarisationRecord(validations=[_validation("something")])

    await _persist_summarisation_run(
        db, session, record=record, identities=IDENTITIES, model=""
    )

    legend = (await _run_rows(db, session.id))[0].speaker_legend
    assert [entry["label"] for entry in legend] == [GM_LABEL, "Kira"]
    kira = legend[1]
    assert kira["role"] == "player"
    assert kira["characters"] == ["Kira", "Whiskers"]


async def test_reprocessing_appends_a_run_rather_than_replacing_one(db):
    """Two runs over the same audio genuinely differ (#423).

    Overwriting would destroy the record of what an earlier summary was built
    from, at exactly the moment a GM is reprocessing in order to compare.
    """
    session = await _session(db)

    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(validations=[_validation("first run")]),
        identities=IDENTITIES,
        model="",
    )
    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(
            validations=[_validation("second run"), _validation("and another", t=60)]
        ),
        identities=IDENTITIES,
        model="",
    )

    runs = await _run_rows(db, session.id)
    assert len(runs) == 2
    assert sorted(r.beats_extracted for r in runs) == [1, 2]


async def test_evidence_is_stored_as_seconds_not_rendered_text(db):
    """Tracing a beat back to its lines must not depend on the transcript's
    rendered format, which #345 changed once already."""
    session = await _session(db)
    record = SummarisationRecord(
        validations=[_validation("cited twice", evidence=(25, 65))]
    )

    await _persist_summarisation_run(
        db, session, record=record, identities=IDENTITIES, model=""
    )

    beat = (await db.execute(select(SessionBeat))).scalars().first()
    assert beat.evidence_seconds == [25, 65]


async def test_a_run_with_no_beats_records_nothing(db):
    """The prose fallback has no beats to record, and an empty run row would be
    a record of nothing that later reads as a run that found nothing."""
    session = await _session(db)

    await _persist_summarisation_run(
        db, session, record=SummarisationRecord(), identities=IDENTITIES, model=""
    )

    assert await _run_rows(db, session.id) == []


async def test_a_failure_to_record_never_costs_the_summary(db, caplog):
    """Provenance is worth less than the thing the GM asked for.

    If this raised, a bad write here would fail audio processing and lose a
    summary that was otherwise fine — trading a small gap for a large one.
    """
    session = await _session(db)
    record = SummarisationRecord(validations=[_validation("x")])

    # An identity missing the attributes the legend build reads.
    await _persist_summarisation_run(
        db, session, record=record, identities=[object()], model=""
    )

    assert await _run_rows(db, session.id) == []
