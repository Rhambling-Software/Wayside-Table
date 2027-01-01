"""After a restore, what people had deleted is deleted again (#1866)."""

import json
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app import cli
from app.models.audit_log import AuditLog
from app.models.user import User
from app.services import account_deletion_service, deletion_record
from app.tasks import cleanup_tasks, erasure_tasks

LONG_AGO = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def backups(tmp_path, monkeypatch):
    monkeypatch.setenv("BACKUP_ROOT", str(tmp_path))
    with patch.object(deletion_record, "enqueue", AsyncMock()) as queued:
        yield queued


@pytest.fixture
def no_rollback(db, monkeypatch):
    """The test's session is one transaction: a rollback would undo its setup."""
    monkeypatch.setattr(db, "rollback", AsyncMock())


def written() -> list[dict]:
    return [json.loads(p.read_text()) for p in deletion_record.folder().iterdir()]


async def test_a_deleted_account_is_written_down_and_deleted_again(
    db, player_user, backups
):
    person = {
        c.key: getattr(player_user, c.key)
        for c in User.__table__.columns
        if c.key in ("id", "email", "display_name", "oidc_sub", "oidc_issuer")
    }
    await account_deletion_service.delete_user_account(
        db, player_user, actor_id=person["id"]
    )
    [entry] = written()
    assert entry.pop("at")
    assert entry == {"kind": "account", "user_id": str(person["id"])}, "ids only"
    backups.assert_awaited_once_with(cleanup_tasks.ship_deletions)

    # The restore.
    db.add(User(**person))
    await db.flush()
    after = datetime.now(timezone.utc) + timedelta(minutes=1)
    assert await deletion_record.delete_again(db, after) == (0, [])
    assert await db.get(User, person["id"]) is not None, "the backup is newer"
    assert await deletion_record.delete_again(db, LONG_AGO) == (1, [])
    assert await db.get(User, person["id"]) is None
    assert len(written()) == 1, "it isn't written down again"
    assert await deletion_record.delete_again(db, LONG_AGO) == (1, [])


async def test_what_cant_be_deleted_is_said_and_the_rest_goes_on(
    db, campaign, gm_user, player_user, backups, no_rollback
):
    await deletion_record.note("account", user_id=campaign.owner_id)
    await deletion_record.note("something", user_id=player_user.id)
    await deletion_record.note("account", user_id=player_user.id)
    gone, owner = player_user.id, campaign.owner_id
    await db.commit()
    assert await db.get(User, gone) is not None
    done, left = await deletion_record.delete_again(db, LONG_AGO)
    assert done == 1
    assert await db.get(User, owner) is not None
    assert await db.get(User, gone) is None
    assert len(left) == 2
    assert f"account (user_id {owner}): " in " ".join(left)


async def test_erased_recordings_are_erased_again(db, campaign, player_user, backups):
    await deletion_record.note(
        "recordings", campaign_id=campaign.id, user_id=player_user.id
    )
    names = AsyncMock(return_value=({"Wes"}, "42"))
    erase = AsyncMock(return_value={"left_behind": False})
    with (
        patch.object(erasure_tasks, "member_speaker_identity", names),
        patch.object(erasure_tasks, "run_member_erasure", erase),
    ):
        assert await deletion_record.delete_again(db, LONG_AGO) == (1, [])
        assert erase.await_args.args == (db, campaign.id, player_user.id)
        assert erase.await_args.kwargs["speaker_names"] == ["Wes"]
        assert erase.await_args.kwargs["discord_user_id"] == "42"
        erase.return_value = {"left_behind": True}
        done, [left] = await deletion_record.delete_again(db, LONG_AGO)
    assert done == 0 and "may be left" in left


async def test_recordings_go_before_the_account_they_are_found_through(
    db, campaign, player_user, backups, no_rollback
):
    """The account was deleted while the erasure was still running, so its entry
    is the older one."""
    gone = player_user.id
    await deletion_record.note("account", user_id=gone)
    await deletion_record.note(
        "recordings", campaign_id=campaign.id, user_id=gone, discord_user_id="42"
    )
    await db.commit()
    names = AsyncMock(return_value=(set(), None))
    erase = AsyncMock(side_effect=RuntimeError("no disk"))
    with (
        patch.object(erasure_tasks, "member_speaker_identity", names),
        patch.object(erasure_tasks, "run_member_erasure", erase),
    ):
        done, left = await deletion_record.delete_again(db, LONG_AGO)
        assert done == 0 and len(left) == 2
        assert "stays until their recordings are erased" in left[1]
        assert await db.get(User, gone) is not None

        erase.side_effect = None
        erase.return_value = {"left_behind": False}
        assert await deletion_record.delete_again(db, LONG_AGO) == (2, [])
        assert erase.await_args.kwargs["discord_user_id"] == "42"
    assert await db.get(User, gone) is None


async def test_recordings_of_nobody_known_are_said(db, campaign, backups):
    await deletion_record.note(
        "recordings", campaign_id=campaign.id, user_id=uuid.uuid4()
    )
    done, [left] = await deletion_record.delete_again(db, LONG_AGO)
    assert done == 0 and "Their account is gone" in left


@pytest.mark.parametrize(
    "hours, counts, finished",
    [
        (1, {"wavs_not_deleted": 0}, True),
        (1, {"wavs_not_deleted": 2}, False),
        (-1, {"wavs_not_deleted": 0}, False),  # another erasure, before this one
    ],
)
async def test_an_earlier_run_counts_only_if_it_finished(
    db, campaign, backups, hours, counts, finished
):
    gone = uuid.uuid4()
    await deletion_record.note("recordings", campaign_id=campaign.id, user_id=gone)
    db.add(
        AuditLog(
            event="member.recordings_erased",
            description="Recordings scrubbed",
            campaign_id=campaign.id,
            target_type="user",
            target_id=str(gone),
            context=counts,
            created_at=datetime.now(timezone.utc) + timedelta(hours=hours),
        )
    )
    await db.flush()
    done, _ = await deletion_record.delete_again(db, LONG_AGO)
    assert done == finished


async def test_another_discord_account_since_the_backup_is_said(
    db, campaign, player_user, backups
):
    await deletion_record.note(
        "recordings",
        campaign_id=campaign.id,
        user_id=player_user.id,
        discord_user_id="43",
    )
    names = AsyncMock(return_value=(set(), "42"))
    with patch.object(erasure_tasks, "member_speaker_identity", names):
        done, [left] = await deletion_record.delete_again(db, LONG_AGO)
    assert done == 0 and "another Discord account" in left


async def test_a_file_that_cant_be_read_stops_it_first(db, player_user, backups):
    await deletion_record.note("account", user_id=player_user.id)
    (deletion_record.folder() / "deleted_x.json").write_text("{")
    with pytest.raises(ValueError, match="deleted_x.json"):
        await deletion_record.delete_again(db, LONG_AGO)
    assert await db.get(User, player_user.id) is not None


async def test_a_full_disk_doesnt_stop_a_deletion(backups, monkeypatch, tmp_path):
    (tmp_path / "deletions").write_text("in the way")
    await deletion_record.note("account", user_id=uuid.uuid4())
    backups.assert_not_awaited()


async def test_old_ones_go(backups):
    folder = deletion_record.folder()
    folder.mkdir()
    for stamp in ("20250101T000000Z", "20261201T000000Z"):
        (folder / f"deleted_{stamp}_a.json").write_text("{}")
    deletion_record.prune(datetime(2026, 12, 31, tzinfo=timezone.utc))
    assert [p.name for p in folder.iterdir()] == ["deleted_20261201T000000Z_a.json"]


async def test_the_command_wants_a_time_and_the_files(backups, capsys):
    for stamp, says in (
        ("yesterday", "--since is"),
        ("20261231T020000Z", "there is no"),
    ):
        with pytest.raises(SystemExit):
            await cli._delete_again(stamp)
        assert says in capsys.readouterr().err


async def test_campaigns_that_went_with_the_account_go_again(
    db, campaign, gm_user, backups, no_rollback
):
    """#1872: only the ones named then. One made since in this backup stops it."""
    person = {
        c.key: getattr(gm_user, c.key)
        for c in User.__table__.columns
        if c.key in ("id", "email", "display_name", "oidc_sub", "oidc_issuer")
    }
    await account_deletion_service.delete_user_account(
        db, gm_user, actor_id=person["id"], delete_campaigns={campaign.id}
    )
    [entry] = written()
    assert entry["campaign_ids"] == [str(campaign.id)]

    # The restore brings both back.
    db.add(User(**person))
    await db.flush()
    campaign.owner_id, campaign.deleted_at = person["id"], None
    await db.flush()
    assert await deletion_record.delete_again(db, LONG_AGO) == (1, [])
    assert await db.get(User, person["id"]) is None
    await db.refresh(campaign)
    assert campaign.deleted_at is not None
