"""How full the server is, and who is told (#1152)."""

import json
import re
import time
import uuid

import pytest
from sqlalchemy import select

from app.config import settings
from app.models.notification import NOTIFICATION_KINDS, SUBJECT_TYPES, Notification
from app.models.session import AudioProcessingStatus
from app.services import server_load
from app.services.server_load import Reading


class FakeRedis:
    def __init__(self):
        self.hashes: dict[str, dict] = {}
        self.keys: dict[str, str] = {}

    async def hgetall(self, key):
        # Bytes, as the real pool answers.
        return {
            k.encode(): str(v).encode() for k, v in self.hashes.get(key, {}).items()
        }

    async def hset(self, key, field, value):
        self.hashes.setdefault(key, {})[field] = value

    async def hdel(self, key, *fields):
        for field in fields:
            self.hashes.get(key, {}).pop(field, None)

    async def delete(self, key):
        self.hashes.pop(key, None)

    async def scan_iter(self, match):
        for key in list(self.keys):
            if re.fullmatch(match.replace("*", ".*"), key):
                yield key

    async def mget(self, keys):
        return [self.keys[k] for k in keys]


@pytest.fixture
def store(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(server_load.redis_pool, "client", lambda: fake)
    return fake


@pytest.fixture
def at(monkeypatch, store, db):
    """Check with the disk this full, and say what was told."""

    async def check(percent):
        async def readings(_db, *, note=False):
            return [Reading("disk", percent, percent, 100)]

        monkeypatch.setattr(server_load, "readings", readings)
        return await server_load.check(db)

    return check


@pytest.fixture
def alerts(monkeypatch):
    monkeypatch.setattr(settings, "alert_at_percent", 70)


async def test_told_once_at_each_level_and_again_after_it_clears(
    alerts, at, admin_user
):
    assert await at(69) == []
    assert await at(70) == [("disk", 70)]
    assert await at(75) == []
    assert await at(91) == [("disk", 90)]
    assert await at(99) == []
    # Just under a level is not a drop.
    assert await at(85) == []
    assert await at(91) == []
    assert await at(79) == []
    assert await at(91) == [("disk", 90)]
    assert await at(59) == []
    assert await at(70) == [("disk", 70)]


async def test_a_jump_past_both_levels_is_one_notification(alerts, at, admin_user):
    assert await at(95) == [("disk", 90)]
    assert await at(75) == []


async def test_nobody_is_told_unless_it_is_turned_on(at, db, admin_user):
    assert settings.alert_at_percent == 0
    assert await at(100) == []
    assert await db.scalar(select(Notification)) is None


async def test_what_the_administrators_read(
    alerts, at, db, admin_client, admin_user, gm_user
):
    await at(72)
    listed = (await admin_client.get("/api/me/notifications")).json()
    [item] = [i for i in listed["items"] if i["kind"] == "server_filling_up"]
    assert item["what"] == "The server’s disk is over 70% full"
    assert item["href"] == "/admin/health"
    told = set(await db.scalars(select(Notification.user_id)))
    assert admin_user.id in told and gm_user.id not in told


def test_every_part_has_its_own_sentence():
    said = {
        server_load.sentence(server_load.subject_id(r, 70))
        for r in server_load.RESOURCES
    }
    assert len(said) == len(server_load.RESOURCES)
    assert "A recording has waited over 42 minutes to be transcribed" in said
    assert server_load.sentence(uuid.uuid4()) == "The server is filling up"


async def test_the_real_measurements(db, store):
    found = {r.resource: r for r in await server_load.readings(db)}
    # No limit on games, so nothing to be near.
    assert set(found) == {"disk", "memory", "processor", "connections", "waiting"}
    for resource in ("disk", "memory", "connections"):
        assert 0 <= found[resource].percent <= 100, resource
        assert 0 < found[resource].used < found[resource].total, resource
    assert found["waiting"].percent == 0


def test_memory_that_cannot_be_read_is_left_out(tmp_path):
    assert server_load._memory(tmp_path / "none") is None
    (tmp_path / "odd").write_text("MemTotal: many\n")
    assert server_load._memory(tmp_path / "odd") is None


async def test_games_of_the_most_the_bot_may_record(store, monkeypatch):
    monkeypatch.setattr(settings, "max_recordings_at_once", 4)
    store.keys = {
        "qb:recording:1:status": json.dumps({"active": True}),
        "qb:recording:2:status": json.dumps({"active": True}),
        "qb:recording:3:status": json.dumps({"active": False}),
        "qb:recording:4:status": "not json",
        "qb:recording:5:last": json.dumps({"active": True}),
    }
    found = await server_load._games()
    assert (found.used, found.total, found.percent) == (2, 4, 50)


async def test_how_long_a_recording_has_waited(db, store, confirmed_session):
    session = confirmed_session
    session.audio_processing_status = AudioProcessingStatus.processing
    await db.flush()
    session.audio_processing_waiting = True
    await db.flush()

    # The page reads, and writes nothing down.
    await server_load._waiting(db, note=False)
    assert store.hashes == {}
    await server_load._waiting(db, note=True)
    seen = store.hashes[server_load.WAITING_KEY]
    assert set(seen) == {str(session.id)}

    seen[str(session.id)] = time.time() - 30 * 60
    found = await server_load._waiting(db, note=True)
    assert found.percent == 50

    session.audio_processing_waiting = False
    await db.flush()
    assert (await server_load._waiting(db, note=True)).percent == 0
    assert seen == {}


async def test_the_page_is_for_administrators(admin_client, store):
    got = await admin_client.get("/api/admin/server-load")
    assert got.status_code == 200, got.text
    assert got.json()["alert_at_percent"] == 0
    assert "disk" in {r["resource"] for r in got.json()["rows"]}


async def test_the_page_is_not_for_a_gm(gm_client, store):
    assert (await gm_client.get("/api/admin/server-load")).status_code == 403


async def test_pausing_new_accounts_from_admin(admin_client):
    url = "/api/admin/settings/sign-ups"
    assert (await admin_client.get(url)).json() == {"paused": False}
    assert (await admin_client.put(url, json={"paused": True})).status_code == 200
    assert (await admin_client.get(url)).json() == {"paused": True}


async def test_a_gm_cannot_pause_new_accounts(gm_client):
    refused = await gm_client.put("/api/admin/settings/sign-ups", json={"paused": True})
    assert refused.status_code == 403


# ── The migration ─────────────────────────────────────────────────────────────


def _migration(name: str):
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parents[1] / f"alembic/versions/{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migrations_leave_the_lists_the_model_has():
    module = _migration("a1152b2c3d4e_server_filling_up")
    newest = _migration("a1151b2c3d4e_added_to_campaign")
    assert (*module.KINDS_BEFORE, "server_filling_up") == newest.KINDS_BEFORE
    assert (*newest.KINDS_BEFORE, "added_to_campaign") == NOTIFICATION_KINDS
    assert (*module.SUBJECT_TYPES_BEFORE, "server_load") == SUBJECT_TYPES
