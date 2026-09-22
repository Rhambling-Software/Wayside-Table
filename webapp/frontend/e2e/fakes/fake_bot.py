"""A fake Quest Board bot for the journeys harness (#726).

It stands in for ``bot/questboard_bot/main.py``: the same six HTTP routes with
the same ``X-Bot-Key`` check and response shapes, **and** the same Redis stream
consumer. The real bot is not started by the e2e stack because it would need a
Discord gateway connection and a real guild, which no CI runner has and no test
should depend on.

What it adds is a **record**. Everything the backend asks of it, over either
path, is appended to a list a test reads back at ``GET /__e2e/requests``. That is
how a journey asserts "and Discord was told", which is otherwise invisible: the
product's own evidence that it notified anybody is a log line in a container.

**Both paths, because there are two and the important one is not HTTP.** A
notification for a campaign with a ``guild_id`` is published to the durable Redis
stream ``qb:bot:events`` (``app/services/bot_pubsub.publish_bot_event``), which
the real bot consumes through a consumer group; HTTP ``/notify`` is a fast path
only some tasks use. A fake listening on HTTP alone would see nothing at all for
the ordinary case, and a journey asserting "the player was notified" would be
asserting against silence. So this consumes the stream too, under the group name
the real bot uses, and records each event beside the HTTP calls with a
``"path": "stream:qb:bot:events"``.

Deliberately *not* modelled: Discord itself. ``/test-channel`` always says the
channel is fine and ``/record/*`` always succeed, because their failure modes
belong to Discord and a journey that needs one should ask for it explicitly —
see ``POST /__e2e/next-response`` for how.

Runs on the backend image with the script bind mounted; fastapi, uvicorn and
redis are already there. Nothing here imports the product.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import secrets
import time
from typing import Any

import redis.asyncio as aioredis
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

log = logging.getLogger("fake-bot")

BOT_API_KEY = os.environ.get("BOT_API_KEY", "")
PORT = int(os.environ.get("E2E_FAKEBOT_PORT", "8080"))

#: The durable notification path. Names taken from
#: ``bot/questboard_bot/services/redis_bus.py`` — the same stream and the same
#: consumer group, because this *is* the bot as far as the backend is concerned
#: and a different group would leave the real one's entries unacked forever.
REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379/0")
BOT_EVENTS_STREAM = "qb:bot:events"
BOT_EVENTS_GROUP = "qb-bot-workers"
BOT_EVENTS_CONSUMER = "e2e-fake-bot"

#: Every request the backend has made, oldest first. Bounded so a stack left
#: running for a day cannot eat its container's memory; 2000 is far more than a
#: journey makes and small enough to stay readable.
_MAX_RECORDED = 2000
_requests: list[dict[str, Any]] = []

#: Queued overrides, by path: ``POST /__e2e/next-response`` pushes one and the
#: next matching call pops it. This is how a journey asks for "the channel is
#: gone" without the fake having to model Discord's permission system.
_queued: dict[str, list[dict[str, Any]]] = {}


@contextlib.asynccontextmanager
async def lifespan(application: FastAPI):
    """Run the stream consumer alongside the HTTP server, for its whole life."""
    consumer = asyncio.create_task(_consume_bot_events())
    try:
        yield
    finally:
        consumer.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await consumer


app = FastAPI(
    title="Quest Board e2e fake bot",
    docs_url=None,
    redoc_url=None,
    lifespan=lifespan,
)


def _authorised(request: Request) -> bool:
    """Exactly the check the real bot makes (bot/questboard_bot/main.py)."""
    key = request.headers.get("X-Bot-Key", "")
    if not BOT_API_KEY:
        return False
    return secrets.compare_digest(key, BOT_API_KEY)


async def _record(request: Request) -> dict[str, Any]:
    """Append this request to the log and return its parsed body."""
    body: Any = None
    if request.method != "GET":
        try:
            body = await request.json()
        except Exception:
            body = None
    entry = {
        "at": time.time(),
        "method": request.method,
        "path": request.url.path,
        "query": dict(request.query_params),
        "body": body,
        # The key itself is never recorded — only whether it was right. A fake
        # that logs the shared secret is a fake that leaks it into CI artefacts.
        "authorised": _authorised(request),
    }
    _requests.append(entry)
    del _requests[:-_MAX_RECORDED]
    return entry


def _record_event(path: str, body: Any) -> None:
    """Append something that did not arrive over HTTP — a stream entry."""
    _requests.append(
        {
            "at": time.time(),
            "method": "STREAM",
            "path": path,
            "query": {},
            "body": body,
            # The stream is authenticated by reaching Redis at all; there is no
            # per-entry key. Recorded as True so a spec can filter the log the
            # same way whichever path an event took.
            "authorised": True,
        }
    )
    del _requests[:-_MAX_RECORDED]


def _override(path: str) -> dict[str, Any] | None:
    queue = _queued.get(path)
    return queue.pop(0) if queue else None


def _unauthorised() -> JSONResponse:
    return JSONResponse({"detail": "Unauthorized"}, status_code=401)


# ── The bot's real surface ────────────────────────────────────────────────────


@app.get("/health")
async def health(request: Request) -> Any:
    # Recorded only when it carries the key, and that is a real distinction
    # rather than a convenience: the container's own healthcheck probes this
    # every five seconds with no key, and logging those would bury the events a
    # journey cares about and roll the buffer over within an hour. Quest Board's
    # admin "ping the bot" button *does* send the key, so the one /health worth
    # asserting on is still recorded.
    if _authorised(request):
        await _record(request)
    # The real bot's /health does not reject an unauthenticated probe; matched
    # here so the admin panel's reachability check behaves the same.
    return {"status": "ok"}


@app.post("/notify")
async def notify(request: Request) -> Any:
    entry = await _record(request)
    if not entry["authorised"]:
        return _unauthorised()
    if entry["body"] is None:
        return JSONResponse({"detail": "Invalid JSON"}, status_code=400)
    override = _override("/notify")
    if override:
        return JSONResponse(override["body"], status_code=override["status"])
    return {"detail": "ok"}


@app.post("/test-channel")
async def test_channel(request: Request) -> Any:
    entry = await _record(request)
    if not entry["authorised"]:
        return _unauthorised()
    override = _override("/test-channel")
    if override:
        return JSONResponse(override["body"], status_code=override["status"])
    return {"ok": True, "reason": None, "message": ""}


@app.get("/record/status")
async def record_status(request: Request) -> Any:
    entry = await _record(request)
    if not entry["authorised"]:
        return _unauthorised()
    override = _override("/record/status")
    if override:
        return JSONResponse(override["body"], status_code=override["status"])
    return {"active": False}


@app.post("/record/start")
async def record_start(request: Request) -> Any:
    entry = await _record(request)
    if not entry["authorised"]:
        return _unauthorised()
    override = _override("/record/start")
    if override:
        return JSONResponse(override["body"], status_code=override["status"])
    body = entry["body"] or {}
    return {
        "started": True,
        "session_id": body.get("session_id"),
        "guild_id": body.get("guild_id"),
        "channel_id": body.get("channel_id"),
    }


@app.post("/record/stop")
async def record_stop(request: Request) -> Any:
    entry = await _record(request)
    if not entry["authorised"]:
        return _unauthorised()
    override = _override("/record/stop")
    if override:
        return JSONResponse(override["body"], status_code=override["status"])
    return {"stopped": True}


# ── The harness's own surface ─────────────────────────────────────────────────
#
# Under /__e2e/ so it is obvious at a glance which routes are the bot's contract
# and which are the harness's. Unauthenticated: this service is not published to
# the host except on its own inspection port, it holds nothing sensitive, and
# making a test carry the bot key to read a log would only tempt somebody to put
# the key in a spec file.


@app.get("/__e2e/requests")
async def list_requests(path: str = "", since: float = 0.0) -> dict:
    """Everything the backend has asked this bot to do.

    ``path`` filters (``/notify``), ``since`` takes a timestamp from an earlier
    read so a test can ask "what happened after I clicked".
    """
    items = [
        entry
        for entry in _requests
        if (not path or entry["path"] == path) and entry["at"] > since
    ]
    return {"now": time.time(), "count": len(items), "requests": items}


@app.delete("/__e2e/requests")
async def clear_requests() -> dict:
    """Forget everything. A spec that wants a clean slate calls this first."""
    count = len(_requests)
    _requests.clear()
    return {"cleared": count}


@app.post("/__e2e/next-response")
async def queue_response(payload: dict) -> dict:
    """Make the next call to *path* answer with *body* and *status*.

    ``{"path": "/test-channel", "status": 200,
       "body": {"ok": false, "reason": "not_found", "message": "..."}}``
    """
    path = payload.get("path") or ""
    if not path:
        return {"queued": False, "detail": "path is required"}
    _queued.setdefault(path, []).append(
        {"status": int(payload.get("status", 200)), "body": payload.get("body") or {}}
    )
    return {"queued": True, "path": path, "depth": len(_queued[path])}


# ── The durable path: the Redis bot-event stream ──────────────────────────────


async def _consume_bot_events() -> None:
    """Read ``qb:bot:events`` forever, recording and acking every entry.

    Mirrors ``bot/questboard_bot/services/redis_bus.listen_for_bot_notifications``
    in the two respects that matter here — the consumer group is created if
    absent (``mkstream``), and every entry is acked, so the pending list does not
    grow and ``detect_unread_trim`` keeps reporting what it should. The real
    bot's dedup on ``event_id`` is not reproduced: this fake has no side effects
    to make idempotent, and a test that wants to see a redelivery should see it.
    """
    client = aioredis.from_url(REDIS_URL, decode_responses=True)
    try:
        await client.xgroup_create(
            BOT_EVENTS_STREAM, BOT_EVENTS_GROUP, id="0", mkstream=True
        )
    except Exception as exc:  # BUSYGROUP — the group is already there
        if "BUSYGROUP" not in str(exc):
            log.warning("could not create the bot-events group: %s", exc)

    while True:
        try:
            response = await client.xreadgroup(
                BOT_EVENTS_GROUP,
                BOT_EVENTS_CONSUMER,
                {BOT_EVENTS_STREAM: ">"},
                count=50,
                block=2000,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("bot-events read failed: %s", exc)
            await asyncio.sleep(1)
            continue

        for _stream, entries in response or []:
            for entry_id, fields in entries:
                raw = fields.get("data") or "{}"
                try:
                    payload = json.loads(raw)
                except ValueError:
                    payload = {"unparsed": raw}
                _record_event(f"stream:{BOT_EVENTS_STREAM}", payload)
                await client.xack(BOT_EVENTS_STREAM, BOT_EVENTS_GROUP, entry_id)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="warning")
