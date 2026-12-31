"""After a restore, what people had deleted is deleted again (#1866)."""

import json
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app import cli
from app.models.user import User
from app.services import account_deletion_service, deletion_record
from app.tasks import cleanup_tasks, erasure_tasks

LONG_AGO = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def backups(tmp_path, monkeypatch):
    monkeypatch.setenv("BACKUP_ROOT", str(tmp_path))
    with patch.object(deletion_record, "enqueue", AsyncMock()) as queued:
        yield queued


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
    db, campaign, gm_user, player_user, backups
):
    await deletion_record.note("account", user_id=campaign.owner_id)
    await deletion_record.note("something", user_id=player_user.id)
    await deletion_record.note("account", user_id=player_user.id)
    gone, owner = player_user.id, campaign.owner_id
    await db.commit()
    done, left = await deletion_record.delete_again(db, LONG_AGO)
    assert done == 1
    assert await db.get(User, gone) is None
    assert len(left) == 2
    assert f"account (user_id {owner}): " in left[0]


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
