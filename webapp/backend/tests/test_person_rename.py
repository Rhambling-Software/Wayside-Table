"""A name change rewrites the old name in the person's past sessions (#1377)."""

import json
import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.models.campaign import Campaign
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_beat import SessionBeat, SummarisationRun
from app.models.session_summary_version import SessionSummaryVersion
from app.models.session_transcript_version import SessionTranscriptVersion
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from app.services.person_rename import (
    rename_in_prose,
    rename_label,
    rename_person,
)

OLD = "Ann Realname"
NEW = "Ash"
MINE = "ren-mine-1111"
THEIRS = "ren-other-2222"


def test_rename_label_forms():
    assert rename_label(OLD, OLD, NEW) == NEW
    assert rename_label(f"{OLD} (Thoradin)", OLD, NEW) == f"{NEW} (Thoradin)"
    assert rename_label(f"{OLD} (1111)", OLD, NEW) == f"{NEW} (1111)"
    assert rename_label(f"{OLD} (1111-2)", OLD, NEW) == f"{NEW} (1111-2)"
    assert (
        rename_label(f"{OLD} (Thoradin) (1111)", OLD, NEW) == f"{NEW} (Thoradin) (1111)"
    )
    assert rename_label("GM", OLD, NEW) == "GM"
    assert rename_label("Thoradin", OLD, NEW) == "Thoradin"
    assert rename_label(f"{OLD}son", OLD, NEW) == f"{OLD}son"
    assert rename_label(OLD, OLD, OLD) == OLD
    assert rename_label(OLD, "", NEW) == OLD


def test_prose_is_whole_word_and_case_sensitive():
    assert rename_in_prose("Ann hit it. Anne ran. ann sat.", "Ann", "Ash") == (
        "Ash hit it. Anne ran. ann sat."
    )
    assert rename_in_prose("Ann's axe", "Ann", "Ash") == "Ash's axe"


async def _seed(db, tmp_path=None):
    suffix = uuid.uuid4()
    gm = User(
        oidc_sub=f"ren-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="Ren GM",
        email=f"ren-gm-{suffix}@test.example",
    )
    person = User(
        oidc_sub=f"ren-p-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name=NEW,
        email=f"ren-p-{suffix}@test.example",
    )
    db.add_all([gm, person])
    await db.flush()
    campaign = Campaign(name=f"Ren {suffix}", owner_id=gm.id)
    db.add(campaign)
    await db.flush()
    db.add(
        PlatformLink(
            user_id=person.id,
            platform=PlatformType.discord,
            platform_user_id=MINE,
            verified_at=datetime.now(timezone.utc),
        )
    )
    transcript = (
        f"[00:00:01] {OLD}: I am {OLD} and Anne agrees\n"
        "[00:00:05] Bob: Hello Ann Realname\n"
        f"[00:00:09] {OLD}: bye"
    )
    summary = f"{OLD} fought. Anne Realname watched; Bob cheered {OLD}."
    session = Session(
        campaign_id=campaign.id,
        title="S",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm.id,
        transcript=transcript,
        summary=summary,
    )
    if tmp_path is not None:
        session.audio_file_path = str(tmp_path)
    db.add(session)
    await db.flush()
    for seq, owner, label in [(0, MINE, OLD), (1, THEIRS, "Bob"), (2, MINE, OLD)]:
        db.add(
            TranscriptSegment(
                session_id=session.id,
                seq=seq,
                track_owner_id=owner,
                speaker_label=label,
                start_seconds=float(seq),
                end_seconds=float(seq) + 1,
                text="words",
            )
        )
    db.add(
        SessionTranscriptVersion(
            session_id=session.id, text=transcript, source="pipeline"
        )
    )
    db.add(SessionSummaryVersion(session_id=session.id, text=summary, source="pipeline"))
    run = SummarisationRun(
        session_id=session.id,
        speaker_legend=[
            {"owner_id": MINE, "label": OLD, "display_name": OLD, "role": "player"},
            {"owner_id": THEIRS, "label": "Bob", "display_name": "Bob", "role": "player"},
        ],
    )
    db.add(run)
    await db.flush()
    db.add(
        SessionBeat(
            run_id=run.id,
            t_start=0.0,
            t_end=1.0,
            actors=[OLD, "Bob"],
            kind="story",
            summary=f"{OLD} swings",
        )
    )
    await db.flush()
    return person, session, run


async def _all_text(db, session):
    await db.refresh(session)
    parts = [session.transcript, session.summary]
    for model in (SessionTranscriptVersion, SessionSummaryVersion):
        parts += [
            v.text
            for v in (await db.scalars(select(model).where(model.session_id == session.id)))
        ]
    parts += [
        s.speaker_label
        for s in await db.scalars(
            select(TranscriptSegment).where(TranscriptSegment.session_id == session.id)
        )
    ]
    for run in await db.scalars(
        select(SummarisationRun).where(SummarisationRun.session_id == session.id)
    ):
        parts.append(json.dumps(run.speaker_legend))
        for beat in await db.scalars(
            select(SessionBeat).where(SessionBeat.run_id == run.id)
        ):
            parts += [beat.summary, json.dumps(beat.actors)]
    return "\n".join(p for p in parts if p)


async def test_rename_rewrites_every_store(db, tmp_path):
    (tmp_path / "speakers.json").write_text(json.dumps({MINE: OLD, THEIRS: "Bob"}))
    person, session, run = await _seed(db, tmp_path)

    counts = await rename_person(db, person, OLD, NEW)
    await db.flush()
    db.expire_all()

    assert counts["segments"] == 2
    session = await db.get(Session, session.id)
    # Labels change; spoken words do not.
    assert session.transcript.splitlines() == [
        f"[00:00:01] {NEW}: I am {OLD} and Anne agrees",
        "[00:00:05] Bob: Hello Ann Realname",
        f"[00:00:09] {NEW}: bye",
    ]
    # Prose changes, whole word only.
    assert session.summary == f"{NEW} fought. Anne Realname watched; Bob cheered {NEW}."
    labels = list(
        await db.scalars(
            select(TranscriptSegment.speaker_label)
            .where(TranscriptSegment.session_id == session.id)
            .order_by(TranscriptSegment.seq)
        )
    )
    assert labels == [NEW, "Bob", NEW]
    version = await db.scalar(
        select(SessionTranscriptVersion).where(
            SessionTranscriptVersion.session_id == session.id
        )
    )
    assert version.text.startswith(f"[00:00:01] {NEW}:")
    assert (
        await db.scalar(
            select(SessionSummaryVersion.text).where(
                SessionSummaryVersion.session_id == session.id
            )
        )
    ).startswith(NEW)
    run = await db.get(SummarisationRun, run.id)
    assert run.speaker_legend[0]["label"] == NEW
    assert run.speaker_legend[0]["display_name"] == NEW
    assert run.speaker_legend[1]["label"] == "Bob"
    beat = await db.scalar(select(SessionBeat).where(SessionBeat.run_id == run.id))
    assert beat.actors == [NEW, "Bob"]
    assert beat.summary == f"{NEW} swings"
    assert json.loads((tmp_path / "speakers.json").read_text()) == {
        MINE: NEW,
        THEIRS: "Bob",
    }
    # No new transcript version for a rename.
    assert (
        len(
            list(
                await db.scalars(
                    select(SessionTranscriptVersion).where(
                        SessionTranscriptVersion.session_id == session.id
                    )
                )
            )
        )
        == 1
    )


async def test_audit_row_names_no_one(db):
    person, session, _ = await _seed(db)
    await rename_person(db, person, OLD, NEW)
    await db.flush()
    rows = list(
        await db.scalars(
            select(AuditLog).where(AuditLog.event == "user.rename_propagated")
        )
    )
    assert len(rows) == 1
    blob = json.dumps([rows[0].description, rows[0].context, rows[0].target_id])
    assert OLD not in blob and NEW not in blob
    assert rows[0].actor_id == person.id


async def test_noop_when_unchanged_or_unlinked(db):
    person, session, _ = await _seed(db)
    assert await rename_person(db, person, OLD, OLD) == {}
    assert await rename_person(db, person, "", NEW) == {}
    stranger = User(
        oidc_sub=f"ren-s-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Stranger",
        email=f"ren-s-{uuid.uuid4()}@test.example",
    )
    db.add(stranger)
    await db.flush()
    assert await rename_person(db, stranger, OLD, NEW) == {}
    assert OLD in (await _all_text(db, session))


async def test_patch_me_triggers_rename(db, gm_client, gm_user):
    person, session, _ = await _seed(db)
    # Point the authenticated user at the seeded Discord track.
    db.add(
        PlatformLink(
            user_id=gm_user.id,
            platform=PlatformType.discord,
            platform_user_id=THEIRS,
            verified_at=datetime.now(timezone.utc),
        )
    )
    gm_user.display_name_override = "Bob"
    await db.flush()
    resp = await gm_client.patch("/api/me", json={"display_name_override": "Robert"})
    assert resp.status_code == 200
    labels = set(
        await db.scalars(
            select(TranscriptSegment.speaker_label).where(
                TranscriptSegment.session_id == session.id
            )
        )
    )
    assert labels == {OLD, "Robert"}
    # Someone else's lines are untouched.
    await db.refresh(session)
    assert f"[00:00:01] {OLD}:" in session.transcript
    assert "[00:00:05] Robert:" in session.transcript


async def test_patch_me_unchanged_name_does_nothing(db, gm_client, gm_user):
    gm_user.display_name_override = "Same"
    await db.flush()
    resp = await gm_client.patch(
        "/api/me", json={"display_name_override": "Same", "timezone": "UTC"}
    )
    assert resp.status_code in (200, 422)
    assert (
        await db.scalar(
            select(AuditLog).where(AuditLog.event == "user.rename_propagated")
        )
        is None
    )
