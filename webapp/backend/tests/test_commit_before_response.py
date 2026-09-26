"""A route's write is committed before its response leaves (#851).

``get_db`` commits in its teardown, after the ``yield``. FastAPI runs a
yield-dependency's teardown at one of two points, chosen by the dependency's
``scope``:

- ``"request"`` — the default for a generator — tears down **after the
  response has been sent**. A route that leaves its commit to ``get_db`` then
  answers 200 before its write is durable: the client's next request can miss
  the write (lane 6's vote grid pressed a cell twice, 100 ms apart, and the
  second press found no vote), and a commit that fails is logged after the
  client has already been told it succeeded.
- ``"function"`` tears down when the path operation (and its response
  serialisation) returns, **before** the response is sent.

So every ``Depends(get_db)`` in the app is ``scope="function"``. They must all
agree, too: FastAPI's dependency cache is keyed on the scope, so one
``Depends(get_db)`` left at the default beside a function-scoped one would give
a request two sessions on two connections.

The per-test ``db`` fixture cannot see any of this: it overrides ``get_db``,
its ``commit`` is a ``flush``, and httpx's ``ASGITransport`` returns only once
the whole app has finished — teardown included. The tests here therefore run
the real ``get_db`` on a real connection and look at the database from a
second, independent connection at the moment the response's last byte is
handed to the server.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import Depends, FastAPI
from fastapi.routing import APIRoute, APIWebSocketRoute
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import database
from app.auth.dependencies import get_current_user
from app.database import get_db
from app.main import app
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.models.vote import Availability, Vote

# ── Seeing what the client sees ───────────────────────────────────────────────


class _Probe:
    """ASGI wrapper that runs ``check`` as the response's last byte is handed
    to the server — the moment the client has its answer."""

    def __init__(self, inner, check):
        self.inner = inner
        self.check = check
        self.status: int | None = None
        self.seen = None
        self.body = b""

    async def __call__(self, scope, receive, send):
        async def probe_send(message):
            if message["type"] == "http.response.start":
                self.status = message["status"]
            if message["type"] == "http.response.body":
                self.body += message.get("body", b"")
                if not message.get("more_body"):
                    self.seen = await self.check()
            await send(message)

        await self.inner(scope, receive, probe_send)


async def _send(probe, method: str, url: str, **kwargs):
    async with AsyncClient(
        transport=ASGITransport(app=probe, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        return await client.request(method, url, **kwargs)


# ── The mechanism, pinned against the installed FastAPI ───────────────────────


async def _order_of_events(scope: str | None) -> list[str]:
    """Run one request through a bare app and say what happened in what order."""
    events: list[str] = []

    async def dep():
        yield None
        events.append("teardown")

    mini = FastAPI()

    @mini.get("/")
    async def route(_=Depends(dep, scope=scope)):
        return {"ok": True}

    async def response_sent():
        events.append("response sent")

    await _send(_Probe(mini, response_sent), "GET", "/")
    return events


async def test_a_function_scoped_dependency_closes_before_the_response():
    """The FastAPI behaviour the fix relies on. If an upgrade changes it, this
    fails before production finds out."""
    assert await _order_of_events("function") == ["teardown", "response sent"]


async def test_a_default_scoped_generator_closes_after_the_response():
    """…and the behaviour #851 was: the default closes after the response."""
    assert await _order_of_events(None) == ["response sent", "teardown"]


# ── Structural: every request session is function-scoped ──────────────────────


def _api_routes(routes):
    """Every path operation, including those inside included routers.

    FastAPI 0.141 keeps an included router as one entry wrapping the original
    ``APIRouter`` (``original_router``) rather than copying its routes into
    ``app.routes``. Duck-typed on purpose; if that changes, the ``found``
    sanity check below fails rather than the test passing on nothing.
    """
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            yield from _api_routes(inner.routes)
        elif isinstance(route, APIRoute | APIWebSocketRoute):
            yield route


def _get_db_dependants(dependant, path=()):
    for sub in dependant.dependencies:
        here = (*path, getattr(sub.call, "__name__", repr(sub.call)))
        if sub.call is get_db:
            yield here, sub
        yield from _get_db_dependants(sub, here)


def test_every_request_session_commits_before_the_response():
    """Every ``Depends(get_db)`` reachable from any route is function-scoped.

    Fails for any route (or any dependency a route uses, however deep) that
    writes ``Depends(get_db)`` without ``scope="function"``.
    """
    found = 0
    wrong: list[str] = []
    for route in _api_routes(app.routes):
        for chain, dep in _get_db_dependants(route.dependant):
            found += 1
            if dep.scope != "function":
                where = f"{route.endpoint.__module__}.{route.endpoint.__name__}"
                wrong.append(f"{where} via {' -> '.join(chain)}")
    # Sanity: the walk is actually finding the sessions (there are hundreds).
    assert found > 300, found
    assert not wrong, (
        f"{len(wrong)} get_db dependencies tear down after the response; use "
        'Depends(get_db, scope="function"):\n  ' + "\n  ".join(sorted(wrong)[:20])
    )


# ── Behavioural: the real get_db, a real commit, a second connection ─────────

_SLOW_COMMIT_SECONDS = 0.3


class _SlowCommitSession(AsyncSession):
    """A database under load: every commit takes a while to land.

    Without the delay the outcome would be a race between the teardown's
    COMMIT and the probe's SELECT; with it, a commit that runs after the
    response reliably has not landed by the time the probe looks.
    """

    async def commit(self) -> None:
        await asyncio.sleep(_SLOW_COMMIT_SECONDS)
        await super().commit()


class _FailingCommitSession(AsyncSession):
    async def commit(self) -> None:
        raise RuntimeError("commit refused (#851 test)")


@pytest.fixture
async def committed_poll(engine):
    """A member, a vote-mode poll and a slot — really committed, then removed."""
    suffix = uuid.uuid4().hex[:10]
    async with AsyncSession(engine, expire_on_commit=False) as setup:
        user = User(
            oidc_sub=f"commit-851-{suffix}",
            oidc_issuer="commit-851",
            display_name="Commit Order Player",
        )
        setup.add(user)
        await setup.flush()
        campaign = Campaign(name=f"Commit Order {suffix}", owner_id=user.id)
        setup.add(campaign)
        await setup.flush()
        setup.add(
            CampaignMember(campaign_id=campaign.id, user_id=user.id, role=MemberRole.gm)
        )
        session = Session(
            campaign_id=campaign.id,
            title="Commit Order Poll",
            scheduling_mode=SchedulingMode.vote,
            status=SessionStatus.proposed,
            created_by=user.id,
        )
        setup.add(session)
        await setup.flush()
        slot = TimeSlot(
            session_id=session.id,
            proposed_time=datetime.now(timezone.utc) + timedelta(days=7),
        )
        setup.add(slot)
        await setup.commit()

    saved = dict(app.dependency_overrides)
    app.dependency_overrides.clear()

    async def _user():
        return user

    app.dependency_overrides[get_current_user] = _user
    try:
        yield user, session, slot
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(saved)
        async with AsyncSession(engine) as cleanup:
            await cleanup.execute(delete(Vote).where(Vote.user_id == user.id))
            await cleanup.execute(delete(TimeSlot).where(TimeSlot.id == slot.id))
            await cleanup.execute(delete(Session).where(Session.id == session.id))
            await cleanup.execute(
                delete(CampaignMember).where(CampaignMember.campaign_id == campaign.id)
            )
            await cleanup.execute(delete(Campaign).where(Campaign.id == campaign.id))
            await cleanup.execute(delete(User).where(User.id == user.id))
            await cleanup.commit()


def _use_sessions(monkeypatch, engine, cls) -> None:
    """Point the real ``get_db`` at the test database, with ``cls`` sessions."""
    monkeypatch.setattr(
        database,
        "AsyncSessionLocal",
        async_sessionmaker(engine, class_=cls, expire_on_commit=False),
    )


async def _vote_of(engine, slot_id, user_id):
    async with AsyncSession(engine) as reader:
        return await reader.scalar(
            select(Vote.availability).where(
                Vote.time_slot_id == slot_id, Vote.user_id == user_id
            )
        )


async def test_a_vote_is_committed_by_the_time_the_voter_has_the_answer(
    engine, committed_poll, monkeypatch
):
    """The press lane 6's J2 made: the answer came back before the vote was
    saved, so the next press found no vote (#851)."""
    user, session, slot = committed_poll
    _use_sessions(monkeypatch, engine, _SlowCommitSession)
    probe = _Probe(app, lambda: _vote_of(engine, slot.id, user.id))

    await _send(
        probe,
        "PUT",
        f"/api/sessions/{session.id}/timeslots/{slot.id}/vote",
        json={"availability": "maybe"},
    )

    assert probe.status == 200, probe.body
    assert probe.seen == Availability.maybe


async def test_a_removed_vote_is_gone_by_the_time_the_voter_has_the_answer(
    engine, committed_poll, monkeypatch
):
    """``remove_vote`` has no commit of its own: this is ``get_db``'s alone."""
    user, session, slot = committed_poll
    async with AsyncSession(engine) as setup:
        setup.add(
            Vote(time_slot_id=slot.id, user_id=user.id, availability=Availability.yes)
        )
        await setup.commit()
    _use_sessions(monkeypatch, engine, _SlowCommitSession)
    probe = _Probe(app, lambda: _vote_of(engine, slot.id, user.id))

    await _send(probe, "DELETE", f"/api/sessions/{session.id}/timeslots/{slot.id}/vote")

    assert probe.status == 204, probe.body
    assert probe.seen is None


async def test_a_commit_that_fails_is_a_500_not_a_silent_success(
    engine, committed_poll, monkeypatch
):
    """The other half of #851: a commit that failed after the 204 went out
    was lost with the client told it worked. Now the client is told."""
    user, session, slot = committed_poll
    async with AsyncSession(engine) as setup:
        setup.add(
            Vote(time_slot_id=slot.id, user_id=user.id, availability=Availability.yes)
        )
        await setup.commit()
    _use_sessions(monkeypatch, engine, _FailingCommitSession)
    probe = _Probe(app, lambda: _vote_of(engine, slot.id, user.id))

    await _send(probe, "DELETE", f"/api/sessions/{session.id}/timeslots/{slot.id}/vote")

    assert probe.status == 500
    assert probe.body == b'{"detail":"Internal server error"}'
    # Rolled back: the vote the client was told failed to go is still there.
    assert probe.seen == Availability.yes
