"""Fakes for the Foundry socket tests: a Redis with a clock, a socket with queues.

No network. The Redis fake understands the two Lua scripts the service sends by
recognising them (it does not run Lua), and it expires keys by a clock the test
moves, so "the holder crashed and its key timed out" takes no real seconds.
"""

import asyncio
import contextlib
import json
import uuid
from dataclasses import dataclass, field

import pytest
import pytest_asyncio
from starlette.websockets import WebSocketDisconnect

from app.models.campaign import CampaignMember, MemberRole
from app.models.user import User
from app.services import foundry_link
from app.services.foundry_link import FoundrySession, Timings

FAST = Timings(
    first_message=0.3,
    heartbeat=0.04,
    takeover_poll=0.02,
    ping=0.1,
    holder_ttl=30,
    standby_ttl=30,
    touch_interval=0.0,
)


# Heartbeats far apart, for tests that also make HTTP requests on the shared
# database session (two tasks must not use one connection at once).
QUIET = Timings(
    **{**FAST.__dict__, "heartbeat": 60.0, "takeover_poll": 60.0, "ping": 600.0}
)


class ClockedRedis:
    def __init__(self) -> None:
        self.now = 0.0
        self.strings: dict[str, str] = {}
        self.expires: dict[str, float] = {}
        self.sets: dict[str, set[str]] = {}
        self.published: list[tuple[str, str]] = []

    async def publish(self, channel, message):
        self.published.append((channel, message))
        return 0

    def advance(self, seconds: float) -> None:
        self.now += seconds

    def _live(self, key: str) -> bool:
        if key in self.expires and self.expires[key] <= self.now:
            self.strings.pop(key, None)
            self.expires.pop(key, None)
        return key in self.strings

    async def set(self, key, value, nx=False, ex=None):
        if nx and self._live(key):
            return None
        self.strings[key] = value
        if ex is not None:
            self.expires[key] = self.now + ex
        else:
            self.expires.pop(key, None)
        return True

    async def get(self, key):
        return self.strings[key] if self._live(key) else None

    async def getdel(self, key):
        if not self._live(key):
            return None
        self.expires.pop(key, None)
        return self.strings.pop(key)

    async def delete(self, *keys):
        return sum(1 for k in keys if self.strings.pop(k, None) is not None)

    async def expire(self, key, seconds):
        if key in self.strings or key in self.sets:
            self.expires[key] = self.now + seconds
            return True
        return False

    async def sadd(self, key, *members):
        if key in self.expires and self.expires[key] <= self.now:
            self.sets.pop(key, None)
            self.expires.pop(key, None)
        self.sets.setdefault(key, set()).update(members)
        return len(members)

    async def srem(self, key, *members):
        s = self.sets.get(key, set())
        for m in members:
            s.discard(m)
        return len(members)

    async def scard(self, key):
        if key in self.expires and self.expires[key] <= self.now:
            self.sets.pop(key, None)
            self.expires.pop(key, None)
        return len(self.sets.get(key, set()))

    async def eval(self, script, numkeys, *args):
        key, rest = args[0], args[1:]
        if script not in (foundry_link.REFRESH_SCRIPT, foundry_link.RELEASE_SCRIPT):
            raise AssertionError("unknown script")
        value = await self.get(key)
        if value is None or json.loads(value)["conn"] != rest[0]:
            return 0
        if script == foundry_link.REFRESH_SCRIPT:
            self.expires[key] = self.now + int(rest[1])
            return 1
        return await self.delete(key)


class FakeSocket:
    def __init__(self) -> None:
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.sent: list[dict] = []
        self.closed: tuple[int, str | None] | None = None

    async def receive_text(self) -> str:
        if self.closed is not None:
            raise WebSocketDisconnect(self.closed[0])
        item = await self.inbox.get()
        if isinstance(item, Exception):
            raise item
        return item

    async def send_text(self, data: str) -> None:
        if self.closed is not None:
            raise RuntimeError("closed")
        self.sent.append(json.loads(data))

    async def close(self, code: int = 1000, reason: str | None = None) -> None:
        if self.closed is None:
            self.closed = (code, reason)

    # test helpers
    def feed(self, obj) -> None:
        self.inbox.put_nowait(obj if isinstance(obj, str) else json.dumps(obj))

    def hang_up(self) -> None:
        self.inbox.put_nowait(WebSocketDisconnect(1000))

    def types(self) -> list[str]:
        return [m["type"] for m in self.sent]


@dataclass
class Env:
    db: object
    redis: ClockedRedis
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    tasks: list = field(default_factory=list)
    clock_offset: float = 0.0

    @contextlib.asynccontextmanager
    async def factory(self):
        async with self.lock:
            yield self.db

    def now(self):
        from datetime import datetime, timedelta, timezone

        return datetime(2026, 11, 7, 12, 0, tzinfo=timezone.utc) + timedelta(
            seconds=self.clock_offset
        )

    def start(
        self, ws: FakeSocket, timings: Timings = FAST, origin: str | None = None
    ) -> asyncio.Task:
        session = FoundrySession(
            ws,
            session_factory=self.factory,
            redis=self.redis,
            timings=timings,
            now=self.now,
            origin=origin,
        )
        task = asyncio.create_task(session.run())
        task.session = session  # type: ignore[attr-defined]
        self.tasks.append(task)
        return task

    @contextlib.asynccontextmanager
    async def reading(self):
        """Read the shared database session without racing the socket tasks."""
        async with self.lock:
            yield self.db


@pytest_asyncio.fixture
async def env(db):
    e = Env(db=db, redis=ClockedRedis())
    yield e
    for task in e.tasks:
        task.cancel()
    await asyncio.gather(*e.tasks, return_exceptions=True)


@pytest.fixture(autouse=True)
def _foundry_redis(monkeypatch, env):
    monkeypatch.setattr(foundry_link, "redis_client", lambda: env.redis)
    foundry_link.clear_zip_cache()
    yield
    foundry_link.clear_zip_cache()


@pytest_asyncio.fixture
async def other_gm(db, campaign):
    user = User(
        oidc_sub="gm2",
        oidc_issuer="http://test-issuer",
        display_name="Other GM",
        email="gm2@test.example",
        is_admin=False,
    )
    db.add(user)
    await db.flush()
    db.add(CampaignMember(campaign_id=campaign.id, user_id=user.id, role=MemberRole.gm))
    await db.flush()
    return user


async def until(predicate, timeout: float = 10.0):
    """Wait for *predicate()* to be true, polling; fail with a clear message.

    10 s, not 2: a passing wait returns as soon as the predicate holds, so the
    limit only bounds a real failure, and 2 s was too short for the shared CI
    runners under load (test_play's waits failed twice in a week, 2026-12)."""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("condition not reached in time")


def world(world_id="the-amberwake-accord", title="The Amberwake Accord"):
    return {
        "id": world_id,
        "title": title,
        "system_id": "pf2e",
        "system_version": "8.7.0",
        "core_version": "14.369",
    }


def fuser(uid="fu1", name="Ryan", role=4):
    return {"id": uid, "name": name, "role": role}


def pair_msg(code, *, w=None, u=None):
    return {
        "type": "pair",
        "code": code,
        "world": w or world(),
        "user": u or fuser(),
        "module_version": "4.8.0",
    }


def hello_msg(token, *, w=None, u=None):
    return {
        "type": "hello",
        "token": token,
        "world": w or world(),
        "user": u or fuser(),
        "module_version": "4.8.0",
    }


async def pair(env, campaign, gm_user, *, w=None, u=None, timings=FAST):
    """Pair through the real socket path; returns (task, ws, token)."""
    code, _ = await foundry_link.create_pairing_code(env.redis, campaign.id, gm_user.id)
    ws = FakeSocket()
    task = env.start(ws, timings)
    ws.feed(pair_msg(code, w=w, u=u))
    await until(lambda: "paired" in ws.types())
    token = next(m for m in ws.sent if m["type"] == "paired")["token"]
    return task, ws, token


async def hello(env, token, *, w=None, u=None, timings=FAST):
    ws = FakeSocket()
    task = env.start(ws, timings)
    ws.feed(hello_msg(token, w=w, u=u))
    return task, ws


@pytest_asyncio.fixture
async def pf2e_campaign(db, campaign, game_systems):
    """The campaign plays Pathfinder 2e (the only system with an adapter)."""
    from app.services import game_system_service

    campaign.game_system_id = game_system_service.PF2E_SYSTEM_ID
    await db.flush()
    return campaign


async def make_world(db, campaign, gm_user, *, system_id="pf2e", world_id="w1"):
    """A paired world row, with no socket."""
    from app.models.foundry import FoundryWorld

    row = FoundryWorld(
        campaign_id=campaign.id,
        world_id=world_id,
        world_title="The Amberwake Accord",
        system_id=system_id,
        system_version="8.7.0",
        core_version="14.369",
        module_version="4.8.0",
        paired_by_user_id=gm_user.id,
    )
    db.add(row)
    await db.flush()
    return row


def new_id() -> str:
    return uuid.uuid4().hex
