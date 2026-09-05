"""The "Test connection" probes, once, for whoever is asking (#128).

There are now two places that ask whether an AI endpoint works: Admin, about
the instance's, and a campaign's settings page, about its own. The probe itself
must not exist twice. The last time a Test button drifted from the code path it
claimed to test, it reported a healthy connection against a transport nothing
in the product would have chosen (#488) and "unreachable" for a service that
worked perfectly (#128's ASR half) — both because the button had its own idea
of what a request looks like.

So the probes take a resolved config and nothing else. They do not read
settings, do not know whose config it is, and return plain data; deciding
*which* config to hand them, and who is allowed to ask, belongs to the router.

The LLM side is deliberately not here: ``audio_service.test_llm`` already takes
a resolved ``LLMConfig`` and already goes through the real adapter and the real
concurrency slot, so wrapping it would add a layer without adding a fact.
"""

import asyncio
import logging
import struct
import tempfile
import time
import wave
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

#: How long a human staring at a button will wait. Deliberately far shorter
#: than an adapter's own timeout, which is sized for a real multi-minute track
#: on a self-hosted CPU box.
_PROBE_TIMEOUT_SECONDS = 30.0


async def probe_asr(config) -> dict:
    """Transcribe one second of silence through the configured ASR adapter.

    Returns ``{"ok": True, "transcript": ..., "elapsed_ms": ...}`` or
    ``{"ok": False, "error": ...}``. Never raises: this is a diagnostic, and a
    diagnostic that 500s tells the operator less than the failure it was asked
    about.

    Goes through the adapter rather than around it. Building the bundled
    server's ``POST /transcribe`` by hand tested a wire format instead of the
    configured provider, so it 404'd against an OpenAI-compatible endpoint that
    works and kept reporting success for the bundled server long after the
    pipeline had been pointed elsewhere.

    The WAV is a real file because the contract takes a path — an adapter has
    to be able to stat it to enforce a declared byte limit before uploading. It
    is one second of silence, it is deleted when the block exits, and no
    session audio is involved.
    """
    from app.providers.asr import transcribe_to_completion
    from app.providers.registry import resolve_asr_provider

    try:
        provider = resolve_asr_provider(
            config.endpoint_url,
            provider=config.provider,
            api_key=config.api_key,
            model=config.model,
        )
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

    start = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="qb-asr-test-") as tmpdir:
            wav_path = Path(tmpdir) / "test.wav"
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(struct.pack("<" + "h" * 16000, *([0] * 16000)))

            result = await asyncio.wait_for(
                transcribe_to_completion(
                    provider,
                    track_id="connection-test",
                    audio_path=wav_path,
                    poll_interval=0.5,
                    max_polls=60,
                ),
                timeout=_PROBE_TIMEOUT_SECONDS,
            )
        return {
            "ok": True,
            "transcript": result.text,
            "elapsed_ms": int((time.monotonic() - start) * 1000),
        }
    except httpx.ConnectError:
        return {
            "ok": False,
            "error": "Could not reach the transcription service — check Endpoint URL",
        }
    except (httpx.TimeoutException, TimeoutError):
        return {
            "ok": False,
            "error": (
                "The transcription service did not respond within "
                f"{int(_PROBE_TIMEOUT_SECONDS)} s"
            ),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
