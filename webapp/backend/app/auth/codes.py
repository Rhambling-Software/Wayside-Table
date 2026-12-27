"""Emailed sign-in codes (#1148, docs/design/passwordless-sign-in.md).

A code belongs to the browser that asked for it: that browser holds a cookie,
and Redis DB 0 holds what the cookie stands for. The code itself is never
stored, only a keyed hash of it.

Each code has 5 tries. A try is counted before it is compared, and a right one
deletes the record in the same step that uses it, so neither can be raced.

Nothing here looks up an account. Whether the address has one is found out only
after the code is right (``routers/sign_in.py``).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import math
import re
import secrets
from dataclasses import asdict, dataclass

from app import redis_pool
from app.config import settings

logger = logging.getLogger(__name__)

CODE_COOKIE = "qb_code"
#: The purposes of a code: to sign in or make an account, to confirm that it's
#: you before something important, and to use an address from now on.
SIGN_IN = "sign_in"
CONFIRM = "confirm"
ADDRESS = "address"
CODE_DIGITS = 8
CODE_SECONDS = 600
TRIES = 5

#: (limit, window in seconds) for one address, and for one source.
ADDRESS_LIMITS = ((3, 15 * 60), (10, 24 * 60 * 60))
SOURCE_LIMIT = (20, 60 * 60)
SERVER_WINDOW_SECONDS = 60 * 60

_PREFIX = "qb:code:"
# One "@", something on each side, a dot in the domain, and nothing that could
# end a header or name a second recipient.
_ADDRESS = re.compile(
    r"[^\s@<>,;:\"()\[\]\\]+@[^\s@<>,;:\"()\[\]\\]+\.[^\s@<>,;:\"()\[\]\\.]+"
)
MAX_ADDRESS = 254


def clean_address(typed: str) -> str | None:
    """The address as it is kept, or None if it isn't one. Capitals don't
    matter, so it is lowercase everywhere."""
    address = typed.strip().lower()
    if len(address) > MAX_ADDRESS or not address.isprintable():
        return None
    return address if _ADDRESS.fullmatch(address) else None


@dataclass
class Asked:
    """What one browser asked for."""

    address: str
    code: str
    """The hash. Empty once the code was right (:func:`confirm`)."""
    code_id: str
    next_url: str = ""
    invite_code: str = ""
    campaign_invite_code: str = ""
    purpose: str = SIGN_IN
    """What the code does. One asked for one purpose never does another."""
    user_id: str = ""
    """Who asked, for the purposes of someone signed in."""


class TooMany(Exception):
    """A limit was reached. ``seconds`` until it opens again."""

    def __init__(self, what: str, seconds: int) -> None:
        super().__init__(what)
        self.what = what
        self.seconds = max(1, seconds)

    @property
    def wait(self) -> str:
        minutes = math.ceil(self.seconds / 60)
        if minutes > 90:
            return f"{math.ceil(minutes / 60)} hours"
        return "1 minute" if minutes == 1 else f"{minutes} minutes"


class CodeWrong(Exception):
    """Not the code. ``left`` tries remain."""

    def __init__(self, left: int) -> None:
        super().__init__("wrong")
        self.left = left


class CodeGone(Exception):
    """No code can be used: it expired, was used, or ran out of tries."""

    def __init__(self, *, tried_out: bool = False) -> None:
        super().__init__("gone")
        self.tried_out = tried_out


def _hash(*parts: str) -> str:
    """Keyed, with a key of its own (as ``email_tokens`` has): 8 digits could
    be guessed from a plain hash in a moment."""
    key = hmac.new(
        settings.secret_key.encode(), b"waysidetable/sign-in-code/v1", hashlib.sha256
    ).digest()
    return hmac.new(key, "\x1f".join(parts).encode(), hashlib.sha256).hexdigest()


def new_code() -> str:
    return f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}d}"


def spaced(code: str) -> str:
    return f"{code[:4]} {code[4:]}"


def _browser_key(browser: str) -> str:
    return f"{_PREFIX}browser:{_hash('browser', browser)}"


def _waiting_key(address: str) -> str:
    return f"{_PREFIX}waiting:{_hash('address', address)}"


async def _count(key: str, limit: int, window: int, what: str) -> None:
    async with redis_pool.client() as r:
        used = await r.incrby(key, 1)
        left = await r.ttl(key)
        if left < 0:
            # The first of a window starts it; so does one that lost its expiry.
            await r.expire(key, window)
            left = window
    if used > limit:
        raise TooMany(what, left)


async def charge(address: str, source: str, server_limit: int) -> None:
    """Count one code against each limit, or raise :class:`TooMany`. The server's
    limit is last, so what one source is refused doesn't use it up."""
    await _count(f"{_PREFIX}source:{_hash('source', source)}", *SOURCE_LIMIT, "source")
    for limit, window in ADDRESS_LIMITS:
        key = f"{_PREFIX}address:{window}:{_hash('address', address)}"
        await _count(key, limit, window, "address")
    await _count(f"{_PREFIX}server", server_limit, SERVER_WINDOW_SECONDS, "server")


async def charge_to_confirm(user_id: str) -> None:
    """Count a code for someone signed in, to their own address. It has a count
    of its own: strangers asking for codes to the same address, or using up the
    server's, must not keep someone from securing their account."""
    for limit, window in ADDRESS_LIMITS:
        key = f"{_PREFIX}confirm:{window}:{user_id}"
        await _count(key, limit, window, "address")


async def keep(old_browser: str | None, asked: Asked) -> str:
    """Keep what a browser asked for, in place of what it asked for before.
    Returns its new cookie."""
    browser = secrets.token_urlsafe(32)
    async with redis_pool.client() as r:
        if old_browser:
            await r.delete(_browser_key(old_browser))
        await r.setex(_browser_key(browser), CODE_SECONDS, json.dumps(asdict(asked)))
    return browser


def make(address: str, code: str | None = None, **following: str) -> tuple[str, Asked]:
    """A code for *address*, and what to keep of it."""
    code = code or new_code()
    code_id = secrets.token_urlsafe(16)
    return code, Asked(
        address, _hash("code", code_id, address, code), code_id, **following
    )


async def _read(browser: str | None) -> Asked | None:
    if not browser:
        return None
    async with redis_pool.client() as r:
        kept = await r.get(_browser_key(browser))
    return Asked(**json.loads(kept)) if kept else None


async def use(
    browser: str | None, typed: str, purpose: str = SIGN_IN, user_id: str = ""
) -> Asked:
    """What the browser asked for, if *typed* is its code. Works once, and only
    for what it was asked for and whoever asked."""
    asked = await _read(browser)
    if (
        asked is None
        or not asked.code
        or (asked.purpose, asked.user_id) != (purpose, user_id)
    ):
        raise CodeGone()
    tries_key = f"{_PREFIX}tries:{asked.code_id}"
    async with redis_pool.client() as r:
        tried = await r.incrby(tries_key, 1)
        await r.expire(tries_key, CODE_SECONDS)
        if tried > TRIES:
            raise CodeGone(tried_out=True)
        digits = re.sub(r"\s", "", typed)
        right = hmac.compare_digest(
            _hash("code", asked.code_id, asked.address, digits), asked.code
        )
        if not right:
            if tried == TRIES:
                raise CodeGone(tried_out=True)
            raise CodeWrong(TRIES - tried)
        # The first to count it has used it. A second request at the same moment
        # hasn't, and nor has another browser given the same waiting code.
        used_key = f"{_PREFIX}used:{asked.code_id}"
        used = await r.incrby(used_key, 1)
        await r.expire(used_key, 2 * CODE_SECONDS)
        await r.delete(_browser_key(browser))
        if used > 1:
            raise CodeGone()
        await r.delete(_waiting_key(asked.address))
    return asked


async def confirm(asked: Asked) -> str:
    """Keep a confirmed address until its owner has given a name. Returns the
    browser's new cookie."""
    asked.code = ""
    return await keep(None, asked)


async def confirmed(browser: str | None) -> Asked | None:
    """The confirmed address this browser may make an account for."""
    asked = await _read(browser)
    return None if asked is None or asked.code else asked


async def forget(browser: str) -> None:
    async with redis_pool.client() as r:
        await r.delete(_browser_key(browser))


async def leave_waiting(address: str) -> str:
    """Make a code that isn't emailed: whoever next asks for one for *address*
    can use it. For the server's own operator (``app.cli sign_in_code``)."""
    code, asked = make(address)
    async with redis_pool.client() as r:
        await r.setex(_waiting_key(address), CODE_SECONDS, json.dumps(asdict(asked)))
    return code


async def waiting(address: str) -> Asked | None:
    async with redis_pool.client() as r:
        kept = await r.get(_waiting_key(address))
    return Asked(**json.loads(kept)) if kept else None
