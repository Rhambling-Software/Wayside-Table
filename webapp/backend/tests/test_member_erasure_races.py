"""An erasure and what else is going on: another erasure, a recording being
transcribed, a member who has already gone, a file that will not go (#1582).
"""

import asyncio
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import settings
from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember
from app.models.notification import Notification
from app.models.session import AudioProcessingStatus, Session
from app.models.user import User
from app.services import notification_service, room_recording
from app.tasks import erasure_tasks, recording_tasks
from app.tasks.erasure_tasks import (
    erase_member_recordings,
    erasure_name_hash,
    member_speaker_identity,
    run_member_erasure,
)
from tests.test_member_erasure_labels import Table
from tests.test_transcript_versions import ERASED_WORDS, _erased_note, rerun  # noqa: F401


@pytest.fixture
def audio_root(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(settings, "audio_temp_dir", str(tmp_path))
    return tmp_path


def _wav(root: Path, session, owner: str) -> Path:
    folder = root / str(session.id)
    folder.mkdir(exist_ok=True)
    path = folder / f"{owner}.wav"
    path.write_bytes(b"RIFF")
    return path


def _words(session) -> list[str]:
    return [n["note"] for n in session.erasure_notes or [] if n.get("note")]


# ── Two at once ──────────────────────────────────────────────────────────────


async def test_two_erasures_at_once_both_leave_their_note(engine, monkeypatch):
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db:
        table = Table(db)
        ade = await table.person("Ade")
        bo = await table.person("Bo")
        session = await table.session(
            [
                (table.track(ade), "Ade", "Ade speaks."),
                (table.track(bo), "Bo", "Bo speaks."),
            ]
        )
        await db.commit()
    real = erasure_tasks.plan_member_erasure

    async def slow(*args, **kwargs):
        plan = await real(*args, **kwargs)
        await asyncio.sleep(0.4)
        return plan

    monkeypatch.setattr(erasure_tasks, "plan_member_erasure", slow)

    async def erase(user):
        async with factory() as db:
            await run_member_erasure(db, table.campaign.id, user.id)

    try:
        await asyncio.gather(erase(ade), erase(bo))
        async with factory() as db:
            after = await db.get(Session, session.id)
            assert "speaks" not in after.transcript
            assert {n["member_user_id"] for n in after.erasure_notes} == {
                str(ade.id),
                str(bo.id),
            }
    finally:
        async with factory() as db:
            await db.execute(
                delete(AuditLog).where(AuditLog.campaign_id == table.campaign.id)
            )
            await db.execute(delete(Campaign).where(Campaign.id == table.campaign.id))
            await db.execute(delete(User).where(User.id.in_([ade.id, bo.id])))
            await db.commit()


# ── Erased, then removed or deleted before the task ran ──────────────────────


@pytest.mark.parametrize("gone", ["removed", "deleted"])
async def test_who_they_were_is_read_when_the_erasure_is_asked_for(
    db, audio_root, gone
):
    table = Table(db)
    await table.person("Gm")
    ade = await table.person("Ade", character="Thorn")
    session = await table.session(transcript="[00:00:00] Thorn: My secret.")
    wav = _wav(audio_root, session, table.track(ade))
    session.audio_file_path = str(wav.parent)
    campaign_id, ade_id, session_id = table.campaign.id, ade.id, session.id
    names, discord = await member_speaker_identity(db, campaign_id, ade_id)
    member = await db.get(CampaignMember, (campaign_id, ade_id))
    await db.delete(member)
    await db.flush()
    if gone == "deleted":
        await db.execute(delete(User).where(User.id == ade_id))
    db.expire_all()
    session = await db.get(Session, session_id)

    await run_member_erasure(
        db,
        campaign_id,
        ade_id,
        speaker_names=sorted(names),
        discord_user_id=discord,
    )

    assert session.transcript == "[00:00:00] Thorn: [removed]"
    assert not wav.exists()


async def test_the_request_sends_who_they_were(gm_client, db, campaign, player_user):
    from app.models.campaign import MemberRole

    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()
    with patch("app.tasks.erasure_tasks.erase_member_recordings.delay") as delay:
        r = await gm_client.post(
            f"/api/campaigns/{campaign.id}/members/{player_user.id}/erase-recordings"
        )
    assert r.status_code == 202
    assert delay.call_args.kwargs["speaker_names"] == [player_user.display_name]


# ── A recording still to be transcribed ──────────────────────────────────────


@pytest.mark.parametrize("state", ["processing", "converted", "capturing"])
async def test_a_recording_still_to_be_transcribed_will_leave_them_out(
    db, audio_root, state
):
    table = Table(db)
    ade = await table.person("Ade")
    session = await table.session()
    wav = raw = None
    if state == "processing":
        session.audio_processing_status = AudioProcessingStatus.processing
    elif state == "converted":
        wav = _wav(audio_root, session, table.track(ade))
    else:
        raw = audio_root / f"{session.id}_1_{table.track(ade)}_raw.16k-mono.s16le"
        raw.write_bytes(b"x")
    await db.flush()

    result = await run_member_erasure(db, table.campaign.id, ade.id)

    [note] = session.erasure_notes
    assert note["discord_user_id"] == table.track(ade)
    # Nothing was taken out of a recording nobody has transcribed yet, unless
    # their own track was there to delete.
    assert bool(_words(session)) is bool(wav)
    if wav:
        assert not wav.exists() and result["wavs_deleted"] == 1
    if raw:
        # The bot may still be writing it.
        assert raw.exists()
    # Whoever asked is told that something of theirs is still there.
    assert result["recordings_not_ready"] == bool(raw)
    assert result["left_behind"] is bool(raw)


@pytest.mark.parametrize("linked", [True, False])
@pytest.mark.parametrize("state", ["recording", "processing", "failed", "no audio"])
async def test_a_waiting_room_recording_is_said(db, audio_root, state, linked):
    """One track of everybody: a linked account says nothing about whose voice
    is in it."""
    table = Table(db)
    ade = await table.person("Ade", linked=linked)
    session = await table.session()
    session.recording_source = "room"
    folder = room_recording.room_dir(session.id)
    folder.mkdir(parents=True)
    if state != "no audio":
        (folder / "part-1.webm").write_bytes(b"x")
    if state != "recording":
        session.audio_file_path = str(folder)
        session.audio_processing_status = (
            AudioProcessingStatus.processing
            if state == "processing"
            else AudioProcessingStatus.failed
        )
    await db.flush()

    result = await run_member_erasure(db, table.campaign.id, ade.id)

    # Nobody known is in a recording whose audio has gone, but with no account
    # nothing waiting is ruled out.
    left = state != "no audio" or not linked
    assert result["recordings_not_ready"] == left
    assert result["left_behind"] is left
    [note] = session.erasure_notes
    assert note["member_user_id"] == str(ade.id)


async def test_a_waiting_recording_may_hold_somebody_with_no_account(db, audio_root):
    table = Table(db)
    ade = await table.person("Ade", linked=False)
    session = await table.session()
    wav = _wav(audio_root, session, "777")

    result = await run_member_erasure(db, table.campaign.id, ade.id)

    # Nothing says whose it is, so it is kept, and said.
    assert wav.exists()
    assert result["recordings_not_ready"] == 1 and result["left_behind"] is True
    assert (await table.audit()).context["recordings_not_ready"] == 1


@pytest.mark.parametrize(
    "whose, counted",
    [("earlier", True), ("nobody linked", True), ("somebody else", False)],
)
async def test_a_capture_track_under_another_account(db, audio_root, whose, counted):
    from app.services import member_erasure

    table = Table(db)
    ade = await table.person("Ade")
    bo = await table.person("Bo")
    session = await table.session()
    account = table.track(bo) if whose == "somebody else" else "777"
    if whose == "earlier":
        # Theirs once, and linked to Bo since.
        account = table.track(bo)
        for used in (account, table.track(ade)):
            member_erasure.add_note(
                session,
                member_user_id=ade.id,
                erased_at=datetime.now(timezone.utc),
                discord_user_id=used,
                name_hashes=[],
                removed=False,
            )
    raw = audio_root / f"{session.id}_1_{account}_raw.16k-mono.s16le"
    raw.write_bytes(b"x")
    await db.flush()

    result = await run_member_erasure(db, table.campaign.id, ade.id)

    assert raw.exists()
    assert result["recordings_not_ready"] == counted
    assert result["left_behind"] is counted


async def test_an_old_account_named_only_on_another_session_counts(db, audio_root):
    """The other session was erased under the account they had then, and nobody
    has brought its note up to date since."""
    from app.services import member_erasure

    table = Table(db)
    ade = await table.person("Ade")
    scrubbed, waiting = await table.session(), await table.session()
    member_erasure.add_note(
        scrubbed,
        member_user_id=ade.id,
        erased_at=datetime.now(timezone.utc),
        discord_user_id="111",
        name_hashes=[],
        removed=True,
    )
    audio_root.mkdir(parents=True, exist_ok=True)
    (audio_root / f"{waiting.id}_1_111_raw.16k-mono.s16le").write_bytes(b"x")

    left = member_erasure.capture_tracks_left(
        [scrubbed, waiting],
        {waiting.id},
        member_user_id=ade.id,
        account=table.track(ade),
        others={"111"},
    )

    assert left == 1


async def test_a_volume_that_cannot_be_read_is_said(db, audio_root, monkeypatch):
    from app.services import member_erasure

    table = Table(db)
    ade = await table.person("Ade")
    session = await table.session()
    monkeypatch.setattr(member_erasure, "get_audio_root", lambda: audio_root / "gone")

    left = member_erasure.capture_tracks_left(
        [session],
        {session.id},
        member_user_id=ade.id,
        account=table.track(ade),
        others=set(),
    )

    assert left == 1


async def test_erasing_again_keeps_the_account_they_had_before(db):
    from app.services import member_erasure

    table = Table(db)
    ade = await table.person("Ade")
    session = await table.session()
    for account in ("111", "222", None, "333", "222"):
        member_erasure.add_note(
            session,
            member_user_id=ade.id,
            erased_at=datetime.now(timezone.utc),
            discord_user_id=account,
            name_hashes=[],
            removed=False,
        )
    [note] = session.erasure_notes
    assert note["discord_user_id"] == "222"
    assert note["earlier_discord_user_ids"] == ["111", "333"]


async def test_the_wordless_note_is_not_shown(gm_client, db, campaign, gm_user):
    from app.models.session import SchedulingMode, SessionStatus

    session = Session(
        campaign_id=campaign.id,
        title="Quiet",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        erasure_notes=[{"member_user_id": "x", "erased_at": "2026-12-23T00:00:00"}],
    )
    db.add(session)
    await db.flush()
    shown = (await gm_client.get(f"/api/sessions/{session.id}")).json()
    assert not shown["erasure_notes"]


async def test_nothing_waiting_leaves_no_note(db, audio_root):
    table = Table(db)
    ade = await table.person("Ade")
    session = await table.session()
    result = await run_member_erasure(db, table.campaign.id, ade.id)
    assert not session.erasure_notes
    assert result["changed"] is False


# ── Erased while it was being transcribed ────────────────────────────────────


def _erase_during(monkeypatch, seam, **note):
    from app.services import audio_service

    real = audio_service.transcribe_with_optional_vad

    async def transcribe(*args, **kwargs):
        result = await real(*args, **kwargs)
        seam["session"].erasure_notes = [_erased_note(**note)]
        return result

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", transcribe)


@pytest.mark.parametrize("by", ["account", "name"])
def test_erased_while_transcribing_is_left_out(rerun, monkeypatch, by):  # noqa: F811
    _erase_during(
        monkeypatch,
        rerun,
        **(
            {"discord_user_id": "333"}
            if by == "account"
            else {
                "discord_user_id": None,
                "speaker_name_hashes": [erasure_name_hash("Thoradin")],
            }
        ),
    )
    recording_tasks.process_audio.run(
        rerun["session_id"], "/audio/session", "", "", 300, True
    )
    # Bob was heard, before anyone asked. None of it was kept.
    assert sorted(rerun["transcribed"]) == ["Bob", "Kira"]
    for word in (ERASED_WORDS, "Bob", "Thoradin"):
        assert word not in rerun["session"].transcript
        assert all(word not in said for said in rerun["summarised"]), word
    assert "Kira" in rerun["session"].transcript


def test_an_early_erasure_deletes_the_track_it_missed(rerun, tmp_path):  # noqa: F811
    rerun["session"].erasure_notes = [_erased_note(discord_user_id="333")]
    recording_tasks.process_audio.run(
        rerun["session_id"], "/audio/session", "", "", 300, True
    )
    assert not (tmp_path / "session" / "333.wav").exists()
    assert (tmp_path / "session" / "222.wav").exists()


async def test_quotes_of_somebody_erased_since_are_not_kept(db):
    from app.services.speaker_service import SpeakerIdentity

    table = Table(db)
    ade = await table.person("Ade")
    session = await table.session()
    session.erasure_notes = [
        {**_erased_note(discord_user_id="7"), "member_user_id": str(ade.id)}
    ]
    identities = [
        SpeakerIdentity(owner_id="7", label="GM", role="gm", display_name="Ade"),
        SpeakerIdentity(owner_id="8", label="Kira", role="player", display_name="K"),
    ]
    segments = [{"speaker": "Old Tom", "track_owner_id": f"room:{ade.id}"}]
    quotes = [
        {"kind": kind, "speaker": speaker, "text": text}
        for kind, speaker, text in (
            ("quote", "GM", "a"),
            ("quote", "Old Tom", "b"),
            ("quote", "Kira", "c"),
            ("quote", None, "d"),
            ("key_moment", "GM", "e"),
        )
    ]
    kept = await erasure_tasks._without_erased_quotes(
        db, session, quotes, segments, identities
    )
    assert [q["text"] for q in kept] == ["c", "d", "e"]


# ── Files ────────────────────────────────────────────────────────────────────


async def test_a_file_that_will_not_go_is_said(db, audio_root, monkeypatch):
    table = Table(db)
    ade = await table.person("Ade")
    first = await table.session([(table.track(ade), "Ade", "One.")])
    second = await table.session()
    stuck = _wav(audio_root, first, table.track(ade))
    goes = _wav(audio_root, second, table.track(ade))
    first.audio_file_path, second.audio_file_path = (
        str(stuck.parent),
        str(goes.parent),
    )
    real = Path.unlink

    def unlink(self, *args, **kwargs):
        if self == stuck:
            raise PermissionError(13, "no")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)
    result = await run_member_erasure(db, table.campaign.id, ade.id)

    assert (result["wavs_deleted"], result["wavs_not_deleted"]) == (1, 1)
    assert result["left_behind"] is True
    context = (await table.audit()).context
    assert (context["wavs_deleted"], context["wavs_not_deleted"]) == (1, 1)
    assert "One." not in first.transcript
    assert len(_words(second)) == 1


async def test_no_file_goes_before_the_words_are_saved(db, audio_root, monkeypatch):
    table = Table(db)
    ade = await table.person("Ade")
    session = await table.session([(table.track(ade), "Ade", "One.")])
    wav = _wav(audio_root, session, table.track(ade))
    session.audio_file_path = str(wav.parent)
    await db.flush()

    async def fails():
        raise RuntimeError("the database went away")

    monkeypatch.setattr(db, "commit", fails)
    with pytest.raises(RuntimeError):
        await run_member_erasure(db, table.campaign.id, ade.id)
    assert wav.exists()


async def test_a_second_run_finishes_what_the_first_could_not(
    db, audio_root, monkeypatch
):
    """The words went, the file did not: running it again deletes the file and
    says so once."""
    table = Table(db)
    ade = await table.person("Ade")
    session = await table.session([(table.track(ade), "Ade", "One.")])
    wav = _wav(audio_root, session, table.track(ade))
    session.audio_file_path = str(wav.parent)
    with monkeypatch.context() as stuck:
        stuck.setattr(Path, "unlink", lambda *a, **k: (_ for _ in ()).throw(OSError()))
        await run_member_erasure(db, table.campaign.id, ade.id)
    assert wav.exists()

    result = await run_member_erasure(db, table.campaign.id, ade.id)

    assert not wav.exists()
    assert result["left_behind"] is False
    assert len(_words(session)) == 1 and len(session.erasure_notes) == 1


def test_a_room_recordings_files_are_listed_not_its_folder(audio_root):
    session_id = uuid.uuid4()
    assert room_recording.room_audio_files(session_id) == []
    folder = room_recording.room_dir(session_id)
    folder.mkdir(parents=True)
    (folder / "room.wav").write_bytes(b"x")
    assert room_recording.room_audio_files(session_id) == [folder / "room.wav"]


# ── The task: tried again, and whoever asked is told ─────────────────────────


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(notification_service, "_queue_deliveries", lambda ids: None)


async def _run_task(table, member, asker, *, retries=0):
    """The task's own body, off this test's loop but on its database."""
    done = []

    def run(coro):
        # `asyncio.run` can't be used inside a running loop.
        done.append(coro)

    erase_member_recordings.push_request(retries=retries)
    try:
        with patch("asyncio.run", run):
            erase_member_recordings.run(
                str(table.campaign.id), str(member.id), actor_id=str(asker.id)
            )
    finally:
        erase_member_recordings.pop_request()
    for coro in done:
        await coro


@pytest.mark.parametrize("outcome", ["finished", "incomplete"])
async def test_whoever_asked_is_told_how_it_ended(
    db, same_task_session, audio_root, quiet, outcome
):
    table = Table(db)
    gm = await table.person("Gm")
    ade = await table.person("Ade")
    await table.session([(table.track(ade), "Ade", "One.")])
    if outcome == "incomplete":
        bo = await table.person("Bo")
        # Two people under one name, and nothing says which of them said it.
        await table.session(
            [(table.track(ade), "Tam", "A."), (table.track(bo), "Tam", "B.")],
            quotes=[("Tam", "whose?")],
        )
    await _run_task(table, ade, gm)

    rows = list(
        await db.scalars(select(Notification).where(Notification.user_id == gm.id))
    )
    assert [r.kind for r in rows] == [f"erasure_{outcome}"]


def test_the_sentences():
    from types import SimpleNamespace

    member, campaign = uuid.uuid4(), uuid.uuid4()
    ctx = SimpleNamespace(people={member: "Ade"}, sessions={}, campaigns={})

    def said(kind, campaign_id):
        from app.models.notification import NotificationKind

        return notification_service._sentence(
            SimpleNamespace(
                kind=NotificationKind(kind).value,
                subject_type="membership",
                subject_id=member,
                campaign_id=campaign_id,
            ),
            ctx,
        )

    assert said("erasure_finished", campaign) == (
        "Ade’s recordings were erased",
        f"/campaigns/{campaign}/members",
    )
    assert said("erasure_incomplete", None) == (
        "Not all of Ade’s recordings could be erased",
        None,
    )


def test_a_failure_is_tried_again(monkeypatch):
    from celery.exceptions import Retry

    monkeypatch.setattr(asyncio, "run", _raises)
    asked = {}

    def retry(**kwargs):
        asked.update(kwargs)
        return Retry()

    monkeypatch.setattr(erase_member_recordings, "retry", retry)
    erase_member_recordings.push_request(retries=1)
    try:
        with pytest.raises(Retry):
            erase_member_recordings.run(str(uuid.uuid4()), str(uuid.uuid4()))
    finally:
        erase_member_recordings.pop_request()
    assert asked["countdown"] == 120


def _raises(coro):
    coro.close()
    raise RuntimeError("the database went away")


async def test_giving_up_is_recorded_and_told(
    db, same_task_session, audio_root, quiet, monkeypatch
):
    table = Table(db)
    gm = await table.person("Gm")
    ade = await table.person("Ade")
    later = []

    def run(coro):
        if not later and "_run" in coro.__qualname__:
            later.append(None)
            _raises(coro)
        later.append(coro)

    erase_member_recordings.push_request(retries=erase_member_recordings.max_retries)
    try:
        with patch("asyncio.run", run), pytest.raises(RuntimeError):
            erase_member_recordings.run(
                str(table.campaign.id), str(ade.id), actor_id=str(gm.id)
            )
    finally:
        erase_member_recordings.pop_request()
    await later[1]

    entry = await table.audit()
    assert entry.event == "member.recordings_erase_failed"
    told = await db.scalar(select(Notification).where(Notification.user_id == gm.id))
    assert told.kind == "erasure_incomplete"
