"""What a transcription could not transcribe, and when that is too much (#1609).

With voice detection on, a recording is sent as many short clips, and one the
speech server refuses is left out rather than ending the session (#347). This
keeps the count for the whole session: clips differ in length and players in how
much they say, so the measure is seconds of speech across every track. One quiet
player with one bad clip out of three is not an outage, and a hundred lost clips
of a talkative one are not a detail.

Nothing here holds a word anyone said, or who said it.
"""

import logging

log = logging.getLogger(__name__)

#: More of the session's speech lost than this, and the run fails.
MAX_LOST_SHARE = 0.25

#: One lost clip shorter than this never fails a run that heard anything else:
#: in a short recording it can be a large share and still be one bad clip.
ONE_CLIP_SECONDS = 30.0

#: This many clips failing in a row is a server that is down. Each is tried
#: several times, so going on would send hundreds of requests to no purpose.
FAILED_IN_A_ROW = 20

#: How many of the lost clips' times are kept with the session.
SPANS_KEPT = 50


class TooMuchLost(RuntimeError):
    """Too much of the recording could not be transcribed to call it one."""


class TranscriptionLosses:
    """The clips of one session: how many were sent, and which came back empty."""

    def __init__(self) -> None:
        self.clips = 0
        self.speech_seconds = 0.0
        self.skipped: list[tuple[float, float]] = []
        self._labels: list[str] = []
        self._in_a_row = 0

    @property
    def lost_seconds(self) -> float:
        return sum(end - start for start, end in self.skipped)

    def sending(self, spans: list[tuple[float, float]]) -> None:
        """A track's clips are about to be sent."""
        self.clips += len(spans)
        self.speech_seconds += sum(end - start for start, end in spans)

    def heard(self) -> None:
        self._in_a_row = 0

    def lost(
        self, label: str, start: float, end: float, *, same_request: bool = False
    ) -> None:
        """A clip was given up on. Raises when the server looks to be down, which
        is counted in requests: *same_request* is a clip that went with the last
        one (#1150)."""
        self.skipped.append((start, end))
        if label not in self._labels:
            self._labels.append(label)
        if same_request:
            return
        self._in_a_row += 1
        if self._in_a_row >= FAILED_IN_A_ROW:
            raise self._refusal()

    def judge(self) -> None:
        """Raise when what was lost is too much; say what it was otherwise."""
        if not self.skipped:
            return
        lost = self.lost_seconds
        share = lost / self.speech_seconds if self.speech_seconds else 1.0
        one_short_clip = (
            len(self.skipped) == 1 and self.clips > 1 and lost < ONE_CLIP_SECONDS
        )
        if share > MAX_LOST_SHARE and not one_short_clip:
            raise self._refusal()
        log.warning(
            "%d of %d speech clip(s) could not be transcribed: %.1fs of speech is "
            "missing (%.1f%% of the %.1fs sent). Clips: %s",
            len(self.skipped),
            self.clips,
            lost,
            100 * share,
            self.speech_seconds,
            ", ".join(f"{a:.1f}-{b:.1f}" for a, b in self.skipped[:20]),
        )

    def as_record(self) -> dict | None:
        """What the session keeps, for its GM. None when nothing was lost."""
        if not self.skipped:
            return None
        return {
            "clips": len(self.skipped),
            "seconds": round(self.lost_seconds, 1),
            "speech_seconds": round(self.speech_seconds, 1),
            "spans": [
                [round(start, 1), round(end, 1)]
                for start, end in sorted(self.skipped)[:SPANS_KEPT]
            ],
        }

    def _refusal(self) -> TooMuchLost:
        return TooMuchLost(
            f"Transcription failed for {len(self.skipped)} of {self.clips} speech "
            f"clips on {', '.join(repr(name) for name in self._labels)}. Refusing "
            f"to build a transcript that is missing {self.lost_seconds:.0f}s of "
            "speech — check the Whisper service."
        )
