"""Nothing leaves the process while the seed runs.

The seed writes rows and nothing else. Dev carries real people's accounts, so
an email, a Discord message, a queued Celery task or a call to the AI server
made on the seed's behalf would reach somebody who never asked for it. Rather
than trusting that no code path the seed touches can do any of that, every
door out is replaced with one that raises while the seed runs:

* **email** — ``smtplib.SMTP`` and ``smtplib.SMTP_SSL`` (the only SMTP client
  the backend uses: ``app/notifications/email.py`` and the recap/test email
  tasks);
* **the bot** — ``publish_bot_event`` and ``publish_bot_event_async`` (the
  ``qb:bot:events`` stream publisher) and, underneath them, every Redis
  command, since the stream is Redis; the bot's HTTP endpoint is covered by
  the HTTP wire below;
* **Celery** — ``Task.apply_async`` (``delay`` is a call to it),
  ``Signature.apply_async`` and ``Celery.send_task``;
* **the AI and Whisper, Discord webhooks, anything HTTP** — ``httpx.Client.send``
  and ``httpx.AsyncClient.send`` (every provider client in ``app/providers``
  and ``app/services/llm_service.py`` goes through httpx) and
  ``urllib.request.urlopen``.

A tripped wire records what was attempted and raises
:class:`TripwireTripped`, which aborts the seed and rolls its transaction back.
The seed completes with every wire armed; ``SeedReport.tripwire_attempts`` is
the evidence, and ``tests/test_demo_seed.py`` asserts it is empty.

The database is not a door out: asyncpg speaks to Postgres over its own
socket and is untouched.
"""

from __future__ import annotations

import contextlib
import smtplib
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator


class TripwireTripped(RuntimeError):
    """Something tried to leave the process while the seed was running."""


@dataclass
class Tripwires:
    """What was armed, and every attempt that hit a wire."""

    armed: list[str] = field(default_factory=list)
    attempts: list[str] = field(default_factory=list)

    def trip(self, name: str) -> Callable[..., Any]:
        """A replacement for *name* that records the attempt and raises."""

        def _tripped(*args: Any, **kwargs: Any) -> Any:
            self.attempts.append(name)
            raise TripwireTripped(
                f"The demo seed tried to use {name}. Nothing may leave the "
                "process while it runs; this is a bug in the seed."
            )

        return _tripped

    def async_trip(self, name: str) -> Callable[..., Any]:
        """As :meth:`trip`, for a coroutine method."""

        async def _tripped(*args: Any, **kwargs: Any) -> Any:
            self.attempts.append(name)
            raise TripwireTripped(
                f"The demo seed tried to use {name}. Nothing may leave the "
                "process while it runs; this is a bug in the seed."
            )

        return _tripped


def _targets() -> list[tuple[object, str, str, bool]]:
    """``(owner, attribute, label, is_async)`` for every door out.

    Imported here rather than at module level so that importing this module
    never imports the app (and its settings) by itself.
    """
    import httpx
    import redis
    import redis.asyncio
    import redis.asyncio.client
    import redis.client
    from celery import Celery
    from celery.app.task import Task
    from celery.canvas import Signature

    from app.services import bot_pubsub

    return [
        (smtplib.SMTP, "__init__", "smtplib.SMTP (email)", False),
        (smtplib.SMTP_SSL, "__init__", "smtplib.SMTP_SSL (email)", False),
        (
            bot_pubsub,
            "publish_bot_event",
            "bot_pubsub.publish_bot_event (qb:bot:events)",
            False,
        ),
        (
            bot_pubsub,
            "publish_bot_event_async",
            "bot_pubsub.publish_bot_event_async (qb:bot:events)",
            True,
        ),
        (redis.Redis, "execute_command", "redis.Redis (bot stream)", False),
        (redis.client.Pipeline, "execute", "redis pipeline (bot stream)", False),
        (
            redis.asyncio.Redis,
            "execute_command",
            "redis.asyncio.Redis (bot stream)",
            True,
        ),
        (
            redis.asyncio.client.Pipeline,
            "execute",
            "redis.asyncio pipeline (bot stream)",
            True,
        ),
        (Task, "apply_async", "Celery Task.apply_async / delay", False),
        (Signature, "apply_async", "Celery Signature.apply_async", False),
        (Celery, "send_task", "Celery.send_task", False),
        (httpx.Client, "send", "httpx.Client (AI, Whisper, bot HTTP)", False),
        (
            httpx.AsyncClient,
            "send",
            "httpx.AsyncClient (AI, Whisper, bot HTTP)",
            True,
        ),
        (urllib.request, "urlopen", "urllib.request.urlopen", False),
    ]


@contextlib.contextmanager
def armed() -> Iterator[Tripwires]:
    """Arm every wire for the duration of the block, and always disarm."""
    wires = Tripwires()
    originals: list[tuple[object, str, object]] = []
    try:
        for owner, attribute, label, is_async in _targets():
            originals.append((owner, attribute, getattr(owner, attribute)))
            replacement = wires.async_trip(label) if is_async else wires.trip(label)
            setattr(owner, attribute, replacement)
            wires.armed.append(label)
        yield wires
    finally:
        for owner, attribute, original in reversed(originals):
            setattr(owner, attribute, original)
