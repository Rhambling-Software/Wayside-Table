"""FastAPI application factory and global configuration for Wayside Table.

Startup order matters:
  1. Rate-limiting exception handler is registered first.
  2. Middleware is applied in reverse registration order, so a request passes
     CORS → Prometheus → RequestScope → RequestID → SecurityHeaders →
     SessionCookie → route handler. CORS answers a preflight itself, so those
     replies carry no security headers.
  3. Routers are mounted with their URL prefixes.
  4. A catch-all exception handler prevents internal stack traces leaking to clients.
"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from slowapi.errors import RateLimitExceeded
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons import loader as addon_loader
from app.auth.dependencies import ProofNeeded, proof_needed_handler
from app.config import settings
from app.database import get_db
from app.limiter import limiter, too_many_tries
from app.version import APP_VERSION
from app.logging_config import configure_logging, install_unlogged_filters
from app.services import campaign_access, settings_service
from app.metrics import PrometheusMiddleware, router as metrics_router
from app.middleware.request_id import RequestIDMiddleware
from app.middleware.request_scope import RequestScopeMiddleware
from app.middleware.security import SecurityHeadersMiddleware
from app.route_memory import remember_routes
from app.middleware.session_cookie import SessionCookieMiddleware
from app.routers import (
    admin,
    auth,
    bot,
    calendar,
    campaign_ai,
    campaign_export,
    campaign_members,
    campaign_setup,
    campaign_story,
    handout_print,
    campaigns,
    content_notices,
    content_packs,
    discussions,
    email,
    foundry,
    game_systems,
    invites,
    ledger,
    lore,
    lore_drafts,
    lore_files,
    lore_history,
    lore_links,
    maps,
    notifications,
    parties,
    planning,
    prep,
    public,
    recording_tests,
    safety,
    scenes,
    screens,
    turns,
    search,
    series,
    session_notes,
    session_review,
    sessions,
    passkeys,
    sign_in,
    sign_in_address,
    setup,
    sheets,
    room_recording,
    shelf,
    stored_files,
    timeslots,
    users,
    votes,
    wiki_tools,
    prep_lists,
    workbench,
    world_calendar,
)

logger = logging.getLogger(__name__)

# Keep the anonymous submission path out of the access logs (#121, T3) from the
# first request, before the lifespan's configure_logging has run.
install_unlogged_filters()

# ── Optional error reporting ─────────────────────────────────────────────────
# Only imports/initializes sentry-sdk when SENTRY_DSN is configured, so the app
# boots and runs identically (and sentry-sdk need not even be importable) when
# it is unset — which is the default and what tests/CI run with.
if settings.sentry_dsn:
    import sentry_sdk
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.fastapi import FastApiIntegration

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        integrations=[FastApiIntegration(), CeleryIntegration()],
    )
    logger.info("Sentry error reporting initialized")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: configure logging on startup, flush DB pool on shutdown."""
    configure_logging()
    logger.info("Wayside Table starting up")

    # Verify DB connectivity at startup so a misconfigured DATABASE_URL fails fast.
    from sqlalchemy import text
    from app.database import engine

    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        logger.info("Database connection verified")
    except Exception:
        logger.exception("Database connectivity check failed at startup")
        raise

    # Secrets at rest: report anything unreadable, upgrade anything plaintext
    # (#428, #430). Deliberately non-fatal — an operator who has just restored
    # onto a fresh host needs the app up to re-enter the settings the report
    # tells them about, and a stricter check would lock them out of the only
    # UI that can fix it.
    try:
        from app.database import AsyncSessionLocal
        from app.services.settings_service import audit_encrypted_settings

        async with AsyncSessionLocal() as db:
            audit = await audit_encrypted_settings(db)
        logger.info(
            "Encrypted settings audit: %d ok, %d re-encrypted, %d undecryptable, "
            "%d campaign-owned keys (%d undecryptable)",
            len(audit.encrypted),
            len(audit.reencrypted),
            len(audit.undecryptable),
            audit.campaign_keys_total,
            audit.campaign_keys_undecryptable,
        )
    except Exception:
        logger.exception("Encrypted settings audit failed at startup (continuing)")

    # What the last admin preflight measured about this deployment's AI
    # hardware (#353). QB_AI_PROFILE=auto resolves against it, and it is held
    # per process, so without this a restart would silently drop back to the
    # GPU timings on a CPU-class box — the one deployment that cannot afford
    # them. Non-fatal for the same reason as the audit above.
    try:
        from app.database import AsyncSessionLocal
        from app.services.preflight_service import refresh_ai_profile

        async with AsyncSessionLocal() as db:
            profile = await refresh_ai_profile(db)
        logger.info("AI timeout profile in effect: %s", profile)
    except Exception:
        logger.exception("Could not load the stored AI preflight (continuing)")

    # The built-in sheet definitions (lane 11, D220): insert any missing,
    # refresh any whose file changed. Non-fatal — a lookup self-heals too.
    try:
        from app.database import AsyncSessionLocal
        from app.services.sheet_definitions_service import ensure_builtin

        async with AsyncSessionLocal() as db:
            written = await ensure_builtin(db)
            await db.commit()
        if written:
            logger.info("Built-in sheet definitions written: %d", written)
    except Exception:
        logger.exception("Could not write the built-in sheet definitions (continuing)")

    # One Foundry nudge subscriber per worker process (docs/design/foundry-push.md):
    # wakes the holder session a push is for, if this worker has it.
    from app.services import foundry_push

    nudge_task = asyncio.create_task(foundry_push.run_nudge_subscriber())

    yield

    logger.info("Wayside Table shutting down")
    nudge_task.cancel()
    try:
        await nudge_task
    except asyncio.CancelledError:
        pass
    await engine.dispose()


app = FastAPI(
    title="Wayside Table",
    description="Self-hosted TTRPG session scheduling tool.",
    version=APP_VERSION,
    lifespan=lifespan,
    # Before every route: what it does, for a read-only campaign (#1143).
    dependencies=[Depends(campaign_access.request_is)],
)

# ── Rate limiting ───────────────────────────────────────────────────────────────
# Attach the limiter to app.state so slowapi's @limiter.limit decorator can find it.
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, too_many_tries)
app.add_exception_handler(ProofNeeded, proof_needed_handler)

# ── Middleware (outermost first) ────────────────────────────────────────────────
# FastAPI/Starlette applies middleware in reverse registration order, so the last
# add_middleware() call here becomes the outermost (first to see requests).
#
# Keeps the session cookie alive for as long as the session is used (#1729).
app.add_middleware(SessionCookieMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestIDMiddleware)
# Marks request scope so no handler can block on a provider queue (#356).
app.add_middleware(RequestScopeMiddleware)
app.add_middleware(PrometheusMiddleware)
app.add_middleware(
    CORSMiddleware,
    # Restrict to the exact frontend origin — wildcards would bypass cookie security.
    allow_origins=[settings.app_url],
    allow_credentials=True,  # Required for the qb_session cookie to be sent cross-origin
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ────────────────────────────────────────────────────────────────────
app.include_router(auth.router, prefix="/auth", tags=["auth"])
app.include_router(sign_in.router, prefix="/auth", tags=["auth"])
app.include_router(sign_in_address.router, prefix="/auth", tags=["auth"])
app.include_router(passkeys.router, prefix="/auth", tags=["auth"])
app.include_router(users.router, prefix="/api", tags=["users"])
# The bell. Its paths are all /api/me/…, like the users router's own, and it is
# separate only because notifications are a feature rather than a field of the
# profile (#655).
app.include_router(notifications.router, prefix="/api", tags=["notifications"])
# One feature in a dozen files (#1669). Routes are matched in this order, so
# ``lore`` is last: its ``/lore/{entry_id}`` would take ``/lore/relationships``
# or ``/lore/proposals`` for the id of a page.
for part in (
    campaigns,
    campaign_members,
    campaign_story,
    campaign_export,
    campaign_ai,
    workbench,
    prep_lists,
    ledger,
    lore_links,
    wiki_tools,
    lore_drafts,
    lore_files,
    lore_history,
    lore,
):
    app.include_router(part.router, prefix="/api/campaigns", tags=["campaigns"])
# Starting a campaign from another one: the setup overview, the setup file and
# the clone job (#125). GMs of the source only.
app.include_router(
    campaign_setup.router, prefix="/api/campaigns", tags=["campaign-setup"]
)
# Campaign-scoped search (#667). Mounted at the campaigns prefix but kept in its
# own module: it reads five different things and belongs to none of them.
app.include_router(search.router, prefix="/api/campaigns", tags=["search"])
# The party: parties, membership, reputation and downtime (lane 8 PR 3).
app.include_router(parties.router, prefix="/api/campaigns", tags=["parties"])
app.include_router(maps.router, prefix="/api/campaigns", tags=["maps"])
# Character sheets and stat blocks (lane 11 PR 3); route #1 names no campaign.
app.include_router(sheets.router, prefix="/api/campaigns", tags=["sheets"])
app.include_router(sheets.definitions_router, prefix="/api", tags=["sheets"])
# Unauthenticated by design — see app/routers/invites.py.
app.include_router(invites.router, prefix="/api/invites", tags=["invites"])
app.include_router(game_systems.router, prefix="/api", tags=["game-systems"])
# The Foundry socket is a long-lived web connection, not a Celery task, so it
# may use the pooled sessions; it is handed them here, where the hygiene test
# (tests/test_task_session_hygiene.py) allows AsyncSessionLocal (#5).
from app.database import AsyncSessionLocal as _foundry_sessions  # noqa: E402

app.state.foundry_session_factory = _foundry_sessions
app.include_router(foundry.router, prefix="/api", tags=["foundry"])
# Content packs (#553). One router at /api rather than a prefix of its own: its
# paths deliberately span /api/content-packs, /api/game-systems/…/reference,
# /api/reference/…, /api/admin/… and /api/campaigns/…, because they are one
# feature seen by three audiences. Mounted after `campaigns` — no path collides,
# and the campaign-scoped routes are three segments deep where that router's
# widest pattern is two.
app.include_router(content_packs.router, prefix="/api")
app.include_router(content_notices.router, prefix="/api")
app.include_router(world_calendar.router, prefix="/api", tags=["calendar"])
app.include_router(sessions.router, prefix="/api", tags=["sessions"])
# The GM's review of a summary: saved corrections and versions (D31, D51).
app.include_router(session_review.router, prefix="/api", tags=["sessions"])
# A session's notes: one panel with an audience switch (D30, D97).
app.include_router(session_notes.router, prefix="/api", tags=["sessions"])
app.include_router(shelf.router, prefix="/api", tags=["shelf"])
app.include_router(screens.router, prefix="/api", tags=["screens"])
app.include_router(turns.router, prefix="/api", tags=["turns"])
app.include_router(handout_print.router, prefix="/api", tags=["handouts"])
app.include_router(room_recording.router, prefix="/api", tags=["room-recording"])
# A campaign's scenes, which file the shelf's cards (#689, D33).
app.include_router(scenes.router, prefix="/api", tags=["scenes"])
# A campaign's discussions (lane 7, #733): threads, posts and their audiences.
app.include_router(discussions.router, prefix="/api", tags=["discussions"])
# A session's prep sheet (lane 6, #732, D38–D41).
app.include_router(prep.router, prefix="/api", tags=["prep"])
# The campaign-wide Planning page (lane 6, #732, PREP-4).
app.include_router(planning.router, prefix="/api", tags=["planning"])
# Table rules & safety (CAMP-18, #121): lines, veils and the anonymous queue.
app.include_router(safety.router, prefix="/api", tags=["safety"])
# Test the bot (D124, #824): a full-pipeline check attached to no session.
app.include_router(recording_tests.router, prefix="/api", tags=["recording-tests"])
app.include_router(series.router, prefix="/api", tags=["series"])
app.include_router(timeslots.router, prefix="/api", tags=["timeslots"])
app.include_router(votes.router, prefix="/api", tags=["votes"])
app.include_router(bot.router, prefix="/api", tags=["bot"])
app.include_router(admin.router, prefix="/api", tags=["admin"])
# The Files pages (#1181): Campaign → Settings → Files and Admin → Files.
app.include_router(stored_files.router, prefix="/api", tags=["files"])
# First-run setup's own state (#728, PUB-8) — admin-only, mounted beside
# `admin` because every one of its endpoints is admin-gated too.
app.include_router(setup.router, prefix="/api", tags=["setup"])
app.include_router(public.router, prefix="/public", tags=["public"])
app.include_router(calendar.router, tags=["calendar"])
# No prefix: its own routes already carry the full /api/email/... path
# (lane 10 PR 3, #736) — public, unauthenticated, like calendar's feed above.
app.include_router(email.router, tags=["email"])
app.include_router(metrics_router, tags=["observability"])
# The add-on's own, under /api/addon. Nothing without one.
addon_loader.add_routes(app)

# ── Media file serving ─────────────────────────────────────────────────────────
# Serves uploaded images at /media/. In production nginx serves this path
# directly from the shared volume; this mount covers the dev stack.
# makedirs must run before StaticFiles() is constructed, which happens at import time.
os.makedirs(settings.media_root, exist_ok=True)


class _PublicMedia(StaticFiles):
    """The media volume's public part only (#894). ``private/`` holds every
    handout, private map, tile and page picture, served only through the
    authorised files routes; ``campaigns/`` held page pictures before #894.
    nginx refuses both in production; this mount must too, or anyone who
    can reach the backend's port gets them by URL with no check at all."""

    _REFUSED = ("private", "campaigns")

    async def get_response(self, path: str, scope):
        first = path.replace("\\", "/").lstrip("/").split("/", 1)[0]
        if first in self._REFUSED:
            from starlette.exceptions import HTTPException as StarletteHTTPException

            raise StarletteHTTPException(status_code=404)
        return await super().get_response(path, scope)


app.mount(
    settings.media_url.rstrip("/"),
    _PublicMedia(directory=settings.media_root),
    name="media",
)


# ── Redis briefly unreachable (#1326) ─────────────────────────────────────────
# A Redis restart refused connections for about a third of a second, and every
# signed-in request in that window was a 500 from the session read. It is a
# moment's outage, not a fault: 503 with Retry-After says "try again", and it is
# never a 401, which would sign people out of a session Redis still holds.
@app.exception_handler(RedisConnectionError)
@app.exception_handler(RedisTimeoutError)
async def redis_unavailable_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.warning(
        "Redis unavailable on %s %s: %s", request.method, request.url.path, exc
    )
    return JSONResponse(
        status_code=503,
        content={
            "detail": "Wayside Table is briefly unavailable. Try again in a moment."
        },
        headers={"Retry-After": "2"},
    )


# ── Text the database can't store ────────────────────────────────────────────
#: Postgres' codes for a NUL character in a text column and in a JSON one.
_UNSTORABLE_TEXT = {"22021", "22P05"}


@app.exception_handler(DBAPIError)
async def unstorable_text_handler(request: Request, exc: DBAPIError) -> JSONResponse:
    """A NUL character, as some text pasted from a PDF has, is the sender's to
    fix, not a server error (#1651). Anything else is handled as before."""
    if getattr(exc.orig, "sqlstate", None) not in _UNSTORABLE_TEXT:
        raise exc
    return JSONResponse(
        status_code=422,
        content={
            "detail": "The text has a hidden character that Wayside Table can’t save. "
            "Paste it again as plain text."
        },
    )


# ── Global exception handler ───────────────────────────────────────────────────
@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


# ── Instance metadata ─────────────────────────────────────────────────────────
@app.get("/api/meta", tags=["health"])
async def instance_meta(db: AsyncSession = Depends(get_db, scope="function")) -> dict:
    """What the footer needs, and nothing else: the version, and the address of
    this server's terms when it has any (#1871).

    Unauthenticated on purpose: the footer renders on the login page too, and a
    version string is already in the OpenAPI schema and every response header a
    reverse proxy adds. This is not a place to grow an "instance info" endpoint
    that leaks configuration to anybody who asks.
    """
    try:
        terms_url = (await settings_service.get_site_about(db)).terms_url or None
    except (SQLAlchemyError, OSError):
        # The footer, and whoever checks which version runs, still get that.
        logger.warning("Could not read the terms' address", exc_info=True)
        terms_url = None
    return {"version": APP_VERSION, "terms_url": terms_url}


# ── Health / readiness ────────────────────────────────────────────────────────
@app.get("/health", tags=["health"])
async def health_check() -> dict:
    """Liveness probe — always returns 200 if the process is running."""
    return {"status": "ok"}


@app.get("/ready", tags=["health"])
async def readiness_check() -> dict:
    """Readiness probe — verifies DB and Redis connectivity.

    Returns 200 only when both dependencies are reachable.  Use this for
    load-balancer / Docker healthchecks instead of /health.
    """
    import asyncio
    from sqlalchemy import text
    from app.database import engine
    from app import redis_pool

    errors: dict[str, str] = {}
    causes: dict[str, str] = {}  # for the log only

    # Check database
    try:
        async with engine.connect() as conn:
            await asyncio.wait_for(conn.execute(text("SELECT 1")), timeout=3.0)
    except Exception as exc:
        errors["db"] = "unreachable"
        causes["db"] = str(exc)

    # Check Redis
    try:
        async with redis_pool.adhoc_client() as r:
            await asyncio.wait_for(r.ping(), timeout=3.0)
    except Exception as exc:
        errors["redis"] = "unreachable"
        causes["redis"] = str(exc)

    if errors:
        logger.warning("Readiness check failed", extra={"errors": causes})
        return JSONResponse(
            status_code=503,
            content={"status": "unavailable", "errors": errors},
        )

    return {"status": "ok"}


# In front of every route above, so the last line here (#1152).
remember_routes(app.router.routes)
