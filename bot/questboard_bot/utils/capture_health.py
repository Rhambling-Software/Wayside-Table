"""Is the audio we are capturing actually audio? (#1492 follow-up)

Session 18 (2 Dec 2026) recorded 94 minutes of noise and nothing said so until
the transcript came back as junk: about 40% of every speaker's packets failed
to decode, and the vocolboy voice-recv fork turned the undecryptable ones into
"audio". The rdphillips7 fork (#1497) fails safe instead — a packet it cannot
decrypt becomes silence — but silence where people were talking is just as
lost, only quieter. Either way the failure is visible in counters long before
anyone reads a transcript, and this module turns those counters into a yes or
no a GM can act on while the table is still sitting there.

Three counters go in:

* the sink's own, per speaker: packets handed to it and packets the Opus
  decoder refused (``PerUserPCMSink._stats``);
* the receive layer's, for the whole recording (rdphillips7's
  ``AudioReader.health()``): transport packets that failed to decrypt
  (``crypto_errors``) and packets whose DAVE end-to-end layer failed
  (``dave_failures``). Neither reaches the sink with a speaker attached —
  a DAVE failure is handed on with no member — so they cannot be counted
  per person, only per recording.

A packet counts as *undecodable* if any of those three refused it. The ratio is
undecodable over everything that arrived. A healthy recording sits at zero or
very near it (a handful of DAVE failures while keys settle at the join, a
reconnect's worth of crypto errors); session 18 was at 0.4.

Nothing here touches audio or names. It is counters in, a small dict out.
"""

from __future__ import annotations

import inspect
import time
from collections import deque
from typing import Any, Callable

#: At or above this share of undecodable packets the audio is called damaged.
#: The failure that prompted this was 0.4. A healthy prod test on 2026-12-04
#: lost about 0.1, all at the join, so the bar is a fifth, and the join itself
#: is left out (``SETTLE_PACKETS``, ``SETTLE_SECONDS``).
DAMAGED_RATIO = 0.20

#: Each speaker's first packets are not judged: about three seconds, while the
#: stream's encryption keys settle.
SETTLE_PACKETS = 150

#: The receive layer's counters are not per speaker, so its settling is left
#: out by taking a baseline this long after the first live check.
SETTLE_SECONDS = 5.0

#: Fewer packets than this (about ten seconds of one person talking, at 50 a
#: second) is too little to judge: the first seconds after a join are when DAVE
#: keys are still settling, and a ratio over thirty packets says nothing.
MIN_PACKETS = 500

#: The live check looks at the most recent stretch of the recording, not the
#: whole of it, so audio that breaks forty minutes in — a key change when
#: someone joins — shows within a minute instead of being averaged away.
LIVE_WINDOW_SECONDS = 60.0


def receive_health(voice_client: Any) -> dict | None:
    """The receive layer's counters, or None when it has none to give.

    ``AudioReader.health()`` is the rdphillips7 fork's (0.5.4a). The reader is a
    private attribute of the voice client, and the older fork has no such
    method; both are read defensively so a missing counter costs the check its
    receive half, never the recording.
    """
    reader = getattr(voice_client, "_reader", None)
    health = getattr(reader, "health", None)
    if not callable(health):
        return None
    try:
        counters = health()
    except Exception:  # noqa: BLE001 — a diagnostic must never break a recording
        return None
    if inspect.iscoroutine(counters):
        # Not a reader we know: close it rather than leave it never awaited.
        counters.close()
        return None
    return counters if isinstance(counters, dict) else None


def _int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def settled_receive(receive: dict | None, baseline: dict | None) -> dict | None:
    """*receive* less the counts already there at *baseline*, never below 0."""
    if receive is None or not baseline:
        return receive
    return {
        key: max(0, _int(value) - _int(baseline.get(key)))
        if key in ("decrypt_ok", "crypto_errors", "key_resyncs", "dave_failures")
        else value
        for key, value in receive.items()
    }


def totals(sink_stats: dict[int, list], receive: dict | None) -> tuple[int, int]:
    """``(packets, undecodable)`` across the whole recording so far."""
    packets = sum(_int(s[0]) for s in sink_stats.values())
    undecodable = sum(_int(s[1]) for s in sink_stats.values())
    if receive:
        lost = _int(receive.get("crypto_errors")) + _int(receive.get("dave_failures"))
        # Neither of these ever reached the sink, so they are added to both
        # sides: they arrived, and they could not be decoded.
        packets += lost
        undecodable += lost
    return packets, undecodable


def _ratio(packets: int, undecodable: int) -> float:
    return (undecodable / packets) if packets else 0.0


def assess(
    sink_stats: dict[int, list], receive: dict | None, baseline: dict | None = None
) -> dict:
    """The verdict on a whole recording, at its stop.

    ``damaged`` when the recording overall, or any one speaker with enough
    packets to judge, is at or above :data:`DAMAGED_RATIO`. One speaker is
    enough: a single person's broken stream is a transcript with their half of
    the conversation missing, which is worth a GM's eye even when everyone else
    came through.

    ``speakers`` maps each speaker's Discord id (a string, as everywhere else
    on the wire) to their own counts; ``damaged_speakers`` lists the ids that
    crossed the line on their own.
    """
    receive = settled_receive(receive, baseline)
    packets, undecodable = totals(sink_stats, receive)
    ratio = _ratio(packets, undecodable)
    speakers: dict[str, dict] = {}
    damaged_speakers: list[str] = []
    for uid, stats in sink_stats.items():
        total, errors = _int(stats[0]), _int(stats[1])
        speakers[str(uid)] = {"packets": total, "undecodable": errors}
        if total >= MIN_PACKETS and _ratio(total, errors) >= DAMAGED_RATIO:
            damaged_speakers.append(str(uid))
    overall = packets >= MIN_PACKETS and ratio >= DAMAGED_RATIO
    result = {
        "packets": packets,
        "undecodable": undecodable,
        "undecodable_ratio": round(ratio, 4),
        "damaged": bool(overall or damaged_speakers),
        "damaged_speakers": sorted(damaged_speakers),
        "speakers": speakers,
    }
    if receive is not None:
        result["receive"] = {
            key: _int(receive.get(key))
            for key in ("decrypt_ok", "crypto_errors", "key_resyncs", "dave_failures")
        }
    return result


class LiveHealth:
    """The same question asked of the last minute, every status tick.

    The status publisher rebuilds the live payload every two seconds; each call
    to :meth:`check` records the running totals and answers over the samples
    no older than :data:`LIVE_WINDOW_SECONDS`. Bounded: at one sample per tick
    the deque holds about thirty entries.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._samples: deque[tuple[float, int, int]] = deque()
        self._started: float | None = None
        #: The receive counters once the join has settled; :func:`assess`
        #: subtracts them at the stop.
        self.receive_baseline: dict | None = None

    def restart(self, sink_stats: dict[int, list]) -> None:
        """Judge from here on: a new voice connection counts from zero, and has
        its own settling in (D411)."""
        self._started = None
        self.receive_baseline = None
        self._samples.clear()
        self._samples.append((self._clock(), *totals(sink_stats, None)))

    def check(self, sink_stats: dict[int, list], receive: dict | None) -> dict:
        now = self._clock()
        if self._started is None:
            self._started = now
        if (
            self.receive_baseline is None
            and receive is not None
            and now - self._started >= SETTLE_SECONDS
        ):
            self.receive_baseline = dict(receive)
        receive = settled_receive(receive, self.receive_baseline)
        packets, undecodable = totals(sink_stats, receive)
        self._samples.append((now, packets, undecodable))
        while len(self._samples) > 1 and now - self._samples[0][0] > LIVE_WINDOW_SECONDS:
            self._samples.popleft()
        _, first_packets, first_undecodable = self._samples[0]
        if len(self._samples) > 1:
            window_packets = packets - first_packets
            window_undecodable = undecodable - first_undecodable
        else:
            # The first tick: everything so far is the window.
            window_packets, window_undecodable = packets, undecodable
        ratio = _ratio(window_packets, window_undecodable)
        return {
            "damaged": window_packets >= MIN_PACKETS and ratio >= DAMAGED_RATIO,
            "undecodable_ratio": round(ratio, 4),
        }
