"""In-capture 48 kHz stereo → 16 kHz mono conversion (#176).

The test that matters here is the aliasing one. #176 proposed doing this with
`audioop.ratecv`, which interpolates without an anti-aliasing filter: measured
on a 12 kHz tone it produced a spurious 4 kHz component at 6000 magnitude,
where FFmpeg left 0.3. Nothing would have reported that — the files would be
the right size and format, and every existing test would pass, while Whisper
received phantom tones under every voice.

So the acceptance criterion is kept in the exact form that caught it.
"""

import array
import math
import struct

import pytest

from questboard_bot.utils.resample import (
    DECIMATION,
    Downsampler,
    INPUT_RATE,
    NUM_TAPS,
    OUTPUT_RATE,
)


def stereo_tone(freq, dur=0.5, amp=12000, rate=INPUT_RATE):
    """A 48 kHz stereo s16le tone."""
    n = int(rate * dur)
    out = bytearray()
    for i in range(n):
        v = int(amp * math.sin(2 * math.pi * freq * i / rate))
        out += struct.pack("<hh", v, v)
    return bytes(out)


def rms(pcm_mono):
    samples = array.array("h")
    samples.frombytes(pcm_mono)
    if not samples:
        return 0.0
    return math.sqrt(sum(float(s) * s for s in samples) / len(samples))


def magnitude_at(pcm_mono, freq, rate=OUTPUT_RATE):
    """Goertzel magnitude of *freq*, normalised by length."""
    samples = array.array("h")
    samples.frombytes(pcm_mono)
    n = len(samples)
    if n == 0:
        return 0.0
    k = 2 * math.cos(2 * math.pi * freq / rate)
    s1 = s2 = 0.0
    for x in samples:
        s0 = x + k * s1 - s2
        s2, s1 = s1, s0
    return math.sqrt(abs(s1 * s1 + s2 * s2 - k * s1 * s2)) / n


# ── The acceptance criterion ──────────────────────────────────────────────────


def test_content_above_nyquist_is_removed_not_folded_into_speech():
    """The whole reason this module exists rather than two lines of audioop.

    A 12 kHz tone is above the 16 kHz stream's 8 kHz Nyquist limit. Filtered,
    it disappears. Merely decimated, it reappears at |12000 - 16000| = 4 kHz,
    right in the middle of the speech band, at close to full amplitude.
    """
    out = Downsampler().process(stereo_tone(12_000))

    assert magnitude_at(out, 4_000) < 200, (
        "12 kHz folded back to 4 kHz — the low-pass is not doing its job, and "
        "every sibilant in the recording is now a phantom tone under the voices"
    )
    assert rms(out) < 500, "content above Nyquist should be attenuated, not passed"


def test_speech_band_content_survives_intact():
    """The filter must not be so aggressive that it eats the actual audio."""
    src = stereo_tone(1_000)
    out = Downsampler().process(src)

    assert rms(out) > 7_000, "a 1 kHz tone should pass essentially untouched"
    assert magnitude_at(out, 1_000) > 0.4


@pytest.mark.parametrize("freq", [300, 1_000, 3_000, 6_000])
def test_the_whole_speech_band_passes(freq):
    out = Downsampler().process(stereo_tone(freq))
    assert rms(out) > 6_000, f"{freq} Hz was attenuated; it is in-band"


@pytest.mark.parametrize("freq", [10_000, 12_000, 16_000, 20_000])
def test_everything_above_the_band_is_rejected(freq):
    out = Downsampler().process(stereo_tone(freq))
    assert rms(out) < 800, f"{freq} Hz survived; it can only alias"


# ── Format and rate ───────────────────────────────────────────────────────────


def test_output_is_a_third_the_samples_and_half_the_channels():
    """6x fewer bytes: 2x from mono, 3x from the rate."""
    src = stereo_tone(1_000, dur=1.0)
    out = Downsampler().process(src)

    assert len(src) == INPUT_RATE * 2 * 2
    assert len(out) == pytest.approx(OUTPUT_RATE * 1 * 2, rel=0.01)
    assert len(src) / len(out) == pytest.approx(6.0, rel=0.01)


def test_a_20ms_discord_frame_yields_exactly_one_20ms_output_frame():
    """960 stereo samples in, 320 mono samples out — no drift, ever.

    The timeline arithmetic assumes a fixed bytes-per-second. If a frame ever
    produced 319 or 321 samples the tracks would drift apart over hours, which
    is precisely the failure #320 was about.
    """
    d = Downsampler()
    frame = stereo_tone(1_000, dur=0.020)
    assert len(frame) == 960 * 2 * 2

    for _ in range(50):
        assert len(d.process(frame)) == 320 * 2


def test_streaming_in_frames_matches_processing_in_one_go():
    """Filter state must carry across frames, or every 20 ms boundary clicks."""
    src = stereo_tone(1_000, dur=0.2)
    whole = Downsampler().process(src)

    d = Downsampler()
    frame_bytes = 960 * 2 * 2
    chunked = b"".join(
        d.process(src[i : i + frame_bytes]) for i in range(0, len(src), frame_bytes)
    )

    assert len(chunked) == len(whole)
    a, b = array.array("h"), array.array("h")
    a.frombytes(whole)
    b.frombytes(chunked)
    worst = max(abs(x - y) for x, y in zip(a, b))
    assert worst <= 1, f"frame boundaries introduce discontinuities (worst {worst})"


# ── Edge cases ────────────────────────────────────────────────────────────────


def test_empty_input_produces_empty_output():
    assert Downsampler().process(b"") == b""


def test_a_truncated_sample_pair_does_not_swap_the_channels():
    """A trailing odd sample must be dropped, not misalign everything after it."""
    src = stereo_tone(1_000, dur=0.05) + b"\x01"
    out = Downsampler().process(src)
    assert len(out) % 2 == 0


def test_reset_clears_history_so_a_gap_does_not_bleed_old_audio():
    d = Downsampler()
    d.process(stereo_tone(1_000, dur=0.1))
    d.reset()
    quiet = d.process(bytes(960 * 2 * 2))
    assert rms(quiet) < 1.0, "audio from before the gap bled through the reset"


def test_decimation_phase_survives_an_odd_sized_chunk():
    """A short frame must not shift every later sample by a third of a period."""
    d = Downsampler()
    total = 0
    # 100 samples is not a multiple of DECIMATION, so the phase must carry.
    for _ in range(30):
        total += len(d.process(stereo_tone(1_000, dur=100 / INPUT_RATE)))
    expected = 30 * 100 / DECIMATION * 2
    assert abs(total - expected) <= 2 * DECIMATION * 2


def test_the_filter_has_an_integer_group_delay():
    """An even tap count would delay by half a sample and smear alignment."""
    assert NUM_TAPS % 2 == 1
