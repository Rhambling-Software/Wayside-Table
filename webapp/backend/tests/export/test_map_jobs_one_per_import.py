"""A batch of imported maps does not hold up everything else (#1077).

The worker is one pool of two slots and runs everything: transcription,
reminders, maps. Maps are taken one at a time, by a lock every process
shares, because two large pictures do not fit in the worker together. An
import used to queue a task per map, so with a batch queued one slot decoded
and the other held the next map's task, waiting for the lock: both slots
were the maps', and a recording handed off then waited for all of them.

What is held here:

* **One task per import**, which takes that import's maps in turn. Each map
  still goes from "cutting" to "ready" or "failed" as it is done.
* **No map task waits in a slot.** One that finds the lock held asks to be
  delivered again and returns: an upload's task, a task queued before the
  upgrade, a second import's walk.
* **A waiter gets a turn** between two maps of a walk.
* **A walk that was killed goes on** from the map after the one that killed
  it, and does not loop. A second delivery while one is running does
  nothing.
* **The hourly sweep leaves a map alone while its walk is alive**, however
  long ago the map was made, and fails it when the walk is gone.
* **Asking for hours ends in words**, never in "cutting".

The suite has no running worker, so "a task that is not a map's starts while
the maps are done" is shown here by its parts (one slot at most holds the
lock or waits for it, and never for more than ``LOCK_WAIT_SECONDS``) and end
to end on a real stack (the figures are in
``docs/design/import-and-picture-limits.md``).
"""

from __future__ import annotations

import fcntl
import json
import os
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from celery.exceptions import Retry

from app.models.map import Atlas, Map
from app.services import files_service
from app.tasks import cleanup_tasks, map_tiles
from tests.export.test_export_files_bounds import _archive
from tests.export.test_export_files_maps import (
    _file,
    _files_under,
    _import,
    _new_rows,
    _png,
)


class Killed(BaseException):
    """The worker process died here. Not an ``Exception``: nothing in the
    task catches it, as nothing catches a kill."""


async def _import_maps(api, db, pictures: dict[str, bytes]):
    """An import of one map per name, each with its picture. The new
    campaign's id and its maps by name."""
    file = _file()
    file["atlas"]["maps"] = [
        {
            "key": str(n),
            "atlas_key": "a",
            "name": name,
            "image_asset_path": f"media/maps/{n}.png",
        }
        for n, name in enumerate(pictures)
    ]
    content = _archive(
        file, **{f"media/maps/{n}.png": p for n, p in enumerate(pictures.values())}
    )
    new_id, _answer = await _import(api, content)
    return new_id, (await _new_rows(db, new_id))["maps"]


def _state_files(media_root) -> list[str]:
    return [p.name for p in _files_under(media_root / "private" / ".map-imports")]


@pytest.fixture
def short_wait(monkeypatch):
    """A lock that is held is given up on in a fifth of a second."""
    monkeypatch.setattr(map_tiles, "LOCK_WAIT_SECONDS", 0.2)


@pytest.fixture
def held(tmp_path, monkeypatch):
    """Another process has a map's picture open: the real lock, really
    held, on a media volume of this test's own."""
    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    private = tmp_path / "private"
    private.mkdir()
    handle = open(private / ".map-pictures.lock", "w")  # noqa: SIM115
    fcntl.flock(handle, fcntl.LOCK_EX)
    yield handle
    handle.close()


def _hold_the_lock(media_root):
    private = media_root / "private"
    private.mkdir(parents=True, exist_ok=True)
    handle = open(private / ".map-pictures.lock", "w")  # noqa: SIM115
    fcntl.flock(handle, fcntl.LOCK_EX)
    return handle


def _deliver(task, arg: str, *, retries: int = 0, timeout: float = 5.0) -> dict:
    """Run *task* as a delivery, on a thread, and say what became of it:
    its answer, or the retry it asked for, and whether it was still in its
    slot after *timeout* seconds (a task that waits for the lock is)."""
    out: dict = {"asked": []}

    def retry(**kwargs):
        out["asked"].append(kwargs)
        return Retry("again", when=kwargs.get("countdown"))

    def run() -> None:
        task.push_request(retries=retries)
        try:
            out["answer"] = task.run(arg)
        except Retry:
            out["retried"] = True
        finally:
            task.pop_request()

    real = task.__dict__.get("retry")
    task.retry = retry
    try:
        thread = threading.Thread(target=run, daemon=True)
        began = time.monotonic()
        thread.start()
        thread.join(timeout)
        out["blocked"] = thread.is_alive()
        out["took"] = time.monotonic() - began
    finally:
        if real is None:
            del task.retry
        else:
            task.retry = real
    return out


# ── One task for an import ───────────────────────────────────────────────────


async def test_an_import_of_many_maps_is_one_task_that_takes_them_in_turn(
    api, world, db, media_root, queued, walks, walker, monkeypatch
):
    whole = _png((300, 300), (5, 6, 7))
    new_id, maps = await _import_maps(
        api,
        db,
        {
            "Map 1": _png((40, 40)),
            "Map 2": whole[: len(whole) - 40],  # cut short: fails its check
            "Map 3": _png((64, 48)),
            "Map 4": _png((40, 40)),
        },
    )
    # Exactly one task, and it is the import's, not a map's.
    assert walks == [str(new_id)] and queued == []
    assert {m.tiles_status for m in maps.values()} == {"cutting"}

    # Each map is done before the next is begun: what the map page polls.
    seen: list[dict] = []
    real = map_tiles._restore_imported_map_async

    async def one(map_id: str) -> dict:
        for m in maps.values():
            await db.refresh(m)
        seen.append({name: m.tiles_status for name, m in maps.items()})
        # The walk says where it is, on disk, before it opens the picture.
        state = json.loads(map_tiles.import_walk_state_path(new_id).read_text())
        assert state["at"] == map_id and state["running"] is True
        return await real(map_id)

    monkeypatch.setattr(map_tiles, "_restore_imported_map_async", one)
    result = await walker(str(new_id))

    assert result["status"] == "done"
    order = ["Map 1", "Map 2", "Map 3", "Map 4"]
    assert [r["map_id"] for r in result["maps"]] == [str(maps[n].id) for n in order]
    assert [r["status"] for r in result["maps"]] == [
        "ready",
        "failed",
        "ready",
        "ready",
    ]
    assert seen == [
        dict(zip(order, ["cutting", "cutting", "cutting", "cutting"])),
        dict(zip(order, ["ready", "cutting", "cutting", "cutting"])),
        dict(zip(order, ["ready", "failed", "cutting", "cutting"])),
        dict(zip(order, ["ready", "failed", "ready", "cutting"])),
    ]
    for m in maps.values():
        await db.refresh(m)
    assert maps["Map 2"].tiles_failure_reason == map_tiles.IMPORTED_NOT_AN_IMAGE
    assert maps["Map 3"].image_path and maps["Map 3"].width == 64
    # Nothing of the walk is left behind, and nothing is left waiting.
    assert _state_files(media_root) == []
    assert not any(p.name.startswith("imported") for p in _files_under(media_root))

    # A second delivery of a finished walk finds nothing to do.
    monkeypatch.setattr(
        map_tiles,
        "_restore_imported_map_async",
        lambda map_id: pytest.fail("a finished map was taken again"),
    )
    again = await walker(str(new_id))
    assert (again["status"], again["maps"]) == ("done", [])


async def test_a_walk_hands_itself_back_to_the_queue_between_two_maps(
    api, world, db, media_root, queued, walks, walker, monkeypatch
):
    """After ``WALK_SLICE_SECONDS`` it stops between two maps and asks to be
    delivered again, behind whatever is queued. The next delivery goes on
    from the maps still waiting."""
    new_id, maps = await _import_maps(
        api, db, {f"Map {n}": _png((40, 40)) for n in range(3)}
    )
    monkeypatch.setattr(map_tiles, "WALK_SLICE_SECONDS", 0.0)

    first = await walker(str(new_id))
    assert (first["status"], first["left"], len(first["maps"])) == ("more", 2, 1)
    state = json.loads(map_tiles.import_walk_state_path(new_id).read_text())
    # It stopped of its own accord: the next delivery does not count a death.
    assert state["running"] is False and state["deaths"] == 0
    second = await walker(str(new_id))
    assert (second["status"], second["left"]) == ("more", 1)
    # The last map: nothing is left, so there is nothing to come back for.
    third = await walker(str(new_id))
    assert third["status"] == "done"
    for m in maps.values():
        await db.refresh(m)
    assert {m.tiles_status for m in maps.values()} == {"ready"}
    assert _state_files(media_root) == []


def test_the_walks_task_asks_to_be_delivered_again_and_says_when(monkeypatch):
    """``busy`` is a retry after the countdown the walk chose; ``more`` is a
    retry with none, which is the back of the queue; anything else is the
    task's answer."""
    answers = iter(
        [
            {"status": "busy", "retry_in": 7.5},
            {"status": "more", "left": 3},
            {"status": "done", "maps": []},
            {"status": "walking"},
        ]
    )

    async def walk(campaign_id: str) -> dict:
        return next(answers)

    monkeypatch.setattr(map_tiles, "_restore_imported_maps_async", walk)
    task = map_tiles.restore_imported_maps
    # Never a failure for want of retries: what bounds a walk is its state.
    assert task.max_retries is None

    busy = _deliver(task, "c")
    assert busy.get("retried") and busy["asked"] == [{"countdown": 7.5}]
    more = _deliver(task, "c")
    assert more.get("retried") and more["asked"] == [{"countdown": 0}]
    assert _deliver(task, "c")["answer"] == {"status": "done", "maps": []}
    assert _deliver(task, "c")["answer"] == {"status": "walking"}

    async def broken(campaign_id: str) -> dict:
        raise ConnectionError("the database is away")

    monkeypatch.setattr(map_tiles, "_restore_imported_maps_async", broken)
    again = _deliver(task, "c")
    assert again.get("retried")
    assert again["asked"] == [{"countdown": map_tiles.WALK_ERROR_RETRY_SECONDS}]


# ── No map task waits in a slot ──────────────────────────────────────────────


@pytest.mark.parametrize("which", ["restore_imported_map", "cut_map_tiles"])
def test_a_map_task_that_finds_the_lock_held_gives_its_slot_back(
    held, short_wait, monkeypatch, which
):
    """An upload's task, or one queued before the upgrade, while another
    map's picture is in the worker. It used to wait there, in the worker's
    other slot, until the lock was free."""

    async def work(map_id: str) -> dict:
        pytest.fail("it ran without the lock")

    monkeypatch.setattr(map_tiles, "_restore_imported_map_async", work)
    monkeypatch.setattr(map_tiles, "_cut_map_tiles_async", work)

    out = _deliver(getattr(map_tiles, which), str(uuid.uuid4()), timeout=5.0)
    try:
        assert not out["blocked"], "the task sat in its slot waiting for the lock"
    finally:
        held.close()  # lets a task that did wait go, so the test ends
    assert out.get("retried") and "answer" not in out
    assert out["took"] < 3.0
    (asked,) = out["asked"]
    assert asked["max_retries"] == map_tiles.BUSY_MAX_RETRIES
    low = map_tiles.BUSY_RETRY_FIRST_SECONDS * 0.75
    assert low <= asked["countdown"] <= map_tiles.BUSY_RETRY_FIRST_SECONDS * 1.25


def test_it_comes_back_a_little_later_each_time_and_never_all_at_once():
    firsts = {map_tiles.busy_countdown(0) for _ in range(50)}
    assert len(firsts) > 1  # jitter: two that gave way together part ways
    assert all(3.75 <= s <= 6.25 for s in firsts)
    cap = map_tiles.BUSY_RETRY_CAP_SECONDS
    for retries in (6, 50, map_tiles.BUSY_MAX_RETRIES):
        assert cap * 0.75 <= map_tiles.busy_countdown(retries) <= cap * 1.25
    # Hours of asking, and fewer than the sweep's eight.
    longest = map_tiles.BUSY_MAX_RETRIES * (cap * 1.25 + map_tiles.LOCK_WAIT_SECONDS)
    shortest = map_tiles.BUSY_MAX_RETRIES * cap * 0.75
    assert 2 * 3600 <= shortest and longest <= 6 * 3600


@pytest.mark.parametrize("which", ["restore_imported_map", "cut_map_tiles"])
def test_a_map_task_that_has_asked_for_hours_fails_the_map_and_stops(
    held, short_wait, monkeypatch, which
):
    failed: list[str] = []

    async def fail(map_id: str) -> dict:
        failed.append(map_id)
        return {"status": "failed", "map_id": map_id, "error": "busy"}

    monkeypatch.setattr(map_tiles, "_fail_busy_map_async", fail)
    map_id = str(uuid.uuid4())
    out = _deliver(
        getattr(map_tiles, which), map_id, retries=map_tiles.BUSY_MAX_RETRIES
    )
    assert not out["blocked"] and out["asked"] == []
    assert out["answer"]["status"] == "failed" and failed == [map_id]


async def _a_map(db, world, **kw) -> Map:
    atlas = Atlas(campaign_id=world.campaign.id, name="An atlas")
    db.add(atlas)
    await db.flush()
    m = Map(campaign_id=world.campaign.id, atlas_id=atlas.id, name="A map", **kw)
    db.add(m)
    await db.flush()
    return m


@pytest.mark.parametrize(
    "left, had_picture, words",
    [
        ("uploaded", False, "busy-upload-none"),
        ("uploaded.checking", True, "busy-upload-kept"),
        ("imported", False, "busy-import"),
        (None, True, "tiles"),
    ],
)
async def test_a_map_that_was_never_reached_ends_failed_with_a_sentence(
    api, world, db, media_root, worker, left, had_picture, words
):
    """Never left "cutting", and the file that waited is not kept for a
    check that will not come."""
    m = await _a_map(
        db,
        world,
        tiles_status="cutting",
        image_path="campaigns/x/maps/y/original.png" if had_picture else None,
    )
    directory = files_service.imported_map_path(m.campaign_id, m.id).parent
    directory.mkdir(parents=True, exist_ok=True)
    if left:
        (directory / left).write_bytes(_png())

    result = await map_tiles._fail_busy_map_async(str(m.id))
    assert result["status"] == "failed"
    await db.refresh(m)
    assert m.tiles_status == "failed"
    assert (
        m.tiles_failure_reason
        == {
            "busy-upload-none": (
                "The server was busy with other maps for too long to check that "
                "picture. The map has no picture. Add its picture again."
            ),
            "busy-upload-kept": (
                "The server was busy with other maps for too long to check that "
                "picture. The map keeps the picture it had."
            ),
            "busy-import": map_tiles.IMPORTED_BUSY,
            "tiles": "The server couldn't save the map's tiles.",
        }[words]
    )
    assert "/" not in m.tiles_failure_reason
    assert _files_under(directory) == []

    # A map another delivery has finished is not touched, nor one that is gone.
    m.tiles_status, m.tiles_failure_reason = "ready", None
    await db.flush()
    assert (await map_tiles._fail_busy_map_async(str(m.id)))["status"] == "nothing"
    await db.refresh(m)
    assert m.tiles_status == "ready"
    gone = await map_tiles._fail_busy_map_async(str(uuid.uuid4()))
    assert gone["status"] == "gone"


# ── With a batch in progress, the worker's other slot stays free ─────────────


async def test_while_a_walk_is_on_a_map_every_other_map_task_gives_way(
    api, world, db, media_root, queued, walks, walker, short_wait, monkeypatch
):
    """The property the issue asks for, at the level a test can hold it. The
    walk is in one slot, on a map, with the real lock. In the other slot:
    an upload's task returns at once asking to come again; a second
    import's walk does the same; and a second delivery of this walk does
    nothing. So the other slot is never held for a map for longer than
    ``LOCK_WAIT_SECONDS``, and a task that is not a map's can start in it."""
    new_id, maps = await _import_maps(
        api, db, {f"Map {n}": _png((40, 40)) for n in range(3)}
    )
    other_id, other_maps = await _import_maps(api, db, {"Elsewhere": _png((40, 40))})
    assert walks == [str(new_id), str(other_id)]
    real = map_tiles._restore_imported_map_async
    seen: dict = {}

    async def not_run(map_id: str) -> dict:
        pytest.fail("a second map was opened while one was in the worker")

    async def one(map_id: str) -> dict:
        if not seen:
            seen["at"] = map_id
            monkeypatch.setattr(map_tiles, "_restore_imported_map_async", not_run)
            try:
                seen["upload"] = _deliver(
                    map_tiles.restore_imported_map, str(uuid.uuid4())
                )
                seen["other walk"] = await map_tiles._restore_imported_maps_async(
                    str(other_id)
                )
                seen["second delivery"] = await map_tiles._restore_imported_maps_async(
                    str(new_id)
                )
            finally:
                monkeypatch.setattr(map_tiles, "_restore_imported_map_async", one)
        return await real(map_id)

    monkeypatch.setattr(map_tiles, "_restore_imported_map_async", one)
    result = await walker(str(new_id))

    assert seen["at"] == str(maps["Map 0"].id)
    upload = seen["upload"]
    assert not upload["blocked"] and upload.get("retried") and upload["took"] < 3.0
    other = seen["other walk"]
    assert other["status"] == "busy" and other["maps"] == []
    assert 3.75 <= other["retry_in"] <= 6.25
    assert seen["second delivery"] == {
        "status": "walking",
        "campaign_id": str(new_id),
    }
    # The walk that had the lock was not disturbed by any of them.
    assert result["status"] == "done" and len(result["maps"]) == 3

    # The one that gave way stopped of its own accord, says it is alive, and
    # does its map when it comes again.
    state = json.loads(map_tiles.import_walk_state_path(other_id).read_text())
    assert (state["running"], state["yields"], state["deaths"]) == (False, 1, 0)
    monkeypatch.setattr(map_tiles, "_restore_imported_map_async", real)
    assert (await walker(str(other_id)))["status"] == "done"
    await db.refresh(other_maps["Elsewhere"])
    assert other_maps["Elsewhere"].tiles_status == "ready"
    assert _state_files(media_root) == []


def test_a_waiter_gets_its_turn_between_two_maps_of_a_walk(tmp_path, monkeypatch):
    """A walk lets the lock go after a map and takes it again at once. A
    task that only looked now and then would never find it free, and an
    upload made during a long import would wait for all of it. The gate is
    what gives it a turn: the walk has to pass it for its next map, and the
    waiter is holding it."""
    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    # What is under test is the order, so nothing here goes by the clock:
    # handing memory back after each map is a full collection, which late in
    # a long run of the suite takes long enough to have timed this test out.
    monkeypatch.setattr(map_tiles, "_give_back_memory", lambda: None)
    turns: list[str] = []
    first_map = threading.Event()

    def walk() -> None:
        for n in range(40):
            with map_tiles.one_map_at_a_time(wait=60):
                turns.append(f"map {n}")
                first_map.set()
                time.sleep(0.02)

    def upload() -> None:
        first_map.wait(60)
        try:
            with map_tiles.one_map_at_a_time(wait=60):
                turns.append("upload")
        except map_tiles.MapLockBusy:
            turns.append("never")

    threads = [threading.Thread(target=walk), threading.Thread(target=upload)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    assert not any(t.is_alive() for t in threads)
    assert "upload" in turns and len(turns) == 41
    # Within a few maps, not after the last.
    assert turns.index("upload") <= 5, turns


async def test_a_walk_that_has_given_way_for_hours_fails_what_is_left(
    api, world, db, media_root, queued, walks, walker, short_wait
):
    new_id, maps = await _import_maps(
        api, db, {f"Map {n}": _png((40, 40)) for n in range(2)}
    )
    holder = _hold_the_lock(media_root)
    try:
        busy = await walker(str(new_id))
        assert busy["status"] == "busy"
        path = map_tiles.import_walk_state_path(new_id)
        state = json.loads(path.read_text())
        assert state["yields"] == 1
        state["yields"] = map_tiles.BUSY_MAX_RETRIES
        path.write_text(json.dumps(state))
        # The last asking it is allowed, and then no more.
        assert (await walker(str(new_id)))["status"] == "busy"
        gave_up = await walker(str(new_id))
    finally:
        holder.close()
    assert (gave_up["status"], gave_up["failed"]) == ("gave-up", 2)
    for m in maps.values():
        await db.refresh(m)
        assert m.tiles_status == "failed"
        assert m.tiles_failure_reason == map_tiles.IMPORTED_CHECK_DIED
    assert _state_files(media_root) == []
    assert not any(p.name.startswith("imported") for p in _files_under(media_root))


# ── A walk that was killed ───────────────────────────────────────────────────


async def test_a_walk_killed_on_a_picture_skips_it_and_finishes_the_rest(
    api, world, db, media_root, queued, walks, walker, monkeypatch
):
    """A picture that takes more memory than the worker has kills the
    process, and the task is delivered again. The next delivery does not
    open that picture again (it is found as the dead one left it,
    ``imported.checking``): its map is failed, in words, and the maps after
    it are done."""
    new_id, maps = await _import_maps(
        api, db, {f"Map {n}": _png((40, 40)) for n in range(4)}
    )
    victim = maps["Map 1"]
    real = map_tiles._restore_imported_map_async
    opened: list[str] = []

    async def dies_on_the_second(map_id: str) -> dict:
        opened.append(map_id)
        if map_id == str(victim.id):
            # As far as a delivery gets before it opens the file.
            files_service.imported_map_path(new_id, victim.id).rename(
                files_service.imported_map_checking_path(new_id, victim.id)
            )
            raise Killed()
        return await real(map_id)

    monkeypatch.setattr(map_tiles, "_restore_imported_map_async", dies_on_the_second)
    with pytest.raises(Killed):
        await walker(str(new_id))
    state = json.loads(map_tiles.import_walk_state_path(new_id).read_text())
    assert state["at"] == str(victim.id) and state["running"] is True

    # The redelivery. The victim's picture is never read again.
    opened.clear()
    monkeypatch.setattr(map_tiles, "_restore_imported_map_async", real)
    monkeypatch.setattr(
        files_service,
        "map_picture_size",
        lambda path: pytest.fail("it was opened again")
        if path.name == "imported.checking" and str(victim.id) in str(path)
        else (40, 40),
    )
    result = await walker(str(new_id))
    assert result["status"] == "done"
    assert [r["map_id"] for r in result["maps"]] == [
        str(maps[f"Map {n}"].id) for n in (1, 2, 3)
    ]
    assert [r["status"] for r in result["maps"]] == ["failed", "ready", "ready"]
    for m in maps.values():
        await db.refresh(m)
    assert [maps[f"Map {n}"].tiles_status for n in range(4)] == [
        "ready",
        "failed",
        "ready",
        "ready",
    ]
    assert victim.tiles_failure_reason == map_tiles.IMPORTED_CHECK_DIED
    assert victim.image_path is None
    assert _state_files(media_root) == []
    assert not any(p.name.startswith("imported") for p in _files_under(media_root))


async def test_a_walk_killed_while_cutting_tiles_tries_that_map_once_more_only(
    api, world, db, media_root, queued, walks, walker, monkeypatch
):
    """No file says a map's tiles were being cut when the process died, so
    the walk's own state does: the map is tried a second time (a deploy
    that restarted the worker is no fault of the map's) and not a third."""
    new_id, maps = await _import_maps(
        api, db, {f"Map {n}": _png((40, 40)) for n in range(3)}
    )
    victim = maps["Map 0"]
    real_cut = map_tiles._cut_map_tiles_async
    cuts: list[str] = []

    async def dies_cutting(map_id: str) -> dict:
        cuts.append(map_id)
        if map_id == str(victim.id):
            raise Killed()
        return await real_cut(map_id)

    monkeypatch.setattr(map_tiles, "_cut_map_tiles_async", dies_cutting)
    for delivery in (1, 2):
        with pytest.raises(Killed):
            await walker(str(new_id))
        state = json.loads(map_tiles.import_walk_state_path(new_id).read_text())
        assert (state["at"], state["tries"]) == (str(victim.id), delivery)
    assert cuts == [str(victim.id)] * 2

    result = await walker(str(new_id))
    assert result["status"] == "done"
    assert cuts.count(str(victim.id)) == 2  # not opened a third time
    assert [r["status"] for r in result["maps"]] == ["failed", "ready", "ready"]
    for m in maps.values():
        await db.refresh(m)
    assert victim.tiles_status == "failed"
    assert victim.tiles_failure_reason == "The server couldn't save the map's tiles."
    assert victim.image_path  # its picture passed; a GM can add it again or not
    assert {maps[f"Map {n}"].tiles_status for n in (1, 2)} == {"ready"}
    assert _state_files(media_root) == []


async def test_a_walk_that_keeps_dying_without_finishing_a_map_gives_up(
    api, world, db, media_root, queued, walks, walker, monkeypatch
):
    """Redelivery is bounded. Deaths in a row with no map done between them
    (the walk cannot run at all) end with what is left failed, in words."""
    new_id, maps = await _import_maps(
        api, db, {f"Map {n}": _png((40, 40)) for n in range(3)}
    )

    async def dies(campaign_id, at):
        raise Killed()

    real = map_tiles._maps_waiting
    monkeypatch.setattr(map_tiles, "_maps_waiting", dies)
    for _ in range(map_tiles.WALK_MAX_DEATHS + 1):
        with pytest.raises(Killed):
            await walker(str(new_id))
    monkeypatch.setattr(map_tiles, "_maps_waiting", real)
    monkeypatch.setattr(
        map_tiles,
        "_restore_imported_map_async",
        lambda map_id: pytest.fail("it went on after it should have stopped"),
    )

    result = await walker(str(new_id))
    assert (result["status"], result["failed"]) == ("gave-up", 3)
    for m in maps.values():
        await db.refresh(m)
        assert m.tiles_status == "failed"
        assert m.tiles_failure_reason == map_tiles.IMPORTED_CHECK_DIED
    assert _state_files(media_root) == []
    assert not any(p.name.startswith("imported") for p in _files_under(media_root))


async def test_a_death_is_forgotten_once_a_map_is_done(
    api, world, db, media_root, queued, walks, walker, monkeypatch
):
    """The bound is on deaths in a row. A 200-map import that loses its
    worker now and then over an hour is not failed for it."""
    new_id, maps = await _import_maps(
        api, db, {f"Map {n}": _png((40, 40)) for n in range(2)}
    )
    path = map_tiles.import_walk_state_path(new_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"running": True, "deaths": map_tiles.WALK_MAX_DEATHS - 1})
    )
    monkeypatch.setattr(map_tiles, "WALK_SLICE_SECONDS", 0.0)
    first = await walker(str(new_id))
    assert first["status"] == "more"
    assert json.loads(path.read_text())["deaths"] == 0
    assert (await walker(str(new_id)))["status"] == "done"


async def test_a_second_walk_of_the_same_import_does_nothing(
    api, world, db, media_root, queued, walks, walker, monkeypatch
):
    """A duplicate, or a second delivery while the first is running: the
    walk is one process's at a time, by a lock of its own that is never
    waited for."""
    new_id, maps = await _import_maps(api, db, {"Map 0": _png((40, 40))})
    lock_path = map_tiles.import_walk_state_path(new_id).with_suffix(".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    first = open(lock_path, "w")  # noqa: SIM115
    fcntl.flock(first, fcntl.LOCK_EX)
    monkeypatch.setattr(
        map_tiles,
        "_restore_imported_map_async",
        lambda map_id: pytest.fail("two walks took the same import's maps"),
    )
    try:
        began = time.monotonic()
        result = await walker(str(new_id))
        assert time.monotonic() - began < 1.0
    finally:
        first.close()
    assert result == {"status": "walking", "campaign_id": str(new_id)}
    await db.refresh(maps["Map 0"])
    assert maps["Map 0"].tiles_status == "cutting"
    assert files_service.imported_map_path(new_id, maps["Map 0"].id).is_file()
    # It wrote nothing: the first walk's place is the first walk's to keep.
    assert not map_tiles.import_walk_state_path(new_id).exists()


# ── The hourly sweep and a long walk ─────────────────────────────────────────


async def test_the_sweep_leaves_a_map_alone_while_its_walk_is_alive(
    api, world, db, media_root, queued, walks, walker, same_task_session, short_wait
):
    """Hour nine of an import that is still being worked through. The maps
    were made longer ago than the sweep's cutoff and have no picture, which
    is what a lost map looks like. The walk has said where it is since, so
    they are waiting their turn. When the walk is gone (its task lost) and
    has said nothing since the cutoff, they are failed, in words."""
    new_id, maps = await _import_maps(
        api, db, {f"Map {n}": _png((40, 40)) for n in range(2)}
    )
    long_ago = datetime.now(timezone.utc) - timedelta(hours=9)
    for m in maps.values():
        m.created_at = long_ago
    await db.flush()
    waiting = [files_service.imported_map_path(new_id, m.id) for m in maps.values()]
    for path in waiting:
        os.utime(path, (long_ago.timestamp(), long_ago.timestamp()))

    # A walk that is alive: here, one that has just given way to another map.
    holder = _hold_the_lock(media_root)
    try:
        assert (await walker(str(new_id)))["status"] == "busy"
    finally:
        holder.close()
    state_path = map_tiles.import_walk_state_path(new_id)
    assert map_tiles.import_walk_alive(new_id, long_ago + timedelta(hours=1))

    counts = await cleanup_tasks._unstick_lost_tasks_async()
    assert counts.get("map") == 0
    for m in maps.values():
        await db.refresh(m)
        assert m.tiles_status == "cutting" and m.tiles_failure_reason is None
    assert all(path.is_file() for path in waiting) and state_path.is_file()

    # The walk is gone: nothing has touched its state for nine hours.
    os.utime(state_path, (long_ago.timestamp(), long_ago.timestamp()))
    counts = await cleanup_tasks._unstick_lost_tasks_async()
    assert counts.get("map") == 2
    for m in maps.values():
        await db.refresh(m)
        assert m.tiles_status == "failed"
        assert m.tiles_failure_reason == map_tiles.IMPORTED_CHECK_DIED
    assert not any(path.exists() for path in waiting)
    # And its state goes with it.
    assert _state_files(media_root) == []


async def test_the_sweep_queues_a_walk_again_when_it_has_gone_quiet(
    api, world, db, media_root, queued, walks, walker, same_task_session, short_wait
):
    """A worker killed outright keeps the task it held until the broker's
    visibility timeout, which is days. The walk's state is on disk, so the
    sweep sees one that has said nothing for a quarter of an hour and queues
    it again: the maps left are done, not failed at the eighth hour. A walk
    too many is harmless (it finds the first at work, or nothing to do)."""
    new_id, maps = await _import_maps(api, db, {"Map 0": _png((40, 40))})
    holder = _hold_the_lock(media_root)
    try:
        assert (await walker(str(new_id)))["status"] == "busy"
    finally:
        holder.close()
    state_path = map_tiles.import_walk_state_path(new_id)
    walks.clear()

    # Just now: it is alive, and is let be.
    await cleanup_tasks._unstick_lost_tasks_async()
    assert walks == []

    quiet = time.time() - map_tiles.WALK_STALLED_SECONDS - 60
    os.utime(state_path, (quiet, quiet))
    counts = await cleanup_tasks._unstick_lost_tasks_async()
    assert walks == [str(new_id)] and counts.get("map") == 0
    await db.refresh(maps["Map 0"])
    assert maps["Map 0"].tiles_status == "cutting" and state_path.is_file()

    # And the delivery that follows goes on from where the lost one was.
    assert (await walker(str(new_id)))["status"] == "done"
    await db.refresh(maps["Map 0"])
    assert maps["Map 0"].tiles_status == "ready"


async def test_a_walk_says_it_is_alive_at_every_map(
    api, world, db, media_root, queued, walks, walker, monkeypatch
):
    new_id, maps = await _import_maps(
        api, db, {f"Map {n}": _png((40, 40)) for n in range(3)}
    )
    state_path = map_tiles.import_walk_state_path(new_id)
    real = map_tiles._restore_imported_map_async
    written: list[float] = []

    async def one(map_id: str) -> dict:
        # Made to look old, as it would after a map that took a while: the
        # walk writes it again when the map is done.
        old = time.time() - 3600
        os.utime(state_path, (old, old))
        result = await real(map_id)
        return result

    monkeypatch.setattr(map_tiles, "_restore_imported_map_async", one)
    monkeypatch.setattr(map_tiles, "WALK_SLICE_SECONDS", 0.0)
    for _ in range(2):
        assert (await walker(str(new_id)))["status"] == "more"
        written.append(state_path.stat().st_mtime)
    assert all(time.time() - at < 60 for at in written)
