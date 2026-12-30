"""Opus straight to 16 kHz mono (#1152), through the real codec.

The test that matters is the aliasing one. Dropping samples without a filter
turns a 12 kHz tone into a 4 kHz one at full loudness (#176), and nothing would
report it: the files would have the right size and format while Whisper heard
phantom tones under every voice.
"""

import array
import math
import os

import discord
import pytest

from questboard_bot.utils.speech_decoder import SpeechDecoder

_HAS_OPUS = discord.opus.is_loaded() or discord.opus._load_default()


def test_ci_has_the_codec():
    """Without it every test below is skipped, and nobody would notice."""
    if os.environ.get("CI"):
        assert _HAS_OPUS, "libopus is missing: install libopus0 in the bot job"


needs_opus = pytest.mark.skipif(not _HAS_OPUS, reason="libopus isn't installed")


def _packets(freq, seconds=1.0, left=12_000, right=12_000):
    """A tone as Discord sends one: 48 kHz stereo, 20 ms a packet."""
    encoder = discord.opus.Encoder(bitrate=128)
    out = []
    for start in range(0, int(48_000 * seconds), 960):
        pcm = array.array("h")
        for i in range(start, start + 960):
            v = math.sin(2 * math.pi * freq * i / 48_000)
            pcm.extend((int(left * v), int(right * v)))
        out.append(encoder.encode(pcm.tobytes(), 960))
    return out


def _decoded(packets):
    decoder = SpeechDecoder()
    samples = array.array("h")
    for packet in packets:
        samples.frombytes(decoder.decode(packet, fec=False))
    return samples


def _rms(samples):
    # Not the first 100 ms: the codec takes a moment to settle.
    settled = samples[1_600:]
    return math.sqrt(sum(s * s for s in settled) / len(settled))


@needs_opus
@pytest.mark.parametrize("freq", [300, 1_000, 3_000, 6_000])
def test_the_voice_band_passes(freq):
    assert _rms(_decoded(_packets(freq))) > 7_000


@needs_opus
@pytest.mark.parametrize("freq", [9_500, 12_000, 16_000])
def test_nothing_above_the_band_comes_back_lower_down(freq):
    assert _rms(_decoded(_packets(freq))) < 400


@needs_opus
def test_both_channels_are_heard():
    """Someone whose microphone is on one channel is not silent."""
    assert _rms(_decoded(_packets(1_000, left=12_000, right=0))) > 3_000


@needs_opus
def test_a_packet_is_exactly_20_ms():
    """The timeline counts bytes, so one sample more or less would drift (#320)."""
    decoder = SpeechDecoder()
    assert {len(decoder.decode(p)) for p in _packets(440)} == {640}


@needs_opus
def test_a_damaged_packet_is_an_opus_error():
    """The sink catches exactly that, and starts a new decoder."""
    with pytest.raises(discord.opus.OpusError):
        SpeechDecoder().decode(b"\xff" * 40)
