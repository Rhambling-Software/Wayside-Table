"""Redis calls time out instead of hanging a request (#841).

A paused or unreachable Redis used to leave the request that touched it waiting
forever: the async clients had no socket timeouts. The suite has no real Redis,
so these tests check the two halves separately: that every client carries the
timeouts, and that a ``redis.exceptions.TimeoutError`` takes the path a Redis
outage already took at the sites that matter. They also cover ``notify()``
giving up on a dead broker instead of paying one timeout per recipient.
"""

import uuid
from unittest.mock import MagicMock, patch

import pytest
from httpx import AsyncClient
from kombu.exceptions import EncodeError, OperationalError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import redis_pool
from app.models.notification import Notification, NotificationKind
from app.models.user import User
from app.services import bot_pubsub, lore_service, notification_service

# ── Every client carries the timeouts ─────────────────────────────────────────


def test_the_shared_pool_has_connect_and_read_timeouts():
    kwargs = redis_pool.pool().connection_kwargs
    assert kwargs["socket_connect_timeout"] == 2.0
    assert kwargs["socket_timeout"] == 10.0


def test_the_adhoc_factory_has_connect_and_read_timeouts():
    kwargs = redis_pool.adhoc_client().connection_pool.connection_kwargs
    assert kwargs["socket_connect_timeout"] == 2.0
    assert kwargs["socket_timeout"] == 10.0


def test_the_sync_pool_has_connect_and_read_timeouts():
    kwargs = bot_pubsub._sync_pool.connection_kwargs
    assert kwargs["socket_connect_timeout"] == 2.0
    assert kwargs["socket_timeout"] == 10.0


def test_the_blocking_client_has_a_connect_timeout_but_no_read_timeout():
    """pub/sub waits for data; a read timeout would break it on every quiet gap."""
    kwargs = redis_pool.blocking_client().connection_pool.connection_kwargs
    assert kwargs["socket_connect_timeout"] == 2.0
    assert kwargs["socket_timeout"] is None


def test_the_recording_status_stream_uses_the_blocking_client():
    import inspect

    source = inspect.getsource(bot_pubsub.subscribe_recording_status)
    assert "redis_pool.blocking_client()" in source


def test_no_app_module_builds_a_client_without_the_timeouts():
    """A new ``from_url(settings.redis_url, …)`` is how a site forgets them."""
    from pathlib import Path

    app_dir = Path(redis_pool.__file__).parent
    offenders = [
        str(path.relative_to(app_dir))
        for path in app_dir.rglob("*.py")
        if path != Path(redis_pool.__file__)
        and "from_url(settings.redis_url" in path.read_text(encoding="utf-8")
        and "TIMEOUT_KWARGS" not in path.read_text(encoding="utf-8")
    ]
    assert offenders == []


# ── A timeout behaves like an outage ──────────────────────────────────────────


class _TimingOutRedis:
    """An async client whose every command times out, as a paused Redis does."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def __getattr__(self, name):
        async def timeout(*args, **kwargs):
            raise RedisTimeoutError("Timeout reading from socket")

        return timeout


async def test_ready_reports_a_timed_out_redis_as_unavailable(anon_client: AsyncClient):
    with patch.object(redis_pool, "adhoc_client", return_value=_TimingOutRedis()):
        resp = await anon_client.get("/ready")

    assert resp.status_code == 503
    assert resp.json()["errors"] == {"redis": "unreachable"}


async def test_a_timed_out_redis_leaves_the_relationship_focus_empty():
    """Same path as an outage: the pass runs unfocused rather than not at all."""
    with patch.object(redis_pool, "adhoc_client", return_value=_TimingOutRedis()):
        assert await lore_service.collect_relationship_focus(uuid.uuid4()) == set()


async def test_a_timed_out_redis_does_not_fail_scheduling_a_proposal_pass():
    with patch.object(redis_pool, "adhoc_client", return_value=_TimingOutRedis()):
        await lore_service.schedule_relationship_proposals(uuid.uuid4(), uuid.uuid4())


# ── notify() stops at a dead broker ───────────────────────────────────────────


async def _users(db: AsyncSession, count: int) -> list[User]:
    users = [
        User(
            oidc_sub=f"timeout-{uuid.uuid4()}",
            oidc_issuer="http://test-issuer",
            display_name=f"Recipient {i}",
            email=f"recipient{i}-{uuid.uuid4().hex[:6]}@test.example",
            is_admin=False,
        )
        for i in range(count)
    ]
    db.add_all(users)
    await db.flush()
    return users


async def _notify(db: AsyncSession, users: list[User], subject_id: uuid.UUID):
    return await notification_service.notify(
        db,
        kind=NotificationKind.session_confirmed,
        subject_type="session",
        subject_id=subject_id,
        recipients=users,
    )


async def test_a_dead_broker_costs_one_publish_attempt_not_one_per_recipient(
    db: AsyncSession, monkeypatch, caplog
):
    from app.tasks.notifications import deliver_notification

    delay = MagicMock(side_effect=OperationalError("Connection refused"))
    monkeypatch.setattr(deliver_notification, "delay", delay)
    users = await _users(db, 4)
    subject = uuid.uuid4()

    with caplog.at_level("WARNING"):
        rows = await _notify(db, users, subject)

    assert delay.call_count == 1
    assert len(rows) == 4
    stored = await db.scalars(
        select(Notification.user_id).where(Notification.subject_id == subject)
    )
    assert set(stored.all()) == {u.id for u in users}
    assert any("remaining 3 notification" in r.getMessage() for r in caplog.records)


async def test_a_redis_timeout_from_the_broker_also_stops_the_batch(
    db: AsyncSession, monkeypatch
):
    from app.tasks.notifications import deliver_notification

    delay = MagicMock(side_effect=RedisTimeoutError("Timeout reading from socket"))
    monkeypatch.setattr(deliver_notification, "delay", delay)

    rows = await _notify(db, await _users(db, 3), uuid.uuid4())

    assert delay.call_count == 1
    assert len(rows) == 3


async def test_one_bad_payload_does_not_stop_the_other_recipients(
    db: AsyncSession, monkeypatch
):
    from app.tasks.notifications import deliver_notification

    users = await _users(db, 3)
    published: list[str] = []
    calls = {"n": 0}

    def delay(notification_id):
        calls["n"] += 1
        if calls["n"] == 1:
            raise EncodeError("cannot serialise this one")
        published.append(notification_id)

    monkeypatch.setattr(deliver_notification, "delay", delay)

    rows = await _notify(db, users, uuid.uuid4())

    assert calls["n"] == 3
    assert len(published) == 2
    assert len(rows) == 3


async def test_a_healthy_broker_queues_every_recipient(db: AsyncSession, monkeypatch):
    from app.tasks.notifications import deliver_notification

    delay = MagicMock()
    monkeypatch.setattr(deliver_notification, "delay", delay)

    rows = await _notify(db, await _users(db, 3), uuid.uuid4())

    assert delay.call_count == 3
    assert {c.args[0] for c in delay.call_args_list} == {str(r.id) for r in rows}


@pytest.mark.parametrize(
    "exc, unreachable",
    [
        (OperationalError("x"), True),
        (RedisTimeoutError("x"), True),
        (ConnectionRefusedError("x"), True),
        (TimeoutError("x"), True),
        (EncodeError("x"), False),
        (RuntimeError("x"), False),
        (ValueError("x"), False),
    ],
)
def test_which_failures_count_as_the_broker_being_down(exc, unreachable):
    assert notification_service._broker_unreachable(exc) is unreachable
