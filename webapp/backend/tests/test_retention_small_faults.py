"""What the retention pages say, and what a stopped deletion leaves (#1591)."""

import shutil
from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.services import audio_files, campaign_service, settings_service

PREVIEW = "/api/admin/settings/retention/preview"


@pytest.fixture(autouse=True)
def audio_root(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "audio_temp_dir", str(tmp_path))
    return tmp_path


async def _recording(db, campaign, root=None, *, days=0, **values) -> Session:
    at = datetime.now(timezone.utc) - timedelta(days=days)
    session = Session(
        campaign_id=campaign.id,
        title="S",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=campaign.owner_id,
        audio_processed_at=at,
        **{"audio_processing_status": AudioProcessingStatus.ready, **values},
    )
    db.add(session)
    await db.flush()
    if root is not None:
        folder = root / str(session.id)
        folder.mkdir()
        for name in ("1.wav", "2.wav"):
            (folder / name).write_bytes(b"x")
        session.audio_file_path = str(folder)
    else:
        session.audio_file_path = "/tmp/questboard-audio-test/old.wav"
    await db.flush()
    return session


TRASHED = {
    "audio_processing_status": AudioProcessingStatus.trashed,
    "audio_trashed_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
}


# ── Restoring what is not whole ──────────────────────────────────────────────


async def test_audio_whose_files_are_gone_is_not_restored(
    admin_client, db, campaign, audio_root
):
    session = await _recording(db, campaign, audio_root, **TRASHED)
    shutil.rmtree(session.audio_file_path)
    url = f"/api/admin/sessions/{session.id}/audio/restore"
    resp = await admin_client.post(url)
    assert resp.status_code == 409, resp.text
    assert "gone" in resp.json()["detail"]


async def test_a_deletion_the_disk_stopped_is_not_restored_and_is_finished(
    admin_client, db, campaign, audio_root, monkeypatch
):
    session = await _recording(db, campaign, audio_root, **TRASHED)
    real = shutil.rmtree

    def _stops(path, **kwargs):
        (path / "1.wav").unlink()
        raise OSError("input/output error")

    monkeypatch.setattr(shutil, "rmtree", _stops)
    Deletion = audio_files.Deletion
    assert await audio_files.delete_trashed(db, session) is Deletion.failed
    assert session.audio_processing_status == AudioProcessingStatus.trashed

    url = f"/api/admin/sessions/{session.id}/audio/restore"
    assert (await admin_client.post(url)).status_code == 409

    monkeypatch.setattr(shutil, "rmtree", real)
    assert await audio_files.delete_trashed(db, session) is Deletion.deleted
    assert list(audio_root.iterdir()) == []


# ── What the admin is told ───────────────────────────────────────────────────


async def test_audio_of_a_campaign_in_the_trash_has_no_deletion_date(
    admin_client, db, campaign, audio_root
):
    session = await _recording(db, campaign, audio_root, **TRASHED)

    async def _date():
        rows = (await admin_client.get("/api/admin/recordings")).json()
        (row,) = [r for r in rows if r["session_id"] == str(session.id)]
        return row["permanent_deletion_at"]

    assert await _date()
    campaign.deleted_at = datetime.now(timezone.utc)
    await db.flush()
    assert await _date() is None


async def _year_long_default(db):
    await settings_service.set_retention_defaults(
        db,
        audio_mode="retain_days",
        audio_days=365,
        transcript_mode="retain_indefinitely",
        transcript_months=12,
    )


async def test_a_shorter_default_is_previewed_for_campaigns_that_follow_it(
    admin_client, db, campaign
):
    await _year_long_default(db)
    await _recording(db, campaign, days=100)
    params = {"audio_mode": "retain_days", "audio_days": 30}
    (item,) = (await admin_client.get(PREVIEW, params=params)).json()
    assert (item["campaign_id"], item["audio_sessions"]) == (str(campaign.id), 1)

    campaign.audio_retention_mode = "retain_days"
    campaign.audio_retention_days = 365
    await db.flush()
    assert (await admin_client.get(PREVIEW, params=params)).json() == []


@pytest.mark.parametrize(
    "params, said",
    [
        ({"max_audio_mode": "retain_days"}, "how many days"),
        ({"max_transcript_mode": "retain_months"}, "how many months"),
        ({"max_audio_mode": "for_a_while"}, "from the list"),
        ({"audio_mode": "for_a_while"}, "from the list"),
        ({"transcript_mode": "for_a_while"}, "from the list"),
    ],
)
async def test_a_preview_of_half_a_setting_says_what_is_missing(
    admin_client, db, campaign, params, said
):
    await _year_long_default(db)
    resp = await admin_client.get(PREVIEW, params=params)
    assert resp.status_code == 422, resp.text
    assert said in resp.json()["detail"]


async def test_a_campaign_reads_how_long_the_trash_keeps_audio(gm_client, db, campaign):
    await settings_service.set_setting(
        db, settings_service.KEY_AUDIO_TRASH_RETENTION_DAYS, {"days": 30}
    )
    got = (await gm_client.get(f"/api/campaigns/{campaign.id}")).json()
    assert got["audio_bin_days"] == 30


async def test_a_copied_forever_becomes_the_limit_and_not_the_default(db):
    await settings_service.set_retention_defaults(
        db,
        audio_mode="retain_days",
        audio_days=30,
        transcript_mode="retain_months",
        transcript_months=1,
        max_audio_mode="retain_days",
        max_audio_days=365,
        max_transcript_mode="retain_months",
        max_transcript_months=24,
    )
    copied = {
        "audio_retention_mode": "retain_indefinitely",
        "transcript_retention_mode": "retain_indefinitely",
    }
    await campaign_service._clamp_copied_retention(db, copied)
    assert copied == {
        "audio_retention_mode": "retain_days",
        "audio_retention_days": 365,
        "transcript_retention_mode": "retain_months",
        "transcript_retention_months": 24,
    }
    follows = {"audio_retention_mode": None, "audio_retention_days": None}
    await campaign_service._clamp_copied_retention(db, follows)
    assert follows == {"audio_retention_mode": None, "audio_retention_days": None}
