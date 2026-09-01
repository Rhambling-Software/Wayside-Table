"""48 kHz stereo → 16 kHz mono, in the capture path (#176).

The sink used to stream Discord's native 48 kHz stereo to disk and hand the
result to FFmpeg after the recording stopped. That is 192 kB/s per speaker —
4.15 GB for a six-hour session, which is what pushed the raw tracks past WAV's
4 GB size field and forced them headerless in #321. Doing the conversion as the
audio arrives cuts it 6× and removes the post-stop pass entirely.

**Why this is not two lines of `audioop`.** #176 proposed exactly that, and it
is quietly wrong: `audioop.ratecv` interpolates without an anti-aliasing
filter, so everything above the output's 8 kHz Nyquist limit folds back into
the speech band instead of being removed. Measured on a 12 kHz tone, `ratecv`
produced a spurious 4 kHz component at **6000** magnitude — essentially full
amplitude — where FFmpeg's resampler left 0.3. Speech has real energy above
8 kHz in sibilants and fricatives, so the naive version would lay phantom tones
under every voice and feed them to Whisper, with nothing anywhere reporting a
problem.

So this filters properly first: a windowed-sinc low-pass, then take every third
sample. ``test_resample.py`` holds that 12 kHz measurement as the acceptance
criterion, in exactly the form that caught it.
"""

import numpy as np

# Discord voice is always 48 kHz stereo s16le; Whisper wants 16 kHz mono.
INPUT_RATE = 48_000
OUTPUT_RATE = 16_000
DECIMATION = INPUT_RATE // OUTPUT_RATE  # 3

# Cutoff sits below the 8 kHz output Nyquist with room for the filter's
# transition band. 7.0 kHz keeps everything speech-intelligible — Whisper's own
# feature extraction tops out around there — while giving 1 kHz to roll off in.
CUTOFF_HZ = 7_000.0
TRANSITION_HZ = 1_000.0

# Hamming needs roughly 3.3 / (transition / rate) taps for its ~53 dB stopband.
# Forced odd so the filter is symmetric about a whole sample and the group
# delay is an exact integer — a half-sample delay would smear the cross-speaker
# alignment that the whole recording design rests on (#320).
_ntaps = int(np.ceil(3.3 / (TRANSITION_HZ / INPUT_RATE)))
NUM_TAPS = _ntaps + 1 if _ntaps % 2 == 0 else _ntaps


def _design_lowpass() -> np.ndarray:
    """A Hamming-windowed sinc low-pass, normalised to unity DC gain."""
    n = np.arange(NUM_TAPS) - (NUM_TAPS - 1) / 2.0
    # np.sinc(x) is sin(pi x)/(pi x), so the argument is the normalised cutoff.
    taps = np.sinc(2.0 * CUTOFF_HZ / INPUT_RATE * n) * np.hamming(NUM_TAPS)
    return (taps / taps.sum()).astype(np.float64)


_TAPS = _design_lowpass()


class Downsampler:
    """Streaming 48 kHz stereo → 16 kHz mono converter for one speaker.

    Stateful on purpose: the filter needs the tail of the previous frame to
    produce continuous output, and a per-frame reset would put a discontinuity
    at every 20 ms boundary — 50 clicks a second.

    One instance per speaker. Not thread-safe, which is fine: the sink's
    ``write`` is called from a single voice-receive thread per speaker.
    """

    __slots__ = ("_tail", "_phase")

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        """Drop the filter history.

        Called when a gap is padded with silence. Without it the first frame
        after a gap is convolved against samples from before it — audio from
        minutes ago bleeding in for a few milliseconds. Inaudible, but it is
        the kind of wrongness that is free to avoid.
        """
        self._tail = np.zeros(NUM_TAPS - 1, dtype=np.float64)
        self._phase = 0

    def process(self, pcm_stereo: bytes) -> bytes:
        """Convert one chunk of 48 kHz stereo s16le to 16 kHz mono s16le."""
        if not pcm_stereo:
            return b""

        # Truncate at both levels, in this order. A partial *byte* pair makes
        # frombuffer raise outright; a partial *sample* pair would swap the
        # channels for every sample after it. Neither can be allowed to reach
        # the reshape below.
        usable = len(pcm_stereo) - (len(pcm_stereo) % 2)
        if usable == 0:
            return b""
        samples = np.frombuffer(pcm_stereo, dtype="<i2", count=usable // 2)
        if samples.size % 2:
            samples = samples[:-1]
        if samples.size == 0:
            return b""

        # Downmix. float64 throughout: at 16-bit input the filter's error is
        # far below the quantisation step, so the only rounding is the final one.
        mono = samples.reshape(-1, 2).mean(axis=1)

        # Prepend the previous tail so 'valid' convolution yields exactly one
        # output per new input sample, with no edge effects.
        buf = np.concatenate((self._tail, mono))
        filtered = np.convolve(buf, _TAPS, mode="valid")
        self._tail = buf[-(NUM_TAPS - 1) :] if NUM_TAPS > 1 else buf[:0]

        # Decimate, carrying the phase across chunks. Discord's 20 ms frames are
        # 960 samples and divide evenly by 3, but a short or resumed frame must
        # not shift every subsequent sample by a third of a period.
        picked = filtered[self._phase :: DECIMATION]
        consumed = filtered.size - self._phase
        self._phase = (-consumed) % DECIMATION

        if picked.size == 0:
            return b""
        return np.clip(np.rint(picked), -32768, 32767).astype("<i2").tobytes()


def silence_frame_bytes(milliseconds: float) -> int:
    """Bytes of 16 kHz mono silence covering *milliseconds*."""
    return int(OUTPUT_RATE * milliseconds / 1000.0) * 2
