"""The orphan campaign media sweep (#1075), and the purge's own file removal.

Ageing is done with ``os.utime``; nothing sleeps.
"""

import logging
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.map import Atlas, Map
from app.services import files_service
from app.tasks.celery_app import celery_app
from app.tasks.reminder_tasks import (
    _purge_trashed_campaigns_async,
    _sweep_orphan_campaign_media_async as sweep,
)

OLD = 3 * 24 * 3600  # seconds: well past the 24 hour bound


def _age(path, seconds: float = OLD) -> None:
    when = time.time() - seconds
    os.utime(path, (when, when), follow_symlinks=False)


def _age_tree(root) -> None:
    for current, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            _age(os.path.join(current, name))
    _age(root)


def _make(media_root, campaign_id, *, public: bool = False, old: bool = True):
    """A campaign directory with a nested file; aged unless told not to."""
    base = media_root / ("" if public else "private") / "campaigns" / str(campaign_id)
    nested = base / "maps" / "m1" / "tiles"
    nested.mkdir(parents=True)
    (nested / "0.jpg").write_bytes(b"x" * 10)
    (base / "files").mkdir()
    (base / "files" / "a.pdf").write_bytes(b"y" * 5)
    if old:
        _age_tree(base)
    return base


def _walk_state(media_root, campaign_id, *, old: bool = True):
    directory = media_root / "private" / ".map-imports"
    directory.mkdir(parents=True, exist_ok=True)
    paths = [directory / f"{campaign_id}.json", directory / f"{campaign_id}.lock"]
    for path in paths:
        path.write_text("{}")
        if old:
            _age(path)
    return paths


@pytest.fixture
def run(db, media_root, same_task_session, campaign: Campaign):
    """The sweep, on a server that has a campaign: with none at all it removes
    nothing (see the test of that below)."""
    return sweep


async def test_with_no_campaign_rows_at_all_nothing_is_removed(
    db, media_root, same_task_session, caplog
):
    """An empty table is what a database mid-restore, or the wrong database,
    looks like. Every campaign's files would read as nobody's."""
    one = _make(media_root, uuid.uuid4())
    two = _make(media_root, uuid.uuid4(), public=True)
    state = _walk_state(media_root, one.name)

    with caplog.at_level(logging.WARNING):
        totals = await sweep()

    assert one.exists() and two.exists()
    assert all(p.exists() for p in state)
    assert totals == {"removed": 0, "bytes": 0, "files": 0, "failed": 0}
    assert "no campaign rows at all" in caplog.text


async def test_an_old_orphan_goes_with_its_walk_state(run, media_root):
    cid = uuid.uuid4()
    base = _make(media_root, cid)
    state = _walk_state(media_root, cid)

    totals = await run()

    assert not base.exists()
    assert not any(p.exists() for p in state)
    assert totals["removed"] == 1
    assert totals["files"] == 2
    assert totals["bytes"] == 15


async def test_the_old_public_root_is_swept_too(run, media_root):
    cid = uuid.uuid4()
    base = _make(media_root, cid, public=True)

    await run()

    assert not base.exists()


async def test_a_fresh_file_deep_inside_keeps_the_directory(run, media_root):
    cid = uuid.uuid4()
    base = _make(media_root, cid)
    state = _walk_state(media_root, cid)
    deep = base / "maps" / "m1" / "tiles" / "1.jpg"
    deep.write_bytes(b"z")  # now

    totals = await run()

    assert base.exists()
    assert all(p.exists() for p in state)
    assert totals["removed"] == 0


async def test_a_live_campaign_is_never_touched(run, media_root, campaign: Campaign):
    base = _make(media_root, campaign.id)

    await run()

    assert base.exists()


def _item(base, folder: str, item_id, *, old: bool = True):
    directory = base / folder / str(item_id)
    directory.mkdir(parents=True)
    (directory / "image.png").write_bytes(b"x")
    if old:
        _age_tree(directory)
    return directory


async def _rows(db, campaign: Campaign):
    """A binned map and a binned page: a row in the bin owns its files."""
    gone = datetime.now(timezone.utc)
    atlas = Atlas(campaign_id=campaign.id, name="Coast", audience_kind="table")
    page = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Marek",
        body="",
        deleted_at=gone,
    )
    db.add_all([atlas, page])
    await db.flush()
    chart = Map(
        campaign_id=campaign.id,
        atlas_id=atlas.id,
        name="Bay",
        audience_kind="table",
        deleted_at=gone,
    )
    db.add(chart)
    await db.flush()
    return chart.id, page.id


@pytest.mark.parametrize("public", [False, True])
async def test_a_live_campaigns_ownerless_maps_and_pictures_go(
    run, media_root, db, campaign: Campaign, public
):
    """What a purge could not remove used to stay for good (#1598)."""
    map_id, page_id = await _rows(db, campaign)
    base = _make(media_root, campaign.id, public=public)
    owned = [_item(base, "maps", map_id), _item(base, "lore", page_id)]
    fresh = _item(base, "maps", uuid.uuid4(), old=False)
    orphans = [_item(base, "maps", uuid.uuid4()), _item(base, "lore", uuid.uuid4())]

    totals = await run()

    assert not any(path.exists() for path in orphans)
    assert all(path.exists() for path in [*owned, fresh, base / "maps" / "m1"])
    assert totals == {"removed": 2, "bytes": 2, "files": 2, "failed": 0}


async def test_an_empty_table_is_not_believed(run, media_root, campaign: Campaign):
    """A restore loads one table at a time."""
    base = _make(media_root, campaign.id)
    kept = [_item(base, "maps", uuid.uuid4()), _item(base, "lore", uuid.uuid4())]

    assert (await run())["removed"] == 0
    assert all(path.exists() for path in kept)


async def test_a_trashed_campaign_keeps_its_files(
    run, media_root, db, campaign: Campaign
):
    campaign.deleted_at = datetime.now(timezone.utc) - timedelta(days=5)
    await db.flush()
    base = _make(media_root, campaign.id)

    await run()

    assert base.exists()


async def test_things_that_are_not_campaign_directories_are_ignored(run, media_root):
    private = media_root / "private"
    (private / "campaigns").mkdir(parents=True)
    ignored = [
        private / "campaigns" / "not-a-uuid",
        private / ".map-imports",
    ]
    for directory in ignored:
        directory.mkdir()
        (directory / "f").write_text("x")
        _age_tree(directory)
    files = [
        private / ".map-pictures.lock",
        private / ".map-pictures.gate",
        private / "campaigns" / str(uuid.uuid4()),  # a file, not a directory
    ]
    for path in files:
        path.write_text("x")
        _age(path)

    totals = await run()

    assert all(p.exists() for p in ignored + files)
    assert totals["removed"] == 0


async def test_a_symlink_named_like_a_campaign_is_not_followed(
    run, media_root, tmp_path
):
    outside = tmp_path / "outside"
    outside.mkdir()
    precious = outside / "keep.txt"
    precious.write_text("keep")
    _age(precious)
    _age(outside)
    (media_root / "private" / "campaigns").mkdir(parents=True)
    link = media_root / "private" / "campaigns" / str(uuid.uuid4())
    link.symlink_to(outside, target_is_directory=True)

    totals = await run()

    assert precious.exists()
    assert link.is_symlink()
    assert totals["removed"] == 0


async def test_a_symlink_inside_an_orphan_is_removed_not_followed(
    run, media_root, tmp_path
):
    outside = tmp_path / "outside"
    outside.mkdir()
    precious = outside / "keep.txt"
    precious.write_text("keep")
    cid = uuid.uuid4()
    base = _make(media_root, cid, old=False)
    (base / "escape").symlink_to(outside, target_is_directory=True)
    (base / "escape-file").symlink_to(precious)
    _age_tree(base)
    # The link's own time counts, and it is aged above; the target is not
    # read to decide anything.

    totals = await run()

    assert not base.exists()
    assert precious.exists()
    assert totals["removed"] == 1


async def test_one_failure_does_not_stop_the_rest(run, media_root, monkeypatch, caplog):
    first, second = uuid.uuid4(), uuid.uuid4()
    a = _make(media_root, first)
    b = _make(media_root, second)
    real = files_service.remove_campaign_dir

    def flaky(path):
        if path.name == str(first):
            raise PermissionError("undeletable")
        real(path)

    monkeypatch.setattr(files_service, "remove_campaign_dir", flaky)

    with caplog.at_level(logging.INFO):
        totals = await run()

    assert a.exists()
    assert not b.exists()
    assert totals["failed"] == 1
    assert totals["removed"] == 1


async def test_it_is_idempotent(run, media_root):
    _make(media_root, uuid.uuid4())

    assert (await run())["removed"] == 1
    assert (await run())["removed"] == 0


def test_the_sweep_is_on_the_beat_schedule_once_daily():
    entries = [
        e
        for e in celery_app.conf.beat_schedule.values()
        if e["task"] == "app.tasks.reminder_tasks.sweep_orphan_campaign_media"
    ]
    assert len(entries) == 1
    schedule = entries[0]["schedule"]
    assert len(schedule.hour) == len(schedule.minute) == 1
    assert len(schedule.day_of_month) == 31


# ── The purge ────────────────────────────────────────────────────────────────


async def test_a_purge_removes_the_campaigns_files_after_the_commit(
    db, media_root, same_task_session, campaign: Campaign
):
    private = _make(media_root, campaign.id, old=False)
    public = _make(media_root, campaign.id, public=True, old=False)
    other = _make(media_root, uuid.uuid4(), old=False)
    campaign.deleted_at = datetime.now(timezone.utc) - timedelta(days=45)
    await db.commit()

    counts = await _purge_trashed_campaigns_async()

    assert counts["purged"] == 1
    assert not private.exists()
    assert not public.exists()
    assert other.exists()


async def test_a_campaign_still_in_its_grace_keeps_its_files(
    db, media_root, same_task_session, campaign: Campaign
):
    base = _make(media_root, campaign.id, old=False)
    campaign.deleted_at = datetime.now(timezone.utc) - timedelta(days=3)
    await db.commit()

    await _purge_trashed_campaigns_async()

    assert base.exists()


# ── The purge's own removal (#1600) ──────────────────────────────────────────


@pytest.mark.parametrize("where", ["a link to another campaign", "outside the root"])
def test_a_purge_never_removes_through_a_link(media_root, tmp_path, where):
    """#1600: only a real directory inside the media root is removed."""
    cid = uuid.uuid4()
    campaigns = media_root / "private" / "campaigns"
    if where == "outside the root":
        outside = tmp_path / "outside"
        precious = outside / str(cid) / "keep.txt"
        campaigns.parent.mkdir(parents=True)
        campaigns.symlink_to(outside, target_is_directory=True)
    else:
        precious = campaigns / str(uuid.uuid4()) / "keep.txt"
        campaigns.mkdir(parents=True)
        (campaigns / str(cid)).symlink_to(precious.parent, target_is_directory=True)
    precious.parent.mkdir(parents=True)
    precious.write_text("keep")

    files_service.remove_purged_campaign_media(cid)

    assert precious.exists()


async def test_files_that_wont_go_do_not_keep_the_others(
    db, campaign: Campaign, gm_user, media_root, same_task_session, monkeypatch
):
    """#1600: one stuck directory must not leave the rest of the purged files."""
    other = Campaign(name="Other", owner_id=gm_user.id)
    db.add(other)
    campaign.deleted_at = datetime.now(timezone.utc) - timedelta(days=90)
    other.deleted_at = datetime.now(timezone.utc) - timedelta(days=80)
    await db.flush()
    # The first campaign purged has a stuck directory in the first root.
    stuck = _make(media_root, campaign.id)
    same_campaign = _make(media_root, campaign.id, public=True)
    next_campaign = _make(media_root, other.id)
    real = files_service.remove_campaign_dir

    def flaky(path):
        if path.resolve() == stuck.resolve():
            raise PermissionError("undeletable")
        real(path)

    monkeypatch.setattr(files_service, "remove_campaign_dir", flaky)

    counts = await _purge_trashed_campaigns_async()

    assert counts["purged"] == 2
    assert stuck.exists()
    assert not same_campaign.exists() and not next_campaign.exists()
