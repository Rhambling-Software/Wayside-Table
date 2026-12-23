"""A recording's connection to its voice channel (#1614, D411).

A recording outlives any one connection. The receive library closes a sink when
the connection it came from ends, so each connection gets a :class:`Feed` of its
own over the recording's one sink, and only the recording closes the sink.

The library reconnects by itself after a short drop. This module says when it
has not managed to, and whether that was the network or a person.
"""

import asyncio
import logging
import time
from typing import Any

from discord.ext import voice_recv

log = logging.getLogger(__name__)

#: How long the library has to get its own connection back before the recording
#: stops waiting for it and joins again.
OWN_RECONNECT_SECONDS = 20.0
#: How long to wait for Discord to confirm the bot has left. Joining before it
#: does hands the new connection the old one's "you left" (discord.py's
#: ``VoiceConnectionState.disconnect``).
LEAVE_SECONDS = 5.0
#: Voice close codes that mean Discord let the bot go, rather than the link
#: failing: removed from the channel (or the channel deleted), call ended.
_LET_GO = (4014, 4022)


def _close_code(voice_client: Any) -> int | None:
    """The voice websocket's close code; None while it is open or unknown."""
    ws = getattr(getattr(voice_client, "_connection", None), "ws", None)
    code = getattr(getattr(ws, "ws", None), "close_code", None)
    return code if isinstance(code, int) else None


class RecordingVoiceClient(voice_recv.VoiceRecvClient):
    """Remembers whether Discord took the bot out of the channel."""

    #: Discord said the bot is no longer in the channel, unasked, and its voice
    #: link had not failed first. A lost main connection can look the same, so
    #: the cog weighs that too before calling it a person's doing.
    put_out = False

    async def on_voice_state_update(self, data) -> None:
        if data.get("channel_id") is None:
            asked = getattr(self._connection, "_expecting_disconnect", False)
            code = _close_code(self)
            if not asked and (code is None or code in _LET_GO):
                self.put_out = True
        await super().on_voice_state_update(data)


class Feed(voice_recv.AudioSink):
    """One connection's audio, passed on to the recording's sink.

    Deliberately not registered as the sink's parent: the library cleans up a
    sink's children with it, from a thread of its own, and an old connection
    going away must not close the tracks a new one is writing.
    """

    def __init__(self, sink: Any) -> None:
        super().__init__()
        self.sink = sink
        self.ended_at: float | None = None

    def wants_opus(self) -> bool:
        return self.sink.wants_opus()

    def write(self, user, data) -> None:
        if self.ended_at is None:
            self.sink.write(user, data)

    def cleanup(self) -> None:
        # Also run by the base class's __del__, which may follow a failed init.
        if getattr(self, "ended_at", None) is None:
            self.ended_at = time.monotonic()


def listen(voice_client: Any, sink: Any) -> Feed:
    feed = Feed(sink)
    voice_client.listen(feed)
    return feed


def is_up(voice_client: Any) -> bool:
    """Whether the link carries audio now. The library still calls itself
    connected while it waits to retry, so its websocket is asked too."""
    return bool(voice_client.is_connected()) and _close_code(voice_client) is None


async def drop(voice_client: Any) -> None:
    """Let go of a connection that is already lost, without the half minute the
    library gives a goodbye. Never raises."""
    state = getattr(voice_client, "_connection", None)
    runner = getattr(state, "_runner", None)
    if isinstance(runner, asyncio.Task):
        # Asleep between retries, it would wake later and join again.
        runner.cancel()
    try:
        await asyncio.wait_for(voice_client.disconnect(force=True), LEAVE_SECONDS)
    except Exception as exc:  # noqa: BLE001
        log.info("Letting go of a lost voice connection: %s", exc or type(exc).__name__)
