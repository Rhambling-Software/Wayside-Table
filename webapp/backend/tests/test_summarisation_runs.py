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
from app.services.summary_writer import SummarisationRecord
from app.services.beat_service import Beat, BeatValidation
from app.services.speaker_service import GM_LABEL, SpeakerIdentity
from app.tasks.recording_tasks import _persist_summarisation_run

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
    campaign = Campaign(name=f"Beats Campaign {suffix}", owner_id=gm.id)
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


async def test_a_prose_fallback_run_is_recorded_as_one(db):
    """The prose fallback is the case most worth recording, and it was the one
    case that left no trace at all.

    This test used to assert the opposite — that a run with no beats records
    nothing — on the reasoning that an empty row reads as "this run found no
    events". That reasoning held only while the columns were all counts. With
    `used_beats` the row is unambiguous, and skipping it meant the sessions
    where chronology and attribution were *trusted rather than checked* were
    exactly the sessions with no provenance (#333).
    """
    session = await _session(db)

    await _persist_summarisation_run(
        db, session, record=SummarisationRecord(), identities=IDENTITIES, model=""
    )

    [run] = await _run_rows(db, session.id)
    assert run.used_beats is False
    assert run.beats_extracted == 0


async def test_a_beats_run_is_marked_as_having_used_them(db):
    session = await _session(db)

    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(
            validations=[_validation("Kira disarmed it")], used_beats=True
        ),
        identities=IDENTITIES,
        model="",
    )

    assert (await _run_rows(db, session.id))[0].used_beats is True


async def test_the_critic_count_and_the_schema_flag_are_persisted(db):
    """Both were computed on every run and dropped on the floor — #334's commit
    message claimed the first one landed here, and it did not (#332, #334)."""
    session = await _session(db)

    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(
            validations=[_validation("Kira disarmed it")],
            unsupported_sentences=3,
            schema_degraded=True,
        ),
        identities=IDENTITIES,
        model="",
    )

    [run] = await _run_rows(db, session.id)
    assert run.unsupported_sentences == 3
    assert run.schema_degraded is True


async def test_a_failure_to_record_never_costs_the_summary(db, caplog):
    """Provenance is worth less than the thing the GM asked for.

    If this raised, a bad write here would fail audio processing and lose a
    summary that was otherwise fine — trading a small gap for a large one.

    Note this exercises the *pre-database* failure only — see
    `test_a_database_failure_leaves_the_session_still_committable` for the one
    that matters.
    """
    session = await _session(db)
    record = SummarisationRecord(validations=[_validation("x")])

    # An identity missing the attributes the legend build reads.
    await _persist_summarisation_run(
        db, session, record=record, identities=[object()], model=""
    )

    assert await _run_rows(db, session.id) == []


async def test_a_database_failure_leaves_the_session_still_committable(db):
    """The failure mode the test above cannot reach (#332).

    Passing `identities=[object()]` raises inside the legend comprehension,
    *before* any DB call — so it never touches the transaction and would pass
    unchanged whether or not the write is protected. The real hazard is a
    `flush()` that raises: that leaves the AsyncSession needing rollback, and
    catching the exception does not clear it, so the *next* commit — the one
    writing transcript and summary — fails with PendingRollbackError. Losing
    the summary because provenance failed is exactly backwards.

    A NUL byte is the realistic trigger: Postgres rejects \\x00 in a text
    column, and a model can emit one.
    """
    session = await _session(db)
    session.summary = "A summary the GM asked for."

    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(
            validations=[_validation("a beat with a \x00 in it")]
        ),
        identities=IDENTITIES,
        model="qwen3.5",
    )

    # Provenance was lost...
    assert await _run_rows(db, session.id) == []
    # ...and the session is still writable, which is the whole point.
    await db.commit()
    refreshed = await db.get(Session, session.id)
    assert refreshed.summary == "A summary the GM asked for."


# ── Reading them back (#424's API surface) ───────────────────────────────────


async def test_a_run_reads_back_with_its_citations_resolved(db):
    """A beat's evidence is stored as seconds; a GM needs the line.

    Resolution happens against the session's current transcript, so what a
    reader sees is what the transcript says now, not a stale copy.
    """
    from app.services import session_beat_service

    session = await _session(db)
    session.transcript = "\n".join(
        [
            "[00:00:25] Kira: I check the rune for a disarm sequence.",
            "[00:01:05] Kira: Got it. The rune goes dark.",
        ]
    )
    await db.flush()

    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(
            validations=[_validation("Kira disarmed the rune trap", evidence=(25, 65))]
        ),
        identities=IDENTITIES,
        model="qwen3.5",
    )

    run = await session_beat_service.latest_run(db, session.id)
    body = session_beat_service.to_response(run, session.transcript)

    assert len(body.beats) == 1
    beat = body.beats[0]
    assert beat.verified is True
    assert beat.range_label == "00:00:25-00:00:35"
    assert [line.timestamp for line in beat.evidence] == ["00:00:25", "00:01:05"]
    assert "disarm sequence" in beat.evidence[0].text


async def test_a_citation_whose_line_is_gone_still_appears(db):
    """A GM edit can remove a cited line, and erasure redacts spoken text.

    Dropping the entry would quietly shorten the evidence list and make a beat
    look less supported than it was when the validator confirmed it. "This beat
    cited here, and here is now empty" is the honest rendering.
    """
    from app.services import session_beat_service

    session = await _session(db)
    session.transcript = "[00:00:25] Kira: still here.\n"
    await db.flush()

    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(
            validations=[_validation("cited a line since removed", evidence=(25, 900))]
        ),
        identities=IDENTITIES,
        model="",
    )

    run = await session_beat_service.latest_run(db, session.id)
    body = session_beat_service.to_response(run, session.transcript)

    evidence = body.beats[0].evidence
    assert [line.timestamp for line in evidence] == ["00:00:25", "00:15:00"]
    assert evidence[0].text is not None
    assert evidence[1].text is None


async def test_a_session_with_no_recorded_run_reads_as_empty_not_an_error(db):
    """Sessions summarised before beats were persisted have no rows, and none
    can be reconstructed. Empty must mean "no record", never "no events"."""
    from app.services import session_beat_service

    session = await _session(db)

    assert await session_beat_service.list_runs(db, session.id) == []
    assert await session_beat_service.latest_run(db, session.id) is None


async def test_runs_come_back_newest_first(db):
    """Comparing a reprocess against what it replaced is the reason runs are
    kept rather than overwritten (#423)."""
    from app.services import session_beat_service

    session = await _session(db)
    for name in ("first", "second"):
        await _persist_summarisation_run(
            db,
            session,
            record=SummarisationRecord(validations=[_validation(name)]),
            identities=IDENTITIES,
            model=name,
        )

    runs = await session_beat_service.list_runs(db, session.id)
    assert [r.model for r in runs] == ["second", "first"]


# ── A summary the model ran out of budget to finish (#338) ────────────────────


async def test_a_truncated_prose_run_is_recorded_despite_having_no_beats(db):
    """The one case where an empty run row earns its place.

    `test_a_run_with_no_beats_records_nothing` is the general rule and still
    holds. Truncation is the exception: the prose fallback produces no beats, so
    under that rule a summary cut off mid-sentence left no trace anywhere a GM
    could reach — only a line in a worker log. That is what made "return the
    partial prose" shade from lenient into silent.
    """
    session = await _session(db)

    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(truncated=True),
        identities=IDENTITIES,
        model="qwen3.5",
    )

    runs = await _run_rows(db, session.id)
    assert len(runs) == 1
    assert runs[0].truncated is True
    assert runs[0].beats_extracted == 0


async def test_an_untruncated_run_is_not_marked(db):
    """A flag set on every run tells a GM nothing."""
    session = await _session(db)

    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(validations=[_validation("Kira disarmed it")]),
        identities=IDENTITIES,
        model="qwen3.5",
    )

    assert (await _run_rows(db, session.id))[0].truncated is False


async def test_truncation_reaches_the_api(db):
    """Persisting it is only half the point — #424 renders this to the GM."""
    from app.services import session_beat_service

    session = await _session(db)
    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(
            validations=[_validation("Kira disarmed it")], truncated=True
        ),
        identities=IDENTITIES,
        model="qwen3.5",
    )

    run = await session_beat_service.latest_run(db, session.id)
    body = session_beat_service.to_response(run, session.transcript or "")

    assert body.truncated is True
    # Truncation is about the prose stopping early, not about the events being
    # incomplete — a client must be able to tell those apart.
    assert len(body.beats) == 1
    assert body.beats[0].verified is True
