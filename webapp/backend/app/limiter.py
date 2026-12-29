"""Shared slowapi rate-limiter instance."""

import hashlib
import hmac
import json
import math
import time
from ipaddress import ip_address, ip_network

from fastapi import Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded

from app.auth.cookies import SESSION_COOKIE


_LOCAL_NAMES = {"localhost", "testclient"}


def _is_address(host: str) -> bool:
    try:
        ip_address(host)
    except ValueError:
        return False
    return True


def _is_private_or_loopback(host: str) -> bool:
    """Return True when the immediate peer is a private/loopback address."""
    try:
        addr = ip_address(host)
    except ValueError:
        return host in _LOCAL_NAMES
    return addr.is_private or addr.is_loopback or addr.is_link_local


def get_rate_limit_key(request: Request) -> str:
    """Where a request is from: its address, or for IPv6 the /64 it is in, since
    one home or server has all of those to choose from."""
    source = _client_address(request)
    try:
        if ip_address(source).version == 6:
            return str(ip_network(f"{source}/64", strict=False))
    except ValueError:
        pass  # a name, or an address with a zone
    return source


def _client_address(request: Request) -> str:
    """Use proxy-forwarded client IP only when the immediate peer is trusted.

    The client's own address is the **rightmost public** entry of
    ``X-Forwarded-For``: each trusted proxy (the edge proxy, then this app's
    nginx) *appends* the address it saw, so anything to the left of that may
    have been written by the client itself. Taking the first entry let a
    client send ``X-Forwarded-For: <anything>`` and get a fresh rate-limit
    bucket per request (#1552 security review). When every entry is private
    (a request from the LAN), the first is used: the whole chain is inside.
    Someone on the LAN could still write that one; the other choice is one
    shared count for everybody there. An entry that is not an address is
    skipped, since no proxy writes one.

    The counts are kept in memory by each worker process, so with two workers
    a limit can be passed by up to twice.
    """
    client_host = request.client.host if request.client else "unknown"
    forwarded_for = request.headers.get("x-forwarded-for", "")
    if forwarded_for and _is_private_or_loopback(client_host):
        hops = [h.strip() for h in forwarded_for.split(",") if _is_address(h.strip())]
        for hop in reversed(hops):
            if not _is_private_or_loopback(hop):
                return hop
        if hops:
            return hops[0]
    return client_host


def get_user_rate_limit_key(request: Request) -> str:
    """Per signed-in person: a hash of the session cookie, else the client IP.

    The cookie is hashed so a raw session token is never held as a counter key."""
    cookie = request.cookies.get(SESSION_COOKIE)
    if cookie:
        return "user:" + hashlib.sha256(cookie.encode()).hexdigest()[:32]
    return get_rate_limit_key(request)


def get_discord_sender_key(request: Request) -> str:
    """Per person a bot request is for: every one of them comes from the bot's
    address, so one limit was shared by the whole server (#1665).

    Keyed with the app's secret, not only hashed: the limiter writes the key to
    the log when a limit is reached, and a Discord id is easy to guess, so a
    plain hash would say who sent an anonymous message. Read after the request's
    body, which FastAPI has parsed by then."""
    from app.config import settings

    try:
        sender = json.loads(getattr(request, "_body", b""))["discord_user_id"]
    except (ValueError, KeyError, TypeError):
        return get_rate_limit_key(request)
    key = hmac.new(settings.secret_key.encode(), f"discord:{sender}".encode(), "sha256")
    return "discord:" + key.hexdigest()[:32]


limiter = Limiter(key_func=get_rate_limit_key)


def too_many_tries(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """The 429 of a limited route, in the shape every other error has (#1577).

    slowapi's own handler answers ``{"error": "Rate limit exceeded: 30 per 1
    hour"}``, which no page reads."""
    detail, headers = too_many(request)
    return JSONResponse({"detail": detail}, status_code=429, headers=headers)


def too_many(request: Request) -> tuple[str, dict[str, str]]:
    """What a 429 says, and its headers."""
    wait = _seconds_left(request)
    minutes = max(1, math.ceil(wait / 60))
    when = "a minute" if minutes == 1 else f"{minutes} minutes"
    return f"Too many tries. Try again in {when}.", {"Retry-After": str(wait)}


def _seconds_left(request: Request) -> int:
    """Until the limit the request ran into starts again; a minute if the
    limiter's store can't say."""
    try:
        item, key = request.state.view_rate_limit
        reset = request.app.state.limiter.limiter.get_window_stats(item, *key)[0]
        return max(1, math.ceil(reset - time.time()))
    except Exception:  # noqa: BLE001 - the refusal stands whatever the store says
        return 60
