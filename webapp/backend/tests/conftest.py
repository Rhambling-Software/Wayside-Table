"""pytest configuration and shared fixtures for the Wayside Table backend test suite.

Database strategy
-----------------
A real PostgreSQL database is used (asyncpg cannot target SQLite).  The URL
defaults to ``postgresql+asyncpg://questboard:questboard@localhost:5432/questboard_test``
and can be overridden via the ``TEST_DATABASE_URL`` environment variable.

Tables are created once per session via ``Base.metadata.create_all()`` and
dropped on teardown.  Each individual test receives an ``AsyncSession`` whose
underlying connection has an open transaction; ``session.commit`` is replaced
by ``session.flush`` so that data is visible within the test but never actually
committed to the database.  The connection is rolled back after every test.

Auth strategy
-------------
- ``get_current_user`` is overridden per client fixture to return a specific
  ``User`` ORM object directly — no cookies or Redis involved.
- ``require_bot_auth`` is overridden to a no-op in the ``bot_client`` fixture.
- ``get_db`` is always overridden to yield the per-test transactional session.

External services (Celery, Redis, outbound httpx) are mocked per test using
``unittest.mock.patch``.
"""

import os
from urllib.parse import urlparse

# ── Environment vars must be set before any app module is imported ─────────────
os.environ.setdefault("SECRET_KEY", "test-secret-key-at-least-32-chars!!")

DEFAULT_TEST_DATABASE_URL = (
    "postgresql+asyncpg://questboard:questboard@localhost:5432/questboard_test"
)


def _database_name(url: str) -> str:
    parsed = urlparse(url.replace("+asyncpg", ""))
    return parsed.path.lstrip("/")


if os.environ.get("TEST_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
elif not os.environ.get("DATABASE_URL"):
    os.environ["DATABASE_URL"] = DEFAULT_TEST_DATABASE_URL
elif not _database_name(os.environ["DATABASE_URL"]).endswith("_test"):
    raise RuntimeError(
        "Refusing to run tests against a non-test DATABASE_URL. "
        "Set TEST_DATABASE_URL to an isolated database whose name ends with '_test'."
    )
os.environ["DATABASE_MIGRATE_URL"] = os.environ["DATABASE_URL"]
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault(
    "OIDC_DISCOVERY_URL", "http://localhost/oidc/.well-known/openid-configuration"
)
os.environ.setdefault("OIDC_CLIENT_ID", "test-client-id")
os.environ.setdefault("OIDC_CLIENT_SECRET", "test-client-secret")
os.environ.setdefault("OIDC_REDIRECT_URI", "http://localhost:8000/auth/callback")
os.environ.setdefault("AUDIO_TEMP_DIR", "/tmp/questboard-audio-test")
os.environ.setdefault("MEDIA_ROOT", "/tmp/questboard-media-test")
os.environ.setdefault("BACKUP_ROOT", "/tmp/questboard-backups-test")
os.environ["ALLOW_PRIVATE_SERVICE_URLS"] = "false"

# Point Celery at kombu's in-memory transport for the whole suite.
#
# There is no broker in the test environment, so every unmocked `.delay()` used
# to attempt a real Redis connection and burn the publish timeout before
# failing. That was tolerable while enqueues were rare, but service-layer code
# now fires them on ordinary writes (a lore entry becoming canon queues its
# summary, #285), so hundreds of tests were paying for it — the suite went from
# ~16 minutes to ~60. `memory://` accepts the publish instantly and never
# touches the network.
#
# This does NOT execute the task (that would be `task_always_eager`); it only
# makes publishing free. Tests that assert on enqueues still patch the task and
# check `.delay`, exactly as before.
os.environ["CELERY_BROKER_URL"] = "memory://"
os.environ["CELERY_RESULT_BACKEND"] = "cache+memory://"

import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

# Clear the settings LRU cache so our env vars are picked up
from app.config import get_settings

get_settings.cache_clear()

import app.models  # registers all ORM models with Base before create_all
from app.database import Base, get_db
from app.main import app
from app.auth.dependencies import get_current_user, require_bot_auth
from app.models.app_setting import AppSetting
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.services.image_service import get_entry_image_path

# ── Constants ──────────────────────────────────────────────────────────────────

TEST_DATABASE_URL = os.environ["DATABASE_URL"]
TEST_BOT_KEY = "test-bot-api-key-hex32chars0000"


# ── Command-line options ───────────────────────────────────────────────────────


def shard_of(nodeid: str, total: int) -> int:
    """The shard (1 to *total*) a test belongs to: by its file, so a file's
    tests (and the module-scoped fixtures they share) stay in one shard, and
    stably, so a test does not move between shards from run to run."""
    import zlib

    path = nodeid.split("::", 1)[0]
    return zlib.crc32(path.encode()) % total + 1


def pytest_collection_modifyitems(config, items):
    """CI runs the suite in shards (#1454): ``QB_SHARD_TOTAL`` jobs, this one
    ``QB_SHARD_INDEX`` (1-based). Unset, or 1, runs everything, as locally."""
    total = int(os.environ.get("QB_SHARD_TOTAL", "1") or "1")
    if total <= 1:
        return
    index = int(os.environ["QB_SHARD_INDEX"])
    if not 1 <= index <= total:
        raise pytest.UsageError(f"QB_SHARD_INDEX must be 1 to {total}, not {index}")
    keep = [it for it in items if shard_of(it.nodeid, total) == index]
    drop = [it for it in items if shard_of(it.nodeid, total) != index]
    if drop:
        config.hook.pytest_deselected(items=drop)
    items[:] = keep


def pytest_addoption(parser):
    """Declare ``--live`` for the provider conformance suite (#359).

    It belongs to ``tests/conformance``, but it has to be declared here: pytest
    reads ``pytest_addoption`` only from the conftests it loads during startup,
    and a plain ``pytest`` run (``testpaths = tests``) never loads a conftest
    from a subdirectory early enough. Declared here, ``--live`` parses whether
    the run names the conformance directory or not.

    Off by default, so CI — which passes no such flag — never touches a real
    provider. ``tests/conformance/conftest.py`` refuses the flag outright when
    ``CI`` is set, in case someone adds it to a workflow.
    """
    parser.addoption(
        "--live",
        action="store_true",
        default=False,
        help=(
            "Run the provider conformance suite against the live providers "
            "configured in QB_CONFORMANCE_* environment variables. Never in CI."
        ),
    )


# ── Rate limiter reset ─────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def reset_rate_limiter():
    """Reset the in-memory rate limit counters before every test so tests do
    not bleed rate-limit state into each other."""
    from app.limiter import limiter

    limiter.reset()


@pytest.fixture(autouse=True)
def reset_asr_capability_cache():
    """Forget every probed ASR endpoint between tests (#352).

    ``LocalWhisperProvider`` caches what ``/health`` said about an endpoint for
    ten minutes, process-wide, because a session's VAD spans would otherwise
    re-probe hundreds of times. In a suite that is a cross-test channel: a test
    that scripts a v1 server would decide what a later test's v2 server is
    believed to be, and the two would pass or fail depending on collection
    order. Cleared before *and* after, so a test that probes on the way out
    (a task finishing) does not leave an answer behind either.
    """
    from app.providers.asr import reset_capability_cache

    reset_capability_cache()
    yield
    reset_capability_cache()


@pytest.fixture(autouse=True)
def worker_metrics(monkeypatch):
    """The worker's metrics hash, in memory and empty for each test (#1603).

    Yields it, so a test can say what the worker has counted or look at it.
    """
    from app import metrics

    counted: dict[str, float] = {}

    class _Store:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def hincrby(self, _key, field, amount):
            counted[field] = counted.get(field, 0) + amount

        def hset(self, _key, field, value):
            counted[field] = value

        def hgetall(self, _key):
            return {field: str(value) for field, value in counted.items()}

    monkeypatch.setattr(metrics, "_worker_store", _Store)
    return counted


@pytest.fixture(autouse=True)
def stub_asr_health_probe(request, monkeypatch):
    """Answer the local-Whisper ``/health`` probe without touching the network (#937).

    ``LocalWhisperProvider.submit()`` probes ``/health`` first. Against the fake
    hosts tests use, that was a failing DNS lookup plus a 5 s timeout before the
    probe's broad ``except`` fell back to the v1 declaration, so every
    recording-pipeline test paid ~8 s for an answer it always got. The stub
    returns exactly what the real probe returns on failure. Tests that exercise
    the probe itself carry ``@pytest.mark.real_asr_probe`` and mock the HTTP
    themselves.
    """
    if request.node.get_closest_marker("real_asr_probe"):
        return
    from app.providers import asr as asr_module

    async def _probe_unreachable(endpoint_url, *, api_key="", force=False, **_kwargs):
        return asr_module._local_whisper_capabilities(None)

    monkeypatch.setattr(
        asr_module, "probe_local_whisper_capabilities", _probe_unreachable
    )
    import app.providers as providers_pkg

    monkeypatch.setattr(
        providers_pkg, "probe_local_whisper_capabilities", _probe_unreachable
    )


@pytest.fixture(autouse=True)
def _no_workers_to_ask(monkeypatch):
    """No test has a broker, and asking one that isn't there takes seconds
    (#1877). ``None`` is what the app gets when it can't ask."""
    from app.services import workers

    monkeypatch.setattr(workers, "_ask", lambda wait: None)


def _is_ip_literal(name: str) -> bool:
    import ipaddress

    try:
        ipaddress.ip_address(name.strip("[]").split("%", 1)[0])
    except ValueError:
        return False
    return True


@pytest.fixture(autouse=True)
def network_guard(request, monkeypatch):
    """Fail any test that resolves a hostname it has not mocked (#937).

    Code under test that reaches for the network usually swallows the failure
    (the ASR probe's broad ``except`` is the classic), so a test can pass while
    silently paying a DNS lookup and a timeout. Resolving anything but loopback
    and the test database now raises ``gaierror`` at once, as a real DNS failure
    would, and the test fails at teardown naming the host even if the code
    under test hid the error. Mock the call, or mark the test
    ``@pytest.mark.allow_network`` if it needs a genuinely local server.
    """
    import socket

    if request.node.get_closest_marker("allow_network"):
        yield
        return

    from sqlalchemy.engine import make_url

    allowed = {"localhost", "127.0.0.1", "::1"}
    db_host = make_url(TEST_DATABASE_URL).host
    if db_host:
        allowed.add(db_host)
    blocked: list[str] = []
    real_getaddrinfo = socket.getaddrinfo

    def _guarded_getaddrinfo(host, *args, **kwargs):
        if isinstance(host, bytes):
            name = host.decode("ascii", "ignore")
        else:
            name = host
        if not name or name in allowed or _is_ip_literal(name):
            # An IP literal never touches DNS, so there is nothing to block.
            return real_getaddrinfo(host, *args, **kwargs)
        blocked.append(str(name))
        raise socket.gaierror(socket.EAI_NONAME, "blocked by test network guard")

    monkeypatch.setattr(socket, "getaddrinfo", _guarded_getaddrinfo)
    yield
    monkeypatch.setattr(socket, "getaddrinfo", real_getaddrinfo)
    if blocked:
        hosts = sorted(set(blocked))
        pytest.fail(
            f"Unmocked network access: tried to resolve {hosts}. Mock the call, "
            "or mark the test @pytest.mark.allow_network if it needs a "
            "genuinely local server."
        )


@pytest.fixture(autouse=True)
def reset_llm_context_ratio_cache():
    """Forget every calibrated LLM endpoint between tests (#613, #614).

    Same cross-test-channel risk as ``reset_asr_capability_cache`` above, and
    the same fix: ``llm_service._context_ratio_cache`` is process-wide and
    keyed by endpoint URL, so a test that scripts one endpoint's context-window
    rejection must not leave a ratio behind for the next test that happens to
    reuse the same URL (``_LLAMACPP_URL`` and friends are reused across many
    files).
    """
    from app.services.llm_service import reset_context_ratio_cache

    reset_context_ratio_cache()
    yield
    reset_context_ratio_cache()


@pytest.fixture(autouse=True)
def reset_site_numbers_cache():
    """Forget the front door's cached numbers between tests (#728).

    Same cross-test-channel risk as the caches above: ``public.py`` caches the
    three counted numbers for 60 seconds, process-wide, so a test that seeds a
    specific set of campaigns/sessions must not inherit another test's answer.
    """
    from app.routers.public import reset_site_numbers_cache

    reset_site_numbers_cache()
    yield
    reset_site_numbers_cache()


@pytest.fixture(autouse=True)
def quiet_bot_features(monkeypatch):
    """No test asks a real bot what it can do (#736).

    ``bot_features`` caches the bot's ``/identity`` answer process-wide, the
    same cross-test channel as the caches above, and asking means an HTTP call
    to whatever bot URL a test configured. Every test starts with an empty
    cache and a bot that does not answer; a test about DMs says what the bot
    can do with the ``bot_can_dm`` fixture in ``test_notifications_out``.
    """
    from app.services import bot_features

    async def _no_answer(*_args, **_kwargs):
        return None

    bot_features.reset_cache()
    monkeypatch.setattr(bot_features, "_fetch", _no_answer)
    yield
    bot_features.reset_cache()


@pytest.fixture(autouse=True)
def reset_admin_overview_bot_status_cache():
    """Forget ``GET /admin/overview``'s cached bot status between tests (lane 9 A).

    Same reason as the front-door numbers cache above: it is process-wide and
    keyed on nothing test-specific, so one test's mocked bot response must not
    leak into the next test's assertions for 60 seconds of wall-clock time.
    """
    from app.services.admin_overview_service import reset_bot_status_cache

    reset_bot_status_cache()
    yield
    reset_bot_status_cache()


# ── Session-scoped engine + schema ────────────────────────────────────────────


async def _reset_schema(conn) -> None:
    """Empty the test database, whatever is actually in it.

    ``Base.metadata.drop_all`` can only drop what the ORM knows about, and it
    orders the drops from the foreign keys declared in the metadata. That is not
    the same set as the objects in the database, and the gap is not theoretical:
    the CI migration job runs ``alembic upgrade head`` before pytest, so the
    schema pytest finds is the *migrated* one.

    #330 is exactly that gap. It keeps the five ``campaign_members.character_*``
    columns in the database — expand-only, so a downgrade risks no data — while
    replacing them in the ORM with read-only properties over the active
    ``CampaignCharacter``. The physical
    ``fk_campaign_members_character_lore_entry_id_lore_entries`` constraint
    therefore still exists while the metadata edge that described it does not,
    so ``drop_all`` emitted ``DROP TABLE lore_entries`` before dropping
    ``campaign_members`` and Postgres refused.

    Dropping the schema outright sidesteps the whole class. It also takes stale
    enum types with it, which ``drop_all`` likewise leaves behind. The pattern
    that caused this — retain the columns now, drop them in a later contract
    migration — is deliberate and will recur, so the reset should not depend on
    the ORM agreeing with the database.
    """
    await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
    await conn.execute(text("CREATE SCHEMA public"))


@pytest_asyncio.fixture(scope="session")
async def engine():
    """Create all tables once for the test session; drop them on teardown.

    NullPool disables connection pooling so every engine.connect() gets a
    fresh asyncpg connection — this prevents stale transaction state from
    leaking between tests when they share the same event loop.
    """
    _engine = create_async_engine(TEST_DATABASE_URL, echo=False, poolclass=NullPool)
    async with _engine.begin() as conn:
        await _reset_schema(conn)
        await conn.run_sync(Base.metadata.create_all)
    yield _engine
    async with _engine.begin() as conn:
        await _reset_schema(conn)
    await _engine.dispose()


# ── Per-test transactional session ────────────────────────────────────────────


@pytest_asyncio.fixture
async def db(engine):
    """Yield an AsyncSession within a rolled-back connection transaction.

    ``session.commit`` is replaced with ``session.flush`` so that the code
    under test can call ``await db.commit()`` without actually committing —
    all changes are visible within the transaction but are rolled back when
    the fixture tears down.

    We do NOT call ``conn.begin()`` explicitly: letting SQLAlchemy start the
    transaction on first use avoids the asyncpg
    ``cannot use Connection.transaction() in a manually started transaction``
    error that occurs when the explicit begin conflicts with SQLAlchemy's
    internal transaction management.
    """
    async with engine.connect() as conn:
        session = AsyncSession(conn, expire_on_commit=False, autoflush=True)

        # Prevent real commits — flush is enough to make data visible within
        # the transaction, and conn.rollback() at teardown undoes everything.
        session.commit = session.flush  # type: ignore[method-assign]

        try:
            yield session
        finally:
            await session.close()
            await conn.rollback()


# ── Celery task harness ────────────────────────────────────────────────────────


@asynccontextmanager
async def _same_task_session_cm(db: AsyncSession):
    yield db


@pytest.fixture
def same_task_session(db: AsyncSession):
    """Make ``app.database.task_session()`` yield this test's own ``db``.

    Celery task bodies open their own session via ``task_session()`` rather
    than taking one as a dependency, because in production that session has to
    be a fresh connection independent of the request that queued the task. In
    a test, that independence is exactly the problem: the ``db`` fixture's
    session never really commits (``commit`` is aliased to ``flush``, and the
    connection is rolled back at teardown — see the ``db`` fixture above), so
    a task's *own* connection cannot see any row the test set up. Without this
    patch, the task queries an empty table, finds nothing to do, and returns
    early — every assertion downstream of that still passes, but for the wrong
    reason: the test never reached the code it was written to exercise. That
    silent-pass shape is what #400 and #401 turned out to be, and the pattern
    below is the fix that generalises across the task tests that hit it
    (#457).
    """
    with patch("app.database.task_session", lambda: _same_task_session_cm(db)):
        yield


@pytest.fixture(autouse=True)
def import_read_at_once(request, monkeypatch):
    """Read a campaign import in the request that queued it (#1054).

    ``POST /api/campaigns/import`` answers with a job and the worker reads
    the file. There is no worker in a test, so the route's "queue it" runs
    the task's own body there and then, in the test's session (for the
    reason ``same_task_session`` gives), and the 202 a test gets back is of
    a job that has already ended. ``tests.import_answer`` reads that as the
    import's answer. Without the lock, which is the Celery task's and has
    tests of its own.

    A test that wants a job left waiting puts its own function at
    ``import_jobs.queue``.
    """
    import logging

    from app.services import import_jobs
    from app.tasks import import_jobs as import_tasks

    async def read_now(job_id) -> None:
        # Asked for when an import is queued, by which time the test's
        # client has made it: nothing is set up here.
        session = request.getfixturevalue("db")
        with patch("app.database.task_session", lambda: _same_task_session_cm(session)):
            try:
                await import_tasks._read_import_async(str(job_id))
            except Exception:  # noqa: BLE001
                # As with a real worker: what a task raises never reaches
                # the request that queued it. The job is left as it stood,
                # and ``import_answer`` says so if a test expected an end.
                logging.getLogger(__name__).exception("the import's task raised")

    monkeypatch.setattr(import_jobs, "queue", read_now)
    # Every import any test runs is held to its own count (#1105): one that
    # builds more rows of a model than ``import_bounds`` counted for it
    # raises, where in production it is logged.
    from app.services import import_service

    monkeypatch.setattr(import_service, "HOLD_TO_THE_COUNT", True)


# ── User fixtures ──────────────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def gm_user(db: AsyncSession) -> User:
    """A non-admin user who will act as GM."""
    user = User(
        oidc_sub=f"gm-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Test GM",
        email="gm@test.example",
        is_admin=False,
    )
    db.add(user)
    await db.flush()
    return user


@pytest_asyncio.fixture
async def player_user(db: AsyncSession) -> User:
    """A non-admin player user."""
    user = User(
        oidc_sub=f"player-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Test Player",
        email="player@test.example",
        is_admin=False,
    )
    db.add(user)
    await db.flush()
    return user


@pytest_asyncio.fixture
async def admin_user(db: AsyncSession) -> User:
    """A site admin user."""
    user = User(
        oidc_sub=f"admin-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Test Admin",
        email="admin@test.example",
        is_admin=True,
    )
    db.add(user)
    await db.flush()
    return user


# ── HTTP client fixtures ───────────────────────────────────────────────────────


def _build_overrides(db_session: AsyncSession, auth_user=None, bot_auth=False):
    """Return a dependency_overrides dict for the given context."""

    async def _get_db():
        yield db_session

    overrides = {get_db: _get_db}

    if auth_user is not None:
        _u = auth_user

        async def _get_user():
            return _u

        overrides[get_current_user] = _get_user

    if bot_auth:

        async def _bot_auth():
            return None

        overrides[require_bot_auth] = _bot_auth

    return overrides


# ── One signed-in client per test, and why ────────────────────────────────────
#
# Each of these fixtures overrides the auth dependency on the **module-level**
# `app`, so the overrides are global rather than per-client. A test that asks
# for two of them therefore gets two clients that are *both* whichever fixture
# ran last, and an assertion like "the GM sees it and the player does not"
# passes while proving nothing.
#
# Nothing in the suite does this today, which is why it has never bitten. Write
# the two halves as two tests — it costs a fixture setup and it is the only
# version that can fail when it should. (Found writing lane 3's timeline tests,
# #729, where the halves are a visibility rule and a vacuous pass would have
# been a leak nobody noticed.)


@pytest_asyncio.fixture
async def gm_client(db: AsyncSession, gm_user: User):
    """AsyncClient authenticated as the GM user."""
    app.dependency_overrides.update(_build_overrides(db, auth_user=gm_user))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def player_client(db: AsyncSession, player_user: User):
    """AsyncClient authenticated as the player user."""
    app.dependency_overrides.update(_build_overrides(db, auth_user=player_user))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def admin_client(db: AsyncSession, admin_user: User):
    """AsyncClient authenticated as the admin user."""
    app.dependency_overrides.update(_build_overrides(db, auth_user=admin_user))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def bot_client(db: AsyncSession):
    """AsyncClient with bot auth bypassed."""
    app.dependency_overrides.update(_build_overrides(db, bot_auth=True))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def anon_client(db: AsyncSession):
    """AsyncClient with no auth (get_db overridden only)."""
    overrides = _build_overrides(db)
    app.dependency_overrides.update(overrides)
    # Explicitly remove any auth override that may have been set by a co-fixture
    # (e.g. gm_client) so that get_current_user runs its real 401 logic.
    app.dependency_overrides.pop(get_current_user, None)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client
    app.dependency_overrides.clear()


# ── Game system registry fixture (#133) ────────────────────────────────────────


@pytest_asyncio.fixture
async def game_systems(db: AsyncSession) -> dict:
    """Seed the three built-in game systems and return them keyed by `key`.

    Production seeds these via migration; the test harness builds tables with
    `create_all` (no migrations), so tests that need a known GameSystem row
    call this fixture to self-heal them via the same idempotent service
    helper the registry endpoint uses.
    """
    from app.services import game_system_service

    return await game_system_service.ensure_builtin_systems(db)


@pytest_asyncio.fixture
async def game_system_schemas(db: AsyncSession) -> dict:
    """Seed the built-in v1 stat schemas (dnd5e, pf2e) and return them by key.

    Mirrors the `game_systems` fixture: the test harness builds tables via
    `create_all` (no migrations), so schema rows must be self-healed through
    the same idempotent service helper the endpoints and validator use (#139).
    """
    from app.services import game_system_service

    return await game_system_service.ensure_builtin_schemas(db)


@pytest_asyncio.fixture
async def dnd5e_campaign(db: AsyncSession, gm_user: User) -> Campaign:
    """A campaign linked to the built-in D&D 5e system, with gm_user as GM."""
    from app.services import game_system_service

    await game_system_service.ensure_builtin_systems(db)
    c = Campaign(
        name="D&D Campaign",
        game_system="D&D 5e",
        game_system_id=game_system_service.DND5E_SYSTEM_ID,
        owner_id=gm_user.id,
    )
    db.add(c)
    await db.flush()
    db.add(CampaignMember(campaign_id=c.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()
    return c


# ── Campaign / session fixtures ────────────────────────────────────────────────


@event.listens_for(Campaign, "init")
def _uses_ai(_campaign, _args, kwargs):
    """A test's campaign uses AI unless the test says otherwise. The app's own
    are made with it off (#1857), and say so."""
    kwargs.setdefault("ai_enabled", True)


@pytest_asyncio.fixture
async def campaign(db: AsyncSession, gm_user: User) -> Campaign:
    """A campaign with gm_user as GM."""
    c = Campaign(name="Test Campaign", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(c)
    await db.flush()
    db.add(CampaignMember(campaign_id=c.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()
    return c


@pytest_asyncio.fixture
async def campaign_with_player(
    db: AsyncSession, campaign: Campaign, player_user: User
) -> Campaign:
    """Same campaign as `campaign`, but player_user is also a member."""
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()
    return campaign


@pytest_asyncio.fixture
async def vote_session(db: AsyncSession, campaign: Campaign, gm_user: User) -> Session:
    """A vote-mode session in proposed state with two time slots."""
    s = Session(
        campaign_id=campaign.id,
        title="Vote Session",
        scheduling_mode=SchedulingMode.vote,
        status=SessionStatus.proposed,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    now = datetime.now(timezone.utc)
    db.add(TimeSlot(session_id=s.id, proposed_time=now + timedelta(days=7)))
    db.add(TimeSlot(session_id=s.id, proposed_time=now + timedelta(days=8)))
    await db.flush()
    return s


@pytest_asyncio.fixture
async def confirmed_session(
    db: AsyncSession, campaign: Campaign, gm_user: User
) -> Session:
    """A direct-mode session already in confirmed state."""
    s = Session(
        campaign_id=campaign.id,
        title="Confirmed Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=3),
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    return s


@pytest_asyncio.fixture
async def ready_audio_session(
    db: AsyncSession, campaign: Campaign, gm_user: User
) -> Session:
    """A session with audio in 'ready' state (transcript processed, awaiting GM approval)."""
    s = Session(
        campaign_id=campaign.id,
        title="Audio Ready Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        audio_file_path="/tmp/questboard-audio-test/session.mp3",
        audio_processing_status=AudioProcessingStatus.ready,
        summary="AI-generated summary.",
        transcript="Full transcript text.",
    )
    db.add(s)
    await db.flush()
    return s


@pytest.fixture
def media_root(tmp_path, monkeypatch):
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("app.config.settings.media_root", str(media_dir))
    monkeypatch.setattr(
        "app.services.image_service.settings.media_root", str(media_dir)
    )
    monkeypatch.setattr("app.config.settings.media_url", "/media/")
    monkeypatch.setattr("app.services.image_service.settings.media_url", "/media/")
    return media_dir


@pytest.fixture
def tiny_png_bytes() -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xcf"
        b"\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82"
    )


@pytest.fixture
def lore_image_file(
    media_root: Path,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    tiny_png_bytes: bytes,
):
    from app.models.lore_entry import LoreEntry, LoreType
    from app.services.image_service import restore_exported_image

    async def _create(
        title: str = "Illustrated Entry", pronouns: str | None = None
    ) -> LoreEntry:
        entry = LoreEntry(
            campaign_id=campaign.id,
            entry_type=LoreType.npc,
            title=title,
            body="Illustrated body.",
            pronouns=pronouns,
            created_by=gm_user.id,
        )
        db.add(entry)
        await db.flush()
        entry.image_url = restore_exported_image(tiny_png_bytes, campaign.id, entry.id)
        await db.flush()
        stored_path = get_entry_image_path(campaign.id, entry.id)
        assert stored_path is not None
        return entry

    return _create


@pytest_asyncio.fixture
async def failed_audio_session(
    db: AsyncSession, campaign: Campaign, gm_user: User
) -> Session:
    """A session with audio in 'failed' state."""
    s = Session(
        campaign_id=campaign.id,
        title="Failed Audio Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        audio_file_path="/tmp/questboard-audio-test/session.mp3",
        audio_processing_status=AudioProcessingStatus.failed,
        audio_processing_error="Whisper endpoint unreachable",
    )
    db.add(s)
    await db.flush()
    return s


@pytest_asyncio.fixture
async def approved_audio_session(
    db: AsyncSession, campaign: Campaign, gm_user: User
) -> Session:
    """A session whose audio has already reached the terminal deleted state.

    audio_processing_status=approved is the terminal "MP3 permanently deleted"
    state — the regression case where content approval must still be reachable
    even though there is no more audio to trash.
    """
    s = Session(
        campaign_id=campaign.id,
        title="Audio Already Deleted Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        audio_file_path=None,
        audio_processing_status=AudioProcessingStatus.approved,
        summary="AI-generated summary.",
        transcript="Full transcript text.",
    )
    db.add(s)
    await db.flush()
    return s


# ── Linked Discord user fixture ────────────────────────────────────────────────


@pytest_asyncio.fixture
async def discord_link(db: AsyncSession, player_user: User) -> PlatformLink:
    """A Discord platform link for player_user."""
    link = PlatformLink(
        user_id=player_user.id,
        platform=PlatformType.discord,
        platform_user_id="discord-uid-12345",
        verified_at=datetime.now(timezone.utc),
    )
    db.add(link)
    await db.flush()
    return link


@pytest_asyncio.fixture
async def unverified_discord_link(db: AsyncSession, player_user: User) -> PlatformLink:
    """An unverified Discord platform link for player_user."""
    link = PlatformLink(
        user_id=player_user.id,
        platform=PlatformType.discord,
        platform_user_id="discord-unverified-uid",
    )
    db.add(link)
    await db.flush()
    return link


# ── Bot API key fixture ────────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def bot_api_key_setting(db: AsyncSession) -> str:
    """Store TEST_BOT_KEY in app_settings and return the key string."""
    setting = AppSetting(key="bot_api_key", value={"key": TEST_BOT_KEY})
    db.add(setting)
    await db.flush()
    return TEST_BOT_KEY


class FakeRedis:
    """The few Redis calls the picture-fetch limit, the admin's open tokens
    (#1181) and the reminder polls' heartbeat make, in memory. Expiry is recorded, not run."""

    def __init__(self) -> None:
        self.values: dict[str, bytes | int] = {}
        self.ttls: dict[str, int] = {}

    async def incrby(self, key, amount=1):
        self.values[key] = int(self.values.get(key, 0)) + amount
        return self.values[key]

    async def expire(self, key, seconds):
        self.ttls[key] = seconds
        return True

    async def ttl(self, key):
        return self.ttls.get(key, -1)

    async def setex(self, key, seconds, value):
        self.values[key] = value.encode() if isinstance(value, str) else value
        self.ttls[key] = seconds
        return True

    async def set(self, key, value, ex=None):
        self.values[key] = value.encode() if isinstance(value, str) else value
        if ex:
            self.ttls[key] = ex
        return True

    async def delete(self, key):
        return self.values.pop(key, None) is not None

    async def get(self, key):
        return self.values.get(key)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch) -> FakeRedis:
    """Stand in for Redis in the picture-fetch limit, the admin's open tokens
    and the polls' heartbeat, so no test needs a server (a test that wants
    Redis down patches ``client`` itself)."""
    from types import SimpleNamespace

    fake = FakeRedis()
    pool = SimpleNamespace(client=lambda: fake)
    monkeypatch.setattr("app.services.media_limits.redis_pool", pool)
    monkeypatch.setattr("app.routers.stored_files.redis_pool", pool)
    monkeypatch.setattr("app.services.poll_heartbeat.redis_pool", pool)
    monkeypatch.setattr("app.services.ask_limit.redis_pool", pool)
    monkeypatch.setattr("app.ai_gate.redis_pool", pool)
    return fake


@pytest.fixture
def llm_is_set():
    """A campaign with a model: routes that queue AI work refuse without one."""
    from unittest.mock import AsyncMock, patch

    from app.providers.llm import LLMConfig

    cfg = LLMConfig(
        endpoint_url="http://llm.invalid",
        api_key="",
        model="m",
        context_tokens=8192,
        provider="openai",
    )
    with patch(
        "app.services.settings_service.get_llm_config", AsyncMock(return_value=cfg)
    ):
        yield cfg
