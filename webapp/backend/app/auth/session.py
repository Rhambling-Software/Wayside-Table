"""Server-side session management via Redis.

Sessions are stored as opaque IDs in an HttpOnly cookie.  The Redis key
holds the user_id (and potentially other session metadata) as JSON.

PKCE state tokens (state → code_verifier) are also managed here because
they share the same Redis connection and follow the same pattern.
"""

import hashlib
import hmac
import json
import secrets
import time
from typing import NamedTuple

import redis.asyncio as aioredis

from app import redis_pool
from app.config import settings

_SESSION_PREFIX = "session:"
_STATE_PREFIX = "oidc_state:"
_PKCE_TTL = 600  # 10 minutes — OIDC state tokens expire quickly


def _redis() -> aioredis.Redis:
    """Return an async Redis client backed by a pooled connection.

    Use as an async context manager; exiting releases the client without tearing
    down the pool behind it.

    Pooled rather than connect-per-call so an authenticated request does not pay
    a connect + teardown for its session lookup (see #96), and pooled *per event
    loop* so a caller under a second loop cannot inherit a connection bound to a
    first one that has closed (#573 — see :mod:`app.redis_pool`). Every caller
    today is a request handler on the one server loop, so the second part is
    insurance, not a fix: it is here so that the first Celery task to want a
    linking token does not rediscover the bug.
    """
    return redis_pool.client()


# ── User sessions ─────────────────────────────────────────────────────────────


class Session(NamedTuple):
    """What a session cookie stands for."""

    user_id: str
    #: ``users.session_number`` when it began. "Sign out everywhere" raises the
    #: account's, which ends every session with an older one.
    number: int = 0
    #: When the person last showed who they are here (epoch seconds), or None.
    proved_at: float | None = None
    #: They did so with the identity provider.
    by_provider: bool = False


def proof_of(session_id: str, session: Session) -> str:
    """What the proof cookie holds for this session, which only this server can
    make. Empty if its person hasn't shown who they are."""
    if session.proved_at is None:
        return ""
    said = f"waysidetable/proof/v1\x1f{session_id}\x1f{session.proved_at!r}"
    return hmac.new(
        settings.secret_key.encode(), said.encode(), hashlib.sha256
    ).hexdigest()


async def create_session(
    user_id: str,
    number: int = 0,
    *,
    proved: bool = False,
    by_provider: bool = False,
) -> tuple[str, str]:
    """Create a new session for user_id. Returns the opaque session token, and
    what the proof cookie holds ("" unless ``proved``).
    ``proved``: they have just shown who they are, so they aren't asked for one again
    straight away (#1148)."""
    session_id = secrets.token_urlsafe(32)
    session = Session(user_id, number, time.time() if proved else None, by_provider)
    payload = json.dumps(session._asdict())
    async with _redis() as r:
        await r.setex(
            f"{_SESSION_PREFIX}{session_id}", settings.session_ttl_seconds, payload
        )
    return session_id, proof_of(session_id, session)


async def get_session(session_id: str) -> Session | None:
    """Return a valid session, or None if missing/expired. The caller compares
    its number with the account's (``app.auth.dependencies.session_user``).

    Refreshes the Redis TTL on each successful lookup. The cookie's max-age is
    set at sign-in and not renewed, so a sign-in still ends then.
    """
    key = f"{_SESSION_PREFIX}{session_id}"
    async with _redis() as r:
        payload = await r.get(key)
        if payload is None:
            return None
        # Sliding window — extend TTL on activity
        await r.expire(key, settings.session_ttl_seconds)
        return Session(**json.loads(payload))


async def prove_session(session_id: str) -> str:
    """Note that this session's person has just used a code or a passkey.
    Returns what their browser's proof cookie holds from now on."""
    session = await get_session(session_id)
    if session is None:
        return ""
    session = session._replace(proved_at=time.time(), by_provider=False)
    async with _redis() as r:
        # Only if it is still there: they may be signing out at this moment.
        kept = await r.set(
            f"{_SESSION_PREFIX}{session_id}",
            json.dumps(session._asdict()),
            ex=settings.session_ttl_seconds,
            xx=True,
        )
    return proof_of(session_id, session) if kept else ""


async def delete_session(session_id: str) -> None:
    async with _redis() as r:
        await r.delete(f"{_SESSION_PREFIX}{session_id}")


# ── OIDC PKCE state ───────────────────────────────────────────────────────────


async def store_pkce_state(
    state: str,
    code_verifier: str,
    invite_code: str = "",
    next_url: str = "",
    campaign_invite_code: str = "",
    browser: str = "",
    nonce: str = "",
    again_since: float | None = None,
) -> None:
    """Store PKCE state with a 10-minute TTL.

    ``invite_code`` is the instance-wide ``INVITE_CODE`` a caller may pass to
    ``/auth/login``. ``campaign_invite_code`` is the code from a ``/join/<code>``
    return path (#643): with ``INVITE_CODE`` set, a redeemable campaign invite
    is what lets a new player through the registration gate, and the callback
    has no other way to learn which invite they followed. ``browser`` is the
    sign-in cookie of the browser that started this, which the callback must
    present again. ``nonce`` is what the ID token must carry. ``again_since``:
    they are confirming who they are, and began at this time (#1148).
    """
    payload = json.dumps(
        {
            "code_verifier": code_verifier,
            "invite_code": invite_code,
            "next_url": next_url,
            "campaign_invite_code": campaign_invite_code,
            "browser": browser,
            "nonce": nonce,
            "again_since": again_since,
        }
    )
    async with _redis() as r:
        await r.setex(f"{_STATE_PREFIX}{state}", _PKCE_TTL, payload)


async def consume_pkce_state(state: str) -> dict | None:
    """Retrieve and atomically delete the PKCE state token.

    Returns None if the token is missing or expired.  Deleting before use
    prevents replay attacks — a second callback with the same state will fail.
    """
    key = f"{_STATE_PREFIX}{state}"
    async with _redis() as r:
        payload = await r.getdel(key)
    if payload is None:
        return None
    return json.loads(payload)


# ── Discord account linking tokens ────────────────────────────────────────────

_DISCORD_LINK_PREFIX = "discord_link:"
_DISCORD_LINK_DONE_PREFIX = "discord_link_done:"
_DISCORD_LINK_FAILED_PREFIX = "discord_link_failed:"
_DISCORD_LINK_TTL = 600  # 10 minutes — set by bot, consumed by /auth/link
_DISCORD_LINK_DONE_TTL = 900  # 15 minutes — set by /auth/link, consumed by bot poll


class DiscordAccount(NamedTuple):
    """The Discord account a linking token stands for."""

    user_id: str
    #: Their Discord username. Empty when an older bot stored the token.
    name: str = ""


def _discord_account(stored: str | None) -> DiscordAccount | None:
    if not stored:
        return None
    if not stored.startswith("{"):  # a bare id, stored before names were kept
        return DiscordAccount(stored)
    return DiscordAccount(**json.loads(stored))


async def store_discord_link_token(
    token: str, discord_user_id: str, discord_name: str = ""
) -> None:
    """Store a one-time linking token (called by the bot via POST /api/bot/linking-tokens)."""
    account = DiscordAccount(discord_user_id, discord_name)
    async with _redis() as r:
        await r.setex(
            f"{_DISCORD_LINK_PREFIX}{token}",
            _DISCORD_LINK_TTL,
            json.dumps(account._asdict()),
        )


async def read_discord_link_token(token: str) -> DiscordAccount | None:
    """The account behind a token, leaving the token usable. None if it is gone."""
    async with _redis() as r:
        return _discord_account(await r.get(f"{_DISCORD_LINK_PREFIX}{token}"))


async def consume_discord_link_token(token: str) -> DiscordAccount | None:
    """Atomically read and delete the token. Returns the account, or None if it is gone."""
    async with _redis() as r:
        return _discord_account(await r.getdel(f"{_DISCORD_LINK_PREFIX}{token}"))


async def store_discord_link_done(token: str, user_id: str) -> None:
    """Store the completion record so the bot can poll for success."""
    async with _redis() as r:
        await r.setex(
            f"{_DISCORD_LINK_DONE_PREFIX}{token}", _DISCORD_LINK_DONE_TTL, user_id
        )


async def consume_discord_link_done(token: str) -> str | None:
    """Atomically read and delete the completion record. Returns user_id str or None."""
    async with _redis() as r:
        return await r.getdel(f"{_DISCORD_LINK_DONE_PREFIX}{token}")


async def store_discord_link_failure(token: str, reason: str) -> None:
    """Record why a link attempt ended badly, for the bot's poller (#392).

    The bot polls a token until it is linked or the window closes, and had only
    two states to work with: linked, or not yet. So a *conflict* — this Discord
    account already belongs to another Wayside Table user — looked identical to
    "not clicked yet", and after ten minutes the player was DMed that their
    link had expired. It had not; it had been refused, for a reason no amount
    of running `/link` again would change.
    """
    async with _redis() as r:
        await r.setex(
            f"{_DISCORD_LINK_FAILED_PREFIX}{token}", _DISCORD_LINK_DONE_TTL, reason
        )


async def consume_discord_link_failure(token: str) -> str | None:
    """Atomically read and delete the failure record. Returns the reason or None."""
    async with _redis() as r:
        return await r.getdel(f"{_DISCORD_LINK_FAILED_PREFIX}{token}")


async def discord_link_token_pending(token: str) -> bool:
    """Is the one-time token still waiting to be used?

    Distinguishes "the player has not clicked yet" from "the token is gone" —
    which, with no completion and no failure recorded, means it expired.
    """
    async with _redis() as r:
        return bool(await r.exists(f"{_DISCORD_LINK_PREFIX}{token}"))
