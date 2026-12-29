"""Transcript versions and Process again (#1491).

* Every write of ``sessions.transcript`` records a version, and only the last
  five are kept (Q285). A test fails if a new write path is added without one.
* The GM sees them and puts one back; putting back is itself a version.
* Erasure scrubs a member's words from **every** stored version, including a
  version of a session whose current text no longer has them.
* Retention removes the versions with the transcript.
* Export and import carry every version of both texts (Q286); an import keeps
  the transcript's last five.
* Process again: GM only (and the admin route), refused when the audio is
  gone, the session approved, already processing, or the transcript binned.
"""

import ast
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import func, select

from app.config import settings
from app.models.audit_log import AuditLog
from app.models.campaign import CampaignMember, MemberRole
from app.models.session import AudioProcessingStatus, Session
from app.models.session_summary_version import SessionSummaryVersion
from app.models.session_transcript_version import (
    KEEP_VERSIONS,
    TRANSCRIPT_VERSION_SOURCES,
    SessionTranscriptVersion,
)
from app.services import reprocess_service, summary_versions, transcript_versions
from tests.import_answer import import_answer

BACKEND = Path(__file__).resolve().parents[1]


async def _versions(db, session) -> list[SessionTranscriptVersion]:
    return await transcript_versions.list_for_session(db, session.id)


async def _write(db, session, text, source="pipeline", **kw):
    session.transcript = text
    await transcript_versions.record(db, session, source=source, **kw)
    await db.commit()
    await db.refresh(session)


def _url(session, suffix=""):
    return f"/api/sessions/{session.id}/transcript-versions{suffix}"


# ── 1. The model, the migration and the cap ──────────────────────────────────


def test_the_migration_spells_the_models_sources():
    from importlib import util

    path = BACKEND / "alembic/versions/a1491b2c3d4e_session_transcript_versions.py"
    spec = util.spec_from_file_location("m1491", path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.SOURCES == TRANSCRIPT_VERSION_SOURCES
    assert module.down_revision == "f1464a1b2c3d"


async def test_only_the_last_five_are_kept_oldest_dropped_first(
    db, ready_audio_session
):
    for n in range(7):
        await _write(db, ready_audio_session, f"take {n}")

    versions = await _versions(db, ready_audio_session)
    assert KEEP_VERSIONS == 5
    assert [v.text for v in versions] == [f"take {n}" for n in (6, 5, 4, 3, 2)]


async def test_the_cap_is_per_session(db, ready_audio_session, confirmed_session):
    for n in range(6):
        await _write(db, ready_audio_session, f"a {n}")
    await _write(db, confirmed_session, "b 0")

    assert len(await _versions(db, ready_audio_session)) == 5
    assert [v.text for v in await _versions(db, confirmed_session)] == ["b 0"]


# ── 2. Every write path records one ──────────────────────────────────────────

#: Every place in ``app/`` that assigns ``<x>.transcript`` or builds a
#: ``Session(transcript=…)``, by file and enclosing function, and how it keeps
#: the versions. A new one fails the test below until it is added here, which
#: is the moment to decide how it records a version.
WRITERS = {
    # The pipeline: first run, retry and Process again.
    ("app/tasks/recording_tasks.py", "process_audio._run"): "records",
    # A room recording's transcription, naming its voices and naming a line (#1541).
    ("app/tasks/room_tasks.py", "_run_process_room_audio"): "records",
    ("app/services/room_recording.py", "rebuild_transcript"): "records",
    # A GM's put-back.
    ("app/services/transcript_versions.py", "put_back"): "is the version service",
    # An import.
    ("app/services/import_service.py", "import_campaign"): "records",
    # Retention clears the text and deletes the versions with it.
    ("app/tasks/cleanup_tasks.py", "_sweep_retention_windows"): "deletes",
    # Erasure applies the scrub; run_member_erasure scrubs every version and
    # records the result (test below).
    ("app/tasks/erasure_tasks.py", "_apply_session_scrub"): "erasure",
    # A recording test's transcript, not a session's (D150).
    ("app/services/recording_test_service.py", "_run"): "not a session",
    # A person's rename relabels every version in place and records none:
    # a new version would be one more copy of the old name (#1377).
    ("app/services/person_rename.py", "rename_person"): "renames in place",
}

#: Writers that set fields from a request rather than by name; each must
#: record a version itself.
DYNAMIC_WRITERS = {("app/services/session_service.py", "update_session_with_plan")}


def _transcript_writes() -> set[tuple[str, str]]:
    found = set()
    for path in sorted((BACKEND / "app").rglob("*.py")):
        rel = path.relative_to(BACKEND).as_posix()
        stack: list[str] = []

        class Visitor(ast.NodeVisitor):
            def visit_FunctionDef(self, node):
                stack.append(node.name)
                self.generic_visit(node)
                stack.pop()

            visit_AsyncFunctionDef = visit_FunctionDef

            def visit_Assign(self, node):
                for target in node.targets:
                    if (
                        isinstance(target, ast.Attribute)
                        and target.attr == "transcript"
                    ):
                        found.add((rel, ".".join(stack)))
                self.generic_visit(node)

            def visit_Call(self, node):
                if isinstance(node.func, ast.Name) and node.func.id == "Session":
                    if any(k.arg == "transcript" for k in node.keywords):
                        found.add((rel, ".".join(stack)))
                self.generic_visit(node)

        Visitor().visit(ast.parse(path.read_text(encoding="utf-8")))
    return found


def _function_source(rel: str, dotted: str) -> str:
    source = (BACKEND / rel).read_text(encoding="utf-8")
    node = ast.parse(source)
    for name in dotted.split("."):
        node = next(
            n
            for n in ast.walk(node)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
        )
    return ast.get_source_segment(source, node)


def test_every_transcript_write_is_one_that_keeps_its_versions():
    """Fails when a new write of ``sessions.transcript`` appears without a
    decision about its version (#1491)."""
    found = _transcript_writes()
    assert found - set(WRITERS) == set(), (
        "A new write of .transcript: record a transcript version there "
        "(app.services.transcript_versions) and list it in WRITERS"
    )
    assert set(WRITERS) - found == set(), "WRITERS lists a write that is gone"
    for (rel, fn), how in WRITERS.items():
        if how == "records":
            assert "transcript_versions.record" in _function_source(rel, fn), (rel, fn)
        if how == "deletes":
            assert "delete_all" in _function_source(rel, fn), (rel, fn)
    for rel, fn in DYNAMIC_WRITERS:
        assert "transcript_versions.record" in _function_source(rel, fn), (rel, fn)
    erase = _function_source("app/tasks/erasure_tasks.py", "run_member_erasure")
    assert "_transcript_versions.scrub" in erase
    assert "_transcript_versions.record" in erase


@pytest.fixture
def pipeline(monkeypatch, tmp_path):
    """``process_audio`` on the hallucination filter's seam, with the version
    service spied on (the seam's database is a stand-in)."""
    import types

    from app.tasks import recording_tasks
    from tests.test_hallucination_filter import build_seam

    seam = build_seam(monkeypatch, tmp_path)
    run = types.SimpleNamespace(id=uuid.uuid4())

    async def _persist(db, session, *, record, identities, model):
        return run

    monkeypatch.setattr(recording_tasks, "_persist_summarisation_run", _persist)
    calls = []

    async def _spy(db, session, **kw):
        calls.append({"text": session.transcript, **kw})

    monkeypatch.setattr(transcript_versions, "record", _spy)
    seam["versions"] = calls
    return seam


def test_process_audio_records_one_pipeline_version(pipeline):
    from app.tasks.recording_tasks import process_audio

    process_audio.run(pipeline["session_id"], "/audio/session", "", "", 300)

    (call,) = pipeline["versions"]
    assert call["source"] == "pipeline"
    assert call["text"] == pipeline["session"].transcript


async def test_a_hand_edit_records_a_gm_edit_only_when_the_words_change(
    gm_client, db, ready_audio_session, gm_user
):
    url = f"/api/sessions/{ready_audio_session.id}"
    edited = await gm_client.patch(url, json={"transcript": "[00:00:01] GM: fixed."})
    same = await gm_client.patch(url, json={"transcript": "[00:00:01] GM: fixed."})
    title = await gm_client.patch(url, json={"title": "Another title"})

    assert edited.status_code == same.status_code == title.status_code == 200
    (version,) = await _versions(db, ready_audio_session)
    assert (version.source, version.text) == ("gm_edit", "[00:00:01] GM: fixed.")
    assert version.created_by == gm_user.id


# ── 3. The routes: list, one, put back ───────────────────────────────────────


async def _token(db, session) -> dict:
    await db.refresh(session)
    return {"expected_updated_at": session.updated_at.isoformat()}


async def test_the_gm_lists_them_and_puts_one_back(
    gm_client, db, ready_audio_session, gm_user
):
    await _write(db, ready_audio_session, "first run")
    await _write(db, ready_audio_session, "second run")
    listed = (await gm_client.get(_url(ready_audio_session))).json()
    assert [(v["preview"], v["showing"]) for v in listed] == [
        ("second run", True),
        ("first run", False),
    ]
    one = await gm_client.get(_url(ready_audio_session, f"/{listed[1]['id']}"))
    assert one.json()["text"] == "first run"

    put = await gm_client.post(
        _url(ready_audio_session, f"/{listed[1]['id']}/put-back"),
        json=await _token(db, ready_audio_session),
    )

    assert put.status_code == 200, put.text
    assert put.json()["changed"] is True
    assert put.json()["version"]["source"] == "put_back"
    assert put.json()["version"]["restored_from_id"] == listed[1]["id"]
    await db.refresh(ready_audio_session)
    assert ready_audio_session.transcript == "first run"
    assert [v.source for v in await _versions(db, ready_audio_session)] == [
        "put_back",
        "pipeline",
        "pipeline",
    ]
    assert await db.scalar(
        select(func.count())
        .select_from(AuditLog)
        .where(AuditLog.event == "session.transcript_put_back")
    )


async def test_putting_back_the_one_showing_does_nothing(
    gm_client, db, ready_audio_session
):
    await _write(db, ready_audio_session, "only run")
    (showing,) = await _versions(db, ready_audio_session)

    put = await gm_client.post(
        _url(ready_audio_session, f"/{showing.id}/put-back"),
        json=await _token(db, ready_audio_session),
    )

    assert put.json()["changed"] is False
    assert len(await _versions(db, ready_audio_session)) == 1


async def test_putting_back_waits_for_processing_and_a_stale_page(
    gm_client, db, ready_audio_session
):
    await _write(db, ready_audio_session, "first run")
    await _write(db, ready_audio_session, "second run")
    older = (await _versions(db, ready_audio_session))[1]
    stale = {"expected_updated_at": "2020-01-01T00:00:00+00:00"}

    behind = await gm_client.post(
        _url(ready_audio_session, f"/{older.id}/put-back"), json=stale
    )
    ready_audio_session.audio_processing_status = AudioProcessingStatus.processing
    await db.commit()
    running = await gm_client.post(
        _url(ready_audio_session, f"/{older.id}/put-back"),
        json=await _token(db, ready_audio_session),
    )

    assert behind.status_code == running.status_code == 409
    await db.refresh(ready_audio_session)
    assert ready_audio_session.transcript == "second run"


async def test_a_binned_transcripts_versions_are_not_read(
    gm_client, db, ready_audio_session
):
    await _write(db, ready_audio_session, "first run")
    ready_audio_session.transcript_trashed_at = datetime.now(timezone.utc)
    await db.commit()

    r = await gm_client.get(_url(ready_audio_session))

    assert r.status_code == 409
    assert r.json()["detail"] == (
        "The transcript is in the trash. Restore it to see its versions."
    )


async def test_a_player_cannot_see_or_put_back_a_version(
    player_client, db, campaign, ready_audio_session, player_user
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await _write(db, ready_audio_session, "first run")
    await _write(db, ready_audio_session, "second run")
    older = (await _versions(db, ready_audio_session))[1]

    listed = await player_client.get(_url(ready_audio_session))
    put = await player_client.post(
        _url(ready_audio_session, f"/{older.id}/put-back"),
        json=await _token(db, ready_audio_session),
    )

    assert listed.status_code == put.status_code == 403


# ── 4. Erasure scrubs every stored version ───────────────────────────────────


async def test_erasure_scrubs_the_members_words_from_every_stored_version(db):
    """Every version, in every session of the campaign, loses the member's
    lines: the one showing, the older ones, and a version of a session whose
    current transcript no longer has them at all (a GM edited them out)."""
    from tests.test_member_erasure import (
        _CHAR_SPOKEN,
        _CHAR_WORD,
        _DISPLAY_SPOKEN,
        _DISPLAY_WORD,
        _seed,
    )
    from app.tasks.erasure_tasks import run_member_erasure

    data = await _seed(db)
    session, clean = data["session"], data["clean"]
    secret = "zzqxolderversionsecret"
    older = "\n".join(
        [
            f"[00:00:01] Thoradin {_CHAR_WORD}: an older take of {secret}.",
            "[00:00:05] Alice: still here.",
        ]
    )
    current = session.transcript
    await transcript_versions.record(db, session, source="pipeline", text=older)
    await transcript_versions.record(db, session, source="gm_edit")
    # The clean session's transcript has no member lines, but an earlier
    # version of it does.
    await transcript_versions.record(
        db,
        clean,
        source="pipeline",
        text=f"[00:00:01] Bob {_DISPLAY_WORD}: {secret} in the clean one.",
    )
    await transcript_versions.record(db, clean, source="gm_edit")
    await db.flush()

    result = await run_member_erasure(
        db, data["campaign"].id, data["member"].id, actor_id=data["gm"].id
    )

    # The showing and older versions of the recorded session, and the clean
    # session's older one; its showing version never had the member's lines.
    assert result["transcript_versions_scrubbed"] == 3
    for s in (session, clean):
        for version in await _versions(db, s):
            for word in (secret, _CHAR_SPOKEN, _DISPLAY_SPOKEN):
                assert word not in version.text, (s.title, version.source)
            # Everyone else's lines are untouched.
            assert "Alice" in version.text or s is clean
    # The session whose transcript changed shows it as its newest version.
    newest = (await _versions(db, session))[0]
    assert newest.text == session.transcript != current
    assert "[removed]" in newest.text
    # And it is idempotent: a second run finds nothing more to scrub.
    again = await run_member_erasure(
        db, data["campaign"].id, data["member"].id, actor_id=data["gm"].id
    )
    assert again["transcript_versions_scrubbed"] == 0


# ── 5. Retention removes them with the transcript ────────────────────────────


async def test_retention_removes_the_versions_with_the_transcript(engine):
    from app.database import AsyncSessionLocal
    from app.models.session import SchedulingMode, SessionStatus
    from app.services.settings_service import TRANSCRIPT_RETENTION_RETAIN_MONTHS
    from tests.test_retention import (
        _age_the_transcript_bin,
        _cleanup,
        _enforce_retention_async,
        _seed_campaign,
    )

    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(
                db,
                transcript_retention_mode=TRANSCRIPT_RETENTION_RETAIN_MONTHS,
                transcript_retention_months=6,
            )
            session = Session(
                campaign_id=campaign.id,
                title="Old Transcript With Versions",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                transcript="[00:00:01] Alice: the bard sang.",
                transcript_updated_at=datetime.now(timezone.utc) - timedelta(days=400),
            )
            db.add(session)
            await db.flush()
            await transcript_versions.record(db, session, source="pipeline")
            # A room recording's voice holds the same words in its clips and
            # set-aside lines (#1541), so it goes with the transcript too.
            from app.models.room_recording import RoomRecordingPart, SessionVoice

            db.add(
                RoomRecordingPart(
                    session_id=session.id,
                    seq=1,
                    kind="file",
                    filename="our-game.m4a",
                    content_type="audio/mp4",
                )
            )
            db.add(
                SessionVoice(
                    session_id=session.id,
                    number=1,
                    label="SPEAKER_00",
                    seconds=1.0,
                    turns=1,
                    clips=[{"start": 1.0, "end": 2.0, "text": "the bard sang."}],
                    removed_lines=[
                        {"start": 3.0, "end": 4.0, "text": "a set-aside line"}
                    ],
                )
            )
            await db.commit()
            session_id = session.id

        await _enforce_retention_async()
        await _age_the_transcript_bin(session_id, days=8)
        await _enforce_retention_async()

        async with AsyncSessionLocal() as db:
            assert (await db.get(Session, session_id)).transcript is None
            left = await db.scalar(
                select(func.count())
                .select_from(SessionTranscriptVersion)
                .where(SessionTranscriptVersion.session_id == session_id)
            )
            assert left == 0
            voices = await db.scalar(
                select(func.count())
                .select_from(SessionVoice)
                .where(SessionVoice.session_id == session_id)
            )
            assert voices == 0
            from app.models.room_recording import RoomRecordingPart

            parts = await db.scalar(
                select(func.count())
                .select_from(RoomRecordingPart)
                .where(RoomRecordingPart.session_id == session_id)
            )
            assert parts == 0
    finally:
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


# ── 6. Export and import carry every version (Q286) ──────────────────────────


async def test_export_and_import_carry_every_version_of_both_texts(
    gm_client, db, campaign, ready_audio_session, gm_user
):
    for n in range(4):
        await _write(db, ready_audio_session, f"transcript take {n}")
    for n in range(3):
        ready_audio_session.summary = f"summary take {n}"
        summary_versions.record(db, ready_audio_session, source="pipeline")
        await db.commit()
    await db.refresh(ready_audio_session)

    exported = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    assert exported.status_code == 200
    import io
    import json
    import zipfile

    with zipfile.ZipFile(io.BytesIO(exported.content)) as z:
        data = json.loads(z.read("data.json"))
    (row,) = [s for s in data["sessions"] if s["title"] == "Audio Ready Session"]
    # The last of each is the text showing, which the row has already: it says
    # so and does not write it out again (#1652).
    assert [v.get("text", v.get("current")) for v in row["transcript_versions"]] == [
        *(f"transcript take {n}" for n in range(3)),
        True,
    ]
    assert [v.get("text", v.get("current")) for v in row["summary_versions"]] == [
        *(f"summary take {n}" for n in range(2)),
        True,
    ]

    r = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", exported.content, "application/zip")},
        )
    )
    assert r.status_code == 201, r.text
    imported = await db.scalar(
        select(Session).where(
            Session.campaign_id == uuid.UUID(r.json()["id"]),
            Session.title == "Audio Ready Session",
        )
    )
    moved = await _versions(db, imported)
    # Every version, oldest last, ending on the text showing: no extra
    # ``import`` row, because the carried history already ends on it.
    assert [v.text for v in moved] == [f"transcript take {n}" for n in (3, 2, 1, 0)]
    assert {v.source for v in moved} == {"pipeline"}
    summaries = await summary_versions.list_for_session(db, imported.id)
    assert [v.text for v in summaries] == [f"summary take {n}" for n in (2, 1, 0)]


async def test_an_import_keeps_the_last_five_transcript_versions(
    gm_client, db, campaign, ready_audio_session
):
    """A file may carry more than five (one written by hand, or a future
    limit); an import keeps the last five, and an ``import`` version for a
    transcript they do not end on."""
    import io
    import json
    import zipfile

    exported = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(exported.content)) as src, zipfile.ZipFile(
        buffer, "w"
    ) as dst:
        for item in src.infolist():
            body = src.read(item.filename)
            if item.filename == "data.json":
                data = json.loads(body)
                for s in data["sessions"]:
                    if s["title"] == "Audio Ready Session":
                        s["transcript_versions"] = [
                            {
                                "text": f"take {n}",
                                "source": "pipeline",
                                "created_at": f"2026-01-0{n + 1}T00:00:00+00:00",
                            }
                            for n in range(7)
                        ]
                body = json.dumps(data).encode()
            dst.writestr(item, body)

    r = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", buffer.getvalue(), "application/zip")},
        )
    )
    assert r.status_code == 201, r.text
    imported = await db.scalar(
        select(Session).where(
            Session.campaign_id == uuid.UUID(r.json()["id"]),
            Session.title == "Audio Ready Session",
        )
    )
    moved = await _versions(db, imported)
    assert len(moved) == 5
    # The text showing, then the newest four the file carried.
    assert moved[0].source == "import"
    assert moved[0].text == "Full transcript text."
    assert [v.text for v in moved[1:]] == ["take 6", "take 5", "take 4", "take 3"]


# ── 7. Process again ─────────────────────────────────────────────────────────


@pytest.fixture
def audio_dir(ready_audio_session, db):
    path = Path(settings.audio_temp_dir) / str(ready_audio_session.id)
    path.mkdir(parents=True, exist_ok=True)
    ready_audio_session.audio_file_path = str(path)
    return path


def _reprocess(session):
    return f"/api/sessions/{session.id}/audio/reprocess"


@patch("app.tasks.recording_tasks.process_audio")
async def test_a_gm_processes_a_recording_again(
    mock_task, gm_client, db, ready_audio_session, audio_dir
):
    queued = []
    mock_task.delay = lambda *a, **kw: queued.append(a)
    await db.flush()

    state = await gm_client.get(_reprocess(ready_audio_session))
    r = await gm_client.post(_reprocess(ready_audio_session))

    assert state.json() == {"allowed": True, "reason": None, "estimate_minutes": None}
    assert r.status_code == 202, r.text
    (args,) = queued
    assert args[0] == str(ready_audio_session.id)
    assert args[-1] is True  # replace_existing
    await db.refresh(ready_audio_session)
    assert (
        ready_audio_session.audio_processing_status == AudioProcessingStatus.processing
    )
    assert await db.scalar(
        select(func.count())
        .select_from(AuditLog)
        .where(AuditLog.event == "session.audio.reprocess_queued")
    )


@pytest.mark.parametrize(
    "change, reason",
    [
        (
            {"content_approved_at": datetime.now(timezone.utc)},
            reprocess_service.APPROVED,
        ),
        (
            {"audio_processing_status": AudioProcessingStatus.processing},
            reprocess_service.PROCESSING,
        ),
        (
            {
                "audio_processing_status": AudioProcessingStatus.trashed,
                "audio_trashed_at": datetime.now(timezone.utc),
            },
            reprocess_service.IN_BIN,
        ),
        (
            {"audio_processing_status": AudioProcessingStatus.approved},
            reprocess_service.DELETED,
        ),
        ({"audio_file_path": None}, reprocess_service.NO_RECORDING),
        (
            {"transcript_trashed_at": datetime.now(timezone.utc)},
            reprocess_service.TRANSCRIPT_IN_BIN,
        ),
    ],
)
@patch("app.tasks.recording_tasks.process_audio")
async def test_process_again_is_refused_and_says_why(
    mock_task, gm_client, db, ready_audio_session, audio_dir, change, reason
):
    queued = []
    mock_task.delay = lambda *a, **kw: queued.append(a)
    for key, value in change.items():
        setattr(ready_audio_session, key, value)
    await db.flush()

    state = await gm_client.get(_reprocess(ready_audio_session))
    r = await gm_client.post(_reprocess(ready_audio_session))

    assert state.json()["allowed"] is False
    assert state.json()["reason"] == reason
    assert r.status_code == 409
    assert r.json() == {"detail": reason}
    assert queued == []


@patch("app.tasks.recording_tasks.process_audio")
async def test_missing_files_are_refused(mock_task, gm_client, db, ready_audio_session):
    mock_task.delay = lambda *a, **kw: None
    ready_audio_session.audio_file_path = str(
        Path(settings.audio_temp_dir) / f"gone-{uuid.uuid4()}"
    )
    await db.flush()

    r = await gm_client.post(_reprocess(ready_audio_session))

    assert r.status_code == 409
    assert r.json()["detail"] == reprocess_service.FILES_MISSING


@patch("app.tasks.recording_tasks.process_audio")
async def test_a_player_cannot_process_again(
    mock_task, player_client, db, campaign, ready_audio_session, player_user, audio_dir
):
    mock_task.delay = lambda *a, **kw: None
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()

    assert (await player_client.get(_reprocess(ready_audio_session))).status_code == 403
    assert (
        await player_client.post(_reprocess(ready_audio_session))
    ).status_code == 403


@patch("app.tasks.recording_tasks.process_audio")
async def test_an_admin_processes_again_by_the_same_rule(
    mock_task, admin_client, db, ready_audio_session, audio_dir
):
    queued = []
    mock_task.delay = lambda *a, **kw: queued.append(a)
    url = f"/api/admin/sessions/{ready_audio_session.id}/audio/reprocess"
    ready_audio_session.content_approved_at = datetime.now(timezone.utc)
    await db.flush()
    refused = await admin_client.post(url)
    ready_audio_session.content_approved_at = None
    await db.flush()
    taken = await admin_client.post(url)

    assert refused.status_code == 409
    assert refused.json()["detail"] == reprocess_service.APPROVED
    assert taken.status_code == 202, taken.text
    assert len(queued) == 1


async def test_the_estimate_comes_from_the_recording_length(db, ready_audio_session):
    ready_audio_session.recorded_seconds = 94 * 60
    await db.flush()

    # 94 minutes at 0.4 is 37.6, rounded up to five.
    assert await reprocess_service.estimate_minutes(db, ready_audio_session) == 40


async def test_the_retention_clock_does_not_restart(db, ready_audio_session):
    """``audio_processed_at`` is write-once (#791); the pipeline only sets it
    when it is empty, and Process again does not clear it."""
    source = _function_source("app/services/reprocess_service.py", "start")
    assert "audio_processed_at" not in source


async def test_summary_versions_survive_untouched(db, ready_audio_session):
    """The summary's history is not capped: only the transcript's is."""
    for n in range(7):
        ready_audio_session.summary = f"s {n}"
        summary_versions.record(db, ready_audio_session, source="pipeline")
        await db.commit()
    count = await db.scalar(
        select(func.count())
        .select_from(SessionSummaryVersion)
        .where(SessionSummaryVersion.session_id == ready_audio_session.id)
    )
    assert count == 7


# ── 8. A re-run honours an erasure (#118, D94, #1491) ────────────────────────

ERASED_WORDS = "zzqxerasedmemberspoke"


@pytest.fixture
def rerun(monkeypatch, tmp_path):
    """``process_audio`` on the filter's seam with two tracks: Kira's (222)
    and Bob's (333), Bob being a member whose words were erased but whose
    track is still on disk (erasure had no Discord link to find it by, or it
    was put back by hand). Records what was transcribed and what reached the
    summariser."""
    import json

    from app.services import audio_service, speaker_service, summary_writer
    from app.services.speaker_service import SpeakerIdentity
    from tests.test_hallucination_filter import build_seam

    seam = build_seam(monkeypatch, tmp_path)
    session_dir = tmp_path / "session"
    (session_dir / "333.wav").write_bytes(b"RIFF")
    (session_dir / "speakers.json").write_text(
        json.dumps({"222": "Kira", "333": "Bob"})
    )
    identities = [
        SpeakerIdentity(
            owner_id="222", label="Kira", role="player", display_name="ash"
        ),
        SpeakerIdentity(
            owner_id="333",
            label="Bob",
            role="player",
            display_name="bob",
            character_name="Thoradin",
        ),
    ]
    seam["identities"] = identities

    async def _identities(*a, **k):
        return list(identities)

    monkeypatch.setattr(speaker_service, "resolve_speakers", _identities)
    monkeypatch.setattr(
        speaker_service,
        "format_legend",
        lambda ids: ", ".join(f"{i.label} = {i.label}" for i in ids),
    )
    transcribed = []

    async def _transcribe(tracks, *a, **k):
        transcribed.extend(t.label for t in tracks)
        return (
            [
                {
                    "start": 1.0 + n * 5,
                    "end": 4.0 + n * 5,
                    "text": (
                        f"{ERASED_WORDS} from the vault."
                        if t.owner_id == "333"
                        else "Then we ride at first light."
                    ),
                    "speaker": t.label,
                    "track_owner_id": t.owner_id,
                }
                for n, t in enumerate(tracks)
            ],
            None,
            None,
        )

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", _transcribe)
    summarised = []

    async def _summarise(transcript, *a, **k):
        summarised.append(repr((transcript, a, k)))
        return "They rode at first light."

    monkeypatch.setattr(summary_writer, "summarise", _summarise)
    seam["transcribed"] = transcribed
    seam["summarised"] = summarised
    return seam


def _erased_note(**extra):
    return {
        "note": "Contributions from a former member were removed on 2026-11-30",
        "member_user_id": str(uuid.uuid4()),
        "erased_at": "2026-11-30T12:00:00+00:00",
        **extra,
    }


def _assert_bob_is_nowhere(seam):
    assert seam["transcribed"] == ["Kira"]
    transcript = seam["session"].transcript
    for word in (ERASED_WORDS, "Bob", "Thoradin"):
        assert word not in transcript
        assert all(word not in s for s in seam["summarised"]), word
    assert "Kira" in transcript
    # The erasure note stays.
    assert len(seam["session"].erasure_notes) == 1


def test_a_rerun_leaves_out_an_erased_members_track(rerun):
    from app.tasks.recording_tasks import process_audio

    rerun["session"].erasure_notes = [_erased_note(discord_user_id="333")]
    process_audio.run(rerun["session_id"], "/audio/session", "", "", 300, True)

    _assert_bob_is_nowhere(rerun)
    assert rerun["session"].audio_processing_status == AudioProcessingStatus.ready


def test_a_rerun_finds_an_erased_member_by_name_without_a_discord_link(rerun):
    from app.tasks.erasure_tasks import erasure_name_hash
    from app.tasks.recording_tasks import process_audio

    rerun["session"].erasure_notes = [
        # Recognised through the keyed hash; the note holds no name.
        _erased_note(
            discord_user_id=None,
            speaker_name_hashes=[erasure_name_hash("  thoradin ")],
        )
    ]
    process_audio.run(rerun["session_id"], "/audio/session", "", "", 300, True)

    _assert_bob_is_nowhere(rerun)


def test_a_rerun_keeps_whoever_plays_the_erased_members_character_now(rerun):
    """The note has an account, so a name it also has decides nothing (#1581)."""
    from app.tasks.erasure_tasks import erasure_name_hash
    from app.tasks.recording_tasks import process_audio

    rerun["session"].erasure_notes = [
        _erased_note(
            discord_user_id="999",
            speaker_name_hashes=[erasure_name_hash("thoradin")],
        )
    ]
    process_audio.run(rerun["session_id"], "/audio/session", "", "", 300, True)

    assert sorted(rerun["transcribed"]) == ["Bob", "Kira"]


def test_a_rerun_leaves_out_an_erased_members_other_account(rerun):
    """Nobody has linked the track's account, so the name decides."""
    from dataclasses import replace

    from app.tasks.erasure_tasks import erasure_name_hash
    from app.tasks.recording_tasks import process_audio

    rerun["identities"][1] = replace(rerun["identities"][1], role="unknown")
    rerun["session"].erasure_notes = [
        _erased_note(
            discord_user_id="999", speaker_name_hashes=[erasure_name_hash("bob")]
        )
    ]
    process_audio.run(rerun["session_id"], "/audio/session", "", "", 300, True)

    _assert_bob_is_nowhere(rerun)


def test_a_rerun_leaves_out_an_account_the_member_had_before(rerun):
    from app.tasks.recording_tasks import process_audio

    rerun["session"].erasure_notes = [
        _erased_note(discord_user_id="999", earlier_discord_user_ids=["333"])
    ]
    process_audio.run(rerun["session_id"], "/audio/session", "", "", 300, True)

    _assert_bob_is_nowhere(rerun)


def test_a_session_with_no_erasure_transcribes_every_track(rerun):
    from app.tasks.recording_tasks import process_audio

    rerun["session"].erasure_notes = None
    process_audio.run(rerun["session_id"], "/audio/session", "", "", 300, True)

    assert sorted(rerun["transcribed"]) == ["Bob", "Kira"]
    assert ERASED_WORDS in rerun["session"].transcript


@pytest.mark.parametrize("route", ["reprocess", "retry"])
async def test_process_again_and_retry_honour_an_erasure(
    route, rerun, monkeypatch, gm_client, db, ready_audio_session, audio_dir
):
    """Through the routes: what they queue, run on the seam, leaves the erased
    member out."""
    from app.services import transcript_assembly
    from app.tasks import recording_tasks

    # The seam's tracks are stand-in files with no length to read.
    monkeypatch.setattr(transcript_assembly, "derive_session_duration", lambda p: 300)
    real = recording_tasks.process_audio
    queued = []
    monkeypatch.setattr(
        recording_tasks,
        "process_audio",
        type("Fake", (), {"delay": staticmethod(lambda *a, **_kw: queued.append(a))}),
    )
    if route == "retry":
        ready_audio_session.audio_processing_status = AudioProcessingStatus.failed
    await db.flush()

    r = await gm_client.post(f"/api/sessions/{ready_audio_session.id}/audio/{route}")
    assert r.status_code == 202, r.text

    (args,) = queued
    assert args[-1] is True  # replace_existing
    rerun["session"].erasure_notes = [_erased_note(discord_user_id="333")]
    # The task runs its own event loop, so off this test's.
    import asyncio

    await asyncio.to_thread(real.run, rerun["session_id"], *args[1:])
    _assert_bob_is_nowhere(rerun)


async def test_an_erasure_note_keeps_what_a_rerun_needs_and_shows_none_of_it(
    gm_client, db, gm_user
):
    from tests.test_member_erasure import _DISCORD_ID, _seed
    from app.tasks.erasure_tasks import run_member_erasure

    data = await _seed(db)
    db.add(
        CampaignMember(
            campaign_id=data["campaign"].id, user_id=gm_user.id, role=MemberRole.gm
        )
    )
    await db.flush()
    await run_member_erasure(
        db, data["campaign"].id, data["member"].id, actor_id=data["gm"].id
    )
    (note,) = data["session"].erasure_notes
    assert note["discord_user_id"] == _DISCORD_ID
    # No name is stored (#1377): each is a keyed hash. (A changed SECRET_KEY
    # makes old hashes stop matching; that is out of scope.)
    import json

    from tests.test_member_erasure import _CHAR_WORD, _DISPLAY_WORD
    from app.tasks.erasure_tasks import erasure_name_hash

    stored = json.dumps(data["session"].erasure_notes)
    for name in (f"Thoradin {_CHAR_WORD}", f"Bob {_DISPLAY_WORD}"):
        assert name not in stored
        assert _CHAR_WORD not in stored and _DISPLAY_WORD not in stored
        assert erasure_name_hash(name) in note["speaker_name_hashes"]

    shown = (await gm_client.get(f"/api/sessions/{data['session'].id}")).json()
    assert [set(n) for n in shown["erasure_notes"]] == [{"note", "erased_at"}]
