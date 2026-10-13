"""What the configured bot says it can do (#736, lane 10 §3.7).

The bot's ``GET /identity`` carries a ``features`` list — ``"dm"`` and friends — and
this is the one place the backend reads it. A new *kind* of work for the bot is
offered only to a bot that says it handles it:

* a ``notification_dm`` event sent to an older bot is harmless to the bot (it
  logs an unknown event type and drops it) but it is a message somebody was
  promised and never got, and the delivery row claimed for it would say it
  went;
* HOME-6's DM column (D36) must not appear for a bot that cannot send one.

**The answer is cached per process**, because the settings page and every
notification delivery ask it. A positive answer is kept for
:data:`_FRESH_FOR` and then re-asked; while the bot is unreachable the last
answer it gave stands, so a bot restarting does not switch everyone's DMs off
for a minute. A process that has never heard from the bot knows nothing, and
says so with ``None`` rather than guessing either way.

An older bot's ``404`` on ``/identity``, or a ``200`` with no ``features``, is
a definite *none*: that bot predates every feature on the list.
"""

from __future__ import annotations

import logging
import time

from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

#: The bot can deliver ``notification_dm`` events.
FEATURE_DM = "dm"
#: The bot runs Test the bot's ``POST /record/test`` (D124, #824). An older
#: bot answers that with a 404, which ``app.routers.recording_tests`` turns
#: into a 409; this lets page 7a say so before anyone starts a test.
FEATURE_RECORD_TEST = "record_test"
#: The bot posts an ``rsvp_nudge`` event: a line naming who has not answered
#: "Are you in?", with the answer reactions on it (#1158, D302, D303). An older
#: bot logs an unknown event type and drops it, which for a message the GM was
#: told went out is a lie; so it is offered only to a bot that lists this.
FEATURE_RSVP_NUDGE = "rsvp_nudge"

#: How long a definite answer is trusted before the bot is asked again.
_FRESH_FOR = 300.0
#: How long to wait before asking an unreachable bot again.
_RETRY_AFTER = 30.0

#: ``bot_url -> (features or None, fresh_until)``. Keyed by URL so an admin
#: pointing the server at a different bot is not answered from the old one.
_cache: dict[str, tuple[frozenset[str] | None, float]] = {}


def reset_cache() -> None:
    """Forget every cached answer. For tests."""
    _cache.clear()


async def _fetch(bot_url: str, bot_key: str) -> frozenset[str] | None:
    """Ask the bot. ``None`` when it could not be asked (down, wrong key)."""
    import httpx

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{bot_url.rstrip('/')}/identity",
                headers={"X-Bot-Key": bot_key},
                timeout=5.0,
            )
    except httpx.HTTPError as exc:
        logger.info("Could not ask the bot what it can do: %s", type(exc).__name__)
        return None
    if resp.status_code == 404:
        return frozenset()
    if resp.status_code != 200:
        # 401 is a key mismatch, which Admin's identity check reports; here it
        # is just "cannot tell".
        return None
    try:
        features = resp.json().get("features") or []
    except ValueError:
        return None
    return frozenset(str(f) for f in features if isinstance(f, str))


async def bot_features(db: AsyncSession) -> frozenset[str] | None:
    """The configured bot's features, or ``None`` if nothing is known.

    An empty set when no bot is configured at all: there is nothing there to
    have features.
    """
    from app.services import settings_service

    bot_url = await settings_service.get_bot_url(db)
    bot_key = await settings_service.get_bot_api_key(db)
    if not bot_url or not bot_key:
        return frozenset()

    now = time.monotonic()
    cached = _cache.get(bot_url)
    if cached is not None and cached[1] > now:
        return cached[0]

    fetched = await _fetch(bot_url, bot_key)
    if fetched is not None:
        _cache[bot_url] = (fetched, now + _FRESH_FOR)
        return fetched
    # Unreachable: keep whatever it last said, and ask again soon.
    last = cached[0] if cached is not None else None
    _cache[bot_url] = (last, now + _RETRY_AFTER)
    return last


async def bot_can(db: AsyncSession, feature: str) -> bool:
    """Whether the configured bot has said it can do *feature*."""
    features = await bot_features(db)
    return features is not None and feature in features
