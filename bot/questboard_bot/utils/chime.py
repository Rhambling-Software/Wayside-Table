"""Soft tones the bot plays in the voice channel (#1502).

* **Ready**: two rising notes, once the bot holds the voice channel's
  encryption keys. To be heard at all the bot must encrypt with the same keys
  it needs to decrypt everyone else, so hearing the chime means what is said
  from then on is recorded. On prod, 2026-12-04, a test lost its first twenty
  seconds to keys that hadn't arrived yet; the chime comes when they have.
* **Stopped**: the same two notes falling.
* **Trouble**: two low notes, twice, when the audio stops decoding partway
  through. The text post beside it is the reliable half: a bot that has lost
  its keys may not be heard either.

Generated here, never shipped as a file: the repository holds no audio but
the synthetic evaluation fixtures (CLAUDE.md), and a sine with a fade is a few
lines. Discord takes 48 kHz 16-bit stereo PCM in 20 ms frames.

A tone is a cue, never a gate: nothing about starting or stopping a recording
waits on one playing, and a bot without the Speak permission just records
without them.
"""

from __future__ import annotations

import asyncio
import io
import logging
from typing import Any

import numpy as np

log = logging.getLogger(__name__)

RATE = 48_000
#: Quiet: a cue under the conversation, not over it.
GAIN = 0.12
_FRAME_BYTES = 3_840  # 20 ms of 48 kHz stereo s16le

#: How long to wait for the keys before saying so in text instead.
KEYS_TIMEOUT_SECONDS = 30.0
_KEYS_POLL_SECONDS = 0.25


def _note(freq: float, seconds: float, gain: float = GAIN) -> np.ndarray:
    n = int(RATE * seconds)
    t = np.arange(n) / RATE
    wave = np.sin(2 * np.pi * freq * t)
    # A soft bell: quick rise, gentle exponential decay, no click at either end.
    attack = min(n, int(RATE * 0.01))
    env = np.exp(-3.0 * t / seconds)
    env[:attack] *= np.linspace(0.0, 1.0, attack)
    env[-attack:] *= np.linspace(1.0, 0.0, attack)
    return wave * env * gain


def _silence(seconds: float) -> np.ndarray:
    return np.zeros(int(RATE * seconds))


def _pcm(mono: np.ndarray) -> bytes:
    samples = np.clip(mono, -1.0, 1.0)
    ints = (samples * 32767).astype("<i2")
    stereo = np.repeat(ints, 2)  # L and R the same
    data = stereo.tobytes()
    pad = (-len(data)) % _FRAME_BYTES
    return data + b"\x00" * pad


# E5 and A5: a rising fourth reads as "on", falling as "off".
_E5, _A5 = 659.25, 880.0
# A low falling minor third, twice: unmistakably not the ready chime.
_B3, _GS3 = 246.94, 207.65


def ready_pcm() -> bytes:
    return _pcm(np.concatenate([_note(_E5, 0.18), _silence(0.02), _note(_A5, 0.32)]))


def stopped_pcm() -> bytes:
    return _pcm(np.concatenate([_note(_A5, 0.18), _silence(0.02), _note(_E5, 0.32)]))


def trouble_pcm() -> bytes:
    pair = [_note(_B3, 0.22, GAIN * 1.3), _silence(0.03), _note(_GS3, 0.32, GAIN * 1.3)]
    return _pcm(np.concatenate([*pair, _silence(0.25), *pair]))


def keys_ready(voice_client: Any) -> bool:
    """Whether the bot can encrypt in this voice channel yet (discord.py's
    ``can_encrypt``: a DAVE session that has its keys). Read defensively; a
    discord.py without it reads as not ready, and the caller's timeout then
    speaks in text instead."""
    state = getattr(voice_client, "_connection", None)
    try:
        return bool(getattr(state, "can_encrypt", False))
    except Exception:  # noqa: BLE001
        return False


async def wait_for_keys(
    voice_client: Any,
    timeout: float = KEYS_TIMEOUT_SECONDS,
    poll: float = _KEYS_POLL_SECONDS,
) -> bool:
    """True once the keys are there; False after *timeout* seconds without."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        if keys_ready(voice_client):
            return True
        if loop.time() >= deadline:
            return False
        await asyncio.sleep(poll)


async def play(voice_client: Any, pcm: bytes, *, timeout: float = 5.0) -> bool:
    """Play *pcm* and wait for it to finish. False when it could not play —
    not connected, already playing, no Speak permission — and never raises."""
    import discord

    try:
        if not voice_client.is_connected() or voice_client.is_playing():
            return False
        loop = asyncio.get_running_loop()
        done = asyncio.Event()

        def _after(error: Exception | None) -> None:
            if error is not None:
                log.info("A chime did not finish playing: %s", error)
            loop.call_soon_threadsafe(done.set)

        voice_client.play(discord.PCMAudio(io.BytesIO(pcm)), after=_after)
        await asyncio.wait_for(done.wait(), timeout)
        return True
    except Exception as exc:  # noqa: BLE001 — a cue must never break a recording
        log.info("Could not play a chime: %s", exc)
        return False
