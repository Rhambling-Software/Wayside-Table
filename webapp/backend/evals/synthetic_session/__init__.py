"""End-to-end harness for the per-speaker transcription pipeline (#433).

A fully invented 30-minute session -- committed TTS clips, a manifest that is
the ground truth for every scoreable thing in it, an assembler that turns the
two into the exact directory the bot hands the backend, and scorers that check
what came back. See ``README.md`` for what a green run does and does not prove.
"""
