"""Discord's Opus packets, decoded straight to what Whisper hears: 16 kHz mono.

discord.py's decoder always gives 48 kHz stereo. The capture path used to take
that and convert each frame with a filter in numpy (#176). Opus can do both at
once: a decoder made for 16 kHz mono leaves out what is above 8 kHz and mixes the
channels itself. That is properly filtered, not a frame with samples dropped, so
nothing above 8 kHz folds back into the voice (``tests/test_speech_decoder.py``
holds the tones that check it).

It matters because one process captures every recording. Decoding and filtering
took about 0.6 ms a packet, and the threads of the recordings waited for each
other: 10 games with two people talking at once took 1.5 cores and fell behind.
Decoded this way they took 0.6 of a core and kept up (#1152). Transcribed by
WhisperX, the invented test session gave 213 wrong words of 6,968 this way and
218 the old way.
"""

import ctypes

import discord


class SpeechDecoder(discord.opus.Decoder):
    """One speaker's decoder. Opus is stateful, so never share one."""

    SAMPLING_RATE = 16_000
    CHANNELS = 1
    SAMPLE_SIZE = 2
    # An Opus packet holds at most 120 ms.
    MAX_SAMPLES = SAMPLING_RATE * 120 // 1000

    def __init__(self) -> None:
        super().__init__()
        self._pcm = (ctypes.c_int16 * self.MAX_SAMPLES)()

    def decode(self, data: bytes, *, fec: bool = False) -> bytes:
        """One packet as 16 kHz mono s16le. Raises ``OpusError`` on a bad one.

        discord.py's own version copies through a list of Python integers, which
        holds every other recording's thread up for nothing.
        """
        samples = discord.opus._lib.opus_decode(
            self._state, data, len(data), self._pcm, self.MAX_SAMPLES, fec
        )
        return ctypes.string_at(self._pcm, samples * self.SAMPLE_SIZE)
